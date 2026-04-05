from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from companion.api.routes_chat import router as chat_router
from companion.api.routes_control import router as control_router
from companion.api.routes_memory import router as memory_router
from companion.api.routes_status import router as status_router
from companion.orchestration.orchestrator import Orchestrator
from companion.utils.logging import configure_logging


def create_app(orchestrator: Orchestrator) -> FastAPI:
    configure_logging(orchestrator.settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await orchestrator.start()
        try:
            yield
        finally:
            await orchestrator.stop()

    app = FastAPI(title="Companion v0", version="0.1.0", lifespan=lifespan)
    app.state.orchestrator = orchestrator
    app.include_router(chat_router)
    app.include_router(control_router)
    app.include_router(memory_router)
    app.include_router(status_router)
    return app
