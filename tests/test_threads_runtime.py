from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from companion.config import Settings
from companion.memory.repository import Database
from companion.orchestration.state_machine import RuntimeState
from companion.workers.cognitive_worker import CognitiveWorker
from companion.workers.explorer import ExplorerWorker
from companion.workers.reflection_worker import ReflectionWorker


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        allowed_roots=[str(tmp_path)],
        curiosity_interval_seconds=1,
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )


class FakeChatService:
    def __init__(self, stop_event: asyncio.Event, reply: str = "") -> None:
        self._stop_event = stop_event
        self.reply = reply
        self.messages: list[str] = []

    async def respond(self, user_message: str, system_prompt: str | None = None) -> str:
        self.messages.append(user_message)
        self._stop_event.set()
        return self.reply


def test_cognitive_worker_seeds_initial_thread(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event)
    worker = CognitiveWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        chat_service=chat_service,
        active_task=None,
        last_error=None,
    )

    async def runner() -> None:
        await asyncio.wait_for(worker.run_forever(orchestrator, stop_event), timeout=4.0)

    try:
        asyncio.run(runner())
    except TimeoutError:
        pass

    active_threads = asyncio.run(database.list_active_threads())
    assert len(active_threads) == 1
    assert active_threads[0]["title"] == "Airi's Initial Research"

    asyncio.run(database.close())


