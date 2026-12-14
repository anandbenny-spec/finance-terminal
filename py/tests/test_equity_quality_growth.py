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
            Decimal(value) if value is not None else None, "INR", "consolidated:ind_as", f"filing-{year}",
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
        rows.append(AnnualObservation(year, start, end, Decimal(value), "USD", "consolidated:us_gaap"))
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
    mixed = replace(current, currency="USD", basis="standalone:ind_as")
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
