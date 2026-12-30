"""NSE and BSE IPO list replies, read into issues. No database and no network: the caller passes the replies.

Figures are Decimal, never float. A JSON float, which is how BSE sends a price, is Decimal(str(value)), so 114.00
stays 114.0 and a value such as 10.1 is not the binary expansion. A whole value that is blank, "-", "######" or the
word null is missing, and missing stays missing: it is not zero. An int is exact and is read. A bool is not a number.

Dates are calendar dates. NSE writes 14-OCT-2019: the month is a word, and the T in OCT is not a separator.
15-Oct-2026 is the same shape. BSE writes 2019-10-24T00:00:00. The T is accepted only after a numeric
year-month-day, and the date is the one written, with no timezone shift. A date that is not a real day is unreadable.

name_key lowercases the name, keeps words of letters and digits, and drops limited, ltd, the, and, india, private,
pvt, co, company, corporation and corp. Before that it drops a trailing ending, with any spacing: "- FPO",
"-Issue Withdrawn", "FPO - Issue Withdrawn", "-Special Withdrawal Option" and "- Withdrawal Window". The stored
name has that ending removed and its spaces collapsed. It still carries Limited and the other words. Security type
and series are stored in upper case. Status is stored as Active, Closed or Forthcoming.

parse_past unions several JSON lists. One issue per symbol, open date and security type. The type EQUITY, in
either case, is an older spelling of EQ or BE: that row joins the EQ or BE issue with the same symbol and opening
date, in either order, and the two fill each other's gaps. The stored type is the partner's. When both an EQ and a
BE issue exist, the EQUITY row joins the EQ one. With no such partner it is stored as EQ. An EQUITY row is never
recovered. A missing close, price,
price band or listing date is filled from another copy, and the kind is decided on the filled issue. Copies that
disagree keep the lower value. A price band is one pair: the lower pair wins, and a low is never taken from a
different copy than its high. A withdrawn ending on any copy wins over an FPO ending. A row is kept when it opened
on or after since and on or before today. today is also the clock for the unlisted check. A readable row outside
that window is left out and is not a skipped row. An unreadable row is skipped even when its open date is outside
the window, or when the open date itself cannot be read.

facts, the fourth argument, defaults to None. It is a dict of (symbol, opened) to Fact(listed, price), filled by
the caller from other sources. Fact is frozen: listed is a date and price is Decimal or None. A fact is used only
for an EQ or BE issue that no copy of the lists gives a listing date. The lists' own values always win. listed is
used only when it is 0 to 30 days after the closing date, both ends included. Any other listing date drops the
fact completely, and its price is not used either. price fills the issue price only when no copy has one. The kind
is decided after that, so an issue whose only gap was the listing date is an ipo, not withdrawn. A name ending
that says withdrawn or FPO still wins. Facts that were not used are returned on PastList.unused, a tuple of their
keys in sorted order. A facts value that is not a dict of this form raises ValueError. None means no facts.

kind is fpo, withdrawn, bond, other or ipo, decided in that order. "FPO - Issue Withdrawn" and "-Issue Withdrawn"
are withdrawn. "- FPO" is fpo. Those win over the day-count rules. "Special Withdrawal Option" and "Withdrawal
Window" are ordinary IPOs: investors could withdraw bids. A row that still has no listing date more than 30 days
after it closed is withdrawn. The 30th day is not enough. An EQ or BE row whose issue price is below the low end
of its price band, and whose listing date is more than 60 days after it closed, is bond. The 60th day is not
enough. An EQ or BE row that is not already withdrawn, fpo or bond is other when its issue price is below the low
end of its band, or when its listing date is before its closing date. A listing on the closing day is not before
the close. With a price at or above the low end, that row stays ipo. mainboard leaves other out, and a row of
kind other is never recovered. A band with one number, such as "Rs 1000", has that number as both ends. IV and RR
are trusts. Their band can look like a share's, and the bond and other rules do not apply to them. Anything else
is ipo.

parse_current unions the current and upcoming lists. One issue per symbol and start date. Closed issues also sit in
the upcoming list. Where the status disagrees, Closed wins over Active and Active wins over Forthcoming. An issue
whose name ends as FPO or withdrawn on any copy is not an issue: it is left out, and a withdrawn one is returned on
CurrentList.withdrawn as (symbol, opened, series) so a stored row can be marked.

parse_bse_listings reads {"Table": [...]}. A year with none is {"Table": []}. parse_bse_count reads
{"Table": [{"NoOfIpo", "NoOfSMEIpo"}]}. The first readable count row is kept and a later readable row is an extra
count row. A reply that is not a list, or a count or listing reply with no Table, raises ValueError. One unreadable
row is returned in skipped with its reason. The other rows are still read.

mainboard keeps the kind ipo rows of type EQ or BE, and adds recovered rows. A row of kind other is left out and
is never recovered. NSE files some IPOs under a bond the company issued later: the row carries the bond's symbol,
type and listing date, and the IPO's own dates and price band. A row is recovered when its type is not EQ, BE,
EQUITY, SME, IV or RR, it has a close date, its kind is not other, and a BSE listing has the
same name_key and a ListedOn 0 to 30 days after the close, both ends included. The recovered issue has symbol None,
the BSE price, the BSE listing date, kind ipo and recovered True. The name, the open, the close, the band and the
security type stay with the NSE row. The same company and opening date is recovered once, from the first row by
symbol and then security type that has a listing in the window. When several listings match, the smallest gap wins,
then the earlier listing date, then the earlier listing in the reply. An EQ or BE row with the same name_key, open
and close blocks recovery. A listing 31 days later, or before the close, does not recover. A real bond priced at
Rs.1000 with no BSE share listing in that window stays out.

counts_by_year counts issues by the year of the listing date. A missing listing date is not counted, and a year
with none is absent rather than zero. count_gap(ours, bse) is the signed Decimal (ours - bse) / bse. A bse of zero
raises ValueError. A float is not accepted.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

# Still unlisted on the 30th day after the close. Withdrawn starts the day after that.
_LISTING_WAIT = timedelta(days=30)
# A listing on the 60th day after the close is not a bond. The gap has to be longer.
_BOND_GAP = timedelta(days=60)
# ListedOn on the close day through the 30th day after it. The 31st day is a different listing.
_RECOVERY_DAYS = 30
# A fact's listing date counts on the close day through the 30th day. The 31st day drops the fact, price included.
_FACT_DAYS = 30

_EQUITY = frozenset({"EQ", "BE"})
_NO_RECOVERY = frozenset({"EQ", "BE", "EQUITY", "SME", "IV", "RR"})
_STOP = frozenset({
    "limited", "ltd", "the", "and", "india", "private", "pvt", "co", "company", "corporation", "corp",
})
_BLANK = frozenset({"", "-", "######", "null"})
_STATUS = {"active": "Active", "closed": "Closed", "forthcoming": "Forthcoming"}
_STATUS_RANK = {"Forthcoming": 0, "Active": 1, "Closed": 2}

_MONTHS: dict[str, int] = {}
for _number, _name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"),
    start=1,
):
    _MONTHS[_name] = _number
    _MONTHS[_name[:3]] = _number

# Endings are tried in this order, and again after one is removed. Withdrawn wins over fpo when both were present.
_ENDINGS = (
    ("withdrawn", re.compile(r"(?:\s*-\s*|\s+)fpo\s*-\s*issue\s+withdrawn\s*$", re.IGNORECASE)),
    ("withdrawn", re.compile(r"\s*-\s*issue\s+withdrawn\s*$", re.IGNORECASE)),
    (None, re.compile(r"\s*-\s*special\s+withdrawal\s+option\s*$", re.IGNORECASE)),
    (None, re.compile(r"\s*-\s*withdrawal\s+window\s*$", re.IGNORECASE)),
    ("fpo", re.compile(r"\s*-\s*fpo\s*$", re.IGNORECASE)),
)
_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](?:\d{2}:\d{2}:\d{2}(?:\.\d+)?)?)?\Z")
_DMY = re.compile(r"(\d{1,2})-([A-Za-z]+)-(\d{4})\Z")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_PLAIN_NUMBER = re.compile(r"\d+(?:\.\d+)?\Z")


class _Bad(Exception):
    """One row could not be read. The reason is returned with the row and the rest of the reply continues."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Skipped:
    """The original row and a short reason. The row is the caller's object."""
    row: object
    reason: str


