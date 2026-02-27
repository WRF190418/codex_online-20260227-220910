from __future__ import annotations

from enum import Enum


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


_ALLOWED_TRANSITIONS: dict[TaskStatus | None, set[TaskStatus]] = {
    None: {TaskStatus.PENDING},
    TaskStatus.PENDING: {TaskStatus.RUNNING, TaskStatus.FAILED},
    TaskStatus.RUNNING: {TaskStatus.SUCCEEDED, TaskStatus.FAILED},
    TaskStatus.SUCCEEDED: set(),
    TaskStatus.FAILED: set(),
}


def can_transition(from_status: str | None, to_status: TaskStatus) -> bool:
    if from_status is None:
        return to_status in _ALLOWED_TRANSITIONS[None]
    try:
        parsed = TaskStatus(from_status)
    except ValueError:
        return False
    return to_status in _ALLOWED_TRANSITIONS.get(parsed, set())
