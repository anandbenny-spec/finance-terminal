"""IPO returns, listing gains and the cohort figures. No database and no network.

Every figure is a Decimal. A float, an int or any other non-Decimal is rejected rather than converted. Ratios
are rounded once, at the end, to 6 places, half-even. A rounded zero is positive zero. A missing figure is None,
never zero.

`returns` builds 18 rows: for each horizon, base "issue" then "listing_close". Horizons, in order, are m1 (21
sessions after the listing day), m3 (63), m6 (126), y1 to y5, and latest. The listing day is session 0 of that
count, not necessarily the first session in the list. y1 to y5 are the last session on or before the 1st to 5th
anniversary. 29 February becomes 28 February in a year that has no 29 February, and stays 29 February in a leap
year. latest is the last close strictly after the listing day.

The company return is close / (base x F) - 1. F is the product of the factors with an ex-date after the listing
day and on or before the horizon date (the same window as a share-factor span). An empty product is 1. A factor
of None in that window means it has not been checked, and the row is held. The issue base is the issue price.
The listing-close base is the close on the listing day itself. An index return is the index at the horizon
divided by the index at the start, minus 1. For the issue base the start is the session before the listing day.
For the listing close the start is the listing day. Excess is the company return minus that index return, taken
from the unrounded numbers. A session with no price, or no index level, uses the latest level at most 5 sessions
earlier. The company never uses a close from before the listing day; an index may. Levels are read on session
dates only. on_date is the horizon session, or for latest the date of that last close, and None when that
session does not exist yet.

The state is the first that applies. "no_issue_price": the issue base and the price is None. "pending": the
horizon session is after the last session, or the anniversary date is after the last session, or latest has no
close after the listing day. "ended", and never for latest: the last close on or after the listing day is more
than 20 sessions before the last session, and more than 5 sessions before the horizon. Exactly 20, or exactly 5,
is not enough. "held": a factor of None in the window, or an ex-date after the close used and up to the horizon (a halt across a share
change: the factor would be set against a price from before it). "missing": no close in the lookback, or no listing-day
close for the listing-close base. Otherwise "ok". Only "ok" carries a company return. One missing index leaves
that index and its excess None and leaves the rest of an ok row in place. Any other state carries no figures.

ValueError if the listing day is not a session, the sessions are not strictly ascending dates, or any price,
index level or known factor is not a finite Decimal above zero.

`listing_gains` is the open and the close each divided by the issue price, minus 1, to 6 places. None where an
input is None. A later split is not applied: there is no factor argument. A price that is present and not above
zero raises ValueError.

`by_year` groups by the listing year, oldest first, with sort 0, 1, 2. `by_subscription` always returns five
rows, even when a bucket has no issues: "lt3" below 3, "3to10" from 3 to below 10, "10to50" from 10 to below 50,
"ge50" from 50, "none" where the subscription is None, sort 0 to 4. Exactly 3, exactly 10 and exactly 50 fall in
3to10, 10to50 and ge50. n_gain counts rows with both gains. The four gain figures use only those rows and are
None when n_gain is below 5. Below means strictly under zero. An even count's median is the mean of the middle
two. money sums the rupees that are present, to 6 places, and is None when none are; money_issues counts them.
A rupee amount of zero is present.

`horizon_stats` starts with key "all" (sort 0), then each listing year that still has a row, newest first.
For each key, years 1 to 5, leaving out a year on which every issue in that key is pending. A listing year whose
five years are all left out is absent, and sort does not leave a hole for it. issues counts every state except
pending. ended counts "ended". n counts "ok" with a value and a Nifty 50 return. The figures use only those n
rows and are None when n is below 5. Excess is the listing-close value minus Nifty 50. Ahead is an excess above
zero. Below is a value, or the issue-base value, strictly under zero. share_below_issue uses only the n rows
that have an issue-base value, and is None when none of them do.

`early_lead` always returns 8 rows: "ahead" then "behind", for years 2 to 5. An issue is kept only when year 1
is "ok" with a value and a Nifty 50 return. It is ahead when that value minus Nifty 50 is above zero, and behind
otherwise, including a tie at zero. From year 1 to year k the company return is (1 + value_k) / (1 + value_1) - 1
and the index return is the same form on Nifty 50. after is the company return minus the index return. n counts
issues where both can be computed. A base of 1 + return equal to zero cannot be computed and is not counted.
ended counts "ended" at year k, including issues that are not in n. The share and the median are None when n is
below 10. The share is the fraction of the n issues whose after is above zero.
"""
from __future__ import annotations

