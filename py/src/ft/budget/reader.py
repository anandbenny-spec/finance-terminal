"""Reads the headline figures and each ministry's net total from the Union Budget's four papers.

    python-level use: read_pdfs({"glance": ..., "receipts": ..., "profile": ..., "ministries": ...}, year=2026)

`year` is the Budget's first calendar year (2026 for the 2026-27 Budget). Amounts are in rupees crore, exactly as
printed. No database, no network.

Three outcomes, strictest first:
- NotPublished: a paper is an earlier year's (on Budget day the site serves last year's file until the new one is up).
- BudgetError: a paper's layout isn't the one this reads, or a check across the whole Budget fails. Nothing is used.
- A BudgetRead: every figure that passed, and `held` for those that didn't agree with their second source. A held
  figure is in neither list (CLAUDE.md §1: hold back the field, not the module).

Run logs on this repo are public, so no message here carries a figure or any of a paper's text: only which paper and
which line.
"""
from __future__ import annotations

import io
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

GLANCE, RECEIPTS, PROFILE, DEMANDS = "Budget at a Glance", "Receipt Budget", "Expenditure Profile", "Expenditure Budget"

SAME_FIGURE = Decimal(1)        # two papers' print of one figure: one rounds to the crore, the other to two decimals
ROUNDED_SUM = Decimal(2)        # an identity over three or four figures each rounded to the crore
ROUNDED_PARTS = Decimal("0.05")  # parts and their total, both printed to two decimals

NUMBER = re.compile(r"(?:-|\(-\))?\d+(?:,\d+)*(?:\.\d+)?|\.{2,}|…+")
SPLIT_GROUP = re.compile(r"(?<=\d,) (?=\d)")     # a number printed with a gap after a comma (the 2025-26 abstract)
YEARS = re.compile(r"\b(20\d\d)-(?:20)?(\d\d)\b")       # 2026-2027 or 2026-27
COLUMNS = re.compile(r"Actuals.*Budget.*Revised.*Budget")
TRIPLES = re.compile(r"(?:Revenue Capital Total ?){4}")
MINISTRY = re.compile(r"(?:MINISTRY OF|DEPARTMENT OF|THE PRESIDENT)\b")       # how every heading of the summary starts


class BudgetError(Exception):
    """These papers can't be used. The message names a paper and a line, never a figure."""


class NotPublished(BudgetError):
    """A paper is an earlier year's Budget."""


@dataclass(frozen=True)
class Figure:
    line: str
    estimate: str               # "BE" (the Budget year) or "RE" (the year before, revised)
    fiscal_year: str
    amount: Decimal
    paper: str
    page: int                   # the PDF's page, from 1 (not the number printed on it)
    share_of_gdp: Decimal | None = None     # only as printed, and only when it matches the printed GDP


@dataclass(frozen=True)
class MinistryFigure:
    ministry: str               # as the summary of demands prints it
    estimate: str
    fiscal_year: str
    amount: Decimal
    paper: str
    page: int                   # the PDF's page, from 1: the first that holds any of it
    last_page: int
    derived: bool = False       # summed here from its demands and printed nowhere, so it is shown labelled "derived"


@dataclass(frozen=True)
class Held:
    name: str                   # a line key, or a ministry
    estimate: str
    reason: str


@dataclass
class BudgetRead:
    fiscal_year: str
    figures: list[Figure] = field(default_factory=list)
    ministries: list[MinistryFigure] = field(default_factory=list)
    held: list[Held] = field(default_factory=list)
    listed: list[str] = field(default_factory=list)      # every ministry, held or not, as the summary orders them


def fiscal_year(start: int) -> str:
    return f"{start}-{(start + 1) % 100:02d}"


# ---------------------------------------------------------------- text

