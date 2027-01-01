"""Earnings-call summaries (Spec 02B §5.6, §13.3 and Spec 02B.1 C10; job 2B-11, #174): the request for one transcript and the
checks on the reply. The task that sends it, `equity.calls_ai`, is in ft/jobs/tasks/equity_calls_ai.py.

The transcript goes as one plain-text document block with citations on (the speaker labels are in the text). The request's
instruction carries a roster of the speakers by role, as the rules read it (`equity.call_turn`, written by rules in 2B-09,
never by the model; the labels are the transcript's own, so the roster adds no inference), outside the cited block so that
citations still map to our text. The reply is up to three lists, each under its own heading line: "What management said",
"What analysts asked about", and (only on a call that has turns whose role couldn't be read) "Said by participants whose role
couldn't be read", which isn't attributed to management.

**Checking a reply** (`check`), before anything is stored. Every bullet gets `summaries.py`'s rules (`verify_bullet`): at
least one citation verified in our copy of the transcript, and only figures its cited passages hold; nothing stands outside
the bullets, and each list's count is in range (`ranges`). Then the role rules, from the call's stored turns:
- a management bullet cites only management turns;
- an analysts bullet cites only an analyst's turn, or the management answer that follows it (the management turns that
  follow an analyst's turn directly, several executives answering one question included, until anyone else speaks);
- a bullet of the third list cites only turns whose role couldn't be read;
- a citation that touches a turn of another role (a moderator's included) or text before the first turn fails its bullet;
  so does one that runs from a turn of the right role into another;
- a bullet that names a speaker of this call fails unless that person spoke one of the cited turns. A name counts only
  as written with capital letters; titles and initials can still name (`Mr. Rao`, `R. Rao`). The matching rules are on
  `role_problem`.
A role-held call (more than 10% unknown-role words) keeps every list but may leave a list out when none of its speakers can
support it, with at least three bullets in all; a call whose roles are read has the first two lists in full. A reply with any
dropped bullet, a missing or misplaced list or a count out of range isn't published: the task retries it once with a note
naming the problems, then rejects it (`ft/ai/batch.py`).

**The structured route** (2B-11c, #301; Anand's decision of 6 Nov 2026; prompts from v6, `route_of`). v5's bullets carried the
transcript's own words because the Citations API rewards quoting; a prompt rule against it had no effect. From v6 the model has
no free text to copy into: the reply is the schema's JSON (`config/prompts/call_summary/v6.schema.json`), each bullet its own
sentence (`text`) with its `list` and, in a separate field, the passages that state its point (`quotes`). The transcript goes with
a marker line before each turn (as the guidance extraction's), and `check_json` finds each quote exactly once in our copy of the
text without the markers: the stored citation is that span, never the model's copy of it, so a quote that is not in the
transcript, is found twice, runs across two turns or is over `MAX_QUOTE` characters fails its bullet. Everything else holds as on the
citations route: only figures the quoted passages hold, the role rules, the counts, and the copied-text rule below on the bullet's
text. The route is the request's (`Request.route`), so the stored outputs, the citations and the page links read the same.

**A firm verb needs a firm quote** (#178, the v8 round, 8 Nov 2026; `firm_verb_problem`). The citation check proves a quote exists, not
that the bullet's verb is no stronger than the quote, and the summary gate's two fails were exactly that: a hedge ("we hope margins
could hold") written as "expects". So a management or unknown bullet whose text says "expects", "targets", "guided" or
"will" fails unless one of its quotes holds a firm word of its own (expect, will, target, guide, plan, aim and the like). The check
is deliberately narrow, a word-level backstop to prompt v8's rules on hedges, recalled targets, weight words and partial causes.

**An extent word stays** (#178, the v9 round, 8 Nov 2026; `extent_word_problem`). The v8 draw's other word-level fail: a speaker's
"largely" or "partly" (how much of a cause, how far an effect lands) dropped, so a partial cause or effect read as the whole. So a
bullet of any list fails when one of its quotes holds an extent word (`EXTENT_QUOTE`: largely, mostly, mainly, primarily, partly,
in part and their kin) and its text holds none (`EXTENT_TEXT`: those words, or "main", "most of", "part of", "the bulk" and the like,
so a bullet that says the same thing another way passes). Run over the 420 bullets of dev's 56 published v8 summaries it fires on 8
(none of an analysts list); the tense and exclusion fails of the same draw are prompt v9's rules alone, since no word marks them.

**v11: the Opus round** (#178, 10 Nov 2026; Anand's decision of 10 Nov, 10:35 IST: picks 1 to 6 of the Fable review of 10 Nov). **Which model
writes it** (`MODEL_OF`, `EFFORT_OF`, `MAX_TOKENS_OF`): a prompt version names the prompt and, where it differs from the task's, the model, the
effort and the `max_tokens`. Every version up to v9 runs on the task's own (Haiku 5.5, effort low, 8,000). **v11 is v9's text plus the picks,
on Opus 5.5 at effort high with 16,000 tokens**, for the one last round of the summary gate; a call whose published summary is an earlier
version is asked for again under v11 and keeps that summary unless the v11 reply is published. Opus's batch price is twice Sonnet's and 40
times Haiku's (`config/ai_prices.yaml`), so a run under v11 is priced first. The judge of a v11 draw is a fresh Fable session, never Opus.
From v11 (`STRICT_FROM`, `strict_of`) a reply is also checked as follows, and an earlier version exactly as before:
- **One passage per claim** (pick 1): a management or unknown bullet has exactly one quote (G, `len(quotes) != 1`) and its quotes lie in
  one turn (F, `one_turn_problem`). An analysts bullet keeps its rules (the question, and the answer that follows it, up to `MAX_QUOTES`).
- **Five word checks** (pick 2), each on a bullet's text against its quotes: A `scope_word_problem` (the text says consolidated or standalone,
  no quote does), B `timing_problem` (a quote names a future period, the text has no future or period word), C `cause_problem` (the text gives
  a cause, no quote does), D `short_turn_extent_problem` (the cited turn is at most `SHORT_TURN` characters and holds an extent word the
  text lacks), E `one_line_answer_problem` (a management bullet rests only on turns under `ONE_LINE` characters). The patterns are the review's.
  Fitted to the ten judged fails, so none is proof of a pass; B has the highest false-alarm rate and is the first to drop.
- **The required lists are stated plainly** (pick 6): the request's instruction line says that a call whose roles are read must have at least
  three management and two analysts bullets, and that an analysts bullet's quote is the question; `ranges` is unchanged.
- **A cut must leave a finished sentence** (#613, 2B-09c; Anand's decision of 17 Nov 2026, 14:03 IST, after #542 part 2): when the copied-text
  rule below cuts a bullet and the lead-in doesn't end at a clause or sentence end (`Echo.clean` is false), the bullet fails (`UNCLEAN_CUT`)
  and the reply takes the retry with a note. #542's judges found a six-word lead-in that named no topic (2249/6), which passed because six
  words is exactly `MIN_CUT_WORDS`; #185's final-half judge reported two more (2176/1, 2171/6). A clean cut still passes, cut.

**v13: coverage** (27 Dec 2026; Anand's decision of 27 Dec, 17:18 IST, "Write v13"). A blind Sonnet round over the 13 Duet calls (v11's
rules, written on Opus) passed none: 72 of 88 bullets passed, and 12 calls left out the call's headline figure or management's outlook,
which no version had asked for (v11 said "usually 3 or 4" management bullets, and the writers filled them with past results). v13 is v11's
text plus the Duet round's subsidiary rule, a management list in order (the headline result, then each outlook with a figure or a
direction, from the opening remarks or an answer, then the rest), and "some" as an extent word in the prompt only (as a code check it
caught 1 true slip among the round's 88 bullets and 7 sound ones). Its one code change is check E's exception (`SHORT_ANSWER_FROM`,
`own_terms`): from v13 a management bullet on a short answer passes when its quote names its own figure and period. It runs as v11
(`MODEL_OF`, `EFFORT_OF`, `MAX_TOKENS_OF`), and the task's current version stays v11 (`equity_calls_ai.PROMPT_VERSION`), so nothing
asks for v13 until a run is approved.

**v14: one rubric** (27 Dec 2026; Anand's decision of 27 Dec, 18:16 IST, "Build the rubric"). Both judged rounds failed for one cause: the
writer prompt and the judge brief defined a good summary in two texts, so 24 of the judge's 26 findings were rules the writer never saw in
the same words. From v14 every criterion is one numbered line of `rubric-v14.md`, sent word for word in the prompt and in the judge brief
(`judge_brief`), with a test that both copies match; the judge fails a bullet only on a rubric line and marks anything else NOTE, for Anand
to turn into a rubric line or not. The two lines a word can mark are code from `RUBRIC_FROM`: line 7, a copied run of 10 or more words
(`copied_run_problem`), and line 6, an analysts bullet whose analyst quotes hold neither a question mark nor one of the rubric's request
phrases (`question_problem`). Revised in place (Anand, 27 Dec, 20:08 IST, "Build the root-cause fix") after two blind Sonnet judges of
the rubric pinned at 9463da9 split on 17 of 99 verdicts over old summaries: the rubric now defines the passage (the quote's sentences and
the sentence either side, in one turn), the reader and one rule for doubt for every line, holds every rule v13's prompt stated, and the
judge brief asks each judge to list every reading it had to choose; from v14 the request no longer restates the quote rules of line 6.
After the blind round 3 (rubric at 84883ce) split on 9 of 99 verdicts, 8 of them on parts a word can mark, those parts are code too
(Anand, 27 Dec 2026, 23:17 IST, "Yes, build and test"): line 5's base of a change given with a figure (`base_problem`), line 3's hedges
kept and never made weaker (`hedge_problem`) beside the extent words, and line 7's count as PASS, BORDERLINE or FAIL (`copied_run_verdict`);
`code_lines` gives a judge round the code's verdicts, and the brief tells the judges not to rule on these parts.
After the 8-call run passed 2 of 8 calls (Anand, 28 Dec 2026, 17:50 IST, "yes go ahead"), rubric line 4 says a bullet reports what
happened or what is expected, never both, line 8 (c) requires every outlook with a figure that management gives or agrees with, and a
checking pass reads each bullet cold against the rubric (`check_request`, `apply_check`, prompt `check-v14.md`): its FAILs go into the
one retry. The batch runner doesn't send it yet; it is tested on stored calls before that wiring.

**Copied text** (2B-11c, #301; `apply_echo`). Visitors see only the quotes of verified citations, never a transcript's text
(`CLAUDE.md` §1), and the Earnings calls tab shows a bullet in full, so a bullet may not carry the transcript's own words
(on dev, 65% of v5's bullets were a short paraphrase followed by the cited passage verbatim). A run of more than
`MAX_ECHO_CHARS` characters found verbatim in the transcript (whitespace, curly quotes and dashes aside; case kept) is copied
text. One that reaches the bullet's end (up to `ECHO_TAIL_CHARS` characters of punctuation or quotes may follow) is cut, where
it starts, and the bullet stands on its lead-in with its citations unchanged (the quote function still shows the source,
at most 400 characters); this repeats while the new end is a copied run. Copied text anywhere else, or a lead-in under
`MIN_CUT_WORDS` words, or a figure that is no longer in the cited passages, fails the bullet ("copies transcript text"); from
v11, so does a cut whose lead-in doesn't end at a clause or sentence end (above). The same function re-checks the outputs stored
before the rule (`equity.calls_ai`'s re-check, no AI), which counts the unclean cuts and fails none of them. Module 1's summaries
don't use it.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from ft.ai import summaries
from ft.ai.citations import locate_quote
from ft.ai.client import OPUS, PROMPTS, Prompt, Reply, Request, Source, load_prompt, load_schema
from ft.ai.summaries import Bullet, Checked, Cited
from ft.engines.document.text import normalize_inline

TASK = "call_summary"
HEADINGS = ("What management said", "What analysts asked about", "Said by participants whose role couldn't be read")
LISTS = ("management", "analysts", "unknown")         # the content's tag for each heading's bullets
MIN_ROLE_HELD = 3                                     # a role-held call's summary has at least this many bullets in all
ROSTER_ROLES = (("management", "Management"), ("analyst", "Analysts"), ("moderator", "Moderator"),
                ("unknown", "Role couldn't be read"))
MAX_ESTIMATED_TOKENS = 60_000                         # §5.5: a transcript above this is skipped with a warning naming it
MAX_ECHO_CHARS = 80                                   # a run longer than this found verbatim in the transcript is copied text
MIN_CUT_WORDS = 6                                     # a bullet cut to its lead-in keeps at least this many words
ECHO_TAIL_CHARS = 5                                   # punctuation or quotes allowed after a copied run that ends a bullet
ECHO_RULE = "echo-1"                                  # the rule's name: stamped on the outputs checked or re-checked under it
JSON_FROM = 6                                         # prompt versions from v6 take the structured (json) route, v1-v5 the citations route
MAX_QUOTE = 400                                       # code points: a quote's span (CLAUDE.md §1: visitors see at most 400 of a quote)
MAX_QUOTES = 3                                        # quotes a bullet may rest on
# What a prompt version names beyond the prompt (#178, the Opus round, 10 Nov 2026; Anand's decision of 10 Nov, picks 4 and 6). Every
# version up to v9 runs on the task's own settings (Haiku 5.5, effort low, 8,000 tokens): a version listed here names its own, and
# every other version is exactly as it ran. **v11 is v9's text plus the Fable review's picks, on Opus 5.5 at effort high with 16,000
# tokens** (adaptive thinking counts towards them), the last round of the summary gate.
MODEL_OF = {"v11": OPUS, "v13": OPUS, "v14": OPUS}    # the model of a prompt version that doesn't run on the task's (Haiku 5.5)
EFFORT_OF = {"v11": "high", "v13": "high", "v14": "high"}  # its `output_config.effort` where it isn't the task's (low); Opus 5.5's default is medium
MAX_TOKENS_OF = {"v11": 16_000, "v13": 16_000, "v14": 16_000}  # its `max_tokens` where it isn't the task's (8,000)
STRICT_FROM = 11                                      # prompt versions from v11 get checks A to G below and state the required lists plainly
ONE_PASSAGE_LISTS = ("management", "unknown")         # checks F and G: the lists whose bullets state what a speaker claims (an analysts bullet keeps the question and its answer)
SHORT_TURN = 1_000                                    # check D: a cited turn of at most this many characters is searched whole for an extent word
ONE_LINE = 150                                        # check E: a management bullet whose longest cited turn is under this many characters rests on a one-line answer
# Check E's one exception, from v13 (Anand's decision of 27 Dec 2026, 17:18 IST, "Write v13", after the blind Sonnet round of the 13 Duet
# calls: one call's main guidance was a 138-character answer that named its own figure and period, and no list could hold it). A short answer whose quote names its own figure (a digit) and its own period (`SHORT_ANSWER_PERIOD`) restates the condition
# the question set, so it stands as a management bullet; a bare "yes, mostly" or "no, that is a one-off" still fails. Narrowed with his OK
# (CLAUDE.md §7). v11 and v12 keep check E exactly as it was.
SHORT_ANSWER_FROM = 13
# The rubric (27 Dec 2026; Anand's decision of 27 Dec, 18:16 IST, "Build the rubric"). From v14 every criterion a summary is judged on is one
# numbered line of config/prompts/call_summary/rubric-<version>.md, sent word for word in the prompt and in the judge brief (`judge_brief`),
# and the two lines a word can mark are also code: line 7 (`copied_run_problem`: a run of `MAX_COPIED_WORDS` + 1 or more words of the
# transcript in the text) and line 6 (`question_problem`: an analysts bullet's analyst quotes hold no question mark). Measured on the 120
# bullets of the two judged rounds: line 7 fails 13 (the v13 judge failed or flagged each it saw; the v11 judge, with no number, passed
# its 10), and line 6 fails exactly the one bullet a judge failed for quoting an analyst's lead-in. Line 6 takes a clear request as well as a
# question mark (Anand, 27 Dec 2026, 18:34 IST: on dev, 437 of 5,764 analyst turns of 25 words or more have no question mark, and 139 of
# those use request wording).
RUBRIC_FROM = 14
PROMPTS_DIR = PROMPTS / "call_summary"
MAX_COPIED_WORDS = 9                                  # rubric line 7: 10 or more words in a row of the transcript fail (the prompt asks for 7 at most)
_WORD = re.compile(r"[a-z0-9]+(?:[.,'][a-z0-9]+)*")       # a hyphen splits a word, as rubric line 7 says ("year-on-year" is 3)
REQUEST = re.compile(r"\b(?:could you|can you|would you|wanted to understand|help us understand)\b", re.IGNORECASE)   # rubric line 6, its words
SHORT_ANSWER_FIGURE = re.compile(r"\d")
SHORT_ANSWER_PERIOD = re.compile(r"\b(?:FY\s?'?\d{2,4}|F'\d{2}|Q[1-4]|H[12]|(?:first|second)\s+half|full[- ]year|(?:this|next|coming|current)\s+(?:financial\s+|fiscal\s+)?(?:year|quarter|half)|(?:next|coming)\s+(?:few|couple\s+of|two|three)\s+(?:quarters|years|months)|for\s+the\s+year|(?:19|20)\d{2})\b", re.IGNORECASE)
# A firm guidance verb in a bullet's text needs a quote in which a speaker is that firm (#178, the v8 round, 8 Nov 2026; Anand's ruling
# of 8 Nov: "a bullet with a firm guidance verb, such as expects, will, targets or guided, whose cited passages contain no firm verb is
# rejected"). The text's verbs are the ones the v7 re-draw's two fails turned on; the quote's side is wide on purpose, so the check
# rejects only a bullet none of whose quotes holds any firm word at all (a hedge such as "we hope margins could hold" has none).
FIRM_TEXT = re.compile(r"\b(expects?|expected|expecting|targets|targeting|guided|guides|guiding|will)\b")
FIRM_QUOTE = re.compile(r"expect|\bwill\b|[’']ll\b|\btarget|\bguid(?:e|ed|es|ing|ance)\b|going to|\bplan|\baim|\bintend|\bcommit"
                        r"|\bconfiden|\bprojec|\bforecast|\banticipat", re.IGNORECASE)
FIRM_LISTS = ("management", "unknown")                # the lists whose bullets state what a speaker says will happen (an analysts bullet reports a question)
# An extent word in a quote needs one in the bullet's text (#178, the v9 round, 8 Nov 2026; Anand's decision of 8 Nov, 15:32 IST, item 3c:
# "a bullet is rejected when one of its quotes holds one of those extent words and its text holds none of them"). The quote's side is
# the narrow list, the text's side the wide one, so that only a bullet that gives no sign of the extent at all is rejected; a bullet
# that says "most of" or "the main reason" instead of the speaker's "largely" passes.
EXTENT_QUOTE = re.compile(r"\b(largely|mostly|mainly|primarily|chiefly|principally|predominantly|majorly|partly|partially|in part)\b",
                          re.IGNORECASE)
EXTENT_TEXT = re.compile(r"\b(largely|mostly|mainly|primarily|chiefly|principally|predominantly|majorly|partly|partially|in part"
                         r"|main|chief|principal|predominant|majority|bulk|most of|much of|part of|some of|portion"
                         r"|to some extent|to an extent|to a degree)\b", re.IGNORECASE)
# Checks A to E (#178, the Opus round, 10 Nov 2026; the Fable review of 10 Nov, §3 Q2 and its appendix; pick 2). Each is a word check on a bullet's
# text against its quotes (D: against the turn they sit in), written to catch a kind of slip no earlier check sees, and each is fitted to the
# judged fails of v7 to v10, so none is proof of a pass. They run from v11 on (`STRICT_FROM`), on every list unless it says otherwise.
SCOPE_WORD = re.compile(r"\b(consolidated|stand-?alone)\b", re.IGNORECASE)                                        # A: the text's side, and the quote's
_MONTH = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
          r"|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b")
TIMING_QUOTE = re.compile(                                                                                         # B: the quote's side
    r"\b(?:(?:next|coming)\s+(?:(?:couple\s+of|few|two|three)\s+)?(?:quarters?|years?|months?)\b"
    r"|going\s+forward\b|second\s+half\b|H2\b"
    r"|from\s+(?:next\b|the\s+coming\b|(?:the\s+)?\d{1,2}(?:st|nd|rd|th)\b|\d{1,2}\s+(?:of\s+)?" + _MONTH + r"|" + _MONTH + r"))",
    re.IGNORECASE)
TIMING_TEXT = re.compile(r"\b(next|coming|forward|second[- ]half|later|ahead|upcoming|subsequent|following|rest of|remaining"       # B: the text's side:
                         r"|quarters|months|years|from)\b", re.IGNORECASE)                                            # any one clears it
CAUSE_TEXT = re.compile(r"\b(?:due to|because|driven by|linked|attribut\w*|owing to|on account of|led by|thanks to|as a result of"
                        r"|result of|reflecting|reflects|reflected|caused|stemm\w*)\b", re.IGNORECASE)               # C: the text's side
CAUSE_QUOTE = re.compile(r"\b(?:because|due to|on account of|driven by|led by|owing to|thanks to|result of|reasons?|caused"      # C: the quote's side:
                         r"|attribut\w*|contribut\w*|impact\w*|helped|aided|supported by|primarily|mainly|largely|mostly"  # any one clears it
                         r"|partly|since|as a result|thereby|hence|which is why|that is why)\b", re.IGNORECASE)
# A cut that leaves the lead-in short of a clause or sentence end (#613, 2B-09c; Anand's decision of 17 Nov 2026, 14:03 IST, after #542
# part 2's output 2249/6): from v11 (`strict`) the bullet fails with this, so the reply takes the retry with a note. `Echo.clean` is the test.
UNCLEAN_CUT = "copies transcript text (cutting the copied end leaves an unfinished sentence)"
_TRAIL = " :;,-\u2014\u2013\"'\u201c\u201d\u2018\u2019\u2026"        # stripped from the end of a lead-in
_CLAUSE_END = ".!?:;,\u2014\u2013"                          # a lead-in that ends on one of these ends at a clause or sentence


@dataclass(frozen=True)
class Turn:
    """One speaker turn of the transcript, as `equity.call_turn` holds it (code-point offsets into the canonical text)."""
    turn_no: int
    char_start: int
    char_end: int
    speaker: str
    role: str                         # management | analyst | moderator | unknown
    section: str                      # opening | qa | closing


@dataclass(frozen=True)
class CallDoc:
    """A stored transcript as the summary sees it."""
    document_id: int
    text: str                         # the canonical text (the chunks, concatenated)
    title: str                        # 'Infosys Limited · Q2 FY27 earnings call transcript'
    company: str
    fiscal_label: str | None          # 'Q2 FY27'
    day: date | None                  # the call date, else the day the transcript was filed
    turns: tuple[Turn, ...] = ()
    role_held: bool = False           # more than 10% of the call's words have an unknown role (turns.ROLE_HOLD_SHARE)
    fy_end_month: int | None = None   # the company's fiscal-year end month (equity.company): the guidance extraction's


def _when(d: date | None) -> str:
    return f"{d.day} {d:%b %Y}" if d else "date not recorded"


def ranges(*, role_held: bool, has_unknown: bool) -> tuple[tuple[int, int], ...]:
    """The bullet count (lowest, highest) of each list (Spec 02B.1 C10). A call whose roles are read: management 3-6,
    analysts 2-4, and the third list 0-4 only when the call has turns whose role couldn't be read. A role-held call: each
    list 0-6, 0-4 and 0-4 (a list may be left out), with `MIN_ROLE_HELD` bullets in all."""
    if role_held:
        return ((0, 6), (0, 4), (0, 4))
    return ((3, 6), (2, 4), (0, 4) if has_unknown else (0, 0))


def roster(turns: Sequence[Turn]) -> list[tuple[str, list[str]]]:
    """The speakers by role as the rules read it, in order of first appearance: [(role label, labels as the transcript
    gives them)], for the roles that have speakers."""
    by: dict[str, list[str]] = {}
    for t in sorted(turns, key=lambda t: t.turn_no):
        if t.speaker and t.speaker not in by.setdefault(t.role, []):
            by[t.role].append(t.speaker)
    return [(label, by[role]) for role, label in ROSTER_ROLES if by.get(role)]


def route_of(version: str) -> str:
    """`json` for a prompt version that takes the structured route (v6 on), else `citations`."""
    m = re.fullmatch(r"v(\d+)", version)
    return "json" if m and int(m.group(1)) >= JSON_FROM else "citations"


def model_of(version: str) -> str | None:
    """The model a prompt version names (`MODEL_OF`), or None for the task's own (Haiku 5.5)."""
    return MODEL_OF.get(version)


