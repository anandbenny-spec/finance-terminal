"""The Union Budget reader. Two halves:

- a made-up Budget (round numbers that are nobody's), laid out as the four papers print it, so every check runs on any
  machine and can be broken one at a time;
- the real 2026-27 papers, saved in data/fixtures/budget (the private fixtures repo) when they're on this machine. No
  figure from them is written here: the expected values live beside them.
"""
import json
import os
import re
from decimal import Decimal
from itertools import islice
from pathlib import Path

import pytest

from ft.budget import reader

YEARS = "2024-2025 2025-2026 2025-2026 2026-2027"
FOUR = "Actuals Budget Revised Budget"


def four(label, re_, be):
    return f"{label} 1 2 {re_} {be}"


def twelve(label, re_, be):
    """Revenue, capital, total for each of the four years; `re_` and `be` are (revenue, capital)."""
    cells = [1, 1, 2, 1, 1, 2, re_[0], re_[1], re_[0] + re_[1], be[0], be[1], be[0] + be[1]]
    return f"{label} " + " ".join(str(c) for c in cells)


def made_up() -> dict[str, list[str]]:
    summary = "\n".join([
        "Budget at a Glance", YEARS, FOUR,
        four("1. Revenue Receipts", 540, 600), four("2. Tax Revenue (Net to", 450, 500), "Centre) 1",
        four("3. Non Tax Revenue", 90, 100), four("4. Capital Receipts", 340, 400),
        four("5. Recovery of Loans", 8, 10), four("6. Other Receipts", 32, 40),
        four("8. Total Receipts (1+4)", 880, 1000), four("9. Total Expenditure", 880, 1000),
        four("10. On Revenue Account", 700, 800), four("11. Interest Payments", 100, 120),
        four("12. Grants in Aid for creation of Capital", 20, 30), "Assets",
        four("13. On Capital Account", 180, 200), "14. Effective Capital 1 2 200 230",
        four("15. Revenue Deficit (10-1)", 160, 200), "(9.9) (9.9) (2.0) (2.0)",
        four("16. Effective Revenue", 140, 170), "Deficit (15-12)",
        four("17. Fiscal Deficit", 300, 350), "[9-(1+5+6)] (9.9) (9.9) (3.8) (3.5)",
        four("18. Primary Deficit", 200, 230),
        "The GDP for FY 2026-27 is estimated at ₹10,000 crore, which is over the",
        "Advance Estimates for FY 2025-26 of ₹8,000 crore.",
    ])
    financing = "\n".join([
        "Deficit Statistics", "Sources of Financing Fiscal Deficit", YEARS, FOUR,
        four("i. Market Borrowings", 205, 250),
    ])
    receipts = "\n".join([
        "Receipt Budget , 2026-2027", "ABSTRACT OF RECEIPTS", FOUR,
        "2024-2025 Estimates Estimates Estimates", "2025-2026 2025-2026 2026-2027",     # the years under the words
        four("Centre's Net Tax Revenue", 450, 500), four("Total Non Tax Revenue", 90, 100),
        four("I. Total Revenue Receipts", 540, 600),
        four("1. Market Loans (Net)", 230, 250), four("2. Market Loans for Repayments", 70, 80),
        four("3. Market Loans for Buyback", -20, "..."), four("4. Market Loans for Switching", 30, 40),
        four("5. Less Payments for Switching", -35, -40), four("6. Market Loans (Gross) (1+2)", 300, 330),
        four("12. Total Debt Receipts (1+3+4+5+7+8+9+10+11)", 280, 330),
        four("4. Draw-Down of Cash Balance", 20, 20),
    ])
    columns = "MINISTRY/DEPARTMENT " + "Revenue Capital Total " * 4
    one = "\n".join([
        "STATEMENT 1", "SUMMARY OF EXPENDITURE",
        "Actuals 2024-2025 Budget Estimates 2025-2026 Revised Estimates 2025-2026 Budget Estimates 2026-2027", columns,
        twelve("9. Total Expenditure through Budget (1+5)", (700, 180), (800, 200)),
    ])
    three = "\n".join([
        "STATEMENT 3", "EXPENDITURE OF MINISTRIES AND DEPARTMENTS",
        "Actuals 2024-2025 Budget Estimates 2025-2026 Revised Estimates 2025-2026 Budget Estimates 2026-2027", columns,
        twelve("Demand No. 1", (450, 130), (500, 150)), "Department of One",
        twelve("Demand No. 2", (150, 50), (180, 50)), "Department of Two",
        twelve("Demand No. 3", (100, 0), (120, 0)), "Interest Payments",
        twelve("Grand Total", (700, 180), (800, 200)),
    ])
    demands = """\
Budget Provisions, net of receipts and recoveries, for the year 2026-2027 are as under:
Ministry/Demand Revenue Capital Total Page No
MINISTRY OF ALPHA AND 680 200 880
SMALL THINGS
1. Department of One 500 150 650 1-6
2. Department of Two 180 50 230 7-9
MINISTRY OF BETA 120 ... 120
3. Interest Payments 120 ... 120 10-11
GRAND TOTAL 800 200 1000"""
    return {"glance": [summary, financing], "receipts": [receipts], "profile": [one, three], "ministries": [demands]}


