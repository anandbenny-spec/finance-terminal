"""Guidance extraction (Spec 02B §5.9, §13.5 and Spec 02B.1 C1-C4, C8, C9; job 2B-13, #176): the request for one stored earnings
call and the checks on the reply. The task that sends it, `equity.calls_ai`, is in ft/jobs/tasks/equity_calls_ai.py.

The reply is the schema's JSON (the JSON route, as `ft/ai/extraction.py`): two lists, `targets` (management's measurable
forward-looking statements) and `stated_figures` (a figure management states for a period already reported). The transcript
goes as one plain-text document block, without citations, with a marker line before each turn ("[management · Name]",
"[analyst · Name]", "[moderator]", "[unknown · Name]"), so the model reads the role our rules gave each speaker
(`equity.call_turn`, by rules in 2B-09, never by the model). Every quote in the reply is located in our own copy of the
transcript before anything is stored; the markers aren't in that copy, so a quote that ran across two turns by copying a
marker is found nowhere and is counted as across turns.

**Which list an item belongs to is set by code, from the turn its quote lies in** (Spec 02B.1 C1-C2), never by the model:
- a quote wholly inside a management turn: the normal list (`speaker_role = 'management'`); targets and stated figures;
- a **target** wholly inside one turn whose role couldn't be read: the separate list (`speaker_role = 'unknown'`), never
  scored, and only if it passes the content test (no "?", and a first-person-plural word: we, we'll, we're, we've, we'd, our,
  ours, ourselves), and only while `unattributed_targets` is true in `config/equity/guidance_metrics.yaml` (the switch, C7);
- a stated figure in a turn whose role couldn't be read: dropped, since stated figures are management's own;
- anything in an analyst's or the moderator's turn, or across two turns, or outside every turn: dropped.

**Checks per item** (a failing item is dropped and counted by reason; the rest stand; a reply that isn't the schema's JSON is
retried once with a note, then rejected, as every extraction in `ft/ai/batch.py`):
- the quote is found exactly once and is at most 400 code points (an output's content is readable through `api.ai_outputs`,
  so the quotes in it keep the private-text cap: §13.5);
- `metric_text`, `period_text` and `scope_text`, the speaker's words as the model copied them, are each at most 80 characters
  (code points, trimmed, spaces joined, as stored): a longer one drops the item (`text_too_long`), so an item carries at most
  240 characters of the speaker's words outside the 400-character quote rule (it was 600: Review 02a F1-08; #379). The rule is
  **in this check only**: structured outputs take no length limit, the schema is part of every request's input hash, and prompt
  v3 is unchanged, so no unchanged input is asked again and no stored output is touched (published outputs are frozen);
- every figure in `value`, `low` and `high` appears in the quote as written ("double-digit" for a floor of 10, and "net debt
  free" for a ceiling of 0 on net debt, are the two mappings §5.9-§5.10 name). A figure the quote doesn't hold is dropped,
  never rounded or converted;
- **units** (decided by Claude under the standing delegation, 4 Nov 2026, so every stored figure means what it says: a
  column for the scale would be a migration the card doesn't name): `inr` means rupees **in crore**, so a rupee amount stated
  in any other scale is dropped; `pct` means per cent or percentage points, so a figure in basis points is dropped; an amount
  metric (revenue, profit after tax, capex, net debt) takes `inr` or `other`, every other metric `pct`;
- the period resolves through the company's fiscal-year end month (`period_dates`), or the item is `undated`; a target's period
  ends after the call date (else it is a reported figure and is dropped), a stated figure's on or before it;
- **a figure pair isn't its own period** (#613, 2B-09c, every version; Anand's decision of 17 Nov 2026, 14:03 IST, after #542 part
  2's output 2217, a margin band of 27 to 28 per cent stored as FY27 to FY28): a multi-year target that passes the period checks,
  whose two figures are its first and last fiscal years (`figure_pair_is_years`: 27 or 2027 for FY27) and whose quote names no
  year or period (`names_year`: no "FY27" or "F'27", no four-digit year, no "fiscal" or "year"; "year-on-year" is a growth basis
  and doesn't count), is kept `undated`, with no period text, and counted in `moved` (`figure_pair_not_years`). A quote that
  names a year keeps its period. Only a target the period checks keep is moved, so no item they drop is kept;
- shape: a point, floor or ceiling has one figure, a range a low below its high, a direction none and a direction word; a
  statement that gives no exact figure ("mid-teens") has none and is `vague_figure`;
- **three more from the second reading trial** (T37, 30 Dec 2026), for every version, each only removing or demoting: total
  income under `revenue` or `revenue_growth` moves to `other` (a stated figure is dropped, `total_income`); a rupee figure
  under `other` whose quote says no crore gets unit `other`, since the site writes `inr` as crore (`rupees_not_crore`); a
  direction of `increase` whose quote says the target was scaled down is dropped (`cut_as_increase`);
- duplicates: within a call a second item with the same metric, period, basis, kind (targets) and growth basis and scope is
  marked a duplicate of the first in document order; an `unknown` target duplicates a management target of the same call
  whatever the order. A duplicate keeps its row and its citation, and isn't shown.
- **from the third reading trial** (T44, 31 Dec 2026), for every version, applied last so they only take items away
  (`held_back`): an addition under the level's name; a monthly or run-rate figure with a period; profit before exceptional
  items under `pat`; dollar growth under revenue or profit growth; a "Network" figure with no scope.

**The checks that came with prompt v6 (#533, 2B-15f; `V6_RULES`; Anand, 14 Nov 2026).** A reply to a version listed in `V6_RULES`
is checked with three rules more. Replies to v1 to v5 get the second of them too, since #613 (2B-09c; Anand's decision of 17 Nov
2026, 14:03 IST, after #542 part 2's output 1053, a consolidated adjusted PAT stored and scored as `pat`; production extracts with
v1), and are otherwise checked as before.
A **session reading** (`ft/ai/readings.py`, 30 Dec 2026) follows prompt v1 but gets the first of them too (decided by Claude
under the standing delegation: it corrects how the figure check reads a quote, not what it asks; T34's reading of 30 Dec lost
50 right figures written "INR3,157" to the older reader). The three rules:
- **figures are read by `quote_figures`**, which also reads a figure written against its currency code ("INR3,000 crore",
  "Rs.9,000 crore") and the second figure of a hyphenated range ("10%-12%", "400 crores-500 crores"). The shared reader
  (`citations._numbers`, built for the command bar's one-line answers) reads "INR3,000" as 000 and "-12%" as minus 12, so the
  figure check dropped a right item: 444 items in v5's dev run, 3.1 to 5.5 a call where the transcript writes figures that
  way against 0.5 elsewhere (#533's diagnosis). The rule itself is unchanged: every figure appears in the quote as written;
- **a qualified measure isn't a filed metric** (`QUALIFIED`: constant currency, adjusted, underlying, normalised, excluding or
  "ex-" an item, organic, like-for-like, pro forma, a contribution), **for every version since #613**: a target under a listed
  metric key whose quote or `metric_text` carries such a qualifier is moved to `other` (counted in `moved`), so it is never
  scored against the filed figure (Spec 02B §5.10: `no_filed_figure`); a stated figure, which can't be `other`, is dropped
  (`qualified_stated`);
- **"whole company" in `scope_text` is stored as no scope** (`WHOLE_COMPANY`; v6 only): prompt v6 asks the model to decide the
  scope of every item, and that answer means what null always meant.

**Order, citations and rows.** Kept targets are ordered management first, then the separate list, each in document order; the
stated figures follow, in document order. Each kept item has one citation, numbered in that order (targets, then stated
figures), at the item's quote. `equity.guidance` and `equity.stated_figure` rows are written in that order, so a duplicate's
row refers to an earlier one. No `core.forecast` row is written (that is #177, after 18 Nov).

**The output's content** (`content`) holds the kept items (quotes at most 400 code points, each with its span and its citation
number), the drops counted by reason, and no other transcript text: never the model's raw answer, whose dropped items may hold
long quotes or an analyst's words.
"""
from __future__ import annotations

