"""Financial identities and evidence for the offline adjustment framework."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class Representation(StrEnum):
    REPORTED = "reported"
    MANAGEMENT_ADJUSTED = "management_adjusted"
    TERMINAL_NORMALISED = "terminal_normalised"


class EvidenceKind(StrEnum):
    DISCLOSED = "disclosed"
    DERIVED = "derived"
    ESTIMATED = "estimated"


class AccountingStandard(StrEnum):
    US_GAAP = "us_gaap"
    IND_AS = "ind_as"
    INDIAN_GAAP = "indian_gaap"


class StatementScope(StrEnum):
    CONSOLIDATED = "consolidated"
    STANDALONE = "standalone"


class Metric(StrEnum):
    US_FILED_OPERATING_INCOME = "us_filed_operating_income"
    INDIAN_DERIVED_EBIT = "indian_derived_ebit"
    PRETAX_INCOME = "pretax_income"
    NET_INCOME = "net_income"


@dataclass(frozen=True)
class SourceReference:
    """A stable source identifier (e.g. accession or document version) and a precise locator."""

    document: str
    locator: str

    def __post_init__(self) -> None:
        if not isinstance(self.document, str) or not isinstance(self.locator, str):
            raise TypeError("source requires a document and locator")
        if not self.document.strip() or not self.locator.strip():
            raise ValueError("source requires a document and locator")


@dataclass(frozen=True)
class Amount:
    value: Decimal | None
    kind: EvidenceKind | None
    sources: tuple[SourceReference, ...] = ()
    explanation: str = ""

    def __post_init__(self) -> None:
        if isinstance(self.sources, str | bytes):
            raise TypeError("sources must be a collection of SourceReference values")
        object.__setattr__(self, "sources", tuple(self.sources))
        if not all(isinstance(source, SourceReference) for source in self.sources):
            raise TypeError("sources must be a collection of SourceReference values")
        if self.kind is not None and not isinstance(self.kind, EvidenceKind):
            raise TypeError("kind must be an EvidenceKind")
        if not isinstance(self.explanation, str):
            raise TypeError("explanation must be text")
        if self.value is None:
            if self.kind is not None or not self.explanation.strip():
                raise ValueError("an unavailable amount requires a reason and has no evidence kind")
            return
        if not isinstance(self.value, Decimal) or not self.value.is_finite():
            raise ValueError("amount must be a finite Decimal")
        if self.kind is None or not self.sources:
            raise ValueError("an available amount requires an evidence kind and sources")
        if self.kind != EvidenceKind.DISCLOSED and not self.explanation.strip():
            raise ValueError("derived and estimated amounts require a calculation or assumption")


@dataclass(frozen=True)
class FinancialScope:
    """Identity of a monetary metric. unit_power=6 denotes millions of the reporting currency."""

    entity_id: str
    period_start: date
    period_end: date
    accounting_standard: AccountingStandard
    statement_scope: StatementScope
    currency: str
    unit_power: int
    metric: Metric

    def __post_init__(self) -> None:
        if not isinstance(self.entity_id, str) or not self.entity_id.strip():
            raise ValueError("financial scope requires an entity")
        if type(self.period_start) is not date or type(self.period_end) is not date:
            raise ValueError("financial scope period requires plain dates")
        if self.period_start > self.period_end:
            raise ValueError("financial scope requires an ordered period")
        if type(self.unit_power) is not int:
            raise ValueError("unit_power must be an integer")
        if (not isinstance(self.currency, str) or len(self.currency) != 3
                or not self.currency.isascii() or not self.currency.isalpha()):
            raise ValueError("currency must be a three-letter reporting currency code")
        if not self.currency.isupper():
            raise ValueError("currency must be uppercase")
        for field, value, expected in (
            ("metric", self.metric, Metric),
            ("accounting_standard", self.accounting_standard, AccountingStandard),
            ("statement_scope", self.statement_scope, StatementScope),
        ):
            if not isinstance(value, expected):
                raise TypeError(f"{field} must be a {expected.__name__}")
        if self.metric == Metric.US_FILED_OPERATING_INCOME and self.accounting_standard != AccountingStandard.US_GAAP:
            raise ValueError("US filed operating income requires US GAAP")
        if self.metric == Metric.INDIAN_DERIVED_EBIT and self.accounting_standard not in (
            AccountingStandard.IND_AS,
            AccountingStandard.INDIAN_GAAP,
        ):
            raise ValueError("Indian derived EBIT requires an Indian accounting standard")


@dataclass(frozen=True)
class Figure:
    scope: FinancialScope
    representation: Representation
    amount: Amount

    def __post_init__(self) -> None:
        if not isinstance(self.scope, FinancialScope):
            raise TypeError("scope must be a FinancialScope")
        if not isinstance(self.representation, Representation):
            raise TypeError("representation must be a Representation")
        if not isinstance(self.amount, Amount):
            raise TypeError("amount must be an Amount")


@dataclass(frozen=True)
class ReportedBaseline:
    figure: Figure
    # Map components already removed by the baseline derivation before constructing a bridge.
    excluded_component_ids: frozenset[str]

    def __post_init__(self) -> None:
        if not isinstance(self.figure, Figure):
            raise TypeError("figure must be a Figure")
        if isinstance(self.excluded_component_ids, str | bytes):
            raise TypeError("baseline exclusions must be a collection of component IDs, not a single string")
        object.__setattr__(self, "excluded_component_ids", frozenset(self.excluded_component_ids))
        if any(not isinstance(key, str) or not key or key != key.strip() for key in self.excluded_component_ids):
            raise ValueError("baseline exclusions require nonblank component IDs without surrounding whitespace")
        if self.figure.representation != Representation.REPORTED:
            raise ValueError("a bridge must start from the reported representation")
        if self.figure.amount.value is None:
            return
        expected_kind = {
            Metric.US_FILED_OPERATING_INCOME: EvidenceKind.DISCLOSED,
            Metric.INDIAN_DERIVED_EBIT: EvidenceKind.DERIVED,
        }.get(self.figure.scope.metric)
        if expected_kind is not None and self.figure.amount.kind != expected_kind:
            raise ValueError(f"{self.figure.scope.metric} requires {expected_kind} baseline evidence")
        if self.figure.amount.kind == EvidenceKind.ESTIMATED:
            raise ValueError("a reported baseline cannot be estimated")


@dataclass(frozen=True)
class Component:
    """One source-backed economic effect, with an ID shared across every line covering it."""

    component_id: str
    pretax: Amount

    def __post_init__(self) -> None:
        if not isinstance(self.pretax, Amount):
            raise TypeError("pretax must be an Amount")
        if (
            not isinstance(self.component_id, str)
            or not self.component_id
            or self.component_id != self.component_id.strip()
        ):
            raise ValueError("component ID must be nonblank and have no surrounding whitespace")


@dataclass(frozen=True)
class Adjustment:
    adjustment_id: str
    scope: FinancialScope
    category: str
    pretax: Amount
    components: tuple[Component, ...]
    tax_effect: Amount | None = None
    rationale: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.scope, FinancialScope):
            raise TypeError("scope must be a FinancialScope")
        if not isinstance(self.pretax, Amount):
            raise TypeError("pretax must be an Amount")
        if self.tax_effect is not None and not isinstance(self.tax_effect, Amount):
            raise TypeError("tax_effect must be an Amount")
        object.__setattr__(self, "components", tuple(self.components))
        if not all(isinstance(component, Component) for component in self.components):
            raise TypeError("components must contain Component values")
        if not self.adjustment_id.strip() or not self.category.strip():
            raise ValueError("adjustment ID and category are required")
        if re.sub(r"[\s_-]+", "_", self.category.strip().casefold()) == "tax_only":
            object.__setattr__(self, "category", "tax_only")
            amounts = (self.pretax, *(component.pretax for component in self.components))
            if any(amount.value is not None and amount.value != 0 for amount in amounts):
                raise ValueError("tax_only adjustments require zero pretax effect for the line and each component")
