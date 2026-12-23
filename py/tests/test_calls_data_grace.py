"""What the real loads do to prepared Calls pages (#620; migration 0059; Anand, 23 Dec 2026): a normal weekday load keeps
the last pages up for at most 2 hours from its first write, the weekly reaction tasks keep them too, and a corrected value
removes them at once. The tasks run through the runner as job_writer, with the worlds their own tests use, so a task that
starts writing something else fails here. supabase/tests/run_tests_0059.sh holds the rule itself, case by case."""
from datetime import UTC, date, datetime, timedelta

import boto3
import psycopg
import pytest
import test_equity_corporate_actions as nse
import test_equity_rate_reactions as rates
import test_equity_results_reactions as results
import test_equity_us_prices as us
import test_market_series_task as series
from conftest import dsn
from moto.server import ThreadedMotoServer

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
PORT = 5697
BUILD = "grace-test"
MADE: list[str] = []                # the market series this module added
D = date
TODAY = D(2026, 10, 22)               # the last close at the market-series tests' clock


def q(sql, *a):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        cur = c.execute(sql, a or None)
        return cur.fetchall() if cur.description else []


def feed(end: date) -> series.Data:
    """The market-series tests' sources with values of their own: raw files are stored once by content, and those tests
    count theirs as new."""
    data = series.Data(end=end)
    data.fred["DGS10"] = dict.fromkeys(data.fred["DGS10"], "3.97")
    data.fred["DEXINUS"] = dict.fromkeys(data.fred["DEXINUS"], "87.10")
    data.fred["INDIRLTLT01STM"] = dict.fromkeys(data.fred["INDIRLTLT01STM"], "6.71")
    data.fred["SP500"] = {d: f"{float(v) + 500}" for d, v in data.fred["SP500"].items()}
    data.yahoo["^GSPC"] = {d: v + 500 for d, v in data.yahoo["^GSPC"].items()}
    data.yahoo["INR=X"] = dict.fromkeys(data.yahoo["INR=X"], 87.2)
    return data


def make_series() -> str:
    prefix = series.make_series()
    MADE.append(prefix)
    return prefix


def wipe():
    while MADE:                                        # other tests list every published market series
        mine = "(select id from core.series where key like %s)"
        prefix = MADE.pop() + ".%"
        for table in ("core.observation_revision", "core.observation"):
            q(f"delete from {table} where series_id in {mine}", prefix)
        q("delete from core.series where key like %s", prefix)
    us.wipe()
    nse.wipe()
    rates.wipe()
    q("delete from calls_delivery.manifest where build_id = %s", BUILD)


