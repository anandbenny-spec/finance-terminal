"""equity.valuation and equity.snapshot (job 2A-15; Spec 02A §3.2, §5.7, §5.9): the screener row's columns, picks, notes and
rules, the round-trip check, the quarter-of-companies rule, and both tasks through the runner against the test database as
job_writer (runs and grid written, a re-run changing nothing, the grid replaced and never appended, a failing blocking check
rolling the load back).

The valuation task's inputs are built from the engine on the worked example's synthetic company (test_equity_valuation):
the assemble step has its own tests (test_equity_assemble, test_equity_reverse), so the task test replaces only `fetch`."""
import itertools
import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from banned_words import banned_words_in
from conftest import dsn
from psycopg.types.json import Jsonb
from test_equity_reverse import shaped
from test_equity_valuation import SETTINGS, company, market

from ft.equity import snapshot as sn
from ft.equity.valuation import Input, default_run, per_share, prepare, reverse_dcf, scenario_grid
from ft.equity.valuation import reverse as R
from ft.equity.valuation.model import MODEL_VERSION
from ft.jobs.runner import run
from ft.jobs.tasks import equity_valuation as ev
from ft.jobs.tasks.equity_snapshot import EquitySnapshot
from ft.jobs.tasks.equity_valuation import (
    CompanyRuns,
    EquityValuation,
    Fetched,
    Stored,
    _plain,
    from_result,
    from_run,
    round_trip,
)

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
D = date
DAY = D(2026, 10, 30)
NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
_n = itertools.count(1)
CR = Decimal(10_000_000)


def q(sql, *a):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        cur = c.execute(sql, a)
        return cur.fetchall() if cur.description else []


# ---------------------------------------------------------------------------------------------- the snapshot row
def row(key, basis, kind, end, value=None, held=None, **inputs):
    return (key, basis, kind, end), (value, held, inputs)


def rows(*items):
    return dict(items)


KINDS = {"ebit_margin": None, "beta_bottom_up": "derived", "roa": "annualised", "debt_to_equity": None}


def solved(result="0.08", delivered="0.10"):
    return sn.Run("solved", None, Decimal(result), Decimal(delivered), None)


def test_a_row_takes_the_market_figures_at_the_date_and_the_latest_period_for_the_rest():
    metrics = rows(
        row("market_cap", "none", "market", DAY, Decimal(500), price={"close": "125.50", "trade_date": "2026-10-30"}),
        row("market_cap", "none", "market", D(2026, 10, 23), Decimal(400)),                  # an older price date: not used
        row("shares_today", "none", "market", DAY, Decimal(4)),
        row("pb", "consolidated", "market", DAY, Decimal("3.2")),
        row("beta_bottom_up", "none", "market", DAY, Decimal("1.1")),
        row("roe", "consolidated", "year", D(2025, 3, 31), Decimal("0.14")),
        row("roe", "consolidated", "year", D(2026, 3, 31), Decimal("0.16")),                # the latest year wins
        row("ebit_margin", "consolidated", "ttm", D(2026, 6, 30), Decimal("0.21")),
        row("debt_to_equity", "standalone", "instant", D(2026, 6, 30), Decimal("0.5")),
        row("debt_to_equity", "consolidated", "instant", D(2026, 6, 30), Decimal("0.7")),   # same period: consolidated wins
    )
    r = sn.build("operating", DAY, metrics, KINDS, Decimal("52.5"), solved(), None)
    v = r.values
    assert v["price"] == Decimal("125.50") and v["price_date"] == DAY
    assert (v["market_cap"], v["shares"], v["pb"], v["beta"]) == (Decimal(500), Decimal(4), Decimal("3.2"), Decimal("1.1"))
    assert (v["roe"], v["ebit_margin"], v["debt_to_equity"]) == (Decimal("0.16"), Decimal("0.21"), Decimal("0.7"))
    assert v["promoter_pct"] == Decimal("52.5")
    assert (v["implied_growth"], v["delivered_growth"]) == (Decimal("0.08"), Decimal("0.10"))
    assert r.notes["beta"] == {"label": "derived"}                                # the catalogue's label
    assert r.notes["implied_growth"] == {"label": sn.MODEL_LABEL}


def test_a_held_figure_is_null_with_its_reason_and_the_na_prefix_removed():
    metrics = rows(row("market_cap", "none", "market", DAY, Decimal(500), price={"close": "10", "trade_date": "2026-10-30"}),
                   row("pe_ttm", "consolidated", "market", DAY, None, "Profit over the last four quarters isn't positive."),
                   row("ev_ebit_ttm", "consolidated", "market", DAY, None, "N/A: a lender has no EBIT."))
    r = sn.build("operating", DAY, metrics, KINDS, None, solved(), None)
    assert r.values["pe_ttm"] is None and r.notes["pe_ttm"]["reason"] == "Profit over the last four quarters isn't positive."
    assert r.values["ev_ebit"] is None and r.notes["ev_ebit"]["reason"] == "a lender has no EBIT."
    assert r.values["promoter_pct"] is None and r.notes["promoter_pct"]["reason"] == sn.NO_SHAREHOLDING
    assert r.values["roe"] is None and r.notes["roe"]["reason"] == "Roe isn't stored."      # a missing row has a reason too


def test_the_stored_label_of_a_figure_joins_the_catalogue_label():
    metrics = rows(row("market_cap", "none", "market", DAY, Decimal(5), price={"close": "1", "trade_date": "2026-10-30"}),
                   row("debt_to_equity", "consolidated", "instant", D(2026, 6, 30), Decimal("0.7"),
                       label="excluding lease liabilities (not in results filings)"))
    r = sn.build("operating", DAY, metrics, {"debt_to_equity": "derived"}, None, solved(), None)
    assert r.notes["debt_to_equity"]["label"] == "derived; excluding lease liabilities (not in results filings)"


def test_each_family_carries_only_its_own_model_columns_with_a_reason_for_the_other():
    base = rows(row("market_cap", "none", "market", DAY, Decimal(5), price={"close": "1", "trade_date": "2026-10-30"}))
    op = sn.build("operating", DAY, base, KINDS, None, solved(), None)
    assert op.values["implied_roe"] is None and op.notes["implied_roe"]["reason"] == sn.NOT_LENDER
    lender = sn.build("lender", DAY, base, KINDS, None, None, solved("0.15", "0.13"))
    assert lender.values["implied_roe"] == Decimal("0.15") and lender.values["delivered_roe"] == Decimal("0.13")
    assert lender.values["implied_growth"] is None and lender.notes["implied_growth"]["reason"] == sn.NOT_OPERATING
    na = sn.Run("not_applicable", "Book value doesn't capture an insurer's value; embedded value is v2.", None, None,
                "The delivered figure is held.")
    insurer = sn.build("insurer", DAY, base, KINDS, None, na, None)
    assert insurer.values["implied_growth"] is None
    assert insurer.notes["implied_growth"]["reason"] == na.reason and insurer.notes["delivered_growth"]["reason"]
    unrun = sn.build("operating", DAY, base, KINDS, None, None, None)
    assert unrun.notes["implied_growth"]["reason"] == sn.NO_RUN


def test_a_no_solution_run_stores_its_sentence_and_the_delivered_figure_stays():
    base = rows(row("market_cap", "none", "market", DAY, Decimal(5), price={"close": "1", "trade_date": "2026-10-30"}))
    run_ = sn.Run("no_solution", "The price implies growth above 50% a year.", None, Decimal("0.1"), None)
    r = sn.build("operating", DAY, base, KINDS, None, run_, None)
    assert r.values["implied_growth"] is None and r.values["delivered_growth"] == Decimal("0.1")
    assert r.notes["implied_growth"] == {"label": sn.MODEL_LABEL, "reason": "The price implies growth above 50% a year."}


