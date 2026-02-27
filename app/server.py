from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .config import Settings, get_settings
from .db import (
    clear_project_session_id,
    create_task,
    get_active_project_key,
    get_project_session_id,
    get_task,
    get_task_by_source_message_id,
    init_db,
    list_task_events,
    set_active_project_key,
)
from .feishu import FeishuClient, FeishuError
from .utils import clip_text


settings: Settings = get_settings()
feishu_client = FeishuClient(settings)
app = FastAPI(title="Feishu Codex Runner", version="0.1.0")
logger = logging.getLogger("feishu-codex-server")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _safe_send_text(chat_id: str, text: str) -> None:
    try:
        feishu_client.send_text_to_chat(chat_id, text)
    except Exception as exc:
        logger.warning("send text failed chat_id=%s err=%s", chat_id, exc)
        # Avoid failing webhook requests because outbound notify failed.
        return


def _is_user_allowed(open_id: str, chat_id: str) -> bool:
    if settings.owner_open_id:
        if open_id != settings.owner_open_id:
            return False
    else:
        # Explicit whitelist mode: empty whitelist denies all.
        if not settings.allowed_open_ids:
            return False
        if open_id not in settings.allowed_open_ids:
            return False

    if settings.allowed_chat_ids and chat_id not in settings.allowed_chat_ids:
        return False
    return True


def _parse_text_message(content: str) -> str:
    try:
        payload = json.loads(content or "{}")
    except json.JSONDecodeError:
        return ""
    text = str(payload.get("text", ""))
    return text.strip()


def _normalize_prompt(raw_prompt: str) -> str:
    prompt = raw_prompt.strip()
    if not prompt:
        return ""
    if not settings.trigger_prefix:
        return prompt
    if not prompt.startswith(settings.trigger_prefix):
        return ""
    return prompt[len(settings.trigger_prefix) :].strip()


def _verify_event_token(payload: dict) -> bool:
    if not settings.feishu_verification_token:
        return True
    return payload.get("token") == settings.feishu_verification_token


def _project_items_text(active_key: str | None) -> str:
    lines: list[str] = ["Projects:"]
    for key, path in settings.project_dirs.items():
        mark = "*" if key == active_key else "-"
        lines.append(f"{mark} {key} -> {path}")
    lines.append("Use `/use <project_key>` to switch.")
    return "\n".join(lines)


def _resolve_active_project(open_id: str, chat_id: str) -> tuple[str, Path] | None:
    active_key = get_active_project_key(settings.db_path, open_id, chat_id)
    if active_key and active_key in settings.project_dirs:
        return active_key, settings.project_dirs[active_key]

    if settings.default_project_key in settings.project_dirs:
        default_key = settings.default_project_key
        set_active_project_key(settings.db_path, open_id, chat_id, default_key)
        return default_key, settings.project_dirs[default_key]

    return None


def _parse_control_command(raw_text: str) -> tuple[str, str] | None:
    text = raw_text.strip()
    if not text.startswith("/"):
        return None
    parts = text.split(maxsplit=1)
    command = parts[0].strip().lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    if command in {"/projects", "/use", "/where", "/reset", "/help"}:
        return command, arg
    return None


@app.on_event("startup")
def on_startup() -> None:
    init_db(settings.db_path)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/tasks/{task_id}")
