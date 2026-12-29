"""ipo.performance (IPO-05, #713) on invented issues: every company, symbol, price and index level is made up (CLAUDE.md
§4). The returns are Spec 03 §5.5's worked example, stored and read back through the database. Symbols start ZP."""
from datetime import UTC, date, datetime
from decimal import Decimal

import psycopg
import pytest
from conftest import dsn

from ft import calendars
from ft.ipo import returns as rt
from ft.jobs.runner import run
from ft.jobs.tasks import ipo_performance as ip

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
KEY = "test.ipo_performance"
ACTIONS = "test.ipo_performance_actions"
NOW = datetime(2026, 12, 26, 6, 0, tzinfo=UTC)
D, DEC = date, Decimal
CAL = "xnse"
LISTED = D(2019, 3, 5)
DAYS = calendars.sessions(CAL, D(2019, 1, 1), D(2019, 7, 31))
AT = DAYS.index(LISTED)
BEFORE, M1, M3, END = DAYS[AT - 1], DAYS[AT + 21], DAYS[AT + 63], DAYS[AT + 70]


# ---------------------------------------------------------------------------------------------- pure rules
def issue(**kw):
    base = {"id": 1, "symbol": "ZPX", "listed": LISTED, "final_price": DEC(100), "bse_first": False, "rupees": None,
            "times": None, "open": DEC(110), "close": DEC(120), "prev_close": DEC(100)}
    return ip.Issue(**{**base, **kw})


def test_an_issue_is_compared_only_when_nse_was_its_first_listing():
    assert ip.why_not_compared(issue(), {}) is None
    assert ip.why_not_compared(issue(prev_close=DEC("100.5")), {}) is None                  # exactly 0.5% is inside
    assert "100.51" in ip.why_not_compared(issue(prev_close=DEC("100.51")), {})
    assert ip.why_not_compared(issue(prev_close=DEC(130)), {"ZPX": "a named exception"}) is None
    assert ip.why_not_compared(issue(bse_first=True), {"ZPX": "r"}) == "listed on BSE first"
    assert "no listing-day PREV_CLOSE" in ip.why_not_compared(issue(prev_close=None), {})
    assert ip.why_not_compared(issue(final_price=None, prev_close=DEC(130)), {}) is None


def test_the_price_line_stops_at_an_unchecked_factor_and_multiplies_two_of_one_day():
    a, b = D(2019, 4, 1), D(2019, 5, 2)
    assert ip.segments(LISTED, DEC(550), [(a, DEC("0.5")), (a, DEC("0.5")), (b, None), (D(2019, 6, 3), DEC(2))]) == [
        (LISTED, DEC(550)), (a, DEC("137.50")), (b, None), (D(2019, 6, 3), None)]
    assert ip.segments(LISTED, None, []) == [(LISTED, None)]


def test_an_index_gap_of_up_to_five_sessions_takes_the_level_before_it():
    got = ip.filled({DAYS[0]: DEC(1)}, DAYS[:8])
    assert list(got) == DAYS[:6] and set(got.values()) == {DEC(1)}


# ---------------------------------------------------------------------------------------------- on the database
def q(sql, *a):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        cur = c.execute(sql, a or None)
        return cur.fetchall() if cur.description else []


def wipe():
    ids = "(select id from ipo.issue where symbol like 'ZP%%')"
    q("delete from ipo.return_value")
    q("delete from ipo.statistic")
    for t in ("corporate_action", "price", "subscription", "subscription_book"):
        q(f"delete from ipo.{t} where issue_id in {ids}")
    q("delete from ipo.issue where symbol like 'ZP%%'")
    q("delete from ipo.benchmark")
    q("delete from core.observation where series_id = (select id from core.series where key = 'yf.^NSEI')")


