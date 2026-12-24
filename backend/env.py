"""
env vars.
"""

import os
from dotenv import load_dotenv

load_dotenv()

LOGGER_LEVEL: str = os.environ.get("LOG_LEVEL", "INFO")
ANTHROPIC_API_KEY: str = os.environ.get("ANTHROPIC_API_KEY", "")
TZ: str = os.environ.get("TZ", "UTC")
GITHUB_TOKEN: str = os.environ.get("GITHUB_TOKEN", "")
GEMINI_API_KEY: str = os.environ.get("GEMINI_API_KEY", "")

# Which AI provider to use for explanations and file selection.
# Supported values: "claude" (default), "gemini".
AI_PROVIDER: str = os.environ.get("AI_PROVIDER", "claude")
MODEL: str = os.environ.get("MODEL", "claude-haiku-4-5-20251001")

# CORS origins - comma-separated list of allowed origins
# Default: localhost for development
CORS_ORIGINS: str = os.environ.get("CORS_ORIGINS", "http://localhost:5173")

# PostHog analytics
POSTHOG_API_KEY: str = os.environ.get("POSTHOG_API_KEY", "")
POSTHOG_HOST: str = os.environ.get("POSTHOG_HOST", "https://us.i.posthog.com")

# Database-related
DATABASE_URL: str = os.environ.get("DATABASE_URL", "postgresql+psycopg2://repoexplainer:repoexplainer@localhost:5432/repoexplainer")
CACHE_TTL_DAYS: int = int(os.environ.get("CACHE_TTL_DAYS", "7"))

# Chat
CHAT_MAX_MESSAGE_LENGTH: int = int(os.environ.get("CHAT_MAX_MESSAGE_LENGTH", "1000"))
# Comma-separated chat topics (see CHAT_TOPICS in prompts.py) to favour in suggested questions.
# Set this from the most common `topic` values on typed questions in PostHog.
CHAT_POPULAR_TOPICS: str = os.environ.get("CHAT_POPULAR_TOPICS", "")
CHAT_MAX_TOOL_ROUNDS: int = int(os.environ.get("CHAT_MAX_TOOL_ROUNDS", "5"))
AI_SERVICE_MAX_RETRIES: int = int(os.environ.get("AI_SERVICE_MAX_RETRIES", "3"))

# Usage limits (see usage_limits.py)
# Leave REDIS_URL empty to count in memory. Counts then reset when the server restarts.
REDIS_URL: str = os.environ.get("REDIS_URL", "")
# A chat message costs 1 point and an explanation costs 3.
DAILY_POINT_BUDGET: int = int(os.environ.get("DAILY_POINT_BUDGET", "300"))
REQUESTS_PER_MINUTE: int = int(os.environ.get("REQUESTS_PER_MINUTE", "5"))