def pdf_pages(body: bytes) -> Iterator[str]:
    """Each page's text with its columns kept, one page at a time (the Expenditure Profile is over 300 pages)."""
    from pypdf import PdfReader

    if not body.startswith(b"%PDF"):
        raise BudgetError("a file is not a PDF")
    try:
        for page in PdfReader(io.BytesIO(body)).pages:
            yield page.extract_text(extraction_mode="layout") or ""
    except BudgetError:
        raise
    except Exception as e:          # pypdf raises many types for a damaged file
        raise BudgetError(f"unreadable PDF ({type(e).__name__})") from e


def _lines(text: str) -> list[str]:
    return [s for s in (SPLIT_GROUP.sub("", re.sub(r"\s+", " ", raw).strip()) for raw in text.splitlines()) if s]


def _value(token: str) -> Decimal | None:
    if token.startswith(("..", "…")):
        return None             # printed as nil
    return Decimal(token.replace("(-)", "-").replace(",", ""))


def _split(line: str, width: int = 4) -> tuple[str, list[Decimal | None]]:
    """A row's label and the run of numbers that ends it."""
    tokens = line.split(" ")
    cut = len(tokens)
    while cut and NUMBER.fullmatch(tokens[cut - 1]):
        cut -= 1
    if len(tokens) - cut == width + 1 and re.fullmatch(r"\d", tokens[cut]) and cut and tokens[cut - 1].endswith(")"):
        cut += 1                # "(Net to Centre) 1", with the footnote's 1 on the same line
    return " ".join(tokens[:cut]), [_value(t) for t in tokens[cut:]]


def _row(lines: list[str], pattern: str, width: int, paper: str, what: str) -> tuple[int, list[Decimal | None]]:
    """The one row whose label matches and that ends in exactly `width` numbers: its index and its values."""
    found = []
    for i, line in enumerate(lines):
        label, values = _split(line, width)
        if len(values) == width and re.search(pattern, label):
            found.append((i, values))
    if len(found) != 1:
        raise BudgetError(f"{paper}: expected one '{what}' row, found {len(found)}")
    return found[0]


def _column_years(lines: list[str], at: int, count: int) -> list[int] | None:
    """The years over the `count` columns. A paper prints them beside, under or above the words Actuals, Budget...:
    look from that line downwards first, then upwards."""
    for window in (lines[at:at + 3], lines[max(at - 4, 0):at + 1]):
        starts = [int(a) for line in window for a, _ in YEARS.findall(line)]
        if len(starts) == count:
            return starts
    return None


def _check_columns(lines: list[str], year: int, paper: str, provisional: bool = False) -> int:
    """The columns must be Actuals of year-2, Budget and Revised of year-1, Budget of year, in that order: a figure is
    labelled by its position, so a moved or added column must stop the read. Returns how many numbers a row has.

    One more is allowed where `provisional` says so: the summary presented in July 2024 also prints the year before's
    provisional actuals, between Revised and Budget, and says so in the heading."""
    at = next((i for i, line in enumerate(lines) if COLUMNS.search(line)), None)
    if at is None:
        raise BudgetError(f"{paper}: the columns are not Actuals, Budget, Revised, Budget")
    wanted = [year - 2, year - 1, year - 1, year]
    if provisional and re.search(r"Revised.*Provisional.*Budget", lines[at]):
        wanted.insert(3, year - 1)
    starts = _column_years(lines, at, len(wanted))
    if starts is None:
        raise BudgetError(f"{paper}: no four years over the columns")
    if max(starts) < year:
        raise NotPublished(f"{paper}: this is an earlier year's Budget")
    if starts != wanted:
        raise BudgetError(f"{paper}: the columns are not the expected four years")
    return len(wanted)


def _without_provisional(values: list) -> list:
    """A row's four columns: the provisional actuals, fourth of five, are not read."""
    return values[:3] + values[4:] if len(values) == 5 else values


