from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from companion.orchestration.orchestrator import Orchestrator

router = APIRouter()


def _orchestrator(request: Request) -> Orchestrator:
    return request.app.state.orchestrator


class ControlResponse(BaseModel):
    state: str
    background_paused: bool
    proactive_chat_enabled: bool
    proactive_muted: bool


@router.post("/control/pause-background", response_model=ControlResponse)
async def pause_background(request: Request) -> ControlResponse:
    orchestrator = _orchestrator(request)
    await orchestrator.pause_background()
    proactive_muted = await orchestrator.is_proactive_muted()
    return ControlResponse(
        state=orchestrator.state,
        background_paused=orchestrator.background_paused,
        proactive_chat_enabled=orchestrator.settings.proactive_chat_enabled,
        proactive_muted=proactive_muted,
    )


@router.post("/control/resume-background", response_model=ControlResponse)
async def resume_background(request: Request) -> ControlResponse:
    orchestrator = _orchestrator(request)
    await orchestrator.resume_background()
    proactive_muted = await orchestrator.is_proactive_muted()
    return ControlResponse(
        state=orchestrator.state,
        background_paused=orchestrator.background_paused,
        proactive_chat_enabled=orchestrator.settings.proactive_chat_enabled,
        proactive_muted=proactive_muted,
    )


@router.post("/control/mute-proactive", response_model=ControlResponse)
async def mute_proactive(request: Request) -> ControlResponse:
    orchestrator = _orchestrator(request)
    await orchestrator.mute_proactive()
    return ControlResponse(
        state=orchestrator.state,
        background_paused=orchestrator.background_paused,
        proactive_chat_enabled=orchestrator.settings.proactive_chat_enabled,
        proactive_muted=True,
    )


@router.post("/control/unmute-proactive", response_model=ControlResponse)
async def unmute_proactive(request: Request) -> ControlResponse:
    orchestrator = _orchestrator(request)
    await orchestrator.unmute_proactive()
    return ControlResponse(
        state=orchestrator.state,
        background_paused=orchestrator.background_paused,
        proactive_chat_enabled=orchestrator.settings.proactive_chat_enabled,
        proactive_muted=False,
    )
