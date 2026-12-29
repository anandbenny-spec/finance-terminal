"""ipo.corporate_actions: every listed IPO's price-changing corporate actions since its listing, each with its price
factor applied or held with its reason, into `ipo.corporate_action` (Spec 03 §4, §5.1, §5.5; job IPO-04, issue #688).
It writes only `ipo.corporate_action` (and the raw files and job records through the runner).

Fetch. NSE's corporate-actions API (`/api/corporates-corporateActions`, the homepage first for its cookies). Anand's
answer on #688 (27 Dec 2026): read once, paced and stored, after trying once for a date-range read. So a run first
asks for the whole market over one calendar year (`index=equities` with `from_date` and `to_date`, no symbol). If that
reply is a JSON list of many companies' actions, all dated inside the year, the market-wide read is used, one request a
year from the first listing year to today. Otherwise one request per issue, its symbol from its listing date to today,
at NSE's pace (CLAUDE.md §1). Which route was taken, and why, is the `route` check's detail. A backfill reads every
year, and reuses a reply it already stored the same day, so a repeat asks NSE for nothing again. A weekly run reads the
last `WEEKLY_BACK` days, market-wide only (it makes no per-company requests). A 403 that outlasts a fresh homepage visit
is NSE refusing: nothing more is asked for in that run, and it never falls back to one request per company.

Rows. An action belongs to an issue when its ISIN's first nine characters are the issue's (Spec 03 §3 item 12); a row
without an ISIN, from a per-issue read, belongs to that issue. Ex-dates before the listing day are left out. Kept: the
kinds with a price factor (split, bonus, consolidation, demerger, rights) and an "other" that may change the price; a
dividend, merger, buyback or meeting notice gets no row (returns are price only, §5.5).

A stored row that a later read of its ex-date no longer carries (NSE reworded or re-dated it) keeps no factor: `held`, so
one action is never applied twice. A weekly run whose window isn't read fails; so does a backfill year that reads nothing.

Factors, as `equity.corporate_actions` computes them (Spec 02A §5.2): the ratio's for a split, bonus or consolidation;
the ex-date's pre-open price over the previous close for a demerger; TERP for a rights issue. One ex-date's factors are
multiplied and checked against the closes either side (`actions.plausible`): passed, each is `applied`; else `held`,
with the reason. The closes are `ipo.price`'s where it keeps that day, else the stored NSE bhavcopy's; none is fetched.

Reviewed by hand (`config/ipo/corporate_actions.yaml`, every entry with its source). A release applies a ratio factor that
only the price check held, if it equals the record's own ratio and every action of that ex-date is released. An added action
is one missing from NSE's record: it passes through the same ratio and price checks, its reason starts with `ADDED`, its raw
file is the stored bhavcopy of the first session on the new shares, and it loses its factor once NSE's record has the action.

Checks, B blocking, W warning:
- (B) `lists_read`: every request asked for was read as a JSON list of actions, and every market-wide range held many;
- (B) `one_per_action`: no issue has two applied actions of one kind within `SAME_ACTION` days (a row re-dated from before
  a weekly run's window into it can't be seen to be gone: a backfill reads both dates);
- (W) `gone`: stored rows this run stopped applying, all named;
- (B) `ratios_exact`: every split, bonus and consolidation factor equals its ratio exactly (12 places);
- (W) `route`: market-wide or per issue, and why;
- (W) `held`: the held factors with their reasons;
- (W) `reviewed`: the releases and added actions used, and every reviewed entry the run found no use for, with why;
- (W) `unread_rows`: an issue's row that no rule reads (not a price kind, a dividend, a merger, a buyback or a notice), and
  a price-changing row under an issue's symbol with another company's ISIN, all named;
- (W) `unexplained_moves`: two neighbouring stored closes more than `MOVE` times apart once every stored factor between them
  is taken out, all named: a crash, or an action missing from NSE's record (AvenuesAI's 10-for-1 consolidation of October
  2026, found by hand on #688). A weekly run looks at its own window. A smaller missing action can't be told from trading;
- (W) `not_followed`: issues with no symbol to ask for, or no ISIN to match by.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import yaml

from ft import calendars
from ft.equity import actions as ac
from ft.equity import bhavcopy as bh
from ft.equity.guard import equity_due
from ft.jobs.due import Due
from ft.jobs.fetch import FetchError
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register
from ft.jobs.tasks.equity_corporate_actions import NSE_API, NSE_HEADERS, NSE_HOME, parse_day
from ft.jobs.tasks.equity_prices import CALENDAR, INDIA

ISSUER = 9
WEEKLY_BACK = timedelta(days=60)
MARKET_MIN_ROWS = 50                     # a market-wide year: at least this many rows from at least MARKET_MIN_SYMBOLS
MARKET_MIN_SYMBOLS = 20
KEEP = (*ac.PRICE_KINDS, "other")
SHOWN = 12
REVIEW_FILE = Path(__file__).resolve().parents[4] / "config" / "ipo" / "corporate_actions.yaml"
ADDED = "added by hand"                  # how an added action's reason starts, applied or held
RETIRED = f"{ADDED}, no longer used: its entry was removed or NSE's record now has the action"
GONE = "no longer in NSE's record: a later read of its ex-date doesn't carry this row"
SAME_ACTION = timedelta(days=30)         # NSE's row of the same kind this near an added action's ex-date is that action
MOVE = Decimal(5) / 3                    # up by two thirds, or down by 40%: a missing 1:1 bonus or 1:2 split halves the price


def _names(items: list[str]) -> str:
    return "; ".join(items[:SHOWN]) + (f"; and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def unexplained_moves(tx, ids: list[int], since: date | None = None) -> list[tuple]:
    """(issue, day, next stored day, close, close, ratio) where two neighbouring stored closes are more than `MOVE` times
    apart once every stored factor between them is taken out. `ipo.performance` holds the returns that cross one."""
    return tx.execute(
        """with p as (select issue_id, trade_date, close, lag(trade_date) over w as d0, lag(close) over w as c0
                       from ipo.price where issue_id = any(%(ids)s) window w as (partition by issue_id order by trade_date)),
                m as (select p.*, close / (c0 * coalesce((select exp(sum(ln(a.factor))) from ipo.corporate_action a
                             where a.issue_id = p.issue_id and a.factor > 0 and a.ex_date > d0
                               and a.ex_date <= p.trade_date), 1)) as x
                        from p where c0 > 0 and (%(since)s::date is null or p.trade_date >= %(since)s))
           select issue_id, d0, trade_date, c0, close, x from m where x > %(up)s or x < 1 / %(up)s
            order by trade_date, issue_id""", {"ids": ids, "since": since, "up": MOVE}).fetchall()


@dataclass(frozen=True)
class Reviewed:
    symbol: str
    ex_date: date
    kind: str
    factor: Decimal
    reason: str
    source: str
    approved: str
    subject: str | None = None           # an added action's
    resumed_on: date | None = None

    @property
    def name(self) -> str:
        return f"{self.symbol} {self.ex_date} {self.kind}"


def load_reviewed(path: Path | None = None) -> tuple[list[Reviewed], list[Reviewed]]:
    """(releases, added). A malformed entry fails the run: a review that silently didn't apply would leave prices unadjusted."""
    path = path or REVIEW_FILE
    raw = yaml.safe_load(path.read_text()) or {}
    if not isinstance(raw, dict) or set(raw) - {"releases", "added"}:
        raise ValueError(f"{path.name}: only `releases` and `added` are allowed at the top")
    out: dict[str, list[Reviewed]] = {"releases": [], "added": []}
    texts = ("symbol", "kind", "reason", "source", "approved")
    for part, got in out.items():
        need = {*texts, "ex_date", "factor"} | ({"subject"} if part == "added" else set())
        for n, e in enumerate(raw.get(part) or []):
            where = f"{path.name} {part}[{n}]"
            if not isinstance(e, dict) or need - set(e) or set(e) - need - ({"resumed_on"} if part == "added" else set()):
                raise ValueError(f"{where}: keys are {', '.join(sorted(need))}")
            for k in need - {"ex_date", "factor"}:
                if not isinstance(e[k], str) or not e[k].strip():
                    raise ValueError(f"{where}: {k} is missing")
            for k in ("ex_date", "resumed_on"):
                if k in e and type(e[k]) is not date:
                    raise ValueError(f"{where}: {k} isn't a date (yyyy-mm-dd)")
            if e["kind"] not in ac.RATIO_KINDS:
                raise ValueError(f"{where}: kind is one of {', '.join(ac.RATIO_KINDS)}")
            factor = Decimal(str(e["factor"])) if type(e["factor"]) in (int, float) else None
            if factor is None or not factor.is_finite() or factor <= 0:
                raise ValueError(f"{where}: factor must be a number above 0")
            r = Reviewed(e["symbol"], e["ex_date"], e["kind"], ac.q(factor), " ".join(e["reason"].split()),
                         " ".join(e["source"].split()), " ".join(e["approved"].split()),
                         ac.clean(e["subject"]) if part == "added" else None, e.get("resumed_on"))
            if any(x.name == r.name for x in got):
                raise ValueError(f"{where}: {r.name} is there twice")
            if part == "added":
                if r.resumed_on and r.resumed_on < r.ex_date:
                    raise ValueError(f"{where}: resumed_on is before the ex-date")
                p = ac.parse_subject(r.subject)
                if p.kind != r.kind or p.problem or _ratio(p) != r.factor:
                    raise ValueError(f"{where}: the subject doesn't give a {r.kind} of factor {r.factor.normalize():f}")
            got.append(r)
    return out["releases"], out["added"]