def effort_of(version: str) -> str | None:
    """The effort a prompt version names (`EFFORT_OF`), or None for the task's own (low)."""
    return EFFORT_OF.get(version)


def max_tokens_of(version: str) -> int | None:
    """The `max_tokens` a prompt version names (`MAX_TOKENS_OF`), or None for the task's own (8,000)."""
    return MAX_TOKENS_OF.get(version)


def _roster_lines(call: CallDoc) -> list[str]:
    lines = ["The speakers, as the transcript labels them, by the role our rules read for each:"]
    return lines + [f"- {label}: {'; '.join(names)}" for label, names in roster(call.turns)]


def call_summary_request(call: CallDoc, prompt: Prompt, *, note: str | None = None, schema: dict | None = None) -> Request:
    """The request for one transcript: the citations route for prompts v1-v5, the structured route (`schema`: the prompt's
    JSON schema) from v6."""
    if route_of(prompt.version) == "json":
        return structured_request(call, prompt, schema, note=note)
    has_unknown = any(t.role == "unknown" for t in call.turns)
    rng = ranges(role_held=call.role_held, has_unknown=has_unknown)
    quarter = f" · {call.fiscal_label}" if call.fiscal_label else ""
    src = Source(call.document_id, call.text, call.title, context=f"{call.company} · Earnings call{quarter} · {_when(call.day)}")
    lines = _roster_lines(call)
    lists = [f'"{HEADINGS[i]}" ({lo} to {hi} bullets)' if lo else f'"{HEADINGS[i]}" (up to {hi} bullets)'
             for i, (lo, hi) in enumerate(rng) if hi > 0]
    lines.append(f"Summarise the earnings call above ({call.title}) in these lists, following the rules: "
                 + ", ".join(lists) + ".")
    if call.role_held:
        lines.append(f"This call's roles are only partly read. Write each list you can support from turns of the right "
                     f"role, and leave out entirely (heading included) a list those turns can't support, with at least "
                     f"{MIN_ROLE_HELD} bullets in all.")
    elif has_unknown:
        lines.append(f'Write "{HEADINGS[2]}" only if those participants said something worth a bullet; otherwise leave it '
                     f"out entirely, heading included.")
    return Request(TASK, prompt, (src,), "\n".join(lines), note=summaries.note_block(note))