@dataclass(frozen=True)
class Fact:
    """A listing date and an issue price from another source, for one symbol and the day it opened."""
    listed: date
    price: Decimal | None


@dataclass(frozen=True)
class PastIssue:
    """One past issue. kind is fpo, withdrawn, bond, other or ipo. price is the issue price, not the band."""
    name: str
    symbol: str
    security_type: str
    opened: date
    closed: date | None
    price: Decimal | None
    price_low: Decimal | None
    price_high: Decimal | None
    listed: date | None
    kind: str


@dataclass(frozen=True)
class PastList:
    """The issues that were read, the rows that could not be read, and the fact keys that were not used."""
    issues: tuple[PastIssue, ...]
    skipped: tuple[Skipped, ...]
    unused: tuple[tuple[str, date], ...] = ()


@dataclass(frozen=True)
class CurrentIssue:
    """One current or upcoming issue. size is the issue size. The price fields are the band."""
    name: str
    symbol: str
    series: str
    status: str
    opened: date
    closed: date | None
    price_low: Decimal | None
    price_high: Decimal | None
    size: Decimal | None


@dataclass(frozen=True)
class CurrentList:
    issues: tuple[CurrentIssue, ...]
    skipped: tuple[Skipped, ...]
    withdrawn: tuple[tuple[str, date, str], ...] = ()


