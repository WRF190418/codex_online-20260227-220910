from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shlex
import subprocess

from .config import Settings
from .utils import utc_now_iso


@dataclass
class ExecResult:
    exit_code: int
    assistant_text: str
    stdout_tail: str
    session_id: str | None


def _build_prompt(task_id: str, user_prompt: str, artifacts_dir: Path) -> str:
    return (
        "You are handling a task dispatched from a Feishu bot.\n"
        f"task_id: {task_id}\n"
        f"If you produce files or images, write them into: {artifacts_dir}\n"
        "Return a short final summary.\n\n"
        "User request:\n"
        f"{user_prompt}"
    )


def _extract_agent_message(json_lines: list[str]) -> str:
    messages: list[str] = []
    for line in json_lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if payload.get("type") != "item.completed":
            continue
        item = payload.get("item") or {}
        if item.get("type") == "agent_message":
            text = str(item.get("text", "")).strip()
            if text:
                messages.append(text)
    return "\n\n".join(messages).strip()


def _extract_session_id(json_lines: list[str]) -> str | None:
    for line in json_lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if payload.get("type") == "thread.started":
            thread_id = payload.get("thread_id")
            if thread_id:
                return str(thread_id)
    return None


def run_codex_task(
    *,
    settings: Settings,
    task_id: str,
    user_prompt: str,
    codex_cd: Path,
    session_id_before: str | None,
    log_path: Path,
    artifacts_dir: Path,
) -> ExecResult:
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    last_message_file = artifacts_dir / "_assistant_last_message.txt"
    prompt = _build_prompt(task_id=task_id, user_prompt=user_prompt, artifacts_dir=artifacts_dir)

    cmd = [
        settings.codex_bin,
        "-a",
        settings.codex_approval_policy,
        "--sandbox",
        settings.codex_sandbox_mode,
        "exec",
    ]
    if session_id_before:
        cmd += [
            "resume",
            session_id_before,
            "--skip-git-repo-check",
            "--json",
        ]
    else:
        cmd += [
            "--skip-git-repo-check",
            "--color",
            "never",
            "--json",
            "-o",
            str(last_message_file),
        ]
    if settings.codex_model:
        cmd += ["--model", settings.codex_model]
    if settings.codex_extra_args:
        cmd.extend(settings.codex_extra_args)
    cmd.append(prompt)

    json_lines: list[str] = []
    plain_lines: list[str] = []

    with log_path.open("a", encoding="utf-8") as log_fp:
        log_fp.write(f"[{utc_now_iso()}] running: {shlex.join(cmd)}\n")
        log_fp.flush()

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(codex_cd),
        )

        assert process.stdout is not None
        for line in process.stdout:
            log_fp.write(line)
            log_fp.flush()
            stripped = line.rstrip("\n")
            plain_lines.append(stripped)
            json_lines.append(stripped)

        exit_code = process.wait()
        log_fp.write(f"[{utc_now_iso()}] exit_code={exit_code}\n")
        log_fp.flush()

    assistant_text = ""
    if not session_id_before and last_message_file.exists():
        assistant_text = last_message_file.read_text(encoding="utf-8").strip()
    if not assistant_text:
        assistant_text = _extract_agent_message(json_lines)

    session_id_after = _extract_session_id(json_lines) or session_id_before
    stdout_tail = "\n".join(plain_lines[-20:]).strip()
    return ExecResult(
        exit_code=exit_code,
        assistant_text=assistant_text,
        stdout_tail=stdout_tail,
        session_id=session_id_after,
    )
