from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


class ToolRegistryError(RuntimeError):
    pass


class ToolValidationError(ToolRegistryError):
    pass


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[..., Any] | Callable[..., Awaitable[Any]]

    def openai_schema(self) -> dict[str, Any]:
        schema = self.input_model.model_json_schema()
        # Some templates expect name/description/parameters top-level or inside function.
        # We provide both for maximum compatibility with broken Jinja templates.
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
            "name": self.name,
            "description": self.description,
            "parameters": schema,
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register_tool(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ToolRegistryError(f"Tool '{spec.name}' is already registered")
        self._tools[spec.name] = spec

    def get_tool(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise ToolRegistryError(f"Unknown tool: {name}")
        return self._tools[name]

    def list_tools(self) -> list[str]:
        return sorted(self._tools)

    def openai_tools(self) -> list[dict[str, Any]]:
        return [self._tools[name].openai_schema() for name in sorted(self._tools)]

    async def execute(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        spec = self.get_tool(name)
        try:
            validated = spec.input_model.model_validate(arguments or {})
        except Exception as exc:
            raise ToolValidationError(f"Invalid arguments for tool '{name}': {exc}") from exc

        result = spec.handler(**validated.model_dump())
        if inspect.isawaitable(result):
            return await result
        return result
