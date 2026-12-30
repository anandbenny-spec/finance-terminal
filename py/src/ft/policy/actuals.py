"""config/india_actuals.yaml: India's CPI inflation (monthly) and real GDP growth (quarterly) as MoSPI first published
them, for policy.actual (migration 0068). `load` refuses the whole file on any fault, so a typo never reaches the table:

- a period listed twice, or a missing period between a series' first and last (unless `gaps` names it with a reason);
- a release date outside the usual window after the period ends (CPI 10 to 20 days, GDP 55 to 75), or in the future;
- a base year that doesn't match the date: CPI 2012 to Dec 2025 and 2024 from Jan 2026; GDP 2011-12 for releases
  before 27 Feb 2026 and 2022-23 from then;
- a link that isn't MoSPI's or PIB's (the table refuses it too), or a value outside -30 to 30.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "india_actuals.yaml"
INDIA = ZoneInfo("Asia/Kolkata")
URL = re.compile(r"^https://([a-z0-9-]+\.)?(pib|mospi)\.gov\.in/")
MONTHS = {"cpi": 1, "gdp": 3}                      # months in a period
KEY = {"cpi": "month", "gdp": "quarter"}
WINDOW = {"cpi": (10, 20), "gdp": (55, 75)}        # days from the period's end to its release
CPI_NEW_BASE = date(2026, 1, 1)                    # CPI 2024=100 from January 2026's figure
GDP_NEW_BASE = date(2026, 2, 27)                   # GDP 2022-23 from the release of 27 Feb 2026


class ActualsError(ValueError):
    """india_actuals.yaml doesn't hold a valid list: nothing is loaded."""


@dataclass(frozen=True)
class Actual:
    variable: str
    start: date
    end: date
    value: Decimal
    released_on: date
    url: str
    base_year: str


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def _start(variable: str, text: object, where: str) -> date:
    m = re.fullmatch(r"(\d{4})-(\d{2})", str(text))
    if not m or not 1 <= int(m[2]) <= 12 or (variable == "gdp" and int(m[2]) not in (1, 4, 7, 10)):
        raise ActualsError(f"{where}: {text!r} is not a {KEY[variable]} (YYYY-MM, a quarter by its first month)")
    return date(int(m[1]), int(m[2]), 1)


def _row(variable: str, raw: dict, today: date) -> Actual:
    where = f"{variable} {raw.get(KEY[variable])}"
    if set(raw) != {KEY[variable], "value", "released_on", "base_year", "url"}:
        raise ActualsError(f"{where}: expected {KEY[variable]}, value, released_on, base_year and url")
    start = _start(variable, raw[KEY[variable]], where)
    end = _add_months(start, MONTHS[variable]) - timedelta(days=1)
    try:
        value = Decimal(str(raw["value"]))
    except InvalidOperation:
        raise ActualsError(f"{where}: {raw['value']!r} is not a number") from None
    if not -30 <= value <= 30:
        raise ActualsError(f"{where}: {value} is outside -30 to 30")
    released = raw["released_on"]
    if type(released) is not date:
        raise ActualsError(f"{where}: released_on must be a date")
    low, high = WINDOW[variable]
    if not low <= (released - end).days <= high or released > today:
        raise ActualsError(f"{where}: released {released}, {(released - end).days} days after the period")
    new = start >= CPI_NEW_BASE if variable == "cpi" else released >= GDP_NEW_BASE
    base = ("2024" if new else "2012") if variable == "cpi" else ("2022-23" if new else "2011-12")
    if raw["base_year"] != base:
        raise ActualsError(f"{where}: base year {raw['base_year']!r}, expected {base!r}")
    if not URL.match(str(raw["url"])):
        raise ActualsError(f"{where}: the link must be MoSPI's or PIB's")
    return Actual(variable, start, end, value, released, raw["url"], base)


def parse(data: dict, today: date) -> list[Actual]:
    if not isinstance(data, dict) or set(data) != {"gaps", "cpi", "gdp"}:
        raise ActualsError("expected gaps, cpi and gdp")
    out: list[Actual] = []
    for variable, step in MONTHS.items():
        rows = [_row(variable, r, today) for r in data[variable] or []]
        starts = [r.start for r in rows]
        if len(starts) != len(set(starts)):
            raise ActualsError(f"{variable}: a period is listed twice")
        gaps = {_start(variable, k, f"gaps {variable}") for k, why in (data["gaps"].get(variable) or {}).items() if why}
        if gaps & set(starts):
            raise ActualsError(f"{variable}: a period is both listed and named as a gap")
        d = min(starts, default=None)
        while d and d < max(starts):
            d = _add_months(d, step)
            if d not in starts and d not in gaps:
                raise ActualsError(f"{variable}: {d:%Y-%m} is missing")
        out += rows
    return out


def load(path: Path = CONFIG, today: date | None = None) -> list[Actual]:
    return parse(yaml.safe_load(path.read_text()), today or datetime.now(UTC).astimezone(INDIA).date())
