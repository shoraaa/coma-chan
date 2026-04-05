from companion.bootstrap import build_runtime
from companion.config import Settings


def test_runtime_builds_with_startup_checks_skipped() -> None:
    settings = Settings(
        allowed_roots=["."],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )
    orchestrator = build_runtime(settings=settings, skip_lmstudio_startup_checks=True)
    assert orchestrator.settings.lm_studio_chat_model == "chat-model"
    assert "get_current_time" in orchestrator.tool_registry.list_tools()
    assert "run_shell_command" in orchestrator.tool_registry.list_tools()
    assert "lookup_memory" in orchestrator.tool_registry.list_tools()
    assert orchestrator.settings.proactive_chat_enabled is True