def _find(pages: Iterable[str], wanted: dict[str, tuple[str, ...]], paper: str) -> dict[str, tuple[int, list[str]]]:
    """The first page holding all of each entry's phrases, as (page number, lines). Stops once all are found."""
    found: dict[str, tuple[int, list[str]]] = {}
    for number, text in enumerate(pages, 1):
        flat = " ".join(text.split())
        for key, phrases in wanted.items():
            if key not in found and all(p in flat for p in phrases):
                found[key] = (number, _lines(text))
        if len(found) == len(wanted):
            return found
    missing = ", ".join(sorted(set(wanted) - set(found)))
    raise BudgetError(f"{paper}: no page for {missing}")


# ---------------------------------------------------------------- the four papers

# Budget at a Glance, the summary table: columns Actuals, BE, RE, BE.
GLANCE_ROWS = {       # a row's number, its name, and whatever of its wrapped tail or formula is on the same line
    "revenue_receipts": r"\d+\. ?Revenue Receipts$",
    "net_tax_revenue": r"Tax Revenue \(Net to( Centre\))?( ?\d)?$",
    "non_tax_revenue": r"\d+\. ?Non[ -]Tax Revenue$",
    "capital_receipts": r"\d+\. ?Capital Receipts$",
    "recoveries": r"\d+\. ?Recovery of Loans$",
    "other_receipts": r"\d+\. ?Other Receipts$",
    "total_receipts": r"\d+\. ?Total Receipts( \([0-9+]+\))?$",
    "total_expenditure": r"\d+\. ?Total Expenditure( \([0-9+]+\))?$",
    "revenue_expenditure": r"\d+\. ?On Revenue( Account)?$",
    "interest_payments": r"\d+\. ?Interest Payments$",
    "capital_grants": r"\d+\. ?Grants[ -]in[ -]Aid for( creation of Capital( Assets)?)?$",
    "capital_expenditure": r"\d+\. ?On Capital( Account)?$",
    "revenue_deficit": r"\d+\. ?Revenue Deficit( \([0-9-]+\))?$",
    "effective_revenue_deficit": r"\d+\. ?Effective Revenue( Deficit)?( \([0-9-]+\))?$",
    "fiscal_deficit": r"\d+\. ?Fiscal Deficit( \[[0-9+()-]+\])?$",
    "primary_deficit": r"\d+\. ?Primary Deficit( \([0-9-]+\))?$",
}
RECEIPT_ROWS = {
    "net_tax_revenue": r"Net Tax Revenue$",
    "non_tax_revenue": r"Total Non[ -]Tax Revenue$",
    "revenue_receipts": r"I\. Total Revenue Receipts$",
    "market_net": r"Market Loans \(Net\)$",
    "market_repayments": r"Market Loans for Repayments$",
    "market_buyback": r"Market Loans for Buyback$",
    "market_switching": r"Market Loans for Switching$",
    "market_switching_payments": r"Less Payments for Switching$",
    "market_gross": r"Market Loans \(Gross\)[ ()0-9+*]*$",        # the formula after it differs by year
    "debt_receipts": r"Total Debt Receipts( \([0-9+]+\))?$",
    "cash_drawdown": r"Draw-?[ ]?Down of Cash Balance$",
}


# Rows that only feed the two borrowing figures. A paper can print one so that its columns can't be told apart (2025-26's
# buyback row has one number on its line): that holds those two figures back, not the Budget.
BORROWING_PARTS = ("market_buyback", "market_switching", "market_switching_payments")


def _rows(lines: list[str], patterns: dict[str, str], paper: str,
          optional: tuple[str, ...] = (), width: int = 4) -> dict[str, tuple[int, list[Decimal | None]]]:
    """Every `width`-column row of a table. All the rows it can't find are named together: on Budget day one run has to
    show the whole of what changed. An `optional` row that can't be read is left out."""
    found, missing = {}, []
    for key, pattern in patterns.items():
        try:
            found[key] = _row(lines, pattern, width, paper, key)
        except BudgetError:
            if key in optional:
                continue
            # Counts only: enough to tell a renamed row (no line) from one whose numbers moved off its line.
            named = [len(_split(line)[1]) for line in lines if re.search(pattern.removesuffix("$"), line)]
            missing.append(f"{key} (named on {len(named)} lines, ending in {named} numbers)" if named else key)
    if missing:
        raise BudgetError(f"{paper}: expected one row each, not found once: {', '.join(missing)}")
    return found


