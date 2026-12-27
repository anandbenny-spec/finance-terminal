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
from ft.ai.client import OPUS, Prompt, Reply, Request, Source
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
MODEL_OF = {"v11": OPUS}                              # the model of a prompt version that doesn't run on the task's (Haiku 5.5)
EFFORT_OF = {"v11": "high"}                           # its `output_config.effort` where it isn't the task's (low); Opus 5.5's default is medium
MAX_TOKENS_OF = {"v11": 16_000}                       # its `max_tokens` where it isn't the task's (8,000)
STRICT_FROM = 11                                      # prompt versions from v11 get checks A to G below and state the required lists plainly
ONE_PASSAGE_LISTS = ("management", "unknown")         # checks F and G: the lists whose bullets state what a speaker claims (an analysts bullet keeps the question and its answer)
SHORT_TURN = 1_000                                    # check D: a cited turn of at most this many characters is searched whole for an extent word
ONE_LINE = 150                                        # check E: a management bullet whose longest cited turn is under this many characters rests on a one-line answer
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
TIMING_TEXT = re.compile(r"\b(next|coming|forward|second half|later|ahead|upcoming|subsequent|following|rest of|remaining"       # B: the text's side:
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
    if strict:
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


def one_line_answer_problem(kind: str, turns: Sequence[Turn]) -> str | None:
    """Check E (#178, the Opus round): why a management bullet rests on a one-line answer, or None. `turns`: the turns its quotes sit in.
    Every one of them is under `ONE_LINE` characters: a reply that only makes sense with the question before it, which a management
    bullet may not quote (1582/3: the exclusion was in the analyst's question; 1865/3)."""
    if kind != "management" or not turns:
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


def _json_bullet(raw, call: CallDoc, transcript: str, answers: set[int], mapping: Counter, *, strict: bool = False) -> Bullet:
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
                     or one_line_answer_problem(kind, hit))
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
    rows = answer.get("bullets") if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        return Checked(TASK, [], ["the reply isn't the schema's JSON ({bullets: [...]})"], mapping)
    transcript = summaries.match_form(call.text)
    answers = answer_turns(call.turns)
    bullets = [_json_bullet(raw, call, transcript, answers, mapping, strict=strict) for raw in rows]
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
                 r"its quotes lie in \d+ turns"),
    "format": (r"the lists aren't as asked", r"outside the lists", r"\d+ bullets under", r"has no bullets",
               r"isn't for this call", r"bullets in all, not at least", r"copies transcript text",
               r"the reply isn't the schema's JSON", r"isn't the schema's object", r"no bullets \(the reply lists none\)",
               r"\d+ bullets in the list", r"\d+ quotes, not 1 to",
               r"\d+ quotes, and a (?:management|unknown) bullet rests on exactly one"),
}
