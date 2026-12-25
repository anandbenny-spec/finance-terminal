"""Synthetic SEC ZIPs exercise the public offline reader and approved mappings."""

import json
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from zipfile import ZipFile

import pytest
import yaml

from ft.equity.quality.model import EvidenceKind
from ft.equity.quality.sources.sec_facts import TAGS_FILE, UnlistedFiling, load_sec_archive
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
REPURCHASES = "common_share_repurchases"
ACQUISITIONS = "net_business_acquisition_payments"
R_AND_D = "research_and_development"


def sub(accession, form, end, accepted, *, fp=None, filed=None):
    return {"accessionNumber": accession, "form": form, "reportDate": end, "acceptanceDateTime": accepted,
                "filingDate": filed or accepted[:10],
                "primaryDocument": "financials.htm", "fp": fp}


def one_report(accession="report", start=BEGIN, end="2025-12-31", form="10-K"):
    return sub(accession, form, end, "2026-02-01T14:00:00Z"), start


def make_inputs(folder, ticker, entries, *, old=(), reviews=(), unlisted=(), blank=(), edit_facts=None):
    """Each entry has submission metadata, its primary start, and (tag, unit, start, end, value) facts.

    Submissions lists `blank` accessions with an empty report date; `edit_facts` may change a CIK's Company Facts.
    """
    company = UsCompany(ticker, ticker, ticker, 101, "NYSE", 12, 1, "test", "operating",
                        predecessor_ciks=(100,) if old else ())
    with ZipFile(folder / "companyfacts.zip", "w") as facts, ZipFile(folder / "submissions.zip", "w") as submissions:
        for cik, seq in ([(100, old), (101, entries)] if old else [(101, entries)]):
            table = defaultdict(lambda: defaultdict(list))
            directory = []
            for report, start, extra in seq:
                if report["accessionNumber"] not in unlisted:
                    directory.append(report | {"reportDate": ""} if report["accessionNumber"] in blank else report)
                end = report["reportDate"]
                fp = report.get("fp")
                if fp is None and start:
                    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
                    fp = "FY" if report["form"].startswith("10-K") else (
                        "Q1" if days <= 100 else "Q2" if days <= 195 else "Q3"
                    )
                reported = report["filingDate"]
                standard = [("OperatingIncomeLoss", "USD", start, end, 23),
                            ("Revenues", "USD", start, end, 99)] if start else []
                for tag, unit, s, e, value in standard + extra:
                    raw = {"end": e, "val": value, "form": report["form"], "filed": reported, "accn": report["accessionNumber"]}
                    if fp is not None:
                        raw["fp"] = fp
                    if s:
                        raw["start"] = s
                    table[tag][unit].append(raw)
            # Include historical submissions members so the reader must join both directory forms.
            columns = {key: [x[key] for x in directory] for key in directory[0] if key != "fp"}
            name = f"CIK{cik:010}.json"
            older = f"CIK{cik:010}-submissions-001.json"
            if len(directory) > 1:
                recent = {k: v[1:] for k, v in columns.items()}
                files = [{"name": older, "filingTo": directory[0]["acceptanceDateTime"][:10]}]
                submissions.writestr(older, json.dumps({k: v[:1] for k, v in columns.items()}))
            else:
                recent, files = columns, []
            submissions.writestr(name, json.dumps({"filings": {"recent": recent, "files": files}}))
            document = {"cik": cik, "facts": {"us-gaap": {tag: {"units": values} for tag, values in table.items()}}}
            if edit_facts:
                edit_facts(cik, document)
            facts.writestr(name, json.dumps(document))
    tags_file = TAGS_FILE
    if reviews:
        config = yaml.safe_load(TAGS_FILE.read_text())
        periods = {r["accessionNumber"]: (start, r["reportDate"]) for r, start, _ in entries}
        reviewed = config["reviewed"].setdefault(ticker, {})
        for accession, concept, prior in reviews:
            start, end = periods[accession]
            review = {"start": date.fromisoformat(start), "end": date.fromisoformat(end), "locator": "Synthetic review"}
            if prior:
                review.update(prior_accession=prior, prior_end=date.fromisoformat(periods[prior][1]))
            reviewed.setdefault(accession, {})[concept] = {"primary": review}
        tags_file = folder / "test_tags.yaml"
        tags_file.write_text(yaml.safe_dump(config))
    return next(load_sec_archive(folder, tickers=[ticker], companies=[company], tags_file=tags_file))


def filing(accession, form, end, accepted, facts, *, start=BEGIN, other=(), fp=None, filed=None):
    return sub(accession, form, end, accepted, fp=fp, filed=filed), start, [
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
    ], reviews=[
        ("first", REPURCHASES, None), ("second", REPURCHASES, "first"),
        ("third", REPURCHASES, "second"), ("annual", REPURCHASES, "third"),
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
    data = make_inputs(tmp_path, "DIS", entries, reviews=[
        ("first", REPURCHASES, None), ("revised", REPURCHASES, None),
        ("half", REPURCHASES, "revised"), ("too-late", REPURCHASES, None),
    ])
    q1 = "2025-03-31"
    before = datetime(2025, 5, 1, 20, tzinfo=UTC)
    assert pick(data, "common_share_repurchases", q1, "quarter", view="as_of", as_of=before).amount.value == 20
    assert pick(data, "common_share_repurchases", q1, "quarter", view="as_of").amount.value == 24
    assert pick(data, "common_share_repurchases", q1, "quarter").amount.value == 20
    issuance = pick(data, "common_stock_issuance_proceeds", q1, "quarter", view="as_of")
    assert (issuance.amount.value, issuance.period_accession, issuance.sources[0].accession) == (3, "first", "same")
    q2 = pick(data, "common_share_repurchases", "2025-06-30", "quarter", view="as_of",
              as_of=datetime(2025, 7, 31, 15, tzinfo=UTC))
    assert (q2.amount.value, [s.accession for s in q2.sources]) == (18, ["half", "revised"])
    late = pick(data, "common_share_repurchases", "2025-06-30", "quarter", view="as_of")
    assert late.status == "held" and late.amount.value is None
    assert {s.accession for s in late.sources} == {"half", "revised", "too-late"}
    assert [s.accession for s in data.comparatives() if s.tag == BUYBACK] == ["comparison"]
    assert {s.accession for s in data.amendment_candidates()} == {"same", "revised", "too-late"}
    with pytest.raises(ValueError, match="timezone-aware"):
        list(data.observations(as_of=datetime(2025, 5, 1)))


def test_predecessor_accession_is_kept_but_successor_wins_overlap(tmp_path):
    start = "2019-01-01"
    data = make_inputs(tmp_path, "DIS", [
        filing("current", "10-Q", "2019-06-30", "2019-08-10T14:00:00Z", [(ISSUANCE, "USD", 30)], start=start),
        filing("late-same-cik", "10-Q", "2019-06-30", "2019-08-11T14:00:00Z",
               [(ISSUANCE, "USD", 35)], start=start),
    ], old=[
        filing("old", "10-Q", "2019-03-31", "2019-05-01T14:00:00Z", [(ISSUANCE, "USD", 10)], start=start),
        filing("overlap", "10-Q", "2019-06-30", "2019-08-01T14:00:00Z", [(ISSUANCE, "USD", 32)], start=start),
    ])
    first = pick(data, "common_stock_issuance_proceeds", "2019-03-31", "quarter")
    half = pick(data, "common_stock_issuance_proceeds", "2019-06-30", "half_year")
    assert (first.amount.value, first.sources[0].cik) == (10, 100)
    assert (half.amount.value, half.sources[0].cik) == (30, 101)
    assert not any(
        row.period_kind == "quarter" and row.end == date(2019, 6, 30) and row.amount.value is not None
        for row in data.observations() if row.concept == "common_stock_issuance_proceeds"
    )


def test_duplicate_conflict_wrong_unit_and_reported_zero(tmp_path):
    report, start = one_report()
    e = report["reportDate"]
    data = make_inputs(tmp_path, "HD", [(report, start, [
        (BUYBACK, "USD", start, e, 0), (BUYBACK, "USD", start, e, 0),
        (ISSUANCE, "EUR", start, e, 25), (RD, "USD", start, e, 15), (RD, "USD", start, e, 16),
        (BASIC, "USD", start, e, 5000), (BASIC, "shares", start, e, 5_000_000),
    ])], reviews=[("report", REPURCHASES, None)])
    buy = annual(data, "common_share_repurchases")
    assert (buy.amount.value, len(buy.sources), buy.status) == (0, 1, "filed")
    assert annual(data, "basic_weighted_average_shares").amount.value == 5_000_000
    issued = annual(data, "common_stock_issuance_proceeds")
    assert issued.status == "held" and issued.sources[0].unit == "EUR"
    assert "Expected unit USD" in issued.amount.explanation
    rd = annual(data, "research_and_development")
    assert rd.status == "held" and {s.value for s in rd.sources} == {15, 16}
    assert annual(data, "net_business_acquisition_payments").status == "missing"


@pytest.mark.parametrize(("ticker", "tag", "eligible", "status"), [
    ("SHW", "PaymentsForRepurchaseOfEquity", BUYBACK, "held"),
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
    report, start = one_report("0000093410-26-000078")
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
    ], reviews=[("q1", concept, None), ("q2", concept, "q1")])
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
    ], reviews=[("q1", REPURCHASES, None), ("q2", REPURCHASES, "q1")])
    with localcontext() as config:
        config.prec = 1
        assert pick(data, "common_share_repurchases", "2025-06-30", "quarter").amount.value == Decimal(2)

