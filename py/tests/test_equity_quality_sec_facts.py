"""Synthetic SEC ZIPs exercise the public offline reader and approved mappings."""

import json
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from zipfile import ZipFile

import pytest

from ft.equity.quality.model import EvidenceKind
from ft.equity.quality.sources.sec_facts import load_sec_archive
from ft.equity.us_universe import UsCompany

BUYBACK = "PaymentsForRepurchaseOfCommonStock"
ISSUANCE = "ProceedsFromIssuanceOfCommonStock"
EQUITY = "ProceedsFromIssuanceOrSaleOfEquity"
SBC = "ShareBasedCompensation"
EXPENSE = "AllocatedShareBasedCompensationExpense"
BASIC = "WeightedAverageNumberOfSharesOutstandingBasic"
DILUTED = "WeightedAverageNumberOfDilutedSharesOutstanding"
RD = "ResearchAndDevelopmentExpense"
RD_EX = "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"
ACQ = "PaymentsToAcquireBusinessesNetOfCashAcquired"
ACQ_TWO = "PaymentsToAcquireBusinessTwoNetOfCashAcquired"
BEGIN = "2025-01-01"


def sub(accession, form, end, accepted):
    return {"accessionNumber": accession, "form": form, "reportDate": end, "acceptanceDateTime": accepted,
                "primaryDocument": "financials.htm"}


def one_report(accession="report", start=BEGIN, end="2025-12-31", form="10-K"):
    return sub(accession, form, end, "2026-02-01T14:00:00Z"), start


def make_inputs(folder, ticker, entries, *, old=()):
    """Each entry has submission metadata, its primary start, and (tag, unit, start, end, value) facts."""
    company = UsCompany(ticker, ticker, ticker, 101, "NYSE", 12, 1, "test", "operating",
                        predecessor_ciks=(100,) if old else ())
    with ZipFile(folder / "companyfacts.zip", "w") as facts, ZipFile(folder / "submissions.zip", "w") as submissions:
        for cik, seq in ([(100, old), (101, entries)] if old else [(101, entries)]):
            table = defaultdict(lambda: defaultdict(list))
            directory = []
            for report, start, extra in seq:
                directory.append(report)
                end = report["reportDate"]
                reported = report["acceptanceDateTime"][:10]
                standard = [("OperatingIncomeLoss", "USD", start, end, 23),
                            ("Revenues", "USD", start, end, 99)] if start else []
                for tag, unit, s, e, value in standard + extra:
                    raw = {"end": e, "val": value, "form": report["form"], "filed": reported, "accn": report["accessionNumber"]}
                    if s:
                        raw["start"] = s
                    table[tag][unit].append(raw)
            # Include historical submissions members so the reader must join both directory forms.
            columns = {key: [x[key] for x in directory] for key in directory[0]}
            name = f"CIK{cik:010}.json"
            older = f"CIK{cik:010}-submissions-001.json"
            if len(directory) > 1:
                recent = {k: v[1:] for k, v in columns.items()}
                files = [{"name": older, "filingTo": directory[0]["acceptanceDateTime"][:10]}]
                submissions.writestr(older, json.dumps({k: v[:1] for k, v in columns.items()}))
            else:
                recent, files = columns, []
            submissions.writestr(name, json.dumps({"filings": {"recent": recent, "files": files}}))
            facts.writestr(name, json.dumps({"cik": cik, "facts": {
                "us-gaap": {tag: {"units": values} for tag, values in table.items()}
            }}))
    return next(load_sec_archive(folder, tickers=[ticker], companies=[company]))


def filing(accession, form, end, accepted, facts, *, start=BEGIN, other=()):
    return sub(accession, form, end, accepted), start, [
        (tag, unit, start, end, value) for tag, unit, value in facts
    ] + list(other)


def annual(data, concept):
    return pick(data, concept, "2025-12-31", "year")


def pick(data, concept, end, kind, **kwargs):
    return next(row for row in data.observations(**kwargs)
                if row.concept == concept and str(row.end) == end and row.period_kind == kind)