@dataclass(frozen=True)
class BseListing:
    """One BSE listing. price is IssuePrice and listing_close is the close on listing day."""
    name: str
    price: Decimal | None
    listed: date
    listing_close: Decimal | None


@dataclass(frozen=True)
class BseListings:
    listings: tuple[BseListing, ...]
    skipped: tuple[Skipped, ...]


@dataclass(frozen=True)
class BseCount:
    """The year's counts. ipo is NoOfIpo and sme is NoOfSMEIpo."""
    ipo: Decimal
    sme: Decimal


@dataclass(frozen=True)
class BseCountList:
    """count is None when no row could be read. A missing count is not zero."""
    count: BseCount | None
    skipped: tuple[Skipped, ...]


@dataclass(frozen=True)
class MainboardIssue:
    """A mainboard IPO. recovered is True when the price and the listing date came from BSE and symbol is None."""
    name: str
    symbol: str | None
    security_type: str
    opened: date
    closed: date | None
    price: Decimal | None
    price_low: Decimal | None
    price_high: Decimal | None
    listed: date | None
    kind: str
    recovered: bool


@dataclass(frozen=True)
class _Past:
    name: str
    name_kind: str | None
    symbol: str
    security_type: str
    opened: date
    closed: date | None
    price: Decimal | None
    price_low: Decimal | None
    price_high: Decimal | None
    listed: date | None


@dataclass(frozen=True)
class _Current:
    name: str
    symbol: str
    series: str
    status: str
    opened: date
    closed: date | None
    price_low: Decimal | None
    price_high: Decimal | None
    size: Decimal | None
    name_kind: str | None = None


def name_key(name: str) -> str:
    """The comparison key: endings removed, then lower-case words, without the dropped company words."""
    if not isinstance(name, str):
        raise ValueError("name is not text")  # noqa: TRY004 — callers compare a text key, and a non-string is bad input
    text, _ignored = _strip_ending(name)
    words = re.findall(r"[0-9A-Za-z]+", text.casefold())
    return " ".join(word for word in words if word not in _STOP)