@pytest.mark.parametrize(("ticker", "accession", "concept", "tag", "form", "start", "end", "kind", "status"), [
    ("CSCO", "0000858877-24-000003", ACQUISITIONS, ACQ, "10-Q", "2023-07-30", "2024-01-27", "half_year", "filed"),
    ("CSCO", "0000858877-25-000007", ACQUISITIONS, ACQ, "10-Q", "2024-07-28", "2025-01-25", "half_year", "held"),
    ("CSCO", "0000858877-26-000132", ACQUISITIONS, ACQ, "10-K", "2025-07-27", "2026-07-25", "year", "held"),
    ("UNH", "0000731766-25-000236", ACQUISITIONS, ACQ, "10-Q", BEGIN, "2025-06-30", "half_year", "held"),
    ("UNH", "0000731766-26-000197", ACQUISITIONS, ACQ, "10-Q", "2026-01-01", "2026-06-30", "half_year", "held"),
    ("AXP", "0000004962-26-000080", REPURCHASES, BUYBACK, "10-K", BEGIN, "2025-12-31", "year", "held"),
    ("AXP", "0000004962-26-000322", REPURCHASES, BUYBACK, "10-Q", "2026-01-01", "2026-06-30", "half_year", "held"),
    ("SHW", "0000089800-26-000008", REPURCHASES, "PaymentsForRepurchaseOfEquity",
     "10-K", BEGIN, "2025-12-31", "year", "filed"),
    ("SHW", "0000089800-26-000056", REPURCHASES, "PaymentsForRepurchaseOfEquity",
     "10-Q", "2026-01-01", "2026-09-30", "nine_months", "filed"),
    ("SHW", "0000089800-26-000056", REPURCHASES, "PaymentsForRepurchaseOfEquity",
     "10-Q", "2026-07-01", "2026-09-30", "quarter", "held"),
])
def test_scope_is_verified_per_filing_and_presentation(tmp_path, ticker, accession, concept, tag, form,
                                                       start, end, kind, status):
    data = make_inputs(tmp_path, ticker, [
        filing(accession, form, end, "2026-11-01T14:00:00Z", [(tag, "USD", 101)], start=start),
    ])
    row = pick(data, concept, end, kind)
    assert row.status == status
    assert row.sources[0].value == 101
    if status == "held":
        assert row.amount.value is None and not row.sources[0].filing_locator
    else:
        assert row.amount.value == 101 and row.sources[0].filing_locator


@pytest.mark.parametrize(("ticker", "accession", "form", "start", "end", "shares", "eps", "earnings"), [
    ("MCD", "0000063908-26-000035", "10-K", BEGIN, "2025-12-31", (713.4, 716.4), (12, 11.95), 8_563_000_000),
    ("AXP", "0000004962-19-000031", "10-Q", "2019-01-01", "2019-03-31", (841, 843), (1.81, 1.8), 1_529_000_000),
    ("KO", "0000021344-19-000028", "10-Q", "2019-01-01", "2019-03-29", (4271, 4306), (0.39, 0.39), 1_678_000_000),
])
def test_share_scale_is_checked_without_rewriting_facts(tmp_path, ticker, accession, form,
                                                       start, end, shares, eps, earnings):
    data = make_inputs(tmp_path, ticker, [
        filing(accession, form, end, "2026-03-01T14:00:00Z", [
            (BASIC, "shares", shares[0]), (DILUTED, "shares", shares[1]), ("NetIncomeLoss", "USD", earnings),
            ("EarningsPerShareBasic", "USD/shares", eps[0]), ("EarningsPerShareDiluted", "USD/shares", eps[1]),
        ], start=start),
    ])
    for label, count in zip(("basic", "diluted"), shares, strict=True):
        row = pick(data, f"{label}_weighted_average_shares", end, "year" if form == "10-K" else "quarter")
        assert row.status == "held"
        assert row.amount.value is None
        assert row.sources[0].value == Decimal(str(count))
        assert {s.unit for s in row.sources} == {"shares", "USD", "USD/shares"}


def test_small_shares_require_exact_period_and_comparable_earnings(tmp_path):
    data = make_inputs(tmp_path, "MCD", [
        filing("q2", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z", [
            (BASIC, "shares", 800), ("EarningsPerShareBasic", "USD/shares", 2),
            (DILUTED, "shares", 1000), ("EarningsPerShareDiluted", "USD/shares", 1.7),
            ("NetIncomeLossAvailableToCommonStockholdersDiluted", "USD", 1700),
            ("NetIncomeLossAvailableToCommonStockholdersBasic", "USD", 1600), ("NetIncomeLoss", "USD", 9000),
        ], other=[(BASIC, "shares", "2025-04-01", "2025-06-30", 800)]),
    ])
    concept = "basic_weighted_average_shares"
    assert pick(data, concept, "2025-06-30", "half_year").amount.value == 800
    assert pick(data, "diluted_weighted_average_shares", "2025-06-30", "half_year").amount.value == 1000
    assert pick(data, concept, "2025-06-30", "quarter").status == "held"


def test_jnj_conflicting_preceding_period_blocks_even_reviewed_pair(tmp_path):
    prior, current = "0000200406-26-000153", "0000200406-26-000197"
    start, prior_end, end = "2025-12-29", "2026-06-28", "2026-09-27"
    data = make_inputs(tmp_path, "JNJ", [
        filing(prior, "10-Q", prior_end, "2026-07-28T14:00:00Z", [(ACQ, "USD", 263)], start=start),
        filing(current, "10-Q", end, "2026-10-28T14:00:00Z", [(ACQ, "USD", 352)],
               start=start, other=[(ACQ, "USD", start, prior_end, 17500)]),
    ], reviews=[(current, ACQUISITIONS, prior)])
    assert pick(data, ACQUISITIONS, end, "nine_months").amount.value == 352
    quarter = pick(data, ACQUISITIONS, end, "quarter")
    assert quarter.status == "held" and "conflicting preceding-period" in quarter.amount.explanation
    assert [(s.accession, s.value) for s in quarter.sources] == [(current, 352), (prior, 263), (current, 17500)]


def test_ibm_changed_rd_presentation_cannot_be_subtracted_without_pair_review(tmp_path):
    prior, year = "0001558370-21-014734", "0001558370-22-001584"
    data = make_inputs(tmp_path, "IBM", [
        filing("prior-year", "10-K", "2020-12-31", "2021-02-01T14:00:00Z", [(RD, "USD", 6333)], start="2020-01-01"),
        filing(prior, "10-Q", "2021-09-30", "2021-10-31T14:00:00Z", [(RD, "USD", 4907)], start="2021-01-01"),
        filing(year, "10-K", "2021-12-31", "2022-02-01T14:00:00Z", [(RD, "USD", 6488)], start="2021-01-01",
               other=[(RD, "USD", "2020-01-01", "2020-12-31", 6262)]),
    ])
    assert pick(data, R_AND_D, "2021-12-31", "year").amount.value == 6488
    quarter = pick(data, R_AND_D, "2021-12-31", "quarter")
    assert quarter.status == "held" and "comparability review" in quarter.amount.explanation


