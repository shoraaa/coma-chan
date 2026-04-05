from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

import orjson
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from companion.config import Settings
from companion.llm.lmstudio_client import LMStudioClient
from companion.llm.prompts import (
    get_system_identity_prompt,
    build_chat_messages,
)
from companion.memory.repository import Database
from companion.tools.registry import ToolRegistry
from companion.utils.logging import input_lock
from companion.utils.text import truncate_middle

logger = logging.getLogger(__name__)


class ChatService:
    def __init__(
        self,
        *,
        settings: Settings,
        llm_client: LMStudioClient,
        tool_registry: ToolRegistry,
        database: Database,
    ) -> None:
        self.settings = settings
        self.llm_client = llm_client
        self.tool_registry = tool_registry
        self.database = database
        self.console = Console()
        self.set_mood_callback: Callable[[str], None] | None = None

    async def respond(self, user_message: str, system_prompt: str | None = None) -> str:
        # If no system prompt is provided, we use the identity prompt for the configured language
        if system_prompt is None:
            system_prompt = get_system_identity_prompt(self.settings.language)

        # Enable Gemma thinking if configured or detected
        if "gemma" in (self.settings.lm_studio_chat_model or "").lower():
            system_prompt = f"<|think|>\n{system_prompt}"

        # Get recent history for persistence
        history = await self.database.get_chat_history(limit=10)

        # Build initial messages with system prompt and history
        messages: list[dict] = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        saw_action = False
        for turn in range(self.settings.max_llm_turns_per_task):
            response = await self.llm_client.chat_completion(
                messages,
                tools=self.tool_registry.openai_tools(),
                integrations=self.settings.lm_studio_default_integrations,
                temperature=0.2,
                max_tokens=1024,
            )
            first_choice = response.choices[0]
            message = first_choice.message
            if message is None:
                raise RuntimeError("LM Studio returned no assistant message")

            assistant_payload = message.model_dump(exclude_none=True)
            messages.append(assistant_payload)

            content = message.content or ""
            
            # Handle long-chain native responses if present
            native_output = getattr(message, "native_output", None)
            if native_output and isinstance(native_output, list):
                saw_action = True
                for item in native_output:
                    itype = item.get("type")
                    if itype == "message":
                        icontent = item.get("content", "")
                        await self._process_thought_blocks(icontent)
                    elif itype == "tool_call":
                        name = item.get("tool", "tool")
                        args = item.get("arguments", {})
                        res = item.get("output", "")
                        await self._print_internal_action(f"{name}({args})")
                        await self._print_internal_result(str(res))
            else:
                # Standard processing
                await self._process_thought_blocks(content)

                # Handle native OpenAI tool calls
                tool_calls = getattr(message, "tool_calls", None) or []
                if tool_calls:
                    saw_action = True
                    for tool_call in tool_calls:
                        raw_arguments = tool_call.function.arguments or "{}"
                        arguments = json.loads(raw_arguments)
                        
                        await self._print_internal_action(f"{tool_call.function.name}({arguments})")
                        
                        result = await self.tool_registry.execute(tool_call.function.name, arguments)
                        logger.info("Executed tool %s", tool_call.function.name)
                        
                        result_json = orjson.dumps(result, option=orjson.OPT_INDENT_2).decode("utf-8")
                        await self._print_internal_result(result_json)

                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": result_json,
                            }
                        )
                    continue

            # Handle manual <tool>...</tool> tags (Legacy/Fallback)
            manual_actions = self._extract_all_manual_actions(content)
            if manual_actions:
                saw_action = True
                for tool_name, arguments in manual_actions:
                    await self._print_internal_action(f"{tool_name}({arguments})")
                    
                    logger.info("Executed manual tool %s", tool_name)
                    last_tool_result = await self.tool_registry.execute(tool_name, arguments)
                    
                    result_json = orjson.dumps(last_tool_result).decode('utf-8')
                    await self._print_internal_result(result_json)

                    # Feed result back as user message
                    messages.append({
                        "role": "user",
                        "content": f"Tool '{tool_name}' returned: {result_json}"
                    })
                continue

            # 4. Final output check
            if not content.strip():
                 raise RuntimeError("LM Studio returned an empty response")
            
            if not manual_actions and not tool_calls and not (native_output and any(i.get("type") == "tool_call" for i in native_output)):
                if saw_action:
                    return str(content).strip()
                
                # If we don't see any action tag and there's no content at all, it's just a silent turn.
                return str(content).strip()

        raise RuntimeError("Assistant exceeded the maximum LLM turns for this task")

    async def _process_thought_blocks(self, content: str) -> None:
        """Parses and prints all reasoning/thought blocks found in content."""
        # Detect MOOD if present in reasoning
        mood_match = re.search(r"\[MOOD\]\s*(\w+)", content, re.IGNORECASE)
        if mood_match and self.set_mood_callback:
            self.set_mood_callback(mood_match.group(1).capitalize())

        # 1. Gemma Style: <|channel>thought ... <channel|>
        gemma_pattern = r"<\s*\|\s*channel\s*>\s*thought(.*?)(?:<\s*channel\s*\|\s*>|$)"
        await self._print_internal_block(content, "THOUGHT", "grey50", gemma_pattern)

        # 2. Assessment Style: [ASSESSMENT] ...
        await self._print_internal_block(content, "ASSESSMENT", "grey50", r"\[ASSESSMENT\](.*?)(?:\[/ASSESSMENT\]|\[|$)")

        # 3. Thought Style: [THOUGHT] ...
        await self._print_internal_block(content, "THOUGHT", "grey50", r"\[THOUGHT\](.*?)(?:\[/THOUGHT\]|\[|$)")

    async def _print_internal_block(self, content: str, label: str, color: str, pattern: str) -> None:
        matches = re.findall(pattern, content, re.DOTALL)
        for m in matches:
            text = m.strip()
            if text:
                async with input_lock:
                    self.console.print(f"  [dim {color}]⮑ {label}: {text}[/dim {color}]")

    async def _print_internal_action(self, action_str: str) -> None:
        async with input_lock:
            self.console.print(f"  [bold yellow]⚙ {action_str}[/bold yellow]")

    async def _print_internal_result(self, result: str) -> None:
        # Show a truncated version of the result if it's too long
        display_result = truncate_middle(result, 1000)
        async with input_lock:
            self.console.print(f"  [dim cyan]↩ Result: {escape(display_result)}[/dim cyan]")

    async def _print_internal_talk(self, speech: str) -> None:
        # Special UI element for internal speech
        async with input_lock:
            self.console.print()
            self.console.print(Panel(
                speech,
                title="[bold pink]Airi[/bold pink]",
                border_style="pink",
                padding=(1, 2),
                expand=False
            ))

    def _extract_all_manual_actions(self, content: str) -> list[tuple[str, dict[str, Any]]]:
        """Extracts all <tool> value </tool> pairs in order, ensuring they aren't inside examples."""
        pattern = (
            r"(?<!: )<("
            r"recall|memorize|memorize_fact|idle|"
            r"lookup_active_threads|get_self_model|write_reflection|"
            r"create_or_update_thread|set_thread_status|update_thread_priority|merge_threads|"
            r"get_recent_observations"
            r")>(.*?)</\1>"
        )
        matches = re.findall(pattern, content, re.DOTALL)
        results = []
        for tool_name, value in matches:
            value_clean = value.strip()
            if value_clean.lower().startswith(("e.g.", "example", "mandatory", "protocol")):
                continue
                
            attrs = self._parse_manual_action_arguments(tool_name, value_clean)
            results.append((tool_name, attrs))
        return results

    def _extract_manual_action(self, content: str) -> tuple[str, dict] | None:
        actions = self._extract_all_manual_actions(content)
        return actions[-1] if actions else None

    def _parse_manual_action_arguments(self, tool_name: str, value_clean: str) -> dict[str, Any]:
        if tool_name == "recall":
            return {"query": value_clean}
        if tool_name == "memorize":
            return {"note": value_clean}
        if tool_name == "memorize_fact":
            if not value_clean.startswith("{"):
                raise ValueError("Manual tag <memorize_fact> requires JSON object content.")
            return json.loads(value_clean)
        if tool_name == "idle":
            return {"reason": value_clean}
        if tool_name in {"lookup_active_threads", "get_self_model"}:
            return {}
        if tool_name == "get_recent_observations":
            return {"limit": int(value_clean)} if value_clean else {}
        if tool_name == "write_reflection":
            if value_clean.startswith("{"):
                return json.loads(value_clean)
            return {"note": value_clean}
        if tool_name in {"create_or_update_thread", "set_thread_status", "update_thread_priority", "merge_threads"}:
            if not value_clean.startswith("{"):
                raise ValueError(f"Manual tag <{tool_name}> requires JSON object content.")
            return json.loads(value_clean)
        return {}
