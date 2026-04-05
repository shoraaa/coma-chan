from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from companion.config import Settings
from companion.memory.repository import Database


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        allowed_roots=[str(tmp_path)],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )


def test_init_models_migrates_legacy_messages_table(tmp_path: Path) -> None:
    db_path = tmp_path / "app.db"
    connection = sqlite3.connect(db_path)
    connection.execute(
        """
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id VARCHAR(255) NOT NULL,
            role VARCHAR(32) NOT NULL,
            content TEXT NOT NULL,
            created_at DATETIME NOT NULL,
            metadata_json JSON NOT NULL
        )
        """
    )
    connection.commit()
    connection.close()

    database = Database(_settings(tmp_path))
    asyncio.run(database.init_models())

    connection = sqlite3.connect(db_path)
    columns = {row[1] for row in connection.execute("pragma table_info(messages)")}
    connection.close()

    assert "direction" in columns
    assert "initiated_by" in columns

    asyncio.run(database.close())