import calendar
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

from ft.ai.call_summary import CallDoc, Turn
from ft.ai.citations import _numbers, locate_quote
from ft.ai.client import CONFIG, Prompt, Reply, Request, Source
from ft.ai.summaries import Cited
from ft.engines.document.text import normalize_inline

TASK = "guidance_extraction"
METRICS_PATH = CONFIG / "equity" / "guidance_metrics.yaml"
MAX_QUOTE = 400                       # code points: the private-text cap (Spec 02B §3.2, §13.5)
MAX_AS_SAID = 80                      # characters (code points) in each of metric_text, period_text and scope_text (F1-08; #379)
MAX_STATED = 12                       # stated figures per call (§13.5)
MAX_ESTIMATED_TOKENS = 60_000         # §5.5: a transcript above this is skipped with a warning naming it
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")
# The metrics whose figure is a rupee amount (Spec 02B §5.10's "Guidance about" column); every other metric is a ratio.
AMOUNT_METRICS = frozenset({"revenue", "pat", "capex", "net_debt"})
KINDS = ("point", "range", "floor", "ceiling", "direction")
TARGET_PERIODS = ("quarter", "half_year", "nine_months", "year", "multi_year", "undated")
STATED_PERIODS = ("quarter", "half_year", "nine_months", "year")
UNITS = ("pct", "inr", "other")
BASES = ("consolidated", "standalone")
TARGET_GROWTH = ("yoy", "qoq", "cagr", "level")
STATED_GROWTH = ("yoy", "qoq", "level")

# Why an item is dropped, in the order the checks find it (key: what the (W) line says). The first four are Spec 02B.1 C3's.
DROPS: dict[str, str] = {
    "analyst_turn": "quote in an analyst's turn",
    "moderator_turn": "quote in the moderator's turn",
    "across_turns": "quote across two turns",
    "content_test": "target in a turn whose role couldn't be read isn't a first-person statement (a \"?\" or no we/our)",
    "outside_turn": "quote outside every speaker turn",
    "unknown_turn_stated": "stated figure in a turn whose role couldn't be read",
    "unknown_turn_off": "target in a turn whose role couldn't be read, with unattributed_targets off",
    "not_found": "quote not found exactly once in the transcript",
    "too_long": f"quote over {MAX_QUOTE} code points",
    "malformed": "item isn't the schema's object",
    "metric": "metric isn't in the map",
    "text_too_long": f"metric, period or scope text over {MAX_AS_SAID} characters",
    "shape": "kind, figures, unit or direction don't fit together",
    "figure_not_in_quote": "a figure isn't in the quote as written",
    "unit_scale": "figure in basis points, or a rupee amount not in crore",
    "unit_metric": "unit doesn't fit the metric",
    "period_invalid": "period doesn't resolve to dates",
    "period_over": "target's period ended on or before the call date",
    "period_after_call": "stated figure's period ends after the call date",
    "over_limit": f"more than {MAX_STATED} stated figures",
    "qualified_stated": "stated figure is a qualified measure (constant currency, adjusted, excluding an item, a contribution)",
    "change_as_figure": "figure is an amount of change (\"$10 per ton higher\"), recorded as the figure itself",
    "total_income": "stated figure is total income, which isn't the filed revenue",
    "cut_as_increase": "a target management scaled down, recorded as an increase",
    "addition_as_level": "what is to be added, under a name that reads as the level",
    "rate_as_total": "a monthly or run-rate figure given as a period's total",
    "before_exceptionals": "profit before exceptional items, which isn't the filed profit",
    "dollar_growth": "growth in dollars recorded as revenue or profit growth",
    "network_not_company": "a \"Network\" figure (partner hospitals included) recorded with no scope",
}


# ---------------------------------------------------------------------------------------------- the metric map
@dataclass(frozen=True)
class Metrics:
    """`config/equity/guidance_metrics.yaml`: the keys the extraction may use, their labels, and the switch (C7)."""
    map_version: int
    unattributed_targets: bool
    labels: dict[str, str]


def load_metrics(path: Path = METRICS_PATH) -> Metrics:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    labels = {str(k): str(v) for k, v in raw["metrics"].items()}
    if "other" not in labels or not all(re.fullmatch(r"[a-z0-9_]+", k) for k in labels):
        raise ValueError(f"{path.name}: the metric keys must be [a-z0-9_]+ and include 'other'")
    if not isinstance(raw["unattributed_targets"], bool):
        raise TypeError(f"{path.name}: unattributed_targets must be true or false")
    return Metrics(int(raw["map_version"]), raw["unattributed_targets"], labels)


# ---------------------------------------------------------------------------------------------- requests
def _when(d: date | None) -> str:
    return f"{d.day} {d:%b %Y}" if d else "date not recorded"


def _note(note: str | None) -> str | None:
    """The retry's note, in its own last block (so the retry can read the first attempt's cached prefix)."""
    if not note:
        return None
    return ("Your previous answer to this request couldn't be published: " + note
            + "\nAnswer again as the schema's JSON, following every rule. Copy every quote exactly from the transcript, "
              "character for character, with no ellipsis and no words added or changed.")


def marker(t: Turn) -> str:
    """The line before a turn: who speaks, by the role our rules read for the speaker."""
    return f"[{t.role}]" if t.role == "moderator" or not t.speaker else f"[{t.role} · {t.speaker}]"


