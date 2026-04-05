from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Path to the prompts directory at the root
PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"

def read_prompt_file(language: str, filename: str, fallback: str) -> str:
    """Reads a prompt file from the language subdirectory."""
    path = PROMPTS_DIR / language / filename
    if path.exists():
        content = path.read_text(encoding="utf-8").strip()
        logger.debug(f"Loaded {language} prompt from {path} ({len(content)} chars)")
        return content
    
    # Fallback to 'en' if the specific language file is missing
    if language != "en":
        en_path = PROMPTS_DIR / "en" / filename
        if en_path.exists():
            logger.warning(f"Prompt file {path} not found, falling back to 'en'.")
            return en_path.read_text(encoding="utf-8").strip()

    logger.warning(f"Prompt file {path} not found, using raw fallback.")
    return fallback

def get_system_identity_prompt(language: str = "en") -> str:
    return read_prompt_file(
        language,
        "chat.md",
        read_prompt_file(language, "identity.md", "You are a persistent local companion."),
    )

def get_system_task_prompt(language: str = "en") -> str:
    return read_prompt_file(language, "task.md", "You are performing a background task.")

def get_cognitive_step_prompt(language: str = "en") -> str:
    return read_prompt_file(language, "cognitive.md", "Decide your next action.")

def get_reflection_prompt(language: str = "en") -> str:
    return read_prompt_file(language, "reflection.md", "Reflect on recent activity and update internal state.")

def build_chat_messages(
    user_message: str,
    system_prompt: str,
) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]
