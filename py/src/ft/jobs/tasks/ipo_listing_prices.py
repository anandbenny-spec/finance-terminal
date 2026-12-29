"""ipo.listing_prices: each listed IPO's daily prices from NSE's bhavcopies into `ipo.price` (Spec 03 §4, §5.1, §5.6;
job IPO-04, issue #688). It writes `ipo.price`, an issue's ISIN where the detail record gave none (§5.2: from its
listing-day row) and its last trading day where it stopped trading, and nothing else (the raw files and job records aside).

Last trading day (#721). After 273 sessions only each week's last session is read, so a company that stopped trading
mid-week lost its last days. Once an issue has had no row for more than `returns.ENDED_GAP` sessions, the sessions right
after its latest row that §5.6 doesn't keep are read from the stored files, `LOOK_BACK` at a time until a window has no
row. The last row found is stored. If that day is still more than `ENDED_GAP` sessions old, `ipo.issue.last_traded` is that
day; if not, the company trades (only not on the sessions kept) and no day is set. It is cleared if it trades again. Where one of those
files isn't stored, the day stays unknown and is named. A backfill with `--until` judges nothing.

Sessions kept (§5.6), counted on NSE's calendar from the listing day (session 0): sessions 0 to 273, every one; after
that the last session of each calendar week; and the six sessions up to and including the last session on or before
each 2nd to 5th anniversary of the listing date (29 Feb becomes 28 Feb). A week's last session is known from the
calendar, so a week still running has none yet.

Files. The bhavcopies `equity.prices` already stored (no second NSE request): a scheduled run reads only those, up to
the newest one, and only sessions after an issue's latest stored price. It reads a file once: a session an earlier
scheduled run already read, without a row for the issue, is read again only when the issue has a row in a newer file (it
trades again, or its listing came to `ipo.issue` late), and then once. A company that stopped trading so costs nothing (five
of them made every daily run read 205 stored files, 30 MB, for no row: #689's review, 29 Dec 2026). A backfill picks issues by listing date between
`--since` and `--until`, stops prices at `--until` (or the last closed session), and fetches a session's file that
isn't stored (the 2016 to 2018 files, Spec 03 §9.3; dev's gap after `equity.prices` last ran). It asks for every
missing file first, before it reads a stored one, and a file that can't be had ends the run there: the load would roll
back anyway, and the stored files are over 200 MB of egress. A 403 is NSE refusing, so nothing more is asked for in that
run (#688: on 27 Dec 2026 the last 23 files were refused after 35 minutes of reading). The files a stopped run did get
stay stored, and the next run asks only for the rest. Only a bhavcopy of the session's own date is ever stored.

Rows. An issue's row is found by the first nine characters of its ISIN, never by its symbol (Spec 03 §3 item 12): EQUITY_L
gives today's ISIN, and a split since listing changes only its last three characters (dev's first sample, 27 Dec 2026:
AFFLE, IRCTC, MAZDOCK and five more had no row by the whole ISIN). An issue with no ISIN is found by its own symbol on
its listing day only, and takes that row's ISIN; a symbol another company takes later is never read as the issue's. Series EQ, BE and BZ (EQ first, `bhavcopy.pick_rows`). The
exchange's figures are written once (`ipo.guard_price`); `rel` and the two index lines are IPO-05's, and stay empty.
Corporate actions are `ipo.corporate_actions`'.

Checks, B blocking, W warning:
- (B) `files_read`: every session wanted has a usable NSE file of its own date, else the sessions are named (a run
  stopped by a missing file reports this check alone: it read nothing the others could look at);
- (B) `listing_day_rows`: a listing-day row for at least 98% of the issues listed in the window, the rest named;
  an issue listed on BSE first (`bse_first`) has no NSE row that day and isn't counted (W `bse_first` names it);
- (B) `one_row_per_issue`: no day has two rows sharing an issue's nine-character prefix (neither would be used);
- (B) `stored_rows_found`: a stored row for a session this run read is found again by this run's matching (a rule
  change that would have picked another row is named, not left standing);
- (B) `sane_prices`: close > 0, high >= low, low <= close <= high;
- (B) `unchanged`: a stored row re-read with different figures is named with both (the guard would refuse it);
- (W) `outside_calendar`: issues listed before NSE's calendar in `ft/calendars.py` starts (2019), named and skipped;
- (W) `prev_close`: the listing day's PREV_CLOSE more than 0.5% from the final price (§5.2: listed elsewhere first),
  apart from issues already marked "Listed on BSE first" and the named exceptions in `config/ipo/listing_prices.yaml`
  (AUBANK, approved by Anand on #688, 27 Dec 2026), which are named as such;
- (W) `no_prices`: every issue of the window without a single stored price, all named (never cut short);
- (W) `no_row`: wanted sessions with no row for an issue (a suspension, or it stopped trading), counted and named, and the
  issues whose earlier sessions a scheduled run didn't read again, each with its last stored price's date;
- (W) `isin_filled`: issues whose ISIN came from their listing-day row;
- (W) `last_traded`: the last trading days this run set or cleared, and the stopped issues whose day is unknown.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import yaml

from ft import calendars
from ft.equity import bhavcopy as bh
from ft.equity import universe as u
from ft.equity.guard import equity_due
from ft.ipo.returns import ENDED_GAP
from ft.jobs.due import Due
from ft.jobs.fetch import Fetched as FileGot
from ft.jobs.fetch import FetchError
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register
from ft.jobs.tasks.equity_prices import CALENDAR, last_closed_session

DAILY_SESSIONS = 274                     # sessions 0 to 273
ANNIVERSARIES = (2, 3, 4, 5)
ANNIVERSARY_SESSIONS = 6
ANNIVERSARY_SPAN = timedelta(days=20)    # calendar days that always hold the six sessions
LISTING_DAY_SHARE = Decimal("0.98")
PREV_CLOSE_BAND = Decimal("0.005")
CONFIG = Path(__file__).resolve().parents[4] / "config" / "ipo" / "listing_prices.yaml"
LOOK_BACK = 25                           # sessions after the latest row read for a stopped company's last days
ISSUER = 9                               # Spec 03 §3 item 12: a company is followed by its ISIN's first nine characters
SHOWN = 12


def _names(items: list[str]) -> str:
    return ", ".join(items[:SHOWN]) + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def prev_close_exceptions(path: Path | str | None = None) -> dict[str, str]:
    """Symbol -> reason, for issues whose listing-day PREV_CLOSE is a known exception to §5.2's 0.5% rule."""
    raw = yaml.safe_load(Path(CONFIG if path is None else path).read_text()) or {}
    out = {}
    for i, r in enumerate(raw.get("prev_close_exceptions") or []):
        if not isinstance(r, dict) or not all(isinstance(r.get(k), str) and r[k].strip()
                                              for k in ("symbol", "reason", "source")):
            raise ValueError(f"prev_close_exceptions[{i}]: a symbol, a reason and a source")
        out[r["symbol"]] = r["reason"]
    return out


