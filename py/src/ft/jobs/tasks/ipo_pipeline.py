"""ipo.pipeline: SEBI's weekly processing status of draft offer documents, and its RHP list for prospectus links
(IPO-07; Spec 03 §5.1, §5.8; Data Audit 03 I19, I20, I24 and readings 4 and 5).

Weekly every 6 days, guarded by `equity_due(requires="ipo.issue")` like every task of module 3.

**The status PDF.** SEBI's listing of processing-status reports (`LIST_URL`, the route the audit kit's T6.4 used) names
the newest reports first. The task opens the detail page of up to `TRIES` of the newest and takes the first PDF that a
page links (`sebi_data/attachdocs` or `commondocs`). Every file is recognised by its content, never by its HTTP status:
the listing must give dated rows, the page a PDF link, and the PDF must start `%PDF` and read as the layout
`ft/ipo/pipeline.py` knows. Each row of the PDF becomes one `ipo.pipeline_row` keyed by the report's as-on date,
section and position, with the PDF's link and its raw file. Rows are written once: a second run over the same report
writes nothing, and a report re-issued under the same date keeps the stored copy (a warning says how many rows
differ). When a blocking check fails the load rolls back, so last week's copy stays, with its own date.

**The RHP list.** Data Audit 03 reading 4: an IPO page links NSE's prospectus where it answers, else the issue's entry
in SEBI's RHP list. `ipo.issues` (IPO-03) fills `prospectus_url` from NSE's detail record. This task fills only the
issues still without a link, with the SEBI entry's own page (source `sebi`), and never changes a link that is set.
An entry links an issue only when (decided by Claude, standing delegation, 24 Oct 2026; the alternative was fuzzy
name matching, which can link the wrong company's prospectus):
- its title, without "Limited", "Ltd", "RHP" and punctuation, equals the issue's company name read the same way;
- the issue opened from `OPEN_BEFORE` days before the entry's date to `OPEN_AFTER` days after it;
- it is the only stored issue that fits, and the issue fits no other entry (addenda and corrigenda are not entries).
Anything else is left unlinked and counted. A weekly run reads the list's first page (its newest 25 entries); a
backfill also reads the older pages, through the form post SEBI's own page uses, until one is older than `since`.
A failed RHP fetch is a warning: the pipeline rows don't depend on it.

Checks, B blocking, W warning (counts only: the run log is public and SEBI's rows are not republished there):
- (B) `found`: a listed report, its page's PDF link and a file that starts `%PDF`;
- (B) `layout`: the PDF reads as the known layout, with its as-on date. The reader enforces Spec 03 §5.8 (B):
  each section's numbers run 1, 2, 3 with no gap, and every row has a company, lead manager, type and received date;
- (B) `rows`: the same rules checked again over what is about to be written, and at least one row;
- (B) `as_on`: the report's date is not after the run's date in India;
- (W) `age`: the report is more than `STALE_DAYS` days old (SEBI says weekly);
- (W) `same_date`: a stored copy of the same date with rows that differ;
- (W) `rhp_list`, (W) `rhp_links`: what the RHP list gave and what it linked.
"""
from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from ft.equity.guard import equity_due
from ft.ipo.pipeline import LayoutError, Row, Status, parse_status
from ft.jobs.due import Due
from ft.jobs.fetch import FetchError
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register

SOURCE = "sebi"
IST = ZoneInfo("Asia/Kolkata")
BASE = "https://www.sebi.gov.in/"
LIST_URL = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=14&smid=8"
RHP_URL = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11"
RHP_PAGE_URL = "https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp"
RHP_SSID, RHP_SMID = 15, 11
HEADERS = {"Referer": BASE}
TRIES = 3                  # newest reports whose pages are opened, at most, to find the PDF
RHP_MAX_PAGES = 60         # 1,293 entries on 20 Oct 2026 at 25 a page: 52 pages
STALE_DAYS = 21
OPEN_BEFORE = 7            # an RHP is filed a few days before the issue opens
OPEN_AFTER = 45
SECTIONS = ("under_process", "clarification", "exchange_approval", "other_regulators", "abeyance", "observations")

# SEBI's title attribute on the RHP list holds a second link, with its own ">": the rest of the outer tag is read quote by
# quote, and the title ends at the line break or second link that precedes "Abridged Prospectus".
_ROW = re.compile(r"<td[^>]*>\s*([A-Z][a-z]{2} \d{1,2}, \d{4})\s*</td>\s*<td[^>]*>.*?<a[^>]+href=['\"]([^'\"]+)['\"]"
                  r"(?:\"[^\"]*\"|'[^']*'|[^'\">])*>(.*?)(?=<br\b|<a\b|</a>)", re.DOTALL | re.IGNORECASE)
