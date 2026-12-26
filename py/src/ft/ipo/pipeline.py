"""SEBI's weekly processing-status PDF, read into rows. No database and no network.

Two layers. `fragments` walks each page with pypdf's `extract_text` visitor and returns
`(page, x, y from the top, text)`. The point is the product of the text matrix and the current
transformation matrix, and y is the distance down from the top of the page's media box. Blank
pieces are dropped. `rows_from` never opens a PDF, so it can be fed invented pieces.

Plain text runs a company's name into its lead manager. The columns are separated by x, and
each table's header row says where (IPO-07, 27 Dec 2026: SEBI's report of 24 December 2026 moved
to a landscape page, and its observations table has columns of its own). The header row is the
"S.No" mark and the labels within 9 points above or below it. They are split into five columns
at the four widest gaps between their left edges, so a label over two or three lines stays one
column, and each boundary is halfway between two neighbouring columns' left edges. A row takes
the columns of the nearest header row above it, on its page or an earlier one. Five or more
labels that don't make five columns at least 30 points apart are a layout error. A header row
with fewer labels, or none above the row, means the 16 October 2026 columns: number below 70,
then company, lead manager, type, received and last at 190, 318, 385 and 455. On that file the
columns start at about 52 to 62, 78.6, 197.5, 320 to 337, 392 to 403 and 463 to 488; on the
24 December file at 62 to 65, 89.8, 299.9, 509.9, 607 to 620 and 704 to 717. The number column
stays below 70 in both. A piece on a boundary belongs to the column that starts there. A layout
that moves a column across a boundary fails, because the row then lacks the field that boundary
was holding.

The number in the number column is the row's height. A company or a lead manager wraps over
two or three lines, above and below that height. Each other piece on that page goes to the
nearest row number or table header on that page, and only when it is at most 16 points away.
Exactly 16 is kept. When two of those are the same distance away, the one higher on the page
wins, and an equal height then the one further left. A piece whose nearest mark is a header,
and a paragraph further than 16 points from every one of them, belongs to no row.

A piece in the number column that reads "S.No", with or without dots, spaces or capitals
("S. No.", "SNo", "Sr. No."), marks a table header. It takes part in that search like a row
number, with the same 16 points and the same tie. A company name that starts 10 points above
its number, and 6 points below the "S.No" of a header 16 points above the number, goes to the
header, because that is nearer. A header repeated at the top of a new page works the same way.

Sections are headings, and a heading is told by how it is written, not by where it sits in the
PDF's own order. A heading can be drawn above its table and still be stored after the table's
text. The page, then the height, decides. A heading low on one page still owns the rows at the
top of the next. `I.` then "under process" is under_process. `II.` then a clarification is
clarification. `III)` then an exchange or an in-principle approval is exchange_approval.
`IV)` then a regulator is other_regulators. `V)` then abeyance is abeyance.
`VI)` then an observation is observations. The 24 December 2026 file writes each marker as
"Section I:", "Section II:" and so on, with the same keywords. A longer numeral is tried before a shorter one.
A section keeps going across a page break. Numbers start again at 1 in each section. A section
can have no rows. A line that merely mentions one of these phrases is not a heading: the marker
has to open the line, and the keyword has to be on that line or the next line of the same page.

`as_on` is the date in "As on October 16, 2026" or "As on 24 December 2026". A cell date is "29 December 2025" (a full
month or its first three letters). An empty last cell, in any section, gives `last_text` None
and `last_on` None. In observations the last column is a sentence. When it ends
"on 13-10-2026" or "on 18 December 2026", `last_text` is that sentence and `last_on` is the date. When it does not end
with a date, `last_text` is the sentence and `last_on` is None. A date there that is not a
real day is a layout error. In every other section a last cell that is not empty is a date,
`last_text` is None and `last_on` is the date, and anything else is a layout error. Company,
lead manager, type and received date stay required.

`LayoutError` carries the page and what was wrong. It is raised when there is no as-on date,
when more than one as-on date is printed, when a row sits above every heading, when the numbers
in a section do not run 1, 2, 3, when a row lacks a company, a lead manager, a type or a
received date, when a last cell outside observations is not a date, when an observations date
is not a real day, or when the company or the lead manager does not start within 6 points of
the row above in the same table. Exactly 6 still agrees. The first row of a table that has its
own header row has nothing above it. The start is the
left edge of the top line, so a later line of a wrap is not a new column.

Pieces of one line are joined on their gap. A character is taken to be 4.5 points wide, which
is the width of the 10-point text in these tables. A gap of more than 1.25 points past that
estimate is a space, so "Pre" and "-" and "filing" stay "Pre-filing", and two words stay apart.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from itertools import pairwise

from pypdf import PdfReader

# x below 70 is the row number. Each later boundary is the left edge of the next column. These are the 16 October 2026
# file's boundaries, used where no header row names the columns.
_NUMBER_AT = 70
_COMPANY_AT = 190
_LEAD_AT = 318
_TYPE_AT = 385
_RECEIVED_AT = 455
_DEFAULT_CUTS = (_COMPANY_AT, _LEAD_AT, _TYPE_AT, _RECEIVED_AT)
_LABELS = 5         # a header row names five columns after the number
_LABEL_BAND = 9     # a header label sits within this many points above or below its row's number mark
_MIN_COLUMN = 30    # two header columns start at least this far apart (the narrowest, a date, is about 60)

_NEAR = 16          # a piece further than this from every number and header mark on its page is not in a row
_SLACK = 6          # a company or lead manager may start up to 6 points from the row above
_LINE = 2           # two pieces this close in y are the same baseline
_CHAR = 4.5         # points per character, for joining pieces of one line
_SPACE_GAP = 1.25   # a wider gap than this, past the estimated end, is a space between words

_MONTHS = {name: i for i, name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"), start=1)}
_MONTHS.update({name[:3]: i for name, i in list(_MONTHS.items())})
_MONTHS["sept"] = 9

_AS_ON = re.compile(r"As on\s+([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", re.IGNORECASE)
_AS_ON_DAY = re.compile(r"As on\s+(\d{1,2})\s+([A-Za-z]+),?\s+(\d{4})", re.IGNORECASE)
_LONG_DATE = re.compile(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\Z")
_NUMBER = re.compile(r"(\d+)\.?\Z")
# "S.No", "S. No.", "SNo", "Sr. No.", in any mix of dots, spaces and capitals.
_HEADER_NO = re.compile(r"S\.?\s*r?\.?\s*No\.?", re.IGNORECASE)
_VI_LAST = re.compile(r".*\bon\s+(\d{1,2})-(\d{1,2})-(\d{4})\.?\Z", re.IGNORECASE | re.DOTALL)
_VI_LAST_LONG = re.compile(r".*\bon\s+(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\.?\Z", re.IGNORECASE | re.DOTALL)

# Longer numerals first, so VI) is not read as V) and III) is not read as I. The 24 December 2026 file writes each
# heading as "Section I:", "Section II:" and so on.
_MARKERS: tuple[tuple[str, re.Pattern[str], re.Pattern[str]], ...] = (
    ("observations", re.compile(r"VI\)|Section\s+VI:"), re.compile(r"observation", re.IGNORECASE)),
    ("abeyance", re.compile(r"V\)|Section\s+V:"), re.compile(r"abeyance", re.IGNORECASE)),
    ("other_regulators", re.compile(r"IV\)|Section\s+IV:"), re.compile(r"regulator", re.IGNORECASE)),
    ("exchange_approval", re.compile(r"III\)|Section\s+III:"),
     re.compile(r"exchange|in-principle|in principle", re.IGNORECASE)),
    ("clarification", re.compile(r"II\.|Section\s+II:"), re.compile(r"clarif", re.IGNORECASE)),
    ("under_process", re.compile(r"I\.|Section\s+I:"), re.compile(r"under\s+process", re.IGNORECASE)),
)


class LayoutError(Exception):
    """The page is not the layout this reader knows. `page` is where that showed."""

    def __init__(self, page: int, detail: str) -> None:
        self.page = page
        self.detail = detail
        super().__init__(f"page {page}: {detail}")


@dataclass(frozen=True)
class Row:
    """One draft offer document.

    `last_text` is the observations sentence, or None when the last cell is empty and for every
    other section. `last_on` is None when the last cell is empty, and in observations when the
    text does not end with a date.
    """
    section: str
    position: int
    company: str
    lead_manager: str
    issue_type: str
    received_on: date
    last_text: str | None
    last_on: date | None


@dataclass(frozen=True)
class Status:
    """`as_on` is the date printed on the report. `rows` is every section, in reading order."""
    as_on: date
    rows: tuple[Row, ...]


@dataclass
class _Frag:
    page: int
    x: float
    y: float
    text: str
    used: bool = False


@dataclass
class _Line:
    page: int
    y: float
    frags: list[_Frag]

    @property
    def text(self) -> str:
        return _tidy(" ".join(frag.text for frag in sorted(self.frags, key=lambda f: f.x)))


def _tidy(text: str) -> str:
    return " ".join(text.split())


def _combine(tm: list[float], cm: list[float]) -> tuple[float, float]:
    """User-space origin of the text. The text matrix is applied, then the current matrix."""
    x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
    y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
    return x, y


def _matrix(values: object, page: int) -> list[float]:
    try:
        return [float(values[i]) for i in range(6)]  # type: ignore[index]
    except (TypeError, ValueError, IndexError, KeyError) as error:
        raise LayoutError(page, "text matrix is not six numbers") from error


def fragments(pdf_bytes: bytes) -> tuple[tuple[int, float, float, str], ...]:
    """`(page, x, y from the top, text)` for every non-blank piece. Pages start at 1."""
    reader = PdfReader(BytesIO(pdf_bytes))
    found: list[tuple[int, float, float, str]] = []
    for page_no, page in enumerate(reader.pages, start=1):
        top = float(page.mediabox.top)

        def visitor(text: object, cm: object, tm: object, font_dict: object, font_size: object,
                    page_no: int = page_no, top: float = top) -> None:
            piece = "" if text is None else str(text).replace("\n", "").strip()
            if piece == "":
                return
            user_x, user_y = _combine(_matrix(tm, page_no), _matrix(cm, page_no))
            found.append((page_no, user_x, top - user_y, piece))

        page.extract_text(visitor_text=visitor)
    return tuple(found)


def _lines(frags: list[_Frag]) -> list[_Line]:
    ordered = sorted(frags, key=lambda f: (f.page, f.y, f.x))
    lines: list[_Line] = []
    for frag in ordered:
        if lines and lines[-1].page == frag.page and abs(frag.y - lines[-1].y) <= _LINE:
            lines[-1].frags.append(frag)
        else:
            lines.append(_Line(frag.page, frag.y, [frag]))
    return lines


def _month(name: str) -> int | None:
    return _MONTHS.get(name.casefold())


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _written_date(day_text: str, month_text: str, year_text: str) -> date | None:
    month = _month(month_text)
    if month is None:
        return None
    return _make_date(int(year_text), month, int(day_text))


def _as_on(lines: list[_Line]) -> date:
    found: list[tuple[int, date]] = []
    for index, line in enumerate(lines):
        texts = [line.text]
        if _AS_ON.search(line.text) is None and _AS_ON_DAY.search(line.text) is None and index + 1 < len(lines) and lines[index + 1].page == line.page:
            texts.append(f"{line.text} {lines[index + 1].text}")
        for text in texts:
            match = _AS_ON.search(text)
            if match is not None:
                parsed = _written_date(match.group(2), match.group(1), match.group(3))
            elif (match := _AS_ON_DAY.search(text)) is not None:
                parsed = _written_date(match.group(1), match.group(2), match.group(3))
            else:
                continue
            if parsed is not None:
                found.append((line.page, parsed))
            break
    dates = {item[1] for item in found}
    if not dates:
        raise LayoutError(1, "no as on date")
    if len(dates) > 1:
        raise LayoutError(found[-1][0], "more than one as on date")
    return dates.pop()


def _heading_name(text: str) -> str | None:
    stripped = text.strip()
    for name, marker, keyword in _MARKERS:
        if marker.match(stripped) and keyword.search(stripped):
            return name
    return None


def _opens_heading(text: str) -> bool:
    stripped = text.strip()
    return any(marker.match(stripped) for _, marker, _ in _MARKERS)


def _headings(lines: list[_Line]) -> list[tuple[int, float, str]]:
    found: list[tuple[int, float, str]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        name = _heading_name(line.text)
        consumed = 1
        if name is None and _opens_heading(line.text) and index + 1 < len(lines) and lines[index + 1].page == line.page:
            name = _heading_name(f"{line.text} {lines[index + 1].text}")
            if name is not None:
                consumed = 2
        if name is not None:
            for extra in range(consumed):
                for frag in lines[index + extra].frags:
                    frag.used = True
            found.append((line.page, line.y, name))
            index += consumed
            continue
        index += 1
    return found


def _column(x: float, cuts: tuple[float, float, float, float] = _DEFAULT_CUTS) -> str:
    if x < _NUMBER_AT:
        return "number"
    if x < cuts[0]:
        return "company"
    if x < cuts[1]:
        return "lead"
    if x < cuts[2]:
        return "type"
    if x < cuts[3]:
        return "received"
    return "last"


def _header_cuts(mark: _Frag, frags: list[_Frag]) -> tuple[float, float, float, float] | None:
    """The column boundaries a header row names, or None when it holds fewer than five labels.

    The labels are the pieces right of the number column within `_LABEL_BAND` points of the "S.No" mark. A label
    can wrap over two or three lines, so the labels are split into five columns at the four widest gaps between
    their left edges. Each boundary is halfway between the left edges of two neighbouring columns' labels. Five or
    more labels that don't split into five columns at least `_MIN_COLUMN` points apart are a layout error."""
    labels = sorted(frag.x for frag in frags
                    if frag is not mark and frag.page == mark.page and frag.x >= _NUMBER_AT
                    and abs(frag.y - mark.y) <= _LABEL_BAND)
    if len(labels) < _LABELS:
        return None
    gaps = sorted(range(1, len(labels)), key=lambda i: labels[i] - labels[i - 1], reverse=True)[:_LABELS - 1]
    starts = [labels[0], *(labels[i] for i in sorted(gaps))]
    if any(right - left < _MIN_COLUMN for left, right in pairwise(starts)):
        raise LayoutError(mark.page, "the header row doesn't name five columns")
    return tuple((left + right) / 2 for left, right in pairwise(starts))  # type: ignore[return-value]