def test_quarters_use_exact_direct_facts_or_adjacent_ytd_once(tmp_path):
    # Annual and nine months use a 53-week fiscal year. The 10-Q also has trailing-year facts.
    start = "2024-09-29"
    q1 = "2024-12-28"
    q2 = "2025-03-29"
    q3 = "2025-06-28"
    year = "2025-10-04"
    data = make_inputs(tmp_path, "AAPL", [
        filing("first", "10-Q", q1, "2025-01-31T18:00:00Z", [(BUYBACK, "USD", 10)], start=start),
        filing("second", "10-Q", q2, "2025-05-02T18:00:00Z",
               [(BUYBACK, "USD", 25), (RD, "USD", 20)], start=start,
               other=[(RD, "USD", "2024-12-29", q2, 12), (BUYBACK, "USD", "2024-03-31", q2, 90)]),
        filing("third", "10-Q", q3, "2025-08-01T18:00:00Z", [(BUYBACK, "USD", 40), (BASIC, "shares", 90)],
               start=start),
        filing("annual", "10-K", year, "2025-11-01T18:00:00Z",
               [(BUYBACK, "USD", 68), (BASIC, "shares", 88)], start=start),
    ])
    rows = [row for row in data.observations() if row.concept == "common_share_repurchases"]
    assert [(row.period_kind, row.amount.value) for row in rows] == [
        ("quarter", 10), ("half_year", 25), ("quarter", 15), ("nine_months", 40),
        ("quarter", 15), ("year", 68), ("quarter", 28),
    ]
    assert [(f.accession, f.start, f.end) for f in rows[-1].sources] == [
        ("annual", date.fromisoformat(start), date.fromisoformat(year)),
        ("third", date.fromisoformat(start), date.fromisoformat(q3)),
    ]
    assert rows[-1].start == date(2025, 6, 29)
    assert rows[-1].amount.kind == EvidenceKind.DERIVED
    assert pick(data, "research_and_development", q2, "quarter").amount.value == 12
    assert pick(data, "basic_weighted_average_shares", year, "quarter").amount.value is None


def test_amendments_are_per_concept_and_cut_off_at_acceptance(tmp_path):
    entries = [
        filing("first", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z",
               [(BUYBACK, "USD", 20), (ISSUANCE, "USD", 3)]),
        filing("same", "10-Q/A", "2025-03-31", "2025-05-01T14:01:00Z", [(ISSUANCE, "USD", 3)]),
        filing("revised", "10-Q/A", "2025-03-31", "2025-05-01T21:00:00Z", [(BUYBACK, "USD", 22)]),
        filing("half", "10-Q", "2025-06-30", "2025-07-31T14:00:00Z", [(BUYBACK, "USD", 40)]),
        filing("too-late", "10-Q/A", "2025-03-31", "2025-08-01T14:00:00Z", [(BUYBACK, "USD", 24)]),
        (sub("cover", "10-Q/A", "2025-03-31", "2025-08-02T14:00:00Z"), None,
         [("ProfitLoss", "USD", BEGIN, "2025-03-31", 8)]),
        filing("comparison", "10-Q", "2026-03-31", "2026-05-02T12:00:00Z", [], start="2026-01-01",
               other=[(BUYBACK, "USD", BEGIN, "2025-03-31", 25)]),
    ]
    data = make_inputs(tmp_path, "DIS", entries)
    q1 = "2025-03-31"
    before = datetime(2025, 5, 1, 20, tzinfo=UTC)
    assert pick(data, "common_share_repurchases", q1, "quarter", view="as_of", as_of=before).amount.value == 20
    assert pick(data, "common_share_repurchases", q1, "quarter", view="as_of").amount.value == 24
    assert pick(data, "common_share_repurchases", q1, "quarter").amount.value == 20
    issuance = pick(data, "common_stock_issuance_proceeds", q1, "quarter", view="as_of")
    assert (issuance.amount.value, issuance.period_accession, issuance.sources[0].accession) == (3, "first", "same")
    q2 = pick(data, "common_share_repurchases", "2025-06-30", "quarter", view="as_of")
    assert (q2.amount.value, [s.accession for s in q2.sources]) == (18, ["half", "revised"])
    assert [s.accession for s in data.comparatives() if s.tag == BUYBACK] == ["comparison"]
    assert {s.accession for s in data.amendment_candidates()} == {"same", "revised", "too-late"}
    with pytest.raises(ValueError, match="timezone-aware"):
        list(data.observations(as_of=datetime(2025, 5, 1)))


def test_predecessor_accession_is_kept_but_successor_wins_overlap(tmp_path):
    start = "2019-01-01"
    data = make_inputs(tmp_path, "DIS", [
        filing("current", "10-Q", "2019-06-30", "2019-08-10T14:00:00Z", [(BUYBACK, "USD", 30)], start=start),
        filing("late-same-cik", "10-Q", "2019-06-30", "2019-08-11T14:00:00Z",
               [(BUYBACK, "USD", 35)], start=start),
    ], old=[
        filing("old", "10-Q", "2019-03-31", "2019-05-01T14:00:00Z", [(BUYBACK, "USD", 10)], start=start),
        filing("overlap", "10-Q", "2019-06-30", "2019-08-01T14:00:00Z", [(BUYBACK, "USD", 32)], start=start),
    ])
    first = pick(data, "common_share_repurchases", "2019-03-31", "quarter")
    half = pick(data, "common_share_repurchases", "2019-06-30", "half_year")
    assert (first.amount.value, first.sources[0].cik) == (10, 100)
    assert (half.amount.value, half.sources[0].cik) == (30, 101)
    assert not any(
        row.period_kind == "quarter" and row.end == date(2019, 6, 30) and row.amount.value is not None
        for row in data.observations() if row.concept == "common_share_repurchases"
    )


