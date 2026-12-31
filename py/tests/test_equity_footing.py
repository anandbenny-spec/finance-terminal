"""Mid-year changes and `new_footing` (#751's follow-up): Merck's Organon spin-off and Shriram Finance's merger, and
the `footing_unrecorded` warning that catches the next one. No database and no saved filings: each figure is copied from
the company's own results, and the source is named beside it.

Merck, sales, $ mn, as each period's own filing filed it (a later filing's recast never rewrites it):
- 2020 quarters: 10-Q to 31 Mar, 30 Jun (10,872) and the Q3 release (12,551); FY2020 and Q4: the Q4 2020 release;
- Q1 2021 12,080 (with Organon): merck.com/news/merck-announces-first-quarter-2021-financial-results/
- Q2 2021 11,402, without Organon, and 22,029 for the six months: the 10-Q (accession 0000310158-21-000028);
- Q3 2021 13,154: merck.com/news/merck-announces-third-quarter-2021-financial-results/
- Q4 2021 13,521 and FY2021 48,704: merck.com/news/merck-announces-fourth-quarter-and-full-year-2021-financial-results/
- Q2 2022 14,593: merck.com/news/merck-announces-second-quarter-2022-financial-results/

Shriram Finance, consolidated revenue from operations, ₹ crore (cdn.shriramfinance.in/uploads/investor/pdf/
Financial-Results-Consolidated-Q3-FY-2022-2023.pdf and …-Q4-FY-2022-2023.pdf; FY2024's from the year to Mar 2024 file):
the June and September 2022 quarters were filed by Shriram Transport alone, before the merger.

Mahindra & Mahindra, consolidated revenue from operations, ₹ crore, from the company's own results on mahindra.com
(investor-reports/FY20/Announcements/Q3UFR.pdf; FY21/Annual-Reports/Financial-Results-Sept-2020.pdf and
…-Dec-2020.pdf): SsangYong is inside every column to September 2020 and became a discontinued operation with the
December 2020 quarter. FY2021 (74,277.78) and the March 2021 quarter are the year's own results."""
from datetime import date
from decimal import Decimal

import pytest

from ft.equity import metrics as mx
from ft.equity import us_metrics as um
from ft.jobs.tasks.equity_metrics import EquityMetrics, Fetched
from ft.jobs.tasks.equity_us_metrics import UsMetrics

D = date
MONTHS = {"quarter": 3, "half_year": 6, "nine_months": 9, "year": 12}
CRORE, MILLION = 10_000_000, 1_000_000

MERCK = [("quarter", D(2020, 3, 31), "12057"), ("quarter", D(2020, 6, 30), "10872"),
         ("quarter", D(2020, 9, 30), "12551"), ("quarter", D(2020, 12, 31), "12514"),
         ("year", D(2020, 12, 31), "47994"),
         ("quarter", D(2021, 3, 31), "12080"), ("quarter", D(2021, 6, 30), "11402"),
         ("half_year", D(2021, 6, 30), "22029"), ("quarter", D(2021, 9, 30), "13154"),
         ("nine_months", D(2021, 9, 30), "35183"), ("quarter", D(2021, 12, 31), "13521"),
         ("year", D(2021, 12, 31), "48704"), ("quarter", D(2022, 6, 30), "14593")]

SHRIRAM = [("quarter", D(2021, 6, 30), "4647.84"), ("quarter", D(2021, 9, 30), "4697.86"),
           ("quarter", D(2021, 12, 31), "4827.86"), ("nine_months", D(2021, 12, 31), "14173.56"),
           ("quarter", D(2022, 3, 31), "5081.61"), ("year", D(2022, 3, 31), "19255.17"),
           ("quarter", D(2022, 6, 30), "5144.81"), ("quarter", D(2022, 9, 30), "5347.57"),
           ("half_year", D(2022, 9, 30), "10492.38"), ("quarter", D(2022, 12, 31), "7808.06"),
           ("nine_months", D(2022, 12, 31), "22524.13"), ("quarter", D(2023, 3, 31), "7966.45"),
           ("year", D(2023, 3, 31), "30476.78"), ("quarter", D(2023, 12, 31), "9300.70")]


MAHINDRA = [("quarter", D(2019, 6, 30), "26041.02"), ("quarter", D(2019, 9, 30), "23935.93"),
            ("quarter", D(2019, 12, 31), "25019.86"), ("nine_months", D(2019, 12, 31), "74996.81"),
            ("quarter", D(2020, 3, 31), "20182.28"), ("year", D(2020, 3, 31), "95179.09"),
            ("quarter", D(2020, 6, 30), "16321.34"), ("quarter", D(2020, 9, 30), "23566.75"),
            ("half_year", D(2020, 9, 30), "39888.09"), ("quarter", D(2020, 12, 31), "21625.95"),
            ("nine_months", D(2020, 12, 31), "52821.80"), ("quarter", D(2021, 3, 31), "21455.98"),
            ("year", D(2021, 3, 31), "74277.78")]


def rows(figures, unit, fmt):
    return [mx.Fin(i + 1, "consolidated", kind, mx.month_end(end, -MONTHS[kind]), end,
                   {"revenue": Decimal(v) * unit}, {}, fmt) for i, (kind, end, v) in enumerate(figures)]


def merck():
    data = mx.Data(mx.Company(1, "us-mrk", "operating", 12), rows(MERCK, MILLION, "us"))
    return {(v.key, v.period_kind, v.period_end): v for v in um.compute(data)}


def shriram():
    data = mx.Data(mx.Company(2, "shriramfin", "lender", 3), rows(SHRIRAM, CRORE, "nbfc"))
    return {(v.key, v.period_kind, v.period_end): v for v in mx.compute(data, mx.Rules.load())}