@pytest.mark.parametrize("unit", ["USD", "EUR"])
def test_unresolved_amendment_replacement_holds_without_changing_original(tmp_path, unit):
    accession = "0001108524-26-000060"
    data = make_inputs(tmp_path, "CRM", [
        filing(accession, "10-K", "2026-01-31", "2026-03-01T14:00:00Z", [(SBC, "USD", 3509)], start="2025-02-01"),
        filing("amendment", "10-K/A", "2026-01-31", "2026-03-01T15:00:00Z", [(SBC, unit, 3600)],
               start="2025-02-01"),
        filing("cover", "10-K/A", "2026-01-31", "2026-03-01T16:00:00Z", [("ProfitLoss", "USD", 50)],
               start="2025-02-01"),
    ])
    assert pick(data, "cash_flow_sbc", "2026-01-31", "year").amount.value == 3509
    before = datetime(2026, 3, 1, 14, 59, tzinfo=UTC)
    assert pick(data, "cash_flow_sbc", "2026-01-31", "year", view="as_of", as_of=before).amount.value == 3509
    revised = pick(data, "cash_flow_sbc", "2026-01-31", "year", view="as_of")
    assert revised.status == "held" and revised.amount.value is None
    assert revised.sources[0].accession == "amendment" and revised.sources[0].unit == unit


def test_amazon_quarter_cannot_inherit_nine_month_review(tmp_path):
    accession, end = "0001018724-26-000040", "2026-09-30"
    data = make_inputs(tmp_path, "AMZN", [
        filing(accession, "10-Q", end, "2026-10-30T14:00:00Z", [(SBC, "USD", 5406)], start="2026-07-01"),
    ])
    row = pick(data, "cash_flow_sbc", end, "quarter")
    assert row.status == "held" and row.amount.value is None
    assert not row.sources[0].filing_locator


def test_amazon_nine_month_review_does_not_cover_distinct_quarter(tmp_path):
    end = "2026-09-30"
    data = make_inputs(tmp_path, "AMZN", [
        filing("0001018724-26-000040", "10-Q", end, "2026-10-30T14:00:00Z", [(SBC, "USD", 15476)],
               start="2026-01-01", other=[(SBC, "USD", "2026-07-01", end, 5406)]),
    ])
    assert pick(data, "cash_flow_sbc", end, "nine_months").amount.value == 15476
    quarter = pick(data, "cash_flow_sbc", end, "quarter")
    assert quarter.status == "held" and not quarter.sources[0].filing_locator


@pytest.mark.parametrize("accession", ["unknown", "0001045810-26-000021"])
def test_nvidia_unreviewed_acquisition_presentations_cannot_reuse_groq_review(tmp_path, accession):
    # Same reviewed accession with a different exact annual start is unreviewed too.
    end, start = "2026-01-25", "2025-01-26"
    data = make_inputs(tmp_path, "NVDA", [
        filing(accession, "10-K", end, "2026-02-26T14:00:00Z", [(ACQ, "USD", 1535), (ACQ_TWO, "USD", 13000)],
               start=start),
    ])
    row = pick(data, ACQUISITIONS, end, "year")
    assert row.status == "held" and row.amount.value is None
    assert not row.sources[0].filing_locator


def test_trailing_durations_cannot_reclassify_q1_or_q2(tmp_path):
    q1, q2 = "2025-03-31", "2025-06-30"
    data = make_inputs(tmp_path, "AAPL", [
        filing("q1", "10-Q", q1, "2025-05-01T14:00:00Z",
               [(ISSUANCE, "USD", 10)], other=[(ISSUANCE, "USD", "2024-07-01", q1, 90)]),
        filing("q2", "10-Q", q2, "2025-08-01T14:00:00Z",
               [(ISSUANCE, "USD", 25)], other=[(ISSUANCE, "USD", "2024-10-01", q2, 80)]),
    ])
    rows = [(row.period_kind, row.start, row.amount.value)
            for row in data.observations() if row.concept == "common_stock_issuance_proceeds"]
    assert rows == [
        ("quarter", date(2025, 1, 1), 10),
        ("half_year", date(2025, 1, 1), 25),
        ("quarter", date(2025, 4, 1), None),
    ]


@pytest.mark.parametrize(("tag", "concept", "eps_tag", "numerator_tag"), [
    (BASIC, "basic_weighted_average_shares", "EarningsPerShareBasic",
     "NetIncomeLossAvailableToCommonStockholdersBasic"),
    (DILUTED, "diluted_weighted_average_shares", "EarningsPerShareDiluted",
     "NetIncomeLossAvailableToCommonStockholdersDiluted"),
])
@pytest.mark.parametrize("conflicting", ["numerator", "eps", "fallback"])
def test_conflicting_earnings_or_eps_hold_even_large_denominators(
    tmp_path, tag, concept, eps_tag, numerator_tag, conflicting,
):
    if conflicting == "fallback":
        numerator_tag = "NetIncomeLoss"
    facts = [(tag, "shares", 5_000_000), (eps_tag, "USD/shares", 2), (numerator_tag, "USD", 10_000_000)]
    facts += [(eps_tag, "USD/shares", 3)] if conflicting == "eps" else [(numerator_tag, "USD", 20_000_000)]
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2025-12-31", "2026-02-01T14:00:00Z", facts),
    ])
    row = annual(data, concept)
    assert row.status == "held" and row.amount.value is None
    assert len(row.sources) == 4
    assert "conflicting" in row.amount.explanation.lower()


def test_amended_ytd_cannot_be_combined_with_stale_direct_quarter(tmp_path):
    end = "2025-06-30"
    data = make_inputs(tmp_path, "AAPL", [
        filing("q2", "10-Q", end, "2025-08-01T14:00:00Z",
               [(RD, "USD", 40)], other=[(RD, "USD", "2025-04-01", end, 20)]),
        filing("amended", "10-Q/A", end, "2025-08-02T14:00:00Z", [(RD, "USD", 50)]),
    ])
    assert pick(data, R_AND_D, end, "quarter").amount.value == 20
    assert pick(data, R_AND_D, end, "half_year", view="as_of").amount.value == 50
    quarter = pick(data, R_AND_D, end, "quarter", view="as_of")
    assert quarter.status == "held" and quarter.amount.value is None
    assert {s.accession for s in quarter.sources} == {"q2", "amended"}


def test_actual_fiscal_boundary_can_correct_bad_sec_fp_labels(tmp_path):
    # Disney's 2022 quarters are labelled FY in Company Facts; Honeywell's
    # September 2021 quarter is labelled Q2. Adjacent filed dates identify them.
    data = make_inputs(tmp_path, "DIS", [
        filing("year", "10-K", "2024-12-31", "2025-02-01T14:00:00Z",
               [(ISSUANCE, "USD", 100)], start="2024-01-01"),
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z",
               [(ISSUANCE, "USD", 10)], fp="FY"),
        filing("q2", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z",
               [(ISSUANCE, "USD", 25)], fp="FY"),
        filing("q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z",
               [(ISSUANCE, "USD", 40)], fp="Q2"),
    ])
    for end, kind, amount in [
        ("2025-03-31", "quarter", 10), ("2025-06-30", "half_year", 25),
        ("2025-09-30", "nine_months", 40),
    ]:
        assert pick(data, "common_stock_issuance_proceeds", end, kind).amount.value == amount


@pytest.mark.parametrize("fp", ["", "FY", "Q4"])
def test_unanchored_invalid_or_missing_fp_does_not_infer_ytd(tmp_path, fp):
    data = make_inputs(tmp_path, "AAPL", [
        filing("unknown", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z",
               [(ISSUANCE, "USD", 10)], fp=fp,
               other=[(ISSUANCE, "USD", "2024-07-01", "2025-03-31", 90)]),
    ])
    assert not list(data.observations())


def test_q3_filing_with_only_quarter_duration_yields_no_ytd(tmp_path):
    data = make_inputs(tmp_path, "AAPL", [
        filing("q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z",
               [(ISSUANCE, "USD", 10)], start="2025-07-01", fp="Q3"),
    ])
    rows = [row for row in data.observations() if row.concept == "common_stock_issuance_proceeds"]
    assert [(row.period_kind, row.start, row.amount.value) for row in rows] == [
        ("quarter", date(2025, 7, 1), 10),
    ]