def marked_text(call: CallDoc) -> str:
    """The transcript with a marker line before each turn; text outside any turn stays as it is. The model's quotes are
    located in the transcript without the markers (`check`), so a quote can't include one."""
    out, pos = [], 0
    for t in sorted(call.turns, key=lambda t: t.turn_no):
        if t.char_start > pos:
            out.append(call.text[pos:t.char_start])
        out.append(marker(t) + "\n" + call.text[max(t.char_start, pos):t.char_end])
        pos = max(pos, t.char_end)
    out.append(call.text[pos:])
    return "".join(out)


# A prompt version's `max_tokens` where it isn't the task's (16,000; client.TASKS). v5 (#511): its first dev run stopped at
# 16,000 on 68 of 294 calls (the longest: v1's published replies on those calls already reached about 11,400 tokens at the median),
# so v5 has twice the headroom. Only the ceiling changes; the reply is billed for the tokens it uses.
# v6 (#533): 24,000. Three of v5's 294 published replies were longer (the longest 27,500), and at 32,000 the run estimate (a retry
# each at worst) of a full dev re-run is over the $5 stop.
MAX_TOKENS_OF = {"v5": 32_000, "v6": 24_000}


def guidance_request(call: CallDoc, prompt: Prompt, schema: dict, *, note: str | None = None) -> Request:
    if call.fy_end_month is None or not 1 <= call.fy_end_month <= 12:
        raise ValueError(f"{call.title}: the fiscal-year end month isn't known")
    quarter = f" · {call.fiscal_label}" if call.fiscal_label else ""
    src = Source(call.document_id, marked_text(call), call.title,
                 context=f"{call.company} · Earnings call{quarter} · {_when(call.day)}")
    instruction = (f"Extract the targets and the stated figures from the earnings call above ({call.title}), following the "
                   f"rules. {call.company}'s fiscal year ends in {MONTHS[call.fy_end_month - 1]}. The call date is "
                   f"{_when(call.day)}.")
    return Request(TASK, prompt, (src,), instruction, schema=schema, note=_note(note),
                   max_tokens=MAX_TOKENS_OF.get(prompt.version))


# ---------------------------------------------------------------------------------------------- periods
def _add_months(d: date, n: int) -> date:
    """`d` (a first of a month) moved by `n` months."""
    k = d.year * 12 + d.month - 1 + n
    return date(k // 12, k % 12 + 1, 1)


def fiscal_year_dates(fiscal_year: int, end_month: int) -> tuple[date, date]:
    """The fiscal year named for the calendar year it ends in: FY27 with a March year end is 1 Apr 2026 to 31 Mar 2027."""
    end = date(fiscal_year, end_month, calendar.monthrange(fiscal_year, end_month)[1])
    return _add_months(date(fiscal_year, end_month, 1), -11), end


def period_dates(kind: str, fiscal_year: int, part: int | None, start_fiscal_year: int | None,
                 end_month: int) -> tuple[date, date] | None:
    """The dates of a period, or None if it can't be resolved: a quarter or half needs its part, a nine months or a year none,
    a multi-year period its first and its last fiscal year."""
    first, last = fiscal_year_dates(fiscal_year, end_month)
    if kind == "quarter" and part in (1, 2, 3, 4):
        s = _add_months(first, 3 * (part - 1))
        return s, _add_months(s, 3) - timedelta(days=1)
    if kind == "half_year" and part in (1, 2):
        s = _add_months(first, 6 * (part - 1))
        return s, _add_months(s, 6) - timedelta(days=1)
    if kind == "nine_months" and part is None:
        return first, _add_months(first, 9) - timedelta(days=1)
    if kind == "year" and part is None:
        return first, last
    if kind == "multi_year" and part is None and start_fiscal_year is not None and start_fiscal_year < fiscal_year:
        return fiscal_year_dates(start_fiscal_year, end_month)[0], last
    return None


# ---------------------------------------------------------------------------------------------- reading a quote
MARKER = re.compile(r"\[(?:management|analyst|moderator|unknown)(?: · [^\]]*)?\]")
# C3's content test: a first-person-plural word as a whole word, in any case, with a straight or a curly apostrophe.
FIRST_PERSON = re.compile(r"(?<![\w'’])(?:we(?:['’](?:ll|re|ve|d))?|ours?|ourselves)(?!\w)", re.IGNORECASE)
DOUBLE_DIGIT = re.compile(r"\bdouble[\s-]*digits?\b", re.IGNORECASE)
NET_DEBT_FREE = re.compile(r"\bnet[\s-]+debt[\s-]*free\b", re.IGNORECASE)
CRORE = re.compile(r"\bcrores?\b|\bcr\b", re.IGNORECASE)
OTHER_SCALE = re.compile(r"\b(?:lakhs?|millions?|billions?|trillions?|thousands?|mn|bn)\b", re.IGNORECASE)
BASIS_POINTS = re.compile(r"\bbps\b|\bbp\b|\bbasis[\s-]+points?\b", re.IGNORECASE)

# The checks that came with prompt v6 (#533; the module notes). A later version that keeps them is added here.
V6_RULES = frozenset({"v6"})
_FIGURE = re.compile(r"(?:\d{1,2}(?:,\d{2})+,\d{3}|\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")      # citations._NUM's number, unsigned
_CODE_BEFORE = re.compile(r"(?<![A-Za-z])(?:INR|Rs\.?|USD|EUR|GBP|JPY|AUD|CAD|SGD|AED|CHF|CNY|RMB)$", re.IGNORECASE)
QUALIFIED = re.compile(
    r"\bconstant[\s-]+currency\b|\badjusted\b|\bunderlying\b|\bnormali[sz]ed\b|\bexcluding\b|\bex[\s-]+\w|\borganic(?:ally)?\b"
    r"|\blike[\s-]+for[\s-]+like\b|\bpro[\s-]?forma\b|\bcontribut\w*", re.IGNORECASE)
_CC = re.compile(r"\bCC\b")                           # "in CC terms": upper case only ("150 cc" is an engine)
# A figure pair read as fiscal years (#613, every version; the module notes): what in a quote names a year or a period.
YEAR_NAMED = re.compile(
    r"\bF(?:Y\s?['’\-]?\s?|['’]?)\d{2}(?:\d{2})?\b"          # FY27, FY 27, FY'27, FY-27, FY2027, F27, F'27
    r"|\bFYs?\b"                                             # FY on its own ("this FY")
    r"|\b(?:19|20)\d{2}\b"                                   # a four-digit year
    r"|\bfiscals?\b|\byears?\b",                             # "fiscal", "year" ("financial year" included)
    re.IGNORECASE)
YEAR_ON_YEAR = re.compile(r"\byears?[\s-]+(?:on|over)[\s-]+years?\b", re.IGNORECASE)
WHOLE_COMPANY = re.compile(
    r"(?:the\s+)?(?:(?:whole|entire|overall|total)\s+)?(?:company|group|business)(?:\s+as\s+a\s+whole|\s+overall|[\s-]+level|[\s-]+wide)?",
    re.IGNORECASE)


# What the trial of 30 Dec 2026 (T31) found wrong, caught in code for the whole kind (both only ever remove or demote):
# an amount of change recorded as the figure; a comparison the quote never states; a constant-currency growth rate recorded as
# reported growth because the words are elsewhere in the same turn.
_MONEY = r"(?:INR|Rs\.?|USD|₹|\$|£|€)"
CHANGE_BY_AMOUNT = re.compile(
    r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?:\s*(?:crores?|cr|lakhs?|millions?|billions?|mn|bn))?(?:\s+(?:per|a)\s+\w+)?"
    r"\s+(?:higher|lower|increase|decrease|better|worse)\b"
    r"|\b(?:up|down|rise[sn]?|increas(?:e[sd]?|ing)|decreas(?:e[sd]?|ing)|higher|lower)\s+by\s+(?:(?:about|around|anywhere "
    r"between)\s+)?(?:" + _MONEY + r"\s*)?\d", re.IGNORECASE)
