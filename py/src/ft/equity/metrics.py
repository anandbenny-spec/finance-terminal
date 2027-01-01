"""Derived metrics (Spec 02A §5.6; job 2A-11): each company's TTM figures, margins, returns, growth, banks' ratios and
market multiples from its stored statements, prices and corporate actions, as `equity.metric_value` rows. Pure: the
task (`ft/jobs/tasks/equity_metrics.py`) reads the rows and writes the values; nothing here touches the database.

Every value carries `inputs`: the `equity.financials` lines it used (document id, period, element, value), and the
prices and factors for the market figures. A value that can't be computed carries `held_reason` instead, a plain
sentence a visitor can read (no task names or internals, CLAUDE.md §4; no dates or figures, which the pages format);
a metric that doesn't apply starts its reason with `N/A: ` (the views turn that prefix into a state, 2A-17).

**Periods** (`metric_value.period_kind`): `quarter` and `year` from a filing's own quarter and full-year columns;
`ttm`, the latest four consecutive quarters on one basis (each as filed in its own filing; a revised filing replaces
the earlier one for its period); `instant`, a balance sheet; `market`, as of a price date. Cash flow is filed only for
half-years and years, so TTM cash flow is FY − the previous H1 + the current H1 at a half-year (and the FY at a year
end).

**Basis:** consolidated, except banks' ratios (standalone, as filed there). A period a company files no consolidated
statement for uses its standalone one, with `basis` stored (decided by Claude, standing delegation, on #117).

**Owners' figures where a filing has no line for them** (decided by Claude, standing delegation, 31 Oct 2026, #117:
the same quantity, not another line): on the standalone basis there are no non-controlling interests, so profit to
owners is the profit for the period and equity to owners is total equity; in the bank format, capital plus reserves
(the parser's total equity) is the owners' equity, with minority interest shown outside it. Each is noted in the
inputs. Anywhere else a missing line holds the value back.

**Debt** is borrowings only, labelled "excluding lease liabilities" (reworded 31 Dec 2026; Anand, 30 Oct 2026, on
#117: no results filing tags lease liabilities). EV-based figures are held back where the filed lease payments are
material against EBIT over the same period (`py/config/equity/metrics.yaml`).

**Lines a filing gets wrong are held, not shown** (decided by Claude, standing delegation, 31 Oct 2026, #117's dev
run; each only holds figures back): profit to owners when owners + NCI isn't the period's profit (`owners_disagree`);
total segment assets filed as zero or less; and the newest filing's share count when it disagrees more than twice
either way with both of the two filings before it, after the share actions between them, or carries a face value no
Indian share has (`_shares_agree`).

**A rights issue holds the share count** (Anand, 26 Dec 2026, on Grok's audit 1, finding 1, and the review of #667):
the new shares are allotted weeks after the ex-date, so the count, and the market cap, P/E, P/B, EV and the DCF built
on it, are held until it comes from a filing for a period ending at least 42 days after the ex-date, for Indian and US
companies alike (Bharti Airtel's 2021 filing for the quarter to three days after its ex-date still had the old count).
The new count is never estimated. A dividend paid before a rights issue holds the dividend yield too.

**An Indian share count needs a second source** (Anand, 26 Dec 2026, #674): the shareholding filing's total, or the count
the filing's own profit and EPS imply. One of them within 15% is enough; when none that can be compared agrees, the count
is held (`_sources_agree`). The checks above compare a filing only with the same company's other filings, so the same
mistake filed twice could pass them. US companies are left out (`ft/equity/us_metrics.py` says why).

**Two share counts for an Indian company** (Anand, 26 Dec 2026, #672 section 1; #679). Results filings leave out the shares
an employee trust holds (Mahindra & Mahindra's is 10.1% short), and their EPS leaves them out too. So:
- market cap, P/B and the EV figures use every share issued: the newest shareholding filing's total (`_full_count`);
- P/E, `shares_today`, the DCF, the betas and implied ROE stay on the results filing's count. Market cap and P/B carry that
  basis in their inputs as `on_results_count`, which `on_results_count()` reads for the last three.
The shareholding filing counts a partly paid share as a whole one, so its total is held where that can't be ruled out
(`_partly_paid`). A company with no usable shareholding filing keeps the results count for both, named by a warning.
"""
from __future__ import annotations

import calendar
import functools
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import yaml

from ft.equity import statements as st

CONFIG = Path(__file__).resolve().parents[3] / "config" / "equity"
PLACES = Decimal("1e-12")          # ratios and multiples are stored to 12 places; money and shares as computed
ZERO = Decimal(0)
LEASE_LABEL = "excluding lease liabilities"
SHARE_KINDS = ("split", "bonus", "consolidation")
BREAK_KINDS = ("demerger", "merger")
TTM_SUMS = ("revenue", "pat_owners", "ebit_derived", "nii")      # TTM values that are sums of their quarters
NON_OPERATING = {"lender": "N/A: not meaningful for a lender", "insurer": "N/A: not meaningful for an insurer"}
# the metrics Brief §6.3 and the card mark not meaningful for lenders and insurers
OPERATING_ONLY = ("ebit_derived", "ebit_margin", "invested_capital", "sales_to_capital", "roic", "debt",
                  "cash_and_investments", "debt_to_equity", "fcf", "ev", "ev_ebit_ttm", "ev_sales_ttm")
# cash conversion (Brief §8 ideas row 6): cash from operations against profit, for operating companies only. A lending
# arm's loans run through operating cash flow, so it means nothing for lenders, insurers or `mixed` groups.
CASH_KEYS = ("cash_conversion", "cash_conversion_5y", "cfo_5y", "pat_5y", "cfo_addback", "cfo_addback_5y",
             "cfo_remainder", "cfo_remainder_5y", "receivables_change", "inventories_change")
CASH_YEARS = 5
LENDING_REASON = "N/A: not meaningful where lending is part of the business"
FORMAT_NAMES = {"ind_as": "Ind AS", "bank": "Bank", "nbfc": "NBFC", "insurer_life": "Life insurer",
                "insurer_general": "General insurer"}
LINES = {
    "revenue": "revenue from operations", "pat_owners": "profit attributable to owners", "pat": "profit for the period",
    "pbt_before_exceptional": "profit before exceptional items and tax", "finance_cost": "finance costs",
    "other_income": "other income", "share_of_associates": "the share of profit of associates", "tax": "tax expense",
    "pbt": "profit before tax", "total_equity": "total equity", "equity_owners": "equity attributable to owners",
    "borrowings_current": "current borrowings", "borrowings_noncurrent": "non-current borrowings",
    "borrowings_total": "borrowings", "investments_total": "investments",
    "cash": "cash and cash equivalents", "bank_balances_other": "other bank balances",
    "current_investments": "current investments", "noncurrent_investments": "non-current investments",
    "nci": "non-controlling interests", "cfo": "cash flow from operations", "capex": "capital expenditure",
    "interest_earned": "interest earned", "interest_expended": "interest expended", "roa_filed": "return on assets",
    "segment_assets_total": "total segment assets", "gnpa_ratio": "the gross NPA ratio",
    "nnpa_ratio": "the net NPA ratio", "cet1_ratio": "the CET1 ratio", "at1_ratio": "the additional tier 1 ratio",
    "shares_outstanding": "shares outstanding", "dna": "depreciation and amortisation",
    "trade_receivables": "trade receivables", "inventories": "inventories",
}
# lines a balance sheet that has them all omits when there is nothing to report: taken as none, noted
ABSENT_IS_NONE = frozenset({"share_of_associates", "bank_balances_other", "current_investments",
                            "noncurrent_investments", "investments_total", "nci"})


# ---------------------------------------------------------------------------------------- inputs
@dataclass(frozen=True)
class Fin:
    """One `equity.financials` row with its filing's format and dissemination time."""
    document_id: int
    basis: str
    kind: str                      # quarter | half_year | nine_months | year | instant
    start: date | None
    end: date
    values: dict
    tags: dict
    format: str
    filed_at: datetime | None = None

    @property
    def order(self) -> tuple:
        """Latest filed last (a revised filing replaces the earlier one for its period)."""
        return (self.filed_at is not None, self.filed_at.timestamp() if self.filed_at else 0.0, self.document_id)


@dataclass(frozen=True)
class Company:
    entity_id: int
    slug: str
    family: str                    # operating | lender | insurer | mixed
    fy_end_month: int = 3


@dataclass(frozen=True)
class Price:
    trade_date: date
    close: Decimal
    adj_close: Decimal | None      # null while an earlier action is held (equity.price_adjusted)
    traded_value: Decimal | None


@dataclass(frozen=True)
class Action:
    """A corporate action (not withdrawn) with its factor, if it has one."""
    slug: str
    kind: str
    ex_date: date
    dps: Decimal | None = None
    factor: Decimal | None = None
    status: str | None = None      # applied | held | None (no factor row)


@dataclass(frozen=True)
class Holding:
    """One `equity.shareholding` row: the shares the company told the exchange it has, at a date."""
    document_id: int
    as_of: date
    total: Decimal
    filed_at: datetime | None = None

    @property
    def order(self) -> tuple:
        """Latest filed last, as `ft/equity/shareholding.py` tells readers to pick a revised pattern."""
        return (self.filed_at is not None, self.filed_at.timestamp() if self.filed_at else 0.0, self.document_id)


