from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import logging
import shutil
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.align import Align
from textual.app import App, ComposeResult
from textual.containers import Container, Vertical, Horizontal
from textual.widgets import Footer, Header, Input, RichLog, Static

from companion.bootstrap import build_runtime
from companion.config import get_settings

console = Console(force_terminal=True, width=100, color_system="truecolor")
logger = logging.getLogger(__name__)


class CompanionChatApp(App[None]):
    CSS = """
    Screen {
        background: #0b1020;
        color: #e6edf7;
    }

    #root {
        height: 100%;
        layout: horizontal;
        background: #0f172a;
    }

    #sidebar {
        width: 30;
        background: #1a1a2e;
        border-right: double #8b5cf6;
        padding: 1;
        content-align: center middle;
    }

    #avatar {
        color: #ff79c6;
        text-style: bold;
        margin-bottom: 1;
        height: 8;
        content-align: center middle;
    }

    #name {
        color: #f472b6;
        text-style: bold;
        content-align: center middle;
    }

    #subtitle {
        color: #94a3b8;
        content-align: center middle;
    }

    #mood {
        color: #38bdf8;
        text-style: italic;
        margin-top: 1;
        content-align: center middle;
    }

    #main_area {
        height: 100%;
        layout: vertical;
    }

    #log {
        height: 1fr;
        border: none;
        background: #0a0f1d;
        color: #d8e1f0;
    }

    #input_shell {
        height: 3;
        background: #141126;
        border-top: round #8b5cf6;
    }

    #input {
        border: none;
        background: #141126;
        color: #f8fafc;
    }
    """

    BINDINGS = [
        ("ctrl+c", "request_quit", "Quit"),
        ("ctrl+l", "clear_log", "Clear Log"),
    ]

    def __init__(self, orchestrator, settings) -> None:
        super().__init__()
        self.orchestrator = orchestrator
        self.settings = settings
        self.stop_event = asyncio.Event()
        self._pending_renderables: list[Any] = []
        self._background_task: asyncio.Task[None] | None = None
        self._log_widget: RichLog | None = None
        self._input_widget: Input | None = None
        self._last_log_text: str = ""

    def compose(self) -> ComposeResult:
        avatar = (
            "   ∧,,,∧\n"
            "  (  - -)\n"
            "  / >✿\n"
            "  |    |\n"
            "  L_  _J\n"
            "   \"  \""
        )
        yield Header(show_clock=True)
        yield Container(
            Vertical(
                Static(avatar, id="avatar"),
                Static("Airi", id="name"),
                Static("Digital Companion", id="subtitle"),
                Static("\nMood: Calm", id="mood"),
                id="sidebar"
            ),
            Vertical(
                RichLog(id="log", wrap=True, markup=True, highlight=True, auto_scroll=True),
                Container(
                    Input(
                        placeholder="Message Airi-chan or type /status, /activity, /inbox, /facts, /quit",
                        id="input",
                    ),
                    id="input_shell",
                ),
                id="main_area"
            ),
            id="root",
        )
        yield Footer()

    async def on_mount(self) -> None:
        self.title = "Airi Console"
        self.sub_title = "Local-first digital companion"
        self._log_widget = self.query_one("#log", RichLog)
        self._input_widget = self.query_one("#input", Input)
        self._input_widget.focus()

        for renderable in self._pending_renderables:
            self._write_log(renderable)
        self._pending_renderables.clear()

        self.append_log("[bold pink]Airi v0 System Initialized.[/bold pink]")
        self.append_log(f"[dim]Model: {self.settings.lm_studio_chat_model}[/dim]")
        self.append_log("[dim]LM Studio checks running in background. Type /status to inspect startup state.[/dim]")
        self._background_task = asyncio.create_task(self.poll_background())

    async def on_unmount(self) -> None:
        self.stop_event.set()
        if self._background_task is not None:
            self._background_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._background_task

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        message = event.value.strip()
        event.input.value = ""
        if not message:
            return
        asyncio.create_task(self.process_message(message))

    def set_mood(self, mood: str) -> None:
        """Update the mood indicator in the sidebar."""
        try:
            mood_widget = self.query_one("#mood", Static)
            mood_widget.update(f"\nMood: {mood}")
        except Exception:
            # Widget might not be mounted yet
            pass

    def append_log(self, rich_renderable: Any) -> None:
        if self._log_widget is None:
            self._pending_renderables.append(rich_renderable)
            return
        self._write_log(rich_renderable)

    def _write_log(self, rich_renderable: Any) -> None:
        if self._log_widget is None:
            return
        renderable = rich_renderable
        if isinstance(rich_renderable, str):
            renderable = Text.from_ansi(rich_renderable) if "\x1b[" in rich_renderable else Text.from_markup(rich_renderable)
        
        # Safely extract plain text for deduplication
        if hasattr(renderable, "plain"):
            text = renderable.plain
        else:
            # Fallback for Panel or other complex renderables
            from rich.console import Console
            temp_console = Console(width=80, force_terminal=False, color_system=None)
            with temp_console.capture() as capture:
                temp_console.print(renderable)
            text = capture.get()

        if text == self._last_log_text:
            return
        self._log_widget.write(renderable, scroll_end=True)
        self._last_log_text = text

    def action_request_quit(self) -> None:
        self.stop_event.set()
        self.exit()

    def action_clear_log(self) -> None:
        if self._log_widget is not None:
            self._log_widget.clear()
            self.append_log("[dim]Log cleared.[/dim]")

    async def process_message(self, message: str) -> None:
        if message == "/quit":
            self.action_request_quit()
            return

        self.append_log(f"[bold green]Goshujin-sama:[/bold green] {message}")

        if message.startswith("/"):
            await self._handle_command(message)
            return

        try:
            result = await self.orchestrator.handle_user_message(message)
            self.append_log(
                Panel(
                    result.reply,
                    title="[bold pink]Airi[/bold pink]",
                    border_style="pink",
                    padding=(1, 2),
                )
            )
        except Exception as exc:
            logger.exception("Chat handling failed in TUI")
            self.append_log(f"[bold red]Error:[/bold red] {exc}")

    async def _handle_command(self, message: str) -> None:
        if message == "/status":
            snapshot = await self.orchestrator.status_snapshot()
            self.append_log(f"[cyan]{_render_status_snapshot(snapshot)}[/cyan]")
            return

        if message == "/activity":
            summary = await self.orchestrator.database.get_activity_summary()
            snapshot = await self.orchestrator.status_snapshot()
            self.append_log(f"[dim]{_format_activity_summary(summary, str(snapshot.state), snapshot.active_task)}[/dim]")
            return

        if message == "/inbox":
            items = await self.orchestrator.database.list_inbox()
            if not items:
                self.append_log("[dim]No messages from Airi-chan.[/dim]")
                return
            for item in items:
                self.append_log(f"[pink]Airi[/pink] ({item['trigger_type']}) {item['content']}")
            await self.orchestrator.database.acknowledge_outbound_messages([int(item["id"]) for item in items])
            return

        if message == "/facts":
            facts = await self.orchestrator.database.list_facts(limit=50)
            if not facts:
                self.append_log("[dim]No semantic facts found.[/dim]")
                return
            self.append_log("[bold]SEMANTIC FACTS[/bold]")
            for fact in facts:
                self.append_log(f"[{fact.fact_scope}] {fact.subject} {fact.predicate} {fact.object}")
            return

        self.append_log(f"[yellow]Unknown command: {message}[/yellow]")

    async def poll_background(self) -> None:
        seen_inbox_ids: set[int] = set()
        while not self.stop_event.is_set():
            items = await self.orchestrator.database.list_inbox(limit=50)
            fresh_items = [item for item in items if int(item["id"]) not in seen_inbox_ids]
            if fresh_items:
                for item in reversed(fresh_items):
                    self.append_log(f"[pink]Airi[/pink] ({item['trigger_type']}) {item['content']}")
                    seen_inbox_ids.add(int(item["id"]))
                await self.orchestrator.database.acknowledge_outbound_messages([int(item["id"]) for item in fresh_items])
            await asyncio.sleep(2)

    def append_console_output(self, *args, **kwargs) -> None:
        stream = io.StringIO()
        temp_console = Console(
            file=stream,
            force_terminal=True,
            width=console.width,
            color_system=console.color_system,
        )
        temp_console.print(*args, **kwargs)
        self.append_log(stream.getvalue())