def test_every_note_the_snapshot_writes_passes_the_banned_words_scan():
    text = [sn.NO_PRICE, sn.NO_SHAREHOLDING, sn.NOT_LENDER, sn.NOT_OPERATING, sn.NO_RUN, sn.MODEL_LABEL]
    assert not [w for t in text for w in banned_words_in(t)]


def test_the_snapshot_columns_are_the_tables_columns():
    cols = {r[0] for r in q("""select column_name from information_schema.columns
                                where table_schema = 'equity' and table_name = 'screener_snapshot'""")}
    assert set(sn.COLUMNS) | {"snapshot_date", "entity_id", "valuation_family", "notes"} == cols
    assert set(sn.METRIC_COLUMNS) | {"price", "price_date", "promoter_pct", "implied_growth", "delivered_growth",
                                     "implied_roe", "delivered_roe"} == set(sn.COLUMNS)


# ---------------------------------------------------------------------------------------------- the valuation checks
def synthetic(slug: str, eid: int, target_growth: str | None = "0.08", *, price=None, family="operating",
              base=None) -> CompanyRuns:
    """Runs from the engine on the worked example's company (or `base`), priced so that its reverse DCF solves at the
    target growth (or at `price`, e.g. a price above the range)."""
    c, m = base or company(key=slug, family=family), market()
    if price is None:
        d, _, _ = prepare(c, m, SETTINGS)
        price = per_share(d, Decimal(target_growth)).quantize(Decimal("0.01"))
    p = Input.of(Decimal(price), "money", DAY, "test")
    delivered = Input.of(Decimal("0.10"), "fraction", DAY, "test", years=5)
    rev = reverse_dcf(c, m, SETTINGS, p, delivered)
    rev.inputs["delivered_years"] = 5
    co = CompanyRuns(eid, slug, family, DAY, [from_run(rev)], company=c)
    if family == "operating":
        co.runs.append(from_result(default_run(c, m, SETTINGS), p.value))
        co.grid = scenario_grid(c, m, SETTINGS).cells
    return co


def test_the_engines_reverse_dcf_on_the_worked_example_solves_and_round_trips():
    co = synthetic("a", 1)
    rev = co.runs[0]
    assert rev.status == "solved" and abs(rev.result - Decimal("0.08")) <= Decimal("0.0001")
    assert round_trip(co, market(), SETTINGS, rev) is None
    assert len(co.grid) == 15 * 5 * 5 and co.runs[1].kind == "dcf_default" and co.runs[1].status == "solved"


def test_a_run_whose_implied_growth_does_not_match_its_price_fails_the_round_trip():
    co = synthetic("a", 1)
    rev = co.runs[0]
    rev.result = Decimal("0.09")                                              # a result the price doesn't give
    why = round_trip(co, market(), SETTINGS, rev)
    assert why is not None


def test_more_than_a_quarter_of_the_operating_companies_without_a_solution_fails_the_check():
    t = EquityValuation()
    fine = [synthetic(f"s{k}", k) for k in range(3)]
    high = synthetic("x", 9, price=Decimal(10) ** 9)                           # far above the range: no solution
    assert high.runs[0].status == "no_solution" and high.runs[0].reason
    f = Fetched(DAY, market(), fine + [high])
    got = {c.name: c for c in t.checks(None, f, 1)}
    assert got["quarter_rule"].passed and got["lead_runs"].passed and got["round_trip"].passed    # 1 of 4: allowed
    f = Fetched(DAY, market(), fine[:2] + [high, synthetic("y", 10, price=Decimal(10) ** 9)])
    got = {c.name: c for c in t.checks(None, f, 1)}
    assert not got["quarter_rule"].passed and "2 of 4" in got["quarter_rule"].detail


# ---------------------------------------------------------------------------------------------- quarter rule (#354)
def near_cost(slug: str, eid: int) -> CompanyRuns:
    """#354's case: 0.5 points over its WACC, priced at twice its value at +50% (test_equity_reverse's `shaped`)."""
    c = shaped("1.04", "0.25", key=slug)
    d, _, _ = prepare(c, market(), SETTINGS)
    co = synthetic(slug, eid, price=(per_share(d, R.HIGH) * 2).quantize(Decimal("0.01")), base=c)
    assert (co.runs[0].status, co.runs[0].inputs["outcome"]) == ("no_solution", "return_near_cost")
    return co


def stub(eid: int, outcome: str) -> CompanyRuns:
    """An operating company with only its reverse-DCF row, for the rule's arithmetic (no engine needed)."""
    status = "not_applicable" if outcome == "not_applicable" else "no_solution"
    r = Stored("reverse_dcf", status, "A reason.", Decimal(100), None, None, None, {"outcome": outcome}, MODEL_VERSION)
    return CompanyRuns(eid, f"c{eid}", "operating", DAY, [r])


def quarter_rule(companies):
    return {c.name: c for c in EquityValuation().checks(None, Fetched(DAY, market(), companies), 1)}["quarter_rule"]


def test_near_cost_companies_count_toward_the_half_but_not_the_quarter():
    """2 of 4 near-cost: the rule before #354 failed this; now only the half counts them, and 2 of 4 is half."""
    fine = [synthetic(f"s{k}", k) for k in range(3)]
    two = quarter_rule(fine[:2] + [near_cost("n1", 11), near_cost("n2", 12)])
    assert two.passed and two.blocking
    assert two.detail.startswith("0 of 4 operating companies have an unexplained no-solution")
    assert two.detail.endswith(". 2 of 4 have no solution of any kind: n1 (return_near_cost); n2 (return_near_cost)")
    three = quarter_rule(fine[:1] + [near_cost(f"n{k}", 10 + k) for k in range(3)])
    assert not three.passed and "3 of 4 have no solution of any kind" in three.detail and "more than half" in three.detail
    mixed = quarter_rule(fine[:2] + [near_cost("n1", 11), synthetic("x", 9, price=Decimal(10) ** 9)])
    assert mixed.passed and mixed.detail.startswith(
        "1 of 4 operating companies have an unexplained no-solution (the price outside the range): x. 2 of 4")


@pytest.mark.parametrize("unexplained,explained,ok", [
    (0, 8, True),       # dev's run of 1 Nov: 4 near-cost, 1 return below cost, 3 growth lowers value
    (1, 8, True),       # the same plus a ninth company above the range at a healthy return (production's 8 Nov
    #                     run failed at 9 of 35; its ninth isn't read yet)
    (8, 8, True),       # 8 unexplained of 35 is not more than a quarter; 16 in all is not more than half
    (9, 8, False),      # 9 of 35 unexplained: more than a quarter
    (0, 17, True),      # 17 of 35 explained: not more than half
    (0, 18, False),     # 18 of 35: more than half, though all are explained (an input lowering every return)
])
def test_the_two_tripwires_on_thirty_five_operating_companies(unexplained, explained, ok):
    kinds = ["return_near_cost", "return_below_cost", "growth_lowers_value", "tax_fade"]
    cos = [stub(k, "above_range" if k % 2 else "below_range") for k in range(unexplained)]
    cos += [stub(100 + k, kinds[k % 4]) for k in range(explained)]
    cos += [stub(200 + k, "not_applicable") for k in range(35 - len(cos))]
    got = quarter_rule(cos)
    assert got.passed is ok and got.detail.startswith(f"{unexplained} of 35 operating companies")
    assert f". {unexplained + explained} of 35 have no solution of any kind" in got.detail