def _json_note(note: str | None) -> str | None:
    """The structured route's retry note, in its own last block (so the retry can read the first attempt's cached prefix)."""
    if not note:
        return None
    return ("Your previous answer to this request couldn't be published: " + note
            + "\nAnswer again as the schema's JSON, following every rule. Quote each passage exactly from the transcript, "
              "character for character, and write numbers only as the quoted passage writes them.")


def structured_request(call: CallDoc, prompt: Prompt, schema: dict | None, *, note: str | None = None) -> Request:
    """The structured route's request (prompts from v6): the transcript as one plain-text document block without citations,
    with a marker line before each turn (the guidance extraction's `marked_text`: the role our rules read for each speaker),
    and the reply the schema's JSON. The markers aren't in our copy of the text, where `check_json` finds the quotes."""
    # imported here, not at the top: guidance_extraction imports this module
    from ft.ai.guidance_extraction import marked_text
    if schema is None:
        raise ValueError(f"{prompt.task} {prompt.version}: the structured route needs the prompt's JSON schema")
    has_unknown = any(t.role == "unknown" for t in call.turns)
    rng = ranges(role_held=call.role_held, has_unknown=has_unknown)
    quarter = f" · {call.fiscal_label}" if call.fiscal_label else ""
    src = Source(call.document_id, marked_text(call), call.title,
                 context=f"{call.company} · Earnings call{quarter} · {_when(call.day)}")
    lines = _roster_lines(call)
    strict = strict_of(prompt.version)
    lists = [f'"{LISTS[i]}" ({lo} to {hi} bullets{", required" if strict and not call.role_held else ""})' if lo
             else f'"{LISTS[i]}" (up to {hi} bullets)' for i, (lo, hi) in enumerate(rng) if hi > 0]
    lines.append(f"Summarise the earnings call above ({call.title}) as the schema's JSON, following the rules. The lists that "
                 "apply: " + ", ".join(lists) + ".")
    if call.role_held:
        lines.append(f"This call's roles are only partly read. Write each list you can support from turns of the right "
                     f"role, and leave out entirely a list those turns can't support, with at least {MIN_ROLE_HELD} bullets "
                     f"in all.")
    elif strict:                                      # v11 (#178, pick 6): the required lists, stated plainly
        lines.append(f'This call\'s roles are read, so the reply must hold at least {rng[0][0]} "management" bullets and at least '
                     f'{rng[1][0]} "analysts" bullets, or it can\'t be published.')
    if strict and (version_no(prompt.version) or 0) < RUBRIC_FROM:     # from v14 rubric line 6 states this, and only there
        lines.append("An \"analysts\" bullet's quote is the analyst's question itself. A \"management\" or \"unknown\" bullet has "
                     "exactly one quote, from one turn.")
    if has_unknown and not call.role_held:
        lines.append('Write the "unknown" list only if those participants said something worth a bullet; otherwise leave it '
                     "out entirely.")
    return Request(TASK, prompt, (src,), "\n".join(lines), model=model_of(prompt.version), schema=schema, note=_json_note(note),
                   route="json", effort=effort_of(prompt.version), max_tokens=max_tokens_of(prompt.version))


def answer_turns(turns: Sequence[Turn]) -> set[int]:
    """The turn numbers of the management answers: management turns that follow an analyst's turn directly, as one run
    (several executives answering one question), until any other role speaks. A moderator or an unknown turn between an
    analyst and a management turn means the management turn isn't an answer we can tie to the question."""
    out: set[int] = set()
    prev = None                       # 'analyst' | 'answer' | the previous turn's other role
    for t in sorted(turns, key=lambda t: t.turn_no):
        if t.role == "management":
            if prev in ("analyst", "answer"):
                out.add(t.turn_no)
                prev = "answer"
            else:
                prev = "management"
        else:
            prev = t.role
    return out


# Speaker matching for `role_problem`. A bullet names a person of this call under these rules:
# 1. A name counts only as written with capital letters in the bullet. Possessive 's is removed before splitting
#    into words. Dots are dropped, so "S.K. Kumar" and "S K Kumar" are the same tokens.
# 2. Drop titles wherever they stand: Mr, Ms, Mrs, Dr, Shri, Smt, Sh, Sri, Prof, Professor, with or without a period.
# 3. The full name matches when every token matches in order. A single letter is an initial only when it is a capital
#    next to a written-out part of the name, never "a", "I" or "M&A" ("R. Rao" = "Ravi Rao").
# 4. A label ending in one letter is matched only by the full label.
# 5. A last name alone counts only if it has 3 or more letters, only one speaker has it, and it stands beside a title
#    or a speech verb (said, asked, added, noted, stated, explained, reaffirmed, recalled, named, put, told).
# 6. Two labels for one person count as one ("Jain" and "Manoj Jain"; "A.S. Kumar" and "Arun Sunder Kumar").
# 7. Generic labels (Management, Analyst, Participant, Moderator, Operator) are roles, not people: the word
#    "management" in a bullet does not name a speaker labelled Management.
# A bullet that names nobody is left to the role rules alone. A named speaker must have spoken at least one cited turn.
_GENERIC_SPEAKERS = frozenset({"management", "analyst", "participant", "moderator", "operator"})
_TITLES = frozenset({"mr", "ms", "mrs", "dr", "shri", "smt", "sh", "sri", "prof", "professor"})
_SPEECH_VERBS = frozenset({"said", "asked", "added", "noted", "stated", "explained", "reaffirmed", "recalled",
                           "named", "put", "told"})
_POSSESSIVE = re.compile(r"(?<=[A-Za-z])['\u2019]s\b")
_LABEL_TOKEN = re.compile(r"[a-z0-9]+")
_BULLET_WORD = re.compile(r"[A-Za-z]+")


def _label_tokens(label: str) -> list[str]:
    """A speaker label as name tokens, titles, dots and possessives dropped."""
    s = " ".join(label.split()).casefold()
    s = _POSSESSIVE.sub("", s)
    s = s.replace(".", " ").replace("'", " ").replace("\u2019", " ").replace("-", " ")
    return [t for t in _LABEL_TOKEN.findall(s) if t not in _TITLES]


def _bullet_words(text: str) -> list[str]:
    """The bullet as words, possessive 's removed first. Capitals are kept: a name counts only as written with them."""
    return _BULLET_WORD.findall(_POSSESSIVE.sub("", text))


