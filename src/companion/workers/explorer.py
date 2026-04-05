from __future__ import annotations

import asyncio
import logging

from companion.llm.prompts import get_system_task_prompt
from companion.orchestration.state_machine import RuntimeState
from companion.services.chat_service import ChatService

logger = logging.getLogger(__name__)


class ExplorerWorker:
    def __init__(self, chat_service: ChatService) -> None:
        self.chat_service = chat_service

    def _decide_thread_outcome(self, result: str, task_context: dict | None) -> tuple[str, bool]:
        text = (result or "").strip().lower()
        thread_type = str((task_context or {}).get("thread_type", "")).lower()

        blocked_markers = (
            "need the user",
            "need user",
            "waiting for user",
            "blocked on user",
            "ask the user",
            "need clarification",
        )
        if any(marker in text for marker in blocked_markers):
            return "blocked", True

        completed_markers = (
            "completed",
            "done",
            "finished",
            "resolved",
            "synthesized",
        )
        if thread_type in {"reflection", "relationship", "world_model"} and text:
            logger.info("Explorer: Marking %s thread as completed based on result.", thread_type)
            return "completed", False
        
        # Curiosity threads should stay active longer unless explicitly finished
        if any(marker in text for marker in completed_markers):
            logger.info("Explorer: Task completion marker detected.")
            return "completed", False

        logger.debug("Explorer: Task cycle done, thread enters cooldown.")
        return "cooldown", False

    async def run_forever(self, orchestrator, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            if orchestrator.background_paused or orchestrator.state != RuntimeState.IDLE:
                await asyncio.sleep(1.0)
                continue

            task = await orchestrator.database.get_next_runnable_task()
            if not task:
                active_threads = await orchestrator.database.list_active_threads(limit=1)
                if active_threads:
                    thread = active_threads[0]
                    task_id = await orchestrator.database.ensure_task(
                        title=f"Advance thread: {thread['title']}",
                        task_type="thread",
                        goal=str(thread["goal"]),
                        origin="curiosity" if thread["origin"] == "self" else str(thread["origin"]),
                        priority=int(thread["priority"]),
                        context_json={
                            "thread_id": thread["id"],
                            "thread_type": thread["thread_type"],
                            "why_it_matters": thread["why_it_matters"],
                            "target_ref": thread["target_ref"],
                            "last_action_summary": thread["last_action_summary"],
                        },
                    )
                    if task_id:
                        logger.info("Explorer queued task for active thread: %s", thread["title"])
                        continue
                logger.debug("Explorer: No runnable tasks and no active threads, idling...")
                await asyncio.sleep(5.0)
                continue

            logger.info("Explorer starting task: %s", task.title)
            orchestrator.state = RuntimeState.EXPLORING
            orchestrator.active_task = task.title
            
            try:
                await orchestrator.database.update_task_status(task.id, "running")
                
                # We build a task-specific prompt for the model
                task_message = f"Task: {task.title}\nGoal: {task.goal}\nContext: {task.context_json}"
                
                # Model decides what tools to call through ChatService.respond
                # ChatService already handles the tool-calling loop and printing thoughts.
                result = await self.chat_service.respond(
                    user_message=task_message,
                    system_prompt=get_system_task_prompt(orchestrator.settings.language),
                )
                
                logger.info("Explorer task completed: %s. Result: %s", task.title, result[:100])
                
                await orchestrator.database.create_episode(
                    episode_type="task_completion",
                    summary=f"Completed task: {task.title}. Result: {result[:200]}",
                    source_type="internal",
                    source_ref=str(task.id),
                    salience_score=0.7,
                    confidence_score=1.0,
                    metadata_json={"task_id": task.id, "result": result},
                )
                await orchestrator.database.update_task_status(task.id, "done")
                thread_id = task.context_json.get("thread_id") if task.context_json else None
                if thread_id is not None:
                    next_status, blocked_on_user = self._decide_thread_outcome(
                        result,
                        task.context_json or {},
                    )
                    await orchestrator.database.update_thread_status(
                        int(thread_id),
                        status=next_status,
                        last_action_summary=result[:240] if result else f"Advanced via task '{task.title}'.",
                        blocked_on_user=blocked_on_user,
                    )
                
            except Exception as exc:
                logger.exception("Explorer task failed: %s", task.title)
                await orchestrator.database.update_task_status(task.id, "failed")
                thread_id = task.context_json.get("thread_id") if task.context_json else None
                if thread_id is not None:
                    await orchestrator.database.update_thread_status(
                        int(thread_id),
                        status="blocked",
                        last_action_summary=f"Task failed: {exc}",
                        blocked_on_user=False,
                    )
                orchestrator.last_error = str(exc)
            finally:
                orchestrator.active_task = None
                if not orchestrator.background_paused:
                    orchestrator.state = RuntimeState.IDLE
                
            await asyncio.sleep(1.0)
