"""Tests for ai_service.suggest_questions."""

import asyncio

import pytest

from backend import ai_service


class _FakeProvider:
    def __init__(self, response: str):
        self._response = response
        self.calls: list[dict] = []

    async def call_llm(self, system, user_content, max_tokens=4096, thinking_level="high"):
        self.calls.append({"max_tokens": max_tokens, "thinking_level": thinking_level})
        return self._response


def test_suggest_questions_uses_low_thinking_effort(monkeypatch):
    """Regression guard: 'high' thinking burns the token budget on reasoning before any
    question text, which is what caused suggestions to silently fall back to defaults."""
    provider = _FakeProvider("How does routing work?\nWhere is auth handled?\nExplain the test setup")
    monkeypatch.setattr(ai_service, "_get_provider", lambda: provider)
    asyncio.run(ai_service.suggest_questions("some explanation"))
    assert provider.calls[0]["thinking_level"] == "low"


def test_suggest_questions_discards_truncated_response(monkeypatch):
    """A cut-off response (fewer than 3 questions) must not surface a partial result."""
    monkeypatch.setattr(ai_service, "_get_provider", lambda: _FakeProvider("How does backend/chat_"))
    result = asyncio.run(ai_service.suggest_questions("some explanation"))
    assert result == []


def test_suggest_questions_returns_three_when_complete(monkeypatch):
    monkeypatch.setattr(
        ai_service,
        "_get_provider",
        lambda: _FakeProvider("How does routing work?\nWhere is auth handled?\nExplain the test setup"),
    )
    result = asyncio.run(ai_service.suggest_questions("some explanation"))
    assert result == ["How does routing work?", "Where is auth handled?", "Explain the test setup"]


@pytest.mark.parametrize(
    "reply, topic",
    [
        ("setup", "setup"),
        (" `Architecture`. ", "architecture"),
        ("How do I use my key sk-123?", "other"),  # a reply that repeats the question
        ("", "other"),
    ],
)
def test_classify_chat_topic_returns_only_known_labels(monkeypatch, reply, topic):
    monkeypatch.setattr(ai_service, "_get_provider", lambda: _FakeProvider(reply))
    assert asyncio.run(ai_service.classify_chat_topic("How do I use my key sk-123?")) == topic


def test_classify_chat_topic_failure_is_silent(monkeypatch, caplog):
    class _Broken:
        async def call_llm(self, *args, **kwargs):
            raise RuntimeError("bad request: my secret question")

    monkeypatch.setattr(ai_service, "_get_provider", _Broken)
    assert asyncio.run(ai_service.classify_chat_topic("my secret question")) is None
    assert "my secret question" not in caplog.text