@dataclass(frozen=True)
class Break:
    """A structural break: a demerger or merger in the record, or a curated row (structural_breaks.yaml)."""
    kind: str
    effective: date
    source: str                    # the event slug, or the curated row's announcement
    curated: bool = False


@dataclass(frozen=True)
class Lease:
    """A filing's lease payments over its year to date (None: the filing doesn't tag them; `unreadable`: the stored
    file couldn't be read again, so the check can't be made)."""
    value: Decimal | None
    element: str | None = None
    unreadable: bool = False


@dataclass
class Data:
    company: Company
    fins: list[Fin]
    prices: list[Price] = field(default_factory=list)          # ascending by date
    actions: list[Action] = field(default_factory=list)
    breaks: list[Break] = field(default_factory=list)
    leases: dict[int, Lease] = field(default_factory=dict)       # document id -> its lease payments
    holdings: list[Holding] = field(default_factory=list)        # the shareholding filings' totals (India)


@dataclass(frozen=True)
class Rules:
    lease_threshold: Decimal       # lease payments ÷ EBIT at or above this hold EV-based figures back

    @classmethod
    def load(cls, path: Path | None = None) -> Rules:
        raw = yaml.safe_load((path or CONFIG / "metrics.yaml").read_text("utf-8"))
        t = raw.get("lease_materiality", {}) if isinstance(raw, dict) else {}
        if not isinstance(t, dict) or "threshold" not in t or not str(t.get("reason") or "").strip():
            raise ValueError("metrics.yaml: lease_materiality needs a threshold and its reason")
        v = Decimal(str(t["threshold"]))
        if not 0 < v < 1:
            raise ValueError(f"metrics.yaml: lease_materiality.threshold {v} isn't a fraction between 0 and 1")
        return cls(v)


@dataclass(frozen=True)
class Value:
    key: str
    basis: str                     # consolidated | standalone | none
    period_kind: str               # quarter | year | ttm | instant | market
    period_end: date
    value: Decimal | None
    held: str | None
    inputs: dict


def load_breaks(path: Path | None = None) -> dict[str, list[Break]]:
    """The curated structural breaks by company slug. Every row names its evidence; a malformed row fails the run."""
    p = path or CONFIG / "structural_breaks.yaml"
    raw = yaml.safe_load(p.read_text("utf-8")) or {}
    rows = raw.get("breaks") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        raise TypeError(f"{p.name}: a top-level `breaks` list is required")
    out: dict[str, list[Break]] = {}
    for i, r in enumerate(rows):
        need = ("company", "kind", "effective", "announcement", "announced", "link")
        if not isinstance(r, dict) or any(not str(r.get(k) or "").strip() for k in need):
            raise ValueError(f"{p.name} breaks[{i}]: needs {', '.join(need)}")
        if r["kind"] not in BREAK_KINDS:
            raise ValueError(f"{p.name} breaks[{i}]: kind is {', '.join(BREAK_KINDS)}")
        eff = r["effective"] if isinstance(r["effective"], date) else date.fromisoformat(str(r["effective"]))
        out.setdefault(str(r["company"]), []).append(
            Break(r["kind"], eff, f"{r['announcement']} ({r['announced']}; {r['link']})", curated=True))
    return out


@functools.cache
def load_new_footing(path: Path | None = None) -> dict[str, tuple[date, ...]]:
    """The curated `new_footing` rows of structural_breaks.yaml by company slug: the first quarter end that leaves out
    (or takes in) the business a mid-year change moved. A malformed row fails the run."""
    p = path or CONFIG / "structural_breaks.yaml"
    out: dict[str, tuple[date, ...]] = {}
    for i, r in enumerate((yaml.safe_load(p.read_text("utf-8")) or {}).get("new_footing") or []):
        if not all(str(r.get(k) or "").strip() for k in ("company", "first_quarter_end", "evidence")):
            raise ValueError(f"{p.name} new_footing[{i}]: needs company, first_quarter_end and evidence")
        end = date.fromisoformat(str(r["first_quarter_end"]))
        if end != month_end(end):
            raise ValueError(f"{p.name} new_footing[{i}]: {end} isn't a month end, which the metrics' periods are")
        out[str(r["company"])] = (*out.get(str(r["company"]), ()), end)
    return out


# ---------------------------------------------------------------------------------------- periods and lines
def month_end(d: date, months: int = 0) -> date:
    """The month end `months` after d's month."""
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, calendar.monthrange(y, m + 1)[1])


def year_before(d: date) -> date:
    return d.replace(year=d.year - 1) if not (d.month == 2 and d.day == 29) else date(d.year - 1, 2, 28)


class Held(Exception):
    """A value that can't be computed; `reason` is the visitor's sentence."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Book:
    """A company's financials rows, the latest filed for each basis, period kind and period end."""

    def __init__(self, fins: list[Fin], new_from: list[date] | tuple = ()):
        self.new_from = list(new_from)         # the curated first quarter ends on a new footing (`load_new_footing`)
        self.rows: dict[tuple[str, str, date], Fin] = {}
        for f in fins:
            k = (f.basis, f.kind, f.end)
            if k not in self.rows or f.order > self.rows[k].order:
                self.rows[k] = f

    def get(self, basis: str, kind: str, end: date) -> Fin | None:
        return self.rows.get((basis, kind, end))

    def represented(self, basis: str, col: str, share: Decimal) -> list[date]:
        """The year ends whose `col` isn't the sum of the four quarters filed in that year: the company re-presented
        figures inside it (#675's three: Tata Motors PV after its demerger, Coal India moving levies into revenue, Adani
        Ports after absorbing a subsidiary), so its early quarters and everything before them are on the old footing."""
        out = []
        for _, _, end in sorted(k for k in self.rows if k[0] == basis and k[1] == "year"):
            year = self.rows[(basis, "year", end)].values.get(col)
            qs = [self.get(basis, "quarter", month_end(end, -3 * i)) for i in range(4)]
            parts = [None if q is None else q.values.get(col) for q in qs]
            if year is not None and None not in parts and years_apart(year, parts, share):
                out.append(end)
        return out

    def ends(self, kind: str, *, where=None) -> list[date]:
        return sorted({e for (_, k, e), f in self.rows.items() if k == kind and (where is None or where(f))})

    def basis_at(self, kind: str, end: date, *, where=None) -> str | None:
        """consolidated where the company filed it for the period, else standalone (stored as the value's basis)."""
        for b in ("consolidated", "standalone"):
            f = self.get(b, kind, end)
            if f is not None and (where is None or where(f)):
                return b
        return None


YTD_QUARTERS = {"half_year": 2, "nine_months": 3}


def unrecorded_changes(book: Book) -> list[tuple[str, str, date]]:
    """(basis, kind, end) of each half-year or nine-month revenue that isn't the sum of its quarters as filed, where
    no `new_footing` row covers that financial year (the follow-up to #751). Such a gap means the company recast earlier
    quarters inside the year, so the year's end is the wrong place to divide old from new: Merck's June 2021 quarter and
    Shriram Finance's December 2022 one were published against the old business. A year already filed that equals its
    four quarters wasn't re-presented and isn't named; one not yet filed is, so the change is seen as it arrives."""
    def apart(basis: str, kind: str, end: date, quarters: int) -> bool | None:
        total = book.get(basis, kind, end)
        parts = [book.get(basis, "quarter", month_end(end, -3 * i)) for i in range(quarters)]
        values = [None if r is None else r.values.get("revenue") for r in (total, *parts)]
        return None if None in values else years_apart(values[0], values[1:], GROWTH_SHARE)

    out = []
    for basis, kind, end in sorted(book.rows):
        n = YTD_QUARTERS.get(kind)
        if n is None or not apart(basis, kind, end, n):
            continue
        year_end = month_end(end, 12 - 3 * n)
        recorded = any(month_end(year_end, -12) < d <= year_end for d in book.new_from)
        if not recorded and apart(basis, "year", year_end, 4) is not False:
            out.append((basis, kind, end))
    return out


def carries(fmt: str, col: str) -> bool:
    """Whether the format's element map has a line for the column (the parser can fill it)."""
    sec = st.section(fmt)
    return any(col in sec.get(part, {}) for part in ("duration", "cash_flow", "instant", "ratios")) \
        or col in ("paid_up_capital", "face_value", "shares_outstanding")


YEAR_FLOOR = Decimal(10_000_000)          # ₹1 cr, or 2% of the year's figure if larger
YEAR_SHARE = Decimal("0.02")
GROWTH_SHARE = Decimal("0.01")            # tighter for year-on-year growth: HUL's and ITC's demergers are under 2%, and move
                                          # growth by points while barely moving a sum of revenue


def years_apart(year: Decimal, quarters: list[Decimal], share: Decimal = YEAR_SHARE) -> bool:
    """A year's figure isn't its four quarters' sum (also `equity.statements`' `year_quarters` warnings)."""
    return abs(sum(quarters) - year) > max(YEAR_FLOOR, abs(year) * share)


def _mixes(book: Book, year_end: date, rows: list[Fin]) -> bool:
    """Whether `rows` hold both footings of the change that the year to `year_end` reveals. Where the record names the
    first quarter on the new footing inside that year (a mid-year demerger or spin-off), earlier period ends are old and
    that one onwards new. A filing date can't say: 3M's March 2024 quarter was filed after its spin-off and still
    includes the business, Tata Motors PV's September 2025 one was filed after its demerger and doesn't. With nothing
    recorded (Coal India moved levies into revenue at the year end), the year's own end divides them."""
    cut = next((d for d in book.new_from if month_end(year_end, -12) < d <= year_end), year_end)
    return len({r.end < cut for r in rows}) > 1