def test_ambiguous_unanchored_duration_has_no_selected_period(tmp_path):
    end = "2025-03-31"
    data = make_inputs(tmp_path, "AAPL", [
        filing("q1", "10-Q", end, "2025-05-01T14:00:00Z", [(ISSUANCE, "USD", 10)],
               other=[(ISSUANCE, "USD", "2025-01-04", end, 15)]),
    ])
    assert not list(data.observations())


def test_late_filed_predecessor_does_not_set_earlier_accessions_fiscal_start(tmp_path):
    data = make_inputs(tmp_path, "AAPL", [
        filing("late-q1", "10-Q", "2025-03-31", "2025-08-02T14:00:00Z",
               [(ISSUANCE, "USD", 10)]),
        filing("q2", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z",
               [(ISSUANCE, "USD", 25)], fp="FY"),
    ])
    # There is no valid filing-period label and the only possible prior
    # boundary was not public when q2 was accepted.
    assert not any(row.period_accession == "q2" for row in data.observations())


@pytest.mark.parametrize("revise_both", [True, False])
def test_direct_quarter_amendment_requires_compatible_ytd_vintage(tmp_path, revise_both):
    end = "2025-06-30"
    data = make_inputs(tmp_path, "AAPL", [
        filing("q2", "10-Q", end, "2025-08-01T14:00:00Z",
               [(RD, "USD", 40)], other=[(RD, "USD", "2025-04-01", end, 20)]),
        filing("amended", "10-Q/A", end, "2025-08-02T14:00:00Z",
               [(RD, "USD", 45)] if revise_both else [], other=[(RD, "USD", "2025-04-01", end, 25)]),
    ])
    original = pick(data, R_AND_D, end, "quarter")
    updated = pick(data, R_AND_D, end, "quarter", view="as_of")
    assert original.amount.value == 20
    if revise_both:
        assert updated.status == "filed" and updated.amount.value == 25
    else:
        assert updated.status == "held" and updated.amount.value is None
        assert {s.accession for s in updated.sources} == {"q2", "amended"}


def test_provisional_q1_label_cannot_override_next_filing_label(tmp_path):
    # First report is actually Q2, but fp says Q1. The next Q3 includes
    # a trailing half year whose start matches the falsely inferred Q1.
    data = make_inputs(tmp_path, "AAPL", [
        filing("bad-q1", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z",
               [(RD, "USD", 20)], start="2025-04-01", fp="Q1"),
        filing("actual-q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z",
               [(RD, "USD", 60)], fp="Q3",
               other=[(RD, "USD", "2025-04-01", "2025-09-30", 45)]),
    ])
    rows = [r for r in data.observations() if r.concept == R_AND_D and r.period_accession == "actual-q3"]
    assert [(r.period_kind, r.start, r.amount.value) for r in rows if r.period_kind != "quarter"] == [
        ("nine_months", date(2025, 1, 1), 60),
    ]


def test_quarter_only_preserves_verified_boundary_without_creating_cumulative_fact(tmp_path):
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z", [(RD, "USD", 15)]),
        filing("q2-only", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z",
               [(RD, "USD", 20)], start="2025-04-01", fp="Q2"),
        filing("q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z", [(RD, "USD", 60)], fp="FY"),
    ])
    rows = [r for r in data.observations() if r.concept == R_AND_D]
    assert [(r.period_kind, r.start, r.amount.value) for r in rows if r.period_accession == "q2-only"] == [
        ("quarter", date(2025, 4, 1), 20),
    ]
    assert pick(data, R_AND_D, "2025-09-30", "nine_months").amount.value == 60
    quarter = pick(data, R_AND_D, "2025-09-30", "quarter")
    assert quarter.start == date(2025, 7, 1) and quarter.amount.value is None


@pytest.mark.parametrize(("dependency", "revision", "status"), [
    ("EarningsPerShareBasic", 3, "held"),
    ("NetIncomeLossAvailableToCommonStockholdersBasic", 15_000_000, "held"),
    ("EarningsPerShareBasic", 2, "filed"),
    ("NetIncomeLossAvailableToCommonStockholdersBasic", 10_000_000, "filed"),
])
def test_amended_share_dependency_requires_compatible_denominator(tmp_path, dependency, revision, status):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "AAPL", [
        filing("original", "10-K", end, "2026-02-01T14:00:00Z", [
            (BASIC, "shares", 5_000_000), ("EarningsPerShareBasic", "USD/shares", 2),
            ("NetIncomeLossAvailableToCommonStockholdersBasic", "USD", 10_000_000),
        ]),
        filing("amendment", "10-K/A", end, "2026-02-02T14:00:00Z",
               [(dependency, "USD/shares" if dependency.startswith("Earnings") else "USD", revision)]),
    ])
    concept = "basic_weighted_average_shares"
    assert annual(data, concept).amount.value == 5_000_000
    before = datetime(2026, 2, 2, 13, tzinfo=UTC)
    assert pick(data, concept, end, "year", view="as_of", as_of=before).amount.value == 5_000_000
    row = pick(data, concept, end, "year", view="as_of")
    assert row.status == status
    if status == "held":
        assert row.amount.value is None
        assert {s.accession for s in row.sources} == {"original", "amendment"}
    else:
        assert row.amount.value == 5_000_000


@pytest.mark.parametrize(("eps", "earnings", "status"), [
    (0, 10_000_000, "held"), (0.005, 10_000_000, "held"), (-0.004, -10_000_000, "held"),
    (0, 0, "filed"), (0, 20_000, "filed"), (0.004, 20_000, "filed"),
])
def test_zero_and_near_zero_eps_still_reconcile(tmp_path, eps, earnings, status):
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2025-12-31", "2026-02-01T14:00:00Z", [
            (BASIC, "shares", 5_000_000), ("EarningsPerShareBasic", "USD/shares", eps),
            ("NetIncomeLossAvailableToCommonStockholdersBasic", "USD", earnings),
        ]),
    ])
    row = annual(data, "basic_weighted_average_shares")
    assert row.status == status
    assert row.amount.value == (None if status == "held" else 5_000_000)


@pytest.mark.parametrize(("newer_facts", "status"), [
    ([("NetIncomeLoss", "USD", 15_000_000)], "held"),
    ([("NetIncomeLoss", "USD", 10_000_000)], "filed"),
    ([(DILUTED, "shares", 5_000_000), ("EarningsPerShareDiluted", "USD/shares", 3),
      ("NetIncomeLoss", "USD", 15_000_000)], "filed"),
    ([("EarningsPerShareBasic", "USD/shares", 3)], "filed"),
    ([("EarningsPerShareDiluted", "EUR/shares", 3)], "held"),
])
def test_diluted_denominator_amendments_respect_fallback_and_replacement(tmp_path, newer_facts, status):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "AAPL", [
        filing("original", "10-K", end, "2026-02-01T14:00:00Z", [
            (DILUTED, "shares", 5_000_000), ("EarningsPerShareDiluted", "USD/shares", 2),
            ("NetIncomeLoss", "USD", 10_000_000),
        ]),
        filing("amendment", "10-K/A", end, "2026-02-02T14:00:00Z", newer_facts),
    ])
    row = pick(data, "diluted_weighted_average_shares", end, "year", view="as_of")
    assert row.status == status
    if status == "filed":
        assert row.amount.value == 5_000_000
        assert row.sources[0].accession == ("amendment" if newer_facts[0][0] == DILUTED else "original")
    else:
        assert row.amount.value is None
        assert {s.accession for s in row.sources} == {"original", "amendment"}


def test_near_zero_eps_cannot_establish_small_share_count_scale(tmp_path):
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2025-12-31", "2026-02-01T14:00:00Z", [
            (DILUTED, "shares", 800), ("EarningsPerShareDiluted", "USD/shares", 0),
            ("NetIncomeLossAvailableToCommonStockholdersDiluted", "USD", 0),
        ]),
    ])
    row = annual(data, "diluted_weighted_average_shares")
    assert row.status == "held" and "Small share count" in row.amount.explanation


