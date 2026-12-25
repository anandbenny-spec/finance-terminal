from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext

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
from ft.equity.quality.reconciliation import Gap, reconcile

DOCUMENT = "synthetic FY2026 filing"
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
MANAGEMENT = Representation.MANAGEMENT_ADJUSTED
TERMINAL = Representation.TERMINAL_NORMALISED


def disclosed(value, locator="test row", document=DOCUMENT):
    return Amount(Decimal(value), EvidenceKind.DISCLOSED, (SourceReference(document, locator),))


def baseline(value="100", scope=SCOPE):
    return ReportedBaseline(Figure(scope, Representation.REPORTED, disclosed(value)), frozenset())


def adjustment(value, *, scope=SCOPE, adjustment_id="gain", tax=None, rationale="Remove the documented disposal gain"):
    amount = disclosed(value)
    return Adjustment(
        adjustment_id,
        scope,
        "disposal",
        amount,
        (Component(adjustment_id, amount),),
        tax,
        rationale,
    )


def normalise(reported, lines, *, complete=True, **kwargs):
    return reconcile(reported, TERMINAL, lines, coverage_complete=complete, methodology_version="pilot-1", **kwargs)


def test_salesforce_fy2026_operating_income_and_sbc_overlap():
    # Transcribed filing rows only. The original exhibit remains in the local SEC archive.
    document = "SEC Form 8-K Exhibit 99.1, accession 0001108524-26-000056"
    operating_bridge = "FY2026 GAAP to non-GAAP income from operations reconciliation"
    scope = replace(SCOPE, entity_id="CIK 0001108524")
    reported = ReportedBaseline(
        Figure(
            scope,
            Representation.REPORTED,
            disclosed("8331", "Consolidated Statements of Operations, FY2026 Income from operations", document),
        ),
        frozenset(),
    )
    target = Figure(scope, MANAGEMENT, disclosed("14156", operating_bridge + ", Non-GAAP income", document))
    amortisation = disclosed("1687", operating_bridge + ", purchased intangible amortisation", document)
    sbc_excluded = disclosed("3480", operating_bridge + ", SBC excluding restructuring", document)
    sbc_total = disclosed("3509", "Consolidated Statements of Cash Flows, FY2026 SBC expense", document)
    sbc_restructuring = disclosed("29", "GAAP to non-GAAP reconciliation footnote (3), FY2026", document)
    restructuring = disclosed("658", operating_bridge + ", restructuring and acquisition-related costs", document)
    remainder = Amount(
        Decimal(629),
        EvidenceKind.DERIVED,
        restructuring.sources + sbc_restructuring.sources,
        "Restructuring and acquisition-related costs less the disclosed restructuring SBC.",
    )

    amortisation_cost = Component("purchased_intangible_amortisation", amortisation)
    stand_alone_sbc = Component("sbc_excluding_restructuring", sbc_excluded)
    embedded_sbc = Component("sbc_in_restructuring", sbc_restructuring)
    rest_of_restructuring = Component("restructuring_and_acquisition_excluding_sbc", remainder)

    amortisation_line = Adjustment("a", scope, "amortisation", amortisation, (amortisation_cost,))
    sbc_line = Adjustment("b", scope, "sbc", sbc_excluded, (stand_alone_sbc,))
    restructuring_line = Adjustment(
        "c", scope, "restructuring_and_acquisition", restructuring, (embedded_sbc, rest_of_restructuring)
    )
    result = reconcile(
        reported,
        MANAGEMENT,
        (amortisation_line, sbc_line, restructuring_line),
        coverage_complete=True,
        reported_target=target,
    )

    assert result.figure.amount.value == result.reported_target.amount.value == Decimal(14156)
    assert result.figure.amount.kind == EvidenceKind.DERIVED
    assert result.reported_target.amount.kind == EvidenceKind.DISCLOSED
    assert result.baseline is reported
    assert reported.figure.amount.value == Decimal(8331)
    assert result.pretax_effect == Decimal(5825)
    assert result.residual == Decimal(0)
    assert result.gaps == (Gap.TAX_EFFECT_UNAVAILABLE,)
    assert result.tax_effect is result.after_tax_effect is None
    assert sbc_restructuring.sources[0] in result.figure.amount.sources
    assert sbc_excluded.value + sbc_restructuring.value == sbc_total.value

    full_sbc_line = replace(sbc_line, pretax=sbc_total, components=(stand_alone_sbc, embedded_sbc))
    with pytest.raises(ValueError, match="sbc_in_restructuring"):
        reconcile(
            reported,
            MANAGEMENT,
            (amortisation_line, full_sbc_line, restructuring_line),
            coverage_complete=True,
            reported_target=target,
        )