def _columns(values: list[Decimal | None]) -> dict[str, Decimal | None]:
    """A four-column row's two estimates."""
    return {"BE": values[3], "RE": values[2]}


@dataclass
class _Glance:
    page: int
    rows: dict[str, dict[str, Decimal]]
    shares: dict[str, dict[str, Decimal]]       # deficit share of GDP, as printed
    gdp: dict[str, Decimal]
    borrowing_page: int
    net_borrowing: dict[str, Decimal]


def _shares(lines: list[str], at: int, width: int) -> dict[str, Decimal] | None:
    for line in lines[at + 1:at + 4]:
        printed = re.findall(r"\((\d+\.\d)\)", line)
        if len(printed) == width:
            printed = _without_provisional(printed)
            return {"BE": Decimal(printed[3]), "RE": Decimal(printed[2])}
    return None


def _gdp(lines: list[str], year: int) -> dict[str, Decimal]:
    """The GDP the deficits are shares of, from the table's note. A year whose note reads differently gets no share."""
    text = " ".join(lines)
    found = {}
    for estimate, pattern in (
            ("BE", rf"GDP for (?:Budget )?FY {fiscal_year(year)} (?:\(Regular\) )?is estimated at .{{0,200}}?[₹`] ?([\d,]+) crore"),
            ("RE", rf"Estimates for FY {fiscal_year(year - 1)} of .{{0,250}}?₹ ?([\d,]+) crore")):
        m = re.search(pattern, text)
        if m:
            found[estimate] = Decimal(m.group(1).replace(",", ""))
    return found


def _required(values: dict[str, Decimal | None], paper: str, what: str) -> dict[str, Decimal]:
    if any(v is None for v in values.values()):
        raise BudgetError(f"{paper}: '{what}' is blank")
    return values       # type: ignore[return-value]


def read_glance(pages: Iterable[str], year: int) -> _Glance:
    found = _find(pages, {"summary": ("Effective Capital", "Primary Deficit", "Total Receipts"),
                          "financing": ("Sources of Financing Fiscal Deficit",)}, GLANCE)
    page, lines = found["summary"]
    width = _check_columns(lines, year, GLANCE, provisional=True)
    rows, shares = {}, {}
    for key, (at, values) in _rows(lines, GLANCE_ROWS, GLANCE, width=width).items():
        rows[key] = _required(_columns(_without_provisional(values)), GLANCE, key)
        if key in ("fiscal_deficit", "revenue_deficit"):
            printed = _shares(lines, at, width)
            if printed:
                shares[key] = printed
    borrowing_page, financing = found["financing"]
    title = next((i for i, line in enumerate(financing) if "Sources of Financing Fiscal Deficit" in line), 0)
    financing = financing[title:]        # the deficit table above it has its own columns
    width = _check_columns(financing, year, GLANCE, provisional=True)
    _, values = _row(financing, r"\. ?Market Borrowings$", width, GLANCE, "market borrowings")
    return _Glance(page, rows, shares, _gdp(lines, year), borrowing_page,
                   _required(_columns(_without_provisional(values)), GLANCE, "market borrowings"))


def read_receipts(pages: Iterable[str], year: int) -> tuple[int, dict[str, dict[str, Decimal]]]:
    """The abstract of receipts. A blank cell there is nil (no buyback budgeted, say), so it counts as 0."""
    page, lines = _find(pages, {"abstract": ("ABSTRACT OF RECEIPTS", "Total Debt Receipts")}, RECEIPTS)["abstract"]
    _check_columns(lines, year, RECEIPTS)
    rows = {}
    for key, (_, values) in _rows(lines, RECEIPT_ROWS, RECEIPTS, optional=BORROWING_PARTS).items():
        rows[key] = {e: v if v is not None else Decimal(0) for e, v in _columns(values).items()}
    return page, rows