def _header_mark(frag: _Frag) -> bool:
    return frag.x < _NUMBER_AT and _HEADER_NO.fullmatch(frag.text) is not None


def _nearest(frag: _Frag, anchors: list[_Frag]) -> _Frag | None:
    best: _Frag | None = None
    best_key: tuple[float, float, float] | None = None
    for anchor in anchors:
        if anchor.page != frag.page:
            continue
        distance = abs(frag.y - anchor.y)
        if distance > _NEAR:
            continue
        key = (distance, anchor.y, anchor.x)
        if best_key is None or key < best_key:
            best = anchor
            best_key = key
    return best


def _join_line(parts: list[tuple[float, str]]) -> str:
    ordered = sorted(parts, key=lambda part: part[0])
    text = ordered[0][1]
    end = ordered[0][0] + len(ordered[0][1]) * _CHAR
    for x, piece in ordered[1:]:
        if x - end > _SPACE_GAP:
            text += " "
        text += piece
        end = x + len(piece) * _CHAR
    return text


def _cell(frags: list[_Frag]) -> tuple[str, float | None]:
    if not frags:
        return "", None
    ordered = sorted(frags, key=lambda f: (f.y, f.x))
    lines: list[tuple[float, list[tuple[float, str]]]] = []
    for frag in ordered:
        if not lines or abs(frag.y - lines[-1][0]) > _LINE:
            lines.append((frag.y, [(frag.x, frag.text)]))
        else:
            lines[-1][1].append((frag.x, frag.text))
    text = _tidy(" ".join(_join_line(parts) for _, parts in lines))
    start = min(x for x, _ in lines[0][1])
    return text, start