def parse_past(replies, since, today, facts=None) -> PastList:
    """The past-issue lists in `replies`, opened from `since` through `today`, one row per identity.

    `facts` is an optional dict of (symbol, opened) to Fact. None means the caller has none.
    """
    known = _read_facts(facts)
    lists = _reply_lists(replies)
    since_date = _require_day(since, "since")
    today_date = _require_day(today, "today")
    skipped: list[Skipped] = []
    raws: list[_Past] = []
    for reply in lists:
        for row in reply:
            try:
                parsed = _past_row(row)
            except _Bad as exc:
                skipped.append(Skipped(row, exc.reason))
                continue
            if parsed.opened < since_date or parsed.opened > today_date:
                continue
            raws.append(parsed)
    grouped = _group_past(raws)
    used: set[tuple[str, date]] = set()
    issues = []
    for key in grouped:
        merged = _merge_past(grouped[key])
        filled, consumed = _apply_fact(merged, known)
        if consumed is not None:
            used.add(consumed)
        issues.append(PastIssue(
            filled.name, filled.symbol, filled.security_type, filled.opened, filled.closed, filled.price,
            filled.price_low, filled.price_high, filled.listed, _kind(filled, today_date),
        ))
    issues.sort(key=lambda issue: (issue.opened, issue.symbol, issue.security_type))
    unused = tuple(sorted(key for key in known if key not in used))
    return PastList(tuple(issues), tuple(skipped), unused)


def parse_current(replies) -> CurrentList:
    """The current and upcoming lists together, one issue per symbol and start date."""
    skipped: list[Skipped] = []
    raws: list[_Current] = []
    for reply in _reply_lists(replies):
        for row in reply:
            try:
                raws.append(_current_row(row))
            except _Bad as exc:
                skipped.append(Skipped(row, exc.reason))
    grouped: dict[tuple, list[_Current]] = {}
    for row in raws:
        grouped.setdefault((row.symbol, row.opened), []).append(row)
    issues, withdrawn = [], []
    for (symbol, opened), copies in grouped.items():
        kinds = {c.name_kind for c in copies}
        if "withdrawn" in kinds:
            withdrawn.append((symbol, opened, _merge_current(copies).series))
        elif "fpo" not in kinds:
            issues.append(_merge_current(copies))
    issues.sort(key=lambda issue: (issue.opened, issue.symbol))
    return CurrentList(tuple(issues), tuple(skipped), tuple(sorted(withdrawn)))


def parse_bse_listings(reply) -> BseListings:
    """One year's BSE listings. An empty Table is a year with none."""
    skipped: list[Skipped] = []
    listings: list[BseListing] = []
    for row in _table(reply):
        try:
            listings.append(_bse_listing(row))
        except _Bad as exc:
            skipped.append(Skipped(row, exc.reason))
    return BseListings(tuple(listings), tuple(skipped))


def parse_bse_count(reply) -> BseCountList:
    """The year's IPO and SME counts. No readable row leaves count None."""
    chosen: BseCount | None = None
    skipped: list[Skipped] = []
    for row in _table(reply):
        try:
            parsed = _bse_count(row)
        except _Bad as exc:
            skipped.append(Skipped(row, exc.reason))
            continue
        if chosen is None:
            chosen = parsed
        else:
            skipped.append(Skipped(row, "extra count row"))
    return BseCountList(chosen, tuple(skipped))


def mainboard(past, bse_listings) -> tuple[MainboardIssue, ...]:
    """Kind ipo of type EQ or BE, plus IPOs recovered from a later bond row when BSE listed the share.

    Kind other is left out of this list and is never recovered.
    """
    issues = tuple(_part(past, "issues"))
    listings = tuple(_part(bse_listings, "listings"))
    by_name: dict[str, list[BseListing]] = {}
    for listing in listings:
        by_name.setdefault(name_key(listing.name), []).append(listing)
    equity = {
        (name_key(issue.name), issue.opened, issue.closed)
        for issue in issues if issue.security_type.upper() in _EQUITY
    }
    kept = [
        _from_past(issue, symbol=issue.symbol, price=issue.price, listed=issue.listed, recovered=False)
        for issue in issues if issue.kind == "ipo" and issue.security_type.upper() in _EQUITY
    ]
    recovered: list[MainboardIssue] = []
    seen: set[tuple] = set()
    ordered = sorted(issues, key=lambda issue: (issue.opened, issue.symbol, issue.security_type))
    for issue in ordered:
        if issue.kind == "other" or issue.security_type.upper() in _NO_RECOVERY or issue.closed is None:
            continue
        opening = (name_key(issue.name), issue.opened)
        if opening in seen or (opening[0], issue.opened, issue.closed) in equity:
            continue
        match = _best_listing(by_name.get(opening[0], ()), issue.closed)
        if match is None:
            continue
        seen.add(opening)
        recovered.append(_from_past(issue, symbol=None, price=match.price, listed=match.listed, recovered=True))
    rows = kept + recovered
    rows.sort(key=lambda issue: (issue.opened, issue.name, issue.symbol or "", issue.security_type))
    return tuple(rows)


