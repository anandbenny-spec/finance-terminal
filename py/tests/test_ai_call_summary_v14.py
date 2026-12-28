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
    assert "or weaker (could, might, may, should, for a speaker who said expects or will)" in RUBRIC
    assert "every change given with a figure, flat included, names its base" in RUBRIC and "count as one word each" in RUBRIC
    assert "A direction with no figure (worsening, a slowdown, neutral to positive) needs no base." in RUBRIC   # Anand, 27 Dec, 23:17 IST
    assert "In an analysts bullet too, each figure the analyst gives (an amount, a share, a rate) names its subject and measure" in RUBRIC
    template = (DIR / "judge-brief-v14.md").read_text(encoding="utf-8")
    assert "can't tell whether it meets a line; name the line" not in template    # round 1's "unsure" BORDERLINE
    assert "BORDERLINE: only where line 7 names it" not in template and "BORDERLINE is code's verdict on that count" in template


def _alternatives(pattern: re.Pattern) -> list[str]:
    return pattern.pattern.replace('"', "").split("(", 1)[1].split(")")[0].replace("\\b", "").split("|")


def test_the_codes_word_lists_are_the_rubrics():
    """Rubric line 3's lists are closed (Anand, 27 Dec 2026, 23:17 IST): the extent words and the hedges it names are exactly the code's."""
    line = {int(ln.split(".")[0]): ln for ln in RUBRIC.splitlines() if re.match(r"\d+\. ", ln)}
    extent = re.search(r"an extent word \(only these: ([^)]*)\)", line[3]).group(1).split(", ")
    assert sorted(extent) == sorted(_alternatives(cs.EXTENT_QUOTE)) and "some" not in extent
    hedges = re.search(r"a hedge \(([^)]*)\)", line[3]).group(1).lower().split(", ")
    assert sorted(hedges) == sorted(_alternatives(cs.HEDGE_QUOTE))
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
    own = ("Revenue from operations rose 12.5 per cent to 4,500 crore in Q2 FY27, year on year.",
           ["Revenue from operations grew 12.5 per cent to 4,500 crore in Q2 FY27."])
    got = check_json(answer(management=[own] + GOOD_MANAGEMENT[1:]), CALL, version="v14")
    assert not got.problems and not [b.problem for b in got.bullets if b.problem]
    copied = check_json(answer(), CALL, version="v14").bullets[0].problem                 # the fixture's first bullet is its quote, word for word
    assert copied.startswith("copies 13 words in a row from the transcript")


