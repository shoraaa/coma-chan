import asyncio
from pathlib import Path

from companion.config import Settings
from companion.memory.repository import Database


def _build_settings(tmp_path: Path) -> Settings:
    return Settings(
        db_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        allowed_roots=[str(tmp_path)],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )


def test_outbound_inbox_and_ack_flow(tmp_path: Path) -> None:
    database = Database(_build_settings(tmp_path))
    asyncio.run(database.init_models())

    outbound_id = asyncio.run(
        database.create_outbound_message(
            content="I found a useful note.",
            trigger_type="discovery",
            priority=3,
            reason="Relevant to the active project.",
        )
    )
    inbox = asyncio.run(database.list_inbox())
    assert len(inbox) == 1
    assert inbox[0]["id"] == outbound_id
    assert inbox[0]["status"] == "delivered"

    acknowledged = asyncio.run(database.acknowledge_outbound_messages([outbound_id]))
    assert acknowledged == 1
    assert asyncio.run(database.list_inbox()) == []

    asyncio.run(database.close())


def test_proactive_mute_setting_round_trip(tmp_path: Path) -> None:
    database = Database(_build_settings(tmp_path))
    asyncio.run(database.init_models())

    assert asyncio.run(database.is_proactive_muted()) is False
    asyncio.run(database.set_proactive_muted(True))
    assert asyncio.run(database.is_proactive_muted()) is True
    asyncio.run(database.set_proactive_muted(False))
    assert asyncio.run(database.is_proactive_muted()) is False

    asyncio.run(database.close())


def test_threads_and_self_model_round_trip(tmp_path: Path) -> None:
    database = Database(_build_settings(tmp_path))
    asyncio.run(database.init_models())

    thread_id = asyncio.run(
        database.create_or_update_thread(
            title="Understand the repository",
            thread_type="curiosity",
            goal="Build a mental map of the current codebase.",
            priority=4,
            why_it_matters="She keeps returning to this project.",
            target_ref=str(tmp_path),
        )
    )
    active_threads = asyncio.run(database.list_active_threads())
    assert len(active_threads) == 1
    assert active_threads[0]["id"] == thread_id
    assert active_threads[0]["title"] == "Understand the repository"

    asyncio.run(
        database.update_thread_status(
            thread_id,
            status="cooldown",
            last_action_summary="Inspected the top-level project layout.",
        )
    )
    assert asyncio.run(database.list_active_threads()) == []

    self_model = asyncio.run(database.get_self_model())
    assert self_model["name"] == "Airi"
    updated = asyncio.run(
        database.update_self_model(
            {
                "active_interests": ["codebase structure", "user research"],
                "last_reflection": "The project feels important and unfinished.",
            }
        )
    )
    assert "codebase structure" in updated["active_interests"]
    assert updated["last_reflection"] == "The project feels important and unfinished."

    asyncio.run(database.close())
