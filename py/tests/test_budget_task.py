"""budget.papers: what one read of the Budget stores, and the task through the runner against the test database as
job_writer, with a made-up Budget (tests/test_budget_reader.py), a mock transport and a local S3 server (moto). With
the saved 2026-27 papers on this machine the task also runs on them, and every stored figure is looked up on the page
it names. No figure from the real papers is written here."""
import copy
import dataclasses
import itertools
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal

import boto3
import httpx
import psycopg
import pytest
from conftest import dsn
from moto.server import ThreadedMotoServer
from test_budget_reader import FILES, SAVED, changed, made_up, saved

from ft.budget import reader
from ft.jobs import config
from ft.jobs.fetch import HttpClient
from ft.jobs.runner import run
from ft.jobs.tasks.budget import HEADLINE, BudgetPapers, budget_year, expected_keys, rows_of, year_of

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
PORT, BUCKET = 5651, "budget-raw"
ENDPOINT = f"http://127.0.0.1:{PORT}"
KEY = "test.budget"
NOW = datetime(2027, 1, 5, 6, 0, tzinfo=UTC)
PDF_NAMES = {"budget_at_a_glance.pdf": "glance", "ar.pdf": "receipts", "vol1.pdf": "profile", "sumsbe.pdf": "ministries"}
FILE_IDS = {"glance": 1, "receipts": 2, "profile": 3, "ministries": 4}
_runs = itertools.count(1)


# ---------------------------------------------------------------------------------------------- the rows
@pytest.mark.parametrize("utc, year", [
    (datetime(2027, 1, 5, tzinfo=UTC), 2026),
    (datetime(2027, 1, 31, 18, 0, tzinfo=UTC), 2026),     # 23:30 IST on 31 January
    (datetime(2027, 1, 31, 19, 0, tzinfo=UTC), 2027),     # 00:30 IST on 1 February
    (datetime(2027, 12, 31, tzinfo=UTC), 2027),
])
def test_the_budget_asked_for_turns_over_on_1_february_in_india(utc, year):
    assert budget_year(utc) == year


@pytest.mark.parametrize("day, year", [(date(2025, 1, 31), 2024), (date(2025, 2, 1), 2025), (date(2026, 1, 1), 2025)])
def test_since_names_the_budget_presented_by_that_day(day, year):
    assert year_of(day) == year


def test_a_full_read_stores_every_line_for_both_years():
    read = reader.read_budget(made_up(), 2026)
    rows = rows_of(read, 2026, FILE_IDS)
    assert {(r.line, r.estimate) for r in rows} == expected_keys(read) and len(rows) == 20 + 4
    assert all(r.state == "ok" and r.amount is not None and r.page and r.raw_file_id for r in rows)
    assert {(r.kind, r.estimate) for r in rows if r.derived} == {("ministry", "RE")}
    assert {r.position: r.line for r in rows if r.kind == "headline"} == dict(enumerate(HEADLINE, 1))
    gross = next(r for r in rows if r.line == "gross_market_borrowing" and r.estimate == "BE")
    assert (gross.paper, gross.raw_file_id) == (reader.RECEIPTS, 2)


def test_a_held_figure_is_stored_with_no_number_and_no_source():
    pages = changed("receipts", "Total Non Tax Revenue 1 2 90 100", "Total Non Tax Revenue 1 2 90 105")
    changed("ministries", "MINISTRY OF BETA 120 ... 120", "MINISTRY OF BETA 121 ... 121", pages)
    read = reader.read_budget(pages, 2026)
    rows = {(r.line, r.estimate): r for r in rows_of(read, 2026, FILE_IDS)}
    assert set(rows) == expected_keys(read)
    held = {k for k, r in rows.items() if r.state == "held"}
    assert held == {("non_tax_revenue", "BE"), ("MINISTRY OF BETA", "BE"), ("MINISTRY OF BETA", "RE")}
    for key in held:
        r = rows[key]
        assert (r.amount, r.paper, r.page, r.last_page, r.raw_file_id, r.derived) == (None, None, None, None, None, False)
        assert r.held_reason
    assert rows["MINISTRY OF BETA", "RE"].fiscal_year == "2025-26" and rows["MINISTRY OF BETA", "RE"].position == 2


