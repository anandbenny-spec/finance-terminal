"""equity.statements: every registered results XBRL filing parsed into `equity.financials` (Spec 02A §5.4; job 2A-09).
Database only: it reads the stored instances through the storage function (`ctx.fetcher.read`: every read checks the
object's hash) and fetches nothing.

A run parses the filings whose `parse_status` is `pending` (registered by `equity.filings`, 2A-07) or whose
`parser_version` is older than `ft.equity.statements.PARSER_VERSION` (re-parsing replaces that filing's rows), and any
whose stored profit is one `st.profit_misfiled` now holds (so that rule reaches the files parsed before it without
reading every file again). Each gets `parse_status` (`parsed` or `failed`), `parse_note` (what the parse did, or the failed check and why) and
`parser_version`. A filing that fails a check gets no rows: its figures are never stored (`ft/equity/statements.py`
lists the checks). Insurers file no face value: the newest stored EQUITY_L (from `equity.universe`) supplies it,
noted in the row's tags.

Checks, B blocking, W warning:
- (W) `filings_failed`: every filing that failed, named with its reason;
- (B) `failed_share`: no more than 5% of the run's filings failed;
- (B) `balance_sheet_lines`: every parsed balance sheet's cash, debt and advances agree with its filed lines, named
  apart from the column map (`statements.lines_off`);
- (B) `latest_quarters`: no universe company's latest quarter failed. A file that failed `ytd_only` isn't counted: it
  has no quarter column, so it isn't a quarter that failed (Anand, 31 Oct 2026, #114: Coal India's 30 Sep 2026 pair
  carries only the half-year; it still fails, and `filings_failed` names it);
- (B) `reference`: when the audit's reference file is here (`FT_EQUITY_REFERENCE`, or the fixtures checkout's
  `equity/audit/reference_values.csv`), X1's FY2026 figures for every reference filing that is registered equal the
  stored rows exactly (Spec 02A §5.4: blocking on the first backfill, then a test; the file lives in the private
  fixtures repo, so on the workflows' runners the check says it didn't run, and the test suite runs it);
- (W) `year_quarters`: each year's profit is its four quarters' sum, for the years this run parsed (or parsed a quarter
  of). A warning, because a merger or a restated quarter differs rightly; a name in it is a year to check;
- (W) `year_quarters_lines`: the same for revenue, pre-tax profit and tax, each named with its line (#675);
- (W) `scale`: a filing whose every figure is in the wrong unit (`wrong_scale`) was failed and its rows removed;
- (W) `parsed`: what the run parsed (filings, rows by period kind), always passing.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ft.equity import statements as st
from ft.equity import universe as u
from ft.equity.guard import equity_due
from ft.equity.metrics import years_apart
from ft.jobs.due import Due
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register

SHOWN = 12
FAILED_SHARE = Decimal("0.05")
YEAR_LINES = (("revenue", "revenue"), ("pbt", "pre-tax profit"), ("tax", "tax"))
REFERENCE_ENV = "FT_EQUITY_REFERENCE"
REFERENCE_DEFAULT = Path(__file__).resolve().parents[5] / "data" / "fixtures" / "equity" / "audit" / "reference_values.csv"


def _names(items: list[str]) -> str:
    return "; ".join(items[:SHOWN]) + (f"; and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


@dataclass
class Item:
    document_id: int
    entity_id: int
    slug: str
    filing: st.Filing
    parsed: st.Parsed | None = None
    error: st.StatementError | None = None


@dataclass
class Fetched:
    items: list[Item] = field(default_factory=list)
    face_values: str = ""                 # what supplied insurers' face values


def reference_path() -> Path | None:
    p = os.environ.get(REFERENCE_ENV)
    path = Path(p) if p else REFERENCE_DEFAULT
    return path if path.is_file() else None


def misfiled_profits(db) -> list[int]:
    """The parsed Indian filings with a stored profit the parser's rule holds. The SQL only narrows the rows; the rule
    itself is Python's, written once."""
    cols = ("pat", "pat_owners", "pat_nci", "eps_basic", "shares_outstanding")
    rows = db.execute(f"""select x.document_id, fl.format, {", ".join("x." + c for c in cols)}
                            from equity.financials x join equity.filing fl on fl.document_id = x.document_id
                            join core.entity e on e.id = fl.entity_id and e.market = 'IN'
                           where fl.parse_status = 'parsed' and x.period_kind <> 'instant' and x.pat is not null
                             and x.pat_owners is not null and x.pat <> x.pat_owners + coalesce(x.pat_nci, 0)""").fetchall()
    return sorted({r[0] for r in rows if st.profit_misfiled(r[1], dict(zip(cols, r[2:], strict=True)))})


