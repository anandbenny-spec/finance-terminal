"""A filed Indian share count needs a second source (#674, RC-1 of Plan 09): the shareholding filing's total, or the count
the filing's own profit and EPS imply. The rows are made up in the shape of filings on dev (named in each test; read 29 Dec
2026), so no fixtures are needed; the last test reads the stored rows through the task on the test database."""
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import psycopg
import pytest
from conftest import dsn
from test_equity_share_basis import MARKET_KEYS, QUARTERS, balance_sheet, prices, rights, us, us_rows

from ft.equity import metrics as mx
from ft.jobs.fetch import HttpClient
from ft.jobs.runner import run
from ft.jobs.tasks.equity_metrics import EquityMetrics, Fetched
from ft.jobs.tasks.equity_us_metrics import UsMetrics

D = date
END = QUARTERS[-1]                       # 31 Mar 2026
T = D(2026, 4, 30)
SHARES = ("shares_today", "market", T)
BOTH, EPS_ONLY, HOLDING_ONLY = (mx.SOURCES_HELD[k] for k in (("eps", "shareholding"), ("eps",), ("shareholding",)))


def quarter(i: int, end: date, shares: str, *, true: str = "1000", profit: str = "20000", eps: str | None = None,
            **more) -> mx.Fin:
    """A quarter filing `shares`; its EPS is the profit over the `true` count unless given ("" files none)."""
    vals = {"revenue": Decimal(400_000), "pat": Decimal(profit), "pat_owners": Decimal(profit),
            "pbt_before_exceptional": Decimal(30_000), "finance_cost": Decimal(10), "other_income": Decimal(5),
            "shares_outstanding": Decimal(shares)}
    if eps != "":
        vals["eps_basic"] = Decimal(eps) if eps else Decimal(profit) / Decimal(true)
    vals.update({k: Decimal(v) for k, v in more.items()})
    return mx.Fin(i, "consolidated", "quarter", mx.month_end(end, -2).replace(day=1), end, vals, {}, "ind_as")


def rows(last: mx.Fin, before: str = "1000") -> list[mx.Fin]:
    return [quarter(i, e, before) for i, e in enumerate(QUARTERS[:3], 1)] + [last, balance_sheet(5, END)]


def holding(total: str, as_of: date = END, i: int = 50, filed: date | None = None) -> mx.Holding:
    at = datetime(filed.year, filed.month, filed.day, tzinfo=UTC) if filed else None
    return mx.Holding(i, as_of, Decimal(total), at)


def values(fins, holdings=(), actions=(), breaks=(), t: date = T) -> dict[tuple, mx.Value]:
    d = mx.Data(mx.Company(1, "x", "operating"), list(fins), prices(t, "80"), list(actions), list(breaks), {},
                list(holdings))
    return {(v.key, v.period_kind, v.period_end): v for v in mx.compute(d, mx.Rules.load())}


def count(last: mx.Fin, holdings=(), before: str = "1000", **more) -> mx.Value:
    return values(rows(last, before), holdings, **more)[SHARES]


def split(ex: date, factor: str = "0.5", kind: str = "bonus", status: str = "applied") -> mx.Action:
    return mx.Action(f"x-{kind}-{ex.isoformat()}", kind, ex, factor=Decimal(factor) if status == "applied" else None,
                     status=status)


# ---------------------------------------------------------------------------------------------- both sources
def test_a_count_misfiled_the_same_way_twice_is_held_with_every_figure_built_on_it():
    """Bajaj Finserv's shape (#223, #671): the previous filings carry the same mistake, so the company's own filings agree
    with each other. The shareholding filing and EPS both say 1,000 shares, not 10."""
    v = values(rows(quarter(4, END, "10"), before="10"), [holding("1000")])
    for key in ("shares_today", "pe_ttm"):              # since #679 the others use the shareholding filing's own count
        assert (v[(key, "market", T)].value, v[(key, "market", T)].held) == (None, BOTH), key
    none = values(rows(quarter(4, END, "10"), before="10"))                 # with no shareholding filing, all are held
    for key in MARKET_KEYS:
        assert (none[(key, "market", T)].value, none[(key, "market", T)].held) == (None, EPS_ONLY), key
    got = v[SHARES].inputs
    assert got["shares_check"]["agrees_with"]["ratio"] == "1.0000"          # the old check alone lets it through
    assert got["shares_sources"]["status"] == "disagrees" and got["shares_sources"]["agrees_with"] == []
    assert got["shares_sources"]["eps"] == {"document_id": 4, "period_end": "2026-03-31", "profit": "20000", "eps": "20",
                                            "shares": "1000", "ratio": "0.0100"}
    assert got["shares_sources"]["shareholding"] == {"document_id": 50, "as_of": "2026-03-31", "filed": "1000",
                                                     "factors": "1", "shares": "1000", "ratio": "0.0100"}


