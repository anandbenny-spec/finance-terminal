"""Nifty IPO index closes, read from a history file and from one daily file. No database and no network.

Figures are Decimal, never float. A JSON number is parsed with `parse_float=Decimal` and
`parse_int=Decimal`, so the digits in the file are the digits in the Decimal. 10.10 keeps an
exponent of -2. Decimal(str(float("10.10"))) does not: the float has already become 10.1.

`parse_history` reads a JSON list, newest first, of objects with INDEX_NAME, HistoricalDate,
OPEN and CLOSE. OPEN is ignored and may be absent. The same list may arrive as
{"d": "<that list, encoded as a JSON string>"}. `d` has to be a string. A list under `d`, or
any other object, is rejected. The result is `{date: Decimal}` in ascending date order.
The name has to be Nifty IPO after stripping and case-folding. "Nifty IPOs" and "Nifty IPO 50"
are other indexes. A blank name is too. One foreign row rejects the file. The date is written
"31 Dec 2024": a day, a month word, a year. The month may be the full name, its first three
letters, or sept. A dash is not a history date. Two closes on one date are rejected even when
the two closes are equal. A close has to be a finite Decimal above zero.

`parse_daily` reads NSE's ind_close_all file. One row is one index. The columns used are
"Index Name", "Index Date", "Open Index Value" and "Closing Index Value", and other columns
may sit beside them, in any order. Header names may have spaces around them. The open value
is ignored. The date is "16-10-2026" or "16-Oct-2026", and the month word may be the full
name or sept. The name has to match exactly, ignoring case and surrounding spaces.
`name` defaults to "Nifty IPO". No row of that name returns None, which is not an empty dict
and not zero. A readable file with only other indexes is None. Two rows of the wanted name on
one date are rejected even when the closes are equal.

`overlap` returns the dates, ascending, where the two closes differ by more than 0.05 percent
of the history close. Exactly 0.05 percent is the same close. The comparison is
`abs(history - daily) * 100 > history * Decimal("0.05")`. The history close is the base on
both sides: a daily close that is larger, and one that is smaller. A date that is in only one
of the two is not a difference, and it is not filled with zero. A float, a bool, an int, or
any other non-Decimal is rejected, as is a close that is not above zero.

An HTML page, an empty body, a body that is not the shape above, an unreadable date, or a
close that is not above zero raises ValueError. These sites answer 200 with a web page when
the file is missing, so the status code is not an input. A page is recognised because,
once a byte-order mark and leading space are removed, it starts with "<".
"""
from __future__ import annotations

import csv
import json
import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from io import StringIO

_HISTORY_NAME = "nifty ipo"
_BAND = Decimal("0.05")

