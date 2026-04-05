from __future__ import annotations

import asyncio
from pathlib import Path

from companion.cli.chat import _format_activity_summary
from companion.config import Settings
from companion.memory.repository import Database


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        allowed_roots=[str(tmp_path)],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )


def test_activity_summary_reports_counts_and_latest_items(tmp_path: Path) -> None:
    database = Database(_settings(tmp_path))
    asyncio.run(database.init_models())
    asyncio.run(
        database.record_chat_turn(
            session_id="s1",
            user_message="What are you doing?",
            assistant_reply="Scanning files.",
        )
    )
    asyncio.run(
        database.create_episode(
            episode_type="file_observation",
            summary="Observed file change: note.md",
            source_type="file",
            source_ref=str(tmp_path / "note.md"),
            salience_score=0.5,
            confidence_score=1.0,
            metadata_json={},
        )
    )
    asyncio.run(
        database.ensure_task(
            title="Inspect changed file: note.md",
            task_type="observe",
            goal="Inspect recent changes in note.md",
        )
    )

    summary = asyncio.run(database.get_activity_summary())
    rendered = _format_activity_summary(summary, "OBSERVING", "directory_observer")
    assert summary["episode_count"] >= 2
    assert "docs=0" in rendered
    assert "open_tasks=1" in rendered
    assert "latest_observation=Observed file change: note.md" in rendered
    assert "next_task=Inspect changed file: note.md" in rendered

    asyncio.run(database.close())
