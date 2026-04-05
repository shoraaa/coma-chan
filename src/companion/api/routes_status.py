from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from companion.orchestration.orchestrator import Orchestrator

router = APIRouter()


def _orchestrator(request: Request) -> Orchestrator:
    return request.app.state.orchestrator


class StatusResponse(BaseModel):
    state: str
    active_task: str | None = None
    queue_length: int
    last_error: str | None = None
    last_observation_time: str | None = None
    last_consolidation_time: str | None = None
    background_paused: bool
    proactive_chat_enabled: bool
    proactive_muted: bool


class TaskSummary(BaseModel):
    id: int
    title: str
    task_type: str
    status: str
    priority: int


@router.get("/status", response_model=StatusResponse)
async def get_status(request: Request) -> StatusResponse:
    snapshot = await _orchestrator(request).status_snapshot()
    return StatusResponse(
        state=snapshot.state,
        active_task=snapshot.active_task,
        queue_length=snapshot.queue_length,
        last_error=snapshot.last_error,
        last_observation_time=(
            snapshot.last_observation_time.isoformat() if snapshot.last_observation_time else None
        ),
        last_consolidation_time=(
            snapshot.last_consolidation_time.isoformat()
            if snapshot.last_consolidation_time
            else None
        ),
        background_paused=snapshot.background_paused,
        proactive_chat_enabled=snapshot.proactive_chat_enabled,
        proactive_muted=snapshot.proactive_muted,
    )


@router.get("/tasks", response_model=list[TaskSummary])
async def get_tasks(request: Request) -> list[TaskSummary]:
    tasks = await _orchestrator(request).database.list_tasks()
    return [
        TaskSummary(
            id=task.id,
            title=task.title,
            task_type=task.task_type,
            status=task.status,
            priority=task.priority,
        )
        for task in tasks
    ]
