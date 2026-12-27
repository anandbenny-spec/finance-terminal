"""ipo.subscription: each IPO's subscription book, by investor category, from its opening day until its listing day
(Spec 03 §5.1, §5.4; job IPO-06, issue #690). The book is read by `ft/ipo/detail.py` (`parse_book`, the reviewed
reader); this task finds the records, dates the books and stores them in `ipo.subscription_book` and
`ipo.subscription`.

**No NSE request of its own** (decided by Claude, standing delegation, 24 Oct 2026; #690). `ipo.issues` already reads
the detail record of every issue that is open or awaiting listing, daily while one is, and stores each changed reply
as a raw file. This task runs after it and reads those stored records through the storage function, for the books of
today and of the past alike. The alternative, a second request a day for the same reply, doubles NSE's load.

Which records. A daily run, and a refresh, read the records of the issues that are open or awaiting listing, that
listed in the last `RECENT_DAYS` days, or whose opening day has come; the run skips when there is none. A backfill
reads the records of every issue opened from `since` (at the earliest 1 Jan 2016) to `until`. A record already stored
as an ok or empty book's raw file is not read again. A broken book's record is, so a better reader releases it; while
it is still broken nothing is written. A re-run therefore changes nothing.

Rules (Spec 03 §5.4 and #690):
- A record belongs to an issue when its URL names the issue's symbol (series EQ or BE) and its offer period overlaps
  the issue's, as `ipo.issues` decides it. A recovered issue has no detail record. Anything else is skipped, counted.
- The book date is the book's own "as on" day in India. An empty book with no date takes the issue's closing date
  (Anand, 27 Dec 2026), when the record was read after that day. A reply read again byte for byte adds no raw file,
  so "read" is the latest sighting of those bytes (`ops.http_cache`). Any other book with no date is not stored: named.
- Only books from the opening day to the listing day are kept. A record with no book (`missing`) stores nothing.
- Two rows of one category hold the whole book as broken: the table keeps one row per category.
- A later book of the same date (a later "as on", or for an undated book a later record) replaces the stored one, by
  updating its rows in place: jobs can't delete `ipo.subscription` rows. A replacement that would drop a stored
  category, or put an empty or broken book over a stored ok one, keeps the stored book and warns.
- `is_final` marks the issue's latest book when it is dated on or after the closing day.

Checks, B blocking, W warning (counts and symbols only: the run log is public):
- (B) `records_read`: every record this run wanted was read from storage as JSON;
- (B) `books_whole`: over every stored book, an ok book has its Total row and an empty or broken one has no rows, and
  no issue has more than one final book;
- (W) `held`: the broken and empty books written this run, named with their reason;
- (W) `skipped`: records that are another offer's, books with no date, books outside the offer window, and stored
  books a later one could not replace, named.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from ft.equity.guard import equity_due
from ft.ipo import detail as dt
from ft.jobs.due import Due
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register
from ft.jobs.tasks.ipo_issues import overlaps

INDIA = ZoneInfo("Asia/Kolkata")
FLOOR = date(2016, 1, 1)
RECENT_DAYS = 7                     # a just-listed issue's last record is still read
DETAIL_URL = "https://www.nseindia.com/api/ipo-detail"
SERIES = ("EQ", "BE")
SHOWN = 15


def detail_urls(symbol: str) -> list[str]:
    """The URLs `ipo.issues` records a detail reply under, as httpx writes them (an '&' in a symbol is %26)."""
    return [str(httpx.URL(DETAIL_URL, params={"symbol": symbol, "series": s})) for s in SERIES]


def _names(items: list[str]) -> str:
    shown = ", ".join(items[:SHOWN])
    return shown + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


@dataclass(frozen=True)
class Issue:
    id: int
    symbol: str
    opened: date
    closed: date
    listed_on: date | None


@dataclass(frozen=True)
class Record:
    raw_file_id: int
    fetched_at: datetime
    reply: object
    seen_at: datetime | None = None     # when its URL last returned these bytes, if that is later than the first fetch


@dataclass(frozen=True)
class Candidate:
    """One record's book, dated and checked, ready to store."""
    issue: Issue
    book_date: date
    book: dt.Book
    raw_file_id: int
    fetched_at: datetime

    @property
    def order(self) -> tuple:
        """Later wins: the later "as on", then the later record."""
        return (self.book.as_on or datetime.min.replace(tzinfo=INDIA), self.fetched_at, self.raw_file_id)