def same_footing(c: Calc, book: Book, basis: str, rows: list[Fin], *cols: str,
                 share: Decimal = YEAR_SHARE) -> None:
    """Hold a figure that sets `rows`' periods side by side (a sum, a growth rate) when they straddle a change that
    made a year's `cols` differ from its four quarters."""
    for col in cols:
        for end in book.represented(basis, col, share):
            if _mixes(book, end, rows):
                c.extra["represented_year"] = {"period_end": end.isoformat(), "line": col}
                raise Held(f"The quarters of the year to {end:%B %Y} don't add up to that year's {LINES.get(col, col)}, "
                           "so figures before and after the change aren't comparable.")


class Calc:
    """One value's computation: every line it reads is recorded as an input; a line not filed raises Held."""

    def __init__(self):
        self.lines: dict[tuple, dict] = {}
        self.extra: dict = {}

    def take(self, f: Fin, col: str) -> Decimal:
        if col == "pat_owners" and owners_disagree(f):
            for line in ("pat", "pat_owners", "pat_nci"):
                if f.values.get(line) is not None:
                    self._record(f, line, f.values[line], f.tags.get(line) or line)
            raise Held(OWNERS_HELD)
        got = owners_line(f, col)
        if got is None and col in ABSENT_IS_NONE:
            got = ZERO, "not filed: taken as none"
        if got is None and str(f.tags.get(col) or "").startswith("held: "):
            raise Held(PROFIT_HELD)
        if got is None:
            if not carries(f.format, col) and col not in ("pat_owners", "equity_owners"):
                raise Held(f"N/A: {FORMAT_NAMES.get(f.format, f.format)} filings don't report {LINES.get(col, col)}.")
            raise Held(f"The filing doesn't report {LINES.get(col, col)}.")
        v, element = got
        self._record(f, col, v, element)
        return v

    def _record(self, f: Fin, col: str, v: Decimal, element: str) -> None:
        row = self.lines.setdefault((f.document_id, f.kind, f.end), {
            "document_id": f.document_id, "basis": f.basis, "period_kind": f.kind, "period_end": f.end.isoformat(),
            "lines": {}})
        row["lines"][col] = {"value": str(v), "element": element}

    def inputs(self, **more) -> dict:
        out = {"financials": list(self.lines.values()), **self.extra, **more}
        return {k: v for k, v in out.items() if v not in (None, [], {})}


PROFIT_HELD = "The filing's profit for the period doesn't agree with its owners' share and earnings per share."
OWNERS_IDENTITY = ("ind_as", "nbfc")     # formats whose profit for the period is the owners' share plus the NCI's
OWNERS_TOLERANCE = (Decimal(1_000_000), Decimal("0.005"))      # ₹10 lakh, or 0.5% of the profit if larger
OWNERS_HELD = "The filing's profit attributable to owners doesn't agree with its profit for the period."


def owners_disagree(f: Fin) -> bool:
    """Profit to owners + NCI ≠ profit for the period beyond rounding: one of the lines is misfiled, and the file can't
    say which, so profit to owners is held (31 Oct 2026, #117's dev run: Nestlé India files 0 for owners and NCI
    every period; Adani Ports' FY2026 owners ₹914.83 cr against a profit of ₹12,782.03 cr; Tech Mahindra's Dec 2025
    quarter ₹199 cr against ₹1,119 cr). Banks' consolidated profit comes before minority interest and associates, so
    the identity isn't theirs; a row filing no owners' line isn't checked (the standalone rule then applies)."""
    v = f.values
    if f.format not in OWNERS_IDENTITY or v.get("pat_owners") is None or v.get("pat") is None:
        return False
    tol = max(OWNERS_TOLERANCE[0], abs(v["pat"]) * OWNERS_TOLERANCE[1])
    return abs(v["pat_owners"] + (v.get("pat_nci") or ZERO) - v["pat"]) > tol


def owners_line(f: Fin, col: str) -> tuple[Decimal, str] | None:
    v = f.values.get(col)
    if v is not None:
        return v, f.tags.get(col) or col
    if col == "pat_owners" and f.basis == "standalone" and f.values.get("pat") is not None:
        return f.values["pat"], f"{f.tags.get('pat') or 'pat'} (standalone: no non-controlling interests)"
    if col == "equity_owners" and f.values.get("total_equity") is not None:
        why = ("standalone: no non-controlling interests" if f.basis == "standalone" else
               "bank format: capital and reserves; minority interest is shown outside them" if f.format == "bank"
               else None)
        if why:
            return f.values["total_equity"], f"{f.tags.get('total_equity') or 'total_equity'} ({why})"
    return None


def ratio(a: Decimal, b: Decimal) -> Decimal:
    return (a / b).quantize(PLACES)


# ---------------------------------------------------------------------------------------- one company
class Out:
    def __init__(self):
        self.values: dict[tuple, Value] = {}

    def put(self, key: str, basis: str, kind: str, end: date, fn) -> Decimal | None:
        """Run fn(calc) -> value; a Held becomes the held reason. Returns the value (None if held)."""
        c = Calc()
        try:
            v = fn(c)
        except Held as h:
            self.values[(key, basis, kind, end)] = Value(key, basis, kind, end, None, h.reason, c.inputs())
            return None
        self.values[(key, basis, kind, end)] = Value(key, basis, kind, end, v, None, c.inputs())
        return v

    def na(self, key: str, basis: str, kind: str, end: date, reason: str) -> None:
        """A held value with no inputs: N/A for the company's family, or a reason found before any line was read."""
        self.values[(key, basis, kind, end)] = Value(key, basis, kind, end, None, reason, {})

    def held(self, key: str, basis: str, kind: str, end: date) -> str | None:
        return self.values[(key, basis, kind, end)].held


def lends(family: str, formats) -> bool:
    """A `mixed` company whose balance sheet is filed in the finance-company (NBFC) format."""
    return family == "mixed" and "nbfc" in formats


def compute(d: Data, rules: Rules) -> list[Value]:
    """Every metric of one company, sorted by key, period kind, period end and basis."""
    out = Out()
    book = Book(d.fins, load_new_footing().get(d.company.slug, ()))
    na = NON_OPERATING.get(d.company.family)
    # A group that files a finance company's balance sheet (Bajaj Finserv): its borrowings fund loans and its
    # investments include insurers', so no figure that adds debt to equity or nets investments against it is computed.
    # Debt and debt to equity stay: they are the filed lines.
    lending = LENDING_REASON if lends(d.company.family, (f.format for f in d.fins)) else None
    _flows(out, book, na)
    _years(out, book, d, na, lending)
    _instants(out, book, na, lending)
    _banks(out, book)
    _market(out, book, d, rules, na, lending)
    return sorted(out.values.values(), key=lambda v: (v.key, v.period_kind, v.period_end, v.basis))


def _ebit(c: Calc, f: Fin) -> Decimal:
    return (c.take(f, "pbt_before_exceptional") + c.take(f, "finance_cost") - c.take(f, "other_income")
            - c.take(f, "share_of_associates"))


def _nii(c: Calc, f: Fin) -> Decimal:
    return c.take(f, "interest_earned") - c.take(f, "interest_expended")


def _sum(c: Calc, rows: list[Fin], fn, name: str) -> Decimal:
    """fn over the rows (one row, or a TTM's four quarters), summed; a TTM records each quarter's part."""
    parts = [fn(c, f) for f in rows]
    if len(rows) > 1:
        c.extra.setdefault("quarters", {})[name] = [
            {"document_id": f.document_id, "period_end": f.end.isoformat(), "value": str(p)}
            for f, p in zip(rows, parts, strict=True)]
    return sum(parts, ZERO)


def _col(col: str):
    return lambda c, f: c.take(f, col)


def ttm(book: Book, end: date, *, where=None) -> tuple[str, list[Fin]]:
    """The four consecutive quarters ending at `end` on one basis (the end's own basis), or Held."""
    basis = book.basis_at("quarter", end, where=where)
    if basis is None:
        raise Held("No quarter is filed for this period.")
    qs = [book.get(basis, "quarter", month_end(end, -3 * i)) for i in range(3, -1, -1)]
    if any(q is None or (where is not None and not where(q)) for q in qs):
        raise Held("Fewer than four consecutive quarters are filed on one basis.")
    return basis, qs


TTM_FOOTING = {"revenue": ("revenue",), "ebit_derived": ("pbt",), "ebit_margin": ("revenue", "pbt"),
               "net_margin": ("revenue",)}      # the TTM figures a re-presented line holds, and the lines that show it