def test_management_and_terminal_representations_are_independent_bridges():
    reported = baseline()
    expense = adjustment("20", tax=disclosed("0"))
    target = Figure(SCOPE, MANAGEMENT, disclosed("120"))
    management = reconcile(reported, MANAGEMENT, (expense,), coverage_complete=True, reported_target=target)
    terminal = normalise(reported, (), complete=True)
    assert management.baseline is terminal.baseline is reported
    assert reported.figure.amount.value == Decimal(100)
    assert management.figure.amount.value == Decimal(120)
    assert terminal.figure.amount.value == Decimal(100)
    assert terminal.adjustments == ()
    assert terminal.gaps == ()


def test_negative_adjustment_and_tax_benefit_are_signed_and_context_independent():
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    line = adjustment("-12.345", scope=scope, tax=disclosed("-2.125"))
    with localcontext() as context:
        context.prec = 2
        result = normalise(baseline("100.000", scope), (line,))

    assert result.pretax_effect == Decimal("-12.345")
    assert result.tax_effect == Decimal("-2.125")
    assert result.after_tax_effect == Decimal("-10.220")
    assert result.figure.amount.value == Decimal("89.780")
    assert result.figure.representation == TERMINAL


def test_overlapping_lines_are_rejected_even_with_different_categories_and_signs():
    first = adjustment("10")
    second = replace(adjustment("-10"), adjustment_id="other", category="litigation")
    with pytest.raises(ValueError, match="overlapping"):
        normalise(baseline(), (first, second))


def test_disjoint_lines_in_the_same_category_reconcile():
    first = adjustment("10")
    second = adjustment("-4", adjustment_id="another-disposal")
    result = normalise(baseline(), (first, second))
    assert result.figure.amount.value == Decimal(106)


def test_duplicate_row_ids_and_component_amount_mismatches_are_rejected():
    first = adjustment("10")
    second = replace(adjustment("-4", adjustment_id="another-disposal"), adjustment_id=first.adjustment_id)
    with pytest.raises(ValueError, match="duplicate adjustment"):
        normalise(baseline(), (first, second))

    mismatched = replace(first, components=adjustment("9").components)
    with pytest.raises(ValueError, match="components do not reconcile"):
        normalise(baseline(), (mismatched,))


@pytest.mark.parametrize("missing_tax", [None, Amount(None, None, explanation="Tax effect unavailable")])
def test_missing_tax_withholds_net_income_but_not_pretax_operating_income(missing_tax):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    result = normalise(baseline(scope=scope), (adjustment("5", scope=scope, tax=missing_tax),))
    assert result.pretax_effect == Decimal(5)
    assert result.figure.amount.value is result.after_tax_effect is result.tax_effect is None
    assert result.gaps == (Gap.TAX_EFFECT_UNAVAILABLE,)

    operating_result = normalise(baseline(), (adjustment("5", tax=missing_tax),))
    assert operating_result.figure.amount.value == Decimal(105)
    assert operating_result.after_tax_effect is None


def test_explicit_zero_and_estimated_tax_are_distinct_from_missing_tax():
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    reported = baseline(scope=scope)
    zero_tax = disclosed("0")
    result = normalise(reported, (adjustment("5", scope=scope, tax=zero_tax),))
    assert result.figure.amount.value == Decimal(105)
    assert result.tax_effect == Decimal(0)
    assert result.gaps == ()

    tax_estimate = Amount(Decimal(1), EvidenceKind.ESTIMATED, zero_tax.sources, "Assume a 20% tax rate.")
    result = normalise(reported, (adjustment("5", scope=scope, tax=tax_estimate),))
    assert result.figure.amount.value == Decimal(104)
    assert result.figure.amount.kind == EvidenceKind.ESTIMATED


