import os

import pytest

PG = os.environ.get("TEST_PG_CONNINFO", "host=localhost port=5432 dbname=ft")


@pytest.fixture(autouse=True)
def every_ai_task_paid(monkeypatch):
    """The tests of each AI task run it as if it may spend; test_ai_paid.py uses the real list (config/ai_paid.yaml)."""
    from ft.ai import paid
    from ft.ai.client import TASKS
    monkeypatch.setattr(paid, "paid_tasks", lambda: frozenset(TASKS))


def dsn(user: str) -> str:
    return f"{PG} user={user}"


def pytest_collection_modifyitems(config, items):
    """Database tests need the test database built by supabase/tests/run_all.sh; skip them if it's absent."""
    if os.environ.get("TEST_PG_CONNINFO"):
        return
    skip = pytest.mark.skip(reason="TEST_PG_CONNINFO not set (build the test DB with supabase/tests/run_all.sh)")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)
