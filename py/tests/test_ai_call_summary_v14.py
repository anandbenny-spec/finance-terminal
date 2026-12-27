"""call_summary v14 (27 Dec 2026; Anand's decision of 27 Dec, 18:16 IST, "Build the rubric"): one numbered rubric, sent word for word in the
writer's prompt and in the judge brief, so the writer and the judge define a good summary in the same words; and the rubric's two lines a
word can mark, checked by code from `RUBRIC_FROM`. A synthetic call (tests/call_fixtures.py); no database, no transcript text."""
import re
from pathlib import Path

import pytest
from call_fixtures import GOOD_ANALYSTS, GOOD_MANAGEMENT, LINES, build, calldoc
from test_ai_call_summary_v11 import answer

from ft.ai import call_summary as cs
from ft.ai.call_summary import check_json
from ft.ai.client import OPUS, load_prompt, load_schema
from ft.jobs.tasks import equity_calls_ai as eca
from ft.quality.reasons import categorise

DIR = Path(__file__).resolve().parents[1] / "config" / "prompts" / "call_summary"
V13, V14 = load_prompt("call_summary", "v13"), load_prompt("call_summary", "v14")
S13, S14 = load_schema("call_summary", "v13"), load_schema("call_summary", "v14")
RUBRIC = (DIR / "rubric-v14.md").read_text(encoding="utf-8")
CALL = calldoc(build())
ORDERS_QUOTE = "Demand in the export market remains soft because of weak freight rates."
# made-up sentences, each searched against dev's stored transcripts (CLAUDE.md §6): found in none
LEAD_IN = "Widget margins looked thin to us this quarter."
QUESTION = "Can you explain the widget margin path for the second half?"


def with_turn(i: int, text: str):
    return calldoc(build([(sp, role, text if k == i else t) for k, (sp, role, t) in enumerate(LINES)]))


def first_management(claim: str, quote: str, call=CALL, version: str = "v14"):
    return check_json(answer(management=[(claim, [quote])] + GOOD_MANAGEMENT[1:]), call, version=version).bullets[0].problem


def first_analysts(claim: str, quotes: list[str], call, version: str = "v14"):
    got = check_json(answer(analysts=[(claim, quotes)] + GOOD_ANALYSTS[1:]), call, version=version)
    return next(b for b in got.bullets if b.section == "analysts").problem


# ------------------------------------------------------------------------------------------------ one rubric, two copies
def test_the_rubric_is_in_the_writers_prompt_and_the_judges_brief_word_for_word():
    assert RUBRIC.strip() in V14.text
    brief = cs.judge_brief("v14", "Sample, 27 Dec 2026")
    assert RUBRIC.strip() in brief and "{{" not in brief and "Sample, 27 Dec 2026" in brief
    assert cs.rubric("v14") == RUBRIC


def test_the_rubric_numbers_its_lines_1_to_9_and_marks_each_code_or_judge():
    lines = [ln for ln in RUBRIC.splitlines() if re.match(r"\d+\. ", ln)]
    assert [int(ln.split(".")[0]) for ln in lines] == list(range(1, 10))
    assert all(re.search(r"\[(?:judge|code)[^\]]*\]", ln) for ln in lines)


def test_the_brief_holds_no_criterion_of_its_own_and_fails_only_on_a_rubric_line():
    template = (DIR / "judge-brief-v14.md").read_text(encoding="utf-8")
    assert template.count("{{RUBRIC}}") == 1
    assert "A bullet fails if" not in template and "most important" not in template       # the old brief's own criteria
    assert "NOTE: something seems wrong that no rubric line covers. Don't fail the bullet for it." in template


def test_a_brief_whose_template_lost_the_rubric_place_is_refused(tmp_path, monkeypatch):
    (tmp_path / "judge-brief-v14.md").write_text("no rubric here\n", encoding="utf-8")
    (tmp_path / "rubric-v14.md").write_text(RUBRIC, encoding="utf-8")
    monkeypatch.setattr(cs, "PROMPTS_DIR", tmp_path)
    with pytest.raises(ValueError, match="exactly once"):
        cs.judge_brief("v14", "x")