def _need_date(text: str, page: int, detail: str) -> date:
    match = _LONG_DATE.fullmatch(text)
    parsed = None if match is None else _written_date(match.group(1), match.group(2), match.group(3))
    if parsed is None:
        raise LayoutError(page, detail)
    return parsed


def _section_at(headings: list[tuple[int, float, str]], page: int, y: float) -> str:
    chosen: str | None = None
    for heading_page, heading_y, name in headings:
        if (heading_page, heading_y) < (page, y):
            chosen = name
        else:
            break
    if chosen is None:
        raise LayoutError(page, "row is above every section heading")
    return chosen


@dataclass
class _Built:
    page: int
    y: float
    section: str
    position: int
    company: str
    company_x: float
    lead_manager: str
    lead_x: float
    issue_type: str
    received_on: date
    last_text: str | None
    last_on: date | None
    table: int = 0          # the header row whose columns read it (0: the 16 October columns)


def _build(anchor: _Frag, pieces: list[_Frag], headings: list[tuple[int, float, str]],
           cuts: tuple[float, float, float, float] = _DEFAULT_CUTS, table: int = 0) -> _Built:
    number = _NUMBER.fullmatch(anchor.text)
    if number is None:
        raise LayoutError(anchor.page, "row number is not a whole number")
    position = int(number.group(1))
    grouped: dict[str, list[_Frag]] = {}
    for frag in pieces:
        column = _column(frag.x, cuts)
        if column == "number":
            continue
        grouped.setdefault(column, []).append(frag)
    company, company_x = _cell(grouped.get("company", []))
    lead, lead_x = _cell(grouped.get("lead", []))
    issue_type, _ = _cell(grouped.get("type", []))
    received, _ = _cell(grouped.get("received", []))
    last, _ = _cell(grouped.get("last", []))
    if company == "" or company_x is None:
        raise LayoutError(anchor.page, f"row {position} lacks a company")
    if lead == "" or lead_x is None:
        raise LayoutError(anchor.page, f"row {position} lacks a lead manager")
    if issue_type == "":
        raise LayoutError(anchor.page, f"row {position} lacks a type")
    if received == "":
        raise LayoutError(anchor.page, f"row {position} lacks a received date")
    received_on = _need_date(received, anchor.page, f"row {position} lacks a received date")
    section = _section_at(headings, anchor.page, anchor.y)
    last_text: str | None
    last_on: date | None
    if last == "":
        last_text = None
        last_on = None
    elif section == "observations":
        match = _VI_LAST.fullmatch(last)
        long_match = None if match is not None else _VI_LAST_LONG.fullmatch(last)
        if long_match is not None:
            last_on = _written_date(long_match.group(1), long_match.group(2), long_match.group(3))
            if last_on is None:
                raise LayoutError(anchor.page, f"row {position} observations date is not a real day")
            last_text = last
        elif match is None:
            last_text = last
            last_on = None
        else:
            last_on = _make_date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
            if last_on is None:
                raise LayoutError(anchor.page, f"row {position} observations date is not a real day")
            last_text = last
    else:
        last_on = _need_date(last, anchor.page, f"row {position} lacks a last date")
        last_text = None
    return _Built(anchor.page, anchor.y, section, position, company, company_x, lead, lead_x,
                  issue_type, received_on, last_text, last_on, table)


