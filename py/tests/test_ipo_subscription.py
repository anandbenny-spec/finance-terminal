"""ipo.subscription (IPO-06, #690; Spec 03 §5.1, §5.4): books read from the detail records ipo.issues stored, with no
request of its own. Every company, symbol and figure here is invented: nothing in this file is an NSE reply. The
pure part is tested as a function; the task runs through the runner against the test database as job_writer, with a
transport that refuses every request (so any network call fails the test) and a local S3 server (moto)."""
import hashlib
import itertools
import json
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import boto3
import httpx
import psycopg
import pytest
from conftest import dsn
from moto.server import ThreadedMotoServer

from ft.jobs import config
from ft.jobs.fetch import Fetcher, HttpClient
from ft.jobs.runner import run
from ft.jobs.tasks import ipo_subscription as sub
from ft.jobs.tasks.ipo_subscription import IpoSubscription, Issue, Record, Sorted, detail_urls, sort_records

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
PORT, BUCKET = 5598, "subscription-raw"
ENDPOINT = f"http://127.0.0.1:{PORT}"
KEY = "test.ipo_subscription"
NOW = datetime(2026, 12, 27, 1, 30, tzinfo=UTC)            # 07:00 IST, Sunday 27 Dec 2026
_seq = itertools.count(1)


def cell(sr, category, offered, bid, times):
    return {"srNo": sr, "category": category, "noOfShareOffered": offered, "noOfSharesBid": bid,
            "noOfTotalMeant": times}


def rows(scale=1, retail="Retail Individual Investors(RIIs)"):
    """A book that adds up: QIB 4, NII 3 (with its two bands), retail 7, total 14 million shares offered."""
    return [
        {"srNo": "Sr.No.", "category": "Category", "noOfShareOffered": "x", "noOfSharesBid": "x", "noOfTotalMeant": "x"},
        cell("1", "Qualified Institutional Buyers(QIBs)", "4000000", str(48000000 * scale), str(12 * scale)),
        cell("2", "Non Institutional Investors", "3000000", str(60000000 * scale), str(20 * scale)),
        cell("2.1", "Non Institutional Investors(Bid amount of more than Ten Lakh Rupees)", "2000000",
             str(50000000 * scale), str(25 * scale)),
        cell("2.2", "Non Institutional Investors(Bid amount of more than Two Lakh Rupees upto Ten Lakh Rupees)",
             "1000000", str(10000000 * scale), str(10 * scale)),
        cell("3", retail, "7000000", str(21000000 * scale), str(3 * scale)),
        cell(None, "Total", "1.4E7", str(129000000 * scale), None),
    ]


def reply(symbol, period="22-Dec-2026 to 24-Dec-2026", update="Updated as on 24-Dec-2026 19:00:00", book=None):
    return {"companyName": f"{symbol} Limited", "metaInfo": {"symbol": symbol},
            "issueInfo": {"dataList": [{"title": "Issue Period", "value": period}]},
            "activeCat": {"updateTime": update, "dataList": rows() if book is None else book}}


ISSUE = Issue(1, "ZQSUB", date(2026, 12, 22), date(2026, 12, 24), None)
AFTER = datetime(2026, 12, 25, 1, 0, tzinfo=UTC)           # read the morning after the close
DURING = datetime(2026, 12, 23, 1, 0, tzinfo=UTC)          # read while the offer was open


def sorted_(records, issue=ISSUE):
    out = Sorted()
    sort_records(issue, records, out)
    return out


# ---------------------------------------------------------------------------------------------- the pure rules
def test_an_ok_book_is_dated_by_its_own_as_on_day_in_india():
    out = sorted_([Record(10, AFTER, reply("ZQSUB", update="Updated as on 24-Dec-2026 23:45:00"))])
    (key, c), = out.books.items()
    assert key == (1, date(2026, 12, 24)) and c.book.state == "ok" and c.raw_file_id == 10
    assert [r.key for r in c.book.rows] == ["qib", "nii", "nii_large", "nii_small", "retail", "total"]
    assert c.book.rows[-1].times_derived and c.book.rows[-1].times == Decimal(129) / Decimal(14)


