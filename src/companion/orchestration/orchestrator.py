from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime

from pydantic import BaseModel

from companion.config import Settings
from companion.llm.lmstudio_client import LMStudioClient
from companion.memory.repository import Database
from companion.orchestration.state_machine import RuntimeState
from companion.services.observation_service import ObservationService
from companion.services.chat_service import ChatService
from companion.services.outreach_service import OutreachDecision, OutreachService
from companion.tools.registry import ToolRegistry
from companion.workers.explorer import ExplorerWorker
from companion.workers.cognitive_worker import CognitiveWorker
from companion.workers.reflection_worker import ReflectionWorker

logger = logging.getLogger(__name__)


class StatusSnapshot(BaseModel):
    state: RuntimeState
    active_task: str | None = None
    queue_length: int = 0
    last_error: str | None = None
    last_observation_time: datetime | None = None
    last_consolidation_time: datetime | None = None
    background_paused: bool = False
    proactive_chat_enabled: bool = False
    proactive_muted: bool = False
    llm_ready: bool = False
    startup_in_progress: bool = False
    startup_error: str | None = None


class ChatResult(BaseModel):
    reply: str
    resumed_task_id: str | None = None
    state: RuntimeState
    memory_updates: int = 0


class Orchestrator:
    def __init__(
        self,
        *,
        settings: Settings,
        database: Database,
        llm_client: LMStudioClient,
        chat_service: ChatService,
        observation_service: ObservationService,
        outreach_service: OutreachService,
        tool_registry: ToolRegistry,
        skip_lmstudio_startup_checks: bool = False,
    ) -> None:
        self.settings = settings
        self.database = database
        self.llm_client = llm_client
        self.chat_service = chat_service
        self.observation_service = observation_service
        self.outreach_service = outreach_service
        self.tool_registry = tool_registry
        self.skip_lmstudio_startup_checks = skip_lmstudio_startup_checks

        self.state = RuntimeState.IDLE
        self.active_task: str | None = None
        self.background_paused = not settings.background_enabled
        self.last_error: str | None = None
        self.started = False
        self._chat_lock = asyncio.Lock()
        self._background_stop_event = asyncio.Event()
        self._background_tasks: list[asyncio.Task] = []
        self._startup_task: asyncio.Task | None = None
        self.llm_ready = False
        self.startup_error: str | None = None

    async def start(self, *, defer_llm_checks: bool = False) -> None:
        if self.started:
            return

        await self.database.init_models()
        self._background_stop_event = asyncio.Event()
        if self.settings.background_enabled:
            explorer_worker = ExplorerWorker(self.chat_service)
            cognitive_worker = CognitiveWorker(self.chat_service)
            reflection_worker = ReflectionWorker(self.chat_service)
            self._background_tasks.append(
                asyncio.create_task(explorer_worker.run_forever(self, self._background_stop_event))
            )
            self._background_tasks.append(
                asyncio.create_task(cognitive_worker.run_forever(self, self._background_stop_event))
            )
            self._background_tasks.append(
                asyncio.create_task(reflection_worker.run_forever(self, self._background_stop_event))
            )
        self.started = True
        self.state = RuntimeState.PAUSED if self.background_paused else RuntimeState.IDLE
        if self.skip_lmstudio_startup_checks:
            self.llm_ready = True
        elif defer_llm_checks:
            self._startup_task = asyncio.create_task(self._run_startup_checks())
        else:
            await self._run_startup_checks()
        logger.info("Orchestrator started")

    async def stop(self) -> None:
        if not self.started:
            return
        if self._startup_task is not None:
            self._startup_task.cancel()
            try:
                await asyncio.wait_for(self._startup_task, timeout=1.0)
            except (asyncio.CancelledError, TimeoutError):
                pass
            self._startup_task = None
        self._background_stop_event.set()
        for task in self._background_tasks:
            task.cancel()
        if self._background_tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*self._background_tasks, return_exceptions=True),
                    timeout=1.0,
                )
            except TimeoutError:
                logger.warning("Background tasks did not stop within timeout")
        self._background_tasks.clear()
        await self.llm_client.close()
        await self.database.close()
        self.started = False
        logger.info("Orchestrator stopped")

    async def _run_startup_checks(self) -> None:
        self.startup_error = None
        try:
            await self.llm_client.startup_checks()
        except Exception as exc:
            self.startup_error = str(exc)
            self.llm_ready = False
            logger.exception("LM Studio startup checks failed")
        else:
            self.llm_ready = True
            logger.info("LM Studio is ready")

    async def pause_background(self) -> None:
        self.background_paused = True
        if self.state != RuntimeState.RESPONDING:
            self.state = RuntimeState.PAUSED

    async def resume_background(self) -> None:
        self.background_paused = False
        if self.state != RuntimeState.RESPONDING:
            self.state = RuntimeState.IDLE

    async def mute_proactive(self) -> None:
        await self.database.set_proactive_muted(True)

    async def unmute_proactive(self) -> None:
        await self.database.set_proactive_muted(False)

    async def is_proactive_muted(self) -> bool:
        if not self.settings.proactive_chat_enabled:
            return True
        return await self.database.is_proactive_muted()

    async def maybe_send_proactive_message(
        self,
        *,
        content: str,
        trigger_type: str,
        reason: str,
        priority: int = 0,
        cooldown_bucket: str | None = None,
        metadata_json: dict | None = None,
        now: datetime | None = None,
    ) -> OutreachDecision:
        return await self.outreach_service.maybe_send_message(
            content=content,
            trigger_type=trigger_type,
            reason=reason,
            priority=priority,
            cooldown_bucket=cooldown_bucket,
            metadata_json=metadata_json,
            now=now,
        )

    async def handle_user_message(self, message: str) -> ChatResult:
        if self._chat_lock.locked():
            raise RuntimeError("A chat response is already in progress")

        if self._startup_task is not None and not self._startup_task.done():
            logger.info("Waiting for LM Studio startup to complete...")
            try:
                await asyncio.wait_for(self._startup_task, timeout=30.0)
            except TimeoutError:
                raise RuntimeError("LM Studio startup timed out.")

        if self.startup_error:
            raise RuntimeError(f"LM Studio startup failed: {self.startup_error}")
        if not self.llm_ready:
            raise RuntimeError("LM Studio is not ready yet.")

        async with self._chat_lock:
            resumed_task_id: str | None = None
            previous_state = self.state
            self.state = RuntimeState.RESPONDING
            session_id = uuid.uuid4().hex

            try:
                reply = await self.chat_service.respond(message)
                await self.database.record_chat_turn(
                    session_id=session_id,
                    user_message=message,
                    assistant_reply=reply,
                )

                if previous_state == RuntimeState.PAUSED and not self.background_paused:
                    resumed_task_id = self.active_task
                self.state = RuntimeState.PAUSED if self.background_paused else RuntimeState.IDLE
                self.last_error = None
                return ChatResult(
                    reply=reply,
                    resumed_task_id=resumed_task_id,
                    state=self.state,
                    memory_updates=1,
                )
            except Exception as exc:
                self.last_error = str(exc)
                self.state = RuntimeState.ERROR
                logger.exception("Chat handling failed")
                raise

    async def status_snapshot(self) -> StatusSnapshot:
        queue_length = await self.database.queue_length()
        last_observation_time = await self.database.get_latest_episode_time("file_observation")
        last_consolidation_time = await self.database.get_latest_episode_time("reflection")
        proactive_muted = await self.is_proactive_muted()
        return StatusSnapshot(
            state=self.state,
            active_task=self.active_task,
            queue_length=queue_length,
            last_error=self.last_error,
            last_observation_time=last_observation_time,
            last_consolidation_time=last_consolidation_time,
            background_paused=self.background_paused,
            proactive_chat_enabled=self.settings.proactive_chat_enabled,
            proactive_muted=proactive_muted,
            llm_ready=self.llm_ready,
            startup_in_progress=self._startup_task is not None and not self._startup_task.done(),
            startup_error=self.startup_error,
        )