def _label_token_match(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) == 1 and b.startswith(a):
        return True
    return len(b) == 1 and a.startswith(b)


def _label_full_match(a: Sequence[str], b: Sequence[str]) -> bool:
    return bool(a) and len(a) == len(b) and all(_label_token_match(x, y) for x, y in zip(a, b, strict=True))


def _is_name_word(word: str) -> bool:
    return bool(word) and word[0].isupper() and word.casefold() not in _TITLES


def _window_matches(window: Sequence[str], spoken: Sequence[str]) -> bool:
    """True if these bullet words are the spoken name. A label ending in one letter needs the full label."""
    if not spoken or len(window) != len(spoken) or any(not _is_name_word(w) for w in window):
        return False
    full_only = len(spoken[-1]) == 1
    written = [len(w) > 1 for w in window]
    for i, (word, token) in enumerate(zip(window, spoken, strict=True)):
        said = word.casefold()
        if said == token:
            continue
        if full_only or len(said) != 1 or len(token) == 1 or not token.startswith(said):
            return False
        left = i > 0 and written[i - 1]
        right = i + 1 < len(window) and written[i + 1]
        if not (left or right):
            return False
    return True


def _beside_title_or_verb(words: Sequence[str], i: int) -> bool:
    for j in (i - 1, i + 1):
        if 0 <= j < len(words) and words[j].casefold() in _TITLES | _SPEECH_VERBS:
            return True
    return False


class _Person:
    """One person of the call: every label that names them, and those labels' tokens."""

    def __init__(self, label: str, tokens: list[str]):
        self.labels = {label}
        self.forms = [tokens]

    def add(self, label: str, tokens: list[str]) -> None:
        self.labels.add(label)
        if tokens not in self.forms:
            self.forms.append(tokens)

    @property
    def last(self) -> str:
        return max(self.forms, key=len)[-1]