def test_specific_numerator_makes_unrelated_net_income_amendment_irrelevant(tmp_path):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "AAPL", [
        filing("original", "10-K", end, "2026-02-01T14:00:00Z", [
            (BASIC, "shares", 5_000_000), ("EarningsPerShareBasic", "USD/shares", 2),
            ("NetIncomeLossAvailableToCommonStockholdersBasic", "USD", 10_000_000),
        ]),
        filing("amendment", "10-K/A", end, "2026-02-02T14:00:00Z",
               [("NetIncomeLoss", "USD", 15_000_000)]),
    ])
    assert pick(data, "basic_weighted_average_shares", end, "year", view="as_of").amount.value == 5_000_000


@pytest.mark.parametrize("replacement", [5_000_000, 7_500_000, 50_000_000])
@pytest.mark.parametrize(("tag", "suffix"), [(BASIC, "Basic"), (DILUTED, "Diluted")])
def test_partial_share_amendments_reconcile_inherited_dependencies(tmp_path, replacement, tag, suffix):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "AAPL", [
        filing("original", "10-K", end, "2026-02-01T14:00:00Z", [
            (tag, "shares", 5_000_000), (f"EarningsPerShare{suffix}", "USD/shares", 2),
            (f"NetIncomeLossAvailableToCommonStockholders{suffix}", "USD", 10_000_000),
        ]),
        filing("numerator", "10-K/A", end, "2026-02-02T14:00:00Z", [
            (f"NetIncomeLossAvailableToCommonStockholders{suffix}", "USD", 15_000_000),
        ]),
        filing("denominator", "10-K/A", end, "2026-02-03T14:00:00Z", [(tag, "shares", replacement)]),
        filing("repeat", "10-K/A", end, "2026-02-04T14:00:00Z", [(tag, "shares", replacement)]),
    ])
    concept = f"{suffix.lower()}_weighted_average_shares"
    assert annual(data, concept).amount.value == 5_000_000
    assert pick(data, concept, end, "year", view="as_of", as_of=datetime(2026, 2, 2, 15, tzinfo=UTC)).status == "held"
    row = pick(data, concept, end, "year", view="as_of")
    assert row.amount.value == (replacement if replacement == 7_500_000 else None)
    if replacement != 7_500_000:
        assert row.status == "held"
        assert {s.accession for s in row.sources} == {"original", "numerator", "repeat"}


@pytest.mark.parametrize("intervening", ["absent", "incompatible"])
def test_interrupted_calendar_retains_verified_start(tmp_path, intervening):
    entries = [
        filing("annual", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z", [(RD, "USD", 15)]),
    ]
    if intervening == "incompatible":
        entries.append(filing("q2", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z", [], start="2025-01-05"))
    entries.append(filing("q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z", [(RD, "USD", 60)],
                          fp="Q2", other=[(RD, "USD", "2025-04-01", "2025-09-30", 45),
                                         (RD, "USD", "2025-07-01", "2025-09-30", 25)]))
    data = make_inputs(tmp_path, "AAPL", entries)
    assert pick(data, R_AND_D, "2025-09-30", "nine_months").amount.value == 60
    assert pick(data, R_AND_D, "2025-09-30", "quarter").amount.value == 25
    assert not any(r.period_accession == "q2" for r in data.observations())


@pytest.mark.parametrize("forms", [("10-K", "10-K"), ("10-K", "10-K/A"), ("10-K/A", "10-K/A")])
def test_simultaneous_conflicting_period_filings_fail_closed(tmp_path, forms):
    end = "2025-12-31"
    entries = [filing("original", "10-K", end, "2026-02-01T14:00:00Z", [(RD, "USD", 10)])] if forms[0].endswith("/A") else []
    entries += [filing(accession, form, end, "2026-02-02T14:00:00Z", [(RD, "USD", value)])
                for accession, form, value in zip(("a", "z"), forms, (20, 30), strict=True)]
    data = make_inputs(tmp_path, "AAPL", entries)
    with pytest.raises(ValueError, match="Simultaneous"):
        list(data.observations(view="as_of"))


def test_transition_resets_calendar_after_interrupted_quarter(tmp_path):
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z", [(RD, "USD", 15)]),
        filing("transition", "10-KT", "2025-06-30", "2025-08-01T14:00:00Z", [(RD, "USD", 20)]),
        filing("new-q1", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z", [(RD, "USD", 25)],
               start="2025-07-01", fp="Q1"),
    ])
    assert pick(data, R_AND_D, "2025-09-30", "quarter").amount.value == 25
    assert not any(r.period_kind == "nine_months" for r in data.observations())


def test_timestamp_collision_is_view_and_cutoff_specific(tmp_path):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "AAPL", [
        filing("original", "10-K", end, "2026-02-01T14:00:00Z", [(RD, "USD", 10)]),
        filing("a", "10-K/A", end, "2026-02-02T14:00:00Z", [(RD, "USD", 20)]),
        filing("z", "10-K/A", end, "2026-02-02T14:00:00Z", [(RD, "USD", 30)]),
    ])
    assert annual(data, R_AND_D).amount.value == 10
    assert pick(data, R_AND_D, end, "year", view="as_of", as_of=datetime(2026, 2, 2, 13, tzinfo=UTC)).amount.value == 10
    assert {s.accession for s in data.amendment_candidates()} == {"a", "z"}
    with pytest.raises(ValueError, match="Simultaneous"):
        list(data.observations(view="as_of", as_of=datetime(2026, 2, 2, 14, tzinfo=UTC)))


def test_simultaneous_different_periods_do_not_collide(tmp_path):
    accepted = "2026-02-01T14:00:00Z"
    data = make_inputs(tmp_path, "AAPL", [
        filing("q1", "10-Q", "2025-03-31", accepted, [(RD, "USD", 10)]),
        filing("year", "10-K", "2025-12-31", accepted, [(RD, "USD", 50)]),
    ])
    assert pick(data, R_AND_D, "2025-03-31", "quarter").amount.value == 10
    assert annual(data, R_AND_D).amount.value == 50


@pytest.mark.parametrize("eps_unit", ["USD/shares", "EUR/shares"])
def test_partial_amendment_cannot_erase_wrong_unit_dependency(tmp_path, eps_unit):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "AAPL", [
        filing("original", "10-K", end, "2026-02-01T14:00:00Z", [
            (BASIC, "shares", 800), ("EarningsPerShareBasic", "USD/shares", 2),
            ("NetIncomeLossAvailableToCommonStockholdersBasic", "USD", 1600),
        ]),
        filing("eps", "10-K/A", end, "2026-02-02T14:00:00Z", [("EarningsPerShareBasic", eps_unit, 4)]),
        filing("shares", "10-K/A", end, "2026-02-03T14:00:00Z", [(BASIC, "shares", 400)]),
    ])
    row = pick(data, "basic_weighted_average_shares", end, "year", view="as_of")
    assert row.amount.value == (400 if eps_unit == "USD/shares" else None)
    assert row.status == ("filed" if eps_unit == "USD/shares" else "held")


def test_late_intervening_quarter_does_not_hide_earlier_verified_boundary(tmp_path):
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z", [(RD, "USD", 15)]),
        filing("late-q2", "10-Q", "2025-06-30", "2025-11-02T14:00:00Z", [(RD, "USD", 35)]),
        filing("q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z", [(RD, "USD", 60)], fp="Q2",
               other=[(RD, "USD", "2025-04-01", "2025-09-30", 45)]),
    ])
    before_late = datetime(2025, 11, 1, 15, tzinfo=UTC)
    historical = pick(data, R_AND_D, "2025-09-30", "nine_months", as_of=before_late)
    assert historical.amount.value == 60
    assert pick(data, R_AND_D, "2025-09-30", "nine_months") == historical


@pytest.mark.parametrize("form", ["10-KT", "10-QT"])
@pytest.mark.parametrize("view", ["original", "as_of"])
def test_late_transition_does_not_reclassify_earlier_accession(tmp_path, form, view):
    end = "2025-09-30"
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z", [(RD, "USD", 15)]),
        filing("late-transition", form, "2025-06-30", "2025-11-02T14:00:00Z", [(RD, "USD", 35)]),
        filing("q3", "10-Q", end, "2025-11-01T14:00:00Z", [(RD, "USD", 60)], fp="Q2",
               other=[(RD, "USD", "2025-04-01", end, 45), (RD, "USD", "2025-07-01", end, 25)]),
    ])

    def rows(cutoff=None):
        return [r for r in data.observations(view=view, as_of=cutoff) if r.period_accession == "q3"]

    historical = rows(datetime(2025, 11, 1, 14, tzinfo=UTC))
    assert historical
    assert rows(datetime(2025, 11, 2, 14, tzinfo=UTC)) == rows() == historical
    assert [(r.period_kind, r.start, r.amount.value) for r in historical if r.concept == R_AND_D] == [
        ("nine_months", date(2025, 1, 1), 60), ("quarter", date(2025, 7, 1), 25),
    ]