def test_disclosed_aggregate_tax_is_applied_once_without_allocating_it_to_lines():
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    reported = baseline(scope=scope)
    lines = (adjustment("10", scope=scope), adjustment("5", scope=scope, adjustment_id="second"))
    total_tax = disclosed("3", "aggregate reconciliation tax row")
    result = normalise(reported, lines, aggregate_tax_effect=total_tax)
    assert result.figure.amount.value == Decimal(112)
    assert result.aggregate_tax_effect is total_tax
    assert result.gaps == ()
    with pytest.raises(ValueError, match="aggregate and per-adjustment"):
        normalise(reported, (replace(lines[0], tax_effect=disclosed("1")), lines[1]), aggregate_tax_effect=total_tax)


@pytest.mark.parametrize(
    "change",
    [
        {"period_start": date(2025, 11, 1)},
        {"period_end": date(2026, 1, 30)},
        {"currency": "INR"},
        {"unit_power": 0},
        {"statement_scope": StatementScope.STANDALONE},
        {"entity_id": "other issuer"},
        {"metric": Metric.PRETAX_INCOME},
    ],
)
def test_adjustment_scope_must_match_reported_financial_identity(change):
    with pytest.raises(ValueError, match="baseline financial scope"):
        normalise(baseline(), (adjustment("5", scope=replace(SCOPE, **change)),))


def test_incomplete_ledger_and_missing_component_hold_value_without_imputing_zero():
    line = adjustment("5")
    incomplete = normalise(baseline(), (line,), complete=False)
    assert incomplete.figure.amount.value is incomplete.pretax_effect is None
    assert incomplete.gaps == (Gap.INCOMPLETE_LEDGER,)

    unknown = Amount(None, None, explanation="No evidence to resolve overlap")
    for components in ((), (Component("undisclosed", unknown),)):
        unresolved = normalise(baseline(), (replace(line, components=components),))
        assert unresolved.figure.amount.value is unresolved.pretax_effect is None
        assert unresolved.gaps == (Gap.COMPONENT_COVERAGE_UNAVAILABLE,)

    missing = normalise(baseline(), (replace(line, pretax=unknown),))
    assert missing.figure.amount.value is None
    assert missing.gaps == (Gap.ADJUSTMENT_UNAVAILABLE,)


def test_management_target_is_independent_and_must_reconcile():
    reported = baseline()
    line = adjustment("5", tax=disclosed("0"))
    target = Figure(SCOPE, MANAGEMENT, disclosed("106"))
    result = reconcile(reported, MANAGEMENT, (line,), coverage_complete=True, reported_target=target)
    assert result.figure.amount.value is None
    assert result.reported_target.amount.value == Decimal(106)
    assert result.residual == Decimal(-1)
    assert result.gaps == (Gap.MANAGEMENT_TARGET_MISMATCH,)

    missing = reconcile(reported, MANAGEMENT, (line,), coverage_complete=True)
    assert missing.figure.amount.value is missing.residual is None
    assert missing.gaps == (Gap.MANAGEMENT_TARGET_UNAVAILABLE,)
    with pytest.raises(ValueError, match="matching disclosed management figure"):
        reconcile(
            reported,
            MANAGEMENT,
            (line,),
            coverage_complete=True,
            reported_target=replace(target, scope=replace(SCOPE, currency="INR")),
        )