def test_a_share_of_gdp_held_alone_keeps_its_figure():
    read = reader.read_budget(changed("glance", "(3.8) (3.5)", "(3.8) (3.1)"), 2026)
    row = next(r for r in rows_of(read, 2026, FILE_IDS) if (r.line, r.estimate) == ("fiscal_deficit", "BE"))
    assert row.state == "ok" and row.amount == 350 and row.share_of_gdp is None


def test_the_task_is_configured_hand_run_and_refused_by_every_schedule():
    t = config.load()["budget.papers"]
    assert t.hand_run and t.overdue_after.days >= 365
    for workflow in ("daily", "weekly", "watch"):
        assert not BudgetPapers().due(None, workflow).due


# ---------------------------------------------------------------------------------------------- through the runner
class Site:
    """The Budget website as a mock transport. Each instance's bytes are its own, so no run is deduplicated by hash."""

    def __init__(self, bodies=None):
        self.n, self.bodies, self.seen, self.paths = next(_runs), bodies, [], []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        name = request.url.path.rsplit("/", 1)[-1]
        self.seen.append(name)
        body = self.bodies[PDF_NAMES[name]] if self.bodies else f"%PDF-1.7 {name} {self.n}".encode()
        return httpx.Response(200, content=body, headers={"content-type": "application/pdf"})