def _flow_metrics(out: Out, book: Book, kind: str, end: date, basis: str, rows: list[Fin] | None, held: str | None,
                  na: str | None) -> None:
    """ebit_derived, ebit_margin, net_margin and effective_tax for one period (and revenue, pat_owners for TTM)."""
    def run(key, fn):
        if na and key in OPERATING_ONLY:
            out.na(key, basis, kind, end, na)
            return
        if held:
            out.na(key, basis, kind, end, held)
            return
        def value(c):
            if kind == "ttm":
                same_footing(c, book, basis, rows, *TTM_FOOTING.get(key, ()))
            return fn(c, rows)
        out.put(key, basis, kind, end, value)

    def margin(num):
        def f(c, rows):
            rev = _sum(c, rows, _col("revenue"), "revenue")
            top = num(c, rows)
            if rev <= 0:
                raise Held("Revenue is zero or negative.")
            return ratio(top, rev)
        return f

    def tax(c, rows):
        t, p = _sum(c, rows, _col("tax"), "tax"), _sum(c, rows, _col("pbt"), "pbt")
        if p <= 0:
            raise Held("Profit before tax is zero or negative.")
        return ratio(t, p)

    if kind == "ttm":
        run("revenue", lambda c, rows: _sum(c, rows, _col("revenue"), "revenue"))
        run("pat_owners", lambda c, rows: _sum(c, rows, _col("pat_owners"), "pat_owners"))
    run("ebit_derived", lambda c, rows: _sum(c, rows, _ebit, "ebit_derived"))
    run("ebit_margin", margin(lambda c, rows: _sum(c, rows, _ebit, "ebit_derived")))
    run("net_margin", margin(lambda c, rows: _sum(c, rows, _col("pat_owners"), "pat_owners")))
    run("effective_tax", tax)


def _flows(out: Out, book: Book, na: str | None) -> None:
    for kind in ("quarter", "year"):
        for end in book.ends(kind):
            basis = book.basis_at(kind, end)
            _flow_metrics(out, book, kind, end, basis, [book.get(basis, kind, end)], None, na)
    for end in book.ends("quarter"):
        try:
            basis, rows = ttm(book, end)
            _flow_metrics(out, book, "ttm", end, basis, rows, None, na)
        except Held as h:
            _flow_metrics(out, book, "ttm", end, book.basis_at("quarter", end), None, h.reason, na)


def _growth(out: Out, book: Book, key: str, col: str, kind: str, end: date) -> None:
    basis = book.basis_at(kind, end)
    cur = book.get(basis, kind, end)

    def fn(c):
        earlier = book.get(basis, kind, month_end(end, -12))
        if earlier is None:
            raise Held("The same period a year earlier isn't filed on the same basis.")
        if col == "revenue":
            same_footing(c, book, basis, [earlier, cur], col, share=GROWTH_SHARE)
        now, then = c.take(cur, col), c.take(earlier, col)
        if then <= 0:
            raise Held("The figure a year earlier isn't positive.")
        return ratio(now, then) - 1
    out.put(key, basis, kind, end, fn)


def _years(out: Out, book: Book, d: Data, na: str | None, lending: str | None) -> None:
    for kind in ("quarter", "year"):
        for end in book.ends(kind):
            _growth(out, book, "revenue_yoy", "revenue", kind, end)
            _growth(out, book, "pat_owners_yoy", "pat_owners", kind, end)
    breaks = sorted(d.breaks, key=lambda b: b.effective)
    for end in book.ends("year"):
        basis = book.basis_at("year", end)
        fy = book.get(basis, "year", end)
        opening = month_end(end, -12)
        args = (book, basis, fy)
        for n, key in ((3, "revenue_cagr_3y"), (5, "revenue_cagr_5y")):
            out.put(key, basis, "year", end, lambda c, n=n, a=args: _cagr(c, *a, n, breaks))
        out.put("roe", basis, "year", end, lambda c, a=args, o=opening: _roe(c, *a, o))
        for key, fn in (("sales_to_capital", _sales_to_capital), ("roic", _roic)):
            if na or lending:
                out.na(key, basis, "year", end, na or lending)
            else:
                out.put(key, basis, "year", end, lambda c, fn=fn, a=args, o=opening: fn(c, *a, o))
    _fcf(out, book, na)
    _cash(out, book, na or (LENDING_REASON if d.company.family == "mixed" else None), breaks)


def _cagr(c: Calc, book: Book, basis: str, fy: Fin, n: int, breaks: list[Break]) -> Decimal:
    base_end = month_end(fy.end, -12 * n)
    start = month_end(base_end, -12) + timedelta(days=1)          # the first day of the base year
    inside = [b for b in breaks if start < b.effective <= fy.end]
    if inside:
        c.extra["structural_breaks"] = [{"kind": b.kind, "effective": b.effective.isoformat(), "source": b.source,
                                         "curated": b.curated} for b in inside]
        kinds = sorted({b.kind for b in inside})
        raise Held(f"The window spans a {' and a '.join(kinds)}, so its years aren't comparable.")
    base = book.get(basis, "year", base_end)
    if base is None:
        raise Held("The window lacks filed financial-year figures.")
    same_footing(c, book, basis, [base, fy], "revenue")
    a, b = c.take(fy, "revenue"), c.take(base, "revenue")
    if a <= 0 or b <= 0:
        raise Held("Revenue isn't positive at both ends of the window.")
    return ((a / b) ** (Decimal(1) / n) - 1).quantize(PLACES)


def _instant(book: Book, basis: str, end: date, what: str) -> Fin:
    f = book.get(basis, "instant", end)
    if f is None or not _has_balance_sheet(f):
        raise Held(f"The balance sheet at the {what} of the year isn't filed on the same basis.")
    return f


def _has_balance_sheet(f: Fin) -> bool:
    return any(f.values.get(k) is not None for k in ("total_assets", "total_equity", "equity_owners"))


def _roe(c: Calc, book: Book, basis: str, fy: Fin, opening: date) -> Decimal:
    pat = c.take(fy, "pat_owners")
    eq0 = c.take(_instant(book, basis, opening, "start"), "equity_owners")
    eq1 = c.take(_instant(book, basis, fy.end, "end"), "equity_owners")
    avg = (eq0 + eq1) / 2
    if avg <= 0:
        raise Held("Average equity to owners is zero or negative.")
    return ratio(pat, avg)


# the debt columns: the current and non-current lines, or the one total where the filing splits neither
BORROWINGS = ("borrowings_current", "borrowings_noncurrent", "borrowings_total")


def _debt(c: Calc, f: Fin) -> Decimal:
    has = [k for k in BORROWINGS if f.values.get(k) is not None]
    if not has:
        raise Held("No borrowings line was read from this balance sheet, so debt isn't shown.")
    c.extra["label"] = LEASE_LABEL
    return sum((c.take(f, k) for k in has), ZERO)


def _cash_inv(c: Calc, f: Fin) -> Decimal:
    out = (c.take(f, "cash") + c.take(f, "bank_balances_other") + c.take(f, "current_investments")
           + c.take(f, "noncurrent_investments"))
    # investments filed with no current/non-current split (an NBFC's balance sheet): the two above are then absent
    return out + (c.take(f, "investments_total") if f.values.get("investments_total") is not None else ZERO)


def _invested(c: Calc, f: Fin) -> Decimal:
    return c.take(f, "total_equity") + _debt(c, f) - _cash_inv(c, f)


def _opening_ic(c: Calc, book: Book, basis: str, opening: date) -> Decimal:
    ic = _invested(c, _instant(book, basis, opening, "start"))
    if ic <= 0:
        raise Held("Opening invested capital is zero or negative.")
    return ic


def _sales_to_capital(c: Calc, book: Book, basis: str, fy: Fin, opening: date) -> Decimal:
    rev = c.take(fy, "revenue")
    return ratio(rev, _opening_ic(c, book, basis, opening))


def _roic(c: Calc, book: Book, basis: str, fy: Fin, opening: date) -> Decimal:
    ebit, tax, pbt = _ebit(c, fy), c.take(fy, "tax"), c.take(fy, "pbt")
    if pbt <= 0:
        raise Held("Profit before tax is zero or negative, so the tax rate isn't defined.")
    return ratio(ebit * (1 - tax / pbt), _opening_ic(c, book, basis, opening))


def _fcf_of(c: Calc, f: Fin) -> Decimal:
    return c.take(f, "cfo") - c.take(f, "capex")


def _fcf(out: Out, book: Book, na: str | None) -> None:
    """fcf for each FY, and TTM at each half-year (FY − previous H1 + current H1) and year end (the FY)."""
    for end in book.ends("year"):
        basis = book.basis_at("year", end)
        fy = book.get(basis, "year", end)
        for kind in ("year", "ttm"):
            if na:
                out.na("fcf", basis, kind, end, na)
            else:
                out.put("fcf", basis, kind, end, lambda c, fy=fy: _fcf_of(c, fy))
    for end in book.ends("half_year"):
        basis = book.basis_at("half_year", end)
        if na:
            out.na("fcf", basis, "ttm", end, na)
            continue

        def fn(c, basis=basis, end=end):
            h1 = book.get(basis, "half_year", end)
            fy = book.get(basis, "year", month_end(end, -6))
            h0 = book.get(basis, "half_year", month_end(end, -12))
            if fy is None or h0 is None:
                raise Held("The previous year's and half-year's cash flows aren't both filed on the same basis.")
            return _fcf_of(c, fy) - _fcf_of(c, h0) + _fcf_of(c, h1)
        out.put("fcf", basis, "ttm", end, fn)


def _addback(c: Calc, f: Fin) -> Decimal:
    return c.take(f, "dna") + c.take(f, "finance_cost")


def _remainder(c: Calc, f: Fin) -> Decimal:
    return c.take(f, "cfo") - c.take(f, "pat") - _addback(c, f)


def _window(book: Book, basis: str, end: date) -> list[Fin]:
    rows = [book.get(basis, "year", month_end(end, -12 * i)) for i in range(CASH_YEARS - 1, -1, -1)]
    if any(r is None for r in rows):
        raise Held("The five financial years aren't all filed on one basis.")
    return rows


def _over_profit(cfo: Decimal, pat: Decimal) -> Decimal:
    if pat <= 0:
        raise Held("Profit is zero or negative, so a ratio to it means nothing.")
    return ratio(cfo, pat)