def test_half_the_shares_pass_the_old_band_and_are_held_by_the_two_sources():
    """Apollo Hospitals' filings for March and September 2025: 71.9 million shares against 143.8 million before, a face
    value of 10 filed for 5. A ratio of 0.5 is inside SHARES_BAND, so the market cap would have been half."""
    s = count(quarter(4, END, "500"), [holding("1000")])
    assert s.value is None and s.held == BOTH
    assert s.inputs["shares_check"]["agrees_with"]["ratio"] == "0.5000"


def test_a_right_count_agrees_with_both_and_the_gap_is_15_percent_either_way():
    s = count(quarter(4, END, "1000"), [holding("1000")])
    assert s.value == 1000 and s.inputs["shares_sources"]["agrees_with"] == ["eps", "shareholding"]
    for filed, ok in (("850", True), ("1150", True), ("849", False), ("1151", False)):
        s = count(quarter(4, END, filed), [holding("1000")])
        assert (s.value is not None) is ok, filed


def test_a_count_on_the_basis_of_a_split_just_after_the_period_end_agrees_with_eps_alone():
    """Kotak Mahindra Bank's filing for December 2025, disseminated after its 1:5 split of January 2026: the count and the
    EPS are both on the new basis, the shareholding filing for the period end on the old one. This rule passes it on EPS.
    (The figure stays held by the older check, because a count five times the earlier filings' is out of its band.)"""
    act = split(D(2026, 4, 14), "0.2", "split")
    f = quarter(4, END, "5000", true="5000")
    d = mx.Data(mx.Company(1, "x", "operating"), [], actions=[act], holdings=[holding("1000")])
    c = mx.Calc()
    mx._sources_agree(c, d, f, T)
    assert c.extra["shares_sources"]["status"] == "agrees" and c.extra["shares_sources"]["agrees_with"] == ["eps"]
    assert c.extra["shares_sources"]["shareholding"]["ratio"] == "5.0000"
    assert count(f, [holding("1000")], actions=[act]).held == mx.SHARES_HELD


def test_a_wrong_profit_passes_on_the_shareholding_filing():
    """Tata Motors PV, September 2025: a demerger gain is in the profit but not in the EPS."""
    s = count(quarter(4, END, "1000", profit="760000", eps="-17.5"), [holding("1000")])
    assert s.value == 1000 and s.inputs["shares_sources"]["agrees_with"] == ["shareholding"]


# ---------------------------------------------------------------------------------------------- one source, or none
def test_with_one_source_that_source_decides():
    assert count(quarter(4, END, "1000", eps=""), [holding("1000")]).value == 1000
    assert count(quarter(4, END, "1000")).value == 1000
    assert count(quarter(4, END, "10", eps=""), [holding("1000")], before="10").held == HOLDING_ONLY
    assert count(quarter(4, END, "10"), before="10").held == EPS_ONLY


def test_with_no_source_the_count_is_used_as_before_and_marked_unchecked():
    s = count(quarter(4, END, "1000", eps=""))
    assert s.value == 1000 and s.held is None and s.inputs["shares_sources"] == {"status": "unchecked"}


