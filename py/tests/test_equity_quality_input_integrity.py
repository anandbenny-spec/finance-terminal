"""Inputs that would make a guard fail open instead of raising or holding the result."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from ft.equity.quality.model import (
    AccountingStandard,
    Adjustment,
    Amount,
    Component,
    EvidenceKind,
    Figure,
    FinancialScope,
    Metric,
    ReportedBaseline,
    Representation,
    SourceReference,
    StatementScope,
)
from ft.equity.quality.reconciliation import reconcile

SOURCE = SourceReference("synthetic filing", "test row")
SCOPE = FinancialScope(
    "issuer",
    date(2025, 2, 1),
    date(2026, 1, 31),
    AccountingStandard.US_GAAP,
    StatementScope.CONSOLIDATED,
    "USD",
    6,
    Metric.US_FILED_OPERATING_INCOME,
)


def disclosed(value):
    return Amount(Decimal(value), EvidenceKind.DISCLOSED, (SOURCE,))


def scope_with(**changes):
    fields = {name: getattr(SCOPE, name) for name in SCOPE.__dataclass_fields__} | changes
    return FinancialScope(**fields)


def baseline(excluded):
    return ReportedBaseline(Figure(SCOPE, Representation.REPORTED, disclosed("100")), excluded)


def test_a_single_string_of_baseline_exclusions_is_rejected_not_split_into_characters():
    # frozenset("sbc") would silently exclude the IDs "s", "b" and "c" and let a real "sbc" overlap through.
    with pytest.raises(TypeError, match="collection"):
        baseline("sbc")
    assert baseline(["sbc"]).excluded_component_ids == frozenset({"sbc"})
    with pytest.raises(ValueError, match="component IDs"):
        baseline([1])


def test_non_boolean_coverage_flag_cannot_certify_a_complete_bridge():
    line = Adjustment("a", SCOPE, "c", disclosed("5"), (Component("a", disclosed("5")),), None, "why")
    for flag in ("False", "no", 1, None):
        with pytest.raises(TypeError, match="coverage_complete"):
            reconcile(
                baseline([]),
                Representation.TERMINAL_NORMALISED,
                (line,),
                coverage_complete=flag,
                methodology_version="v1",
            )


def test_source_references_must_be_real_source_objects():
    with pytest.raises(TypeError, match="SourceReference"):
        Amount(Decimal(1), EvidenceKind.DISCLOSED, "abc")
    with pytest.raises(TypeError, match="SourceReference"):
        Amount(Decimal(1), EvidenceKind.DISCLOSED, ("abc",))
    with pytest.raises(TypeError, match="document and locator"):
        SourceReference(None, "row")


@pytest.mark.parametrize("unit_power", [6.0, True, "6", Decimal(6)])
def test_unit_scale_must_be_an_integer_so_scope_equality_stays_exact(unit_power):
    with pytest.raises(ValueError, match="unit_power"):
        scope_with(unit_power=unit_power)


def test_period_must_use_plain_dates_and_entity_must_be_text():
    with pytest.raises(ValueError, match="period"):
        scope_with(period_start=datetime(2025, 2, 1), period_end=datetime(2026, 1, 31))
    with pytest.raises(ValueError, match="entity"):
        scope_with(entity_id=5)
