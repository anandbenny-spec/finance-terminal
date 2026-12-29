"""ipo.performance: each listed IPO's returns, its price lines against the two indexes, and the statistics (Spec 03 §5.5
to §5.7; job IPO-05, issue #713). The arithmetic is `ft/ipo/returns.py`; this task reads the stored rows, calls it and
stores what comes back. It asks no outside site for anything. It writes `ipo.return_value`, `ipo.statistic` and the three
`rel` columns of `ipo.price`, and nothing else.

As of. Returns run to the newest session that `ipo.benchmark`, `ipo.price` and the Nifty 50 (`yf.^NSEI`) all have, so no
company price is set against an older index value (§5.1), and a late file never passes for a missing session. They also
stop at the day `ipo.corporate_actions` last succeeded (weekly): past it a bonus or rights issue may be unread, and would
show as a fall. A listing
gain needs no index: an issue listed after that session still counts in the yearly statistics.

Not compared (§5.2). An issue gets a listing gain and returns only when its first price on NSE is its first price
anywhere: it isn't marked "Listed on BSE first", and its listing-day row's PREV_CLOSE is within 0.5% of the final price
(`ipo_listing_prices.first_listed_elsewhere`, the rule IPO-04 warns with). The rule is applied to the stored prices here,
so an issue nobody has marked yet is held too. With a final price but no listing-day row or PREV_CLOSE the rule can't be
checked, and the issue is held as well. **Such an issue has no `ipo.return_value` rows, and every other listed issue has
18: a page shows a listing gain only where the rows exist** (IPO-08). It still counts as an issue in the statistics.

Held. A corporate action without a checked factor, and a price move no action explains
(`ipo_corporate_actions.unexplained_moves`), hold every return that crosses them, and the price line from there on. A
retired action (NSE dropped, re-dated or reworded it, or a hand entry went) holds nothing only where an applied action of
the same kind is within `SAME_ACTION` days: that is its replacement. Without one it holds, as nobody knows it didn't happen.

Total subscription is the final book's (§5.7). An issue without one, AWL and HGINFRA among them, is counted under "none".

Window. Returns and statistics always cover every issue. On a backfill, `since` and `until` limit only the price lines, by
listing date: a first load rewrites every price row, so it is run in parts and the space of one part serves the next.

Checks, B blocking, W warning:
- (B) `inputs`: the two indexes and the prices each have rows;
- (B) `rows_whole`: each listed issue has its 18 rows, or is not compared and has none;
- (B) `stats_add_up`: the years, and the subscription groups, each add up to the listed issues;
- (W) `as_of`: the newest session of each input, when they differ by more than `STALE` sessions;
- (W) `not_compared`: every issue without a listing gain and returns, with why, never cut short;
- (W) `held`: every issue with a held return, with the action or move that holds it, never cut short;
- (W) `no_nifty_50`: how many returns have no Nifty 50 beside them.
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import astuple, dataclass, field
from datetime import date, datetime
from decimal import Decimal

from ft import calendars
from ft.equity.guard import equity_due
from ft.ipo import returns as rt
from ft.jobs.due import Due
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register
from ft.jobs.tasks.equity_prices import CALENDAR, INDIA, last_closed_session
from ft.jobs.tasks.ipo_corporate_actions import GONE, RETIRED, SAME_ACTION, unexplained_moves
from ft.jobs.tasks.ipo_listing_prices import first_listed_elsewhere, prev_close_exceptions

INDEX = "yf.^NSEI"
STALE = 5                                          # sessions between the newest and the oldest input before it is named
ROWS = len(rt.HORIZONS) * len(rt.BASES)
STAT_FIELDS = ("issues", "money", "money_issues", "n_gain", "median_open", "median_close", "share_below_open",
               "share_below_close", "n", "ended", "mean", "median", "median_nifty_50", "median_excess", "share_ahead",
               "share_below_listing", "share_below_issue")
RETURN_FIELDS = ("on_date", "state", "value", "nifty_ipo", "nifty_50", "excess_nifty_ipo", "excess_nifty_50")


@dataclass(frozen=True)
class Issue:
    id: int
    symbol: str
    listed: date
    final_price: Decimal | None
    bse_first: bool
    rupees: Decimal | None
    times: Decimal | None                          # the final book's total
    open: Decimal | None                           # the listing-day row's
    close: Decimal | None
    prev_close: Decimal | None


@dataclass
class Fetched:
    now: datetime
    since: date | None = None                      # listing dates whose price lines this run writes; None: all
    until: date | None = None
    issues: list[Issue] = field(default_factory=list)
    newest: dict[str, date | None] = field(default_factory=dict)
    last: date | None = None
    not_compared: dict[int, str] = field(default_factory=dict)
    held: dict[int, list[str]] = field(default_factory=dict)
    returns: dict[int, list[rt.ReturnRow]] = field(default_factory=dict)


def why_not_compared(i: Issue, known: Mapping[str, str]) -> str | None:
    """Why the issue gets no listing gain and no returns (§5.2), or None when it does."""
    if i.bse_first:
        return "listed on BSE first"
    if i.final_price is None:
        return None                                # nothing to check against: no gain, but returns from the listing close
    if i.prev_close is None:
        return "no listing-day PREV_CLOSE to check the final price against"
    if i.symbol not in known and first_listed_elsewhere(i.prev_close, i.final_price):
        return f"listing-day PREV_CLOSE {i.prev_close} against a final price of {i.final_price}"
    return None


def filled(levels: Mapping[date, Decimal], days: list[date]) -> dict[date, Decimal]:
    """Each session's level, or the latest one at most `rt.LOOKBACK` sessions earlier (§5.5)."""
    out, seen = {}, None
    for n, d in enumerate(days):
        if d in levels:
            seen = n
        if seen is not None and n - seen <= rt.LOOKBACK:
            out[d] = levels[days[seen]]
    return out