_PDF = re.compile(r"(?:https?://www\.sebi\.gov\.in)?/sebi_data/(?:attachdocs|commondocs)/[^'\"\s<>?#]+?\.pdf", re.IGNORECASE)
_MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                    "dec"), start=1)}
_DROP_WORDS = {"limited", "ltd", "rhp", "the"}
_NOT_ENTRY = re.compile(r"addendum|corrigendum", re.IGNORECASE)


@dataclass(frozen=True)
class Entry:
    """One row of a SEBI listing page: its date, its detail page and its title as listed."""
    on: date
    url: str
    title: str


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def _listed_date(text: str) -> date | None:
    m = re.fullmatch(r"([A-Za-z]{3}) (\d{1,2}), (\d{4})", text.strip())
    if not m or m.group(1).lower() not in _MON:
        return None
    try:
        return date(int(m.group(3)), _MON[m.group(1).lower()], int(m.group(2)))
    except ValueError:
        return None


def entries(page: str) -> list[Entry]:
    """The dated rows of a SEBI listing page, in page order, each detail page once. A row without a real date or
    whose link isn't one of SEBI's filings pages is not an entry."""
    out, seen = [], set()
    for d, href, title in _ROW.findall(page or ""):
        url = urljoin(BASE, _html.unescape(href))
        on = _listed_date(d)
        if on is None or url in seen or not url.startswith(BASE + "filings/"):
            continue
        seen.add(url)
        out.append(Entry(on, url, _clean(title)))
    return out


def pdf_links(page: str) -> list[str]:
    """The PDFs a SEBI detail page links (its viewer's `?file=`), in page order, each once."""
    out: list[str] = []
    for m in _PDF.findall(page or ""):
        url = urljoin(BASE, m)
        if url.startswith("https://") and url not in out:
            out.append(url)
    return out


def name_key(name: str) -> str:
    """A company name for matching: lower case, '&' as 'and', no punctuation, without Limited, Ltd, RHP and The."""
    t = _html.unescape(name or "").lower().replace("&", " and ")
    words = re.sub(r"[^a-z0-9]+", " ", t).split()
    return " ".join(w for w in words if w not in _DROP_WORDS)


def rhp_form(page_no: int) -> dict[str, str]:
    """The form SEBI's listing page posts for page `page_no` (1-based) of the RHP list: doDirect is the page less
    one, nextValue 1 (the variant that gave 25 new rows a page in the audit kit's T6.2)."""
    return {"nextValue": "1", "next": "n", "search": "", "fromDate": "", "toDate": "", "fromYear": "", "toYear": "",
            "deptId": "-1", "sid": "3", "ssid": str(RHP_SSID), "smid": str(RHP_SMID), "ssidhidden": str(RHP_SSID),
            "intmid": "-1", "sText": "Filings", "ssText": "", "smText": "", "doDirect": str(page_no - 1)}


@dataclass(frozen=True)
class Issue:
    id: int
    company: str
    opened: date


def match_links(issues: list[Issue], rhp: list[Entry]) -> tuple[dict[int, str], int, int]:
    """Issue id -> the RHP entry's page, for the issues that exactly one entry fits and that fit no other issue.
    Returns (links, entries that fit more than one issue, issues that more than one entry fits)."""
    by_key: dict[str, list[Issue]] = {}
    for i in issues:
        by_key.setdefault(name_key(i.company), []).append(i)
    fits: dict[int, set[str]] = {}
    crowded = 0
    for e in rhp:
        if _NOT_ENTRY.search(e.title):
            continue
        cands = [i for i in by_key.get(name_key(e.title), [])
                 if e.on - timedelta(days=OPEN_BEFORE) <= i.opened <= e.on + timedelta(days=OPEN_AFTER)]
        if len(cands) > 1:
            crowded += 1
            continue
        if cands:
            fits.setdefault(cands[0].id, set()).add(e.url)
    links = {i: next(iter(urls)) for i, urls in fits.items() if len(urls) == 1}
    return links, crowded, sum(1 for urls in fits.values() if len(urls) > 1)


