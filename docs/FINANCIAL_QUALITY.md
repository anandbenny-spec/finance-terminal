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

## Supplemental SEC fiscal periods and evidence (FQ-03)

The filing's Company Facts `fp` (filing fiscal period) is not a duration
label for individual facts: quarterly filings may include trailing six,
nine or twelve months. For regular quarterly reports, an unambiguous `fp`
identifies the expected fiscal duration, unless a preceding, already
accepted report establishes a fiscal boundary rooted in an observed annual
period or transition end. Only that verified calendar can correct a
mislabeled filing; a filing-period label alone is provisional. Within the known fiscal year,
a gap of one or more quarters can be bridged when the report end is within
the corresponding 80–100 days per quarter and the form matches the expected
ordinal. The selected cumulative start must still be observed exactly.
An intervening report with incompatible durations or later acceptance
does not erase previously available verified evidence. A missing annual
boundary cannot establish the next fiscal start. A conflict between the
known calendar and filing form, or a quarterly filing beyond the known
fiscal year, suppresses the cumulative classification. A uniquely supported
standalone quarter remains available without advancing that contradicted
calendar or providing a subtraction input. A transition establishes
the next fiscal start at its report end plus one day, only for filings
accepted strictly after it. Prior calendar evidence cannot cross that
transition, and the original periods of earlier-accepted filings remain
stable. A cumulative fact still needs an exact observed start. When an
adjacent boundary is unavailable, only an observed standalone quarter or an
eligible preceding cumulative period
can identify the quarter start. Competing starts without a fiscal anchor, and unknown quarterly
ordinals without an anchor, produce no selected primary period. A verified
quarter-only presentation preserves the fiscal boundary for subsequent filings
but does not establish a cumulative value or provide a subtraction input.

A filing is normally treated as available from its SEC acceptance time.
SEC sometimes reposts a filing under a new accession, with the original filing
date but a much later acceptance time. The end of the filing date (New York
time) becomes the availability time for ordering, fiscal boundaries and
historical cutoffs only when both signs of a repost are present: the
accession's own year is later than the filing-date year, and the New York
acceptance date is more than 30 days after the filing date. A late acceptance
alone keeps acceptance, because SEC can also move a filing date back after
technical trouble, and such a filing was not public before it was accepted. A
repost numbered in the same year as its filing date is therefore treated as
late. Each source keeps both `accepted`, SEC's own timestamp, and `available`.
For a repost this trusts SEC's filing date: the reader cannot prove that it
repeats the original's figures. A periodic accession present in Company Facts
but absent from Submissions is not used, and is listed in
`IssuerFacts.unlisted_filings`. Facts of every taxonomy name such accessions,
cover-page (`dei`) facts included; its latest period end comes only from facts
dated at a period end, so an accession with cover-page facts alone is listed
without one. A periodic report that Submissions lists with a blank report date
is not missing, so `unlisted_filings` leaves it out; its facts stay unused,
because it has no verified report end. Like the shared Company Facts parser,
the check skips a fact without a filing date, since it cannot tell whether
the filing is in the loaded range; a fact without a period end still names
its accession.
Salesforce's year to January 2021 has both: `0001108524-22-000008` is the
repost and `0001108524-21-000014` the unlisted original.

A share denominator with conflicting or incompatible-unit same-period EPS
or earnings numerator candidates is held even if the count is large, in
both original and amendment-aware views. A unique specific EPS
numerator still takes precedence over consolidated net income, which can
measure different earnings. Neither a bulk tag nor a scale tie proves
statement scope; the existing accession-specific scope checks remain.
Zero and near-zero EPS must still satisfy the earnings reconciliation
when an exact-period numerator is available, but cannot establish the
scale of a suspiciously small share count.

The original view does not use amendments. In the as-of view, a changed
exact-period EPS or relevant earnings numerator without a replacement
denominator holds the stale count; identical repeated evidence does not.
A replacement denominator is checked using the latest exact-period EPS
and relevant numerator available at that denominator's acceptance, including
facts inherited from earlier partial amendments and the original filing.
Conflicting or incompatible-unit inherited dependencies hold the replacement.
The existing scale and rounding safeguards still apply. An amendment with
only the consolidated net income does not invalidate a
denominator supported by a specific EPS numerator. A direct
quarter and cumulative fact from different filing vintages are not treated
as a compatible quarter; retain the sources and hold the quarter. An
additive quarter derived by subtraction also holds if the selected
preceding cumulative fact has since been superseded. The historical
as-of cutoff can still establish the original reviewed source pair. These
are conservative holds, not an assertion that the underlying figures
are necessarily wrong.

Distinct submission accessions for the same CIK, report end and base form
accepted at the same timestamp cannot establish a filing order, including
submissions without usable Company Facts. A selected observation
view raises an explicit error identifying both accessions before emitting
rows, even when their reported values agree, because accession-specific
scope review and provenance may differ. The original view excludes amendments
and historical cutoffs exclude filings accepted after the cutoff. Candidate
facts remain accessible independently. Simultaneous reports for different
periods retain their separate identities.

A repost shares its availability time, the end of its filing date, with
every other repost from that date, but its original was filed at an unknown
time on that date (SEC dates an after-hours filing to the next business day).
So when a repost is involved, the filing order comes from the filing dates and
the form, not from the repost's acceptance. Within one filing date an amendment follows the
report it amends: a reposted 10-K/A supersedes a reposted 10-K from the same
filing date in the as-of view, whichever repost SEC accepted first. An
amendment filed on a reposted report's filing date, or later, supersedes the
repost too, even when SEC accepted it before the end of that date (during the
day, or after hours the evening before); before the repost is available there
is no report for it to amend, so the period has no row. An amendment with an
earlier filing date supersedes the repost only if SEC accepted it after the
repost became available. A listed report and a repost of the same form and filing date are taken as the
original and its copy, and the listed one stays selected. Any other pair of
the same base form and kind (two reports or two amendments) from one filing
date, with at least one repost, has no verified order, and neither has a pair
whose filing dates and availability times point in opposite orders. Both
raise an explicit error like simultaneous submissions.
