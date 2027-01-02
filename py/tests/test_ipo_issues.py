"""ipo.issues (IPO-03, #681): the task run through the runner on invented replies. Every company, symbol, ISIN and
figure here is made up; nothing in this file is an NSE or BSE row (CLAUDE.md §4). Symbols start ZQ so the rows can be
wiped. The config file is the shipped one's shape, written per test."""
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import permutations
from urllib.parse import parse_qs, urlsplit

import boto3
import httpx
import psycopg
import pytest
from conftest import dsn
from moto.server import ThreadedMotoServer

from ft.ipo import detail as dt
from ft.jobs.fetch import HttpClient
from ft.jobs.runner import run
from ft.jobs.tasks import ipo_issues as ii
from ft.jobs.tasks.ipo_issues import IpoIssues

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
PORT, BUCKET = 5598, "ipo-issues-raw"
ENDPOINT = f"http://127.0.0.1:{PORT}"
KEY = "test.ipo_issues"
NOW = datetime(2026, 12, 26, 6, 0, tzinfo=UTC)          # 11:30 in India on 26 Dec 2026
D = date
DEC = Decimal
YEAR = {"since": D(2025, 1, 1), "until": D(2025, 12, 31)}

CONFIG = """
listing_facts:
  - {symbol: ZQFACT, listed: 2025-03-20, trades_as: ZQFACTNEW, source: a test}
overrides:
  - {symbol: ZQBSEF, listed: 2025-04-10, price: 300, source: a test}
hand_issues: []
trades_as: []
band_from_detail:
  - {symbol: ZQBAND, source: a test}
no_listing_date: []
accepted_gaps: {}
bse_listing_gaps: {}
"""


# ---------------------------------------------------------------------------------------------- replies
def past(name, symbol, opened, closed, price, band, listed, stype="EQ"):
    return {"companyName": name, "company": name, "symbol": symbol, "securityType": stype, "ipoStartDate": opened,
            "ipoEndDate": closed, "issuePrice": price, "priceRange": band, "listingDate": listed}


PAST = [
    past("Zq Alpha Foods Limited", "ZQALPHA", "03-FEB-2025", "05-FEB-2025", "114", "Rs.108 to Rs.114", "10-FEB-2025"),
    past("Zq Beta Steel Limited", "ZQBETA", "10-MAR-2025", "12-MAR-2025", "200", "Rs.190 to Rs.200", "17-MAR-2025"),
    past("Zq Fact Power Limited", "ZQFACT", "12-MAR-2025", "14-MAR-2025", "50", "Rs.48 to Rs.50", "-"),
    past("Zq Bse First Limited", "ZQBSEF", "01-APR-2025", "03-APR-2025", "300", "Rs.290 to Rs.300", "10-OCT-2025"),
    past("Zq Band Limited", "ZQBAND", "05-MAY-2025", "07-MAY-2025", "305", "Rs.250 to Rs.260", "12-MAY-2025"),
    past("Zq Gone Limited - Issue Withdrawn", "ZQGONE", "02-JUN-2025", "04-JUN-2025", "-", "Rs.90 to Rs.95", "-"),
    past("Zq Recovered Bank Limited", "ZQRB25", "07-JUL-2025", "09-JUL-2025", "1000", "Rs.420 to Rs.440", "15-JUL-2026",
         stype="N0"),
    past("Zq Other Offer Limited", "ZQOTHER", "04-AUG-2025", "06-AUG-2025", "80", "Rs.75 to Rs.80", "11-AUG-2025"),
]
BSE_LISTINGS = [
    {"CompanyName": "ZQ ALPHA FOODS LTD", "IssuePrice": 114.0, "ListedOn": "2025-02-10T00:00:00", "ListingDayClose": 130.0},
    {"CompanyName": "Zq Beta Steel Ltd", "IssuePrice": 200.0, "ListedOn": "2025-03-17T00:00:00", "ListingDayClose": 210.0},
    {"CompanyName": "Zq Recovered Bank Ltd", "IssuePrice": 440.0, "ListedOn": "2025-07-14T00:00:00", "ListingDayClose": 450.0},
    {"CompanyName": "Zq Bse First Ltd", "IssuePrice": 300.0, "ListedOn": "2025-04-10T00:00:00", "ListingDayClose": 310.0},
]
EQUITY_L = """SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE
ZQBETA,Zq Beta Steel Limited,EQ,17-MAR-2025,10,1,INE9ZQB01019,10
ZQFACTNEW,Zq Fact Power Limited,EQ,20-MAR-2025,10,1,INE9ZQF01014,10
ZQRBANK,Zq Recovered Bank Limited,EQ,14-JUL-2025,10,1,INE9ZQR01012,10
ZQBSEF,Zq Bse First Limited,EQ,10-OCT-2025,10,1,INE9ZQS01010,10
ZQBAND,Zq Band Limited,EQ,12-MAY-2025,10,1,INE9ZQD01016,10
ZQOTHER,Zq Other Offer Limited,EQ,11-AUG-2025,10,1,INE9ZQO01013,10
"""
SYMBOLCHANGE = "NAME OF THE COMPANY,OLD SYMBOL,NEW SYMBOL,EFFECTIVE DATE\nZq Beta Steel Limited,ZQBETA,ZQBETAN,01-JUN-2025\n"
SIZE = ("Fresh Issue of 1,000,000 Equity Shares aggregating up to Rs. 114 million and Offer for Sale of "
        "500,000 Equity Shares (including anchor portion)")


