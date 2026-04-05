from __future__ import annotations

import asyncio
from io import StringIO
from types import SimpleNamespace

from rich.console import Console

import companion.cli.chat as chat_cli


class FakeDatabase:
    async def get_activity_summary(self) -> dict[str, object]:
        return {
            "document_count": 10,
            "episode_count": 20,
            "open_task_count": 3,
            "latest_observation_id": 7,
            "latest_observation_summary": "Observed file change: note.md",
            "latest_observation_at": "2026-04-05T00:00:00+00:00",
            "latest_task_id": 9,
            "latest_task_title": "Inspect changed file: note.md",
            "latest_task_status": "queued",
        }

    async def list_inbox(self):
        return []

    async def acknowledge_outbound_messages(self, outbound_ids: list[int]) -> int:
        return len(outbound_ids)


class FakeOrchestrator:
    def __init__(self) -> None:
        self.database = FakeDatabase()
        self._muted = False

    async def status_snapshot(self):
        return SimpleNamespace(
            state="IDLE",
            active_task="directory_observer",
            queue_length=3,
            background_paused=False,
            llm_ready=False,
            startup_in_progress=True,
            startup_error=None,
        )

    async def mute_proactive(self) -> None:
        self._muted = True

    async def unmute_proactive(self) -> None:
        self._muted = False


def test_status_command_renders_snapshot(monkeypatch) -> None:
    stream = StringIO()
    monkeypatch.setattr(chat_cli, "console", Console(file=stream, force_terminal=False, color_system=None))
    orchestrator = FakeOrchestrator()

    handled = asyncio.run(chat_cli._handle_local_command("/status", orchestrator))

    assert handled is True
    output = stream.getvalue()
    assert "state=IDLE" in output
    assert "startup_in_progress=True" in output


def test_activity_command_renders_summary(monkeypatch) -> None:
    stream = StringIO()
    monkeypatch.setattr(chat_cli, "console", Console(file=stream, force_terminal=False, color_system=None))
    orchestrator = FakeOrchestrator()

    handled = asyncio.run(chat_cli._handle_local_command("/activity", orchestrator))

    assert handled is True
    output = stream.getvalue()
    assert "background=idle" in output
    assert "docs=10" in output
    assert "latest_observation=Observed file change: note.md" in output
