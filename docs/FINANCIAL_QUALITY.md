# Financial Quality research pilot

FQ-04 provides a pure Python accounting bridge in `ft.equity.quality`.
Each bridge covers one entity, metric, exact period, accounting standard,
statement scope, reporting currency and unit scale. For example, `USD` with
`unit_power=6` denotes USD millions. Inputs and results use finite `Decimal`
amounts. The bridge performs exact addition and subtraction independently of
the caller's decimal context.

## Reported, company-adjusted and Terminal-normalised

| Representation | Input and result |
| --- | --- |
| Reported | The immutable baseline retains the figure, reporting identity and source. |
| Management-adjusted | The reported baseline plus management's signed adjustment lines. The calculated value is available when the complete bridge ties exactly to an independently recorded disclosed target. The published target and any residual remain available for audit. |
| Terminal-normalised | The reported baseline plus independently selected adjustments with a documented economic rationale for each line and an explicit methodology version for the bridge. |

Evidence classification is separate from the representation. A figure can be
disclosed, derived or estimated. A derived amount records its calculation and
source references. An estimated amount records its assumption and source
references. An unavailable amount carries a reason and uses `None`. These are
research results. This framework makes no assessment of management conduct or
intent.

US filed operating income is a disclosed baseline under US GAAP. The existing
Indian derived EBIT remains a separate metric under its applicable Indian
accounting standard, with its source inputs and derivation retained. Its
current calculation uses profit before tax before exceptional items, adds
finance costs, and subtracts other income and share of associates. The caller
maps costs that the derivation has already excluded into
`ReportedBaseline.excluded_component_ids` before submitting adjustments.

## Documenting adjustments and coverage

Use `reconcile` with a reported baseline, one adjusted representation and an
ordered ledger. Each line has a stable ID, category, signed pretax amount and
component allocations. Each allocation inherits the line's financial scope
and has its own amount, evidence and source locator. Use the same component ID
wherever the same economic item appears, regardless of the table, category or
line identifier. The caller supplies these identities from the source
evidence. The framework cannot discover allocations or match differently
named IDs across disclosures.

An economic component can appear once per bridge. A repeated component or a
component already excluded by the baseline raises an error. Component amounts
must sum exactly to their line amount. Unresolved allocations hold the result.
Set `coverage_complete=True` only when the evidence supports the entire bridge
and the baseline exclusions have been mapped. An empty, complete ledger is an
explicit zero adjustment. Currency, unit, period, issuer, metric, accounting
standard and statement scope must match. Exact comparison preserves a nonzero
residual when source values are rounded or inconsistent.

Positive pretax deltas raise earnings and negative deltas reduce them. A
positive tax effect raises tax expense, so the after-tax effect is the
pretax effect minus the signed tax effect. Supply supported tax effects on
each line or use one explicitly sourced aggregate tax effect for the entire
bridge. Aggregate tax is associated with the documented ledger, not an
independent adjustment. An empty ledger cannot carry a nonzero aggregate
tax effect. The reserved category `tax_only` accepts case, whitespace,
hyphen and underscore variants and stores the canonical spelling. Its
line pretax amount and every component must be explicitly sourced zero.
A known nonzero amount is invalid, even when components offset or other
amounts are unavailable. Missing pretax or component evidence holds the
bridge. A ledger containing a tax-only line requires sourced, signed
per-line tax effects for after-tax completion. A bridge-wide tax amount
may cross-check a complete allocation and is never added a second time.
Terminal normalisation also requires an economic rationale and methodology
version. The ordinary duplicate-component,
scope, coverage and target checks still apply. A missing effect holds the after-tax calculation and any net-income
result that requires it. A pretax operating-income result can still
reconcile. Supply zero explicitly when the evidence supports zero tax.

## Salesforce FY2026 verification

Fiscal year 1 February 2025 through 31 January 2026, consolidated US GAAP,
USD millions. Verified against the original 25 February 2026 Form 8-K
Exhibit 99.1 in the local SEC archive. The original is identified by accession
`0001108524-26-000056` and filename `crm-q4fy26xexhibit991.htm`.
[SEC filing exhibit](https://www.sec.gov/Archives/edgar/data/1108524/000110852426000056/crm-q4fy26xexhibit991.htm)

| FY2026 bridge line | USD millions | Exhibit locator |
| --- | ---: | --- |
| GAAP income from operations | 8,331 | Consolidated Statements of Operations and GAAP to non-GAAP operating-income reconciliation |
| Purchased intangible amortisation | +1,687 | GAAP to non-GAAP operating-income reconciliation |
| Separately excluded SBC | +3,480 | Operating-income reconciliation and note (2) |
| Restructuring and acquisition-related costs | +658 | Operating-income reconciliation |
| Management-adjusted operating income | 14,156 | Non-GAAP income from operations |

Cash-flow SBC is 3,509. Note (3) identifies 29 of SBC included in
restructuring, so the cost is represented by 3,480 of separately excluded SBC
and 29 inside the 658 line. The remaining 629 is the arithmetic remainder
of the combined restructuring and acquisition line. It remains a single
component with its own source trace. Substituting the full 3,509 SBC amount
while retaining the 658 line repeats the 29 component and the framework
rejects that bridge. The filing's aggregate tax adjustment relates to net
income and the operating-income regression uses pretax amounts.
