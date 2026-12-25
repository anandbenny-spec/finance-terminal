"""The re-ask of a summary rejected by hand (#621, 2B-11d), without a database: the switch is off unless asked, runs only in a
backfill limited to the summary, and never with another re-run; the re-ask's note (naming the rejected output and why) is part of
the request, so its input differs from the answered one, and the same note always builds the same input. The task itself is
tested in test_equity_calls_ai_reask.py."""
import pytest
from call_fixtures import build, calldoc

from ft.ai import call_summary as cs
from ft.ai import call_tone as ct
from ft.ai import guidance_extraction as ge
from ft.ai.client import load_prompt, load_schema
from ft.jobs.tasks import equity_calls_ai as eca

ENV = eca.REASK_ENV
REASON = "Rejected by Anand, Tue 17 Nov 2026: a bullet cut to a stub that names no topic"


def test_the_switch_is_off_unless_asked_and_runs_only_in_a_backfill_limited_to_the_summary():
    for v in ("", "none", " none "):
        assert eca.reask_rejected("weekly", None, {ENV: v}) is None
    assert eca.reask_rejected("backfill", cs.TASK, {}) is None
    assert eca.reask_rejected("backfill", cs.TASK, {ENV: " all "}) == "all"
    assert eca.reask_rejected("backfill", cs.TASK, {ENV: "price"}) == "price"
    with pytest.raises(ValueError, match="must be none, price or all"):
        eca.reask_rejected("backfill", cs.TASK, {ENV: "yes"})
    for workflow in ("weekly", "daily", "refresh", "watch"):                     # a scheduled run never re-asks
        with pytest.raises(ValueError, match="runs only in a backfill"):
            eca.reask_rejected(workflow, cs.TASK, {ENV: "all"})
    for only in (None, ge.TASK, ct.TASK):
        with pytest.raises(ValueError, match="needs CALLS_AI_TASK=call_summary"):
            eca.reask_rejected("backfill", only, {ENV: "all"})
    for other in (eca.TURNS_RERUN_ENV, eca.GUIDANCE_RERUN_ENV):
        with pytest.raises(ValueError, match="don't run together"):
            eca.reask_rejected("backfill", cs.TASK, {ENV: "all", other: "price"})
        assert eca.reask_rejected("backfill", cs.TASK, {ENV: "all", other: "none"}) == "all"     # the workflow's default
    with pytest.raises(ValueError, match="don't run together"):
        eca.reask_rejected("backfill", cs.TASK, {ENV: "all", eca.TONE_SET_ENV: "earnings_tone"})


def test_the_note_names_the_rejected_output_and_its_reason():
    note = eca.reask_note(2249, f"  {REASON} ")
    assert "output 2249" in note and note.endswith(REASON) and "rejected by hand" in note


def _work(reask=None) -> eca.Work:
    return eca.Work(cs.TASK, calldoc(build()), "x-call-q2-fy27", schema=load_schema(cs.TASK, "v11"), reask=reask)


def test_the_re_asks_request_differs_from_the_answered_one_in_its_note_and_is_the_same_each_time():
    prompt = load_prompt(cs.TASK, eca.PROMPT_VERSION[cs.TASK])
    note = eca.reask_note(2249, REASON)
    plain, asked, again = _work().request(prompt), _work(note).request(prompt), _work(note).request(prompt)
    assert asked.input_sha256 != plain.input_sha256                              # never the unchanged input resent
    assert asked.input_sha256 == again.input_sha256                              # a later run finds its stored request
    assert "output 2249" in asked.note and "output 2249" not in (plain.note or "")
    retry = _work(note).request(prompt, note="a bullet's lead-in is unfinished")
    assert retry.input_sha256 not in (plain.input_sha256, asked.input_sha256)
    assert "output 2249" in retry.note and "a bullet's lead-in is unfinished" in retry.note
    other = _work(eca.reask_note(2171, REASON)).request(prompt)
    assert other.input_sha256 != asked.input_sha256
