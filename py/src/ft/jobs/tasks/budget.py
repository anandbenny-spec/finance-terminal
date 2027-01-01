"""budget.papers: the Union Budget's headline figures and ministry net totals (ft/budget/reader.py) into
policy.budget_figure (migration 0072). Hand-run only: `refresh` on Budget day, and again until the four papers agree.
A past Budget is one `backfill` run per year: `--since 2025-02-01` reads 2025-26 from the site's archive folder.
Only a 1 February is taken, with no `--until`, so a mistyped date can't load another year. Every year shares this
task's alerts and checked time, so finish any backfill with a `refresh` of the latest Budget.

The Budget read is the one presented in this calendar year from February (Asia/Kolkata), and last year's before that.
A site still serving an earlier year's file means "not published yet": nothing is loaded and the run succeeds. A figure
the reader holds back is stored with no number, so it can't be shown; a line that has left the papers is marked gone.
A job can't delete, and the table's trigger keeps every old value. With the source switched off nothing is fetched.
"""
from __future__ import annotations

from dataclasses import astuple, dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from ft.budget import reader
from ft.budget.probe import PAPERS, which
from ft.jobs.due import Due
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register

SOURCE = "indiabudget"
INDIA = ZoneInfo("Asia/Kolkata")
ESTIMATES = ("BE", "RE")
HEADLINE = ("total_expenditure", "revenue_receipts", "net_tax_revenue", "non_tax_revenue", "capital_expenditure",
            "interest_payments", "fiscal_deficit", "revenue_deficit", "gross_market_borrowing", "net_market_borrowing")
PAPER_KEYS = {reader.GLANCE: "glance", reader.RECEIPTS: "receipts", reader.PROFILE: "profile",
              reader.DEMANDS: "ministries"}

UPSERT = """
insert into policy.budget_figure as f (budget_year, kind, line, estimate, fiscal_year, position, state, amount,
  share_of_gdp, paper, page, last_page, derived, held_reason, raw_file_id, task_run_id)
values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
on conflict (budget_year, line, estimate) do update set
  kind = excluded.kind, fiscal_year = excluded.fiscal_year, position = excluded.position, state = excluded.state,
  amount = excluded.amount, share_of_gdp = excluded.share_of_gdp, paper = excluded.paper, page = excluded.page,
  last_page = excluded.last_page, derived = excluded.derived, held_reason = excluded.held_reason,
  raw_file_id = excluded.raw_file_id, task_run_id = excluded.task_run_id
where (f.kind, f.fiscal_year, f.position, f.state, f.amount, f.share_of_gdp, f.paper, f.page, f.last_page, f.derived,
       f.held_reason, f.raw_file_id)
  is distinct from (excluded.kind, excluded.fiscal_year, excluded.position, excluded.state, excluded.amount,
       excluded.share_of_gdp, excluded.paper, excluded.page, excluded.last_page, excluded.derived,
       excluded.held_reason, excluded.raw_file_id)
"""

GONE = """
update policy.budget_figure set state = 'gone', amount = null, share_of_gdp = null, paper = null, page = null,
  last_page = null, derived = false, held_reason = 'no longer in the papers', raw_file_id = null, task_run_id = %s
 where budget_year = %s and state <> 'gone' and not (line || '|' || estimate = any(%s))
"""


def year_of(day: date) -> int:
    """The first calendar year of the latest Budget that can be out on `day`: a Budget is presented from February."""
    return day.year if day.month >= 2 else day.year - 1


def budget_year(now: datetime) -> int:
    """`year_of` today's date in India."""
    return year_of(now.astimezone(INDIA).date())


@dataclass(frozen=True)
class Row:
    """One policy.budget_figure row, in UPSERT's order after budget_year."""
    kind: str
    line: str
    estimate: str
    fiscal_year: str
    position: int
    state: str
    amount: Decimal | None = None
    share_of_gdp: Decimal | None = None
    paper: str | None = None
    page: int | None = None
    last_page: int | None = None
    derived: bool = False
    held_reason: str | None = None
    raw_file_id: int | None = None


