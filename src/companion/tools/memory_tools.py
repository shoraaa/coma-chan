from __future__ import annotations

from pydantic import BaseModel, Field

from companion.memory.repository import Database


class LookupMemoryInput(BaseModel):
    query: str
    limit: int = Field(default=10, ge=1, le=50)


class LookupOpenTasksInput(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)


class LookupActiveThreadsInput(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


class GetRecentObservationsInput(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)


class GetSelfModelInput(BaseModel):
    pass


class WriteWorkingNoteInput(BaseModel):
    note: str
    task_id: int | None = None


class WriteReflectionInput(BaseModel):
    note: str
    thread_id: int | None = None


class CreateOrUpdateThreadInput(BaseModel):
    title: str
    thread_type: str
    goal: str
    status: str = "active"
    priority: int = Field(default=0, ge=0, le=100)
    origin: str = "self"
    why_it_matters: str | None = None
    target_ref: str | None = None
    last_action_summary: str | None = None
    blocked_on_user: bool = False
    context_json: dict | None = None


class SetThreadStatusInput(BaseModel):
    thread_id: int
    status: str
    last_action_summary: str | None = None
    blocked_on_user: bool | None = None


class UpdateThreadPriorityInput(BaseModel):
    thread_id: int
    priority: int = Field(ge=0, le=100)
    last_action_summary: str | None = None


class MergeThreadsInput(BaseModel):
    primary_thread_id: int
    secondary_thread_id: int
    merge_note: str


class MemorizeFactInput(BaseModel):
    subject: str
    predicate: str
    object: str
    fact_scope: str = Field(default="world", pattern="^(user|world|self|project)$")
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)


class MemoryTools:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def lookup_memory(self, query: str, limit: int = 10) -> list[dict[str, str]]:
        return await self.database.search_memory(query, limit=limit)

    async def lookup_open_tasks(self, limit: int = 20) -> list[dict[str, str | int]]:
        return await self.database.list_open_tasks(limit=limit)

    async def lookup_active_threads(self, limit: int = 10) -> list[dict[str, object]]:
        return await self.database.list_active_threads(limit=limit)

    async def get_recent_observations(self, limit: int = 20) -> list[dict[str, str | float]]:
        return await self.database.get_recent_observations(limit=limit)

    async def get_self_model(self) -> dict[str, object]:
        return await self.database.get_self_model()

    async def memorize_fact(
        self,
        subject: str,
        predicate: str,
        object: str,
        fact_scope: str = "world",
        confidence: float = 0.8,
    ) -> dict[str, int | str]:
        fact_id = await self.database.create_semantic_fact(
            subject=subject,
            predicate=predicate,
            obj=object,
            fact_scope=fact_scope,
            confidence=confidence,
        )
        return {"fact_id": fact_id, "status": "saved"}

    async def write_working_note(self, note: str, task_id: int | None = None) -> dict[str, int | str]:
        # Simple de-duplication check: if exactly the same note exists recently, skip it.
        # We search memory for the note content.
        existing = await self.database.search_memory(note[:100], limit=5)
        for item in existing:
            if note.strip().lower() == item.get("content", "").strip().lower():
                return {"status": "skipped", "message": "Already memorized this exact information."}

        episode_id = await self.database.write_working_note(note, task_id=task_id)
        return {"episode_id": episode_id, "status": "saved"}

    async def write_reflection(self, note: str, thread_id: int | None = None) -> dict[str, int | str]:
        episode_id = await self.database.write_reflection(note, thread_id=thread_id)
        patch = {"last_reflection": note[:240]}
        await self.database.update_self_model(patch)
        return {"episode_id": episode_id, "status": "saved"}

    async def create_or_update_thread(
        self,
        title: str,
        thread_type: str,
        goal: str,
        status: str = "active",
        priority: int = 0,
        origin: str = "self",
        why_it_matters: str | None = None,
        target_ref: str | None = None,
        last_action_summary: str | None = None,
        blocked_on_user: bool = False,
        context_json: dict | None = None,
    ) -> dict[str, int | str]:
        thread_id = await self.database.create_or_update_thread(
            title=title,
            thread_type=thread_type,
            goal=goal,
            status=status,
            priority=priority,
            origin=origin,
            why_it_matters=why_it_matters,
            target_ref=target_ref,
            last_action_summary=last_action_summary,
            blocked_on_user=blocked_on_user,
            context_json=context_json,
        )
        return {"thread_id": thread_id, "status": "saved"}

    async def set_thread_status(
        self,
        thread_id: int,
        status: str,
        last_action_summary: str | None = None,
        blocked_on_user: bool | None = None,
    ) -> dict[str, int | str]:
        await self.database.update_thread_status(
            thread_id,
            status=status,
            last_action_summary=last_action_summary,
            blocked_on_user=blocked_on_user,
        )
        return {"thread_id": thread_id, "status": status}

    async def update_thread_priority(
        self,
        thread_id: int,
        priority: int,
        last_action_summary: str | None = None,
    ) -> dict[str, int | str]:
        await self.database.update_thread_priority(
            thread_id,
            priority=priority,
            last_action_summary=last_action_summary,
        )
        return {"thread_id": thread_id, "priority": priority}

    async def merge_threads(
        self,
        primary_thread_id: int,
        secondary_thread_id: int,
        merge_note: str,
    ) -> dict[str, int | str]:
        await self.database.merge_threads(
            primary_thread_id=primary_thread_id,
            secondary_thread_id=secondary_thread_id,
            merge_note=merge_note,
        )
        return {
            "primary_thread_id": primary_thread_id,
            "secondary_thread_id": secondary_thread_id,
            "status": "merged",
        }
