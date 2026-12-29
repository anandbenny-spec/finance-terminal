"""ipo.listing_prices and ipo.benchmark (IPO-04, #688): run through the runner on invented replies. Every company,
symbol, ISIN, price and index close here is made up; nothing in this file is an NSE or NSE Indices file (CLAUDE.md
§4). Symbols start ZQ so the rows can be wiped."""
import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

import boto3
import httpx
import psycopg
import pytest
from conftest import dsn
from moto.server import ThreadedMotoServer

from ft import calendars
from ft.jobs.fetch import HttpClient
from ft.jobs.runner import run
from ft.jobs.tasks import ipo_benchmark as ib
from ft.jobs.tasks import ipo_listing_prices as lp

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
PORT, BUCKET = 5599, "ipo-prices-raw"
ENDPOINT = f"http://127.0.0.1:{PORT}"
PRICES, BENCH = "test.ipo_listing_prices", "test.ipo_benchmark"
NOW = datetime(2026, 12, 26, 6, 0, tzinfo=UTC)
D = date
DEC = Decimal
CAL = "xnse"


# ---------------------------------------------------------------------------------------------- pure rules
def test_the_kept_sessions_are_274_daily_then_each_weeks_last_and_six_before_each_anniversary():
    listed = D(2019, 3, 4)
    kept = lp.kept_sessions(listed, D(2026, 11, 20))
    days = calendars.sessions(CAL, listed, D(2026, 11, 20))
    assert list(kept)[:274] == days[:274] and not any(kept[d] for d in days[:274])
    later = [d for d in kept if d > days[273]]
    weekly = [d for d in later if kept[d]]
    assert weekly and all(lp.kept_sessions(listed, d + timedelta(days=7)).get(d) for d in weekly[:3])
    for d in weekly:                                    # the last session of its week: the next session is a later week
        nxt = calendars.next_session(CAL, d)
        assert nxt.isocalendar()[:2] != d.isocalendar()[:2]
    for k in (2, 3, 4, 5):
        a = [d for d in days if d <= D(2019 + k, 3, 4)][-6:]
        assert all(d in kept for d in a)
    assert lp.anniversary(D(2020, 2, 29), 2) == D(2022, 2, 28)
    assert lp.kept_sessions(listed, D(2019, 3, 1)) == {}


def test_a_week_still_running_has_no_weekly_session_yet():
    listed = D(2019, 3, 4)
    days = calendars.sessions(CAL, listed, D(2026, 11, 20))
    wed = next(d for d in days[300:] if d.weekday() == 2 and calendars.next_session(CAL, d).weekday() == 3)
    assert lp.kept_sessions(listed, wed).get(wed) is not True              # Thursday and Friday are still to come
    fri = next(d for d in days if d > wed and d.weekday() == 4)
    assert lp.kept_sessions(listed, fri)[fri] is True


# ---------------------------------------------------------------------------------------------- invented files
HEADER = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n"
ISSUES = {   # symbol: (company, isin stored on the issue, isin in the files, listed, final price)
    "ZQALPHA": ("Zq Alpha Limited", "INE9ZQA01011", "INE9ZQA01011", D(2019, 3, 5), DEC("100")),
    "ZQBETA": ("Zq Beta Limited", None, "INE9ZQB01019", D(2019, 3, 11), DEC("200")),
    "ZQGAMMA": ("Zq Gamma Limited", "INE9ZQG01018", "INE9ZQG01018", D(2019, 3, 18), DEC("300")),
    # stored with today's ISIN (EQUITY_L's), which the files carry only from a split on 15 Apr 2019
    "ZQSPLIT": ("Zq Split Limited", "INE9ZQS01027", "INE9ZQS01019", D(2019, 3, 25), DEC("400")),
}
SPLIT = D(2019, 4, 15)
REUSE = {"symbol": "ZQGONE", "isin": "INE9ZQN01015", "listed": D(2019, 3, 26), "last": D(2019, 4, 5),
         "other": "INE9ZQO01012", "other_from": D(2019, 4, 15)}  # another company takes the symbol after it left


def bhav(d: date, skip=(), prev=None, reuse=False) -> bytes:
    lines = [HEADER]
    for sym, (_, _, isin, listed, price) in ISSUES.items():
        if d < listed or sym in skip:
            continue
        n = len(calendars.sessions(CAL, listed, d)) - 1
        close = price + n
        if sym == "ZQSPLIT" and d >= SPLIT:
            isin = "INE9ZQS01027"
        pc = (prev or {}).get(sym, price if n == 0 else close - 1)
        lines.append(f"{sym},EQ,{close},{close + 2},{close - 2},{close},{close},{pc},1000,100000,"
                     f"{d:%d-%b-%Y}".upper() + f",50,{isin},\n")
    if reuse and REUSE["listed"] <= d <= REUSE["last"]:
        lines.append(f"ZQGONE,EQ,50,52,48,50,50,50,100,5000,{d:%d-%b-%Y},5,{REUSE['isin']},\n".upper())
    if reuse and d >= REUSE["other_from"]:
        lines.append(f"ZQGONE,EQ,900,910,890,900,900,900,100,90000,{d:%d-%b-%Y},5,{REUSE['other']},\n".upper())
    lines.append(f"ZQOTHER,EQ,10,11,9,10,10,10,5,50,{d:%d-%b-%Y},2,INE9ZQZ01015,\n".upper())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(f"cm{d:%d%b%Y}bhav.csv".upper(), "".join(lines))
    return out.getvalue()


class Source:
    def __init__(self):
        self.skip: dict[date, tuple[str, ...]] = {}
        self.missing: set[date] = set()
        self.refused: set[date] = set()
        self.stale: set[date] = set()
        self.prev: dict[date, dict[str, Decimal]] = {}
        self.history_shift = DEC(0)
        self.reuse = False
        self.calls: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        u = urlsplit(str(req.url))
        self.calls.append(u.path)
        if "/content/historical/EQUITIES/" in u.path:
            d = datetime.strptime(u.path.rsplit("/", 1)[1][2:11], "%d%b%Y").date()
            if d in self.refused:
                return httpx.Response(403)
            if d in self.stale:                                        # the previous session's file under this day's name
                return httpx.Response(200, content=bhav(calendars.previous_session(CAL, d)))
            if d in self.missing or not calendars.is_session(CAL, d):
                return httpx.Response(404)
            return httpx.Response(200, content=bhav(d, self.skip.get(d, ()), self.prev.get(d), self.reuse))
        if u.path.endswith("getHistoricaldatatabletoString"):
            cinfo = json.loads(req.content)["cinfo"]
            y = int(cinfo.split("startDate':'")[1][7:11])
            rows = [{"INDEX_NAME": "NIFTY IPO", "HistoricalDate": f"{d:%d %b %Y}", "OPEN": "1", "CLOSE": str(close(d))}
                    for d in history_days(y)]
            return httpx.Response(200, json=list(reversed(rows)))
        if "ind_close_all_" in u.path:
            d = datetime.strptime(u.path.rsplit("_", 1)[1][:8], "%d%m%Y").date()
            return httpx.Response(200, text=(
                "Index Name,Index Date,Open Index Value,Closing Index Value\n"
                f"Nifty 50,{d:%d-%m-%Y},1,2\nNifty IPO,{d:%d-%m-%Y},1,{close(d) + self.history_shift}\n"))
        return httpx.Response(404)


def close(d: date) -> Decimal:
    return DEC("1000.00") + DEC(d.toordinal() % 500) / 4


