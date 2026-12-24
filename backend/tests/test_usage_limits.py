"""Tests for the shared daily budget, the visitor shares and the messages about them."""

import asyncio
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend import chat_service, env, main, usage_limits
from backend.usage_limits import CHAT, EXPLAIN, get_usage, refund, spend

NOON = datetime(2026, 1, 5, 12, 0, tzinfo=timezone.utc)
MESSAGE = {"type": "message", "content": "Hi", "history": [], "explanation": "Overview", "style": "normal"}


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch):
    monkeypatch.setattr(usage_limits, "_now", lambda: NOON)
    monkeypatch.setattr(env, "REQUESTS_PER_MINUTE", 10_000)
    monkeypatch.setattr(env, "DAILY_POINT_BUDGET", 300)


async def _use_site(points: int) -> None:
    """Spend site budget as other visitors, one address each."""
    for index in range(points):
        await usage_limits._add(usage_limits._day_ttls(f"other-{index}", f"other-ip-{index}", NOON), 1)


async def test_visitor_stops_at_their_share_and_others_continue():
    results = [(await spend(CHAT, "greedy", "ip-1")).allowed for _ in range(61)]
    assert results == [True] * 60 + [False]

    denied = await spend(CHAT, "greedy", "ip-1")
    assert denied.reason == "reached"
    assert denied.message == "You have used your free share for today. It resets in about 12 hours."
    assert denied.retry_after == 12 * 3600
    assert (await spend(CHAT, "someone-else", "ip-2")).allowed


@pytest.mark.parametrize(("site_used", "share"), [(0, 60), (179, 60), (180, 20), (269, 20), (270, 6), (299, 6), (300, 0)])
def test_share_shrinks_as_the_budget_runs_down(site_used, share):
    assert usage_limits.visitor_share(site_used) == share


async def test_busy_day_warns_before_the_limit():
    await _use_site(180)
    usage = await get_usage("new", "ip-new")
    assert (usage.level, usage.remaining) == ("busy", 20)
    assert "smaller share" in usage.message
    assert "20 chat messages or 6 explanations" in usage.message


async def test_low_share_warns_and_full_share_does_not():
    assert (await get_usage("v", "ip")).message is None
    for _ in range(18):
        await spend(EXPLAIN, "v", "ip")
    usage = await get_usage("v", "ip")
    assert (usage.level, usage.remaining) == ("low", 6)
    assert usage.message == "You have 6 chat messages or 2 explanations left today. Your share resets in about 12 hours."


async def test_site_never_spends_more_than_its_budget():
    allowed = 0
    for index in range(400):
        allowed += (await spend(CHAT, f"v{index}", f"ip{index}")).allowed
    assert allowed == 300
    usage = await get_usage("late", "ip-late")
    assert usage.level == "paused"
    assert "comes back in about 12 hours" in usage.message


async def test_changing_the_browser_id_does_not_escape_the_address_limit():
    allowed = [(await spend(CHAT, f"fake-{i}", "same-ip")).allowed for i in range(130)]
    assert sum(allowed) == 120
    assert "Your network" in (await get_usage("fake-new", "same-ip")).message


async def test_explanation_needs_three_points_but_chat_still_works():
    for _ in range(58):
        await spend(CHAT, "v", "ip")
    denied = await spend(EXPLAIN, "v", "ip")
    assert not denied.allowed
    assert "You can still send 2 chat messages." in denied.message
    assert (await spend(CHAT, "v", "ip")).allowed


async def test_refund_and_denied_requests_cost_nothing():
    await spend(EXPLAIN, "v", "ip")
    await refund(EXPLAIN, "v", "ip")
    assert (await get_usage("v", "ip")).remaining == 60