def row_problems(status: Status) -> list[str]:
    """Spec 03 §5.8 (B) over the rows about to be written: numbers 1, 2, 3 in each section with no gap, and every
    row with a company, lead manager, type and received date. Counts only (the log is public)."""
    problems = []
    if not status.rows:
        problems.append("no rows")
    for s in SECTIONS:
        got = [r.position for r in status.rows if r.section == s]
        if got != list(range(1, len(got) + 1)):
            problems.append(f"{s}: numbers don't run 1 to {len(got)}")
    missing = sum(1 for r in status.rows
                  if not (r.company.strip() and r.lead_manager.strip() and r.issue_type.strip() and r.received_on))
    if missing:
        problems.append(f"{missing} rows lack a company, lead manager, type or received date")
    unknown = sum(1 for r in status.rows if r.section not in SECTIONS)
    if unknown:
        problems.append(f"{unknown} rows in a section the table doesn't hold")
    return problems


@dataclass
class Fetched:
    now: datetime
    since: date | None
    pdf_url: str | None = None
    raw_file_id: int | None = None
    status: Status | None = None
    found: str = ""                     # what was missing, if the report wasn't found
    layout: str = ""                    # the reader's complaint, if it didn't read
    rhp: list[Entry] = field(default_factory=list)
    rhp_pages: int = 0
    rhp_error: str = ""
    # filled by the load, read by the checks
    written: int = 0
    differing: int = 0
    linked: int = 0
    unlinked: int = 0
    crowded: int = 0
    doubled: int = 0


def evaluate(f: Fetched, today: date) -> list[Check]:
    """The task's checks (pure: no database)."""
    out = [Check("found", not f.found, f.found or "the newest report's PDF")]
    if f.found:
        return out
    out.append(Check("layout", f.status is not None, f.layout or f"as on {f.status.as_on}, {len(f.status.rows)} rows"))
    if f.status is None:
        return out
    problems = row_problems(f.status)
    out.append(Check("rows", not problems, "; ".join(problems) or ", ".join(
        f"{s} {sum(1 for r in f.status.rows if r.section == s)}" for s in SECTIONS)))
    as_on = f.status.as_on
    out.append(Check("as_on", as_on <= today, f"as on {as_on}, run on {today}"))
    age = (today - as_on).days
    out.append(Check("age", age <= STALE_DAYS, f"{age} days old (warn past {STALE_DAYS})", blocking=False))
    out.append(Check("same_date", f.differing == 0,
                     f"{f.differing} rows differ from the stored copy of the same date (the stored copy is kept)"
                     if f.differing else f"{f.written} rows written", blocking=False))
    out.append(Check("rhp_list", not f.rhp_error and bool(f.rhp),
                     f.rhp_error or f"{len(f.rhp)} entries on {f.rhp_pages} pages", blocking=False))
    out.append(Check("rhp_links", True,
                     f"{f.linked} issues linked, {f.unlinked} still without a link, {f.crowded} entries fit more than "
                     f"one issue, {f.doubled} issues fit more than one entry", blocking=False))
    return out


def india_date(now: datetime) -> date:
    """The run's date in India, where SEBI dates its reports."""
    return now.astimezone(IST).date()


def last_text(r: Row) -> str | None:
    """The text stored with the last date. The reader gives a sentence only in observations; elsewhere the cell is a
    date, and the table holds no date without its text (`check (last_on is null or last_text is not null)`), so the
    date is written out the way these tables write it ("8 January 2026"). Decided by Claude (standing delegation,
    24 Oct 2026; IPO-07): the alternatives were a migration or a change to the reviewed reader."""
    if r.last_text is not None or r.last_on is None:
        return r.last_text
    return f"{r.last_on.day} {r.last_on:%B} {r.last_on.year}"


def _same(r: Row, stored: tuple) -> bool:
    return (r.company, r.lead_manager, r.issue_type, r.received_on, last_text(r), r.last_on) == stored


