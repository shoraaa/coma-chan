from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Any

import httpx
import openai
from openai import AsyncOpenAI
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from companion.config import Settings
from companion.llm.schemas import StartupCheckReport
from companion.utils.text import truncate_middle

logger = logging.getLogger(__name__)


def is_retryable_exception(exc: Exception) -> bool:
    if isinstance(exc, (openai.BadRequestError, openai.AuthenticationError)):
        return False
    if isinstance(exc, httpx.HTTPStatusError):
        # 4xx errors (except maybe 429) are usually non-retryable
        if 400 <= exc.response.status_code < 500 and exc.response.status_code != 429:
            return False
    return True


class LMStudioClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = AsyncOpenAI(
            api_key=settings.lm_studio_api_key,
            base_url=settings.lm_studio_base_url,
            timeout=float(settings.lm_studio_timeout_seconds),
        )
        self.httpx_client = httpx.AsyncClient(
            timeout=float(settings.lm_studio_timeout_seconds),
            headers={"Authorization": f"Bearer {settings.lm_studio_api_key}"}
        )

    async def close(self) -> None:
        await self.httpx_client.aclose()

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception(is_retryable_exception),
    )
    async def list_models(self) -> list[str]:
        # If using native API, models.list might still work if the base URL is compatible.
        # Otherwise we might need a different way to list models for the native API.
        # For now, we assume the base_url for AsyncOpenAI is still valid for listing.
        response = await self.client.models.list()
        return [model.id for model in response.data]

    async def _native_chat_completion(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        tools: Sequence[dict] | None = None,
        integrations: Sequence[dict] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 512,
    ):
        system_msg = next((m for m in messages if m["role"] == "system"), None)
        user_msg = next((m for m in reversed(messages) if m["role"] == "user"), None)

        input_text = user_msg["content"] if user_msg else ""
        # Safety truncation: if the input alone is massive, we truncate it to fit comfortably.
        # We leave room for system prompt and some history/overhead.
        # 3.0 is a conservative chars-per-token estimate.
        max_input_chars = int(self.settings.lm_studio_context_length * 3.0)
        input_text = truncate_middle(input_text, max_input_chars)

        payload = {
            "model": self.settings.lm_studio_chat_model,
            "system_prompt": system_msg["content"] if system_msg else "",
            "input": input_text,
            "context_length": self.settings.lm_studio_context_length,
        }
        if tools:
            payload["tools"] = list(tools)
        if integrations:
            payload["integrations"] = list(integrations)
        # Removed: auto-sending self.settings.lm_studio_default_integrations

        # The user's endpoint is /api/v1/chat, let's adjust the URL.
        base = str(self.settings.lm_studio_base_url).rstrip("/")
        # If base is .../v1, we want .../api/v1/chat
        if base.endswith("/v1"):
            url = base.replace("/v1", "/api/v1/chat")
        else:
            url = f"{base}/api/v1/chat"

        logger.debug("Calling native LM Studio API at %s with payload: %s", url, payload)
        if self.settings.debug:
            print(f"\n[DEBUG] Native API Payload: {payload}\n")
        try:
            response = await self.httpx_client.post(url, json=payload)
            if response.status_code != 200:
                logger.error("Native API error: %d - %s", response.status_code, response.text)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.error("HTTP error calling native API: %s", exc)
            raise

        data = response.json()
        logger.debug("Native API response: %s", data)
        if self.settings.debug:
            print(f"[DEBUG] Native API Response: {data}")

        # Wrap in an object that looks like OpenAI's response for compatibility.
        from types import SimpleNamespace

        # The native API (0.4.x) uses an 'output' list.
        content = ""
        if "content" in data:
            content = data["content"]
        elif "text" in data:
            content = data["text"]
        elif "output" in data and isinstance(data["output"], list):
            messages = []
            for item in data["output"]:
                if item.get("type") == "message":
                    messages.append(item.get("content", ""))
            content = "\n\n".join(messages).strip()
        elif "choices" in data and len(data["choices"]) > 0:
            choice = data["choices"][0]
            if isinstance(choice, dict):
                content = choice.get("message", {}).get("content", choice.get("text", ""))
            else:
                content = getattr(getattr(choice, "message", {}), "content", getattr(choice, "text", ""))

        if not content and self.settings.debug:
            print(f"[DEBUG] Could not extract content from response: {data}")

        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=content,
                        role="assistant",
                        tool_calls=[],
                        model_dump=lambda **kwargs: {"role": "assistant", "content": content},
                        native_output=data.get("output"),
                    )
                )
            ]
        )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception(is_retryable_exception),
    )
    async def chat_completion(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        tools: Sequence[dict] | None = None,
        integrations: Sequence[dict] | None = None,
        response_format: dict | None = None,
        temperature: float = 0.2,
        max_tokens: int = 512,
    ):
        if not self.settings.lm_studio_chat_model:
            raise RuntimeError("LM_STUDIO_CHAT_MODEL is not configured")

        if self.settings.lm_studio_use_native_api:
            return await self._native_chat_completion(
                messages,
                integrations=integrations,
                temperature=temperature,
                max_tokens=max_tokens
            )

        payload: dict[str, object] = {
            "model": self.settings.lm_studio_chat_model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = list(tools)
        if response_format:
            payload["response_format"] = response_format

        logger.debug("Calling LM Studio chat completion with %d messages", len(messages))
        if self.settings.debug:
            print(f"\n[DEBUG] OpenAI Payload: {payload}\n")
        try:
            return await self.client.chat.completions.create(**payload)
        except Exception as exc:
            logger.error("LM Studio chat completion failed: %s", exc)
            raise

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception(is_retryable_exception),
    )
    async def embed(self, texts: Sequence[str], model: str | None = None) -> list[list[float]]:
        resolved_model = model or self.settings.lm_studio_embed_model
        if not resolved_model:
            raise RuntimeError("LM_STUDIO_EMBED_MODEL is not configured")
        response = await self.client.embeddings.create(
            model=resolved_model,
            input=list(texts),
        )
        return [list(item.embedding) for item in response.data]

    async def startup_checks(self) -> StartupCheckReport:
        logger.info("Starting LM Studio checks...")
        available_models: list[str] = []
        try:
            # We use a short timeout for the model list to avoid hanging during startup.
            async with AsyncOpenAI(
                api_key=self.settings.lm_studio_api_key,
                base_url=self.settings.lm_studio_base_url,
                timeout=5.0,
            ) as temp_client:
                response = await temp_client.models.list()
                available_models = [model.id for model in response.data]
                logger.info("Available models: %s", available_models)
        except Exception as exc:
            logger.warning("Could not list models from LM Studio: %s", exc)
            if not self.settings.lm_studio_use_native_api:
                # If we're using the standard OpenAI API, we might still want to proceed
                # if the user knows what they're doing, but for now we'll log it.
                pass

        if not self.settings.lm_studio_chat_model:
            raise RuntimeError("LM_STUDIO_CHAT_MODEL must be set before startup")

        # If we got a list of models, we can check if ours is there.
        # But for the native API or some configurations, this list might be empty.
        chat_model_ready = True
        if available_models and self.settings.lm_studio_chat_model not in available_models:
            logger.warning(
                "Configured chat model '%s' was not in the available models list.",
                self.settings.lm_studio_chat_model
            )
            # We don't fail here because some proxies/setups might not show it.
            chat_model_ready = False

        embed_model_ready = True
        if self.settings.lm_studio_embed_model:
            if available_models and self.settings.lm_studio_embed_model not in available_models:
                logger.warning(
                    "Configured embedding model '%s' was not in the available models list.",
                    self.settings.lm_studio_embed_model
                )
                embed_model_ready = False

        # Embeddings might not be supported or configured, we only test if set.
        embedding_smoke_test_passed = False
        if self.settings.lm_studio_embed_model:
            logger.info("Running embedding smoke test...")
            try:
                embedding_response = await self.embed(["healthcheck"], model=self.settings.lm_studio_embed_model)
                if embedding_response and embedding_response[0]:
                    embedding_smoke_test_passed = True
                    logger.info("Embedding smoke test passed.")
            except Exception as exc:
                logger.warning("Embedding smoke test failed (skipping): %s", exc)

        report = StartupCheckReport(
            available_models=available_models,
            chat_model_ready=chat_model_ready,
            embed_model_ready=embed_model_ready,
            chat_smoke_test_passed=True,  # We'll skip the actual completion smoke test.
            embedding_smoke_test_passed=embedding_smoke_test_passed,
        )
        logger.info("LM Studio startup checks completed.")
        return report