def _change(c: Calc, book: Book, basis: str, end: date, col: str) -> Decimal:
    """The rise in a balance-sheet line over the financial year (a rise is positive)."""
    now = c.take(_instant(book, basis, end, "end"), col)
    return now - c.take(_instant(book, basis, month_end(end, -12), "start"), col)


def _unbroken(c: Calc, breaks: list[Break], end: date, years: int) -> None:
    """A demerger or merger inside the window holds the figure: its gain sits in profit with no cash behind it, and the
    years on either side don't compare (the rule `_cagr` applies)."""
    start = month_end(end, -12 * years) + timedelta(days=1)
    inside = [b for b in breaks if start <= b.effective <= end]
    if inside:
        c.extra["structural_breaks"] = [{"kind": b.kind, "effective": b.effective.isoformat(), "source": b.source,
                                         "curated": b.curated} for b in inside]
        kinds = sorted({b.kind for b in inside})
        span = "The financial year has" if years == 1 else "The five years span"
        raise Held(f"{span} a {' and a '.join(kinds)}, so profit and cash don't compare.")


def _cash(out: Out, book: Book, na: str | None, breaks: list[Break]) -> None:
    for end in book.ends("year"):
        basis = book.basis_at("year", end)
        fy = book.get(basis, "year", end)
        if na:
            for key in CASH_KEYS:
                out.na(key, basis, "year", end, na)
            continue
        def year(c, f, e=end):
            _unbroken(c, breaks, e, 1)
            return f(c)

        out.put("cash_conversion", basis, "year", end,
                lambda c, f=fy: year(c, lambda c: _over_profit(c.take(f, "cfo"), c.take(f, "pat"))))
        out.put("cfo_addback", basis, "year", end, lambda c, f=fy: _addback(c, f))
        out.put("cfo_remainder", basis, "year", end, lambda c, f=fy: year(c, lambda c: _remainder(c, f)))
        for key, col in (("receivables_change", "trade_receivables"), ("inventories_change", "inventories")):
            out.put(key, basis, "year", end, lambda c, b=basis, e=end, col=col: _change(c, book, b, e, col))

        def total(c, fn, name, b=basis, e=end):
            _unbroken(c, breaks, e, CASH_YEARS)
            return _sum(c, _window(book, b, e), fn, name)

        out.put("cfo_5y", basis, "year", end, lambda c: total(c, _col("cfo"), "cfo_5y"))
        out.put("pat_5y", basis, "year", end, lambda c: total(c, _col("pat"), "pat_5y"))
        out.put("cfo_addback_5y", basis, "year", end, lambda c: total(c, _addback, "cfo_addback_5y"))
        out.put("cfo_remainder_5y", basis, "year", end, lambda c: total(c, _remainder, "cfo_remainder_5y"))
        out.put("cash_conversion_5y", basis, "year", end,
                lambda c: _over_profit(total(c, _col("cfo"), "cfo"), total(c, _col("pat"), "pat")))


def _instants(out: Out, book: Book, na: str | None, lending: str | None) -> None:
    for end in book.ends("instant", where=_has_balance_sheet):
        basis = book.basis_at("instant", end, where=_has_balance_sheet)
        f = book.get(basis, "instant", end)
        if na:
            for key in ("debt", "cash_and_investments", "invested_capital", "debt_to_equity"):
                out.na(key, basis, "instant", end, na)
            continue
        out.put("debt", basis, "instant", end, lambda c, f=f: _debt(c, f))
        out.put("cash_and_investments", basis, "instant", end, lambda c, f=f: _cash_inv(c, f))
        if lending:
            out.na("invested_capital", basis, "instant", end, lending)
        else:
            out.put("invested_capital", basis, "instant", end, lambda c, f=f: _invested(c, f))

        def de(c, f=f):
            eq = c.take(f, "total_equity")
            if eq <= 0:
                raise Held("Total equity is zero or negative.")
            return ratio(_debt(c, f), eq)
        out.put("debt_to_equity", basis, "instant", end, de)


# ---------------------------------------------------------------------------------------- banks (standalone)
ROA_QUARTERLY = (Decimal("0.8"), Decimal("1.3"))
ROA_ANNUALISED = (Decimal("3.2"), Decimal("5.2"))
SEGMENT_OVER_TOTAL = Decimal("0.005")   # segment assets more than 0.5% above total assets aren't net of eliminations


def _is_bank(f: Fin) -> bool:
    return f.basis == "standalone" and f.format == "bank"


def _banks(out: Out, book: Book) -> None:
    sb = "standalone"
    for end in book.ends("quarter", where=_is_bank):
        q = book.get(sb, "quarter", end)
        out.put("nii", sb, "quarter", end, lambda c, q=q: _nii(c, q))
        out.put("roa", sb, "quarter", end, lambda c, q=q: _roa(c, book, q))
        out.put("nim_proxy", sb, "quarter", end, lambda c, q=q: _nim(c, book, q))
        for key, col in (("gnpa", "gnpa_ratio"), ("nnpa", "nnpa_ratio"), ("cet1", "cet1_ratio")):
            out.put(key, sb, "quarter", end, lambda c, q=q, col=col: c.take(q, col))
        out.put("tier1", sb, "quarter", end, lambda c, q=q: c.take(q, "cet1_ratio") + c.take(q, "at1_ratio"))
        try:
            _, rows = ttm(book, end, where=_is_bank)
            out.put("nii", sb, "ttm", end, lambda c, rows=rows: _sum(c, rows, _nii, "nii"))
        except Held as h:
            out.na("nii", sb, "ttm", end, h.reason)       # a reason found before any line was read
    for end in book.ends("year", where=_is_bank):
        y = book.get(sb, "year", end)
        out.put("nii", sb, "year", end, lambda c, y=y: _nii(c, y))


def _segment_assets(c: Calc, book: Book, end: date) -> Decimal:
    """A quarter end's total segment assets. Zero or less is held like a missing figure (31 Oct 2026, #117's dev run:
    ICICI Bank files 0 for Sep 2020 to Dec 2022, and averaged with Mar 2023's figure it doubled that NIM proxy)."""
    f = book.get("standalone", "instant", end)
    if f is None or f.values.get("segment_assets_total") is None:
        raise Held("Total segment assets aren't filed for the quarter end.")
    sa = c.take(f, "segment_assets_total")
    if sa <= 0:
        raise Held("Total segment assets are filed as zero or less for the quarter end.")
    total = f.values.get("total_assets")         # filed at half-year ends only
    if total is not None and total > 0 and sa - total > total * SEGMENT_OVER_TOTAL:
        c.take(f, "total_assets")                 # recorded as an input of the held value
        raise Held("Total segment assets are filed above the bank's total assets for the quarter end.")
    return sa


def roa_scale(r: Decimal) -> str | None:
    if ROA_QUARTERLY[0] <= r <= ROA_QUARTERLY[1]:
        return "quarterly"
    if ROA_ANNUALISED[0] <= r <= ROA_ANNUALISED[1]:
        return "annualised"
    return None


def _roa(c: Calc, book: Book, q: Fin) -> Decimal:
    """Brief §6.3: r = filed ROA ÷ (quarter PAT ÷ quarter-end total segment assets) decides the filing's scale."""
    filed, pat = c.take(q, "roa_filed"), c.take(q, "pat")
    sa = _segment_assets(c, book, q.end)
    if pat == 0:
        raise Held("The filed return on assets' scale can't be decided.")
    r = (filed / (pat / sa)).quantize(Decimal("0.0001"))
    scale = roa_scale(r)
    c.extra["scale"] = {"ratio": str(r), "class": scale or "unclear"}
    if scale is None:
        raise Held("The filed return on assets' scale can't be decided.")
    return filed * 4 if scale == "quarterly" else filed


def _nim(c: Calc, book: Book, q: Fin) -> Decimal:
    nii = _nii(c, q)
    avg = (_segment_assets(c, book, month_end(q.end, -3)) + _segment_assets(c, book, q.end)) / 2
    if avg <= 0:
        raise Held("Total segment assets aren't positive.")
    return ratio(nii * 4, avg)


# ---------------------------------------------------------------------------------------- market
def _factor_span(d: Data, after: date, upto: date, held: str) -> tuple[Decimal, list[dict]]:
    """The product of the split, bonus and consolidation factors with ex-dates in (after, upto]; Held(held) if one of
    them isn't applied (held for review, or no factor stored)."""
    prod, used = Decimal(1), []
    for a in sorted(d.actions, key=lambda a: (a.ex_date, a.slug)):
        if a.kind not in SHARE_KINDS or not (after < a.ex_date <= upto):
            continue
        if a.status != "applied" or a.factor is None:
            raise Held(held)
        prod *= a.factor
        used.append({"event": a.slug, "kind": a.kind, "ex_date": a.ex_date.isoformat(), "factor": str(a.factor)})
    return prod, used


RIGHTS_ALLOTMENT_DAYS = 42        # a filed count is used only for a period ending at least this long after a rights ex-date
RIGHTS_HELD = "A rights issue changed the share count, and no filing is yet sure to report the new one."
RIGHTS_DIVIDEND_HELD = ("A rights issue since a dividend changed what one share is worth, so its amount per share today "
                        "isn't known.")


def _rights_since(d: Data, after: date, upto: date) -> list[Action]:
    """Rights issues with ex-dates in [after, upto]."""
    return [a for a in d.actions if a.kind == "rights" and after <= a.ex_date <= upto]


