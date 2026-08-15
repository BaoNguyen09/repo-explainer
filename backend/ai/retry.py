"""Shared retry helpers for transient upstream AI service failures."""

import asyncio
from inspect import isawaitable
from typing import Any, Awaitable, Callable, TypeVar

import httpx

from backend import env, utils

T = TypeVar("T")

# Total number of tries (including the first) when the caller doesn't pass
# `attempts` and the env doesn't configure a value. A 503 from the provider is
# common on the free tier, so we lean on retries rather than surfacing the raw
# error to the user.
DEFAULT_AI_MAX_ATTEMPTS = 10

RETRYABLE_ERROR_MARKERS = (
    "429",
    "500",
    "502",
    "503",
    "504",
    "UNAVAILABLE",
    "RESOURCE_EXHAUSTED",
    "TOO MANY REQUESTS",
    "RATE LIMIT",
    "HIGH DEMAND",
    "TRY AGAIN LATER",
    "TIMED OUT",
    "TIMEOUT",
    "CONNECTION RESET",
    "SERVICE UNAVAILABLE",
    "OVERLOADED",
)


class AIProviderError(Exception):
    """Transient AI provider failure that is safe to surface to the user.

    The message is intentionally generic: it never includes the upstream
    response text, so callers can hand `str(exc)` straight to the UI.
    """


def is_retryable_ai_error(exc: Exception) -> bool:
    """Best-effort detection for transient provider/API failures."""
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)):
        return True

    text = str(exc).upper()
    return any(marker in text for marker in RETRYABLE_ERROR_MARKERS)


def _track_retry(event: str, **properties) -> None:
    """Fire-and-forget PostHog capture for retry outcomes (no-op if client disabled).

    Local import avoids a circular import: retry.py <- ai_service.py <- main.py.
    """
    try:
        from backend.main import posthog_client

        if not posthog_client:
            return
        posthog_client.capture(distinct_id="server", event=event, properties=properties)
    except Exception:
        utils.logger.exception("with_ai_retry: failed to capture %s", event)


async def _notify_retry(
    on_retry: Callable[[int, int], Any], attempt: int, max_attempts: int
) -> None:
    """Best-effort surface of a retry to the user; a bad callback must not break the retry loop."""
    try:
        result = on_retry(attempt, max_attempts)
        if isawaitable(result):
            await result
    except Exception:  # noqa: BLE001
        utils.logger.exception("with_ai_retry: on_retry callback failed")


async def with_ai_retry(
    operation_name: str,
    operation: Callable[[], Awaitable[T]],
    attempts: int | None = None,
    on_retry: Callable[[int, int], Any] | None = None,
) -> T:
    """Retry transient AI failures with short exponential backoff.

    - `attempts`: total number of tries (including the first). Defaults to
      `env.AI_SERVICE_MAX_RETRIES` or `DEFAULT_AI_MAX_ATTEMPTS` (10).
    - `on_retry`: optional callback `(attempt, max_attempts)` invoked after a
      failed attempt that is about to be retried, so the app can tell the user
      what's happening instead of silently waiting.

    When a transient error survives all attempts we raise a generic, user-safe
    `AIProviderError` rather than the raw provider exception.
    """
    max_attempts = (
        attempts if attempts is not None else env.AI_SERVICE_MAX_RETRIES or DEFAULT_AI_MAX_ATTEMPTS
    )
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            result = await operation()
            if attempt > 1:
                _track_retry("ai_retry_recovered", operation=operation_name, attempts_used=attempt)
            return result
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if not is_retryable_ai_error(exc):
                # Not a transient failure: let the caller handle/translate it.
                raise

            if attempt == max_attempts:
                _track_retry("ai_retry_exhausted", operation=operation_name, attempts=attempt)
                # Keep the detail in the server log only; the user gets the clean message.
                utils.logger.error(
                    "AI retries exhausted for %s after %d attempts: %s",
                    operation_name,
                    max_attempts,
                    exc,
                )
                raise AIProviderError(
                    f"The AI service is temporarily unavailable. We tried {max_attempts} "
                    "times and it's still busy, so we couldn't finish this. "
                    "Please try again in a few moments."
                ) from exc

            # Transient and not the final attempt: back off, tell the user, then retry.
            delay_s = 0.75 * (2 ** (attempt - 1))
            utils.logger.warning(
                "AI retry: %s failed on attempt %d/%d, retrying in %.2fs: %s",
                operation_name,
                attempt,
                max_attempts,
                delay_s,
                exc,
            )
            if on_retry is not None:
                await _notify_retry(on_retry, attempt, max_attempts)
            await asyncio.sleep(delay_s)

    if last_error is not None:
        raise last_error
    raise RuntimeError(f"{operation_name} failed without raising an exception")
