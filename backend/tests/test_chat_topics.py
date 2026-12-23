"""Tests for chat topic labels. Only a known label may ever leave classify_chat_topic."""

import asyncio

import pytest

from backend import ai_service


class _Replying:
    def __init__(self, reply: str):
        self._reply = reply

    async def call_llm(self, *args, **kwargs):
        return self._reply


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
    monkeypatch.setattr(ai_service, "_get_provider", lambda: _Replying(reply))
    assert asyncio.run(ai_service.classify_chat_topic("How do I use my key sk-123?")) == topic


def test_classify_chat_topic_failure_is_silent(monkeypatch, caplog):
    class _Broken:
        async def call_llm(self, *args, **kwargs):
            raise RuntimeError("bad request: my secret question")

    monkeypatch.setattr(ai_service, "_get_provider", _Broken)
    assert asyncio.run(ai_service.classify_chat_topic("my secret question")) is None
    assert "my secret question" not in caplog.text
