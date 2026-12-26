"""IPO returns and the cohort figures. Every price is invented. Nothing here is a market file."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from ft.ipo.returns import (
    GainRow,
    IssueYears,
    YearPoint,
    by_subscription,
    by_year,
    early_lead,
    horizon_stats,
    listing_gains,
    returns,
)

D = Decimal
HORIZONS = ("m1", "m3", "m6", "y1", "y2", "y3", "y4", "y5", "latest")
PENDING = YearPoint("pending", None, None, None)


def _days(start: str, count: int) -> list[date]:
    origin = date.fromisoformat(start)
    return [origin + timedelta(days=i) for i in range(count)]


def _weekdays(start: date, end: date) -> list[date]:
    days = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def _cell(rows, base, horizon):
    found = [row for row in rows if row.base == base and row.horizon == horizon]
    assert len(found) == 1
    return found[0]


def _six(value):
    """A rounded figure keeps six decimal places, including a trailing zero."""
    assert type(value) is D
    assert value.as_tuple().exponent == -6
    return value


def _flat(sessions, level="1000"):
    return {day: D(level) for day in sessions}


def _run(sessions, listing, closes, factors=(), issue="100", ipo=None, n50=None):
    return returns(
        sessions=sessions, listed_on=listing, issue_price=None if issue is None else D(issue),
        closes=closes, factors=factors, nifty_ipo=_flat(sessions) if ipo is None else ipo,
        nifty_50=_flat(sessions) if n50 is None else n50)


def _gain(year, open_=None, close=None, times=None, rupees=None, month=6, day=1):
    return GainRow(date(year, month, day), _opt(open_), _opt(close), _opt(times), _opt(rupees))


def _opt(value):
    return None if value is None else D(value)


def _years(points: dict[int, YearPoint] | None = None) -> dict[int, YearPoint]:
    base = {year: PENDING for year in (1, 2, 3, 4, 5)}
    if points:
        base.update(points)
    return base


def _point(state, value=None, from_issue=None, nifty=None):
    return YearPoint(state, _opt(value), _opt(from_issue), _opt(nifty))


def _tracked(year, years):
    return IssueYears(date(year, 6, 1), years)


# ---------------------------------------------------------------------------------------- the worked example
def test_the_worked_example_and_the_order_of_the_eighteen_rows():
    sessions = _days("2024-06-01", 70)
    listing = sessions[1]
    m1 = sessions[22]
    m3 = sessions[64]
    closes = {
        listing: D("550"),
        sessions[21]: D("999"), m1: D("583"), sessions[23]: D("111"),
        sessions[63]: D("999"), m3: D("120"),
    }
    ipo = _flat(sessions, "1")
    n50 = _flat(sessions, "1")
    ipo.update({sessions[0]: D("2000"), listing: D("2010"), sessions[21]: D("9999"), m1: D("2100"),
                sessions[23]: D("1111"), sessions[63]: D("9999"), m3: D("1900")})
    n50.update({sessions[0]: D("25000"), listing: D("25100"), sessions[21]: D("9999"), m1: D("25250"),
                sessions[63]: D("9999"), m3: D("24500")})
    rows = returns(sessions=sessions, listed_on=listing, issue_price=D("500"), closes=closes,
                   factors=[(sessions[40], D("0.2"))], nifty_ipo=ipo, nifty_50=n50)
    assert [(row.base, row.horizon) for row in rows] == [
        (base, horizon) for horizon in HORIZONS for base in ("issue", "listing_close")]

    issue_m1 = _cell(rows, "issue", "m1")
    assert issue_m1.on_date == m1 and issue_m1.state == "ok"
    assert _six(issue_m1.value) == D("0.166000")
    assert _six(issue_m1.nifty_ipo) == D("0.050000")
    assert _six(issue_m1.nifty_50) == D("0.010000")
    assert _six(issue_m1.excess_nifty_ipo) == D("0.116000")
    assert _six(issue_m1.excess_nifty_50) == D("0.156000")

    list_m1 = _cell(rows, "listing_close", "m1")
    assert list_m1.on_date == m1 and list_m1.state == "ok"
    assert _six(list_m1.value) == D("0.060000")
    assert _six(list_m1.nifty_ipo) == D("0.044776")
    assert _six(list_m1.nifty_50) == D("0.005976")
    assert _six(list_m1.excess_nifty_ipo) == D("0.015224")
    assert _six(list_m1.excess_nifty_50) == D("0.054024")

    issue_m3 = _cell(rows, "issue", "m3")
    assert issue_m3.on_date == m3 and issue_m3.state == "ok"
    assert _six(issue_m3.value) == D("0.200000")
    assert _six(issue_m3.nifty_ipo) == D("-0.050000")
    assert _six(issue_m3.nifty_50) == D("-0.020000")
    assert _six(issue_m3.excess_nifty_ipo) == D("0.250000")
    assert _six(issue_m3.excess_nifty_50) == D("0.220000")

    list_m3 = _cell(rows, "listing_close", "m3")
    assert _six(list_m3.value) == D("0.090909")
    assert _six(list_m3.nifty_ipo) == D("-0.054726")
    assert _six(list_m3.nifty_50) == D("-0.023904")
    assert _six(list_m3.excess_nifty_ipo) == D("0.145635")
    assert _six(list_m3.excess_nifty_50) == D("0.114813")

    # The last close is the m3 close, so latest repeats it. Later anniversaries have not arrived.
    for base in ("issue", "listing_close"):
        latest = _cell(rows, base, "latest")
        earlier = _cell(rows, base, "m3")
        assert latest.state == "ok" and latest.on_date == m3
        assert latest.value == earlier.value
        assert latest.nifty_ipo == earlier.nifty_ipo and latest.nifty_50 == earlier.nifty_50
        assert _cell(rows, base, "m6").state == "pending"
        assert _cell(rows, base, "m6").on_date is None
        for horizon in ("y1", "y2", "y3", "y4", "y5"):
            pending = _cell(rows, base, horizon)
            assert pending.state == "pending" and pending.on_date is None
            assert pending.value is None and pending.nifty_ipo is None and pending.excess_nifty_50 is None


def test_the_issue_index_does_not_start_on_the_listing_day():
    """The first Nifty IPO level is the listing day. The issue base still has no start level."""
    sessions = _days("2024-01-01", 40)
    listing = sessions[5]
    m1 = sessions[26]
    closes = {listing: D("100"), m1: D("110")}
    ipo = {listing: D("2010"), m1: D("2100")}
    n50 = {sessions[4]: D("25000"), listing: D("25100"), m1: D("25250")}
    rows = returns(sessions=sessions, listed_on=listing, issue_price=D("100"), closes=closes, factors=[],
                   nifty_ipo=ipo, nifty_50=n50)
    issue = _cell(rows, "issue", "m1")
    listed = _cell(rows, "listing_close", "m1")
    assert issue.state == "ok" and issue.nifty_ipo is None and issue.excess_nifty_ipo is None
    assert _six(issue.value) == D("0.100000")
    assert _six(issue.nifty_50) == D("0.010000")
    assert _six(listed.nifty_ipo) == D("0.044776")
    assert _six(listed.excess_nifty_ipo) == D("0.055224")


def test_excess_is_taken_before_rounding_and_a_half_rounds_to_even():
    sessions = _days("2024-01-01", 80)
    listing = sessions[0]
    m1, m3 = sessions[21], sessions[63]
    closes = {listing: D("2000000"), m1: D("2000003"), m3: D("2000001")}
    levels = {listing: D("2000000"), m1: D("2000001")}
    # The issue base has no session before the first session, so both indexes are missing there.
    # The listing-close base starts on the listing day, where the levels are present.
    rows = _run(sessions, listing, closes, issue="2000000", ipo=levels, n50=dict(levels))
    issue = _cell(rows, "issue", "m1")
    assert issue.nifty_ipo is None and issue.nifty_50 is None
    assert issue.excess_nifty_ipo is None and _six(issue.value) == D("0.000002")
    listed = _cell(rows, "listing_close", "m1")
    # 0.0000015 rounds to 0.000002, 0.0000005 rounds to 0.000000, and the unrounded gap is 0.000001.
    # Subtracting the rounded figures would report 0.000002.
    assert _six(listed.value) == D("0.000002")
    assert _six(listed.nifty_ipo) == D("0.000000") and _six(listed.nifty_50) == D("0.000000")
    assert _six(listed.excess_nifty_ipo) == D("0.000001")
    assert _six(listed.excess_nifty_50) == D("0.000001")
    half = _cell(rows, "listing_close", "m3")
    assert half.nifty_ipo is None
    assert _six(half.value) == D("0.000000")
    assert half.value.as_tuple().sign == 0


def test_a_rounded_total_loss_of_a_fraction_of_a_place_is_positive_zero():
    sessions = _days("2024-01-01", 30)
    listing = sessions[0]
    m1 = sessions[21]
    rows = _run(sessions, listing, {listing: D("2000000"), m1: D("1999999")}, issue="2000000", ipo={}, n50={})
    value = _cell(rows, "issue", "m1").value
    assert _six(value) == D("0.000000")
    assert value.as_tuple().sign == 0
    assert not value < 0


# ---------------------------------------------------------------------------------------- lookback, ended, factors
def test_the_latest_close_in_the_five_session_window_is_used_and_the_date_stays():
    sessions = _days("2024-01-01", 80)
    listing = sessions[0]
    m1, m3 = sessions[21], sessions[63]
    closes = {
        listing: D("100"),
        sessions[15]: D("50"), sessions[16]: D("110"),
        sessions[58]: D("110"), sessions[62]: D("150"),
    }
    rows = _run(sessions, listing, closes, ipo={}, n50={})
    first = _cell(rows, "issue", "m1")
    assert first.state == "ok" and first.on_date == m1
    assert _six(first.value) == D("0.100000")
    second = _cell(rows, "listing_close", "m3")
    assert second.state == "ok" and second.on_date == m3
    assert _six(second.value) == D("0.500000")


def test_six_sessions_without_a_trade_are_missing_while_the_company_still_trades():
    sessions = _days("2024-01-01", 80)
    listing = sessions[0]
    closes = {listing: D("100"), sessions[15]: D("130"), sessions[79]: D("180")}
    rows = _run(sessions, listing, closes, ipo={}, n50={})
    missed = _cell(rows, "issue", "m1")
    assert missed.state == "missing" and missed.on_date == sessions[21]
    assert missed.value is None and missed.nifty_50 is None
    assert _cell(rows, "listing_close", "latest").on_date == sessions[79]
    assert _cell(rows, "listing_close", "latest").state == "ok"


def test_exactly_twenty_sessions_does_not_end_a_company_and_twenty_one_does():
    def run(last_index):
        sessions = _days("2024-01-01", last_index + 1)
        closes = {sessions[0]: D("100"), sessions[15]: D("130")}
        return _run(sessions, sessions[0], closes, ipo={}, n50={})

    quiet = _cell(run(35), "issue", "m1")
    assert quiet.state == "missing" and quiet.on_date == date(2024, 1, 22) and quiet.value is None
    ended = _cell(run(36), "listing_close", "m1")
    assert ended.state == "ended" and ended.on_date == date(2024, 1, 22) and ended.value is None


def test_a_close_exactly_five_sessions_before_the_horizon_is_not_ended():
    sessions = _days("2024-01-01", 80)
    listing = sessions[0]
    closes = {listing: D("100"), sessions[16]: D("110")}
    row = _cell(_run(sessions, listing, closes, ipo={}, n50={}), "issue", "m1")
    assert row.state == "ok" and row.on_date == sessions[21]
    assert _six(row.value) == D("0.100000")


def test_factors_use_the_open_interval_after_listing_through_the_horizon():
    sessions = _days("2024-01-01", 40)
    listing = sessions[0]
    m1 = sessions[21]
    closes = {listing: D("100"), m1: D("80")}
    factors = [
        (listing, D("0.5")),
        (m1, D("0.5")),
        (m1 + timedelta(days=1), D("0.25")),
        (m1 + timedelta(days=10), None),
    ]
    row = _cell(_run(sessions, listing, closes, factors, ipo={}, n50={}), "issue", "m1")
    assert row.state == "ok"
    assert _six(row.value) == D("0.600000")


def test_two_factors_multiply_and_a_factor_between_sessions_counts():
    start = date(2024, 1, 1)
    sessions = [start + timedelta(days=2 * i) for i in range(40)]
    listing, m1 = sessions[0], sessions[21]
    gap = sessions[10] + timedelta(days=1)
    assert gap not in set(sessions) and listing < gap <= m1
    factors = [(gap, D("0.5")), (sessions[15], D("0.2"))]
    closes = {listing: D("100"), m1: D("50")}
    row = _cell(_run(sessions, listing, closes, factors, ipo={}, n50={}), "listing_close", "m1")
    assert row.state == "ok" and _six(row.value) == D("4.000000")


def test_an_unchecked_factor_on_the_horizon_holds_and_one_after_it_does_not():
    sessions = _days("2024-01-01", 40)
    listing, m1 = sessions[0], sessions[21]
    closes = {listing: D("100"), m1: D("80")}
    held = _run(sessions, listing, closes, [(m1, None), (sessions[10], D("0.5"))], ipo={}, n50={})
    assert _cell(held, "issue", "m1").state == "held"
    assert _cell(held, "issue", "m1").value is None
    clear = _run(sessions, listing, closes, [(m1 + timedelta(days=1), None)], ipo={}, n50={})
    assert _cell(clear, "listing_close", "m1").state == "ok"


def test_state_order_is_no_issue_price_then_pending_then_ended_then_held_then_missing():
    listing = date(2024, 1, 1)
    short = _days("2024-01-01", 10)
    none_price = _run(short, listing, {listing: D("100")}, issue=None, ipo={}, n50={})
    assert _cell(none_price, "issue", "m1").state == "no_issue_price"
    assert _cell(none_price, "issue", "y1").state == "no_issue_price"
    assert _cell(none_price, "issue", "m1").value is None
    assert _cell(none_price, "listing_close", "m1").state == "pending"
    assert _cell(none_price, "listing_close", "latest").state == "pending"

    pending = _run(short, listing, {listing: D("100")}, [(listing + timedelta(days=3), None)], ipo={}, n50={})
    assert _cell(pending, "listing_close", "y1").state == "pending"

    long = _days("2024-01-01", 51)
    ended = _run(long, long[0], {long[0]: D("100")}, [(long[10], None)], ipo={}, n50={})
    assert _cell(ended, "issue", "m1").state == "ended"
    assert _cell(ended, "listing_close", "m1").on_date == long[21]

    live = _days("2024-01-01", 80)
    held = _run(live, live[0], {live[0]: D("100"), live[79]: D("140")}, [(live[10], None)], ipo={}, n50={})
    assert _cell(held, "issue", "m1").state == "held"
    missing = _run(live, live[0], {live[0]: D("100"), live[79]: D("140")}, ipo={}, n50={})
    assert _cell(missing, "listing_close", "m1").state == "missing"


def test_a_close_before_the_listing_day_is_not_the_listing_close():
    sessions = _days("2024-01-01", 40)
    listing = sessions[5]
    m1 = sessions[26]
    closes = {sessions[4]: D("999"), m1: D("110")}
    ipo = {sessions[1]: D("100"), m1: D("110")}
    n50 = {sessions[4]: D("200"), m1: D("220")}
    rows = returns(sessions=sessions, listed_on=listing, issue_price=D("100"), closes=closes, factors=[],
                   nifty_ipo=ipo, nifty_50=n50)
    issue = _cell(rows, "issue", "m1")
    assert issue.state == "ok" and _six(issue.value) == D("0.100000")
    assert _six(issue.nifty_ipo) == D("0.100000") and _six(issue.nifty_50) == D("0.100000")
    missing = _cell(rows, "listing_close", "m1")
    assert missing.state == "missing" and missing.value is None


def test_m1_is_the_twenty_first_session_and_not_one_past_the_end():
    listing = date(2024, 1, 1)
    reached = _days("2024-01-01", 22)
    row = _cell(_run(reached, listing, {listing: D("100"), reached[21]: D("121")}, ipo={}, n50={}), "issue", "m1")
    assert row.state == "ok" and row.on_date == reached[21] and _six(row.value) == D("0.210000")
    early = _days("2024-01-01", 21)
    pending = _cell(_run(early, listing, {listing: D("100")}, ipo={}, n50={}), "issue", "m1")
    assert pending.state == "pending" and pending.on_date is None


# ---------------------------------------------------------------------------------------- anniversaries
def test_twenty_nine_february_and_a_holiday_anniversary_use_the_stated_session():
    listing = date(2024, 2, 29)
    sessions = _weekdays(date(2024, 2, 28), date(2028, 3, 2))
    sessions = sorted(set(sessions) | {date(2025, 3, 1)})
    closes = {
        listing: D("100"),
        date(2025, 2, 28): D("150"), date(2025, 3, 1): D("999"),
        date(2026, 2, 27): D("160"),
        date(2027, 2, 26): D("170"),
        date(2028, 2, 28): D("999"), date(2028, 2, 29): D("180"),
    }
    rows = _run(sessions, listing, closes, issue="100")
    assert _cell(rows, "issue", "y1").on_date == date(2025, 2, 28)
    assert _six(_cell(rows, "issue", "y1").value) == D("0.500000")
    assert _cell(rows, "listing_close", "y2").on_date == date(2026, 2, 27)
    assert _six(_cell(rows, "listing_close", "y2").value) == D("0.600000")
    assert _cell(rows, "issue", "y3").on_date == date(2027, 2, 26)
    assert _cell(rows, "listing_close", "y4").on_date == date(2028, 2, 29)
    assert _six(_cell(rows, "listing_close", "y4").value) == D("0.800000")


def test_an_anniversary_the_day_after_the_last_session_is_pending():
    listing = date(2024, 2, 29)
    last = date(2025, 2, 27)
    sessions = _weekdays(date(2024, 2, 28), last)
    closes = {listing: D("100"), last: D("150")}
    rows = _run(sessions, listing, closes, issue="100")
    pending = _cell(rows, "issue", "y1")
    assert pending.state == "pending" and pending.on_date is None and pending.value is None
    latest = _cell(rows, "listing_close", "latest")
    assert latest.state == "ok" and latest.on_date == last
    assert _six(latest.value) == D("0.500000")


def test_a_sunday_anniversary_uses_the_friday_and_not_the_next_session():
    listing = date(2020, 1, 3)
    sessions = _weekdays(date(2019, 12, 30), date(2021, 1, 15))
    # The anniversary is Sunday 2021-01-03. Friday 2021-01-01 is the horizon. Monday 2021-01-04 is the next session.
    closes = {listing: D("100"), date(2021, 1, 1): D("130"), date(2021, 1, 4): D("999")}
    row = _cell(_run(sessions, listing, closes, issue="100"), "issue", "y1")
    assert row.state == "ok" and row.on_date == date(2021, 1, 1)
    assert _six(row.value) == D("0.300000")


def test_weekly_closes_between_anniversaries_leave_the_six_sessions_in_use():
    listing = date(2019, 3, 4)
    y1, y2, y3 = date(2020, 3, 4), date(2021, 3, 4), date(2022, 3, 4)
    y4, y5 = date(2023, 3, 3), date(2024, 3, 4)
    sessions = _weekdays(date(2019, 2, 18), date(2024, 3, 15))
    closes = {}
    listing_index = sessions.index(listing)
    for index in range(listing_index, sessions.index(y5) + 1, 5):
        closes[sessions[index]] = D("10")
    closes[listing] = D("100")
    closes[y1] = D("200")
    closes[y2] = D("250")
    y3_index = sessions.index(y3)
    for offset in range(6):
        closes.pop(sessions[y3_index - offset], None)
    closes[sessions[y3_index - 4]] = D("333")
    closes[sessions[y3_index - 10]] = D("10")
    closes[y4] = D("400")
    closes[y5] = D("500")
    factors = [(listing, D("0.5")), (date(2020, 6, 15), D("0.5")), (date(2024, 3, 5), D("0.25")),
               (date(2024, 3, 20), None)]
    rows = _run(sessions, listing, closes, factors, issue="80")
    expected = {
        "y1": (y1, "1.500000", "1.000000"),
        "y2": (y2, "5.250000", "4.000000"),
        "y3": (y3, "7.325000", "5.660000"),
        "y4": (y4, "9.000000", "7.000000"),
        "y5": (y5, "11.500000", "9.000000"),
    }
    for horizon, (on_date, issue_value, listed_value) in expected.items():
        issue = _cell(rows, "issue", horizon)
        listed = _cell(rows, "listing_close", horizon)
        assert issue.state == "ok" and issue.on_date == on_date
        assert _six(issue.value) == D(issue_value) and _six(issue.excess_nifty_50) == D(issue_value)
        assert listed.state == "ok" and listed.on_date == on_date
        assert _six(listed.value) == D(listed_value)
    latest = _cell(rows, "issue", "latest")
    assert latest.state == "ok" and latest.on_date == y5 and latest.value == _cell(rows, "issue", "y5").value


def test_a_company_that_stops_between_y2_and_y3_ends_there_and_latest_is_its_last_close():
    listing = date(2019, 3, 4)
    last = date(2021, 6, 1)
    sessions = _weekdays(date(2019, 2, 25), date(2022, 4, 29))
    closes = {listing: D("100"), date(2020, 3, 4): D("110"), date(2021, 3, 4): D("140"), last: D("150")}
    rows = _run(sessions, listing, closes, [(date(2021, 9, 1), None)], issue="100")
    for base, y1_value, y2_value in (("issue", "0.100000", "0.400000"), ("listing_close", "0.100000", "0.400000")):
        assert _cell(rows, base, "y1").state == "ok" and _cell(rows, base, "y1").on_date == date(2020, 3, 4)
        assert _six(_cell(rows, base, "y1").value) == D(y1_value)
        assert _cell(rows, base, "y2").state == "ok" and _six(_cell(rows, base, "y2").value) == D(y2_value)
        y3 = _cell(rows, base, "y3")
        assert y3.state == "ended" and y3.on_date == date(2022, 3, 4) and y3.value is None
        assert _cell(rows, base, "y4").state == "pending" and _cell(rows, base, "y4").on_date is None
        assert _cell(rows, base, "y5").state == "pending"
        latest = _cell(rows, base, "latest")
        assert latest.state == "ok" and latest.on_date == last and _six(latest.value) == D("0.500000")
    assert _cell(rows, "issue", "m1").state == "missing"


def test_a_listing_before_the_first_nifty_ipo_level_drops_only_that_index():
    sessions = _days("2024-01-01", 90)
    listing = sessions[5]
    m3 = sessions[68]
    closes = {listing: D("100"), m3: D("150")}
    ipo = {day: D("100") for day in sessions[35:]}
    n50 = _flat(sessions, "25000")
    rows = returns(sessions=sessions, listed_on=listing, issue_price=D("100"), closes=closes, factors=[],
                   nifty_ipo=ipo, nifty_50=n50)
    for base in ("issue", "listing_close"):
        row = _cell(rows, base, "m3")
        assert row.state == "ok" and row.nifty_ipo is None and row.excess_nifty_ipo is None
        assert _six(row.value) == D("0.500000")
        assert row.nifty_50 is not None and row.excess_nifty_50 is not None


def test_an_index_gap_of_five_sessions_is_filled_and_a_gap_of_six_is_not():
    sessions = _days("2024-01-01", 40)
    listing = sessions[0]
    m1 = sessions[21]
    closes = {listing: D("100"), m1: D("110")}
    ipo = {listing: D("100"), sessions[15]: D("80")}
    n50 = {listing: D("100"), sessions[16]: D("110")}
    row = _cell(_run(sessions, listing, closes, ipo=ipo, n50=n50), "listing_close", "m1")
    assert row.state == "ok" and row.nifty_ipo is None and row.excess_nifty_ipo is None
    assert _six(row.nifty_50) == D("0.100000") and _six(row.excess_nifty_50) == D("0.000000")


# ---------------------------------------------------------------------------------------- rejected input
@pytest.mark.parametrize("sessions", (
    [date(2024, 1, 2), date(2024, 1, 1)],
    [date(2024, 1, 1), date(2024, 1, 1)],
))
def test_sessions_that_are_not_strictly_ascending_are_rejected(sessions):
    with pytest.raises(ValueError, match="strictly ascending"):
        _run(sessions, sessions[0], {})


def test_a_listing_day_that_is_not_a_session_is_rejected():
    sessions = _days("2024-01-01", 5)
    with pytest.raises(ValueError, match="listing day is not a session"):
        _run(sessions, date(2024, 2, 1), {})


@pytest.mark.parametrize("label", ("issue", "close", "ipo", "n50", "factor"))
@pytest.mark.parametrize("bad", (D("0"), D("-1"), D("NaN"), D("Infinity"), 10, 1.5))
def test_a_price_index_or_factor_that_is_not_a_positive_decimal_is_rejected(label, bad):
    sessions = _days("2024-01-01", 5)
    listing = sessions[0]
    kwargs = {"sessions": sessions, "listed_on": listing, "issue_price": D("10"), "closes": {listing: D("10")},
              "factors": [], "nifty_ipo": {listing: D("10")}, "nifty_50": {listing: D("10")}}
    if label == "issue":
        kwargs["issue_price"] = bad
    elif label == "close":
        kwargs["closes"] = {listing: bad}
    elif label == "ipo":
        kwargs["nifty_ipo"] = {listing: bad}
    elif label == "n50":
        kwargs["nifty_50"] = {listing: bad}
    else:
        kwargs["factors"] = [(listing, bad)]
    with pytest.raises(ValueError):
        returns(**kwargs)


def test_an_unchecked_factor_is_allowed_and_holds_the_row():
    sessions = _days("2024-01-01", 30)
    listing = sessions[0]
    row = _cell(_run(sessions, listing, {listing: D("10"), sessions[21]: D("12")}, [(sessions[10], None)],
                      ipo={}, n50={}), "issue", "m1")
    assert row.state == "held"


# ---------------------------------------------------------------------------------------- listing gains
def test_listing_gains_are_not_adjusted_for_a_later_split():
    # Issue 500, and an open of 120 after a 1:5 split. Adjusted, 120 would be compared with 100.
    # The gain stays 120 / 500 - 1.
    gains = listing_gains(D("500"), D("120"), D("583"))
    assert _six(gains.gain_open) == D("-0.760000")
    assert _six(gains.gain_close) == D("0.166000")
    half = listing_gains(D("2000000"), D("2000001"), None)
    assert _six(half.gain_open) == D("0.000000") and half.gain_open.as_tuple().sign == 0
    assert half.gain_close is None


@pytest.mark.parametrize("issue, open_, close", (
    (None, "110", "90"),
    ("100", None, "90"),
    ("100", "110", None),
    (None, None, None),
))
def test_listing_gains_are_none_where_an_input_is_none(issue, open_, close):
    gains = listing_gains(_opt(issue), _opt(open_), _opt(close))
    assert gains.gain_open is None if issue is None or open_ is None else _six(gains.gain_open) == D("0.100000")
    assert gains.gain_close is None if issue is None or close is None else _six(gains.gain_close) == D("-0.100000")


def test_a_listing_price_that_is_not_above_zero_is_rejected():
    with pytest.raises(ValueError, match="above zero"):
        listing_gains(D("0"), D("1"), D("1"))
    with pytest.raises(ValueError, match="above zero"):
        listing_gains(D("10"), D("-1"), None)
    with pytest.raises(ValueError, match="decimal"):
        listing_gains(D("10"), 1.1, D("10"))


# ---------------------------------------------------------------------------------------- cohorts
def test_subscription_buckets_put_exactly_3_10_and_50_on_the_upper_side():
    rows = [
        _gain(2024, times="2.999"),
        _gain(2024, times="3"),
        _gain(2024, times="9.999"),
        _gain(2024, times="10"),
        _gain(2024, times="49.999"),
        _gain(2024, times="50"),
        _gain(2024, times="50.001"),
        _gain(2024, times=None),
    ]
    found = by_subscription(rows)
    assert [(row.key, row.sort, row.issues) for row in found] == [
        ("lt3", 0, 1), ("3to10", 1, 2), ("10to50", 2, 2), ("ge50", 3, 2), ("none", 4, 1)]
    assert all(row.n_gain == 0 and row.median_open is None and row.money is None for row in found)


def test_gain_figures_are_withheld_below_five_and_a_zero_is_not_below():
    four = [_gain(2024, open_=str(i), close="0.1", times="1", rupees="10") for i in range(4)]
    thin = by_subscription(four)
    assert thin[0].issues == 4 and thin[0].n_gain == 4 and thin[0].median_open is None
    assert _six(thin[0].money) == D("40.000000") and thin[0].money_issues == 4
    five = [
        _gain(2024, open_="-0.2", close="-0.5", times="1", rupees="10"),
        _gain(2024, open_="-0.1", close="0.2", times="1", rupees=None),
        _gain(2024, open_="0", close="0.2", times="1", rupees="2.5"),
        _gain(2024, open_="0.1", close="0.2", times="1", rupees="0"),
        _gain(2024, open_="0.4", close="0.3", times="1"),
        _gain(2024, open_="9", close=None, times="1", rupees="7"),
    ]
    row = by_subscription(five)[0]
    assert row.issues == 6 and row.n_gain == 5
    assert _six(row.median_open) == D("0.000000") and _six(row.median_close) == D("0.200000")
    assert _six(row.share_below_open) == D("0.400000") and _six(row.share_below_close) == D("0.200000")
    assert _six(row.money) == D("19.500000") and row.money_issues == 4


def test_an_even_median_is_the_mean_of_the_middle_two_and_rounds_half_even():
    rows = [
        _gain(2024, open_="-1", close="0", times="4"),
        _gain(2024, open_="-1", close="0", times="4"),
        _gain(2024, open_="0", close="0", times="4"),
        _gain(2024, open_="0.000001", close="0", times="4"),
        _gain(2024, open_="1", close="0", times="4"),
        _gain(2024, open_="1", close="0", times="4"),
    ]
    row = by_subscription(rows)[1]
    assert row.n_gain == 6
    # The middle two average 0.0000005, which half-even keeps at 0 and half-up would lift to 0.000001.
    assert _six(row.median_open) == D("0.000000")
    assert _six(row.share_below_open) == D("0.333333")
    assert row.money is None and row.money_issues == 0


def test_years_are_oldest_first_and_an_empty_subscription_table_keeps_five_buckets():
    rows = by_year([
        _gain(2024, open_="0.2", close="0.2", times="1", rupees="5"),
        _gain(2024, open_="0.4", close="0.4", times="80", rupees="7"),
        _gain(2019, open_="0.1", close="-0.2", times=None, rupees="3"),
    ])
    assert [(row.key, row.sort, row.issues) for row in rows] == [("2019", 0, 1), ("2024", 1, 2)]
    assert rows[0].n_gain == 1 and rows[0].median_open is None
    assert _six(rows[0].money) == D("3.000000")
    assert rows[1].n_gain == 2 and rows[1].money_issues == 2
    assert by_year([]) == []
    empty = by_subscription([])
    assert [row.key for row in empty] == ["lt3", "3to10", "10to50", "ge50", "none"]
    assert all(row.issues == 0 and row.money is None and row.n_gain == 0 for row in empty)


def test_horizon_stats_pool_years_withhold_below_five_and_skip_an_all_pending_year():
    def issue(year, value, nifty, from_issue, state="ok"):
        point = _point(state, None if state != "ok" else value, from_issue, None if state != "ok" else nifty)
        return _tracked(year, _years({1: point}))

    issues = [
        issue(2020, "0.2", "0.2", "-0.1"),
        issue(2020, "0.2", "0.1", "0.2"),
        issue(2020, "0.2", "0.1", None),
        issue(2020, None, None, None, state="ended"),
        issue(2018, "0.4", "0.1", "-0.3"),
        issue(2018, "0.4", "0.1", "0.4"),
        issue(2018, "0.4", "0.1", "0.5"),
    ]
    rows = horizon_stats(issues)
    assert [(row.key, row.sort, row.year) for row in rows] == [
        ("all", 0, 1), ("2020", 1, 1), ("2018", 2, 1)]
    pooled = rows[0]
    assert pooled.issues == 7 and pooled.n == 6 and pooled.ended == 1
    assert _six(pooled.mean) == D("0.300000") and _six(pooled.median) == D("0.300000")
    assert _six(pooled.median_nifty_50) == D("0.100000") and _six(pooled.median_excess) == D("0.200000")
    assert _six(pooled.share_ahead) == D("0.833333")
    assert _six(pooled.share_below_listing) == D("0.000000")
    assert _six(pooled.share_below_issue) == D("0.400000")
    assert rows[1].n == 3 and rows[1].ended == 1 and rows[1].mean is None
    assert rows[2].n == 3 and rows[2].ended == 0 and rows[2].share_ahead is None

    four = [issue(2019, "0.1", "0.1", "0.1") for _ in range(4)]
    thin = horizon_stats(four)
    assert thin[0].n == 4 and thin[0].mean is None and thin[0].share_below_issue is None
    assert len(thin) == 2  # all, and 2019; years 2 to 5 are pending for every issue


def test_share_below_issue_is_none_when_no_ok_row_has_an_issue_value():
    issues = [_tracked(2019, _years({1: _point("ok", "0.2", None, "0.1")})) for _ in range(5)]
    row = horizon_stats(issues)[0]
    assert row.n == 5 and row.share_below_issue is None
    assert _six(row.mean) == D("0.200000")


def test_early_lead_measures_the_path_after_year_1_and_needs_ten():
    def lead(value, nifty, year, later_state="ok", later_value=None, later_nifty=None):
        later = _point(later_state, later_value, None, later_nifty)
        return _tracked(2019, _years({1: _point("ok", value, "0.1", nifty), year: later}))

    ten = [lead("0.5", "0.2", 3, later_value="0.2", later_nifty="0.5") for _ in range(10)]
    ten.extend(lead("0.5", "0.2", 3, later_state="ended") for _ in range(2))
    rows = early_lead(ten)
    assert [(row.group, row.year) for row in rows] == [
        (group, year) for group in ("ahead", "behind") for year in (2, 3, 4, 5)]
    year3 = rows[1]
    assert year3.group == "ahead" and year3.year == 3
    assert year3.n == 10 and year3.ended == 2
    assert _six(year3.median_excess) == D("-0.450000")
    assert _six(year3.share_ahead) == D("0.000000")
    assert all(row.n == 0 and row.share_ahead is None for row in rows if row.group == "behind")

    nine = early_lead(ten[:9])
    assert nine[1].n == 9 and nine[1].median_excess is None and nine[1].share_ahead is None

    positive = [lead("1", "0", 2, later_value="3", later_nifty="0") for _ in range(10)]
    ahead = early_lead(positive)[0]
    assert ahead.year == 2 and ahead.n == 10
    assert _six(ahead.median_excess) == D("1.000000") and _six(ahead.share_ahead) == D("1.000000")


def test_a_tie_with_nifty_at_year_1_is_behind_and_a_total_loss_has_no_later_path():
    tied = [_tracked(2019, _years({
        1: _point("ok", "0.2", None, "0.2"),
        2: _point("ok", "0.2", None, "0.2"),
    })) for _ in range(10)]
    rows = early_lead(tied)
    assert rows[0].n == 0 and rows[0].group == "ahead"
    assert rows[4].group == "behind" and rows[4].year == 2 and rows[4].n == 10
    assert _six(rows[4].share_ahead) == D("0.000000") and _six(rows[4].median_excess) == D("0.000000")

    wiped = [_tracked(2019, _years({
        1: _point("ok", "-1", None, "0"),
        2: _point("ok", "0.5", None, "0.5"),
    }))]
    behind = early_lead(wiped)[4]
    assert behind.n == 0 and behind.median_excess is None and behind.ended == 0


def test_empty_cohorts_and_a_missing_year_key_are_rejected_or_empty():
    assert horizon_stats([]) == []
    assert len(early_lead([])) == 8
    with pytest.raises(ValueError, match="years must be 1 to 5"):
        horizon_stats([IssueYears(date(2024, 1, 1), {1: PENDING})])
    with pytest.raises(ValueError, match="decimal"):
        by_year([GainRow(date(2024, 1, 1), 0.1, D("0.1"), None, None)])