def history_days(y: int) -> list[date]:
    last = D(2026, 12, 24)                               # NOW's last closed session
    if y in calendars.covered_years(CAL):
        return calendars.sessions(CAL, D(y, 1, 1), min(D(y, 12, 31), last))
    return [D(y, 1, 1) + timedelta(days=i) for i in range(366) if (D(y, 1, 1) + timedelta(days=i)).year == y
            and (D(y, 1, 1) + timedelta(days=i)).weekday() < 5]


# ---------------------------------------------------------------------------------------------- harness
@pytest.fixture(scope="module")
def s3():
    with psycopg.connect(JOB, autocommit=True) as c:
        for k in (PRICES, BENCH, "test.ipo_corporate_actions", "test.ipo_price_files"):
            c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                         values (%s, 'test', 'ipo prices test', '{weekly,daily}', '16 hours', '10 days', false)
                         on conflict (key) do nothing""", (k,))
    srv = ThreadedMotoServer(ip_address="127.0.0.1", port=PORT)
    srv.start()
    boto3.client("s3", endpoint_url=ENDPOINT, region_name="us-east-1", aws_access_key_id="test",
                 aws_secret_access_key="test").create_bucket(Bucket=BUCKET)
    yield
    srv.stop()


def storage():
    from ft.storage import Storage
    return Storage(ENDPOINT, BUCKET, "test", "test", region="us-east-1")


def q(sql, *a):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        cur = c.execute(sql, a or None)
        return cur.fetchall() if cur.description else []


def wipe():
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    q("delete from ipo.price where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    q("delete from ipo.issue where symbol like 'ZQ%%'")
    q("delete from ipo.benchmark")
    q("delete from ops.http_cache where url like %s or url like %s or url like %s",
      "%/historical/EQUITIES/%", "%niftyindices%", "%ind_close_all%")
    q("delete from ops.http_cache where url like %s", "%corporates-corporateActions%")


def forget():
    q("delete from ops.http_cache where url like %s or url like %s or url like %s",
      "%/historical/EQUITIES/%", "%niftyindices%", "%ind_close_all%")


@pytest.fixture(autouse=True)
def clean(request):
    if "db" in request.keywords:
        wipe()
        for sym, (name, isin, _, listed, price) in ISSUES.items():
            q("""insert into ipo.issue (slug, company, symbol, isin, status, opened, closed, listed_on, final_price)
                 values (%s, %s, %s, %s, 'listed', %s, %s, %s, %s)""",
              sym.lower(), name, sym, isin, listed - timedelta(days=7), listed - timedelta(days=5), listed, price)
        yield
        wipe()
    else:
        yield


def task(cls, key):
    class T(cls):
        pass
    T.key = key
    t = T()
    t.workflows = ("weekly", "daily", "backfill")
    return t


class FileStore(lp.IpoListingPrices):
    """Stores the bhavcopies of a window, as `equity.prices` does, and nothing else."""

    def fetch(self, ctx):
        out = lp.Fetched(ctx.now)
        self._fetch_missing(ctx.fetcher, calendars.sessions(CAL, ctx.since, ctx.until), out)
        return out

    def load(self, tx, f, task_run_id):
        return 0

    def checks(self, tx, f, task_run_id):
        return [lp.Check("stored", not f.failed, str(f.failed))]


def go(src, cls, key, since=None, until=None, workflow="backfill"):
    http = HttpClient(transport=httpx.MockTransport(src), sleep=lambda s: None, clock=lambda: NOW)
    run(JOB, workflow, [task(cls, key)], only=key, force=True, http=http, storage=storage, clock=lambda: NOW,
        since=since, until=until)
    return q("select status, rows_written, checks, error from ops.task_run where task_key = %s order by id desc limit 1",
             key)[0]


def checks(tr):
    return {c["name"]: c for c in tr[2]}


def prices():
    return q("""select i.symbol, p.trade_date, p.close, p.prev_close, p.is_weekly from ipo.price p
                join ipo.issue i on i.id = p.issue_id where i.symbol like 'ZQ%%' order by 1, 2""")


SAMPLE = {"since": D(2019, 1, 1), "until": D(2019, 4, 30)}


# ---------------------------------------------------------------------------------------------- ipo.listing_prices
@pytest.mark.db
def test_a_backfill_stores_each_issues_sessions_fills_a_missing_isin_and_a_second_run_writes_nothing(s3):
    src = Source()
    src.prev[D(2019, 3, 18)] = {"ZQGAMMA": DEC("330")}             # listed elsewhere first: PREV_CLOSE 330, price 300
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    assert tr[0] == "success", tr[3] or tr[2]
    got = prices()
    per = {s: [r for r in got if r[0] == s] for s in ISSUES}
    for sym, (_, _, _, listed, price) in ISSUES.items():
        days = calendars.sessions(CAL, listed, SAMPLE["until"])
        assert [r[1] for r in per[sym]] == days
        assert per[sym][0][2] == price and per[sym][-1][2] == price + len(days) - 1
    assert tr[1] == sum(len(v) for v in per.values())
    assert q("select isin from ipo.issue where symbol = 'ZQBETA'")[0][0] == "INE9ZQB01019"
    c = checks(tr)
    assert c["listing_day_rows"]["passed"] and "4 of 4" in c["listing_day_rows"]["detail"]
    assert not c["prev_close"]["passed"] and "ZQGAMMA" in c["prev_close"]["detail"]
    assert "ZQALPHA" not in c["prev_close"]["detail"]
    assert not c["isin_filled"]["passed"] and "ZQBETA INE9ZQB01019" in c["isin_filled"]["detail"]
    assert "ZQOTHER" not in str(got)
    src.calls.clear()
    again = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    assert again[0] == "success" and again[1] == 0 and prices() == got
    assert not src.calls                                               # the second run read the stored files


@pytest.mark.db
def test_a_missing_file_or_a_missing_listing_day_row_rolls_the_load_back(s3):
    src = Source()
    src.missing.add(D(2019, 4, 2))                                     # the check is broken: a session's file is gone
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    assert tr[0] == "checks_failed" and "2019-04-02" in checks(tr)["files_read"]["detail"] and prices() == []
    forget()                                                           # the failed run's files stay stored
    src = Source()
    src.skip[D(2019, 3, 11)] = ("ZQBETA",)                            # 2 of 3 with a listing-day row: under 98%
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    assert tr[0] == "checks_failed" and "ZQBETA (2019-03-11)" in checks(tr)["listing_day_rows"]["detail"]
    assert prices() == []


@pytest.mark.db
def test_a_refusal_ends_the_asking_before_any_stored_file_is_read_and_the_next_run_asks_only_for_the_rest(s3, monkeypatch):
    """27 Dec 2026 (#688): NSE refused the last 23 files after 35 minutes of reading stored ones, and all were asked for."""
    from ft.jobs.fetch import Fetcher
    reads = []
    real = Fetcher.read
    monkeypatch.setattr(Fetcher, "read", lambda self, i: reads.append(i) or real(self, i))
    days = calendars.sessions(CAL, D(2019, 3, 5), SAMPLE["until"])
    first = Source()
    assert go(first, lp.IpoListingPrices, PRICES, since=D(2019, 1, 1), until=D(2019, 3, 15))[0] == "success"
    stored = len([d for d in days if d <= D(2019, 3, 15)])
    q("delete from ipo.price where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    reads.clear()
    src = Source()
    src.refused = {d for d in days if d >= D(2019, 4, 2)}
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    detail = checks(tr)["files_read"]["detail"]
    ok = len([d for d in days if D(2019, 3, 15) < d < D(2019, 4, 2)])
    assert tr[0] == "checks_failed" and list(checks(tr)) == ["files_read"] and prices() == []
    assert detail.startswith("NSE refused 2019-04-02 (HTTP 403)")
    assert f"{len(src.refused) - 1} more sessions" in detail and f"({ok} fetched before it)" in detail
    assert len(src.calls) == ok + 1 and not reads                      # one refusal, then silence, and nothing re-read
    src = Source()
    assert go(src, lp.IpoListingPrices, PRICES, **SAMPLE)[0] == "success"
    assert len(src.calls) == len(days) - stored - ok                   # only the files that weren't stored yet


@pytest.mark.db
def test_a_file_of_another_date_is_never_stored_so_a_later_run_asks_again(s3):
    src = Source()
    src.stale.add(D(2019, 4, 2))
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    assert tr[0] == "checks_failed" and "2019-04-02 (the reply isn't" in checks(tr)["files_read"]["detail"]
    src = Source()
    assert go(src, lp.IpoListingPrices, PRICES, **SAMPLE)[0] == "success"
    assert len(src.calls) == 1


@pytest.mark.db
def test_every_issue_without_a_price_row_is_named(s3):
    for n in range(15):                                                # more than a shortened list would show
        q("""insert into ipo.issue (slug, company, symbol, isin, status, opened, closed, listed_on, final_price, bse_first)
             values (%s, 'Zq None Limited', %s, %s, 'listed', '2019-03-18', '2019-03-20', '2019-03-26', 50, true)""",
          f"zqnone{n}", f"ZQNONE{n}", f"INE8ZQ{n:03d}012")
    tr = go(Source(), lp.IpoListingPrices, PRICES, **SAMPLE)
    assert tr[0] == "success", tr[3] or tr[2]
    c = checks(tr)["no_prices"]
    assert not c["passed"] and not c["blocking"] and c["detail"].startswith("15 issues")
    assert all(f"ZQNONE{n} (2019-03-26)" in c["detail"] for n in range(15)) and "ZQALPHA" not in c["detail"]


@pytest.mark.db
def test_a_symbol_another_company_takes_later_is_never_read_as_the_issues(s3):
    """Spec 03 §3 item 12: a company is followed by the first nine characters of its ISIN, never by its symbol."""
    q("""insert into ipo.issue (slug, company, symbol, isin, status, opened, closed, listed_on, final_price)
         values ('zqgone', 'Zq Gone Limited', 'ZQGONE', %s, 'listed', '2019-03-18', '2019-03-20', %s, 50)""",
      REUSE["isin"], REUSE["listed"])
    src = Source()
    src.reuse = True
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    assert tr[0] == "success", tr[3] or tr[2]
    mine = [r for r in prices() if r[0] == "ZQGONE"]
    assert mine and max(r[1] for r in mine) == REUSE["last"] and all(r[2] == 50 for r in mine)
    assert "ZQGONE" in checks(tr)["no_row"]["detail"]


@pytest.mark.db
def test_an_issue_listed_on_bse_first_is_named_and_not_counted_for_its_listing_day(s3):
    q("update ipo.issue set bse_first = true where symbol = 'ZQBETA'")
    src = Source()
    src.skip[D(2019, 3, 11)] = ("ZQBETA",)                            # its NSE trading starts later
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    assert tr[0] == "success", tr[3] or tr[2]
    c = checks(tr)
    assert "3 of 3" in c["listing_day_rows"]["detail"] and "ZQBETA (2019-03-11)" in c["bse_first"]["detail"]


@pytest.mark.db
def test_a_scheduled_run_reads_only_stored_files_and_only_sessions_after_the_latest_price(s3, monkeypatch):
    monkeypatch.setattr(lp, "newest_stored_session", lambda db: SAMPLE["until"])    # other tests' files are stored too
    src = Source()
    go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    before = len(prices())
    src.calls.clear()
    tr = go(src, lp.IpoListingPrices, PRICES, workflow="daily")
    assert tr[0] == "success", tr[3] or tr[2]
    assert tr[1] == 0 and len(prices()) == before and not src.calls     # nothing newer stored, no request made


@pytest.mark.db
def test_a_scheduled_run_reads_a_file_once_and_reads_back_only_for_an_issue_that_trades_again(s3, monkeypatch):
    """Companies that stopped trading made every daily run read all their later files again (#689's review, 29 Dec 2026)."""
    import sys
    reads: list[date] = []
    real = lp.IpoListingPrices._file
    monkeypatch.setattr(lp.IpoListingPrices, "_file", staticmethod(lambda f, d, got, out: (reads.append(d), real(f, d, got, out))[1]))
    q("update ops.task_run set started_at = '2018-01-01' where task_key = %s", PRICES)    # other tests' runs
    src = Source()
    src.reuse = True                                           # the files hold ZQGONE's rows before its listing is known
    days = calendars.sessions(CAL, D(2019, 4, 1), D(2019, 6, 28))
    gone, back = D(2019, 4, 5), D(2019, 5, 13)                 # ZQALPHA has no row after 5 Apr until 13 May; ZQGAMMA none at all
    for d in days:                                            # after 22 Apr
        src.skip[d] = tuple(["ZQALPHA"] * (gone < d < back) + ["ZQGAMMA"] * (d > D(2019, 4, 22)))

    def evening(d):
        return datetime(d.year, d.month, d.day, 16, tzinfo=UTC)                   # 21:30 IST

    def daily(d):
        """The scheduled run on the evening of `d`: the files it read, and its checks."""
        monkeypatch.setattr(sys.modules[__name__], "NOW", evening(d))
        monkeypatch.setattr(lp, "newest_stored_session", lambda db: d)
        reads.clear()
        tr = go(src, lp.IpoListingPrices, PRICES, workflow="daily")
        assert tr[0] == "success", tr[3] or tr[2]
        q("update ops.task_run set started_at = %s where id = (select max(id) from ops.task_run where task_key = %s)", NOW, PRICES)
        return list(reads), checks(tr)["no_row"]["detail"]

    def stored(a, b):
        """The files of a..b, stored by another task before the evening run of `b`."""
        monkeypatch.setattr(sys.modules[__name__], "NOW", evening(b) - timedelta(minutes=30))
        probe = go(src, FileStore, "test.ipo_price_files", since=a, until=b)
        assert probe[0] == "success", probe[3]

    a30 = D(2019, 4, 30)
    monkeypatch.setattr(sys.modules[__name__], "NOW", evening(a30) - timedelta(minutes=30))
    assert go(src, lp.IpoListingPrices, PRICES, since=D(2019, 1, 1), until=a30)[0] == "success"
    first, _ = daily(a30)                                       # no scheduled run has read them for every issue yet: once
    assert first == calendars.sessions(CAL, D(2019, 4, 8), a30)
    assert daily(a30)[0] == []
    new = [d for d in days if d > a30]
    for d in new[:4]:                                           # the days after: the new file and nothing else
        stored(d, d)
        got, said = daily(d)
        assert got == [d], got
        assert "ZQALPHA (2019-04-05)" in said and "ZQGAMMA (2019-04-22)" in said
    stored(new[4], back)                                        # three days' runs missed, and ZQALPHA trades again
    got, said = daily(back)
    late = calendars.sessions(CAL, new[4], back)
    gap = [d for d in days if gone < d < new[4]]
    assert sorted(got) == sorted(late + gap) and len(got) == len(set(got))          # its gap read back, once
    assert max(r[1] for r in prices() if r[0] == "ZQALPHA") == back
    assert "ZQALPHA (" not in said and "ZQGAMMA (2019-04-22)" in said
    nxt = calendars.next_session(CAL, back)
    stored(nxt, nxt)
    assert daily(nxt)[0] == [nxt]
    # a listing that reaches ipo.issue late: its earlier sessions are read back too
    q("""insert into ipo.issue (slug, company, symbol, isin, status, opened, closed, listed_on, final_price)
         values ('zqgone', 'Zq Gone Limited', 'ZQGONE', 'INE9ZQO01012', 'listed', '2019-05-02', '2019-05-06', %s, 900)""", new[2])
    then = calendars.next_session(CAL, nxt)
    stored(then, then)
    assert set(calendars.sessions(CAL, new[2], then)) == set(daily(then)[0])


@pytest.mark.db
def test_a_company_that_stopped_mid_week_gets_its_last_trading_day_and_loses_it_if_it_trades_again(s3, monkeypatch):
    """#721: past session 273 only each week's last session was read, so the days before a mid-week stop were lost."""
    import sys
    listed = ISSUES["ZQALPHA"][3]
    days = calendars.sessions(CAL, listed, D(2020, 9, 30))
    # a Wednesday well past session 273, whose week ends on a Friday
    stop = next(d for d in days[300:] if d.weekday() == 2 and calendars.next_session(CAL, d).weekday() == 3)
    later = [d for d in calendars.sessions(CAL, listed, D(2020, 12, 31)) if d > stop]
    end = later[29]                                                     # 30 sessions on
    src = Source()
    for d in later[:30]:
        src.skip[d] = ("ZQALPHA",)

    def at(d):
        monkeypatch.setattr(sys.modules[__name__], "NOW", datetime(d.year, d.month, d.day, 16, tzinfo=UTC))
        monkeypatch.setattr(lp, "newest_stored_session", lambda db: d)

    def last_traded():
        return q("select last_traded from ipo.issue where symbol = 'ZQALPHA'")[0][0]

    at(end)
    assert go(src, FileStore, "test.ipo_price_files", since=D(2019, 3, 5), until=end)[0] == "success"
    tr = go(src, lp.IpoListingPrices, PRICES, since=D(2019, 1, 1))     # a backfill without --until
    assert tr[0] == "success", tr[3] or tr[2]
    assert last_traded() == stop, checks(tr)["last_traded"]
    mine = [r for r in prices() if r[0] == "ZQALPHA"]
    assert max(r[1] for r in mine) == stop and mine[-1][4] is True
    assert [r[1] for r in mine if r[1] > stop - timedelta(days=stop.weekday())] == [stop]     # that week: the last day only
    again = go(src, lp.IpoListingPrices, PRICES, since=D(2019, 1, 1))
    assert again[0] == "success" and again[1] == 0, again[3] or again[2]
    # it trades again on a week's last session, which a later run reads
    back = next(d for d in calendars.sessions(CAL, end + timedelta(days=1), end + timedelta(days=21))
                if calendars.next_session(CAL, d).isocalendar()[:2] != d.isocalendar()[:2])
    at(back)
    assert go(src, FileStore, "test.ipo_price_files", since=calendars.next_session(CAL, end), until=back)[0] == "success"
    tr = go(src, lp.IpoListingPrices, PRICES, since=D(2019, 1, 1))
    assert tr[0] == "success", tr[3] or tr[2]
    assert last_traded() is None and "ZQALPHA trades again" in checks(tr)["last_traded"]["detail"]


@pytest.mark.db
def test_a_company_that_trades_only_mid_week_is_not_recorded_as_stopped(s3, monkeypatch):
    """PR #722's review: rows on Mondays only leave every week-end session empty, which is not a stop."""
    import sys
    listed = ISSUES["ZQALPHA"][3]
    days = calendars.sessions(CAL, listed, D(2020, 12, 31))
    start = days[300]
    end = [d for d in days if d > start][44]                            # 45 sessions of Mondays only
    src = Source()
    for d in days:
        if start < d <= end and d.weekday() != 0:
            src.skip[d] = ("ZQALPHA",)
    monkeypatch.setattr(sys.modules[__name__], "NOW", datetime(end.year, end.month, end.day, 16, tzinfo=UTC))
    assert go(src, FileStore, "test.ipo_price_files", since=listed, until=end)[0] == "success"
    tr = go(src, lp.IpoListingPrices, PRICES, since=D(2019, 1, 1))
    assert tr[0] == "success", tr[3] or tr[2]
    assert q("select last_traded from ipo.issue where symbol = 'ZQALPHA'")[0][0] is None
    monday = max(d for d in days if d <= end and d.weekday() == 0)
    assert max(r[1] for r in prices() if r[0] == "ZQALPHA") == monday


@pytest.mark.db
def test_an_issue_listed_before_the_calendar_starts_is_named_and_skipped(s3):
    q("""insert into ipo.issue (slug, company, symbol, status, opened, closed, listed_on, final_price)
         values ('zqold', 'Zq Old Limited', 'ZQOLD', 'listed', '2015-05-01', '2015-05-03', '2015-05-11', 50)""")
    tr = go(Source(), lp.IpoListingPrices, PRICES, since=D(2015, 1, 1), until=D(2019, 4, 30))
    assert tr[0] == "success", tr[3] or tr[2]
    assert "ZQOLD (listed 2015-05-11)" in checks(tr)["outside_calendar"]["detail"]


# ---------------------------------------------------------------------------------------------- ipo.benchmark
@pytest.mark.db
def test_the_first_benchmark_load_reads_the_history_and_checks_it_against_the_daily_files(s3):
    src = Source()
    tr = go(src, ib.IpoBenchmark, BENCH)
    assert tr[0] == "success", tr[3] or tr[2]
    rows = q("select trade_date, close, back_calculated from ipo.benchmark order by 1")
    assert rows[0][0] == D(2017, 1, 2) and rows[-1][0] == D(2026, 12, 24)
    assert all(b == (d < D(2024, 7, 19)) for d, _, b in rows)
    c = checks(tr)
    assert c["history_matches_daily"]["passed"] and "5 dates in both" in c["history_matches_daily"]["detail"]
    assert c["sessions_covered"]["passed"]
    assert sum(1 for p in src.calls if p.endswith("getHistoricaldatatabletoString")) == 10    # 2017 to 2026
    again = go(src, ib.IpoBenchmark, BENCH, workflow="weekly")
    assert again[0] == "success" and again[1] == 0


@pytest.mark.db
def test_a_daily_close_more_than_005_percent_from_the_history_rolls_the_benchmark_back(s3):
    src = Source()
    src.history_shift = DEC("2.00")                                     # about 0.15% on a close near 1,100
    tr = go(src, ib.IpoBenchmark, BENCH)
    assert tr[0] == "checks_failed" and "differ by more than 0.05%" in checks(tr)["history_matches_daily"]["detail"]
    assert q("select count(*) from ipo.benchmark")[0][0] == 0


@pytest.mark.db
def test_stored_rows_that_a_rerun_no_longer_matches_block_the_run(s3):
    src = Source()
    assert go(src, lp.IpoListingPrices, PRICES, **SAMPLE)[0] == "success"
    q("update ipo.issue set isin = 'INE9ZQY01017' where symbol = 'ZQALPHA'")      # as if the matching rule changed
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    assert tr[0] == "checks_failed" and "ZQALPHA 2019-03-05" in checks(tr)["stored_rows_found"]["detail"]


def test_the_shipped_exceptions_name_aubank_with_its_source_and_an_entry_without_one_is_refused(tmp_path):
    assert set(lp.prev_close_exceptions()) == {"AUBANK"}
    bad = tmp_path / "x.yaml"
    bad.write_text("prev_close_exceptions:\n  - {symbol: ZQX, reason: a test}\n")
    with pytest.raises(ValueError, match="source"):
        lp.prev_close_exceptions(bad)


@pytest.mark.db
def test_a_named_exception_passes_the_prev_close_check_and_is_named_as_one(s3, tmp_path, monkeypatch):
    cfg = tmp_path / "listing_prices.yaml"
    cfg.write_text("prev_close_exceptions:\n  - {symbol: ZQGAMMA, reason: a test, source: a test}\n")
    monkeypatch.setattr(lp, "CONFIG", cfg)
    src = Source()
    src.prev[D(2019, 3, 18)] = {"ZQGAMMA": DEC("330")}
    tr = go(src, lp.IpoListingPrices, PRICES, **SAMPLE)
    c = checks(tr)["prev_close"]
    assert c["passed"] and "ZQGAMMA (330 against 300; a named exception)" in c["detail"]


# ---------------------------------------------------------------------------------------------- ipo.corporate_actions
CA = "test.ipo_corporate_actions"


def action(symbol, isin, ex, subject, fv="10"):
    return {"symbol": symbol, "series": "EQ", "isin": isin, "faceVal": fv, "subject": subject,
            "exDate": f"{ex:%d-%b-%Y}", "recDate": f"{ex:%d-%b-%Y}", "comp": symbol}


FILLER = [action(f"ZQF{i:03d}", f"INE9ZF{i:03d}011", D(y, 6, 2), "Dividend - Rs 1 Per Share")
          for y in range(2019, 2027) for i in range(60)]                     # other companies' rows, every year


class ActionSource(Source):
    """NSE's corporate-actions API: market-wide when `market` is on, else only a per-symbol reply."""

    def __init__(self, market=True):
        super().__init__()
        self.market = market
        self.refuse = False
        self.rows = [
            action("ZQSPLIT", "INE9ZQS01027", D(2019, 6, 3), "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share"),
            action("ZQALPHA", "INE9ZQA01011", D(2019, 6, 10), "Bonus 1:1"),
            action("ZQALPHA", "INE9ZQA01011", D(2019, 7, 1), "Dividend - Rs 2 Per Share"),
            action("ZQGAMMA", "INE9ZQX01019", D(2019, 6, 17), "Bonus 1:1"),          # another company's ISIN
            action("ZQBETA", "INE9ZQB01019", D(2019, 3, 1), "Bonus 1:1"),            # before its listing
        ]
        self.asked: list[dict] = []

    def __call__(self, req):
        u = urlsplit(str(req.url))
        if u.path.endswith("/api/corporates-corporateActions"):
            from urllib.parse import parse_qs
            qs = {k: v[0] for k, v in parse_qs(u.query).items()}
            self.asked.append(qs)
            if self.refuse:
                return httpx.Response(403)
            if "symbol" in qs:
                return httpx.Response(200, json=[r for r in self.rows if r["symbol"] == qs["symbol"]])
            if not self.market:
                return httpx.Response(200, json=self.rows[:3])
            a = datetime.strptime(qs["from_date"], "%d-%m-%Y").date()
            b = datetime.strptime(qs["to_date"], "%d-%m-%Y").date()
            got = [r for r in self.rows + FILLER if a <= datetime.strptime(r["exDate"], "%d-%b-%Y").date() <= b]
            return httpx.Response(200, json=got)
        if u.netloc == "www.nseindia.com" and u.path == "/":
            return httpx.Response(200, text="<html></html>")
        return super().__call__(req)


def closes(prices):
    def fake(self, f, out, iid, d):
        sym = out.issues[iid].symbol
        return prices.get((sym, d))
    return fake


@pytest.mark.db
def test_a_market_wide_read_matches_actions_by_isin_and_checks_each_factor_against_the_closes(s3, monkeypatch):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    prev = calendars.previous_session(CAL, D(2019, 6, 10))
    monkeypatch.setattr(ica.IpoCorporateActions, "_close", closes({
        ("ZQALPHA", prev): (DEC(200), DEC(200)), ("ZQALPHA", D(2019, 6, 10)): (DEC(101), DEC(102)),   # halves: applied
        ("ZQSPLIT", calendars.previous_session(CAL, D(2019, 6, 3))): (DEC(500), DEC(500)),
        ("ZQSPLIT", D(2019, 6, 3)): (DEC(498), DEC(499)),                     # no fall on a 1:5 split: held
    }))
    src = ActionSource()
    tr = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))
    assert tr[0] == "success", tr[3] or tr[2]
    c = checks(tr)
    assert c["route"]["detail"].startswith("market-wide")
    assert not any("symbol" in a for a in src.asked)                          # no per-company request
    rows = q("""select i.symbol, a.ex_date, a.kind, a.factor, a.status from ipo.corporate_action a
                join ipo.issue i on i.id = a.issue_id where i.symbol like 'ZQ%%' order by 1, 2""")
    assert rows == [("ZQALPHA", D(2019, 6, 10), "bonus", DEC("0.5"), "applied"),
                    ("ZQSPLIT", D(2019, 6, 3), "split", DEC("0.2"), "held")]
    assert "plausibility" in c["held"]["detail"]
    assert "ZQGAMMA 2019-06-17: Bonus 1:1 (ISIN INE9ZQX01019" in c["unread_rows"]["detail"]       # another company's
    src.asked.clear()
    again = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))
    assert again[0] == "success" and again[1] == 0 and not src.asked           # the same day's stored replies
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")


