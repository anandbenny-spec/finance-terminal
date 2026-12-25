"""Offline historical growth for one metric on Finance Terminal's FQ-02 research lane."""

import re
from collections.abc import Iterable
from dataclasses import KW_ONLY, dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from enum import StrEnum
from itertools import pairwise
from statistics import median, stdev

from ft.equity.metrics import Break, month_end

_ARITHMETIC = Context(prec=34, rounding=ROUND_HALF_EVEN)
_WEEK_BASED_DAYS = (364, 371)
_CALENDAR_DAYS = (365, 366)
_SCOPES = {"consolidated", "standalone"}
_STANDARDS = {"us_gaap", "ind_as", "indian_gaap"}
_REPRESENTATIONS = {"reported", "management_adjusted", "terminal_normalised"}


@dataclass(frozen=True)
class AnnualObservation:
    """One fiscal-year value, with inclusive dates and an explicit statement/accounting basis.

    Supply the filing's fiscal-year label, stable issuer ID, canonical metric
    code, uppercase reporting currency, integer decimal unit power (6 means
    millions), and basis as scope:accounting_standard:representation. Missing,
    malformed or mixed identities hold both rates and absolute changes.
    IDs and metric codes must be assigned from source evidence by the caller.
    Known standard-specific metrics must match their accounting standard.
    """

    year: int
    start: date
    end: date
    value: Decimal | None
    currency: str
    basis: str
    source: str | None = None
    _: KW_ONLY
    entity_id: str | None = None
    metric: str | None = None
    unit_power: int | None = None

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


class HeldReason(StrEnum):
    MISSING_YEAR = "missing_year"
    DUPLICATE_YEAR = "duplicate_year"
    MISSING_VALUE = "missing_value"
    NON_FINITE_VALUE = "non_finite_value"
    NON_ANNUAL_PERIOD = "non_annual_period"
    UNALIGNED_PERIODS = "unaligned_periods"
    MISSING_CURRENCY = "missing_currency"
    INVALID_CURRENCY = "invalid_currency"
    MIXED_CURRENCY = "mixed_currency"
    MISSING_BASIS = "missing_basis"
    INVALID_BASIS = "invalid_basis"
    MIXED_BASIS = "mixed_basis"
    MISSING_ENTITY = "missing_entity"
    INVALID_ENTITY = "invalid_entity"
    MIXED_ENTITY = "mixed_entity"
    MISSING_METRIC = "missing_metric"
    INVALID_METRIC = "invalid_metric"
    INCOMPATIBLE_METRIC_STANDARD = "incompatible_metric_standard"
    MIXED_METRIC = "mixed_metric"
    MISSING_UNIT_SCALE = "missing_unit_scale"
    INVALID_UNIT_SCALE = "invalid_unit_scale"
    MIXED_UNIT_SCALE = "mixed_unit_scale"
    STRUCTURAL_BREAK = "structural_break"
    ZERO_PRIOR_VALUE = "zero_prior_value"
    LOSS_YEAR = "loss_year"
    ZERO_CAGR_ENDPOINT = "zero_cagr_endpoint"
    INSUFFICIENT_INTERVALS = "insufficient_intervals"


@dataclass(frozen=True)
class Hold:
    reason: HeldReason
    years: tuple[int, ...]
    breaks: tuple[Break, ...] = ()


@dataclass(frozen=True)
class Estimate:
    """The requested years, available records examined, and any reasons the estimate was held."""

    value: Decimal | None
    years: tuple[int, ...]
    observations: tuple[AnnualObservation, ...]
    holds: tuple[Hold, ...] = ()

    @property
    def years_used(self) -> tuple[int, ...]:
        return self.years if self.value is not None else ()

    @property
    def observations_used(self) -> tuple[AnnualObservation, ...]:
        return self.observations if self.value is not None else ()


@dataclass(frozen=True)
class AnnualGrowth:
    growth: Estimate
    absolute_change: Estimate


@dataclass(frozen=True)
class GrowthWindow:
    annual: tuple[AnnualGrowth, ...]
    cagr: Estimate
    mean: Estimate
    median: Estimate
    sample_stdev: Estimate
    mad: Estimate

    @property
    def latest(self) -> AnnualGrowth:
        return self.annual[-1]