async def test_burst_limit_says_when_to_try_again(monkeypatch):
    monkeypatch.setattr(env, "REQUESTS_PER_MINUTE", 5)
    results = [await spend(CHAT, "fast", "ip") for _ in range(6)]
    assert [r.allowed for r in results] == [True] * 5 + [False]
    assert results[-1].reason == "burst"
    assert results[-1].message == "That was a lot at once. Please try again in 60 seconds."
    assert (await get_usage("fast", "ip")).remaining == 55


async def test_parallel_requests_cannot_pass_the_limit_together():
    results = await asyncio.gather(*(spend(CHAT, "v", "ip") for _ in range(100)))
    assert sum(r.allowed for r in results) <= 60


async def test_counts_in_memory_when_redis_is_down(monkeypatch):
    monkeypatch.setattr(env, "REDIS_URL", "redis://127.0.0.1:1")
    monkeypatch.setattr(usage_limits, "_redis", None)
    assert (await spend(CHAT, "v", "ip")).allowed
    assert (await get_usage("v", "ip")).remaining == 59


def test_usage_endpoint_reports_the_visitors_share():
    body = TestClient(main.app).get("/usage", params={"distinct_id": "browser-1"}).json()
    assert body == {"level": "ok", "remaining": 60, "message": None, "resets_at": "2026-01-06T00:00:00+00:00"}


def test_stream_sends_the_limit_message_as_an_event(monkeypatch):
    monkeypatch.setattr(env, "DAILY_POINT_BUDGET", 0)
    client = TestClient(main.app)
    response = client.get("/octocat/Hello-World/stream")
    assert response.status_code == 200
    event, data = response.text.strip().split("\n")
    assert event == "event: error"
    assert json.loads(data.removeprefix("data: "))["code"] == "limit"

    response = client.get("/octocat/Hello-World")
    assert response.status_code == 429
    assert response.headers["retry-after"] == str(12 * 3600)


def test_stream_refunds_a_repo_that_cannot_be_validated(monkeypatch):
    class _Offline:
        async def __aenter__(self):
            raise RuntimeError("offline")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **kwargs: _Offline())
    client = TestClient(main.app)
    assert "Could not validate" in client.get("/octocat/Hello-World/stream").text
    assert client.get("/usage").json()["remaining"] == 60


def test_paused_site_makes_no_suggested_questions(monkeypatch):
    monkeypatch.setattr(env, "DAILY_POINT_BUDGET", 0)
    response = TestClient(main.app).post("/o/r/suggested-questions", json={"explanation": "Overview"})
    assert response.json() == {"questions": []}


def _mock_chat(monkeypatch, answer):
    async def tree(self, repo_info, depth):
        return "tree"

    monkeypatch.setattr(main.GitHubTools, "fetch_directory_tree_with_depth", tree)
    monkeypatch.setattr(chat_service, "chat_with_repo", answer)


def test_chat_counts_answers_and_refunds_failures(monkeypatch):
    async def answer(**kwargs):
        return "Hello"

    async def broken(**kwargs):
        raise RuntimeError("model is down")

    client = TestClient(main.app)
    with client.websocket_connect("/o/r/chat?distinct_id=browser-1") as websocket:
        _mock_chat(monkeypatch, answer)
        # More than the old cap of 20 messages for each connection.
        for _ in range(21):
            websocket.send_json(MESSAGE)
            assert websocket.receive_json()["type"] == "result"
        _mock_chat(monkeypatch, broken)
        websocket.send_json(MESSAGE)
        assert websocket.receive_json()["type"] == "error"
    assert client.get("/usage", params={"distinct_id": "browser-1"}).json()["remaining"] == 39


def test_chat_limit_message_is_marked_as_a_limit(monkeypatch):
    monkeypatch.setattr(env, "DAILY_POINT_BUDGET", 0)
    with TestClient(main.app).websocket_connect("/o/r/chat") as websocket:
        websocket.send_json(MESSAGE)
        reply = websocket.receive_json()
    assert (reply["type"], reply["code"]) == ("error", "limit")
    assert "paused" in reply["detail"]