def test_duplicate_conflict_wrong_unit_and_reported_zero(tmp_path):
    report, start = one_report()
    e = report["reportDate"]
    data = make_inputs(tmp_path, "HD", [(report, start, [
        (BUYBACK, "USD", start, e, 0), (BUYBACK, "USD", start, e, 0),
        (ISSUANCE, "EUR", start, e, 25), (RD, "USD", start, e, 15), (RD, "USD", start, e, 16),
        (BASIC, "USD", start, e, 5000), (BASIC, "shares", start, e, 5),
    ])])
    buy = annual(data, "common_share_repurchases")
    assert (buy.amount.value, len(buy.sources), buy.status) == (0, 1, "filed")
    assert annual(data, "basic_weighted_average_shares").amount.value == 5
    issued = annual(data, "common_stock_issuance_proceeds")
    assert issued.status == "held" and issued.sources[0].unit == "EUR"
    assert "Expected unit USD" in issued.amount.explanation
    rd = annual(data, "research_and_development")
    assert rd.status == "held" and {s.value for s in rd.sources} == {15, 16}
    assert annual(data, "net_business_acquisition_payments").status == "missing"


@pytest.mark.parametrize(("ticker", "tag", "eligible", "status"), [
    ("SHW", "PaymentsForRepurchaseOfEquity", BUYBACK, "filed"),
    ("CVX", BUYBACK, BUYBACK, "held"),
    ("CAT", EQUITY, ISSUANCE, "held"),
    ("WMT", EQUITY, ISSUANCE, "held"),
    ("HON", EQUITY, ISSUANCE, "held"),
    ("CRM", "ProceedsFromStockPlans", ISSUANCE, "missing"),
])
def test_financing_uses_caption_scope(tmp_path, ticker, tag, eligible, status):
    report, start = one_report()
    concepts = {BUYBACK: "common_share_repurchases", ISSUANCE: "common_stock_issuance_proceeds"}
    data = make_inputs(tmp_path, ticker, [(report, start, [(tag, "USD", start, report["reportDate"], 45)])])
    assert annual(data, concepts[eligible]).status == status
    if ticker == "CRM":
        assert annual(data, "employee_stock_plan_proceeds").amount.value == 45


@pytest.mark.parametrize("ticker", ["JNJ", "AMGN"])
def test_rd_excludes_acquired_in_process_line(tmp_path, ticker):
    report, start = one_report()
    e = report["reportDate"]
    data = make_inputs(tmp_path, ticker, [(report, start, [
        (RD, "USD", start, e, 125), (RD_EX, "USD", start, e, 950),
    ])])
    row = annual(data, "research_and_development")
    assert (row.amount.value, row.sources[0].tag, row.scope) == (950, RD_EX, "excludes_acquired_in_process_rd")


@pytest.mark.parametrize(("ticker", "broad"), [
    ("AMZN", ACQ), ("CAT", ACQ), ("DIS", "PaymentsToAcquireBusinessesAndInterestInAffiliates"),
    ("MRK", ACQ), ("MRK", ACQ_TWO),
])
def test_acquisition_scope_holds_mixed_or_incomplete_totals(tmp_path, ticker, broad):
    report, start = one_report()
    e = report["reportDate"]
    data = make_inputs(tmp_path, ticker, [(report, start, [(broad, "USD", start, e, 100)])])
    row = annual(data, "net_business_acquisition_payments")
    assert row.status == "held" and row.amount.value is None and row.sources[0].tag == broad


def test_acquisition_gross_and_groq_lines_do_not_inflate_net_payments(tmp_path):
    report, start = one_report("0001045810-26-000021", end="2026-01-25", start="2025-01-27")
    e = report["reportDate"]
    data = make_inputs(tmp_path, "NVDA", [(report, start, [
        (ACQ, "USD", start, e, 1535), (ACQ_TWO, "USD", start, e, 13000),
        ("PaymentsToAcquireBusinessesGross", "USD", start, e, 1600),
        ("PaymentsForPreviousAcquisition", "USD", start, e, 125),
    ])])
    row = pick(data, "net_business_acquisition_payments", e, "year")
    assert row.amount.value == 1535
    assert [s.tag for s in row.sources] == [ACQ]
    assert "line 25" in row.sources[0].filing_locator
    assert pick(data, "gross_business_acquisition_payments", e, "year").amount.value == 1600
    assert pick(data, "prior_business_acquisition_payments", e, "year").amount.value == 125