@pytest.fixture
def world():
    """Three issues listed the same day: ZPMAIN (the worked example, with a 1:5 split before m3), ZPELSE (PREV_CLOSE 30%
    off its final price: listed elsewhere first, not yet marked) and ZPJUMP (an unexplained fall before m3)."""
    with psycopg.connect(JOB, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', 'ipo performance test', '{daily}', '16 hours', '10 days', false)
                     on conflict (key) do nothing""", (KEY,))
    saved = q("select o.series_id, o.obs_date, o.value, o.task_run_id from core.observation o join core.series s "
              "on s.id = o.series_id where s.key = 'yf.^NSEI'")
    wipe()
    with psycopg.connect(JOB, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', 'actions read', '{weekly}', '6 days', '10 days', false)
                     on conflict (key) do nothing""", (ACTIONS,))
    q("delete from ops.task_run where task_key = %s", ACTIONS)
    run_id = q("""insert into ops.job_run (workflow, trigger, runner) values ('daily', 'cli', 'local') returning id""")[0][0]
    task_run = q("""insert into ops.task_run (job_run_id, task_key, status) values (%s, %s, 'success') returning id""",
                 run_id, KEY)[0][0]
    raw = q("""insert into core.raw_file (object_key, source_id, sha256, bytes, media_type, fetched_at, task_run_id)
               select 'test/zp', id, decode(repeat('cc', 32), 'hex'), 1, 'text/csv', now(), %s from core.source where key = 'nse'
               on conflict (object_key) do update set bytes = 1 returning id""", task_run)[0][0]
    q("""insert into ops.task_run (job_run_id, task_key, status, started_at) values (%s, %s, 'success', %s)""",
      run_id, ACTIONS, NOW)
    ids = {}
    for sym in ("ZPMAIN", "ZPELSE", "ZPJUMP"):
        ids[sym] = q("""insert into ipo.issue (slug, company, symbol, status, opened, closed, listed_on, final_price,
                                               issue_rupees)
                        values (%s, %s, %s, 'listed', %s, %s, %s, 500, 1000) returning id""",
                     sym.lower(), sym, sym, D(2019, 2, 18), D(2019, 2, 20), LISTED)[0][0]
    for sym, iid in ids.items():
        for d in DAYS[AT:AT + 71]:
            close = DEC(550) if d == LISTED else DEC(583) if d < DAYS[AT + 30] else DEC(120)
            if sym == "ZPELSE" and d != LISTED:
                close = DEC(560)
            if sym == "ZPJUMP":
                close = DEC(550) if d <= M1 else DEC(200)
            prev = (DEC(650) if sym == "ZPELSE" else DEC(500)) if d == LISTED else close
            q("""insert into ipo.price (issue_id, trade_date, series, open, high, low, close, prev_close, raw_file_id)
                 values (%s, %s, 'EQ', %s, %s, %s, %s, %s, %s)""", iid, d, close, close, close, close, prev, raw)
    q("""insert into ipo.corporate_action (issue_id, ex_date, kind, subject, factor, status, raw_file_id)
         values (%s, %s, 'split', 's', 0.2, 'applied', %s)""", ids["ZPMAIN"], DAYS[AT + 30], raw)
    for d in DAYS[:AT + 71]:
        ipo = DEC(2000) if d <= BEFORE else DEC(2010) if d < M1 else DEC(2100) if d < M3 else DEC(1900)
        n50 = DEC(25000) if d <= BEFORE else DEC(25100) if d < M1 else DEC(25250) if d < M3 else DEC(24500)
        q("insert into ipo.benchmark values (%s, %s, true, %s)", d, ipo, raw)
        q("insert into core.observation (series_id, obs_date, value, task_run_id) select id, %s, %s, %s from core.series "
          "where key = 'yf.^NSEI'", d, n50, task_run)
    yield ids
    wipe()
    for row in saved:
        q("insert into core.observation (series_id, obs_date, value, task_run_id) values (%s, %s, %s, %s)", *row)


def go(workflow="daily", since=None, until=None):
    class T(ip.IpoPerformance):
        pass
    T.key = KEY
    T.actions_task = ACTIONS
    t = T()
    t.workflows = ("daily", "backfill")
    run(JOB, workflow, [t], only=KEY, force=True, clock=lambda: NOW, since=since, until=until)
    status, written, checks, error = q("select status, rows_written, checks, error from ops.task_run where task_key = %s "
                                       "order by id desc limit 1", KEY)[0]
    return status, written, {c["name"]: c for c in checks or []}, error


def returns_of(sym):
    return {(b, h): (s, v, i, n, xi, xn) for b, h, s, v, i, n, xi, xn in q(
        """select base, horizon, state, value, nifty_ipo, nifty_50, excess_nifty_ipo, excess_nifty_50
             from ipo.return_value r join ipo.issue i on i.id = r.issue_id where symbol = %s""", sym)}


def figures(*values):
    return ("ok", *[DEC(v) for v in values])


@pytest.mark.db
def test_the_worked_example_is_stored_and_a_second_run_writes_nothing(world):
    status, written, checks, error = go()
    assert status == "success", error or checks
    main = returns_of("ZPMAIN")
    assert len(main) == 18
    # Spec 03 §5.5's table
    assert main["issue", "m1"] == figures("0.166000", "0.050000", "0.010000", "0.116000", "0.156000")
    assert main["listing_close", "m1"] == figures("0.060000", "0.044776", "0.005976", "0.015224", "0.054024")
    assert main["issue", "m3"] == figures("0.200000", "-0.050000", "-0.020000", "0.250000", "0.220000")
    assert main["listing_close", "m3"] == figures("0.090909", "-0.054726", "-0.023904", "0.145635", "0.114813")
    assert main["listing_close", "y1"][0] == "pending"
    # the price line: 100 on the listing day, the split taken out after it, each index from 100
    line = {d: (r, i, n) for d, r, i, n in q(
        "select trade_date, rel, nifty_ipo_rel, nifty_50_rel from ipo.price where issue_id = %s", world["ZPMAIN"])}
    assert line[LISTED] == (DEC("100.0000"), DEC("100.0000"), DEC("100.0000"))
    assert line[M3] == (DEC("109.0909"), DEC("94.5274"), DEC("97.6096"))
    year = q("select issues, n_gain, money from ipo.statistic where kind = 'year' and key = '2019'")[0]
    assert year == (3, 2, DEC(3000))                                   # ZPELSE is an issue, with no gain
    assert q("select issues from ipo.statistic where kind = 'bucket' and key = 'none'")[0][0] == 3
    assert written > 0
    again = go()
    assert again[0] == "success" and again[1] == 0, again