def counts_by_year(issues) -> dict[int, int]:
    """How many issues listed in each year. A missing listing date is left out, not counted as zero."""
    counts: dict[int, int] = {}
    for issue in _part(issues, "issues"):
        listed = issue.listed
        if listed is None:
            continue
        counts[listed.year] = counts.get(listed.year, 0) + 1
    return dict(sorted(counts.items()))


def count_gap(ours, bse) -> Decimal:
    """The signed fraction (ours - bse) / bse. Zero bse has no fraction and raises ValueError."""
    left = _as_decimal(ours, "ours")
    right = _as_decimal(bse, "bse")
    if right == 0:
        raise ValueError("bse count is zero")
    return (left - right) / right


def _strip_ending(name: str) -> tuple[str, str | None]:
    text = " ".join(name.split())
    kind = None
    for _turn in range(4):
        for forced, pattern in _ENDINGS:
            match = pattern.search(text)
            if match is None:
                continue
            updated = " ".join(text[:match.start()].split())
            if updated == text:
                return text, kind
            text = updated
            if forced == "withdrawn":
                kind = "withdrawn"
            elif forced == "fpo" and kind != "withdrawn":
                kind = "fpo"
            break
        else:
            break
    return text, kind


def _kind(row: _Past, today: date) -> str:
    """withdrawn by name, fpo by name, unlisted past 30 days, bond, other, then ipo."""
    if row.name_kind == "withdrawn":
        return "withdrawn"
    if row.name_kind == "fpo":
        return "fpo"
    if row.listed is None and row.closed is not None and today > row.closed + _LISTING_WAIT:
        return "withdrawn"
    if _bond(row):
        return "bond"
    if _other(row):
        return "other"
    return "ipo"


def _price_below_band(row: _Past) -> bool:
    return row.price is not None and row.price_low is not None and row.price < row.price_low


def _listed_before_close(row: _Past) -> bool:
    """A listing on the closing day itself is not before the close."""
    return row.listed is not None and row.closed is not None and row.listed < row.closed


def _bond(row: _Past) -> bool:
    """EQ or BE, price strictly below the band, listed more than 60 days after the close."""
    return (row.security_type in _EQUITY and _price_below_band(row) and row.listed is not None
            and row.closed is not None and row.listed > row.closed + _BOND_GAP)


def _other(row: _Past) -> bool:
    """EQ or BE that cannot be an IPO: price below the band when the bond rule does not apply, or listed early."""
    if row.security_type not in _EQUITY or _bond(row):
        return False
    if _price_below_band(row):
        return True
    return _listed_before_close(row)


def _parse_date(text: str) -> date:
    """The calendar date in `text`. The T inside OCT is part of the month, not the BSE time separator."""
    iso = _ISO_DATE.fullmatch(text)
    if iso:
        year, month, day = int(iso.group(1)), int(iso.group(2)), int(iso.group(3))
    else:
        dmy = _DMY.fullmatch(text)
        month_name = None if dmy is None else _MONTHS.get(dmy.group(2).casefold())
        if dmy is None or month_name is None:
            raise ValueError("not a date")
        year, month, day = int(dmy.group(3)), month_name, int(dmy.group(1))
    try:
        return date(year, month, day)
    except ValueError:
        raise ValueError("not a date") from None


def _read_date(value, *, required: bool, missing: str, bad: str) -> date | None:
    if value is None or (isinstance(value, str) and _blank(value)):
        if required:
            raise _Bad(missing)
        return None
    if not isinstance(value, str):
        raise _Bad(bad)
    try:
        return _parse_date(value.strip())
    except ValueError:
        raise _Bad(bad) from None