@pytest.mark.db
def test_without_a_date_range_read_each_issue_is_asked_for_by_its_symbol(s3, monkeypatch):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    monkeypatch.setattr(ica.IpoCorporateActions, "_close", closes({}))
    src = ActionSource(market=False)
    tr = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))
    assert tr[0] == "success", tr[3] or tr[2]
    assert checks(tr)["route"]["detail"].startswith("per issue")
    assert sorted(a["symbol"] for a in src.asked if "symbol" in a) == sorted(s for s in ISSUES if ISSUES[s][1])
    got = q("""select i.symbol, a.status from ipo.corporate_action a join ipo.issue i on i.id = a.issue_id
               where i.symbol like 'ZQ%%' order by 1""")
    assert got == [("ZQALPHA", "held"), ("ZQSPLIT", "held")]                 # no closes: held, never guessed
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")


@pytest.mark.db
def test_a_price_move_no_action_explains_is_named_and_so_is_a_row_no_rule_reads(s3):
    """NSE's record can lack an action: AvenuesAI's 10-for-1 consolidation of October 2026 (#688)."""
    from ft.jobs.tasks import ipo_corporate_actions as ica
    assert go(Source(), lp.IpoListingPrices, PRICES, **SAMPLE)[0] == "success"
    for sym in ("ZQALPHA", "ZQGAMMA"):                       # both fall to a tenth on 3 May: one has its split on record
        q("""insert into ipo.price (issue_id, trade_date, series, open, high, low, close, prev_close, volume, is_weekly,
                                    raw_file_id)
             select issue_id, date '2019-05-03', series, open / 10, high / 10, low / 10, close / 10, close, volume, true,
                    raw_file_id from ipo.price where trade_date = '2019-04-30'
                and issue_id = (select id from ipo.issue where symbol = %s)""", sym)
    src = ActionSource()
    src.rows = [action("ZQALPHA", "INE9ZQA01011", D(2019, 5, 3), "Face Value Split - From Rs 10/- To Re 1/-"),
                action("ZQSPLIT", "INE9ZQS01027", D(2019, 5, 2), "Something New")]
    c = checks(go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1)))
    assert not c["unexplained_moves"]["passed"] and not c["unexplained_moves"]["blocking"]
    assert "ZQGAMMA 2019-04-30 to 2019-05-03" in c["unexplained_moves"]["detail"]
    assert "0.10 times" in c["unexplained_moves"]["detail"] and "ZQALPHA" not in c["unexplained_moves"]["detail"]
    assert c["unread_rows"]["detail"] == "ZQSPLIT 2019-05-02: Something New"