@dataclass
class _Demand:
    page: int
    revenue: dict[str, Decimal]
    capital: dict[str, Decimal]
    total: dict[str, Decimal]
    name: str = ""              # the line under the row: the first line of the demand's name


def _triples(values: list[Decimal | None], paper: str, what: str) -> tuple[dict, dict, dict]:
    """A twelve-column row (revenue, capital, total for each of the four years): BE and RE of each, with every
    revenue + capital checked against its total, so a slipped column can't pass."""
    v = [x if x is not None else Decimal(0) for x in values]
    revenue, capital, total = ({"BE": v[9 + k], "RE": v[6 + k]} for k in range(3))
    for e in ("BE", "RE"):
        if abs(revenue[e] + capital[e] - total[e]) > ROUNDED_PARTS:
            raise BudgetError(f"{paper}: revenue and capital don't add to the total in {what} ({e})")
    return revenue, capital, total


@dataclass
class _Profile:
    page: int                       # statement 1
    spending: tuple[dict, dict, dict]
    demands: dict[int, _Demand]
    total_page: int
    grand: dict[str, Decimal]


def read_profile(pages: Iterable[str], year: int) -> _Profile:
    """Statement 1's total through the Budget, and every demand in statement 3 up to its Grand Total."""
    one, seen = None, {}
    for number, text in enumerate(pages, 1):
        flat = " ".join(text.split())
        if one is None and "SUMMARY OF EXPENDITURE" in flat and "Total Expenditure through Budget" in flat:
            lines = _lines(text)
            _check_columns(lines, year, PROFILE)
            _require_triples(lines)
            _, values = _row(lines, r"9\. Total Expenditure through Budget \(1\+5\)$", 12, PROFILE, "statement 1 total")
            one = (number, _triples(values, PROFILE, "statement 1's total"))
        if "STATEMENT 3" not in flat or "EXPENDITURE OF MINISTRIES AND DEPARTMENTS" not in flat:
            continue
        lines = _lines(text)
        _check_columns(lines, year, PROFILE)
        _require_triples(lines)
        for i, line in enumerate(lines):
            if not line.startswith(("Demand No", "DemandNo", "Grand Total")):
                continue
            # The demand's number is itself a number, so it comes off before the row's values are split out.
            m = re.match(r"Demand ?No\.? ?(\d+) (.*)", line)
            label, values = _split(m.group(2) if m else line)
            what = f"demand {m.group(1)}" if m else "the Grand Total"
            if len(values) != 12 or label != ("" if m else "Grand Total"):
                raise BudgetError(f"{PROFILE}: a demand or total row on page {number} is not twelve numbers")
            revenue, capital, total = _triples(values, PROFILE, what)
            if m:
                if int(m.group(1)) in seen:
                    raise BudgetError(f"{PROFILE}: {what} appears twice in statement 3")
                seen[int(m.group(1))] = _Demand(number, revenue, capital, total,
                                                lines[i + 1] if i + 1 < len(lines) else "")
                continue
            if one is None or not seen:
                raise BudgetError(f"{PROFILE}: statement 1 or statement 3's demands missing before the Grand Total")
            return _Profile(one[0], one[1], seen, number, total)
    raise BudgetError(f"{PROFILE}: statement 3's Grand Total not found")


def _require_triples(lines: list[str]) -> None:
    if not any(TRIPLES.search(line) for line in lines):
        raise BudgetError(f"{PROFILE}: the columns are not Revenue, Capital, Total for each year")