def _ratio(p: ac.Parsed) -> Decimal | None:
    """A split's, bonus's or consolidation's factor from its own numbers; None if they can't be read."""
    if p.kind == "bonus" and p.ratio_new and p.ratio_old:
        return ac.ratio_factor("bonus", ratio_new=p.ratio_new, ratio_old=p.ratio_old)
    if p.kind in ("split", "consolidation") and p.face_value_old and p.face_value_new:
        return ac.ratio_factor(p.kind, face_value_old=p.face_value_old, face_value_new=p.face_value_new)
    return None


def unreadable(rows: object) -> str | None:
    """None if `rows` reads as a list of actions, else why not. A reply whose fields NSE renamed must not read as
    "no actions"."""
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return "the reply isn't a JSON list of actions"
    lost = sum(1 for r in rows if parse_day(r.get("exDate")) is None or not ac.clean(str(r.get("subject") or "")))
    return f"{lost} of {len(rows)} rows have no ex-date or subject" if lost * 2 > len(rows) else None


def market_wide(rows: object, start: date, end: date) -> str | None:
    """None if `rows` reads as a market-wide reply for start..end, else why not."""
    if why := unreadable(rows):
        return why
    symbols = {str(r.get("symbol") or "") for r in rows} - {""}
    if len(rows) < MARKET_MIN_ROWS or len(symbols) < MARKET_MIN_SYMBOLS:
        return f"{len(rows)} rows from {len(symbols)} companies (a market-wide year needs {MARKET_MIN_ROWS} from " \
               f"{MARKET_MIN_SYMBOLS})"
    days = [parse_day(r.get("exDate")) for r in rows]
    outside = [d for d in days if d is None or not (start <= d <= end)]
    if outside:
        return f"{len(outside)} of {len(rows)} ex-dates aren't inside {start} to {end}"
    return None