@pytest.mark.db
def test_a_listing_elsewhere_gets_no_figures_and_an_unexplained_move_holds_what_crosses_it(world):
    status, _, checks, error = go()
    assert status == "success", error or checks
    assert returns_of("ZPELSE") == {}
    assert q("select count(rel) from ipo.price where issue_id = %s", world["ZPELSE"])[0][0] == 0
    assert "ZPELSE" in checks["not_compared"]["detail"] and "650" in checks["not_compared"]["detail"]
    jump = returns_of("ZPJUMP")
    assert jump["listing_close", "m1"][:2] == ("ok", DEC("0.000000"))
    assert jump["listing_close", "m3"][0] == "held" and jump["issue", "latest"][0] == "held"
    assert "unexplained move" in checks["held"]["detail"]
    assert q("select max(trade_date) from ipo.price where issue_id = %s and rel is not null", world["ZPJUMP"])[0][0] == M1
    assert checks["rows_whole"]["passed"] and checks["stats_add_up"]["passed"]


@pytest.mark.db
def test_returns_that_are_no_longer_compared_are_removed_and_the_run_stops_at_the_older_index(world):
    assert go()[0] == "success"
    q("update ipo.issue set bse_first = true, listing_note = 'Listed on BSE first' where id = %s", world["ZPMAIN"])
    q("delete from core.observation where obs_date > %s and series_id = (select id from core.series "
      "where key = 'yf.^NSEI')", M1)
    status, _, checks, error = go()
    assert status == "success", error or checks
    assert returns_of("ZPMAIN") == {}
    assert q("select count(rel) from ipo.price where issue_id = %s", world["ZPMAIN"])[0][0] == 0
    assert returns_of("ZPJUMP")["listing_close", "m3"][0] == "pending"         # as of M1, the older index's last day
    assert not checks["as_of"]["passed"]


@pytest.mark.db
def test_a_dropped_action_holds_unless_another_row_replaces_it_and_returns_stop_at_the_last_actions_read(world):
    iid = world["ZPMAIN"]
    q("delete from ipo.corporate_action where issue_id = %s", iid)
    raw = q("select raw_file_id from ipo.price where issue_id = %s limit 1", iid)[0][0]
    q("""insert into ipo.corporate_action (issue_id, ex_date, kind, subject, status, reason, raw_file_id)
         values (%s, %s, 'split', 'old words', 'held', %s, %s)""", iid, DAYS[AT + 30], ip.GONE, raw)
    q("""insert into ipo.price (issue_id, trade_date, series, close, raw_file_id, rel) values (%s, %s, 'EQ', 1, %s, 100)""",
      iid, BEFORE, raw)
    assert go()[0] == "success"
    assert returns_of("ZPMAIN")["listing_close", "m3"][0] == "held"
    assert q("select rel from ipo.price where issue_id = %s and trade_date = %s", iid, BEFORE)[0][0] is None
    q("""insert into ipo.corporate_action (issue_id, ex_date, kind, subject, factor, status, raw_file_id)
         values (%s, %s, 'split', 'new words', 0.2, 'applied', %s)""", iid, DAYS[AT + 30], raw)
    assert go()[0] == "success"
    assert returns_of("ZPMAIN")["listing_close", "m3"][:2] == ("ok", DEC("0.090909"))
    q("update ops.task_run set started_at = %s where task_key = %s",
      datetime(DAYS[AT + 40].year, DAYS[AT + 40].month, DAYS[AT + 40].day, 12, tzinfo=UTC), ACTIONS)
    assert go()[0] == "success"
    assert returns_of("ZPMAIN")["listing_close", "m3"][0] == "pending"
    q("delete from ops.task_run where task_key = %s", ACTIONS)
    status, _, checks, _ = go()
    assert status != "success" and not checks["inputs"]["passed"]


def test_a_close_from_before_a_share_change_is_held_not_divided_by_the_new_factor():
    days = DAYS[:AT + 30]
    horizon = days[AT + 21]
    closes = {d: DEC(100) for d in days[AT:AT + 19]}                      # no trade from the ex-date on
    got = {(r.base, r.horizon): r.state for r in rt.returns(
        sessions=days, listed_on=LISTED, issue_price=DEC(100), closes=closes, factors=[(days[AT + 19], DEC(10))],
        nifty_ipo={}, nifty_50={})}
    assert got["listing_close", "m1"] == "held" and horizon > days[AT + 19]
