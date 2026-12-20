from dataclasses import replace
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal, localcontext

import pytest

from ft.equity.metrics import Break
from ft.equity.quality.growth import AnnualObservation, HeldReason, Hold, calculate_growth


def series(*values):
    return tuple(
        AnnualObservation(
            year, date(year - 1, 4, 1), date(year, 3, 31),
            Decimal(value) if value is not None else None, "INR", "consolidated:ind_as:reported", f"filing-{year}",
            entity_id="issuer-1", metric="revenue", unit_power=6,
        )
        for year, value in enumerate(values, start=2019)
    )


def test_constant_growth_and_audit_trail():
    rows = series(100000, 110000, 121000, 133100, 146410, 161051)
    result = calculate_growth(reversed(rows), end_year=2024, intervals=5)

    for estimate in (result.cagr, result.mean, result.median):
        assert estimate.value == pytest.approx(Decimal("0.1"), abs=Decimal("1e-32"))
        assert estimate.years_used == (2019, 2020, 2021, 2022, 2023, 2024)
        assert estimate.observations_used == rows
        assert estimate.holds == ()
    assert result.sample_stdev.value == result.mad.value == 0
    assert result.latest.growth.value == Decimal("0.1")
    assert result.latest.growth.years_used == (2023, 2024)
    assert result.latest.growth.observations_used == rows[-2:]
    assert result.latest.absolute_change.value == 14641
    with localcontext() as context:
        context.prec = 6
        context.rounding = ROUND_DOWN
        assert calculate_growth(rows, end_year=2024, intervals=5) == result


def test_outlier_is_retained_and_sample_dispersion_uses_n_minus_one():
    rows = series(100, 100, 125, 125, 250, 375)
    result = calculate_growth(rows, end_year=2024, intervals=5)

    assert [item.growth.value for item in result.annual] == [
        Decimal(0), Decimal("0.25"), Decimal(0), Decimal(1), Decimal("0.5"),
    ]
    assert result.mean.value == Decimal("0.35")
    assert result.median.value == Decimal("0.25")
    # The squared deviations sum to 0.70, so the sample variance is 0.70 / 4.
    assert result.sample_stdev.value == pytest.approx(Decimal("0.175").sqrt())
    assert result.mad.value == Decimal("0.25")
    assert result.sample_stdev.observations_used == result.mad.observations_used == rows


def test_intermediate_losses_hold_positive_endpoint_cagr():
    rows = series(100, -20, -10, 120, 132)
    result = calculate_growth(rows, end_year=2023, intervals=4)

    assert result.cagr.value is None
    assert result.cagr.holds == (Hold(HeldReason.LOSS_YEAR, (2020,)), Hold(HeldReason.LOSS_YEAR, (2021,)))
    assert result.cagr.observations_used == ()
    assert result.cagr.observations == rows
    assert [item.growth.value for item in result.annual] == [None, None, None, Decimal("0.1")]
    assert [item.absolute_change.value for item in result.annual] == [-120, 10, 130, 12]


def test_zero_current_is_distinct_from_zero_prior():
    rows = series(100, 0, 90)
    to_zero = calculate_growth(rows, end_year=2020, intervals=1)
    from_zero = calculate_growth(rows, end_year=2021, intervals=1)

    assert to_zero.latest.growth.value == to_zero.mean.value == -1
    assert to_zero.cagr.holds == (Hold(HeldReason.ZERO_CAGR_ENDPOINT, (2020,)),)
    assert from_zero.cagr.holds == (Hold(HeldReason.ZERO_PRIOR_VALUE, (2020,)),)
    assert from_zero.latest.absolute_change.value == 90
    assert from_zero.latest.growth.value is None


@pytest.mark.parametrize("omit_record", [True, False])
def test_missing_intermediate_year_is_explicit_and_never_bridged(omit_record):
    rows = series(100, None, 121, 1331)
    result = calculate_growth(rows[:1] + rows[2:] if omit_record else rows, end_year=2022, intervals=3)

    reason = HeldReason.MISSING_YEAR if omit_record else HeldReason.MISSING_VALUE
    assert [item.growth.value for item in result.annual] == [None, None, Decimal(10)]
    for estimate in (result.cagr, result.mean, result.median, result.sample_stdev, result.mad):
        assert estimate.value is None
        assert estimate.years == (2019, 2020, 2021, 2022)
        assert estimate.years_used == ()
        assert estimate.holds == (Hold(reason, (2020,)),)
        assert (2020 in {row.year for row in estimate.observations}) == (not omit_record)