def review(tmp_path, text):
    from textwrap import dedent
    path = tmp_path / "corporate_actions.yaml"
    path.write_text(dedent(text))
    return path


def test_the_reviewed_list_names_a_source_for_every_entry_and_a_malformed_one_fails(tmp_path):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    releases, added = ica.load_reviewed()                    # the real file
    assert {(r.name, r.factor) for r in releases} == {("VISHWARAJ 2021-10-21 split", DEC("0.2")),
                                                      ("EASEMYTRIP 2022-11-21 split", DEC("0.5")),
                                                      ("EASEMYTRIP 2022-11-21 bonus", DEC("0.25"))}
    assert [(r.name, r.factor, r.resumed_on) for r in added] == [("INFIBEAM 2026-10-13 consolidation", 10, D(2026, 10, 19))]
    assert all("https://" in r.source and r.approved for r in releases + added)
    good = {"symbol": "ZQALPHA", "ex_date": "2019-06-10", "kind": "bonus", "factor": "0.5", "reason": "r", "source": "s",
            "approved": "a", "subject": "Bonus 1:1"}
    def load(part="added", **change):
        e = {k: v for k, v in (good | change).items() if v is not None}
        return ica.load_reviewed(review(tmp_path, f"{part}:\n  - " + "\n    ".join(f"{k}: {v}" for k, v in e.items())))
    assert load()[1][0].factor == DEC("0.5")
    for bad in ({"source": None}, {"source": "''"}, {"approved": None}, {"factor": "0.25"}, {"factor": "-1"}, {"factor": "x"},
                {"ex_date": "soon"}, {"kind": "demerger"}, {"subject": "Bonus"}, {"extra": "1"}, {"resumed_on": "2019-06-01"}):
        with pytest.raises(ValueError, match="corporate_actions.yaml added"):
            load(**bad)
    with pytest.raises(ValueError, match="releases"):
        load("releases")                                     # a subject belongs to an added action only
    with pytest.raises(ValueError, match="at the top"):
        load("other")


