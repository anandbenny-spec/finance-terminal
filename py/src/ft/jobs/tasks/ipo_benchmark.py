"""ipo.benchmark: the Nifty IPO index close for every session, read into `ipo.benchmark` (Spec 03 §4, §5.1; job IPO-04,
issue #688). The parsing is `ft/ipo/index.py`; this task fetches, joins and stores. It writes only `ipo.benchmark`
(and the raw files and job records through the runner).

Fetch. The history comes once from niftyindices.com's history endpoint, one JSON post a calendar year from the index's
base year (2017) to today's (Data Audit 03 T7: 1,934 of 1,934 sessions from 2019, 20 Oct 2026). It is read again only
for a backfill, or when the stored closes are more than `DAILY_MAX` sessions behind. After that each session's
`ind_close_all_DDMMYYYY.csv` (NSE's archive; its Nifty IPO row appears from 18 Jul 2024) gives that day's close. A
first load also reads the daily files of the last `OVERLAP` sessions the history covers, to compare the two.

Load. One row a session, written once (`ipo.guard_benchmark` refuses a change): the daily file's close where there is
one, else the history's. `back_calculated` is true before the index's launch on 19 Jul 2024 (§5.6).

Checks, B blocking, W warning:
- (B) `files_read`: every history year and every daily file asked for was read and parsed;
- (B) `history_matches_daily`: on every date both carry, the closes agree within 0.05% (`index.overlap`), and a first
  load has at least one such date;
- (B) `sessions_covered`: every NSE session from the first stored close (2019 at the latest, where the calendar starts)
  to the last one read has a close, else the dates are named;
- (B) `unchanged`: a stored close re-read with a different value is named with both values (the guard would refuse it).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from ft import calendars
from ft.equity.guard import equity_due
from ft.ipo import index as ix
from ft.jobs.due import Due
from ft.jobs.fetch import FetchError
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register
from ft.jobs.tasks.equity_prices import CALENDAR, last_closed_session

SOURCE = "niftyindices"
NAME = "NIFTY IPO"
BASE_YEAR = 2017                                   # the index's base date is 2 Jan 2017
LAUNCH = date(2024, 7, 19)                         # closes before it are back-calculated
DAILY_FIRST = date(2024, 7, 18)                    # the first ind_close_all file with a Nifty IPO row
HISTORY_URL = "https://niftyindices.com/BackPage/getHistoricaldatatabletoString"
HISTORY_HEADERS = {"Content-Type": "application/json; charset=UTF-8", "X-Requested-With": "XMLHttpRequest",
                   "Origin": "https://niftyindices.com", "Referer": "https://niftyindices.com/reports/historical-data"}
DAILY_URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{:%d%m%Y}.csv"
DAILY_MAX = 20                                     # more sessions behind than this: read the history again
OVERLAP = 5
SHOWN = 12


def _names(items: list[str]) -> str:
    return ", ".join(items[:SHOWN]) + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def history_body(year: int, today: date) -> bytes:
    """The post for one calendar year, as niftyindices' own page sends it (Data Audit 03 §7 note on T7)."""
    a, b = date(year, 1, 1), min(date(year, 12, 31), today)
    cinfo = f"{{'name':'{NAME}','startDate':'{a:%d-%b-%Y}','endDate':'{b:%d-%b-%Y}','indexName':'{NAME}'}}"
    return json.dumps({"cinfo": cinfo}).encode()


@dataclass
class Fetched:
    now: datetime
    history: dict[date, tuple[Decimal, int]] = field(default_factory=dict)    # date -> (close, raw file)
    daily: dict[date, tuple[Decimal, int]] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    first_load: bool = False
    last: date | None = None                       # the last session asked for
    changed: list[str] = field(default_factory=list)