def _no_rights_since(c: Calc, d: Data, f: Fin, t: date) -> None:
    """Hold the share count filed for `f`'s period unless that period ends at least RIGHTS_ALLOTMENT_DAYS after every
    rights ex-date up to `t`: until then the filing may carry the count from before the new shares were allotted
    (Grok's audit 1, finding 1, 25 Dec 2026). The count is never estimated."""
    found = _rights_since(d, f.end - timedelta(days=RIGHTS_ALLOTMENT_DAYS - 1), t)
    if found:
        c.extra["rights_since_filing"] = [{"event": a.slug, "ex_date": a.ex_date.isoformat()} for a in found]
        raise Held(RIGHTS_HELD)


SHARES_BAND = (Decimal("0.5"), Decimal(2))       # newest filed shares ÷ an earlier filing's, after the share actions
SHARES_HELD = "The latest filing's share count doesn't agree with the company's earlier filings."
# The rupee face values listed Indian shares carry. All but 26 of dev's 6,146 filed rows carry 1, 2, 5 or 10, and those 26
# are misfiled (159.87, 216, 994.11, 15,86,949: 26 Dec 2026). A real one that isn't here is held, never guessed.
FACE_VALUES = frozenset(map(Decimal, (1, 2, 5, 10, 100)))


def _misfiled_face(f: Fin) -> bool:
    """The filing's own share count (paid-up capital ÷ face value) can't be right: its face value isn't one a share
    carries. US cover pages have no face value and are never misfiled in this sense."""
    face = f.values.get("face_value")
    return face is not None and face not in FACE_VALUES


def _shares_agree(c: Calc, d: Data, rows: list[Fin], f: Fin) -> None:
    """The newest filing's shares against the two period ends before it (each its best row: consolidated, then the
    quarter's), scaled by the applied split, bonus and consolidation factors between them. Agreement with either, within
    SHARES_BAND, passes; disagreement with both holds them (31 Oct 2026, #117's dev run: Bharti Airtel's and Bajaj
    Finserv's Jun 2026 filings carry face values of 15,86,949 and 159.87, so 19,662 and 62,551 shares). An earlier
    filing with a share action under review between the two isn't comparable; with none comparable there is nothing
    to check. What was compared goes in the value's inputs (`shares_check`).

    An earlier filing with a face value no share carries is passed over, so any number of them in a row can't vouch for
    each other, and a newest one that no filing vouches for is held: Bajaj Finserv's Sep 2026 filing (face value 160.02)
    agreed with Jun 2026's (159.87), and the site showed a market cap of ₹12 cr (26 Dec 2026)."""
    def rank(g: Fin) -> tuple:
        return g.basis == "consolidated", g.kind == "quarter", g.order

    earlier: dict[date, Fin] = {}
    for g in rows:
        if g.end < f.end and not _misfiled_face(g) and (g.end not in earlier or rank(g) > rank(earlier[g.end])):
            earlier[g.end] = g
    tried = []
    for end in sorted(earlier, reverse=True)[:2]:
        g = earlier[end]
        span = [a for a in d.actions if a.kind in SHARE_KINDS and end < a.ex_date <= f.end]
        if any(a.status != "applied" or a.factor is None for a in span):
            continue                                     # an action under review between them: not comparable
        prod = Decimal(1)
        for a in span:
            prod *= a.factor
        r = (f.values["shares_outstanding"] * prod / g.values["shares_outstanding"]).quantize(Decimal("0.0001"))
        tried.append({"document_id": g.document_id, "period_end": end.isoformat(),
                      "shares": str(g.values["shares_outstanding"]), "factors": str(prod), "ratio": str(r)})
        if SHARES_BAND[0] <= r <= SHARES_BAND[1]:
            c.extra["shares_check"] = {"agrees_with": tried[-1]}
            return
    if tried or _misfiled_face(f):
        c.extra["shares_check"] = {"disagrees_with": tried}
        raise Held(SHARES_HELD)


SOURCE_GAP = Decimal("0.15")       # a source agrees when the filed count is within 15% of its count (#674)
EPS_LEAST = Decimal("0.10")        # EPS is filed to the paisa, so below this its rounding alone moves the count over 5%
HOLDING_DAYS = 100                 # a shareholding filing is compared at most about one quarter from the period end
SOURCES_HELD = {
    ("eps", "shareholding"): "The latest filing's share count agrees with neither the company's shareholding filing nor "
                             "the filing's own earnings per share.",
    ("shareholding",): "The latest filing's share count doesn't agree with the company's shareholding filing.",
    ("eps",): "The latest filing's share count doesn't agree with the filing's own earnings per share.",
}


def _within(filed: Decimal, other: Decimal) -> bool:
    return abs(filed / other - 1) <= SOURCE_GAP


def _eps_source(f: Fin, count: Decimal | None = None) -> dict | None:
    """The count the filing's own row implies: profit to owners ÷ basic EPS (the period's weighted average). Where that
    profit line is missing or contradicts the profit for the period (`owners_disagree`), either line can still confirm
    the count, but neither can refute it: the profit is what's wrong (BSE and Nestlé India, #674). None when EPS tells
    nothing: a line missing or zero, or an EPS too small for its rounding. `count` is the count to confirm, on the period
    end's basis, when it isn't the filing's own."""
    n, eps, owners = count or f.values["shares_outstanding"], f.values.get("eps_basic"), owners_line(f, "pat_owners")
    if eps is None or abs(eps) < EPS_LEAST:
        return None
    sure = owners is not None and not owners_disagree(f)
    for profit in (owners[0] if owners else None, None if sure else f.values.get("pat")):
        if profit and (sure or _within(n, profit / eps)):
            return {"document_id": f.document_id, "period_end": f.end.isoformat(), "profit": str(profit),
                    "eps": str(eps), "shares": profit / eps}
    return None


def _holding_source(d: Data, f: Fin, t: date) -> dict | None:
    """The shareholding filing's total nearest the period end (that date's latest filed), on the basis of the period
    end: the applied split, bonus and consolidation factors between the two dates scale it. One across a rights issue, a
    merger or a share action under review isn't comparable, and the next nearest is tried."""
    best: dict[date, Holding] = {}
    for h in d.holdings:
        if h.total > 0 and h.as_of <= t and abs((h.as_of - f.end).days) <= HOLDING_DAYS and \
                (h.as_of not in best or h.order > best[h.as_of].order):
            best[h.as_of] = h
    for h in sorted(best.values(), key=lambda h: (abs((h.as_of - f.end).days), h.as_of)):
        lo, hi = min(h.as_of, f.end), max(h.as_of, f.end)
        if any(lo < a.ex_date <= hi and a.kind in ("rights", "merger") for a in d.actions) or \
                any(lo < b.effective <= hi and b.kind == "merger" for b in d.breaks):
            continue
        try:
            prod, _ = _factor_span(d, lo, hi, "")
        except Held:
            continue
        return {"document_id": h.document_id, "as_of": h.as_of.isoformat(), "filed": str(h.total), "factors": str(prod),
                "shares": h.total / prod if h.as_of <= f.end else h.total * prod}
    return None


def _sources_agree(c: Calc, d: Data, f: Fin, t: date) -> None:
    """The filed count against two sources that don't come from its paid-up capital and face value: the shareholding
    filing and the filing's EPS. One within SOURCE_GAP is enough; if none that can be compared agrees, the count is held.
    With neither to compare it is used as before and marked `unchecked` (the task's `shares_unchecked` warning counts
    these). Bajaj Finserv's Jun and Sep 2026 filings are why (#223, #671): the second repeated the first's mistake, so the
    company's own filings agreed (#674). Both are needed: a count filed on the basis of a split just after the period end
    agrees only with EPS, and one beside a misfiled profit only with the shareholding filing."""
    sources = {k: v for k, v in (("eps", _eps_source(f)), ("shareholding", _holding_source(d, f, t))) if v is not None}
    if not sources:
        c.extra["shares_sources"] = {"status": "unchecked"}
        return
    agree = []
    for name, s in sources.items():
        r = f.values["shares_outstanding"] / s["shares"]
        if _within(f.values["shares_outstanding"], s["shares"]):
            agree.append(name)
        s.update(shares=str(s["shares"].quantize(Decimal(1))), ratio=str(r.quantize(Decimal("0.0001"))))
    c.extra["shares_sources"] = {"status": "agrees" if agree else "disagrees", "agrees_with": agree, **sources}
    if not agree:
        raise Held(SOURCES_HELD[tuple(sources)])


FULL_HELD = "The shareholding filing's share count agrees with neither the latest results filing nor its earnings per share."
FULL_LABEL = "share count from the shareholding filing for "      # read by web/lib/equity/screener.ts
PARTLY_PAID_GAP = Decimal("0.01")  # after a rights issue, a larger gap at the period end may be partly paid shares
PARTLY_PAID_HELD = ("Some shares from a rights issue may be only partly paid, so the full share count can't be multiplied by "
                    "the price of a fully paid share.")