def segments(listed: date, close: Decimal | None,
             factors: Iterable[tuple[date, Decimal | None]]) -> list[tuple[date, Decimal | None]]:
    """(from this date, the listing close times every factor so far): the divisor of the price line. None once a factor
    is unchecked, and throughout without a listing-day close."""
    out, base = [(listed, close)], close
    for ex, factor in sorted(factors, key=lambda x: x[0]):
        base = None if base is None or factor is None else base * factor
        if out[-1][0] == ex:
            out[-1] = (ex, base)
        else:
            out.append((ex, base))
    return out


@register
class IpoPerformance(Task):
    key = "ipo.performance"
    actions_task = "ipo.corporate_actions"

    def due(self, db, workflow: str, now: datetime | None = None) -> Due:
        return equity_due(db, self.key, workflow, super().due(db, workflow, now), requires="ipo.issue")

    def fetch(self, ctx: Context) -> Fetched:
        """Nothing to fetch. The rows are read in the load's transaction, so they all belong to one moment."""
        window = ctx.workflow == "backfill"
        return Fetched(ctx.now, ctx.since if window else None, ctx.until if window else None)

    # ------------------------------------------------------------------ load (one transaction)
    def load(self, tx, f: Fetched, task_run_id) -> int:
        f.issues = [Issue(*r) for r in tx.execute(
            """select i.id, i.symbol, i.listed_on, i.final_price, i.bse_first, i.issue_rupees,
                      (select s.times from ipo.subscription s join ipo.subscription_book b using (issue_id, book_date)
                        where s.issue_id = i.id and s.is_final and s.category = 'total' and b.state = 'ok'),
                      p.open, p.close, p.prev_close
                 from ipo.issue i left join ipo.price p on p.issue_id = i.id and p.trade_date = i.listed_on
                where i.status = 'listed' and i.listed_on <= %s order by i.listed_on, i.id""",
            (last_closed_session(f.now),)).fetchall()]
        ipo = dict(tx.execute("select trade_date, close from ipo.benchmark").fetchall())
        n50 = dict(tx.execute("""select o.obs_date, o.value from core.observation o join core.series s on s.id = o.series_id
                                  where s.key = %s and o.value > 0""", (INDEX,)).fetchall())
        f.newest = {"Nifty IPO": max(ipo, default=None), "Nifty 50": max(n50, default=None),
                    "prices": tx.execute("select max(trade_date) from ipo.price").fetchone()[0],
                    "corporate actions": self._actions_read(tx)}
        if not f.issues or None in f.newest.values():
            return 0
        f.last = min(f.newest.values())
        known = prev_close_exceptions()
        f.not_compared = {i.id: why for i in f.issues if (why := why_not_compared(i, known))}
        first = date(calendars.covered_years(CALENDAR)[0], 1, 1)
        days = calendars.sessions(CALENDAR, first, max(f.last, f.issues[-1].listed))
        factors = self._factors(tx, f)
        self._returns(tx, f, days, factors, ipo, n50)
        return (self._write_returns(tx, f) + self._write_statistics(tx, self._statistics(f))
                + self._write_lines(tx, f, days, factors, ipo, n50))

    def _actions_read(self, tx) -> date | None:
        at = tx.execute("select max(started_at) from ops.task_run where task_key = %s and status = 'success'",
                        (self.actions_task,)).fetchone()[0]
        return None if at is None else at.astimezone(INDIA).date()

    @staticmethod
    def _factors(tx, f: Fetched) -> dict[int, list[tuple[date, Decimal | None]]]:
        """Each issue's price factors after its listing day; None where the change isn't checked, with why in `f.held`."""
        out: dict[int, list[tuple[date, Decimal | None]]] = {i.id: [] for i in f.issues}
        listed = {i.id: i.listed for i in f.issues}
        rows = tx.execute("""select issue_id, ex_date, kind, factor, status, coalesce(reason = any(%s), false)
                               from ipo.corporate_action order by issue_id, ex_date, kind""", ([GONE, RETIRED],)).fetchall()
        applied = [(iid, kind, ex) for iid, ex, kind, _, status, _ in rows if status == "applied"]
        for iid, ex, kind, factor, status, retired in rows:
            if iid not in out or ex <= listed[iid]:
                continue
            if retired and any(i == iid and k == kind and abs(d - ex) <= SAME_ACTION for i, k, d in applied):
                continue
            out[iid].append((ex, factor if status == "applied" else None))
            if status != "applied" and ex <= f.last:
                f.held.setdefault(iid, []).append(f"{kind} of {ex} " + ("gone from NSE's record, with no replacement"
                                                  if retired else "without a checked factor"))
        for iid, a, b, *_ in unexplained_moves(tx, list(out)):
            out[iid].append((b, None))
            if b <= f.last:
                f.held.setdefault(iid, []).append(f"unexplained move {a} to {b}")
        return out

    @staticmethod
    def _returns(tx, f: Fetched, days: list[date], factors, ipo, n50) -> None:
        at = {d: n for n, d in enumerate(days)}
        upto = bisect_right(days, f.last)
        # only the closes a horizon can use are read: each horizon's session, the LOOKBACK before it, and the last one
        want: list[tuple[int, date]] = []
        for i in f.issues:
            n = at[i.listed]
            ends = [n, n + rt.M1, n + rt.M3, n + rt.M6]
            ends += [bisect_right(days, rt.anniversary_date(i.listed, y)) - 1 for y in (1, 2, 3, 4, 5)]
            want += [(i.id, days[k]) for k in {k for e in ends for k in range(max(n, e - rt.LOOKBACK), e + 1) if k < upto}]
        closes: dict[int, dict[date, Decimal]] = {i.id: {} for i in f.issues}
        for iid, d, c in tx.execute(
                """select p.issue_id, p.trade_date, p.close from ipo.price p
                     join unnest(%s::bigint[], %s::date[]) w(i, d) on w.i = p.issue_id and w.d = p.trade_date
                   union
                   (select distinct on (issue_id) issue_id, trade_date, close from ipo.price
                     where trade_date <= %s order by issue_id, trade_date desc)""",
                ([w[0] for w in want], [w[1] for w in want], f.last)).fetchall():
            if iid in closes:
                closes[iid][d] = c
        for i in f.issues:
            n = at[i.listed]
            out = i.id in f.not_compared           # no figures, but its horizons still pass: "old enough", without a return
            mine = days[max(0, n - rt.LOOKBACK - 1):max(upto, n + 1)]
            near = {d for d in mine}
            f.returns[i.id] = rt.returns(
                sessions=mine, listed_on=i.listed, issue_price=None if out else i.final_price,
                closes={} if out else closes[i.id], factors=[] if out else factors[i.id],
                nifty_ipo={d: v for d, v in ipo.items() if d in near}, nifty_50={d: v for d, v in n50.items() if d in near})

    @staticmethod
    def _statistics(f: Fetched) -> dict[tuple[str, str, int], dict]:
        gains, years = [], []
        for i in f.issues:
            g = rt.listing_gains(None if i.id in f.not_compared else i.final_price, i.open, i.close)
            gains.append(rt.GainRow(i.listed, g.gain_open, g.gain_close, i.times, i.rupees))
            by = {(r.base, r.horizon): r for r in f.returns[i.id]}
            points = {}
            for y in (1, 2, 3, 4, 5):
                r = by["listing_close", f"y{y}"]
                points[y] = rt.YearPoint(r.state, r.value, by["issue", f"y{y}"].value, r.nifty_50)
            years.append(rt.IssueYears(i.listed, points))
        out: dict[tuple[str, str, int], dict] = {}
        for kind, rows in (("year", rt.by_year(gains)), ("bucket", rt.by_subscription(gains))):
            for r in rows:
                out[kind, r.key, 0] = vars(r)
        for r in rt.horizon_stats(years):
            out["horizon", r.key, r.year] = vars(r)
        for n, r in enumerate(rt.early_lead(years)):
            out["lead", r.group, r.year] = {**vars(r), "sort": n}
        return out

    # ------------------------------------------------------------------ writes: only what differs from the stored rows
    @staticmethod
    def _write_returns(tx, f: Fetched) -> int:
        want = {(iid, r.base, r.horizon): astuple(r)[2:] for iid, rows in f.returns.items()
                if iid not in f.not_compared for r in rows}
        have = {tuple(r[:3]): tuple(r[3:]) for r in tx.execute(
            f"select issue_id, base, horizon, {', '.join(RETURN_FIELDS)} from ipo.return_value").fetchall()}
        gone = [k for k in have if k not in want]
        changed = [(*k, *v) for k, v in want.items() if have.get(k) != v]
        with tx.cursor() as cur:
            if gone:
                cur.executemany("delete from ipo.return_value where issue_id = %s and base = %s and horizon = %s", gone)
            if changed:
                cur.executemany(
                    f"""insert into ipo.return_value (issue_id, base, horizon, {', '.join(RETURN_FIELDS)})
                        values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) on conflict (issue_id, base, horizon) do update
                        set {', '.join(f'{c} = excluded.{c}' for c in RETURN_FIELDS)}""", changed)
        return len(gone) + len(changed)

    @staticmethod
    def _write_statistics(tx, stats: dict[tuple[str, str, int], dict]) -> int:
        cols = ("sort", *STAT_FIELDS)
        want = {k: tuple(v.get(c) for c in cols) for k, v in stats.items()}
        have = {tuple(r[:3]): tuple(r[3:]) for r in tx.execute(
            f"select kind, key, years_after, {', '.join(cols)} from ipo.statistic").fetchall()}
        gone = [k for k in have if k not in want]
        changed = [(*k, *v) for k, v in want.items() if have.get(k) != v]
        with tx.cursor() as cur:
            if gone:
                cur.executemany("delete from ipo.statistic where kind = %s and key = %s and years_after = %s", gone)
            if changed:
                cur.executemany(
                    f"""insert into ipo.statistic (kind, key, years_after, {', '.join(cols)})
                        values ({', '.join(['%s'] * (3 + len(cols)))}) on conflict (kind, key, years_after) do update
                        set {', '.join(f'{c} = excluded.{c}' for c in cols)}""", changed)
        return len(gone) + len(changed)

    @staticmethod
    def _write_lines(tx, f: Fetched, days: list[date], factors, ipo, n50) -> int:
        """§5.6's three lines, each 100 on the listing day, worked out in the database: no price row is sent to and fro."""
        upto = days[:bisect_right(days, f.last)]
        i_level, n_level = filled(ipo, upto), filled(n50, upto)
        seg = []
        for i in f.issues:
            if (f.since and i.listed < f.since) or (f.until and i.listed > f.until):
                continue
            seg.append((i.id, date.min, i.listed, None, None, None))   # rows before the listing day have no line
            parts = segments(i.listed, None if i.id in f.not_compared else i.close, factors[i.id])
            for k, (start, base) in enumerate(parts):
                end = parts[k + 1][0] if k + 1 < len(parts) else date.max
                shown = i.id not in f.not_compared and i.close is not None
                seg.append((i.id, start, end, base, i_level.get(i.listed) if shown else None,
                            n_level.get(i.listed) if shown else None))
        return tx.execute(
            """update ipo.price p set rel = v.rel, nifty_ipo_rel = v.ipo, nifty_50_rel = v.n50
                 from (select p.issue_id, p.trade_date,
                              case when p.trade_date <= %s then round(100 * p.close / s.base, 4) end as rel,
                              round(100 * l.ipo / s.ipo0, 4) as ipo, round(100 * l.n50 / s.n500, 4) as n50
                         from ipo.price p
                         join unnest(%s::bigint[], %s::date[], %s::date[], %s::numeric[], %s::numeric[], %s::numeric[])
                              s(issue_id, a, b, base, ipo0, n500)
                           on s.issue_id = p.issue_id and p.trade_date >= s.a and p.trade_date < s.b
                         left join unnest(%s::date[], %s::numeric[], %s::numeric[]) l(d, ipo, n50) on l.d = p.trade_date) v
                where v.issue_id = p.issue_id and v.trade_date = p.trade_date
                  and (p.rel, p.nifty_ipo_rel, p.nifty_50_rel) is distinct from (v.rel, v.ipo, v.n50)""",
            (f.last, *([s[k] for s in seg] for k in range(6)), upto, [i_level.get(d) for d in upto],
             [n_level.get(d) for d in upto])).rowcount

    # ------------------------------------------------------------------ checks (same transaction)
    def checks(self, tx, f: Fetched, task_run_id) -> list[Check]:
        empty = [k for k, d in f.newest.items() if d is None]
        out = [Check("inputs", bool(f.issues) and not empty, "no rows: " + ", ".join(empty or ["listed issues"])
                     if empty or not f.issues else f"{len(f.issues)} listed issues, returns to {f.last}")]
        if f.last is None:
            return out
        name = {i.id: f"{i.symbol} ({i.listed})" for i in f.issues}
        rows = dict(tx.execute("select issue_id, count(*) from ipo.return_value group by 1").fetchall())
        wrong = [f"{n}: {rows.get(i, 0)}" for i, n in name.items() if rows.get(i, 0) != (0 if i in f.not_compared else ROWS)]
        wrong += [f"issue {i}: {n}, not listed" for i, n in rows.items() if i not in name]
        out.append(Check("rows_whole", not wrong, "; ".join(wrong[:12]) if wrong else
                         f"{len(name) - len(f.not_compared)} issues with {ROWS} rows, {len(f.not_compared)} with none"))
        sums = dict(tx.execute("select kind, sum(issues) from ipo.statistic where kind in ('year', 'bucket') group by 1").fetchall())
        off = {k: sums.get(k) for k in ("year", "bucket") if sums.get(k) != len(name)}
        out.append(Check("stats_add_up", not off, f"{off} against {len(name)} listed issues" if off
                         else f"the years and the subscription groups each add up to {len(name)}"))
        behind = len(calendars.sessions(CALENDAR, f.last, max(f.newest.values()))) - 1
        ends = ", ".join(f"{k} {d}" for k, d in f.newest.items())
        out.append(Check("as_of", behind <= STALE, f"returns to {f.last}; newest: {ends}", blocking=False))
        out.append(Check("not_compared", not f.not_compared, "; ".join(
            f"{name[i]}: {why}" for i, why in f.not_compared.items()) or "every listed issue compared", blocking=False))
        held = [f"{name[i]}: {', '.join(why)}" for i, why in f.held.items() if i not in f.not_compared]
        out.append(Check("held", not held, "; ".join(held) or "no return held", blocking=False))
        bare, ok = tx.execute("""select count(*) filter (where nifty_50 is null), count(*) from ipo.return_value
                                  where state = 'ok'""").fetchone()
        out.append(Check("no_nifty_50", not bare, f"{bare} of {ok} returns have no Nifty 50 beside them", blocking=False))
        return out