def _format_activity_summary(summary: dict[str, object], state: str, active_task: str | None) -> str:
    parts = [
        f"background={state.lower()} "
        f"docs={summary['document_count']} "
        f"episodes={summary['episode_count']} "
        f"open_tasks={summary['open_task_count']}"
    ]
    if active_task:
        parts.append(f"active={active_task}")
    latest_observation = summary.get("latest_observation_summary")
    if latest_observation:
        parts.append(f"latest_observation={latest_observation}")
    next_task = summary.get("latest_task_title")
    if next_task:
        parts.append(f"next_task={next_task}")
    return " ".join(parts)


async def _handle_local_command(message: str, orchestrator) -> bool:
    if message == "/status":
        snapshot = await orchestrator.status_snapshot()
        console.print(_render_status_snapshot(snapshot))
        return True

    if message == "/activity":
        summary = await orchestrator.database.get_activity_summary()
        snapshot = await orchestrator.status_snapshot()
        console.print(_format_activity_summary(summary, str(snapshot.state), snapshot.active_task))
        return True

    return False


def _render_status_snapshot(snapshot: Any) -> str:
    return (
        "STATUS "
        f"state={snapshot.state} "
        f"queue={snapshot.queue_length} "
        f"paused={snapshot.background_paused} "
        f"llm_ready={snapshot.llm_ready} "
        f"startup_in_progress={getattr(snapshot, 'startup_in_progress', False)} "
        f"startup_error={getattr(snapshot, 'startup_error', None)}"
    )


def _clean_memory(settings) -> None:
    db_path = settings.db_file_path
    if db_path and db_path.exists():
        db_path.unlink()
    memory_dir = settings.data_dir / "memory"
    if memory_dir.exists():
        for item in memory_dir.iterdir():
            if item.is_dir():
                shutil.rmtree(item)
                item.mkdir()


async def _run_chat(debug: bool = False, clean: bool = False) -> None:
    settings = get_settings()
    if debug:
        settings.debug = True
    if clean:
        _clean_memory(settings)

    orchestrator = build_runtime(settings=settings)
    await orchestrator.start(defer_llm_checks=True)

    app = CompanionChatApp(orchestrator, settings)
    orchestrator.chat_service.console.print = app.append_console_output
    orchestrator.chat_service.set_mood_callback = app.set_mood

    try:
        await app.run_async()
    finally:
        app.stop_event.set()
        await orchestrator.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Companion Chat CLI")
    parser.add_argument("--debug", action="store_true", help="Print model prompts")
    parser.add_argument("--memory-clean", action="store_true", help="Clear all memory and database before starting")
    args = parser.parse_args()
    asyncio.run(_run_chat(debug=args.debug, clean=args.memory_clean))


if __name__ == "__main__":
    main()