def test_a_no_solution_the_engine_doesnt_name_as_explained_counts_as_unexplained():
    """Fails closed: an outcome outside the engine's explained list (a new one, or none stored) counts toward the quarter."""
    for odd in ("something_new", None):
        cos = [stub(1, odd), stub(2, odd)] + [stub(10 + k, "not_applicable") for k in range(5)]
        got = quarter_rule(cos)
        assert not got.passed and got.detail.startswith("2 of 7 operating companies have an unexplained no-solution")
    assert quarter_rule([stub(1, "something_new")] + [stub(10 + k, "not_applicable") for k in range(3)]).passed


def test_a_company_without_its_lead_run_fails_the_lead_run_check():
    t = EquityValuation()
    bare = CompanyRuns(5, "bare", "operating", DAY)
    got = {c.name: c for c in t.checks(None, Fetched(DAY, market(), [synthetic("a", 1), bare]), 1)}
    assert not got["lead_runs"].passed and "bare" in got["lead_runs"].detail


def test_every_no_solution_sentence_the_engine_writes_passes_the_banned_words_scan():
    runs = [synthetic("a", 1, price=Decimal(10) ** 9).runs[0], synthetic("b", 2, price="0.01").runs[0]]
    assert {r.status for r in runs} == {"no_solution"}
    assert not [w for r in runs for w in banned_words_in(r.reason)]


# ---------------------------------------------------------------------------------------------- through the runner
def wipe():
    co = "(select id from core.entity where slug like 'vt%x%-%')"
    run_ids = f"(select id from equity.valuation_run where entity_id in {co})"
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"delete from equity.valuation_scenario where run_id in {run_ids}")
        c.execute(f"delete from equity.valuation_run where entity_id in {co}")
        c.execute(f"delete from equity.screener_snapshot where entity_id in {co}")
        c.execute(f"delete from equity.metric_value where entity_id in {co}")
        c.execute(f"delete from equity.price_daily where entity_id in {co}")
        c.execute(f"delete from equity.company where entity_id in {co}")
        c.execute("delete from core.entity where slug like 'vt%x%-%'")
        c.execute("delete from core.raw_file where object_key like 'test/vt%x%-prices'")



@pytest.fixture(scope="module", autouse=True)
def clean_up():
    wipe()
    yield
    wipe()


