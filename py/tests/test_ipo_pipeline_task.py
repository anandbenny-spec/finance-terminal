"""ipo.pipeline (IPO-07; Spec 03 §5.1, §5.8): SEBI's processing-status report into ipo.pipeline_row, and the RHP list's
links for issues NSE gave none. Every page, company and PDF here is invented: nothing in this file is SEBI's content.
The pure parts are tested as functions; the task runs through the runner against the test database as job_writer, with
a mock transport and a local S3 server (moto), like the other tasks' tests."""
import itertools
from datetime import UTC, date, datetime

import boto3
import httpx
import psycopg
import pytest
from conftest import dsn
from moto.server import ThreadedMotoServer
from test_ipo_pipeline import HEAD_I, HEAD_VI, _pdf

from ft.ipo.pipeline import Row, Status
from ft.jobs import config
from ft.jobs.fetch import SITES, HttpClient, site_for
from ft.jobs.runner import run
from ft.jobs.tasks import ipo_pipeline as ip
from ft.jobs.tasks.ipo_pipeline import (
    Entry,
    Fetched,
    IpoPipeline,
    Issue,
    entries,
    evaluate,
    india_date,
    match_links,
    name_key,
    pdf_links,
    rhp_form,
    row_problems,
)

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
PORT, BUCKET = 5597, "sebi-raw"
ENDPOINT = f"http://127.0.0.1:{PORT}"
KEY = "test.ipo_pipeline"
NOW = datetime(2026, 12, 27, 3, 0, tzinfo=UTC)            # 08:30 IST on Sunday 27 Dec 2026
AS_ON = date(2026, 12, 24)
_runs = itertools.count(1)


def listing(*rows: tuple[str, str, str]) -> str:
    """A SEBI listing page: (listed date, link, title) per row, as the audit kit saw the markup."""
    body = "".join(f'<tr role="row" class="odd"><td>{d}</td><td><a href="{u}" title="{t}">{t}</a></td></tr>'
                   for d, u, t in rows)
    return f'<html><table id="sample_1">{body}</table><p>1 to {len(rows)} of {len(rows)} records</p></html>'


def viewer(pdf: str) -> str:
    return f"<html><iframe src='../../../web/?file={pdf}' width='100%'></iframe></html>"


def report(as_on: str = "As on December 24, 2026", companies=("Alpha Foods Limited", "Beta Works Limited"),
           observed: str | None = "Observations issued on 22-12-2026") -> bytes:
    """A one-page report: the under-process section with a row per company, and one observations row."""
    placed = [(300, 802, as_on), (40, 762, HEAD_I)]
    y = 742
    for n, c in enumerate(companies, start=1):
        placed += [(56, y, str(n)), (78.6, y, c), (197.5, y, "North Bridge Capital"), (320, y, "IPO (Fresh)"),
                   (392, y, "29 December 2025"), (463, y, "8 January 2026")]
        y -= 30
    if observed is not None:
        placed += [(40, y, HEAD_VI), (56, y - 20, "1"), (78.6, y - 20, "Gamma Steel Limited"),
                   (197.5, y - 20, "South Gate Advisors"), (320, y - 20, "IPO (OFS)"), (392, y - 20, "3 March 2026"),
                   (463, y - 20, observed)]
    return _pdf(placed)


# ---------------------------------------------------------------------------------------------- the readers
def test_entries_keep_dated_filings_rows_in_page_order_each_once():
    page = listing(("Dec 24, 2026", "/filings/processing-status/dec-2026/report-b_2.html", "Report B"),
                   ("Dec 17, 2026", "https://www.sebi.gov.in/filings/processing-status/dec-2026/report-a_1.html",
                    "Report &amp; A"),
                   ("Dec 17, 2026", "/filings/processing-status/dec-2026/report-b_2.html", "Report B again"),
                   ("Feb 30, 2026", "/filings/processing-status/feb-2026/bad_3.html", "Not a real day"),
                   ("Dec 10, 2026", "https://example.com/filings/x.html", "Not SEBI's page"))
    got = entries(page)
    assert got == [Entry(date(2026, 12, 24), "https://www.sebi.gov.in/filings/processing-status/dec-2026/report-b_2.html",
                         "Report B"),
                   Entry(date(2026, 12, 17), "https://www.sebi.gov.in/filings/processing-status/dec-2026/report-a_1.html",
                         "Report & A")]
    assert entries("<html>nothing listed</html>") == []