@dataclass
class Issue:
    id: int
    symbol: str
    now_symbol: str | None
    isin: str | None
    listed: date

    @property
    def key(self) -> str | None:
        return self.isin[:ISSUER] if self.isin else None


@dataclass
class Action:
    issue_id: int
    ex_date: date
    kind: str
    subject: str
    parsed: ac.Parsed
    raw_file_id: int
    added: Reviewed | None = None        # an action added by hand, missing from NSE's record


@dataclass
class Want:
    issue_id: int
    ex_date: date
    kind: str
    subject: str
    factor: Decimal | None
    status: str
    reason: str | None
    raw_file_id: int


@dataclass
class Fetched:
    now: datetime
    route: str = ""
    issues: dict[int, Issue] = field(default_factory=dict)
    actions: list[Action] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    not_followed: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    since: date | None = None            # a weekly run's first ex-date; None on a backfill, which looks at every price
    closes: dict[tuple[int, date], tuple[Decimal | None, Decimal]] = field(default_factory=dict)  # (open, close)
    wants: list[Want] = field(default_factory=list)
    inexact: list[str] = field(default_factory=list)
    reviewed: list[str] = field(default_factory=list)    # reviewed entries used
    unused: list[str] = field(default_factory=list)      # reviewed entries not used, with why
    waiting: set[tuple] = field(default_factory=set)     # added actions this run couldn't build: a stored row stays
    gone: list[str] = field(default_factory=list)        # NSE rows this run stopped applying