SCALE = 20                    # revenue and paid-up capital both this many times off the company's own median


def wrong_scale(tx) -> list[tuple[int, str]]:
    """Parsed Indian filings whose figures are all in the wrong unit: revenue and paid-up capital are both at least 20
    times below (or above) the company's median for the basis and period kind. Such a file ties with itself, so only the
    company's other filings show it (29 Dec 2026: Trent's FY2022 consolidated file is 100 times too small, revenue ₹45 cr
    for ₹4,498 cr). Neither line alone is enough: revenue can jump and paid-up capital is often misfiled by itself."""
    return tx.execute(
        """with r as (
             select x.document_id, e.slug, x.entity_id, x.basis, x.period_kind, x.period_end, x.revenue, x.paid_up_capital
               from equity.financials x join core.entity e on e.id = x.entity_id and e.market = 'IN'
              where x.period_kind in ('quarter', 'year') and x.revenue > 0 and x.paid_up_capital > 0),
           m as (
             select entity_id, basis, period_kind, percentile_cont(0.5) within group (order by revenue) as revenue,
                    percentile_cont(0.5) within group (order by paid_up_capital) as capital
               from r group by entity_id, basis, period_kind having count(*) >= 3)
           select r.document_id, r.slug || ' ' || max(r.period_end) || ' ' || r.basis
             from r join m using (entity_id, basis, period_kind)
            where (r.revenue * %(n)s <= m.revenue and r.paid_up_capital * %(n)s <= m.capital)
               or (r.revenue >= m.revenue * %(n)s and r.paid_up_capital >= m.capital * %(n)s)
            group by r.document_id, r.slug, r.basis order by 2""", {"n": SCALE}).fetchall()


def year_differences(rows: list[tuple]) -> tuple[list[str], int]:
    """(slug, basis, year end, the year's figure, the figures of the quarters ending in it) -> the years whose figure
    isn't its four quarters' sum, and how many could be compared."""
    out, n = [], 0
    for slug, basis, end, year, quarters in rows:
        if year is None or len(quarters) != 4 or None in quarters:
            continue
        n += 1
        if years_apart(year, quarters):
            out.append(f"{slug} {end.isoformat()} {basis}")
    return out, n