def _partly_paid(c: Calc, d: Data, f: Fin, t: date) -> None:
    """The shareholding filing counts a partly paid share as a whole one; paid-up capital counts only the part paid. After
    any rights issue on record, hold the full count while the two are over PARTLY_PAID_GAP apart at the results filing's
    period end, or can't be compared. On dev: Adani Enterprises 5.4% at Dec 2025, Bharti Airtel 5% from 2021 to Dec 2025,
    Grasim 2.4% in 2024, each closing once the calls were paid."""
    if not any(a.kind == "rights" and a.ex_date <= t for a in d.actions):
        return
    near = _holding_source(d, f, t)
    gap = abs(f.values["shares_outstanding"] / near["shares"] - 1) if near else None
    c.extra["partly_paid_check"] = {"gap": str(gap.quantize(Decimal("0.0001"))) if near else None,
                                    "as_of": near["as_of"] if near else None}
    if gap is None or gap > PARTLY_PAID_GAP:
        raise Held(PARTLY_PAID_HELD)


COUNTS_GAP = Decimal("0.01")       # the two filings' counts of the same shares are within this: 0.155% at most on dev
BEHIND_HELD = "New shares were issued around the date of the shareholding filing, so its share count may be out of date."
COUNTED_HELD = ("The shareholding filing may already count a bonus, split or consolidation, so its share count can't be "
                "adjusted for it.")


def _on_one_basis(d: Data, h: Holding, f: Fin, n: Decimal, results: Decimal) -> None:
    """SOURCE_GAP leaves room for a trust's shares, which only ever make the shareholding count the larger one, so a
    smaller fault fits inside it (review of #710). Two shapes give it away, both counts on today's basis:
    - the results count is the larger, and the shareholding filing isn't dated after it, or a share action falls between
      the two: a merger or an issue came after the pattern, or the pattern on an ex-date is still on the old basis. A
      later pattern may be smaller with no action: a buyback;
      A merger on record between them is held outright;
    - the filed total, not adjusted for the actions since its date, already is the results count: it carries them."""
    if any(h.as_of < a.ex_date <= f.end and a.kind == "merger" for a in d.actions) or \
            any(h.as_of < b.effective <= f.end and b.kind == "merger" for b in d.breaks):
        raise Held(BEHIND_HELD)                                 # whatever the counts say: a trust's shares can hide the gap
    if not _within(results, n):
        return                                                  # a misfiled results count says nothing (EPS agreed)
    between = any(a.kind in SHARE_KINDS and f.end < a.ex_date <= h.as_of for a in d.actions)
    if (h.as_of <= f.end or between) and results > n * (1 + COUNTS_GAP):
        raise Held(BEHIND_HELD)
    if abs(n / h.total - 1) > COUNTS_GAP and abs(h.total / results - 1) <= COUNTS_GAP:
        raise Held(COUNTED_HELD)


def _full_count(c: Calc, d: Data, f: Fin, t: date) -> Decimal | None:
    """Every share issued, today: the newest shareholding filing's total at or before `t`, after the share actions since
    its date. The results filing's count or the one its EPS implies must agree within SOURCE_GAP, both brought to today's
    basis; the holds for a rights issue and for an action under review apply. None: no shareholding filing dated within
    HOLDING_DAYS before the results filing's period end, or later."""
    usable = [h for h in d.holdings if h.total > 0 and f.end - timedelta(days=HOLDING_DAYS) <= h.as_of <= t]
    if not usable:
        return None
    h = max(usable, key=lambda h: (h.as_of, h.order))
    c.extra["shares_source"] = {"kind": "shareholding", "document_id": h.document_id, "as_of": h.as_of.isoformat(),
                                "filed": str(h.total)}
    _no_rights_since(c, d, f, t)
    review = "A corporate action since the last filing is under review."
    since_f, _ = _factor_span(d, f.end, t, review)
    since_h, used = _factor_span(d, h.as_of, t, review)
    c.extra["shares_source"]["factors"] = used
    n = h.total / since_h
    eps = _eps_source(f, n * since_f)
    others = {"results": f.values["shares_outstanding"] / since_f, **({"eps": eps["shares"] / since_f} if eps else {})}
    agree = [k for k, v in others.items() if _within(v, n)]
    c.extra["shares_source"].update(agrees_with=agree, ratios={
        k: str((v / n).quantize(Decimal("0.0001"))) for k, v in others.items()})
    if not agree:
        raise Held(FULL_HELD)
    _on_one_basis(d, h, f, n, others["results"])
    _partly_paid(c, d, f, t)
    c.extra["label"] = FULL_LABEL + h.as_of.isoformat()    # the screener's note: the page formats the date
    return n.quantize(Decimal(1))


def on_results_count(row: tuple) -> tuple:
    """A stored (value, held reason, inputs) of `market_cap` or `pb` on the results filing's share count: what the DCF,
    the betas and implied ROE use (#679). A row without that basis (US companies, older rows) already is on it."""
    inputs = row[2]
    alt = (inputs or {}).get("on_results_count")
    if alt is None:
        return row
    return Decimal(alt["value"]) if alt.get("value") is not None else None, alt.get("held"), inputs


def _latest(book: Book, kind: str, upto: date, *, where=None) -> date | None:
    ends = [e for e in book.ends(kind, where=where) if e <= upto]
    return ends[-1] if ends else None


def _market(out: Out, book: Book, d: Data, rules: Rules, na: str | None, lending: str | None) -> None:
    if not d.prices:
        return
    p = d.prices[-1]
    t = p.trade_date
    price = {"trade_date": t.isoformat(), "close": str(p.close)}
    M = "market"

    rows = [f for f in book.rows.values() if f.end <= t and f.values.get("shares_outstanding")]
    newest = max(rows, key=lambda f: (f.end, f.basis == "consolidated", f.kind == "quarter", f.order), default=None)

    def shares(c):
        """The newest filing's shares (its quarter row first) ÷ the share actions since its period end."""
        f = newest
        if f is None:
            raise Held("No filing reports shares outstanding.")
        filed = c.take(f, "shares_outstanding")
        _shares_agree(c, d, rows, f)
        _no_rights_since(c, d, f, t)
        prod, used = _factor_span(d, f.end, t, "A corporate action since the last filing is under review.")
        c.extra["factors"] = used
        _sources_agree(c, d, f, t)                  # last, so a count held above keeps its own reason
        return (filed / prod).quantize(Decimal(1))

    n_shares = out.put("shares_today", "none", M, t, shares)
    sh_held = out.held("shares_today", "none", M, t)

    # the market cap on the results filing's count: P/E's, and what the DCF, the betas and implied ROE read
    results_cap = None if n_shares is None else p.close * n_shares

    def on_results(value, held):
        return {"value": str(value)} if held is None else {"held": held}

    full = None

    def mcap(c):
        nonlocal full
        full = None if newest is None else _full_count(c, d, newest, t)
        if full is None:                            # no usable shareholding filing: the results filing's count
            if n_shares is None:
                raise Held(sh_held)
            full = n_shares
            c.extra["shares_source"] = {"kind": "results"}
        c.extra["shares_today"] = str(full)
        return p.close * full

    def mcap_with_both(c):
        if newest is not None:
            c.extra["on_results_count"] = on_results(results_cap, sh_held)
        try:
            v = mcap(c)
        except Held:
            if n_shares is not None:                # the DCF still reads the close beside the results count's figure
                c.extra["price"] = price
            raise
        c.extra["price"] = price
        return v

    cap = out.put("market_cap", "none", M, t, mcap_with_both)
    cap_held = out.held("market_cap", "none", M, t)

    # the last four quarters: those ending at the newest quarter filed (on any basis) up to the price date
    q_end = _latest(book, "quarter", t)
    tt_basis, tt_rows, tt_held = "consolidated", None, "No quarter is filed."
    if q_end is not None:
        try:
            tt_basis, tt_rows = ttm(book, q_end)
            tt_held = None
        except Held as h:
            tt_basis, tt_held = book.basis_at("quarter", q_end) or "consolidated", h.reason
    bs_end = _latest(book, "instant", t, where=_has_balance_sheet)
    bs_basis = book.basis_at("instant", bs_end, where=_has_balance_sheet) if bs_end else "consolidated"
    bs = book.get(bs_basis, "instant", bs_end) if bs_end else None

    def need_cap(c):
        if cap is None:
            raise Held(cap_held)
        c.extra["market_cap"] = {"value": str(cap), **price, "shares_today": str(full)}

    def need_ttm():
        if tt_rows is None:
            raise Held(tt_held)
        return tt_rows

    def need_bs():
        if bs is None:
            raise Held("No balance sheet is filed.")
        return bs

    def pe(c):                                      # on the results count, as EPS is: neither counts a trust's shares
        if results_cap is None:
            raise Held(sh_held)
        c.extra["market_cap"] = {"value": str(results_cap), **price, "shares_today": str(n_shares)}
        pat = _sum(c, need_ttm(), _col("pat_owners"), "pat_owners")
        if pat <= 0:
            raise Held("Loss-making: profit to owners over the last four quarters isn't positive.")
        return ratio(results_cap, pat)
    out.put("pe_ttm", tt_basis, M, t, pe)

    def pb(c):
        try:
            eq = Calc().take(need_bs(), "equity_owners")
            if eq <= 0:
                raise Held("Equity to owners is zero or negative.")
        except Held as h:
            c.extra["on_results_count"] = on_results(None, sh_held or h.reason)
        else:
            c.extra["on_results_count"] = on_results(ratio(results_cap, eq) if results_cap is not None else None, sh_held)
        need_cap(c)
        eq = c.take(need_bs(), "equity_owners")
        if eq <= 0:
            raise Held("Equity to owners is zero or negative.")
        return ratio(cap, eq)
    out.put("pb", bs_basis, M, t, pb)

    if na or lending:
        for key in ("ev", "ev_ebit_ttm", "ev_sales_ttm"):
            out.na(key, bs_basis, M, t, na or lending)
    else:
        lease = _lease_check(book, d, rules, t)

        def ev(c):
            c.extra["lease_check"] = lease          # before the hold: the DCF reads it whatever holds the market cap
            need_cap(c)
            if lease.get("material"):
                raise Held("This company's lease payments are material against its EBIT, and its borrowings figure "
                           "excludes lease liabilities, so enterprise value would understate its debt.")
            if lease.get("held"):
                raise Held(lease["held"])
            f = need_bs()
            return cap + _debt(c, f) + c.take(f, "nci") - _cash_inv(c, f)
        e = out.put("ev", bs_basis, M, t, ev)
        ev_held = out.held("ev", bs_basis, M, t)

        def over(name, fn, line, nonpos):
            def f(c):
                if e is None:
                    raise Held(ev_held)
                rows = need_ttm()
                if tt_basis != bs_basis:
                    raise Held("The balance sheet and the last four quarters are on different bases.")
                c.extra["ev"] = str(e)
                same_footing(c, book, tt_basis, rows, line)
                den = _sum(c, rows, fn, name)
                if den <= 0:
                    raise Held(nonpos)
                return ratio(e, den)
            return f
        out.put("ev_ebit_ttm", bs_basis, M, t, over("ebit_derived", _ebit, "pbt",
                                                     "EBIT over the last four quarters is zero or negative."))
        out.put("ev_sales_ttm", bs_basis, M, t, over("revenue", _col("revenue"), "revenue",
                                                      "Revenue over the last four quarters is zero or negative."))

    out.put("dividend_yield", "none", M, t, lambda c: _dividend_yield(c, d, p))
    out.put("return_1y", "none", M, t, lambda c: _return_1y(c, d))
    out.put("traded_value_median_3m", "none", M, t, lambda c: _median_traded(c, d))


