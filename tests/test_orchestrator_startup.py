from __future__ import annotations

import asyncio
from pathlib import Path

from companion.bootstrap import build_runtime
from companion.config import Settings


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        allowed_roots=[str(tmp_path)],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )


def test_orchestrator_can_defer_llm_startup_checks(tmp_path: Path) -> None:
    orchestrator = build_runtime(
        settings=_settings(tmp_path),
        skip_lmstudio_startup_checks=False,
    )

    async def runner() -> None:
        await orchestrator.start(defer_llm_checks=True)
        snapshot = await orchestrator.status_snapshot()
        assert snapshot.startup_in_progress is True or snapshot.llm_ready is False
        await orchestrator.stop()

    asyncio.run(runner())
