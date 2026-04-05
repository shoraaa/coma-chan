from companion.bootstrap import build_runtime
from companion.config import Settings
import json

def main():
    settings = Settings(lm_studio_chat_model="test")
    orchestrator = build_runtime(settings=settings, skip_lmstudio_startup_checks=True)
    tools = orchestrator.tool_registry.openai_tools()
    print(json.dumps(tools, indent=2))

if __name__ == "__main__":
    main()