def _people_of(turns: Sequence[Turn]) -> tuple[list[_Person], dict[str, int]]:
    """Each named person of the call once, and each stored label's person index. Generic role labels are left out."""
    labels: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    for t in turns:
        tokens = _label_tokens(t.speaker)
        if not tokens or tokens[0] in _GENERIC_SPEAKERS or t.speaker in seen:
            continue
        seen.add(t.speaker)
        labels.append((t.speaker, tokens))
    parent = list(range(len(labels)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i, (_, a) in enumerate(labels):
        for j in range(i + 1, len(labels)):
            if _label_full_match(a, labels[j][1]):
                union(i, j)
    longer_last: dict[str, set[int]] = {}
    for i, (_, tokens) in enumerate(labels):
        if len(tokens) > 1:
            longer_last.setdefault(tokens[-1], set()).add(find(i))
    for i, (_, tokens) in enumerate(labels):
        if len(tokens) == 1 and len(longer_last.get(tokens[0], ())) == 1:
            union(i, next(iter(longer_last[tokens[0]])))
    people: list[_Person] = []
    root_at: dict[int, int] = {}
    by_label: dict[str, int] = {}
    for i, (label, tokens) in enumerate(labels):
        root = find(i)
        if root not in root_at:
            root_at[root] = len(people)
            people.append(_Person(label, tokens))
        else:
            people[root_at[root]].add(label, tokens)
        by_label[label] = root_at[root]
    return people, by_label


def _named_in(text: str, turns: Sequence[Turn]) -> list[int]:
    """The call's people named in `text`, as indices into `_people_of`, under the matching rules above."""
    words = _bullet_words(text)
    people, _ = _people_of(turns)
    last_count: dict[str, int] = {}
    for person in people:
        last_count[person.last] = last_count.get(person.last, 0) + 1
    named = []
    for pid, person in enumerate(people):
        hit = False
        for tokens in person.forms:
            n = len(tokens)
            if n and any(_window_matches(words[i:i + n], tokens) for i in range(len(words) - n + 1)):
                hit = True
                break
        last = person.last
        if (not hit and len(last) >= 3 and last_count[last] == 1
                and all(len(form[-1]) > 1 for form in person.forms)):
            hit = any(_is_name_word(w) and w.casefold() == last and _beside_title_or_verb(words, i)
                      for i, w in enumerate(words))
        if hit:
            named.append(pid)
    return named


def role_problem(kind: str, cited: Sequence[Cited], turns: Sequence[Turn], answers: set[int],
                 text: str = "") -> str | None:
    """Why a bullet of this list (`LISTS`) rests on turns it may not, or None. Every turn a citation touches must be one
    the list allows. When `text` is given, a speaker the bullet names must have spoken one of those turns: the role check
    alone would keep a management quote attributed to the wrong executive. See the matching rules above `_label_tokens`."""
    who, what = {"management": ("a management bullet", "management turns only"),
                 "analysts": ("an analysts bullet", "an analyst's question or the management answer that follows it only"),
                 "unknown": ("a bullet on participants whose role couldn't be read",
                             "turns whose role couldn't be read only")}[kind]
    _, by_label = _people_of(turns)
    speakers: set[int] = set()
    for c in cited:
        hit = [t for t in turns if t.char_start < c.end and c.start < t.char_end]
        if not hit:
            return "cites text outside any speaker turn"
        for t in hit:
            allowed = (t.role == "management" if kind == "management"
                       else t.role == "unknown" if kind == "unknown" else (t.role == "analyst" or t.turn_no in answers))
            if not allowed:
                return f"{who} cites a turn whose role is {t.role} ({what})"
            if t.speaker in by_label:
                speakers.add(by_label[t.speaker])
    if text:
        for pid in _named_in(text, turns):
            if pid not in speakers:
                return "names a speaker who did not speak the cited turn"
    return None


def firm_verb_problem(kind: str, text: str, passages: Sequence[str]) -> str | None:
    """Why a bullet states what a speaker says will happen more firmly than any of its quotes does, or None. A bullet of the
    management or unknown list whose text has "expects", "targets", "guided" or "will" (`FIRM_TEXT`) rests on a quote with a firm
    word of its own (`FIRM_QUOTE`: expect, will, 'll, target, guide, plan, aim, going to and the like). None of its quotes having
    one means the model firmed up a hedge or a recollection ("we hope margins could hold" written as "expects"). A word-level
    check: it can't tell a noun ("targets") from a verb, so it can reject a sound bullet that the retry then rewrites."""
    if kind not in FIRM_LISTS:
        return None
    m = FIRM_TEXT.search(text)
    if m is None or any(FIRM_QUOTE.search(p) for p in passages):
        return None
    return f'a firm verb ("{m.group(1)}") that none of its quotes says'


def extent_word_problem(text: str, passages: Sequence[str]) -> str | None:
    """Why a bullet drops an extent word its quote has, or None. A bullet any of whose quotes holds an extent word
    (`EXTENT_QUOTE`: largely, mostly, mainly, primarily, partly, in part and their kin) while its text holds no word of that
    kind (`EXTENT_TEXT`, wider on purpose) states the point as the whole cause or the whole effect. A word-level check: a quote
    may use the word of another sentence than the bullet's point, and then the retry rewrites the bullet (or quotes a shorter
    passage), as it does for a firm verb."""
    for p in passages:
        m = EXTENT_QUOTE.search(p)
        if m is not None:
            return None if EXTENT_TEXT.search(text) else f'an extent word ("{m.group(1).lower()}") in a quote that its text leaves out'
    return None


def strict_of(version: str) -> bool:
    """Whether a prompt version gets checks A to G and the plain statement of the required lists (v11 on, `STRICT_FROM`)."""
    m = re.fullmatch(r"v(\d+)", version)
    return bool(m) and int(m.group(1)) >= STRICT_FROM


def scope_word_problem(text: str, passages: Sequence[str]) -> str | None:
    """Check A (#178, the Opus round): why a bullet adds a scope word, or None. The text says "consolidated" or "standalone" and none of
    its quotes says either: a basis the speaker did not name (the v10 draw's 1865/3). A word-level check: a quote that says the other
    word of the pair passes, and a bullet about a speaker who did mention it passes."""
    m = SCOPE_WORD.search(text)
    if m is None or any(SCOPE_WORD.search(p) for p in passages):
        return None
    return f'a scope word ("{m.group(1).lower()}") that none of its quotes says'


def timing_problem(text: str, passages: Sequence[str]) -> str | None:
    """Check B (#178, the Opus round): why a bullet drops a future period its quote names, or None. A quote holds a future-period
    phrase (`TIMING_QUOTE`: "next quarter", "going forward", "second half", "from next month") and the text holds no future or period word
    (`TIMING_TEXT`, wider on purpose): a change announced for later written as plain or done (the v8 and v10 draws' tense fails, 1567/3 and
    1878/0). The costliest of the new checks, with a false-alarm rate nobody measured: the first to drop if the yield falls too far."""
    for p in passages:
        m = TIMING_QUOTE.search(p)
        if m is not None:
            return None if TIMING_TEXT.search(text) else f'a future period ("{" ".join(m.group(0).lower().split())}") in a quote that its text leaves out'
    return None


def cause_problem(text: str, passages: Sequence[str]) -> str | None:
    """Check C (#178, the Opus round): why a bullet gives a cause no quote gives, or None. The text holds a causal word (`CAUSE_TEXT`: "due
    to", "because", "driven by", "reflecting" and the like) and no quote holds one (`CAUSE_QUOTE`, wider on purpose): a cause the
    model inferred, or one of several given as the whole (the partial-cause fails, 1675/1 and 1839/9)."""
    m = CAUSE_TEXT.search(text)
    if m is None or any(CAUSE_QUOTE.search(p) for p in passages):
        return None
    return f'a cause ("{m.group(0).lower()}") that none of its quotes gives'


def short_turn_extent_problem(text: str, turns: Sequence[str]) -> str | None:
    """Check D (#178, the Opus round): why a bullet drops an extent word of the short turn it rests on, or None. `turns`: the texts of the
    turns the bullet's quotes sit in. A turn of at most `SHORT_TURN` characters that holds an extent word anywhere (not only in the quote,
    which `extent_word_problem` reads) while the text holds none (`EXTENT_TEXT`): the quote was cut short of the speaker's qualifier
    (1839/9: a 34-character sentence quoted, the summing-up with the word 500 characters later). Only short turns: in a long turn an
    extent word nearly always sits somewhere, and the check would reject three summaries in four."""
    for t in turns:
        if len(t) <= SHORT_TURN and (m := EXTENT_QUOTE.search(t)) is not None:
            return None if EXTENT_TEXT.search(text) else f'an extent word ("{m.group(1).lower()}") in the short turn it rests on that its text leaves out'
    return None


def own_terms(passage: str) -> bool:
    """Whether a quote names its own figure and its own period (check E's exception from v13, `SHORT_ANSWER_FROM`)."""
    if not SHORT_ANSWER_PERIOD.search(passage):
        return False
    return bool(SHORT_ANSWER_FIGURE.search(SHORT_ANSWER_PERIOD.sub(" ", passage)))      # a period's own digits ("H2", "FY27") aren't a figure


def _words(s: str) -> list[str]:
    return _WORD.findall(summaries.match_form(s).lower())


class WordIndex:
    """The transcript's words (`_words`) with where each word stands, for `copied_run`."""
    def __init__(self, transcript: str):
        self.words = _words(transcript)
        self.at: dict[str, list[int]] = {}
        for j, w in enumerate(self.words):
            self.at.setdefault(w, []).append(j)


def copied_run(text: str, index: WordIndex) -> int:
    """The longest run of words in a row that `text` shares with the transcript (case, curly quotes and dashes folded)."""
    w, tw, best = _words(text), index.words, 0
    for i in range(len(w)):
        for j in index.at.get(w[i], ()):
            k = 0
            while i + k < len(w) and j + k < len(tw) and w[i + k] == tw[j + k]:
                k += 1
            best = max(best, k)
    return best


def copied_run_problem(text: str, index: WordIndex) -> str | None:
    """Rubric line 7 (v14 on): why a bullet's text copies too many words of the transcript in a row, or None."""
    n = copied_run(text, index)
    return f"copies {n} words in a row from the transcript (rubric line 7: 10 or more fail)" if n > MAX_COPIED_WORDS else None


def question_problem(kind: str, cited: Sequence[Cited], turns: Sequence[Turn], text: str) -> str | None:
    """Rubric line 6 (v14 on): why an analysts bullet doesn't quote the analyst's question, or None: none of its quotes that lie in an
    analyst's turn holds a question mark or one of the rubric's request phrases (`REQUEST`; `text`: the call's canonical text)."""
    if kind != "analysts":
        return None
    asked = [text[c.start:c.end] for c in cited
             if any(t.role == "analyst" and t.char_start <= c.start < t.char_end for t in turns)]
    if any("?" in q or REQUEST.search(q) for q in asked):
        return None
    return "quotes no question or request of the analyst's (rubric line 6: a question mark or a clear request is in a quote)"


# ---------------------------------------------------------------------------------------- the rubric's counted parts (v14)
# Anand's decision of 27 Dec 2026, 23:17 IST ("Yes, build and test"), after the blind round 3 of the rubric at 84883ce: two Sonnet judges
# split on 9 of 99 verdicts, 8 of them on parts of a line that words can settle (6 on whether a change needs a base, 2 on which words are
# extent words, 1 on a copied-run count). Those parts are code from `RUBRIC_FROM`, so every judge and every run decide them the same way,
# and the judges rule only on what needs judgement. His two calls with it: a direction with no figure ("worsening", "a slowdown") names no
# base, which loosens line 5 as one round 3 judge read it (CLAUDE.md §7; this is the reason, written next to the check), and "some" is
# not an extent word. Measured before it went in: on the 171 calibration bullets every bullet these checks fail was failed by both judges,
# and on 600 unseen stored bullets (v8 and v9) the base check fails 51, of which 5 are false alarms by the rubric's own words.
CHANGE_WORD = re.compile(
    r"\b(rose|rise|rises|risen|rising|grew|grow|grows|growing|grown|growth|increased?|increases|increasing|up|down|fell|fall|falls|fallen"
    r"|falling|declined?|declines|declining|dropped|drop|drops|higher|lower|improved?|improves|improvement|expanded|expansion|contracted"
    r"|contraction|jumped|jump|surged?|climbed|slipped|eased|moderated|compressed|compression|flat|unchanged|held|steady|stable)\b",
    re.IGNORECASE)
FLAT_WORDS = frozenset({"flat", "unchanged", "held", "steady", "stable"})
FIGURE = re.compile(r"(?:(?<![A-Za-z0-9-])|(?<=INR)|(?<=Rs\.)|(?<=Rs)|(?<=USD)|(?<=US\$)|(?<=₹)|(?<=\$))\d")   # not the 6 of "KG-D6"
BASE_WORDS = re.compile(
    r"\b(?:year[- ](?:on|over)[- ]year|y-?o-?y|y-on-y|quarter[- ](?:on|to|over)[- ]quarter|q-?o-?q|q-on-q|q[- ]to[- ]q|sequential(?:ly)?"
    r"|on a yearly basis|annual(?:ly)?|(?:on )?an? (?:quarterly|yearly|monthly|annual) basis|(?:a|per|every|each) (?:quarter|year|month|annum)"
    r"|from\s+(?:\S+\s+){0,3}?(?:rs\.?\s?|inr\s?|usd\s?|₹\s?|\$\s?)?\S*\d|(?:a|one) year (?:earlier|ago|before)"
    r"|(?:earlier|previous|prior|preceding|last) (?:year|quarter|period|guidance|guide|level|figure|estimate)|same (?:quarter|period)"
    r"|than (?:in|the|a|last|q[1-4]|fy)|compared (?:with|to)|against|versus|vs\.?|over (?:the )?(?:last|previous|past|prior)"
    r"|(?:over|against|from|than|vs\.?) (?:the )?[1-4]q|q[1-4] to q[1-4]|over q[1-4]|between q[1-4] and q[1-4]"
    r"|full[- ]year|for the (?:full |entire |whole )?year|(?:the )?(?:entire|whole) year|over the year|this year|next year|current year|(?:this|next|coming|current|the) (?:financial|fiscal) year"
    r"|(?:for|in|over|during|of) (?:the )?(?:fy|financial year|fiscal)|cagr|times (?:nominal )?gdp"
    r"|(?:in line with|ahead of|above|below) (?:the )?(?:industry|market|gdp)|(?:industry|market|system|sector)(?: growth)? plus)\b",
    re.IGNORECASE)
FULL_YEAR = re.compile(r"(?<!q[1-4] )(?<!h[12] )\bfy\s?'?\d{2,4}\b", re.IGNORECASE)     # FY27 is a full year; Q2 FY27 is not
_CLAUSE = re.compile(r",\s*(?:and|while|but|with|whereas)\s+|;\s*|\s+and\s+", re.IGNORECASE)
_GUIDE = re.compile(r"\b(?:guid\w*|target\w*|aspiration\w*|outlook|plan\w*|policy|range|band)\b", re.IGNORECASE)
_PART_OF = re.compile(r"\bof (?:the|this|that) (?:fall|rise|growth|increase|decline|drop|gain|improvement)\b|\bwould have been\b", re.IGNORECASE)
_RESTATED = re.compile(r"\b(?:adjusted|excluding|constant currency|like[- ]for[- ]like|underlying|reported basis)\b", re.IGNORECASE)
_NOT_A_FIGURE = re.compile(r"\b(?:fy\s?'?\d{2,4}|q[1-4]|h[12]|(?:19|20)\d{2}|tier[- ]?\d"
                           r"|\d+(?:\s?(?:to|-)\s?\d+)?\s(?:months?|years?|quarters?|days|weeks))\b", re.IGNORECASE)
_PHRASAL = re.compile(r"\b(?:keeps?|kept|keeping|step(?:s|ped)?|sets?|made|makes?|making|pick(?:s|ed)?|ramp(?:s|ed)?|takes?|took|catch(?:es)?"
                      r"|caught|signs?|signed|shows?|showed|lines?|lined|ends?|ended|ties?|tied|opens?|opened|breaks?|broke|scaled?|scales"
                      r"|speeds?|sped)[ -]up\b|\bheld (?:back|up)\b|\b(?:up|down) to\b|\bup front\b|\bramp-up\b|\bup-?gradation\b", re.IGNORECASE)
_MARGIN = re.compile(r"\b(?:margins?|ebitda|ebit|nims?|spreads?|multiple)\b", re.IGNORECASE)
_GROWTH_AS_NOUN = re.compile(r"(?:opportunit|plan|strateg|capex|project|story|trajector|momentum|lever|engine|driver|path|ambition|agenda"
                             r"|investment)", re.IGNORECASE)
NEAR = 6                                              # line 5: a change is sized when a figure stands within this many words of it


def _sized_change(clause: str) -> str | None:
    """The change word of a clause that has a figure near it ("rose 26.5%", "a 1,047 crores rise"), or None. A period's label (FY27, Q2,
    2026, Tier 2, "6 months") is no figure; "made up", "up to" and the like are no change; an expansion counts only for a margin."""
    w = _PHRASAL.sub(" ", _NOT_A_FIGURE.sub(" ", clause)).split()
    for i, x in enumerate(w):
        m = CHANGE_WORD.search(x)
        if m is None:
            continue
        word, nxt = m.group(1).lower(), (w[i + 1].lower() if i + 1 < len(w) else "")
        if word in ("expanded", "expansion", "contracted", "contraction") and not _MARGIN.search(" ".join(w[max(0, i - 3):i])):
            continue                                  # an expansion project or capacity, not a measure that grew
        if word == "growth" and _GROWTH_AS_NOUN.match(nxt):
            continue                                  # "growth opportunities", not a measure that grew
        if word in ("fall", "falls") and nxt in ("between", "within", "in", "somewhere"):
            continue                                  # a figure that will fall in a range lands there
        if any(FIGURE.search(y) for y in w[max(0, i - NEAR):i + NEAR + 1]):
            return word
    return None


# A full year is a base ("rose 15% this year"), part of one isn't ("in the first 45 days of this year"; Coal India's round 3 bullet 5,
# Anand's "yes fix", 28 Dec 2026, 14:25 IST): where a clause names part of a year, its year words name no base.
_PART_YEAR = re.compile(r"\b(?:(?:first|last|past|next|initial|opening)\s+(?:\d+|few|couple of|two|three|four|five|six|seven|eight|nine|ten)"
                        r"\s+(?:days|weeks|months)|(?:first|second) half|first (?:quarter|nine months)|so far|year[- ]to[- ]date|ytd)\b",
                        re.IGNORECASE)
_YEAR_ONLY = re.compile(r"\b(?:full[- ]year|for the (?:full )?year|over the year|(?:this|next|current) year"
                        r"|(?:this|next|coming|current|the) (?:financial|fiscal) year|(?:for|in|over|during|of) (?:the )?(?:fy|financial year|fiscal))\b"
                        r"|(?<!q[1-4] )(?<!h[12] )\bfy\s?'?\d{2,4}\b", re.IGNORECASE)
_ELIDED = re.compile(r"^\s*(?:by\s+)?(?:more than|about|around|nearly|over|close to|almost|roughly)?\s*[\d₹$]", re.IGNORECASE)


def _names_base(clause: str) -> bool:
    """Whether a clause names a base, its year words not counting where it names part of a year."""
    if _PART_YEAR.search(clause):
        clause = _YEAR_ONLY.sub(" ", clause)
    return bool(BASE_WORDS.search(clause) or FULL_YEAR.search(clause))


def base_problem(kind: str, text: str) -> str | None:
    """Rubric line 5's base, the counted part (v14 on): why a management or unknown bullet gives a change with a figure ("rose 26.5%") and
    names no base, or None. A base is a comparison word (year on year, sequentially, against Q1, from a figure, a full year such as FY27)
    in the change's clause or after it, so a list that ends "year on year" carries its base; a base given before a second change doesn't
    carry to it, and part of a year ("the first 45 days of this year") is no base. A clause that only goes on with the change before it
    ("and by more than 15%") is that change again. A direction with no figure ("worsening", "a slowdown") needs no base (Anand, 27 Dec
    2026, 23:17 IST), nor does a guide said to be unchanged, a part of a change named before it ("15 bps of the fall"), or the same
    change restated on another basis (adjusted, in constant currency). An analysts bullet reports a question, so it isn't checked."""
    if kind not in FIRM_LISTS:
        return None
    starts = [0] + [m.end() for m in _CLAUSE.finditer(text)]
    ends = [m.start() for m in _CLAUSE.finditer(text)] + [len(text)]
    clauses = [text[st:en] for st, en in zip(starts, ends)]
    based, last, last_ok = False, None, False
    for i, clause in enumerate(clauses):
        has = _names_base(clause)
        word = _sized_change(clause)
        if word is None and last is not None and _ELIDED.match(clause) and not CHANGE_WORD.search(clause):
            if last_ok and not (_PART_YEAR.search(clause) or _YEAR_ONLY.search(clause)):
                continue                              # "... up 39% year on year, and 3.47% ...": it goes on with the change before
            word = last                               # "grew 32% last year and by more than 15% in the first 45 days": a period of its own
        if CHANGE_WORD.search(clause) or word:
            last, last_ok = word, False
        if word is None:
            based = based or has
            continue
        last_ok = True
        if (word in FLAT_WORDS and _GUIDE.search(clause)) or _PART_OF.search(clause) or (based and _RESTATED.search(clause)):
            continue
        if _GUIDE.search(clause) and (FULL_YEAR.search(text) or BASE_WORDS.search(text)):
            continue                                  # a growth guide for a named year carries its base
        if _GUIDE.search(text[:starts[i]]) and FIGURE.search(text[:starts[i]]):
            continue                                  # a rise against a guide given just before ("guidance of 2% ... may go up by 30 bps")
        if not any(_names_base(c) for c in clauses[i:]):
            return f'a change ("{word}") given with a figure and no base (rubric line 5)'
        based = based or has
    return None


# Rubric line 3's hedges, the counted part (v14 on). The quote's side is the rubric's list; the text's side is wide, so only a text that
# keeps no sign of doubt at all fails, except for the stance words (probably, we think...), which need a word of their own kind.
HEDGE_QUOTE = re.compile(r"\b(we think|i think|we believe|i believe|we feel|should|could|might|likely|we hope|i hope|hopefully|possible"
                         r"|possibly|probably|perhaps|early days)\b", re.IGNORECASE)
HEDGE_TEXT = re.compile(r"\b(?:can|think|thinks|believe|believes|feel|feels|should|could|might|may|likely|unlikely|hope|hopes|hoped|hoping"
                        r"|possible|possibly|probably|perhaps|early|not sure|uncertain|potential|tentative|estimates?|view|sees|aims?|try"
                        r"|tries|trying|hopeful)\b", re.IGNORECASE)
_STANCE = re.compile(r"\b(probably|likely|possibly|perhaps|hopefully|we think|i think|we believe|i believe|early days)\b", re.IGNORECASE)
_DOUBT = r"\b(?:probabl|likel|possib|perhaps|may\b|might|could|uncertain|estimat|tentativ)"
_BELIEF = r"\b(?:can|think|thinks|believ|feel|view|sees|could|might|may|should|likel|probabl|expects to)"
_STANCE_KIN = {"probably": _DOUBT, "likely": _DOUBT, "possibly": _DOUBT, "perhaps": _DOUBT, "hopefully": r"\bhop|\baim|\btry",
               "think": _BELIEF, "believe": _BELIEF, "days": r"\bearly"}
WEAK_TEXT = re.compile(r"\b(could|might|may|possibly|possible|maybe)\b", re.IGNORECASE)
WEAK_QUOTE = re.compile(r"\b(?:could|might|may|maybe|possib\w*|perhaps|uncertain\w*|not sure|chance|risk|potential\w*|can(?! you))\b",
                        re.IGNORECASE)
_NEGATED = re.compile(r"\b(?:could|might|may|can)\s*not\b|\bcouldn't\b|\bcannot\b|\bcan't\b", re.IGNORECASE)


def hedge_problem(kind: str, text: str, passages: Sequence[str]) -> str | None:
    """Rubric line 3's hedges, the counted part (v14 on): why a management or unknown bullet drops a hedge its quotes hold (`HEDGE_QUOTE`)
    or says a point more weakly than they do ("could" for a speaker who said "we expect"), or None. A request ("could you") is no hedge.
    An analysts bullet's limits stay with the judge, as do a warning or limit in the passage outside the quote."""
    if kind not in FIRM_LISTS:
        return None
    quotes = [REQUEST.sub(" ", p) for p in passages]
    for q in quotes:
        if (m := HEDGE_QUOTE.search(q)) and not HEDGE_TEXT.search(text):
            return f'a hedge ("{m.group(1).lower()}") in a quote that its text leaves out (rubric line 3)'
        for m in _STANCE.finditer(q):
            if not re.search(_STANCE_KIN[m.group(1).lower().split()[-1]], text, re.IGNORECASE):
                return f'a hedge ("{m.group(1).lower()}") in a quote that its text leaves out (rubric line 3)'
    if (w := WEAK_TEXT.search(_NEGATED.sub(" ", text))) and not any(WEAK_QUOTE.search(q) for q in quotes):
        return f'a weaker word ("{w.group(1).lower()}") than its quotes say (rubric line 3)'
    if re.search(r"\bshould\b", text, re.IGNORECASE) and not any(HEDGE_QUOTE.search(q) or WEAK_QUOTE.search(q) for q in quotes):
        return 'a weaker word ("should") than its quotes say (rubric line 3)'
    return None


BORDERLINE_FROM = 8                                   # rubric line 7: 8 or 9 copied words in a row are BORDERLINE


def copied_run_verdict(text: str, index: WordIndex) -> str:
    """Rubric line 7's count as a verdict: PASS, BORDERLINE (8 or 9 words in a row) or FAIL (10 or more, `copied_run_problem`)."""
    n = copied_run(text, index)
    return "FAIL" if n > MAX_COPIED_WORDS else "BORDERLINE" if n >= BORDERLINE_FROM else "PASS"


def code_lines(kind: str, text: str, passages: Sequence[str], index: WordIndex) -> list[tuple[int, str, str]]:
    """Every counted part of the rubric that a bullet breaks, as (line, verdict, reason), for a judge round's code verdicts: the judges
    don't rule on these parts, and a round's verdict on a bullet is the code's FAIL or BORDERLINE where it gives one. Line 6's question
    form needs the call's turns, so `question_problem` is run where they are."""
    out = []
    if extra := summaries.unsupported_figures(text, list(passages)):
        out.append((1, "FAIL", "numbers not in its cited passages: " + ", ".join(extra)))
    for p in (firm_verb_problem(kind, text, passages), extent_word_problem(text, passages), hedge_problem(kind, text, passages)):
        if p:
            out.append((3, "FAIL", p))
    if p := base_problem(kind, text):
        out.append((5, "FAIL", p))
    if (v := copied_run_verdict(text, index)) != "PASS":
        out.append((7, v, f"copies {copied_run(text, index)} words in a row from the transcript"))
    return out


def rubric(version: str) -> str:
    """The rubric a version is judged on (v14 on), as sent in its prompt and its judge brief."""
    return (PROMPTS_DIR / f"rubric-{version}.md").read_text(encoding="utf-8")


def judge_brief(version: str, round_label: str) -> str:
    """The judge brief of a version's round: its template with the version's rubric put in word for word, so the judge scores the lines
    the writer was given and nothing else (`round_label`: the round's name and date, as the brief's title shows it)."""
    template = (PROMPTS_DIR / f"judge-brief-{version}.md").read_text(encoding="utf-8")
    if template.count("{{RUBRIC}}") != 1:
        raise ValueError(f"judge-brief-{version}.md must hold the rubric's place exactly once")
    return template.replace("{{RUBRIC}}", rubric(version).strip()).replace("{{ROUND}}", round_label)


# ---------------------------------------------------------------------------------------------- the checking pass (v14 on)
# Anand, 28 Dec 2026, 17:50 IST, "yes go ahead": after the 8-call v14 run passed 2 of 8 calls, a separate request reads each bullet
# cold against the rubric before the summary is stored. The run's 9 failing bullets and 2 missed guides came from four causes, and the
# writer can't see any of them in its own reply: it checks its bullets with the whole call in mind, so an "it" or a "this range" looks
# clear to it (5 bullets); it joined a result and an expectation that rubric line 4 now defines (4); it weakened a firm word in an
# analyst's answer, which code doesn't check (1); and nothing compared the management list with every outlook in the call, one of them
# an analyst's statement that management agreed with (2 calls). The check gets the rubric word for word, the parts code already
# decided (`code_parts`), the bullets as they would be stored, and the outlooks code finds (`guide_candidates`); a FAIL becomes the
# bullet's problem and a missing item the reply's, so the one retry the task makes carries them (`summaries.retry_note`).
CHECK_OF = {"v14": "check-v14"}                       # a writer version's checking prompt (config/prompts/call_summary/<name>.md)
CHECK_MAX_TOKENS = 8_000
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_GUIDE_CUE = re.compile(r"\b(?:guid\w*|target\w*|outlook|expect\w*|aspir\w*|aim\w*|full[- ]year|for the (?:full |whole |entire )?year"
                        r"|fy\s?'?\d{2,4}|next (?:year|quarter|few quarters|two years)|going forward|medium[- ]term|long[- ]term"
                        r"|mid[- ]teens|double[- ]digits?)\b", re.IGNORECASE)
_CUE_FIGURE = re.compile(r"\d|\bteens\b|\b(?:double|single|high single|low single)[- ]digits?\b", re.IGNORECASE)
_AGREES = re.compile(r"^\W*(?:yes|yeah|yep|that's right|that is right|right|correct|absolutely|true)\b", re.IGNORECASE)
_SPOKEN = ("management", "unknown")


def _body(call: CallDoc, t: Turn) -> str:
    """A turn's words without the speaker's label that opens it."""
    text = call.text[t.char_start:t.char_end].strip()
    if t.speaker and text.startswith(t.speaker):
        text = text[len(t.speaker):].lstrip(" :\u2013\u2014-")
    return " ".join(text.split())


def _cued(text: str) -> list[str]:
    return [x for x in _SENTENCE_END.split(text) if _GUIDE_CUE.search(x) and _CUE_FIGURE.search(x)]


def guide_candidates(call: CallDoc) -> list[str]:
    """The sentences that may state an outlook rubric line 8 (c) requires, for the checking pass: each sentence of a management or
    unknown turn with an outlook word and a figure, and each such sentence of an analyst's turn that the management or unknown turn
    directly after it answers by agreeing (yes, that's right). A candidate is a place to look, never a verdict."""
    turns = sorted(call.turns, key=lambda t: t.turn_no)
    out = []
    for i, t in enumerate(turns):
        body = _body(call, t)
        if t.role in _SPOKEN:
            out += [f'turn {t.turn_no} ({t.role}, {t.speaker}): "{x}"' for x in _cued(body)]
        elif t.role == "analyst" and i + 1 < len(turns) and turns[i + 1].role in _SPOKEN:
            nxt = turns[i + 1]
            reply = _body(call, nxt)
            if _AGREES.match(reply):
                said = " ".join(reply.split()[:12])
                out += [f'turn {t.turn_no} (analyst, {t.speaker}), and turn {nxt.turn_no} ({nxt.role}, {nxt.speaker}) agreeing '
                        f'("{said}"): "{x}"' for x in _cued(body)]
    return out


def code_parts(version: str) -> str:
    """The rubric's parts that code decides, as the judge brief lists them (its "What code decides" lines), for the checking pass:
    one list in one place, so the check and the judges leave the same parts to code."""
    template = (PROMPTS_DIR / f"judge-brief-{version}.md").read_text(encoding="utf-8")
    section = template.split("## What code decides", 1)[1].split("\n## ", 1)[0]
    lines = [ln for ln in section.splitlines() if ln.startswith("- Line ")]
    if not lines:
        raise ValueError(f"judge-brief-{version}.md lists no part that code decides")
    return "\n".join(lines)


def check_prompt(version: str) -> Prompt:
    """The checking pass's system prompt for a writer version: its template with the rubric and the parts code decides put in."""
    p = load_prompt(TASK, CHECK_OF[version])
    for place in ("{{RUBRIC}}", "{{CODE_PARTS}}"):
        if p.text.count(place) != 1:
            raise ValueError(f"{CHECK_OF[version]}.md must hold {place} exactly once")
    return Prompt(TASK, p.version, p.text.replace("{{RUBRIC}}", rubric(version).strip()).replace("{{CODE_PARTS}}", code_parts(version)))


def check_request(call: CallDoc, c: Checked, version: str) -> Request:
    """The checking pass's request about a reply whose bullets all passed the code checks (`c`): the transcript as the writer had
    it, then each bullet numbered in stored order with its list, text and quotes, then the guide candidates."""
    # imported here, as structured_request does: guidance_extraction imports this module
    from ft.ai.guidance_extraction import marked_text
    quarter = f" · {call.fiscal_label}" if call.fiscal_label else ""
    src = Source(call.document_id, marked_text(call), call.title, context=f"{call.company} · Earnings call{quarter} · {_when(call.day)}")
    lines = [f"The summary to check ({call.title}):", ""]
    for i, b in enumerate(c.bullets, 1):
        lines.append(f"Bullet {i} ({b.section}): {b.text}")
        lines += [f'- quote: "{call.text[x.start:x.end]}"' for x in b.citations]
        lines.append("")
    cands = guide_candidates(call)
    lines.append("Guide candidates:" if cands else "Guide candidates: none found by code.")
    lines += [f"- {x}" for x in cands]
    lines.append("")
    lines.append(f"Answer for each of the {len(c.bullets)} bullets, in order, and list the missing items, as the schema's JSON.")
    name = CHECK_OF[version]
    return Request(TASK, check_prompt(version), (src,), "\n".join(lines), model=model_of(version),
                   schema=load_schema(TASK, name), route="json", effort=effort_of(version), max_tokens=CHECK_MAX_TOKENS)


def apply_check(c: Checked, answer) -> None:
    """The checking pass's answer on `c`: a bullet it fails gets the reason as its problem, one it gives no verdict for fails too, and
    each missing item is a problem of the reply. An answer that isn't the schema's fails the reply."""
    rows = answer.get("verdicts") if isinstance(answer, dict) else None
    missing = answer.get("missing") if isinstance(answer, dict) else None
    if not isinstance(rows, list) or not isinstance(missing, list):
        c.problems.append("not checked against the rubric: the check's answer isn't the schema's JSON")
        return
    by: dict[int, dict] = {}
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("bullet"), int) and not isinstance(r.get("bullet"), bool):
            by.setdefault(r["bullet"], r)
    for i, b in enumerate(c.bullets, 1):
        r = by.get(i)
        if r is None:
            b.problem = b.problem or "the check against the rubric gave no verdict for it"
        elif r.get("verdict") != "PASS":
            line = r.get("line")
            why = _short(" ".join(str(r.get("reason") or "").split()), 300) or "no reason given"
            b.problem = b.problem or (f"a check against the rubric found it breaks line {line}: {why}" if isinstance(line, int)
                                      else f"a check against the rubric found: {why}")
    for m in missing:
        if isinstance(m, dict):
            what = _short(" ".join(str(m.get("what") or "").split()), 300) or "not named"
            c.problems.append(f"the management list leaves out a required item of rubric line 8 ({m.get('item')}): {what}")


def version_no(version: str | None) -> int | None:
    """A prompt version's number ("v13" -> 13), or None for a name that isn't "v" and digits."""
    m = re.fullmatch(r"v(\d+)", version or "")
    return int(m.group(1)) if m else None


def one_line_answer_problem(kind: str, turns: Sequence[Turn], passages: Sequence[str] = (), *, own_terms_pass: bool = False) -> str | None:
    """Check E (#178, the Opus round): why a management bullet rests on a one-line answer, or None. `turns`: the turns its quotes sit in.
    Every one of them is under `ONE_LINE` characters: a reply that only makes sense with the question before it, which a management
    bullet may not quote (1582/3: the exclusion was in the analyst's question; 1865/3)."""
    if kind != "management" or not turns:
        return None
    if own_terms_pass and any(own_terms(p) for p in passages):                  # v13 on: an answer that names its figure and period
        return None
    longest = max(t.char_end - t.char_start for t in turns)
    return f"a management bullet that rests only on turns under {ONE_LINE} characters (a one-line answer needs its question)" if longest < ONE_LINE else None


def turns_hit(cited: Sequence[Cited], turns: Sequence[Turn]) -> list[Turn]:
    """The turns a bullet's citations touch, in turn order, each once."""
    hit = {t.turn_no: t for c in cited for t in turns if t.char_start < c.end and c.start < t.char_end}
    return [hit[n] for n in sorted(hit)]


def one_turn_problem(kind: str, hit: Sequence[Turn]) -> str | None:
    """Check F (#178, the Opus round; the review's §4 pick 1): why a management or unknown bullet rests on more than one turn, or None.
    A bullet of those lists states what one speaker said in one turn; joining passages of two turns is where six of the ten judged
    fails sat (the quotes of 12 bullets lay in two turns, and three of them failed)."""
    if kind in ONE_PASSAGE_LISTS and len(hit) > 1:
        return f"its quotes lie in {len(hit)} turns, and a {kind} bullet rests on one turn"
    return None


@dataclass(frozen=True)
class Echo:
    """A bullet after the copied-text rule: its text as it stands (cut, or as it was), whether a copied end was cut, whether the
    cut left the lead-in at a clause or sentence end (`clean`), and why it fails, if it does."""
    text: str
    cut: bool = False
    clean: bool = True
    problem: str | None = None


def _ends_clause(form: str, at: int) -> bool:
    return form[:at].rstrip(" \"'").endswith(tuple(_CLAUSE_END))


def _cut_point(form: str, run: tuple[int, int], starts: Sequence[str]) -> tuple[int, bool] | None:
    """Where to cut a copied tail, and whether the lead-in then ends at a clause or sentence end; None when the cut would fall
    inside a word. A run starts where the text stops matching on its left, so when the lead-in's last characters happen to
    equal those before the passage in the transcript (a figure and a full stop, say) the run reaches back into the lead-in.
    `starts` (the first characters of the cited passages, in `match_form`) say where the copied passage really begins: if
    one begins just inside the run, the cut is there, and the lead-in keeps its own last words."""
    start, end = run
    at = start
    if not any(form.startswith(p, start) for p in starts):
        at = min((i for p in starts if (i := form.find(p, start + 1, min(end, start + 40 + len(p)))) > start), default=start)
    if 0 < at < len(form) and form[at - 1].isalnum() and form[at].isalnum():
        return None
    return at, _ends_clause(form, at)


def _finish(text: str) -> str:
    """A cut lead-in as a bullet: trailing spaces, `:;,-` and dashes, quotes and an ellipsis off, and a full stop."""
    text = text.rstrip()
    while text and text[-1] in _TRAIL:
        text = text[:-1].rstrip()
    return text + "." if text and text[-1] not in ".!?" else text


def apply_echo(body: str, passages: Sequence[str], transcript: str) -> Echo:
    """The copied-text rule on one bullet that has passed `verify_bullet` and the role rules. `passages`: the text its verified
    citations cover; `transcript`: the call's text in `summaries.match_form`. A copied end is cut (and again while the new
    end is copied); copied text elsewhere fails the bullet; so does a cut bullet with under `MIN_CUT_WORDS` words, or with a
    figure its cited passages don't hold."""
    text, cut, clean = " ".join(body.split()), False, True
    starts = [f[:20] for p in passages if len(f := summaries.match_form(p)) >= 20]       # where each cited passage begins
    while True:
        form = summaries.match_form(text)
        runs = summaries.copied_runs(form, transcript, MAX_ECHO_CHARS)
        if not runs:
            break
        tail = next((r for r in runs if len(form) - r[1] <= ECHO_TAIL_CHARS
                     and not any(ch.isalnum() for ch in form[r[1]:])), None)
        if tail is None:
            longest = max(b - a for a, b in runs)
            return Echo(body, problem=f"copies transcript text ({longest} characters word for word, not at the bullet's end)")
        point = _cut_point(form, tail, starts)
        if point is None:
            return Echo(body, problem="copies transcript text (the copied passage starts inside a word of its lead-in)")
        text, cut, clean = _finish(text[:point[0]]), True, clean and point[1]
    if cut:
        words = len(text.split())
        if words < MIN_CUT_WORDS:
            return Echo(body, problem=f"copies transcript text (only {words} words are its own once the copied end is cut,"
                                      f" under {MIN_CUT_WORDS})")
        if extra := summaries.unsupported_figures(text, list(passages)):
            return Echo(body, problem="copies transcript text (once the copied end is cut, " + ", ".join(extra)
                                      + " is not in its cited passages)")
    return Echo(text, cut, clean)


@dataclass
class Rechecked:
    """A stored summary's bullets under the copied-text rule (`recheck_content`)."""
    bullets: list[dict]                                   # as they stand: the stored bullets, a cut one with its new text
    cut: list[int] = field(default_factory=list)          # the bullets whose copied end was cut
    unclean: list[int] = field(default_factory=list)      # of those, the ones whose lead-in doesn't end at a clause end
    failed: dict[int, str] = field(default_factory=dict)  # the bullets that fail, with why
    longest: int = 0                                      # the longest verbatim run left in any bullet that stands

    @property
    def verdict(self) -> str:
        return "rejected" if self.failed else "cut" if self.cut else "unchanged"


def recheck_content(content: dict, spans: dict[int, tuple[int, int]], text: str, transcript: str) -> Rechecked:
    """The copied-text rule on a stored output's bullets. `content`: its `core.ai_output.content` (`bullets` with their citation
    numbers); `spans`: its verified citations, `{citation_no: (char_start, char_end)}` in `text`, the call's canonical text;
    `transcript`: `text` in `summaries.match_form`. Nothing is written: the caller supersedes the output with the new bullets,
    or with a rejection, or leaves it."""
    out = Rechecked([])
    for i, b in enumerate(content.get("bullets") or []):
        nos = b.get("citations") or []
        if not nos or any(n not in spans for n in nos):
            out.failed[i] = "no verified citation (its stored citation is missing)"
            out.bullets.append(dict(b))
            continue
        echo = apply_echo(b["text"], [text[spans[n][0]:spans[n][1]] for n in nos], transcript)
        if echo.problem:
            out.failed[i] = echo.problem
            out.bullets.append(dict(b))
            continue
        if echo.cut:
            out.cut.append(i)
            if not echo.clean:
                out.unclean.append(i)
        out.bullets.append({**b, "text": echo.text})
        out.longest = max(out.longest, summaries.longest_copied(summaries.match_form(echo.text), transcript))
    return out


def check(reply: Reply, sources: tuple[Source, ...], turns: Sequence[Turn], *, role_held: bool = False) -> Checked:
    """Check a reply against our copy of the transcript (`sources`) and its stored turns."""
    mapping: Counter = Counter()
    found = summaries.scan(reply.parts(), HEADINGS)
    answers = answer_turns(turns)
    rng = ranges(role_held=role_held, has_unknown=any(t.role == "unknown" for t in turns))
    text_of = {s.document_id: s.text for s in sources}
    transcripts = {d: summaries.match_form(t) for d, t in text_of.items()}            # for the copied-text rule
    bullets = []
    for heading, body, cites in found.bullets:
        b = summaries.verify_bullet(body, cites, sources, mapping)
        b.section = LISTS[heading] if heading is not None else None
        if b.section is None:
            b.problem = "outside the lists"
        elif b.problem is None:
            b.problem = role_problem(b.section, b.citations, turns, answers, b.text)
        if b.problem is None and b.citations:
            doc = b.citations[0].document_id
            e = apply_echo(b.text, [text_of[c.document_id][c.start:c.end] for c in b.citations], transcripts[doc])
            b.problem, b.text = e.problem, (b.text if e.problem else e.text)
        bullets.append(b)
    problems = []
    if found.headings != sorted(set(found.headings)):
        got = " then ".join(f"'{HEADINGS[i]}'" for i in found.headings)
        problems.append(f"the lists aren't as asked (each heading at most once, in this order: "
                        f"{' · '.join(HEADINGS)}): found {got}")
    if found.stray:
        problems.append("text outside the bullets: " + " / ".join(f'"{x[:120]}"' for x in found.stray))
    if not bullets:
        problems.append("no bullets (each bullet is a line starting with '- ')")
    for i, (lo, hi) in enumerate(rng):
        n = sum(b.section == LISTS[i] for b in bullets)
        if i in found.headings and hi == 0:
            problems.append(f"'{HEADINGS[i]}' isn't for this call (no turn whose role couldn't be read)")
        elif i in found.headings and n == 0:
            problems.append(f"'{HEADINGS[i]}' has no bullets")
        elif not lo <= n <= hi:
            problems.append(f"{n} bullets under '{HEADINGS[i]}', not {lo} to {hi}")
    if role_held and bullets and len(bullets) < MIN_ROLE_HELD:
        problems.append(f"{len(bullets)} bullets in all, not at least {MIN_ROLE_HELD}")
    return Checked(TASK, bullets, problems, mapping)


# ---------------------------------------------------------------------------------------------- the structured route
def answer_of(reply: Reply):
    """The reply's JSON, or None if it isn't JSON."""
    try:
        return reply.json()
    except (ValueError, TypeError):
        return None


def _short(s: str, n: int = 100) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n - 1] + "…"


