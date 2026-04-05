from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from companion.orchestration.orchestrator import Orchestrator

router = APIRouter()


def _orchestrator(request: Request) -> Orchestrator:
    return request.app.state.orchestrator


class MemorySearchResponse(BaseModel):
    results: list[dict[str, str]]


class MemoryFact(BaseModel):
    id: int
    subject: str
    predicate: str
    object: str
    status: str
    confidence_score: float


@router.get("/memory/search", response_model=MemorySearchResponse)
async def search_memory(request: Request, q: str = Query(..., min_length=1)) -> MemorySearchResponse:
    results = await _orchestrator(request).database.search_memory(q)
    return MemorySearchResponse(results=results)


@router.get("/memory/facts", response_model=list[MemoryFact])
async def list_facts(request: Request) -> list[MemoryFact]:
    facts = await _orchestrator(request).database.list_facts()
    return [
        MemoryFact(
            id=fact.id,
            subject=fact.subject,
            predicate=fact.predicate,
            object=fact.object,
            status=fact.status,
            confidence_score=fact.confidence_score,
        )
        for fact in facts
    ]
