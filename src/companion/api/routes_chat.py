from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from companion.orchestration.orchestrator import ChatResult, Orchestrator

router = APIRouter()


class ChatSendRequest(BaseModel):
    message: str


class ChatSendResponse(BaseModel):
    reply: str
    resumed_task_id: str | None = None
    state: str
    memory_updates: int


class InboxItem(BaseModel):
    id: int
    message_id: int
    session_id: str
    content: str
    trigger_type: str
    priority: int
    status: str
    reason: str
    delivered_at: str | None = None
    acknowledged_at: str | None = None


class ChatInboxResponse(BaseModel):
    items: list[InboxItem]


class ChatAckRequest(BaseModel):
    outbound_ids: list[int]


class ChatAckResponse(BaseModel):
    acknowledged: int


def _orchestrator(request: Request) -> Orchestrator:
    return request.app.state.orchestrator


@router.post("/chat/send", response_model=ChatSendResponse)
async def send_chat_message(payload: ChatSendRequest, request: Request) -> ChatSendResponse:
    try:
        result = await _orchestrator(request).handle_user_message(payload.message)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return ChatSendResponse(
        reply=result.reply,
        resumed_task_id=result.resumed_task_id,
        state=result.state,
        memory_updates=result.memory_updates,
    )


@router.get("/chat/inbox", response_model=ChatInboxResponse)
async def get_chat_inbox(request: Request) -> ChatInboxResponse:
    items = await _orchestrator(request).database.list_inbox()
    return ChatInboxResponse(items=[InboxItem(**item) for item in items])


@router.post("/chat/ack", response_model=ChatAckResponse)
async def acknowledge_chat_items(payload: ChatAckRequest, request: Request) -> ChatAckResponse:
    acknowledged = await _orchestrator(request).database.acknowledge_outbound_messages(
        payload.outbound_ids
    )
    return ChatAckResponse(acknowledged=acknowledged)