def _json_bullet(raw, call: CallDoc, transcript: str, answers: set[int], mapping: Counter, *, strict: bool = False,
                 own_terms_pass: bool = False, words: WordIndex | None = None) -> Bullet:
    """One bullet of a structured reply: its quotes found in our copy of the transcript (each exactly once, in one place), then
    the rules every bullet gets: only figures its quoted passages hold, the role rules, and the copied-text rule on its text.
    `strict` (prompts from v11, `STRICT_FROM`): also one quote (G) from one turn (F) for a management or unknown bullet, checks A to E,
    and a copied end cut only where the lead-in ends a clause or sentence (`UNCLEAN_CUT`, #613)."""
    if not isinstance(raw, dict):
        b = Bullet("")
        b.problem = "isn't the schema's object"
        return b
    text = " ".join(raw["text"].split()) if isinstance(raw.get("text"), str) else ""
    b = Bullet(text)
    kind, quotes = raw.get("list"), raw.get("quotes")
    if not isinstance(kind, str) or kind not in LISTS:
        b.problem = "outside the lists"
        return b
    b.section = kind
    if not text or not isinstance(quotes, list) or not all(isinstance(q, str) for q in quotes):
        b.problem = "isn't the schema's object"
        return b
    if strict and kind in ONE_PASSAGE_LISTS and len(quotes) != 1:                                # check G (#178, the Opus round)
        b.problem = f"{len(quotes)} quotes, and a {kind} bullet rests on exactly one"
        return b
    if len(quotes) > MAX_QUOTES:
        b.problem = f"{len(quotes)} quotes, not 1 to {MAX_QUOTES}"
        return b
    passages: list[str] = []
    for q in quotes:
        span = locate_quote(call.text, normalize_inline(q)) if q.strip() else None
        found = span is not None and span.verified
        mapping["search" if found else "failed"] += 1
        if not found:
            b.problem = f"a quote (\"{_short(q)}\") isn't in the transcript exactly once"
            return b
        if span.end - span.start > MAX_QUOTE:
            mapping["too_long"] += 1
            b.problem = f"a quote is over {MAX_QUOTE} characters (\"{_short(q)}\")"
            return b
        cited = Cited(call.document_id, span.start, span.end, "search")
        if cited not in b.citations:
            b.citations.append(cited)
            passages.append(call.text[span.start:span.end])
    if not b.citations:
        b.problem = "no verified citation"
        return b
    if extra := summaries.unsupported_figures(text, passages):
        b.problem = "numbers not in its cited passages: " + ", ".join(extra)
        return b
    b.problem = role_problem(kind, b.citations, call.turns, answers, text)
    hit = turns_hit(b.citations, call.turns) if strict else []
    if b.problem is None and strict:
        b.problem = one_turn_problem(kind, hit)
    if b.problem is None:
        b.problem = firm_verb_problem(kind, text, passages)
    if b.problem is None:
        b.problem = extent_word_problem(text, passages)
    if b.problem is None and strict:
        b.problem = (scope_word_problem(text, passages) or timing_problem(text, passages) or cause_problem(text, passages)
                     or short_turn_extent_problem(text, [call.text[t.char_start:t.char_end] for t in hit])
                     or one_line_answer_problem(kind, hit, passages, own_terms_pass=own_terms_pass))
    if b.problem is None and words is not None:                                 # the rubric's code lines (v14 on)
        b.problem = (question_problem(kind, b.citations, call.turns, call.text) or copied_run_problem(text, words)
                     or base_problem(kind, text) or hedge_problem(kind, text, passages))
    if b.problem is None:
        e = apply_echo(text, passages, transcript)
        problem = e.problem
        if problem is None and strict and e.cut and not e.clean:                 # an unfinished lead-in (#613)
            problem = UNCLEAN_CUT
        b.problem, b.text = problem, (text if problem else e.text)
    return b