def test_explicit_latest_year_prevents_falling_back_to_stale_data():
    result = calculate_growth(series(100, 110), end_year=2021, intervals=2)
    assert result.annual[0].growth.value == Decimal("0.1")
    assert result.latest.growth.holds == (Hold(HeldReason.MISSING_YEAR, (2021,)),)


@pytest.mark.parametrize("kind", ["merger", "demerger"])
def test_structural_break_holds_intervals_through_the_break_year(kind):
    rows = series(100, 200, 220, 242)
    event = Break(kind, date(2019, 10, 1), "filed-announcement")
    at_open = Break("demerger", rows[0].start, "effective-from-open")
    after_close = Break("merger", rows[-1].end + timedelta(days=1), "later")
    result = calculate_growth(rows, end_year=2022, intervals=3, breaks=(after_close, event, at_open))

    assert [item.growth.value for item in result.annual] == [None, None, Decimal("0.1")]
    assert result.cagr.holds == (
        Hold(HeldReason.STRUCTURAL_BREAK, (2019, 2020), (event,)),
        Hold(HeldReason.STRUCTURAL_BREAK, (2020, 2021), (event,)),
    )
    assert result.annual[0].absolute_change.value is None


def test_consecutive_52_and_53_week_years_are_valid():
    start = date(2020, 1, 5)
    rows = []
    for year, days, value in [(2020, 364, 100), (2021, 371, 120), (2022, 364, 144)]:
        end = start + timedelta(days=days - 1)
        rows.append(AnnualObservation(
            year, start, end, Decimal(value), "USD", "consolidated:us_gaap:reported",
            entity_id="issuer-2", metric="net_income", unit_power=0,
        ))
        start = end + timedelta(days=1)

    result = calculate_growth(rows, end_year=2022, intervals=2)
    assert [item.growth.value for item in result.annual] == [Decimal("0.2")] * 2
    assert result.cagr.value == Decimal("0.2")
    assert result.cagr.observations_used == tuple(rows)


def test_shortened_and_noncontiguous_periods_are_held():
    prior, current = series(100, 110)
    shortened = replace(current, start=current.start + timedelta(days=10))
    shifted = replace(current, start=current.start + timedelta(days=1), end=current.end + timedelta(days=1))

    expected = (Hold(HeldReason.NON_ANNUAL_PERIOD, (2020,)), Hold(HeldReason.UNALIGNED_PERIODS, (2019, 2020)))
    for row in (shortened, shifted):
        result = calculate_growth([prior, row], end_year=2020, intervals=1)
        assert result.latest.growth.holds == expected
        assert result.cagr.holds == expected


def test_mixed_currency_and_basis_are_rejected():
    prior, current = series(100, 110)
    mixed = replace(current, currency="USD", basis="standalone:ind_as:reported")
    result = calculate_growth([prior, mixed], end_year=2020, intervals=1)
    holds = (Hold(HeldReason.MIXED_CURRENCY, (2019, 2020)), Hold(HeldReason.MIXED_BASIS, (2019, 2020)))

    assert result.latest.growth.holds == result.cagr.holds == result.mean.holds == holds
    assert result.latest.growth.value is result.latest.absolute_change.value is None


def test_single_interval_has_zero_mad_but_no_sample_standard_deviation():
    result = calculate_growth(series(100, 120), end_year=2020, intervals=1)

    assert result.cagr.value == result.mean.value == result.median.value == Decimal("0.2")
    assert result.mad.value == 0
    assert result.sample_stdev.value is None
    assert result.sample_stdev.holds == (Hold(HeldReason.INSUFFICIENT_INTERVALS, (2019, 2020)),)


def test_duplicate_year_is_held_without_selecting_a_revision():
    prior, current = series(100, 120)
    revised = replace(current, value=Decimal(125), source="amendment")
    result = calculate_growth([revised, prior, current], end_year=2020, intervals=1)

    assert result.latest.growth.holds == (Hold(HeldReason.DUPLICATE_YEAR, (2020,)),)
    assert result.latest.growth.observations == (prior, current, revised)


def test_non_finite_data_and_missing_comparability_metadata_are_held():
    prior, current = series(100, 120)
    result = calculate_growth(
        [prior, replace(current, value=Decimal("NaN"), currency="", basis="")], end_year=2020, intervals=1,
    )
    assert result.latest.growth.holds == (
        Hold(HeldReason.NON_FINITE_VALUE, (2020,)),
        Hold(HeldReason.MISSING_CURRENCY, (2020,)),
        Hold(HeldReason.MISSING_BASIS, (2020,)),
    )


