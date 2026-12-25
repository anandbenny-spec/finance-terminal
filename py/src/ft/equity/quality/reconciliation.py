"""Build independent management and Terminal bridges from an immutable reported baseline."""

from dataclasses import dataclass
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal
from enum import StrEnum

from ft.equity.quality.model import (
    Adjustment,
    Amount,
    EvidenceKind,
    Figure,
    Metric,
    ReportedBaseline,
    Representation,
)


class Gap(StrEnum):
    INCOMPLETE_LEDGER = "incomplete_ledger"
    BASELINE_UNAVAILABLE = "baseline_unavailable"
    ADJUSTMENT_UNAVAILABLE = "adjustment_unavailable"
    COMPONENT_COVERAGE_UNAVAILABLE = "component_coverage_unavailable"
    TAX_EFFECT_UNAVAILABLE = "tax_effect_unavailable"
    MANAGEMENT_TARGET_UNAVAILABLE = "management_target_unavailable"
    MANAGEMENT_TARGET_MISMATCH = "management_target_mismatch"


@dataclass(frozen=True)
class Reconciliation:
    baseline: ReportedBaseline
    adjustments: tuple[Adjustment, ...]
    figure: Figure
    reported_target: Figure | None
    methodology_version: str | None
    aggregate_tax_effect: Amount | None
    gaps: tuple[Gap, ...]
    pretax_effect: Decimal | None = None
    tax_effect: Decimal | None = None
    after_tax_effect: Decimal | None = None
    residual: Decimal | None = None


def _sum_exact(values: tuple[Decimal, ...]) -> Decimal:
    """Reserve all decimal places plus carry digits, independently of the caller's context."""
    if not values:
        return Decimal(0)
    exponent = min(value.as_tuple().exponent for value in values)
    precision = max(value.adjusted() for value in values) - exponent + len(str(len(values))) + 1
    arithmetic = Context(prec=precision, Emax=MAX_EMAX, Emin=MIN_EMIN)
    total = values[0]
    for value in values[1:]:
        total = arithmetic.add(total, value)
    return total


def _known_sum(amounts: tuple[Amount | None, ...]) -> Decimal | None:
    values = tuple(amount.value for amount in amounts if amount is not None and amount.value is not None)
    return _sum_exact(values) if len(values) == len(amounts) else None