def test_a_title_holding_a_second_link_is_read_as_the_company_s_rhp():
    # The shape of SEBI's RHP list: the title attribute repeats the cell, with its own "<" and ">".
    inner = ("Alpha Investor's Foods Limited \u2013 RHP <br><a href='https://www.sebi.gov.in/sebi_data/commondocs/a.pdf' "
             "style=color:#000000>Alpha Investor's Foods Limited -  Abridged Prospectus</a>")
    url = "https://www.sebi.gov.in/filings/public-issues/mar-2026/alpha_1.html"
    page = (f'<tr><td>Mar 05, 2026</td>\n <td><a href="{url}"  target="_blank" title="{inner}" class="points"> '
            f"{inner}</a></tr>")
    got = entries(page)
    assert got == [Entry(date(2026, 3, 5), url, "Alpha Investor's Foods Limited \u2013 RHP")]
    links, _, _ = match_links([Issue(1, "Alpha Investor's Foods Limited", date(2026, 3, 9))], got)
    assert links == {1: url}


def test_pdf_links_read_the_viewer_and_ignore_other_files():
    page = (viewer("https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/1766.pdf")
            + "<a href='/sebi_data/commondocs/dec-2026/1766.pdf'>again</a><a href='/sebi_data/x/notes.pdf'>no</a>"
            + "<a href='/sebi_data/attachdocs/dec-2026/7.pdf'>second</a>")
    assert pdf_links(page) == ["https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/1766.pdf",
                               "https://www.sebi.gov.in/sebi_data/commondocs/dec-2026/1766.pdf",
                               "https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/7.pdf"]
    assert pdf_links("<html>no file</html>") == []


def test_name_key_drops_limited_ltd_rhp_and_punctuation_only():
    assert name_key("Alpha Foods Limited - RHP") == name_key("ALPHA FOODS LTD.") == "alpha foods"
    assert name_key("Sun &amp; Sand Hotels Limited") == name_key("Sun and Sand Hotels Ltd") == "sun and sand hotels"
    assert name_key("Alpha Foods India Limited") != name_key("Alpha Foods Limited")


def test_the_rhp_form_asks_for_the_page_less_one():
    form = rhp_form(3)
    assert form["doDirect"] == "2" and form["nextValue"] == "1" and form["smid"] == "11" and form["ssid"] == "15"


# ---------------------------------------------------------------------------------------------- the RHP links
RHP_ON = date(2026, 3, 2)


def rhp(title, on=RHP_ON, n=1):
    return Entry(on, f"https://www.sebi.gov.in/filings/public-issues/mar-2026/rhp_{n}.html", title)


def test_an_exact_name_inside_the_window_links_the_issue():
    issues = [Issue(1, "Alpha Foods Limited", date(2026, 3, 9)), Issue(2, "Beta Works Limited", date(2026, 3, 9))]
    links, crowded, doubled = match_links(issues, [rhp("Alpha Foods Limited - RHP")])
    assert links == {1: "https://www.sebi.gov.in/filings/public-issues/mar-2026/rhp_1.html"}
    assert (crowded, doubled) == (0, 0)


@pytest.mark.parametrize("opened, linked", [
    (date(2026, 2, 23), True),       # 7 days before the entry: the window's first day
    (date(2026, 2, 22), False),      # 8 days before
    (date(2026, 4, 16), True),       # 45 days after
    (date(2026, 4, 17), False),      # 46 days after: another offer's prospectus
])
def test_the_issue_must_open_from_7_days_before_to_45_days_after_the_entry(opened, linked):
    links, _, _ = match_links([Issue(1, "Alpha Foods Limited", opened)], [rhp("Alpha Foods Limited")])
    assert bool(links) is linked


def test_a_similar_name_is_not_a_match():
    links, _, _ = match_links([Issue(1, "Alpha Foods India Limited", date(2026, 3, 9))], [rhp("Alpha Foods Limited")])
    assert links == {}