def _valid_entity(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _valid_metric(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]*", value) is not None


def _valid_currency(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Z]{3}", value) is not None


def _valid_basis(value: object) -> bool:
    if not isinstance(value, str):
        return False
    fields = value.split(":")
    return (len(fields) == 3 and fields[0] in _SCOPES and fields[1] in _STANDARDS
            and fields[2] in _REPRESENTATIONS)


def _compatible_metric_standard(metric: str, basis: str) -> bool:
    # Match the restricted metric identities in FQ-04 FinancialScope.
    # Growth also accepts other canonical codes (e.g. revenue); it is not
    # restricted to the adjustment-bridge metric enum.
    standard = basis.split(":")[1]
    if metric == "us_filed_operating_income":
        return standard == "us_gaap"
    if metric == "indian_derived_ebit":
        return standard in {"ind_as", "indian_gaap"}
    return True


def _valid_unit_scale(value: object) -> bool:
    return type(value) is int


# Each field's independent identity validation and equality requirements.
_IDENTITY_FIELDS = (
    ("currency", _valid_currency, HeldReason.MISSING_CURRENCY, HeldReason.INVALID_CURRENCY, HeldReason.MIXED_CURRENCY),
    ("basis", _valid_basis, HeldReason.MISSING_BASIS, HeldReason.INVALID_BASIS, HeldReason.MIXED_BASIS),
    ("entity_id", _valid_entity, HeldReason.MISSING_ENTITY, HeldReason.INVALID_ENTITY, HeldReason.MIXED_ENTITY),
    ("metric", _valid_metric, HeldReason.MISSING_METRIC, HeldReason.INVALID_METRIC, HeldReason.MIXED_METRIC),
    ("unit_power", _valid_unit_scale, HeldReason.MISSING_UNIT_SCALE,
     HeldReason.INVALID_UNIT_SCALE, HeldReason.MIXED_UNIT_SCALE),
)


def _observation_holds(year: int, rows: list[AnnualObservation]) -> tuple[Hold, ...]:
    if not rows:
        return (Hold(HeldReason.MISSING_YEAR, (year,)),)
    if len(rows) > 1:
        return (Hold(HeldReason.DUPLICATE_YEAR, (year,)),)

    row, = rows
    reasons = []
    if row.value is None:
        reasons.append(HeldReason.MISSING_VALUE)
    elif not row.value.is_finite():
        reasons.append(HeldReason.NON_FINITE_VALUE)
    if row.days not in _WEEK_BASED_DAYS and not (
        row.days in _CALENDAR_DAYS and row.start.day == 1 and row.end == month_end(row.start, 11)
    ):
        reasons.append(HeldReason.NON_ANNUAL_PERIOD)
    for field, valid, missing, invalid, _ in _IDENTITY_FIELDS:
        value = getattr(row, field)
        if value is None or (isinstance(value, str) and not value.strip()):
            reasons.append(missing)
        elif not valid(value):
            reasons.append(invalid)
    if (_valid_metric(row.metric) and _valid_basis(row.basis)
            and not _compatible_metric_standard(row.metric, row.basis)):
        reasons.append(HeldReason.INCOMPATIBLE_METRIC_STANDARD)
    return tuple(Hold(reason, (year,)) for reason in reasons)


def _pair_holds(
    prior: AnnualObservation, current: AnnualObservation, breaks: tuple[Break, ...]
) -> tuple[Hold, ...]:
    years = (prior.year, current.year)
    holds = []
    if (current.start - prior.end).days != 1 or (
        (prior.days in _WEEK_BASED_DAYS) != (current.days in _WEEK_BASED_DAYS)
    ):
        holds.append(Hold(HeldReason.UNALIGNED_PERIODS, years))
    for field, valid, _, _, mixed in _IDENTITY_FIELDS:
        before, after = getattr(prior, field), getattr(current, field)
        if valid(before) and valid(after) and before != after:
            holds.append(Hold(mixed, years))
    # Match the existing CAGR break boundary, including breaks inside the base fiscal year.
    inside = tuple(event for event in breaks if prior.start < event.effective <= current.end)
    if inside:
        holds.append(Hold(HeldReason.STRUCTURAL_BREAK, years, inside))
    return tuple(holds)


def _annual_growth(
    years: tuple[int, int], rows: dict[int, list[AnnualObservation]], breaks: tuple[Break, ...]
) -> AnnualGrowth:
    observations = tuple(row for year in years for row in rows[year])
    holds = tuple(hold for year in years for hold in _observation_holds(year, rows[year]))
    if any(len(rows[year]) != 1 for year in years):
        unavailable = Estimate(None, years, observations, holds)
        return AnnualGrowth(unavailable, unavailable)

    prior, current = observations
    holds += _pair_holds(prior, current, breaks)
    rate_holds = holds + tuple(
        Hold(HeldReason.LOSS_YEAR, (row.year,)) for row in observations
        if row.value is not None and row.value.is_finite() and row.value < 0
    )
    if prior.value is not None and prior.value.is_zero():
        rate_holds += (Hold(HeldReason.ZERO_PRIOR_VALUE, (prior.year,)),)
    if holds:
        return AnnualGrowth(Estimate(None, years, observations, rate_holds), Estimate(None, years, observations, holds))

    before, after = prior.value, current.value
    assert before is not None and after is not None
    change = Estimate(after - before, years, observations)
    rate = None if rate_holds else after / before - 1
    return AnnualGrowth(Estimate(rate, years, observations, rate_holds), change)


def calculate_growth(
    observations: Iterable[AnnualObservation],
    *,
    end_year: int,
    intervals: int,
    breaks: Iterable[Break] = (),
) -> GrowthWindow:
    """Calculate Decimal rates (0.10 means 10%) at 34-digit precision.

    Evaluate the fixed window ending in `end_year`, with `intervals + 1` expected
    fiscal years. Each YoY uses its own adjacent pair. Window statistics require
    every interval to be eligible. All fiscal-year levels validate the CAGR
    window and the first and last levels supply its formula. A valid zero
    ending level gives a -100% YoY and holds the CAGR.

    Calendar fiscal years must span twelve complete months. Consecutive full
    calendar years must meet at the same fiscal boundary. Two contiguous 52-
    or 53-week observations use their filed dates. A switch between calendar
    and weekly durations holds the interval.

    Absolute change is the signed movement in the original units, including
    comparable loss and zero-base pairs. MAD is the unscaled median absolute
    deviation. An exceptional but comparable observation stays in the sample.
    """
    if intervals < 1:
        raise ValueError("intervals must be at least one")
    years = tuple(range(end_year - intervals, end_year + 1))
    rows: dict[int, list[AnnualObservation]] = {year: [] for year in years}
    for row in observations:
        if row.year in rows:
            rows[row.year].append(row)
    for candidates in rows.values():
        candidates.sort(key=lambda row: (
            row.start, row.end, str(row.value), row.source is not None, str(row.source or ""),
            *(repr(getattr(row, field)) for field, *_ in _IDENTITY_FIELDS),
        ))
    examined = tuple(row for year in years for row in rows[year])
    events = tuple(sorted(breaks, key=lambda event: (event.effective, event.kind, event.source, event.curated)))

    with localcontext(_ARITHMETIC):
        annual = tuple(_annual_growth(pair, rows, events) for pair in pairwise(years))
        holds = tuple(dict.fromkeys(hold for item in annual for hold in item.growth.holds))
        if holds:
            unavailable = Estimate(None, years, examined, holds)
            return GrowthWindow(annual, unavailable, unavailable, unavailable, unavailable, unavailable)

        rates = tuple(rate for item in annual if (rate := item.growth.value) is not None)
        assert len(rates) == intervals
        first, last = examined[0].value, examined[-1].value
        assert first is not None and last is not None
        if last == 0:
            cagr = Estimate(None, years, examined, (Hold(HeldReason.ZERO_CAGR_ENDPOINT, (end_year,)),))
        else:
            cagr = Estimate((last / first) ** (Decimal(1) / intervals) - 1, years, examined)
        middle = median(rates)
        deviation = (
            Estimate(stdev(rates), years, examined)
            if intervals >= 2
            else Estimate(None, years, examined, (Hold(HeldReason.INSUFFICIENT_INTERVALS, years),))
        )
        return GrowthWindow(
            annual,
            cagr,
            Estimate(sum(rates) / intervals, years, examined),
            Estimate(middle, years, examined),
            deviation,
            Estimate(median(abs(rate - middle) for rate in rates), years, examined),
        )