@pytest.fixture(scope="module")
def s3():
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', 'budget test', '{weekly}', '6 days', '400 days', false)
                     on conflict (key) do nothing""", (KEY,))
    srv = ThreadedMotoServer(ip_address="127.0.0.1", port=PORT)
    srv.start()
    boto3.client("s3", endpoint_url=ENDPOINT, region_name="us-east-1", aws_access_key_id="test",
                 aws_secret_access_key="test").create_bucket(Bucket=BUCKET)
    yield
    srv.stop()


@pytest.fixture
def empty(s3):
    def clear():
        with psycopg.connect(ADMIN, autocommit=True) as c:
            c.execute("delete from policy.budget_figure_revision")
            c.execute("delete from policy.budget_figure")
            c.execute("update core.source set is_suppressed = false where key = 'indiabudget'")
    clear()
    yield
    clear()


def storage():
    from ft.storage import Storage
    return Storage(ENDPOINT, BUCKET, "test", "test", region="us-east-1")


def q(sql, *a):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        return c.execute(sql, a).fetchall()


def go(site, now=NOW, since=None, until=None):
    class T(BudgetPapers):
        key = KEY
    t = T()
    t.workflows = ("refresh",)
    http = HttpClient(transport=httpx.MockTransport(site), sleep=lambda s: None, clock=lambda: now)
    code = run(JOB, "backfill" if since else "refresh", [t], only=KEY, force=True, http=http, storage=storage,
               clock=lambda: now, since=since, until=until)
    return code, q("""select status, rows_written, checks, error from ops.task_run where task_key = %s
                      order by id desc limit 1""", KEY)[0]


def reads(monkeypatch, pages):
    """The task reads `pages` in place of the downloaded bytes (the reader's own tests cover the PDFs)."""
    monkeypatch.setattr(reader, "read_pdfs", lambda files, year: reader.read_budget(copy.deepcopy(pages), year))


def passed(tr) -> dict[str, bool]:
    return {c["name"]: c["passed"] for c in tr[2]}


COUNT = "select count(*) from policy.budget_figure"
LOGGED = "select count(*) from policy.budget_figure_revision"


@pytest.mark.db
def test_the_task_loads_once_and_a_second_run_changes_nothing(empty, monkeypatch):
    reads(monkeypatch, made_up())
    site = Site()
    code, tr = go(site)
    assert code == 0 and tr[0] == "success" and tr[1] == 24, tr
    assert sorted(site.seen) == sorted(PDF_NAMES) and all(passed(tr).values())
    stored = q("""select state, amount, fiscal_year, derived from policy.budget_figure
                   where line = 'MINISTRY OF BETA' order by estimate""")
    assert stored == [("ok", Decimal(120), "2026-27", False), ("ok", Decimal(100), "2025-26", True)]
    assert q("""select count(*) from policy.budget_figure b join core.raw_file f on f.id = b.raw_file_id
                  join core.source s on s.id = f.source_id where s.key = 'indiabudget'""") == [(24,)]
    code, tr = go(site)                                       # the same files: no new raw file, nothing changed
    assert code == 0 and tr[1] == 0 and q(LOGGED) == [(0,)], tr


@pytest.mark.db
def test_a_figure_that_becomes_held_loses_its_number_and_the_log_keeps_it(empty, monkeypatch):
    reads(monkeypatch, made_up())
    assert go(Site())[0] == 0
    reads(monkeypatch, changed("receipts", "Total Non Tax Revenue 1 2 90 100", "Total Non Tax Revenue 1 2 90 105"))
    code, tr = go(Site())
    assert code == 0 and passed(tr)["held"] is False and passed(tr)["stored"] and passed(tr)["complete"], tr
    assert q("select state, amount from policy.budget_figure where line = 'non_tax_revenue' and estimate = 'BE'") == [
        ("held", None)]
    assert q("""select old_row ->> 'amount' from policy.budget_figure_revision
                 where line = 'non_tax_revenue' and estimate = 'BE'""") == [("100",)]


@pytest.mark.db
def test_a_ministry_gone_from_the_papers_is_marked_gone_not_left_showing(empty, monkeypatch):
    reads(monkeypatch, made_up())
    assert go(Site())[0] == 0
    reads(monkeypatch, changed("ministries", "MINISTRY OF BETA", "MINISTRY OF GAMMA"))
    code, tr = go(Site())
    assert code == 0 and passed(tr)["complete"], tr
    assert q("select distinct state, amount from policy.budget_figure where line = 'MINISTRY OF BETA'") == [("gone", None)]
    assert q("select count(*) from policy.budget_figure where line = 'MINISTRY OF GAMMA' and state = 'ok'") == [(2,)]


@pytest.mark.db
def test_an_earlier_years_papers_are_not_published_yet(empty, monkeypatch):
    reads(monkeypatch, made_up())
    code, tr = go(Site(), now=datetime(2027, 2, 1, 6, 0, tzinfo=UTC))       # asks for 2027-28
    assert code == 0 and tr[0] == "success" and tr[1] == 0, tr
    assert passed(tr) == {"published": False} and "not published yet" in tr[2][0]["detail"]
    assert q(COUNT) == [(0,)]


@pytest.mark.db
def test_a_layout_it_cannot_read_fails_and_keeps_the_last_good_rows(empty, monkeypatch):
    reads(monkeypatch, made_up())
    assert go(Site())[0] == 0
    reads(monkeypatch, changed("glance", "Total Expenditure", "Total Spend"))
    code, tr = go(Site())
    assert code == 1 and tr[0] == "failed" and "BudgetError" in tr[3], tr
    assert q(COUNT) == [(24,)] and q(LOGGED) == [(0,)]


@pytest.mark.db
def test_a_web_page_in_a_papers_place_fails_and_is_not_stored(empty):
    before = q("select count(*) from core.raw_file")
    code, tr = go(Site({k: b"<html>down for maintenance</html>" for k in FILE_IDS}))
    assert code == 1 and tr[0] == "failed" and "did not answer with a PDF" in tr[3], tr
    assert q("select count(*) from core.raw_file") == before and q(COUNT) == [(0,)]


@pytest.mark.db
def test_a_switched_off_source_is_not_fetched(empty):
    q_ = "update core.source set is_suppressed = true where key = 'indiabudget' returning key"
    assert q(q_) == [("indiabudget",)]
    site = Site()
    code, tr = go(site)
    assert code == 0 and site.seen == [] and passed(tr) == {"published": False}, tr


@pytest.mark.db
def test_a_past_year_is_read_from_its_archive_folder_and_leaves_the_current_one(empty, monkeypatch):
    reads(monkeypatch, made_up())
    site = Site()
    assert go(site)[0] == 0
    assert all(p.startswith("/doc/") for p in site.paths)
    asked = []

    def past(files, year):
        asked.append(year)
        read = reader.read_budget(copy.deepcopy(made_up()), 2026)
        # The made-up papers are 2026-27's: every figure is moved to the year asked for, as a real read labels it.
        years = {"BE": reader.fiscal_year(year), "RE": reader.fiscal_year(year - 1)}
        read.fiscal_year = years["BE"]
        read.figures = [dataclasses.replace(f, fiscal_year=years[f.estimate]) for f in read.figures]
        read.ministries = [dataclasses.replace(m, fiscal_year=years[m.estimate]) for m in read.ministries]
        return read

    monkeypatch.setattr(reader, "read_pdfs", past)
    site = Site()
    code, tr = go(site, since=date(2025, 2, 1))
    assert code == 0 and tr[0] == "success" and asked == [2025], tr
    assert len(site.paths) == 4 and all(p.startswith("/budget2025-26/doc/") for p in site.paths)
    assert q("select budget_year, count(*) from policy.budget_figure where state = 'ok' group by 1 order by 1") == [
        ("2025-26", 24), ("2026-27", 24)]


@pytest.mark.db
def test_an_archive_folder_holding_older_papers_fails(empty, monkeypatch):
    def older(files, year):
        raise reader.NotPublished("Budget at a Glance: this is an earlier year's Budget")

    monkeypatch.setattr(reader, "read_pdfs", older)
    code, tr = go(Site(), since=date(2025, 2, 1))
    assert code == 1 and tr[0] == "failed" and q(COUNT) == [(0,)], tr


@pytest.mark.db
def test_a_year_not_yet_presented_is_refused_without_a_fetch(empty):
    site = Site()
    code, tr = go(site, since=date(2028, 2, 1))
    assert code == 1 and tr[0] == "failed" and site.seen == [] and "not been presented" in tr[3], tr


@pytest.mark.db
@pytest.mark.parametrize("since, until", [(date(2025, 1, 1), None), (date(2019, 1, 1), None),
                                          (date(2025, 2, 1), date(2026, 12, 31))])
def test_a_date_that_could_mean_another_year_is_refused_without_a_fetch(empty, since, until):
    site = Site()
    code, tr = go(site, since=since, until=until)
    assert code == 1 and tr[0] == "failed" and site.seen == [] and "-02-01" in tr[3], tr


# ---------------------------------------------------------------------------------------------- the real papers
def printed_on(page_text: str, amount: Decimal) -> bool:
    """The figure is in the page's text, whole or to two decimals, whatever its digit grouping."""
    flat = page_text.replace(",", "")
    return any(re.search(rf"(?<![\d.]){re.escape(f'{abs(amount):.{places}f}')}(?![\d])", flat) for places in (0, 2))


@saved
@pytest.mark.db
def test_every_stored_2026_27_figure_is_on_the_page_it_names_and_matches_a_persons_reading(empty):
    bodies = {k: (SAVED / name).read_bytes() for k, name in FILES.items()}
    code, tr = go(Site(bodies))
    assert code == 0 and tr[0] == "success" and all(passed(tr).values()), tr
    want = json.loads((SAVED / "expected.json").read_text())
    rows = q("""select kind, line, estimate, state, amount, share_of_gdp, paper, page, derived
                  from policy.budget_figure where budget_year = %s""", want["year"])
    wanted = {(line, e): v for part in ("headline", "ministries") for line, values in want[part].items()
              for e, v in values.items()}
    assert {(r[1], r[2]) for r in rows} == set(wanted) and all(r[3] == "ok" for r in rows)
    for _, line, e, _, amount, _, _, _, _ in rows:
        assert abs(amount - Decimal(str(wanted[line, e]))) <= 1, f"{line} {e}"
    key_of = {reader.GLANCE: "glance", reader.RECEIPTS: "receipts", reader.PROFILE: "profile",
              reader.DEMANDS: "ministries"}
    pages = {k: {} for k in FILES}
    need = {k: {r[7] for r in rows if key_of[r[6]] == k and not r[8]} for k in FILES}
    for k, numbers in need.items():
        for number, text in enumerate(reader.pdf_pages(bodies[k]), 1):
            if number in numbers:
                pages[k][number] = text
            if number >= max(numbers, default=0):
                break
    missing = [f"{line} {e}" for _, line, e, _, amount, _, paper, page, derived in rows
               if not derived and not printed_on(pages[key_of[paper]][page], amount)]
    assert missing == []