COMPARED = {
    "year_ago": re.compile(r"\b(?:years?|yoy|y-o-y|annual\w*|fiscal|FY\s?'?\d{2,4})\b", re.IGNORECASE),
    "previous_period": re.compile(
        r"\b(?:quarter\w*|sequential\w*|qoq|q-o-q|previous|last|current|from here|from where|where we are|these levels|"
        r"this level|than now|today|[1-4]Q|Q[1-4]|H[12]|half)\b", re.IGNORECASE),
}
# What the second trial (T37, 30 Dec 2026) found, the same way: total income recorded as revenue (the filed revenue leaves
# other income out), and a target management scaled down recorded as an increase.
TOTAL_INCOME = re.compile(r"\btotal\s+(?:consolidated\s+|standalone\s+)?income\b", re.IGNORECASE)
REVENUE = re.compile(r"\brevenues?\b", re.IGNORECASE)
SCALED_DOWN = re.compile(
    r"\b(?:scal(?:e|ed|ing)\s+(?:(?:it|this|that)\s+)?down|revis(?:ed|ing)\s+(?:(?:it|this|that)\s+)?(?:down(?:wards?)?|lower)"
    r"|lower(?:ed|ing)\s+(?:our|the)\s+(?:guidance|target|expectation|estimate))\b", re.IGNORECASE)
CONSTANT_CURRENCY = re.compile(r"\b(?i:constant[\s-]+currency)\b|\bCC\b")


# What the third trial (T44, 31 Dec 2026) found. These run after duplicates and the stated-figure cap (`_hold`), so they can
# only take an item away: dropping one never shows its duplicate or lets a thirteenth stated figure in.
# 1. An addition under the level's name ("we will add about 400 branches" shown as "Branches: 400"). Targets under `other`
# only: a listed metric's name can't be read as a level, and "another year of 15% growth" or "another 1,000 crore of capex"
# are not additions to one.
ADDED_BEFORE = re.compile(
    r"(?<![\w-])(?:add(?:s|ed|ing)?|addition\s+of|additional|another|expand(?:s|ed|ing)?\b[^.;]{0,30}?\bby)\b"
    r"(?!\s+(?:\w+\s+)?year\b)(?:FY\s?'?\d+|(?!\b(?:and|reach|to)\b)[^.;\d]){0,25}$", re.IGNORECASE)
ADDED_AFTER = re.compile(r"^[\d,.]*\s*(?:%|x\b|(?!or\b)[A-Za-z-]{1,14}\b)?\s*(?:more|additional)\b(?!\s+than)", re.IGNORECASE)
_RUPEE_DOT = re.compile(r"\bRs\.", re.IGNORECASE)          # its full stop doesn't end what "add" reaches
SAYS_ADDED = re.compile(r"\b(?:add(?:s|ed|ing|ition|itions|itional)?|new|another|incremental|increment\w*|expansion|more)\b",
                        re.IGNORECASE)
# 2. A monthly or run-rate figure with a period: the same number, anywhere in the call, said as a rate.
_SCALES = {"k": 3, "thousand": 3, "lakh": 5, "lakhs": 5, "million": 6, "mn": 6, "crore": 7, "crores": 7, "cr": 7,
           "billion": 9, "bn": 9}
_FIGURE_AT = (r"(?:(?<![\w.])|(?<=INR)|(?<=Rs\.)|(?<=Rs)|(?<=USD))(?P<n>\d(?:[\d,]*\d)?(?:\.\d+)?)"
              r"(?:\s?(?P<s>k|thousand|lakhs?|crores?|cr|millions?|mn|billions?|bn)\b)?")
# A rate's figure is a count or an amount, never a percentage.
_AMOUNT = _FIGURE_AT + r"(?![\d%]|\s?(?:%|per\s?cent|basis\s+points?|bps)\b)"
_PER = r"(?:per\s+month|a\s+month|every\s+month|monthly|run[\s-]?rate)"
RATE_AFTER = re.compile(_AMOUNT + r"(?:[\s-]+(?!(?:and|or|by|in)\b)[A-Za-z][A-Za-z-]*){0,3}[\s-]*" + _PER,
                        re.IGNORECASE)
RATE_BEFORE = re.compile(r"(?:monthly|run[\s-]?rate)(?:\s+(?:run[\s-]?rate|of|is|at|about|around|nearly|close\s+to)){1,4}\s*"
                         r"(?:(?:INR|Rs\.?|USD|₹|\$)\s*)?" + _AMOUNT, re.IGNORECASE)
# 3. Profit before exceptional items is not profit after tax. Read from the quote and the rest of its sentence.
BEFORE_EXCEPTIONALS = re.compile(
    r"\b(?:before|pre|without|prior\s+to)[\s-]+(?:the\s+)?(?:exception\w*|one[\s-]?offs?\b|one[\s-]?time\b)", re.IGNORECASE)
# 4. Growth of a dollar amount, when the sentence gives no rupees: a dollar amount, "in dollar terms" or "dollar revenue"
# (not "improved dollar realisations"), or a money measure given in plain millions ("PAT for the quarter is 145 million";
# not "5 million tonnes" or "450 million subscribers").
_MEASURE = r"(?:PAT|profit|revenues?|EBITDA|EBIT|income|sales)"
DOLLARS = re.compile(
    r"(?:\$|\bUSD)\s?\d|\bin\s+(?:USD|US\s+dollars?|dollars?)\b|\b(?:USD|dollar)\s+(?:terms|revenues?|growth)\b"
    r"|\b" + _MEASURE + r"\b[^.]{0,40}?\b(?:is|was|at|of|were|to)\s+(?:about\s+|around\s+)?\d[\d,.]*\s*(?:million|billion|mn|bn)\b"
    r"(?!\s+(?:metric\s+)?(?:tons?|tonnes?|units?|vehicles|customers|users|subscribers|cases|square|TEUs?|MT)\b)", re.IGNORECASE)
