"""A day is never taken from a time without saying which time zone (#676, Plan 09).

The same slip was fixed page by page (#444, #449, #495) and came back in #665's test data: a stored time's day is the
UTC day unless a zone is named, a day early for India between 00:00 and 05:30 IST. These tests read the source and
refuse the whole kind. The web half is an ESLint rule (web/eslint.config.mjs, web/tests/day-from-time.test.ts).

Python: `.date()` needs `astimezone(<zone>)` on the value it is taken from (parsing a written date with `strptime` is
fine), and `date.today()` is refused. Anything else is named below with its reason.
SQL: in migrations after 0061, a time cast to a date needs `at time zone`.
"""
from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO / "supabase" / "migrations"
PYTHON_SOURCE = ("py/src", "py/main.py", "ops")

# ---------------------------------------------------------------------------------------------------------- Python

_AI_PRICE = "the UTC day picks the dated price row (ai_prices.yaml)"
_RAW_LABEL = "the UTC day of the fetch, which dates the raw file (content_date)"
_EDITION = "the run's UTC day, against editions and vintages that are months apart"
_WIDE = "the UTC day bounds a read of observations that is padded by several days on each side"

# (file, function, the value the day is taken from) -> (how many times, why it may stay). A new use, a changed one
# or a removed one fails the test until this list says so.
EXCEPTIONS: dict[tuple[str, str, str], tuple[int, str]] = {
    ("py/src/ft/ai/batch.py", "_bound", "datetime.now(UTC)"): (1, _AI_PRICE),
    ("py/src/ft/ai/client.py", "cost_usd", "datetime.now(UTC)"): (1, _AI_PRICE),
    ("py/src/ft/ai/client.py", "__init__", "datetime.now(UTC)"): (1, _AI_PRICE),
    ("py/src/ft/equity/calls/trial.py", "worst_case_cost", "datetime.now(UTC)"): (1, _AI_PRICE),
    ("py/src/ft/eval/cmdbar.py", "main", "datetime.now(UTC)"): (1, _AI_PRICE),
    ("py/src/ft/jobs/tasks/coingecko_markets.py", "fetch", "ctx.now"): (1, _RAW_LABEL + "; CoinGecko's day is UTC"),
    ("py/src/ft/jobs/tasks/equity_valuation_inputs.py", "get", "ctx.now"): (1, _RAW_LABEL),
    ("py/src/ft/jobs/tasks/equity_us_valuation_inputs.py", "get", "ctx.now"): (1, _RAW_LABEL),
    ("py/src/ft/jobs/tasks/equity_valuation_inputs.py", "load", "f.now"): (1, _EDITION),
    ("py/src/ft/jobs/tasks/equity_valuation_inputs.py", "checks", "f.now"): (1, _EDITION),
    ("py/src/ft/jobs/tasks/equity_us_valuation_inputs.py", "load", "f.now"): (1, _EDITION),
    ("py/src/ft/jobs/tasks/equity_us_valuation_inputs.py", "checks", "f.now"): (1, _EDITION),
    ("py/src/ft/jobs/tasks/market_series.py", "fetch", "ctx.now"): (
        1, "the UTC day ends the window asked of FRED and Yahoo: never ahead of India's day, and the next run asks again"),
    ("py/src/ft/jobs/tasks/market_series.py", "checks", "f.now"): (
        1, "the UTC day measures each series' lag, which is allowed in whole days"),
    ("py/src/ft/jobs/tasks/reactions.py", "load", "min((at for _, _, at in meetings))"): (1, _WIDE),
    ("py/src/ft/jobs/tasks/reactions.py", "load", "max((at for _, _, at in meetings))"): (1, _WIDE),
    ("py/src/ft/jobs/tasks/equity_rate_reactions.py", "load", "min((e.anchor.starts_at for e in events))"): (1, _WIDE),
    ("py/src/ft/jobs/tasks/equity_brsr.py", "discover", "routes[0].stamp"): (
        1, "already India time: brsr.parse_time sets the zone, so this is India's day"),
    ("py/src/ft/jobs/tasks/equity_brsr.py", "register", "r.filed"): (
        1, "already India time: brsr.parse_time sets the zone, so this is India's day"),
    ("py/src/ft/jobs/tasks/equity_statements.py", "_face_values", "got[1]"): (
        1, "a run note about when the raw file was fetched, in the database's zone (UTC); no visitor sees it"),
    ("py/src/ft/jobs/tasks/equity_call_text.py", "run_day", "now.astimezone(UTC) if now.tzinfo else now"): (
        1, "the run's UTC day, as written; the other branch is a time with no zone"),
    ("py/src/ft/equity/inputs.py", "_date", "v"): (1, "a spreadsheet cell's own day; it has no zone"),
    ("py/src/ft/equity/inputs.py", "parse_beta_india", "datetime(1899, 12, 30) + timedelta(days=r[1])"): (
        1, "an Excel serial number turned into its date; it has no zone"),
    ("py/src/ft/equity/kpi/documents.py", "_day", "d"): (1, "the branch for a time with no zone: the day as written"),
    ("py/src/ft/cmdbar/documents.py", "day",
     "self.published_at.astimezone(zone) if zone and self.published_at.tzinfo else self.published_at"): (
        1, "policy documents only, so the bank always has a zone; the other branch is a time with none"),
    ("py/src/ft/cmdbar/documents.py", "latest_meeting", "v"): (
        1, "semantic.policy_meetings.meeting_date is a date; this branch only drops a time part"),
    ("py/src/ft/equity/us_prices.py", "_day", "datetime.fromtimestamp(int(ts), tz)"): (1, "the exchange's zone is given"),
    ("py/src/ft/policy/series_sources.py", "parse_yahoo", "datetime.fromtimestamp(int(ts), tz)"): (
        1, "the exchange's zone is given"),
}


