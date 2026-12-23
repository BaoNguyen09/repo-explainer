"""Tests for failure reasons and the retry decisions built on them."""

import anthropic
import httpx
import httpx2
import pytest
from google.genai import errors as genai_errors

from backend.ai.errors import AIResponseError, ai_error_reason
from backend.ai.retry import is_retryable_ai_error

REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def _claude(status: int, api_type: str, message: str = "nope", code: str | None = None) -> Exception:
    error = {"type": api_type, "message": message, **({"details": {"error_code": code}} if code else {})}
    client = anthropic.Anthropic(api_key="test-key")
    body = {"type": "error", "error": error}
    response = httpx2.Response(status, request=REQUEST, json=body)
    return client._make_status_error(f"Error code: {status} - {body}", body=body, response=response)


def _gemini(code: int, status: str, message: str) -> Exception:
    return genai_errors.APIError(code, {"error": {"code": code, "status": status, "message": message}})


@pytest.mark.parametrize(
    "exc, reason, retryable",
    [
        (_claude(402, "billing_error"), "credits_exhausted", False),
        (_claude(400, "invalid_request_error", "Your credit balance is too low"), "credits_exhausted", False),
        (_claude(429, "rate_limit_error", code="enforced_spend_limit_reached"), "spend_limit", False),
        (_claude(429, "rate_limit_error"), "rate_limited", True),
        (_claude(529, "overloaded_error"), "overloaded", True),
        (_claude(200, "overloaded_error"), "overloaded", True),  # error sent mid-stream
        (_claude(500, "api_error"), "server_error", True),
        (_claude(401, "authentication_error"), "auth", False),
        (_claude(404, "not_found_error"), "model_not_found", False),
        (_claude(400, "invalid_request_error", "prompt is too long: 9 tokens"), "prompt_too_long", False),
        # The text contains "500", which the marker list alone would treat as retryable.
        (_claude(400, "invalid_request_error", "max_tokens: 500 is invalid"), "HTTP400", False),
        (anthropic.APITimeoutError(REQUEST), "timeout", True),
        (anthropic.APIConnectionError(request=REQUEST), "connection", True),
        (_gemini(402, "RESOURCE_EXHAUSTED", "Your prepayment credits are depleted."), "credits_exhausted", False),
        (_gemini(429, "RESOURCE_EXHAUSTED", "Your prepayment credits are depleted."), "credits_exhausted", False),
        (_gemini(429, "RESOURCE_EXHAUSTED", "Quota exceeded"), "rate_limited", True),
        (_gemini(503, "UNAVAILABLE", "High demand"), "overloaded", True),
        (httpx.ReadTimeout("slow"), "timeout", True),
        (AIResponseError("refusal", "declined"), "refusal", False),
        (RuntimeError("ANTHROPIC_API_KEY is not set"), "RuntimeError", False),
    ],
)
def test_reason_and_retry(exc, reason, retryable):
    assert ai_error_reason(exc) == reason
    assert is_retryable_ai_error(exc) is retryable