def test_indian_derived_ebit_keeps_the_existing_baseline_and_blocks_already_excluded_costs():
    scope = replace(
        SCOPE, accounting_standard=AccountingStandard.IND_AS, currency="INR", metric=Metric.INDIAN_DERIVED_EBIT
    )
    filed = Figure(scope, Representation.REPORTED, disclosed("100"))
    with pytest.raises(ValueError, match="requires derived baseline"):
        ReportedBaseline(filed, frozenset())
    derived = Amount(
        Decimal(100),
        EvidenceKind.DERIVED,
        filed.amount.sources,
        "PBT before exceptional items plus finance costs less other income and associates.",
    )
    indian = ReportedBaseline(replace(filed, amount=derived), frozenset({"exceptional-loss"}))
    with pytest.raises(ValueError, match="already excluded component"):
        normalise(indian, (adjustment("10", scope=scope, adjustment_id="exceptional-loss"),))
    accepted = normalise(indian, (adjustment("5", scope=scope),))
    assert accepted.figure.scope.metric == Metric.INDIAN_DERIVED_EBIT
    assert accepted.figure.amount.value == Decimal(105)
    assert indian.figure.amount is derived


def test_unavailable_reported_value_stays_unavailable():
    reported = baseline()
    missing = Amount(None, None, explanation="Operating income absent from the filing.")
    reported = replace(reported, figure=replace(reported.figure, amount=missing))
    result = normalise(reported, (adjustment("5", tax=disclosed("0")),))
    assert result.figure.amount.value is None
    assert result.pretax_effect == Decimal(5)
    assert result.gaps == (Gap.BASELINE_UNAVAILABLE,)


def test_terminal_bridge_requires_its_own_rationale_methodology_and_reported_baseline():
    with pytest.raises(ValueError, match="economic rationale"):
        normalise(baseline(), (adjustment("5", rationale=""),))
    with pytest.raises(ValueError, match="methodology version"):
        reconcile(baseline(), TERMINAL, (), coverage_complete=True)
    with pytest.raises(ValueError, match="reported representation"):
        ReportedBaseline(replace(baseline().figure, representation=MANAGEMENT), frozenset())


@pytest.mark.parametrize("value", [1.0, Decimal("NaN"), Decimal("Infinity")])
def test_numeric_inputs_require_finite_decimals(value):
    with pytest.raises(ValueError, match="finite Decimal"):
        Amount(value, EvidenceKind.DISCLOSED, (SourceReference(DOCUMENT, "row"),))


@pytest.mark.parametrize("representation", [TERMINAL, MANAGEMENT])
@pytest.mark.parametrize("tax", ["-3", "3"])
def test_nonzero_aggregate_tax_cannot_adjust_an_empty_ledger(representation, tax):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    reported = baseline(scope=scope)
    kwargs = ({"methodology_version": "pilot-1"} if representation == TERMINAL else {
        "reported_target": Figure(scope, MANAGEMENT, disclosed(str(100 - Decimal(tax)))),
    })
    with pytest.raises(ValueError, match="empty ledger"):
        reconcile(reported, representation, (), coverage_complete=True, aggregate_tax_effect=disclosed(tax), **kwargs)


def test_empty_ledger_zero_tax_and_explicit_tax_only_line_are_distinct():
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    reported = baseline(scope=scope)
    empty = normalise(reported, (), aggregate_tax_effect=disclosed("0"))
    assert empty.figure.amount.value == Decimal(100) and empty.gaps == ()
    assert empty.pretax_effect == empty.tax_effect == empty.after_tax_effect == Decimal(0)

    line = replace(adjustment("0", scope=scope, tax=disclosed("-3", "discrete tax benefit reversal"),
                              rationale="Reverse documented discrete tax charge unrelated to pretax earnings"),
                   category="tax_only")
    result = normalise(reported, (line,))
    assert result.pretax_effect == Decimal(0) and result.tax_effect == Decimal(-3)
    assert result.figure.amount.value == Decimal(103) and result.gaps == ()
    assert line.tax_effect.sources[0] in result.figure.amount.sources


