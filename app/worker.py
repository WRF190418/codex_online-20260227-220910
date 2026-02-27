from __future__ import annotations

import argparse
import logging
from pathlib import Path
import time

from .config import Settings, get_settings
from .db import (
    claim_next_pending_task,
    finalize_task,
    init_db,
    set_project_session_id,
    set_task_session_after,
)
from .executor import run_codex_task
from .feishu import FeishuClient
from .models import TaskStatus
from .utils import clip_text


IMAGE_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".webp",
}

logger = logging.getLogger("feishu-codex-worker")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _safe_send_text(feishu: FeishuClient, chat_id: str, text: str) -> None:
    try:
        feishu.send_text_to_chat(chat_id, text)
    except Exception as exc:
        logger.warning("send text failed chat_id=%s err=%s", chat_id, exc)
        return


def _collect_artifacts(artifacts_dir: Path, limit: int) -> list[Path]:
    if not artifacts_dir.exists():
        return []
    files = [
        p
        for p in artifacts_dir.rglob("*")
        if p.is_file() and not p.name.startswith("_assistant_last_message")
    ]
    files.sort(key=lambda p: p.stat().st_mtime)
    return files[:limit]


def _send_artifacts(feishu: FeishuClient, chat_id: str, files: list[Path]) -> None:
    if not files:
        return
    _safe_send_text(feishu, chat_id, f"Uploading {len(files)} artifact(s)...")
    for file_path in files:
        try:
            if file_path.suffix.lower() in IMAGE_SUFFIXES:
                feishu.send_image_to_chat(chat_id, file_path)
            else:
                feishu.send_file_to_chat(chat_id, file_path)
        except Exception as exc:
            logger.warning(
                "artifact upload failed chat_id=%s file=%s err=%s",
                chat_id,
                file_path,
                exc,
            )
            _safe_send_text(feishu, chat_id, f"Artifact upload failed: {file_path.name} ({exc})")


def process_task(task: dict, settings: Settings, feishu: FeishuClient) -> None:
    task_id = str(task["task_id"])
    chat_id = str(task["chat_id"])
    open_id = str(task["trigger_open_id"])
    user_prompt = str(task["prompt"])
    project_key = str(task.get("project_key") or settings.default_project_key)
    project_path = str(task.get("project_path") or settings.codex_cd)
    session_id_before = task.get("session_id_before")
    session_id_before = str(session_id_before) if session_id_before else None
    log_path = Path(str(task["log_path"]))
    artifacts_dir = Path(str(task["artifacts_dir"]))
    codex_cd = Path(project_path)

    logger.info(
        "start task task_id=%s chat_id=%s project=%s resume=%s",
        task_id,
        chat_id,
        project_key,
        bool(session_id_before),
    )
    _safe_send_text(
        feishu,
        chat_id,
        f"Task {task_id} is RUNNING. project={project_key}",
    )

    exec_result = run_codex_task(
        settings=settings,
        task_id=task_id,
        user_prompt=user_prompt,
        codex_cd=codex_cd,
        session_id_before=session_id_before,
        log_path=log_path,
        artifacts_dir=artifacts_dir,
    )
    if exec_result.session_id:
        set_task_session_after(settings.db_path, task_id, exec_result.session_id)
        set_project_session_id(
            db_path=settings.db_path,
            open_id=open_id,
            chat_id=chat_id,
            project_key=project_key,
            session_id=exec_result.session_id,
        )

    if exec_result.exit_code == 0:
        summary = exec_result.assistant_text or "Completed with empty final message."
        finalize_task(
            db_path=settings.db_path,
            task_id=task_id,
            target_status=TaskStatus.SUCCEEDED,
            note="codex exit_code=0",
            result_text=summary,
            error_text=None,
        )
        _safe_send_text(
            feishu,
            chat_id,
            clip_text(
                f"Task {task_id} SUCCEEDED. project={project_key}\n\n{summary}",
                limit=1600,
            ),
        )
        logger.info("task succeeded task_id=%s", task_id)
    else:
        error_text = (
            exec_result.assistant_text
            or exec_result.stdout_tail
            or "Codex returned non-zero exit code."
        )
        finalize_task(
            db_path=settings.db_path,
            task_id=task_id,
            target_status=TaskStatus.FAILED,
            note=f"codex exit_code={exec_result.exit_code}",
            result_text=None,
            error_text=error_text,
        )
        _safe_send_text(
            feishu,
            chat_id,
            clip_text(
                f"Task {task_id} FAILED. project={project_key}\n\n{error_text}",
                limit=1600,
            ),
        )
        logger.warning("task failed task_id=%s exit_code=%s", task_id, exec_result.exit_code)

    artifacts = _collect_artifacts(
        artifacts_dir=artifacts_dir,
        limit=settings.max_artifacts_per_task,
    )
    _send_artifacts(feishu, chat_id, artifacts)
    logger.info("finish task task_id=%s artifacts=%s", task_id, len(artifacts))


def run_worker(settings: Settings, once: bool) -> None:
    init_db(settings.db_path)
    feishu = FeishuClient(settings)

    while True:
        task = claim_next_pending_task(settings.db_path)
        if not task:
            if once:
                return
            time.sleep(settings.poll_interval_seconds)
            continue

        try:
            process_task(task=task, settings=settings, feishu=feishu)
        except Exception as exc:
            task_id = str(task["task_id"])
            chat_id = str(task["chat_id"])
            finalize_task(
                db_path=settings.db_path,
                task_id=task_id,
                target_status=TaskStatus.FAILED,
                note="worker exception",
                result_text=None,
                error_text=str(exc),
            )
            _safe_send_text(feishu, chat_id, f"Task {task_id} FAILED by worker exception: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Feishu Codex worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="process pending queue then exit",
    )
    args = parser.parse_args()
    run_worker(settings=get_settings(), once=args.once)


if __name__ == "__main__":
    main()