def test_negative_reported_net_acquisition_value_keeps_its_sign(tmp_path):
    report, start = one_report()
    data = make_inputs(tmp_path, "CVX", [(report, start, [(ACQ, "USD", start, report["reportDate"], -160)])])
    assert annual(data, "net_business_acquisition_payments").amount.value == -160


def test_sbc_filing_scope_keeps_cash_flow_and_expense_apart(tmp_path):
    report, start = one_report("0001652044-26-000018")
    e = report["reportDate"]
    data = make_inputs(tmp_path, "GOOGL", [(report, start, [
        (SBC, "USD", start, e, 24953), (EXPENSE, "USD", start, e, 27100),
    ])])
    cash = annual(data, "cash_flow_sbc")
    expense = annual(data, "disclosed_sbc_expense")
    assert (cash.amount.value, expense.amount.value) == (24953, 27100)
    assert "Cash flows" in cash.sources[0].filing_locator
    assert "Compensation Plans" in expense.sources[0].filing_locator
    assert annual(data, "operating_sbc_expense").status == "held"


def test_salesforce_cash_flow_does_not_become_operating_sbc(tmp_path):
    report, start = one_report("0001108524-26-000060", start="2025-02-01", end="2026-01-31")
    e = report["reportDate"]
    data = make_inputs(tmp_path, "CRM", [(report, start, [(SBC, "USD", start, e, 3509)])])
    assert pick(data, "cash_flow_sbc", e, "year").amount.value == 3509
    operating = pick(data, "operating_sbc_expense", e, "year")
    assert operating.status == "held" and operating.amount.value is None


def test_matching_sbc_tags_do_not_verify_statement_context(tmp_path):
    report, start = one_report()
    e = report["reportDate"]
    data = make_inputs(tmp_path, "CAT", [(report, start, [
        (SBC, "USD", start, e, 242), (EXPENSE, "USD", start, e, 242),
        ("AllocatedShareBasedCompensationExpenseNetOfTax", "USD", start, e, 200),
    ])])
    assert annual(data, "cash_flow_sbc").status == "held"
    assert annual(data, "disclosed_sbc_expense").status == "held"


@pytest.mark.parametrize(("ticker", "tag", "concept"), [
    ("MCD", "WeightedAverageNumberOfSharesIssuedBasic", "basic_weighted_average_shares"),
    ("BA", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted", "diluted_weighted_average_shares"),
    ("V", DILUTED, "diluted_weighted_average_shares"),
])
def test_weighted_average_share_scope_gaps_stay_held(tmp_path, ticker, tag, concept):
    report, start = one_report()
    data = make_inputs(tmp_path, ticker, [(report, start, [(tag, "shares", start, report["reportDate"], 101)])])
    assert annual(data, concept).status == "held"


@pytest.mark.parametrize(("ticker", "tag", "concept"), [
    ("CSCO", ISSUANCE, "common_stock_issuance_proceeds"), ("KO", BUYBACK, "common_share_repurchases"),
])
def test_negative_financing_ytd_differences_are_held(tmp_path, ticker, tag, concept):
    data = make_inputs(tmp_path, ticker, [
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z", [(tag, "USD", 349)]),
        filing("q2", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z", [(tag, "USD", 347)]),
    ])
    quarter = pick(data, concept, "2025-06-30", "quarter")
    assert (quarter.status, quarter.amount.value) == ("held", None)
    assert [s.accession for s in quarter.sources] == ["q2", "q1"]
    assert "Negative cumulative difference" in quarter.amount.explanation


def test_honeywell_reviewed_issuance_is_exact_accession_and_derivation_is_held(tmp_path):
    data = make_inputs(tmp_path, "HON", [
        filing("earlier", "10-Q", "2026-06-30", "2026-07-23T14:00:00Z",
               [(EQUITY, "USD", 199), (RD, "USD", 1016)], start="2026-01-01"),
        filing("0000773840-26-000143", "10-Q", "2026-09-30", "2026-10-22T14:00:00Z",
               [(EQUITY, "USD", 246), (RD, "USD", 825)], start="2026-01-01"),
    ])
    concept = "common_stock_issuance_proceeds"
    assert pick(data, concept, "2026-06-30", "half_year").status == "held"
    assert pick(data, concept, "2026-09-30", "nine_months").amount.value == 246
    quarter = pick(data, "research_and_development", "2026-09-30", "quarter")
    assert quarter.status == "held" and "discontinued-operations" in quarter.amount.explanation


def test_derived_money_is_exact_under_caller_decimal_precision(tmp_path):
    data = make_inputs(tmp_path, "AAPL", [
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z", [(BUYBACK, "USD", 10000000001)]),
        filing("q2", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z", [(BUYBACK, "USD", 10000000003)]),
    ])
    with localcontext() as config:
        config.prec = 1
        assert pick(data, "common_share_repurchases", "2025-06-30", "quarter").amount.value == Decimal(2)
