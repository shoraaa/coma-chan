from __future__ import annotations

from pydantic import BaseModel, Field


class ModelInfo(BaseModel):
    id: str


class StartupCheckReport(BaseModel):
    available_models: list[str] = Field(default_factory=list)
    chat_model_ready: bool = False
    embed_model_ready: bool = False
    chat_smoke_test_passed: bool = False
    embedding_smoke_test_passed: bool = False