class World:
    def __init__(self, key: str):
        self.key = key
        self.p = f"vt{next(_n)}x{datetime.now().strftime('%H%M%S%f')}"
        with psycopg.connect(ADMIN, autocommit=True) as c:
            c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                         values (%s, 'test', 'valuation test', '{weekly}', '6 days', '10 days', false)
                         on conflict (key) do nothing""", (key,))
            job = c.execute("insert into ops.job_run (workflow, trigger, runner) values ('weekly', 'cli', 'local') "
                            "returning id").fetchone()[0]
            self.tr = c.execute("insert into ops.task_run (job_run_id, task_key, status) values (%s, %s, 'success') "
                                "returning id", (job, key)).fetchone()[0]
            self.raw = c.execute(
                """insert into core.raw_file (object_key, source_id, sha256, bytes, media_type, fetched_at, task_run_id)
                   values (%s, (select id from core.source where key = 'nse'), sha256(%s::bytea), 0, 'text/csv', now(), %s)
                   returning id""", (f"test/{self.p}-prices", self.p, self.tr)).fetchone()[0]

    def company(self, name: str, family="operating") -> tuple[int, str]:
        slug = f"{self.p}-{name}"
        with psycopg.connect(ADMIN, autocommit=True) as c:
            eid = c.execute("""insert into core.entity (kind, slug, name, market, currency, is_published)
                               values ('company', %s, %s, 'IN', 'INR', true) returning id""", (slug, name)).fetchone()[0]
            c.execute("""insert into equity.company (entity_id, nse_symbol, price_exchange, valuation_family)
                         values (%s, %s, 'NSE', %s)""", (eid, name.upper(), family))
        return eid, slug

    def price(self, eid: int, day: date, close="100"):
        q("""insert into equity.price_daily (entity_id, trade_date, exchange, series, open, high, low, close, prev_close,
                                            raw_file_id, task_run_id)
             values (%s, %s, 'NSE', 'EQ', %s, %s, %s, %s, %s, %s, %s)""", eid, day, close, close, close, close, close,
          self.raw, self.tr)

    def metric(self, eid, key, basis, kind, end, value=None, held=None, inputs=None):
        q("""insert into equity.metric_value (entity_id, metric_key, basis, period_kind, period_end, value, held_reason,
                                              inputs) values (%s, %s, %s, %s, %s, %s, %s, %s)
             on conflict (entity_id, metric_key, basis, period_kind, period_end) do update
                set value = excluded.value, held_reason = excluded.held_reason, inputs = excluded.inputs""",
          eid, key, basis, kind, end, value, held, json.dumps(inputs) if inputs else None)


def go(task, key, now=NOW):
    return run(JOB, "weekly", [task], force=True, clock=lambda: now)


def last_run(key):
    return q("select status, rows_written, checks from ops.task_run where task_key = %s order by id desc limit 1", key)[0]


def check(checks, name):
    return next(c for c in checks if c["name"] == name)


def valuation_task(key: str, build):
    """EquityValuation with `fetch` replaced: `build(task)` returns the Fetched (the assemble step has its own tests)."""
    class T(EquityValuation):
        pass
    T.key = key

    def fetch(self, ctx):
        return build(self)
    T.fetch = fetch
    t = T()
    t.workflows = ("weekly",)
    return t


def test_a_full_pass_writes_the_runs_and_the_grid_and_a_rerun_changes_nothing():
    key = "test.valuation_a"
    w = World(key)
    ids = [w.company(n)[0] for n in ("a", "b")]
    lender_id = w.company("l", "lender")[0]
    cos = [synthetic(f"s{k}", e) for k, e in enumerate(ids)]
    t = valuation_task(key, lambda self: Fetched(DAY, market(), cos))
    go(t, key)
    status, rows_written, checks = last_run(key)
    assert status == "success" and rows_written == 2 * 2 + 2 * 375
    assert q("select kind, status, as_of from equity.valuation_run where entity_id = any(%s) order by 1", ids)[0][2] == DAY
    assert {r[0] for r in q("select distinct kind from equity.valuation_run where entity_id = any(%s)", ids)} == \
        {"reverse_dcf", "dcf_default"}
    assert q("""select count(*) from equity.valuation_scenario s join equity.valuation_run r on r.id = s.run_id
                 where r.entity_id = any(%s)""", ids)[0][0] == 2 * 375
    assert q("select count(*) from equity.valuation_run where entity_id = %s", lender_id)[0][0] == 0
    assert check(checks, "quarter_rule")["passed"] and check(checks, "round_trip")["passed"]
    before = q("select id, inputs::text, result from equity.valuation_run where entity_id = any(%s) order by id", ids)
    go(t, key)
    status, rows_written, checks = last_run(key)
    assert status == "success" and rows_written == 0                             # unchanged inputs: nothing written
    assert q("select id, inputs::text, result from equity.valuation_run where entity_id = any(%s) order by id", ids) \
        == before


def test_grid_only_loader_revision_and_unchanged_rerun_have_consistent_tokens():
    with psycopg.connect(ADMIN) as conn:
        try:
            eid = conn.execute("""insert into core.entity(kind,slug,name,market,currency,is_published)
                values ('company','vt-fq01-revision','Synthetic revision','IN','INR',true) returning id""").fetchone()[0]
            conn.execute("insert into equity.company(entity_id,valuation_family,price_exchange) values (%s,'operating','NSE')", (eid,))
            conn.execute("update core.field_policy set status='labelled', label='model-implied' where field_key='equity.dcf_scenario'")
            co = synthetic("vt-fq01-revision", eid)
            fetched = Fetched(DAY, market(), [co])
            task = EquityValuation()
            task.load(conn, fetched, None)

            def tokens():
                conn.execute("set local role anon")
                try:
                    baseline = conn.execute("""select revision_key, result from api.company_valuation
                        where slug=%s and kind='dcf_default'""", (co.slug,)).fetchone()
                    grid = conn.execute("select distinct revision_key from api.valuation_scenarios where slug=%s",
                                        (co.slug,)).fetchall()
                    assert baseline[0] and baseline[1] is not None and grid == [(baseline[0],)]
                    return baseline[0]
                finally:
                    conn.execute("reset role")

            first = tokens()
            assert task.load(conn, fetched, None) == 0
            assert tokens() == first
            cell = next(c for c in co.grid if c.value_per_share is not None)
            co.grid = tuple(replace(c, value_per_share=c.value_per_share + Decimal(1)) if c is cell else c for c in co.grid)
            task.load(conn, fetched, None)
            assert task.result["runs_updated"] == 0
            assert task.result["scenarios_written"] == len(co.grid)
            assert tokens() != first
        finally:
            conn.rollback()


@pytest.mark.db
@pytest.mark.parametrize("debt_free", [False, True])
def test_missing_cagr_run_publishes_independent_grid_with_complete_fixed_inputs(debt_free):
    with psycopg.connect(ADMIN) as conn:
        try:
            eid = conn.execute("""insert into core.entity(kind,slug,name,market,currency,is_published)
                values ('company','vt-fq01-no-cagr','Synthetic missing CAGR','IN','INR',true) returning id""").fetchone()[0]
            conn.execute("insert into equity.company(entity_id,valuation_family,price_exchange) values (%s,'operating','NSE')", (eid,))
            conn.execute("update core.field_policy set status='labelled', label='model-implied' where field_key in "
                         "('equity.dcf_scenario','equity.beta','equity.cost_of_debt')")
            slug = "vt-fq01-no-cagr"
            c = company(key=slug, revenue_cagr_3y=Input.withheld("Historical growth missing.", "fraction", "test"))
            m = market()
            if debt_free:
                c = replace(c, debt=Input.of(0, 'money', DAY, 'test'))
                conn.execute("update core.field_policy set status='hidden' where field_key='equity.cost_of_debt'")
            base = default_run(c, m, SETTINGS)
            assert base.status == "not_applicable" and "drivers" not in base.inputs
            grid = scenario_grid(c, m, SETTINGS)
            co = CompanyRuns(eid, c.key, c.family, DAY, [from_result(base, Decimal(100))], grid.cells)
            EquityValuation().load(conn, Fetched(DAY, m, [co]), None)
            conn.execute("set local role anon")
            baseline = conn.execute("""select state,result,revision_key from api.company_valuation
                where slug=%s and kind='dcf_default'""", (c.key,)).fetchone()
            assert baseline[:2] == ('not_applicable', None) and baseline[2]
            actual = conn.execute("""select count(*), count(value_per_share), count(distinct revision_key), min(revision_key)
                from api.valuation_scenarios where slug=%s""", (c.key,)).fetchone()
            assert actual == (len(grid.cells), sum(cell.value_per_share is not None for cell in grid.cells), 1, baseline[2])
        finally:
            conn.rollback()



@pytest.mark.db
@pytest.mark.parametrize("mkt", ["IN", "US"])
def test_published_dcf_values_replay_the_engine_and_forged_values_are_held(mkt):
    """FQ-01 P1 (25 Dec 2026): the views publish a baseline or a grid cell only when it is dcf-1's own output for its
    stored operands and coordinates, rounded to cents, and the baseline only when its stored projection rounds to it.
    The witnesses: a result or a cell replaced alone, a result replaced with its projection copy, and stale results and
    cells left beside a rerun's new evidence. Every genuine cell of the engine's grid still publishes."""
    slug = f"vt-fq01-replay-{mkt.lower()}"
    currency = {"IN": "INR", "US": "USD"}[mkt]
    with psycopg.connect(ADMIN) as conn:
        try:
            eid = conn.execute("""insert into core.entity(kind,slug,name,market,currency,is_published)
                values ('company',%s,'Synthetic replay',%s,%s,true) returning id""", (slug, mkt, currency)).fetchone()[0]
            conn.execute("insert into equity.company(entity_id,valuation_family,price_exchange) values (%s,'operating',%s)",
                         (eid, "NSE" if mkt == "IN" else "NASDAQ"))
            conn.execute("update core.field_policy set status='labelled', label='model-implied' where field_key in "
                         "('equity.dcf_scenario','equity.beta','equity.cost_of_debt')")
            c = replace(company(key=slug), market=mkt, currency=currency)
            m = replace(market(), market=mkt, currency=currency)

            def runs(base):
                d, _, _ = prepare(base, m, SETTINGS)
                price = Input.of(per_share(d, Decimal("0.08")).quantize(Decimal("0.01")), "money", DAY, "test")
                return CompanyRuns(eid, slug, "operating", DAY, [from_result(default_run(base, m, SETTINGS), price.value)],
                                   scenario_grid(base, m, SETTINGS).cells, company=base)

            co = runs(c)
            EquityValuation().load(conn, Fetched(DAY, m, [co]), None)
            base = co.runs[0]
            valued = [cell for cell in co.grid if cell.value_per_share is not None]
            first = valued[0]

            def published():
                conn.execute("set local role anon")
                try:
                    baseline = conn.execute("""select state,result from api.company_valuation
                        where slug=%s and kind='dcf_default'""", (slug,)).fetchone()
                    cells = {(g, mg, w): v for g, mg, w, v in conn.execute(
                        """select growth,ebit_margin,wacc,value_per_share from api.valuation_scenarios where slug=%s""",
                        (slug,)).fetchall()}
                    return baseline, cells
                finally:
                    conn.execute("reset role")

            def cell_value(cells, cell):
                return next(v for (g, mg, w), v in cells.items()
                            if g == cell.growth and abs(mg - cell.ebit_margin) < Decimal("1e-20") and abs(w - cell.wacc) < Decimal("1e-20"))

            def forge(sql, *args):
                conn.execute(sql, args)

            run_sql = "update equity.valuation_run set {} where entity_id=%s and kind='dcf_default'"
            cell_sql = """update equity.valuation_scenario set value_per_share=%s where run_id=(select id from equity.valuation_run
                          where entity_id=%s and kind='dcf_default') and growth=%s and ebit_margin=%s and wacc=%s"""

            # Control: the genuine baseline and every genuine cell publish.
            baseline, cells = published()
            assert baseline == ('value', base.result)
            assert sum(v is not None for v in cells.values()) == len(valued)
            assert all(cell_value(cells, cell) == cell.value_per_share for cell in valued)

            # The baseline replaced alone is held; the grid is unaffected.
            forge(run_sql.format("result=12345.67"), eid)
            baseline, cells = published()
            assert baseline[1] is None and baseline[0] != 'value'
            assert sum(v is not None for v in cells.values()) == len(valued)

            # The baseline replaced together with its projection copy is still held: the replay disagrees.
            forge(run_sql.format("result=12345.67, inputs=jsonb_set(inputs,'{projection,per_share}','\"12345.67\"')"), eid)
            assert published()[0][1] is None
            forge(run_sql.format("result=%s, inputs=%s"), base.result, Jsonb(_plain(base.inputs)), eid)
            assert published()[0] == ('value', base.result)

            # A projection copy that no longer rounds to the result holds the baseline too.
            forge(run_sql.format("inputs=jsonb_set(inputs,'{projection,per_share}','\"1.004\"')"), eid)
            assert published()[0][1] is None
            forge(run_sql.format("inputs=%s"), Jsonb(_plain(base.inputs)), eid)

            # One cell replaced alone is held; the baseline and every other cell still publish.
            forge(cell_sql, Decimal("54321.09"), eid, first.growth, first.ebit_margin, first.wacc)
            baseline, cells = published()
            assert baseline == ('value', base.result)
            assert cell_value(cells, first) is None
            assert sum(v is not None for v in cells.values()) == len(valued) - 1
            forge(cell_sql, first.value_per_share, eid, first.growth, first.ebit_margin, first.wacc)

            # Stale results and cells beside a rerun's new evidence (more shares) are held, baseline and grid alike.
            fresh = runs(replace(c, shares=Input.of(c.shares.value * 2, 'shares', DAY, 'test')))
            forge(run_sql.format("inputs=%s"), Jsonb(_plain(fresh.runs[0].inputs)), eid)
            baseline, cells = published()
            assert baseline[1] is None and sum(v is not None for v in cells.values()) == 0
            # The same rerun loaded whole publishes its own values.
            EquityValuation().load(conn, Fetched(DAY, m, [fresh]), None)
            baseline, cells = published()
            assert baseline == ('value', fresh.runs[0].result)
            assert sum(v is not None for v in cells.values()) == sum(cell.value_per_share is not None for cell in fresh.grid)
        finally:
            conn.rollback()


@pytest.mark.db
def test_inconsistent_dcf_assumptions_and_off_setting_cells_hold_real_loader_output():
    slug = "vt-fq01-evidence"
    with psycopg.connect(ADMIN) as conn:
        try:
            eid = conn.execute("""insert into core.entity(kind,slug,name,market,currency,is_published)
                values ('company',%s,'Synthetic evidence','IN','INR',true) returning id""", (slug,)).fetchone()[0]
            conn.execute("insert into equity.company(entity_id,valuation_family,price_exchange) values (%s,'operating','NSE')", (eid,))
            conn.execute("update core.field_policy set status='labelled' where field_key in "
                         "('equity.dcf_scenario','equity.beta','equity.cost_of_debt')")
            co = synthetic(slug, eid)
            EquityValuation().load(conn, Fetched(DAY, market(), [co]), None)
            base = next(run for run in co.runs if run.kind == 'dcf_default')

            def published():
                conn.execute("set local role anon")
                try:
                    baseline = conn.execute("""select state,result from api.company_valuation
                        where slug=%s and kind='dcf_default'""", (slug,)).fetchone()
                    scenarios = conn.execute("""select count(value_per_share), count(scenario_axes)
                        from api.valuation_scenarios where slug=%s""", (slug,)).fetchone()
                    return baseline, scenarios
                finally:
                    conn.execute("reset role")

            assert published() == (('value', base.result), (len(co.grid), len(co.grid)))
            corruptions = [
                ('drivers', 'margin', '0.99'), ('drivers', 'tax_effective', '0.99'),
                ('drivers', 'sales_to_capital', '99'), ('capital', 'cost_of_equity', None),
                ('capital', 'weight_equity', 1e308), ('capital', 'weight_debt', '0.5'),
                ('capital', 'cost_of_debt', '0.50'), ('capital', 'cost_of_debt_raw', None),
                ('settings', 'max_effective_tax', None), ('settings', 'kd_spread', '0'),
                ('settings', 'growth_clamp', ['-2', '0.25']), ('settings', 'grid_growth', ['-2', '0.1']),
                ('settings', 'grid_margin_steps', {}), ('settings', 'grid_wacc_steps', []),
                ('company', 'key', 'another-company'),
            ]
            payloads = []
            for section, field, value in corruptions:
                changed = deepcopy(base.inputs)
                changed[section][field] = value
                payloads.append(((section, field), changed))
            changed = deepcopy(base.inputs)
            changed['capital']['wacc'] = changed['drivers']['wacc'] = '0.50'
            payloads.append(('both WACC copies', changed))
            changed = deepcopy(base.inputs)
            del changed['settings']
            payloads.append(('missing settings', changed))
            for label, payload in payloads:
                conn.execute("update equity.valuation_run set inputs=%s where entity_id=%s and kind='dcf_default'", (Jsonb(payload), eid))
                assert published() == (('not_applicable', None), (0, 0)), label
            conn.execute("update equity.valuation_run set inputs=%s where entity_id=%s and kind='dcf_default'", (Jsonb(base.inputs), eid))
            for growth, margin, wacc in [('-2', '0.20', '0.12'), ('0.123', '0.20', '0.12'), ('0.10', '0.99', '0.12'), ('0.10', '0.20', '0.99')]:
                conn.execute("""insert into equity.valuation_scenario(run_id,growth,ebit_margin,wacc,value_per_share)
                    select id,%s,%s,%s,777.77 from equity.valuation_run where entity_id=%s and kind='dcf_default'""",
                    (Decimal(growth), Decimal(margin), Decimal(wacc), eid))
            conn.execute("set local role anon")
            assert conn.execute("""select count(*) from api.valuation_scenarios where slug=%s
                and growth is null and ebit_margin is null and wacc is null
                and state='not_applicable' and value_per_share is null""", (slug,)).fetchone() == (4,)
            assert conn.execute("select count(value_per_share) from api.valuation_scenarios where slug=%s", (slug,)).fetchone() == (len(co.grid),)
        finally:
            conn.rollback()


@pytest.mark.db
def test_rounding_tolerance_cannot_turn_an_ineligible_wacc_into_a_value():
    slug = 'vt-fq01-zero-wacc'
    with psycopg.connect(ADMIN) as conn:
        try:
            eid = conn.execute("""insert into core.entity(kind,slug,name,market,currency,is_published)
                values ('company',%s,'Synthetic zero WACC','IN','INR',true) returning id""", (slug,)).fetchone()[0]
            conn.execute("insert into equity.company(entity_id,valuation_family,price_exchange) values (%s,'operating','NSE')", (eid,))
            conn.execute("update core.field_policy set status='labelled' where field_key in "
                         "('equity.dcf_scenario','equity.beta','equity.cost_of_debt')")
            c = company(key=slug, debt=Input.of(0, 'money', DAY, 'test'))
            m = market(risk_free=Input.of('-0.01','fraction',DAY,'test'), erp=Input.of('0.01','fraction',DAY,'test'))
            base, grid = default_run(c, m, SETTINGS), scenario_grid(c, m, SETTINGS)
            assert base.status == 'not_applicable' and Decimal(grid.inputs['drivers']['wacc']) == 0
            co = CompanyRuns(eid, slug, c.family, DAY, [from_result(base, Decimal(100))], grid.cells)
            EquityValuation().load(conn, Fetched(DAY, m, [co]), None)
            hole = next(cell for cell in grid.cells if cell.wacc == 0)
            tiny = Decimal('1e-16')
            conn.execute("""insert into equity.valuation_scenario(run_id,growth,ebit_margin,wacc,value_per_share)
                select id,%s,%s,%s,777.77 from equity.valuation_run where entity_id=%s and kind='dcf_default'""",
                (hole.growth, hole.ebit_margin, tiny, eid))
            conn.execute("set local role anon")
            assert conn.execute("select state,value_per_share from api.valuation_scenarios where slug=%s and wacc=%s", (slug, tiny)).fetchone() == ('not_applicable', None)
            assert conn.execute("select count(value_per_share) from api.valuation_scenarios where slug=%s", (slug,)).fetchone() == (sum(cell.value_per_share is not None for cell in grid.cells),)
            conn.execute("reset role")
            forged = deepcopy(grid.inputs)
            forged['drivers']['wacc'] = forged['capital']['wacc'] = str(tiny)
            cagr = str(c.revenue_cagr_3y.value)
            forged['growth'] = {'used': cagr, 'revenue_cagr_3y': cagr, 'clamped': False}
            conn.execute("update equity.valuation_run set inputs=%s,status='solved',result=777.77 where entity_id=%s", (Jsonb(forged), eid))
            conn.execute("set local role anon")
            assert conn.execute("select state,result from api.company_valuation where slug=%s", (slug,)).fetchone() == ('not_applicable', None)
        finally:
            conn.rollback()


@pytest.mark.db
@pytest.mark.parametrize('market_code,currency,exchange,finance_cost', [
    ('IN', 'INR', 'NSE', 1), ('US', 'USD', 'NASDAQ', 100),
])
def test_rounded_derived_evidence_accepts_both_debt_bounds_and_marginal_tax_fallback(
    market_code, currency, exchange, finance_cost,
):
    slug = 'vt-fq01-rounded'
    with psycopg.connect(ADMIN) as conn:
        try:
            eid = conn.execute("""insert into core.entity(kind,slug,name,market,currency,is_published)
                values ('company',%s,'Synthetic rounded evidence',%s,%s,true) returning id""",
                (slug, market_code, currency)).fetchone()[0]
            conn.execute("insert into equity.company(entity_id,valuation_family,price_exchange) values (%s,'operating',%s)",
                         (eid, exchange))
            conn.execute("update core.field_policy set status='labelled' where field_key in "
                         "('equity.dcf_scenario','equity.beta','equity.cost_of_debt')")
            c = company(key=slug, market=market_code, currency=currency,
                        ebit_3fy=Input.of(541 * CR, 'money', DAY, 'test'),
                        opening_capital_3fy=Input.of(1351 * CR, 'money', DAY, 'test'),
                        market_cap=Input.of(4501 * CR, 'money', DAY, 'test'),
                        finance_cost_fy=Input.of(finance_cost * CR, 'money', DAY, 'test'),
                        tax_3fy=Input.of(400 * CR, 'money', DAY, 'test'))
            m = market(market=market_code, currency=currency)
            base = default_run(c, m, SETTINGS)
            assert base.status == 'solved'
            assert base.inputs['capital']['cost_of_debt_bounded'] == ('floor' if finance_cost == 1 else 'cap')
            assert base.inputs['drivers']['tax_effective'] == str(m.marginal_tax.value)
            grid = scenario_grid(c, m, SETTINGS)
            co = CompanyRuns(eid, slug, c.family, DAY, [from_result(base, Decimal(100))], grid.cells)
            EquityValuation().load(conn, Fetched(DAY, m, [co]), None)
            conn.execute("set local role anon")
            assert conn.execute("select state,result from api.company_valuation where slug=%s", (slug,)).fetchone() == ('value', base.value_per_share)
            assert conn.execute("select count(value_per_share) from api.valuation_scenarios where slug=%s", (slug,)).fetchone() == (sum(cell.value_per_share is not None for cell in grid.cells),)
        finally:
            conn.rollback()


@pytest.mark.db
def test_only_matching_supported_debt_free_reverse_evidence_bypasses_debt_cost_gate():
    slug = "vt-fq01-debt-proof"
    name = "Synthetic debt proof"
    with psycopg.connect(ADMIN) as conn:
        try:
            eid = conn.execute("""insert into core.entity(kind,slug,name,market,currency,is_published)
                values ('company',%s,%s,'IN','INR',true) returning id""", (slug, name)).fetchone()[0]
            conn.execute("insert into equity.company(entity_id,valuation_family,price_exchange) values (%s,'operating','NSE')", (eid,))
            conn.execute("update core.field_policy set status='labelled' where field_key in ('equity.beta','equity.implied_growth')")
            conn.execute("update core.field_policy set status='hidden' where field_key='equity.cost_of_debt'")
            c = company(key=slug, debt=Input.of(0, 'money', DAY, 'test'))
            co = synthetic(slug, eid, base=c)
            reverse = next(run for run in co.runs if run.kind == 'reverse_dcf')
            assert reverse.status == 'solved'
            EquityValuation().load(conn, Fetched(DAY, market(), [co]), None)
            conn.execute("""insert into equity.screener_snapshot(entity_id,snapshot_date,price_date,valuation_family,
                implied_growth,delivered_growth,pe_ttm) values (%s,%s,%s,'operating',%s,%s,12)""",
                (eid, DAY, DAY, reverse.result, reverse.delivered))

            def published(expected, *, snapshot_expected=...):
                if snapshot_expected is ...:
                    snapshot_expected = expected
                state = 'value' if expected is not None else 'held'
                for role in ('anon', 'authenticated'):
                    conn.execute(f"set local role {role}")
                    assert conn.execute("select state,result from api.company_valuation where slug=%s and kind='reverse_dcf'", (slug,)).fetchone() == (state, expected)
                    assert conn.execute("select state,implied from api.priced_in_operating where slug=%s", (slug,)).fetchone() == (state, expected)
                    assert conn.execute("select implied_growth,delivered_growth,pe_ttm from api.screener where slug=%s", (slug,)).fetchone() == (snapshot_expected, reverse.delivered, Decimal(12))
                    conn.execute("reset role")
                conn.execute("set local role sql_reader")
                assert conn.execute("select implied_growth,delivered_growth,pe_ttm from semantic.company_valuations where company=%s", (name,)).fetchone() == (snapshot_expected, reverse.delivered, Decimal(12))
                conn.execute("reset role")

            published(reverse.result)
            foreign = deepcopy(reverse.inputs)
            for section in ('company', 'market'):
                foreign[section].update(market='US', currency='USD')
            corruptions = [('foreign evidence', foreign, MODEL_VERSION)]
            for section, field, value in [
                ('company','currency','USD'), ('market','market','US'), ('company','key','another-company'),
                ('company','family','lender'), ('capital','weight_equity',1e308), ('capital','weight_debt',None),
                ('capital','weight_debt','0.1'), ('capital','cost_of_equity',None), ('drivers','debt','1'),
                ('company','debt',None), ('capital','cost_of_debt','0.1'), ('drivers','wacc','0.5'),
            ]:
                changed = deepcopy(reverse.inputs)
                changed[section][field] = value
                corruptions.append(((section,field), changed, MODEL_VERSION))
            missing = deepcopy(reverse.inputs)
            del missing['capital']
            corruptions.extend([('missing capital', missing, MODEL_VERSION), ('unsupported model', reverse.inputs, 'dcf-2')])
            for label, inputs, version in corruptions:
                conn.execute("update equity.valuation_run set inputs=%s,model_version=%s where entity_id=%s and kind='reverse_dcf'", (Jsonb(inputs), version, eid))
                try:
                    published(None)
                except AssertionError as error:
                    raise AssertionError(label) from error
            conn.execute("update equity.valuation_run set inputs=%s,model_version=%s where entity_id=%s and kind='reverse_dcf'", (Jsonb(reverse.inputs), MODEL_VERSION, eid))
            published(reverse.result)
            conn.execute("update equity.screener_snapshot set price_date=%s where entity_id=%s", (DAY - timedelta(days=1), eid))
            published(reverse.result, snapshot_expected=None)
            conn.execute("update equity.screener_snapshot set price_date=%s,implied_growth=0.5 where entity_id=%s", (DAY, eid))
            published(reverse.result, snapshot_expected=None)
            conn.execute("update equity.screener_snapshot set implied_growth=%s where entity_id=%s", (reverse.result, eid))
            conn.execute("update core.field_policy set status='labelled' where field_key='equity.cost_of_debt'")
            malformed = deepcopy(reverse.inputs)
            malformed['capital']['weight_equity'] = 1e308
            conn.execute("update equity.valuation_run set inputs=%s where entity_id=%s and kind='reverse_dcf'", (Jsonb(malformed), eid))
            conn.execute("set local role anon")
            assert conn.execute("""select result,inputs #>> '{capital,weight_equity}', inputs #>> '{capital,weight_debt}'
                from api.company_valuation where slug=%s and kind='reverse_dcf'""", (slug,)).fetchone() == (reverse.result, None, None)
            conn.execute("reset role")
            conn.execute("update core.field_policy set status='hidden' where field_key='equity.cost_of_debt'")
            conn.execute("update equity.valuation_run set inputs=%s where entity_id=%s and kind='reverse_dcf'", (Jsonb(reverse.inputs), eid))
            conn.execute("update core.field_policy set status='hidden' where field_key='equity.beta'")
            published(None)
        finally:
            conn.rollback()


def fq01_render_fixture():
    """The browser regression uses serialized engine evidence, including Decimal strings."""
    c, m = company(key='tcs'), market()
    base = default_run(c, m, SETTINGS)
    zero_debt = replace(c, debt=Input.of(0, 'money', DAY, 'test'))
    reverse = reverse_dcf(zero_debt, m, SETTINGS, Input.of(default_run(zero_debt, m, SETTINGS).value_per_share, 'money', DAY, 'test'), Input.of('0.10', 'fraction', DAY, 'test'))
    grid = scenario_grid(c, m, SETTINGS)
    step = next(cell for cell in grid.cells if cell.value_per_share is not None)
    return {'baseline': {'inputs': base.inputs, 'result': float(base.value_per_share)},
            'missing_cagr': default_run(replace(c, revenue_cagr_3y=Input.withheld('Missing historical growth.', 'fraction', 'test')), m, SETTINGS).inputs,
            'reverse': {'inputs': reverse.inputs, 'result': float(reverse.result), 'price': float(reverse.price), 'delivered': float(reverse.delivered)},
            'cell': {'growth': float(step.growth), 'ebit_margin': float(step.ebit_margin), 'wacc': float(step.wacc), 'value_per_share': float(step.value_per_share)},
            'axes': {'model_version': MODEL_VERSION, 'growth': list(map(float, SETTINGS.grid_growth)),
                     'margin': [float(Decimal(base.inputs['drivers']['margin']) + delta) for delta in SETTINGS.grid_margin_steps],
                     'wacc': [float(Decimal(base.inputs['drivers']['wacc']) + delta) for delta in SETTINGS.grid_wacc_steps]},
            'bounds': fq01_bound_cases(c, m)}


def fq01_bound_cases(c, m):
    """FQ-01 P2 (25 Dec 2026): the engine's debt-cost label at a gross yield of 0.0303 and a 0.06 spread, where binary
    floating point sums the cap to 0.09029999999999999. Average borrowings are 5,000,000,000, so a finance cost of
    451,500,000 is a raw cost of exactly 0.0903 (the cap) and 151,500,000 exactly 0.0303 (the floor); one rupee either
    side is the nearest stored neighbour."""
    floor = replace(m, gross_yield=Input.of('0.0303', 'fraction', DAY, 'test'))
    cases = []
    for name, cost in [('cap_below', 451_499_999), ('cap_equal', 451_500_000), ('cap_above', 451_500_001),
                       ('floor_below', 151_499_999), ('floor_equal', 151_500_000), ('floor_above', 151_500_001)]:
        run = default_run(replace(c, finance_cost_fy=Input.of(cost, 'money', DAY, 'test')), floor, SETTINGS)
        cases.append({'name': name, 'bounded': run.inputs['capital']['cost_of_debt_bounded'],
                      'inputs': run.inputs, 'result': float(run.value_per_share)})
    return cases


def test_web_fq01_regression_fixture_is_generated_by_the_current_engine():
    fixture = Path(__file__).resolve().parents[2] / 'web' / 'tests' / 'fixtures' / 'fq01-engine-evidence.json'
    assert json.loads(fixture.read_text()) == fq01_render_fixture()

def test_a_changed_input_updates_the_run_in_place_and_a_new_date_replaces_the_grid():
    key = "test.valuation_b"
    w = World(key)
    eid, _ = w.company("a")
    cos = [synthetic("a", eid, "0.08")]
    t = valuation_task(key, lambda self: Fetched(DAY, market(), cos))
    go(t, key)
    first = q("select id from equity.valuation_run where entity_id = %s and kind = 'reverse_dcf'", eid)
    cos[0] = synthetic("a", eid, "0.05")                                          # the price moved, same date
    go(t, key)
    status, rows_written, _ = last_run(key)
    assert status == "success" and rows_written > 0
    assert q("select id, result from equity.valuation_run where entity_id = %s and kind = 'reverse_dcf'", eid)[0][0] \
        == first[0][0]                                                           # updated in place, same row
    assert abs(q("select result from equity.valuation_run where entity_id = %s and kind = 'reverse_dcf'",
                 eid)[0][0] - Decimal("0.05")) <= Decimal("0.0001")
    later = synthetic("a", eid, "0.05")
    later.as_of = D(2026, 11, 6)
    cos[0] = later
    go(t, key)
    assert q("select count(*) from equity.valuation_run where entity_id = %s and kind = 'dcf_default'", eid)[0][0] == 2
    scenarios = q("""select r.as_of, count(*) from equity.valuation_scenario s join equity.valuation_run r on r.id = s.run_id
                      where r.entity_id = %s group by 1""", eid)
    assert scenarios == [(D(2026, 11, 6), 375)]                                   # the previous grid is gone, not appended


def test_the_quarter_rule_fails_the_run_and_rolls_the_load_back():
    key = "test.valuation_c"
    w = World(key)
    ids = [w.company(n)[0] for n in ("a", "b", "c", "d")]
    cos = [synthetic("a", ids[0]), synthetic("b", ids[1]),
           synthetic("c", ids[2], price=Decimal(10) ** 9), synthetic("d", ids[3], price=Decimal(10) ** 9)]
    t = valuation_task(key, lambda self: Fetched(DAY, market(), cos))
    go(t, key)
    status, _, checks = last_run(key)
    assert status == "checks_failed" and not check(checks, "quarter_rule")["passed"]
    assert q("select count(*) from equity.valuation_run where entity_id = any(%s)", ids)[0][0] == 0


def test_two_near_cost_companies_of_four_load_with_their_sentence():
    """#354: the load the rule before it rolled back (2 of 4 without a solution) now stores, near-cost runs and all."""
    key = "test.valuation_n"
    w = World(key)
    ids = [w.company(n)[0] for n in ("a", "b", "c", "d")]
    cos = [synthetic("a", ids[0]), synthetic("b", ids[1]), near_cost("c", ids[2]), near_cost("d", ids[3])]
    t = valuation_task(key, lambda self: Fetched(DAY, market(), cos))
    go(t, key)
    status, _, checks = last_run(key)
    assert status == "success" and check(checks, "quarter_rule")["passed"]
    assert check(checks, "quarter_rule")["detail"].startswith("0 of 4 operating companies have an unexplained")
    stored = q("""select status, inputs->>'outcome', reason from equity.valuation_run
                  where kind = 'reverse_dcf' and entity_id = any(%s) order by entity_id""", ids[2:])
    assert [s[:2] for s in stored] == [("no_solution", "return_near_cost")] * 2
    assert all(s[2].startswith("At its 3-year return on capital of 12.8%, close to its cost of capital") for s in stored)


