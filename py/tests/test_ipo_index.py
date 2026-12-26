"""Nifty IPO closes. Every figure is invented. Nothing here is an NSE file."""
import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from ft.ipo.index import overlap, parse_daily, parse_history

DAY = date(2024, 12, 31)
OLDER = date(2024, 12, 30)
CLOSE = Decimal("2228.15")


def _row(when="31 Dec 2024", close="2228.15", name="Nifty IPO", include_open=True):
    row = {"INDEX_NAME": name, "HistoricalDate": when, "CLOSE": close}
    if include_open:
        row["OPEN"] = "2200.00"
    return row


def _history(*rows):
    return json.dumps(list(rows))


def test_history_is_newest_first_and_comes_back_ascending_as_decimal():
    body = _history(
        _row("31 Dec 2024", "2228.15"),
        _row("30 Dec 2024", "2210.00"),
    )
    found = parse_history(body)
    assert list(found) == [OLDER, DAY]
    assert found[DAY] == CLOSE
    assert found[DAY].as_tuple().exponent == -2
    assert found[OLDER] == Decimal("2210.00")


def test_a_json_number_keeps_the_digits_written_in_the_file():
    body = '[{"INDEX_NAME": "Nifty IPO", "HistoricalDate": "31 Dec 2024", "CLOSE": 10.10}]'
    found = parse_history(body)[DAY]
    assert found == Decimal("10.10")
    assert found.as_tuple().exponent == -2


def test_the_list_may_be_wrapped_in_a_d_string_and_a_d_list_is_rejected():
    rows = _history(_row())
    wrapped = json.dumps({"d": rows})
    assert parse_history(wrapped) == {DAY: CLOSE}
    with pytest.raises(ValueError) as caught:
        parse_history(json.dumps({"d": [_row()]}))
    assert "not a list" in str(caught.value)


def test_the_name_is_nifty_ipo_ignoring_case_and_surrounding_spaces():
    assert parse_history(_history(_row(name=" nifty ipo "))) == {DAY: CLOSE}


@pytest.mark.parametrize("name", ("Nifty IPOs", "Nifty IPO 50", "Nifty IPO Index"))
def test_an_index_whose_name_only_starts_the_same_way_is_rejected(name):
    with pytest.raises(ValueError) as caught:
        parse_history(_history(_row(name=name)))
    assert "Nifty IPO" in str(caught.value)


def test_a_later_row_named_something_else_rejects_the_whole_file():
    body = _history(_row(), _row("30 Dec 2024", "1.00", name="Nifty 50"))
    with pytest.raises(ValueError) as caught:
        parse_history(body)
    assert "Nifty IPO" in str(caught.value)


def test_two_closes_for_one_date_are_rejected_even_when_they_are_equal():
    body = _history(_row(close="10.00"), _row(close="10.00"))
    with pytest.raises(ValueError) as caught:
        parse_history(body)
    assert "two closes" in str(caught.value)


@pytest.mark.parametrize("close", ("0", "0.00", "-1", "nan", "Infinity"))
def test_a_close_that_is_not_above_zero_is_rejected(close):
    with pytest.raises(ValueError) as caught:
        parse_history(_history(_row(close=close)))
    assert "above zero" in str(caught.value)


def test_an_empty_list_has_no_closes_and_an_empty_body_is_rejected():
    assert parse_history("[]") == {}
    assert parse_history(json.dumps({"d": "[]"})) == {}
    for body in ("", "   ", b"", b"  \n"):
        with pytest.raises(ValueError) as caught:
            parse_history(body)
        assert "empty" in str(caught.value)


@pytest.mark.parametrize("body", ("<html><body>missing</body></html>", "  <!DOCTYPE html>", b"<HTML>"))
def test_an_html_page_is_rejected(body):
    with pytest.raises(ValueError) as caught:
        parse_history(body)
    assert "html" in str(caught.value)


def test_sept_a_full_month_and_a_leap_day_are_read():
    body = _history(
        _row("29 Sept 2025", "10.00"),
        _row("29 February 2024", "11.00"),
        _row("8 January 2026", "12.00"),
    )
    found = parse_history(body)
    assert found[date(2025, 9, 29)] == Decimal("10.00")
    assert found[date(2024, 2, 29)] == Decimal("11.00")
    assert found[date(2026, 1, 8)] == Decimal("12.00")


def test_a_day_that_did_not_happen_is_rejected():
    with pytest.raises(ValueError) as caught:
        parse_history(_history(_row("29 February 2025", "10.00")))
    assert "not a date" in str(caught.value)


def test_a_history_date_written_with_dashes_is_rejected():
    with pytest.raises(ValueError) as caught:
        parse_history(_history(_row("31-Dec-2024", "10.00")))
    assert "not a date" in str(caught.value)


def test_open_is_not_required():
    assert parse_history(_history(_row(include_open=False))) == {DAY: CLOSE}


_HEADER = "Closing Index Value,Index Name,Index Date,Open Index Value,P/E\n"


def _daily(lines, name="Nifty IPO"):
    return parse_daily((_HEADER + lines).encode(), name)