# ---------------------------------------------------------------------------------------------- what EPS can say
def test_a_profit_line_that_contradicts_the_filing_can_confirm_a_count_but_not_refute_it():
    """Nestlé India files 0 for the owners' profit: the profit for the period ÷ EPS still gives the count. With neither
    line giving it, the profit is what's wrong, so EPS says nothing and the shareholding filing decides."""
    nestle = {"pat_owners": "0", "pat_nci": "0", "profit": "20000000"}
    s = count(quarter(4, END, "1000", **nestle))
    assert s.value == 1000 and s.inputs["shares_sources"]["agrees_with"] == ["eps"]
    s = count(quarter(4, END, "10", **nestle), before="10")
    assert s.value == 10 and s.inputs["shares_sources"] == {"status": "unchecked"}
    assert count(quarter(4, END, "10", **nestle), [holding("1000")], before="10").held == HOLDING_ONLY


def test_a_missing_owners_line_is_treated_the_same_way():
    """HDFC Life's consolidated filing has a profit for the period and no owners' line."""
    f = quarter(4, END, "1000")
    f = replace(f, values={k: v for k, v in f.values.items() if k != "pat_owners"})
    assert count(f).inputs["shares_sources"]["agrees_with"] == ["eps"]


def test_an_eps_too_small_for_its_rounding_is_not_a_source():
    """Adani Enterprises, December 2024: EPS 0.04, so half a paisa of rounding is an eighth of it."""
    tiny = count(quarter(4, END, "1000", profit="20", eps="0.09"))
    assert tiny.inputs["shares_sources"] == {"status": "unchecked"}
    assert count(quarter(4, END, "1000", profit="20", eps="0.10")).held == EPS_ONLY           # 200 shares implied
    assert count(quarter(4, END, "1000", profit="0", eps="20")).inputs["shares_sources"] == {"status": "unchecked"}


# ---------------------------------------------------------------------------------------------- which holding, on what basis
def test_a_holding_from_another_date_is_scaled_by_the_share_actions_between():
    """No EPS, so the shareholding filing decides. A 1:1 bonus between the two dates doubles the count."""
    bonus = split(D(2026, 2, 2))
    before = count(quarter(4, END, "2000", eps=""), [holding("1000", QUARTERS[2])], actions=[bonus])
    assert before.value == 2000 and before.inputs["shares_sources"]["shareholding"]["factors"] == "0.5"
    assert count(quarter(4, END, "2000", eps=""), [holding("1000", QUARTERS[2])]).held == HOLDING_ONLY
    # the holding is the later one: 2,000 after a bonus on 7 Apr is 1,000 at the period end, and 2,000 today
    after = count(quarter(4, END, "1000", eps=""), [holding("2000", D(2026, 4, 15))], actions=[split(D(2026, 4, 7))])
    assert after.value == 2000 and after.inputs["shares_sources"]["shareholding"]["shares"] == "1000"


def test_a_holding_across_a_rights_issue_a_merger_or_an_action_under_review_is_not_compared():
    f, old = quarter(4, END, "1000", eps=""), holding("10", QUARTERS[2])
    assert count(f, [old]).held == HOLDING_ONLY
    ex = D(2026, 1, 5)
    for more in ({"actions": [rights(ex)]}, {"actions": [split(ex, status="held")]},
                 {"breaks": [mx.Break("merger", ex, "curated", curated=True)]},
                 {"actions": [mx.Action("x-merger-2026-01-05", "merger", ex)]}):
        s = count(f, [old], **more)
        assert s.value == 1000 and s.inputs["shares_sources"] == {"status": "unchecked"}, more
    # the next nearest one that can be compared is used
    s = count(f, [old, holding("1000", D(2026, 4, 10), i=51)], actions=[rights(ex)])
    assert s.inputs["shares_sources"]["shareholding"]["document_id"] == 51


def test_the_period_end_s_latest_filed_holding_is_used_and_none_over_a_quarter_away_or_after_the_price_date():
    f = quarter(4, END, "1000", eps="")
    revised = [holding("10", i=60, filed=D(2026, 4, 5)), holding("1000", i=50, filed=D(2026, 4, 20)),
               holding("10", D(2026, 3, 20), i=61)]
    assert count(f, revised).inputs["shares_sources"]["shareholding"]["document_id"] == 50
    for as_of in (END - timedelta(days=101), T + timedelta(days=1)):
        assert count(f, [holding("10", as_of)]).inputs["shares_sources"] == {"status": "unchecked"}, as_of
    assert count(f, [holding("10", END - timedelta(days=100))]).held == HOLDING_ONLY
    assert count(f, [holding("0")]).inputs["shares_sources"] == {"status": "unchecked"}