RUPEES = re.compile(r"\brupees?\b|\bINR(?![a-z])|₹|\bRs(?![a-z])|\bcrores?\b|\bcr\b|\blakhs?\b", re.IGNORECASE)
# 5. Max Healthcare's "Network" counts partner hospitals, so it isn't the company's own figure.
NETWORK = re.compile(r"\bNetwork\s+(?:operating\s+|gross\s+)?(?:EBITDA|[Rr]evenue|PAT\b|[Pp]rofit|[Mm]argin|ROCE|ROE|ARPOB)"
                     r"|\b(?:[Ff]or|of)\s+the\s+Network\b")
_SENTENCE_END = re.compile(r"(?<!\bRs)(?<!\bNo)\.(?=\s+[A-Z0-9•\-])|[•?!]")
# A rate is matched to a figure only from this size up: small numbers recur by chance ("600 KT" and a "run rate of 600 KT").
MIN_RATE_FIGURE = 1000


def _scaled(n: str, scale: str | None) -> Decimal:
    word = (scale or "").lower()
    word = word if word in _SCALES else word.rstrip("s")
    return Decimal(n.replace(",", "")).scaleb(_SCALES.get(word, 0))


def rate_figures(text: str) -> set[Decimal]:
    """The numbers the call gives as a monthly or run rate, with their scale word applied ("2,20,000 units per month")."""
    flat = " ".join(text.split())
    found = {_scaled(m["n"], m["s"]) for rx in (RATE_AFTER, RATE_BEFORE) for m in rx.finditer(flat)}
    return {n for n in found if n >= MIN_RATE_FIGURE}


def _sentence(text: str, start: int, end: int) -> str:
    """The sentence (or sentences) that `text[start:end]` lies in."""
    ends = [m.end() for m in _SENTENCE_END.finditer(text, max(0, start - 200), end + 200)]
    a = max((e for e in ends if e <= start), default=max(0, start - 200))
    b = min((e for e in ends if e >= end), default=end + 200)
    return " ".join(text[a:b].split())


def held_back(item: dict, call: CallDoc, rates: set[Decimal]) -> str | None:
    """The drop key if a kept item is one of the third trial's kinds, else None."""
    quote, (start, end) = item["quote"], item["span"]
    metric = item["metric"]
    target = "kind" in item
    figures = {Decimal(item[k]) for k in ("value", "low", "high") if item.get(k) is not None}
    # Where each of the item's figures stands in its quote.
    spots = [m for m in re.finditer(_FIGURE_AT, quote, re.IGNORECASE) if Decimal(m["n"].replace(",", "")) in figures]
    if target and metric == "other" and not SAYS_ADDED.search(item["metric_text"]) and any(
            ADDED_BEFORE.search(_RUPEE_DOT.sub("Rs", quote[:m.start()])) or ADDED_AFTER.search(quote[m.start():])
            for m in spots):
        return "addition_as_level"
    # A stated figure is always dated; a target only when its period isn't `undated`.
    if item["period_kind"] != "undated" and item["unit"] != "pct" and any(_scaled(m["n"], m["s"]) in rates for m in spots):
        return "rate_as_total"
    # The figure's own sentence, so "24% before exceptionals. 20% after." holds back the 24 and not the 20.
    said = [_sentence(call.text, start + m.start(), start + m.end()) for m in spots] or [_sentence(call.text, start, end)]
    if metric in ("pat", "pat_growth") and (any(BEFORE_EXCEPTIONALS.search(t) for t in said)
                                            or BEFORE_EXCEPTIONALS.search(item["metric_text"])):
        return "before_exceptionals"
    if metric in ("revenue_growth", "pat_growth") and any(DOLLARS.search(t) and not RUPEES.search(t) for t in said):
        return "dollar_growth"
    if item["scope_text"] is None and NETWORK.search(" ".join(quote.split())):
        return "network_not_company"
    return None


def _hold(items: list[dict], call: CallDoc, rates: set[Decimal], drops: Counter) -> list[dict]:
    """`items` without those `held_back` names, and without their duplicates (hidden before, never shown in their place)."""
    why = {i: w for i, t in enumerate(items) if (w := held_back(t, call, rates)) is not None}
    for i, t in enumerate(items):
        if i not in why and t["duplicate_of"] in why:
            why[i] = why[t["duplicate_of"]]
    drops.update(why.values())
    new = {old: n for n, old in enumerate(i for i in range(len(items)) if i not in why)}
    for old in new:
        if items[old]["duplicate_of"] is not None:
            items[old]["duplicate_of"] = new[items[old]["duplicate_of"]]
    return [items[old] for old in new]


def quote_figures(quote: str) -> set[Decimal]:
    """The figures a quote holds, for the checks of `V6_RULES`. As the shared reader, a number that continues a word or follows
    a full stop isn't a figure ("FY27", "Q3", "x.5"), with one exception: a number written against a currency code ("INR3,000",
    "Rs.9,000", "USD4.5") is that number. A minus sign makes a figure negative only where a figure can start (after a space, an
    opening bracket or at the start); a hyphen that joins a figure to what is before it ("10%-12%", "400 crores-500 crores",
    "sub-10%") is a dash, and the figure after it is positive."""
    out: set[Decimal] = set()
    for m in _FIGURE.finditer(quote):
        before = quote[:m.start()]
        prev = before[-1:]
        if prev and (prev.isalnum() or prev in "._") and not _CODE_BEFORE.search(before):
            continue
        try:
            n = Decimal(m.group().replace(",", ""))
        except InvalidOperation:
            continue
        if prev in ("-", "−") and (len(before) == 1 or before[-2].isspace() or before[-2] in "(["):
            n = -n                                           # a sign; after anything else the hyphen is a dash
        out.add(n)
    return out


def is_qualified(quote: str, metric_text: str | None) -> bool:
    """A measure with a qualifier (`QUALIFIED`, or "CC" for constant currency), read from the quote and the speaker's name
    for the figure: never the figure the company files."""
    return any(QUALIFIED.search(t) or _CC.search(t) for t in (quote, metric_text or ""))


def whole_company(scope_text: str | None) -> bool:
    """`scope_text` that names the company as a whole (prompt v6's answer where the figure isn't about a part)."""
    return scope_text is not None and WHOLE_COMPANY.fullmatch(scope_text.strip()) is not None