# ---------------------------------------------------------------------------------------------- the snapshot task
def snapshot_task(key: str, prefix: str):
    class T(EquitySnapshot):
        slug_prefix = prefix
    T.key = key
    t = T()
    t.workflows = ("weekly",)
    return t


def test_the_snapshot_writes_one_row_per_priced_company_keeps_it_and_changes_only_what_moved():
    key = "test.snapshot_a"
    w = World(key)
    a, _ = w.company("a")
    b, _ = w.company("b")                                                         # priced, no metrics stored yet
    c, c_slug = w.company("c")                                                    # no close on the date
    for e in (a, b):
        w.price(e, DAY)
    w.price(c, D(2026, 10, 23))
    w.metric(a, "market_cap", "none", "market", DAY, Decimal(500 * CR),
             inputs={"price": {"close": "125.5", "trade_date": "2026-10-30"}})
    w.metric(a, "pb", "consolidated", "market", DAY, Decimal("3.2"))
    w.metric(a, "pe_ttm", "consolidated", "market", DAY, None, "Profit over the last four quarters isn't positive.")
    w.metric(a, "beta_bottom_up", "none", "market", DAY, Decimal("1.1"))
    w.metric(a, "roe", "consolidated", "year", D(2026, 3, 31), Decimal("0.16"))
    w.metric(c, "market_cap", "none", "market", D(2026, 10, 23), Decimal(100 * CR))
    q("""insert into equity.valuation_run (entity_id, kind, as_of, status, reason, price, result, delivered, inputs,
                                          model_version)
         values (%s, 'reverse_dcf', %s, 'solved', null, 125.5, 0.08, 0.10, '{}', 'dcf-1')""", a, DAY)
    t = snapshot_task(key, w.p)
    go(t, key)
    status, rows_written, checks = last_run(key)
    assert status == "success" and rows_written == 2
    assert check(checks, "coverage")["passed"] and check(checks, "one_row")["passed"]
    assert not check(checks, "unpriced")["passed"] and c_slug in check(checks, "unpriced")["detail"]
    got = q("""select price, price_date, market_cap, pb, pe_ttm, beta, roe, implied_growth, delivered_growth, valuation_family,
                      notes from equity.screener_snapshot where snapshot_date = %s and entity_id = any(%s)
                  order by entity_id""", DAY, [a, b, c])
    assert len(got) == 2
    (price, price_date, cap, pb, pe, beta, roe, ig, dg, family, notes) = got[0]
    assert (price, price_date, cap, pb, pe) == (Decimal("125.5"), DAY, Decimal(500 * CR), Decimal("3.2"), None)
    assert (beta, roe, ig, dg, family) == (Decimal("1.1"), Decimal("0.16"), Decimal("0.08"), Decimal("0.10"), "operating")
    assert notes["pe_ttm"]["reason"] == "Profit over the last four quarters isn't positive."
    assert notes["beta"]["label"] == "derived" and notes["implied_growth"]["label"] == sn.MODEL_LABEL
    assert notes["promoter_pct"]["reason"] == sn.NO_SHAREHOLDING
    assert got[1][0] is None and got[1][10]["price"]["reason"] == sn.NO_PRICE      # the unpriced-metrics company
    go(t, key)
    assert last_run(key)[1] == 0                                                   # unchanged data writes nothing
    w.metric(a, "pb", "consolidated", "market", DAY, Decimal("3.4"))
    go(t, key)
    assert last_run(key)[1] == 1                                                   # one row moved, updated in place
    assert q("select pb from equity.screener_snapshot where snapshot_date = %s and entity_id = %s", DAY, a)[0][0] \
        == Decimal("3.4")
    assert q("select count(*) from equity.screener_snapshot where entity_id = any(%s)", [a, b, c])[0][0] == 2


