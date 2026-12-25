"""The re-ask of a summary rejected by hand (#621, 2B-11d): `CALLS_AI_REASK_REJECTED` on a backfill limited to the summary asks
again, with a note naming the rejected output and why, for each call whose summary of the current version was rejected by hand and
has no published one, and for no other call. A run without it asks for nothing on such a call (its request is answered), `price`
chooses and prices the same request and sends nothing, and a summary only the code rejected is never chosen. All text is
synthetic; the helpers are test_equity_calls_ai_task.py's (its `citations_route` puts the summary on prompt v5's route), and the
rules without a database are in test_reask_rejected_rules.py."""
import json

import psycopg
import pytest
from ai_fakes import FakeClaude
from test_equity_calls_ai_task import (
    JOB,
    KEY,
    citations_route,  # noqa: F401  (autouse: the summary on the citations route, as that module's tests drive it)
    go,
    last_run,
    make_call,
    outputs,
    q,
    replies,
    requests,
    task,
    wipe,
    x,
)

from ft.ai import call_summary as cs
from ft.jobs.tasks import equity_calls_ai as eca

REASON = "Rejected by Anand, Tue 17 Nov 2026: a bullet cut to a stub that names no topic"


@pytest.fixture(scope="module", autouse=True)
def task_row():
    with psycopg.connect(JOB, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', '#621 test task', '{weekly}', '6 days', '10 days', false)
                     on conflict (key) do nothing""", (KEY,))


@pytest.fixture(scope="module", autouse=True)
def clean():
    wipe()
    yield
    wipe()


def summary_id(c: dict) -> int:
    return q("select id from core.ai_output where document_id = %s and task = %s and status = 'published'", c["doc"], cs.TASK)[0][0]


def reject(c: dict, reason: str) -> int:
    out = summary_id(c)
    x("update core.ai_output set status = 'rejected', status_reason = %s where id = %s", reason, out)
    return out


def reask_check() -> dict:
    return json.loads(last_run()["checks"]["reask_rejected"]["detail"])


@pytest.mark.db
def test_only_the_summary_rejected_by_hand_is_asked_again_with_its_note_and_published_once(monkeypatch):
    hand, by_code, plain = make_call(), make_call(), make_call()
    slugs = [c["slug"] for c in (hand, by_code, plain)]
    fake = FakeClaude(["ok"], reply=replies())
    assert go(task(slugs, fake)) == 0 and fake.create_calls == 1
    rejected = reject(hand, REASON)
    reject(by_code, "a bullet failed the role rules")
    monkeypatch.setenv(eca.ONLY_ENV, cs.TASK)

    assert go(task(slugs, fake)) == 0 and fake.create_calls == 1            # without the switch: answered, nothing sent
    assert "reask_rejected" not in last_run()["checks"]

    monkeypatch.setenv(eca.REASK_ENV, "price")
    assert go(task(slugs, fake)) == 0 and fake.create_calls == 1            # priced, nothing sent
    priced = reask_check()
    assert priced["calls"] == [hand["slug"]] and priced["outputs"] == [rejected] and priced["mode"] == "price"
    assert priced["requests"] == 1 and priced["sent"] == 0 and priced["cannot_ask"] == []

    monkeypatch.setenv(eca.REASK_ENV, "all")
    assert go(task(slugs, fake)) == 0 and fake.create_calls == 2
    assert last_run()["status"] == "success", last_run()["error"]
    sent = json.dumps(fake.requests[-1])
    assert f"output {rejected}" in sent and "a bullet cut to a stub" in sent          # the note names the output and why
    assert [g[0] for g in outputs(hand["doc"])] == ["rejected", "published"]
    assert [g[0] for g in outputs(by_code["doc"])] == ["rejected"]                    # rejected by the code: never chosen
    assert [g[0] for g in outputs(plain["doc"])] == ["published"]
    assert [r[0] for r in requests(hand["doc"])] == ["succeeded", "succeeded"]         # a new input, never the answered one again
    assert reask_check()["outcomes"] == {"published": 1}

    assert go(task(slugs, fake)) == 0 and fake.create_calls == 2            # published now: not asked again
    assert reask_check()["calls"] == []


@pytest.mark.db
def test_the_switch_on_a_run_not_limited_to_the_summary_stops_it_before_anything_is_sent(monkeypatch):
    c = make_call()
    fake = FakeClaude(["ok"], reply=replies())
    monkeypatch.setenv(eca.REASK_ENV, "all")
    go(task([c["slug"]], fake))
    assert last_run()["status"] != "success" and "CALLS_AI_TASK=call_summary" in last_run()["error"]
    assert fake.create_calls == 0