def _json_decimal(value) -> Decimal:
    """An exact int, or Decimal(str(value)) for a JSON float. A bool is not a number."""
    if type(value) is bool:
        raise ValueError("not a number")
    if type(value) is int:
        number = Decimal(value)
    elif type(value) is float:
        if not math.isfinite(value):
            raise ValueError("not a number")
        number = Decimal(str(value))
    elif isinstance(value, str):
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            raise ValueError("not a number") from None
    elif isinstance(value, Decimal):
        number = value
    else:
        raise ValueError("not a number")
    if not number.is_finite():
        raise ValueError("not a number")
    return number


def _nse_price(value) -> Decimal | None:
    """The past issue price. A float is already rounded, so the row is unreadable rather than stored."""
    if value is None:
        return None
    if type(value) is int:
        return Decimal(value)
    if isinstance(value, str):
        text = value.replace("\r", "").strip()
        if _blank(text):
            return None
        if _PLAIN_NUMBER.fullmatch(text) is None:
            raise _Bad("price is not a number")
        return Decimal(text)
    raise _Bad("price is not a number")


def _band(value) -> tuple[Decimal | None, Decimal | None]:
    """The low and high of a price band. One number is both ends. A trailing carriage return is spacing."""
    if value is None:
        return None, None
    if not isinstance(value, str):
        raise _Bad("price range is not a band")
    text = value.replace("\r", " ").replace("\n", " ").strip()
    if _blank(text):
        return None, None
    found = _NUMBER.findall(text)
    if len(found) == 1:
        number = Decimal(found[0])
        return number, number
    if len(found) == 2 and Decimal(found[0]) <= Decimal(found[1]):
        return Decimal(found[0]), Decimal(found[1])
    raise _Bad("price range is not a band")


def _optional_number(value, bad: str) -> Decimal | None:
    if value is None or (isinstance(value, str) and _blank(value)):
        return None
    try:
        return _json_decimal(value)
    except ValueError:
        raise _Bad(bad) from None


def _required_number(value, missing: str, bad: str) -> Decimal:
    if value is None or (isinstance(value, str) and _blank(value)):
        raise _Bad(missing)
    try:
        return _json_decimal(value)
    except ValueError:
        raise _Bad(bad) from None


