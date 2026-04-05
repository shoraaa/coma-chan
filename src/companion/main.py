from __future__ import annotations

import uvicorn

from companion.api.app import create_app as create_api_app
from companion.bootstrap import build_runtime
from companion.config import get_settings


def create_app():
    orchestrator = build_runtime(settings=get_settings())
    return create_api_app(orchestrator)


def cli() -> None:
    settings = get_settings()
    uvicorn.run(
        "companion.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        reload=False,
    )


if __name__ == "__main__":
    cli()
