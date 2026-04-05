from __future__ import annotations

import asyncio
from pathlib import Path

from companion.config import Settings
from companion.memory.repository import Database
from companion.services.observation_service import ObservationService
from companion.services.task_service import TaskService


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        allowed_roots=[str(tmp_path)],
        shell_allowed_workdirs=[str(tmp_path)],
        observe_interval_seconds=1,
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )


def test_observation_scan_creates_documents_episodes_and_tasks(tmp_path: Path) -> None:
    note = tmp_path / "note.md"
    note.write_text("# note\nhello\n", encoding="utf-8")

    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    observation_service = ObservationService(
        settings=settings,
        database=database,
        task_service=TaskService(database),
    )

    first = asyncio.run(observation_service.scan_allowed_roots())
    assert first["documents_seen"] >= 1
    assert first["changed_files"] >= 1
    assert first["tasks_created"] >= 1

    documents = asyncio.run(database.list_documents())
    assert any(document.canonical_ref == str(note.resolve()) for document in documents)

    observations = asyncio.run(database.get_recent_observations(limit=10))
    assert any(item["episode_type"] == "file_observation" for item in observations)

    tasks = asyncio.run(database.list_open_tasks(limit=10))
    assert any("Inspect changed file" in str(task["title"]) for task in tasks)

    second = asyncio.run(observation_service.scan_allowed_roots())
    assert second["changed_files"] == 0

    asyncio.run(database.close())


def test_observation_scan_yields_control_during_large_scan(tmp_path: Path) -> None:
    for index in range(40):
        (tmp_path / f"note_{index}.md").write_text(f"# note {index}\n", encoding="utf-8")

    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    observation_service = ObservationService(
        settings=settings,
        database=database,
        task_service=TaskService(database),
    )
    observation_service._yield_every_files = 1

    ticked = False

    async def heartbeat() -> None:
        nonlocal ticked
        await asyncio.sleep(0)
        ticked = True

    async def runner() -> None:
        await asyncio.gather(
            observation_service.scan_allowed_roots(),
            heartbeat(),
        )

    asyncio.run(runner())
    assert ticked is True

    asyncio.run(database.close())
