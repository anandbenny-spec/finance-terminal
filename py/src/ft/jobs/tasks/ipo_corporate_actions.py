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

Factors, as `equity.corporate_actions` computes them (Spec 02A §5.2): the ratio's for a split, bonus or consolidation;
the ex-date's pre-open price over the previous close for a demerger; TERP for a rights issue. One ex-date's factors are
multiplied and checked against the closes either side (`actions.plausible`): passed, each is `applied`; else `held`,
with the reason. The closes are `ipo.price`'s where it keeps that day, else the stored NSE bhavcopy's; none is fetched.

Checks, B blocking, W warning:
- (B) `lists_read`: every request asked for was read as a JSON list;
- (B) `ratios_exact`: every split, bonus and consolidation factor equals its ratio exactly (12 places);
- (W) `route`: market-wide or per issue, and why;
- (W) `held`: the held factors with their reasons;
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

import httpx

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
MOVE = Decimal(5) / 3                    # up by two thirds, or down by 40%: a missing 1:1 bonus or 1:2 split halves the price


def _names(items: list[str]) -> str:
    return "; ".join(items[:SHOWN]) + (f"; and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def market_wide(rows: object, start: date, end: date) -> str | None:
    """None if `rows` reads as a market-wide reply for start..end, else why not."""
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return "the reply isn't a JSON list of actions"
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
                                      "to_date": f"{probe[1]:%d-%m-%Y}"}, reuse=backfill)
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
                    a, b = date(y, 1, 1), min(date(y, 12, 31), today)
                    if (a, b) == probe:
                        continue
                    try:
                        got, raw = self._get(f, {"index": "equities", "from_date": f"{a:%d-%m-%Y}",
                                                 "to_date": f"{b:%d-%m-%Y}"}, reuse=True)
                        bad = market_wide(got, a, b) if got else None
                        if bad and got:
                            out.failed.append(f"{y}: {bad}")
                            continue
                        self._keep(out, got, raw, by_key)
                    except (FetchError, ValueError) as e:
                        if self._refused(e, out, str(y)):
                            return out
                        out.failed.append(f"{y}: {str(e)[:80]}")
        elif not backfill:
            out.route = f"no market-wide read ({why}); a weekly run makes no per-issue requests"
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

    def _get(self, f, params: dict, reuse: bool = False) -> tuple[list, int]:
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
                if not isinstance(rows, list):
                    raise ValueError(f"the reply isn't a JSON list ({len(body)} bytes)")  # noqa: TRY004 - a page, not a type error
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

    def _factors(self, f, out: Fetched) -> None:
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
            p1 = self._close(f, out, iid, ex) if prev else None
            c0 = p0[1] if p0 else None
            c1, open1 = (p1[1], p1[0]) if p1 else (None, None)
            price_problem = ("the ex-date isn't a trading session" if prev is None
                             else f"no close on the previous session ({prev})" if c0 is None
                             else f"no close on the ex-date ({ex})" if c1 is None else None)
            rows = []
            for a in members:
                p, factor, problem = a.parsed, None, None
                if p.several:
                    problem = p.problem
                elif a.kind == "bonus" and p.ratio_new and p.ratio_old:
                    factor = ac.ratio_factor("bonus", ratio_new=p.ratio_new, ratio_old=p.ratio_old)
                elif a.kind in ("split", "consolidation") and p.face_value_old and p.face_value_new:
                    factor = ac.ratio_factor(a.kind, face_value_old=p.face_value_old, face_value_new=p.face_value_new)
                elif a.kind in ac.RATIO_KINDS:
                    problem = p.problem or "the ratio can't be read from the subject"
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
            for a, factor, problem in rows:
                reason = (problem or (f"another action on the same ex-date is held ({blocker[0].subject})"
                                      if blocker else None) or price_problem
                          or (None if check and check.passed else
                              f"the plausibility check failed: {check.reason}" if check else
                              "the factor can't be computed"))
                out.wants.append(Want(iid, ex, a.kind, a.subject, factor if factor and factor > 0 else None,
                                      "held" if reason else "applied", reason, a.raw_file_id))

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
        return n

    # ------------------------------------------------------------------ checks (same transaction)
    def checks(self, tx, f: Fetched, task_run_id) -> list[Check]:
        held = [f"{f.issues[w.issue_id].symbol} {w.ex_date} {w.kind}: {w.reason}" for w in f.wants
                if w.status == "held"]
        applied = sum(1 for w in f.wants if w.status == "applied")
        unread = list(dict.fromkeys(f.unread))
        moves = [f"{f.issues[i].symbol} {a} to {b} ({c0} to {c1}, {m:.2f} times)" for i, a, b, c0, c1, m in tx.execute(
            """with p as (select issue_id, trade_date, close, lag(trade_date) over w as d0, lag(close) over w as c0
                           from ipo.price where issue_id = any(%(ids)s) window w as (partition by issue_id order by trade_date)),
                    m as (select p.*, close / (c0 * coalesce((select exp(sum(ln(a.factor))) from ipo.corporate_action a
                                 where a.issue_id = p.issue_id and a.factor > 0 and a.ex_date > d0
                                   and a.ex_date <= p.trade_date), 1)) as x
                            from p where c0 > 0 and (%(since)s::date is null or p.trade_date >= %(since)s))
               select issue_id, d0, trade_date, c0, close, x from m where x > %(up)s or x < 1 / %(up)s
                order by trade_date, issue_id""", {"ids": list(f.issues), "since": f.since, "up": MOVE}).fetchall()]
        return [
            Check("lists_read", not f.failed, _names(f.failed) if f.failed else "every request read"),
            Check("ratios_exact", not f.inexact, _names(f.inexact) if f.inexact else "every ratio factor exact"),
            Check("route", True, f.route, blocking=False),
            Check("held", not held, (f"{applied} applied; held: " + _names(held)) if held
                  else f"{applied} applied, none held", blocking=False),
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