# ---------------------------------------------------------------------------------------------- the older checks, and the US
def test_a_count_an_older_check_holds_keeps_its_own_reason():
    right = [holding("1000")]
    assert count(quarter(4, END, "10"), right).held == mx.SHARES_HELD
    assert count(quarter(4, END, "10"), right, before="10", actions=[rights(D(2026, 4, 15))]).held == mx.RIGHTS_HELD
    assert count(quarter(4, END, "10"), right, before="10", actions=[split(D(2026, 4, 15), status="held")]).held == \
        "A corporate action since the last filing is under review."


def test_the_us_counts_are_not_checked_against_eps():
    """Boeing, September 2026: preferred dividends come off a small loss before EPS, so profit ÷ EPS gives 446 million
    shares against 792 million on the cover page, in line with the 790 million of the quarter before."""
    fins = us_rows()
    fins[3] = replace(fins[3], values={**fins[3].values, "pat_owners": Decimal(-116), "eps_basic": Decimal("-0.26")})
    s = us(fins, T)[SHARES]
    assert s.value == 1000 and "shares_sources" not in s.inputs


# ---------------------------------------------------------------------------------------------- the task
def _checks(cls, vals: dict[int, list[mx.Value]]) -> dict:
    f = Fetched(companies={i: mx.Company(i, f"co-{i}", "operating") for i in vals}, values=vals)
    f.catalogue = {v.key for vs in vals.values() for v in vs}
    return {c.name: c for c in cls().checks(None, f, 1)}


def test_the_task_warns_with_the_names_of_unchecked_counts_and_the_us_task_has_no_such_check():
    vals = {1: list(values(rows(quarter(4, END, "1000", eps=""))).values()),
            2: list(values(rows(quarter(4, END, "1000"))).values())}
    c = _checks(EquityMetrics, vals)["shares_unchecked"]
    assert (c.passed, c.blocking, c.detail) == (False, False, "share counts with no second source (1): co-1")
    assert _checks(EquityMetrics, {2: vals[2]})["shares_unchecked"].passed
    assert "shares_unchecked" not in _checks(UsMetrics, vals)


JOB, ADMIN = dsn("job_writer"), dsn("postgres")
KEY, SLUG = "test.equity_share_sources", "zz-share-sources"


def _wipe():
    with psycopg.connect(ADMIN, autocommit=True) as c:
        one = f"(select id from core.entity where slug = '{SLUG}')"
        for sql in (f"delete from equity.metric_value where entity_id in {one}",
                    f"delete from equity.shareholding where entity_id in {one}",
                    f"delete from equity.financials where entity_id in {one}",
                    f"delete from equity.filing where entity_id in {one}",
                    f"delete from core.document where entity_id in {one}",
                    f"delete from equity.price_daily where entity_id in {one}",
                    f"delete from equity.company where entity_id in {one}",
                    f"delete from core.entity where slug = '{SLUG}'",
                    f"delete from core.raw_file where object_key = '{SLUG}'",
                    f"delete from ops.alert where task_key = '{KEY}'"):
            c.execute(sql)


