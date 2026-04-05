from pathlib import Path

import pytest

from companion.config import Settings
from companion.tools.web_tools import WebSafetyError, WebTools


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        allowed_roots=[str(tmp_path)],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )


def test_web_tools_blocks_localhost_targets(tmp_path: Path) -> None:
    tools = WebTools(_settings(tmp_path))
    with pytest.raises(WebSafetyError):
        tools._validate_url("http://127.0.0.1:8000")