def figure_pair_is_years(low: Decimal | None, high: Decimal | None, start_fy: int | None, fy: int | None) -> bool:
    """A range whose two figures are its own multi-year period's first and last fiscal years, each as a two-digit or a
    four-digit year (27 or 2027 for FY27): the pair the model may have read as the period (#613)."""
    if low is None or high is None or start_fy is None or fy is None:
        return False
    return low in (start_fy, start_fy % 100) and high in (fy, fy % 100)


def names_year(quote: str) -> bool:
    """The quote names a year or a period itself (`YEAR_NAMED`): "FY27", "F'28", a four-digit year, "financial year",
    "fiscal" or "year". "Year-on-year" is a growth basis, not a period, so it doesn't count (`YEAR_ON_YEAR`)."""
    return YEAR_NAMED.search(YEAR_ON_YEAR.sub(" ", quote)) is not None


def passes_content_test(quote: str) -> bool:
    """A statement in a turn whose role couldn't be read must be a first-person statement: no question mark, and a
    first-person-plural word."""
    return "?" not in quote and FIRST_PERSON.search(quote) is not None


def _dec(v) -> Decimal | None:
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def _fmt(d: Decimal | None) -> str | None:
    return None if d is None else format(d.normalize(), "f")


def _text(v, n: int = 200) -> str | None:
    """A short text field as stored: trimmed, or None if empty or not a string."""
    if not isinstance(v, str) or not v.strip():
        return None
    return " ".join(v.split())[:n]


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _norm(s: str | None) -> str | None:
    return None if s is None else " ".join(s.lower().split())


# ---------------------------------------------------------------------------------------------- checking an answer
@dataclass
class Checked:
    answer: dict | None
    targets: list[dict] = field(default_factory=list)       # kept, in the order they're stored (management first)
    stated: list[dict] = field(default_factory=list)        # kept, in document order
    citations: list[tuple[str, Cited]] = field(default_factory=list)   # (claim_path, span), numbered 1.. in this order
    problems: list[str] = field(default_factory=list)       # a reply that isn't the schema's JSON: retried once, rejected
    drops: Counter = field(default_factory=Counter)         # items dropped, by `DROPS` key
    mapping: Counter = field(default_factory=Counter)       # quotes by how they were found (citation_integrity)
    moved: Counter = field(default_factory=Counter)         # items kept with a field set by a rule: `qualified_metric`, `figure_pair_not_years`, `whole_company` (v6)
    v6: bool = False                                        # the reply is to a version of `V6_RULES`
    written_figures: bool = False                           # figures are read by `quote_figures`: V6_RULES, session readings
    hold: str | None = None                                 # never set: an extraction here is published or empty

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def empty(self) -> bool:
        """No item in any list: the output stays a draft (`no_targets`), with no citation to publish it on."""
        return not self.targets and not self.stated

    @property
    def management_targets(self) -> int:
        """The management targets shown: duplicates out (`equity.earnings_call.guidance_targets`)."""
        return sum(1 for t in self.targets if t["speaker_role"] == "management" and t["duplicate_of"] is None)

    def reasons(self) -> list[str]:
        return list(self.problems)

    def note(self) -> str:
        return "; ".join(self.problems) + "."


@dataclass(frozen=True)
class Where:
    start: int
    end: int
    turn: Turn
    quote: str                        # as our transcript has it


def _place(raw: dict, call: CallDoc, c: Checked, metrics: Metrics, *, target: bool) -> Where | None:
    """Locate an item's quote in the transcript and in its turn, or count why it can't be used."""
    quote = raw.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        c.drops["malformed"] += 1
        return None
    if MARKER.search(quote):
        c.drops["across_turns"] += 1                         # it copied a marker line: it ran from one turn into the next
        return None
    span = locate_quote(call.text, normalize_inline(quote))
    c.mapping["search" if span.verified else "failed"] += 1
    if not span.verified:
        c.drops["not_found"] += 1
        return None
    if span.end - span.start > MAX_QUOTE:
        c.drops["too_long"] += 1
        return None
    hit = [t for t in call.turns if t.char_start < span.end and span.start < t.char_end]
    if not hit:
        c.drops["outside_turn"] += 1
        return None
    turn = hit[0]
    if len(hit) > 1 or span.start < turn.char_start or span.end > turn.char_end:
        c.drops["across_turns"] += 1
        return None
    quote = call.text[span.start:span.end]
    if turn.role == "analyst":
        c.drops["analyst_turn"] += 1
    elif turn.role == "moderator":
        c.drops["moderator_turn"] += 1
    elif turn.role == "unknown" and not target:
        c.drops["unknown_turn_stated"] += 1
    elif turn.role == "unknown" and not metrics.unattributed_targets:
        c.drops["unknown_turn_off"] += 1
    elif turn.role == "unknown" and not passes_content_test(quote):
        c.drops["content_test"] += 1
    elif turn.role in ("management", "unknown"):
        return Where(span.start, span.end, turn, quote)
    else:
        c.drops["malformed"] += 1                            # a role the table doesn't have
    return None


def figures_ok(quote: str, metric: str, kind: str, value, low, high, *, written: bool = False) -> bool:
    """Every figure is in the quote as written ("double-digit" for a floor of 10; "net debt free" for a net-debt ceiling of
    0). Never rounded, converted or added. `written`: the quote is read by `quote_figures` (the module notes)."""
    have = quote_figures(quote) if written else set(_numbers(quote))
    for v in (value, low, high):
        if v is None or v in have:
            continue
        if v == 10 and v == value and kind == "floor" and DOUBLE_DIGIT.search(quote):
            continue
        if v == 0 and v == value and kind == "ceiling" and metric == "net_debt" and NET_DEBT_FREE.search(quote):
            continue
        return False
    return True


def _unit_problem(quote: str, metric: str, unit: str | None, value, kind: str) -> str | None:
    """The drop key if the unit doesn't fit the metric or the quote's scale, else None."""
    if unit is None or metric == "other":
        return None
    if unit not in (("inr", "other") if metric in AMOUNT_METRICS else ("pct",)):
        return "unit_metric"
    if unit == "pct" and BASIS_POINTS.search(quote):
        return "unit_scale"
    if (unit == "inr" and not (value == 0 and NET_DEBT_FREE.search(quote))
            and (not CRORE.search(quote) or OTHER_SCALE.search(quote))):
        return "unit_scale"
    return None


