"""The face of a US filing's balance sheet, as SEC renders it (FilingSummary.xml and its R page).

The loader builds `equity.financials` from company facts, which drops facts with a segment or other dimension and says
nothing about which captions the balance sheet presents. This module reads the filed balance sheet itself, so what the
loader built can be compared with it: every line, its element, its members and its value in full units.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from lxml import etree, html

BALANCE_NAMES = re.compile(r"balance sheet|financial condition|financial position", re.I)
NOT_FACE = re.compile(r"parenthetical|\(details|supplement", re.I)
DEFREF = re.compile(r"defref_([A-Za-z0-9\-]+)_([A-Za-z0-9]+)((?:=[A-Za-z0-9\-]+_[A-Za-z0-9]+)*)")
MEMBER = re.compile(r"=([A-Za-z0-9\-]+)_([A-Za-z0-9]+)")
SCALES = (("in billions", Decimal(10) ** 9), ("in millions", Decimal(10) ** 6), ("in thousands", Decimal(10) ** 3))


class FaceError(ValueError):
    """The balance sheet can't be found or read; the message says why."""


@dataclass(frozen=True)
class Line:
    taxonomy: str                       # us-gaap, or the company's own prefix
    tag: str
    members: tuple[str, ...]            # the section's dimension members (local names), empty on the whole company's
    caption: str
    value: Decimal | None               # the latest column's, in full units; None where the cell is blank


@dataclass(frozen=True)
class Face:
    end: date | None
    lines: tuple[Line, ...]


def balance_report(summary: bytes) -> str:
    """FilingSummary.xml -> the R page of the balance sheet (the first statement so named)."""
    try:
        root = etree.fromstring(summary, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    except etree.XMLSyntaxError as e:
        raise FaceError(f"FilingSummary.xml is not XML ({str(e)[:60]})") from None
    for r in root.iter("Report"):
        long_name, short = r.findtext("LongName") or "", r.findtext("ShortName") or ""
        if " - Statement - " in long_name and BALANCE_NAMES.search(short) and not NOT_FACE.search(short):
            name = r.findtext("HtmlFileName") or ""
            if re.fullmatch(r"R\d+\.htm", name):
                return name
    raise FaceError("FilingSummary.xml lists no balance sheet statement")


def _date(text: str) -> date | None:
    m = re.search(r"([A-Z][a-z]{2})\.? (\d{1,2}), (\d{4})", text)
    if not m:
        return None
    try:
        return datetime.strptime(" ".join(m.groups()), "%b %d %Y").date()
    except ValueError:
        return None


def _value(cell, scale: Decimal) -> Decimal | None:
    for sup in cell.iter("sup"):
        sup.drop_tree()
    text = cell.text_content().replace("\xa0", " ").strip()
    text = text.replace("$", "").replace(",", "").strip()
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()").strip()
    if not text:
        return None
    try:
        v = Decimal(text)
    except InvalidOperation:
        return None
    return (-v if negative else v) * scale


def parse(body: bytes) -> Face:
    """An R page -> the balance sheet's lines, latest column first."""
    doc = html.fromstring(body)
    tables = doc.xpath("//table[contains(concat(' ', normalize-space(@class), ' '), ' report ')]")
    if not tables:
        raise FaceError("the page has no report table")
    table = tables[0]
    header = table.xpath(".//tr[th]")
    title = header[0].xpath("./th[1]")[0].text_content().lower() if header else ""
    money = title.split("shares")[0] if "$" in title else title
    scale = next((s for words, s in SCALES if words in money), Decimal(1))
    end = next((d for tr in header for th in tr.xpath("./th")[0:] if (d := _date(th.text_content()))), None)
    lines: list[Line] = []
    members: tuple[str, ...] = ()
    for tr in table.xpath(".//tr[td]"):
        tds = tr.xpath("./td")
        link = tds[0].xpath(".//a[@onclick]")
        m = DEFREF.search(link[0].get("onclick", "")) if link else None
        if not m:
            continue
        taxonomy, tag, extra = m.group(1), m.group(2), m.group(3)
        if "Axis" in tag:               # a section header: its member applies to the lines under it
            members = tuple(x.group(2) for x in MEMBER.finditer(extra))
            continue
        cells = [td for td in tds[1:] if "fn" not in (td.get("class") or "").split()]
        value = _value(cells[0], scale) if cells else None
        caption = " ".join(tds[0].text_content().split())
        lines.append(Line(taxonomy, tag, members, caption, value))
    if not lines:
        raise FaceError("the balance sheet table has no tagged lines")
    return Face(end, tuple(lines))