def _lease_check(book: Book, d: Data, rules: Rules, t: date) -> dict:
    """Anand's 30 Oct rule: lease payments over the latest half-year or year with a cash flow, against EBIT over the
    same period (the same filing's year-to-date column). `material` holds EV back; `held` says it can't be checked."""
    f = lease_row(book, t)
    if f is None:
        return {"held": "No cash flow statement is filed, so lease payments can't be checked against EBIT."}
    lease = d.leases.get(f.document_id)
    out = {"document_id": f.document_id, "basis": f.basis, "period_kind": f.kind, "period_end": f.end.isoformat(),
           "threshold": str(rules.lease_threshold)}
    if lease is not None and lease.unreadable:
        return {**out, "material": False,
                "held": "Lease payments can't be checked against EBIT: the filing couldn't be read again."}
    if lease is None or lease.value is None:
        return {**out, "lease_payments": None, "material": False}
    out.update(lease_payments=str(lease.value), element=lease.element)
    if lease.value == 0:
        return {**out, "material": False}
    try:
        ebit = _ebit(Calc(), f)
    except Held:
        return {**out, "material": False,
                "held": "Lease payments can't be checked against EBIT, which this filing's lines don't give."}
    out["ebit"] = str(ebit)
    material = ebit <= 0 or lease.value / ebit >= rules.lease_threshold
    return {**out, "material": bool(material)}


def lease_row(book: Book, upto: date) -> Fin | None:
    """The newest half-year or year row with a cash flow up to `upto` (consolidated where filed): the lease check's."""
    best = None
    for kind in ("half_year", "year"):
        for end in book.ends(kind, where=lambda f: f.values.get("cfo") is not None):
            if end <= upto and (best is None or end > best[0]):
                best = (end, kind)
    if best is None:
        return None
    end, kind = best
    basis = book.basis_at(kind, end, where=lambda f: f.values.get("cfo") is not None)
    return book.get(basis, kind, end)


DIVIDEND_CASH_GAP = Decimal("0.25")    # #675: 42 of 47 companies were within 5% on dev, 45 within 25% (31 Dec 2026)


def dividends_against_cash(d: Data) -> tuple[date, Decimal] | None:
    """A second source for the dividends behind the yield (#675), for a warning only: the latest financial year's
    dividends a share (the exchange's record, by ex-date) times the shares then in issue, over the dividends the cash flow
    statement says were paid. The standalone statement where it has the line: the consolidated one also counts what
    subsidiaries paid their other shareholders. A filing whose face value can't be right gives no share count. Returns
    (year end, ratio), or None where the two can't be compared."""
    book = Book(d.fins)

    def paid(f: Fin) -> bool:
        return bool(f.values.get("dividends_paid"))

    ends = book.ends("year", where=paid)
    if not ends:
        return None
    end = ends[-1]
    year = next(f for b in ("standalone", "consolidated") if (f := book.get(b, "year", end)) is not None and paid(f))
    counts = sorted((f for f in book.rows.values() if f.values.get("shares_outstanding") and not _misfiled_face(f)),
                    key=lambda f: (f.end, f.basis == "consolidated", f.order))
    declared = Decimal(0)
    for a in d.actions:
        if a.kind != "dividend" or not (year_before(end) < a.ex_date <= end):
            continue
        before = [f for f in counts if f.end < a.ex_date]
        if a.dps is None or not before:
            return None
        try:          # a split or bonus between the count's period end and the ex-date changed the count
            prod, _ = _factor_span(d, before[-1].end, a.ex_date - timedelta(days=1), "")
        except Held:
            return None
        declared += a.dps * before[-1].values["shares_outstanding"] / prod
    if not declared:          # no dividend on record for the year: nothing to set against the cash
        return None
    return end, declared / abs(year.values["dividends_paid"])


def _dividend_yield(c: Calc, d: Data, p: Price) -> Decimal:
    t = p.trade_date
    total, used = ZERO, []
    for a in sorted(d.actions, key=lambda a: (a.ex_date, a.slug)):
        if a.kind != "dividend" or not (t - timedelta(days=365) < a.ex_date <= t):
            continue
        if a.dps is None:
            raise Held("A dividend's amount couldn't be read.")
        if _rights_since(d, a.ex_date, t):
            raise Held(RIGHTS_DIVIDEND_HELD)
        # from the dividend's own ex-date: a split, bonus or consolidation that day is counted, as the dividend is
        # on the shares before it (Grok's audit 1, finding 2, 25 Dec 2026). The share count keeps (end, t].
        prod, factors = _factor_span(d, a.ex_date - timedelta(days=1), t, "A corporate action since a dividend is "
                                     "under review, so its amount per share today isn't known.")
        per_share = a.dps * prod
        total += per_share
        used.append({"event": a.slug, "ex_date": a.ex_date.isoformat(), "dps": str(a.dps),
                     "per_share_today": str(per_share), "factors": factors})
    c.extra.update(dividends=used, price={"trade_date": t.isoformat(), "close": str(p.close)})
    return ratio(total, p.close)


def _return_1y(c: Calc, d: Data) -> Decimal:
    p = d.prices[-1]
    target = year_before(p.trade_date)
    base = [x for x in d.prices if x.trade_date <= target]
    if not base:
        raise Held("Less than a year of prices is stored.")
    b = base[-1]
    c.extra["prices"] = [{"trade_date": x.trade_date.isoformat(), "close": str(x.close),
                          "adj_close": None if x.adj_close is None else str(x.adj_close)} for x in (b, p)]
    if b.adj_close is None or p.adj_close is None:
        raise Held("An earlier corporate action is under review, so adjusted prices are held back.")
    return ratio(p.adj_close, b.adj_close) - 1


MEDIAN_SESSIONS = 63


def _median_traded(c: Calc, d: Data) -> Decimal:
    last = d.prices[-MEDIAN_SESSIONS:]
    if len(last) < MEDIAN_SESSIONS:
        raise Held("Fewer than 63 sessions of prices are stored.")
    vals = [x.traded_value for x in last]
    if any(v is None for v in vals):
        raise Held("A session's traded value isn't stored.")
    c.extra["sessions"] = {"from": last[0].trade_date.isoformat(), "to": last[-1].trade_date.isoformat(),
                           "n": len(last)}
    return Decimal(statistics.median(vals))


# ---------------------------------------------------------------------------------------- the run's checks
def ttm_sum_errors(values: list[Value]) -> list[str]:
    """(B) every TTM sum equals the sum of its four quarters exactly (recomputed from its inputs)."""
    bad = []
    for v in values:
        if v.period_kind != "ttm" or v.key not in TTM_SUMS or v.value is None:
            continue
        parts = (v.inputs.get("quarters") or {}).get(v.key) or []
        if len(parts) != 4 or sum((Decimal(x["value"]) for x in parts), ZERO) != v.value:
            bad.append(f"{v.key} {v.basis} at {v.period_end.isoformat()}")
    return bad


EBIT_LINES = ("pbt_before_exceptional", "finance_cost", "other_income")


def ebit_input_errors(values: list[Value]) -> list[str]:
    """(B) an ebit_derived value exists only with all its inputs present (for each of its periods)."""
    bad = []
    for v in values:
        if v.key != "ebit_derived" or v.value is None:
            continue
        rows = v.inputs.get("financials") or []
        want = 4 if v.period_kind == "ttm" else 1
        ok = len(rows) == want and all(all(k in r["lines"] for k in EBIT_LINES + ("share_of_associates",))
                                       for r in rows)
        if not ok:
            bad.append(f"{v.basis} {v.period_kind} {v.period_end.isoformat()}")
    return bad