def _common(raw: dict, where: Where, c: Checked, metrics: Metrics, *, target: bool, turn_text: str) -> dict | None:
    """The fields both lists share, checked; None (counted) if one fails."""
    metric, metric_text = raw.get("metric"), _text(raw.get("metric_text"))
    allowed = metrics.labels if target else {k: v for k, v in metrics.labels.items() if k != "other"}
    if not isinstance(metric, str) or metric not in allowed or metric_text is None:
        c.drops["metric" if isinstance(metric, str) and metric_text else "malformed"] += 1
        return None
    unit = raw.get("unit")
    basis, growth = raw.get("basis"), raw.get("growth_basis")
    if (unit is not None and unit not in UNITS) or (basis is not None and basis not in BASES) or (
            growth is not None and growth not in (TARGET_GROWTH if target else STATED_GROWTH)):
        c.drops["malformed"] += 1
        return None
    period_text, scope_text = _text(raw.get("period_text")), _text(raw.get("scope_text"))
    # The three "as said" fields are the speaker's words outside the quote rule, so each is held to MAX_AS_SAID (F1-08; #379).
    # An item with a longer one is dropped, never cut: a cut phrase would be shown as if it were whole. `_text`'s 200 only
    # stops a huge string being carried; the length is checked on the value as it would be stored (trimmed, spaces joined).
    if any(len(t) > MAX_AS_SAID for t in (metric_text, period_text, scope_text) if t is not None):
        c.drops["text_too_long"] += 1
        return None
    if c.v6 and whole_company(scope_text):
        scope_text = None                                    # prompt v6's "whole company": what null always meant
        c.moved["whole_company"] += 1
    in_cc = metric == "revenue_growth" and CONSTANT_CURRENCY.search(turn_text) is not None     # said elsewhere in the turn
    if metric != "other" and (in_cc or is_qualified(where.quote, metric_text)):   # every version since #613 (v6 only before)
        if not target:
            c.drops["qualified_stated"] += 1                 # a stated figure can't be `other`
            return None
        metric = "other"                                     # never scored against the filed figure (§5.10: no_filed_figure)
        c.moved["qualified_metric"] += 1
    if metric in ("revenue", "revenue_growth") and (TOTAL_INCOME.search(metric_text or "")
            or (TOTAL_INCOME.search(where.quote) and not REVENUE.search(where.quote))):
        if not target:
            c.drops["total_income"] += 1
            return None
        metric = "other"
        c.moved["total_income"] += 1
    if unit == "inr" and metric == "other" and not CRORE.search(where.quote):
        unit = "other"                                       # the site writes `inr` as crore: "Rs 1,500 per ton" isn't
        c.moved["rupees_not_crore"] += 1
    return {"quote": where.quote, "span": [where.start, where.end], "metric": metric, "metric_label": allowed[metric],
            "metric_text": metric_text, "unit": unit, "period_text": period_text, "basis": basis,
            "growth_basis": growth, "scope_text": scope_text}


def _plausible(fy: int, call: CallDoc) -> bool:
    return call.day.year - 3 <= fy <= call.day.year + 10


def _target(raw, call: CallDoc, c: Checked, metrics: Metrics) -> dict | None:
    if not isinstance(raw, dict):
        c.drops["malformed"] += 1
        return None
    where = _place(raw, call, c, metrics, target=True)
    if where is None:
        return None
    item = _common(raw, where, c, metrics, target=True, turn_text=call.text[where.turn.char_start:where.turn.char_end])
    if item is None:
        return None
    kind, direction, comparison = raw.get("kind"), raw.get("direction"), raw.get("comparison")
    value, low, high = _dec(raw.get("value")), _dec(raw.get("low")), _dec(raw.get("high"))
    if kind not in KINDS or comparison not in (None, "previous_period", "year_ago") or raw.get("period_kind") not in TARGET_PERIODS:
        c.drops["malformed"] += 1
        return None
    figures = [v for v in (value, low, high) if v is not None]
    shape_ok = {
        "direction": not figures and direction in ("increase", "decrease", "maintain"),
        "range": (not figures) or (value is None and low is not None and high is not None and low <= high),
        "point": (not figures) or (value is not None and low is None and high is None),
        "floor": (not figures) or (value is not None and low is None and high is None),
        "ceiling": (not figures) or (value is not None and low is None and high is None),
    }[kind]
    if not shape_ok or (figures and item["unit"] is None):
        c.drops["shape"] += 1
        return None
    if not figures:
        item["unit"] = None                                  # a unit with no figure means nothing
    if not figures_ok(where.quote, item["metric"], kind, value, low, high, written=c.written_figures):
        c.drops["figure_not_in_quote"] += 1
        return None
    if figures and item["unit"] != "pct" and CHANGE_BY_AMOUNT.search(where.quote):
        c.drops["change_as_figure"] += 1
        return None
    if kind == "direction" and direction == "increase" and SCALED_DOWN.search(where.quote):
        c.drops["cut_as_increase"] += 1
        return None
    if comparison and not COMPARED[comparison].search(where.quote):
        comparison = None                                    # never said: the figure or direction stands without it
        c.moved["comparison_unstated"] += 1
    if (why := _unit_problem(where.quote, item["metric"], item["unit"], value, kind)) is not None:
        c.drops[why] += 1
        return None
    # The period: dated through the fiscal-year end month, or undated. A period the model couldn't pin to a fiscal year is
    # undated (§5.9: "else `undated`"), never guessed; an inconsistent or implausible one is dropped.
    pk, fy, part, start_fy = raw["period_kind"], _int(raw.get("fiscal_year")), _int(raw.get("part")), _int(
        raw.get("start_fiscal_year"))
    dates = None
    if pk != "undated" and fy is None:
        pk = "undated"
    if pk != "undated":
        if not _plausible(fy, call) or (start_fy is not None and not _plausible(start_fy, call)):
            dates = None
        else:
            dates = period_dates(pk, fy, part, start_fy, call.fy_end_month)
        if dates is None:
            c.drops["period_invalid"] += 1
            return None
        if dates[1] <= call.day:
            c.drops["period_over"] += 1
            return None
        if pk == "multi_year" and figure_pair_is_years(low, high, start_fy, fy) and not names_year(where.quote):
            pk, dates = "undated", None                      # the figures were read as the period (#613): the quote names none
            item["period_text"] = None
            c.moved["figure_pair_not_years"] += 1
    item.update({"kind": kind, "value": _fmt(value), "low": _fmt(low), "high": _fmt(high),
                 "direction": direction if kind == "direction" else None, "comparison": comparison,
                 "period_kind": pk, "target_start": dates[0].isoformat() if dates else None,
                 "target_end": dates[1].isoformat() if dates else None, "speaker_role": where.turn.role,
                 "duplicate_of": None, "not_scored_reason": None, "citation_no": None})
    return item


