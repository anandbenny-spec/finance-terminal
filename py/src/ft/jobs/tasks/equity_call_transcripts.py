"""equity.call_transcripts: earnings-call transcripts, the last two seasons and the history (Spec 02B §5.1, §5.2, §13.3,
§13.4; Plan 04b P1-P5).

Part 1 (2B-06) is discovery: the transcript filings and call intimations, found and classified. Part 2 (2B-07), at the
end of this file's `fetch` and `load`, takes those announcements and, per company, picks the newest season with a
transcript filing (and the season before it only if that call doesn't end `stored`; **a backfill takes every season in
its window**, Plan 04b P2), fetches each filing once, classifies
the PDF, follows a cover letter's links to the company's own PDF (or the curated table's), reads the text with each
physical page's code-point range, and writes the call: a `core.event` of type `earnings_call` and its
`equity.earnings_call` row (every processed call, whatever its status), the `call_transcript` and `call_cover_letter`
documents and the `equity.transcript_page` rows. Rows are unpublished: 2B-09 publishes them. The decisions are in
`ft/equity/calls/{pdfs,rows,pipeline}.py`; this class supplies the network and the database.

Discovery registers nothing: every reply is stored as a raw file (`ft/storage.py`, through the fetcher), and the
announcements live in those stored replies, so there is no table for them.

Per company the task asks NSE for `/api/corporate-announcements` over the window (backfill: `--since`, else
`history_from` in `config/equity/calls.yaml`, 1 Jan 2025, to the run's date; weekly: the latest stored dissemination time
minus 14 days to today), under the current symbol and any symbol the
company had in the window. BSE is the fallback (D10) when NSE fails for a company, or answers with no rows for a window
in which the company's results are filed. `ft/equity/calls/discovery.py` holds the logic (window splitting, the stop
after 10 companies in a row, the classification, seasons); this class supplies the network and the database.

Checks, B blocking, W warning:
- (B) `nse_answered`: NSE (or the BSE fallback) answered for all but two of the 50 companies, and the run wasn't stopped
  by ten failures in a row;
- (W) `refusals`: every 401, 403 and 429, counted;
- (W) `transcripts_found`: each company-season whose results are filed and at least 45 days old but has no transcript
  filing, named (2B-07 opens first pages for these);
- (W) `unmatched_isin`: transcript rows whose ISIN matches no universe company, counted and each one named (symbol
  asked / row symbol, ISIN as given, season, the exchange's id, subject to 80 characters; #264);
- (W) `joined_by_earlier_isin`: transcript rows joined on the symbol and the issuer part of an earlier ISIN, named
  (always passes; #264);
- (W) `discovery_summary`: transcripts and intimations per season (always passes);
- (W) `coverage_by_season` (Plan 04b P4): per season, the companies with a transcript filing and the calls stored,
  on_company_website, unreadable, held, with no call, and the share stored (always passes: history is reported, not stopped on;
  §13.3's 90% applies to the latest call only);
- (W) `raw_storage` (Plan 04b P5): the files and bytes this run stored, and the raw bucket's stored size against the stop
  in `config/equity/calls.yaml` (850 MB); fails when the bucket is over it or can't be read;
- (W) `storage_stop` (F3-02, #387): the hard stop for new files (`raw_storage_hold_mb`, 900 MB). The bucket is listed once
  before the first fetch (`ft.storage.StorageStop`) and each PDF kept is added. At or over the stop, or when the bucket
  can't be listed, a company is held before anything of it is fetched: discovery is still recorded, but no transcript, cover
  letter or company PDF is fetched or stored and no call row is written, so a later run the stop allows builds the call as
  usual. The check fails (counts and sizes only), an **error** alert `storage_stop:<task>` opens and the run log carries an
  `::error` annotation, "storage stop reached"; the task still succeeds, like the other held states, so what discovery
  recorded and the calls stored before the stop are kept. `storage_held` (always passes) names each held company-season;
- (W) `files_not_kept` (#287; always passes): the PDFs this run read and did not store, with their size, and the URLs recorded on
  earlier runs that were not fetched. **A PDF is stored only if a document is made from it** (a transcript or a call's cover
  letter; an image-only file too, as before): a first-page candidate that is not a transcript, a notice named a transcript that
  reads as something else, a company link to an annual report. Its URL is recorded as an `ops.http_cache` row with no raw file
  (`Fetcher.declined`), so the next run does not fetch it. To look at a recorded URL again, delete its `ops.http_cache` row;
- (W) `stored_calls_differ` (#285): a stored call the rules would now build on another filing, named and left as it is;
  `late_calls`: every call filed in a season other than its quarter's, with its company, quarter, season and filed
  date; `general_meetings`: every filing set aside as an annual or extraordinary general meeting; `stored_revised`: a late
  filing that revises a call already in the database (named, not re-registered); `other_meetings`: each later filing that is
  another meeting, with the reason (no quarter, quarter conflict, a different call, the quarter already has a call, a
  general meeting, a subsidiary's call); `subsidiary_calls` (#490): every filing set aside as a curated subsidiary's own call
  (Hindalco filing Novelis's, say), and `subsidiary_calls_unpublished` when a stored call built on one was set aside.

**A call is chosen by fiscal quarter** (#285; `ft/equity/calls/pipeline.py`): a general meeting is never a call; a filing
held `no_quarter` or `quarter_conflict` never takes a slot; a late call becomes its quarter's call if the company has none.
A weekly or refresh run is given the database's calls by quarter for that rule, and the company's newest call by quarter
(`rows.newest_quarter`, never by season). In `load`, a stored call whose filing this run set aside as a general meeting is
**unpublished, not deleted** (event and transcript document `is_published = false`, `status_reason = 'general_meeting'`, quarter
fields null as for a held call); a held row (`no_quarter`, `quarter_conflict`) or a row set aside as a general meeting is
replaced by a call whose quarter is decided at the same slug (Anand, 5 Nov 2026: the real call takes the row, nothing is
deleted or renamed; the replaced filing's documents become another meeting's). A row the rules set aside by mistake is
restored the same way when its own filing is decided again as a call. A slug is a named clash (`call_clashes`) only when
the quarter already has a call.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta

from ft.engines.document.job import (
    DocumentFields,
    DocumentJob,
    Harvest,
    Stored,
    insert_document,
    latest_stored,
)
from ft.equity import filings as fl
from ft.equity.calls import discovery as dc
from ft.equity.calls import pdfs, rows
from ft.equity.calls import pipeline as pl
from ft.equity.guard import equity_due
from ft.jobs.due import Due
from ft.jobs.fetch import COMPANY_WEB, FetchError
from ft.jobs.runner import Alert, Check, Context
from ft.jobs.tasks import register
from ft.storage import StorageStop

SHOWN = 12
ROWS_SHOWN = 60                                  # filing rows named in a check (#264)
NO_TRANSCRIPT_AFTER = timedelta(days=45)         # §5.1: results filed and at least 45 days old
NSE_HEADERS = {"Referer": dc.NSE_REFERER, "Accept": "application/json, text/plain, */*"}
BSE_HEADERS = {"Origin": "https://www.bseindia.com", "Referer": "https://www.bseindia.com/",
               "Accept": "application/json, text/plain, */*"}
SET_ASIDE = ("general_meeting", "subsidiary_call")    # set aside before any quarter is decided (#285, #490)
ALLOWED_FAILURES = 2                             # of the 50 (§5.1: at least 48 answered)


def _names(items: list[str]) -> str:
    return "; ".join(items[:SHOWN]) + (f"; and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def _rows(items: list[str]) -> str:
    """Filing rows named one by one (#264: every unmatched row is named, so none is lost silently); a long list is cut."""
    return "; ".join(items[:ROWS_SHOWN]) + (f"; and {len(items) - ROWS_SHOWN} more" if len(items) > ROWS_SHOWN else "")


def _row_name(a, company=None) -> str:
    """One filing row by its identifiers: the symbol asked / the row's symbol, the ISIN as given, season and the exchange's
    own id, then the subject cut to 80 characters (a filing's subject, never transcript text)."""
    who = f"{company.slug} " if company is not None else ""
    now = f" (universe: {company.isin})" if company is not None and company.isin else ""
    return (f"{who}{a.queried or '-'}/{a.symbol or '-'} ISIN {a.isin or 'none'}{now} {a.season} seq {a.filing_key}: "
            f"{a.subject[:80]}")


@register
class EquityCallTranscripts(DocumentJob):
    key = "equity.call_transcripts"
    source = "nse"
    doc_type = "call_transcript"

    def __init__(self):
        super().__init__()
        self.announcements: list[dc.Announcement] = []       # classified transcripts and intimations (and the rest)
        self.result: dict = {}
        self.plans: list[pl.CallPlan] = []                    # the calls to write (part 2)
        self.report = pl.Report()
        self.storage_host = ""
        self.storage = None                                   # the object store, for the raw_storage check
        self.stop: StorageStop | None = None                  # F3-02 (#387): may this run store a new file now?
        self.stop_reached = False                             # a company was held by it
        self.held_companies = 0
        self.checked_companies = 0
        self.cfg: dc.CallsConfig | None = None
        self.conflicts: list[str] = []
        self.demoted: list[int] = []                          # events unpublished as general meetings by this run (#285)
        self.demoted_subsidiary: list[int] = []               # events unpublished as a subsidiary's call by this run (#490)
        self.differs: list[str] = []                          # stored calls the rules would now build on another filing (left as stored)

    def due(self, db, workflow: str, now=None) -> Due:
        return equity_due(db, self.key, workflow, super().due(db, workflow, now), requires="equity.company")

    # ------------------------------------------------------------------ the database
    @staticmethod
    def companies(db, start: date) -> list[dc.Company]:
        rows = db.execute(
            """select c.entity_id, e.slug, c.nse_symbol, c.isin, c.bse_code, c.listed_on
                 from equity.company c join core.entity e on e.id = c.entity_id
                where c.nse_symbol is not null and e.market = 'IN' order by e.slug""").fetchall()
        ids = [r[0] for r in rows]
        sym: dict[int, set[str]] = {i: set() for i in ids}
        isn: dict[int, set[str]] = {i: set() for i in ids}
        for entity_id, scheme, value, upper in db.execute(
                """select entity_id, scheme, value, upper(valid) from core.entity_identifier
                    where entity_id = any(%s) and scheme in ('nse_symbol','isin')""", (ids,)).fetchall():
            if scheme == "isin":
                isn[entity_id].add(value)
            elif upper is None or upper >= start:          # a symbol held at some time in the window
                sym[entity_id].add(value)
        return [dc.Company(i, slug, s, isin, bse, listed, frozenset(sym[i]), frozenset(isn[i]))
                for i, slug, s, isin, bse, listed in rows]

    @staticmethod
    def results_filed(db, entity_id: int) -> list[datetime]:
        return [r[0] for r in db.execute(
            "select occurs_at from core.event where event_type = 'results_filing' and entity_id = %s "
            "and status <> 'superseded' and occurs_at is not null", (entity_id,)).fetchall()]

    # ------------------------------------------------------------------ the network
    def _warm(self, ctx: Context) -> None:
        try:
            ctx.fetcher.http.get(fl.HOME, record_url=fl.HOME, stats=ctx.fetcher.counts)
        except FetchError:
            pass

    def _get_json(self, ctx: Context, url: str, source: str, params: dict, headers: dict, warm: bool) -> dc.Answer:
        """One request, its reply stored as a raw file before it is read. A 401/403 from NSE is retried once after the
        homepage is visited again for its cookies; any other failure is the answer."""
        f = ctx.fetcher
        for attempt in (1, 2):
            try:
                got = f.get(url, source=source, params=params, headers=headers, conditional=False,
                            media_type="application/json", ext="json")
                body = got.body if got.body is not None else f.read(got.raw_file_id)
                return dc.Answer(200, json.loads(body))
            except FetchError as e:
                if warm and attempt == 1 and e.status in (401, 403):
                    self._warm(ctx)
                    continue
                return dc.Answer(e.status if e.status is not None else "network error")
            except ValueError:
                return dc.Answer("not JSON")
        return dc.Answer("failed")                                       # pragma: no cover

    def _nse(self, ctx: Context):
        def fetch(symbol: str, start: date, end: date) -> dc.Answer:
            return self._get_json(ctx, fl.API + dc.NSE_ANN_PATH, "nse",
                                  {"index": "equities", "symbol": symbol, "from_date": start.strftime("%d-%m-%Y"),
                                   "to_date": end.strftime("%d-%m-%Y")}, NSE_HEADERS, warm=True)
        return fetch

    def _bse(self, ctx: Context):
        def fetch(scrip: str, start: date, end: date, subcategory: str, page: int) -> dc.Answer:
            return self._get_json(ctx, dc.BSE_ANN_URL, "bse",
                                  {"pageno": str(page), "strCat": dc.BSE_CATEGORY, "strPrevDate": start.strftime("%Y%m%d"),
                                   "strScrip": scrip, "strSearch": "P", "strToDate": end.strftime("%Y%m%d"),
                                   "strType": "C", "subcategory": subcategory}, BSE_HEADERS, warm=False)
        return fetch

    # ------------------------------------------------------------------ discovery
    def discover(self, ctx: Context):
        db = ctx.fetcher.db
        today = ctx.now.astimezone(dc.INDIA).date()
        latest = db.execute("select max(published_at) from core.document where doc_type = %s", (self.doc_type,)).fetchone()[0]
        self.cfg = dc.load_calls_config()
        start = dc.window_start(ctx.since, latest, backfill=ctx.workflow == "backfill", history_from=self.cfg.history_from)
        end = min(ctx.until or today, today)
        companies = self.companies(db, start)
        index = dc.CompanyIndex(companies)
        notes: dict = {"window": (start, end), "today": today, "results": [], "stopped": None, "unreadable": 0,
                       "companies": companies}
        self._warm(ctx)
        nse, bse, guard = self._nse(ctx), self._bse(ctx), dc.RunGuard()
        found: list[dc.Announcement] = []
        for co in companies:
            res = dc.CompanyResult(co)
            rows: list[tuple[str, dict]] = []                       # (the symbol asked, the row)
            symbols = [co.symbol] + sorted(co.symbols - {co.symbol})
            ok = True
            for sym in symbols:
                got, logs, sym_ok, refused = dc.nse_symbol(nse, sym, start, end)
                rows += [(sym, r) for r in got]
                res.windows += logs
                res.refused += refused
                ok &= sym_ok
                if not sym_ok:
                    res.errors.append(f"NSE {sym}: " + ", ".join(sorted({str(x.status) for x in logs if not x.answered})))
            res.nse_answered, res.nse_rows = ok, len(rows)
            for sym, r in rows:
                a = dc.norm_nse(r)
                if a is None:
                    notes["unreadable"] += 1
                    continue
                res.announcements.append(self._join(replace(a, queried=sym), index))
            filed = self.results_filed(db, co.entity_id)
            if co.bse_code and (not ok or (not rows and dc.results_filed_in((start, end), filed))):
                res.bse_used = True
                brows, bok, problems = dc.bse_company(bse, co.bse_code, start, end)
                res.bse_answered = bok
                res.errors += [f"BSE {p}" for p in problems]
                for r in brows:
                    a = dc.norm_bse(r)
                    if a is None:
                        notes["unreadable"] += 1
                    else:
                        res.announcements.append(self._join(a, index, co))
            res.announcements = dc.dedupe(res.announcements)
            found += res.announcements
            notes["results"].append(res)
            try:
                guard.record(res.nse_answered)
            except dc.NseStopped as e:
                notes["stopped"] = str(e)
                break
        self.announcements = sorted(dc.dedupe(found), key=lambda a: (a.entity_id or 0, a.disseminated, a.filing_key))
        return [], notes                                  # nothing to fetch here: 2B-07 fetches the transcripts

    @staticmethod
    def _join(a: dc.Announcement, index: dc.CompanyIndex, asked: dc.Company | None = None) -> dc.Announcement:
        if asked and a.exchange == "BSE":
            return replace(a, entity_id=asked.entity_id, joined_by="asked")
        c, how = index.match(a)
        return replace(a, entity_id=c.entity_id if c else None, joined_by=how)


    # ================================================================== part 2 (2B-07): fetch, text, the call rows
    def fetch(self, ctx: Context) -> Harvest:
        try:
            self.storage = ctx.fetcher.storage()
            self.storage_host = self.storage._s3.meta.endpoint_url or ""
        except Exception:                                      # noqa: BLE001 - only the storage checks and the stop use it
            self.storage, self.storage_host = None, ""
        # F3-02 (#387): the bucket is listed once, before the first fetch; each PDF kept is added as it is stored.
        levels = dc.load_calls_config()
        self.stop = StorageStop(self.storage, levels.raw_storage_hold_mb, levels.r2_raw_storage_hold_mb)
        self.stop_reached, self.held_companies, self.checked_companies = False, 0, 0
        h = super().fetch(ctx)                                # part 1: discovery (recorded whatever the stop says)
        self.report, self.plans, self.conflicts, self.demoted, self.differs = pl.Report(), [], [], [], []
        db = ctx.fetcher.db
        names = dict(db.execute("select id, name from core.entity where kind = 'company' and market = 'IN'").fetchall())
        by_entity: dict[int, str] = {}                         # the quarter of each company's newest call (weekly runs, #285)
        stored: dict[int, dict[str, pl.StoredCall]] = {}       # the calls in the database by quarter (not a backfill)
        if ctx.workflow != "backfill":
            newest, stored = self.stored_calls(ctx)
            if ctx.workflow == "weekly":
                by_entity = newest
        curated = pl.load_curated()
        run = pl.Run(self._getter(ctx), curated, self.report, keeper=self._keeper(ctx), decliner=self._decliner(ctx),
                     releaser=self._releaser(ctx))
        for co in h.notes["companies"]:
            ref = pl.CompanyRef(co.entity_id, co.slug, names.get(co.entity_id, co.slug), co.symbol)
            self.checked_companies += 1
            if not self.stop.allows():                         # #387: nothing fetched or stored for this company
                self.stop_reached = True
                self.held_companies += 1
                self.report.storage_held += pl.held_by_storage(ref, self.announcements, weekly=ctx.workflow == "weekly",
                                                               newest_call=by_entity.get(co.entity_id),
                                                               history=ctx.workflow == "backfill")
                continue
            self.plans += pl.process_company(run, ref, self.announcements, self.results_events(db, co.entity_id),
                                             weekly=ctx.workflow == "weekly", newest_call=by_entity.get(co.entity_id),
                                             history=ctx.workflow == "backfill", first_pages_from=self.cfg.first_pages_from,
                                             stored=stored.get(co.entity_id))
        if self.stop_reached:                                 # the run's annotation: counts and sizes only
            print(f"::error title=storage stop::{self.key}: storage stop reached: {self.stop.describe()}; {self._held_line()}")
        return h

    @staticmethod
    def results_events(db, entity_id: int) -> list[rows.ResultsEvent]:
        """The company's results announcements with their period ends (equity.filing holds the period): one per period, the
        current version, with the time the period's results were first filed, superseded re-filings included (#285 rule 2)."""
        versions = [(r[0], r[1], r[2], r[3] == "superseded") for r in db.execute(
            """select e.id, e.occurs_at, max(f.period_end), e.status from core.event e join equity.filing f on f.event_id = e.id
                where e.event_type = 'results_filing' and e.entity_id = %s
                  and e.occurs_at is not null group by e.id, e.occurs_at, e.status""", (entity_id,)).fetchall()]
        return rows.with_first_filings(v for v in versions if v[2] is not None)

    def stored_calls(self, ctx: Context) -> tuple[dict[int, str], dict[int, dict[str, pl.StoredCall]]]:
        """The calls already in the database: each company's newest quarter (a weekly run's cut-off, by quarter and never
        by the season it was filed in) and its stored calls by quarter (a weekly or refresh run's late-call rule, #285)."""
        db = ctx.fetcher.db
        found = db.execute(
            """select c.entity_id, c.fiscal_label, c.season_key, c.call_date, e.status, c.status_reason, c.transcript_document_id
                 from equity.earnings_call c join core.event e on e.id = c.event_id""").fetchall()
        newest: dict[int, str] = {}
        by_entity: dict[int, list[tuple[str | None, str]]] = {}
        stored: dict[int, dict[str, pl.StoredCall]] = {}
        for entity_id, label, key, call_date, status, reason, doc_id in found:
            by_entity.setdefault(entity_id, []).append((label, key))
            if label and status == "stored" and reason is None:
                stored.setdefault(entity_id, {})[label] = pl.StoredCall(label, call_date, self._stored_text(ctx, doc_id))
        for entity_id, calls in by_entity.items():
            newest[entity_id] = rows.newest_quarter(calls)
        return newest, stored

    @staticmethod
    def _stored_text(ctx: Context, document_id: int | None):
        """A function returning a stored call's transcript text, read from its raw file once and only when asked."""
        cache: list = []

        def text() -> str | None:
            if not cache:
                got = None
                if document_id is not None:
                    row = ctx.fetcher.db.execute("select raw_file_id from core.document where id = %s", (document_id,)).fetchone()
                    if row and row[0] is not None:
                        info = pdfs.read_pdf(ctx.fetcher.read(row[0]))
                        got = pdfs.call_text(info).extracted.text if pdfs.classify_pdf(info) == "full" else None
                cache.append(got)
            return cache[0]
        return text

    @staticmethod
    def _source_of(url: str, kind: str) -> str:
        return "company_web" if kind == "company" else ("bse" if "bseindia.com" in url else "nse")

    def _getter(self, ctx: Context):
        """The pipeline's fetch function. A PDF comes back **unstored** (#287): the pipeline reads it, and stores it only if it is
        a transcript or a cover letter (`_keeper`); a file it reads and rejects is recorded, not stored (`_decliner`), and a URL
        recorded on an earlier run is not fetched at all (a `declined` File). Before #287 every body was stored before anything
        read it, so every rejected first-page candidate and company link stayed in the bucket with no document.
        A body that isn't a PDF (a cover letter's link that leads to a web page, an error page) is neither stored nor recorded:
        nothing reads it (D12: web pages are never scraped), and such pages differ on every request, so storing them added a
        raw file to every re-run (#173). The attempt is still named ("host web page") in the unresolved line. A company host
        that refuses (401, 403, 406 or a network error) gets one retry with Chrome's TLS fingerprint; every failure on a company
        host is logged with its error class (D14)."""
        report = self.report

        def get(url: str, kind: str) -> pl.File | None:
            company = kind == "company"
            source = self._source_of(url, kind)
            if ctx.fetcher.declined(url, source=source):
                return pl.File(url, b"", b"", None, declined=True)
            for chrome in ((False, True) if company else (False,)):
                try:
                    got = ctx.fetcher.get(url, source=source, allow=(404,), chrome=chrome,
                                          extra_sites=(COMPANY_WEB,) if company else (),
                                          keep=pdfs.is_pdf_bytes, defer=True)
                except FetchError as e:
                    if company and not chrome and (e.status in (None, 401, 403, 406)):
                        continue
                    if company:
                        report.host_failures.append((pdfs.host_of(url), f"HTTP {e.status}" if e.status else _error_class(str(e))))
                    return None
                if got.raw_file_id is None and got.body is None:       # 404 (a declined page has its body, and no file)
                    if company:
                        report.host_failures.append((pdfs.host_of(url), f"HTTP {got.status}"))
                    return None
                body = got.body if got.body is not None else ctx.fetcher.read(got.raw_file_id)
                return pl.File(url, body, got.sha256 or b"", got.raw_file_id)
            return None
        return get

    def _keeper(self, ctx: Context):
        """Store a deferred PDF the pipeline is making a document from (the fetcher's `keep`), and count it against the storage
        stop (#387; a PDF is stored as it is, so its stored size is its size). Every kept file counts, even one whose bytes the
        bucket already held: the count can only run early, never late."""
        stop = self.stop

        def keep(f: pl.File) -> pl.File:
            got = ctx.fetcher.keep(f.url)
            if stop is not None:
                stop.add(len(f.body))
            return pl.File(f.url, f.body, got.sha256 or f.sha256, got.raw_file_id)
        return keep

    @staticmethod
    def _decliner(ctx: Context):
        """Record that a PDF was read and is not a transcript or a cover letter: its URL, not its bytes (the fetcher's `decline`)."""
        return lambda f: ctx.fetcher.decline(f.url)

    @staticmethod
    def _releaser(ctx: Context):
        """Forget a deferred body nobody settled (a first-page candidate that passed, in a season this run did not build)."""
        return lambda f: ctx.fetcher.release(f.url)

    # ------------------------------------------------------------------ load
    def load(self, tx, h: Harvest, task_run_id: int) -> int:
        self.outcome = {"skipped": 0, "added": [], "versions": [], "source_id": None}
        sources = {k: i for k, i in tx.execute("select key, id from core.source where key in ('nse','bse','company_web')").fetchall()}
        n = self._demote_general_meetings(tx)
        for plan in self.plans:
            n += self._write(tx, plan, sources)
        return n

    def _demote_general_meetings(self, tx) -> int:
        """A stored call built on a filing this run set aside as a general meeting is unpublished, not deleted (#285): its
        event and its documents `is_published = false`, `status_reason = 'general_meeting'`, and the quarter it was given
        removed (as for a held call: it was never a quarter's call). A filing set aside as a subsidiary's call is treated the
        same way, with `status_reason = 'subsidiary_call'` (#490). Done before the plans are written, so a slug it held is
        seen as held by this row. Returns the rows changed."""
        n = 0
        for reason, filings, demoted in (("general_meeting", self.report.gm_filings, self.demoted),
                                         ("subsidiary_call", self.report.sub_filings, self.demoted_subsidiary)):
            for entity_id, exchange, filing_key in filings:
                for event_id, transcript_id, cover_id in tx.execute(
                        """update equity.earnings_call set status_reason = %s, fiscal_label = null, period_end = null,
                                  quarter_source = null, results_event_id = null
                            where entity_id = %s and exchange = %s and filing_key = %s
                              and status_reason is distinct from %s
                            returning event_id, transcript_document_id, cover_letter_document_id""",
                        (reason, entity_id, exchange, filing_key, reason)).fetchall():
                    tx.execute("update core.event set is_published = false, updated_at = now() where id = %s", (event_id,))
                    tx.execute("update core.document set is_published = false where id = any(%s)",
                               ([i for i in (transcript_id, cover_id) if i is not None],))
                    n += 1
                    demoted.append(event_id)
        return n

    def _doc(self, tx, d: pl.Doc, plan: pl.CallPlan, sources: dict, event_id: int | None, *, previous: Stored | None = None,
             key: str | None = None) -> tuple[int, bool]:
        """Register a document (or find it, stored with the same bytes). Returns (document id, newly written)."""
        source_id = sources[d.source]
        key = key or d.external_key
        prev = previous if previous is not None else latest_stored(tx, source_id, key)
        if previous is None and prev is not None and prev.sha256 == d.file.sha256:
            return prev.document_id, False
        reg = insert_document(tx, DocumentFields(d.doc_type, plan.company.entity_id, source_id, key, d.source_url, d.title,
                                                 d.file.raw_file_id, d.published_at, event_id), prev)
        if d.text is not None:                                 # the text is in the raw file; the document holds its hash
            ex = d.text.extracted
            tx.execute("""update core.document set extractor_version = %s, char_count = %s, text_sha256 = %s, extracted_at = now()
                           where id = %s""", (ex.extractor_version, ex.char_count, ex.sha256, reg.document_id))
            for sp in d.text.page_rows:
                tx.execute("""insert into equity.transcript_page (document_id, pdf_page, char_start, char_end)
                              values (%s,%s,%s,%s)""", (reg.document_id, sp.pdf_page, sp.char_start, sp.char_end))
        (self.outcome["versions"] if reg.new_version else self.outcome["added"]).append((key, reg))
        return reg.document_id, True

    def _write(self, tx, plan: pl.CallPlan, sources: dict) -> int:
        co, q, a = plan.company, plan.quarter, plan.filing
        label = q.label
        slug = f"{co.slug}-call-{rows.season_key(label or plan.season)}"
        existing = tx.execute(
            """select e.id, e.status, c.status_reason, c.transcript_document_id, c.cover_letter_document_id, c.filing_key
                 from core.event e left join equity.earnings_call c on c.event_id = e.id
                where e.event_type = 'earnings_call' and e.slug = %s""", (slug,)).fetchone()
        if existing and existing[2] in SET_ASIDE and not (label and plan.status_reason is None):
            self.outcome["skipped"] += 1                       # a set-aside row stays unless a decided call takes it (below)
            return 0
        # A call is replaced by a better outcome for its slug: a stored transcript for one that had none (as before), or a
        # call whose quarter is decided for a held row (no_quarter, quarter_conflict) or a row set aside as a general meeting,
        # which only squat on the slug (#285; Anand, 5 Nov 2026: the real call takes the row, nothing is deleted or renamed).
        # The row's own filing decided again (a rule change set it aside by mistake) is restored the same way.
        replaces = existing and ((existing[1] != "stored" and plan.status == "stored")
                                 or (existing[2] in ("no_quarter", "quarter_conflict", *SET_ASIDE)
                                     and plan.status_reason is None))
        if existing and not replaces:
            if existing[2] is None and plan.status_reason is None and existing[5] not in (None, a.filing_key):
                self.differs.append(f"{slug} (stored from filing {existing[5]}; the rules now pick {a.exchange} {a.filing_key})")
            self.outcome["skipped"] += 1                       # the call is stored: a re-run writes nothing
            return 0
        if label and (clash := tx.execute("select event_id from equity.earnings_call where entity_id = %s and fiscal_label = %s",
                                          (co.entity_id, label)).fetchone()) and (not existing or clash[0] != existing[0]):
            self.conflicts.append(f"{co.slug} {label}: already a call for this quarter")
            return 0
        filed_day = rows.india_date(a.disseminated)
        title = f"{co.name} earnings call, {label or plan.season}"
        wrote = 0
        if existing:
            event_id = existing[0]
            tx.execute("""update core.event set status = %s, title = %s, starts_on = %s, source_id = %s, source_url = %s,
                                  updated_at = now() where id = %s""",
                       (plan.status, title, plan.call_date or filed_day, sources[a.exchange.lower()], a.url, event_id))
        else:
            event_id = tx.execute(
                """insert into core.event (event_type, entity_id, slug, title, starts_on, occurs_at, status, source_id, source_url,
                                           is_published)
                   values ('earnings_call', %s, %s, %s, %s, null, %s, %s, %s, false) returning id""",
                (co.entity_id, slug, title, plan.call_date or filed_day, plan.status, sources[a.exchange.lower()], a.url)
            ).fetchone()[0]
            wrote += 1
        cover_id = None
        if plan.cover is not None:
            cover_id, new = self._doc(tx, plan.cover, plan, sources, event_id)
            wrote += new
        transcript_id = None
        if plan.transcript is not None:
            transcript_id, new = self._doc(tx, plan.transcript, plan, sources, event_id)
            wrote += new
        fields = (label, q.period_end, q.results_event_id, q.source, plan.call_date, plan.call_date_source, plan.route,
                  transcript_id, cover_id, plan.company_url or None, plan.transcript.words if plan.transcript else None,
                  plan.status_reason)
        if existing:                                           # the filing is the plan's: a better one may replace the first (#285)
            tx.execute("""update equity.earnings_call set fiscal_label = %s, period_end = %s, results_event_id = %s,
                             quarter_source = %s, call_date = %s, call_date_source = %s, route = %s,
                             transcript_document_id = %s, cover_letter_document_id = %s, company_url = %s, words = %s,
                             status_reason = %s, season_key = %s, filed_at = %s, exchange = %s, filing_url = %s, filing_key = %s,
                             parser_version = %s where event_id = %s""",
                       (*fields, rows.season_key(plan.season), a.disseminated, a.exchange, a.url, a.filing_key, pdfs.PARSER_VERSION,
                        event_id))
            old = [i for i in existing[3:5] if i is not None and i not in (transcript_id, cover_id)]
            if old:                                            # a replaced held or set-aside filing's documents become another meeting's
                tx.execute("update core.document set event_id = null where id = any(%s) and event_id = %s", (old, event_id))
        else:
            tx.execute(
                """insert into equity.earnings_call (event_id, entity_id, season_key, filed_at, exchange, filing_url, filing_key,
                                                     parser_version, fiscal_label, period_end, results_event_id, quarter_source,
                                                     call_date, call_date_source, route, transcript_document_id,
                                                     cover_letter_document_id, company_url, words, status_reason)
                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (event_id, co.entity_id, rows.season_key(plan.season), a.disseminated, a.exchange, a.url, a.filing_key,
                 pdfs.PARSER_VERSION, *fields))
            wrote += 1
        for x in plan.extras:                                  # later filings of the season: registered, not analysed
            if x.kind == "revised" and transcript_id is not None:
                first = Stored(transcript_id, 1, plan.transcript.file.sha256)
                _, new = self._doc(tx, x.doc, plan, sources, event_id, previous=_latest(tx, transcript_id, first),
                                   key=plan.transcript.external_key)
            else:
                _, new = self._doc(tx, x.doc, plan, sources, None)
            wrote += new
        return wrote

    # ------------------------------------------------------------------ checks and alerts
    def document_checks(self, tx, h: Harvest, task_run_id: int) -> list[Check]:
        out = self._discovery_checks(tx, h, task_run_id)
        rep = self.report
        docs = [(p, p.transcript) for p in self.plans if p.transcript] + [(p, x.doc) for p in self.plans for x in p.extras]
        bad = [f"{p.company.slug} {p.season}" for p, d in docs
               if pdfs.classify_pdf(d.info) != "full" or d.text is None or len(d.text.extracted.sha256) != 32]
        out.append(Check("transcripts_full", not bad, ("not full transcripts: " + _names(bad)) if bad
                         else f"{len(docs)} registered transcripts passed the full test and have their text hash"))
        host = pdfs.host_of(self.storage_host)
        own = [f"{p.company.slug} {p.season}" for p, d in docs
               if host and pdfs.host_of(d.source_url) == host or not d.source_url.startswith(("http://", "https://"))]
        out.append(Check("no_link_to_our_copy", not own, ("source_url points at the storage host: " + _names(own)) if own
                         else "no registered source_url points at the storage host"))
        for name, items, what in (
                ("unresolved_letters", rep.unresolved, "cover letters with no company PDF found (company, quarter, hosts and statuses)"),
                ("curated_rows", rep.curated_failed, "curated rows that failed the full, company and quarter tests"),
                ("quarter_conflicts", rep.quarter_conflicts, "calls held on a quarter conflict"),
                ("held_calls", rep.held, "calls held with no quarter"),
                ("page_maps", rep.page_map_failed, "documents whose page map failed (no page rows written)"),
                ("files_served", rep.not_served, "transcript filings whose file couldn't be fetched"),
                ("not_transcripts", rep.not_a_transcript, "filings classified a transcript that read as something else"),
                ("other_meetings", rep.other_meetings, "later filings that are not the call, with the reason (registered, not analysed)"),
                ("late_calls", rep.late_calls, "calls filed in a season other than their quarter's (company, quarter, season, filed date)"),
                ("general_meetings", rep.general_meetings, "filings set aside as an annual or extraordinary general meeting (never calls)"),
                ("subsidiary_calls", rep.subsidiary_calls, "filings set aside as a subsidiary's own call (never the company's call)"),
                ("stored_revised", rep.stored_revised, "late filings that revise a call already stored (named, not re-registered)"),
                ("stored_calls_differ", self.differs, "stored calls the rules would now build on another filing (left as stored, never rewritten)")):
            out.append(Check(name, not items, f"{what}: {_names(items)}" if items else f"none of the {what}", blocking=False))
        fails = Counter(rep.host_failures)
        lines = [f"{host} {err} x{n}" for (host, err), n in sorted(fails.items())]
        out.append(Check("company_hosts", not lines, ("failures on company hosts: " + _names(lines)) if lines
                         else "no failure on a company host", blocking=False))
        out.append(Check("files_not_kept", True,
                         f"{rep.not_kept} PDFs read and not stored ({rep.not_kept_bytes / pl.MB:.1f} MB at source size), their URLs "
                         f"recorded; {rep.already_declined} URLs recorded on earlier runs were not fetched", blocking=False))
        if self.conflicts:
            out.append(Check("call_clashes", False, "; ".join(self.conflicts[:SHOWN]), blocking=False))
        if self.demoted:
            out.append(Check("general_meeting_calls_unpublished", True,
                             f"{len(self.demoted)} stored calls built on a general meeting were unpublished (not deleted)",
                             blocking=False))
        if self.demoted_subsidiary:
            out.append(Check("subsidiary_calls_unpublished", True,
                             f"{len(self.demoted_subsidiary)} stored calls built on a subsidiary's call were unpublished (not deleted)",
                             blocking=False))
        stored = sum(p.status == "stored" for p in self.plans)
        by_status = Counter(p.status for p in self.plans)
        revised = sum(1 for p in self.plans for x in p.extras if x.kind == "revised")
        out.append(Check("calls_written", True,
                         f"{len(self.plans)} calls ({stored} stored; " + ", ".join(f"{n} {s}" for s, n in sorted(by_status.items()))
                         + f"); {revised} revised versions; first pages opened for {rep.first_pages} filings", blocking=False))
        out.append(Check("coverage_by_season", True,
                         pl.format_coverage(pl.coverage_by_season(self.announcements, self.plans)), blocking=False))
        out.append(self._raw_storage_check(tx, task_run_id))
        out += self._storage_stop_checks()
        return out

    def _held_line(self) -> str:
        """Counts only (an alert's and the run log's line): never a company's name."""
        return (f"held: {self.held_companies} of {self.checked_companies} companies "
                f"({len(self.report.storage_held)} company-seasons with transcript filings)")

    def _storage_stop_checks(self) -> list[Check]:
        """F3-02 (#387). `storage_stop` fails when the stop held a company (counts and sizes only, as its alert is);
        `storage_held` names each held company-season and always passes (the record, like `coverage_by_season`)."""
        if self.stop is None:
            return []
        if not self.stop_reached:
            return [Check("storage_stop", True, f"not reached: {self.stop.describe()}", blocking=False)]
        held = self.report.storage_held
        return [
            Check("storage_stop", False,
                  f"storage stop reached: {self.stop.describe()}; {self._held_line()}; no transcript, cover letter or company "
                  "PDF was fetched or stored for them, discovery was recorded as usual, and coverage_by_season counts them as "
                  "with no call", blocking=False),
            Check("storage_held", True, ("held by the storage stop: " + _rows(held)) if held
                  else "held by the storage stop: no company had a transcript filing to build", blocking=False)]

    def _raw_storage_check(self, tx, task_run_id: int) -> Check:
        """Plan 04b P5: the bytes this run stored, and the raw bucket's stored size against the warning level (850 MB on
        Supabase Storage, 3,400 MB on R2)."""
        files, nbytes = tx.execute("select count(*), coalesce(sum(bytes), 0) from core.raw_file where task_run_id = %s",
                                   (task_run_id,)).fetchone()
        total = None
        if self.storage is not None:
            try:
                total = self.storage.stored_bytes()[1]
            except Exception:                                  # noqa: BLE001 - reported by the check, never raw
                total = None
        on_r2 = getattr(self.storage, "backend", "supabase") == "r2"
        level = self.cfg.r2_raw_storage_stop_mb if on_r2 else self.cfg.raw_storage_stop_mb
        ok, detail = pl.storage_summary(files, int(nbytes), total, level)
        return Check("raw_storage", ok, detail, blocking=False)

    def alerts(self, db) -> list[Alert]:
        out = super().alerts(db)
        if self.stop is not None:                              # #387: error level; resolved by the next run the stop allows
            out.append(Alert(f"storage_stop:{self.key}", self.stop_reached, "error",
                             f"{self.key}: storage stop reached: {self.stop.describe()}; {self._held_line()}; no new transcript "
                             "files fetched or stored (docs/OPERATIONS.md section 5.9)"))
        for p in self.plans:
            if p.quarter.held_reason == "quarter_conflict":
                out.append(Alert(f"call_quarter_conflict:{p.company.slug}:{p.season}", True, "warn",
                                 f"{self.key}: the {p.season} call of {p.company.slug} is held: the quarter parsed from its "
                                 "transcript disagrees with the results filing it follows"))
        return out


    # ------------------------------------------------------------------ discovery checks
    def _discovery_checks(self, tx, h: Harvest, task_run_id: int) -> list[Check]:
        n = h.notes
        start, end = n["window"]
        results: list[dc.CompanyResult] = n["results"]
        total = len(n["companies"])
        answered = sum(1 for r in results if r.answered)
        need = total - ALLOWED_FAILURES if total >= 50 else total
        failed = [r.company.slug for r in results if not r.answered]
        by_bse = [r.company.slug for r in results if r.bse_used and not r.nse_answered and r.bse_answered]
        detail = f"answered for {answered} of {total} companies ({start} to {end})"
        if by_bse:
            detail += f"; the BSE fallback served {_names(by_bse)}"
        if failed:
            detail += f"; no answer for {_names(failed)}"
        if n["stopped"]:
            detail += f"; the run stopped: {n['stopped']}"
        out = [Check("nse_answered", answered >= need and not n["stopped"] and total > 0, detail)]
        refused = sum(r.refused for r in results)
        out.append(Check("refusals", refused == 0, f"{refused} windows refused with 401, 403 or 429", blocking=False))

        ann = self.announcements
        by_cs = {(a.entity_id, a.season) for a in ann if a.is_transcript and a.entity_id is not None}
        missing = []
        for r in results:
            seen: set[str] = set()
            for filed in self.results_filed(tx, r.company.entity_id):
                d = filed.astimezone(dc.INDIA).date()
                season = dc.season_of_call(d)
                if season in seen or not (start <= d <= end) or d + NO_TRANSCRIPT_AFTER > n["today"]:
                    continue
                seen.add(season)
                if (r.company.entity_id, season) not in by_cs:
                    missing.append(f"{r.company.slug} {season}")
        out.append(Check("transcripts_found", not missing,
                         ("results filed 45 or more days ago, no transcript filing found for: " + _names(sorted(missing)))
                         if missing else "every company-season with results filed 45 or more days ago has a transcript filing",
                         blocking=False))
        by_entity = {r.company.entity_id: r.company for r in results}
        unmatched = [a for a in ann if a.is_transcript and a.entity_id is None]
        out.append(Check("unmatched_isin", not unmatched,
                         f"{len(unmatched)} transcript rows whose ISIN matches no universe company"
                         + (": " + _rows([_row_name(a) for a in unmatched]) if unmatched else ""), blocking=False))
        earlier = [a for a in ann if a.is_transcript and a.joined_by == "earlier_isin"]
        out.append(Check("joined_by_earlier_isin", True,
                         f"{len(earlier)} transcript rows joined on their symbol and the issuer part of an earlier ISIN "
                         "(NSE's rows carry the ISIN from before a split or bonus; the universe holds the current one)"
                         + (": " + _rows([_row_name(a, by_entity.get(a.entity_id)) for a in earlier]) if earlier else ""),
                         blocking=False))
        seasons: dict[str, list[int]] = {}
        for a in ann:
            if a.kind in ("transcript", "intimation"):
                seasons.setdefault(a.season, [0, 0])[0 if a.is_transcript else 1] += 1
        out.append(Check("discovery_summary", True, "; ".join(
            f"{s}: {t} transcripts, {i} intimations" for s, (t, i) in sorted(seasons.items())) or "no transcripts found",
            blocking=False))
        self.result = {"answered": answered, "transcripts": sum(v[0] for v in seasons.values()),
                       "intimations": sum(v[1] for v in seasons.values()), "unreadable_rows": n["unreadable"]}
        return out


def _latest(tx, document_id: int, fallback: Stored) -> Stored:
    """The latest stored version of the document's key (a second revision supersedes the first)."""
    row = tx.execute(
        """select d.id, d.version_no, f.sha256 from core.document d join core.document k on k.source_id = d.source_id
                  and k.external_key = d.external_key left join core.raw_file f on f.id = d.raw_file_id
            where k.id = %s order by d.version_no desc limit 1""", (document_id,)).fetchone()
    return Stored(row[0], row[1], bytes(row[2]) if row[2] else None) if row else fallback


def _error_class(message: str) -> str:
    """The class of a fetch failure from its message: certificate, connection, timeout, redirect or oversize."""
    m = message.lower()
    if "ssl" in m or "certificate" in m or "tls" in m:
        return "certificate"
    if "timeout" in m:
        return "timeout"
    if "redirect" in m:
        return "redirect"
    return "connection"