@pytest.mark.db
def test_a_release_applies_only_what_the_price_check_held_and_only_with_the_records_own_ratio(s3, monkeypatch, tmp_path):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    def before(d):
        return calendars.previous_session(CAL, d)
    a, b = D(2019, 6, 3), D(2019, 6, 10)
    monkeypatch.setattr(ica.IpoCorporateActions, "_close", closes({
        ("ZQSPLIT", before(a)): (DEC(181), DEC("181.45")), ("ZQSPLIT", a): (DEC(40), DEC("43.55")),   # +20.01%: at the limit
        ("ZQALPHA", before(b)): (DEC(400), DEC(400)), ("ZQALPHA", b): (DEC(55), DEC("60.05")),        # split and bonus, +20.1%
    }))
    src = ActionSource()
    src.rows = [action("ZQSPLIT", "INE9ZQS01027", a, "Face Value Split - From Rs 10/- Per Share To Rs 2/- Per Share"),
                action("ZQALPHA", "INE9ZQA01011", b, "Bonus 3:1"),
                action("ZQALPHA", "INE9ZQA01011", b, "Face Value Split - From Rs 2/- Per Share To Re 1/- Per Share"),
                action("ZQGAMMA", "INE9ZQG01018", b, "Bonus 1:1")]                                    # no closes: held
    def entry(sym, d, kind, factor):
        return f"\n  - {{symbol: {sym}, ex_date: {d}, kind: {kind}, factor: {factor}, reason: r, source: s, approved: me}}"
    def run_with(*entries):
        monkeypatch.setattr(ica, "REVIEW_FILE", review(tmp_path, "releases:" + "".join(entries)))
        tr = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))
        assert tr[0] == "success", tr[3] or tr[2]
        return tr, {(r[0], r[1]): r[2:] for r in q("""select i.symbol, a.kind, a.status, a.factor, a.reason
            from ipo.corporate_action a join ipo.issue i on i.id = a.issue_id where i.symbol like 'ZQ%%'""")}
    tr, got = run_with(entry("ZQSPLIT", a, "split", 0.25), entry("ZQALPHA", b, "split", 0.5), entry("ZQGAMMA", b, "bonus", 0.5))
    assert {v[0] for v in got.values()} == {"held"}
    said = checks(tr)["reviewed"]
    assert not said["passed"] and not said["blocking"]
    assert "ZQSPLIT 2019-06-03 split: its factor 0.25 isn't the record's 0.2" in said["detail"]
    assert "ZQALPHA 2019-06-10 split: another action held on that ex-date isn't released" in said["detail"]
    assert "ZQGAMMA 2019-06-10 bonus: no split" in said["detail"]                # no close to check against: never released
    every = (entry("ZQSPLIT", a, "split", 0.2), entry("ZQALPHA", b, "split", 0.5), entry("ZQALPHA", b, "bonus", 0.25))
    tr, got = run_with(*every)
    assert tr[1] == 3 and checks(tr)["reviewed"]["passed"]
    assert got[("ZQSPLIT", "split")][:2] == ("applied", DEC("0.2")) and "Source: s. Approved: me" in got[("ZQSPLIT", "split")][2]
    assert got[("ZQALPHA", "split")][0] == got[("ZQALPHA", "bonus")][0] == "applied" and got[("ZQGAMMA", "bonus")][0] == "held"
    assert run_with(*every)[0][1] == 0                                          # a repeat writes nothing
    assert run_with()[1][("ZQSPLIT", "split")][0] == "held"                       # an entry taken out holds it again
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")