def api_get_task(task_id: str) -> dict:
    task = get_task(settings.db_path, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task not found")
    task["events"] = list_task_events(settings.db_path, task_id)
    return task


@app.get("/api/tasks/{task_id}/log")
def api_get_task_log(task_id: str) -> PlainTextResponse:
    task = get_task(settings.db_path, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task not found")
    log_path = Path(task["log_path"])
    if not log_path.exists():
        raise HTTPException(status_code=404, detail="log not found")
    content = log_path.read_text(encoding="utf-8", errors="replace")
    return PlainTextResponse(content)


@app.post("/feishu/events")
async def feishu_events(request: Request) -> dict:
    payload = await request.json()

    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}

    if not _verify_event_token(payload):
        return {"code": 0, "msg": "ignored"}

    header = payload.get("header") or {}
    if header.get("event_type") != "im.message.receive_v1":
        return {"code": 0}

    event = payload.get("event") or {}
    message = event.get("message") or {}
    sender = event.get("sender") or {}
    sender_id = sender.get("sender_id") or {}
    sender_type = str(sender.get("sender_type") or "").strip()

    open_id = str(sender_id.get("open_id") or "").strip()
    message_id = str(message.get("message_id") or "").strip()
    chat_id = str(message.get("chat_id") or "").strip()
    message_type = str(message.get("message_type") or "").strip()
    content_raw = str(message.get("content") or "")
    logger.info(
        "event message_id=%s open_id=%s chat_id=%s sender_type=%s message_type=%s",
        message_id,
        open_id,
        chat_id,
        sender_type,
        message_type,
    )

    if not open_id or not chat_id or not message_id:
        logger.info("ignored invalid payload")
        return {"code": 0}
    if sender_type and sender_type != "user":
        logger.info("ignored non-user sender: %s", sender_type)
        return {"code": 0}

    existing = get_task_by_source_message_id(settings.db_path, message_id)
    if existing:
        logger.info("ignored duplicate message_id=%s", message_id)
        return {"code": 0}

    if not _is_user_allowed(open_id, chat_id):
        logger.info("denied by access policy open_id=%s chat_id=%s", open_id, chat_id)
        _safe_send_text(chat_id, "Permission denied.")
        return {"code": 0}

    if message_type != "text":
        logger.info("ignored non-text message_type=%s", message_type)
        _safe_send_text(chat_id, "Only text messages can trigger tasks.")
        return {"code": 0}

    raw_text = _parse_text_message(content_raw)
    control = _parse_control_command(raw_text)
    if control:
        command, arg = control
        active_key = get_active_project_key(settings.db_path, open_id, chat_id)
        if command == "/help":
            _safe_send_text(
                chat_id,
                "Commands:\n"
                "/projects\n"
                "/use <project_key>\n"
                "/where\n"
                "/reset\n"
                f"{settings.trigger_prefix or '/codex '}<task>",
            )
            return {"code": 0}
        if command == "/projects":
            _safe_send_text(chat_id, _project_items_text(active_key))
            return {"code": 0}
        if command == "/use":
            if not arg:
                _safe_send_text(chat_id, "Usage: /use <project_key>")
                return {"code": 0}
            target = arg.split()[0]
            if target not in settings.project_dirs:
                _safe_send_text(
                    chat_id,
                    f"Unknown project: {target}\n\n{_project_items_text(active_key)}",
                )
                return {"code": 0}
            target_path = settings.project_dirs[target]
            if not target_path.exists():
                _safe_send_text(
                    chat_id,
                    f"Project path does not exist: {target_path}",
                )
                return {"code": 0}
            set_active_project_key(settings.db_path, open_id, chat_id, target)
            session_id = get_project_session_id(settings.db_path, open_id, chat_id, target)
            session_note = "resume enabled" if session_id else "new session"
            _safe_send_text(
                chat_id,
                f"Project switched to `{target}`\npath: {target_path}\n{session_note}",
            )
            return {"code": 0}
        if command == "/where":
            resolved = _resolve_active_project(open_id, chat_id)
            if not resolved:
                _safe_send_text(chat_id, "No project configured.")
                return {"code": 0}
            active_project_key, active_project_path = resolved
            session_id = get_project_session_id(
                settings.db_path,
                open_id,
                chat_id,
                active_project_key,
            )
            session_note = session_id if session_id else "(none)"
            _safe_send_text(
                chat_id,
                f"Current project: {active_project_key}\n"
                f"path: {active_project_path}\n"
                f"session_id: {session_note}",
            )
            return {"code": 0}
        if command == "/reset":
            resolved = _resolve_active_project(open_id, chat_id)
            if not resolved:
                _safe_send_text(chat_id, "No project configured.")
                return {"code": 0}
            active_project_key, _ = resolved
            clear_project_session_id(
                settings.db_path,
                open_id,
                chat_id,
                active_project_key,
            )
            _safe_send_text(chat_id, f"Session reset for project `{active_project_key}`.")
            return {"code": 0}

    prompt = _normalize_prompt(raw_text)
    if not prompt:
        logger.info("ignored empty/non-trigger message_id=%s", message_id)
        if settings.trigger_prefix:
            _safe_send_text(
                chat_id,
                f"Ignored. Prefix required: {settings.trigger_prefix}",
            )
        else:
            _safe_send_text(chat_id, "Empty task ignored.")
        return {"code": 0}

    resolved = _resolve_active_project(open_id, chat_id)
    if not resolved:
        _safe_send_text(chat_id, "No project configured. Use /projects then /use <project_key>.")
        return {"code": 0}
    project_key, project_path = resolved
    if not project_path.exists():
        _safe_send_text(chat_id, f"Project path missing: {project_path}")
        return {"code": 0}
    session_id_before = get_project_session_id(
        settings.db_path,
        open_id,
        chat_id,
        project_key,
    )

    task_id = uuid4().hex[:12]
    log_path = settings.logs_dir / f"{task_id}.log"
    artifacts_dir = settings.artifacts_root / task_id
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    log_path.touch(exist_ok=True)

    created = create_task(
        db_path=settings.db_path,
        task_id=task_id,
        source_message_id=message_id,
        trigger_open_id=open_id,
        chat_id=chat_id,
        prompt=prompt,
        project_key=project_key,
        project_path=str(project_path),
        session_id_before=session_id_before,
        log_path=log_path,
        artifacts_dir=artifacts_dir,
    )
    if not created:
        logger.info("failed to create task for message_id=%s", message_id)
        return {"code": 0}
    logger.info("task accepted task_id=%s message_id=%s", task_id, message_id)

    try:
        feishu_client.send_text_to_chat(
            chat_id,
            clip_text(
                f"Task accepted.\n"
                f"task_id: {task_id}\n"
                f"status: PENDING\n"
                f"project: {project_key}\n"
                f"resume: {'yes' if session_id_before else 'no'}\n"
                f"prompt: {prompt}",
                limit=900,
            ),
        )
    except FeishuError:
        pass

    return {"code": 0}


@app.get("/feishu/events")
def feishu_events_probe() -> dict[str, str]:
    # Some callback validators probe URLs with GET before sending events.
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.server:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
    )
