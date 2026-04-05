from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field
from companion.config import Settings, get_settings
from companion.llm.lmstudio_client import LMStudioClient
from companion.memory.repository import Database
from companion.orchestration.orchestrator import Orchestrator
from companion.services.observation_service import ObservationService
from companion.services.chat_service import ChatService
from companion.services.outreach_service import OutreachService
from companion.services.task_service import TaskService
from companion.tools.memory_tools import (
    CreateOrUpdateThreadInput,
    GetRecentObservationsInput,
    GetSelfModelInput,
    LookupActiveThreadsInput,
    LookupMemoryInput,
    LookupOpenTasksInput,
    MergeThreadsInput,
    MemorizeFactInput,
    MemoryTools,
    SetThreadStatusInput,
    UpdateThreadPriorityInput,
    WriteReflectionInput,
    WriteWorkingNoteInput,
)
from companion.tools.clock_tools import ClockTools, GetCurrentTimeInput
from companion.tools.filesystem_tools import (
    CheckForFileChangesInput,
    FilesystemTools,
    ListAllowedRootsInput,
    ListDirectoryInput,
    ReadTextFileInput,
    SearchFileContentsInput,
    SearchFilesByNameInput,
    StatPathInput,
)
from companion.tools.registry import ToolRegistry, ToolSpec
from companion.tools.web_tools import (
    ExtractArticleTextInput,
    FetchWebpageInput,
    WebTools,
)


def ensure_runtime_directories(settings: Settings) -> None:
    directories = [
        settings.data_dir,
        settings.data_dir / "cache",
        settings.data_dir / "checkpoints",
        settings.data_dir / "logs",
        settings.data_dir / "memory",
        settings.data_dir / "memory" / "encyclopedia",
        settings.data_dir / "memory" / "reflections",
        settings.data_dir / "memory" / "summaries",
    ]
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)


def build_runtime(
    *,
    settings: Settings | None = None,
    skip_lmstudio_startup_checks: bool = False,
) -> Orchestrator:
    resolved_settings = settings or get_settings()
    ensure_runtime_directories(resolved_settings)

    database = Database(resolved_settings)
    llm_client = LMStudioClient(resolved_settings)
    task_service = TaskService(database)

    observation_service = ObservationService(
        settings=resolved_settings,
        database=database,
        task_service=task_service,
    )
    outreach_service = OutreachService(
        settings=resolved_settings,
        database=database,
    )

    clock_tools = ClockTools()
    filesystem_tools = FilesystemTools(resolved_settings, observation_service=observation_service)
    web_tools = WebTools(resolved_settings, llm_client=llm_client)
    memory_tools = MemoryTools(database)

    tool_registry = ToolRegistry()
    
    # Memory & Context Tools
    tool_registry.register_tool(
        ToolSpec(
            name="recall",
            description="Search your own memory for relevant prior context using a query.",
            input_model=LookupMemoryInput,
            handler=memory_tools.lookup_memory,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="lookup_open_tasks",
            description="List currently open background tasks so you can continue existing work instead of repeating it.",
            input_model=LookupOpenTasksInput,
            handler=memory_tools.lookup_open_tasks,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="lookup_active_threads",
            description="List currently active internal threads of attention.",
            input_model=LookupActiveThreadsInput,
            handler=memory_tools.lookup_active_threads,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="get_recent_observations",
            description="Read recent observations, memory writes, chats, and task completions to avoid repetition.",
            input_model=GetRecentObservationsInput,
            handler=memory_tools.get_recent_observations,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="get_self_model",
            description="Read Airi's current self-model, including modes, active interests, and last reflection.",
            input_model=GetSelfModelInput,
            handler=memory_tools.get_self_model,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="memorize",
            description="Save an important observation or note to your long-term memory.",
            input_model=WriteWorkingNoteInput,
            handler=memory_tools.write_working_note,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="memorize_fact",
            description="Save a stable, triple-style semantic fact (subject, predicate, object) about the user, world, or project.",
            input_model=MemorizeFactInput,
            handler=memory_tools.memorize_fact,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="write_reflection",
            description="Write a reflection note and update Airi's self-model with the latest reflection.",
            input_model=WriteReflectionInput,
            handler=memory_tools.write_reflection,
        )
    )
    
    # Thread Management
    tool_registry.register_tool(
        ToolSpec(
            name="create_or_update_thread",
            description="Create or update a persistent internal thread of attention.",
            input_model=CreateOrUpdateThreadInput,
            handler=memory_tools.create_or_update_thread,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="set_thread_status",
            description="Update the status of an internal thread such as active, cooldown, or blocked.",
            input_model=SetThreadStatusInput,
            handler=memory_tools.set_thread_status,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="update_thread_priority",
            description="Raise or lower the priority of an internal thread.",
            input_model=UpdateThreadPriorityInput,
            handler=memory_tools.update_thread_priority,
        )
    )
    tool_registry.register_tool(
        ToolSpec(
            name="merge_threads",
            description="Merge two overlapping internal threads, keeping one as primary and abandoning the duplicate.",
            input_model=MergeThreadsInput,
            handler=memory_tools.merge_threads,
        )
    )

    chat_service = ChatService(
        settings=resolved_settings,
        llm_client=llm_client,
        tool_registry=tool_registry,
        database=database,
    )
    return Orchestrator(
        settings=resolved_settings,
        database=database,
        llm_client=llm_client,
        chat_service=chat_service,
        observation_service=observation_service,
        outreach_service=outreach_service,
        tool_registry=tool_registry,
        skip_lmstudio_startup_checks=skip_lmstudio_startup_checks,
    )