def check_json(answer, call: CallDoc, *, version: str | None = None) -> Checked:
    """Check a structured reply (`answer`: the reply's JSON) against our copy of the transcript and its stored turns. The same
    `Checked` as `check`'s, so a published output, its citations and its checks read the same on either route. `version`: the prompt
    version that asked for it; from v11 (`STRICT_FROM`) a bullet also gets checks A to G and fails an unclean cut (#613), and an earlier
    version, or none, is checked exactly as it was."""
    mapping: Counter = Counter()
    strict = version is not None and strict_of(version)
    own_terms_pass = strict and (version_no(version) or 0) >= SHORT_ANSWER_FROM
    words = WordIndex(call.text) if strict and (version_no(version) or 0) >= RUBRIC_FROM else None
    rows = answer.get("bullets") if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        return Checked(TASK, [], ["the reply isn't the schema's JSON ({bullets: [...]})"], mapping)
    transcript = summaries.match_form(call.text)
    answers = answer_turns(call.turns)
    bullets = [_json_bullet(raw, call, transcript, answers, mapping, strict=strict, own_terms_pass=own_terms_pass, words=words)
               for raw in rows]
    bullets.sort(key=lambda b: LISTS.index(b.section) if b.section in LISTS else len(LISTS))   # the lists in order; stable
    problems = []
    if not bullets:
        problems.append("no bullets (the reply lists none)")
    rng = ranges(role_held=call.role_held, has_unknown=any(t.role == "unknown" for t in call.turns))
    for i, (lo, hi) in enumerate(rng):
        n = sum(b.section == LISTS[i] for b in bullets)
        if hi == 0 and n:
            problems.append(f"the list '{LISTS[i]}' isn't for this call (no turn whose role couldn't be read)")
        elif not lo <= n <= hi:
            problems.append(f"{n} bullets in the list '{LISTS[i]}', not {lo} to {hi}")
    if call.role_held and bullets and len(bullets) < MIN_ROLE_HELD:
        problems.append(f"{len(bullets)} bullets in all, not at least {MIN_ROLE_HELD}")
    return Checked(TASK, bullets, problems, mapping)


