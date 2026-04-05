from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from companion.config import Settings
from companion.services.chat_service import ChatService
from companion.tools.registry import ToolRegistry, ToolSpec
from companion.utils.text import truncate_middle
from pydantic import BaseModel


class EmptyInput(BaseModel):
    pass


class TalkInput(BaseModel):
    content: str


class ReflectionInput(BaseModel):
    note: str
    thread_id: int | None = None


class ThreadStatusInput(BaseModel):
    thread_id: int
    status: str
    last_action_summary: str | None = None
    blocked_on_user: bool | None = None


class FakeMessage:
    def __init__(self, *, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls

    def model_dump(self, exclude_none: bool = True):
        payload = {"role": "assistant"}
        if self.content is not None:
            payload["content"] = self.content
        if self.tool_calls is not None:
            payload["tool_calls"] = self.tool_calls
        return payload


class FakeToolCall:
    def __init__(self, name: str, arguments: dict, call_id: str = "tool-1"):
        self.id = call_id
        self.function = SimpleNamespace(name=name, arguments=json.dumps(arguments))

    def __iter__(self):
        yield from ()


class FakeResponse:
    def __init__(self, message: FakeMessage):
        self.choices = [SimpleNamespace(message=message)]


class FakeLLMClient:
    def __init__(self, responses=None):
        self.calls = 0
        self.responses = list(responses or [])
        self.seen_messages = []

    async def chat_completion(self, messages, **kwargs):
        self.seen_messages.append(messages)
        if self.responses:
            return self.responses.pop(0)
        self.calls += 1
        if self.calls == 1:
            return FakeResponse(
                FakeMessage(
                    tool_calls=[FakeToolCall("get_current_time", {})],
                )
            )
        return FakeResponse(FakeMessage(content="Tool-assisted answer"))


def _build_service(responses=None) -> ChatService:
    registry = ToolRegistry()
    registry.register_tool(
        ToolSpec(
            name="get_current_time",
            description="Return time.",
            input_model=EmptyInput,
            handler=lambda: "2026-04-04T00:00:00+00:00",
        )
    )
    registry.register_tool(
        ToolSpec(
            name="talk",
            description="Talk to the user.",
            input_model=TalkInput,
            handler=lambda content: {"content": content},
        )
    )
    registry.register_tool(
        ToolSpec(
            name="write_reflection",
            description="Write reflection.",
            input_model=ReflectionInput,
            handler=lambda note, thread_id=None: {"note": note, "thread_id": thread_id},
        )
    )
    registry.register_tool(
        ToolSpec(
            name="set_thread_status",
            description="Set thread status.",
            input_model=ThreadStatusInput,
            handler=lambda thread_id, status, last_action_summary=None, blocked_on_user=None: {
                "thread_id": thread_id,
                "status": status,
            },
        )
    )
    settings = Settings(
        allowed_roots=["."],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )
    llm_client = FakeLLMClient(responses=responses)
    service = ChatService(
        settings=settings,
        llm_client=llm_client,
        tool_registry=registry,
    )
    return service


def test_chat_service_runs_tool_loop_before_answering() -> None:
    service = _build_service()
    reply = asyncio.run(service.respond("What time is it?"))
    assert reply == "Tool-assisted answer"


def test_chat_service_allows_idle_manual_action() -> None:
    service = _build_service(
        responses=[
            FakeResponse(FakeMessage(content="[THOUGHT] Nothing new.\n<idle>Recent context already covers the obvious next steps.</idle>"))
        ]
    )
    reply = asyncio.run(service.respond("Background planning turn"))
    assert reply == ""


def test_chat_service_parses_json_thread_tags() -> None:

    service = _build_service()
    actions = service._extract_all_manual_actions(
        '[THOUGHT] Cooling the thread.\n'
        '<set_thread_status>{"thread_id": 7, "status": "cooldown", '
        '"last_action_summary": "Needs rest."}</set_thread_status>'
    )
    assert actions == [
        (
            "set_thread_status",
            {
                "thread_id": 7,
                "status": "cooldown",
                "last_action_summary": "Needs rest.",
            },
        )
    ]


def test_chat_service_parses_merge_and_priority_tags() -> None:
    service = _build_service()
    actions = service._extract_all_manual_actions(
        '[THOUGHT] Reshaping attention.\n'
        '<update_thread_priority>{"thread_id": 3, "priority": 8}</update_thread_priority>\n'
        '<merge_threads>{"primary_thread_id": 3, "secondary_thread_id": 4, "merge_note": "Same idea."}</merge_threads>'
    )
    assert actions == [
        ("update_thread_priority", {"thread_id": 3, "priority": 8}),
        ("merge_threads", {"primary_thread_id": 3, "secondary_thread_id": 4, "merge_note": "Same idea."}),
    ]