def test_an_entry_that_fits_two_issues_links_neither():
    issues = [Issue(1, "Alpha Foods Limited", date(2026, 3, 5)), Issue(2, "Alpha Foods Ltd", date(2026, 3, 20))]
    links, crowded, doubled = match_links(issues, [rhp("Alpha Foods Limited")])
    assert links == {} and crowded == 1 and doubled == 0


def test_an_issue_that_two_entries_fit_is_left_unlinked_but_addenda_are_not_entries():
    issue = [Issue(1, "Alpha Foods Limited", date(2026, 3, 9))]
    links, _, doubled = match_links(issue, [rhp("Alpha Foods Limited", n=1), rhp("Alpha Foods Limited", n=2)])
    assert links == {} and doubled == 1
    links, _, doubled = match_links(issue, [rhp("Alpha Foods Limited", n=1),
                                            rhp("Addendum to the RHP of Alpha Foods Limited", n=2),
                                            rhp("Alpha Foods Limited - Corrigendum", n=3)])
    assert links == {1: "https://www.sebi.gov.in/filings/public-issues/mar-2026/rhp_1.html"} and doubled == 0


# ---------------------------------------------------------------------------------------------- the checks
def status(rows, as_on=AS_ON) -> Status:
    return Status(as_on, tuple(rows))


def prow(section, position, company="Alpha Foods Limited"):
    return Row(section, position, company, "North Bridge Capital", "IPO (Fresh)", date(2025, 12, 29), None,
               date(2026, 1, 8))


def named(checks):
    return {c.name: c for c in checks}


def test_a_good_report_passes_every_check():
    f = Fetched(NOW, None, pdf_url="https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/1.pdf", raw_file_id=1,
                status=status([prow("under_process", 1), prow("under_process", 2), prow("observations", 1)]),
                rhp=[rhp("Alpha Foods Limited")], rhp_pages=1)
    checks = named(evaluate(f, india_date(NOW)))
    assert list(checks) == ["found", "layout", "rows", "as_on", "age", "same_date", "rhp_list", "rhp_links"]
    assert all(c.passed for c in checks.values()), {k: c.detail for k, c in checks.items() if not c.passed}
    assert [k for k, c in checks.items() if c.blocking] == ["found", "layout", "rows", "as_on"]
    assert "Alpha" not in str([c.detail for c in checks.values()])     # counts only: the run log is public


def test_a_missing_report_or_layout_stops_at_that_check():
    assert [(c.name, c.passed) for c in evaluate(Fetched(NOW, None, found="no PDF"), AS_ON)] == [("found", False)]
    checks = evaluate(Fetched(NOW, None, pdf_url="https://x", layout="not the known layout: page 2: gap"), AS_ON)
    assert [(c.name, c.passed) for c in checks] == [("found", True), ("layout", False)]


def test_a_gap_in_the_numbers_or_an_empty_report_fails_rows():
    assert row_problems(status([prow("under_process", 1), prow("under_process", 3)])) == [
        "under_process: numbers don't run 1 to 2"]
    assert row_problems(status([])) == ["no rows"]
    blank = Row("clarification", 1, " ", "LM", "IPO", date(2026, 1, 1), None, None)
    assert row_problems(status([blank])) == ["1 rows lack a company, lead manager, type or received date"]


def test_a_report_dated_after_the_run_blocks_and_an_old_one_warns():
    f = Fetched(NOW, None, pdf_url="https://x", status=status([prow("under_process", 1)], as_on=date(2026, 12, 28)))
    assert not named(evaluate(f, india_date(NOW)))["as_on"].passed
    f.status = status([prow("under_process", 1)], as_on=date(2026, 11, 30))
    checks = named(evaluate(f, india_date(NOW)))
    assert checks["as_on"].passed and not checks["age"].passed and not checks["age"].blocking


def test_a_date_cell_is_written_out_and_a_sentence_or_an_empty_cell_is_kept():
    assert ip.last_text(prow("under_process", 1)) == "8 January 2026"
    sentence = Row("observations", 1, "A", "B", "C", date(2026, 1, 1), "Returned on 3-1-2026", date(2026, 1, 3))
    assert ip.last_text(sentence) == "Returned on 3-1-2026"
    assert ip.last_text(Row("abeyance", 1, "A", "B", "C", date(2026, 1, 1), None, None)) is None