def reconcile(
    baseline: ReportedBaseline,
    representation: Representation,
    adjustments: tuple[Adjustment, ...],
    *,
    coverage_complete: bool,
    reported_target: Figure | None = None,
    methodology_version: str | None = None,
    aggregate_tax_effect: Amount | None = None,
) -> Reconciliation:
    """Add signed effects to reported earnings. Positive tax effects increase tax expense.

    Conflicting identities, duplicate coverage and inconsistent component totals are invalid inputs.
    Missing evidence and a nonzero management residual withhold the adjusted figure.
    """
    if not isinstance(coverage_complete, bool):
        raise TypeError("coverage_complete must be True or False")
    if not isinstance(representation, Representation):
        raise TypeError("representation must be a Representation")
    if not isinstance(baseline, ReportedBaseline):
        raise TypeError("baseline must be a ReportedBaseline")
    if reported_target is not None and not isinstance(reported_target, Figure):
        raise TypeError("reported_target must be a Figure")
    if aggregate_tax_effect is not None and not isinstance(aggregate_tax_effect, Amount):
        raise TypeError("aggregate_tax_effect must be an Amount")
    reported = baseline.figure
    adjustments = tuple(adjustments)
    if not all(isinstance(line, Adjustment) for line in adjustments):
        raise TypeError("adjustments must contain Adjustment values")
    if representation == Representation.MANAGEMENT_ADJUSTED:
        if reported_target is not None and (
            reported_target.scope != reported.scope
            or reported_target.representation != representation
            or reported_target.amount.kind not in (None, EvidenceKind.DISCLOSED)
        ):
            raise ValueError("management target must be a matching disclosed management figure")
    elif representation == Representation.TERMINAL_NORMALISED:
        if reported_target is not None or not methodology_version or not methodology_version.strip():
            raise ValueError("Terminal normalisation requires a methodology version and its own bridge")
    else:
        raise ValueError("reconcile requires an adjusted representation")

    if (not adjustments and aggregate_tax_effect is not None
            and aggregate_tax_effect.value is not None and aggregate_tax_effect.value != 0):
        raise ValueError("a nonzero aggregate tax effect cannot apply to an empty ledger")
    tax_only = any(line.category == "tax_only" for line in adjustments)
    line_tax = _known_sum(tuple(line.tax_effect for line in adjustments))
    if aggregate_tax_effect is not None:
        if tax_only:
            # A bridge total cannot establish the tax effect of a specific
            # line. Known line effects are checked against the total only
            # when the ledger is complete. Missing lines need not add up
            # to it; that bridge is held.
            if (coverage_complete
                    and line_tax is not None and aggregate_tax_effect.value is not None
                    and line_tax != aggregate_tax_effect.value):
                raise ValueError("per-adjustment tax effects do not reconcile to the aggregate tax effect")
        elif any(line.tax_effect is not None for line in adjustments):
            raise ValueError("aggregate and per-adjustment tax effects cannot be combined")

    gaps: list[Gap] = []
    if not coverage_complete:
        gaps.append(Gap.INCOMPLETE_LEDGER)
    if reported.amount.value is None:
        gaps.append(Gap.BASELINE_UNAVAILABLE)

    adjustment_ids: set[str] = set()
    component_ids = set(baseline.excluded_component_ids)
    for line in adjustments:
        if line.scope != reported.scope:
            raise ValueError(f"adjustment {line.adjustment_id} does not match baseline financial scope")
        if line.adjustment_id in adjustment_ids:
            raise ValueError(f"duplicate adjustment {line.adjustment_id}")
        adjustment_ids.add(line.adjustment_id)
        if representation == Representation.TERMINAL_NORMALISED and not line.rationale.strip():
            raise ValueError(f"Terminal adjustment {line.adjustment_id} requires an economic rationale")

        for component in line.components:
            if component.component_id in component_ids:
                raise ValueError(f"overlapping or already excluded component {component.component_id}")
            component_ids.add(component.component_id)
        component_total = _known_sum(tuple(component.pretax for component in line.components))
        if line.pretax.value is None:
            gaps.append(Gap.ADJUSTMENT_UNAVAILABLE)
        if not line.components or component_total is None:
            gaps.append(Gap.COMPONENT_COVERAGE_UNAVAILABLE)
        elif line.pretax.value is not None and component_total != line.pretax.value:
            raise ValueError(f"components do not reconcile to adjustment {line.adjustment_id}")

    pretax = tax = after_tax = None
    if coverage_complete and Gap.ADJUSTMENT_UNAVAILABLE not in gaps and Gap.COMPONENT_COVERAGE_UNAVAILABLE not in gaps:
        pretax = _known_sum(tuple(line.pretax for line in adjustments))
        tax = (
            aggregate_tax_effect.value
            if aggregate_tax_effect is not None and not tax_only
            else line_tax
        )
        if pretax is not None and tax is not None:
            after_tax = _sum_exact((pretax, tax.copy_negate()))
        if tax is None:
            gaps.append(Gap.TAX_EFFECT_UNAVAILABLE)

    effect = after_tax if reported.scope.metric == Metric.NET_INCOME else pretax
    value = None
    residual = None
    if reported.amount.value is not None and effect is not None:
        value = _sum_exact((reported.amount.value, effect))
    if representation == Representation.MANAGEMENT_ADJUSTED:
        target = None if reported_target is None else reported_target.amount.value
        if target is None:
            gaps.append(Gap.MANAGEMENT_TARGET_UNAVAILABLE)
            value = None
        elif value is not None:
            residual = _sum_exact((value, target.copy_negate()))
            if residual != 0:
                gaps.append(Gap.MANAGEMENT_TARGET_MISMATCH)
                value = None

    amounts = [reported.amount]
    for line in adjustments:
        amounts.extend((line.pretax, *(component.pretax for component in line.components)))
        if reported.scope.metric == Metric.NET_INCOME and line.tax_effect is not None:
            amounts.append(line.tax_effect)
    if reported.scope.metric == Metric.NET_INCOME and aggregate_tax_effect is not None:
        amounts.append(aggregate_tax_effect)
    if reported_target is not None:
        amounts.append(reported_target.amount)
    sources = tuple(dict.fromkeys(source for amount in amounts for source in amount.sources))
    kind = (
        EvidenceKind.ESTIMATED
        if any(amount.kind == EvidenceKind.ESTIMATED for amount in amounts)
        else EvidenceKind.DERIVED
    )
    gaps = list(dict.fromkeys(gaps))
    explanation = (
        "Reported baseline plus eligible signed adjustments, net of tax for net income."
        if value is not None
        else ", ".join(gap.value for gap in gaps)
    )
    result = Figure(
        reported.scope,
        representation,
        Amount(value, kind if value is not None else None, sources, explanation),
    )
    return Reconciliation(
        baseline,
        adjustments,
        result,
        reported_target,
        methodology_version,
        aggregate_tax_effect,
        tuple(gaps),
        pretax,
        tax,
        after_tax,
        residual,
    )
