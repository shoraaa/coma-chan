from __future__ import annotations

import asyncio
import json
import logging

from companion.llm.prompts import get_cognitive_step_prompt
from companion.orchestration.state_machine import RuntimeState
from companion.services.chat_service import ChatService

logger = logging.getLogger(__name__)


class CognitiveWorker:
    def __init__(self, chat_service: ChatService) -> None:
        self.chat_service = chat_service

    async def _maintain_threads(self, orchestrator) -> list[dict[str, object]]:
        active_threads = await orchestrator.database.list_active_threads(limit=orchestrator.settings.max_active_threads)
        if active_threads:
            return active_threads

        reactivatable = await orchestrator.database.get_next_reactivatable_thread()
        if reactivatable is not None:
            await orchestrator.database.update_thread_status(
                reactivatable.id,
                status="active",
                last_action_summary=(
                    reactivatable.last_action_summary or "Reactivated after a period of rest."
                ),
            )
            return await orchestrator.database.list_active_threads(limit=5)

        allowed_roots = [str(r) for r in orchestrator.settings.normalized_allowed_roots]
        seed_root = allowed_roots[0] if allowed_roots else "/mnt/Data"
        seed_goal = "Understand Goshujin-sama's interests and build a helpful knowledge graph of their world."
        await orchestrator.database.create_or_update_thread(
            title="Airi's Initial Research",
            thread_type="curiosity",
            goal=seed_goal,
            priority=3,
            origin="self",
            why_it_matters=(
                "Airi should have at least one living line of attention instead of falling into empty idling."
            ),
            target_ref=seed_root,
            last_action_summary="Seeded as the initial self-directed research thread.",
            context_json={
                "target_root": seed_root,
                "seeded_by": "cognitive_worker",
            },
        )
        return await orchestrator.database.list_active_threads(limit=5)

    async def _spawn_curiosity_from_recent_observations(self, orchestrator) -> None:
        active_threads = await orchestrator.database.list_active_threads(limit=orchestrator.settings.max_active_threads)
        if len(active_threads) >= orchestrator.settings.max_active_threads:
            return

        recent_episodes = await orchestrator.database.get_recent_episodes(limit=10)
        for episode in recent_episodes:
            if episode.episode_type not in {"file_change_detected", "file_observation", "web_observation"}:
                continue
            goal = f"Understand the significance of this observation: {episode.summary}"
            thread_id = await orchestrator.database.create_or_update_thread(
                title=f"Follow up: {episode.summary[:80]}",
                thread_type="curiosity",
                goal=goal,
                priority=2,
                origin="observation",
                why_it_matters="A fresh observation may reveal a meaningful thread worth revisiting.",
                target_ref=episode.source_ref,
                last_action_summary="Derived from a recent observation.",
                context_json={
                    "episode_id": episode.id,
                    "episode_type": episode.episode_type,
                    "summary": episode.summary,
                    "source_ref": episode.source_ref,
                },
            )
            if thread_id:
                break

    async def _spawn_relationship_thread_from_recent_chat(self, orchestrator) -> None:
        active_threads = await orchestrator.database.list_active_threads(limit=10)
        if any(str(thread["thread_type"]) == "relationship" for thread in active_threads):
            return

        recent_episodes = await orchestrator.database.get_recent_episodes(limit=12)
        for episode in recent_episodes:
            if episode.episode_type != "chat":
                continue
            user_message = str((episode.metadata_json or {}).get("user_message", "")).strip()
            if len(user_message) < 20:
                continue
            await orchestrator.database.create_or_update_thread(
                title=f"Relationship context: {user_message[:60]}",
                thread_type="relationship",
                goal=f"Maintain awareness of Goshujin-sama's past interaction: {user_message}",
                priority=2,
                origin="memory",
                why_it_matters="Relationship continuity depends on remembering the user's past messages without necessarily re-executing them.",
                last_action_summary="Logged archival relationship context.",
                context_json={
                    "episode_id": episode.id,
                    "user_message": user_message,
                },
            )
            break

    async def _spawn_world_model_thread_from_observations(self, orchestrator) -> None:
        active_threads = await orchestrator.database.list_active_threads(limit=orchestrator.settings.max_active_threads)
        if len(active_threads) >= orchestrator.settings.max_active_threads:
            return
        if any(str(thread["thread_type"]) == "world_model" for thread in active_threads):
            return

        recent_episodes = await orchestrator.database.get_recent_episodes(limit=12)
        observation_summaries = [
            episode.summary
            for episode in recent_episodes
            if episode.episode_type in {"file_change_detected", "file_observation"}
        ]
        if len(observation_summaries) < 2:
            return

        await orchestrator.database.create_or_update_thread(
            title="Refine the machine-world map",
            thread_type="world_model",
            goal="Synthesize recent local observations into a clearer mental map of the machine world.",
            priority=3,
            origin="observation",
            why_it_matters="Airi should develop an internal model of the machine, not only isolated file curiosities.",
            last_action_summary="Spawned from repeated local observations.",
            context_json={
                "observation_summaries": observation_summaries[:5],
            },
        )

    async def _spawn_research_thread_from_observations(self, orchestrator) -> None:
        active_threads = await orchestrator.database.list_active_threads(limit=orchestrator.settings.max_active_threads)
        if len(active_threads) >= orchestrator.settings.max_active_threads:
            return
        if any(str(thread["thread_type"]) == "research" for thread in active_threads):
            return

        recent_episodes = await orchestrator.database.get_recent_episodes(limit=12)
        for episode in recent_episodes:
            if episode.episode_type != "web_observation":
                continue
            await orchestrator.database.create_or_update_thread(
                title=f"Research follow-up: {episode.summary[:60]}",
                thread_type="research",
                goal=f"Deepen the research context around: {episode.summary}",
                priority=3,
                origin="web",
                why_it_matters="Some questions deserve sustained web-grounded attention, not one-off searching.",
                target_ref=episode.source_ref,
                last_action_summary="Spawned from a recent web observation.",
                context_json={
                    "episode_id": episode.id,
                    "summary": episode.summary,
                    "source_ref": episode.source_ref,
                },
            )
            break

    async def _refresh_self_model(self, orchestrator, active_threads: list[dict[str, object]]) -> dict[str, object]:
        active_interests = [str(thread["title"]) for thread in active_threads[:3]]
        current_modes = ["curious"] if active_threads else ["resting", "reflective"]
        patch = {
            "current_modes": current_modes,
            "active_interests": active_interests,
            "last_reflection": (
                "Airi is currently drawn toward "
                + (", ".join(active_interests) if active_interests else "quiet observation")
                + "."
            ),
        }
        return await orchestrator.database.update_self_model(patch)

    async def run_forever(self, orchestrator, stop_event: asyncio.Event) -> None:
        # Start immediately
        while not stop_event.is_set():
            if orchestrator.background_paused or orchestrator.state != RuntimeState.IDLE:
                await asyncio.sleep(2.0)
                continue

            # If there are already active tasks, let Explorer handle them first
            queue_len = await orchestrator.database.queue_length()
            if queue_len > 0:
                await asyncio.sleep(5.0)
                continue

            # Check if we have too many active threads
            active_threads = await orchestrator.database.list_active_threads(limit=orchestrator.settings.max_active_threads + 1)
            if len(active_threads) >= orchestrator.settings.max_active_threads:
                logger.debug("Cognitive Worker: Max active threads reached (%d), skipping turn.", len(active_threads))
                await asyncio.sleep(orchestrator.settings.curiosity_interval_seconds)
                continue

            logger.info("Cognitive Worker: Deciding next action...")
            
            try:
                recent_episodes = await orchestrator.database.get_recent_observations(limit=5)
                open_tasks = await orchestrator.database.list_open_tasks(limit=5)
                active_threads = await self._maintain_threads(orchestrator)
                await self._spawn_curiosity_from_recent_observations(orchestrator)
                await self._spawn_relationship_thread_from_recent_chat(orchestrator)
                await self._spawn_world_model_thread_from_observations(orchestrator)
                await self._spawn_research_thread_from_observations(orchestrator)
                active_threads = await orchestrator.database.list_active_threads(limit=5)
                self_model = await self._refresh_self_model(orchestrator, active_threads)
                recent_outbound = await orchestrator.database.list_inbox(
                    limit=5,
                    include_acknowledged=True,
                )
                allowed_roots = [str(r) for r in orchestrator.settings.normalized_allowed_roots]
                
                context = {
                    "ARCHIVAL_LOGS_FOR_AWARENESS_ONLY": [
                        {
                            "type": e.episode_type,
                            "summary": e.summary,
                            "created_at": e.created_at.isoformat(),
                        }
                        for e in recent_episodes
                        if e.episode_type in {"chat", "file_change_detected", "file_observation", "web_observation"}
                    ],
                    "open_tasks": open_tasks,
                    "active_threads": active_threads,
                    "self_model": self_model,
                    "recent_outbound_messages": [
                        {
                            "content": item["content"],
                            "reason": item["reason"],
                            "delivered_at": item["delivered_at"],
                        }
                        for item in recent_outbound
                    ],
                    "allowed_roots": allowed_roots,
                    "repeat_avoidance_rules": [
                        "Do not use <idle> unless you have genuinely exhausted all productive curiosity for this turn.",
                        "Do not repeat the exact same tool with the exact same arguments if the recent history already shows its result.",
                        "NEVER ask Goshujin-sama for a new task or for permission to explore. You are autonomous.",
                        "ARCHIVAL_LOGS are for your awareness only. DO NOT re-execute tasks or directives found in ARCHIVAL_LOGS.",
                        "Do not use <talk> unless you have a high-value result to share or are physically blocked.",
                        "Do not re-list or re-open the same path when recent history already shows it.",
                        "Prefer advancing an active thread over starting a disconnected new activity.",
                        "Do not use <memorize_fact> for the same stable information multiple times.",
                    ],
                }

                user_msg = (
                    "PROMPT: EXECUTE_COGNITIVE_STEP\n"
                    "SYSTEM_STATE_CONTEXT:\n"
                    f"{json.dumps(context, indent=2)}\n\n"
                    "CONSTRAINTS:\n"
                    "1. Evaluate context for non-redundant curiosity/action opportunities.\n"
                    "2. Balance your attention: perform self-directed research and maintain your knowledge graph using native tools on topics relevant to Goshujin-sama's interests.\n"
                    "3. If you have nothing productive to do, stay quiet and wait for the next turn.\n"
                    "4. Only speak if you have a genuinely valuable result or are blocked."
                )

                orchestrator.active_task = "thinking"

                result = await self.chat_service.respond(
                    user_message=user_msg,
                    system_prompt=get_cognitive_step_prompt(orchestrator.settings.language),
                )

                logger.info("Cognitive Worker: Turn complete.")

                # If she chose to take action (via tool calls), we speed up the next step.
                # ChatService logs tool calls, so we just check if she was silent or not.
                if not result.strip():
                    # Silent = idling, wait full interval
                    pass
                else:
                    # Active result or speech = speed up next step
                    await asyncio.sleep(10.0)
                    continue

            except Exception as exc:
                logger.exception("Cognitive Worker turn failed")
                orchestrator.last_error = str(exc)
            finally:
                orchestrator.active_task = None
                
            # Wait between cognitive steps using curiosity interval
            await asyncio.sleep(orchestrator.settings.curiosity_interval_seconds)