def _one_per_category(book: dt.Book) -> dt.Book:
    if book.state != "ok":
        return book
    seen: set[str] = set()
    for r in book.rows:
        if r.key in seen:
            return dt.Book("broken", book.as_on, (), f"two rows are the category {r.key!r}")
        seen.add(r.key)
    return book


@dataclass
class Sorted:
    """What the records come to: one candidate per issue and book date, and what was left out."""
    books: dict[tuple[int, date], Candidate] = field(default_factory=dict)
    other_offer: list[str] = field(default_factory=list)
    no_date: list[str] = field(default_factory=list)
    outside: list[str] = field(default_factory=list)
    no_book: int = 0


def sort_records(issue: Issue, records: list[Record], out: Sorted) -> None:
    """Each record's book, dated by Spec 03 §5.4 and #690's rules, kept only inside the offer window. Pure."""
    for rec in records:
        d = dt.parse_detail(rec.reply)
        if not overlaps((issue.opened, issue.closed), (d.opened, d.closed)):
            out.other_offer.append(f"{issue.symbol} (record {rec.raw_file_id})")
            continue
        book = _one_per_category(d.book)
        if book.state == "missing":
            out.no_book += 1
            continue
        read_on = (rec.seen_at or rec.fetched_at).astimezone(INDIA).date()
        if book.as_on is not None:
            on = book.as_on.astimezone(INDIA).date()
        elif book.state == "empty" and read_on > issue.closed:
            on = issue.closed
        else:
            out.no_date.append(f"{issue.symbol} ({book.state}, record {rec.raw_file_id})")
            continue
        if on < issue.opened or (issue.listed_on is not None and on > issue.listed_on):
            out.outside.append(f"{issue.symbol} {on}")
            continue
        c = Candidate(issue, on, book, rec.raw_file_id, rec.fetched_at)
        have = out.books.get((issue.id, on))
        if have is None or c.order > have.order:
            out.books[(issue.id, on)] = c


@dataclass
class Fetched:
    mode: str
    today: date
    issues: list[Issue] = field(default_factory=list)
    sorted: Sorted = field(default_factory=Sorted)
    wanted: int = 0
    failed: list[str] = field(default_factory=list)
    note: str = ""
    # filled by the load, read by the checks
    written_books: int = 0
    written_rows: int = 0
    held: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