def _seed():
    """A lender (no lease check, so no stored file is read) whose two filings carry the same misfiled count, and its
    shareholding filing with the right one."""
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', '#674 test', '{weekly}', '6 days', '10 days', false)
                     on conflict (key) do nothing""", (KEY,))
        job = c.execute("insert into ops.job_run (workflow, trigger, runner) values ('refresh', 'cli', 'local') "
                        "returning id").fetchone()[0]
        tr = c.execute("insert into ops.task_run (job_run_id, task_key, status) values (%s, %s, 'success') returning id",
                       (job, KEY)).fetchone()[0]
        eid = c.execute("""insert into core.entity (kind, slug, name, market, currency, is_published)
                           values ('company', %s, 'Share sources test', 'IN', 'INR', false) returning id""",
                        (SLUG,)).fetchone()[0]
        c.execute("""insert into equity.company (entity_id, fy_end_month, valuation_family, price_exchange)
                     values (%s, 3, 'lender', 'NSE')""", (eid,))
        raw = c.execute("""insert into core.raw_file (object_key, source_id, sha256, bytes, media_type, fetched_at,
                                                      task_run_id)
                           select %s, id, sha256(%s::bytea), 1, 'text/csv', now(), %s from core.source
                            where key = 'nse' returning id""", (SLUG, SLUG, tr)).fetchone()[0]
        c.execute("""insert into equity.price_daily (entity_id, trade_date, exchange, series, close, raw_file_id,
                                                     task_run_id) values (%s, %s, 'NSE', 'EQ', 80, %s, %s)""",
                  (eid, T, raw, tr))

        def doc(kind: str, name: str) -> int:
            return c.execute("""insert into core.document (doc_type, entity_id, title, source_id, external_key, source_url)
                                select %s, %s, 'test', id, %s, 'https://example.invalid/x' from core.source
                                 where key = 'nse' returning id""", (kind, eid, f"{SLUG}-{name}")).fetchone()[0]
        for end in QUARTERS[2:]:
            d = doc("results_xbrl", end.isoformat())
            c.execute("""insert into equity.filing (document_id, entity_id, basis, format, period_end, filed_at, source_url,
                                                    exchange, parse_status)
                         values (%s, %s, 'consolidated', 'nbfc', %s, %s, 'https://example.invalid/x', 'NSE', 'parsed')""",
                      (d, eid, end, datetime(end.year, end.month, end.day, tzinfo=UTC) + timedelta(days=20)))
            c.execute("""insert into equity.financials (document_id, entity_id, basis, period_start, period_end, period_kind,
                                                        pat, pat_owners, eps_basic, shares_outstanding)
                         values (%s, %s, 'consolidated', %s, %s, 'quarter', 20000, 20000, 20, 10)""",
                      (d, eid, mx.month_end(end, -2).replace(day=1), end))
        d = doc("shareholding_xbrl", "holding")
        c.execute("""insert into equity.shareholding (document_id, entity_id, as_of, promoter_pct, total_shares, filed_at,
                                                      source_url, exchange)
                     values (%s, %s, %s, 50, 1000, '2026-04-20', 'https://example.invalid/x', 'NSE')""", (d, eid, END))


@pytest.mark.db
def test_the_task_reads_the_stored_holdings_and_stores_the_count_as_held():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"a database-only task fetched {request.url}")

    def no_storage():
        raise AssertionError("a lender has no lease check, so no file is read")
    _wipe()
    try:
        _seed()
        now = datetime(2026, 5, 2, 6, 0, tzinfo=UTC)
        task = type("ShareSourcesTask", (EquityMetrics,), {"key": KEY})()
        task.workflows = ("refresh",)
        http = HttpClient(transport=httpx.MockTransport(refuse), sleep=lambda s: None, clock=lambda: now)
        assert run(JOB, "refresh", [task], only=KEY, force=True, http=http, storage=no_storage, clock=lambda: now) == 0
        with psycopg.connect(ADMIN) as c:
            got = c.execute("""select v.metric_key, v.value, v.held_reason, v.inputs from equity.metric_value v
                                 join core.entity e on e.id = v.entity_id where e.slug = %s and v.period_kind = 'market'
                                  and v.metric_key in ('shares_today', 'market_cap')""", (SLUG,)).fetchall()
        # The results count stays held. Market cap counts the shareholding filing's 1,000 shares at 80 (#679), so it isn't.
        assert {k: (v, h) for k, v, h, _ in got} == {"shares_today": (None, BOTH), "market_cap": (Decimal(80000), None)}
        src = next(i for k, _, _, i in got if k == "shares_today")["shares_sources"]
        assert src["shareholding"]["shares"] == src["eps"]["shares"] == "1000"
    finally:
        _wipe()