_MONTHS = {name: i for i, name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"), start=1)}
_MONTHS.update({name[:3]: i for name, i in list(_MONTHS.items())})
_MONTHS["sept"] = 9

_HISTORY_DATE = re.compile(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\Z")
_DAILY_NUMERIC = re.compile(r"(\d{1,2})-(\d{1,2})-(\d{4})\Z")
_DAILY_WORD = re.compile(r"(\d{1,2})-([A-Za-z]+)-(\d{4})\Z")
_DAILY_COLUMNS = ("Index Name", "Index Date", "Open Index Value", "Closing Index Value")


def _month(name: str) -> int | None:
    return _MONTHS.get(name.casefold())


def _make_date(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:
        raise ValueError("not a date") from None


def _text(body: object) -> str:
    if isinstance(body, bytes):
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("body is not text") from None
    elif isinstance(body, str):
        text = body.removeprefix("\ufeff")
    else:
        raise ValueError("body is not text")  # noqa: TRY004 — an HTML page is ValueError, and so is a body that is not text
    if text.strip() == "":
        raise ValueError("body is empty")
    if text.lstrip().startswith("<"):
        raise ValueError("body is an html page")
    return text


def _close(value: object) -> Decimal:
    """A finite Decimal above zero. A JSON number is already a Decimal; a cell is text."""
    if isinstance(value, str):
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            raise ValueError("close is not a decimal") from None
    elif type(value) is Decimal:
        number = value
    else:
        raise ValueError("close is not a decimal")
    if not number.is_finite() or number <= 0:
        raise ValueError("close is not above zero")
    return number


def _require_decimal(value: object) -> Decimal:
    """The same rule for a table someone else built. A float is not converted."""
    if type(value) is not Decimal:
        raise ValueError("close is not a decimal")
    if not value.is_finite() or value <= 0:
        raise ValueError("close is not above zero")
    return value


def _history_date(value: object) -> date:
    if not isinstance(value, str):
        raise ValueError("not a date")  # noqa: TRY004 — an unreadable date is ValueError, including one that is not text
    match = _HISTORY_DATE.fullmatch(value.strip())
    month = None if match is None else _month(match.group(2))
    if match is None or month is None:
        raise ValueError("not a date")
    return _make_date(int(match.group(3)), month, int(match.group(1)))


def _daily_date(value: str) -> date:
    numeric = _DAILY_NUMERIC.fullmatch(value)
    if numeric:
        return _make_date(int(numeric.group(3)), int(numeric.group(2)), int(numeric.group(1)))
    word = _DAILY_WORD.fullmatch(value)
    month = None if word is None else _month(word.group(2))
    if word is None or month is None:
        raise ValueError("not a date")
    return _make_date(int(word.group(3)), month, int(word.group(1)))


def _load_history(text: str) -> list[object]:
    try:
        loaded = json.loads(text, parse_float=Decimal, parse_int=Decimal)
    except json.JSONDecodeError:
        raise ValueError("history is not json") from None
    if isinstance(loaded, dict):
        inner = loaded.get("d", None)
        if set(loaded) != {"d"} or not isinstance(inner, str):
            raise ValueError("history is not a list")
        if inner.strip() == "":
            raise ValueError("body is empty")
        if inner.lstrip().startswith("<"):
            raise ValueError("body is an html page")
        try:
            loaded = json.loads(inner, parse_float=Decimal, parse_int=Decimal)
        except json.JSONDecodeError:
            raise ValueError("history is not json") from None
    if not isinstance(loaded, list):
        raise ValueError("history is not a list")  # noqa: TRY004 — a page or a wrong JSON shape is ValueError, not a type error
    return loaded


def _ascending(found: dict[date, Decimal]) -> dict[date, Decimal]:
    return {day: found[day] for day in sorted(found)}


def parse_history(body: str | bytes) -> dict[date, Decimal]:
    """Nifty IPO closes from the history JSON. Newest first in the file, ascending in the result."""
    rows = _load_history(_text(body))
    found: dict[date, Decimal] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("history row is not an object")  # noqa: TRY004 — a row that is not an object is a bad file
        raw_name = row.get("INDEX_NAME")
        if not isinstance(raw_name, str) or raw_name.strip().casefold() != _HISTORY_NAME:
            raise ValueError("index name is not Nifty IPO")
        day = _history_date(row.get("HistoricalDate"))
        close = _close(row.get("CLOSE"))
        if day in found:
            raise ValueError("two closes for one date")
        found[day] = close
    return _ascending(found)


def parse_daily(csv_bytes: bytes | str, name: str = "Nifty IPO") -> dict[date, Decimal] | None:
    """One index from ind_close_all. None when that name is not in a readable file."""
    if not isinstance(name, str) or name.strip() == "":
        raise ValueError("index name is empty")
    wanted = name.strip().casefold()
    reader = csv.reader(StringIO(_text(csv_bytes)))
    try:
        header = next(reader)
    except StopIteration:
        raise ValueError("body is empty") from None
    names = [cell.strip() for cell in header]
    missing = [column for column in _DAILY_COLUMNS if column not in names]
    if missing or any(names.count(column) != 1 for column in _DAILY_COLUMNS):
        raise ValueError("daily file is missing a column")
    at = {column: names.index(column) for column in _DAILY_COLUMNS}
    found: dict[date, Decimal] = {}
    matched = False
    width = len(names)
    for cells in reader:
        if not cells or all(cell.strip() == "" for cell in cells):
            continue
        if len(cells) < width:
            raise ValueError("daily row is short")
        label = cells[at["Index Name"]].strip()
        if label.casefold() != wanted:
            continue
        matched = True
        day = _daily_date(cells[at["Index Date"]].strip())
        close = _close(cells[at["Closing Index Value"]])
        if day in found:
            raise ValueError("two closes for one date")
        found[day] = close
    if not matched:
        return None
    return _ascending(found)


def overlap(history: Mapping[date, Decimal], daily: Mapping[date, Decimal]) -> tuple[date, ...]:
    """Dates where daily differs from history by more than 0.05 percent of the history close."""
    if not isinstance(history, Mapping) or not isinstance(daily, Mapping):
        raise ValueError("closes are not a table")  # noqa: TRY004 — overlap rejects a missing table as ValueError
    for table in (history, daily):
        for day, value in table.items():
            if type(day) is not date:
                raise ValueError("close date is not a date")
            _require_decimal(value)
    dates = []
    for day in sorted(set(history) & set(daily)):
        left = history[day]
        right = daily[day]
        if abs(left - right) * Decimal(100) > left * _BAND:
            dates.append(day)
    return tuple(dates)