@pytest.mark.db
def test_an_action_missing_from_nses_record_is_added_with_its_source_and_never_applied_twice(s3, monkeypatch, tmp_path):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    assert go(Source(), lp.IpoListingPrices, PRICES, **SAMPLE)[0] == "success"
    ex, back = D(2019, 4, 10), D(2019, 4, 15)                                    # suspended from the 10th, back on the 15th
    price = {("ZQALPHA", calendars.previous_session(CAL, ex)): (DEC(15), DEC("14.5")), ("ZQALPHA", back): (DEC(140), DEC(139))}
    monkeypatch.setattr(ica.IpoCorporateActions, "_close", closes(price))
    monkeypatch.setattr(ica, "REVIEW_FILE", review(tmp_path, """
        added:
          - symbol: ZQALPHA
            ex_date: 2019-04-10
            resumed_on: 2019-04-15
            kind: consolidation
            subject: Consolidation Of Equity Shares From Re 1/- Per Share To Rs 10/- Per Share
            factor: 10
            reason: not in the record
            source: the exchange's circular
            approved: me
        """))
    src = ActionSource()
    src.rows = []
    def run_now():
        tr = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))
        assert tr[0] == "success", tr[3] or tr[2]
        return tr, q("""select a.ex_date, a.status, a.factor, a.reason, r.content_date from ipo.corporate_action a
                        join ipo.issue i on i.id = a.issue_id join core.raw_file r on r.id = a.raw_file_id
                        where i.symbol = 'ZQALPHA' order by a.ex_date, a.factor nulls first""")
    tr, got = run_now()
    assert tr[1] == 1 and len(got) == 1 and got[0][:3] == (ex, "applied", 10)
    assert got[0][3] == "added by hand: not in the record. Source: the exchange's circular. Approved: me"
    assert got[0][4] == back                                                     # the file of the first new-share session
    assert "ZQALPHA 2019-04-10 consolidation added (14.5 on 2019-04-09 to 139 on 2019-04-15)" in checks(tr)["reviewed"]["detail"]
    assert run_now()[0][1] == 0
    price[("ZQALPHA", back)] = (DEC(15), DEC(15))                                # no rise: held, though a hand added it
    tr, got = run_now()
    assert got[0][1] == "held" and "added by hand, held (the plausibility check failed" in got[0][3]
    price[("ZQALPHA", back)] = (DEC(140), DEC(139))
    src.rows = [action("ZQALPHA", "INE9ZQA01011", back, "Consolidation Of Shares From Re 1/- To Rs 10/-")]
    price[("ZQALPHA", calendars.previous_session(CAL, back))] = (DEC(15), DEC("14.5"))
    q("delete from ops.http_cache where url like '%%corporates-corporateActions%%'")   # NSE's record has it now
    tr, got = run_now()
    assert [(g[0], g[1], g[2]) for g in got] == [(ex, "held", None), (back, "applied", 10)]
    assert got[0][3].startswith("added by hand, no longer used")
    assert "NSE's record has it now" in checks(tr)["reviewed"]["detail"]
    assert run_now()[0][1] == 0
    q("delete from ipo.corporate_action where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")