@pytest.mark.parametrize("form", ["10-KT", "10-QT"])
@pytest.mark.parametrize("has_cumulative", [True, False])
def test_transition_boundary_rejects_trailing_ytd_with_missing_q1(tmp_path, form, has_cumulative):
    end = "2025-09-30"
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("transition", form, "2025-03-31", "2025-05-01T14:00:00Z", [(RD, "USD", 12)]),
        filing("new-q2", "10-Q", end, "2025-11-01T14:00:00Z", [(RD, "USD", 45)] if has_cumulative else [],
               start="2025-04-01" if has_cumulative else None, fp="Q3",
               other=[(RD, "USD", "2025-01-01", end, 60), (RD, "USD", "2025-07-01", end, 25)]),
    ])
    rows = [r for r in data.observations() if r.concept == R_AND_D and r.period_accession == "new-q2"]
    expected = [("half_year", date(2025, 4, 1), 45)] if has_cumulative else []
    assert [(r.period_kind, r.start, r.amount.value) for r in rows] == expected + [
        ("quarter", date(2025, 7, 1), 25),
    ]
    assert all(r.status == "filed" and {s.accession for s in r.sources} == {"new-q2"} for r in rows)


def test_late_transition_invalidates_old_calendar_for_subsequent_filings(tmp_path):
    end = "2025-09-30"
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("transition", "10-KT", "2025-03-31", "2025-08-02T14:00:00Z", [], start=None),
        filing("june", "10-Q", "2025-06-30", "2025-08-01T14:00:00Z", [(RD, "USD", 35)],
               other=[(RD, "USD", "2025-04-01", "2025-06-30", 20)]),
        filing("september", "10-Q", end, "2025-11-01T14:00:00Z", [(RD, "USD", 45)],
               start="2025-04-01", fp="Q3", other=[(RD, "USD", "2025-01-01", end, 60)]),
    ])
    historical = pick(data, R_AND_D, "2025-06-30", "half_year", as_of=datetime(2025, 8, 1, 14, tzinfo=UTC))
    assert historical == pick(data, R_AND_D, "2025-06-30", "half_year")
    assert historical.amount.value == 35
    ytd = pick(data, R_AND_D, end, "half_year")
    assert ytd.start == date(2025, 4, 1) and ytd.amount.value == 45
    assert not any(r.status == "derived" for r in data.observations() if r.period_accession == "september")


def test_transition_boundary_bridges_missing_week_based_quarters(tmp_path):
    end = "2025-10-04"
    data = make_inputs(tmp_path, "AAPL", [
        filing("transition", "10-QT", "2024-12-28", "2025-01-31T14:00:00Z", [(RD, "USD", 12)],
               start="2024-09-29"),
        filing("new-q3", "10-Q", end, "2025-11-01T14:00:00Z", [(RD, "USD", 60)],
               start="2024-12-29", fp="Q2", other=[(RD, "USD", "2025-04-06", end, 45),
                                                   (RD, "USD", "2025-07-06", end, 25)]),
    ])
    rows = [r for r in data.observations() if r.concept == R_AND_D and r.period_accession == "new-q3"]
    assert [(r.period_kind, r.start, r.amount.value) for r in rows] == [
        ("nine_months", date(2024, 12, 29), 60), ("quarter", date(2025, 7, 6), 25),
    ]


@pytest.mark.parametrize("view", ["original", "as_of"])
@pytest.mark.parametrize("anchor_form", ["10-K", "10-QT"])
@pytest.mark.parametrize("scenario", ["year_end", "year_end_with_q3", "missing_annual"])
@pytest.mark.parametrize("direct", [False, True])
def test_contradicted_fiscal_ytd_preserves_only_direct_quarter(tmp_path, view, anchor_form, scenario, direct):
    missing = scenario == "missing_annual"
    end = "2026-03-31" if missing else "2025-12-31"
    quarter = "2026-01-01" if missing else "2025-10-01"
    value = 22 if missing else 23
    entries = [filing("anchor", anchor_form, "2024-12-31", "2025-02-01T14:00:00Z", [],
                      start="2024-01-01" if anchor_form == "10-K" else None)]
    if scenario != "year_end":
        entries.append(filing("valid-q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z", [(RD, "USD", 54)]))
    entries.append(filing("contradiction", "10-Q", end, "2026-05-01T13:00:00Z" if missing else "2026-02-01T14:00:00Z",
                          [(RD, "USD", 68 if missing else 66)], fp="Q3",
                          start="2025-07-01" if missing else "2025-04-01",
                          other=[(RD, "USD", quarter, end, value)] if direct else []))
    data = make_inputs(tmp_path, "AAPL", entries)
    rows = [r for r in data.observations(view=view) if r.concept == R_AND_D and r.period_accession == "contradiction"]
    assert [(r.period_kind, r.start, r.amount.value, r.status) for r in rows] == (
        [("quarter", date.fromisoformat(quarter), value, "filed")] if direct else []
    )
    if scenario != "year_end":
        assert pick(data, R_AND_D, "2025-09-30", "nine_months", view=view).amount.value == 54


@pytest.mark.parametrize("form", ["10-K", "10-K/A"])
def test_submission_only_collision_obeys_view_and_cutoff(tmp_path, form):
    accepted = "2026-02-01T14:00:00Z"
    data = make_inputs(tmp_path, "AAPL", [
        filing("a", "10-K", "2025-12-31", accepted, [(RD, "USD", 88)]),
        filing("b", form, "2025-12-31", accepted, [], start=None),
    ])
    assert not list(data.observations(view="as_of", as_of=datetime(2026, 2, 1, 13, 59, tzinfo=UTC)))
    with pytest.raises(ValueError, match="Simultaneous.*a, b"):
        next(data.observations(view="as_of", as_of=datetime(2026, 2, 1, 14, tzinfo=UTC)))
    if form == "10-K/A":
        assert annual(data, R_AND_D).amount.value == 88
    else:
        with pytest.raises(ValueError, match="Simultaneous.*a, b"):
            next(data.observations())


@pytest.mark.parametrize(("tag", "suffix"), [(BASIC, "Basic"), (DILUTED, "Diluted")])
@pytest.mark.parametrize("count", [500, 5_000_000])
def test_mixed_unit_eps_is_held_at_original_and_repeated_denominator(tmp_path, tag, suffix, count):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "AAPL", [
        filing("o", "10-K", end, "2026-02-01T14:00:00Z", [
            (tag, "shares", count), (f"EarningsPerShare{suffix}", "USD/shares", 2),
            (f"NetIncomeLossAvailableToCommonStockholders{suffix}", "USD", count * 2),
            (f"EarningsPerShare{suffix}", "USD", 30),
        ]),
        filing("a", "10-K/A", end, "2026-02-03T14:00:00Z", [(tag, "shares", count)]),
    ])
    concept = f"{suffix.lower()}_weighted_average_shares"
    for view in ("original", "as_of"):
        row = pick(data, concept, end, "year", view=view)
        assert row.status == "held" and row.amount.value is None
        assert "incompatible unit" in row.amount.explanation
        assert {s.unit for s in row.sources if s.tag == f"EarningsPerShare{suffix}"} == {"USD", "USD/shares"}


