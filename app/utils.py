from __future__ import annotations

from datetime import datetime, timezone


def utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def clip_text(text: str, limit: int = 1500) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."
