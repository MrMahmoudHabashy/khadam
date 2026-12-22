"""Configuration loading: .env parsing and typed settings."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .llm.providers import ProviderConfig, build_providers

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SYSTEM_PROMPT_PATH = PROJECT_ROOT / "app" / "agent" / "system_prompt.md"


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE lines from .env without overriding real environment vars."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name, default) or "").strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _env_list(name: str) -> list[str]:
    return [p.strip() for p in _env(name).replace(";", ",").split(",") if p.strip()]


@dataclass
class EmailConfig:
    host: str = ""
    port: int = 993
    user: str = ""
    password: str = ""
    mailbox: str = "INBOX"

    @property
    def configured(self) -> bool:
        return bool(self.host and self.user and self.password)


@dataclass
class Config:
    telegram_token: str
    allowed_user_ids: set[int]
    providers: list[ProviderConfig]
    data_dir: Path
    files_dir: Path
    db_path: Path
    router_state_path: Path
    email: EmailConfig = field(default_factory=EmailConfig)
    telegram_api_base: str = "https://api.telegram.org"
    timezone: str = "Africa/Cairo"
    system_prompt: str = ""
    max_steps: int = 6
    history_messages: int = 16
    history_max_chars: int = 12000
    code_timeout: int = 15
    poll_timeout: int = 25
    request_timeout: int = 60
    log_level: str = "INFO"
    search_region: str = "wt-wt"
    searxng_url: str = ""


def load_config(env_file: str | Path | None = ".env") -> Config:
    if env_file:
        path = Path(env_file)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        load_dotenv(path)

    data_dir = Path(_env("DATA_DIR", "data"))
    if not data_dir.is_absolute():
        data_dir = PROJECT_ROOT / data_dir
    files_raw = _env("FILES_DIR")
    files_dir = Path(files_raw) if files_raw else (data_dir / "files")
    if not files_dir.is_absolute():
        files_dir = PROJECT_ROOT / files_dir

    system_prompt = _env("SYSTEM_PROMPT")
    if not system_prompt and DEFAULT_SYSTEM_PROMPT_PATH.is_file():
        system_prompt = DEFAULT_SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()

    allowed = set()
    for value in _env_list("ALLOWED_USER_IDS"):
        try:
            allowed.add(int(value))
        except ValueError:
            continue

    email = EmailConfig(
        host=_env("IMAP_HOST"),
        port=_env_int("IMAP_PORT", 993),
        user=_env("IMAP_USER"),
        password=_env("IMAP_PASSWORD"),
        mailbox=_env("IMAP_MAILBOX", "INBOX") or "INBOX",
    )

    return Config(
        telegram_token=_env("TELEGRAM_BOT_TOKEN"),
        allowed_user_ids=allowed,
        providers=build_providers(os.environ),
        data_dir=data_dir,
        files_dir=files_dir,
        db_path=data_dir / "memory.sqlite3",
        router_state_path=data_dir / "router_state.json",
        email=email,
        telegram_api_base=_env("TELEGRAM_API_BASE", "https://api.telegram.org") or "https://api.telegram.org",
        timezone=_env("TIMEZONE", "Africa/Cairo") or "Africa/Cairo",
        system_prompt=system_prompt,
        max_steps=_env_int("MAX_STEPS", 6),
        history_messages=_env_int("HISTORY_MESSAGES", 16),
        history_max_chars=_env_int("HISTORY_MAX_CHARS", 12000),
        code_timeout=_env_int("CODE_TIMEOUT", 15),
        poll_timeout=_env_int("POLL_TIMEOUT", 25),
        request_timeout=_env_int("PROVIDER_TIMEOUT", 60),
        log_level=_env("LOG_LEVEL", "INFO") or "INFO",
        search_region=_env("SEARCH_REGION", "wt-wt") or "wt-wt",
        searxng_url=_env("SEARXNG_URL"),
    )