def detail(symbol, period, isin=None, listing=None, size=SIZE, price="Rs. 108 to Rs. 114 per Equity Share"):
    return {"companyName": symbol, "metaInfo": {"symbol": symbol, "isin": isin, "industry": "Test Industry",
                                                "listingDate": listing},
            "issueInfo": {"dataList": [
                {"title": "Issue Period", "value": period}, {"title": "Issue Size", "value": size},
                {"title": "Price Range", "value": price}, {"title": "Face Value", "value": "Rs.10 per Equity Share"},
                {"title": "Bid Lot", "value": "130 Equity Shares and in multiples thereof"},
                {"title": "Book Running Lead Managers", "value": "Zq Capital Limited"},
                {"title": "Name of the Registrar", "value": "Zq Registry Limited"},
                {"title": "Red Herring Prospectus", "value": f"https://nsearchives.nseindia.com/content/ipo/RHP_{symbol}.zip"},
            ]}, "activeCat": {"dataList": []}}


DETAILS = {
    "ZQALPHA": detail("ZQALPHA", "03-Feb-2025 to 05-Feb-2025", isin="INE9ZQA01011"),
    "ZQBETA": detail("ZQBETA", "10-Mar-2025 to 12-Mar-2025", size="Offer for Sale of 2,000,000 Equity Shares"),
    "ZQFACT": detail("ZQFACT", "12-Mar-2025 to 14-Mar-2025"),
    "ZQBSEF": detail("ZQBSEF", "01-Apr-2025 to 03-Apr-2025", isin="INE9ZQS01010"),
    "ZQBAND": detail("ZQBAND", "05-May-2025 to 07-May-2025", price="Rs. 290 to Rs. 305 per Equity Share"),
    "ZQOTHER": detail("ZQOTHER", "02-Jan-2024 to 04-Jan-2024", isin="INE9ZQO01013"),
}


class Source:
    """The invented replies, by endpoint. Tests change them between runs."""

    def __init__(self):
        self.past = [dict(r) for r in PAST]
        self.current: list[dict] = []
        self.upcoming: list[dict] = []
        self.details = {k: json.loads(json.dumps(v)) for k, v in DETAILS.items()}
        self.bse_count = 7
        self.bse_listings = [dict(r) for r in BSE_LISTINGS]
        self.equity_l = EQUITY_L
        self.calls: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        u = urlsplit(str(req.url))
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self.calls.append(u.path)
        js = lambda data: httpx.Response(200, json=data, headers={"content-type": "application/json"})
        if u.netloc == "www.nseindia.com" and u.path == "/":
            return httpx.Response(200, text="<html></html>")
        if u.path == "/api/public-past-issues":
            return js(self.past)
        if u.path == "/api/ipo-current-issue":
            return js(self.current)
        if u.path == "/api/all-upcoming-issues":
            return js(self.upcoming)
        if u.path == "/api/ipo-detail":
            return js(self.details.get(q["symbol"], {}))
        if u.path.endswith("/MoreCompanyN/w"):
            return js({"Table": self.bse_listings if q["Fromdt"] == "2025" else []})
        if u.path.endswith("/IPOTrackerN/w"):
            return js({"Table": [{"NoOfIpo": self.bse_count if q["Fromdt"].startswith("2025") else 0, "NoOfSMEIpo": 3}]})
        if u.path.endswith("/EQUITY_L.csv"):
            return httpx.Response(200, text=self.equity_l)
        if u.path.endswith("/symbolchange.csv"):
            return httpx.Response(200, text=SYMBOLCHANGE)
        return httpx.Response(404)