@dataclass
class _Ministry:
    name: str
    page: int
    printed: tuple[Decimal, Decimal, Decimal]       # revenue, capital, total
    demands: dict[int, tuple[str, Decimal, Decimal, Decimal]] = field(default_factory=dict)


def _demand_year(flat: str, year: int) -> bool:
    m = re.search(r"for the year (20\d\d) ?- ?(?:20)?\d\d", flat)
    if not m:
        return False
    if int(m.group(1)) < year:
        raise NotPublished(f"{DEMANDS}: this is an earlier year's Budget")
    if int(m.group(1)) != year:
        raise BudgetError(f"{DEMANDS}: not the expected year")
    return True


def _capitals(line: str) -> bool:
    """A line of a heading: capitals and no small letters. The pages' own titles and column words have small ones."""
    return bool(re.search(r"[A-Z]{4}", line)) and not re.search(r"[a-z]", line)


def read_demands(pages: Iterable[str], year: int) -> tuple[list[_Ministry], Decimal]:
    """The summary of demands: each ministry's printed total with its demands under it, and the grand total. A line in
    capitals that belongs to no heading stops the read: it means a ministry's name has come apart."""
    ministries: list[_Ministry] = []
    grand, named_year = None, False
    heading_open = False
    for number, text in enumerate(pages, 1):
        named_year = named_year or _demand_year(" ".join(text.split()), year)
        for line in _lines(text):
            label, values = _split(re.sub(r" \d+-\d+$", "", line))          # drop the page-number column
            numbered = re.match(r"(\d+)\. ?(.+)", label)
            if numbered and len(values) == 4 and re.search(r" \d+$", line):
                values = values[:3]                                         # ... printed as one page, not a range
            if len(values) != 3:
                if re.match(r"\d+\. ", line):
                    raise BudgetError(f"{DEMANDS}: a demand row on page {number} is not three numbers")
                if _capitals(line) and line != "GRAND TOTAL":
                    if not heading_open:
                        raise BudgetError(f"{DEMANDS}: part of a heading on page {number} belongs to no ministry")
                    ministries[-1].name += f" {line}"                       # a heading that wraps
                else:
                    heading_open = False
                continue
            revenue, capital, total = (v if v is not None else Decimal(0) for v in values)
            heading_open = False
            if numbered:
                if not ministries:
                    raise BudgetError(f"{DEMANDS}: a demand before any ministry heading")
                key = int(numbered.group(1))
                if any(key in m.demands for m in ministries):
                    raise BudgetError(f"{DEMANDS}: demand {key} appears twice")
                ministries[-1].demands[key] = (numbered.group(2), revenue, capital, total)
            elif label == "GRAND TOTAL":
                grand = total
            elif _capitals(label):
                if not MINISTRY.match(label):
                    raise BudgetError(f"{DEMANDS}: a heading on page {number} does not start as a ministry's does")
                ministries.append(_Ministry(label, number, (revenue, capital, total)))
                heading_open = True
            else:
                raise BudgetError(f"{DEMANDS}: an unknown row with three numbers on page {number}")
    if not named_year:
        raise BudgetError(f"{DEMANDS}: no page names the year")
    if grand is None or not ministries:
        raise BudgetError(f"{DEMANDS}: no ministries or no grand total")
    return ministries, grand


# ---------------------------------------------------------------- checks

