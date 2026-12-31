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
from itertools import combinations
from pathlib import Path

import yaml
from lxml import etree, html

TAGS_FILE = Path(__file__).resolve().parents[3] / "config" / "equity" / "us_tags.yaml"
BALANCE_NAMES = re.compile(r"balance sheet|financial condition|financial position", re.IGNORECASE)
NOT_FACE = re.compile(r"parenthetical|\(details|supplement", re.IGNORECASE)
DEFREF = re.compile(r"defref_([A-Za-z0-9\-]+)_([A-Za-z0-9]+)((?:=[A-Za-z0-9\-]+_[A-Za-z0-9]+)*)")
MEMBER = re.compile(r"=([A-Za-z0-9\-]+)_([A-Za-z0-9]+)")
# the money scale follows the "$": a title can give the share scale first ("shares in Millions, $ in Millions")
MONEY_SCALE = re.compile(r"\$ in (billions|millions|thousands)", re.IGNORECASE)
SCALES = {"billions": Decimal(10) ** 9, "millions": Decimal(10) ** 6, "thousands": Decimal(10) ** 3}


class FaceError(ValueError):
    """The balance sheet can't be found or read; the message says why."""


@dataclass(frozen=True)
class Line:
    taxonomy: str                       # us-gaap, or the company's own prefix
    tag: str
    members: tuple[str, ...]            # the section's dimension members (local names), empty on the whole company's
    caption: str
    value: Decimal | None               # the latest column's, in full units; None where the cell is blank
    axis: str = ""                      # the members' axis (StatementBusinessSegmentsAxis, say)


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
    if not text.strip("\u2014\u2013-"):                    # an empty cell, or a dash for nil
        return None
    try:
        v = Decimal(text)
    except InvalidOperation:
        raise FaceError("a figure on the sheet isn't a number") from None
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
    m_scale = MONEY_SCALE.search(title)
    scale = SCALES[m_scale.group(1).lower()] if m_scale else Decimal(1)
    end = next((d for tr in header for th in tr.xpath("./th")[0:] if (d := _date(th.text_content()))), None)
    lines: list[Line] = []
    members: tuple[str, ...] = ()
    axis = ""
    for tr in table.xpath(".//tr[td]"):
        tds = tr.xpath("./td")
        link = tds[0].xpath(".//a[@onclick]")
        m = DEFREF.search(link[0].get("onclick", "")) if link else None
        if not m:
            continue
        taxonomy, tag, extra = m.group(1), m.group(2), m.group(3)
        if "Axis" in tag:               # a section header: its member applies to the lines under it
            axis, members = tag, tuple(x.group(2) for x in MEMBER.finditer(extra))
            continue
        # footnote columns are classed "th" (beside the caption) or "fn" (beside a value)
        cells = [td for td in tds[1:] if not {"fn", "th"} & set((td.get("class") or "").split())]
        caption = " ".join(tds[0].text_content().split())
        try:
            value = _value(cells[0], scale) if cells else None
        except FaceError:
            # only a cash or debt line that can't be read matters here; anything else stays blank
            if "cash" in f"{tag} {caption}".lower() or DEBT_WORDS.search(caption):
                raise FaceError("a cash or debt line's figure couldn't be read") from None
            value = None
        lines.append(Line(taxonomy, tag, members, caption, value, axis if members else ""))
    if not lines:
        raise FaceError("the balance sheet table has no tagged lines")
    return Face(end, tuple(lines))


# ------------------------------------------------------------------------------------------------ cash and debt
DEBT = ("borrowings_current", "borrowings_noncurrent", "borrowings_total")
# the axes a sheet splits a caption by business on (Caterpillar uses ProductOrServiceAxis)
SEGMENTS = ("StatementBusinessSegmentsAxis", "ProductOrServiceAxis")
NOTES = re.compile(r"\([^()]*(\([^()]*\))*[^()]*\)")           # a caption's parentheses, one level of nesting
DEBT_WORDS = re.compile(r"\b(debt|debentures?|borrowings?|(senior|convertible|subordinated)( (un)?secured| subordinated)*"
                        r" notes|notes? payable|loans? payable|loans and notes payable|commercial paper)\b", re.IGNORECASE)
NOT_DEBT = re.compile(r"\b(securities|receivables?|reserve|lease|discount|issuance|investments?|benefit|deferred|"
                      r"held for|collateralized|due from)\b", re.IGNORECASE)
CASH_CAPTION = re.compile(r"^(total )?cash( and (cash )?equivalents| and due from banks and cash equivalents)?$", re.IGNORECASE)


@dataclass(frozen=True)
class Rules:
    """us_tags.yaml's `face` block: which elements of a balance sheet are debt, and on which side."""
    current: tuple[str, ...]
    noncurrent: tuple[str, ...]
    total: tuple[str, ...]
    includes_current: tuple[str, ...]           # long-term elements that, on a sheet with no current section, hold the
    #                                             part due within a year too
    cash: tuple[str, ...]                       # the cash line's elements, where no caption names it
    not_debt: tuple[str, ...]                   # read, and not borrowings (a caption that reads like debt)
    cash_parts: tuple[str, ...]                 # a bank's cash, filed as separate lines with no total
    segment_sum: tuple[str, ...]                # companies whose balance sheet splits debt by segment with no total
    cash_combined: tuple[str, ...] = ()         # companies whose "cash and short-term investments" line is their cash


