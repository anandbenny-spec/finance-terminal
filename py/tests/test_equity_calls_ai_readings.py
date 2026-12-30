"""equity.calls_ai with a session's reading (ft/ai/readings.py) and no paid budget: what the reading answers is checked and
stored like a paid reply at cost 0, nothing is sent, and what still waits raises one alert. Helpers: test_equity_calls_ai_task.py's."""
import json

import psycopg
import pytest
from ai_fakes import FakeClaude
from conftest import dsn
from test_equity_calls_ai_task import (
    CAPEX_T,
    JOB,
    KEY,
    REV_S,
    alert,
    go,
    grows,
    gx,
    last_run,
    make_call,
    month,
    q,
    task,
    wipe,
    x,
)

from ft.ai import guidance_extraction as ge
from ft.ai import readings


@pytest.fixture(scope="module", autouse=True)
def task_row():
    with psycopg.connect(JOB, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', 'session readings test task', '{weekly}', '6 days', '10 days', false)
                     on conflict (key) do nothing""", (KEY,))


@pytest.fixture(scope="module", autouse=True)
def clean():
    wipe()
    yield
    wipe()


@pytest.fixture
def no_budget():
    """`ai_monthly_budget_usd` 0, as production's (the switches change only through the admin routes: set as postgres)."""
    def put(v):
        with psycopg.connect(dsn("postgres"), autocommit=True) as c:
            c.execute("update ops.setting set value = %s where key = 'ai_monthly_budget_usd'", (v,))
    old = q("select value::text from ops.setting where key = 'ai_monthly_budget_usd'")[0][0]
    put("0")
    yield
    put(old)


def waiting():
    return q("select dedupe_key, severity, message from ops.alert where resolved_at is null and dedupe_key like 'calls_waiting:%%'")


def reading(tmp_path, c, **changes):
    doc = {"model": "claude-sonnet-5-6", "calls": [{
        "slug": c["slug"], "text_sha256": readings.sha(c["built"].text),
        "guidance_extraction": {"targets": [CAPEX_T], "stated_figures": [REV_S]}, **changes}]}
    (tmp_path / "r.json").write_text(json.dumps(readings.pack(doc)), encoding="utf-8")


def with_readings(c, tmp_path, fake):
    t = task([c["slug"]], fake)
    t.readings_folder = tmp_path
    return t


@pytest.mark.db
def test_a_reading_is_stored_like_a_paid_reply_at_cost_0_and_clears_the_waiting_alert(tmp_path, no_budget, monkeypatch):
    real, flags = ge.check, []
    monkeypatch.setattr(ge, "check", lambda *a, **k: flags.append(k.get("session_reading")) or real(*a, **k))
    c = make_call(fy_end=3)
    fake = FakeClaude(["ok"])
    assert go(task([c["slug"]], fake), workflow="weekly") == 0, last_run()["error"]
    ((key, severity, message),) = waiting()                             # no budget, nothing read: it waits
    assert (key, severity) == (f"calls_waiting:{c['doc']}", "error") and message.startswith("1 company call waiting")
    assert alert(f"ai_budget:{month()}") == []

    reading(tmp_path, c)                                                # targets read, tone not
    assert go(with_readings(c, tmp_path, fake), workflow="weekly") == 0, last_run()["error"]
    r = last_run()
    assert r["status"] == "success", r["error"]
    assert fake.create_calls == 0 and r["cost"] in (None, 0)            # nothing sent, nothing spent
    assert [(g[0], g[2]) for g in gx(c["doc"])] == [("published", "v1")], r["checks"]["session_readings"]["detail"]
    assert [(g[0], g[1]) for g in grows(c["doc"])] == [("management", "capex")]
    assert q("select model, cost_usd from core.ai_output where document_id = %s and task = %s", c["doc"], ge.TASK) == [
        ("claude-sonnet-5-6", 0)]
    assert q("select status, model from ops.ai_request where document_id = %s and ai_task = %s", c["doc"], ge.TASK) == [
        ("succeeded", "claude-sonnet-5-6")]
    assert r["checks"]["session_readings"]["passed"] and r["checks"]["guidance_stored"]["passed"]
    assert waiting() == []                                              # nothing waits (too little text for a tone)
    assert flags and all(flags)                                         # checked with the session reading's figure reader

    assert go(with_readings(c, tmp_path, fake), workflow="weekly") == 0                 # loaded once, never twice
    assert len(gx(c["doc"])) == 1


@pytest.mark.db
def test_a_reading_of_another_text_or_with_a_quote_we_do_not_hold_stores_nothing_and_is_named(tmp_path, no_budget):
    c = make_call(fy_end=3)
    for changes, key in (({"text_sha256": "0" * 64}, "text_changed"),
                         ({"guidance_extraction": {"targets": [{**CAPEX_T, "quote": "words nobody said"}],
                                                   "stated_figures": []}}, "failed")):
        reading(tmp_path, c, **changes)
        assert go(with_readings(c, tmp_path, FakeClaude(["ok"])), workflow="weekly") == 0, last_run()["error"]
        check = last_run()["checks"]["session_readings"]
        assert not check["passed"] and len(json.loads(check["detail"])[key]) == 1
        assert gx(c["doc"]) == []
    x("update ops.alert set resolved_at = now() where resolved_at is null and dedupe_key like 'calls_waiting:%%'")