@register
class IpoBenchmark(Task):
    key = "ipo.benchmark"
    source = SOURCE

    def due(self, db, workflow: str, now: datetime | None = None) -> Due:
        return equity_due(db, self.key, workflow, super().due(db, workflow, now), requires="ipo.issue")

    # ------------------------------------------------------------------ fetch (no transaction)
    def fetch(self, ctx: Context) -> Fetched:
        f, db = ctx.fetcher, ctx.fetcher.db
        out = Fetched(ctx.now)
        last = min(ctx.until or date.max, last_closed_session(ctx.now))
        out.last = last
        stored = db.execute("select max(trade_date) from ipo.benchmark").fetchone()[0]
        out.first_load = stored is None
        behind = calendars.sessions(CALENDAR, stored + timedelta(days=1), last) if stored and stored < last else []
        if stored is None or ctx.since is not None or len(behind) > DAILY_MAX:
            first = max(BASE_YEAR, (ctx.since or date(BASE_YEAR, 1, 1)).year)
            for y in range(first, last.year + 1):
                try:
                    got = f.post(HISTORY_URL, history_body(y, last), source=SOURCE, record_url=f"{HISTORY_URL}#{NAME} {y}",
                                 headers=HISTORY_HEADERS, media_type="application/json", ext="json",
                                 content_date=min(date(y, 12, 31), last))
                    body = got.body if got.body is not None else f.read(got.raw_file_id)
                    closes = ix.parse_history(body)
                    if not closes and calendars.sessions(CALENDAR, date(y, 1, 1), min(date(y, 12, 31), last)):
                        out.failed.append(f"history {y}: no close in the reply")
                    for d, c in closes.items():
                        if d <= last:
                            out.history[d] = (c, got.raw_file_id)
                except (FetchError, ValueError) as e:
                    out.failed.append(f"history {y}: {str(e)[:100]}")
        days = set(behind) if stored else set()
        if out.history:
            top = max(out.history)
            days |= set(calendars.sessions(CALENDAR, top + timedelta(days=1), last)) if top < last else set()
            if out.first_load:
                covered = [d for d in sorted(out.history) if d >= DAILY_FIRST and calendars.is_session(CALENDAR, d)]
                days |= set(covered[-OVERLAP:])
        for d in sorted(x for x in days if x >= DAILY_FIRST):
            try:
                got = f.get(DAILY_URL.format(d), source=SOURCE, media_type="text/csv", ext="csv", content_date=d)
                body = got.body if got.body is not None else f.read(got.raw_file_id)
                closes = ix.parse_daily(body)
                if closes is None or d not in closes:
                    out.failed.append(f"{d}: the day's file has no Nifty IPO row for {d}")
                    continue
                out.daily[d] = (closes[d], got.raw_file_id)
            except (FetchError, ValueError) as e:
                out.failed.append(f"{d}: {str(e)[:100]}")
        return out

    # ------------------------------------------------------------------ load (one transaction)
    def load(self, tx, f: Fetched, task_run_id) -> int:
        if f.failed or ix.overlap({d: c for d, (c, _) in f.history.items()},
                                  {d: c for d, (c, _) in f.daily.items()}):
            return 0                                     # the checks fail the run; nothing is written
        stored = dict(tx.execute("select trade_date, close from ipo.benchmark").fetchall())
        rows = {**f.history, **f.daily}                  # the day's own file wins where both carry a date
        new = []
        for d, (c, raw) in sorted(rows.items()):
            if d in stored:
                if stored[d] != c:
                    f.changed.append(f"{d}: stored {stored[d]}, read {c}")
                continue
            new.append((d, c, d < LAUNCH, raw))
        if f.changed:
            return 0
        if new:
            tx.cursor().executemany(
                "insert into ipo.benchmark (trade_date, close, back_calculated, raw_file_id) values (%s, %s, %s, %s)", new)
        return len(new)

    # ------------------------------------------------------------------ checks (same transaction)
    def checks(self, tx, f: Fetched, task_run_id) -> list[Check]:
        out = [Check("files_read", not f.failed, _names(f.failed) if f.failed else
                     f"{len({r for _, r in f.history.values()})} history files, {len(f.daily)} daily files")]
        both = sorted(set(f.history) & set(f.daily))
        off = ix.overlap({d: f.history[d][0] for d in both}, {d: f.daily[d][0] for d in both})
        ok = not off and (both or not f.first_load or not f.history)
        out.append(Check("history_matches_daily", bool(ok), (
            "differ by more than 0.05%: " + _names([f"{d} ({f.history[d][0]} and {f.daily[d][0]})" for d in off])) if off
            else f"{len(both)} dates in both, within 0.05%" if both else
            "a first load read no date in both the history and a daily file" if f.first_load and f.history
            else "no date in both"))
        stored = dict(tx.execute("select trade_date, close from ipo.benchmark").fetchall())
        missing: list[str] = []
        if stored and f.last:
            first = max(min(stored), date(calendars.covered_years(CALENDAR)[0], 1, 1))
            missing = [str(d) for d in calendars.sessions(CALENDAR, first, min(f.last, max(stored))) if d not in stored]
        out.append(Check("sessions_covered", not missing, ("no close for " + _names(missing)) if missing else
                         f"{len(stored)} closes, {min(stored) if stored else '-'} to {max(stored) if stored else '-'}"))
        out.append(Check("unchanged", not f.changed, _names(f.changed) if f.changed else "no stored close differs"))
        return out
