import os

import pytest


def pytest_collection_modifyitems(config, items):
    """Skip Postgres tests unless TEST_DATABASE_URL points at a test database."""
    if os.environ.get("TEST_DATABASE_URL"):
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL is not set")
    for item in items:
        if "pg" in item.keywords:
            item.add_marker(skip)
