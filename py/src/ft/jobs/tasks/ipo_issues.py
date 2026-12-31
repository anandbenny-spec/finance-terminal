"""ipo.issues: every mainboard equity IPO opened since 1 Jan 2016, read from NSE's lists into `ipo.issue` (Spec 03
§5.1 and §5.2; job IPO-03, issue #681). The parsing is `ft/ipo/lists.py` and `ft/ipo/detail.py`; this task fetches,
joins and stores. It writes only `ipo.issue` (and the raw files and job records through the runner).

Fetch. A weekly run, a refresh and a backfill read NSE's past-issues list (the full list, plus one request a year:
neither alone holds every issue, Data Audit 03), the current and upcoming lists, BSE's yearly mainboard listings
(from 2017, the first year BSE has one) and yearly counts (from 2019), EQUITY_L and symbolchange.csv, and the detail
record of every issue in the window whose record isn't stored yet, or that is open or awaiting listing. A daily run
reads only the current and upcoming lists and the detail records of the issues open or awaiting listing, and runs
only while a stored issue is open, awaiting listing or opening within 7 days (§5.1; NSE's limits in CLAUDE.md §1).
Every reply is stored as a raw file and recognised by its content, never by its HTTP status.

Join, for each issue:
- Which rows count is lists.py's rule (Spec 03 §5.2): EQ or BE, not an FPO, withdrawn, bond or "other". IPOs NSE
  filed under a later bond are recovered from BSE's listings (P10); their symbol comes from EQUITY_L by name.
- Listing dates from outside the lists (§5.2): the config file's facts (SWSL, DCX) and the issue's own detail record
  (MOMSBELIEF), each only 0 to 30 days after the close; the lists' own values always win.
- Hand entries (config/ipo/issues.yaml, each with its source): CAMS and PROTEAN listed on BSE first (Anand, 26 Dec
  2026, 22:15 IST), ICICIPRULI and PNBHOUSING, which NSE's lists don't hold.
- The detail record is used only when its offer period overlaps the list's (AWHCL's record is another offer's): the
  list's dates win. Its fields: ISIN, industry, lot, face value, lead managers, registrar, the size text and its split
  (§5.3). The price band is the list's, except where the config file names the detail record's (RUNWALENTR).
- ISIN: the detail record, else EQUITY_L through symbolchange.csv (which also gives `now_symbol`), else EQUITY_L by
  the company's name. An EQUITY_L row is used only when its listing date fits the issue's.
- `exchanges`: NSE and BSE when a BSE listing of the same name lies within 3 days of the listing date; otherwise empty,
  never "NSE only" (BSE's names don't always match).
- SEBI's T+3 dates (§6) for issues closed from 1 Dec 2023: allotment the next working day, refund and demat the one
  after. They show while an issue awaits listing and are cleared once it lists on any other day than T+3 (#678).
- `issue_rupees` (§5.3): the parts, or the total, with shares valued at the final price; null if anything is missing.
- Every run then reads each stored size text again (`_resize`), so a fix to the reader reaches listed issues too,
  and holds `issue_rupees` when it is below the issue's final subscription book at the band's low end, when it is
  outside 0.89 to 1.12 of (book + anchor shares named in the text) x final price, or when it differs by more than 1%
  from a total the text states beside its only named part (or can't be compared with it). A held size takes its parts
  and total with it. Where that total differs or can't be compared, sized or not, the split reads `not_stated`.

Store. One row per (symbol, opened). A re-run changes nothing (raw file ids are refreshed only with a real change).
Withdrawn issues are not inserted; a stored one is marked withdrawn. A postponed issue updates its unlisted row of the
same symbol.

Checks, B blocking, W warning (Spec 03 §5.2; the listing-day row check and the price check against PREV_CLOSE moved
to IPO-04, Anand, 26 Dec 2026, 22:15 IST):
- (B) `lists_read`: every list this run needed was read as JSON;
- (B) `isin_coverage`: an ISIN on at least 98% of the stored listed issues;
- (B) `count_against_bse`: for the closed years from 2019 the run covers, our count by listing year within 2% of
  BSE's NoOfIpo, all years together;
- (B) `gaps_not_grown`: no such year's gap larger than the one accepted at its first load (config `accepted_gaps`);
  a year not in the file yet is a first load, and its gap is reported in `gaps_first_load` (W);
- (B) `bse_listings_2017_2018`: ours minus BSE's listings is 2 in 2017 (CDSL, BSE) and 0 in 2018 (§3 item 10);
- (W) `size_fits_book`: the sizes held for not fitting their own book, anchor shares or stated total, named;
- (W) `current_year_gap`: this year's gap, named;
- (W) `held`: what was left out or held, named (unreadable rows, unused facts, detail records held, issues that
  couldn't be placed, missing ISINs).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from ft import calendars
from ft.equity import bhavcopy as bh
from ft.equity import universe as u
from ft.equity.guard import equity_due
from ft.ipo import detail as dt
from ft.ipo import lists as ls
from ft.jobs.due import Due
from ft.jobs.fetch import FetchError
from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register

INDIA = ZoneInfo("Asia/Kolkata")
CONFIG = Path(__file__).resolve().parents[4] / "config" / "ipo" / "issues.yaml"
FLOOR = date(2016, 1, 1)
BSE_LISTS_FROM = 2017                   # BSE has no mainboard list for 2016 (Spec 03 §3 item 9)
COUNTS_FROM = 2019                      # the count check's years (Spec 03 §0.3, §5.2)
T3_FROM = date(2023, 12, 1)             # SEBI's T+3 timetable (Spec 03 §6; migration 0061's check)
DAILY_SOON = timedelta(days=7)
BSE_MATCH_DAYS = 3
COUNT_TOLERANCE = Decimal("0.02")
ISIN_SHARE = Decimal("0.98")
SIZE_TOLERANCE = Decimal("0.001")       # rounding of a size written to two decimals of a million
# A size against (book + anchor shares) x final price. Fitted to the 485 issues that have all three on 31 Dec 2026
# (PR #754's review): every correct one lay in 0.903 to 1.105, and the 13 wrong ones outside 0.89 to 1.12.
ANCHOR_RANGE = (Decimal("0.89"), Decimal("1.12"))
SHOWN = 15
CALENDAR = "xnse"

NSE_HOME = "https://www.nseindia.com/"
NSE_API = "https://www.nseindia.com/api"
NSE_IPO_PAGE = "https://www.nseindia.com/market-data/all-upcoming-issues-ipo"
NSE_HEADERS = {"Referer": NSE_IPO_PAGE, "Accept": "application/json, text/plain, */*"}
BSE_API = "https://api.bseindia.com/BseIndiaAPI/api"
BSE_HEADERS = {**bh.BSE_ORIGIN_HEADERS, "Referer": "https://www.bseindia.com/publicissue",
               "Accept": "application/json, text/plain, */*"}


def _names(items, shown: int = SHOWN) -> str:
    items = list(items)
    return "; ".join(items[:shown]) + (f"; and {len(items) - shown} more" if len(items) > shown else "")


# ------------------------------------------------------------------------------------------------ the config file
@dataclass(frozen=True)
class HandIssue:
    symbol: str
    opened: date
    closed: date
    listed: date
    price: Decimal
    company: str | None = None        # used only when EQUITY_L has no row for the symbol (or the one it trades as)


@dataclass(frozen=True)
class IssueConfig:
    facts: dict[str, tuple[date, str | None]]           # symbol -> (listed, trades_as)
    overrides: dict[str, tuple[date, Decimal]]           # symbol -> (listed, price): listed on BSE first
    hand: tuple[HandIssue, ...]
    trades_as: dict[str, str]                            # symbol -> the symbol it trades under now
    band_from_detail: frozenset[str]
    no_listing_date: frozenset[str]
    accepted_gaps: dict[int, int]
    bse_listing_gaps: dict[int, int]
    no_longer_trades: dict[str, str] = field(default_factory=dict)   # name key -> symbol, for a recovered issue


class ConfigError(ValueError):
    pass


def _day(value, where: str) -> date:
    if type(value) is not date:
        raise ConfigError(f"{where}: a date written YYYY-MM-DD")
    return value


def _price(value, where: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise ConfigError(f"{where}: a price written as a whole number or a quoted decimal")
    d = Decimal(str(value))
    if not d.is_finite() or d <= 0:
        raise ConfigError(f"{where}: a price above zero")
    return d


def _entries(raw: dict, key: str, need: set[str]) -> list[dict]:
    rows = raw.get(key) or []
    if not isinstance(rows, list):
        raise ConfigError(f"{key}: a list")
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise ConfigError(f"{key}[{i}]: a mapping")
        if missing := need - set(r):
            raise ConfigError(f"{key}[{i}]: missing {sorted(missing)}")
        if not isinstance(r.get("source"), str) or not r["source"].strip():
            raise ConfigError(f"{key}[{i}]: every entry names its source")
        if not isinstance(r["symbol"], str) or not r["symbol"].strip():
            raise ConfigError(f"{key}[{i}]: a symbol")
    symbols = [r["symbol"] for r in rows]
    if len(set(symbols)) != len(symbols):
        raise ConfigError(f"{key}: a symbol is entered twice")
    return rows


def _gaps(raw: dict, key: str) -> dict[int, int]:
    got = raw.get(key) or {}
    if not isinstance(got, dict) or not all(type(k) is int and type(v) is int for k, v in got.items()):
        raise ConfigError(f"{key}: a mapping of year to whole number")
    return dict(got)


def load_config(path: Path | str | None = None) -> IssueConfig:
    path = CONFIG if path is None else path
    raw = yaml.safe_load(Path(path).read_text())
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: expected a mapping")
    if unknown := set(raw) - {"listing_facts", "overrides", "hand_issues", "trades_as", "band_from_detail",
                              "no_listing_date", "accepted_gaps", "bse_listing_gaps", "no_longer_trades"}:
        raise ConfigError(f"{path}: unknown keys {sorted(unknown)}")
    facts = {}
    for r in _entries(raw, "listing_facts", {"symbol", "listed", "source"}):
        facts[r["symbol"]] = (_day(r["listed"], f"listing_facts {r['symbol']}"), r.get("trades_as"))
    overrides = {r["symbol"]: (_day(r["listed"], f"overrides {r['symbol']}"), _price(r["price"], f"overrides {r['symbol']}"))
                 for r in _entries(raw, "overrides", {"symbol", "listed", "price", "source"})}
    hand = []
    for r in _entries(raw, "hand_issues", {"symbol", "opened", "closed", "listed", "price", "source"}):
        h = HandIssue(r["symbol"], _day(r["opened"], r["symbol"]), _day(r["closed"], r["symbol"]),
                      _day(r["listed"], r["symbol"]), _price(r["price"], r["symbol"]), r.get("company"))
        if h.company is not None and (not isinstance(h.company, str) or not h.company.strip()):
            raise ConfigError(f"hand_issues {h.symbol}: company, if given, is the name as filed")
        if not (h.opened <= h.closed <= h.listed):
            raise ConfigError(f"hand_issues {h.symbol}: opened, closed and listed out of order")
        hand.append(h)
    trades = {r["symbol"]: r["now"] for r in _entries(raw, "trades_as", {"symbol", "now", "source"})}
    for sym, (_, now) in facts.items():
        if now is not None:
            trades.setdefault(sym, now)
    clash = set(facts) & set(overrides)
    if clash:
        raise ConfigError(f"{sorted(clash)}: both a listing fact and an override")
    return IssueConfig(
        facts, overrides, tuple(hand), trades,
        frozenset(r["symbol"] for r in _entries(raw, "band_from_detail", {"symbol", "source"})),
        frozenset(r["symbol"] for r in _entries(raw, "no_listing_date", {"symbol", "source"})),
        _gaps(raw, "accepted_gaps"), _gaps(raw, "bse_listing_gaps"), _no_longer_trades(raw))


def _no_longer_trades(raw: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in _entries(raw, "no_longer_trades", {"symbol", "name", "source"}):
        if not isinstance(r["name"], str) or not ls.name_key(r["name"]):
            raise ConfigError(f"no_longer_trades {r['symbol']}: the company's name as BSE lists it")
        key = ls.name_key(r["name"])
        if key in out:
            raise ConfigError(f"no_longer_trades: {r['name']} is entered twice")
        out[key] = r["symbol"]
    return out


# ------------------------------------------------------------------------------------------------ fetched replies
@dataclass
class Reply:
    raw_file_id: int
    data: object


@dataclass
class Fetched:
    mode: str                                            # "full" (weekly, refresh, backfill) or "daily"
    today: date
    since: date
    until: date
    config: IssueConfig
    past: list[Reply] = field(default_factory=list)
    current: list[Reply] = field(default_factory=list)
    bse_listings: dict[int, Reply] = field(default_factory=dict)
    bse_counts: dict[int, Reply] = field(default_factory=dict)
    details: dict[tuple[str, str], Reply] = field(default_factory=dict)
    equity_l: bytes | None = None
    symbolchange: bytes | None = None
    failed: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def last_open(self) -> date:
        """The latest opening day the current lists may give: the window's end on a backfill that stops before today,
        otherwise none (an upcoming issue opens after today)."""
        return self.until if self.until < self.today else date.max


# ------------------------------------------------------------------------------------------------ one issue to store
@dataclass
class Row:
    company: str
    symbol: str
    opened: date
    closed: date
    status: str
    listed_on: date | None = None
    series: str = "EQ"
    isin: str | None = None
    entity_id: int | None = None
    exchanges: tuple[str, ...] = ()
    price_low: Decimal | None = None
    price_high: Decimal | None = None
    final_price: Decimal | None = None
    lot_size: int | None = None
    face_value: Decimal | None = None
    lead_managers: str | None = None
    registrar: str | None = None
    nse_industry: str | None = None
    size_text: str | None = None
    split_kind: str = "no_text"
    fresh_shares: Decimal | None = None
    fresh_rupees: Decimal | None = None
    ofs_shares: Decimal | None = None
    ofs_rupees: Decimal | None = None
    total_shares: Decimal | None = None
    total_rupees: Decimal | None = None
    issue_rupees: Decimal | None = None
    prospectus_url: str | None = None
    prospectus_source: str | None = None
    recovered: bool = False
    listing_note: str | None = None
    bse_first: bool = False
    now_symbol: str | None = None
    allotment_on: date | None = None
    refund_on: date | None = None
    demat_on: date | None = None
    detail_raw_file_id: int | None = None
    list_raw_file_id: int | None = None
    detail_read: bool = False           # this run read the issue's detail record (it isn't stored with the row)

    def values(self) -> dict:
        return {k: getattr(self, k) for k in COLUMNS}


COLUMNS = ("company", "symbol", "isin", "entity_id", "status", "opened", "closed", "listed_on", "exchanges",
           "price_low", "price_high", "final_price", "lot_size", "face_value", "lead_managers", "registrar",
           "nse_industry", "size_text", "split_kind", "fresh_shares", "fresh_rupees", "ofs_shares", "ofs_rupees",
           "total_shares", "total_rupees", "issue_rupees", "prospectus_url", "prospectus_source", "recovered",
           "listing_note", "bse_first", "now_symbol", "allotment_on", "refund_on", "demat_on",
           "detail_raw_file_id", "list_raw_file_id")
FILE_COLUMNS = ("detail_raw_file_id", "list_raw_file_id")
# A value this run didn't read (a daily run reads neither EQUITY_L nor BSE; a detail request can fail) never blanks a
# stored one. The T+3 dates are the exception: they are cleared on purpose once an issue lists on another day.
CLEARABLE = ("allotment_on", "refund_on", "demat_on")
# What the detail record decides. A run that didn't read the record (it is read once, then again only while the issue
# is open or awaiting listing) keeps the stored values.
FROM_DETAIL = ("price_low", "price_high", "lot_size", "face_value", "lead_managers", "registrar", "nse_industry",
               "size_text", "split_kind", "fresh_shares", "fresh_rupees", "ofs_shares", "ofs_rupees", "total_shares",
               "total_rupees", "issue_rupees", "prospectus_url", "prospectus_source", "detail_raw_file_id")


# ------------------------------------------------------------------------------------------------ pure helpers
def working_day_after(d: date, n: int) -> date:
    """The n-th weekday session after d (a weekend special session, such as Muhurat trading, isn't a working day)."""
    out = d
    for _ in range(n):
        out = out + timedelta(days=1)
        while out.weekday() >= 5 or not calendars.is_session(CALENDAR, out):
            out += timedelta(days=1)
    return out


def timetable(closed: date, status: str, listed_on: date | None) -> tuple[date | None, date | None, date | None]:
    """SEBI's T+3 dates: allotment T+1, refund and demat T+2. Only for issues closed from 1 Dec 2023, and cleared once
    the issue has listed on any day other than T+3 (#678's IPO-03 line). None where the year isn't in the calendar."""
    if closed < T3_FROM or status in ("upcoming", "open", "withdrawn"):
        return None, None, None
    try:
        allot, t2, t3 = (working_day_after(closed, n) for n in (1, 2, 3))
    except (KeyError, ValueError):
        return None, None, None
    if status == "listed" and listed_on != t3:
        return None, None, None
    return allot, t2, t2


def issue_rupees(size: dt.IssueSize, price: Decimal | None) -> Decimal | None:
    """Spec 03 §5.3: the lots, the parts, or the total with no split, shares valued at the final price; None if
    anything is missing."""
    def value(a: dt.Amount | None) -> Decimal | None:
        if a is None:
            return None
        if a.rupees is not None:
            return a.rupees
        if a.shares is not None and price is not None:
            return a.shares * price
        return None
    if size.lots:
        each = [value(a) for a in size.lots]
        return sum(each) if all(v is not None for v in each) else None
    if size.kind == "both":
        f, o = value(size.fresh), value(size.ofs)
        return f + o if f is not None and o is not None else None
    if size.kind == "fresh_only":
        return value(size.fresh)
    if size.kind == "ofs_only":
        return value(size.ofs)
    if size.kind == "not_stated":
        return value(size.total)
    return None


def size_columns(size: dt.IssueSize, price: Decimal | None) -> dict:
    """Every stored column that the size text decides."""
    out = {"split_kind": size.kind, "issue_rupees": issue_rupees(size, price)}
    for name in ("fresh", "ofs", "total"):
        amount = getattr(size, name)
        out[f"{name}_shares"] = None if amount is None else amount.shares
        out[f"{name}_rupees"] = None if amount is None else amount.rupees
    if off_total(size, price):
        # The total says there is more than the one part named, so the split isn't stated: left as fresh_only or
        # ofs_only, the page would say the other part is "None" (review of #755).
        out["split_kind"] = "not_stated"
        out.update({f"{name}_{unit}": None for name in ("fresh", "ofs") for unit in ("shares", "rupees")})
    return out


def below_book(rupees: Decimal | None, offered: Decimal | None, price: Decimal | None) -> bool:
    """True when the size is less than the shares in the subscription book at `price`. The book leaves the anchor
    investors out, so an issue is never smaller than it. Pass the band's low end: a size fixed in rupees has its
    book counted at that price."""
    if rupees is None or offered is None or price is None:
        return False
    return offered * price > rupees * (1 + SIZE_TOLERANCE)


def off_anchor(rupees: Decimal | None, offered: Decimal | None, anchor: Decimal | None,
               price: Decimal | None) -> bool:
    """True when the size is far from the book plus the anchor shares at the final price: too small or too large."""
    if rupees is None or not offered or anchor is None or not price:
        return False
    ratio = rupees / ((offered + anchor) * price)
    return not ANCHOR_RANGE[0] <= ratio <= ANCHOR_RANGE[1]


def off_total(size: dt.IssueSize, price: Decimal | None) -> bool:
    """True when the text names a total and only one part, and the two differ by more than 1% or can't be compared.
    Like figures are compared as written; rupees against shares, with the shares valued at the final price."""
    part = size.fresh if size.kind == "fresh_only" else size.ofs if size.kind == "ofs_only" else None
    total = size.total
    if part is None or total is None:
        return False
    if part.shares is not None and total.shares is not None:
        a, b = part.shares, total.shares
    else:
        a, b = (x.rupees if x.rupees is not None else None if price is None or x.shares is None else x.shares * price
                for x in (part, total))
    return a is None or b is None or abs(a - b) > b / 100


def overlaps(a: tuple[date, date | None], b: tuple[date | None, date | None]) -> bool:
    """Two offer periods share a day. A missing close is the opening day."""
    a0, a1 = a[0], a[1] or a[0]
    if b[0] is None:
        return True                     # the detail record has no period: nothing says it's another offer
    b0, b1 = b[0], b[1] or b[0]
    return a0 <= b1 and b0 <= a1


def forward_symbol(symbol: str, since: date, changes: list[u.SymbolChange]) -> str:
    """The symbol `symbol` trades under now, following symbolchange.csv forward from `since`."""
    cur, when, seen = symbol, since, {symbol}
    for _ in range(10):
        nxt = sorted((c for c in changes if c.old == cur and c.effective >= when and c.new != cur),
                     key=lambda c: c.effective)
        if not nxt:
            break
        cur, when = nxt[0].new, nxt[0].effective
        if cur in seen:
            break
        seen.add(cur)
    return cur


def _rows(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "Table"):
            if isinstance(data.get(k), list):
                return data[k]
    raise ValueError("not a list")


def _list_files(replies: list[Reply]) -> dict[tuple[str, date], int]:
    """(symbol, opened) to the first reply that holds that row: the raw file the stored row points at."""
    out: dict[tuple[str, date], int] = {}
    for r in replies:
        for row in r.data if isinstance(r.data, list) else []:
            if not isinstance(row, dict):
                continue
            sym = str(row.get("symbol") or "").strip()
            try:
                opened = ls._parse_date(str(row.get("ipoStartDate") or row.get("issueStartDate") or ""))
            except (ls._Bad, ValueError):
                continue
            out.setdefault((sym, opened), r.raw_file_id)
    return out


# ------------------------------------------------------------------------------------------------ the task
@register
class IpoIssues(Task):
    key = "ipo.issues"
    full_weekly = True        # only the weekly reads the past-issues lists, which alone turn an issue "listed"

    def __init__(self):
        self.result: dict = {}

    def due(self, db, workflow: str, now=None) -> Due:
        d = equity_due(db, self.key, workflow, super().due(db, workflow, now), requires="ipo.issue")
        if not d.due or workflow != "daily":
            return d
        today = (now or db.execute("select now()").fetchone()[0]).astimezone(INDIA).date()
        live = db.execute(
            """select count(*) from ipo.issue
                where status in ('open', 'closed') or (status = 'upcoming' and opened <= %s)""",
            (today + DAILY_SOON,)).fetchone()[0]
        if not live:
            return Due(False, "no stored issue is open, awaiting listing or opening within 7 days")
        return d

    # ------------------------------------------------------------------ fetch (no transaction)
    def fetch(self, ctx: Context) -> Fetched:
        f, db = ctx.fetcher, ctx.fetcher.db
        today = ctx.now.astimezone(INDIA).date()
        since = max(ctx.since or FLOOR, FLOOR)
        until = min(ctx.until or today, today)
        mode = "daily" if ctx.workflow == "daily" else "full"
        out = Fetched(mode, today, since, until, load_config())
        if since > until:
            out.note = f"an empty window ({since} to {until})"
            return out
        self._warm(f)
        if mode == "full":
            self._nse(f, out, "past", "public-past-issues", None, "the full past-issues list")
            for y in range(since.year, until.year + 1):
                a, b = max(date(y, 1, 1), since), min(date(y, 12, 31), until)
                self._nse(f, out, "past", "public-past-issues",
                          {"from_date": a.strftime("%d-%m-%Y"), "to_date": b.strftime("%d-%m-%Y")}, f"past issues {y}")
            for y in range(max(since.year, BSE_LISTS_FROM), until.year + 1):
                self._bse(f, out, out.bse_listings, y, "MoreCompanyN/w",
                          {"Fromdt": str(y), "company": "", "flag": "1", "type": "2"}, f"BSE listings {y}")
            for y in range(max(since.year, COUNTS_FROM), until.year + 1):
                end = min(date(y, 12, 31), today)
                self._bse(f, out, out.bse_counts, y, "IPOTrackerN/w",
                          {"Fromdt": f"{y}0101", "Todt": end.strftime("%Y%m%d")}, f"BSE count {y}")
            out.equity_l = self._file(f, out, u.EQUITY_L_URL, "EQUITY_L", u.parse_equity_l)
            out.symbolchange = self._file(f, out, u.SYMBOLCHANGE_URL, "symbolchange.csv", u.parse_symbolchange)
        self._nse(f, out, "current", "ipo-current-issue", None, "the current issues")
        self._nse(f, out, "current", "all-upcoming-issues", {"category": "ipo"}, "the upcoming issues")
        for symbol, series in self._wanted_details(db, out):
            try:
                got = f.get(f"{NSE_API}/ipo-detail", source="nse", params={"symbol": symbol, "series": series},
                            headers={**NSE_HEADERS, "Referer": "https://www.nseindia.com/market-data/issue-information"
                                     f"?symbol={symbol}&series={series}&type=Active"},
                            conditional=False, media_type="application/json", ext="json")
                body = got.body if got.body is not None else f.read(got.raw_file_id)
                data = json.loads(body)
            except (FetchError, ValueError) as e:
                out.failed.append(f"detail {symbol} {series}: {str(e)[:100]}")      # a missing detail only holds fields
                continue
            out.details[(symbol, series)] = Reply(got.raw_file_id, data)
        return out

    def _wanted_details(self, db, out: Fetched) -> list[tuple[str, str]]:
        """The detail records to read: every EQ or BE issue in the window not stored with one, and every issue open
        or awaiting listing (its record changes until it lists). The lists are parsed here only to name them."""
        stored = {(s, o): (st, raw) for s, o, st, raw in db.execute(
            "select symbol, opened, status, detail_raw_file_id from ipo.issue").fetchall()}
        want: dict[tuple[str, str], None] = {}
        if out.past:
            past = ls.parse_past([r.data for r in out.past], out.since, out.today)
            for i in past.issues:
                if i.opened > out.until or i.security_type not in ("EQ", "BE") or i.kind in ("fpo", "bond", "other"):
                    continue
                s = stored.get((i.symbol, i.opened))
                if s is None or s[1] is None or s[0] in ("open", "closed", "upcoming"):
                    want[(i.symbol, i.security_type)] = None
        if out.current:
            for i in ls.parse_current([r.data for r in out.current]).issues:
                if i.series in ("EQ", "BE") and out.since <= i.opened <= out.last_open:
                    want[(i.symbol, i.series)] = None
        for s, o, st in db.execute("select symbol, opened, status from ipo.issue where status in ('open', 'closed')"
                                   ).fetchall():
            if out.since <= o <= out.last_open:
                want.setdefault((s, "EQ"), None)
        return list(want)

    @staticmethod
    def _warm(f) -> None:
        try:
            f.http.get(NSE_HOME, record_url=NSE_HOME, stats=f.counts)
        except FetchError:
            pass

    def _nse(self, f, out: Fetched, where: str, path: str, params, label: str) -> None:
        for attempt in (1, 2):
            try:
                got = f.get(f"{NSE_API}/{path}", source="nse", params=params, headers=NSE_HEADERS, conditional=False,
                            media_type="application/json", ext="json")
                body = got.body if got.body is not None else f.read(got.raw_file_id)
                data = _rows(json.loads(body))
                getattr(out, where).append(Reply(got.raw_file_id, data))
                return
            except FetchError as e:
                if attempt == 2 or e.status not in (401, 403):
                    out.failed.append(f"{label}: {str(e)[:100]}")
                    return
            except ValueError:
                if attempt == 2:
                    out.failed.append(f"{label}: the reply isn't a JSON list")
                    return
            self._warm(f)

    @staticmethod
    def _bse(f, out: Fetched, into: dict, year: int, path: str, params: dict, label: str) -> None:
        try:
            got = f.get(f"{BSE_API}/{path}", source="bse", params=params, headers=BSE_HEADERS, conditional=False,
                        media_type="application/json", ext="json")
            body = got.body if got.body is not None else f.read(got.raw_file_id)
            data = json.loads(body)
            if not isinstance(data, dict) or not isinstance(data.get("Table"), list):
                raise ValueError("no Table")  # noqa: TRY004 — a reply without its table is unreadable, like bad JSON
            into[year] = Reply(got.raw_file_id, data)
        except (FetchError, ValueError) as e:
            out.failed.append(f"{label}: {str(e)[:100]}")

    @staticmethod
    def _file(f, out: Fetched, url: str, label: str, parse) -> bytes | None:
        try:
            got = f.get(url, source="nse", headers=u.NSE_HEADERS, media_type="text/csv", ext="csv")
            body = got.body if got.body is not None else f.read(got.raw_file_id)
            if not parse(body):
                raise ValueError("no rows")
            return body
        except (FetchError, ValueError) as e:            # UniverseError is a ValueError: a page, not the file
            out.failed.append(f"{label}: {str(e)[:100]}")
            return None

    # ------------------------------------------------------------------ join (pure, given the replies)
    def build(self, fx: Fetched, entity_by_isin: dict[str, int]) -> tuple[dict[tuple[str, date], Row], list[str],
                                                                        set[tuple[str, date]]]:
        """The rows this run wants stored, what was held (named) and the (symbol, opened) of withdrawn issues."""
        cfg, held = fx.config, []
        details = {k: dt.parse_detail(r.data) for k, r in fx.details.items()}
        files = {k: r.raw_file_id for k, r in fx.details.items()}
        equity_l = u.parse_equity_l(fx.equity_l) if fx.equity_l else {}
        by_symbol = {e.symbol: e for e in equity_l.values()}
        by_name: dict[str, list[u.EquityL]] = {}
        for e in equity_l.values():
            by_name.setdefault(ls.name_key(e.name), []).append(e)
        changes = u.parse_symbolchange(fx.symbolchange) if fx.symbolchange else []
        rows: dict[tuple[str, date], Row] = {}
        withdrawn: set[tuple[str, date]] = set()

        listings = ls.BseListings(tuple(x for y in sorted(fx.bse_listings) for x in
                                        ls.parse_bse_listings(fx.bse_listings[y].data).listings), ())
        bse_by_name: dict[str, list[ls.BseListing]] = {}
        for x in listings.listings:
            bse_by_name.setdefault(ls.name_key(x.name), []).append(x)

        if fx.past:
            replies = [r.data for r in fx.past]
            first = ls.parse_past(replies, fx.since, fx.today)
            facts: dict[tuple[str, date], ls.Fact] = {}
            for i in first.issues:
                if i.security_type not in ("EQ", "BE") or i.listed is not None or i.symbol in cfg.no_listing_date:
                    continue
                if i.symbol in cfg.facts:
                    facts[(i.symbol, i.opened)] = ls.Fact(cfg.facts[i.symbol][0], None)
                    continue
                d = details.get((i.symbol, i.security_type))
                if d is not None and d.listed_on is not None and overlaps((i.opened, i.closed), (d.opened, d.closed)):
                    facts[(i.symbol, i.opened)] = ls.Fact(d.listed_on, None)
            used_cfg = {k[0] for k in facts}
            past = ls.parse_past(replies, fx.since, fx.today, facts)
            for key in past.unused:
                held.append(f"{key[0]} (opened {key[1]}): its listing date wasn't used (not 0 to 30 days after the close)")
            for sym in set(cfg.facts) - used_cfg:
                if any(i.symbol == sym for i in first.issues):
                    held.append(f"{sym}: the config file's listing fact found no unlisted EQ or BE row")
            for s in past.skipped:
                held.append(f"a past-issues row: {s.reason}")
            files_by_key = _list_files(fx.past)
            for i in past.issues:
                if i.opened > fx.until:
                    continue
                if i.kind == "withdrawn" and i.security_type in ("EQ", "BE"):
                    withdrawn.add((i.symbol, i.opened))
            board = ls.mainboard(past, listings)
            for i in board:
                if i.opened > fx.until:
                    continue
                if i.closed is None:
                    held.append(f"{i.symbol or i.name} (opened {i.opened}): no closing date")
                    continue
                symbol = i.symbol
                if i.recovered:
                    match = [e for e in by_name.get(ls.name_key(i.name), []) if e.listing_date is None
                             or (i.listed is not None and abs((e.listing_date - i.listed).days) <= 30)]
                    if not match and ls.name_key(i.name) in cfg.no_longer_trades:
                        symbol = cfg.no_longer_trades[ls.name_key(i.name)]
                    elif len(match) != 1:
                        held.append(f"{i.name} (recovered, opened {i.opened}): "
                                    f"{'no' if not match else len(match)} EQUITY_L row by name, so no symbol")
                        continue
                    else:
                        symbol = match[0].symbol
                row = Row(i.name, symbol, i.opened, i.closed, "closed", series=i.security_type,
                          price_low=i.price_low, price_high=i.price_high, final_price=i.price, recovered=i.recovered,
                          list_raw_file_id=files_by_key.get((i.symbol, i.opened)) if i.symbol else None)
                listed = i.listed
                if symbol in cfg.overrides:
                    listed, row.final_price = cfg.overrides[symbol]
                    row.bse_first, row.listing_note = True, "Listed on BSE first"
                if listed is not None and listed <= fx.today:
                    row.status, row.listed_on = "listed", listed
                rows[(symbol, i.opened)] = row
            for h in cfg.hand:
                if not (fx.since <= h.opened <= fx.until):
                    continue
                now = forward_symbol(h.symbol, h.listed, changes)
                e = by_symbol.get(now) or by_symbol.get(h.symbol)
                if e is None and h.company is None:
                    held.append(f"{h.symbol} (hand entry): not in EQUITY_L as {h.symbol}"
                                f"{'' if now == h.symbol else ' or ' + now}, and no company in the config file")
                    continue
                rows[(h.symbol, h.opened)] = Row(e.name if e else h.company, h.symbol, h.opened, h.closed, "listed",
                                                 listed_on=h.listed, final_price=h.price)

        current = ls.parse_current([r.data for r in fx.current]) if fx.current else None
        if current is not None:
            files_by_key = _list_files(fx.current)
            for s in current.skipped:
                held.append(f"a current-issues row: {s.reason}")
            for i in current.issues:
                if i.series not in ("EQ", "BE") or not (fx.since <= i.opened <= fx.last_open):
                    continue
                key = (i.symbol, i.opened)
                if key in rows and rows[key].status == "listed":
                    continue
                if i.closed is None:
                    held.append(f"{i.symbol} (opened {i.opened}): no closing date in the current list")
                    continue
                status = {"Forthcoming": "upcoming", "Active": "open", "Closed": "closed"}[i.status]
                old = rows.get(key)
                row = old or Row(i.name, i.symbol, i.opened, i.closed, status, series=i.series,
                                 list_raw_file_id=files_by_key.get(key))
                row.status = status
                if row.price_low is None and row.price_high is None:
                    row.price_low, row.price_high = i.price_low, i.price_high
                rows[key] = row
            for symbol, opened, series in current.withdrawn:
                key = (symbol, opened)
                if series in ("EQ", "BE") and not (key in rows and rows[key].status == "listed"):
                    rows.pop(key, None)
                    withdrawn.add(key)

        for key, row in rows.items():
            self._finish(row, key, fx, details, files, by_symbol, by_name, changes, bse_by_name, entity_by_isin, held)
        return rows, held, withdrawn

    def _finish(self, row: Row, key, fx: Fetched, details, files, by_symbol, by_name, changes, bse_by_name,
                entity_by_isin, held) -> None:
        cfg = fx.config
        d = details.get((row.symbol, row.series)) if not row.recovered else None
        row.detail_read = d is not None
        if d is not None and not overlaps((row.opened, row.closed), (d.opened, d.closed)):
            held.append(f"{row.symbol} (opened {row.opened}): its detail record is another offer's "
                        f"({d.opened} to {d.closed}), so its fields are held")
            d = None
        if d is not None:
            row.detail_raw_file_id = files[(row.symbol, row.series)]
            row.isin = d.isin if d.isin and u.ISIN.match(d.isin) else None
            row.nse_industry, row.lot_size, row.face_value = d.industry, d.lot_size, d.face_value
            row.lead_managers, row.registrar = d.lead_managers, d.registrar
            row.split_kind = d.size.kind
            row.size_text = d.size_text if d.size.kind != "no_text" else None
            if d.size.fresh is not None:
                row.fresh_shares, row.fresh_rupees = d.size.fresh.shares, d.size.fresh.rupees
            if d.size.ofs is not None:
                row.ofs_shares, row.ofs_rupees = d.size.ofs.shares, d.size.ofs.rupees
            if d.size.total is not None:
                row.total_shares, row.total_rupees = d.size.total.shares, d.size.total.rupees
            if d.prospectus_url and d.prospectus_url.startswith("https://"):
                row.prospectus_url, row.prospectus_source = d.prospectus_url, "nse"
            if (row.symbol in cfg.band_from_detail or (row.price_low is None and row.price_high is None)) \
                    and d.price_low is not None and d.price_high is not None:
                row.price_low, row.price_high = d.price_low, d.price_high
        row.issue_rupees = issue_rupees(d.size, row.final_price) if d is not None else None
        # Today's symbol and the EQUITY_L row: symbolchange.csv forward from the listing, or the config file's name.
        now = cfg.trades_as.get(row.symbol) or forward_symbol(row.symbol, row.listed_on or row.opened, changes)
        if now != row.symbol:
            row.now_symbol = now
        e = by_symbol.get(now)
        if e is not None and not self._fits(e, row):
            e = None
        if e is None:
            named = [x for x in by_name.get(ls.name_key(row.company), []) if self._fits(x, row)]
            e = named[0] if len(named) == 1 else None
        if row.isin is None and e is not None:
            row.isin = e.isin
        if row.face_value is None and e is not None:
            try:
                fv = Decimal(e.face_value)
                row.face_value = fv if fv.is_finite() and fv > 0 else None
            except ArithmeticError:
                pass
        if row.status == "listed" and row.isin is None:
            held.append(f"{row.symbol} (listed {row.listed_on}): no ISIN from the detail record or EQUITY_L")
        row.entity_id = entity_by_isin.get(row.isin) if row.isin else None
        # Exchanges: both when BSE lists the same name within 3 days; never "NSE only".
        if row.listed_on is not None:
            near = [x for x in bse_by_name.get(ls.name_key(row.company), [])
                    if abs((x.listed - row.listed_on).days) <= BSE_MATCH_DAYS]
            row.exchanges = ("NSE", "BSE") if near else ()
        row.allotment_on, row.refund_on, row.demat_on = timetable(row.closed, row.status, row.listed_on)

    @staticmethod
    def _fits(e: u.EquityL, row: Row) -> bool:
        """An EQUITY_L row belongs to this issue: listed on or after its close, and within 30 days of its NSE
        listing where that is the first listing (a symbol is sometimes used again by a later company)."""
        if e.listing_date is None:
            return True
        if e.listing_date < row.closed:
            return False
        if row.listed_on is not None and not row.bse_first:
            return abs((e.listing_date - row.listed_on).days) <= 30
        return True

    def _resize(self, tx) -> int:
        """Read every stored size text again, so a better reader also reaches the issues whose detail record isn't
        fetched again, and hold any size that doesn't fit the issue's own figures (size and parts N/A, named in the
        run): below its
        subscription book, far from the book plus the anchor shares, or against the text's own total."""
        cols = ("split_kind", "fresh_shares", "fresh_rupees", "ofs_shares", "ofs_rupees", "total_shares",
                "total_rupees", "issue_rupees")
        stored = tx.execute(f"""
            select i.id, i.symbol, i.size_text, i.final_price, coalesce(i.price_low, i.final_price), b.offered,
                   {', '.join('i.' + c for c in cols)}
              from ipo.issue i
              left join lateral (select s.offered from ipo.subscription s
                                  where s.issue_id = i.id and s.category = 'total' and s.is_final
                                  order by s.book_date desc limit 1) b on true
             where i.size_text <> ''
             order by i.opened, i.symbol""").fetchall()
        changed = 0
        for iid, symbol, text, price, low, offered, *old in stored:
            size = dt.parse_issue_size(text)
            want = size_columns(size, price)
            why = None
            if below_book(want["issue_rupees"], offered, low):
                why = f"below its book of {offered:f} shares at {low:f}"
            elif off_anchor(want["issue_rupees"], offered, anchor := dt.anchor_shares(text), price):
                why = f"far from {offered:f} book and {anchor:f} anchor shares at {price:f}"
            elif want["issue_rupees"] is not None and off_total(size, price):
                why = "differs from the total the text states"
            if why:
                self.result["held_sizes"].append(f"{symbol}: size {want['issue_rupees']:f} {why}")
                want.update({c: None for c in cols if c != "split_kind"})     # nor the parts it was built from
            elif off_total(size, price):                # no final price yet: no size to hold, only the split
                self.result["held_sizes"].append(f"{symbol}: split not stated, its total can't be compared with its "
                                                 "only part")
            if [want[c] for c in cols] == old:
                continue
            tx.execute(f"update ipo.issue set {', '.join(f'{c} = %s' for c in cols)} where id = %s",
                       [*[want[c] for c in cols], iid])
            changed += 1
        self.result["resized"] = changed
        return changed

    # ------------------------------------------------------------------ load (one transaction)
    def load(self, tx, fx: Fetched, task_run_id) -> int:
        self.result = {"held": [], "inserted": 0, "updated": 0, "withdrawn": 0, "postponed": 0, "unchanged": 0,
                       "resized": 0, "held_sizes": []}
        if fx.note:
            return 0
        if fx.mode == "full" and not fx.past:
            return 0                                     # lists_read fails: nothing to join
        entity = {v: e for v, e in tx.execute("select value, entity_id from core.entity_identifier "
                                              "where scheme = 'isin'").fetchall()}
        rows, held, withdrawn = self.build(fx, entity)
        self.result["held"] = held
        stored = {(r[0], r[1]): r for r in tx.execute(
            f"select symbol, opened, id, slug, {', '.join(COLUMNS)} from ipo.issue").fetchall()}
        slugs = {r[3] for r in stored.values()}
        written = 0
        for key, row in sorted(rows.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            old = stored.get(key)
            if old is None:                              # a postponed issue: its unlisted row of the same symbol
                moved = [r for r in stored.values() if r[0] == row.symbol and r[1] != row.opened
                         and r[4 + COLUMNS.index("status")] in ("upcoming", "open", "closed")]
                if len(moved) == 1:
                    old = moved[0]
                    self.result["postponed"] += 1
            want = row.values()
            want["exchanges"] = list(row.exchanges)
            if old is None:
                slug = u.slugify(row.symbol)
                if slug in slugs:
                    slug = f"{slug}-{row.opened.year}"
                slugs.add(slug)
                cols = ["slug", *COLUMNS]
                tx.execute(f"insert into ipo.issue ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})",
                           [slug, *[want[c] for c in COLUMNS]])
                self.result["inserted"] += 1
                written += 1
                continue
            have = dict(zip(COLUMNS, old[4:], strict=True))
            have["exchanges"] = list(have["exchanges"] or [])
            if have["status"] == "listed" and want["status"] != "listed":
                self.result["unchanged"] += 1            # a stored listing never goes back (a daily run sees less)
                continue
            if not row.detail_read and have["detail_raw_file_id"] is not None:
                for c in FROM_DETAIL:
                    want[c] = have[c]
            for c in COLUMNS:
                if c not in CLEARABLE and want[c] in (None, []) and have[c] not in (None, []):
                    want[c] = have[c]
            if want["split_kind"] == "no_text" and have["split_kind"] != "no_text":
                for c in ("split_kind", "size_text", "fresh_shares", "fresh_rupees", "ofs_shares", "ofs_rupees",
                          "total_shares", "total_rupees"):
                    want[c] = have[c]
            changed = [c for c in COLUMNS if c not in FILE_COLUMNS and have[c] != want[c]]
            if not changed:
                self.result["unchanged"] += 1
                continue
            sets = [c for c in COLUMNS if have[c] != want[c]]
            tx.execute(f"update ipo.issue set {', '.join(f'{c} = %s' for c in sets)} where id = %s",
                       [*[want[c] for c in sets], old[2]])
            self.result["updated"] += 1
            written += 1
        for key in sorted(withdrawn - set(rows)):
            old = stored.get(key)
            if old is not None and old[4 + COLUMNS.index("status")] in ("upcoming", "open", "closed"):
                tx.execute("""update ipo.issue set status = 'withdrawn', allotment_on = null, refund_on = null,
                                     demat_on = null where id = %s""", (old[2],))
                self.result["withdrawn"] += 1
                written += 1
        written += self._resize(tx)
        return written

    # ------------------------------------------------------------------ checks
    def checks(self, tx, fx: Fetched, task_run_id) -> list[Check]:
        out = [Check("lists_read", not fx.failed or all(x.startswith("detail ") for x in fx.failed),
                     _names(fx.failed) if fx.failed else (fx.note or "every list read"))]
        listed = tx.execute("select count(*), count(isin) from ipo.issue where status = 'listed'").fetchone()
        missing = [s for (s,) in tx.execute("select symbol from ipo.issue where status = 'listed' and isin is null "
                                            "order by listed_on, symbol").fetchall()]
        share = Decimal(listed[1]) / Decimal(listed[0]) if listed[0] else Decimal(1)
        out.append(Check("isin_coverage", share >= ISIN_SHARE,
                         f"{listed[1]} of {listed[0]} listed issues ({share:.1%})"
                         + (f"; without: {_names(missing)}" if missing else "")))
        held = list(self.result.get("held", []))
        out.append(Check("held", not held, _names(held) if held else "nothing held", blocking=False))
        low = self.result.get("held_sizes", [])
        out.append(Check("size_fits_book", not low,
                         f"{len(low)} size(s) don't fit the issue's own figures, held: {_names(low)}" if low
                         else "every size fits its issue's own figures", blocking=False))
        if fx.mode != "full":
            return out
        ours = dict(tx.execute("""select extract(year from listed_on)::int, count(*) from ipo.issue
                                   where status = 'listed' group by 1""").fetchall())
        counts = {}
        for y, r in fx.bse_counts.items():
            got = ls.parse_bse_count(r.data).count
            if got is not None:
                counts[y] = int(got.ipo)
        closed_years = [y for y in sorted(counts) if y < fx.today.year and y >= COUNTS_FROM
                        and fx.since <= date(y, 1, 1) and date(y, 12, 31) <= fx.until]
        missing_counts = [y for y in range(max(fx.since.year, COUNTS_FROM), min(fx.until.year, fx.today.year - 1) + 1)
                          if y not in counts and fx.since <= date(y, 1, 1) and date(y, 12, 31) <= fx.until]
        a = sum(ours.get(y, 0) for y in closed_years)
        b = sum(counts[y] for y in closed_years)
        gap = (Decimal(a - b) / Decimal(b)) if b else Decimal(0)
        out.append(Check("count_against_bse", not missing_counts and abs(gap) <= COUNT_TOLERANCE,
                         (f"{a} against BSE's {b} for {closed_years[0]} to {closed_years[-1]} ({gap:+.1%}); "
                          + ", ".join(f"{y} {ours.get(y, 0)}/{counts[y]}" for y in closed_years)
                          if closed_years else "no closed year from 2019 in this run's window")
                         + (f"; BSE's count not read for {missing_counts}" if missing_counts else "")))
        grown, first = [], []
        for y in closed_years:
            g = ours.get(y, 0) - counts[y]
            if y in fx.config.accepted_gaps:
                if abs(g) > abs(fx.config.accepted_gaps[y]):
                    grown.append(f"{y}: {g:+d} (accepted {fx.config.accepted_gaps[y]:+d}; {self._who(tx, fx, y)})")
            else:
                first.append(f"{y}: {g:+d}" + (f" ({self._who(tx, fx, y)})" if g else ""))
        out.append(Check("gaps_not_grown", not grown, _names(grown) if grown else "no year's gap grew"))
        out.append(Check("gaps_first_load", not first, ("first load, for the config file: " + _names(first))
                         if first else "every closed year has an accepted gap", blocking=False))
        bad = []
        for y, want in sorted(fx.config.bse_listing_gaps.items()):
            if y in fx.bse_listings and fx.since <= date(y, 1, 1) and date(y, 12, 31) <= fx.until:
                n = len(ls.parse_bse_listings(fx.bse_listings[y].data).listings)
                if ours.get(y, 0) - n != want:
                    bad.append(f"{y}: {ours.get(y, 0)} against BSE's {n} listings (expected {want:+d})")
        out.append(Check("bse_listings_2017_2018", not bad, _names(bad) if bad else "as Spec 03 §3 item 10"))
        y = fx.today.year
        if y in counts and fx.until.year == y:
            g = ours.get(y, 0) - counts[y]
            out.append(Check("current_year_gap", g == 0, f"{y}: {ours.get(y, 0)} against BSE's {counts[y]} ({g:+d})"
                             + (f"; {self._who(tx, fx, y)}" if g else ""), blocking=False))
        return out

    @staticmethod
    def _who(tx, fx: Fetched, year: int) -> str:
        """The issues behind a year's gap: ours BSE doesn't list by name, and BSE's we don't hold."""
        ours = tx.execute("select company, symbol from ipo.issue where status = 'listed' "
                          "and extract(year from listed_on) = %s", (year,)).fetchall()
        bse = []
        if year in fx.bse_listings:
            bse = [x.name for x in ls.parse_bse_listings(fx.bse_listings[year].data).listings
                   if x.listed.year == year]
        ours_keys = {ls.name_key(c) for c, _ in ours}
        bse_keys = {ls.name_key(n) for n in bse}
        only_ours = sorted(s for c, s in ours if ls.name_key(c) not in bse_keys)
        only_bse = sorted(n for n in bse if ls.name_key(n) not in ours_keys)
        parts = []
        if only_ours:
            parts.append("not matched on BSE's list: " + ", ".join(only_ours[:8]))
        if only_bse:
            parts.append("BSE only: " + ", ".join(only_bse[:8]))
        return "; ".join(parts) or "no name differs"
