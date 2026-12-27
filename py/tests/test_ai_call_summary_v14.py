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


def prompt_outside_rubric() -> str:
    t = V14.text
    assert t.count(RUBRIC.strip()) == 1
    return t.replace(RUBRIC.strip(), "")


RULE_WORDS = ("largely", "mostly", "excluding", "reiterat", "consolidated", "standalone", "we think", "hedge", "never",
              "words in a row", "40 words", "at least")


def test_every_rule_lives_in_the_rubric_and_the_prompt_keeps_only_task_format_and_advice():
    """Anand, 27 Dec, 20:08 IST, "Build the root-cause fix": a rule stated in two texts is a gap two readers fill two ways."""
    own = prompt_outside_rubric().lower()
    assert not [w for w in RULE_WORDS if w in own], [w for w in RULE_WORDS if w in own]
    assert "Rules:" not in own and "nothing outside it is a rule" in own
    assert "rubric line 8" in own and "Second, each outlook management gave" in V13.text


def test_the_rubric_defines_the_passage_the_reader_and_doubt_once_and_borderline_only_on_line_7():
    assert RUBRIC.count("The passage: the quote's sentences, with the sentence just before and the sentence just after each, in the same turn.") == 1
    assert RUBRIC.count("Lines 1 to 7 are judged on the passage alone") == 1
    assert "the bullet fails if the reader could take away something the speaker didn't mean, and passes if not" in RUBRIC
    assert "BORDERLINE is used only where line 7 names it." in RUBRIC
    assert "A figure whose quote names no period is read as the call's quarter" in RUBRIC     # Anand, 27 Dec, 20:39 IST
    assert "A warning in the passage that the point may fall short is kept even where the text already hedges it" in RUBRIC
    assert "or weaker (could, might, for a speaker who said expects)" in RUBRIC
    assert "Every change, flat included, names its base" in RUBRIC and "count as one word each" in RUBRIC   # round 2's shared readings
    template = (DIR / "judge-brief-v14.md").read_text(encoding="utf-8")
    assert "can't tell whether it meets a line; name the line" not in template    # round 1's "unsure" BORDERLINE
    assert "BORDERLINE: only where line 7 names it" in template


def test_the_codes_word_lists_are_the_rubrics():
    line = {int(ln.split(".")[0]): ln for ln in RUBRIC.splitlines() if re.match(r"\d+\. ", ln)}
    extent = re.findall(r"[a-z]+(?: [a-z]+)?", cs.EXTENT_QUOTE.pattern.split("(", 1)[1].split(")")[0])
    assert extent and all(w in line[3] for w in extent), [w for w in extent if w not in line[3]]
    assert "consolidated or standalone" in line[2]


def test_the_brief_asks_each_judge_for_every_reading_it_had_to_choose():
    template = (DIR / "judge-brief-v14.md").read_text(encoding="utf-8")
    assert "## Readings" in template and '"reading": "<one sentence, or empty>"' in template
    assert '"coverage_reading"' in template and "every reading you recorded" in template


def test_from_v14_the_request_leaves_the_quote_rules_to_the_rubric():
    v14 = cs.structured_request(CALL, V14, S14).instruction
    v13 = cs.structured_request(CALL, V13, S13).instruction
    rule = "An \"analysts\" bullet's quote is the analyst's question itself."
    assert rule in v13 and rule not in v14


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
    assert first_analysts(claim, [LEAD_IN], call).startswith("quotes no question or request of the analyst's")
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
    ("quotes no question or request of the analyst's (rubric line 6: a question mark or a clear request is in a quote)", "citation"),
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


# ------------------------------------------------------------------------------------------------ the three files, pinned
# A change to any of them is a change to what the writer is told or the judge scores, so it is made on purpose: update the hash here in the
# same commit, and say why on the job's issue (Anand, 27 Dec 2026, 18:34 IST: a criterion added to the brief alone passed every test).
PINNED = {
    "judge-brief-v14.md": "a96634842385e23fc906a177e758bb06ed130cca602f0862fbd0e26e9a71d81d",
    "rubric-v14.md": "7ec839bb887e22c044c07c1ad335bdb37bea8b2872d52e241a8502bdd7cd3fe0",
    "v14.md": "1738a8324350725ae4216c7965a5bc3c2614875858560d695bea9407a8eff7d3",
}


@pytest.mark.parametrize("name", sorted(PINNED))
def test_the_brief_the_rubric_and_the_prompt_are_pinned_byte_for_byte(name):
    import hashlib
    assert hashlib.sha256((DIR / name).read_bytes()).hexdigest() == PINNED[name], f"{name} changed: update PINNED on purpose"


def test_the_codes_request_phrases_are_the_rubrics():
    line6 = next(ln for ln in RUBRIC.splitlines() if ln.startswith("6. "))
    listed = re.search(r"a clear request \(([^)]*)\)", line6).group(1).split(", ")
    assert sorted(listed) == sorted(cs.REQUEST.pattern.split("(?:")[1].split(")")[0].split("|"))


def test_an_analysts_bullet_that_quotes_a_clear_request_passes_and_a_statement_fails():
    request = "Wanted to understand the widget margin path for the second half."               # made up, searched on dev: found in none
    call = with_turn(4, f"Anil Shah: {LEAD_IN} {request}")
    claim = "An analyst asked about the widget margin path for the second half."
    assert first_analysts(claim, [request], call) is None
    assert first_analysts(claim, [LEAD_IN], call).startswith("quotes no question or request of the analyst's")


def test_a_hyphenated_term_counts_as_its_parts_as_rubric_line_7_says():
    assert "A hyphenated term counts as its parts;" in RUBRIC
    assert cs._words("widget sales rose year-on-year") == ["widget", "sales", "rose", "year", "on", "year"]
