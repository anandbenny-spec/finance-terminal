"""One reply from NSE's IPO detail endpoint, read into an issue and its book. No database and no network: the caller
passes the reply dict. `bidDetails` is ignored (that block is NSE's alone).

Figures are Decimal, never float. `number` reads plain digits, a decimal point or an exponent (`1.41E7` is 14100000,
not 1.41). Empty or the word null is None. Anything else raises ValueError, and a cell that raises makes the book
broken: a damaged offered such as a leading quote is never stripped down to digits and turned into a subscription.
The one exception is a row whose whole figures sit inside a matching pair of quotes and are confirmed by its own
stated times (`_figures`).

The book keeps a row whose srNo is digits or digits.digits, and the Total row, and skips the header. A srNo with a
letter (1(a), 2.1(b)) is not kept. "Individuals(Other than RIIs)" contains the letters RII and is not the retail row:
retail is the word "retail", or a label that is only "RII" or "RIIs". Rows whose srNo is a whole number are the ones
that must add up to Total, within 0.1% on offered and on bid. The dotted rows (2.1, 2.2) are kept but not added,
because they sit inside the whole-number parent. NSE rounds a stated times to two decimals, so it agrees when it is
within 1% of bid / offered or within 0.005 of it, whichever is more: the book breaks only when
abs(stated - ratio) > max(ratio * 0.01, 0.005). A missing times is bid / offered and marked derived only when that
figure was worked out: offered above zero and a bid present. Otherwise times stays empty and times_derived is false.
Only state "ok" carries rows. "missing" means none were kept.
"empty" means Total's offered is zero or null (a missing Total is a null offered). A blank figure is not added as
zero.

The issue-size sentence is cut at the first word starting "includ" or at the word "anchor", whichever comes first,
together with an "and" or brackets directly before it. Face value is removed before amounts are read: an optional
"face value", an optional "of", then a currency amount, an optional "/-", and "each", "per share" or "per equity
share". "fresh issue", "offer for sale", "offer of sale" and the word "ofs" then split what remains. A repeated mark
keeps the first part that has an amount. "and" or "&" inside a part starts another lot (not before "aggregating",
and a lot that names a reservation is left out); an amount joined by "and" to the only mark is the other part.
"[.]" is not a number. Units are million, millions and mn (1000000),
billion and billions (1000000000), crore, crores and cr (10000000), and lakh, lakhs, lac and lacs (100000). A
currency sign before a number with a unit makes it rupees, even when "equity shares" follows the unit. A currency
sign, a number with no unit, and then "shares" or "equity shares" is a share count: the sign is a slip. A number
with a unit and no currency sign, followed by "shares", is shares, unless it comes to 1000000000 or more, when it is
no amount. A rupee amount with no unit and below 10000000 is not the size of an issue: it is skipped and the next
amount in the part is read. A unit after a figure, with no currency sign and not followed by "shares", is rupees.

A price written "<price> to <price>" uses the number directly before "to" and the one after it, whatever stands in
front of them. If either end cannot be read, both are absent, never one end alone. A single price is both ends only
when no second number follows it directly after a hyphen, an en dash or a slash, with or without spaces and a
currency sign ("Rs.50/-" is still one price). Two prices joined by a hyphen or an en dash, each with its own currency
sign and nothing else, are a band ("Rs 480 - Rs 505"). Any other hyphen, en dash or slash between two numbers leaves
both ends absent. A band whose low is above its high is absent. An offer period also accepts "September 29, 2020 to October 1,
2020". A period with one date leaves the close empty.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

_SUM_TOL = Decimal("0.001")       # parts within 0.1% of the total; equal to 0.1% still agrees
_TIMES_TOL = Decimal("0.01")      # 1% of bid / offered
_TIMES_ABS = Decimal("0.005")     # NSE prints a stated times to two decimals; within 0.005 still agrees
_CELLS = (("noOfShareOffered", "offered"), ("noOfSharesBid", "bid"), ("noOfTotalMeant", "times"))

_NUMBER = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_MONTHS = {name: i for i, name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"), start=1)}
_MONTHS.update({name[:3]: i for name, i in list(_MONTHS.items())})
_MONTHS["sept"] = 9

# "31-Oct-2025 19:00:00", "11th November 2020 at 1800 hrs", "17th Nov 2021 at 17.00 hrs".
_AS_ON = re.compile(
    r"(\d{1,2})(?:st|nd|rd|th)?"
    r"[-\s]+([A-Za-z]+)"
    r"[-\s]+(\d{4})"
    r"(?:[,\s]+at)?"
    r"\s+(\d{1,2})"
    r"(?:[:.](\d{2})|(\d{2}))"
    r"(?::(\d{2}))?"
    r"(?:\s*hrs)?",
    re.IGNORECASE,
)
_SR_KEEP = re.compile(r"\d+(?:\.\d+)?")
_SR_WHOLE = re.compile(r"\d+")
_TWO_LAKH = re.compile(r"\b(?:two|2)\s+lakhs?\b")
_TEN_LAKH = re.compile(r"\b(?:ten|10)\s+lakhs?\b")
_HEADER_SR = {"sr.no.", "sr.no", "srno", "srno."}

_SHARE_CAP = Decimal(1_000_000_000)   # a unit followed by "shares" at or above this is no amount
_RUPEE_FLOOR = Decimal(10_000_000)     # a unitless rupee amount below this is not an issue size

# Longer names first, so "millions" is not read as "million", "lakh" is not read as "lac" and "crore" is not
# read as "cr".
_UNIT_NAME = r"billions|billion|millions|million|crores|crore|lakhs|lacs|lakh|lac|mn|cr"
_NUM = r"(?P<num>\d[\d,]*(?:\.\d+)?)"
_UNIT = rf"(?P<unit>{_UNIT_NAME})\b"
_UNIT_OF = {
    "million": Decimal(1_000_000), "millions": Decimal(1_000_000), "mn": Decimal(1_000_000),
    "billion": Decimal(1_000_000_000), "billions": Decimal(1_000_000_000),
    "crore": Decimal(10_000_000), "crores": Decimal(10_000_000), "cr": Decimal(10_000_000),
    "lakh": Decimal(100_000), "lakhs": Decimal(100_000), "lac": Decimal(100_000), "lacs": Decimal(100_000),
}
# Rs, Rs., Rs. Rs., Re, ₹ or INR. The number is not inside the prefix, so "Rs." is not a decimal point.
_CURRENCY = r"(?:(?:(?:rs|re)\.?\s*){1,2}|₹\s*|inr\s*)"
_SHARE = re.compile(rf"(?<![\d,]){_NUM}(?:\s+{_UNIT})?\s+(?:equity\s+)?shares\b")
# A currency sign with a unit makes the figure rupees even when "equity shares" follows. With no unit, then
# "shares", the sign is a slip and the figure is a share count.
_RUPEE_CUR = re.compile(rf"{_CURRENCY}{_NUM}(?:\s+{_UNIT})?")
_RUPEE_UNIT = re.compile(rf"(?<![\d,]){_NUM}\s+{_UNIT}(?!\s+(?:equity\s+)?shares\b)")
_FACE = re.compile(
    rf"(?:face\s+value\s+)?(?:of\s+)?{_CURRENCY}\d[\d,]*(?:\.\d+)?"
    rf"\s*(?:/-)?\s*(?:per\s+equity\s+share|per\s+share|each)\b"
)
# The first "includ..." or the word "anchor", plus an "and" or brackets directly in front of it.
_CUT = re.compile(
    r"(?:\band\s+)?"
    r"(?:[\(\[]+\s*(?=(?:includ|anchor\b))|(?<![a-z])(?:includ|anchor\b))"
)
_MARK = re.compile(r"fresh issue|offer for sale|offer of sale|\bofs\b")
# "and" or "&" starts another lot of shares or money, unless what follows only totals the one before it.
_JOIN = re.compile(r"(?:\band\b|&)(?!\s*aggregating\b)")
_JOINED = re.compile(r"(?:\band|&)\s*(?:an?\b\s*)?(?:additional\b\s*)?$")
_CUR_AMT = re.compile(rf"{_CURRENCY}(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
_PRICE_BAND = re.compile(
    r"(?P<low>\d[\d,]*(?:\.\d+)?)[^\d]*\bto\b[^\d]*(?P<high>\d[\d,]*(?:\.\d+)?)",
    re.IGNORECASE,
)
# Two prices, each with its currency sign, joined by a hyphen or an en dash: IRM Energy's band is written this way.
_PRICE_DASH = re.compile(
    rf"\s*{_CURRENCY}(?P<low>\d[\d,]*(?:\.\d+)?)\s*(?:-|–)\s*{_CURRENCY}(?P<high>\d[\d,]*(?:\.\d+)?)\D*",
    re.IGNORECASE,
)
# Any other second number after a hyphen, an en dash or a slash is not a price. "/-" has no second number.
_PRICE_JOIN = re.compile(
    rf"\d[\d,]*(?:\.\d+)?\s*(?:-|–|/)\s*(?:{_CURRENCY})?\d",
    re.IGNORECASE,
)
_DATE_TOKEN = re.compile(
    r"\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}-[A-Za-z]+-\d{4}"
    r"|[A-Za-z]+\s+\d{1,2},\s*\d{4}"
)
_LOT = re.compile(r"(?<![\d,.])(\d[\d,]*)(?![\d,.])")
# The share count after the word "anchor": the first figure of five digits or more (or comma grouped) that only words
# separate from it, and that isn't money.
_ANCHOR = re.compile(r"anchor[a-z\s]{0,60}?(\d{1,3}(?:,\d{2,3})+|\d{5,})(?![\d.]*\s*(?:million|lakh|lac|crore))",
                     re.IGNORECASE)

_TITLES = {
    "issue period": "period", "issue size": "size", "price range": "price", "face value": "face",
    "bid lot": "lot", "book running lead managers": "managers", "name of the registrar": "registrar",
    "red herring prospectus": "prospectus",
}


@dataclass(frozen=True)
class Amount:
    """Shares and rupees named in one part of an issue-size sentence. Either may be absent."""
    shares: Decimal | None = None
    rupees: Decimal | None = None


@dataclass(frozen=True)
class IssueSize:
    """kind is both, fresh_only, ofs_only, not_stated or no_text. A part with no amount is None. `lots` is filled
    only when a part (or the total) is made of more than one lot: they add up to the issue, and that part is None."""
    kind: str
    fresh: Amount | None
    ofs: Amount | None
    total: Amount | None
    lots: tuple[Amount, ...] = ()


@dataclass(frozen=True)
class BookRow:
    key: str
    label: str
    offered: Decimal | None
    bid: Decimal | None
    times: Decimal | None
    times_derived: bool


@dataclass(frozen=True)
class Book:
    """state is ok, empty, broken or missing. rows is empty unless state is ok."""
    state: str
    as_on: datetime | None
    rows: tuple[BookRow, ...]
    reason: str | None


@dataclass(frozen=True)
class Detail:
    symbol: str | None
    company: str | None
    isin: str | None
    industry: str | None
    listed_on: date | None
    opened: date | None
    closed: date | None
    price_low: Decimal | None
    price_high: Decimal | None
    lot_size: int | None
    face_value: Decimal | None
    lead_managers: str | None
    registrar: str | None
    size_text: str | None
    size: IssueSize
    book: Book
    prospectus_url: str | None


@dataclass(frozen=True)
class _Held:
    sr: str
    label: str
    key: str
    offered: Decimal | None
    bid: Decimal | None
    stated: Decimal | None


def number(text: str | None) -> Decimal | None:
    """A plain number, or None when the cell is empty. Anything else raises ValueError, including a float: a float
    would already have rounded, and an exponent has to be read from the text (`1.41E7`, not 1.41)."""
    if text is None:
        return None
    if not isinstance(text, str):
        # A float is already rounded, so it is not a number we can read. The contract is ValueError, not TypeError.
        raise ValueError(f"not a number: {text!r}")  # noqa: TRY004
    raw = text.strip()
    if not raw or raw.casefold() == "null":
        return None
    if _NUMBER.fullmatch(raw) is None:
        raise ValueError(f"not a number: {text!r}")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {text!r}") from exc
    if not value.is_finite():
        raise ValueError(f"not a number: {text!r}")
    return value


def _exact(value: Decimal) -> Decimal:
    """Drop a fractional zero left by scaling (1234.50 million is 1234500000). Never rounds a real fraction."""
    whole = value.to_integral_value()
    return whole if value == whole else value


def _scaled(raw: str, unit: str | None) -> Decimal:
    value = Decimal(raw.replace(",", ""))
    if unit:
        value *= _UNIT_OF[unit]
    return _exact(value)


def _plain(value) -> str | None:
    """Spaces collapsed and one layer of matching outer quotes removed. Empty and the word null are None."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    while len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = " ".join(text[1:-1].split())
    if not text or text.casefold() == "null":
        return None
    return text