import calendar
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from itertools import pairwise

PLACES = Decimal("0.000001")   # ratios, shares and money, half-even, rounded once at the end
ZERO = Decimal("0.000000")
LOOKBACK = 5                   # a missing session may use a level at most this many sessions earlier
ENDED_GAP = 20                 # more than this many sessions before the last session, the close has stopped
M1, M3, M6 = 21, 63, 126
MIN_GAIN = 5                   # medians and shares need at least this many rows with both gains
MIN_COHORT = 5                 # horizon figures need at least this many ok rows with Nifty 50
MIN_LEAD = 10                  # early-lead figures need at least this many computed paths
SUB_3, SUB_10, SUB_50 = Decimal(3), Decimal(10), Decimal(50)
HORIZONS = ("m1", "m3", "m6", "y1", "y2", "y3", "y4", "y5", "latest")
BASES = ("issue", "listing_close")
STATES = frozenset({"no_issue_price", "pending", "ended", "held", "missing", "ok"})
BUCKETS = (("lt3", 0), ("3to10", 1), ("10to50", 2), ("ge50", 3), ("none", 4))
_CONTEXT = Context(prec=34, rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class ReturnRow:
    """One base at one horizon. Figures are set only when state is "ok"."""
    base: str
    horizon: str
    on_date: date | None
    state: str
    value: Decimal | None
    nifty_ipo: Decimal | None
    nifty_50: Decimal | None
    excess_nifty_ipo: Decimal | None
    excess_nifty_50: Decimal | None


@dataclass(frozen=True)
class ListingGains:
    """Open and close against the issue price, with no later factor applied."""
    gain_open: Decimal | None
    gain_close: Decimal | None


@dataclass(frozen=True)
class GainRow:
    """One listing, as `by_year` and `by_subscription` read it."""
    listed_on: date
    gain_open: Decimal | None
    gain_close: Decimal | None
    total_times: Decimal | None
    rupees: Decimal | None


@dataclass(frozen=True)
class CohortRow:
    """One listing year, or one subscription bucket."""
    key: str
    sort: int
    issues: int
    money: Decimal | None
    money_issues: int
    n_gain: int
    median_open: Decimal | None
    median_close: Decimal | None
    share_below_open: Decimal | None
    share_below_close: Decimal | None


@dataclass(frozen=True)
class YearPoint:
    """The listing-close row at one anniversary, plus the issue base's value."""
    state: str
    value: Decimal | None
    from_issue: Decimal | None
    nifty_50: Decimal | None


@dataclass(frozen=True)
class IssueYears:
    """One issue's five anniversary points. `years` is keyed 1 to 5."""
    listed_on: date
    years: Mapping[int, YearPoint]


@dataclass(frozen=True)
class HorizonRow:
    """One cohort at one anniversary year."""
    key: str
    sort: int
    year: int
    issues: int
    n: int
    ended: int
    mean: Decimal | None
    median: Decimal | None
    median_nifty_50: Decimal | None
    median_excess: Decimal | None
    share_ahead: Decimal | None
    share_below_listing: Decimal | None
    share_below_issue: Decimal | None


@dataclass(frozen=True)
class LeadRow:
    """Issues that led, or trailed, Nifty 50 in year 1, measured again at a later year."""
    group: str
    year: int
    n: int
    ended: int
    share_ahead: Decimal | None
    median_excess: Decimal | None


@dataclass(frozen=True)
class _When:
    """A resolved horizon. pending horizons have no session and no on_date."""
    name: str
    pending: bool
    on_date: date | None
    session: int | None


def returns(*, sessions: Iterable[date], listed_on: date, issue_price: Decimal | None,
            closes: Mapping[date, Decimal], factors: Iterable[tuple[date, Decimal | None]],
            nifty_ipo: Mapping[date, Decimal], nifty_50: Mapping[date, Decimal]) -> list[ReturnRow]:
    """Eighteen rows, two bases by nine horizons. Keyword arguments only."""
    days = _sessions(sessions)
    listed = _date(listed_on, "listing day")
    where = {day: index for index, day in enumerate(days)}
    if listed not in where:
        raise ValueError("listing day is not a session")
    price = None if issue_price is None else _above_zero(issue_price, "issue price")
    close_levels = _levels(closes, "close")
    actions = _factors(factors)
    ipo_levels = _levels(nifty_ipo, "nifty ipo")
    n50_levels = _levels(nifty_50, "nifty 50")
    with localcontext(_CONTEXT):
        return _rows(days, where[listed], price, close_levels, actions, ipo_levels, n50_levels)


def listing_gains(issue_price: Decimal | None, open_: Decimal | None, close: Decimal | None) -> ListingGains:
    """Each price over the issue price, minus 1. None stays None. No split adjustment."""
    _maybe_price(issue_price, "issue price")
    _maybe_price(open_, "open")
    _maybe_price(close, "close")
    if issue_price is None:
        return ListingGains(None, None)
    with localcontext(_CONTEXT):
        return ListingGains(_gain(open_, issue_price), _gain(close, issue_price))


def by_year(rows: Iterable[object]) -> list[CohortRow]:
    """One row per listing year that appears, oldest first."""
    grouped: dict[int, list[GainRow]] = {}
    for row in _gain_rows(rows):
        grouped.setdefault(row.listed_on.year, []).append(row)
    with localcontext(_CONTEXT):
        return [_cohort(str(year), sort, grouped[year]) for sort, year in enumerate(sorted(grouped))]


def by_subscription(rows: Iterable[object]) -> list[CohortRow]:
    """All five subscription buckets, in bucket order, including empty ones."""
    grouped: dict[str, list[GainRow]] = {key: [] for key, _sort in BUCKETS}
    for row in _gain_rows(rows):
        grouped[_bucket(row.total_times)].append(row)
    with localcontext(_CONTEXT):
        return [_cohort(key, sort, grouped[key]) for key, sort in BUCKETS]


def horizon_stats(issues: Iterable[object]) -> list[HorizonRow]:
    """Cohorts for years 1 to 5. A year that is pending for every issue in the key is left out."""
    cleaned = _issue_years(issues)
    years = sorted({issue.listed_on.year for issue in cleaned}, reverse=True)
    groups: list[tuple[str, list[IssueYears]]] = [("all", cleaned)]
    groups.extend((str(year), [issue for issue in cleaned if issue.listed_on.year == year]) for year in years)
    out: list[HorizonRow] = []
    with localcontext(_CONTEXT):
        sort = 0
        for key, group in groups:
            rows = [_horizon(key, sort, year, [issue.years[year] for issue in group]) for year in (1, 2, 3, 4, 5)]
            kept = [row for row in rows if row is not None]
            if not kept:
                continue
            out.extend(kept)
            sort += 1
    return out


def early_lead(issues: Iterable[object]) -> list[LeadRow]:
    """Eight rows. The path from year 1 to a later year, for issues that led or trailed in year 1."""
    ahead: list[IssueYears] = []
    behind: list[IssueYears] = []
    for issue in _issue_years(issues):
        group = _year1_group(issue.years[1])
        if group == "ahead":
            ahead.append(issue)
        elif group == "behind":
            behind.append(issue)
    with localcontext(_CONTEXT):
        return [_lead(group, year, members) for group, members in (("ahead", ahead), ("behind", behind))
                for year in (2, 3, 4, 5)]


# ---------------------------------------------------------------------------------------- returns
def _rows(days: list[date], listing: int, issue_price: Decimal | None, closes: Mapping[date, Decimal],
          factors: list[tuple[date, Decimal | None]], nifty_ipo: Mapping[date, Decimal],
          nifty_50: Mapping[date, Decimal]) -> list[ReturnRow]:
    horizons = _horizons(days, listing, closes)
    listing_close = _level(closes, days, listing, listing)
    last_close = _last_close(closes, days, listing, strictly_after=False)
    out: list[ReturnRow] = []
    for horizon in horizons:
        for base in BASES:
            out.append(_row(base, horizon, days, listing, issue_price, listing_close, last_close, closes,
                             factors, nifty_ipo, nifty_50))
    return out


def _row(base: str, horizon: _When, days: list[date], listing: int, issue_price: Decimal | None,
         listing_close: Decimal | None, last_close: int | None, closes: Mapping[date, Decimal],
         factors: list[tuple[date, Decimal | None]], nifty_ipo: Mapping[date, Decimal],
         nifty_50: Mapping[date, Decimal]) -> ReturnRow:
    blank = ReturnRow(base, horizon.name, horizon.on_date, "ok", None, None, None, None, None)
    if base == "issue" and issue_price is None:
        return _blank(blank, "no_issue_price")
    if horizon.pending or horizon.session is None or horizon.on_date is None:
        return _blank(blank, "pending")
    session = horizon.session
    on_date = horizon.on_date
    if horizon.name != "latest" and _stopped(last_close, session, len(days) - 1):
        return _blank(blank, "ended")
    factor = _product(factors, days[listing], on_date)
    if factor is None:
        return _blank(blank, "held")
    close = _level(closes, days, session, listing)
    if close is not None:
        traded = _level_day(closes, days, session, listing)
        if any(traded < ex <= on_date for ex, _ in factors):
            return _blank(blank, "held")          # the close is from before a share change that the factor counts
    base_price = issue_price if base == "issue" else listing_close
    if base_price is None or close is None:
        return _blank(blank, "missing")
    value = close / (base_price * factor) - 1
    start = listing - 1 if base == "issue" else listing
    ipo = _index_return(nifty_ipo, days, session, start)
    n50 = _index_return(nifty_50, days, session, start)
    return ReturnRow(base, horizon.name, on_date, "ok", _round(value),
                      None if ipo is None else _round(ipo), None if n50 is None else _round(n50),
                      None if ipo is None else _round(value - ipo), None if n50 is None else _round(value - n50))


def _blank(row: ReturnRow, state: str) -> ReturnRow:
    """A state other than ok carries the horizon date and no figures."""
    return ReturnRow(row.base, row.horizon, row.on_date, state, None, None, None, None, None)


def _horizons(days: list[date], listing: int, closes: Mapping[date, Decimal]) -> list[_When]:
    found = [_offset(name, offset, days, listing) for name, offset in (("m1", M1), ("m3", M3), ("m6", M6))]
    listed = days[listing]
    found.extend(_anniversary(f"y{year}", year, days, listed) for year in (1, 2, 3, 4, 5))
    found.append(_latest(days, listing, closes))
    return found


def _offset(name: str, offset: int, days: list[date], listing: int) -> _When:
    index = listing + offset
    if index >= len(days):
        return _When(name, True, None, None)
    return _When(name, False, days[index], index)


def _anniversary(name: str, years: int, days: list[date], listed: date) -> _When:
    """The last session on or before the anniversary. Pending once the anniversary is still in the future."""
    anniversary = anniversary_date(listed, years)
    if anniversary > days[-1]:
        return _When(name, True, None, None)
    index = bisect_right(days, anniversary) - 1
    return _When(name, False, days[index], index)


def anniversary_date(listed: date, years: int) -> date:
    """The calendar anniversary. 29 February moves to 28 February when the later year has no 29 February."""
    year = listed.year + years
    day = 28 if listed.month == 2 and listed.day == 29 and not calendar.isleap(year) else listed.day
    return date(year, listed.month, day)


def _latest(days: list[date], listing: int, closes: Mapping[date, Decimal]) -> _When:
    index = _last_close(closes, days, listing, strictly_after=True)
    if index is None:
        return _When("latest", True, None, None)
    return _When("latest", False, days[index], index)


def _last_close(closes: Mapping[date, Decimal], days: list[date], listing: int, *, strictly_after: bool) -> int | None:
    """The latest session with a close. latest itself ignores the listing day; the ended check does not."""
    floor = listing + 1 if strictly_after else listing
    for index in range(len(days) - 1, floor - 1, -1):
        if days[index] in closes:
            return index
    return None


def _stopped(last_close: int | None, horizon: int, last_session: int) -> bool:
    """The company had stopped before this horizon, so the missing close is not a hole in a live series."""
    if last_close is None:
        return False
    return last_session - last_close > ENDED_GAP and horizon - last_close > LOOKBACK


def _product(factors: list[tuple[date, Decimal | None]], listed: date, horizon: date) -> Decimal | None:
    """The product on (listed, horizon]. None when a factor in that window is unchecked."""
    product = Decimal(1)
    for ex_date, factor in factors:
        if listed < ex_date <= horizon:
            if factor is None:
                return None
            product *= factor
    return product


def _level_day(levels: Mapping[date, Decimal], days: list[date], target: int, floor: int) -> date:
    """The session `_level` takes its value from. Only for a call where `_level` found one."""
    return next(days[i] for i in range(target, max(floor, target - LOOKBACK) - 1, -1) if levels.get(days[i]) is not None)


def _level(levels: Mapping[date, Decimal], days: list[date], target: int, floor: int) -> Decimal | None:
    """The level on the session, or the latest one at most LOOKBACK sessions earlier, and not before floor."""
    if target < floor:
        return None
    start = max(floor, target - LOOKBACK)
    for index in range(target, start - 1, -1):
        found = levels.get(days[index])
        if found is not None:
            return found
    return None


def _index_return(levels: Mapping[date, Decimal], days: list[date], horizon: int, start: int) -> Decimal | None:
    """Index at the horizon over index at the start, minus 1. None when either end is missing."""
    if start < 0:
        return None
    begin = _level(levels, days, start, 0)
    end = _level(levels, days, horizon, 0)
    if begin is None or end is None:
        return None
    return end / begin - 1


# ---------------------------------------------------------------------------------------- gains
def _gain(price: Decimal | None, issue_price: Decimal | None) -> Decimal | None:
    if price is None or issue_price is None:
        return None
    return _round(price / issue_price - 1)


def _gain_rows(rows: Iterable[object]) -> list[GainRow]:
    if isinstance(rows, (str, bytes)) or not isinstance(rows, Iterable):
        raise ValueError("rows are not a list")  # noqa: TRY004 — a bad row list is ValueError, with the other rejected input
    return [_gain_row(row) for row in rows]


def _gain_row(row: object) -> GainRow:
    if not isinstance(row, GainRow):
        row = GainRow(getattr(row, "listed_on", None), getattr(row, "gain_open", None),
                       getattr(row, "gain_close", None), getattr(row, "total_times", None),
                       getattr(row, "rupees", None))
    return GainRow(_date(row.listed_on, "listed_on"), _decimal(row.gain_open, "gain_open"),
                    _decimal(row.gain_close, "gain_close"), _decimal(row.total_times, "total_times"),
                    _decimal(row.rupees, "rupees"))


def _bucket(times: Decimal | None) -> str:
    if times is None:
        return "none"
    if times < SUB_3:
        return "lt3"
    if times < SUB_10:
        return "3to10"
    if times < SUB_50:
        return "10to50"
    return "ge50"


def _cohort(key: str, sort: int, rows: list[GainRow]) -> CohortRow:
    present = [row.rupees for row in rows if row.rupees is not None]
    both = [row for row in rows if row.gain_open is not None and row.gain_close is not None]
    money = None if not present else _round(sum(present, Decimal(0)))
    if len(both) < MIN_GAIN:
        return CohortRow(key, sort, len(rows), money, len(present), len(both), None, None, None, None)
    opens = [row.gain_open for row in both if row.gain_open is not None]
    closes = [row.gain_close for row in both if row.gain_close is not None]
    return CohortRow(key, sort, len(rows), money, len(present), len(both), _round(_median(opens)),
                      _round(_median(closes)), _share(sum(1 for value in opens if value < 0), len(both)),
                      _share(sum(1 for value in closes if value < 0), len(both)))


# ---------------------------------------------------------------------------------------- cohorts
def _issue_years(issues: Iterable[object]) -> list[IssueYears]:
    if isinstance(issues, (str, bytes)) or not isinstance(issues, Iterable):
        raise ValueError("issues are not a list")  # noqa: TRY004 — a bad issue list is ValueError, with the other rejected input
    return [_issue(issue) for issue in issues]


def _issue(issue: object) -> IssueYears:
    if not isinstance(issue, IssueYears):
        issue = IssueYears(getattr(issue, "listed_on", None), getattr(issue, "years", None))
    years = issue.years
    if isinstance(years, (str, bytes)) or not isinstance(years, Mapping):
        raise ValueError("years is not a mapping")  # noqa: TRY004 — a bad year map is ValueError, with the other rejected input
    if {key for key in years if type(key) is int} != {1, 2, 3, 4, 5} or len(years) != 5:
        raise ValueError("years must be 1 to 5")
    return IssueYears(_date(issue.listed_on, "listed_on"), {year: _point(years[year]) for year in (1, 2, 3, 4, 5)})


def _point(point: object) -> YearPoint:
    if not isinstance(point, YearPoint):
        point = YearPoint(getattr(point, "state", None), getattr(point, "value", None),
                           getattr(point, "from_issue", None), getattr(point, "nifty_50", None))
    if point.state not in STATES:
        raise ValueError("state is not a return state")
    return YearPoint(point.state, _decimal(point.value, "value"), _decimal(point.from_issue, "from_issue"),
                      _decimal(point.nifty_50, "nifty 50"))


def _horizon(key: str, sort: int, year: int, points: list[YearPoint]) -> HorizonRow | None:
    if not points or all(point.state == "pending" for point in points):
        return None
    usable = [point for point in points if point.state == "ok" and point.value is not None and point.nifty_50 is not None]
    n = len(usable)
    issues = sum(1 for point in points if point.state != "pending")
    ended = sum(1 for point in points if point.state == "ended")
    if n < MIN_COHORT:
        return HorizonRow(key, sort, year, issues, n, ended, None, None, None, None, None, None, None)
    values = [point.value for point in usable if point.value is not None]
    nifty = [point.nifty_50 for point in usable if point.nifty_50 is not None]
    excess = [value - level for value, level in zip(values, nifty, strict=True)]
    from_issue = [point.from_issue for point in usable if point.from_issue is not None]
    return HorizonRow(
        key, sort, year, issues, n, ended, _round(_mean(values)), _round(_median(values)), _round(_median(nifty)),
        _round(_median(excess)), _share(sum(1 for value in excess if value > 0), n),
        _share(sum(1 for value in values if value < 0), n),
        _share(sum(1 for value in from_issue if value < 0), len(from_issue)))


def _year1_group(point: YearPoint) -> str | None:
    """Ahead only when year 1 beat Nifty 50. A tie, or a missing index, is not ahead."""
    if point.state != "ok" or point.value is None or point.nifty_50 is None:
        return None
    return "ahead" if point.value - point.nifty_50 > 0 else "behind"


def _lead(group: str, year: int, members: list[IssueYears]) -> LeadRow:
    ended = sum(1 for issue in members if issue.years[year].state == "ended")
    afters = [after for issue in members if (after := _after(issue.years[1], issue.years[year])) is not None]
    if len(afters) < MIN_LEAD:
        return LeadRow(group, year, len(afters), ended, None, None)
    return LeadRow(group, year, len(afters), ended, _share(sum(1 for value in afters if value > 0), len(afters)),
                    _round(_median(afters)))


def _after(year1: YearPoint, later: YearPoint) -> Decimal | None:
    """The excess return from year 1 to the later year. None when either leg is missing or a base is zero."""
    if (later.state != "ok" or later.value is None or later.nifty_50 is None or year1.value is None
            or year1.nifty_50 is None):
        return None
    company_base = Decimal(1) + year1.value
    index_base = Decimal(1) + year1.nifty_50
    if company_base == 0 or index_base == 0:
        return None
    company = (Decimal(1) + later.value) / company_base - 1
    index = (Decimal(1) + later.nifty_50) / index_base - 1
    return company - index


def _mean(values: list[Decimal]) -> Decimal:
    return sum(values, Decimal(0)) / Decimal(len(values))


def _median(values: list[Decimal]) -> Decimal:
    """The middle value, or the mean of the two middle values when the count is even."""
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / Decimal(2)


def _share(hits: int, total: int) -> Decimal | None:
    if total == 0:
        return None
    return _round(Decimal(hits) / Decimal(total))


def _round(value: Decimal) -> Decimal:
    rounded = value.quantize(PLACES, rounding=ROUND_HALF_EVEN)
    if rounded.is_zero():
        return ZERO
    return rounded


# ---------------------------------------------------------------------------------------- validation
def _sessions(sessions: Iterable[date]) -> list[date]:
    if isinstance(sessions, (str, bytes)) or not isinstance(sessions, Iterable):
        raise ValueError("sessions are not a list")  # noqa: TRY004 — a bad session list is ValueError, with the other rejected input
    days = list(sessions)
    for day in days:
        _date(day, "session")
    for earlier, later in pairwise(days):
        if earlier >= later:
            raise ValueError("sessions are not strictly ascending")
    if not days:
        raise ValueError("listing day is not a session")
    return days


def _levels(levels: Mapping[date, Decimal], label: str) -> dict[date, Decimal]:
    if isinstance(levels, (str, bytes)) or not isinstance(levels, Mapping):
        raise ValueError(f"{label} is not a mapping")  # noqa: TRY004 — a bad price map is ValueError, with the other rejected input
    return {_date(day, f"{label} date"): _above_zero(value, label) for day, value in levels.items()}


def _factors(factors: Iterable[tuple[date, Decimal | None]]) -> list[tuple[date, Decimal | None]]:
    if isinstance(factors, (str, bytes)) or not isinstance(factors, Iterable):
        raise ValueError("factors are not a list")  # noqa: TRY004 — a bad factor list is ValueError, with the other rejected input
    out: list[tuple[date, Decimal | None]] = []
    for item in factors:
        if isinstance(item, (str, bytes)) or not isinstance(item, Sequence) or len(item) != 2:
            raise ValueError("factor is not a pair")
        ex_date, factor = item
        checked = None if factor is None else _above_zero(factor, "factor")
        out.append((_date(ex_date, "factor date"), checked))
    return out


def _maybe_price(value: Decimal | None, label: str) -> None:
    if value is not None:
        _above_zero(value, label)


def _above_zero(value: object, label: str) -> Decimal:
    number = _required_decimal(value, label)
    if number <= 0:
        raise ValueError(f"{label} is not above zero")
    return number


def _decimal(value: object, label: str) -> Decimal | None:
    if value is None:
        return None
    return _required_decimal(value, label)


def _required_decimal(value: object, label: str) -> Decimal:
    if type(value) is not Decimal:
        raise ValueError(f"{label} is not a decimal")
    if not value.is_finite():
        raise ValueError(f"{label} is not finite")
    return value


def _date(value: object, label: str) -> date:
    if type(value) is not date:
        raise ValueError(f"{label} is not a date")
    return value