def rows_of(read: reader.BudgetRead, year: int, files: dict[str, int]) -> list[Row]:
    """The rows one read stores: every figure that passed, and an empty row for each one held back. `files` maps a
    paper's key to the raw file it was read from."""
    years = {"BE": reader.fiscal_year(year), "RE": reader.fiscal_year(year - 1)}
    place = {("headline", line): i for i, line in enumerate(HEADLINE, 1)}
    place.update({("ministry", name): i for i, name in enumerate(read.listed, 1)})
    rows = [Row("headline", f.line, f.estimate, f.fiscal_year, place["headline", f.line], "ok", f.amount,
                f.share_of_gdp, f.paper, f.page, f.page, False, None, files[PAPER_KEYS[f.paper]])
            for f in read.figures]
    rows += [Row("ministry", m.ministry, m.estimate, m.fiscal_year, place["ministry", m.ministry], "ok", m.amount,
                 None, m.paper, m.page, m.last_page, m.derived, None, files[PAPER_KEYS[m.paper]])
             for m in read.ministries]
    for h in read.held:
        if h.name.endswith("_share_of_gdp"):
            continue                          # the figure itself is shown, only without its share
        kind = "headline" if h.name in HEADLINE else "ministry"
        rows.append(Row(kind, h.name, h.estimate, years[h.estimate], place[kind, h.name], "held", held_reason=h.reason))
    return rows


def expected_keys(read: reader.BudgetRead) -> set[tuple[str, str]]:
    return {(line, e) for line in (*HEADLINE, *read.listed) for e in ESTIMATES}


@dataclass
class Harvest:
    year: int
    read: reader.BudgetRead | None = None     # None: nothing to load
    files: dict[str, int] | None = None
    why: str = ""                             # why there is nothing to load


@register
class BudgetPapers(Task):
    key = "budget.papers"

    def due(self, db, workflow: str, now=None) -> Due:
        if workflow in ("daily", "weekly", "watch"):
            return Due(False, "the Budget analyzer is hand-run only (refresh), on Budget day")
        return super().due(db, workflow, now)

    def fetch(self, ctx: Context) -> Harvest:
        if ctx.since is not None and (ctx.until is not None or (ctx.since.month, ctx.since.day) != (2, 1)):
            raise reader.BudgetError("a past year is --since <its first year>-02-01, with no --until")
        latest = budget_year(ctx.now)
        year = latest if ctx.since is None else year_of(ctx.since)     # --since names one Budget, never a range
        if year > latest:
            raise reader.BudgetError("that Budget has not been presented yet")
        folder = which()[1] if year == latest else which(archive=reader.fiscal_year(year))[1]
        if ctx.fetcher.db.execute("select is_suppressed from core.source where key = %s", (SOURCE,)).fetchone()[0]:
            return Harvest(year, why="the source is switched off")
        bodies, files = {}, {}
        for key, _, path in PAPERS:
            got = ctx.fetcher.get(f"{folder}{path}", source=SOURCE, keep=lambda b: b.startswith(b"%PDF"))
            if got.raw_file_id is None:
                raise reader.BudgetError(f"{key}: the site did not answer with a PDF")
            files[key] = got.raw_file_id
            bodies[key] = got.body if got.body is not None else ctx.fetcher.read(got.raw_file_id)
        try:
            read = reader.read_pdfs(bodies, year)
        except reader.NotPublished:
            if year != latest:
                raise               # an archive folder holding an older year's papers is wrong, not early
            return Harvest(year, why="not published yet: the site still serves an earlier year's papers")
        return Harvest(year, read, files)

    def load(self, tx, h: Harvest, task_run_id) -> int:
        if h.read is None:
            return 0
        rows = rows_of(h.read, h.year, h.files)
        budget = h.read.fiscal_year
        changed = 0
        for r in rows:
            changed += tx.execute(UPSERT, (budget, *astuple(r), task_run_id)).rowcount
        changed += tx.execute(GONE, (task_run_id, budget, [f"{r.line}|{r.estimate}" for r in rows])).rowcount
        return changed

    def checks(self, tx, h: Harvest, task_run_id) -> list[Check]:
        # Details name lines and counts, never a figure.
        if h.read is None:
            return [Check("published", False, f"Budget {reader.fiscal_year(h.year)}: {h.why}", blocking=False)]
        stored = {(line, e): (state, amount) for line, e, state, amount in tx.execute(
            "select line, estimate, state, amount from policy.budget_figure where budget_year = %s and state <> 'gone'",
            (h.read.fiscal_year,)).fetchall()}
        read = {(f.line, f.estimate): f.amount for f in h.read.figures}
        read.update({(m.ministry, m.estimate): m.amount for m in h.read.ministries})
        wanted = expected_keys(h.read)
        wrong = {k for k, (state, amount) in stored.items() if (state == "ok") != (k in read) or amount != read.get(k)}
        held = sum(state == "held" for state, _ in stored.values())
        return [
            Check("published", True, f"Budget {h.read.fiscal_year}", blocking=False),
            Check("complete", set(stored) == wanted,
                  f"{len(wanted - set(stored))} lines missing, {len(set(stored) - wanted)} not in this read"),
            Check("stored", not wrong, f"{len(wrong)} stored figures differ from the read"),
            Check("held", not held, f"{held} figures held back", blocking=False),
        ]