@dataclass(frozen=True)
class Figure:
    value: Decimal | None
    how: str                                    # starts "held" where the line is on the sheet and wasn't read


def load_rules(path: Path | None = None) -> Rules:
    raw = yaml.safe_load((path or TAGS_FILE).read_text("utf-8")).get("face")
    if not isinstance(raw, dict):
        raise TypeError("us_tags.yaml: no `face` block")
    return Rules(**{k: tuple(raw.get(k) or ()) for k in Rules.__dataclass_fields__})


def key(line: Line) -> str:
    return line.tag if line.taxonomy == "us-gaap" else f"{line.taxonomy}:{line.tag}"


def plain_caption(caption: str) -> str:
    return " ".join(NOTES.sub("", caption).replace("*", "").split()).strip(" :")


def _element(lines: list[Line], k: str, segments: bool) -> Figure | None:
    """One element's figure: its whole-company line, else (for a company in `segment_sum`) its segment lines added."""
    whole = {ln.value for ln in lines if not ln.members}
    if whole:
        if len(whole) > 1:
            return Figure(None, f"held: {k} is on the balance sheet twice with different figures")
        return Figure(next(iter(whole)), k)
    seg = {ln.members: ln.value for ln in lines if ln.axis in SEGMENTS}
    if not seg:
        return Figure(None, f"held: {k} is filed only under {lines[0].axis}")
    if not segments:
        return Figure(None, f"held: {k} is filed only by segment")
    names = " + ".join(m[0].removesuffix("Member") for m in seg)
    return Figure(sum(seg.values(), Decimal(0)), f"{k} ({names}: the sum of the filed segment lines)")


def _side(found: dict[str, Figure]) -> Figure | None:
    """One side's lines added; a line that is the others' subtotal stands alone."""
    if not found:
        return None
    if held := next((f for f in found.values() if f.value is None), None):
        return held
    if len(found) > 2:
        for f in found.values():
            if f.value and sum(x.value for x in found.values()) == 2 * f.value:
                return f
    if len(found) == 1:
        return next(iter(found.values()))
    return Figure(sum((f.value for f in found.values()), Decimal(0)),
                  "+".join(f.how for f in found.values()) + " (the sum of the balance sheet's lines)")


def debt(sheet: Face, rules: Rules, ticker: str) -> dict[str, Figure]:
    """The debt columns the balance sheet speaks for; a column left out isn't on it (the notes' figure may stand)."""
    lines: dict[str, list[Line]] = {}
    for ln in sheet.lines:
        if ln.value is not None:
            lines.setdefault(key(ln), []).append(ln)
    listed = set(rules.current) | set(rules.noncurrent) | set(rules.total)
    for k, got in lines.items():
        if k in listed or k in rules.not_debt:
            continue
        for ln in got:
            text = plain_caption(ln.caption)
            if ln.value and DEBT_WORDS.search(text) and not NOT_DEBT.search(text):
                why = f"held: the balance sheet's {k} line isn't one the loader reads"
                return {c: Figure(None, why) for c in DEBT}
    # "LongTermDebt" shown beside its own current and non-current lines is their total, not a third line
    three = [{ln.value for ln in lines.get(k, ()) if not ln.members}
             for k in ("LongTermDebt", "LongTermDebtCurrent", "LongTermDebtNoncurrent")]
    if all(len(v) == 1 for v in three) and min(three[0]) == min(three[1]) + min(three[2]):
        del lines["LongTermDebt"]

    def side(tags: tuple[str, ...]) -> dict[str, Figure]:
        got = {k: lines[k] for k in tags if k in lines}
        if any(not ln.members for ls in got.values() for ln in ls):
            # an "of which" under another axis is part of a line read as a whole
            got = {k: ls for k, ls in got.items()
                   if any(not ln.members or ln.axis in SEGMENTS for ln in ls)}
        return {k: _element(ls, k, ticker in rules.segment_sum) for k, ls in got.items()}

    current, noncurrent, total = side(rules.current), side(rules.noncurrent), side(rules.total)
    out: dict[str, Figure] = {}
    if total and not current and not noncurrent:
        whole = _side(total)
        out["borrowings_total"] = whole
        how = whole.how if whole.value is None else "in borrowings_total: filed as one line"
        out["borrowings_current"] = out["borrowings_noncurrent"] = Figure(None, how)
        return out
    if (f := _side(current)) is not None:
        out["borrowings_current"] = f
    if (f := _side(noncurrent)) is not None:
        out["borrowings_noncurrent"] = f
        # a sheet with a current section keeps the part due within a year there, so only an unclassified one holds it here
        classified = any(ln.tag == "LiabilitiesCurrent" for ln in sheet.lines)
        if not current and not classified and any(k in rules.includes_current for k in noncurrent):
            out["borrowings_current"] = Figure(None, "in borrowings_noncurrent: the balance sheet files one line")
    return out