def _stated(raw, call: CallDoc, c: Checked, metrics: Metrics) -> dict | None:
    if not isinstance(raw, dict):
        c.drops["malformed"] += 1
        return None
    where = _place(raw, call, c, metrics, target=False)
    if where is None:
        return None
    item = _common(raw, where, c, metrics, target=False, turn_text=call.text[where.turn.char_start:where.turn.char_end])
    if item is None:
        return None
    value, pk, fy, part = _dec(raw.get("value")), raw.get("period_kind"), _int(raw.get("fiscal_year")), _int(raw.get("part"))
    if value is None or item["unit"] is None or pk not in STATED_PERIODS or fy is None:
        c.drops["shape" if value is None or item["unit"] is None else "malformed"] += 1
        return None
    if not figures_ok(where.quote, item["metric"], "point", value, None, None, written=c.written_figures):
        c.drops["figure_not_in_quote"] += 1
        return None
    if item["unit"] != "pct" and CHANGE_BY_AMOUNT.search(where.quote):
        c.drops["change_as_figure"] += 1
        return None
    if (why := _unit_problem(where.quote, item["metric"], item["unit"], value, "point")) is not None:
        c.drops[why] += 1
        return None
    dates = period_dates(pk, fy, part, None, call.fy_end_month) if _plausible(fy, call) else None
    if dates is None:
        c.drops["period_invalid"] += 1
        return None
    if dates[1] > call.day:
        c.drops["period_after_call"] += 1
        return None
    item.update({"value": _fmt(value), "period_kind": pk, "period_start": dates[0].isoformat(),
                 "period_end": dates[1].isoformat(), "duplicate_of": None, "citation_no": None})
    return item


def _target_key(t: dict) -> tuple:
    metric = t["metric"] if t["metric"] != "other" else ("other", _norm(t["metric_text"]))
    period = (t["target_start"], t["target_end"]) if t["period_kind"] != "undated" else ("undated", _norm(t["period_text"]))
    return metric, period, t["basis"], t["kind"], t["growth_basis"], _norm(t["scope_text"])


def _stated_key(s: dict) -> tuple:
    return s["metric"], s["period_start"], s["period_end"], s["basis"], s["growth_basis"], _norm(s["scope_text"])


def not_scored_reason(t: dict) -> str | None:
    """The reason the statement alone decides (§5.10's list, in this order; `duplicate` is set where duplicates are found)."""
    if t["metric"] == "other":
        return "no_filed_figure"
    if t["unit"] == "other" and t["metric"] in AMOUNT_METRICS:
        return "currency"
    if t["scope_text"] is not None:
        return "scope"
    if t["period_kind"] == "undated":
        return "undated"
    if t["kind"] != "direction" and t["value"] is None and t["low"] is None:
        return "vague_figure"
    return None


def check(answer, call: CallDoc, metrics: Metrics, *, version: str | None = None,
          session_reading: bool = False) -> Checked:
    """Check a reply against our copy of the transcript and its stored turns. `version` is the prompt version the reply
    answers: one of `V6_RULES` adds that version's figure reader and "whole company" rule (the module notes); every version,
    None included, gets the rest, the qualified-measure and figure-pair rules among them (#613). `session_reading`: the reply
    was read in a Claude session, so it gets the figure reader whatever version it follows (the module notes)."""
    c = Checked(answer if isinstance(answer, dict) else None, v6=version in V6_RULES,
                written_figures=session_reading or version in V6_RULES)
    if (not isinstance(answer, dict) or not isinstance(answer.get("targets"), list)
            or not isinstance(answer.get("stated_figures"), list)):
        c.problems.append("the reply isn't the schema's JSON ({targets: [...], stated_figures: [...]})")
        return c
    if call.day is None or call.fy_end_month is None:
        raise ValueError(f"{call.title}: the call date and the fiscal-year end month are needed to check a reply")
    kept = [t for raw in answer["targets"] if (t := _target(raw, call, c, metrics)) is not None]
    stated = [s for raw in answer["stated_figures"] if (s := _stated(raw, call, c, metrics)) is not None]
    if len(stated) > MAX_STATED:
        c.drops["over_limit"] += len(stated) - MAX_STATED
        stated = stated[:MAX_STATED]
    # Management's list first, then the separate list, each in document order: a duplicate then refers to an earlier row.
    kept.sort(key=lambda t: (t["speaker_role"] != "management", t["span"][0]))
    stated.sort(key=lambda s: s["span"][0])
    first: dict[tuple, int] = {}
    for i, t in enumerate(kept):
        key = _target_key(t)
        if key in first:
            t["duplicate_of"], t["not_scored_reason"] = first[key], "duplicate"
        else:
            first[key] = i
            t["not_scored_reason"] = not_scored_reason(t)
    first = {}
    for i, s in enumerate(stated):
        key = _stated_key(s)
        if key in first:
            s["duplicate_of"] = first[key]
        else:
            first[key] = i
    rates = rate_figures(call.text)
    c.targets, c.stated = _hold(kept, call, rates, c.drops), _hold(stated, call, rates, c.drops)
    n = 0
    for i, t in enumerate(c.targets):
        n += 1
        t["citation_no"] = n
        c.citations.append((f"/targets/{i}", Cited(call.document_id, *t["span"], "search")))
    for i, s in enumerate(c.stated):
        n += 1
        s["citation_no"] = n
        c.citations.append((f"/stated_figures/{i}", Cited(call.document_id, *s["span"], "search")))
    return c


def answer_of(reply: Reply):
    """The reply's JSON, or None if it isn't JSON."""
    try:
        return reply.json()
    except (ValueError, TypeError):
        return None


def content(c: Checked, *, attempt: int, reply: Reply | None, metrics: Metrics) -> dict:
    """core.ai_output.content: the kept items (their quotes are at most 400 code points), the drops counted by reason and no
    other transcript text. A reply with no item in any list is marked `no_targets` (its output stays a draft)."""
    doc: dict = {"targets": c.targets, "stated_figures": c.stated, "dropped": dict(sorted(c.drops.items())),
                 "attempt": attempt, "stop_reason": reply.stop_reason if reply is not None else None,
                 "quote_mapping": dict(sorted(c.mapping.items())), "map_version": metrics.map_version,
                 "unattributed_targets": metrics.unattributed_targets}
    if c.moved:
        doc["moved"] = dict(sorted(c.moved.items()))
    if c.problems:
        doc["problems"] = list(c.problems)
    elif c.empty:
        doc["no_targets"] = True
    return doc


# The stable phrases `check` writes into a reason, by the accuracy page's category (ft/quality/reasons.py reads this table;
# a test runs `check` on a crafted bad reply and asserts it lands where it says). Item drops aren't reasons (they're counted).
REASON_PHRASES: dict[str, tuple[str, ...]] = {
    "format": (r"the reply isn't the schema's JSON \(\{targets",),
}