def tax_only_bridge(representation, reported, lines, expected="100", **kwargs):
    if representation == MANAGEMENT:
        kwargs["reported_target"] = Figure(reported.figure.scope, MANAGEMENT, disclosed(expected))
    else:
        kwargs["methodology_version"] = "pilot-1"
    return reconcile(reported, representation, lines, coverage_complete=True, **kwargs)


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
@pytest.mark.parametrize("category", ["tax_only", " TAX-ONLY ", "Tax Only", "Tax -__ Only"])
@pytest.mark.parametrize(("tax", "expected"), [("-3", "103"), ("3", "97"), ("0", "100")])
def test_reserved_tax_only_signed_effect_and_canonical_category(representation, category, tax, expected):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    line = replace(adjustment("0", scope=scope, tax=disclosed(tax)), category=category)
    result = tax_only_bridge(representation, baseline(scope=scope), (line,), expected)
    assert result.adjustments[0].category == "tax_only"
    assert result.figure.amount.value == Decimal(expected)
    assert result.pretax_effect == 0 and result.tax_effect == Decimal(tax)
    assert not result.gaps
    assert line.tax_effect.sources[0] in result.figure.amount.sources


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
@pytest.mark.parametrize("case", ["pretax", "offsets", "unknown_plus_nonzero", "unknown_line_nonzero_component"])
def test_tax_only_rejects_individual_pretax_contradictions(representation, case):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    unknown = Amount(None, None, explanation="Not disclosed")
    line = adjustment("5" if case == "pretax" else "0", scope=scope, tax=disclosed("-3"))
    if case == "offsets":
        line = replace(line, components=(Component("p", disclosed("5")), Component("m", disclosed("-5"))))
    elif case == "unknown_plus_nonzero":
        line = replace(line, components=(Component("p", disclosed("5")), Component("unknown", unknown)))
    elif case == "unknown_line_nonzero_component":
        line = replace(line, pretax=unknown, components=(Component("p", disclosed("5")),))
    with pytest.raises(ValueError, match="tax_only"):
        tax_only_bridge(representation, baseline(scope=scope), (replace(line, category="Tax Only"),))


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
@pytest.mark.parametrize("case", ["unknown_pretax", "no_components", "unknown_components", "missing_tax", "aggregate_only"])
def test_tax_only_missing_evidence_holds_completion(representation, case):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    line = replace(adjustment("0", scope=scope, tax=disclosed("-3")), category="tax_only")
    unknown = Amount(None, None, explanation="Not disclosed")
    kwargs = {}
    if case == "unknown_pretax":
        line = replace(line, pretax=unknown)
        gap = Gap.ADJUSTMENT_UNAVAILABLE
    elif case in ("no_components", "unknown_components"):
        line = replace(line, components=() if case == "no_components" else (Component("unknown", unknown),))
        gap = Gap.COMPONENT_COVERAGE_UNAVAILABLE
    else:
        line = replace(line, tax_effect=None)
        gap = Gap.TAX_EFFECT_UNAVAILABLE
        if case == "aggregate_only":
            kwargs["aggregate_tax_effect"] = disclosed("-3")
    result = tax_only_bridge(representation, baseline(scope=scope), (line,), **kwargs)
    assert result.figure.amount.value is result.after_tax_effect is None
    assert gap in result.gaps


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
def test_tax_only_aggregate_requires_complete_line_allocation(representation):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    reported = baseline(scope=scope)
    line = replace(adjustment("0", scope=scope, tax=disclosed("-3")), category="tax_only")
    ordinary = adjustment("12", scope=scope, adjustment_id="ordinary", tax=disclosed("2"))
    aggregate = disclosed("-1", "aggregate tax disclosure")
    for lines in ((replace(line, tax_effect=None), replace(ordinary, tax_effect=None)),
                  (replace(line, tax_effect=None), ordinary), (line, replace(ordinary, tax_effect=None))):
        result = tax_only_bridge(representation, reported, lines, aggregate_tax_effect=aggregate)
        assert result.tax_effect is result.after_tax_effect is result.figure.amount.value is None
        assert Gap.TAX_EFFECT_UNAVAILABLE in result.gaps
    result = tax_only_bridge(representation, reported, (line, ordinary), "113", aggregate_tax_effect=aggregate)
    assert result.figure.amount.value == 113 and result.tax_effect == -1 and not result.gaps
    assert aggregate.sources[0] in result.figure.amount.sources
    with pytest.raises(ValueError, match="reconcile.*aggregate"):
        tax_only_bridge(representation, reported, (line, ordinary), aggregate_tax_effect=disclosed("1"))


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
def test_tax_only_missing_tax_preserves_pretax_operating_result(representation):
    line = replace(adjustment("0"), category="tax_only")
    result = tax_only_bridge(representation, baseline(), (line,), aggregate_tax_effect=disclosed("-3"))
    assert result.figure.amount.value == 100 and result.pretax_effect == 0
    assert result.tax_effect is result.after_tax_effect is None
    assert result.gaps == (Gap.TAX_EFFECT_UNAVAILABLE,)


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
def test_tax_only_estimated_line_tax_preserves_evidence(representation):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    tax = Amount(Decimal(-3), EvidenceKind.ESTIMATED, disclosed("-3").sources, "Documented tax allocation")
    line = replace(adjustment("0", scope=scope, tax=tax), category="tax_only")
    result = tax_only_bridge(representation, baseline(scope=scope), (line,), "103")
    assert result.figure.amount.value == 103 and result.figure.amount.kind == EvidenceKind.ESTIMATED
    assert result.adjustments[0].tax_effect is tax


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
def test_incomplete_tax_only_ledger_holds_when_line_tax_misses_the_aggregate(representation):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    reported = baseline(scope=scope)
    line = replace(adjustment("0", scope=scope, tax=disclosed("-3")), category="tax_only")
    aggregate = disclosed("-1")
    kwargs = (
        {"methodology_version": "pilot-1"}
        if representation == TERMINAL
        else {"reported_target": Figure(scope, MANAGEMENT, disclosed("100"))}
    )
    result = reconcile(
        reported,
        representation,
        (line,),
        coverage_complete=False,
        aggregate_tax_effect=aggregate,
        **kwargs,
    )
    assert result.figure.amount.value is result.pretax_effect is None
    assert result.tax_effect is result.after_tax_effect is result.residual is None
    assert result.gaps == (Gap.INCOMPLETE_LEDGER,)
    assert result.aggregate_tax_effect is aggregate

    with pytest.raises(ValueError, match="reconcile.*aggregate"):
        reconcile(
            reported,
            representation,
            (line,),
            coverage_complete=True,
            aggregate_tax_effect=aggregate,
            **kwargs,
        )


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
def test_later_tax_only_line_is_not_satisfied_by_an_aggregate_tax_alone(representation):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    reported = baseline(scope=scope)
    ordinary = adjustment("12", scope=scope, adjustment_id="ordinary")
    tax_line = replace(adjustment("0", scope=scope, adjustment_id="discrete-tax"), category="tax_only")
    aggregate = disclosed("-1", "aggregate tax disclosure")
    result = tax_only_bridge(representation, reported, (ordinary, tax_line), aggregate_tax_effect=aggregate)
    assert result.pretax_effect == Decimal(12)
    assert result.tax_effect is result.after_tax_effect is result.figure.amount.value is None
    assert result.gaps == (Gap.TAX_EFFECT_UNAVAILABLE,)
    assert result.aggregate_tax_effect is aggregate


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
def test_tax_only_rejects_a_negative_pretax_amount(representation):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    amount = disclosed("-5")
    line = Adjustment(
        "loss",
        scope,
        "disposal",
        amount,
        (Component("loss", amount),),
        disclosed("-3"),
        "Remove the documented disposal loss",
    )
    assert line.pretax.value == line.components[0].pretax.value == Decimal(-5)
    with pytest.raises(ValueError, match="tax_only"):
        tax_only_bridge(representation, baseline(scope=scope), (replace(line, category="tax_only"),))


@pytest.mark.parametrize("representation", [MANAGEMENT, TERMINAL])
def test_tax_only_rejects_its_own_nonzero_pretax_without_components(representation):
    scope = replace(SCOPE, metric=Metric.NET_INCOME)
    line = adjustment("5", scope=scope, tax=disclosed("-3"))
    with pytest.raises(ValueError, match="tax_only"):
        tax_only_bridge(
            representation,
            baseline(scope=scope),
            (replace(line, components=(), category="tax_only"),),
        )