def test_explorer_worker_advances_active_thread(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    thread_id = asyncio.run(
        database.create_or_update_thread(
            title="Understand the repository",
            thread_type="curiosity",
            goal="Build a better mental map of the repository.",
            priority=5,
            origin="self",
            target_ref=str(tmp_path),
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event, reply="Mapped the top-level repository.")
    worker = ExplorerWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        active_task=None,
        last_error=None,
    )

    async def runner() -> None:
        await asyncio.wait_for(worker.run_forever(orchestrator, stop_event), timeout=3.0)

    try:
        asyncio.run(runner())
    except TimeoutError:
        pass

    tasks = asyncio.run(database.list_open_tasks(limit=10))
    assert tasks == []
    threads = asyncio.run(database.list_threads(limit=10))
    thread = next(item for item in threads if item.id == thread_id)
    assert thread.status == "cooldown"
    assert "Mapped the top-level repository." in str(thread.last_action_summary)

    asyncio.run(database.close())


def test_explorer_worker_marks_thread_blocked_on_user_when_result_requires_user(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    thread_id = asyncio.run(
        database.create_or_update_thread(
            title="Clarify user preference",
            thread_type="relationship",
            goal="Understand what kind of interface the user wants.",
            priority=5,
            origin="self",
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(
        stop_event,
        reply="Need the user to clarify which interface direction they prefer.",
    )
    worker = ExplorerWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        active_task=None,
        last_error=None,
    )

    async def runner() -> None:
        await asyncio.wait_for(worker.run_forever(orchestrator, stop_event), timeout=3.0)

    try:
        asyncio.run(runner())
    except TimeoutError:
        pass

    threads = asyncio.run(database.list_threads(limit=10))
    thread = next(item for item in threads if item.id == thread_id)
    assert thread.status == "blocked"
    assert thread.blocked_on_user is True

    asyncio.run(database.close())


def test_explorer_worker_completes_reflection_thread_on_meaningful_result(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    thread_id = asyncio.run(
        database.create_or_update_thread(
            title="Reflect on recurring themes",
            thread_type="reflection",
            goal="Synthesize the recurring themes in recent activity.",
            priority=4,
            origin="self",
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(
        stop_event,
        reply="Synthesized the recurring themes around the repository and the user's active work.",
    )
    worker = ExplorerWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        active_task=None,
        last_error=None,
    )

    async def runner() -> None:
        await asyncio.wait_for(worker.run_forever(orchestrator, stop_event), timeout=3.0)

    try:
        asyncio.run(runner())
    except TimeoutError:
        pass

    threads = asyncio.run(database.list_threads(limit=10))
    thread = next(item for item in threads if item.id == thread_id)
    assert thread.status == "completed"
    assert thread.blocked_on_user is False

    asyncio.run(database.close())


def test_cognitive_worker_reactivates_cooldown_thread_and_refreshes_self_model(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    thread_id = asyncio.run(
        database.create_or_update_thread(
            title="Return to the research notes",
            thread_type="reflection",
            goal="Revisit the unfinished research notes thread.",
            status="cooldown",
            priority=6,
            origin="self",
            last_action_summary="Paused after an earlier pass.",
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event)
    worker = CognitiveWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        chat_service=chat_service,
        active_task=None,
        last_error=None,
    )

    active_threads = asyncio.run(worker._maintain_threads(orchestrator))
    self_model = asyncio.run(worker._refresh_self_model(orchestrator, active_threads))

    assert active_threads[0]["id"] == thread_id
    assert "Return to the research notes" in self_model["active_interests"]
    assert "curious" in self_model["current_modes"]

    asyncio.run(database.close())


def test_cognitive_worker_spawns_curiosity_from_recent_observation(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    episode_id = asyncio.run(
        database.create_episode(
            episode_type="file_change_detected",
            summary="Detected change in notes/idea.md",
            source_type="file",
            source_ref=str(tmp_path / "notes" / "idea.md"),
            salience_score=0.4,
            confidence_score=1.0,
            metadata_json={},
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event)
    worker = CognitiveWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        chat_service=chat_service,
        active_task=None,
        last_error=None,
    )

    asyncio.run(worker._spawn_curiosity_from_recent_observations(orchestrator))

    active_threads = asyncio.run(database.list_active_threads(limit=10))
    assert len(active_threads) == 1
    assert "Detected change in notes/idea.md" in str(active_threads[0]["title"])

    asyncio.run(database.close())


def test_cognitive_worker_spawns_relationship_thread_from_recent_chat(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    asyncio.run(
        database.record_chat_turn(
            session_id="session-1",
            user_message="I want something that feels less like a tool and more like a living companion.",
            assistant_reply="I understand.",
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event)
    worker = CognitiveWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        chat_service=chat_service,
        active_task=None,
        last_error=None,
    )

    asyncio.run(worker._spawn_relationship_thread_from_recent_chat(orchestrator))

    active_threads = asyncio.run(database.list_active_threads(limit=10))
    assert any(thread["thread_type"] == "relationship" for thread in active_threads)

    asyncio.run(database.close())


def test_cognitive_worker_spawns_world_model_thread_from_repeated_observations(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    asyncio.run(
        database.create_episode(
            episode_type="file_change_detected",
            summary="Detected change in repo/src/app.py",
            source_type="file",
            source_ref=str(tmp_path / "repo" / "src" / "app.py"),
            salience_score=0.4,
            confidence_score=1.0,
            metadata_json={},
        )
    )
    asyncio.run(
        database.create_episode(
            episode_type="file_observation",
            summary="Observed repository structure around repo/src",
            source_type="file",
            source_ref=str(tmp_path / "repo" / "src"),
            salience_score=0.4,
            confidence_score=1.0,
            metadata_json={},
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event)
    worker = CognitiveWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        chat_service=chat_service,
        active_task=None,
        last_error=None,
    )

    asyncio.run(worker._spawn_world_model_thread_from_observations(orchestrator))

    active_threads = asyncio.run(database.list_active_threads(limit=10))
    assert any(thread["thread_type"] == "world_model" for thread in active_threads)

    asyncio.run(database.close())


def test_cognitive_worker_spawns_research_thread_from_web_observation(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    asyncio.run(
        database.create_episode(
            episode_type="web_observation",
            summary="Read an article about local-first AI companions.",
            source_type="web",
            source_ref="https://example.com/local-first-ai",
            salience_score=0.5,
            confidence_score=1.0,
            metadata_json={},
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event)
    worker = CognitiveWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        chat_service=chat_service,
        active_task=None,
        last_error=None,
    )

    asyncio.run(worker._spawn_research_thread_from_observations(orchestrator))

    active_threads = asyncio.run(database.list_active_threads(limit=10))
    assert any(thread["thread_type"] == "research" for thread in active_threads)

    asyncio.run(database.close())


def test_reflection_worker_runs_reflective_turn(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    asyncio.run(
        database.create_or_update_thread(
            title="Reflect on the repository",
            thread_type="reflection",
            goal="Clarify why the repository keeps pulling Airi's attention.",
            priority=4,
            origin="self",
        )
    )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event, reply="")
    worker = ReflectionWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        chat_service=chat_service,
        active_task=None,
        last_error=None,
    )

    async def runner() -> None:
        await asyncio.wait_for(worker.run_forever(orchestrator, stop_event), timeout=7.0)

    try:
        asyncio.run(runner())
    except TimeoutError:
        pass

    assert any("Reflect on the recent inner life of the system" in message for message in chat_service.messages)

    asyncio.run(database.close())


def test_reflection_worker_stabilizes_overflow_threads(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    for index in range(5):
        asyncio.run(
            database.create_or_update_thread(
                title=f"Repository thread {index}",
                thread_type="curiosity",
                goal=f"Understand repository slice {index}.",
                priority=index,
                origin="self",
                target_ref=str(tmp_path / "repo"),
            )
        )

    stop_event = asyncio.Event()
    chat_service = FakeChatService(stop_event, reply="")
    worker = ReflectionWorker(chat_service)
    orchestrator = SimpleNamespace(
        background_paused=False,
        state=RuntimeState.IDLE,
        database=database,
        settings=settings,
        chat_service=chat_service,
        active_task=None,
        last_error=None,
    )

    asyncio.run(worker._stabilize_thread_landscape(orchestrator))

    active_threads = asyncio.run(database.list_active_threads(limit=10))
    all_threads = asyncio.run(database.list_threads(limit=10))
    assert len(active_threads) <= 4
    assert any(thread.status == "abandoned" for thread in all_threads)

    asyncio.run(database.close())
