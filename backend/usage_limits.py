"""
Daily usage limits that share one small AI budget fairly between visitors.

Every AI request costs points. The site has a daily point budget, and each
visitor gets a share that shrinks as the site's budget runs down, so a few heavy
users cannot spend it all. Counts reset at midnight UTC.

Counts live in Redis when REDIS_URL is set, so a restart does not reset them.
Without Redis, or when Redis is down, they live in this process.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from redis import asyncio as redis_asyncio

from backend import env, utils

CHAT = "chat"
EXPLAIN = "explain"
COST = {CHAT: 1, EXPLAIN: 3}

# (site budget used so far, points each visitor may use today)
VISITOR_SHARES = ((0.6, 60), (0.9, 20), (1.0, 6))
FULL_SHARE = VISITOR_SHARES[0][1]
# Visitor ids come from the browser and are easy to fake, so cap each address too.
IP_DAILY_POINTS = 120
# Warn a visitor when this many points are left.
LOW_POINTS = 6

_WINDOW_SECONDS = 60
_memory: dict[str, tuple[int, float]] = {}
_redis: Optional[redis_asyncio.Redis] = None


@dataclass(frozen=True)
class Usage:
    """What one visitor can still do today, with a message to show them if needed."""

    level: str  # "ok", "low", "busy", "reached" or "paused"
    remaining: int
    message: Optional[str]
    resets_at: str


@dataclass(frozen=True)
class Decision:
    """Whether one request may run. `reason` and `message` are set when it may not."""

    allowed: bool
    reason: Optional[str] = None
    message: Optional[str] = None
    retry_after: int = 0


# —— Counters ——


def _memory_add(ttls: dict[str, int], amount: int) -> list[int]:
    now = time.time()
    if len(_memory) > 1000:
        for key in [k for k, (_, expires) in _memory.items() if expires <= now]:
            del _memory[key]
    totals = []
    for key, ttl in ttls.items():
        value, expires = _memory.get(key, (0, 0.0))
        if expires <= now:
            value, expires = 0, now + ttl
        _memory[key] = (value + amount, expires)
        totals.append(value + amount)
    return totals


async def _add(ttls: dict[str, int], amount: int) -> list[int]:
    """Add `amount` to each counter in one step and return the new totals."""
    global _redis
    if env.REDIS_URL:
        try:
            if _redis is None:
                _redis = redis_asyncio.from_url(
                    env.REDIS_URL,
                    socket_timeout=2,
                    socket_connect_timeout=2,
                    health_check_interval=30,
                )
            async with _redis.pipeline(transaction=True) as pipe:
                for key, ttl in ttls.items():
                    pipe.incrby(key, amount)
                    pipe.expire(key, ttl)
                results = await pipe.execute()
            return results[::2]
        except Exception:
            utils.logger.exception("Usage limits: Redis failed, counting in memory")
    return _memory_add(ttls, amount)


# —— Rules ——


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _next_reset(now: datetime) -> datetime:
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def _day_ttls(visitor: str, ip: str, now: datetime) -> dict[str, int]:
    prefix = f"repex:{now:%Y-%m-%d}"
    # Keep each counter slightly past midnight, then let it expire.
    ttl = int((_next_reset(now) - now).total_seconds()) + 3600
    return {f"{prefix}:site": ttl, f"{prefix}:visitor:{visitor}": ttl, f"{prefix}:ip:{ip}": ttl}


def visitor_share(site_used: int) -> int:
    """Points each visitor may use today, given how much of the budget is gone."""
    for threshold, share in VISITOR_SHARES:
        if site_used < env.DAILY_POINT_BUDGET * threshold:
            return share
    return 0


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _in_time(now: datetime) -> str:
    minutes = max(1, int((_next_reset(now) - now).total_seconds() // 60))
    if minutes < 60:
        return f"in {_count(minutes, 'minute')}"
    return f"in about {_count(round(minutes / 60), 'hour')}"


def _left(points: int) -> str:
    messages = _count(points, "chat message")
    explanations = points // COST[EXPLAIN]
    if not explanations:
        return messages
    return f"{messages} or {_count(explanations, 'explanation')}"


def _describe(site: int, visitor: int, ip: int, now: datetime) -> Usage:
    """Turn the day's totals into what the visitor has left and what to tell them."""
    resets_at = _next_reset(now).isoformat()
    when = _in_time(now)
    site_left = env.DAILY_POINT_BUDGET - site
    if site_left <= 0:
        return Usage(
            "paused",
            0,
            "Repo Explainer has used up its free budget for today, so new answers are paused. "
            f"It comes back {when}. Repos you already explained in this browser still open.",
            resets_at,
        )

    share = visitor_share(site)
    remaining = max(0, min(share - visitor, IP_DAILY_POINTS - ip, site_left))
    if remaining == 0 and ip >= IP_DAILY_POINTS:
        message = f"Your network has used its free share for today. It resets {when}."
        return Usage("reached", 0, message, resets_at)
    if remaining == 0:
        busy = " It is a busy day, so shares are smaller than usual." if share < FULL_SHARE else ""
        message = f"You have used your free share for today.{busy} It resets {when}."
        return Usage("reached", 0, message, resets_at)
    if share < FULL_SHARE:
        message = (
            "Repo Explainer is busy today, so everyone gets a smaller share. "
            f"You have {_left(remaining)} left. Your share resets {when}."
        )
        return Usage("busy", remaining, message, resets_at)
    if remaining <= LOW_POINTS:
        return Usage("low", remaining, f"You have {_left(remaining)} left today. Your share resets {when}.", resets_at)
    return Usage("ok", remaining, None, resets_at)


# —— Public API ——


async def get_usage(visitor: str, ip: str) -> Usage:
    """Read what a visitor has left, without spending anything."""
    now = _now()
    return _describe(*await _add(_day_ttls(visitor, ip, now), 0), now)


async def spend(action: str, visitor: str, ip: str) -> Decision:
    """Take the points for one request, or explain why it cannot run."""
    now = _now()
    cost = COST[action]

    window, elapsed = divmod(int(now.timestamp()), _WINDOW_SECONDS)
    [recent] = await _add({f"repex:burst:{action}:{visitor}:{window}": _WINDOW_SECONDS}, 1)
    if recent > env.REQUESTS_PER_MINUTE:
        wait = _WINDOW_SECONDS - elapsed
        message = f"That was a lot at once. Please try again in {_count(wait, 'second')}."
        return Decision(False, "burst", message, wait)

    # Add first, then check. Parallel requests then cannot all pass on the same old total.
    ttls = _day_ttls(visitor, ip, now)
    before = [total - cost for total in await _add(ttls, cost)]
    usage = _describe(*before, now)
    if usage.remaining >= cost:
        return Decision(True)

    await _add(ttls, -cost)
    message = usage.message
    if usage.remaining:
        message = (
            "You do not have enough left today for another explanation. "
            f"You can still send {_count(usage.remaining, 'chat message')}. Your share resets {_in_time(now)}."
        )
    retry_after = int((_next_reset(now) - now).total_seconds())
    return Decision(False, usage.level if not usage.remaining else "reached", message, retry_after)


async def refund(action: str, visitor: str, ip: str) -> None:
    """Give back the points for a request that failed."""
    await _add(_day_ttls(visitor, ip, _now()), -COST[action])