@pytest.mark.parametrize(("year", "end", "days"), [
    (2020, date(2020, 3, 30), 365),  # leap day included, final day missing
    (2021, date(2021, 4, 1), 366),   # ordinary year extended by one day
])
def test_calendar_year_requires_complete_fiscal_boundaries(year, end, days):
    rows = series(100, 110, 121)
    prior, current = (row for row in rows if year - 1 <= row.year <= year)
    current = replace(current, end=end)
    assert current.days == days
    result = calculate_growth((prior, current), end_year=year, intervals=1)
    for estimate in (result.latest.growth, result.latest.absolute_change, result.cagr,
                     result.mean, result.median, result.sample_stdev, result.mad):
        assert estimate.value is None
        assert estimate.holds == (Hold(HeldReason.NON_ANNUAL_PERIOD, (year,)),)
        assert estimate.observations == (prior, current)


def test_aligned_march_year_spanning_leap_day_is_eligible():
    rows = series(100, 110, 121)
    assert [row.days for row in rows] == [365, 366, 365]
    result = calculate_growth(rows, end_year=2021, intervals=2)
    assert [item.growth.value for item in result.annual] == [Decimal("0.1")] * 2
    assert result.cagr.value == Decimal("0.1")


@pytest.mark.parametrize(("start", "end"), [
    (date(2019, 3, 1), date(2020, 2, 29)),  # overlap after changing year-end
    (date(2019, 5, 1), date(2020, 4, 30)),  # gap after changing year-end
    (date(2019, 4, 1), date(2020, 3, 29)),  # contiguous calendar-to-weekly transition
])
def test_fiscal_boundary_drift_holds_pair(start, end):
    prior, current = series(100, 110)
    current = replace(current, start=start, end=end)
    result = calculate_growth((prior, current), end_year=2020, intervals=1)
    assert result.latest.growth.holds == (Hold(HeldReason.UNALIGNED_PERIODS, (2019, 2020)),)
    assert result.latest.absolute_change.value is result.cagr.value is None


def test_missing_value_preserves_currency_and_dated_merger_evidence():
    prior, current = series(100, None)
    event = Break("merger", date(2019, 4, 1), "merger-filing")
    result = calculate_growth((prior, replace(current, currency="USD")), end_year=2020, intervals=1, breaks=[event])
    expected = (
        Hold(HeldReason.MISSING_VALUE, (2020,)),
        Hold(HeldReason.MIXED_CURRENCY, (2019, 2020)),
        Hold(HeldReason.STRUCTURAL_BREAK, (2019, 2020), (event,)),
    )
    for estimate in (result.latest.growth, result.latest.absolute_change, result.cagr, result.mean):
        assert estimate.value is None
        assert estimate.holds == expected


def test_legacy_rows_without_entity_metric_or_scale_cannot_produce_growth():
    # These could be different companies, metrics or scales and the old
    # observation contract cannot tell. Missing identity must hold every result.
    rows = (
        AnnualObservation(2019, date(2018, 4, 1), date(2019, 3, 31), Decimal(100), "INR", "consolidated:ind_as"),
        AnnualObservation(2020, date(2019, 4, 1), date(2020, 3, 31), Decimal(200), "INR", "consolidated:ind_as"),
    )
    result = calculate_growth(rows, end_year=2020, intervals=1)
    assert result.latest.growth.value is result.latest.absolute_change.value is result.cagr.value is None