def first_listed_elsewhere(prev_close: Decimal, final_price: Decimal) -> bool:
    """§5.2: a listing-day PREV_CLOSE more than 0.5% from the final price means the issue listed elsewhere first. The one
    copy of the rule: this task warns with it, and `ipo.performance` gives such an issue no listing gain and no returns."""
    return abs(prev_close - final_price) > final_price * PREV_CLOSE_BAND


def _is_bhavcopy(body: bytes, d: date) -> bool:
    try:
        b = bh.parse_bhavcopy(body)
    except bh.BhavError:
        return False
    return b.exchange == "NSE" and b.trade_date == d


def anniversary(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:                   # 29 Feb
        return date(d.year + years, 2, 28)


def kept_sessions(listed: date, last: date) -> dict[date, bool]:
    """The sessions §5.6 keeps for an issue listed on `listed`, up to `last`: date -> is_weekly.

    A session is in the list from the day it happens: no later `last` adds one before it. A daily run depends on that, as it
    wants only sessions after the newest stored price. So an anniversary's six are counted on the calendar ahead of it."""
    if last < listed:
        return {}
    days = calendars.sessions(CALENDAR, listed, last)
    out = {d: False for d in days[:DAILY_SESSIONS]}
    if len(days) > DAILY_SESSIONS:
        later = days[DAILY_SESSIONS:]
        for i, d in enumerate(later):
            iso = d.isocalendar()[:2]
            nxt = later[i + 1] if i + 1 < len(later) else None
            if nxt is not None:
                if nxt.isocalendar()[:2] != iso:
                    out[d] = True
            else:                        # the newest session: the week's last only if the calendar has none after it
                sunday = d + timedelta(days=6 - d.weekday())
                if not calendars.sessions(CALENDAR, d + timedelta(days=1), sunday):
                    out[d] = True
    for k in ANNIVERSARIES:
        a = anniversary(listed, k)
        if a - ANNIVERSARY_SPAN > last:
            break
        upto = calendars.sessions(CALENDAR, max(listed, a - ANNIVERSARY_SPAN), a)[-ANNIVERSARY_SESSIONS:]
        for d in upto:
            if d <= last:
                out.setdefault(d, False)
    return dict(sorted(out.items()))


def newest_stored_session(db) -> date | None:
    """The newest session whose NSE bhavcopy `equity.prices` has stored: where a scheduled run's prices stop."""
    return db.execute(
        """select max(content_date) from core.raw_file r join core.source s on s.id = r.source_id
            where s.key = 'nse' and (r.source_url like %s or r.source_url like %s)""",
        ("%/content/cm/BhavCopy_NSE_CM_%", "%/historical/EQUITIES/%")).fetchone()[0]


@dataclass
class Issue:
    id: int
    symbol: str
    isin: str | None
    listed: date
    final_price: Decimal | None
    bse_first: bool
    last_traded: date | None = None
    @property
    def key(self) -> str | None:
        """The first nine characters of the ISIN: the issuer and the security, which a split doesn't change."""
        return self.isin[:ISSUER] if self.isin else None


@dataclass
class Fetched:
    now: datetime
    issues: dict[int, Issue] = field(default_factory=dict)
    wanted: dict[int, dict[date, bool]] = field(default_factory=dict)
    rows: dict[tuple[int, date], tuple[bh.PriceRow, int]] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    outside: list[str] = field(default_factory=list)
    isin_found: dict[int, str] = field(default_factory=dict)
    files: int = 0
    fetched: int = 0
    last: date | None = None
    changed: list[str] = field(default_factory=list)
    insane: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    asleep: dict[int, date | None] = field(default_factory=dict)  # sessions read before, no row since: latest price's day
    stopped: bool = False                # a wanted file couldn't be had, so no stored file was read
    last_traded: dict[int, date | None] = field(default_factory=dict)  # only the issues whose stored value changes
    unknown: list[str] = field(default_factory=list)                   # stopped, but a file needed isn't stored


@register
class IpoListingPrices(Task):
    key = "ipo.listing_prices"
    source = "nse"

    def due(self, db, workflow: str, now: datetime | None = None) -> Due:
        return equity_due(db, self.key, workflow, super().due(db, workflow, now), requires="ipo.issue")

    # ------------------------------------------------------------------ fetch (no transaction)
    def fetch(self, ctx: Context) -> Fetched:
        f, db = ctx.fetcher, ctx.fetcher.db
        out = Fetched(ctx.now)
        backfill = ctx.workflow == "backfill"
        first_year = calendars.covered_years(CALENDAR)[0]
        if backfill:
            last = min(ctx.until or date.max, last_closed_session(ctx.now))
        else:
            got = newest_stored_session(db)
            if got is None:
                out.failed.append("no NSE bhavcopy is stored: equity.prices runs first")
                return out
            last = min(got, last_closed_session(ctx.now))
        out.last = last
        rows = db.execute(
            """select id, symbol, isin, listed_on, final_price, bse_first, last_traded from ipo.issue
                where status = 'listed' and listed_on is not null and listed_on <= %s
                  and (%s::date is null or listed_on >= %s) order by listed_on, id""",
            (last, ctx.since if backfill else None, ctx.since if backfill else None)).fetchall()
        latest = dict(db.execute("select issue_id, max(trade_date) from ipo.price group by 1").fetchall())
        by_day: dict[date, list[int]] = {}
        older: dict[int, dict[date, bool]] = {}          # wanted, but an earlier scheduled run read the file already
        read_by = None if backfill else self._last_scheduled(db, self.key)
        for r in rows:
            i = Issue(*r)
            if i.listed.year < first_year:
                out.outside.append(f"{i.symbol} (listed {i.listed})")
                continue
            out.issues[i.id] = i
            want = kept_sessions(i.listed, last)
            if not backfill and i.id in latest:
                want = {d: w for d, w in want.items() if d > latest[i.id]}
            out.wanted[i.id] = want
        if read_by is not None:
            read = self._read_already(db, {d for want in out.wanted.values() for d in want}, read_by)
            for iid, want in out.wanted.items():
                i = out.issues[iid]
                # an issue without an ISIN is known only by its listing day's row, so that one file is always looked at
                older[iid] = {d: w for d, w in want.items() if d in read and not (i.key is None and d == i.listed)}
                out.wanted[iid] = {d: w for d, w in want.items() if d not in older[iid]}
        for iid, want in out.wanted.items():
            for d in want:
                by_day.setdefault(d, []).append(iid)
        have = self._fetch_missing(f, sorted(by_day), out) if backfill else {}
        if out.failed:
            out.stopped = True
            return out
        self._read(f, by_day, have, out)
        found = {iid for iid, _ in out.rows}
        again: dict[date, list[int]] = {}
        for iid, want in older.items():
            if not want:
                continue
            if iid not in found:
                out.asleep[iid] = latest.get(iid)
                continue
            out.wanted[iid] = dict(sorted({**out.wanted[iid], **want}.items()))
            for d in want:
                again.setdefault(d, []).append(iid)
        self._read(f, again, {}, out)
        if not out.failed and not (backfill and ctx.until):
            self._last_days(f, latest, last, out)
        return out

    def _last_days(self, f, latest: dict[int, date], last: date, out: Fetched) -> None:
        """Each stopped issue's last trading day (#721), and no day for one that trades."""
        newest = dict(latest)
        for iid, d in out.rows:
            newest[iid] = max(newest.get(iid, d), d)
        for iid, i in out.issues.items():
            seen = newest.get(iid)
            if seen is None:
                continue
            stopped = len(calendars.sessions(CALENDAR, seen, last)) - 1 > ENDED_GAP
            if not stopped:
                if i.last_traded is not None:
                    out.last_traded[iid] = None
                continue
            if i.last_traded == seen:
                continue
            kept = kept_sessions(i.listed, last)
            extra = None                                 # the one unkept row to store: the latest found
            while True:                                  # until a whole window has no row
                after = calendars.sessions(CALENDAR, seen + timedelta(days=1), min(last, seen + timedelta(days=60)))
                days = [d for d in after[:LOOK_BACK] if d not in kept]
                have = {d: f.stored(bh.url_for("NSE", d)[1], source="nse") for d in days}
                if None in have.values():
                    out.unknown.append(f"{i.symbol} (latest row {seen})")
                    stopped = None
                    break
                self._read(f, {d: [iid] for d in days}, have, out)
                found = [d for d in days if (iid, d) in out.rows]
                if not found:
                    break
                for d in ([extra] if extra else []) + found[:-1]:
                    del out.rows[(iid, d)]
                extra = seen = found[-1]
            if stopped is None:
                continue
            if len(calendars.sessions(CALENDAR, seen, last)) - 1 <= ENDED_GAP:     # it trades, just not at week ends
                if i.last_traded is not None:
                    out.last_traded[iid] = None
                continue
            if extra:
                out.wanted[iid][extra] = True            # the last session its week traded
            out.last_traded[iid] = seen

    @staticmethod
    def _last_scheduled(db, key: str) -> datetime | None:
        """When the last scheduled run that passed started. A backfill covers only the issues it was asked for."""
        return db.execute("""select max(t.started_at) from ops.task_run t join ops.job_run j on j.id = t.job_run_id
                             where t.task_key = %s and t.status = 'success' and j.workflow <> 'backfill'""",
                          (key,)).fetchone()[0]

    @staticmethod
    def _read_already(db, days: set[date], started: datetime) -> set[date]:
        """The sessions whose stored file that run had: it read them for every issue then listed."""
        upto = last_closed_session(started)
        urls = {bh.url_for("NSE", d)[1]: d for d in days if d <= upto}
        return {urls[url] for (url,) in db.execute("select url from ops.http_cache where url = any(%s) and fetched_at < %s",
                                                   (list(urls), started)).fetchall()}

    def _read(self, f, by_day: dict[date, list[int]], have: dict[date, FileGot], out: Fetched) -> None:
        """Each session's file, once, and the row of every issue that wants it."""
        for d in sorted(by_day):
            bhav, raw = self._file(f, d, have.pop(d, None), out)
            if bhav is None:
                continue
            out.files += 1
            try:
                picked = bh.pick_rows(bhav)
            except bh.BhavError as e:
                out.failed.append(f"{d}: {e}")
                continue
            by_key: dict[str, list[bh.PriceRow]] = {}
            for r in picked.values():
                if r.isin:
                    by_key.setdefault(r.isin[:ISSUER], []).append(r)
            by_symbol = {r.symbol: r for r in picked.values()}
            for iid in by_day[d]:
                i = out.issues[iid]
                key = i.key or (out.isin_found[iid][:ISSUER] if iid in out.isin_found else None)
                row = None
                if key is not None:
                    found = by_key.get(key, [])
                    if len(found) > 1:
                        out.ambiguous.append(f"{i.symbol} {d}: {', '.join(sorted(r.isin for r in found))}")
                    elif found:
                        row = found[0]
                elif d == i.listed:                      # no ISIN yet: its own symbol on its listing day, never later
                    row = by_symbol.get(i.symbol)
                    if row is not None and row.isin:
                        out.isin_found[iid] = row.isin
                    elif row is not None:
                        row = None                       # a row without an ISIN can't be followed
                if row is not None:
                    out.rows[(iid, d)] = (row, raw)

    @staticmethod
    def _fetch_missing(f, days: list[date], out: Fetched) -> dict[date, FileGot]:
        """Each session's stored file, or the file fetched now where none is stored. Every session without one is named
        in `out.failed`; after a 403 nothing more is asked for."""
        have: dict[date, FileGot] = {}
        refused, unasked = None, 0
        for d in days:
            _, url = bh.url_for("NSE", d)
            got = f.stored(url, source="nse")
            if got is None and refused:
                unasked += 1
                continue
            if got is None:
                try:
                    got = f.get(url, source="nse", headers=u.NSE_HEADERS, content_date=d, allow=(404,),
                                keep=lambda body, d=d: _is_bhavcopy(body, d),
                                media_type="application/zip" if url.lower().endswith(".zip") else "text/csv")
                except FetchError as e:
                    if e.status == 403:
                        refused = d
                    else:
                        out.failed.append(f"{d}: {str(e).removeprefix(e.url + ': ')[:80]}")
                    continue
                if got.raw_file_id is None:
                    out.failed.append(f"{d} (no such file)" if got.status == 404
                                      else f"{d} (the reply isn't NSE's bhavcopy of that date)")
                    continue
                out.fetched += 1
            have[d] = got
        if refused:
            out.failed.insert(0, f"NSE refused {refused} (HTTP 403), so {unasked} more sessions without a stored file "
                                 f"weren't asked for ({out.fetched} fetched before it)")
        return have

    @staticmethod
    def _file(f, d: date, got: FileGot | None, out: Fetched) -> tuple[bh.Bhav | None, int | None]:
        _, url = bh.url_for("NSE", d)
        got = got or f.stored(url, source="nse")
        if got is None:
            out.failed.append(f"{d} (no stored file)")
            return None, None
        try:
            bhav = bh.parse_bhavcopy(got.body if got.body is not None else f.read(got.raw_file_id))
        except bh.BhavError as e:
            out.failed.append(f"{d}: {e}")
            return None, None
        if bhav.exchange != "NSE" or bhav.trade_date != d:
            out.failed.append(f"{d}: the file is {bhav.exchange}'s for {bhav.trade_date}")
            return None, None
        return bhav, got.raw_file_id

    # ------------------------------------------------------------------ load (one transaction)
    def load(self, tx, f: Fetched, task_run_id) -> int:
        if f.failed:
            return 0
        ids = list(f.issues)
        stored = {(i, d): tuple(v) for i, d, *v in tx.execute(
            """select issue_id, trade_date, series, open, high, low, close, prev_close, volume
                 from ipo.price where issue_id = any(%s)""", (ids,)).fetchall()} if ids else {}
        new = []
        for (iid, d), (r, raw) in sorted(f.rows.items(), key=lambda x: (x[0][1], x[0][0])):
            if not (r.close > 0 and (r.high is None or r.low is None or r.high >= r.low)
                    and (r.low is None or r.close >= r.low) and (r.high is None or r.close <= r.high)):
                f.insane.append(f"{f.issues[iid].symbol} {d}: open {r.open}, high {r.high}, low {r.low}, close {r.close}")
                continue
            vals = (r.series, r.open, r.high, r.low, r.close, r.prev_close, r.volume)
            old = stored.get((iid, d))
            if old is None:
                new.append((iid, d, *vals, f.wanted[iid].get(d, False), raw))
            elif old != vals:
                f.changed.append(f"{f.issues[iid].symbol} {d}: stored {old[1:5]}, file {vals[1:5]}")
        if f.insane or f.changed:
            return 0
        if new:
            tx.cursor().executemany(
                """insert into ipo.price (issue_id, trade_date, series, open, high, low, close, prev_close, volume,
                                          is_weekly, raw_file_id) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                new)
        for iid, isin in f.isin_found.items():
            tx.execute("update ipo.issue set isin = %s where id = %s and isin is null", (isin, iid))
        for iid, d in f.last_traded.items():
            tx.execute("update ipo.issue set last_traded = %s where id = %s", (d, iid))
        return len(new) + len(f.last_traded)

    # ------------------------------------------------------------------ checks (same transaction)
    def checks(self, tx, f: Fetched, task_run_id) -> list[Check]:
        out = [Check("files_read", not f.failed, _names(f.failed) if f.failed else
                     f"{f.files} NSE files read ({f.fetched} fetched), up to {f.last}")]
        if f.stopped:
            return out
        due = [i for i in f.issues.values() if i.listed <= (f.last or i.listed) and not i.bse_first]
        elsewhere = [f"{i.symbol} ({i.listed})" for i in f.issues.values() if i.bse_first]
        have = {iid for (iid, d) in f.rows if d == f.issues[iid].listed}
        stored = {r[0] for r in tx.execute(
            "select p.issue_id from ipo.price p join ipo.issue i on i.id = p.issue_id where p.trade_date = i.listed_on "
            "and p.issue_id = any(%s)", ([i.id for i in due],)).fetchall()} if due else set()
        without = [f"{i.symbol} ({i.listed})" for i in due if i.id not in have | stored]
        share = Decimal(len(due) - len(without)) / len(due) if due else Decimal(1)
        out.append(Check("listing_day_rows", share >= LISTING_DAY_SHARE,
                         f"{len(due) - len(without)} of {len(due)} listed issues ({share:.1%})"
                         + (f"; without: {_names(without)}" if without else "")))
        out.append(Check("bse_first", not elsewhere, ("listed on BSE first, so no NSE listing-day row is looked for: "
                         + _names(elsewhere)) if elsewhere else "none listed on BSE first", blocking=False))
        out.append(Check("one_row_per_issue", not f.ambiguous, ("two rows share an ISIN's first nine characters, so "
                         "neither is used: " + _names(f.ambiguous)) if f.ambiguous else "one row per issue and day"))
        lost = []
        if f.issues:
            for iid, d in tx.execute("select issue_id, trade_date from ipo.price where issue_id = any(%s)",
                                     (list(f.issues),)).fetchall():
                if d in f.wanted.get(iid, {}) and (iid, d) not in f.rows:
                    lost.append(f"{f.issues[iid].symbol} {d}")
        out.append(Check("stored_rows_found", not lost, ("stored rows this run's matching doesn't find again: "
                         + _names(lost)) if lost else "every stored row in the window found again"))
        out.append(Check("sane_prices", not f.insane, _names(f.insane) if f.insane else "every row sane"))
        out.append(Check("unchanged", not f.changed, _names(f.changed) if f.changed else "no stored row differs"))
        out.append(Check("outside_calendar", not f.outside,
                         ("listed before NSE's calendar starts, skipped: " + _names(f.outside)) if f.outside
                         else "every issue inside the calendar", blocking=False))
        off, excepted = [], []
        known = prev_close_exceptions()
        for i in due:
            got = f.rows.get((i.id, i.listed))
            if got is None or i.final_price is None or i.bse_first or got[0].prev_close is None:
                continue
            pc = got[0].prev_close
            if first_listed_elsewhere(pc, i.final_price):
                if i.symbol in known:
                    excepted.append(f"{i.symbol} ({pc} against {i.final_price}; a named exception)")
                    continue
                off.append(f"{i.symbol} (final price {i.final_price}, listing-day PREV_CLOSE {pc})")
        # every name, never cut short: IPO-05 applies the same rule (#689's review, 27 Dec 2026)
        out.append(Check("prev_close", not off, ("more than 0.5% apart: " + ", ".join(off) if off
                         else "every listing-day PREV_CLOSE within 0.5% of the final price")
                         + (f"; {_names(excepted)}" if excepted else ""), blocking=False))
        priced = {r[0] for r in tx.execute("select distinct issue_id from ipo.price where issue_id = any(%s)",
                                           (list(f.issues),)).fetchall()} if f.issues else set()
        bare = [f"{i.symbol} ({i.listed})" for i in f.issues.values() if i.id not in priced]
        out.append(Check("no_prices", not bare, f"{len(bare)} issues without any price row: " + ", ".join(bare) if bare
                         else f"all {len(f.issues)} issues have price rows", blocking=False))
        gaps = []
        for iid, want in f.wanted.items():
            n = sum(1 for d in want if (iid, d) not in f.rows)
            if n:
                gaps.append(f"{f.issues[iid].symbol} {n}")
        asleep = [f"{f.issues[i].symbol} ({d or 'no price yet'})" for i, d in f.asleep.items()]
        out.append(Check("no_row", not gaps and not asleep, "; ".join(
            (["sessions with no row: " + _names(gaps)] if gaps else [])
            + (["no row since their last price, so earlier files weren't read again: " + _names(asleep)] if asleep else []))
            or "a row on every session wanted", blocking=False))
        out.append(Check("isin_filled", not f.isin_found, _names(
            [f"{f.issues[i].symbol} {v}" for i, v in f.isin_found.items()]) if f.isin_found
            else "no ISIN filled", blocking=False))
        said = [f"{f.issues[i].symbol} {d or 'trades again'}" for i, d in f.last_traded.items()]
        out.append(Check("last_traded", not f.unknown, "; ".join(
            (["set: " + ", ".join(said)] if said else [])
            + (["stopped, but a file needed isn't stored: " + ", ".join(f.unknown)] if f.unknown else []))
            or "no change", blocking=False))
        return out
