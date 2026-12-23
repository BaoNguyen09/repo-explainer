from typing import Any, Optional

import anthropic

from backend import env, utils
from backend.ai.errors import AIResponseError
from backend.ai.providers.base import LLMProvider, StreamCallback

# These models reject `effort` and do not think unless asked to.
_MODELS_WITHOUT_EFFORT = (
    "claude-3",
    "claude-haiku-4-5",
    "claude-sonnet-4-5",
    "claude-sonnet-4-0",
    "claude-sonnet-4-2",  # dated Sonnet 4 IDs, e.g. claude-sonnet-4-20250514
    "claude-opus-4-0",
    "claude-opus-4-1",
    "claude-opus-4-2",  # dated Opus 4 IDs
)

# Thinking counts toward max_tokens. Callers size max_tokens for the answer alone,
# so add room for thinking or a small cap can run out before any text is written.
_THINKING_HEADROOM_TOKENS = 8_000

_REQUEST_TIMEOUT_S = 300.0

_CACHE = {"type": "ephemeral"}


class ClaudeProvider(LLMProvider):
    """Anthropic Claude implementation of the LLMProvider interface."""

    MODEL = env.MODEL

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key or env.ANTHROPIC_API_KEY
        self._client: Optional[anthropic.AsyncAnthropic] = None

    def _get_client(self) -> anthropic.AsyncAnthropic:
        """Reuse one client so calls share its connection pool."""
        if not self._api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set but Claude provider is selected")
        if self._client is None:
            # with_ai_retry owns retries. SDK retries on top would multiply the attempts.
            self._client = anthropic.AsyncAnthropic(
                api_key=self._api_key, max_retries=0, timeout=_REQUEST_TIMEOUT_S
            )
        return self._client

    def _model_params(self, max_tokens: int, effort: str) -> dict[str, Any]:
        if self.MODEL.startswith(_MODELS_WITHOUT_EFFORT):
            return {"model": self.MODEL, "max_tokens": max_tokens}
        return {
            "model": self.MODEL,
            "max_tokens": max_tokens + _THINKING_HEADROOM_TOKENS,
            "output_config": {"effort": effort},
        }

    def _chat_params(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]],
        max_tokens: int,
    ) -> dict[str, Any]:
        """Build a chat request.

        Every round of a turn must send the same system prompt and tools: that keeps the
        cached prefix valid, and the API can reject replayed thinking blocks otherwise.
        """
        params = {
            **self._model_params(max_tokens, effort="low"),
            # The system prompt holds the overview and file tree, and repeats on every round
            # and message. The top-level marker also caches the conversation so far.
            "system": [{"type": "text", "text": system, "cache_control": _CACHE}],
            "cache_control": _CACHE,
            "messages": [_to_claude_message(m) for m in messages],
        }
        if tools:
            params["tools"] = tools
        return params

    async def call_llm(
        self, system: str, user_content: str, max_tokens: int = 4096, thinking_level: str = "high"
    ) -> str:
        """
        Single LLM call. Returns the assistant text.

        `thinking_level` uses Gemini's scale. "low" maps to low effort; anything else maps
        to medium, the recommended starting point, because a visitor waits on these calls.
        """
        client = self._get_client()
        utils.logger.info("ClaudeProvider.call_llm(): Calling Anthropic API with model %s", self.MODEL)
        message = await client.messages.create(
            **self._model_params(max_tokens, effort="low" if thinking_level == "low" else "medium"),
            system=system,
            messages=[{"role": "user", "content": user_content}],
        )
        return self._read_text("call_llm", message)

    async def stream_llm(
        self,
        system: str,
        messages: list[dict[str, Any]],
        on_chunk: StreamCallback,
        max_tokens: int = 4096,
        tools: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        """Stream a text answer. `tools` describes earlier tool calls; no new ones are made."""
        client = self._get_client()
        params = self._chat_params(system, messages, tools, max_tokens)
        if tools:
            params["tool_choice"] = {"type": "none"}

        started = False
        try:
            async with client.messages.stream(**params) as stream:
                async for text in stream.text_stream:
                    if not text:
                        continue
                    started = True
                    await on_chunk(text)
                message = await stream.get_final_message()
        except anthropic.APIError as exc:
            if not started:
                raise
            # A retry would send the start of the answer to the visitor twice.
            raise AIResponseError(
                "stream_interrupted", "The answer was cut off. Please try again."
            ) from exc
        return self._read_text("stream_llm", message)

    async def call_llm_with_tools(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        """Run a Claude call that may return tool invocations."""
        client = self._get_client()
        utils.logger.info(
            "ClaudeProvider.call_llm_with_tools(): Calling Anthropic API with model %s and %d tools",
            self.MODEL,
            len(tools),
        )
        message = await client.messages.create(
            **self._chat_params(system, messages, tools, max_tokens)
        )

        if message.stop_reason == "tool_use":
            self._log_usage("call_llm_with_tools", message)
            calls = [
                {"id": block.id, "name": block.name, "input": block.input}
                for block in message.content
                if block.type == "tool_use"
            ]
            # raw_content keeps thinking blocks, which must go back with the tool results.
            return {"type": "tool_use", "calls": calls, "raw_content": message.content}

        return {"type": "text", "content": self._read_text("call_llm_with_tools", message)}

    def _read_text(self, call: str, message: Any) -> str:
        """Return the answer text, or raise when Claude declined or wrote none."""
        self._log_usage(call, message)
        if message.stop_reason == "refusal":
            raise AIResponseError("refusal", "The AI model declined to answer this request.")

        # Thinking blocks can come first, so select text blocks by type, not position.
        text = "".join(block.text for block in message.content if block.type == "text")
        if not text.strip():
            raise AIResponseError(
                "empty_response", "The AI model returned an empty answer. Please try again."
            )
        if message.stop_reason == "max_tokens":
            utils.logger.warning("ClaudeProvider.%s(): answer was cut off at max_tokens", call)
        return text

    def _log_usage(self, call: str, message: Any) -> None:
        usage = message.usage
        utils.logger.info(
            "ClaudeProvider.%s(): stop=%s input=%s cache_read=%s cache_write=%s output=%s",
            call,
            message.stop_reason,
            usage.input_tokens,
            usage.cache_read_input_tokens,
            usage.cache_creation_input_tokens,
            usage.output_tokens,
        )


def _to_claude_message(message: dict[str, Any]) -> dict[str, Any]:
    """Drop the `name` that chat_service adds to tool results for Gemini; Claude rejects it."""
    content = message["content"]
    if not isinstance(content, list):
        return message
    return {
        **message,
        "content": [
            {k: v for k, v in block.items() if k != "name"}
            if isinstance(block, dict) and block.get("type") == "tool_result"
            else block
            for block in content
        ],
    }