@register
class IpoPipeline(Task):
    key = "ipo.pipeline"
    source = SOURCE

    def due(self, db, workflow: str, now: datetime | None = None) -> Due:
        return equity_due(db, self.key, workflow, super().due(db, workflow, now), requires="ipo.issue")

    # ------------------------------------------------------------------ fetch (no transaction)
    def _page(self, ctx: Context, url: str) -> str:
        got = ctx.fetcher.get(url, source=SOURCE, headers=HEADERS, media_type="text/html", content_date=india_date(ctx.now))
        body = got.body if got.body is not None else ctx.fetcher.read(got.raw_file_id)
        return body.decode("utf-8", "replace")

    def fetch(self, ctx: Context) -> Fetched:
        f = Fetched(ctx.now, ctx.since if ctx.workflow == "backfill" else None)
        reports = sorted(entries(self._page(ctx, LIST_URL)), key=lambda e: e.on, reverse=True)
        if not reports:
            f.found = "the listing of processing-status reports gave no dated rows"
        else:
            for e in reports[:TRIES]:
                links = pdf_links(self._page(ctx, e.url))
                if links:
                    f.pdf_url = links[0]
                    break
            if f.pdf_url is None:
                f.found = f"none of the newest {min(TRIES, len(reports))} reports' pages links a PDF"
        if f.pdf_url:
            got = ctx.fetcher.get(f.pdf_url, source=SOURCE, headers=HEADERS, media_type="application/pdf",
                                  ext="pdf", content_date=india_date(ctx.now))
            body = got.body if got.body is not None else ctx.fetcher.read(got.raw_file_id)
            f.raw_file_id = got.raw_file_id
            if not body.startswith(b"%PDF"):
                f.found = "the report's link didn't give a PDF"
            else:
                try:
                    f.status = parse_status(body)
                except LayoutError as e:
                    f.layout = f"not the known layout: {e}"
                except Exception as e:  # noqa: BLE001 - a PDF the reader can't open is a layout failure too
                    f.layout = f"the PDF couldn't be read ({type(e).__name__})"
        self._fetch_rhp(ctx, f)
        return f

    def _fetch_rhp(self, ctx: Context, f: Fetched) -> None:
        try:
            seen = entries(self._page(ctx, RHP_URL))
            f.rhp, f.rhp_pages = list(seen), 1
            urls = {e.url for e in seen}
            while f.since and f.rhp and min(e.on for e in f.rhp) >= f.since and f.rhp_pages < RHP_MAX_PAGES:
                n = f.rhp_pages + 1
                got = ctx.fetcher.post(RHP_PAGE_URL, rhp_form(n), source=SOURCE, record_url=f"{RHP_URL}#page={n}",
                                       headers={**HEADERS, "X-Requested-With": "XMLHttpRequest"},
                                       media_type="text/html", content_date=india_date(ctx.now))
                body = got.body if got.body is not None else ctx.fetcher.read(got.raw_file_id)
                new = [e for e in entries(body.decode("utf-8", "replace")) if e.url not in urls]
                if not new:
                    f.rhp_error = f"page {n} of the RHP list gave no new entries"
                    break
                f.rhp += new
                urls |= {e.url for e in new}
                f.rhp_pages = n
        except FetchError as e:
            f.rhp_error = f"the RHP list didn't answer ({e.status or 'no status'})"

    # ------------------------------------------------------------------ load (one transaction)
    def load(self, tx, f: Fetched, task_run_id) -> int:
        if f.status is None or f.found or row_problems(f.status) or f.status.as_on > india_date(f.now):
            return 0                                     # the checks fail the run; nothing is written
        stored = {(s, p): tuple(rest) for s, p, *rest in tx.execute(
            """select section, position, company, lead_manager, issue_type, received_on, last_text, last_on
                 from ipo.pipeline_row where as_on = %s""", (f.status.as_on,)).fetchall()}
        if stored:                                       # written once: a re-issue under the same date keeps the first
            new = {(r.section, r.position): r for r in f.status.rows}
            f.differing = sum(1 for k in stored.keys() | new.keys()
                              if k not in stored or k not in new or not _same(new[k], stored[k]))
        else:
            for r in f.status.rows:
                tx.execute(
                    """insert into ipo.pipeline_row (as_on, section, position, company, lead_manager, issue_type,
                                                     received_on, last_text, last_on, pdf_url, raw_file_id)
                       values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (f.status.as_on, r.section, r.position, r.company, r.lead_manager, r.issue_type, r.received_on,
                     last_text(r), r.last_on, f.pdf_url, f.raw_file_id))
                f.written += 1
        return f.written + self._link(tx, f)

    def _link(self, tx, f: Fetched) -> int:
        if not f.rhp:
            return 0
        open_ = [Issue(*r) for r in tx.execute(
            "select id, company, opened from ipo.issue where prospectus_url is null").fetchall()]
        links, f.crowded, f.doubled = match_links(open_, f.rhp)
        for issue_id, url in links.items():
            tx.execute("""update ipo.issue set prospectus_url = %s, prospectus_source = 'sebi'
                           where id = %s and prospectus_url is null""", (url, issue_id))
        f.linked = len(links)
        f.unlinked = len(open_) - len(links)
        return f.linked

    def checks(self, tx, f: Fetched, task_run_id) -> list[Check]:
        return evaluate(f, india_date(f.now))