@register
class IpoSubscription(Task):
    key = "ipo.subscription"

    def due(self, db, workflow: str, now=None) -> Due:
        d = equity_due(db, self.key, workflow, super().due(db, workflow, now), requires="ipo.subscription_book")
        if not d.due or workflow != "daily":
            return d
        today = (now or db.execute("select now()").fetchone()[0]).astimezone(INDIA).date()
        if not db.execute(_WINDOW.format(cols="1"), (today, today - timedelta(days=RECENT_DAYS))).fetchone():
            return Due(False, "no stored issue is between its opening day and its listing day")
        return d

    # ------------------------------------------------------------------ fetch (no transaction; no network)
    def fetch(self, ctx: Context) -> Fetched:
        f, db = ctx.fetcher, ctx.fetcher.db
        today = ctx.now.astimezone(INDIA).date()
        out = Fetched("backfill" if ctx.workflow == "backfill" else "daily", today)
        cols = "id, symbol, opened, closed, listed_on"
        if out.mode == "backfill":
            since, until = max(ctx.since or FLOOR, FLOOR), min(ctx.until or today, today)
            rows = db.execute(f"""select {cols} from ipo.issue where not recovered and status <> 'withdrawn'
                                    and opened between %s and %s order by opened, id""", (since, until)).fetchall()
        else:
            rows = db.execute(_WINDOW.format(cols=cols) + " order by opened, id",
                              (today, today - timedelta(days=RECENT_DAYS))).fetchall()
        out.issues = [Issue(*r) for r in rows]
        if not out.issues:
            out.note = "no issue to read"
            return out
        by_url = {u: i for i in out.issues for u in detail_urls(i.symbol)}
        files = db.execute(
            """select f.id, f.source_url, f.fetched_at, c.fetched_at
                 from core.raw_file f join core.source s on s.id = f.source_id
                 left join ops.http_cache c on c.url = f.source_url and c.sha256 = f.sha256
                where s.key = 'nse' and f.source_url = any(%s)
                  and not exists (select 1 from ipo.subscription_book b
                                   where b.raw_file_id = f.id and b.state <> 'broken')
                order by f.fetched_at, f.id""", (list(by_url),)).fetchall()
        records: dict[int, list[Record]] = {}
        for raw_id, url, fetched_at, seen_at in files:
            out.wanted += 1
            try:
                reply = json.loads(f.read(raw_id))
            except Exception as e:  # noqa: BLE001 - an unreadable record fails the run's check, not the fetch
                out.failed.append(f"record {raw_id}: {type(e).__name__}")
                continue
            records.setdefault(by_url[url].id, []).append(Record(raw_id, fetched_at, reply, seen_at))
        for i in out.issues:
            sort_records(i, records.get(i.id, []), out.sorted)
        return out

    # ------------------------------------------------------------------ load (one transaction)
    def load(self, tx, fx: Fetched, task_run_id) -> int:
        if fx.failed:
            return 0                                      # records_read fails the run; nothing is written
        touched: set[int] = set()
        for (issue_id, on), c in sorted(fx.sorted.books.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            stored = tx.execute(
                """select b.state, b.as_on, f.fetched_at, b.raw_file_id from ipo.subscription_book b
                     join core.raw_file f on f.id = b.raw_file_id where b.issue_id = %s and b.book_date = %s""",
                (issue_id, on)).fetchone()
            if stored is None:
                self._insert(tx, c, fx)
            else:
                st_state, st_as_on, st_at, st_raw = stored
                released = st_state == "broken" and st_raw == c.raw_file_id and c.book.state != "broken"
                if not released and (st_as_on or datetime.min.replace(tzinfo=INDIA), st_at, st_raw) >= c.order:
                    continue                              # the stored book is as new or newer
                cats = {r[0] for r in tx.execute(
                    "select category from ipo.subscription where issue_id = %s and book_date = %s",
                    (issue_id, on)).fetchall()}
                if st_state == "ok" and c.book.state != "ok":
                    fx.kept.append(f"{c.issue.symbol} {on} (a later {c.book.state} book)")
                    continue
                if missing := cats - {r.key for r in c.book.rows}:
                    fx.kept.append(f"{c.issue.symbol} {on} (a later book without {', '.join(sorted(missing))})")
                    continue
                self._replace(tx, c, cats, fx)
            touched.add(issue_id)
            if c.book.state != "ok":
                fx.held.append(f"{c.issue.symbol} {on} {c.book.state}: {c.book.reason}")
        for issue_id in touched:
            tx.execute(
                """update ipo.subscription s set is_final = (s.book_date = last.book_date and s.book_date >= i.closed)
                     from ipo.issue i, (select max(book_date) book_date from ipo.subscription_book where issue_id = %s) last
                    where s.issue_id = %s and i.id = s.issue_id
                      and s.is_final is distinct from (s.book_date = last.book_date and s.book_date >= i.closed)""",
                (issue_id, issue_id))
        return fx.written_books + fx.written_rows

    @staticmethod
    def _rows(tx, c: Candidate, existing: set[str], fx: Fetched) -> None:
        for sort, r in enumerate(c.book.rows, start=1):
            args = (c.book.as_on, sort, r.label, r.offered, r.bid, r.times, r.times_derived, c.issue.id, c.book_date,
                    r.key)
            if r.key in existing:
                tx.execute("""update ipo.subscription set as_on = %s, sort = %s, label = %s, offered = %s, bid = %s,
                                     times = %s, times_derived = %s
                               where issue_id = %s and book_date = %s and category = %s""", args)
            else:
                tx.execute("""insert into ipo.subscription (as_on, sort, label, offered, bid, times, times_derived,
                                                            issue_id, book_date, category)
                              values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""", args)
            fx.written_rows += 1

    def _insert(self, tx, c: Candidate, fx: Fetched) -> None:
        tx.execute("""insert into ipo.subscription_book (issue_id, book_date, state, reason, as_on, raw_file_id)
                      values (%s, %s, %s, %s, %s, %s)""",
                   (c.issue.id, c.book_date, c.book.state, c.book.reason, c.book.as_on, c.raw_file_id))
        fx.written_books += 1
        self._rows(tx, c, set(), fx)

    def _replace(self, tx, c: Candidate, existing: set[str], fx: Fetched) -> None:
        tx.execute("""update ipo.subscription_book set state = %s, reason = %s, as_on = %s, raw_file_id = %s
                       where issue_id = %s and book_date = %s""",
                   (c.book.state, c.book.reason, c.book.as_on, c.raw_file_id, c.issue.id, c.book_date))
        fx.written_books += 1
        self._rows(tx, c, existing, fx)

    def checks(self, tx, fx: Fetched, task_run_id) -> list[Check]:
        s = fx.sorted
        out = [Check("records_read", not fx.failed,
                     f"{len(fx.failed)} of {fx.wanted} records unreadable: {_names(fx.failed)}" if fx.failed
                     else fx.note or f"{fx.wanted} records read for {len(fx.issues)} issues ({fx.mode})")]
        bad = tx.execute(
            """select
                 (select count(*) from ipo.subscription_book b where b.state = 'ok' and not exists (
                    select 1 from ipo.subscription s where s.issue_id = b.issue_id and s.book_date = b.book_date
                      and s.category = 'total')),
                 (select count(*) from ipo.subscription_book b where b.state <> 'ok' and exists (
                    select 1 from ipo.subscription s where s.issue_id = b.issue_id and s.book_date = b.book_date)),
                 (select count(*) from (select issue_id from ipo.subscription where is_final and category = 'total'
                                         group by issue_id having count(*) > 1) x),
                 (select count(*) from ipo.subscription_book), (select count(*) from ipo.subscription)""").fetchone()
        out.append(Check("books_whole", not any(bad[:3]),
                         f"{bad[0]} ok books without a Total row, {bad[1]} held books with rows, {bad[2]} issues with "
                         f"more than one final book; {bad[3]} books and {bad[4]} rows stored"))
        out.append(Check("held", not fx.held,
                         f"{len(fx.held)} broken or empty books written: {_names(fx.held)}" if fx.held
                         else f"{fx.written_books} books and {fx.written_rows} rows written", blocking=False))
        skipped = (len(s.other_offer), len(s.no_date), len(s.outside), len(fx.kept))
        out.append(Check("skipped", not any(skipped),
                         f"{skipped[0]} another offer's: {_names(s.other_offer)}; {skipped[1]} with no date: "
                         f"{_names(s.no_date)}; {skipped[2]} outside the offer window: {_names(s.outside)}; "
                         f"{skipped[3]} stored books kept: {_names(fx.kept)}; {s.no_book} records with no book",
                         blocking=False))
        return out


_WINDOW = """select {cols} from ipo.issue
              where not recovered and status <> 'withdrawn' and opened <= %s
                and (status in ('upcoming', 'open', 'closed') or (status = 'listed' and listed_on >= %s))"""