def has_cash_line(sheet: Face) -> bool:
    """Whether the rendered sheet shows any line for cash, under any section."""
    return any("Cash" in ln.tag or "cash" in ln.caption.lower() for ln in sheet.lines)


def cash(sheet: Face, rules: Rules, filed: Decimal | None, ticker: str = "") -> Figure | None:
    """The balance sheet's cash. `filed` is the figure the loader read from company facts: where the sheet has no one
    cash line (a bank's), it stands only if it is the sheet's cash lines added."""
    whole = [ln for ln in sheet.lines if ln.value is not None and not ln.members]
    named = [ln for ln in whole if CASH_CAPTION.match(plain_caption(ln.caption))]
    named = [ln for ln in named if plain_caption(ln.caption).lower().startswith("total")] or named
    combined = ("CashCashEquivalentsAndShortTermInvestments",) if ticker in rules.cash_combined else ()
    for element in (*rules.cash, *combined):
        named = named or [ln for ln in whole if key(ln) == element]
    if named:
        if len({ln.value for ln in named}) > 1:
            return Figure(None, "held: the balance sheet has two cash lines with different figures")
        return Figure(named[0].value, key(named[0]))
    parts = {key(ln): ln.value for ln in whole if key(ln) in rules.cash_parts}
    if parts and filed is not None and sum(parts.values()) == filed:
        return Figure(filed, "+".join(parts) + " (the balance sheet's cash lines added)")
    # a cash line under another caption stands where the figure the loader had is that line's
    if filed is not None and (same := next((ln for ln in whole if ln.value == filed and "Cash" in ln.tag), None)):
        return Figure(filed, key(same))
    # a rendered sheet with no cash line at all (Procter & Gamble's for June 2020) doesn't speak for cash: the filed
    # figure stands, as a note's debt does
    if not parts and not has_cash_line(sheet):
        return None
    return Figure(None, "held: the balance sheet's cash line wasn't read")


def apply(values: dict, tags: dict, sheet: Face, rules: Rules, ticker: str) -> None:
    """A balance-sheet row read from company facts, corrected by the sheet itself (in place)."""
    got = debt(sheet, rules, ticker)
    if (f := cash(sheet, rules, values.get("cash"), ticker)) is not None:
        got["cash"] = f
    for column, figure in got.items():
        tags[column] = figure.how
        if figure.value is None:
            values.pop(column, None)
        else:
            values[column] = figure.value


def unread(values: dict, tags: dict) -> None:
    """The sheet couldn't be read at all: cash and debt are held, never taken from company facts alone."""
    for column in (*DEBT, "cash"):
        values.pop(column, None)
        tags[column] = "held: the filed balance sheet couldn't be read"


# ------------------------------------------------------------------------------------------------ the load check
BANK_CASH = re.compile(r"^(cash and due from banks|deposits with banks|interest-bearing deposits (in|with)( other)? banks)$",
                       re.IGNORECASE)


def _without_totals(debts: list[Line]) -> list[Line]:
    """The debt lines, less any total of the others (it would count them twice): a line that is two or more of them
    added, or one captioned "Total ..." that equals another."""
    out = list(debts)
    for ln in debts:
        others = [x.value for x in out if x is not ln]
        least = 1 if plain_caption(ln.caption).lower().startswith("total") else 2
        if any(sum(c) == ln.value for n in range(least, len(others) + 1) for c in combinations(others, n)):
            out = [x for x in out if x is not ln]
    return out


def check(sheet: Face, stored: dict) -> list[str]:
    """What a stored row's cash and debt get wrong against the sheet, read a second way: by the lines' captions, not the
    loader's element lists. `stored`: column -> value. Empty when the row agrees."""
    whole = [ln for ln in sheet.lines if ln.value is not None]
    tagged = {key(ln) for ln in whole if not ln.members}
    debts = [ln for ln in whole if ln.value and (not ln.members or (ln.axis in SEGMENTS and key(ln) not in tagged))
             and DEBT_WORDS.search(plain_caption(ln.caption)) and not NOT_DEBT.search(plain_caption(ln.caption))]
    debts = _without_totals(debts)
    out = []
    have = [stored[c] for c in DEBT if stored.get(c) is not None]
    want = sum((ln.value for ln in debts), Decimal(0))
    if debts and not have:
        out.append("debt is blank")
    elif debts and sum(have) < want:
        out.append("debt is less than the balance sheet's borrowing lines add up to")
    elif len(debts) > 1 and sum(have) > want:
        out.append("debt is more than the balance sheet's borrowing lines add up to")
    named = [ln for ln in whole if not ln.members and CASH_CAPTION.match(plain_caption(ln.caption))]
    named = [ln for ln in named if plain_caption(ln.caption).lower().startswith("total")] or named
    banks = [ln.value for ln in whole if not ln.members and BANK_CASH.match(plain_caption(ln.caption))]
    shown = stored.get("cash")
    expected = named[0].value if named else sum(banks) if banks else None
    if expected is not None and shown is None:
        out.append("cash is blank")
    elif expected is not None and shown != expected:
        out.append("cash differs from the balance sheet")
    return out
