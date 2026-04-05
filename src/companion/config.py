from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


def _strip_json_comments(text: str) -> str:
    lines: list[str] = []
    for raw_line in text.splitlines():
        in_string = False
        escaped = False
        comment_start: int | None = None
        for idx, char in enumerate(raw_line):
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
                continue
            if char == '"':
                in_string = not in_string
                continue
            if not in_string and raw_line[idx:idx + 2] == "//":
                comment_start = idx
                break
        if comment_start is not None:
            raw_line = raw_line[:comment_start]
        lines.append(raw_line)
    return "\n".join(lines)

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "dev"
    db_url: str = "sqlite+aiosqlite:///data/app.db"
    lm_studio_base_url: str = "http://127.0.0.1:1234/v1"
    lm_studio_api_key: str = "lm-studio"
    lm_studio_chat_model: str | None = None
    lm_studio_embed_model: str | None = None
    lm_studio_use_native_api: bool = False
    lm_studio_default_integrations: list[dict] = Field(default_factory=list)
    lm_studio_timeout_seconds: int = 120
    lm_studio_context_length: int = 131072
    allowed_roots: list[str] = Field(default_factory=list)
    chat_context_max_chars: int = 16000
    max_file_read_chars: int = 12000
    max_webpage_chars: int = 15000
    max_tool_calls_per_turn: int = 6
    max_llm_turns_per_task: int = 6
    max_active_threads: int = 4
    background_enabled: bool = True
    proactive_chat_enabled: bool = True
    proactive_poll_interval_seconds: int = 5
    min_seconds_between_proactive_messages: int = 900
    max_proactive_messages_per_day: int = 6
    quiet_hours_start: str = "23:00"
    quiet_hours_end: str = "08:00"
    observe_interval_seconds: int = 30
    curiosity_interval_seconds: int = 180
    consolidation_interval_seconds: int = 600
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    debug: bool = False
    language: str = "en"

    @model_validator(mode="after")
    def adjust_chat_context_max_chars(self) -> Settings:
        # If chat_context_max_chars is still at its default and context length is larger,
        # we scale up chat_context_max_chars to a fraction of the available context.
        if self.chat_context_max_chars == 16000 and self.lm_studio_context_length > 131072:
            self.chat_context_max_chars = self.lm_studio_context_length * 2
        return self

    @field_validator("allowed_roots", "lm_studio_default_integrations", mode="before")
    @classmethod
    def parse_string_list(cls, value: object) -> list[Any]:
        if value is None or value == "":
            return []
        if isinstance(value, list):
            return [item for item in value]
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("JSON value must decode to a list")
                return [item for item in parsed]
            return [item.strip() for item in stripped.split(",") if item.strip()]
        raise TypeError("Value must be a list or JSON string")

    @property
    def project_root(self) -> Path:
        # src/companion/config.py -> parents[2] is root
        return Path(__file__).resolve().parents[2]

    @property
    def data_dir(self) -> Path:
        return self.project_root / "data"

    @property
    def sync_db_url(self) -> str:
        return self.db_url.replace("sqlite+aiosqlite:///", "sqlite:///", 1)

    @property
    def db_file_path(self) -> Path | None:
        prefix = "sqlite+aiosqlite:///"
        if self.db_url.startswith(prefix):
            return (self.project_root / self.db_url.removeprefix(prefix)).resolve()
        return None

    @property
    def normalized_allowed_roots(self) -> list[Path]:
        roots: list[Path] = []
        for root in self.allowed_roots:
            roots.append(Path(root).expanduser().resolve())
        return roots


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # Always start with defaults + ENV
    settings = Settings()
    
    # Load from settings.json if it exists at the project root
    json_path = settings.project_root / "settings.json"
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                json_text = _strip_json_comments(f.read())
                json_data = json.loads(json_text)
                for key, value in json_data.items():
                    if hasattr(settings, key):
                        setattr(settings, key, value)
            logger.info("Loaded configuration from %s", json_path)
        except Exception as exc:
            logger.warning("Failed to load settings.json: %s", exc)
            
    return settings
