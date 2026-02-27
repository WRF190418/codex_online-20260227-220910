from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from .models import TaskStatus, can_transition
from .utils import utc_now_iso


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _table_has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r["name"] == column for r in rows)


def _ensure_column(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    ddl: str,
) -> None:
    if _table_has_column(conn, table, column):
        return
    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def init_db(db_path: Path) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                source_message_id TEXT UNIQUE NOT NULL,
                trigger_open_id TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                prompt TEXT NOT NULL,
                project_key TEXT NOT NULL DEFAULT '',
                project_path TEXT NOT NULL DEFAULT '',
                session_id_before TEXT,
                session_id_after TEXT,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT,
                log_path TEXT NOT NULL,
                artifacts_dir TEXT NOT NULL,
                result_text TEXT,
                error_text TEXT
            )
            """
        )
        _ensure_column(conn, "tasks", "project_key", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "tasks", "project_path", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "tasks", "session_id_before", "TEXT")
        _ensure_column(conn, "tasks", "session_id_after", "TEXT")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS task_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                from_status TEXT,
                to_status TEXT NOT NULL,
                note TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(task_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_state (
                open_id TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                active_project_key TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(open_id, chat_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_project_sessions (
                open_id TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                project_key TEXT NOT NULL,
                session_id TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(open_id, chat_id, project_key)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_tasks_status_created
            ON tasks(status, created_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_task_events_task_id
            ON task_events(task_id, created_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_chat_project_sessions_updated
            ON chat_project_sessions(updated_at)
            """
        )


def create_task(
    *,
    db_path: Path,
    task_id: str,
    source_message_id: str,
    trigger_open_id: str,
    chat_id: str,
    prompt: str,
    project_key: str,
    project_path: str,
    session_id_before: str | None,
    log_path: Path,
    artifacts_dir: Path,
) -> bool:
    now = utc_now_iso()
    with _connect(db_path) as conn:
        try:
            conn.execute(
                """
                INSERT INTO tasks(
                    task_id, source_message_id, trigger_open_id, chat_id, prompt,
                    project_key, project_path, session_id_before,
                    status, created_at, updated_at, log_path, artifacts_dir
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    source_message_id,
                    trigger_open_id,
                    chat_id,
                    prompt,
                    project_key,
                    project_path,
                    session_id_before,
                    TaskStatus.PENDING.value,
                    now,
                    now,
                    str(log_path),
                    str(artifacts_dir),
                ),
            )
        except sqlite3.IntegrityError:
            return False

        conn.execute(
            """
            INSERT INTO task_events(task_id, from_status, to_status, note, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (task_id, None, TaskStatus.PENDING.value, "accepted", now),
        )
    return True


def get_task_by_source_message_id(
    db_path: Path, source_message_id: str
) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE source_message_id = ?",
            (source_message_id,),
        ).fetchone()
    return dict(row) if row else None


def get_task(db_path: Path, task_id: str) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
    return dict(row) if row else None


def list_task_events(db_path: Path, task_id: str) -> list[dict[str, Any]]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, task_id, from_status, to_status, note, created_at
            FROM task_events
            WHERE task_id = ?
            ORDER BY id ASC
            """,
            (task_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def claim_next_pending_task(db_path: Path) -> dict[str, Any] | None:
    now = utc_now_iso()
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            WITH next_task AS (
                SELECT task_id
                FROM tasks
                WHERE status = ?
                ORDER BY created_at ASC
                LIMIT 1
            )
            UPDATE tasks
            SET status = ?, started_at = ?, updated_at = ?
            WHERE task_id = (SELECT task_id FROM next_task)
              AND status = ?
            RETURNING *
            """,
            (
                TaskStatus.PENDING.value,
                TaskStatus.RUNNING.value,
                now,
                now,
                TaskStatus.PENDING.value,
            ),
        ).fetchone()
        if not row:
            return None

        conn.execute(
            """
            INSERT INTO task_events(task_id, from_status, to_status, note, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                row["task_id"],
                TaskStatus.PENDING.value,
                TaskStatus.RUNNING.value,
                "worker claimed task",
                now,
            ),
        )
        return dict(row)


def finalize_task(
    *,
    db_path: Path,
    task_id: str,
    target_status: TaskStatus,
    note: str,
    result_text: str | None,
    error_text: str | None,
) -> bool:
    if target_status not in {TaskStatus.SUCCEEDED, TaskStatus.FAILED}:
        raise ValueError("target_status must be SUCCEEDED or FAILED")

    now = utc_now_iso()
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT status FROM tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if not row:
            return False

        from_status = row["status"]
        if not can_transition(from_status, target_status):
            return False

        updated = conn.execute(
            """
            UPDATE tasks
            SET status = ?, updated_at = ?, finished_at = ?, result_text = ?, error_text = ?
            WHERE task_id = ? AND status = ?
            """,
            (
                target_status.value,
                now,
                now,
                result_text,
                error_text,
                task_id,
                from_status,
            ),
        ).rowcount
        if updated != 1:
            return False
        conn.execute(
            """
            INSERT INTO task_events(task_id, from_status, to_status, note, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (task_id, from_status, target_status.value, note, now),
        )
    return True


def set_task_session_after(
    db_path: Path,
    task_id: str,
    session_id_after: str,
) -> None:
    now = utc_now_iso()
    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE tasks
            SET session_id_after = ?, updated_at = ?
            WHERE task_id = ?
            """,
            (session_id_after, now, task_id),
        )


def get_active_project_key(
    db_path: Path,
    open_id: str,
    chat_id: str,
) -> str | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT active_project_key
            FROM chat_state
            WHERE open_id = ? AND chat_id = ?
            """,
            (open_id, chat_id),
        ).fetchone()
    if not row:
        return None
    return str(row["active_project_key"])


def set_active_project_key(
    db_path: Path,
    open_id: str,
    chat_id: str,
    project_key: str,
) -> None:
    now = utc_now_iso()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO chat_state(open_id, chat_id, active_project_key, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(open_id, chat_id)
            DO UPDATE SET
                active_project_key = excluded.active_project_key,
                updated_at = excluded.updated_at
            """,
            (open_id, chat_id, project_key, now),
        )


def get_project_session_id(
    db_path: Path,
    open_id: str,
    chat_id: str,
    project_key: str,
) -> str | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT session_id
            FROM chat_project_sessions
            WHERE open_id = ? AND chat_id = ? AND project_key = ?
            """,
            (open_id, chat_id, project_key),
        ).fetchone()
    if not row:
        return None
    session_id = row["session_id"]
    return str(session_id) if session_id else None


def set_project_session_id(
    db_path: Path,
    open_id: str,
    chat_id: str,
    project_key: str,
    session_id: str | None,
) -> None:
    now = utc_now_iso()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO chat_project_sessions(
                open_id, chat_id, project_key, session_id, updated_at
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(open_id, chat_id, project_key)
            DO UPDATE SET
                session_id = excluded.session_id,
                updated_at = excluded.updated_at
            """,
            (open_id, chat_id, project_key, session_id, now),
        )


def clear_project_session_id(
    db_path: Path,
    open_id: str,
    chat_id: str,
    project_key: str,
) -> None:
    set_project_session_id(
        db_path=db_path,
        open_id=open_id,
        chat_id=chat_id,
        project_key=project_key,
        session_id=None,
    )
