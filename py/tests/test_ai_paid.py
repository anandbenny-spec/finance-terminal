"""config/ai_paid.yaml: only the listed AI tasks may spend (Anand, 30 Dec 2026: one $5 top-up, only for reading new company
calls). These tests use the real list (conftest.py lets every other test's task spend)."""
import json
from datetime import date

import pytest
from ai_fakes import FakeClaude
from test_cmdbar_route import Harness
from test_equity_calls_ai_task import go, last_run, make_call, q, replies, task, task_row, wipe  # noqa: F401 - a fixture
from test_equity_calls_ai_tone import DOWN, LONG, UP, rechunk, tone_answer

from ft.ai import paid
from ft.ai.client import TASKS, AIUnavailable, Client, Prompt, Request, Source, load_prompt
from ft.jobs.tasks import equity_calls_ai as eca

# the real function, taken at import, before conftest.py's autouse fixture replaces it for the other tests
REAL = paid.paid_tasks
ALLOWED = {"guidance_extraction", "call_tone"}


@pytest.fixture(autouse=True)
def real_list(monkeypatch, every_ai_task_paid):
    monkeypatch.setattr(paid, "paid_tasks", REAL)


def request_for(name: str) -> Request:
    spec = TASKS[name]
    prompt = Prompt(name, "v1", "x\n")
    return Request(name, prompt, (Source(1, "text", "title"),), "do it",
                   schema={"type": "object"} if spec.route == "json" else None)


def test_only_reading_new_calls_may_spend():
    """Adding a task here is Anand's decision (CLAUDE.md §7)."""
    assert paid.paid_tasks() == ALLOWED


def test_a_missing_list_lets_nothing_spend(monkeypatch, tmp_path):
    monkeypatch.setattr(paid, "CONFIG", tmp_path / "none.yaml")
    assert paid.paid_tasks() == frozenset()


@pytest.mark.parametrize("name", sorted(set(TASKS) - ALLOWED))
def test_the_real_client_refuses_every_other_task_before_anything_is_sent(name):
    client = Client("not-a-key")
    with pytest.raises(AIUnavailable) as e:
        client.send(request_for(name))
    assert e.value.reason == "not_paid"
    with pytest.raises(AIUnavailable):
        client.create_batch([("a", request_for("call_tone")), ("b", request_for(name))])
    assert client.calls == 0


def test_the_command_bar_is_paused_while_its_tasks_are_not_paid_for():
    h = Harness()
    out = h.ask()
    assert out["state"] == "paused" and h.fake.requests == [] and h.voyage.calls == []


@pytest.fixture
def calls_wiped():
    wipe()
    yield
    wipe()


@pytest.mark.db
def test_the_weekly_run_never_sends_a_summary_request(monkeypatch, calls_wiped):
    """The test that fails if a summary could be sent: a new call, a run as the weekly makes it, the real list."""
    monkeypatch.delenv(eca.ONLY_ENV, raising=False)
    c = rechunk(make_call(lines=LONG, fy_end=3, filed=date(2026, 10, 20)))
    fake = FakeClaude(["ok"], reply=replies(), answer=lambda body: (
        tone_answer([2, -1], [(1, UP), (2, DOWN)])(body) if "scores" in body["output_config"]["format"]["schema"]["properties"]
        else {"targets": [], "stated_figures": []}))
    assert go(task([c["slug"]], fake), workflow="weekly") == 0, last_run()["error"][-400:]
    assert {t for (t,) in q("select ai_task from ops.ai_request where document_id = %s", c["doc"])} == ALLOWED
    sent = [r["params"] for b in fake.batches.values() for r in b["requests"]]
    summary = load_prompt("call_summary", eca.PROMPT_VERSION["call_summary"]).text
    assert len(sent) == 2 and all(p["system"] != summary for p in sent)
    checks = last_run()["checks"]
    assert "not paid for, nothing sent: call_summary" in checks["call_summaries"]["detail"]
    assert json.loads(checks["ai_spend"]["detail"])["stopped"] is None


@pytest.mark.db
def test_a_backfill_limited_to_summaries_sends_nothing(monkeypatch, calls_wiped):
    monkeypatch.setenv(eca.ONLY_ENV, "call_summary")
    c = make_call(lines=LONG, fy_end=3)
    fake = FakeClaude(["ok"], reply=replies())
    assert go(task([c["slug"]], fake)) == 0, last_run()["error"][-400:]
    assert fake.create_calls == 0 and fake.requests == []
