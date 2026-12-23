"""Tests for ClaudeProvider: the real SDK runs against a fake transport, so these check
the request JSON that goes out and the response shapes that come back."""

import asyncio
import json

import anthropic
import httpx2
import pytest

from backend import chat_service
from backend.ai.errors import AIResponseError
from backend.ai.providers.claude import ClaudeProvider
from backend.schema import RepoInfo

THINKING = {"type": "thinking", "thinking": "", "signature": "sig-1"}
TOOL_USE = {"type": "tool_use", "id": "toolu_1", "name": "read_file", "input": {"path": "README.md"}}


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


def _message(content: list[dict], stop_reason: str = "end_turn") -> dict:
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": content, "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


def _sse(events: list[dict]) -> httpx2.Response:
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def _stream_events(chunks: list[str]) -> list[dict]:
    return [
        {"type": "message_start", "message": _message([], None)},
        {"type": "content_block_start", "index": 0, "content_block": _text("")},
        *[
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": c}}
            for c in chunks
        ],
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 5},
        },
        {"type": "message_stop"},
    ]


@pytest.fixture
def make_provider(monkeypatch):
    """Return a provider that answers from a list of responses, plus the requests it sent."""

    def make(responses: list, model: str = "claude-haiku-5-5"):
        sent: list[dict] = []
        queue = list(responses)

        def handler(request: httpx2.Request) -> httpx2.Response:
            sent.append(json.loads(request.content))
            response = queue.pop(0)
            return response if isinstance(response, httpx2.Response) else httpx2.Response(200, json=response)

        monkeypatch.setattr(ClaudeProvider, "MODEL", model)
        provider = ClaudeProvider(api_key="test-key")
        provider._client = anthropic.AsyncAnthropic(
            api_key="test-key",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )
        return provider, sent

    return make


def test_call_llm_skips_leading_thinking_block(make_provider):
    provider, _ = make_provider([_message([THINKING, _text("Hello")])])
    assert asyncio.run(provider.call_llm("sys", "hi")) == "Hello"


@pytest.mark.parametrize("level, effort", [("low", "low"), ("high", "medium")])
def test_call_llm_maps_thinking_level_and_leaves_room_to_think(make_provider, level, effort):
    provider, sent = make_provider([_message([_text("ok")])])
    asyncio.run(provider.call_llm("sys", "hi", max_tokens=500, thinking_level=level))
    assert sent[0]["output_config"] == {"effort": effort}
    assert sent[0]["max_tokens"] > 4_000


def test_older_models_get_no_effort(make_provider):
    """Haiku 4.5 rejects `effort`, and MODEL may still point at it."""
    provider, sent = make_provider([_message([_text("ok")])], model="claude-haiku-4-5-20251001")
    asyncio.run(provider.call_llm("sys", "hi", max_tokens=500))
    assert "output_config" not in sent[0]
    assert sent[0]["max_tokens"] == 500


@pytest.mark.parametrize(
    "message, reason",
    [
        (_message([], "refusal"), "refusal"),
        (_message([_text("Partial")], "refusal"), "refusal"),
        (_message([THINKING], "max_tokens"), "empty_response"),
        (_message([]), "empty_response"),
    ],
)
def test_answers_without_usable_text_raise(make_provider, message, reason):
    provider, _ = make_provider([message])
    with pytest.raises(AIResponseError) as exc:
        asyncio.run(provider.call_llm("sys", "hi"))
    assert exc.value.reason == reason


def _run_chat(monkeypatch, provider, **kwargs):
    async def fake_execute_tool(name, tool_input, github, repo):
        return "file contents"

    monkeypatch.setattr(chat_service, "_get_provider", lambda: provider)
    monkeypatch.setattr(chat_service, "execute_tool", fake_execute_tool)
    return asyncio.run(
        chat_service.chat_with_repo(
            repo=RepoInfo(owner="octocat", repo_name="Hello-World"),
            session_history=[], user_message="What is this?", cached_explanation="overview",
            directory_tree="tree", github=None, **kwargs,
        )
    )


def test_chat_tool_round_sends_valid_history(make_provider, monkeypatch):
    provider, sent = make_provider(
        [_message([THINKING, TOOL_USE], "tool_use"), _message([THINKING, _text("It is a demo.")])]
    )
    assert _run_chat(monkeypatch, provider) == "It is a demo."

    first, second = sent
    # The thinking block goes back unchanged, and Claude never sees Gemini's `name` field.
    assert second["messages"][1]["content"][0] == THINKING
    assert second["messages"][2]["content"] == [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "file contents"}
    ]
    # A changed prefix would miss the cache and can invalidate the thinking block.
    assert second["system"] == first["system"]
    assert second["tools"] == first["tools"]
    assert second["messages"][:1] == first["messages"]
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_chat_final_answer_keeps_tools_but_blocks_new_calls(make_provider, monkeypatch):
    """The API rejects tool blocks in the history when the request defines no tools."""
    monkeypatch.setattr(chat_service.env, "CHAT_MAX_TOOL_ROUNDS", 1)
    provider, sent = make_provider(
        [_message([TOOL_USE], "tool_use"), _sse(_stream_events(["It is ", "a demo."]))]
    )
    chunks: list[str] = []

    async def on_chunk(text: str) -> None:
        chunks.append(text)

    assert _run_chat(monkeypatch, provider, chunk_callback=on_chunk) == "It is a demo."
    assert chunks == ["It is ", "a demo."]
    assert sent[1]["tools"] == sent[0]["tools"]
    assert sent[1]["tool_choice"] == {"type": "none"}


def test_stream_cut_off_midway_is_not_retried(make_provider, monkeypatch):
    """A retry after the first chunk would show the visitor the start of the answer twice."""
    monkeypatch.setattr(chat_service.env, "CHAT_MAX_TOOL_ROUNDS", 0)
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    provider, sent = make_provider([_sse([*_stream_events(["It is "])[:3], error])])
    with pytest.raises(AIResponseError) as exc:
        _run_chat(monkeypatch, provider)
    assert exc.value.reason == "stream_interrupted"
    assert len(sent) == 1