def test_a_lenders_row_carries_its_implied_roe():
    key = "test.snapshot_b"
    w = World(key)
    e, _ = w.company("l", "lender")
    w.price(e, DAY)
    w.metric(e, "market_cap", "none", "market", DAY, Decimal(900 * CR),
             inputs={"price": {"close": "900", "trade_date": "2026-10-30"}})
    q("""insert into equity.valuation_run (entity_id, kind, as_of, status, reason, price, result, delivered,
                                          delivered_reason, inputs, model_version)
         values (%s, 'implied_roe', %s, 'solved', null, 900, 0.15, null, 'Fewer than three years are filed.', '{}',
                 'implied-roe-1')""", e, DAY)
    go(snapshot_task(key, w.p), key)
    ir, dr, ig, notes = q("""select implied_roe, delivered_roe, implied_growth, notes from equity.screener_snapshot
                              where entity_id = %s""", e)[0]
    assert (ir, dr, ig) == (Decimal("0.15"), None, None)
    assert notes["delivered_roe"]["reason"] == "Fewer than three years are filed."
    assert notes["implied_growth"]["reason"] == sn.NOT_OPERATING


def test_the_modules_stay_importable_with_their_check_names():
    assert ev.QUARTER == 4 and "round_trip" in ev.__doc__ and "quarter_rule" in ev.__doc__