@register
class IpoCorporateActions(Task):
    key = "ipo.corporate_actions"
    source = "nse"

    def due(self, db, workflow: str, now: datetime | None = None) -> Due:
        return equity_due(db, self.key, workflow, super().due(db, workflow, now), requires="ipo.issue")

    # ------------------------------------------------------------------ fetch (no transaction)
    def fetch(self, ctx: Context) -> Fetched:
        f, db = ctx.fetcher, ctx.fetcher.db
        out = Fetched(ctx.now)
        self.releases, added = load_reviewed()
        today = self.today = ctx.now.astimezone(INDIA).date()
        backfill = ctx.workflow == "backfill"
        first_year = calendars.covered_years(CALENDAR)[0]
        for r in db.execute("""select id, symbol, now_symbol, isin, listed_on from ipo.issue
                                where status = 'listed' and listed_on is not null order by listed_on, id""").fetchall():
            i = Issue(*r)
            if i.listed.year < first_year:
                continue
            if i.key is None:
                out.not_followed.append(f"{i.symbol}: no ISIN to match its actions by")
                continue
            out.issues[i.id] = i
        by_key = {}
        for i in out.issues.values():
            by_key.setdefault(i.key, []).append(i)
        self._warm(f)
        if not out.issues:
            out.route = "no issue to read"
            return out
        start = min(i.listed for i in out.issues.values()) if backfill else today - WEEKLY_BACK
        out.since = None if backfill else start
        probe = (date(max(start.year, today.year - 1), 1, 1), date(max(start.year, today.year - 1), 12, 31))
        if not backfill:
            probe = (start, today)
        try:
            rows, raw = self._get(f, {"index": "equities", "from_date": f"{probe[0]:%d-%m-%Y}",
                                      "to_date": f"{probe[1]:%d-%m-%Y}"}, reuse=backfill, wide=probe)
            why = market_wide(rows, *probe)
        except (FetchError, ValueError) as e:
            if self._refused(e, out, "the market-wide request"):
                return out
            rows, raw, why = [], None, f"the market-wide request failed: {str(e)[:80]}"
        if why is None:
            out.route = f"market-wide: {probe[0]} to {probe[1]} gave {len(rows)} rows, so one request a year"
            self._keep(out, rows, raw, by_key)
            if backfill:
                for y in range(start.year, today.year + 1):
                    b = min(date(y, 12, 31), today)
                    a = min(date(y, 1, 1), b - WEEKLY_BACK)    # early January too asks for a range that can't be empty
                    if (a, b) == probe:
                        continue
                    try:
                        got, raw = self._get(f, {"index": "equities", "from_date": f"{a:%d-%m-%Y}",
                                                 "to_date": f"{b:%d-%m-%Y}"}, reuse=True, wide=(a, b))
                        bad = market_wide(got, a, b)
                        if bad:
                            out.failed.append(f"{y}: {bad}")
                            continue
                        self._keep(out, got, raw, by_key)
                    except (FetchError, ValueError) as e:
                        if self._refused(e, out, str(y)):
                            return out
                        out.failed.append(f"{y}: {str(e)[:80]}")
        elif not backfill:                   # the window is all a weekly run reads: unread, the run has read nothing
            out.route = f"no market-wide read ({why}); a weekly run makes no per-issue requests"
            out.failed.append(f"the weekly window {probe[0]} to {probe[1]} wasn't read: {why}")
        else:
            out.route = f"per issue: the market-wide request for {probe[0]} to {probe[1]} gave {why}"
            for i in out.issues.values():
                symbol = i.now_symbol or i.symbol
                try:
                    got, raw = self._get(f, {"index": "equities", "symbol": symbol,
                                             "from_date": f"{i.listed:%d-%m-%Y}", "to_date": f"{today:%d-%m-%Y}"},
                                         reuse=True)
                except (FetchError, ValueError) as e:
                    if self._refused(e, out, symbol):
                        return out
                    out.failed.append(f"{symbol}: {str(e)[:80]}")
                    continue
                self._keep(out, got, raw, by_key, only=i)
        if not out.failed:                   # else the load rolls back: no stored file is read for its factors
            self._add(f, out, added)
            self._factors(f, out)
        return out

    @staticmethod
    def _refused(e: Exception, out: Fetched, what: str) -> bool:
        if getattr(e, "status", None) != 403:
            return False
        out.failed.append(f"NSE refused {what} (HTTP 403), so nothing more was asked for")
        return True

    @staticmethod
    def _warm(f) -> None:
        try:
            f.http.get(NSE_HOME, record_url=NSE_HOME, stats=f.counts)
        except FetchError:
            pass

    def _get(self, f, params: dict, reuse: bool = False, wide: tuple[date, date] | None = None) -> tuple[list, int]:
        kept = f.stored(str(httpx.URL(NSE_API, params=params)), source="nse") if reuse else None
        if kept is not None and kept.fetched_at.astimezone(INDIA).date() != self.today:
            kept = None
        for attempt in (1, 2):
            try:
                got = kept or f.get(NSE_API, source="nse", params=params, headers=NSE_HEADERS, conditional=False,
                            media_type="application/json", ext="json")
                body = got.body if got.body is not None else f.read(got.raw_file_id)
                rows = json.loads(body)
                if isinstance(rows, dict) and isinstance(rows.get("data"), list):
                    rows = rows["data"]
                why = unreadable(rows)
                if kept is not None and attempt == 1 and (why or (wide and market_wide(rows, *wide))):
                    kept = None                          # a stored reply that doesn't read: ask again
                    continue
                if why:
                    raise ValueError(f"{why} ({len(body)} bytes)")
                return rows, got.raw_file_id
            except FetchError as e:
                if attempt == 2 or e.status not in (401, 403):
                    raise
                kept = None
            except json.JSONDecodeError:
                kept = None                              # a stored page: ask again
                if attempt == 2:
                    raise ValueError("the reply isn't JSON") from None
            self._warm(f)
        raise AssertionError("unreachable")

    @staticmethod
    def _keep(out: Fetched, rows: list, raw: int, by_key: dict, only: Issue | None = None) -> None:
        by_symbol = {x: i for i in out.issues.values() for x in (i.symbol, i.now_symbol) if x}
        seen = {(a.issue_id, a.ex_date, ac.clean(a.subject).lower()) for a in out.actions}
        for r in rows:
            if not isinstance(r, dict):
                continue
            isin = str(r.get("isin") or "").strip().upper()
            if isin:
                matches = by_key.get(isin[:ISSUER], [])
                if only is not None:
                    matches = [m for m in matches if m.id == only.id]
            else:
                matches = [only] if only is not None else []
            ex = parse_day(r.get("exDate"))
            subject = ac.clean(str(r.get("subject") or ""))
            if ex is None or not subject:
                out.unread += [f"{i.symbol}: a row with no ex-date or subject" for i in matches]
                continue
            p = ac.parse_subject(subject, _face(r.get("faceVal")))
            named = by_symbol.get(str(r.get("symbol") or "").strip())
            if p.kind in ac.PRICE_KINDS and not matches and named is not None and ex > named.listed:
                out.unread.append(f"{named.symbol} {ex}: {subject} (ISIN {isin or 'not given'}, not the issue's)")
            if p.kind not in KEEP or (p.kind == "other" and not p.restructuring):
                if p.kind == "other" and not p.notice:
                    out.unread += [f"{i.symbol} {ex}: {subject}" for i in matches if ex > i.listed]
                continue
            for i in matches:
                if ex <= i.listed:
                    continue
                k = (i.id, ex, subject.lower())
                if k in seen:
                    continue
                seen.add(k)
                out.actions.append(Action(i.id, ex, p.kind, subject, p, raw))

    def _close(self, f, out: Fetched, iid: int, d: date) -> tuple[Decimal | None, Decimal] | None:
        """The issue's (open, close) on session `d`: `ipo.price`'s row, which holds the file's own figures, else the stored
        bhavcopy's. None if neither has it."""
        if (iid, d) in out.closes:
            return out.closes[(iid, d)]
        row = f.db.execute("select open, close from ipo.price where issue_id = %s and trade_date = %s", (iid, d)).fetchone()
        if row is not None:
            out.closes[(iid, d)] = row
            return row
        got = f.stored(bh.url_for("NSE", d)[1], source="nse")
        if got is None:
            return None
        try:
            bhav = bh.parse_bhavcopy(f.read(got.raw_file_id))
            picked = bh.pick_rows(bhav)
        except bh.BhavError:
            return None
        key = out.issues[iid].key
        found = [r for r in picked.values() if r.isin and r.isin[:ISSUER] == key]
        if len(found) != 1:
            return None
        out.closes[(iid, d)] = (found[0].open, found[0].close)
        return out.closes[(iid, d)]

    @staticmethod
    def _in_view(out: Fetched, r: Reviewed) -> bool:
        return out.since is None or r.ex_date >= out.since

    @staticmethod
    def _add(f, out: Fetched, added: list[Reviewed]) -> None:
        """The added actions of this run's window, each beside NSE's own unless NSE's record has it by now."""
        for r in added:
            if not IpoCorporateActions._in_view(out, r):
                continue
            found = [i for i in out.issues.values() if r.symbol in (i.symbol, i.now_symbol) and i.listed < r.ex_date]
            if len(found) != 1:
                out.unused.append(f"{r.name}: {len(found)} listed issues have the symbol")
                continue
            iid = found[0].id
            days = [a.ex_date for a in out.actions if a.issue_id == iid and a.kind == r.kind]
            days += [d for (d,) in f.db.execute("""select ex_date from ipo.corporate_action where issue_id = %s and kind = %s
                      and coalesce(not starts_with(reason, %s), true) and reason is distinct from %s""",
                                             (iid, r.kind, ADDED, GONE)).fetchall()]
            if any(abs(d - r.ex_date) <= SAME_ACTION for d in days):
                out.unused.append(f"{r.name}: NSE's record has it now, so its row is used; delete the entry")
                continue
            first = r.resumed_on or r.ex_date
            got = f.stored(bh.url_for("NSE", first)[1], source="nse")
            if got is None:
                out.waiting.add((iid, r.ex_date, r.kind, r.subject))
                out.unused.append(f"{r.name}: no stored NSE price file for {first}")
                continue
            out.actions.append(Action(iid, r.ex_date, r.kind, r.subject, ac.parse_subject(r.subject), got.raw_file_id, r))

    def _factors(self, f, out: Fetched) -> None:
        releases = {(i.id, r.ex_date, r.kind): r for r in self.releases for i in out.issues.values()
                    if r.symbol in (i.symbol, i.now_symbol)}
        unused = {r.name: "no split, bonus or consolidation of that date is held by the price check"
                  for r in self.releases if self._in_view(out, r)}
        groups: dict[tuple[int, date], list[Action]] = {}
        for a in out.actions:
            groups.setdefault((a.issue_id, a.ex_date), []).append(a)
        for (iid, ex), members in sorted(groups.items()):
            prev = None
            try:
                prev = calendars.previous_session(CALENDAR, ex) if calendars.is_session(CALENDAR, ex) else None
            except calendars.CalendarYearError:
                prev = None
            p0 = self._close(f, out, iid, prev) if prev else None
            first = next((a.added.resumed_on for a in members if a.added and a.added.resumed_on), ex)
            p1 = self._close(f, out, iid, first) if prev else None
            c0 = p0[1] if p0 else None
            c1, open1 = (p1[1], p1[0]) if p1 else (None, None)
            price_problem = ("the ex-date isn't a trading session" if prev is None
                             else f"no close on the previous session ({prev})" if c0 is None
                             else f"no close on the ex-date ({ex})" if c1 is None and first == ex
                             else f"no close on the day trading resumed ({first})" if c1 is None else None)
            rows = []
            for a in members:
                p, factor, problem = a.parsed, None, None
                if p.several:
                    problem = p.problem
                elif a.kind in ac.RATIO_KINDS:
                    factor = _ratio(p)
                    problem = None if factor is not None else p.problem or "the ratio can't be read from the subject"
                elif a.kind == "demerger":
                    if not open1 or c0 is None or open1 >= c0:
                        problem = "no pre-open price below the previous close on the ex-date"
                    else:
                        factor = ac.preopen_factor(open1, c0)
                elif a.kind == "rights":
                    if not (p.ratio_new and p.ratio_old and p.rights_price):
                        problem = p.problem or "the rights ratio or price can't be read from the subject"
                    elif c0 is not None and p.rights_price < c0:
                        factor = ac.terp_factor(c0, p.ratio_new, p.ratio_old, p.rights_price)
                    elif c0 is not None:
                        problem = "the rights price is at or above the previous close: no price effect to adjust for"
                else:
                    problem = "a restructuring none of the methods covers: held for a reviewed method"
                rows.append((a, factor, problem))
                if a.kind in ac.RATIO_KINDS and factor is not None:
                    want = (p.face_value_new / p.face_value_old if a.kind != "bonus"
                            else p.ratio_old / (p.ratio_new + p.ratio_old))
                    if ac.q(want) != factor:
                        out.inexact.append(f"{out.issues[iid].symbol} {ex}: {factor} against {want}")
            check = None
            if not price_problem and all(x[1] is not None for x in rows):
                check = ac.plausible(c0, c1, ac.product([x[1] for x in rows]))
            blocker = next((x for x in rows if x[2]), None)
            named = [releases.get((iid, ex, a.kind)) for a, _, _ in rows]
            failed = check is not None and not check.passed
            released = failed and all(r is not None and r.factor == x[1] for r, x in zip(named, rows, strict=True))
            for r, x in zip(named, rows, strict=True):
                if r is None or not failed:
                    continue
                if released:
                    unused.pop(r.name, None)
                    out.reviewed.append(f"{r.name} released")
                else:
                    unused[r.name] = (f"its factor {r.factor.normalize():f} isn't the record's {x[1].normalize():f}"
                                      if r.factor != x[1] else "another action held on that ex-date isn't released")
            for (a, factor, problem), release in zip(rows, named, strict=True):
                held = (problem or (f"another action on the same ex-date is held ({blocker[0].subject})"
                                      if blocker else None) or price_problem
                          or (None if check and check.passed else
                              f"the plausibility check failed: {check.reason}" if check else
                              "the factor can't be computed"))
                reason = held
                if released:
                    held = None
                    reason = f"released by review ({check.reason}): {release.reason}. Source: {release.source}. " \
                             f"Approved: {release.approved}"
                elif a.added:
                    r = a.added
                    reason = f"{ADDED}{f', held ({held})' if held else ''}: {r.reason}. Source: {r.source}. Approved: {r.approved}"
                    out.reviewed.append(f"{r.name} added ({c0} on {prev} to {c1} on {first})")
                out.wants.append(Want(iid, ex, a.kind, a.subject, factor if factor and factor > 0 else None,
                                      "held" if held else "applied", reason, a.raw_file_id))
        out.unused += [f"{k}: {v}" for k, v in unused.items()]

    # ------------------------------------------------------------------ load (one transaction)
    def load(self, tx, f: Fetched, task_run_id) -> int:
        if f.failed or f.inexact:
            return 0
        stored = {(i, d, k, s): (fac, st, rs) for i, d, k, s, fac, st, rs in tx.execute(
            "select issue_id, ex_date, kind, subject, factor, status, reason from ipo.corporate_action").fetchall()}
        n = 0
        for w in f.wants:
            k = (w.issue_id, w.ex_date, w.kind, w.subject)
            if k not in stored:
                tx.execute("""insert into ipo.corporate_action (issue_id, ex_date, kind, subject, factor, status, reason,
                                                               raw_file_id) values (%s, %s, %s, %s, %s, %s, %s, %s)""",
                           (w.issue_id, w.ex_date, w.kind, w.subject, w.factor, w.status, w.reason, w.raw_file_id))
                n += 1
            elif stored[k] != (w.factor, w.status, w.reason):
                tx.execute("""update ipo.corporate_action set factor = %s, status = %s, reason = %s
                               where issue_id = %s and ex_date = %s and kind = %s and subject = %s""",
                           (w.factor, w.status, w.reason, *k))
                n += 1
        wanted = {(w.issue_id, w.ex_date, w.kind, w.subject) for w in f.wants} | f.waiting
        # A stored row this run should have found and didn't keeps no factor (the job role can't delete here): NSE reworded
        # or re-dated it, or an added row's entry went or NSE's own row replaces it. Only rows the run read for: an issue it
        # followed, and on a weekly run an ex-date inside its window.
        for k, (_, _, reason) in stored.items():
            if k in wanted or k[0] not in f.issues or (f.since is not None and k[1] < f.since):
                continue
            why = RETIRED if (reason or "").startswith(ADDED) else GONE
            if reason == why:
                continue
            n += tx.execute("""update ipo.corporate_action set factor = null, status = 'held', reason = %s
                                where issue_id = %s and ex_date = %s and kind = %s and subject = %s""",
                            (why, *k)).rowcount
            if why == GONE:
                f.gone.append(f"{f.issues[k[0]].symbol} {k[1]} {k[2]}: {k[3]}")
        return n

    # ------------------------------------------------------------------ checks (same transaction)
    def checks(self, tx, f: Fetched, task_run_id) -> list[Check]:
        held = [f"{f.issues[w.issue_id].symbol} {w.ex_date} {w.kind}: {w.reason}" for w in f.wants
                if w.status == "held"]
        applied = sum(1 for w in f.wants if w.status == "applied")
        unread = list(dict.fromkeys(f.unread))
        moves = [f"{f.issues[i].symbol} {a} to {b} ({c0} to {c1}, {m:.2f} times)" for i, a, b, c0, c1, m in unexplained_moves(tx, list(f.issues), f.since)]
        twice = [f"{f.issues[i].symbol} {kind} {a} and {b}" for i, kind, a, b in tx.execute(
            """select a.issue_id, a.kind, a.ex_date, b.ex_date from ipo.corporate_action a
                 join ipo.corporate_action b on b.issue_id = a.issue_id and b.kind = a.kind
                  and (b.ex_date, b.subject) > (a.ex_date, a.subject) and b.ex_date - a.ex_date <= %s
                where a.status = 'applied' and b.status = 'applied' and a.issue_id = any(%s)
                order by a.ex_date, a.issue_id""", (SAME_ACTION.days, list(f.issues))).fetchall()]
        return [
            Check("lists_read", not f.failed, _names(f.failed) if f.failed else "every request read"),
            Check("ratios_exact", not f.inexact, _names(f.inexact) if f.inexact else "every ratio factor exact"),
            Check("one_per_action", not twice, ("applied twice, so a backfill must read both dates: " + _names(twice))
                  if twice else "no action applied twice"),
            Check("route", True, f.route, blocking=False),
            Check("gone", not f.gone, ("no longer in NSE's record, so no factor: " + "; ".join(f.gone)) if f.gone
                  else "every stored row read again is still there", blocking=False),
            Check("held", not held, (f"{applied} applied; held: " + _names(held)) if held
                  else f"{applied} applied, none held", blocking=False),
            Check("reviewed", not f.unused, "; ".join(
                [", ".join(f.reviewed) or "no reviewed entry used"] + (["not used: " + "; ".join(f.unused)] if f.unused else [])),
                blocking=False),
            Check("unread_rows", not unread, "; ".join(unread) if unread else "every row of an issue read", blocking=False),
            Check("unexplained_moves", not moves, "; ".join(moves) if moves
                  else "no stored price moves by two thirds up or 40% down without an action", blocking=False),
            Check("not_followed", not f.not_followed, _names(f.not_followed) if f.not_followed
                  else "every issue followed", blocking=False),
        ]


def _face(v) -> Decimal | None:
    try:
        d = Decimal(str(v).strip())
    except Exception:  # noqa: BLE001 - an unreadable face value is simply not given
        return None
    return d if d.is_finite() and d > 0 else None