def _says_zone(node: ast.expr) -> bool:
    """Whether the value names the zone its day is in."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "strptime":      # parsing a written date
            return True
        if node.func.attr == "astimezone":    # with no zone it is the machine's own
            given = [*node.args, *(k.value for k in node.keywords)]
            return any(not (isinstance(a, ast.Constant) and a.value is None) for a in given)
    if isinstance(node, ast.BinOp):
        return _says_zone(node.left)
    if isinstance(node, ast.IfExp):
        return _says_zone(node.body) and _says_zone(node.orelse)
    return False


def loose_days(source: str) -> list[tuple[str, str]]:
    """(function, value) for every day taken from a time without a zone."""
    found: list[tuple[str, str]] = []

    def walk(node: ast.AST, function: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            function = node.name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not node.args and not node.keywords:
            value = node.func.value
            if node.func.attr == "date" and not _says_zone(value):
                found.append((function, ast.unparse(value)))
            if node.func.attr == "today" and ast.unparse(value).split(".")[-1] in ("date", "datetime"):
                found.append((function, ast.unparse(node)))
        for child in ast.iter_child_nodes(node):
            walk(child, function)

    walk(ast.parse(source), "<module>")
    return found


def scan_python(root: Path, parts: tuple[str, ...] = PYTHON_SOURCE) -> Counter:
    seen: Counter = Counter()
    for part in parts:
        base = root / part
        for path in [base] if base.is_file() else sorted(base.rglob("*.py")):
            for function, value in loose_days(path.read_text()):
                seen[(path.relative_to(root).as_posix(), function, value)] += 1
    return seen


def test_no_new_day_from_a_time_without_a_zone():
    seen = scan_python(REPO)
    expected = Counter({key: count for key, (count, _) in EXCEPTIONS.items()})
    new, gone = seen - expected, expected - seen
    assert not new, ("a day taken from a time without a zone: convert with astimezone(<zone>) first, or name it in "
                     f"EXCEPTIONS with its reason: {sorted(new.elements())}")
    assert not gone, f"named in EXCEPTIONS but no longer in the source, take them out: {sorted(gone.elements())}"
    assert all(reason.strip() for _, reason in EXCEPTIONS.values())


@pytest.mark.parametrize("code", [
    "ctx.now.date()",
    "row.published_at.date()",
    "datetime.now().date()",
    "datetime.now(UTC).date()",
    "datetime.fromisoformat(s).date()",
    "filed.astimezone().date()",
    "filed.astimezone(None).date()",
    "(filed_at - timedelta(days=1)).date()",
    "(a.astimezone(IST) if a.tzinfo else a).date()",
    "date.today()",
    "dt.date.today()",
    "datetime.today()",
    "min(x.occurs_at for x in rows).date()",
])
def test_python_rule_refuses_a_planted_example(code, tmp_path):
    source = f"def planted():\n    return {code}\n"
    assert len(loose_days(source)) == 1
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "planted.py").write_text(source)
    assert sum(scan_python(tmp_path, ("src",)).values()) == 1


@pytest.mark.parametrize("code", [
    "filed.astimezone(INDIA).date()",
    "filed.astimezone(tz=IST).date()",
    "(latest.astimezone(INDIA) - WEEKLY_OVERLAP).date()",
    "datetime.strptime(s, fmt).date()",
    "dt.datetime.strptime(s, fmt).date()",
    "self.claude.today()",
    "day.isoformat()",
])
def test_python_rule_allows_a_stated_zone_or_a_parsed_date(code):
    assert loose_days(f"def planted():\n    return {code}\n") == []


# ------------------------------------------------------------------------------------------------------------- SQL

LAST_UNCHECKED = 61   # 0001-0061 are applied and never edited; 0029 and 0032 hold the one old case (below)
_CLOCKS = r"(?:now|clock_timestamp|statement_timestamp|transaction_timestamp|timeofday)\s*\(|current_timestamp|localtimestamp"


def migration_number(path: Path) -> int:
    """20261022001100_review_01.sql is 0011."""
    return int(path.name[8:14]) // 100


def _code(sql: str) -> str:
    """The SQL with its comments removed and its text literals emptied, so neither can match."""
    return re.sub(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/", lambda m: "''" if m[0].startswith("'") else " ", sql,
                  flags=re.DOTALL)


def _time_names(directory: Path) -> set[str]:
    """Every name the migrations declare as a timestamp, so `as_on` and `valid_until` count as well as `*_at`."""
    names: set[str] = set()
    for path in directory.glob("*.sql"):
        names.update(re.findall(r"\b(\w+)\s+(?:timestamptz|timestamp with time zone|timestamp)\b",
                                _code(path.read_text()).lower()))
    return names


def _opening(sql: str, close: int) -> int:
    depth = 0
    for i in range(close, -1, -1):
        depth += {")": 1, "(": -1}.get(sql[i], 0)
        if depth == 0:
            return i
    return 0


def _closing(sql: str, open_: int) -> int:
    depth = 0
    for i in range(open_, len(sql)):
        depth += {"(": 1, ")": -1}.get(sql[i], 0)
        if depth == 0:
            return i
    return len(sql) - 1


def _operand_before(sql: str, end: int) -> str:
    """The expression a `::date` at `end` applies to: a name, or a call or bracket with what it wraps."""
    i = len(sql[:end].rstrip())
    start = i
    while True:
        if start and sql[start - 1] == ")":
            start = _opening(sql, start - 1)
        name = re.search(r"[\w.\"]*\s*$", sql[:start])
        word = name[0].strip().lower()
        start = name.start()
        if word not in ("filter", "over", "group"):
            return sql[start:i]
        start = len(sql[:start].rstrip())      # `max(x) filter (...)`: keep going to the aggregate itself


def _date_casts(sql: str) -> list[str]:
    """Every expression turned into a date: `x::date`, `cast(x as date)`, `date(x)`."""
    casts = [_operand_before(sql, m.start()) for m in re.finditer(r"::\s*date\b", sql, re.IGNORECASE)]
    for m in re.finditer(r"\b(cast|date)\s*\(", sql, re.IGNORECASE):
        inner = sql[m.end():_closing(sql, m.end() - 1)]
        if m[1].lower() == "date":
            casts.append(inner)
        elif as_date := re.search(r"\s+as\s+date\s*$", inner, re.IGNORECASE):
            casts.append(inner[:as_date.start()])
    return casts


def loose_casts(sql: str, time_names: set[str]) -> list[str]:
    bad = []
    for expression in _date_casts(_code(sql)):
        low = " ".join(expression.lower().split())
        is_time = re.search(_CLOCKS, low) or any(w.endswith("_at") or w in time_names for w in re.findall(r"\w+", low))
        if is_time and " at time zone " not in low:
            bad.append(low)
    return bad


def scan_sql(directory: Path, after: int = LAST_UNCHECKED) -> list[tuple[str, str]]:
    names = _time_names(directory)
    return [(path.name, expression) for path in sorted(directory.glob("*.sql")) if migration_number(path) > after
            for expression in loose_casts(path.read_text(), names)]


def test_the_sql_suite_runs_in_utc_as_ci_does():
    """A test that reads a day from a time passes or fails with the session's zone: a local run uses CI's (#665)."""
    assert re.search(r"^export PGTZ=UTC\b", (REPO / "supabase/tests/run_all.sh").read_text(), re.MULTILINE)


def test_no_migration_after_0061_takes_a_day_from_a_time_without_a_zone():
    bad = scan_sql(MIGRATIONS)
    assert not bad, f"say which zone: (x at time zone 'Asia/Kolkata')::date, not x::date: {bad}"


def test_the_sql_rule_finds_the_old_case_it_leaves_in_place():
    """The real migrations: `window_from` and `window_to` in `api.earnings_latest`, as 0029 wrote it and 0032 rewrote
    it. None of dev's 368 calls is affected (26 Dec 2026); the next migration to touch that view fixes it."""
    found = [(name[:14], expression) for name, expression in scan_sql(MIGRATIONS, after=0) if "filed_at" in expression]
    assert found == [(stamp, f"{f}(filed_at)") for stamp, f in (("20261104002900", "min"), ("20261104002900", "max"))] \
        + [(stamp, f"{f}(ec.filed_at)") for stamp, f in (("20261109003200", "min"), ("20261109003200", "max"))]


@pytest.mark.parametrize("sql", [
    "select filed_at::date from t",
    "select max(ec.filed_at)::date as window_to from t ec",
    "select max(filed_at) filter (where ok)::date from t",
    "select (published_at + interval '1 day')::date",
    "select date_trunc('day', occurs_at)::date",
    "select cast(e.fetched_at as date) from t e",
    "select date(created_at) from t",
    "select now()::date",
    "select current_timestamp::date",
    "select as_on::date from ipo.book",
    "create view v as select coalesce(a.filed_at, a.seen_at) ::\n date as d from a",
    "create function f() returns date language sql as $$ select p_at::date $$",
])
def test_the_sql_rule_refuses_a_planted_migration(sql, tmp_path):
    (tmp_path / "20261226006100_ipo_schema.sql").write_text("create table ipo.book (as_on timestamptz);")
    (tmp_path / "20261227006200_planted.sql").write_text(sql + ";")
    assert [name for name, _ in scan_sql(tmp_path)] == ["20261227006200_planted.sql"]


@pytest.mark.parametrize("sql", [
    "select (filed_at at time zone 'Asia/Kolkata')::date from t",
    "select cast(filed_at at time zone 'America/New_York' as date) from t",
    "select max(filed_at at time zone 'Asia/Kolkata')::date from t",
    "select null::date, period_end::date, date '2026-01-01', '2026-01-01'::date",
    "select (date_trunc('month', period_end) - interval '1 day')::date",
    "create table t (filed_at timestamptz, on_date date check (on_date > '2020-01-01'))",
    "-- filed_at::date would be refused\nselect 'filed_at::date' /* now()::date */",
])
def test_the_sql_rule_allows_a_stated_zone_or_a_plain_date(sql):
    assert loose_casts(sql, {"as_on"}) == []