@pytest.mark.db
def test_a_refusal_never_falls_back_to_one_request_per_company(s3):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    src = ActionSource()
    src.refuse = True
    tr = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))
    assert tr[0] == "checks_failed" and "NSE refused the market-wide request" in checks(tr)["lists_read"]["detail"]
    assert len(src.asked) == 2 and not any("symbol" in a for a in src.asked)   # the try and its one fresh-cookie retry


@pytest.mark.db
def test_the_closes_come_from_ipo_price_then_a_stored_file_and_never_from_nse(s3):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    assert go(Source(), lp.IpoListingPrices, PRICES, **SAMPLE)[0] == "success"
    kept, filed = D(2019, 4, 15), D(2019, 4, 23)
    q("delete from ipo.price where trade_date = %s and issue_id in (select id from ipo.issue where symbol like 'ZQ%%')", filed)
    src = ActionSource()
    src.rows = [action("ZQALPHA", "INE9ZQA01011", d, "Bonus 1:1") for d in (kept, filed)]
    tr = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))
    assert tr[0] == "success", tr[3] or tr[2]
    got = q("""select a.ex_date, a.reason from ipo.corporate_action a join ipo.issue i on i.id = a.issue_id
               where i.symbol = 'ZQALPHA' order by 1""")
    assert [g[0] for g in got] == [kept, filed]
    assert all(g[1].startswith("the plausibility check failed") for g in got)  # both closes found, and no fall in them
    assert not any("/EQUITIES/" in p for p in src.calls)


def test_a_reply_reads_as_market_wide_only_with_many_companies_all_inside_the_year():
    from ft.jobs.tasks import ipo_corporate_actions as ica
    y = (D(2025, 1, 1), D(2025, 12, 31))
    year = [r for r in FILLER if r["exDate"].endswith("2025")]
    assert ica.market_wide(year, *y) is None
    assert "companies" in ica.market_wide(year[:5], *y)
    assert "inside" in ica.market_wide(year + [action("ZQOLD", "INE9ZQO01019", D(2024, 5, 1), "Bonus 1:1")], *y)


# ---------------------------------------------------------------------------------------- #689's review, 29 Dec 2026
def recent_rows():
    """Other companies' rows inside the weekly window (NOW less 60 days)."""
    return [action(f"ZQF{i:03d}", f"INE9ZF{i:03d}011", D(2026, 12, 1), "Dividend - Rs 1 Per Share") for i in range(60)]


class WeeklySource(ActionSource):
    def __init__(self, reply=None):
        super().__init__()
        self.reply = reply                                   # what the corporate-actions API answers, if not the rows
        self.rows = []

    def __call__(self, req):
        if self.reply is not None and urlsplit(str(req.url)).path.endswith("/api/corporates-corporateActions"):
            self.asked.append({})
            return self.reply()
        return super().__call__(req)


@pytest.mark.db
@pytest.mark.parametrize("reply", [
    lambda: httpx.Response(500),
    lambda: httpx.Response(200, json=[]),
    lambda: httpx.Response(200, json=recent_rows()[:3]),
    lambda: httpx.Response(200, text="<html>busy</html>"),
    lambda: httpx.Response(200, json={"error": "busy"}),
    lambda: httpx.Response(200, json=[{k: v for k, v in r.items() if k != "subject"} for r in recent_rows()]),
], ids=["http-500", "empty", "short", "a-page", "not-a-list", "no-subjects"])
def test_a_weekly_run_that_did_not_read_its_window_fails(s3, reply):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    tr = go(WeeklySource(reply), ica.IpoCorporateActions, CA, workflow="weekly")
    assert tr[0] == "checks_failed", checks(tr)
    assert not checks(tr)["lists_read"]["passed"] and "wasn't read" in checks(tr)["lists_read"]["detail"]


@pytest.mark.db
@pytest.mark.parametrize("empty_year", [2020, 2026])
def test_a_backfill_year_that_comes_back_empty_fails(s3, empty_year):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    src = ActionSource()
    real = src.__class__.__call__

    def answer(req):
        if "to_date=" in str(req.url) and str(req.url).split("to_date=")[1][6:10] == str(empty_year):
            return httpx.Response(200, json=[])
        return real(src, req)

    tr = go(answer, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))
    assert tr[0] == "checks_failed" and f"{empty_year}: 0 rows" in checks(tr)["lists_read"]["detail"]
    src.asked.clear()
    tr = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))        # the same day, NSE answering properly again
    assert tr[0] == "success", tr[3] or tr[2]
    assert [a["to_date"][6:] for a in src.asked] == [str(empty_year)]      # only the bad stored reply is asked for again


def test_the_kept_sessions_never_change_behind_the_newest_one():
    """A daily run wants only sessions after the newest stored price, so a session must be kept from the day it happens:
    none may join the list later (the anniversary windows did, #689's review)."""
    for listed in (D(2019, 3, 4), D(2020, 2, 28), D(2021, 1, 8), D(2022, 5, 17), D(2024, 11, 13), D(2022, 1, 3)):
        full = lp.kept_sessions(listed, D(2027, 1, 20))
        for last in calendars.sessions(CAL, listed, D(2027, 1, 20))[260:]:
            assert lp.kept_sessions(listed, last) == {d: w for d, w in full.items() if d <= last}, (listed, last)


@pytest.mark.db
def test_daily_runs_store_every_session_of_an_anniversary_window(s3, monkeypatch):
    import sys
    q("delete from ipo.issue where symbol like 'ZQ%%' and symbol <> 'ZQGAMMA'")
    listed = ISSUES["ZQGAMMA"][3]                # its 2nd anniversary is a Thursday: a Friday's weekly row falls inside
    before = D(2021, 3, 5)
    window = calendars.sessions(CAL, D(2021, 3, 1), lp.anniversary(listed, 2))[-6:]
    assert lp.anniversary(listed, 2).weekday() == 3 and window[1].weekday() == 4
    src = Source()

    def evening(d):
        return datetime(d.year, d.month, d.day, 16, tzinfo=UTC)

    q("update ops.task_run set started_at = '2018-01-01' where task_key = %s", PRICES)    # other tests' runs
    monkeypatch.setattr(sys.modules[__name__], "NOW", evening(before))
    assert go(src, lp.IpoListingPrices, PRICES, since=D(2019, 1, 1), until=before)[0] == "success"
    for d in calendars.sessions(CAL, calendars.next_session(CAL, before), window[-1]):
        monkeypatch.setattr(sys.modules[__name__], "NOW", evening(d))
        assert go(src, FileStore, "test.ipo_price_files", since=d, until=d)[0] == "success"
        monkeypatch.setattr(lp, "newest_stored_session", lambda db, d=d: d)
        tr = go(src, lp.IpoListingPrices, PRICES, workflow="daily")
        assert tr[0] == "success", tr[3] or tr[2]
        q("update ops.task_run set started_at = %s where id = (select max(id) from ops.task_run where task_key = %s)",
          NOW, PRICES)
    assert set(window) <= {r[1] for r in prices()}