# ---------------------------------------------------------------------------------------------- harness
@pytest.fixture(scope="module")
def s3():
    with psycopg.connect(JOB, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', 'ipo issues test', '{weekly,daily}', '16 hours', '10 days', false)
                     on conflict (key) do nothing""", (KEY,))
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
    q("delete from ipo.subscription where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    q("delete from ipo.subscription_book where issue_id in (select id from ipo.issue where symbol like 'ZQ%%')")
    q("delete from ipo.issue where symbol like 'ZQ%%'")


@pytest.fixture(autouse=True)
def clean(request, tmp_path, monkeypatch):
    cfg = tmp_path / "issues.yaml"
    cfg.write_text(CONFIG)
    monkeypatch.setattr(ii, "CONFIG", cfg)
    if "db" in request.keywords:
        wipe()
        yield
        wipe()
    else:
        yield


def task() -> IpoIssues:
    class T(IpoIssues):
        key = KEY
    t = T()
    t.workflows = ("weekly", "daily", "backfill")
    return t


def go(src, since=None, until=None, now=NOW, workflow="backfill"):
    http = HttpClient(transport=httpx.MockTransport(src), sleep=lambda s: None, clock=lambda: now)
    code = run(JOB, workflow, [task()], only=KEY, force=True, http=http, storage=storage, clock=lambda: now,
               since=since, until=until)
    tr = q("select status, rows_written, checks, error from ops.task_run where task_key = %s order by id desc limit 1",
           KEY)[0]
    return code, tr


def checks(tr):
    return {c["name"]: c for c in tr[2]}


def issues():
    cols = ("symbol", "status", "opened", "closed", "listed_on", "isin", "final_price", "price_low", "price_high",
            "exchanges", "recovered", "bse_first", "listing_note", "now_symbol", "split_kind", "fresh_shares",
            "fresh_rupees", "ofs_shares", "issue_rupees", "detail_raw_file_id", "lead_managers", "lot_size",
            "allotment_on", "refund_on", "demat_on", "slug")
    return {r[0]: dict(zip(cols, r, strict=True)) for r in q(
        f"select {', '.join(cols)} from ipo.issue where symbol like 'ZQ%%' order by symbol")}


# ---------------------------------------------------------------------------------------------- pure rules
def test_the_shipped_config_file_loads_and_every_entry_names_its_source(tmp_path):
    cfg = ii.load_config(ii.Path(__file__).resolve().parents[1] / "config" / "ipo" / "issues.yaml")
    assert set(cfg.facts) == {"SWSL", "DCX"} and cfg.trades_as["SWSL"] == "SWSOLAR"
    assert set(cfg.overrides) == {"CAMS", "PROTEAN"}
    assert {h.symbol for h in cfg.hand} == {"ICICIPRULI", "PNBHOUSING"}
    assert cfg.bse_listing_gaps == {2017: 2, 2018: 0} and cfg.no_longer_trades == {"icici securities": "ISEC"}
    assert next(h for h in cfg.hand if h.symbol == "ICICIPRULI").company and set(cfg.accepted_gaps) == set(range(2019, 2026))
    bad = tmp_path / "bad.yaml"
    bad.write_text("listing_facts:\n  - {symbol: ZQX, listed: 2025-01-01}\n")
    with pytest.raises(ii.ConfigError, match="source"):
        ii.load_config(bad)
    bad.write_text("overrides:\n  - {symbol: ZQX, listed: 2025-01-01, price: 1.5, source: x}\n")
    with pytest.raises(ii.ConfigError, match="price"):
        ii.load_config(bad)                         # a float price would be a binary fraction: refused


def test_issue_rupees_values_shares_at_the_final_price_and_is_none_when_a_part_is_missing():
    both = dt.parse_issue_size(SIZE)
    assert both.kind == "both"
    assert ii.issue_rupees(both, DEC("114")) == DEC("114000000") + DEC("500000") * 114
    assert ii.issue_rupees(both, None) is None                     # the offer for sale is in shares only
    assert ii.issue_rupees(dt.parse_issue_size("Offer for Sale of 2,000,000 Equity Shares"), DEC("200")) == 400_000_000
    assert ii.issue_rupees(dt.parse_issue_size(None), DEC("1")) is None


def test_the_t3_dates_show_until_listing_and_are_cleared_by_a_listing_on_another_day():
    closed = D(2026, 12, 9)                          # a Wednesday: T+1 Thu 10th, T+2 Fri 11th, T+3 Mon 14th
    assert ii.timetable(closed, "closed", None) == (D(2026, 12, 10), D(2026, 12, 11), D(2026, 12, 11))
    assert ii.timetable(closed, "listed", D(2026, 12, 14)) == (D(2026, 12, 10), D(2026, 12, 11), D(2026, 12, 11))
    assert ii.timetable(closed, "listed", D(2026, 12, 15)) == (None, None, None)
    assert ii.timetable(D(2023, 11, 30), "closed", None) == (None, None, None)      # before SEBI's T+3
    assert ii.timetable(closed, "open", None) == (None, None, None)


def test_a_symbol_is_followed_forward_through_symbolchange_from_its_listing():
    from ft.equity.universe import SymbolChange as C
    changes = [C("x", "OLD", "MID", D(2021, 1, 1)), C("x", "MID", "NEW", D(2023, 1, 1)), C("y", "OLD", "ELSE", D(2010, 1, 1))]
    assert ii.forward_symbol("OLD", D(2020, 6, 1), changes) == "NEW"
    assert ii.forward_symbol("OLD", D(2024, 6, 1), changes) == "OLD"        # the changes came before this listing


# ---------------------------------------------------------------------------------------------- the task
@pytest.mark.db
def test_a_year_loads_with_every_rule_and_a_second_run_changes_nothing(s3):
    src = Source()
    _, tr = go(src, **YEAR)
    assert tr[0] == "success", tr[3] or tr[2]
    got = issues()
    assert set(got) == {"ZQALPHA", "ZQBETA", "ZQFACT", "ZQBSEF", "ZQBAND", "ZQRBANK", "ZQOTHER"}
    assert "ZQGONE" not in got                                               # withdrawn: not inserted
    a = got["ZQALPHA"]
    assert (a["status"], a["listed_on"], a["isin"], a["final_price"]) == ("listed", D(2025, 2, 10), "INE9ZQA01011", 114)
    assert a["exchanges"] == ["NSE", "BSE"] and a["split_kind"] == "both" and a["lot_size"] == 130
    assert a["issue_rupees"] == DEC("114000000") + DEC("500000") * 114 and a["slug"] == "zqalpha"
    b = got["ZQBETA"]                                                        # ISIN and today's symbol from EQUITY_L
    assert (b["isin"], b["now_symbol"], b["split_kind"], b["issue_rupees"]) == ("INE9ZQB01019", "ZQBETAN", "ofs_only", 400_000_000)
    f = got["ZQFACT"]                                                        # the config file's listing fact
    assert (f["status"], f["listed_on"], f["isin"], f["now_symbol"]) == ("listed", D(2025, 3, 20), "INE9ZQF01014", "ZQFACTNEW")
    s = got["ZQBSEF"]                                                        # listed on BSE first
    assert (s["listed_on"], s["bse_first"], s["listing_note"], s["final_price"]) == (
        D(2025, 4, 10), True, "Listed on BSE first", 300)
    assert (got["ZQBAND"]["price_low"], got["ZQBAND"]["price_high"]) == (290, 305)        # the detail record's band
    r = got["ZQRBANK"]                                                       # recovered from BSE's listing
    assert (r["recovered"], r["listed_on"], r["final_price"], r["isin"], r["detail_raw_file_id"]) == (
        True, D(2025, 7, 14), 440, "INE9ZQR01012", None)
    o = got["ZQOTHER"]                                                       # another offer's detail record: held
    assert (o["isin"], o["lead_managers"], o["detail_raw_file_id"], o["exchanges"]) == ("INE9ZQO01013", None, None, [])
    c = checks(tr)
    assert c["count_against_bse"]["passed"] and "7 against BSE's 7" in c["count_against_bse"]["detail"]
    assert not c["held"]["passed"] and "ZQOTHER" in c["held"]["detail"] and "another offer" in c["held"]["detail"]
    assert c["isin_coverage"]["passed"] and "7 of 7" in c["isin_coverage"]["detail"]
    assert not c["gaps_first_load"]["passed"] and "2025: +0" in c["gaps_first_load"]["detail"]
    _, again = go(src, **YEAR)
    assert again[0] == "success" and again[1] == 0 and issues() == got


def test_a_size_below_its_book_is_told_apart_from_rounding():
    assert ii.below_book(DEC("241200000"), DEC("6556605"), DEC("262"))            # SPAL as it was read
    assert not ii.below_book(DEC("4500000000"), DEC("12500000"), DEC("360"))      # a book counted at the low end
    assert not ii.below_book(DEC("1000000"), DEC("1001"), DEC("1000"))            # within 0.1%
    assert not ii.below_book(None, DEC("1"), DEC("1")) and not ii.below_book(DEC("1"), None, DEC("1"))


@pytest.mark.parametrize("part", ["Offer for Sale", "Fresh Issue"])
@pytest.mark.parametrize("price", [DEC("50"), None])       # priced and off, or not yet priced and so not comparable
def test_a_total_that_disagrees_with_its_only_part_leaves_the_split_unstated(part, price):
    """Review of #755: the stated-total hold blanked the size but left `ofs_only`, so the page said "Fresh issue:
    None" although the total says there is more than the one part named."""
    size = dt.parse_issue_size(f"Public issue of Rs. 500 million plus {part} of 4,000,000 equity shares")
    assert size.kind in ("ofs_only", "fresh_only")
    got = ii.size_columns(size, price)
    assert got["split_kind"] == "not_stated"
    assert [got[c] for c in ("fresh_shares", "fresh_rupees", "ofs_shares", "ofs_rupees")] == [None] * 4


def test_a_total_that_agrees_with_its_only_part_keeps_the_split():
    size = dt.parse_issue_size("Public issue of Rs. 200 million comprising Offer for Sale of 4,000,000 equity shares")
    got = ii.size_columns(size, DEC("50"))
    assert (got["split_kind"], got["ofs_shares"]) == ("ofs_only", DEC("4000000"))


@pytest.mark.db
def test_a_refresh_stores_and_names_a_split_the_total_contradicts(s3):
    src = Source()
    _, tr = go(src, **YEAR)
    assert tr[0] == "success", tr[3] or tr[2]
    q("""update ipo.issue set size_text = 'Public issue of Rs. 500 million plus Offer for Sale of 4,000,000 equity shares'
          where symbol = 'ZQALPHA'""")
    _, tr = go(src, **YEAR)
    assert tr[0] == "success", tr[3] or tr[2]
    a = issues()["ZQALPHA"]
    assert (a["split_kind"], a["ofs_shares"], a["fresh_shares"], a["issue_rupees"]) == ("not_stated", None, None, None)
    assert "ZQALPHA" in checks(tr)["size_fits_book"]["detail"]


def test_an_issue_with_no_final_price_has_its_split_stored_unstated_and_named():
    """The load restores a listed price before the resize, so the unpriced case is tried on the resize itself."""
    text = "Public issue of Rs. 500 million plus Offer for Sale of 4,000,000 equity shares"
    stored = (7, "ZQNEW", text, None, None, None,      # no final price, no price band, no book
              "ofs_only", None, None, DEC("4000000"), None, None, DEC("500000000"), None)
    updates = []

    class Tx:
        def execute(self, sql, params=None):
            if params is not None:
                updates.append(params)
            return type("Rows", (), {"fetchall": lambda self: [stored]})()

    task = IpoIssues()
    task.result = {"held_sizes": []}
    assert task._resize(Tx()) == 1
    assert updates == [["not_stated", None, None, None, None, None, DEC("500000000"), None, 7]]
    assert task.result["held_sizes"] == ["ZQNEW: split not stated, its total can't be compared with its only part"]


# One invented text for each shape a size reading can take, with what it must store: split_kind, then fresh, offer for
# sale and total, each as (shares, rupees).
NONE = (None, None)
SHAPES = {
    "both_in_shares": (("Fresh Issue of 1,000,000 Equity Shares aggregating up to Rs. 114 million and Offer for Sale "
                        "of 500,000 Equity Shares (including anchor portion)"),
                       "both", (DEC("1000000"), DEC("114000000")), (DEC("500000"), None), NONE),
    "both_in_rupees": (("Fresh Issue aggregating up to Rs. 500 million and Offer for Sale aggregating up to "
                        "Rs. 300 million"), "both", (None, DEC("500000000")), (None, DEC("300000000")), NONE),
    "fresh_only": ("Fresh Issue of 2,000,000 Equity Shares", "fresh_only", (DEC("2000000"), None), NONE, NONE),
    "ofs_only": ("Offer for Sale of 3,000,000 Equity Shares", "ofs_only", NONE, (DEC("3000000"), None), NONE),
    "not_stated": ("Initial public offer of 4,000,000 equity shares", "not_stated", NONE, NONE,
                   (DEC("4000000"), None)),
}


@pytest.mark.db
@pytest.mark.parametrize(("first", "second"), list(permutations(SHAPES, 2)))
def test_a_size_read_again_in_another_shape_is_saved_whole(s3, first, second):
    """A figure the new reading didn't have was kept from the old one, so the split and its parts disagreed, the
    database refused the row and the whole load rolled back (found after PR 760; the merge in load() is older).
    Every shape to every other."""
    src = Source()
    src.past.append(past("Zq Waiting Limited", "ZQWAIT", "04-AUG-2025", "06-AUG-2025", "114", "Rs.108 to Rs.114", "-"))
    stored = None
    for text, kind, fresh, ofs, total in (SHAPES[first], SHAPES[second]):    # not listed, so read on every run
        src.details["ZQWAIT"] = detail("ZQWAIT", "04-Aug-2025 to 06-Aug-2025", isin="INE9ZQW01016", size=text)
        _, tr = go(src, **YEAR)
        assert tr[0] == "success", tr[3] or tr[2]
        stored = q("""select size_text, split_kind, fresh_shares, fresh_rupees, ofs_shares, ofs_rupees, total_shares,
                             total_rupees from ipo.issue where symbol = 'ZQWAIT'""")[0]
        assert stored == (text, kind, *fresh, *ofs, *total)


def test_a_run_that_read_no_size_or_no_price_keeps_the_stored_one_whole():
    have = dict.fromkeys(ii.COLUMNS) | {
        "split_kind": "both", "size_text": "old", "fresh_shares": DEC("1"), "ofs_shares": DEC("2"),
        "price_low": DEC("10"), "price_high": DEC("12"), "company": "Zq Old", "lot_size": 5, "exchanges": ["NSE"]}
    want = dict.fromkeys(ii.COLUMNS) | {"split_kind": "no_text", "company": "Zq New", "exchanges": []}
    ii.keep_unread(want, have)
    assert want == have | {"company": "Zq New"}


@pytest.mark.db
def test_every_check_that_ties_columns_together_is_one_the_loader_respects():
    """The whole kind: filling a stored row's blanks one column at a time can break any database check over two or more
    columns. Each such check on ipo.issue is inside one of the loader's groups, or is listed here with why it can't
    break. A new one fails this test until it is."""
    safe = {
        frozenset({"opened", "closed"}): "every reading has both",
        frozenset({"closed", "listed_on"}): "a stored listing never goes back, and its row has both",
        frozenset({"status", "listed_on"}): "a stored listing never goes back",
        frozenset({"bse_first", "listed_on"}): "bse_first is never blank, and a stored listing never goes back",
        frozenset({"last_traded", "listed_on"}): "the loader never writes last_traded",
        frozenset({"now_symbol", "symbol"}): "a stored now_symbol already differs from its symbol",
        frozenset({"allotment_on", "closed"}): "the T+3 dates are computed from this run's close",
        frozenset({"allotment_on", "refund_on", "demat_on", "closed"}): "computed from this run's close",
    }
    tied = [(name, frozenset(cols)) for name, cols in q(
        """select c.conname, array_agg(a.attname::text) from pg_constraint c
             join pg_attribute a on a.attrelid = c.conrelid and a.attnum = any(c.conkey)
            where c.conrelid = 'ipo.issue'::regclass and c.contype = 'c' group by c.oid, c.conname
           having count(*) > 1""")]
    assert tied, "no multi-column check read"
    loose = [(name, sorted(cols)) for name, cols in tied
             if cols not in safe and not any(cols <= set(group) for group in ii.TOGETHER)]
    assert not loose


def test_a_size_far_from_its_book_and_anchor_shares_is_held_either_way():
    text = "Offer for Sale of 1,66,67,000 Equity Shares (Including Anchor portion of 50,00,100 Equity Shares)"
    anchor = dt.anchor_shares(text)
    assert anchor == DEC("5000100")
    fits = DEC("1500000000")                                          # (10,000,000 + anchor) x 100
    assert not ii.off_anchor(fits, DEC("10000000"), anchor, DEC("100"))
    assert ii.off_anchor(fits * DEC("0.563"), DEC("10000000"), anchor, DEC("100"))     # SHRIRAMPPS: anchor left out
    assert ii.off_anchor(fits * DEC("1.337"), DEC("10000000"), anchor, DEC("100"))     # DIFFNKG: too large
    assert not ii.off_anchor(fits * 2, DEC("10000000"), None, DEC("100"))              # no anchor count: no claim
    assert dt.anchor_shares("Anchor portion of Rs. 45000 million") is None
    assert dt.anchor_shares("Anchor portion of Equity shares 2,85,04,761") == DEC("28504761")
    def held(text, price="50"):
        return ii.off_total(dt.parse_issue_size(text), DEC(price))
    assert held("Public issue of Rs. 900 million comprising Offer for Sale of Rs. 400 million")
    assert not held("Public issue of Rs. 400 million comprising Offer for Sale of Rs. 400 million")
    # A total in rupees beside a part in shares, the usual form of the dropped amount.
    assert held("Public issue of Rs. 500 million plus Offer for Sale of 4,000,000 equity shares")
    assert not held("Public issue of Rs. 200 million comprising Offer for Sale of 4,000,000 equity shares")
    assert not held("Initial Public offer of 72,00,000 equity shares comprising of an Offer for Sale of up to "
                    "72,00,000 Equity Shares")
    assert ii.off_total(dt.parse_issue_size("Public issue of Rs. 500 million plus Offer for Sale of 4,000,000 "
                                            "equity shares"), None)                     # can't be compared


@pytest.mark.db
def test_a_listed_issues_size_is_read_again_from_its_stored_text_and_held_when_below_its_book(s3):
    src = Source()
    _, tr = go(src, **YEAR)
    assert tr[0] == "success", tr[3] or tr[2]
    assert checks(tr)["size_fits_book"]["passed"]
    right = issues()["ZQALPHA"]["issue_rupees"]
    # As the old reader left it. A listed issue's detail record isn't fetched again, so only the stored text can fix it.
    q("update ipo.issue set split_kind = 'ofs_only', fresh_shares = null, fresh_rupees = null, issue_rupees = 1 where symbol = 'ZQALPHA'")
    _, tr = go(src, **YEAR)
    assert tr[0] == "success" and tr[1] == 1
    a = issues()["ZQALPHA"]
    assert (a["split_kind"], a["fresh_rupees"], a["issue_rupees"]) == ("both", DEC("114000000"), right)

    # A book with more shares than the size covers: the size is held and named, and nothing else is lost.
    low = issues()["ZQALPHA"]["price_low"]
    offered = (right / low * DEC("1.01")).to_integral_value()
    q("""insert into ipo.subscription_book (issue_id, book_date, state, as_on, raw_file_id)
         select id, '2025-02-05', 'ok', '2025-02-05 17:00+05:30', list_raw_file_id from ipo.issue
          where symbol = 'ZQALPHA'""")
    q("""insert into ipo.subscription (issue_id, book_date, category, as_on, is_final, sort, label, offered)
         select id, '2025-02-05', 'total', '2025-02-05 17:00+05:30', true, 1, 'Total', %s from ipo.issue
          where symbol = 'ZQALPHA'""", offered)
    _, tr = go(src, **YEAR)
    assert tr[0] == "success", tr[3] or tr[2]
    held = checks(tr)["size_fits_book"]
    assert not held["passed"] and "ZQALPHA" in held["detail"]
    a = issues()["ZQALPHA"]
    assert a["issue_rupees"] is None and a["split_kind"] == "both"
    assert (a["fresh_shares"], a["fresh_rupees"], a["ofs_shares"]) == (None, None, None)

    # Too large for its book plus the anchor shares its text names: below_book can't see this one.
    q("""update ipo.issue set size_text = 'Offer for Sale of 1,000,000 Equity Shares (Including Anchor portion of 100,000 Equity Shares)'
          where symbol = 'ZQALPHA'""")
    q("update ipo.subscription set offered = 500000 where issue_id in (select id from ipo.issue where symbol = 'ZQALPHA')")
    _, tr = go(src, **YEAR)
    assert tr[0] == "success", tr[3] or tr[2]
    assert "anchor shares" in checks(tr)["size_fits_book"]["detail"] and issues()["ZQALPHA"]["issue_rupees"] is None


@pytest.mark.db
def test_an_isin_on_fewer_than_98_percent_of_listed_issues_rolls_the_load_back(s3):
    src = Source()
    src.equity_l = "\n".join(line for line in EQUITY_L.splitlines() if not line.startswith("ZQOTHER")) + "\n"
    _, tr = go(src, **YEAR)
    assert tr[0] == "checks_failed"
    assert "6 of 7" in checks(tr)["isin_coverage"]["detail"] and "ZQOTHER" in checks(tr)["isin_coverage"]["detail"]
    assert issues() == {}


@pytest.mark.db
def test_a_count_more_than_two_percent_off_bse_rolls_the_load_back(s3):
    src = Source()
    src.bse_count = 9                                                       # 7 against 9: 22% short
    code, tr = go(src, **YEAR)
    assert code == 1 and tr[0] == "checks_failed"
    assert "7 against BSE's 9" in checks(tr)["count_against_bse"]["detail"]
    assert issues() == {}


@pytest.mark.db
def test_an_unreadable_list_fails_the_run_and_a_missing_detail_only_holds_its_fields(s3):
    src = Source()
    src.equity_l = "<html>busy</html>"
    del src.details["ZQALPHA"]
    _, tr = go(src, **YEAR)
    assert tr[0] == "checks_failed" and "EQUITY_L" in checks(tr)["lists_read"]["detail"]
    src.equity_l = EQUITY_L
    _, tr = go(src, **YEAR)
    assert tr[0] == "checks_failed" and checks(tr)["lists_read"]["passed"]     # an empty detail reply isn't a list
    assert "ZQALPHA" in checks(tr)["isin_coverage"]["detail"]                    # ... but its ISIN is then missing


@pytest.mark.db
def test_a_stored_issue_withdrawn_later_is_marked_and_a_postponed_one_moves(s3):
    src = Source()
    src.past = [past("Zq Gone Limited", "ZQGONE", "02-DEC-2026", "04-DEC-2026", "-", "Rs.90 to Rs.95", "-")]
    src.current = [{"companyName": "Zq Later Limited", "symbol": "ZQLATER", "series": "EQ", "status": "Forthcoming",
                    "issueStartDate": "28-Dec-2026", "issueEndDate": "30-Dec-2026", "issuePrice": "Rs.50 to Rs.55",
                    "issueSize": "1000000"}]
    src.bse_listings, src.bse_count = [], 0
    window = {"since": D(2026, 1, 1)}
    _, tr = go(src, **window)
    assert tr[0] == "success", tr[3] or tr[2]
    got = issues()
    assert (got["ZQGONE"]["status"], got["ZQLATER"]["status"]) == ("closed", "upcoming")
    assert got["ZQGONE"]["allotment_on"] == D(2026, 12, 7)                 # awaiting listing: T+3 dates shown
    src.past[0]["companyName"] = "Zq Gone Limited - Issue Withdrawn"
    src.current[0].update(issueStartDate="05-Jan-2027", issueEndDate="07-Jan-2027")
    later = datetime(2027, 1, 2, 6, 0, tzinfo=UTC)
    _, tr = go(src, since=D(2026, 1, 1), now=later)
    assert tr[0] == "success", tr[3] or tr[2]
    got = issues()
    assert got["ZQGONE"]["status"] == "withdrawn" and got["ZQGONE"]["allotment_on"] is None
    assert got["ZQLATER"]["opened"] == D(2027, 1, 5) and len(got) == 2   # moved, not a second row


@pytest.mark.db
def test_an_fpo_or_withdrawn_issue_on_the_current_list_is_not_kept_as_an_ipo(s3):
    src = Source()
    row = {"series": "EQ", "status": "Forthcoming", "issueStartDate": "28-Dec-2026", "issueEndDate": "30-Dec-2026",
           "issuePrice": "Rs.50 to Rs.55", "issueSize": "1000000"}
    src.current = [{**row, "companyName": "Zq Later Limited", "symbol": "ZQLATER"},
                   {**row, "companyName": "Zq Follow Limited - FPO", "symbol": "ZQFPO"}]
    src.bse_listings, src.bse_count = [], 0
    _, tr = go(src, since=D(2026, 1, 1))
    assert tr[0] == "success", tr[3] or tr[2]
    assert set(issues()) == {"ZQLATER"}
    src.current = [{**row, "companyName": "Zq Later Limited - Issue Withdrawn", "symbol": "ZQLATER"}]
    _, tr = go(src, since=D(2026, 1, 1))
    assert tr[0] == "success", tr[3] or tr[2]
    assert issues()["ZQLATER"]["status"] == "withdrawn"


@pytest.mark.db
def test_the_daily_run_is_due_only_while_an_issue_is_live_and_never_blanks_what_it_did_not_read(s3):
    src = Source()
    src.past.append(past("Zq Open Limited", "ZQOPEN", "22-DEC-2026", "24-DEC-2026", "-", "Rs.10 to Rs.12", "-"))
    src.details["ZQOPEN"] = detail("ZQOPEN", "22-Dec-2026 to 24-Dec-2026", isin="INE9ZQP01011")
    _, tr = go(src, since=D(2025, 1, 1))
    assert tr[0] == "success", tr[3] or tr[2]
    t = task()
    t.rules = {"daily": "every 16 hours", "weekly": "every 6 days"}
    later = datetime(2027, 1, 10, 6, 0, tzinfo=UTC)
    with psycopg.connect(JOB, autocommit=True) as c:
        assert t.due(c, "daily", later).due                             # ZQOPEN awaits listing
    src.current = [{"companyName": "Zq Open Limited", "symbol": "ZQOPEN", "series": "EQ", "status": "Closed",
                    "issueStartDate": "22-Dec-2026", "issueEndDate": "24-Dec-2026", "issuePrice": "Rs.10 to Rs.12",
                    "issueSize": "100"}]
    src.details["ZQOPEN"]["metaInfo"]["isin"] = None                     # a detail reply that lost a field
    before, n = issues(), len(src.calls)
    _, tr = go(src, since=D(2025, 1, 1), workflow="daily")
    assert tr[0] == "success", tr[3] or tr[2]
    assert issues() == before                                           # nothing blanked, nothing else touched
    assert set(src.calls[n:]) == {"/", "/api/ipo-current-issue", "/api/all-upcoming-issues", "/api/ipo-detail"}
    q("update ipo.issue set status = 'withdrawn' where symbol = 'ZQOPEN'")
    with psycopg.connect(JOB, autocommit=True) as c:
        assert not t.due(c, "daily", later).due
        assert "no stored issue" in t.due(c, "daily", later).reason


@pytest.mark.db
def test_a_hand_entry_or_recovered_issue_that_left_equity_l_loads_from_the_config_file_and_is_held_without_it(s3, monkeypatch):
    """Task run 331 on dev: ISEC (recovered, no longer trades) and ICICIPRULI (a hand entry EQUITY_L didn't find) were
    held, so 2018 came out one short of BSE's listings. A hand entry now follows symbolchange.csv to today's symbol,
    and either kind can be named in the config file when EQUITY_L can't give it."""
    src = Source()
    src.past.append(past("Zq Left Bank Limited", "ZQLB25", "01-SEP-2025", "03-SEP-2025", "1000", "Rs.480 to Rs.500",
                         "02-JUN-2026", stype="N0"))
    src.bse_listings.append({"CompanyName": "Zq Left Bank Ltd", "IssuePrice": 500.0, "ListedOn": "2025-09-08T00:00:00",
                             "ListingDayClose": 520.0})
    src.equity_l = EQUITY_L + "ZQHOLDN,Zq Hold Moved Limited,EQ,20-OCT-2025,10,1,INE9ZQH01015,10\n"
    src.bse_count = 10
    hands = """hand_issues:
  - {symbol: ZQHOLD, opened: 2025-10-13, closed: 2025-10-15, listed: 2025-10-20, price: 120, source: a test}
  - {symbol: ZQNAMED, opened: 2025-11-03, closed: 2025-11-05, listed: 2025-11-10, price: 75, source: a test}
"""
    ii.CONFIG.write_text(CONFIG.replace("hand_issues: []\n", hands))
    global SYMBOLCHANGE
    old, SYMBOLCHANGE = SYMBOLCHANGE, SYMBOLCHANGE + "Zq Hold Moved Limited,ZQHOLD,ZQHOLDN,01-DEC-2025\n"
    try:
        _, tr = go(src, **YEAR)                                  # the check is broken first: neither is named
        held = checks(tr)["held"]["detail"]
        assert "Zq Left Bank Limited (recovered" in held and "ZQNAMED (hand entry): not in EQUITY_L" in held
        assert "ZQHOLD (hand entry)" not in held                 # found under its new symbol
        assert tr[0] == "checks_failed" and issues() == {}        # 9 against BSE's 10 isn't the 7 of 7 it was
        ii.CONFIG.write_text(CONFIG.replace("hand_issues: []\n", hands.replace(
            "price: 75, source", "price: 75, company: Zq Named Limited, source"))
            + "no_longer_trades:\n  - {symbol: ZQLEFT, name: Zq Left Bank Limited, source: a test}\n")
        # neither has an ISIN until IPO-04 reads its listing-day row (Spec 03 §5.2): 8 of 10 here, 600 of 602 on dev
        monkeypatch.setattr(ii, "ISIN_SHARE", DEC("0.8"))
        _, tr = go(src, **YEAR)
        assert tr[0] == "success", tr[3] or tr[2]
        got = issues()
        assert (got["ZQHOLD"]["status"], got["ZQHOLD"]["listed_on"], got["ZQHOLD"]["final_price"]) == (
            "listed", D(2025, 10, 20), 120)
        assert got["ZQNAMED"]["status"] == "listed" and got["ZQNAMED"]["isin"] is None
        assert (got["ZQLEFT"]["recovered"], got["ZQLEFT"]["listed_on"], got["ZQLEFT"]["final_price"]) == (
            True, D(2025, 9, 8), 500)
        assert "10 against BSE's 10" in checks(tr)["count_against_bse"]["detail"]
        name = q("select company from ipo.issue where symbol = 'ZQNAMED'")[0][0]
        assert name == "Zq Named Limited"
    finally:
        SYMBOLCHANGE = old


def test_a_no_longer_trades_entry_needs_a_name_and_a_source(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("no_longer_trades:\n  - {symbol: ZQX, name: '', source: x}\n")
    with pytest.raises(ii.ConfigError, match="name"):
        ii.load_config(bad)
    bad.write_text("no_longer_trades:\n  - {symbol: ZQX, name: Zq X Limited}\n")
    with pytest.raises(ii.ConfigError, match="source"):
        ii.load_config(bad)
    bad.write_text("hand_issues:\n  - {symbol: ZQX, opened: 2025-01-01, closed: 2025-01-02, listed: 2025-01-03, "
                   "price: 1, company: '', source: x}\n")
    with pytest.raises(ii.ConfigError, match="company"):
        ii.load_config(bad)