# The stable phrases `check` writes into a reason, by the accuracy page's category (ft/quality/reasons.py reads this table;
# tests run `check` on crafted bad replies and assert each phrase still lands where it says). Regexes, case-insensitive.
REASON_PHRASES: dict[str, tuple[str, ...]] = {
    "citation": (r"cites a turn whose role is", r"cites text outside any speaker turn",
                 r"names a speaker who did not speak the cited turn",
                 r"isn't in the transcript exactly once", r"a quote is over \d+ characters",
                 r"a firm verb \(.+\) that none of its quotes says",
                 r"an extent word \(.+\) in a quote that its text leaves out",
                 r"a scope word \(.+\) that none of its quotes says",
                 r"a future period \(.+\) in a quote that its text leaves out",
                 r"a cause \(.+\) that none of its quotes gives",
                 r"an extent word \(.+\) in the short turn it rests on",
                 r"rests only on turns under \d+ characters",
                 r"its quotes lie in \d+ turns",
                 r"quotes no question or request of the analyst's",
                 r"a hedge \(.+\) in a quote that its text leaves out", r"a weaker word \(.+\) than its quotes say",
                 r"a change \(.+\) given with a figure and no base", r"a check against the rubric found",
                 r"the check against the rubric gave no verdict"),
    "format": (r"the lists aren't as asked", r"outside the lists", r"\d+ bullets under", r"has no bullets",
               r"isn't for this call", r"bullets in all, not at least", r"copies transcript text",
               r"the reply isn't the schema's JSON", r"isn't the schema's object", r"no bullets \(the reply lists none\)",
               r"\d+ bullets in the list", r"\d+ quotes, not 1 to",
               r"\d+ quotes, and a (?:management|unknown) bullet rests on exactly one",
               r"copies \d+ words in a row from the transcript", r"leaves out a required item of rubric line 8",
               r"not checked against the rubric"),
}