def mahindra():
    data = mx.Data(mx.Company(3, "m-and-m", "mixed", 3), rows(MAHINDRA, CRORE, "ind_as"))
    return {(v.key, v.period_kind, v.period_end): v for v in mx.compute(data, mx.Rules.load())}


@pytest.mark.parametrize("values,end", [
    (merck, D(2021, 6, 30)),        # +4.9% as published before; Merck reports +22% without Organon
    (merck, D(2021, 9, 30)),        # +4.8%; Merck reports +20%
    (shriram, D(2022, 12, 31)),     # +61.7%: the merged company against Shriram Transport alone
    (shriram, D(2023, 3, 31)),
    (mahindra, D(2020, 12, 31)),    # -13.6%: without SsangYong against with it; Mahindra reports +11%
])
def test_growth_across_the_change_is_held(values, end):
    got = values()[("revenue_yoy", "quarter", end)]
    assert got.value is None and got.held.startswith("The quarters of the year to"), got


@pytest.mark.parametrize("values,end,growth", [
    (merck, D(2022, 6, 30), "0.28"),        # both without Organon: the year-end rule held this one
    (shriram, D(2023, 12, 31), "0.19"),     # both merged
    (mahindra, D(2020, 6, 30), "-0.37"),    # both with SsangYong, as filed
    (mahindra, D(2020, 9, 30), "-0.02"),
])
def test_growth_between_quarters_on_the_new_footing_is_shown(values, end, growth):
    got = values()[("revenue_yoy", "quarter", end)]
    assert got.value is not None and got.value.quantize(Decimal("0.01")) == Decimal(growth), got


# ------------------------------------------------------------------------------------- the warning that catches it
def unrecorded(figures, new_from=()):
    return mx.unrecorded_changes(mx.Book(rows(figures, CRORE, "ind_as"), new_from))


@pytest.mark.parametrize("figures,found", [
    (MERCK, [("consolidated", "half_year", D(2021, 6, 30)), ("consolidated", "nine_months", D(2021, 9, 30))]),
    (SHRIRAM, [("consolidated", "nine_months", D(2022, 12, 31))]),
    (MAHINDRA, [("consolidated", "nine_months", D(2020, 12, 31))]),
])
def test_a_mid_year_change_with_no_row_is_named(figures, found):
    assert unrecorded(figures) == found


@pytest.mark.parametrize("figures,slug", [(MERCK, "us-mrk"), (SHRIRAM, "shriramfin"), (MAHINDRA, "m-and-m")])
def test_a_recorded_change_is_not_named(figures, slug):
    assert unrecorded(figures, mx.load_new_footing()[slug]) == []


def test_a_row_for_another_year_doesnt_silence_it():
    assert unrecorded(SHRIRAM, [D(2021, 12, 31)]) == [("consolidated", "nine_months", D(2022, 12, 31))]


def test_it_is_named_before_the_year_is_filed():
    so_far = [f for f in SHRIRAM if f[1] <= D(2022, 12, 31)]
    assert unrecorded(so_far) == [("consolidated", "nine_months", D(2022, 12, 31))]


def test_a_change_made_at_the_year_end_is_not_named():
    """Coal India's shape: every quarter and year-to-date column filed the old way, only the year restated."""
    net = [("quarter", D(2025, 6, 30), "100"), ("quarter", D(2025, 9, 30), "100"),
           ("half_year", D(2025, 9, 30), "200"), ("quarter", D(2025, 12, 31), "100"),
           ("nine_months", D(2025, 12, 31), "300"), ("quarter", D(2026, 3, 31), "100"),
           ("year", D(2026, 3, 31), "500")]
    assert unrecorded(net) == []


def test_a_year_that_adds_up_is_not_named():
    """A year-to-date column out by itself changes no figure: the year is its quarters' sum."""
    figures = [("quarter", D(2025, 6, 30), "100"), ("quarter", D(2025, 9, 30), "100"),
               ("half_year", D(2025, 9, 30), "230"), ("quarter", D(2025, 12, 31), "100"),
               ("quarter", D(2026, 3, 31), "100"), ("year", D(2026, 3, 31), "400")]
    assert unrecorded(figures) == []


@pytest.mark.parametrize("task", [EquityMetrics, UsMetrics])
def test_both_markets_metrics_runs_warn_with_the_names(task):
    f = Fetched(companies={1: mx.Company(1, "us-mrk", "operating")}, values={1: []},
                unrecorded={1: unrecorded(MERCK)})
    c = {c.name: c for c in task().checks(None, f, 1)}["footing_unrecorded"]
    assert (c.passed, c.blocking) == (False, False)
    assert "us-mrk consolidated half_year to 2021-06-30" in c.detail and "new_footing" in c.detail
    f.unrecorded = {}
    assert {c.name: c for c in task().checks(None, f, 1)}["footing_unrecorded"].passed


def test_the_warning_names_every_gap_newest_first():
    """A list cut at twelve would hide the next case behind "and 1 more": older gaps already fill it."""
    old = [("standalone", "half_year", D(2005 + i, 9, 30)) for i in range(14)]
    new = ("consolidated", "half_year", D(2026, 9, 30))
    f = Fetched(companies={1: mx.Company(1, "aaa", "operating"), 2: mx.Company(2, "zzz", "operating")},
                values={1: [], 2: []}, unrecorded={1: old, 2: [new]})
    detail = {c.name: c for c in EquityMetrics().checks(None, f, 1)}["footing_unrecorded"].detail
    assert "more" not in detail.split("): ")[1] and detail.count(" half_year to ") == 15
    assert detail.index("zzz consolidated half_year to 2026-09-30") < detail.index("aaa standalone")
