from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import os
import shlex

from dotenv import load_dotenv


def _csv_to_set(raw: str | None) -> set[str]:
    if not raw:
        return set()
    return {item.strip() for item in raw.split(",") if item.strip()}


def _split_args(raw: str | None) -> list[str]:
    if not raw:
        return []
    return shlex.split(raw)


def _parse_project_dirs(raw: str | None, fallback: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    if raw:
        for item in raw.split(";"):
            entry = item.strip()
            if not entry:
                continue
            if "=" not in entry:
                continue
            key, value = entry.split("=", 1)
            key = key.strip()
            value = value.strip()
            if not key or not value:
                continue
            result[key] = Path(value).expanduser().resolve()

    if not result:
        fallback_key = fallback.name.strip() or "default"
        result[fallback_key] = fallback
    return result


@dataclass(frozen=True)
class Settings:
    feishu_app_id: str
    feishu_app_secret: str
    feishu_verification_token: str | None
    owner_open_id: str | None
    allowed_open_ids: set[str]
    allowed_chat_ids: set[str]
    trigger_prefix: str | None
    db_path: Path
    logs_dir: Path
    artifacts_root: Path
    codex_bin: str
    codex_approval_policy: str
    codex_sandbox_mode: str
    codex_cd: Path
    codex_model: str | None
    codex_extra_args: list[str]
    project_dirs: dict[str, Path]
    default_project_key: str
    poll_interval_seconds: float
    max_artifacts_per_task: int
    api_host: str
    api_port: int

    def ensure_paths(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_root.mkdir(parents=True, exist_ok=True)
        self.codex_cd.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    project_root = Path(__file__).resolve().parents[1]
    load_dotenv(project_root / ".env", override=True)
    base_dir = Path(os.getenv("BASE_DIR", str(project_root))).resolve()

    settings = Settings(
        feishu_app_id=os.getenv("FEISHU_APP_ID", "").strip(),
        feishu_app_secret=os.getenv("FEISHU_APP_SECRET", "").strip(),
        feishu_verification_token=os.getenv("FEISHU_VERIFICATION_TOKEN", "").strip()
        or None,
        owner_open_id=os.getenv("OWNER_OPEN_ID", "").strip() or None,
        allowed_open_ids=_csv_to_set(os.getenv("ALLOWED_OPEN_IDS")),
        allowed_chat_ids=_csv_to_set(os.getenv("ALLOWED_CHAT_IDS")),
        trigger_prefix=os.getenv("TRIGGER_PREFIX", "").strip() or None,
        db_path=Path(os.getenv("DB_PATH", str(base_dir / "data" / "tasks.db"))).resolve(),
        logs_dir=Path(os.getenv("LOGS_DIR", str(base_dir / "data" / "logs"))).resolve(),
        artifacts_root=Path(
            os.getenv("ARTIFACTS_ROOT", str(base_dir / "data" / "artifacts"))
        ).resolve(),
        codex_bin=os.getenv("CODEX_BIN", "codex").strip(),
        codex_approval_policy=os.getenv("CODEX_APPROVAL_POLICY", "never").strip(),
        codex_sandbox_mode=os.getenv("CODEX_SANDBOX_MODE", "workspace-write").strip(),
        codex_cd=Path(os.getenv("CODEX_CD", str(base_dir))).resolve(),
        codex_model=os.getenv("CODEX_MODEL", "").strip() or None,
        codex_extra_args=_split_args(os.getenv("CODEX_EXTRA_ARGS")),
        project_dirs={},
        default_project_key="",
        poll_interval_seconds=float(os.getenv("POLL_INTERVAL_SECONDS", "2")),
        max_artifacts_per_task=int(os.getenv("MAX_ARTIFACTS_PER_TASK", "8")),
        api_host=os.getenv("API_HOST", "0.0.0.0"),
        api_port=int(os.getenv("API_PORT", "8000")),
    )
    projects = _parse_project_dirs(os.getenv("PROJECT_DIRS"), settings.codex_cd)
    default_project_key = os.getenv("DEFAULT_PROJECT_KEY", "").strip()
    if not default_project_key or default_project_key not in projects:
        default_project_key = next(iter(projects.keys()))
    settings = Settings(
        feishu_app_id=settings.feishu_app_id,
        feishu_app_secret=settings.feishu_app_secret,
        feishu_verification_token=settings.feishu_verification_token,
        owner_open_id=settings.owner_open_id,
        allowed_open_ids=settings.allowed_open_ids,
        allowed_chat_ids=settings.allowed_chat_ids,
        trigger_prefix=settings.trigger_prefix,
        db_path=settings.db_path,
        logs_dir=settings.logs_dir,
        artifacts_root=settings.artifacts_root,
        codex_bin=settings.codex_bin,
        codex_approval_policy=settings.codex_approval_policy,
        codex_sandbox_mode=settings.codex_sandbox_mode,
        codex_cd=settings.codex_cd,
        codex_model=settings.codex_model,
        codex_extra_args=settings.codex_extra_args,
        project_dirs=projects,
        default_project_key=default_project_key,
        poll_interval_seconds=settings.poll_interval_seconds,
        max_artifacts_per_task=settings.max_artifacts_per_task,
        api_host=settings.api_host,
        api_port=settings.api_port,
    )
    settings.ensure_paths()
    return settings