def test_conflicting_form_neither_changes_calendar_nor_supplies_subtraction(tmp_path):
    data = make_inputs(tmp_path, "AAPL", [
        filing("annual", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("q1", "10-Q", "2025-03-31", "2025-05-01T14:00:00Z", [(RD, "USD", 15)]),
        filing("wrong-annual", "10-K", "2025-06-30", "2025-08-01T14:00:00Z", [(RD, "USD", 80)],
               start="2024-07-01", other=[(RD, "USD", "2025-04-01", "2025-06-30", 20)]),
        filing("q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z", [(RD, "USD", 60)], fp="Q2"),
    ])
    for view in ("original", "as_of"):
        wrong = [r for r in data.observations(view=view) if r.period_accession == "wrong-annual" and r.concept == R_AND_D]
        assert [(r.period_kind, r.amount.value) for r in wrong] == [("quarter", 20)]
        assert pick(data, R_AND_D, "2025-09-30", "nine_months", view=view).amount.value == 60
        assert not any(r.status == "derived" for r in data.observations(view=view) if r.period_accession == "q3")


def test_conflicted_cumulative_can_preserve_exact_standalone_scope_review(tmp_path):
    end = "2026-09-30"
    data = make_inputs(tmp_path, "GOOGL", [
        filing("annual", "10-K", "2025-09-30", "2025-11-01T14:00:00Z", [], start="2024-10-01"),
        filing("0001652044-26-000084", "10-Q", end, "2026-10-31T14:00:00Z",
               [(EXPENSE, "USD", 60)], start="2026-01-01", fp="Q3",
               other=[(EXPENSE, "USD", "2026-07-01", end, 20)]),
    ])
    rows = [r for r in data.observations() if r.period_accession == "0001652044-26-000084"
            and r.concept == "disclosed_sbc_expense"]
    assert [(r.period_kind, r.amount.value, r.status) for r in rows] == [("quarter", 20, "filed")]
    assert rows[0].sources[0].filing_locator == "Compensation Plans report 80 line 1"


ORIGINAL = "0000000101-26-000001"
REPOST = "0000000101-27-000001"


def reposted_annual(tmp_path, *, filed, accepted="2027-01-20T21:13:45Z", facts=((RD, "USD", 70),)):
    """An annual listed only as a later repost; Company Facts also keeps the unlisted original."""
    end = "2025-12-31"
    return make_inputs(tmp_path, "CRM", [
        filing("prior", "10-K", "2024-12-31", "2025-02-01T14:00:00Z", [], start="2024-01-01"),
        filing("q3", "10-Q", "2025-09-30", "2025-11-01T14:00:00Z", [(RD, "USD", 50)]),
        filing(ORIGINAL, "10-K", end, "2026-02-10T14:00:00Z", facts),
        filing(REPOST, "10-K", end, accepted, facts, filed=filed),
        filing("half", "10-Q", "2026-06-30", "2026-08-01T14:00:00Z", [(RD, "USD", 41)], start="2026-01-01",
               other=[(RD, "USD", "2026-04-01", "2026-06-30", 21)]),
    ], unlisted={ORIGINAL})


@pytest.mark.parametrize("view", ["original", "as_of"])
def test_reposted_annual_is_available_from_its_filing_date(tmp_path, view):
    data = reposted_annual(tmp_path, filed="2026-02-10")
    assert pick(data, R_AND_D, "2026-06-30", "half_year", view=view).amount.value == 41
    assert pick(data, R_AND_D, "2026-06-30", "quarter", view=view).amount.value == 21
    # Public from the end of the filing day in New York, not before.
    def years(as_of):
        return [r.period_accession for r in data.observations(view=view, as_of=as_of)
                if r.concept == R_AND_D and r.end == date(2025, 12, 31) and r.period_kind == "year"]
    assert years(datetime(2026, 2, 11, 4, 59, 59, tzinfo=UTC)) == []
    assert years(datetime(2026, 2, 11, 5, tzinfo=UTC)) == [REPOST]
    source = pick(data, R_AND_D, "2025-12-31", "year", view=view).sources[0]
    assert source.accepted == datetime(2027, 1, 20, 21, 13, 45, tzinfo=UTC)
    assert source.available == datetime(2026, 2, 11, 5, tzinfo=UTC)


@pytest.mark.parametrize("view", ["original", "as_of"])
def test_genuinely_late_annual_still_cannot_establish_the_next_fiscal_start(tmp_path, view):
    data = reposted_annual(tmp_path, filed="2027-01-20")
    rows = [r for r in data.observations(view=view) if r.period_accession == "half" and r.concept == R_AND_D]
    assert [(r.period_kind, r.amount.value) for r in rows] == [("quarter", 21)]


@pytest.mark.parametrize(("accession", "filed", "accepted", "available"), [
    # After-hours acceptance is dated the next business day.
    ("0000000101-26-000002", "2026-02-11", "2026-02-10T23:30:00Z", "2026-02-10T23:30:00+00:00"),
    ("0000000101-26-000002", "2026-02-10", "2026-02-10T21:00:00Z", "2026-02-10T21:00:00+00:00"),
    # SEC moved the filing date back to a failed Friday transmission; accepted on Monday.
    ("0000000101-26-000002", "2026-02-13", "2026-02-16T14:00:00Z", "2026-02-16T14:00:00+00:00"),
    ("0000000101-26-000002", "2026-02-10", "2026-03-11T14:00:00Z", "2026-03-11T14:00:00+00:00"),
    # Numbered in the filing-date year: late however long the gap.
    ("0000000101-26-000002", "2026-02-10", "2027-01-20T21:13:45Z", "2027-01-20T21:13:45+00:00"),
    # A December filing date with a January accession is an ordinary late filing.
    ("0000000101-27-000002", "2026-12-31", "2027-01-04T14:00:00Z", "2027-01-04T14:00:00+00:00"),
    # Numbered in a later year: 30 New York calendar days keep acceptance, the 31st does not.
    ("0000000101-27-000002", "2026-12-15", "2027-01-15T04:59:59Z", "2027-01-15T04:59:59+00:00"),
    ("0000000101-27-000002", "2026-12-15", "2027-01-15T05:00:00Z", "2026-12-16T05:00:00+00:00"),
    # New York is four hours behind UTC in summer.
    ("0000000101-27-000002", "2026-07-10", "2027-01-20T21:13:45Z", "2026-07-11T04:00:00+00:00"),
    # Two-digit years before 2000, and an accession with no readable year.
    ("0000000101-99-000002", "2026-02-10", "2027-01-20T21:13:45Z", "2027-01-20T21:13:45+00:00"),
    ("unnumbered", "2026-02-10", "2027-01-20T21:13:45Z", "2027-01-20T21:13:45+00:00"),
])
def test_filing_date_replaces_acceptance_only_for_a_repost(tmp_path, accession, filed, accepted, available):
    data = make_inputs(tmp_path, "CRM", [
        filing(accession, "10-K", "2025-12-31", accepted, [(RD, "USD", 70)], filed=filed),
    ])
    source = annual(data, R_AND_D).sources[0]
    assert source.available == datetime.fromisoformat(available)
    assert source.accepted == datetime.fromisoformat(accepted)


@pytest.mark.parametrize("view", ["original", "as_of"])
def test_late_filing_with_an_adjusted_date_is_hidden_until_accepted(tmp_path, view):
    data = make_inputs(tmp_path, "CRM", [
        filing("0000000101-26-000002", "10-K", "2025-12-31", "2026-02-16T14:00:00Z", [(RD, "USD", 70)],
               filed="2026-02-13"),
    ])
    def rows(as_of):
        return [r.amount.value for r in data.observations(view=view, as_of=as_of) if r.concept == R_AND_D]
    assert rows(datetime(2026, 2, 16, 13, 59, 59, tzinfo=UTC)) == []
    assert rows(datetime(2026, 2, 16, 14, tzinfo=UTC)) == [70]


def test_company_facts_accession_missing_from_submissions_is_reported(tmp_path):
    data = reposted_annual(tmp_path, filed="2026-02-10")
    assert data.unlisted_filings == (
        UnlistedFiling(101, ORIGINAL, "10-K", date(2026, 2, 10), date(2025, 12, 31)),
    )
    assert not any(s.accession == ORIGINAL for r in data.observations() for s in r.sources)


def test_amendment_after_the_filing_date_supersedes_a_repost(tmp_path):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "CRM", [
        filing(REPOST, "10-K", end, "2027-01-20T21:13:45Z", [(RD, "USD", 70)], filed="2026-02-10"),
        filing("amended", "10-K/A", end, "2026-05-01T14:00:00Z", [(RD, "USD", 72)]),
    ])
    assert annual(data, R_AND_D).amount.value == 70
    assert pick(data, R_AND_D, end, "year", view="as_of").amount.value == 72
    before = datetime(2026, 4, 1, tzinfo=UTC)
    assert pick(data, R_AND_D, end, "year", view="as_of", as_of=before).amount.value == 70


REPOST_AMENDMENT = "0000000101-27-000002"
FILED = "2026-02-10"
# The end of the filing date in New York, when both reposts become available.
FILING_DAY_END = datetime(2026, 2, 11, 5, tzinfo=UTC)


