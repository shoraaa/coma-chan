from __future__ import annotations

from companion.memory.repository import Database


class TaskService:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def ensure_followup_task(
        self,
        *,
        title: str,
        task_type: str,
        goal: str,
        origin: str = "system",
        priority: int = 0,
        context_json: dict | None = None,
    ) -> int:
        return await self.database.ensure_task(
            title=title,
            task_type=task_type,
            goal=goal,
            origin=origin,
            priority=priority,
            context_json=context_json or {},
        )