def _tidy(value) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _sr(value) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return " ".join(value.split())
    return ""


def _as_on(value) -> datetime | None:
    """The book's 'as on' clock in Asia/Kolkata, or None when the text isn't one of the exchange's shapes."""
    text = _tidy(value) if isinstance(value, str) else ""
    if not text or text.casefold() == "null":
        return None
    match = _AS_ON.search(text)
    if match is None:
        return None
    month = _MONTHS.get(match.group(2).casefold())
    if month is None:
        return None
    hour = int(match.group(4))
    minute = int(match.group(5) or match.group(6) or 0)
    second = int(match.group(7) or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None
    try:
        return datetime(int(match.group(3)), month, int(match.group(1)), hour, minute, second, tzinfo=IST)
    except ValueError:
        return None


def _header(sr: str, label: str) -> bool:
    if label.casefold() == "category":
        return True
    return sr.casefold().replace(" ", "") in _HEADER_SR


def _key(label: str) -> str:
    """The book's category key. The two NII bands are tested before the NII parent, because both bands say
    'non institutional' and the small band also says 'ten lakh'. Retail is not a search for 'RII'."""
    folded = label.casefold()
    if folded == "total":
        return "total"
    two, ten = _TWO_LAKH.search(folded), _TEN_LAKH.search(folded)
    if two and ten:
        return "nii_small"
    if ten:
        return "nii_large"
    if "non institutional" in folded or "non-institutional" in folded or re.fullmatch(r"niis?", folded):
        return "nii"
    if "qualified institutional" in folded or re.search(r"\bqibs?\b", folded):
        return "qib"
    if "retail" in folded or re.fullmatch(r"riis?", folded):
        return "retail"
    if "employee" in folded:
        return "employee"
    if "policyholder" in folded or "policy holder" in folded:
        return "policyholder"
    if "shareholder" in folded or "share holder" in folded:
        return "shareholder"
    return "other"


def _cell(value, field: str, label: str) -> Decimal | None:
    """One book cell. An int is exact, so it is read. A float is refused: it is already rounded."""
    reason = f"{field} on {label!r} is not a number"
    if value is None or isinstance(value, str):
        text = value
    elif type(value) is int:
        text = str(value)
    else:
        raise ValueError(reason)
    try:
        return number(text)
    except ValueError:
        raise ValueError(reason) from None


def _far(got: Decimal, target: Decimal, tol: Decimal) -> bool:
    """True when `got` is more than `tol` (a fraction of `target`) away. Landing on the tolerance still agrees."""
    if target == 0:
        return got != 0
    return abs(got - target) > abs(target) * tol


def _sum(rows: list[_Held], attr: str) -> tuple[Decimal | None, str | None]:
    """The sum, or (None, reason) when a row's figure is blank. A blank is not zero."""
    total = Decimal(0)
    for row in rows:
        value = getattr(row, attr)
        if value is None:
            return None, f"{attr} is missing on {row.label!r}"
        total += value
    return total, None


def _times_far(stated: Decimal, bid: Decimal | None, offered: Decimal | None) -> bool:
    """A stated times against bid / offered. NSE rounds it to two decimals, so it agrees within 1% of the ratio or
    within 0.005, whichever is more. No ratio (nothing offered) is not a disagreement."""
    if offered is None or offered == 0 or bid is None:
        return False
    ratio = bid / offered
    return abs(stated - ratio) > max(ratio * _TIMES_TOL, _TIMES_ABS)


def _quoted(value) -> str | None:
    """The text inside a value wrapped in one matching pair of double quotes, else None."""
    if isinstance(value, str):
        text = value.strip()
        if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
            return text[1:-1]
    return None


def _figures(item: dict, label: str) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """One row's offered, bid and times. NSE wraps some rows' whole figures in double quotes (NYKAA and STARHEALTH,
    2021). Such a row is read without the quotes only when its own stated times confirms it: offered above zero, bid
    and times present, and times agreeing with bid / offered. Otherwise the wrapped cell is still not a number, as a
    single quote mark always is, so a cut-off figure is never read (Anand approved this, 27 Dec 2026; #690)."""
    raw = [item.get(key) for key, _ in _CELLS]
    inside = [_quoted(value) for value in raw]
    offered, bid, stated = (_cell(value if text is None else text, name, label)
                            for value, text, (_, name) in zip(raw, inside, _CELLS, strict=True))
    wrapped = [name for text, (_, name) in zip(inside, _CELLS, strict=True) if text is not None]
    if wrapped and (not offered or bid is None or stated is None or _times_far(stated, bid, offered)):
        raise ValueError(f"{wrapped[0]} on {label!r} is not a number")
    return offered, bid, stated


def parse_book(active_cat) -> Book:
    """The subscription book. A bad cell, a sum outside 0.1%, or a stated times further than max(1% of the ratio,
    0.005) is broken and carries no rows, so a damaged offered is never shown as bid / offered."""
    if not isinstance(active_cat, dict):
        return Book("missing", None, (), "no rows")
    as_on = _as_on(active_cat.get("updateTime"))
    raw = active_cat.get("dataList")
    if not isinstance(raw, list):
        return Book("missing", as_on, (), "no rows")

    held: list[_Held] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        label = _tidy(item.get("category"))
        sr = _sr(item.get("srNo"))
        if _header(sr, label) or not (label.casefold() == "total" or _SR_KEEP.fullmatch(sr)):
            continue
        try:
            offered, bid, stated = _figures(item, label)
        except ValueError as exc:
            return Book("broken", as_on, (), str(exc))
        held.append(_Held(sr, label, _key(label), offered, bid, stated))
    if not held:
        return Book("missing", as_on, (), "no rows")

    total = next((row for row in held if row.key == "total"), None)
    if total is None or total.offered is None:
        return Book("empty", as_on, (), "total offered is null")
    if total.offered == 0:
        return Book("empty", as_on, (), "total offered is zero")
    if total.bid is None:
        return Book("broken", as_on, (), f"bid is missing on {total.label!r}")

    parts = [row for row in held if row.key != "total" and _SR_WHOLE.fullmatch(row.sr)]
    offered, problem = _sum(parts, "offered")
    if problem:
        return Book("broken", as_on, (), problem)
    if _far(offered, total.offered, _SUM_TOL):
        return Book("broken", as_on, (), "offered does not add up to the total")
    bid, problem = _sum(parts, "bid")
    if problem:
        return Book("broken", as_on, (), problem)
    if _far(bid, total.bid, _SUM_TOL):
        return Book("broken", as_on, (), "bid does not add up to the total")
    for row in held:
        if row.stated is not None and _times_far(row.stated, row.bid, row.offered):
            return Book("broken", as_on, (),
                        f"stated times on {row.label!r} differ from bid / offered by more than 1%")

    rows = []
    for row in held:
        if row.stated is None and row.offered not in (None, 0) and row.bid is not None:
            derived = True
            times = row.bid / row.offered
        elif row.stated is None:
            derived = False
            times = None
        else:
            derived = False
            times = row.stated
        rows.append(BookRow(row.key, row.label, row.offered, row.bid, times, derived))
    return Book("ok", as_on, tuple(rows), None)


def _currency_precedes(text: str, start: int) -> bool:
    """True when a rupee sign sits directly before this index. A word ending in "rs" does not count."""
    return re.search(rf"(?:^|[^a-z])(?:{_CURRENCY})$", text[:start]) is not None


def _share_hits(part: str):
    """Share-shaped figures. A currency sign with no unit, then "shares", is still a share count: the sign is a slip.
    A currency sign with a unit stays rupees, so that figure is not yielded and the rupee reader can take it. A unit
    of 1000000000 or more is no amount, and its span stays blocked so the same figure is not read as rupees."""
    for match in _SHARE.finditer(part):
        unit = match.group("unit")
        if unit is not None and _currency_precedes(part, match.start("num")):
            continue
        value = _scaled(match.group("num"), unit)
        if unit is not None and value >= _SHARE_CAP:
            value = None
        yield match, value


def _first_shares(part: str) -> Decimal | None:
    for _, value in _share_hits(part):
        if value is not None:
            return value
    return None


def _first_rupees(part: str) -> Decimal | None:
    """The earliest rupee figure. A currency sign with a unit wins even when "equity shares" follows. A currency sign
    with no unit, then "shares", is shares and is blocked here. A unit with no currency sign, followed by "shares",
    is shares and is not read here. A currency amount with no unit below 10000000 is skipped, and the next figure in
    the part is used."""
    blocked = [match.span() for match, _ in _share_hits(part)]
    found = []
    for priority, pattern in ((0, _RUPEE_CUR), (1, _RUPEE_UNIT)):
        for match in pattern.finditer(part):
            if any(match.start() < end and match.end() > start for start, end in blocked):
                continue
            found.append((match.start(), priority, match))
    for _, _, match in sorted(found, key=lambda item: (item[0], item[1])):
        unit = match.group("unit")
        value = _scaled(match.group("num"), unit)
        if unit is None and value < _RUPEE_FLOOR:
            continue
        return value
    return None


def _part_amount(part: str) -> Amount | None:
    shares, rupees = _first_shares(part), _first_rupees(part)
    if shares is None and rupees is None:
        return None
    return Amount(shares, rupees)


def _prepare_size(text: str) -> str | None:
    """Quotes off, case folded, face value removed, then cut at "including" or "anchor"."""
    cooked = text.strip()
    while len(cooked) >= 2 and cooked[0] == cooked[-1] and cooked[0] in "\"'":
        cooked = cooked[1:-1].strip()
    if not cooked or cooked.casefold() == "null":
        return None
    cooked = " ".join(cooked.split()).casefold()
    cooked = " ".join(_FACE.sub(" ", cooked).split())
    cut = _CUT.search(cooked)
    if cut:
        cooked = " ".join(cooked[:cut.start()].split())
    return cooked


def _lots(part: str) -> list[Amount]:
    """The amounts in one part, one for each lot joined by "and". A reservation is a slice of the issue, not a lot."""
    found = (_part_amount(piece) for piece in _JOIN.split(part) if "reservation" not in piece)
    return [amount for amount in found if amount is not None]


def parse_issue_size(text: str | None) -> IssueSize:
    """The fresh issue, the offer for sale ("offer of sale" included) and the total named before either mark.
    No text is no_text; text with no mark is not_stated and the whole sentence is the total.

    An issue is a fresh issue, an offer for sale or both, so an amount joined by "and" to the only part the text
    names ("... Rs 2,150 million and Offer for Sale of ...") is the other part, never the total. Several lots that
    can't be told apart, or that make up one part, are kept in `lots`."""
    if not isinstance(text, str):
        return IssueSize("no_text", None, None, None)
    cooked = _prepare_size(text)
    if cooked is None:
        return IssueSize("no_text", None, None, None)
    marks = list(_MARK.finditer(cooked))
    if not marks:
        lots = _lots(cooked)
        if len(lots) > 1:
            return IssueSize("not_stated", None, None, None, tuple(lots))
        return IssueSize("not_stated", None, None, _part_amount(cooked))
    found: dict[str, list[Amount]] = {}
    for index, mark in enumerate(marks):
        kind = "fresh" if mark.group().startswith("fresh") else "ofs"
        end = marks[index + 1].start() if index + 1 < len(marks) else len(cooked)
        lots = found.setdefault(kind, [])
        if not lots:                        # a repeated mark keeps the first part that has an amount
            lots.extend(_lots(cooked[mark.end():end]))
    before = cooked[:marks[0].start()].rstrip()
    total = _part_amount(before)
    joined = _JOINED.search(before)
    if joined and len(found) == 1 and (unnamed := _lots(before[:joined.start()])):
        found["ofs" if "fresh" in found else "fresh"] = unnamed
        total = None
    fresh, ofs = found.get("fresh"), found.get("ofs")
    kind_name = "both" if fresh is not None and ofs is not None else "fresh_only" if fresh is not None else "ofs_only"
    lots: tuple[Amount, ...] = ()
    if any(len(part) > 1 for part in found.values()) and all(found.values()):
        lots = tuple(amount for part in found.values() for amount in part)
    one = {name: part[0] if len(part) == 1 else None for name, part in found.items()}
    return IssueSize(kind_name, one.get("fresh"), one.get("ofs"), total, lots)


def anchor_shares(text: str | None) -> Decimal | None:
    """The anchor investors' shares as the issue-size text states them, or None."""
    match = _ANCHOR.search(text or "")
    return None if match is None else Decimal(match.group(1).replace(",", ""))


def _one_date(token: str) -> date | None:
    iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", token)
    written = re.fullmatch(r"(\d{1,2})-([A-Za-z]+)-(\d{4})", token)
    prose = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", token)
    if iso:
        year, month, day = (int(part) for part in iso.groups())
    elif written:
        month = _MONTHS.get(written.group(2).casefold())
        if month is None:
            return None
        day, year = int(written.group(1)), int(written.group(3))
    elif prose:
        month = _MONTHS.get(prose.group(1).casefold())
        if month is None:
            return None
        day, year = int(prose.group(2)), int(prose.group(3))
    else:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _dates(value) -> list[date | None]:
    """Every date token in order: 2025-11-06, 31-Oct-2025, or September 29, 2020. A token that isn't a real day
    stays None, so the next date doesn't slide over."""
    text = _plain(value)
    if text is None:
        return []
    return [_one_date(match.group()) for match in _DATE_TOKEN.finditer(text)]


def _prices(value) -> tuple[Decimal | None, Decimal | None]:
    """(low, high). "<price> to <price>" uses the number directly before "to" and the one after it. If either end
    cannot be read, both are None. One price is both ends only when no second number follows a hyphen, an en dash or
    a slash. That join is (None, None), unless both prices carry a currency sign around a hyphen or an en dash, which is
    a band. Low above high is (None, None)."""
    text = _plain(value)
    if text is None:
        return None, None
    dash = _PRICE_DASH.fullmatch(text)
    if dash is None and _PRICE_JOIN.search(text):
        return None, None
    if dash is None and re.search(r"\bto\b", text, re.IGNORECASE):
        match = _PRICE_BAND.search(text)
        if match is None:
            return None, None
        low = Decimal(match.group("low").replace(",", ""))
        high = Decimal(match.group("high").replace(",", ""))
    else:
        found = [Decimal(match.group(1).replace(",", "")) for match in _CUR_AMT.finditer(text)]
        if len(found) >= 2:
            low, high = found[0], found[1]
        elif len(found) == 1:
            low = high = found[0]
        else:
            return None, None
    if low > high:
        return None, None
    return _exact(low), _exact(high)


def _face(value) -> Decimal | None:
    text = _plain(value)
    if text is None:
        return None
    match = _CUR_AMT.search(text)
    return _exact(Decimal(match.group(1).replace(",", ""))) if match else None


def _lot(value) -> int | None:
    text = _plain(value)
    if text is None:
        return None
    match = _LOT.search(text)
    if match is None:
        return None
    return int(match.group(1).replace(",", ""))


def _issue_fields(reply: dict) -> dict:
    info = reply.get("issueInfo")
    if not isinstance(info, dict):
        return {}
    rows = info.get("dataList")
    if not isinstance(rows, list):
        return {}
    found = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = _TITLES.get(_tidy(row.get("title")).casefold())
        if key and key not in found:
            found[key] = row.get("value")
    return found


def _call(fn, default):
    """One bad field becomes its empty value. The other fields are read on their own."""
    try:
        return fn()
    except (TypeError, ValueError, ArithmeticError):
        return default


def parse_detail(reply) -> Detail:
    """Every field of one detail reply. A field that isn't there, or that can't be read, is None; the rest are still
    filled. One offer date leaves the close empty. The book is read on its own, so a broken book does not blank the
    issue."""
    if not isinstance(reply, dict):
        reply = {}
    meta = reply.get("metaInfo")
    if not isinstance(meta, dict):
        meta = {}
    fields = _issue_fields(reply)
    size_raw = fields.get("size") if isinstance(fields.get("size"), str) else None
    period = _call(lambda: _dates(fields.get("period")), [])
    listed = _call(lambda: _dates(meta.get("listingDate")), [])
    low, high = _call(lambda: _prices(fields.get("price")), (None, None))
    return Detail(
        symbol=_call(lambda: _plain(meta.get("symbol")), None),
        company=_call(lambda: _plain(reply.get("companyName")), None),
        isin=_call(lambda: _plain(meta.get("isin")), None),
        industry=_call(lambda: _plain(meta.get("industry")), None),
        listed_on=listed[0] if listed else None,
        opened=period[0] if period else None,
        closed=period[1] if len(period) > 1 else None,
        price_low=low, price_high=high,
        lot_size=_call(lambda: _lot(fields.get("lot")), None),
        face_value=_call(lambda: _face(fields.get("face")), None),
        lead_managers=_call(lambda: _plain(fields.get("managers")), None),
        registrar=_call(lambda: _plain(fields.get("registrar")), None),
        size_text=_plain(size_raw),
        size=parse_issue_size(size_raw),
        book=_call(lambda: parse_book(reply.get("activeCat")), Book("broken", None, (), "the book could not be read")),
        prospectus_url=_call(lambda: _plain(fields.get("prospectus")), None),
    )