def test_the_run_date_is_indias():
    assert india_date(datetime(2026, 12, 26, 19, 0, tzinfo=UTC)) == date(2026, 12, 27)


# ---------------------------------------------------------------------------------------------- wiring
def test_tasks_yaml_has_the_entry_and_sebi_is_a_listed_site():
    t = config.load()["ipo.pipeline"]
    assert t.rules == {"weekly": "every 6 days"} and not t.uses_nse
    assert site_for(ip.LIST_URL, SITES).key == "sebi" and site_for(ip.RHP_PAGE_URL, SITES).key == "sebi"
    assert IpoPipeline.key == "ipo.pipeline"


# ---------------------------------------------------------------------------------------------- through the runner
PDF_URL = "https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/1766600000000.pdf"
NEW_PAGE = "/filings/processing-status/dec-2026/status-of-offer-documents-as-on-dec-24-2026_200.html"
OLD_PAGE = "/filings/processing-status/dec-2026/status-of-offer-documents-as-on-dec-17-2026_199.html"


class Sebi:
    """SEBI's listing, report page, PDF and RHP list as a mock transport."""

    def __init__(self, pdf: bytes | None = None, rhp_pages=None):
        self.seen: list[httpx.Request] = []
        self.pdf = report() if pdf is None else pdf
        self.list = listing(("Dec 17, 2026", OLD_PAGE, "Status as on Dec 17"), ("Dec 24, 2026", NEW_PAGE, "Status as on Dec 24"))
        self.pages = {NEW_PAGE: viewer(PDF_URL), OLD_PAGE: viewer("https://www.sebi.gov.in/sebi_data/attachdocs/old.pdf")}
        self.rhp = rhp_pages or [listing(("Mar 02, 2026", "/filings/public-issues/mar-2026/alpha-foods-limited_9.html",
                                          "Alpha Foods Limited"))]
        self.tag = next(_runs)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        u = request.url
        if u.path == "/sebiweb/home/HomeAction.do":
            body = self.list if u.params["smid"] == "8" else self.rhp[0]
            return httpx.Response(200, text=body + f"<!-- {self.tag} -->", headers={"content-type": "text/html"})
        if u.path == "/sebiweb/ajax/home/getnewslistinfo.jsp":
            page = int(dict(httpx.QueryParams(request.content.decode()))["doDirect"]) + 1
            body = self.rhp[page - 1] if page <= len(self.rhp) else listing()
            return httpx.Response(200, text=body, headers={"content-type": "text/html"})
        if u.path in self.pages:
            return httpx.Response(200, text=self.pages[u.path], headers={"content-type": "text/html"})
        if str(u) == PDF_URL:
            return httpx.Response(200, content=self.pdf, headers={"content-type": "application/pdf"})
        return httpx.Response(404, text="not here")