def _check_run(section: str, group: list[_Built]) -> None:
    for expected, built in enumerate(group, start=1):
        if built.position != expected:
            raise LayoutError(built.page, f"{section} numbers do not run 1, 2, 3")


def rows_from(parts: Iterable[tuple[object, object, object, object]]) -> Status:
    """Read rows from `(page, x, y from the top, text)` pieces. The pieces need not be in order."""
    frags: list[_Frag] = []
    for page, x, y, text in parts:
        piece = str(text).strip()
        if piece == "":
            continue
        frags.append(_Frag(int(page), float(x), float(y), piece))
    lines = _lines(frags)
    as_on = _as_on(lines)
    headings = _headings(lines)
    anchors = [frag for frag in frags if not frag.used and frag.x < _NUMBER_AT and _NUMBER.fullmatch(frag.text)]
    headers = [frag for frag in frags if not frag.used and _header_mark(frag)]
    for mark in (*anchors, *headers):
        mark.used = True
    sought = [*anchors, *headers]
    header_ids = {id(mark) for mark in headers}
    buckets: dict[int, list[_Frag]] = {id(anchor): [] for anchor in anchors}
    for frag in frags:
        if frag.used:
            continue
        anchor = _nearest(frag, sought)
        if anchor is None or id(anchor) in header_ids:
            continue
        buckets[id(anchor)].append(frag)
    tables = sorted(((mark.page, mark.y, n, _header_cuts(mark, frags)) for n, mark in enumerate(headers, start=1)),
                    key=lambda t: (t[0], t[1]))

    def table_of(anchor: _Frag) -> tuple[tuple[float, float, float, float], int]:
        """The header row above the anchor, on its page or an earlier one: its columns, or the 16 October ones."""
        above = [t for t in tables if (t[0], t[1]) < (anchor.page, anchor.y)]
        if not above or above[-1][3] is None:
            return _DEFAULT_CUTS, 0
        return above[-1][3], above[-1][2]

    built = [_build(anchor, buckets[id(anchor)], headings, *table_of(anchor)) for anchor in anchors]
    built.sort(key=lambda row: (row.page, row.y, row.position))
    previous: _Built | None = None
    for row in built:
        if previous is not None and row.table != previous.table:
            previous = None                              # a header row that names its columns starts a new table
        if previous is not None and abs(row.company_x - previous.company_x) > _SLACK:
            raise LayoutError(row.page, "company column does not start within 6 points of the row above")
        if previous is not None and abs(row.lead_x - previous.lead_x) > _SLACK:
            raise LayoutError(row.page, "lead manager column does not start within 6 points of the row above")
        previous = row
    run_section = ""
    run: list[_Built] = []
    for row in built:
        if row.section != run_section:
            if run:
                _check_run(run_section, run)
            run_section = row.section
            run = []
        run.append(row)
    if run:
        _check_run(run_section, run)
    rows = tuple(Row(row.section, row.position, row.company, row.lead_manager, row.issue_type,
                     row.received_on, row.last_text, row.last_on) for row in built)
    return Status(as_on, rows)


def parse_status(pdf_bytes: bytes) -> Status:
    """Read one processing-status PDF into its as-on date and its rows."""
    return rows_from(fragments(pdf_bytes))
