from __future__ import annotations

import asyncio
from pathlib import Path

from companion.config import Settings
from companion.memory.repository import Database
from companion.tools.memory_tools import MemoryTools


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        allowed_roots=[str(tmp_path)],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )


def test_memory_tools_lookup_and_working_note(tmp_path: Path) -> None:
    database = Database(_settings(tmp_path))
    asyncio.run(database.init_models())
    asyncio.run(
        database.record_chat_turn(
            session_id="session-1",
            user_message="Tell me about memory retrieval.",
            assistant_reply="Memory retrieval is still basic.",
        )
    )

    tools = MemoryTools(database)
    matches = asyncio.run(tools.lookup_memory("retrieval", limit=5))
    assert matches
    assert "retrieval" in matches[0]["content"].lower()

    note_result = asyncio.run(tools.write_working_note("Need better retrieval ranking."))
    assert note_result["episode_id"] > 0

    observations = asyncio.run(tools.get_recent_observations(limit=5))
    assert observations

    asyncio.run(database.close())


def test_memory_tools_threads_self_model_and_reflection(tmp_path: Path) -> None:
    database = Database(_settings(tmp_path))
    asyncio.run(database.init_models())
    tools = MemoryTools(database)

    thread_result = asyncio.run(
        tools.create_or_update_thread(
            title="Follow the repository structure",
            thread_type="curiosity",
            goal="Understand the top-level repository structure.",
            priority=4,
            why_it_matters="This looks like an active project.",
            target_ref=str(tmp_path),
        )
    )
    assert thread_result["thread_id"] > 0

    active_threads = asyncio.run(tools.lookup_active_threads(limit=10))
    assert len(active_threads) == 1
    assert active_threads[0]["title"] == "Follow the repository structure"

    self_model = asyncio.run(tools.get_self_model())
    assert self_model["name"] == "Airi"

    reflection_result = asyncio.run(
        tools.write_reflection(
            "I keep circling back to the repository layout; it feels like the main thread right now.",
            thread_id=int(thread_result["thread_id"]),
        )
    )
    assert reflection_result["episode_id"] > 0

    updated_self_model = asyncio.run(tools.get_self_model())
    assert "repository layout" in str(updated_self_model["last_reflection"])

    status_result = asyncio.run(
        tools.set_thread_status(
            thread_id=int(thread_result["thread_id"]),
            status="blocked",
            last_action_summary="Need a clearer entry point for this thread.",
            blocked_on_user=True,
        )
    )
    assert status_result["status"] == "blocked"
    assert asyncio.run(tools.lookup_active_threads(limit=10)) == []

    first_id = int(thread_result["thread_id"])
    second_result = asyncio.run(
        tools.create_or_update_thread(
            title="Follow the repository structure again",
            thread_type="curiosity",
            goal="Understand the top-level repository structure in more detail.",
            priority=2,
            target_ref=str(tmp_path),
        )
    )
    second_id = int(second_result["thread_id"])
    priority_result = asyncio.run(
        tools.update_thread_priority(
            thread_id=second_id,
            priority=9,
            last_action_summary="This thread feels more central now.",
        )
    )
    assert priority_result["priority"] == 9

    merge_result = asyncio.run(
        tools.merge_threads(
            primary_thread_id=second_id,
            secondary_thread_id=first_id,
            merge_note="They are the same curiosity with different wording.",
        )
    )
    assert merge_result["status"] == "merged"

    asyncio.run(database.close())