def changed(paper: str, old: str, new: str, pages=None) -> dict[str, list[str]]:
    pages = pages or made_up()
    assert any(old in p for p in pages[paper]), old
    pages[paper] = [p.replace(old, new) for p in pages[paper]]
    return pages


def held(read: reader.BudgetRead) -> set[tuple[str, str]]:
    return {(h.name, h.estimate) for h in read.held}


def figure(read, line, estimate):
    return next((f for f in read.figures if (f.line, f.estimate) == (line, estimate)), None)


def test_a_consistent_budget_reads_in_full():
    read = reader.read_budget(made_up(), 2026)
    assert read.fiscal_year == "2026-27" and not read.held
    assert len(read.figures) == 20 and len(read.ministries) == 4
    assert figure(read, "net_market_borrowing", "RE").amount == 205
    assert figure(read, "gross_market_borrowing", "BE").paper == reader.RECEIPTS
    assert figure(read, "fiscal_deficit", "RE").share_of_gdp == Decimal("3.8")     # 3.75 rounds up, as printed
    assert figure(read, "fiscal_deficit", "RE").fiscal_year == "2025-26"
    assert figure(read, "total_expenditure", "BE").share_of_gdp is None
    alpha = {m.estimate: m for m in read.ministries if m.ministry == "MINISTRY OF ALPHA AND SMALL THINGS"}
    assert (alpha["BE"].amount, alpha["RE"].amount) == (880, 780)
    assert (alpha["BE"].paper, alpha["RE"].paper) == (reader.DEMANDS, reader.PROFILE)


@pytest.mark.parametrize("paper, old, new, expected", [
    ("receipts", four("Total Non Tax Revenue", 90, 100), four("Total Non Tax Revenue", 90, 105),
     {("non_tax_revenue", "BE")}),
    ("receipts", four("4. Draw-Down of Cash Balance", 20, 20), four("4. Draw-Down of Cash Balance", 25, 20),
     {("fiscal_deficit", "RE")}),
    ("receipts", four("6. Market Loans (Gross) (1+2)", 300, 330), four("6. Market Loans (Gross) (1+2)", 300, 339),
     {("gross_market_borrowing", "BE")}),
    ("glance", four("i. Market Borrowings", 205, 250), four("i. Market Borrowings", 230, 250),     # before buyback
     {("net_market_borrowing", "RE"), ("gross_market_borrowing", "RE")}),
])
def test_a_figure_its_second_source_disputes_is_held_alone(paper, old, new, expected):
    read = reader.read_budget(changed(paper, old, new), 2026)
    assert held(read) == expected
    assert len(read.figures) == 20 - len(expected)
    assert all(figure(read, line, e) is None for line, e in expected)


def test_one_crore_of_rounding_is_the_same_figure():
    read = reader.read_budget(changed("receipts", "Total Non Tax Revenue 1 2 90 100",
                                      "Total Non Tax Revenue 1 2 90.00 100.62"), 2026)
    assert not read.held


def test_a_share_of_gdp_that_does_not_match_is_dropped_but_the_figure_stays():
    read = reader.read_budget(changed("glance", "(3.8) (3.5)", "(3.8) (3.1)"), 2026)
    assert held(read) == {("fiscal_deficit_share_of_gdp", "BE")}
    assert figure(read, "fiscal_deficit", "BE").amount == 350
    assert figure(read, "fiscal_deficit", "BE").share_of_gdp is None