def test_daily_matches_the_name_exactly_and_ignores_a_longer_one():
    found = _daily(
        "2228.15, Nifty IPO ,16-10-2026,2200.00,30\n"
        "1.00,Nifty IPOs,16-10-2026,1.00,1\n"
        "9.00,Nifty IPO 50,16-Oct-2026,8.00,1\n"
        "3000.00,Nifty 50,16-10-2026,2900,1\n"
    )
    assert found == {date(2026, 10, 16): CLOSE}


def test_a_file_without_that_index_returns_none():
    assert _daily("100.00,Nifty 50,16-10-2026,90,1\n") is None
    header_only = _HEADER.encode()
    assert parse_daily(header_only) is None


def test_the_name_argument_selects_a_different_index_exactly():
    text = (
        _HEADER
        + "100.00,Nifty 50,16-10-2026,90,1\n"
        + "9.00,Nifty 500,16-10-2026,8,1\n"
    )
    assert parse_daily(text.encode(), name=" nifty 50 ") == {date(2026, 10, 16): Decimal("100.00")}


def test_daily_dates_include_a_numeric_month_a_word_and_sept():
    found = _daily(
        "10.00,Nifty IPO,16-10-2026,9,1\n"
        "11.00,Nifty IPO,17-October-2026,9,1\n"
        "12.00,Nifty IPO,29-Sept-2026,9,1\n"
    )
    assert found == {
        date(2026, 10, 16): Decimal("10.00"),
        date(2026, 10, 17): Decimal("11.00"),
        date(2026, 9, 29): Decimal("12.00"),
    }
    assert list(found) == [date(2026, 9, 29), date(2026, 10, 16), date(2026, 10, 17)]


def test_header_names_may_have_spaces_and_a_byte_order_mark():
    text = " Index Name , Index Date , Open Index Value , Closing Index Value \nNifty IPO,16-Oct-2026,1,2228.15\n"
    raw = b"\xef\xbb\xbf" + text.encode()
    assert parse_daily(raw) == {date(2026, 10, 16): CLOSE}


def test_two_daily_closes_for_one_date_are_rejected_even_when_they_are_equal():
    with pytest.raises(ValueError) as caught:
        _daily("10.00,Nifty IPO,16-10-2026,9,1\n10.00,Nifty IPO,16-10-2026,9,1\n")
    assert "two closes" in str(caught.value)


def test_a_daily_html_page_an_empty_body_and_a_missing_column_are_rejected():
    with pytest.raises(ValueError) as caught:
        parse_daily(b"<html>ind_close_all is missing</html>")
    assert "html" in str(caught.value)
    with pytest.raises(ValueError) as caught:
        parse_daily(b"   ")
    assert "empty" in str(caught.value)
    with pytest.raises(ValueError) as caught:
        parse_daily(b"Index Name,Index Date,Open Index Value\nNifty IPO,16-10-2026,1\n")
    assert "column" in str(caught.value)


def test_a_daily_close_of_zero_is_rejected():
    with pytest.raises(ValueError) as caught:
        _daily("0.00,Nifty IPO,16-10-2026,1,1\n")
    assert "above zero" in str(caught.value)


def test_overlap_ignores_exactly_0_05_percent_of_the_history_close():
    history = {DAY: Decimal(1000), OLDER: Decimal(100)}
    daily = {DAY: Decimal("999.50"), OLDER: Decimal("100.05")}
    assert overlap(history, daily) == ()
    assert overlap({DAY: Decimal(100)}, {DAY: Decimal("100.06")}) == (DAY,)


def test_overlap_uses_the_history_close_when_the_daily_close_is_larger():
    # 0.5001 is more than 0.05 percent of 1000, and less than 0.05 percent of 1000.5001.
    day = date(2026, 10, 16)
    history = {day: Decimal(1000)}
    daily = {day: Decimal("1000.5001")}
    assert overlap(history, daily) == (day,)


def test_a_date_that_is_in_only_one_table_is_not_a_difference():
    history = {DAY: Decimal(100), OLDER: Decimal(90)}
    daily = {DAY: Decimal(100), date(2024, 11, 1): Decimal(80)}
    assert overlap(history, daily) == ()


def test_overlap_returns_the_differing_dates_ascending():
    march = date(2026, 3, 1)
    january = date(2026, 1, 1)
    history = {march: Decimal(100), january: Decimal(100)}
    daily = {march: Decimal(110), january: Decimal(90)}
    assert overlap(history, daily) == (january, march)


@pytest.mark.parametrize("value", (2228.15, True, False, 2228, "2228.15"))
def test_overlap_rejects_a_close_that_is_not_a_decimal(value):
    with pytest.raises(ValueError) as caught:
        overlap({DAY: value}, {DAY: CLOSE})
    assert "decimal" in str(caught.value)


def test_a_float_on_a_date_the_other_table_lacks_is_still_rejected():
    with pytest.raises(ValueError) as caught:
        overlap({DAY: CLOSE, OLDER: 1.5}, {DAY: CLOSE})
    assert "decimal" in str(caught.value)


def test_overlap_rejects_a_timestamp_and_a_table_that_is_not_a_table():
    with pytest.raises(ValueError):
        overlap({datetime(2024, 12, 31): CLOSE}, {DAY: CLOSE})
    with pytest.raises(ValueError):
        overlap(None, {DAY: CLOSE})
