from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class TaskCheckpoint(BaseModel):
    task_id: int | None = None
    goal: str | None = None
    reason_for_task: str | None = None
    current_step: str | None = None
    completed_steps: list[str] = Field(default_factory=list)
    next_step: str | None = None
    working_notes: str | None = None
    relevant_memory_ids: list[int] = Field(default_factory=list)
    tool_history: list[dict] = Field(default_factory=list)
    created_at: datetime