def test_a_demand_the_two_papers_disagree_on_holds_that_ministry_only():
    pages = changed("ministries", "1. Department of One 500 150 650", "1. Department of One 501 150 651")
    changed("ministries", "2. Department of Two 180 50 230", "2. Department of Two 179 50 229", pages)
    read = reader.read_budget(pages, 2026)
    assert held(read) == {("MINISTRY OF ALPHA AND SMALL THINGS", "BE")}
    assert [(m.ministry, m.estimate) for m in read.ministries if m.estimate == "BE"] == [("MINISTRY OF BETA", "BE")]


@pytest.mark.parametrize("paper, old, new, message", [
    ("glance", four("9. Total Expenditure", 880, 1000), four("9. Total Expenditure", 880, 1100), "spending adds up"),
    ("glance", four("18. Primary Deficit", 200, 230), four("18. Primary Deficit", 200, 260), "primary deficit"),
    ("glance", four("6. Other Receipts", 32, 40), "", "not found once: other_receipts"),
    ("receipts", four("Total Non Tax Revenue", 90, 100), "Total Non Tax Revenue 1 2 90",
         "non_tax_revenue (named on 1 lines, ending in [3] numbers)"),
    ("profile", twelve("Demand No. 2", (150, 50), (180, 50)), "", "same demands"),
    ("profile", "Demand No. 2 1 1 2", "Demand No. 2 1 2", "not twelve numbers"),
    ("profile", "180 50 230", "180 50 239", "don't add to the total"),
    ("profile", "Revenue Capital Total " * 4, "Capital Revenue Total " * 4, "Revenue, Capital, Total"),
    ("ministries", "1. Department of One 500 150 650", "1. Department of One 500 150", "not three numbers"),
    ("ministries", "GRAND TOTAL 800 200 1000", "GRAND TOTAL 800 200 1010", "ministry totals"),
    ("ministries", "MINISTRY OF BETA 120 ... 120", "MINISTRY OF BETA 121 ... 121", "don't add to its revenue"),
    ("receipts", "2025-2026 2025-2026 2026-2027", "2025-2026 2026-2027 2025-2026", "expected four years"),
    ("glance", FOUR, "Actuals Revised Budget Budget", "not Actuals, Budget, Revised, Budget"),
])
def test_anything_that_does_not_add_up_stops_the_whole_read(paper, old, new, message):
    with pytest.raises(reader.BudgetError, match=re.escape(message)) as raised:
        reader.read_budget(changed(paper, old, new), 2026)
    assert not isinstance(raised.value, reader.NotPublished)
    assert not re.search(r"\b(880|1000|1100|650|230|1010)\b", str(raised.value))       # the log is public


def test_the_labels_of_the_2025_26_papers_read_too():
    pages = changed("glance", "3. Non Tax Revenue", "3. Non-Tax Revenue")
    changed("glance", "15. Revenue Deficit (10-1)", "15. Revenue Deficit", pages)
    assert not reader.read_budget(pages, 2026).held


def test_numbers_grouped_by_commas_and_another_gross_formula_read_too():
    pages = changed("receipts", four("6. Market Loans (Gross) (1+2)", 300, 330),
                    "6. Market Loans (Gross) (1+2+3) + (4+5)* 1,00,000.00 2 300.00 330.00")
    changed("receipts", four("Total Non Tax Revenue", 90, 100), "Total Non-Tax Revenue 1, 11,222.33 2 90.00 100.00", pages)
    assert not reader.read_budget(pages, 2026).held


def test_a_nil_printed_as_one_ellipsis_character_reads_as_nil():
    assert not reader.read_budget(changed("receipts", four("3. Market Loans for Buyback", -20, "..."),
                                          four("3. Market Loans for Buyback", -20, "…")), 2026).held


def test_a_borrowing_row_whose_columns_cannot_be_told_apart_holds_borrowing_only():
    read = reader.read_budget(changed("receipts", four("3. Market Loans for Buyback", -20, "..."),
                                      "3. Market Loans for Buyback -20"), 2026)
    assert held(read) == {(line, e) for line in ("net_market_borrowing", "gross_market_borrowing")
                          for e in ("BE", "RE")}
    assert len(read.figures) == 16


def test_every_row_that_moved_is_named_at_once():
    pages = changed("glance", "5. Recovery of Loans", "5. Loans recovered")
    changed("glance", "6. Other Receipts", "6. Everything else", pages)
    with pytest.raises(reader.BudgetError, match="not found once: recoveries, other_receipts"):
        reader.read_budget(pages, 2026)