def test_an_empty_book_with_no_date_takes_the_closing_date_once_the_offer_has_closed():
    empty = rows()[:1] + [cell(None, "Total", "0", "0", "0")]
    out = sorted_([Record(11, AFTER, reply("ZQSUB", update="Updated as on null", book=empty))])
    (key, c), = out.books.items()
    assert key == (1, ISSUE.closed) and c.book.state == "empty" and c.book.as_on is None
    # read while the offer was still open, an undated empty book says nothing about a day: not stored
    out = sorted_([Record(12, DURING, reply("ZQSUB", update="Updated as on null", book=empty))])
    assert not out.books and out.no_date == ["ZQSUB (empty, record 12)"]


def test_a_broken_book_with_no_date_is_named_and_not_stored():
    cut = rows()
    cut[1] = cell("1", "Qualified Institutional Buyers(QIBs)", '"52', "70", None)
    out = sorted_([Record(13, AFTER, reply("ZQSUB", update="Updated as on null", book=cut))])
    assert not out.books and out.no_date == ["ZQSUB (broken, record 13)"]
    # with its date it is stored as broken, so a held book can be told from no book
    out = sorted_([Record(14, AFTER, reply("ZQSUB", book=cut))])
    assert out.books[(1, date(2026, 12, 24))].book.state == "broken"


def test_another_offers_record_and_a_book_outside_the_offer_window_are_skipped():
    out = sorted_([Record(15, AFTER, reply("ZQSUB", period="02-Jan-2024 to 04-Jan-2024")),
                   Record(16, AFTER, reply("ZQSUB", update="Updated as on 21-Dec-2026 19:00:00"))])
    assert not out.books
    assert out.other_offer == ["ZQSUB (record 15)"] and out.outside == ["ZQSUB 2026-12-21"]
    listed = Issue(1, "ZQSUB", date(2026, 12, 22), date(2026, 12, 24), date(2026, 12, 29))
    out = sorted_([Record(17, AFTER, reply("ZQSUB", update="Updated as on 30-Dec-2026 10:00:00"))], listed)
    assert out.outside == ["ZQSUB 2026-12-30"]


def test_a_record_with_no_book_stores_nothing():
    r = reply("ZQSUB")
    del r["activeCat"]
    out = sorted_([Record(18, AFTER, r)])
    assert not out.books and out.no_book == 1


def test_two_rows_of_one_category_hold_the_book():
    doubled = rows()
    doubled.insert(6, cell("4", "Retail Individual Investors", "0", "0", "0"))
    out = sorted_([Record(19, AFTER, reply("ZQSUB", book=doubled))])
    c = out.books[(1, date(2026, 12, 24))]
    assert c.book.state == "broken" and c.book.rows == () and "retail" in c.book.reason


def test_the_later_book_of_a_day_wins():
    early = Record(20, DURING, reply("ZQSUB", update="Updated as on 23-Dec-2026 17:00:00"))
    late = Record(21, DURING, reply("ZQSUB", update="Updated as on 23-Dec-2026 19:00:00", book=rows(2)))
    for order in ([early, late], [late, early]):
        assert sorted_(order).books[(1, date(2026, 12, 23))].raw_file_id == 21


def test_detail_urls_are_written_as_ipo_issues_records_them():
    assert detail_urls("ZQSUB") == ["https://www.nseindia.com/api/ipo-detail?symbol=ZQSUB&series=EQ",
                                    "https://www.nseindia.com/api/ipo-detail?symbol=ZQSUB&series=BE"]
    assert detail_urls("M&M")[0] == "https://www.nseindia.com/api/ipo-detail?symbol=M%26M&series=EQ"


def test_tasks_yaml_runs_it_daily_after_ipo_issues():
    t = config.load()["ipo.subscription"]
    assert t.rules == {"daily": "every 16 hours"} and t.run_after == ("ipo.issues",) and t.uses_nse
    assert not t.visitor_refreshable and IpoSubscription.key == "ipo.subscription"