def _text_name(row: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and not _blank(value):
            return " ".join(value.split())
    raise _Bad("name is missing")


def _code(value, missing: str) -> str:
    if isinstance(value, str) and not _blank(value):
        return value.strip()
    raise _Bad(missing)


def _past_row(row) -> _Past:
    if not isinstance(row, dict):
        raise _Bad("row is not an object")
    name, name_kind = _strip_ending(_text_name(row, ("companyName", "company")))
    if not name:
        raise _Bad("name is missing")
    low, high = _band(row.get("priceRange"))
    return _Past(
        name, name_kind, _code(row.get("symbol"), "symbol is missing"),
        _code(row.get("securityType"), "security type is missing").upper(),
        _read_date(row.get("ipoStartDate"), required=True, missing="opened is missing", bad="opened is not a date"),
        _read_date(row.get("ipoEndDate"), required=False, missing="", bad="closed is not a date"),
        _nse_price(row.get("issuePrice")), low, high,
        _read_date(row.get("listingDate"), required=False, missing="", bad="listed is not a date"),
    )


def _current_row(row) -> _Current:
    if not isinstance(row, dict):
        raise _Bad("row is not an object")
    name, name_kind = _strip_ending(_text_name(row, ("companyName",)))
    if not name:
        raise _Bad("name is missing")
    low, high = _band(row.get("issuePrice"))
    return _Current(
        name, _code(row.get("symbol"), "symbol is missing"),
        _code(row.get("series"), "series is missing").upper(), _status(row.get("status")),
        _read_date(row.get("issueStartDate"), required=True, missing="opened is missing",
                   bad="opened is not a date"),
        _read_date(row.get("issueEndDate"), required=False, missing="", bad="closed is not a date"),
        low, high, _optional_number(row.get("issueSize"), "issue size is not a number"), name_kind,
    )


def _bse_listing(row) -> BseListing:
    if not isinstance(row, dict):
        raise _Bad("row is not an object")
    return BseListing(
        _text_name(row, ("CompanyName",)),
        _optional_number(row.get("IssuePrice"), "price is not a number"),
        _read_date(row.get("ListedOn"), required=True, missing="listed is missing", bad="listed is not a date"),
        _optional_number(row.get("ListingDayClose"), "listing close is not a number"),
    )


def _bse_count(row) -> BseCount:
    if not isinstance(row, dict):
        raise _Bad("row is not an object")
    return BseCount(
        _required_number(row.get("NoOfIpo"), "ipo count is missing", "ipo count is not a number"),
        _required_number(row.get("NoOfSMEIpo"), "sme count is missing", "sme count is not a number"),
    )


def _status(value) -> str:
    if not isinstance(value, str) or _blank(value):
        raise _Bad("status is missing")
    found = _STATUS.get(value.strip().casefold())
    if found is None:
        raise _Bad("status is not known")
    return found


def _group_past(raws: list[_Past]) -> dict[tuple, list[_Past]]:
    """One group per symbol, open date and type. EQUITY joins EQ, or else BE, or else a new EQ group."""
    grouped: dict[tuple, list[_Past]] = {}
    aliases: list[_Past] = []
    for row in raws:
        if row.security_type == "EQUITY":
            aliases.append(row)
        else:
            grouped.setdefault((row.symbol, row.opened, row.security_type), []).append(row)
    for row in aliases:
        eq_key = (row.symbol, row.opened, "EQ")
        be_key = (row.symbol, row.opened, "BE")
        if eq_key in grouped:
            grouped[eq_key].append(row)
        elif be_key in grouped:
            grouped[be_key].append(row)
        else:
            grouped.setdefault(eq_key, []).append(row)
    return grouped


def _stored_type(rows: list[_Past]) -> str:
    """The partner's security type. A group made only of EQUITY rows is stored as EQ."""
    for row in rows:
        if row.security_type != "EQUITY":
            return row.security_type
    return "EQ"


def _merge_past(rows: list[_Past]) -> _Past:
    low, high = _agree_pairs([(row.price_low, row.price_high) for row in rows])
    return _Past(
        _agree([row.name for row in rows]), _merge_name_kind(rows), rows[0].symbol, _stored_type(rows),
        rows[0].opened, _agree([row.closed for row in rows]), _agree([row.price for row in rows]),
        low, high, _agree([row.listed for row in rows]),
    )


def _apply_fact(row: _Past, facts: dict[tuple[str, date], Fact]) -> tuple[_Past, tuple[str, date] | None]:
    """Fill a missing listing from a fact when the date is 0 to 30 days after the close. Otherwise leave the row."""
    key = (row.symbol, row.opened)
    fact = facts.get(key)
    if fact is None or not _fact_in_window(row, fact):
        return row, None
    price = row.price if row.price is not None else fact.price
    filled = _Past(
        row.name, row.name_kind, row.symbol, row.security_type, row.opened, row.closed,
        price, row.price_low, row.price_high, fact.listed,
    )
    return filled, key


def _fact_in_window(row: _Past, fact: Fact) -> bool:
    """True for an EQ or BE issue with no listing date of its own, when the fact is 0 to 30 days after the close."""
    if row.security_type not in _EQUITY or row.listed is not None or row.closed is None:
        return False
    return 0 <= (fact.listed - row.closed).days <= _FACT_DAYS


def _read_facts(facts) -> dict[tuple[str, date], Fact]:
    """None is no facts. Anything else has to be a dict of (symbol, opened) to Fact, or it raises ValueError."""
    if facts is None:
        return {}
    if not isinstance(facts, dict):
        raise ValueError("facts is not a dict")  # noqa: TRY004 — a fact table that is not a dict is rejected, not cast
    for key, fact in facts.items():
        if (not isinstance(key, tuple) or len(key) != 2 or not isinstance(key[0], str)
                or type(key[1]) is not date):
            raise ValueError("fact key is not a symbol and an open date")
        if type(fact) is not Fact:
            raise ValueError("fact is not a Fact")
        if type(fact.listed) is not date:
            raise ValueError("fact listed is not a date")
        if fact.price is not None and (type(fact.price) is not Decimal or not fact.price.is_finite()):
            raise ValueError("fact price is not a decimal")
    return facts


def _merge_name_kind(rows: list[_Past]) -> str | None:
    kind = None
    for row in rows:
        if row.name_kind == "withdrawn":
            return "withdrawn"
        if row.name_kind == "fpo":
            kind = "fpo"
    return kind


def _merge_current(rows: list[_Current]) -> CurrentIssue:
    low, high = _agree_pairs([(row.price_low, row.price_high) for row in rows])
    return CurrentIssue(
        _agree([row.name for row in rows]), rows[0].symbol, _agree([row.series for row in rows]),
        max((row.status for row in rows), key=_STATUS_RANK.__getitem__), rows[0].opened,
        _agree([row.closed for row in rows]), low, high, _agree([row.size for row in rows]),
    )


def _agree(values):
    """The one present value. When copies disagree, the lower one, so reply order does not matter."""
    present = [value for value in values if value is not None]
    if not present:
        return None
    if all(value == present[0] for value in present):
        return present[0]
    return min(present)


def _agree_pairs(pairs: list[tuple[Decimal | None, Decimal | None]]) -> tuple[Decimal | None, Decimal | None]:
    present = [pair for pair in pairs if pair != (None, None)]
    if not present:
        return None, None
    if all(pair == present[0] for pair in present):
        return present[0]
    return min(present)


def _from_past(issue, *, symbol, price, listed, recovered: bool) -> MainboardIssue:
    return MainboardIssue(
        issue.name, symbol, issue.security_type, issue.opened, issue.closed, price, issue.price_low,
        issue.price_high, listed, "ipo", recovered,
    )


def _best_listing(listings, closed: date) -> BseListing | None:
    found = []
    for index, listing in enumerate(listings):
        delta = (listing.listed - closed).days
        if 0 <= delta <= _RECOVERY_DAYS:
            found.append((delta, listing.listed, index, listing))
    if not found:
        return None
    found.sort()
    return found[0][3]


def _as_decimal(value, label: str) -> Decimal:
    if type(value) is bool or isinstance(value, float):
        raise ValueError(f"{label} is not a decimal")
    if type(value) is int:
        return Decimal(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{label} is not a decimal")
        return value
    if isinstance(value, str):
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            raise ValueError(f"{label} is not a decimal") from None
        if not number.is_finite():
            raise ValueError(f"{label} is not a decimal")
        return number
    raise ValueError(f"{label} is not a decimal")


def _reply_lists(replies) -> list:
    if not isinstance(replies, list):
        raise ValueError("replies is not a list")  # noqa: TRY004 — a reply that is not a list is rejected, not cast
    for reply in replies:
        if not isinstance(reply, list):
            raise ValueError("a reply is not a list")  # noqa: TRY004
    return replies


def _table(reply) -> list:
    if not isinstance(reply, dict) or "Table" not in reply:
        raise ValueError("no Table")
    table = reply["Table"]
    if not isinstance(table, list):
        raise ValueError("Table is not a list")  # noqa: TRY004
    return table


def _require_day(value, label: str) -> date:
    if type(value) is not date:
        raise ValueError(f"{label} is not a date")
    return value


def _part(value, attr: str):
    """A parse result's rows, or the sequence itself when the caller already took them out."""
    rows = getattr(value, attr, None)
    if isinstance(rows, tuple):
        return rows
    return value


def _blank(value: str) -> bool:
    return value.strip().casefold() in _BLANK


__all__ = [
    "BseCount", "BseCountList", "BseListing", "BseListings", "CurrentIssue", "CurrentList", "Fact",
    "MainboardIssue", "PastIssue", "PastList", "Skipped", "count_gap", "counts_by_year", "mainboard", "name_key",
    "parse_bse_count", "parse_bse_listings", "parse_current", "parse_past",
]
