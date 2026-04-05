from __future__ import annotations

import asyncio
import json
import logging

from companion.llm.prompts import get_reflection_prompt
from companion.orchestration.state_machine import RuntimeState
from companion.services.chat_service import ChatService

logger = logging.getLogger(__name__)


class ReflectionWorker:
    def __init__(self, chat_service: ChatService) -> None:
        self.chat_service = chat_service

    async def _stabilize_thread_landscape(self, orchestrator) -> None:
        active_threads = await orchestrator.database.list_threads(limit=20, statuses=("active",))
        if len(active_threads) <= 3:
            return

        seen_keys: dict[tuple[str, str | None], int] = {}
        for thread in active_threads:
            key = (thread.thread_type, thread.target_ref)
            if key in seen_keys and thread.target_ref:
                await orchestrator.database.merge_threads(
                    primary_thread_id=seen_keys[key],
                    secondary_thread_id=thread.id,
                    merge_note="Merged overlapping active threads during reflective stabilization.",
                )
                continue
            seen_keys[key] = thread.id

        active_threads = await orchestrator.database.list_threads(limit=20, statuses=("active",))
        if len(active_threads) <= 3:
            return

        overflow = sorted(active_threads, key=lambda item: (item.priority, item.updated_at))[:-3]
        for thread in overflow:
            await orchestrator.database.update_thread_status(
                thread.id,
                status="cooldown",
                last_action_summary="Cooled during reflective stabilization to keep attention coherent.",
            )

    async def run_forever(self, orchestrator, stop_event: asyncio.Event) -> None:
        await asyncio.sleep(5.0)

        while not stop_event.is_set():
            if orchestrator.background_paused or orchestrator.state != RuntimeState.IDLE:
                await asyncio.sleep(2.0)
                continue

            try:
                await self._stabilize_thread_landscape(orchestrator)
                active_threads = await orchestrator.database.list_active_threads(limit=5)
                recent_observations = await orchestrator.database.get_recent_observations(limit=8)
                self_model = await orchestrator.database.get_self_model()

                if not active_threads and len(recent_observations) < 2:
                    await asyncio.sleep(orchestrator.settings.consolidation_interval_seconds)
                    continue

                orchestrator.active_task = "reflecting"
                context = {
                    "active_threads": active_threads,
                    "recent_observations": recent_observations,
                    "self_model": self_model,
                }
                result = await self.chat_service.respond(
                    user_message=(
                        "Reflect on the recent inner life of the system and update threads or self-state if needed.\n\n"
                        f"{json.dumps(context, indent=2)}"
                    ),
                    system_prompt=get_reflection_prompt(orchestrator.settings.language),
                )
                logger.info("Reflection Worker completed with result: %s", result[:100] if result else "(no outward reply)")
            except Exception as exc:
                logger.exception("Reflection Worker turn failed")
                orchestrator.last_error = str(exc)
            finally:
                orchestrator.active_task = None

            await asyncio.sleep(orchestrator.settings.consolidation_interval_seconds)