@pytest.mark.parametrize(("currency", "basis"), [
    ("usd", "anything"), ("12!", "anything"), ("INR", "wrong"),
    ("INR", "consolidated:ind_as"), (None, None), (b"INR", 7),
])
def test_invalid_accounting_metadata_cannot_produce_growth(currency, basis):
    rows = tuple(replace(row, currency=currency, basis=basis) for row in series(100, 200))
    result = calculate_growth(rows, end_year=2020, intervals=1)
    assert result.latest.growth.value is result.latest.absolute_change.value is result.cagr.value is None


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("entity_id", "other-issuer", HeldReason.MIXED_ENTITY),
    ("metric", "net_income", HeldReason.MIXED_METRIC),
    ("unit_power", 7, HeldReason.MIXED_UNIT_SCALE),
    ("currency", "USD", HeldReason.MIXED_CURRENCY),
    ("basis", "consolidated:us_gaap:reported", HeldReason.MIXED_BASIS),
    ("basis", "consolidated:ind_as:management_adjusted", HeldReason.MIXED_BASIS),
    ("basis", "standalone:ind_as:reported", HeldReason.MIXED_BASIS),
])
def test_mixed_identity_holds_pair_and_window_but_retains_independent_eligible_pair(field, value, reason):
    first, second, third = series(100, 110, 121)
    changed = replace(third, **{field: value})
    result = calculate_growth((first, second, changed), end_year=2021, intervals=2)
    assert result.annual[0].growth.value == Decimal("0.1")
    assert result.latest.absolute_change.value is result.latest.growth.value is None
    hold = Hold(reason, (2020, 2021))
    assert result.latest.absolute_change.holds == result.latest.growth.holds == (hold,)
    for estimate in (result.cagr, result.mean, result.median, result.sample_stdev, result.mad):
        assert estimate.value is None and estimate.holds == (hold,)
        assert estimate.observations == (first, second, changed)


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("entity_id", None, HeldReason.MISSING_ENTITY),
    ("entity_id", "  ", HeldReason.MISSING_ENTITY),
    ("entity_id", " issuer-1", HeldReason.INVALID_ENTITY),
    ("entity_id", 5, HeldReason.INVALID_ENTITY),
    ("metric", "", HeldReason.MISSING_METRIC),
    ("metric", "net income", HeldReason.INVALID_METRIC),
    ("metric", 1, HeldReason.INVALID_METRIC),
    ("unit_power", None, HeldReason.MISSING_UNIT_SCALE),
    ("unit_power", True, HeldReason.INVALID_UNIT_SCALE),
    ("unit_power", 6.0, HeldReason.INVALID_UNIT_SCALE),
    ("unit_power", Decimal(6), HeldReason.INVALID_UNIT_SCALE),
    ("unit_power", "6", HeldReason.INVALID_UNIT_SCALE),
    ("currency", "inr", HeldReason.INVALID_CURRENCY),
    ("currency", 1, HeldReason.INVALID_CURRENCY),
    ("basis", "consolidated:ind_as", HeldReason.INVALID_BASIS),
    ("basis", "consolidated:invented:reported", HeldReason.INVALID_BASIS),
    ("basis", "unknown:ind_as:reported", HeldReason.INVALID_BASIS),
    ("basis", "consolidated:ind_as:adjusted", HeldReason.INVALID_BASIS),
    ("basis", 5, HeldReason.INVALID_BASIS),
])
def test_malformed_identity_is_held_even_when_both_years_match(field, value, reason):
    rows = tuple(replace(row, **{field: value}) for row in series(100, 110))
    result = calculate_growth(rows, end_year=2020, intervals=1)
    assert result.latest.growth.holds == result.latest.absolute_change.holds == (
        Hold(reason, (2019,)), Hold(reason, (2020,)),
    )
    assert result.latest.growth.value is result.latest.absolute_change.value is result.cagr.value is None


@pytest.mark.parametrize(("metric", "standard", "eligible"), [
    ("us_filed_operating_income", "us_gaap", True),
    ("us_filed_operating_income", "ind_as", False),
    ("us_filed_operating_income", "indian_gaap", False),
    ("indian_derived_ebit", "ind_as", True),
    ("indian_derived_ebit", "indian_gaap", True),
    ("indian_derived_ebit", "us_gaap", False),
    ("net_income", "us_gaap", True),
    ("net_income", "ind_as", True),
    ("revenue", "indian_gaap", True),
])
def test_metric_must_be_compatible_with_accounting_standard(metric, standard, eligible):
    rows = tuple(replace(row, metric=metric, basis=f"consolidated:{standard}:reported")
                 for row in series(100, 110, 121))
    result = calculate_growth(rows, end_year=2021, intervals=2)
    estimates = (result.latest.growth, result.latest.absolute_change, result.cagr, result.mean,
                 result.median, result.sample_stdev, result.mad)
    if eligible:
        assert all(estimate.value is not None and not estimate.holds for estimate in estimates)
    else:
        assert all(estimate.value is None for estimate in estimates)
        assert all(hold.reason.value == "incompatible_metric_standard"
                   for estimate in estimates for hold in estimate.holds)
        assert all(estimate.holds for estimate in estimates)