# ---------------------------------------------------------------------------------------------- through the runner
@pytest.fixture(scope="module")
def s3():
    with psycopg.connect(JOB, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', 'ipo subscription test', '{daily}', '16 hours', '10 days', false)
                     on conflict (key) do nothing""", (KEY,))
    srv = ThreadedMotoServer(ip_address="127.0.0.1", port=PORT)
    srv.start()
    boto3.client("s3", endpoint_url=ENDPOINT, region_name="us-east-1", aws_access_key_id="test",
                 aws_secret_access_key="test").create_bucket(Bucket=BUCKET)
    yield
    srv.stop()


@pytest.fixture()
def clean():
    """Each test starts with no books and no IPO issues, and leaves none (the test database is shared, and other
    suites delete the issues a book points to)."""
    def wipe():
        q("delete from ipo.subscription")
        q("delete from ipo.subscription_book")
        q("delete from ipo.pipeline_row")
        q("delete from ipo.issue")
        q("delete from core.raw_file where source_url like %s", "%ipo-detail?symbol=ZQ%")   # the bucket starts empty too
        q("delete from ops.http_cache where url like %s", "%ipo-detail?symbol=ZQ%")
    wipe()
    yield
    wipe()


def storage():
    from ft.storage import Storage
    return Storage(ENDPOINT, BUCKET, "test", "test", region="us-east-1")


def q(sql, *a):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        cur = c.execute(sql, a)
        return cur.fetchall() if cur.description else None


def issue(symbol, opened=date(2026, 12, 22), closed=date(2026, 12, 24), status="closed", listed_on=None,
          recovered=False):
    return q("""insert into ipo.issue (slug, company, symbol, status, opened, closed, listed_on, recovered)
                values (%s, %s, %s, %s, %s, %s, %s, %s) returning id""",
             symbol.lower(), f"{symbol} Limited", symbol, status, opened, closed, listed_on, recovered)[0][0]


def stored_record(symbol, body: dict, at=AFTER, series="EQ") -> int:
    """A detail reply stored the way ipo.issues stores one: an object in the bucket and a core.raw_file row."""
    data = json.dumps(dict(body, _n=f"{uuid.uuid4()}-{next(_seq)}")).encode()     # distinct bytes per record
    obj = storage().put(data, source="nse", media_type="application/json", ext="json")
    tr = q("""insert into ops.task_run (job_run_id, task_key) values
              ((select id from ops.job_run order by id desc limit 1), %s) returning id""", KEY)[0][0]
    url = next(u for u in detail_urls(symbol) if u.endswith(series))
    return q("""insert into core.raw_file (object_key, source_id, source_url, sha256, bytes, media_type, fetched_at,
                                          task_run_id)
                values (%s, (select id from core.source where key = 'nse'), %s, %s, %s, 'application/json', %s, %s)
                returning id""", obj.object_key, url, hashlib.sha256(data).digest(), len(data), at, tr)[0][0]


def no_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"ipo.subscription made a request: {request.url}")


def task() -> IpoSubscription:
    class T(IpoSubscription):
        key = KEY
    t = T()
    t.workflows = ("daily",)
    return t


def go(workflow="daily", now=NOW, **job):
    if not q("select 1 from ops.job_run limit 1"):
        q("insert into ops.job_run (workflow, trigger, runner) values ('daily', 'cli', 'local')")
    http = HttpClient(transport=httpx.MockTransport(no_network), sleep=lambda s: None, clock=lambda: now)
    code = run(JOB, workflow, [task()], only=KEY, force=True, http=http, storage=storage, clock=lambda: now, **job)
    tr = q("""select status, rows_written, checks, error from ops.task_run where task_key = %s
              order by id desc limit 1""", KEY)[0]
    return code, tr, {c["name"]: c for c in (tr[2] or [])}


def books():
    return q("""select i.symbol, b.book_date, b.state, b.reason is not null, b.raw_file_id from ipo.subscription_book b
                  join ipo.issue i on i.id = b.issue_id order by i.symbol, b.book_date""")


@pytest.mark.db
def test_a_backfill_stores_past_books_from_stored_records_without_a_request(s3, clean):
    a = issue("ZQAONE", status="listed", listed_on=date(2026, 12, 29))
    issue("ZQBTWO", opened=date(2025, 3, 3), closed=date(2025, 3, 5), status="listed", listed_on=date(2025, 3, 10))
    ra = stored_record("ZQAONE", reply("ZQAONE"))
    empty = rows()[:1] + [cell(None, "Total", "0", "0", "0")]
    rb = stored_record("ZQBTWO", reply("ZQBTWO", period="03-Mar-2025 to 05-Mar-2025", update="Updated as on null",
                                       book=empty), at=datetime(2025, 3, 9, 3, 0, tzinfo=UTC))
    code, tr, checks = go("backfill", since=date(2016, 1, 1))
    assert code == 0 and tr[0] == "success", tr
    assert books() == [("ZQAONE", date(2026, 12, 24), "ok", False, ra),
                       ("ZQBTWO", date(2025, 3, 5), "empty", True, rb)]
    got = q("""select category, sort, label, offered, bid, times, times_derived, is_final, as_on from ipo.subscription
                where issue_id = %s order by sort""", a)
    assert [r[0] for r in got] == ["qib", "nii", "nii_large", "nii_small", "retail", "total"]
    assert got[0][1:7] == (1, "Qualified Institutional Buyers(QIBs)", Decimal(4000000), Decimal(48000000),
                           Decimal(12), False)
    assert got[-1][3] == Decimal(14000000) and got[-1][6] is True          # 1.4E7, and times derived
    assert all(r[7] for r in got)                                           # dated on the closing day: final
    assert got[0][8] == datetime(2026, 12, 24, 13, 30, tzinfo=UTC)
    assert checks["records_read"]["passed"] and checks["books_whole"]["passed"]
    assert not checks["held"]["passed"] and "ZQBTWO 2025-03-05 empty" in checks["held"]["detail"]
    # a second run reads nothing and changes nothing
    code, tr, checks = go("backfill", since=date(2016, 1, 1))
    assert code == 0 and tr[1] == 0 and "0 records read" in checks["records_read"]["detail"]


@pytest.mark.db
def test_a_daily_run_adds_each_days_book_and_only_the_closing_days_is_final(s3, clean):
    i = issue("ZQDAY", status="open")
    stored_record("ZQDAY", reply("ZQDAY", update="Updated as on 22-Dec-2026 19:00:00"), at=DURING)
    go(now=datetime(2026, 12, 23, 1, 30, tzinfo=UTC))
    # the latest book so far is from before the closing day: not final yet
    assert q("select bool_or(is_final) from ipo.subscription where issue_id = %s", i) == [(False,)]
    stored_record("ZQDAY", reply("ZQDAY", update="Updated as on 24-Dec-2026 19:00:00", book=rows(3)))
    code, tr, _checks = go()
    assert code == 0 and tr[0] == "success", tr
    assert [(b[1], b[2]) for b in books()] == [(date(2026, 12, 22), "ok"), (date(2026, 12, 24), "ok")]
    final = q("select book_date, bool_and(is_final), bool_or(is_final) from ipo.subscription where issue_id = %s "
              "group by book_date order by book_date", i)
    assert final == [(date(2026, 12, 22), False, False), (date(2026, 12, 24), True, True)]


@pytest.mark.db
def test_a_later_book_of_the_same_day_replaces_the_stored_one_in_place(s3, clean):
    i = issue("ZQSAME")
    stored_record("ZQSAME", reply("ZQSAME", update="Updated as on 24-Dec-2026 17:00:00"))
    go()
    later = stored_record("ZQSAME", reply("ZQSAME", update="Updated as on 24-Dec-2026 19:00:00", book=rows(2)))
    code, tr, _ = go()
    assert code == 0 and tr[0] == "success", tr
    assert books() == [("ZQSAME", date(2026, 12, 24), "ok", False, later)]
    assert q("select bid from ipo.subscription where issue_id = %s and category = 'qib'", i) == [(Decimal(96000000),)]
    assert q("select count(*) from ipo.subscription where issue_id = %s", i) == [(6,)]
    # an older book of that day, stored later, changes nothing
    stored_record("ZQSAME", reply("ZQSAME", update="Updated as on 24-Dec-2026 18:00:00", book=rows(5)))
    code, tr, _checks = go()
    assert code == 0 and books() == [("ZQSAME", date(2026, 12, 24), "ok", False, later)]
    assert q("select bid from ipo.subscription where issue_id = %s and category = 'qib'", i) == [(Decimal(96000000),)]


@pytest.mark.db
def test_a_later_broken_book_keeps_the_stored_ok_one_and_warns(s3, clean):
    issue("ZQKEEP")
    first = stored_record("ZQKEEP", reply("ZQKEEP", update="Updated as on 24-Dec-2026 17:00:00"))
    go()
    cut = rows()
    cut[5] = cell("3", "Retail Individual Investors(RIIs)", '"70', "1", None)
    stored_record("ZQKEEP", reply("ZQKEEP", update="Updated as on 24-Dec-2026 19:00:00", book=cut))
    code, tr, checks = go()
    assert code == 0 and tr[0] == "success", tr
    assert books() == [("ZQKEEP", date(2026, 12, 24), "ok", False, first)]
    assert not checks["skipped"]["passed"] and "ZQKEEP 2026-12-24 (a later broken book)" in checks["skipped"]["detail"]


@pytest.mark.db
def test_the_kept_book_warning_names_only_the_missing_categories(s3, clean):
    issue("ZQLESS")
    first = stored_record("ZQLESS", reply("ZQLESS", update="Updated as on 24-Dec-2026 17:00:00"))
    go()
    stored_record("ZQLESS", reply("ZQLESS", update="Updated as on 24-Dec-2026 19:00:00",
                                  book=rows(retail="Employees")))
    code, _tr, checks = go()
    assert code == 0 and books() == [("ZQLESS", date(2026, 12, 24), "ok", False, first)]
    assert "ZQLESS 2026-12-24 (a later book without retail)" in checks["skipped"]["detail"]


def read_as_ipo_issues_does(symbol, body: dict, at: datetime) -> None:
    """One detail request through the real fetcher, the way ipo.issues makes it: unconditional, and stored."""
    if not q("select 1 from ops.job_run limit 1"):
        q("insert into ops.job_run (workflow, trigger, runner) values ('daily', 'cli', 'local')")
    tr = q("""insert into ops.task_run (job_run_id, task_key) values
              ((select id from ops.job_run order by id desc limit 1), %s) returning id""", KEY)[0][0]
    http = HttpClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)),
                      sleep=lambda s: None, clock=lambda: at)
    with psycopg.connect(JOB, autocommit=True) as db:
        Fetcher(http, db, storage, tr).get(sub.DETAIL_URL, source="nse", params={"symbol": symbol, "series": "EQ"},
                                           conditional=False, media_type="application/json", ext="json")


@pytest.mark.db
def test_an_empty_undated_book_is_dated_once_the_same_reply_is_seen_after_the_close(s3, clean):
    issue("ZQSTILL")
    empty = rows()[:1] + [cell(None, "Total", "0", "0", "0")]
    body = reply("ZQSTILL", update="Updated as on null", book=empty)
    read_as_ipo_issues_does("ZQSTILL", body, DURING)
    code, _tr, checks = go()
    assert code == 0 and books() == [] and "1 with no date: ZQSTILL (empty" in checks["skipped"]["detail"]
    # NSE's reply is byte for byte the same after the close: no new raw file, only a later sighting
    read_as_ipo_issues_does("ZQSTILL", body, AFTER)
    (raw, at), = q("select id, fetched_at from core.raw_file where source_url like %s", "%symbol=ZQSTILL%")
    assert at == DURING
    code, tr, _checks = go()
    assert code == 0 and tr[0] == "success", tr
    assert books() == [("ZQSTILL", date(2026, 12, 24), "empty", True, raw)]


@pytest.mark.db
def test_a_different_reply_after_the_close_does_not_date_the_older_one(s3, clean):
    issue("ZQGONE")
    empty = rows()[:1] + [cell(None, "Total", "0", "0", "0")]
    read_as_ipo_issues_does("ZQGONE", reply("ZQGONE", update="Updated as on null", book=empty), DURING)
    later = reply("ZQGONE")
    del later["activeCat"]                                     # NSE now sends no book at all
    read_as_ipo_issues_does("ZQGONE", later, AFTER)
    code, _tr, checks = go()
    assert code == 0 and books() == [] and "1 with no date: ZQGONE (empty" in checks["skipped"]["detail"]


@pytest.mark.db
def test_an_unreadable_record_fails_the_run_and_writes_nothing(s3, clean):
    issue("ZQBAD")
    stored_record("ZQBAD", reply("ZQBAD"))
    raw = stored_record("ZQBAD", reply("ZQBAD", update="Updated as on 23-Dec-2026 19:00:00"))
    q("update core.raw_file set object_key = 'raw/nse/00/missing.json.gz' where id = %s", raw)
    code, tr, checks = go()
    assert code != 0 and tr[0] == "checks_failed", tr
    assert not checks["records_read"]["passed"] and books() == []


@pytest.mark.db
def test_a_held_book_has_its_row_and_no_category_rows(s3, clean):
    i = issue("ZQHELD")
    cut = rows()
    cut[1] = cell("1", "Qualified Institutional Buyers(QIBs)", '"52', "70", None)
    stored_record("ZQHELD", reply("ZQHELD", book=cut))
    code, tr, _checks = go()
    assert code == 0 and tr[0] == "success", tr
    assert books()[0][2:4] == ("broken", True)
    assert q("select count(*) from ipo.subscription where issue_id = %s", i) == [(0,)]
    # read again on the next run, in case the reader can now read it; still broken, so nothing is written
    code, tr, checks = go()
    assert code == 0 and tr[1] == 0 and "1 records read" in checks["records_read"]["detail"], tr
    assert books()[0][2:4] == ("broken", True)


@pytest.mark.db
def test_a_held_book_is_released_once_the_reader_can_read_its_record(s3, clean, monkeypatch):
    i = issue("ZQQUOTE")
    wrapped = rows()
    wrapped[1] = cell("1", "Qualified Institutional Buyers(QIBs)", '"4000000"', '"48000000"', '"12"')
    raw = stored_record("ZQQUOTE", reply("ZQQUOTE", book=wrapped))
    monkeypatch.setattr(sub.dt, "_quoted", lambda value: None)     # the reader as it was: any quote held the book
    code, tr, _checks = go()
    assert code == 0 and books() == [("ZQQUOTE", date(2026, 12, 24), "broken", True, raw)], tr
    monkeypatch.undo()
    code, tr, checks = go()
    assert code == 0 and books() == [("ZQQUOTE", date(2026, 12, 24), "ok", False, raw)], tr
    assert q("select count(*), bool_and(is_final) from ipo.subscription where issue_id = %s", i) == [(6, True)]
    assert checks["books_whole"]["passed"] and checks["held"]["passed"]


@pytest.mark.db
def test_books_whole_fails_when_an_ok_book_lost_its_total_row(s3, clean):
    i = issue("ZQWHOLE")
    stored_record("ZQWHOLE", reply("ZQWHOLE"))
    go()
    q("update ipo.subscription set category = 'other' where issue_id = %s and category = 'total'", i)
    stored_record("ZQWHOLE", reply("ZQWHOLE", update="Updated as on 23-Dec-2026 19:00:00"))
    code, _tr, checks = go()
    assert code != 0 and not checks["books_whole"]["passed"]
    assert "1 ok books without a Total row" in checks["books_whole"]["detail"]


@pytest.mark.db
def test_the_daily_window_and_the_due_rule(s3, clean):
    with psycopg.connect(JOB, autocommit=True) as c:
        t = task()
        t.rules = {"daily": "every 16 hours"}
        q("insert into ops.task_run (job_run_id, task_key, status, finished_at) values "
          "((select id from ops.job_run order by id desc limit 1), %s, 'success', now() - interval '2 days')", KEY)
        issue("ZQOLD", opened=date(2026, 11, 2), closed=date(2026, 11, 4), status="listed",
              listed_on=date(2026, 11, 9))
        d = t.due(c, "daily", NOW)
        assert not d.due and "opening day and its listing day" in d.reason
        issue("ZQNEW", opened=date(2026, 12, 18), closed=date(2026, 12, 22), status="listed",
              listed_on=date(2026, 12, 24))
        assert t.due(c, "daily", NOW).due
    old = stored_record("ZQOLD", reply("ZQOLD", period="02-Nov-2026 to 04-Nov-2026",
                                       update="Updated as on 04-Nov-2026 19:00:00"))
    stored_record("ZQNEW", reply("ZQNEW", period="18-Dec-2026 to 22-Dec-2026",
                                 update="Updated as on 22-Dec-2026 19:00:00"))
    issue("ZQREC", recovered=True)
    stored_record("ZQREC", reply("ZQREC"))
    code, tr, _checks = go()
    assert code == 0, tr
    assert [b[0] for b in books()] == ["ZQNEW"]               # the old listing and the recovered issue are not read
    assert old not in [b[4] for b in books()]
    assert sub.RECENT_DAYS == 7