def _identities(glance: _Glance) -> None:
    """Receipts equal spending and every deficit follows from its definition, or nothing is used."""
    for e in ("BE", "RE"):
        v = {k: row[e] for k, row in glance.rows.items()}
        for name, left, right in (
                ("receipts add up", v["revenue_receipts"] + v["capital_receipts"], v["total_receipts"]),
                ("tax and non-tax make revenue receipts",
                 v["net_tax_revenue"] + v["non_tax_revenue"], v["revenue_receipts"]),
                ("spending adds up", v["revenue_expenditure"] + v["capital_expenditure"], v["total_expenditure"]),
                ("receipts equal spending", v["total_receipts"], v["total_expenditure"]),
                ("fiscal deficit", v["total_expenditure"] - v["revenue_receipts"] - v["recoveries"]
                 - v["other_receipts"], v["fiscal_deficit"]),
                ("revenue deficit", v["revenue_expenditure"] - v["revenue_receipts"], v["revenue_deficit"]),
                ("effective revenue deficit",
                 v["revenue_deficit"] - v["capital_grants"], v["effective_revenue_deficit"]),
                ("primary deficit", v["fiscal_deficit"] - v["interest_payments"], v["primary_deficit"])):
            if abs(left - right) > ROUNDED_SUM:
                raise BudgetError(f"{GLANCE}: the check '{name}' fails ({e})")


def _interest_demand(ministries: list[_Ministry]) -> int:
    keys = [k for m in ministries for k, d in m.demands.items() if d[0] == "Interest Payments"]
    if len(keys) != 1:
        raise BudgetError(f"{DEMANDS}: expected one 'Interest Payments' demand, found {len(keys)}")
    return keys[0]


def _headline(out: BudgetRead, year: int, glance: _Glance, receipts_page: int, rec: dict, profile: _Profile,
              ministries: list[_Ministry]) -> None:
    """Each headline figure against a second paper on the same definition. One that disagrees is held by itself."""
    revenue_spent, capital_spent, total_spent = profile.spending
    interest = profile.demands[_interest_demand(ministries)].total
    for e in ("BE", "RE"):
        r = {k: row[e] for k, row in rec.items()}
        g = {k: row[e] for k, row in glance.rows.items()}
        # Borrowing net of buyback and switching, built from the receipts abstract's parts.
        parts = all(key in r for key in BORROWING_PARTS)
        swaps = sum(r[key] for key in BORROWING_PARTS) if parts else Decimal(0)
        second: dict[str, tuple[Decimal, ...]] = {
            "total_expenditure": (total_spent[e],),
            "capital_expenditure": (capital_spent[e],),
            "revenue_receipts": (r["revenue_receipts"],),
            "net_tax_revenue": (r["net_tax_revenue"],),
            "non_tax_revenue": (r["non_tax_revenue"],),
            "interest_payments": (interest[e],),
            "fiscal_deficit": (r["debt_receipts"] + r["cash_drawdown"],),
            "revenue_deficit": (revenue_spent[e] - r["revenue_receipts"],),
            "net_market_borrowing": (r["market_net"] + swaps,),
        }
        first = {k: (g[k], GLANCE, glance.page) for k in second if k != "net_market_borrowing"}
        first["net_market_borrowing"] = (glance.net_borrowing[e], GLANCE, glance.borrowing_page)
        # No other paper prints gross borrowing: it must equal net + repayments, and taking the repayments and swaps
        # off it must give the other paper's net figure.
        first["gross_market_borrowing"] = (r["market_gross"], RECEIPTS, receipts_page)
        second["gross_market_borrowing"] = (r["market_net"] + r["market_repayments"],
                                            glance.net_borrowing[e] + r["market_repayments"] - swaps)
        estimate_year = fiscal_year(year if e == "BE" else year - 1)
        if not parts:
            for line in ("net_market_borrowing", "gross_market_borrowing"):
                del first[line]
                out.held.append(Held(line, e, "the abstract's buyback and switching rows can't all be read"))
        for line, (amount, paper, page) in first.items():
            if any(abs(amount - other) > SAME_FIGURE for other in second[line]):
                out.held.append(Held(line, e, "does not agree with the second source"))
                continue
            share = None
            printed = glance.shares.get(line, {}).get(e)
            if line in ("fiscal_deficit", "revenue_deficit"):
                gdp = glance.gdp.get(e)
                if printed is not None and gdp and (amount * 100 / gdp).quantize(Decimal("0.1"), ROUND_HALF_UP) == printed:
                    share = printed
                else:
                    out.held.append(Held(f"{line}_share_of_gdp", e, "not printed, or does not match the printed GDP"))
            out.figures.append(Figure(line, e, estimate_year, amount, paper, page, share))