@pytest.fixture(autouse=True)
def world(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", series.API_KEY)
    for module in (nse, us, series):
        monkeypatch.setattr(module, "ENDPOINT", f"http://127.0.0.1:{PORT}")
    with psycopg.connect(JOB, autocommit=True) as c:
        for key in (nse.KEY, us.KEY_P, us.KEY_A, series.KEY):
            c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                         values (%s, 'test', 'calls grace test', '{daily}', '20 hours', '4 days', false)
                         on conflict (key) do nothing""", (key,))
    srv = ThreadedMotoServer(ip_address="127.0.0.1", port=PORT)
    srv.start()
    client = boto3.client("s3", endpoint_url=f"http://127.0.0.1:{PORT}", region_name="us-east-1",
                          aws_access_key_id="test", aws_secret_access_key="test")
    for bucket in (nse.BUCKET, us.BUCKET, series.BUCKET):
        client.create_bucket(Bucket=bucket)
    wipe()
    yield
    wipe()
    srv.stop()


def prepare(*scopes):
    """A page for each scope at the revisions as they stand, as the worker's publish() installs one."""
    q("delete from calls_delivery.manifest where build_id = %s", BUILD)
    q("""insert into calls_delivery.manifest (build_id, scope, revision, shared_revision, discovery_revision, company_exists,
                                             render_token, valid_until)
         select %s, r.scope, r.revision, s.revision, l.revision, true, 1, now() + interval '9 hours'
           from calls_delivery.revision r, calls_delivery.revision s, calls_delivery.revision l
          where r.scope = any(%s) and s.scope = '@shared' and l.scope = '@earnings'""", BUILD, list(scopes))
    assert pages() == {s: (False, None) for s in scopes}


def pages():
    """What the reader's login is served: scope -> (superseded, when it stops being served if that is the 2-hour limit)."""
    with psycopg.connect(ADMIN) as c:
        c.execute("set local role calls_artifact_reader")
        return {scope: (old, until if old else None) for scope, old, until in c.execute(
            "select scope, superseded, valid_until from calls_delivery.current_manifest where build_id = %s", (BUILD,))}


def ran(result):
    code, tr = result
    assert code == 0, tr
    return tr


@pytest.mark.db
def test_a_normal_weekday_load_keeps_every_page_up_and_never_moves_the_limit():
    # Yesterday: every series loaded, Apple's prices, and an Indian bonus announced for a later ex-date.
    prefix, data = make_series(), feed(end=D(2026, 10, 21))
    data.yahoo_live = {}
    ran(series.series_run(prefix, data, now=datetime(2026, 10, 22, 10, 0, tzinfo=UTC)))
    us.make("AAPL")
    yahoo = us.Yahoo([us.aapl()], today=D(2020, 11, 5))
    ran(us.prices_run(yahoo, since=D(2020, 9, 1), until=D(2020, 11, 5)))
    ran(us.actions_run(yahoo, since=D(2020, 9, 1), until=D(2020, 11, 5)))
    eid = nse.company("ZGRACE", "ZGRACE")
    bonus = nse.nse_row("ZGRACE", "16-Nov-2026", "Bonus 1:1", isin=nse.isin_of(eid))
    exchange = nse.Exchanges()
    exchange.up = {"ZGRACE": [bonus]}
    ran(nse.go(exchange, workflow="weekly"))
    assert nse.events()["zc-zgrace-bonus-2026-11-16"][0] == "announced"

    scopes = ("@earnings", "zc-zgrace", "t3u-aapl")
    prepare(*scopes)
    before = q("select clock_timestamp()")[0][0]

    # Today: a new close for every series, a new US price and dividend, and the bonus reaches its ex-date.
    fresh = feed(TODAY)
    fresh.yahoo_live = {}
    # the sources' levels count from the first day, so yesterday's values are the same in both
    tr = ran(series.series_run(prefix, fresh))
    assert tr[2] >= 4 and "0 of" in series.check(tr, "revisions")["detail"]
    after = q("select clock_timestamp()")[0][0]
    limits = {s: until for s, (old, until) in pages().items() if old}
    assert set(limits) == set(scopes)                                              # up, and due for a rebuild
    assert all(before < until - timedelta(hours=2) < after for until in limits.values())

    yahoo.today = D(2020, 11, 6)
    assert ran(us.prices_run(yahoo))[1] == 1
    assert ran(us.actions_run(yahoo, since=D(2020, 9, 1), until=D(2020, 11, 6)))[1] == 1
    later = datetime(2026, 11, 16, 6, 0, tzinfo=UTC)
    exchange.today, exchange.nse, exchange.up = later.date(), {"ZGRACE": [bonus]}, {}
    ran(nse.go(exchange, now=later, workflow="weekly"))
    assert nse.events()["zc-zgrace-bonus-2026-11-16"][0] == "effective"
    assert {s: until for s, (_, until) in pages().items()} == limits                # the first write set it

    # The evening run finds nothing new, and still can't move it.
    ran(series.series_run(prefix, fresh))
    assert {s: until for s, (_, until) in pages().items()} == limits

    # Two hours after that first write the pages go, whatever has been written since.
    q("update calls_delivery.change set changed_at = changed_at - interval '2 hours'")
    assert pages() == {}


@pytest.mark.db
def test_a_value_a_source_corrects_removes_every_page_at_once():
    prefix, data = make_series(), feed(TODAY)
    ran(series.series_run(prefix, data))
    prepare("@earnings")
    ran(series.series_run(prefix, data))
    assert pages()["@earnings"][0]                                                  # nothing new: kept
    prepare("@earnings")
    data.fred["DGS10"][D(2026, 10, 21)] = "3.98"
    tr = ran(series.series_run(prefix, data))
    assert "1 of" in series.check(tr, "revisions")["detail"]
    assert pages() == {}


@pytest.mark.db
def test_the_weekly_reaction_tasks_keep_the_pages_up():
    w = rates.World()
    w.index(D(2025, 1, 6), D(2025, 2, 21))
    eid = w.company("aaa", D(2025, 1, 6), D(2025, 2, 21))
    first = w.meeting(w.rbi, "mpc-jan", "2025-01-15 10:00 Asia/Kolkata")
    last = w.meeting(w.rbi, "mpc-feb", "2025-02-05 10:00 Asia/Kolkata")
    w.cycle(w.rbi, "cycle", first, last, status="ongoing")
    results.release(w, "aaa", "res-one", "2025-01-20 19:00 Asia/Kolkata")
    assert rates.go(w.task()) == 0 and rates.go(results.task_for(w)) == 0
    w.more_prices(eid, D(2025, 2, 24), "150")
    w.index(D(2025, 2, 24), D(2025, 2, 24), base="25000", step="0")
    results.release(w, "aaa", "res-two", "2025-02-06 19:00 Asia/Kolkata")

    prepare(f"{w.p}-aaa", "@earnings")
    assert rates.go(w.task()) == 0 and rates.last_run()[1] == 2                     # the ongoing cycle's rows moved
    assert rates.go(results.task_for(w)) == 0 and rates.last_run()[1] == 4          # the new filing's rows
    assert {s: old for s, (old, _) in pages().items()} == {f"{w.p}-aaa": True, "@earnings": True}
