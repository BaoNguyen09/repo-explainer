"""
Pytest configuration. Sets DATABASE_URL for tests so backend.database can load.
"""
import os

# Use in-memory SQLite when DATABASE_URL is not set (e.g. CI, fresh clone).
# Lets tests that import backend.main/backend.database run without a real DB.
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

# Never count test requests in a real Redis.
os.environ["REDIS_URL"] = ""

import pytest  # noqa: E402

from backend import usage_limits  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_usage_counts():
    """Give every test a full daily budget."""
    usage_limits._memory.clear()
