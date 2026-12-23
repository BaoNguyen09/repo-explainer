"""Turn AI provider failures into short, stable reasons for analytics and retries."""

import anthropic
import httpx

CREDITS_EXHAUSTED = "credits_exhausted"
SPEND_LIMIT = "spend_limit"
RATE_LIMITED = "rate_limited"
OVERLOADED = "overloaded"
TIMEOUT = "timeout"
CONNECTION = "connection"
AUTH = "auth"
MODEL_NOT_FOUND = "model_not_found"
PROMPT_TOO_LONG = "prompt_too_long"
SERVER_ERROR = "server_error"

# Mid-stream errors arrive with HTTP 200, so the error type is checked before the status.
_REASON_BY_API_TYPE = {
    "billing_error": CREDITS_EXHAUSTED,
    "rate_limit_error": RATE_LIMITED,
    "overloaded_error": OVERLOADED,
    "timeout_error": TIMEOUT,
    "authentication_error": AUTH,
    "permission_error": AUTH,
    "not_found_error": MODEL_NOT_FOUND,
    "api_error": SERVER_ERROR,
}
_REASON_BY_STATUS = {
    401: AUTH,
    402: CREDITS_EXHAUSTED,
    403: AUTH,
    404: MODEL_NOT_FOUND,
    408: TIMEOUT,
    413: PROMPT_TOO_LONG,
    429: RATE_LIMITED,
    503: OVERLOADED,
    504: TIMEOUT,
    529: OVERLOADED,
}
# Providers also report an empty balance as a 400 or 429, where only the text tells it apart.
_CREDIT_MARKERS = ("credits are depleted", "credit balance is too low")


class AIResponseError(RuntimeError):
    """The provider answered, but with nothing the app can show."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def ai_error_reason(exc: BaseException) -> str:
    """Return a low-cardinality reason. Never includes the raw message, which can be private."""
    if isinstance(exc, AIResponseError):
        return exc.reason
    if isinstance(exc, (anthropic.APITimeoutError, httpx.TimeoutException)):
        return TIMEOUT
    if isinstance(exc, (anthropic.APIConnectionError, httpx.TransportError)):
        return CONNECTION

    text = str(exc).lower()
    if any(marker in text for marker in _CREDIT_MARKERS):
        return CREDITS_EXHAUSTED
    if getattr(exc, "error_code", None) == "enforced_spend_limit_reached":
        return SPEND_LIMIT
    if "prompt is too long" in text:
        return PROMPT_TOO_LONG

    api_type = getattr(exc, "type", None)
    if isinstance(api_type, str) and api_type in _REASON_BY_API_TYPE:
        return _REASON_BY_API_TYPE[api_type]

    # anthropic uses `status_code`, google-genai uses `code`.
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status, int):
        if status in _REASON_BY_STATUS:
            return _REASON_BY_STATUS[status]
        return SERVER_ERROR if status >= 500 else f"HTTP{status}"
    return type(exc).__name__