def _ministries(out: BudgetRead, year: int, glance: _Glance, profile: _Profile, ministries: list[_Ministry],
                grand: Decimal) -> None:
    listed = {k for m in ministries for k in m.demands}
    if listed != set(profile.demands):
        raise BudgetError(f"{DEMANDS} and {PROFILE} don't list the same demands")
    spent = glance.rows["total_expenditure"]
    checks = [("ministries add to the grand total", sum(m.printed[2] for m in ministries), grand),
              ("grand total is total spending", grand, spent["BE"])]
    for e in ("BE", "RE"):
        checks.append((f"demands add to the Grand Total ({e})",
                       sum(d.total[e] for d in profile.demands.values()), profile.grand[e]))
        checks.append((f"the Grand Total is total spending ({e})", profile.grand[e], spent[e]))
    for name, left, right in checks:
        if abs(left - right) > SAME_FIGURE:
            raise BudgetError(f"ministry totals: the check '{name}' fails")
    out.listed = [m.name for m in ministries]
    twice = sorted(name for name, n in Counter(out.listed).items() if n > 1)
    if twice:
        raise BudgetError(f"{DEMANDS}: listed twice: {', '.join(twice)}")
    for m in ministries:
        reason = _doubt(m, profile)
        if reason:
            # Both years: last year's figure rests on the same list of demands as this year's.
            out.held += [Held(m.name, e, reason) for e in ("BE", "RE")]
            continue
        out.ministries.append(MinistryFigure(m.name, "BE", fiscal_year(year), m.printed[2], DEMANDS, m.page, m.page))
        # Last year's revised figure is only in the Profile, demand by demand; all of them add to total spending (above).
        on = [profile.demands[k].page for k in m.demands]
        out.ministries.append(MinistryFigure(
            m.name, "RE", fiscal_year(year - 1), sum(profile.demands[k].total["RE"] for k in m.demands), PROFILE,
            min(on), max(on), derived=True))


def _doubt(m: _Ministry, profile: _Profile) -> str | None:
    """Why this ministry's figures can't be shown, or None."""
    if not m.demands:
        return "no demands listed under it"
    for i in range(3):
        if abs(sum(d[i + 1] for d in m.demands.values()) - m.printed[i]) > ROUNDED_PARTS:
            return f"its demands don't add to its total in the {DEMANDS}"
    for k, d in m.demands.items():
        # The same demand in both papers: the same name (the Profile's may wrap) and this year's same figure.
        theirs = _plain(profile.demands[k].name)
        if not theirs or not _plain(d[0]).startswith(theirs):
            return f"a demand is named differently in the {PROFILE}"
        if abs(profile.demands[k].total["BE"] - d[3]) > ROUNDED_PARTS:
            return f"{DEMANDS} and {PROFILE} disagree"
    return None


def _plain(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower().replace("&", "and"))


# ---------------------------------------------------------------- the whole read

def read_budget(pages: dict[str, Iterable[str]], year: int) -> BudgetRead:
    """`pages` maps "glance", "receipts", "profile" and "ministries" to each paper's page texts, in order."""
    glance = read_glance(pages["glance"], year)
    receipts_page, rec = read_receipts(pages["receipts"], year)
    profile = read_profile(pages["profile"], year)
    ministries, grand = read_demands(pages["ministries"], year)
    _identities(glance)
    out = BudgetRead(fiscal_year(year))
    _ministries(out, year, glance, profile, ministries, grand)
    _headline(out, year, glance, receipts_page, rec, profile, ministries)
    return out


def read_pdfs(files: dict[str, bytes], year: int) -> BudgetRead:
    return read_budget({k: pdf_pages(v) for k, v in files.items()}, year)
