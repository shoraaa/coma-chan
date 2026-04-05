import asyncio

import pytest
from pydantic import BaseModel

from companion.tools.registry import ToolRegistry, ToolSpec, ToolValidationError


class EchoInput(BaseModel):
    value: str


async def echo(value: str) -> dict[str, str]:
    return {"value": value}


def test_tool_registry_executes_registered_tool() -> None:
    registry = ToolRegistry()
    registry.register_tool(
        ToolSpec(
            name="echo",
            description="Echo the given value.",
            input_model=EchoInput,
            handler=echo,
        )
    )

    result = asyncio.run(registry.execute("echo", {"value": "hello"}))
    assert result == {"value": "hello"}
    assert registry.openai_tools()[0]["function"]["name"] == "echo"


def test_tool_registry_rejects_invalid_args() -> None:
    registry = ToolRegistry()
    registry.register_tool(
        ToolSpec(
            name="echo",
            description="Echo the given value.",
            input_model=EchoInput,
            handler=echo,
        )
    )

    with pytest.raises(ToolValidationError):
        asyncio.run(registry.execute("echo", {}))