@register
class EquityStatements(Task):
    key = "equity.statements"
    version = st.PARSER_VERSION            # filings parsed by an older version are parsed again
    requires = "equity.financials"         # the production guard's table (ft/equity/guard.py)

    def __init__(self):
        self.result: dict = {}
        self.wrong_scale: list[tuple[int, str]] = []

    def due(self, db, workflow: str, now=None) -> Due:
        return equity_due(db, self.key, workflow, super().due(db, workflow, now), requires=self.requires)

    # ------------------------------------------------------------------ fetch (no transaction; reads only)
    def fetch(self, ctx: Context) -> Fetched:
        f = ctx.fetcher
        rows = f.db.execute(
            """select fl.document_id, fl.entity_id, e.slug, d.external_key, fl.basis, fl.format, fl.period_end,
                      fl.fy_start, d.raw_file_id, c.isin
                 from equity.filing fl join core.document d on d.id = fl.document_id
                 join core.entity e on e.id = fl.entity_id and e.market = 'IN'
                 left join equity.company c on c.entity_id = fl.entity_id
                where fl.parse_status = 'pending' or fl.document_id = any(%s)
                   or (case when fl.parser_version ~ '^[0-9]+$' then fl.parser_version::int else 0 end) < %s
                order by e.slug, fl.period_end, fl.basis, d.external_key""",
            (misfiled_profits(f.db), self.version)).fetchall()
        out = Fetched()
        needs_face = any(r[5] in st.INSURERS for r in rows)
        faces, out.face_values = self._face_values(ctx) if needs_face else ({}, "")
        for doc_id, entity_id, slug, name, basis, fmt, period_end, fy_start, raw_id, isin in rows:
            item = Item(doc_id, entity_id, slug, st.Filing(name, basis, fmt, period_end, fy_start))
            if raw_id is None:
                item.error = st.StatementError("unreadable", "the document has no stored file")
            else:
                body = f.read(raw_id)               # a storage or hash error fails the task: nothing is marked
                try:
                    item.parsed = st.parse_filing(body, item.filing, face_value=faces.get(isin))
                except st.StatementError as e:
                    item.error = e
            out.items.append(item)
        return out

    def _face_values(self, ctx: Context) -> tuple[dict[str, Decimal], str]:
        """Face value by ISIN from the newest EQUITY_L the universe task stored (insurers file none)."""
        f = ctx.fetcher
        got = f.db.execute("""select id, fetched_at from core.raw_file where source_url = %s
                               order by fetched_at desc, id desc limit 1""", (u.EQUITY_L_URL,)).fetchone()
        if got is None:
            return {}, "no EQUITY_L is stored, so insurers have no face value"
        out: dict[str, Decimal] = {}
        for isin, row in u.parse_equity_l(f.read(got[0])).items():
            try:
                v = Decimal(row.face_value)
            except InvalidOperation:
                continue
            if v > 0:
                out[isin] = v
        return out, f"insurers' face value from EQUITY_L fetched {got[1].date().isoformat()}"

    # ------------------------------------------------------------------ load (one transaction)
    def load(self, tx, f: Fetched, task_run_id) -> int:
        cols = st.COLUMNS
        insert = (f"""insert into equity.financials (document_id, entity_id, basis, period_start, period_end,
                                                     period_kind, currency, {", ".join(cols)}, tags)
                      values (%s, %s, %s, %s, %s, %s, 'INR', {", ".join(["%s"] * len(cols))}, %s)""")
        n = 0
        for it in f.items:
            tx.execute("delete from equity.financials where document_id = %s", (it.document_id,))
            if it.parsed is not None:
                for r in it.parsed.rows:
                    tx.execute(insert, (it.document_id, it.entity_id, it.filing.basis, r.period_start, r.period_end,
                                        r.period_kind, *[r.values.get(c) for c in cols],
                                        json.dumps(r.tags, ensure_ascii=False)))
                    n += 1
                status, note = "parsed", f"v{self.version}: {it.parsed.note}"
            else:
                status, note = "failed", f"v{self.version}: {it.error}"
            tx.execute("""update equity.filing set parse_status = %s, parse_note = %s, parser_version = %s
                           where document_id = %s""", (status, note, str(self.version), it.document_id))
        self.wrong_scale = wrong_scale(tx)
        why = (f"v{self.version}: scale: revenue and paid-up capital are both at least {SCALE} times off the company's "
               "other filings, so every figure is in the wrong unit")
        for doc, _ in self.wrong_scale:
            n -= tx.execute("delete from equity.financials where document_id = %s", (doc,)).rowcount
            tx.execute("update equity.filing set parse_status = 'failed', parse_note = %s where document_id = %s",
                       (why, doc))
        return max(n, 0)

    # ------------------------------------------------------------------ checks
    def checks(self, tx, f: Fetched, task_run_id) -> list[Check]:
        items = f.items
        failed = [it for it in items if it.error is not None]
        named = [f"{it.slug} {it.filing.period_end.isoformat()} {it.filing.basis} ({it.filing.file_name}): {it.error}"
                 for it in failed]
        out = [Check("filings_failed", not failed, ("failed, so no rows: " + _names(named)) if failed
                     else "no filing failed", blocking=False)]
        share = Decimal(len(failed)) / len(items) if items else Decimal(0)
        out.append(Check("failed_share", share <= FAILED_SHARE,
                         f"{len(failed)} of {len(items)} filings failed ({share:.1%}; at most 5%)" if items
                         else "no filing to parse"))
        out.append(self._latest_quarters(tx, failed))
        off = [f"{it.slug} {it.filing.period_end.isoformat()} {it.filing.basis}: {', '.join(it.parsed.off)}"
               for it in items if it.parsed is not None and it.parsed.off]
        out.append(Check("balance_sheet_lines", not off, ("cash, debt or advances wrong: " + _names(off)) if off else
                         "every parsed balance sheet's cash, debt and advances agree with its filed lines"))
        out.append(self._reference(tx))
        out.append(self._year_quarters(tx, items))
        out.append(self._year_quarter_lines(tx, items))
        out.append(Check("scale", not self.wrong_scale, ("figures in the wrong unit, so no rows: "
                                                         + _names([x for _, x in self.wrong_scale]))
                         if self.wrong_scale else "no filing's figures are in the wrong unit", blocking=False))
        kinds: dict[str, int] = {}
        for it in items:
            for r in (it.parsed.rows if it.parsed else []):
                kinds[r.period_kind] = kinds.get(r.period_kind, 0) + 1
        self.result = {"filings": len(items), "parsed": len(items) - len(failed), "failed": len(failed),
                       "rows": kinds, "face_values": f.face_values}
        out.append(Check("parsed", True, f"{len(items) - len(failed)} of {len(items)} filings parsed; rows by period "
                                         "kind: " + (", ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "none")
                         + (f"; {f.face_values}" if f.face_values else ""), blocking=False))
        return out

    @staticmethod
    def _latest_quarters(tx, failed: list[Item]) -> Check:
        """A universe company's latest quarter (its newest period end with a registered filing) failed in this run. A
        `ytd_only` failure isn't counted (Anand, 31 Oct 2026, #114): the file has no quarter column, so the check, which
        exists to stop a parser fault from dropping a company's newest quarter, has no quarter to protect there. The
        failure is still named by `filings_failed`."""
        bad = []
        for it in failed:
            if it.error is not None and it.error.check == "ytd_only":
                continue
            latest = tx.execute("""select max(fl.period_end) from equity.filing fl
                                    where fl.entity_id = %s
                                      and exists (select 1 from equity.company c where c.entity_id = fl.entity_id)""",
                                (it.entity_id,)).fetchone()[0]
            if latest is not None and it.filing.period_end == latest:
                bad.append(f"{it.slug} {latest.isoformat()} {it.filing.basis} ({it.error})")
        return Check("latest_quarters", not bad, ("a company's latest quarter failed: " + _names(bad)) if bad
                     else "no company's latest quarter failed")

    @staticmethod
    def _year_rows(tx, items: list[Item], col: str) -> list[tuple]:
        """(slug, basis, year end, the year's `col`, the quarters' `col`) for the years this run parsed (or parsed a
        quarter of). `col` is a column name from this file, never input."""
        ids = [it.document_id for it in items]
        return tx.execute(
            f"""with latest as (
                 select distinct on (x.entity_id, x.basis, x.period_kind, x.period_end)
                        x.entity_id, e.slug, x.basis, x.period_kind, x.period_end, x.{col} as v, x.document_id
                   from equity.financials x join core.entity e on e.id = x.entity_id and e.market = 'IN'
                   join equity.filing fl on fl.document_id = x.document_id
                  where x.period_kind in ('year', 'quarter')
                  order by x.entity_id, x.basis, x.period_kind, x.period_end, fl.filed_at desc nulls last,
                           x.document_id desc)
               select y.slug, y.basis, y.period_end, y.v, array_agg(q.v)
                 from latest y join latest q on q.entity_id = y.entity_id and q.basis = y.basis
                  and q.period_kind = 'quarter' and q.period_end <= y.period_end
                  and q.period_end > y.period_end - interval '11 months'
                where y.period_kind = 'year'
                group by y.slug, y.basis, y.period_end, y.v, y.document_id
               having y.document_id = any(%s) or bool_or(q.document_id = any(%s))
                order by y.slug, y.period_end, y.basis""", (ids, ids)).fetchall()

    @classmethod
    def _year_quarters(cls, tx, items: list[Item]) -> Check:
        bad, n = year_differences(cls._year_rows(tx, items, "pat"))
        return Check("year_quarters", not bad, (f"{len(bad)} of {n} years' profit isn't its four quarters' sum: "
                                                + _names(bad)) if bad
                     else f"{n} years' profit equals its four quarters' sum", blocking=False)

    @classmethod
    def _year_quarter_lines(cls, tx, items: list[Item]) -> Check:
        """The same comparison for the other headline lines (#675), with the same allowance."""
        bad, compared = [], 0
        for col, label in YEAR_LINES:
            names, n = year_differences(cls._year_rows(tx, items, col))
            bad += [f"{name} {label}" for name in names]
            compared += n
        return Check("year_quarters_lines", not bad,
                     (f"{len(bad)} of {compared} years' figures aren't their four quarters' sum: " + _names(sorted(bad)))
                     if bad else f"{compared} years' revenue, pre-tax profit and tax equal their four quarters' sums",
                     blocking=False)

    @staticmethod
    def _reference(tx) -> Check:
        path = reference_path()
        if path is None:
            return Check("reference", True, "not run here: the reference file lives in the private fixtures repo "
                                            "(the test suite runs it)")
        refs = st.load_reference(path)
        names = sorted({r.file_name for r in refs})
        stored = tx.execute(
            """select d.external_key, c.nse_symbol, fl.basis, fl.parse_status, fl.parse_note, fl.document_id
                 from core.document d join equity.filing fl on fl.document_id = d.id
                 join equity.company c on c.entity_id = fl.entity_id
                where d.doc_type = 'results_xbrl' and d.external_key = any(%s)
                  and d.version_no = (select max(d2.version_no) from core.document d2
                                       where d2.source_id = d.source_id and d2.external_key = d.external_key)""",
            (names,)).fetchall()
        by = {(r[0], r[1], r[2]): r for r in stored}
        diffs, checked = [], 0
        for ref in refs:
            got = by.get((ref.file_name, ref.symbol, ref.basis))
            if got is None:
                continue                            # not registered here: nothing to compare
            checked += 1
            if got[3] != "parsed":
                diffs.append(f"{ref.symbol} {ref.basis} ({ref.file_name}): {got[3]}, {got[4]}")
                continue
            rows, tags = {}, {}
            for kind, tag, *vals in tx.execute(
                    f"""select period_kind, tags, {", ".join(st.REFERENCE_COLUMNS)} from equity.financials
                         where document_id = %s and period_end = %s""", (got[5], ref.period_end)).fetchall():
                rows[kind], tags[kind] = dict(zip(st.REFERENCE_COLUMNS, vals, strict=True)), tag or {}
            diffs += [f"{ref.symbol} {ref.basis} ({ref.file_name}) {d}"
                      for d in st.reference_differences(ref, rows, tags)]
        return Check("reference", not diffs, ("differs from X1's reference: " + _names(diffs)) if diffs
                     else f"{checked} reference filings equal X1's FY2026 figures exactly"
                          + ("" if checked else " (none of them is registered here)"))