# ---------------------------------------------------------------------------------------------- compute() on stored rows
def bare(family: str):
    from ft.equity import assemble
    from ft.equity import metrics as mx
    return assemble.Stored(mx.Company(7, f"c-{family}", family, 3), "IN", "INR", [])


def test_a_company_with_nothing_stored_still_gets_its_lead_run_with_a_reason():
    """compute() on a Stored with no filings or prices (the first week on a fresh project): every family writes its lead run,
    not applicable with the reason, and an operating company's default run and an empty-reason-free grid."""
    from ft.equity import assemble
    rule = assemble.load_delivered_roe()
    for family, kinds in (("operating", ["reverse_dcf", "dcf_default"]), ("lender", ["implied_roe"]),
                          ("insurer", ["reverse_dcf"]), ("mixed", ["reverse_dcf"])):
        co = ev.compute(bare(family), DAY, market(), SETTINGS, rule)
        assert [r.kind for r in co.runs] == kinds and co.eid == 7 and co.slug == f"c-{family}"
        assert all(r.status == "not_applicable" and r.reason and r.result is None for r in co.runs)
        assert not banned_words_in(" ".join(r.reason for r in co.runs))
    got = {c.name: c for c in EquityValuation().checks(
        None, Fetched(DAY, market(), [ev.compute(bare(f), DAY, market(), SETTINGS, rule)
                                      for f in ("operating", "lender", "insurer")]), 1)}
    assert got["lead_runs"].passed and got["quarter_rule"].passed
