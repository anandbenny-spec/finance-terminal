"""call_summary v13 (27 Dec 2026; Anand's decision of 27 Dec, 17:18 IST, "Write v13", after the blind Sonnet round of the 13 Duet
calls): v11's text plus the Duet round's subsidiary rule, a management list in order (the headline result, then each outlook), and
"some" as an extent word; its one code change is check E's exception for a short answer that names its own figure and period
(`SHORT_ANSWER_FROM`). A synthetic call (tests/call_fixtures.py); no database, no transcript text."""
from pathlib import Path

import pytest
from call_fixtures import GOOD_MANAGEMENT, LINES, build, calldoc
from test_ai_call_summary_v11 import answer

from ft.ai import call_summary as cs
from ft.ai.call_summary import CallDoc, check_json, strict_of
from ft.ai.client import OPUS, load_prompt, load_schema
from ft.jobs.tasks import equity_calls_ai as eca

V11, V13 = load_prompt("call_summary", "v11"), load_prompt("call_summary", "v13")
S11, S13 = load_schema("call_summary", "v11"), load_schema("call_summary", "v13")
RAW13 = (Path(__file__).resolve().parents[1] / "config" / "prompts" / "call_summary" / "v13.md").read_text(encoding="utf-8")
CLOSING_TURN = len(LINES) - 1                                  # "Ravi Rao: Thank you all for joining us." (management, under 150)
GUIDE = "We see volume growth of about 8 per cent in H2, we think."
GUIDE_TEXT = "Management said it thinks volume growth of about 8 per cent in the second half is in view."


def short_call(sentence: str) -> CallDoc:
    """The fixture call with its closing management turn replaced by one short answer."""
    return calldoc(build([(sp, role, f"Ravi Rao: {sentence}" if k == CLOSING_TURN else t)
                          for k, (sp, role, t) in enumerate(LINES)]))


def first(claim: str, quote: str, call: CallDoc, version: str):
    return check_json(answer(management=[(claim, [quote])] + GOOD_MANAGEMENT[1:]), call, version=version).bullets[0].problem


# ------------------------------------------------------------------------------------------------ what the version names
def test_v13_runs_as_v11_and_the_task_still_asks_for_v11():
    assert (cs.model_of("v13"), cs.effort_of("v13"), cs.max_tokens_of("v13")) == (OPUS, "high", 16_000)
    assert (cs.model_of("v12"), cs.effort_of("v12"), cs.max_tokens_of("v12")) == (None, None, None)    # v12 isn't a file yet
    assert strict_of("v13") and cs.version_no("v13") == 13 and cs.version_no("v11-duet") is None and cs.version_no(None) is None
    assert eca.PROMPT_VERSION[cs.TASK] == "v11"               # no run asks for v13 until one is approved
    r = cs.call_summary_request(calldoc(build()), V13, schema=S13)
    assert r.model_id == OPUS and (r.spec.effort, r.spec.max_tokens) == ("high", 16_000)
    assert r.input_sha256 != cs.call_summary_request(calldoc(build()), V11, schema=S11).input_sha256


def test_v13_schema_is_v11s():
    assert S13 == S11


# ------------------------------------------------------------------------------------------------ the prompt
def test_v13_is_v11_plus_the_four_changes_and_its_note_quotes_no_transcript():
    note = RAW13.splitlines()[0]
    assert note.startswith("<!-- call_summary v13") and note.endswith("-->") and "Write v13" in note
    assert "<!--" not in V13.text and V13.text.endswith("\n") and V13.sha256 != V11.sha256
    assert "usually 3 or 4" in V11.text and "usually 3 or 4" not in V13.text
    t = V13.text
    assert 'What the "management" list holds, in this order. First, the quarter\'s headline result' in t
    assert "Second, each outlook management gave on this call for a later period with a figure or a direction" in t
    assert "in management's answers to analysts, since an outlook is often given only in an answer" in t
    assert "goes in only if the bullet's own quote names that subsidiary, segment or business" in t
    assert 'An answer that names its own figure and period ("we see about 8 per cent volume growth next year")' in t
    assert '"in part" or "some" (of a group' in t
    assert 'check that the "management" list holds the headline result and each outlook management gave' in t
    # every other line of v11 is kept word for word
    kept = [line for line in V11.text.splitlines() if line in t]
    assert len(V11.text.splitlines()) - len(kept) == 4         # the lines v13 rewrites: the counts and the list's cover, E, extent, the closing check


# ------------------------------------------------------------------------------------------------ E's exception
def test_a_short_answer_that_names_its_figure_and_period_passes_from_v13_only():
    call = short_call(GUIDE)
    t = call.turns[CLOSING_TURN]
    assert t.char_end - t.char_start < cs.ONE_LINE
    assert first(GUIDE_TEXT, GUIDE, call, "v13") is None
    for v in ("v11", "v12"):                                   # v11's checks, and the Duet round's stored version, are unchanged
        assert first(GUIDE_TEXT, GUIDE, call, v).startswith("a management bullet that rests only on turns under 150 characters")


@pytest.mark.parametrize("sentence, claim", [
    ("We think 10 per cent growth should be possible.", "Management said 10 per cent growth should be possible."),          # no period
    ("Yes, mostly the standalone business in H2.", "Management said it was mostly the standalone business in the second half."),  # no figure
    ("No, the widget charge will not recur.", "Management said the widget charge would not recur."),
])
def test_a_short_answer_without_its_own_figure_and_period_still_fails_under_v13(sentence, claim):
    assert first(claim, sentence, short_call(sentence), "v13").startswith("a management bullet that rests only on turns under 150")


@pytest.mark.parametrize("passage, ok", [                    # made-up sentences, each searched against dev's stored transcripts
    ("volume growth of about 8% in H2, we think", True),
    ("a widget margin near 19% for the full year", True),
    ("widget sales up 31% to 33% in FY29", True),
    ("about 17 per cent over the next few quarters for widgets", True),
    ("widget capex of 4,321 crore this year", True),
    ("our widget plan holds as it stood in spring", False),
    ("widget pricing should drift higher after the coming quarter", False),
    ("we did 7% on widgets last quarter, yes", False),
    ("Q3 was fine for widgets", False),
    ("widget demand in FY29 should be fine", False),
])
def test_own_terms_needs_a_figure_and_a_period(passage, ok):
    assert cs.own_terms(passage) is ok


def test_the_exception_is_for_management_bullets_only_and_never_skips_the_other_checks():
    call = short_call(GUIDE)
    t = call.turns[CLOSING_TURN]
    assert cs.one_line_answer_problem("management", [t], [GUIDE], own_terms_pass=True) is None
    assert cs.one_line_answer_problem("management", [t], [GUIDE]) is not None           # off unless v13 turns it on
    assert first("Management expects volume growth of 8 per cent in the second half.", GUIDE, call, "v13").startswith("a firm verb")
    assert first("Management said volume growth of about 8 per cent is in view.", GUIDE, call, "v13").startswith("a future period")