def test_last_years_papers_mean_not_published_yet():
    with pytest.raises(reader.NotPublished):
        reader.read_budget(made_up(), 2027)


@pytest.mark.parametrize("paper", ["glance", "receipts", "profile", "ministries"])
def test_one_paper_still_last_years_means_not_published_yet(paper):
    """On the day, some files may be replaced before others."""
    def next_year(text):
        return re.sub(r"20(2[4-6])-(20)?(2[5-7])", lambda m: f"20{int(m[1]) + 1}-{m[2] or ''}{int(m[3]) + 1}", text)

    pages = {k: v if k == paper else [next_year(p) for p in v] for k, v in made_up().items()}
    with pytest.raises(reader.NotPublished):
        reader.read_budget(pages, 2027)


def test_a_file_that_is_not_a_pdf_stops_the_read():
    with pytest.raises(reader.BudgetError, match="not a PDF"):
        next(reader.pdf_pages(b"<html>not found</html>"))


# ---------------------------------------------------------------- the real papers

FIXTURES = Path(os.environ.get("FT_FIXTURES", Path(__file__).resolve().parents[2] / "data" / "fixtures"))
SAVED = FIXTURES / "budget" / "2026-27"
FILES = {"glance": "budget_at_a_glance.pdf", "receipts": "ar.pdf", "profile": "vol1.pdf", "ministries": "sumsbe.pdf"}
saved = pytest.mark.skipif(not (SAVED / "expected.json").exists(),
                           reason="the saved papers aren't checked out (data/fixtures: the private fixtures repo)")


@pytest.fixture(scope="module")
def papers():
    """Each paper's pages, read once. The Profile's statements 1 and 3 are within its first 40 pages."""
    return {k: list(islice(reader.pdf_pages((SAVED / name).read_bytes()), 40)) for k, name in FILES.items()}


def expected():
    return json.loads((SAVED / "expected.json").read_text())


@saved
def test_the_2026_27_papers_read_as_a_person_read_them(papers):
    read, want = reader.read_budget(papers, 2026), expected()
    assert read.fiscal_year == want["year"] and not read.held
    got = {(f.line, f.estimate): f for f in read.figures}
    assert set(got) == {(line, e) for line, v in want["headline"].items() for e in v}
    for line, values in want["headline"].items():
        for e, amount in values.items():
            assert abs(got[line, e].amount - amount) <= 1, f"{line} {e}"
    for line, values in want["share_of_gdp"].items():
        for e, share in values.items():
            assert got[line, e].share_of_gdp == Decimal(share), f"{line} {e}"
    ministries = {(m.ministry, m.estimate): m.amount for m in read.ministries}
    assert len({name for name, _ in ministries}) > 50
    for name, values in want["ministries"].items():
        for e, amount in values.items():
            assert abs(ministries[name, e] - amount) <= 1, f"{name} {e}"


def bumped(page: str, label: str) -> str:
    """The page with 5 added to the last number of its one row holding `label`."""
    lines = page.split("\n")
    at = [i for i, line in enumerate(lines) if label in " ".join(line.split())]
    assert len(at) == 1, label
    head, last = lines[at[0]].rstrip().rsplit(" ", 1)
    lines[at[0]] = f"{head} {Decimal(last) + 5}"
    return "\n".join(lines)


@saved
def test_a_changed_figure_in_the_real_abstract_is_held(papers):
    pages = dict(papers, receipts=[bumped(p, "Total Non Tax Revenue") if "Total Non Tax Revenue" in p else p
                                   for p in papers["receipts"]])
    read = reader.read_budget(pages, 2026)
    assert held(read) == {("non_tax_revenue", "BE")} and len(read.figures) == 19


@saved
def test_a_changed_grand_total_in_the_real_summary_stops_the_read(papers):
    pages = dict(papers, ministries=[bumped(p, "GRAND TOTAL") if "GRAND TOTAL" in p else p
                                     for p in papers["ministries"]])
    with pytest.raises(reader.BudgetError, match="ministry totals"):
        reader.read_budget(pages, 2026)


@saved
def test_the_real_2026_27_papers_are_not_next_years_budget(papers):
    with pytest.raises(reader.NotPublished):
        reader.read_budget(papers, 2027)