@pytest.mark.parametrize("view", ["original", "as_of"])
def test_reposts_from_one_filing_date_are_ordered_by_form(tmp_path, view):
    # The amendment's repost was accepted first: acceptance says nothing about the originals' order.
    end = "2025-12-31"
    data = make_inputs(tmp_path, "CRM", [
        filing(REPOST, "10-K", end, "2027-01-21T21:13:45Z", [(RD, "USD", 70)], filed=FILED),
        filing(REPOST_AMENDMENT, "10-K/A", end, "2027-01-20T21:13:45Z", [(RD, "USD", 72)], filed=FILED),
    ])
    expected = 72 if view == "as_of" else 70
    assert pick(data, R_AND_D, end, "year", view=view).amount.value == expected
    assert pick(data, R_AND_D, end, "year", view=view, as_of=FILING_DAY_END).amount.value == expected
    assert not list(data.observations(view=view, as_of=datetime(2026, 2, 11, 4, 59, 59, tzinfo=UTC)))


@pytest.mark.parametrize(("entries", "views"), [
    # Two reposts of one form and filing date.
    ([(REPOST, "10-K", "2027-01-20T21:13:45Z", FILED), (REPOST_AMENDMENT, "10-K", "2027-01-21T21:13:45Z", FILED)],
     ("original", "as_of")),
    ([("listed", "10-K", "2026-02-01T14:00:00Z", None), (REPOST, "10-K/A", "2027-01-20T21:13:45Z", FILED),
      (REPOST_AMENDMENT, "10-K/A", "2027-01-21T21:13:45Z", FILED)], ("as_of",)),
    # A listed amendment and a reposted one from its filing date: either may be the later.
    ([("listed", "10-K", "2026-02-01T14:00:00Z", None), ("amended", "10-K/A", "2026-02-10T15:00:00Z", None),
      (REPOST_AMENDMENT, "10-K/A", "2027-01-20T21:13:45Z", FILED)], ("as_of",)),
    ([(REPOST, "10-K", "2027-01-21T21:13:45Z", FILED), ("amended", "10-K/A", "2026-02-10T15:00:00Z", None),
      (REPOST_AMENDMENT, "10-K/A", "2027-01-20T21:13:45Z", FILED)], ("as_of",)),
    # Accepted after hours on the repost's filing date, so dated the next day: later by date, earlier by
    # availability, and the reader orders by availability.
    ([(REPOST, "10-K", "2027-01-21T21:13:45Z", FILED), ("amended", "10-K/A", "2026-02-10T23:30:00Z", "2026-02-11"),
      (REPOST_AMENDMENT, "10-K/A", "2027-01-20T21:13:45Z", FILED)], ("as_of",)),
    ([(REPOST, "10-K", "2027-01-21T21:13:45Z", FILED), ("late", "10-K", "2026-02-10T23:30:00Z", "2026-02-11")],
     ("original", "as_of")),
], ids=["two-annuals", "two-amendments", "listed-and-reposted-amendment", "beside-a-reposted-annual",
        "after-hours-amendment", "after-hours-annual"])
def test_repost_without_a_verified_order_still_fails_closed(tmp_path, entries, views):
    data = make_inputs(tmp_path, "CRM", [
        filing(accession, form, "2025-12-31", accepted, [(RD, "USD", value)], filed=filed)
        for value, (accession, form, accepted, filed) in enumerate(entries, start=70)
    ])
    for view in views:
        with pytest.raises(ValueError, match="no verified order"):
            list(data.observations(view=view))


@pytest.mark.parametrize(("accepted", "filed"), [
    ("2026-02-10T21:00:00Z", FILED),  # 16:00 in New York on the repost's filing date
    ("2026-02-10T01:00:00Z", FILED),  # after hours the evening before, dated to the filing date
    ("2026-02-10T23:30:00Z", "2026-02-11"),  # after hours on the filing date, dated to the next day
])
def test_same_day_amendment_supersedes_a_repost(tmp_path, accepted, filed):
    end = "2025-12-31"
    data = make_inputs(tmp_path, "CRM", [
        filing(REPOST, "10-K", end, "2027-01-20T21:13:45Z", [(RD, "USD", 70)], filed=FILED),
        filing("amended", "10-K/A", end, accepted, [(RD, "USD", 72)], filed=filed),
    ])
    assert annual(data, R_AND_D).amount.value == 70
    assert pick(data, R_AND_D, end, "year", view="as_of").amount.value == 72
    assert pick(data, R_AND_D, end, "year", view="as_of", as_of=FILING_DAY_END).amount.value == 72
    # Until the repost is available there is no report for the amendment to amend.
    assert not list(data.observations(view="as_of", as_of=datetime(2026, 2, 11, 4, 59, 59, tzinfo=UTC)))


COVER = "0000000101-26-000009"


def cover_fact(accession, end="2026-02-05"):
    """A cover-page share count, dated on the cover rather than at a period end."""
    def edit(cik, document):
        document["facts"]["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
            {"end": end, "val": 1000, "accn": accession, "fy": 2025, "fp": "FY", "form": "10-K", "filed": FILED},
        ]}}}
    return edit


def test_accession_with_only_cover_page_facts_is_reported(tmp_path):
    data = make_inputs(tmp_path, "CRM", [filing("listed", "10-K", "2025-12-31", "2026-02-10T14:00:00Z", [])],
                       edit_facts=cover_fact(COVER))
    assert data.unlisted_filings == (UnlistedFiling(101, COVER, "10-K", date(2026, 2, 10), None),)


def test_cover_page_date_is_not_a_period_end(tmp_path):
    data = make_inputs(tmp_path, "CRM", [
        filing(ORIGINAL, "10-K", "2025-12-31", "2026-02-10T14:00:00Z", [(RD, "USD", 70)]),
        filing("q1", "10-Q", "2026-03-31", "2026-05-01T14:00:00Z", [(RD, "USD", 20)], start="2026-01-01"),
    ], unlisted={ORIGINAL}, edit_facts=cover_fact(ORIGINAL))
    assert data.unlisted_filings == (UnlistedFiling(101, ORIGINAL, "10-K", date(2026, 2, 10), date(2025, 12, 31)),)


def test_listed_filing_with_a_blank_report_date_is_not_reported_missing(tmp_path):
    data = make_inputs(tmp_path, "CRM", [
        filing("blank", "10-K", "2025-12-31", "2026-02-10T14:00:00Z", [(RD, "USD", 70)]),
        filing("q1", "10-Q", "2026-03-31", "2026-05-01T14:00:00Z", [(RD, "USD", 20)], start="2026-01-01"),
    ], blank={"blank"})
    assert data.unlisted_filings == ()
    # Without a report date its facts are still not used.
    assert not any(s.accession == "blank" for r in data.observations() for s in r.sources)


@pytest.mark.parametrize(("key", "expected"), [
    # Without a filing date the reader cannot tell whether the accession is in the loaded range.
    ("filed", ()),
    ("end", (UnlistedFiling(101, ORIGINAL, "10-K", date(2026, 2, 10), None),)),
])
def test_unlisted_entry_without_a_date_does_not_stop_the_reader(tmp_path, key, expected):
    def edit(cik, document):
        for body in document["facts"]["us-gaap"].values():
            for entries in body["units"].values():
                for entry in entries:
                    if entry["accn"] == ORIGINAL:
                        del entry[key]
    data = make_inputs(tmp_path, "CRM", [
        filing("listed", "10-K", "2024-12-31", "2025-02-10T14:00:00Z", [(RD, "USD", 60)], start="2024-01-01"),
        filing(ORIGINAL, "10-K", "2025-12-31", "2026-02-10T14:00:00Z", [(RD, "USD", 70)]),
    ], unlisted={ORIGINAL}, edit_facts=edit)
    assert data.unlisted_filings == expected


def test_concept_without_units_in_another_taxonomy_is_skipped(tmp_path):
    def edit(cik, document):
        document["facts"]["dei"] = {"EntityPublicFloat": {"label": "Public float"}}
    data = make_inputs(tmp_path, "CRM", [filing("listed", "10-K", "2025-12-31", "2026-02-10T14:00:00Z", [])],
                       edit_facts=edit)
    assert data.unlisted_filings == ()