def test_v14_states_each_criterion_once_and_its_counts_match_the_codes_ranges():
    t = V14.text
    assert "2 or 3" not in t and "usually 3 or 4" not in t                                # the count v13 stated against the instruction's
    assert "rubric line 8" in t and "rubric line 7 gives the limit" in t
    lo = dict(zip(cs.LISTS, (r[0] for r in cs.ranges(role_held=False, has_unknown=True)), strict=True))
    found = re.findall(r'at least (\d+) "(\w+)"', t)
    assert found and all(int(n) == lo[k] for n, k in found)
    assert "Second, each outlook management gave" in V13.text and "Second, each outlook management gave" not in t


def test_v14_runs_as_v13_and_the_task_still_asks_for_v11():
    assert (cs.model_of("v14"), cs.effort_of("v14"), cs.max_tokens_of("v14")) == (OPUS, "high", 16_000)
    assert S14 == S13 and eca.PROMPT_VERSION[cs.TASK] == "v11"
    note = (DIR / "v14.md").read_text(encoding="utf-8").splitlines()[0]
    assert note.startswith("<!-- call_summary v14") and "Build the rubric" in note and "<!--" not in V14.text


# ------------------------------------------------------------------------------------------------ rubric line 7: copied runs
def test_a_text_that_copies_10_words_in_a_row_fails_from_v14_and_9_passes():
    ten = "Management said demand in the export market remains soft because of weak freight."   # 11 words of the turn
    nine = "Management said demand in the export market remains soft, given weak freight rates."   # 7 in a row, then a break
    idx = cs.WordIndex(CALL.text)
    assert cs.copied_run(ten, idx) >= 10 and cs.copied_run(nine, idx) <= cs.MAX_COPIED_WORDS
    assert first_management(ten, ORDERS_QUOTE).startswith("copies 11 words in a row from the transcript")
    assert first_management(nine, ORDERS_QUOTE) is None
    assert first_management(ten, ORDERS_QUOTE, version="v13") is None                    # v13 and earlier are checked as they ran


def test_copied_run_folds_case_and_counts_names_and_figures_as_words():
    idx = cs.WordIndex(CALL.text)
    assert cs.copied_run("REVENUE FROM OPERATIONS GREW 12.5 PER CENT TO 4,500 CRORE", idx) == 10
    assert cs.copied_run("nothing here matches", idx) == 0


# ------------------------------------------------------------------------------------------------ rubric line 6: the question itself
def test_an_analysts_bullet_that_quotes_only_the_lead_in_fails_from_v14_and_the_question_passes():
    call = with_turn(4, f"Anil Shah: {LEAD_IN} {QUESTION}")
    claim = "An analyst asked about the widget margin path for the second half."
    assert first_analysts(claim, [LEAD_IN], call).startswith("quotes no question of the analyst's")
    assert first_analysts(claim, [QUESTION], call) is None
    assert first_analysts(claim, [LEAD_IN], call, version="v13") is None


def test_the_question_check_reads_analyst_turns_only_and_only_for_the_analysts_list():
    call = with_turn(4, f"Anil Shah: {LEAD_IN} {QUESTION}")
    span = call.text.index(LEAD_IN)
    lead = cs.Cited(call.document_id, span, span + len(LEAD_IN), "search")
    assert cs.question_problem("analysts", [lead], call.turns, call.text) is not None
    assert cs.question_problem("management", [lead], call.turns, call.text) is None


@pytest.mark.parametrize("reason, category", [
    ("copies 11 words in a row from the transcript (rubric line 7: 10 or more fail)", "format"),
    ("quotes no question of the analyst's (rubric line 6: the question mark is in a quote)", "citation"),
])
def test_the_new_reasons_land_in_their_accuracy_category(reason, category):
    assert categorise("rejected", reason) == (category, True)


def test_a_good_reply_in_its_own_words_passes_v14_and_the_fixtures_copied_first_bullet_fails():
    own = ("Revenue from operations rose 12.5 per cent to 4,500 crore in Q2 FY27.",
           ["Revenue from operations grew 12.5 per cent to 4,500 crore in Q2 FY27."])
    got = check_json(answer(management=[own] + GOOD_MANAGEMENT[1:]), CALL, version="v14")
    assert not got.problems and not [b.problem for b in got.bullets if b.problem]
    copied = check_json(answer(), CALL, version="v14").bullets[0].problem                 # the fixture's first bullet is its quote, word for word
    assert copied.startswith("copies 13 words in a row from the transcript")