@pytest.fixture(scope="module")
def s3():
    with psycopg.connect(JOB, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values (%s, 'test', 'ipo pipeline test', '{weekly}', '5 days', '10 days', false)
                     on conflict (key) do nothing""", (KEY,))
    srv = ThreadedMotoServer(ip_address="127.0.0.1", port=PORT)
    srv.start()
    boto3.client("s3", endpoint_url=ENDPOINT, region_name="us-east-1", aws_access_key_id="test",
                 aws_secret_access_key="test").create_bucket(Bucket=BUCKET)
    yield
    srv.stop()


@pytest.fixture()
def clean():
    """Each test starts with no pipeline rows and no IPO issues (the test database is shared)."""
    q("delete from ipo.pipeline_row")
    q("delete from ipo.issue")
    q("delete from ops.http_cache where url like %s", "%sebi.gov.in%")
    yield


def storage():
    from ft.storage import Storage
    return Storage(ENDPOINT, BUCKET, "test", "test", region="us-east-1")


def q(sql, *a):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        cur = c.execute(sql, a)
        return cur.fetchall() if cur.description else None


def task() -> IpoPipeline:
    class T(IpoPipeline):
        key = KEY
    t = T()
    t.workflows = ("weekly",)
    return t


def go(api, workflow="weekly", now=NOW, **job):
    http = HttpClient(transport=httpx.MockTransport(api), sleep=lambda s: None, clock=lambda: now)
    code = run(JOB, workflow, [task()], only=KEY, force=True, http=http, storage=storage, clock=lambda: now, **job)
    tr = q("""select status, rows_written, checks, error from ops.task_run where task_key = %s
              order by id desc limit 1""", KEY)[0]
    return code, tr


def issue(slug, company, opened, url=None):
    q("""insert into ipo.issue (slug, company, symbol, status, opened, closed, prospectus_url, prospectus_source)
         values (%s, %s, %s, 'closed', %s, %s, %s, %s)""",
      slug, company, slug.upper(), opened, opened, url, "nse" if url else None)


@pytest.mark.db
def test_the_newest_report_is_stored_once_with_its_link_and_raw_file(s3, clean):
    api = Sebi()
    code, tr = go(api)
    assert code == 0 and tr[0] == "success", tr
    rows = q("""select as_on, section, position, company, last_text, last_on, pdf_url, raw_file_id is not null
                  from ipo.pipeline_row order by section desc, position""")
    assert [(r[1], r[2], r[3]) for r in rows] == [("under_process", 1, "Alpha Foods Limited"),
                                                  ("under_process", 2, "Beta Works Limited"),
                                                  ("observations", 1, "Gamma Steel Limited")]
    assert {r[0] for r in rows} == {AS_ON} and {r[6] for r in rows} == {PDF_URL} and all(r[7] for r in rows)
    assert rows[2][4] == "Observations issued on 22-12-2026" and rows[2][5] == date(2026, 12, 22)
    assert rows[0][4:6] == ("8 January 2026", date(2026, 1, 8))          # a date cell keeps its date as text too
    assert q("""select f.media_type from core.raw_file f join ipo.pipeline_row p on p.raw_file_id = f.id
                 limit 1""")[0][0] == "application/pdf"
    asked = [str(r.url) for r in api.seen]
    assert not any("old.pdf" in a or "dec-17" in a for a in asked)    # the newest report's page, not an older one
    assert all(r.headers.get("referer") == ip.BASE for r in api.seen)
    assert "3 rows written" in {c["name"]: c for c in tr[2]}["same_date"]["detail"]


@pytest.mark.db
def test_a_second_run_over_the_same_report_changes_nothing(s3, clean):
    go(Sebi())
    before = q("select as_on, section, position, company, raw_file_id from ipo.pipeline_row order by 1, 2, 3")
    code, tr = go(Sebi())
    assert code == 0 and tr[0] == "success" and tr[1] == 0, tr
    assert q("select as_on, section, position, company, raw_file_id from ipo.pipeline_row order by 1, 2, 3") == before


@pytest.mark.db
def test_a_reissue_under_the_same_date_keeps_the_stored_copy_and_warns(s3, clean):
    go(Sebi())
    code, tr = go(Sebi(pdf=report(companies=("Alpha Foods Limited", "Delta Ports Limited", "Echo Labs Limited"))))
    assert code == 0 and tr[0] == "success", tr
    same = {c["name"]: c for c in tr[2]}["same_date"]
    assert not same["passed"] and not same["blocking"] and same["detail"].startswith("2 rows differ")
    assert [r[0] for r in q("select company from ipo.pipeline_row where section = 'under_process' order by position")] \
        == ["Alpha Foods Limited", "Beta Works Limited"]


@pytest.mark.db
@pytest.mark.parametrize("break_it, failed", [
    (lambda api: setattr(api, "list", "<html>Service unavailable</html>"), "found"),
    (lambda api: api.pages.update({NEW_PAGE: "<html>moved</html>", OLD_PAGE: "<html>moved</html>"}), "found"),
    (lambda api: setattr(api, "pdf", b"<html>an error page served with HTTP 200</html>"), "found"),
    (lambda api: setattr(api, "pdf", report(as_on="Report of the week")), "layout"),
    (lambda api: setattr(api, "pdf", report(as_on="As on December 31, 2026")), "as_on"),
])
def test_a_broken_week_writes_nothing_and_last_weeks_copy_stays(s3, clean, break_it, failed):
    old = date(2026, 12, 17)
    assert go(Sebi(pdf=report(as_on="As on December 17, 2026")))[1][0] == "success"
    api = Sebi()
    break_it(api)
    code, tr = go(api)
    assert code == 1 and tr[0] == "checks_failed" and failed in tr[3], tr
    assert q("select distinct as_on from ipo.pipeline_row") == [(old,)]
    assert q("select count(*) from ipo.pipeline_row")[0][0] == 3


@pytest.mark.db
def test_the_rhp_list_links_only_an_unlinked_issue_that_fits_exactly(s3, clean):
    issue("alphafoods", "Alpha Foods Ltd", date(2026, 3, 9))
    issue("betaworks", "Beta Works Limited", date(2026, 3, 9))
    issue("nselinked", "Alpha Foods Limited", date(2025, 1, 9), url="https://nsearchives.nseindia.com/RHP_X.zip")
    rhp_page = listing(("Mar 02, 2026", "/filings/public-issues/mar-2026/alpha-foods-limited_9.html", "Alpha Foods Limited"),
                       ("Jan 02, 2025", "/filings/public-issues/jan-2025/alpha-foods-limited_1.html", "Alpha Foods Limited"))
    code, tr = go(Sebi(rhp_pages=[rhp_page]))
    assert code == 0 and tr[0] == "success", tr
    got = {r[0]: (r[1], r[2]) for r in q("select slug, prospectus_url, prospectus_source from ipo.issue")}
    assert got["alphafoods"] == ("https://www.sebi.gov.in/filings/public-issues/mar-2026/alpha-foods-limited_9.html", "sebi")
    assert got["betaworks"] == (None, None)
    assert got["nselinked"] == ("https://nsearchives.nseindia.com/RHP_X.zip", "nse")   # a set link is never changed
    assert "1 issues linked, 1 still without a link" in {c["name"]: c for c in tr[2]}["rhp_links"]["detail"]


@pytest.mark.db
def test_a_weekly_run_reads_one_rhp_page_and_a_backfill_pages_back_to_since(s3, clean):
    pages = [listing((f"Dec {28 - p:02d}, 2026" if p < 3 else "Nov 30, 2025",
                      f"/filings/public-issues/x/rhp-{p}_{p}.html", f"Company {p} Limited")) for p in range(1, 5)]
    api = Sebi(rhp_pages=pages)
    go(api)
    assert not [r for r in api.seen if r.method == "POST"]
    api = Sebi(rhp_pages=pages)
    code, tr = go(api, workflow="backfill", since=date(2026, 1, 1))
    assert code == 0, tr
    posts = [r for r in api.seen if r.method == "POST"]
    assert [dict(httpx.QueryParams(r.content.decode()))["doDirect"] for r in posts] == ["1", "2"]
    assert all(r.headers.get("x-requested-with") == "XMLHttpRequest" for r in posts)
    assert "3 entries on 3 pages" in {c["name"]: c for c in tr[2]}["rhp_list"]["detail"]


@pytest.mark.db
def test_a_failed_rhp_list_warns_but_the_report_is_stored(s3, clean):
    api = Sebi(rhp_pages=["<html>down</html>"])
    code, tr = go(api)
    assert code == 0 and tr[0] == "success", tr
    rhp_list = {c["name"]: c for c in tr[2]}["rhp_list"]
    assert not rhp_list["passed"] and not rhp_list["blocking"]
    assert q("select count(*) from ipo.pipeline_row")[0][0] == 3


@pytest.mark.db
def test_due_skips_with_its_reason_until_the_ipo_schema_is_on_the_project(s3):
    class Elsewhere(IpoPipeline):
        def due(self, db, workflow, now=None):
            from ft.equity.guard import equity_due
            return equity_due(db, self.key, workflow, super(IpoPipeline, self).due(db, workflow, now),
                              requires="ipo.not_pushed")
    with psycopg.connect(JOB, autocommit=True) as c:
        d = Elsewhere().due(c, "weekly", NOW)
        assert not d.due and "not set up" in d.reason
        d = IpoPipeline().due(c, "weekly", NOW)
        assert not d.due and "waiting for its first recorded run" in d.reason