# ------------------------------------------------------------------------------------------------ the three files, pinned
# A change to any of them is a change to what the writer is told or the judge scores, so it is made on purpose: update the hash here in the
# same commit, and say why on the job's issue (Anand, 27 Dec 2026, 18:34 IST: a criterion added to the brief alone passed every test).
PINNED = {
    "judge-brief-v14.md": "cd9d14a100396305a9f4ec4e2468a35bc2fef01c8642f546be5f116f86bff2d6",
    "rubric-v14.md": "8333ff1f720e40b09d97259ff9035caba9bc8949551711d80cbc45566deb7c43",
    "check-v14.md": "407eec0e115bc661ab08317574241adb2a00e27835b42fa98b49ae9f84d3f383",
    "check-v14.schema.json": "d374e7dbbd8b7ce1932c9068e2824e5bbc3a8892a993d3a5b5d13402571cff67",
    "v14.md": "11e0b2f7c088ddae5045ef615fb3e08157bb8b64bf5e4f60b6640ab9240ae68c",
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


# ------------------------------------------------------------------- the rubric's counted parts (Anand, 27 Dec 2026, 23:17 IST)
# Made-up sentences, each searched against dev's stored transcripts (CLAUDE.md §6): found in none.
WIDGET_GREW = "Widget revenue grew 14 per cent to 610 crore this quarter."
WIDGET_THINK = "We think widget margins should hold near 20 per cent."
WIDGET_EXPECT = "We expect widget sales to rise in the second half."


@pytest.mark.parametrize("text, fails", [
    ("Management said widget revenue rose 14 per cent to 610 crore.", True),                     # a change with a figure, no base
    ("Management said widget revenue rose 14 per cent year on year to 610 crore.", False),
    ("Management said widget revenue rose 14 per cent from 535 crore.", False),                   # from a figure is a base
    ("Management said widget orders fell during the quarter.", False),                            # a direction with no figure needs none
    ("Management said widget orders kept worsening, with the book at 610 crore.", False),
    ("Management said widget revenue rose 14 per cent year on year, and widget margin rose 40 bps.", True),   # a base doesn't carry forward
    ("Management said widget revenue rose 14 per cent and widget margin rose 40 bps, both year on year.", False),  # a list's base at its end
    ("Management said its FY27 widget growth guidance is 12 per cent to 14 per cent.", False),    # a guide for a named full year
    ("Management said widget margin stayed unchanged at its 20 per cent target.", False),         # a guide said to be unchanged
    ("Management said 610 crore of widget growth opportunities are under review.", False),        # growth as a modifier
    ("Management said widget capex may fall between 500 crore and 610 crore.", False),           # lands in a range
    ("Management said widget revenue rose 15 per cent this year.", False),                       # a full year carries its base
    ("Management said widget revenue rose 15 per cent in the first half of this year.", True),   # part of a year doesn't (28 Dec 2026)
    ("Management said widget sales grew 32 per cent last year and by more than 15 per cent in the first 45 days of this year.", True),
    ("Management said widget revenue rose 14 per cent year on year, and 3 per cent in constant currency.", False),
    ("Management said it keeps its outlook of 14 per cent to 15 per cent widget growth for the entire year.", False),   # 28 Dec 2026
    ("Management recalled widget cost guidance of 2 per cent, and said the cost may rise by 30 basis points.", False),  # against the guide
])
def test_rubric_line_5_a_change_with_a_figure_names_its_base(text, fails):
    assert (cs.base_problem("management", text) is not None) is fails, text


def test_the_base_check_leaves_an_analysts_question_to_the_judge():
    assert cs.base_problem("analysts", "An analyst asked why widget revenue rose 14 per cent.") is None
    assert cs.base_problem("unknown", "A participant said widget revenue rose 14 per cent.") is not None


@pytest.mark.parametrize("text, quote, fails", [
    ("Management said widget margins hold near 20 per cent.", WIDGET_THINK, True),               # the hedge dropped
    ("Management said it thinks widget margins should hold near 20 per cent.", WIDGET_THINK, False),
    ("Management said widget sales could rise in the second half.", WIDGET_EXPECT, True),         # weaker than "we expect"
    ("Management said widget sales should rise in the second half.", WIDGET_EXPECT, True),
    ("Management expects widget sales to rise in the second half.", WIDGET_EXPECT, False),
    ("Management said it could not give a widget sales figure.", WIDGET_EXPECT, False),           # "could not" is no hedge
])
def test_rubric_line_3_a_hedge_is_kept_and_never_made_weaker(text, quote, fails):
    assert (cs.hedge_problem("management", text, [quote]) is not None) is fails, text
    assert cs.hedge_problem("analysts", text, [quote]) is None                                    # an analyst's limits stay with the judge


def test_a_request_is_no_hedge():
    assert cs.hedge_problem("unknown", "A participant asked about widget margins.", ["Could you explain widget margins?"]) is None


def test_rubric_line_7_the_count_gives_pass_borderline_or_fail():
    idx = cs.WordIndex("one two three four five six seven eight nine ten eleven twelve")
    assert cs.copied_run_verdict("one two three four five six seven", idx) == "PASS"
    assert cs.copied_run_verdict("one two three four five six seven eight and more", idx) == "BORDERLINE"
    assert cs.copied_run_verdict("one two three four five six seven eight nine", idx) == "BORDERLINE"
    assert cs.copied_run_verdict("one two three four five six seven eight nine ten", idx) == "FAIL"


def test_code_lines_reports_every_counted_part_a_bullet_breaks():
    idx = cs.WordIndex(WIDGET_GREW)
    got = cs.code_lines("management", "Management said widget revenue rose 14 per cent to 610 crore.", [WIDGET_GREW], idx)
    assert [(ln, v) for ln, v, _ in got] == [(5, "FAIL")]
    copied = cs.code_lines("management", "Widget revenue grew 14 per cent to 610 crore this quarter.", [WIDGET_GREW], idx)
    assert (7, "FAIL") in [(ln, v) for ln, v, _ in copied]


def test_from_v14_a_management_bullet_with_no_base_or_a_dropped_hedge_fails_the_check():
    call = with_turn(5, f"Ravi Rao: {WIDGET_GREW} {WIDGET_THINK} {WIDGET_EXPECT}")
    assert first_management("Management said widget revenue rose 14 per cent to 610 crore.", WIDGET_GREW, call).startswith(
        'a change ("rose") given with a figure and no base')
    assert first_management("Management said widget margins hold near 20 per cent.", WIDGET_THINK, call).startswith(
        'a hedge ("we think") in a quote that its text leaves out')
    assert first_management("Management said widget sales could rise in the second half.", WIDGET_EXPECT, call).startswith(
        'a weaker word ("could") than its quotes say')
    assert first_management("Management said widget revenue rose 14 per cent to 610 crore.", WIDGET_GREW, call, version="v13") is None


@pytest.mark.parametrize("reason", [
    'a change ("rose") given with a figure and no base (rubric line 5)',
    'a hedge ("we think") in a quote that its text leaves out (rubric line 3)',
    'a weaker word ("could") than its quotes say (rubric line 3)',
])
def test_the_counted_parts_reasons_land_in_the_citation_category(reason):
    assert categorise("rejected", reason) == ("citation", True)


def test_the_brief_tells_the_judge_which_parts_code_decides():
    template = (DIR / "judge-brief-v14.md").read_text(encoding="utf-8")
    assert "## What code decides" in template and '"verdict": "PASS|FAIL"' in template
    assert "Line 5: whether the text of a management or unknown bullet names a base for each change it gives with a figure." in template
    assert "don't count copied words" in template and "The 40-word limit and plain English are yours." in template


def test_check_b_reads_a_hyphenated_second_half_as_the_period_the_quote_names():
    """The v14 run on 8 calls (28 Dec 2026): "second-half" in the text names the quote's "second half"."""
    quote = "We expect widget demand to recover in the second half."
    assert cs.timing_problem("Management said second-half widget demand should recover.", [quote]) is None
    assert cs.timing_problem("Management said widget demand should recover.", [quote]) is not None


# ------------------------------------------------------------------------- the checking pass (Anand, 28 Dec 2026, 17:50 IST)
# made-up sentences, each searched against dev's stored transcripts (CLAUDE.md §6): found in none
WIDGET_TARGET = "So the widget volume target is now close to 18 per cent for the full year?"
WIDGET_EXPORTS = "We expect widget exports to grow 9 per cent next year."


def test_rubric_lines_4_and_8_say_what_the_8_call_run_left_open():
    assert "A bullet reports either what has happened or what is expected, never both." in RUBRIC
    assert "Where an answer gives both, the bullet reports one of them." in RUBRIC
    assert "Required: every outlook with a figure, and every guide raised, cut or withdrawn." in RUBRIC
    assert "or where an analyst states it and management's reply directly after it agrees" in RUBRIC
    assert "main growth measure" not in RUBRIC and "never joined in one sentence" not in RUBRIC


def test_the_check_prompt_holds_the_rubric_and_the_parts_code_decides_word_for_word():
    p = cs.check_prompt("v14")
    assert RUBRIC.strip() in p.text and "{{" not in p.text and "<!--" not in p.text
    parts = cs.code_parts("v14")
    assert parts in p.text and parts in (DIR / "judge-brief-v14.md").read_text(encoding="utf-8")
    assert [ln.split(":")[0] for ln in parts.splitlines()] == ["- Line 1", "- Line 3", "- Line 5", "- Line 6", "- Line 7", "- Line 9"]


def test_a_check_template_that_lost_a_place_is_refused(monkeypatch):
    monkeypatch.setattr(cs, "load_prompt", lambda task, version: cs.Prompt(task, version, "no places here\n"))
    with pytest.raises(ValueError, match="exactly once"):
        cs.check_prompt("v14")


def _guide_call(reply: str):
    return with_turns({ANALYST: f"Anil Shah: {WIDGET_TARGET}", ANSWER: f"Ravi Rao: {reply}"})


ANALYST, ANSWER = 4, 5


def with_turns(texts: dict[int, str]):
    return calldoc(build([(sp, role, texts.get(k, t)) for k, (sp, role, t) in enumerate(LINES)]))


def test_the_guide_candidates_hold_managements_outlooks_and_an_analysts_that_management_agrees_with():
    got = cs.guide_candidates(with_turns({2: f"Meera Iyer: {WIDGET_EXPORTS}"}))
    assert any(WIDGET_EXPORTS in g and g.startswith("turn 2 (management, Meera Iyer)") for g in got)
    assert any("We expect margins to stay near 21 per cent" in g for g in got)
    assert not any("EBITDA margin was 21.3 per cent" in g for g in got)                 # a figure with no outlook word
    agreed = cs.guide_candidates(_guide_call("Yes, that's right."))
    assert any(WIDGET_TARGET in g and "agreeing" in g and "turn 5 (management, Ravi Rao)" in g for g in agreed)
    assert not any(WIDGET_TARGET in g for g in cs.guide_candidates(_guide_call("We will see how widget demand moves.")))


OWN_FIRST = ("Revenue from operations rose 12.5 per cent to 4,500 crore in Q2 FY27, year on year.",
             ["Revenue from operations grew 12.5 per cent to 4,500 crore in Q2 FY27."])


def _checked():
    c = check_json(answer(management=[OWN_FIRST] + GOOD_MANAGEMENT[1:]), CALL, version="v14")
    assert c.ok, c.reasons()
    return c


def test_the_check_request_numbers_the_stored_bullets_with_their_quotes_and_lists_the_candidates():
    req = cs.check_request(CALL, _checked(), "v14")
    assert "Bullet 1 (management): Revenue from operations rose 12.5 per cent" in req.instruction
    assert '- quote: "Revenue from operations grew 12.5 per cent to 4,500 crore in Q2 FY27."' in req.instruction
    assert "Bullet 4 (analysts): The margin outlook" in req.instruction
    assert "Guide candidates:" in req.instruction and "We expect margins to stay near 21 per cent" in req.instruction
    assert req.model == OPUS and req.route == "json" and req.schema == load_schema("call_summary", "check-v14")
    assert req.prompt.text == cs.check_prompt("v14").text and "[management · Ravi Rao]" in req.sources[0].text


def test_a_check_that_passes_every_bullet_and_misses_nothing_leaves_the_reply_publishable():
    c = _checked()
    cs.apply_check(c, {"verdicts": [{"bullet": i, "verdict": "PASS", "line": None, "reason": ""} for i in range(1, 6)],
                       "missing": []})
    assert c.ok


def test_a_check_fail_a_missing_verdict_and_a_missing_outlook_go_into_the_retry_note_and_their_categories():
    c = _checked()
    verdicts = [{"bullet": i, "verdict": "PASS", "line": None, "reason": ""} for i in (1, 3, 4, 5)]
    verdicts[1] = {"bullet": 3, "verdict": "FAIL", "line": 5, "reason": "The reader can't tell what the order book is measured against."}
    cs.apply_check(c, {"verdicts": verdicts, "missing": [{"item": "c", "what": "the capex plan of 800 crore, turn 2"}]})
    assert not c.ok
    assert c.bullets[2].problem == ("a check against the rubric found it breaks line 5: The reader can't tell what the order book "
                                    "is measured against.")
    assert c.bullets[1].problem == "the check against the rubric gave no verdict for it"
    assert c.problems == ["the management list leaves out a required item of rubric line 8 (c): the capex plan of 800 crore, turn 2"]
    note = c.note()
    assert "bullet 3" in note and "measured against" in note and "capex plan" in note
    assert categorise("rejected", c.bullets[2].problem) == ("citation", True)
    assert categorise("rejected", c.problems[0]) == ("format", True)


def test_a_check_answer_that_isnt_the_schemas_fails_the_reply():
    c = _checked()
    cs.apply_check(c, {"verdicts": "all fine"})
    assert c.problems == ["not checked against the rubric: the check's answer isn't the schema's JSON"]
    assert categorise("rejected", c.problems[0]) == ("format", True)