def halved_on(monkeypatch, ica, ex: list):
    """Closes that halve on `ex[0]`, so a 1:1 bonus of that date passes the price check."""
    monkeypatch.setattr(ica.IpoCorporateActions, "_close", lambda self, f, out, iid, d:
                        (DEC(200), DEC(200)) if d < ex[0] else (DEC(101), DEC(101)))


def bonus_rows(symbol="ZQALPHA"):
    return q("""select a.ex_date, a.subject, a.status, a.factor, a.reason from ipo.corporate_action a
                join ipo.issue i on i.id = a.issue_id where i.symbol = %s order by a.ex_date, a.subject""", symbol)


@pytest.mark.db
@pytest.mark.parametrize("workflow", ["weekly", "backfill"])
@pytest.mark.parametrize("revised", [(D(2026, 12, 1), "Bonus Issue 1:1"), (D(2026, 12, 3), "Bonus 1:1"),
                                     (D(2026, 12, 1), "BONUS 1:1")], ids=["reworded", "redated", "recased"])
def test_an_action_nse_no_longer_carries_keeps_no_factor(s3, monkeypatch, workflow, revised):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    ex = [D(2026, 12, 1)]
    halved_on(monkeypatch, ica, ex)
    src = WeeklySource()

    def run_with(day, subject):
        ex[0] = day
        src.rows = [action("ZQALPHA", "INE9ZQA01011", day, subject)] + recent_rows()
        q("delete from ops.http_cache where url like '%%corporates-corporateActions%%'")
        tr = go(src, ica.IpoCorporateActions, CA, workflow=workflow, since=D(2019, 1, 1) if workflow == "backfill" else None)
        assert tr[0] == "success", tr[3] or tr[2]
        return tr

    run_with(D(2026, 12, 1), "Bonus 1:1")
    tr = run_with(*revised)
    got = bonus_rows()
    assert [r[3] for r in got if r[2] == "applied"] == [DEC("0.5")], got
    old = next(r for r in got if (r[0], r[1]) == (D(2026, 12, 1), "Bonus 1:1"))
    assert old[2:4] == ("held", None) and "no longer in NSE's record" in old[4]
    assert "ZQALPHA 2026-12-01 bonus" in checks(tr)["gone"]["detail"]
    assert run_with(*revised)[1] == 0                                                # and then it stays
    run_with(D(2026, 12, 1), "Bonus 1:1")                                            # NSE carries it again
    assert [(r[1], r[3]) for r in bonus_rows() if r[2] == "applied"] == [("Bonus 1:1", DEC("0.5"))]


@pytest.mark.db
def test_a_company_a_run_did_not_read_keeps_its_rows(s3, monkeypatch):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    halved_on(monkeypatch, ica, [D(2026, 12, 1)])
    src = WeeklySource()
    src.rows = [action("ZQALPHA", "INE9ZQA01011", D(2026, 12, 1), "Bonus 1:1")] + recent_rows()
    assert go(src, ica.IpoCorporateActions, CA, workflow="weekly")[0] == "success"
    q("update ipo.issue set isin = null where symbol = 'ZQALPHA'")                   # no longer followed
    src.rows = recent_rows()
    assert go(src, ica.IpoCorporateActions, CA, workflow="weekly")[0] == "success"
    assert [r[2] for r in bonus_rows()] == ["applied"]


@pytest.mark.db
def test_one_action_is_never_applied_twice_even_when_the_old_row_was_not_read_again(s3, monkeypatch):
    """A weekly run reads 60 days: a row NSE re-dated from before them into them can't be seen to be gone."""
    from ft.jobs.tasks import ipo_corporate_actions as ica
    old, new = D(2026, 10, 22), D(2026, 11, 2)                                       # the window starts on 27 Oct
    ex = [old]
    halved_on(monkeypatch, ica, ex)
    src = WeeklySource()
    src.rows = [action("ZQALPHA", "INE9ZQA01011", old, "Bonus 1:1")] + recent_rows()
    assert go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))[0] == "success"
    src.rows = [action("ZQALPHA", "INE9ZQA01011", new, "Bonus 1:1")] + recent_rows()
    ex[0] = new
    tr = go(src, ica.IpoCorporateActions, CA, workflow="weekly")
    assert tr[0] == "checks_failed" and "ZQALPHA bonus 2026-10-22 and 2026-11-02" in checks(tr)["one_per_action"]["detail"]
    assert [(r[0], r[2]) for r in bonus_rows()] == [(old, "applied")]                # rolled back: the last good rows stay
    q("delete from ops.http_cache where url like '%%corporates-corporateActions%%'")
    tr = go(src, ica.IpoCorporateActions, CA, since=D(2019, 1, 1))                   # a backfill reads both dates
    assert tr[0] == "success", tr[3] or tr[2]
    assert [(r[0], r[2]) for r in bonus_rows()] == [(old, "held"), (new, "applied")]


@pytest.mark.db
@pytest.mark.parametrize("year", [2017, 2019, 2026])
def test_a_benchmark_history_year_with_no_close_fails(s3, year):
    src = Source()

    def answer(req):
        if req.url.path.endswith("getHistoricaldatatabletoString") and f"-{year}','endDate'" in req.content.decode():
            return httpx.Response(200, json=[])
        return src(req)

    tr = go(answer, ib.IpoBenchmark, BENCH, since=D(2017, 1, 1))
    assert tr[0] == "checks_failed" and f"history {year}: no close" in checks(tr)["files_read"]["detail"]


@pytest.mark.db
def test_a_row_nse_dropped_does_not_stop_a_hand_added_one(s3, monkeypatch, tmp_path):
    from ft.jobs.tasks import ipo_corporate_actions as ica
    ex = D(2026, 12, 1)
    halved_on(monkeypatch, ica, [ex])
    src = WeeklySource()
    src.rows = [action("ZQALPHA", "INE9ZQA01011", ex, "Bonus 1:1")] + recent_rows()
    assert go(src, ica.IpoCorporateActions, CA, workflow="weekly")[0] == "success"
    src.rows = recent_rows()                                                        # NSE drops it
    assert go(src, ica.IpoCorporateActions, CA, workflow="weekly")[0] == "success"
    monkeypatch.setattr(ica, "REVIEW_FILE", review(tmp_path, """
        added:
          - {symbol: ZQALPHA, ex_date: 2026-12-01, kind: bonus, subject: "Bonus 1:1 (circular)", factor: 0.5,
             reason: r, source: s, approved: me}
        """))
    monkeypatch.setattr(ica.bh, "url_for", lambda ex_, d: (None, "https://example.invalid/bhav"))
    from ft.jobs.fetch import Fetcher
    raw = q("select max(id) from core.raw_file")[0][0]
    monkeypatch.setattr(Fetcher, "stored", lambda self, url, **kw: type("G", (), {"raw_file_id": raw})()
                        if url.endswith("/bhav") else None)
    tr = go(src, ica.IpoCorporateActions, CA, workflow="weekly")
    assert tr[0] == "success", tr[3] or tr[2]
    assert [(r[1], r[3]) for r in bonus_rows() if r[2] == "applied"] == [("Bonus 1:1 (circular)", DEC("0.5"))], checks(tr)
