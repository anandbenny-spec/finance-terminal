"""Read supplemental US financial facts from local SEC bulk ZIPs.

Use load_sec_archive() to open the pair once for the requested issuers. Each
issuer provides an original-filing or amendment-aware view, and the later
comparative facts as separately sourced candidates. Filing presentation checks
are versioned in quality_us_tags.yaml. The bulk ZIPs do not encode statement
locations or supply the class dimensions needed for some EPS denominators.
"""

import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal, localcontext
from functools import cached_property
from pathlib import Path
from typing import Literal
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import yaml

from ft.equity import edgar
from ft.equity.quality.model import Amount, EvidenceKind, SourceReference
from ft.equity.us_universe import UsCompany, load_us_config

TAGS_FILE = edgar.TAGS_FILE.with_name("quality_us_tags.yaml")
ONE_DAY = timedelta(days=1)
REPOST_GAP = timedelta(days=30)
NEW_YORK = ZoneInfo("America/New_York")
QUARTERS = {"Q": 1, "6M": 2, "9M": 3, "FY": 4}
QUARTER_DURATIONS = {"Q1": "Q", "Q2": "6M", "Q3": "9M"}
PeriodKind = Literal["quarter", "half_year", "nine_months", "year", "transition"]
View = Literal["original", "as_of"]
Status = Literal["filed", "derived", "held", "missing"]
Presentation = Literal["primary", "quarter"]
SHARE_CHECKS = {
    "basic_weighted_average_shares": (
        "EarningsPerShareBasic", "NetIncomeLossAvailableToCommonStockholdersBasic",
    ),
    "diluted_weighted_average_shares": (
        "EarningsPerShareDiluted", "NetIncomeLossAvailableToCommonStockholdersDiluted",
    ),
}
# Pilot roster is large-cap. Small counts need a positive exact-period tie,
# even when the archive labels them as shares.
SMALL_DENOMINATOR = Decimal(1_000_000)


@dataclass(frozen=True)
class UnlistedFiling:
    """A periodic Company Facts accession that Submissions does not list, so its facts are not used."""

    cik: int
    accession: str
    form: str
    filed: date
    # None when no fact dates a period end: cover-page (dei) facts carry the cover's date.
    latest_period_end: date | None


@dataclass(frozen=True)
class FactSource:
    cik: int
    accession: str
    form: str
    # SEC's own timestamp. For a repost it is much later than the filing date;
    # `available` is the instant used for ordering and cutoffs.
    accepted: datetime
    available: datetime
    primary_document: str
    tag: str
    unit: str
    start: date
    end: date
    value: Decimal
    filing_locator: str = ""

    @property
    def reference(self) -> SourceReference:
        location = f"{self.primary_document}, us-gaap:{self.tag}, {self.unit}, {self.start} through {self.end}"
        if self.filing_locator:
            location = f"{location}, {self.filing_locator}"
        return SourceReference(self.accession, location)


@dataclass(frozen=True)
class Observation:
    ticker: str
    concept: str
    start: date
    end: date
    period_kind: PeriodKind
    unit: str
    basis: str
    scope: str
    period_accession: str
    amount: Amount
    sources: tuple[FactSource, ...] = ()
    status: Status = "missing"


@dataclass(frozen=True)
class _Selection:
    status: Status
    explanation: str = ""
    sources: tuple[FactSource, ...] = ()


@dataclass(frozen=True)
class _Review:
    start: date
    end: date
    locator: str
    tag: str | None = None
    prior_accession: str | None = None
    prior_end: date | None = None


@dataclass(frozen=True)
class _Rule:
    tags: tuple[str, ...]
    basis: str
    scope: str
    unit: str = edgar.MONEY
    verify: bool = False
    additive: bool = False
    reason: str = ""
    derivation_hold: str = ""
    alternatives: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Submission:
    cik: int
    accession: str
    form: str
    accepted: datetime
    available: datetime
    report_end: date
    document: str
    filed: date

    @property
    def amendment(self) -> bool:
        return self.form.endswith("/A")

    @property
    def repost(self) -> bool:
        return self.available != self.accepted


def _after(a: _Submission, b: _Submission) -> bool:
    """Whether SEC's dates show that a was filed after b."""
    if not (a.repost or b.repost):
        return a.available > b.available
    # A repost's original was filed at an unknown time on its filing date, and
    # SEC dates an after-hours filing to the next business day.
    return a.filed > b.filed or (not a.repost and a.available > b.available)


def _unordered(a: _Submission, b: _Submission) -> bool:
    """Whether two submissions for one CIK, report end and base form have no verified filing order."""
    if not (a.repost or b.repost):
        return a.available == b.available
    if a.amendment != b.amendment:
        # An amendment follows the report it amends (_follows).
        return False
    later, earlier = _after(a, b), _after(b, a)
    if not later and not earlier:
        # One filing date. A listed report and a repost of the same form are
        # the original and its copy; any other pair could be in either order.
        return a.amendment or (a.repost and b.repost)
    # The reader orders by availability, so the dates must agree with it.
    return later == earlier or later != (a.available > b.available)


def _follows(amendment: _Submission, base: _Submission) -> bool:
    """Whether an amendment counts as filed after the report it amends."""
    if amendment.available > base.available:
        return True
    # A repost counts from the end of its filing date. An amendment filed that
    # day still follows the report it amends, unless the dates show otherwise.
    return (amendment.repost or base.repost) and not _after(base, amendment)


@dataclass(frozen=True)
class _Report:
    meta: _Submission
    facts: edgar.Filing | None
    fiscal_periods: frozenset[str] = frozenset()

    @cached_property
    def fiscal_duration(self) -> str | None:
        # Company Facts fp describes the filing, not each fact's duration.
        # A Q1 filing can contain trailing six-, nine- or twelve-month facts.
        if self.meta.form == "10-K":
            return "FY"
        if self.meta.form == "10-Q" and len(self.fiscal_periods) == 1:
            return QUARTER_DURATIONS.get(next(iter(self.fiscal_periods)))
        return None

    @cached_property
    def start_candidates(self) -> dict[str, set[date]]:
        if self.facts is None:
            return {}
        candidates: dict[str, set[date]] = {}
        for fact in self.facts.durations():
            if fact.end == self.meta.report_end and fact.unit in {edgar.MONEY, edgar.PER_SHARE, edgar.SHARES}:
                candidates.setdefault(fact.kind, set()).add(fact.start)
        return candidates

    @cached_property
    def starts(self) -> dict[str, date]:
        # Do not vote a competing start into existence. A known fiscal
        # boundary can resolve an ambiguity; otherwise leave it unresolved.
        return {kind: next(iter(starts)) for kind, starts in self.start_candidates.items() if len(starts) == 1}

    def values(self, tag: str, unit: str, start: date, end: date) -> set[Decimal]:
        return self.facts.get(tag, unit, start, end) if self.facts else set()

    def sources(self, tag: str, unit: str, start: date, end: date, locator: str = "") -> tuple[FactSource, ...]:
        m = self.meta
        return tuple(
            FactSource(m.cik, m.accession, m.form, m.accepted, m.available, m.document,
                       tag, unit, start, end, value, locator)
            for value in sorted(v for v in self.values(tag, unit, start, end) if v.is_finite())
        )

    def other_unit_sources(self, tags: tuple[str, ...], unit: str, start: date, end: date) -> tuple[FactSource, ...]:
        return tuple(
            source for tag, reported_unit, s, e in self.facts.facts
            if tag in tags and reported_unit != unit and (s, e) == (start, end)
            for source in self.sources(tag, reported_unit, start, end)
        ) if self.facts else ()


@dataclass(frozen=True)
class _Period:
    report: _Report
    start: date
    kind: PeriodKind
    quarter_start: date | None
    ordinal: int | None
    prior: "_Period | None" = None

    @property
    def end(self) -> date:
        return self.report.meta.report_end


@dataclass(frozen=True)
class _Boundary:
    # Keep fiscal-calendar evidence separate from the existence of a
    # cumulative observation. Quarter-only reports can advance this calendar.
    report: _Report
    fiscal_start: date
    ordinal: int

    @property
    def end(self) -> date:
        return self.report.meta.report_end


type _Amendments = dict[tuple[int, date, str], list[_Report]]


def _periods(reports: Iterable[_Report]) -> Iterator[_Period]:
    # The most recent same-fiscal-start report is the only possible subtraction input.
    preceding: dict[tuple[int, date, int], _Period] = {}
    boundaries: dict[int, list[_Boundary]] = {}
    transitions: dict[int, list[_Boundary]] = {}
    durations = {ordinal: duration for duration, ordinal in QUARTERS.items()}
    for report in reports:
        form = report.meta.form
        starts = report.starts
        if form in {"10-KT", "10-QT"}:
            # The report end establishes the next fiscal start even when
            # the transition duration itself is ambiguous or absent.
            transitions.setdefault(report.meta.cik, []).append(
                _Boundary(report, report.meta.report_end + ONE_DAY, 4)
            )
            # Transition periods may have irregular durations. Use the dominant observed exact start.
            dominant = Counter(
                key[2] for key in report.facts.facts if key[2] is not None and key[3] == report.meta.report_end
            ) if report.facts else Counter()
            ranked = dominant.most_common(2)
            if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
                yield _Period(report, ranked[0][0], "transition", None, None)
            continue
        duration = report.fiscal_duration
        transition = next((b for b in reversed(transitions.get(report.meta.cik, []))
                           if b.report.meta.available < report.meta.available), None)
        previous = next((b for b in reversed(boundaries.get(report.meta.cik, []))
                         if b.report.meta.available < report.meta.available
                         and (transition is None or b.fiscal_start > transition.end)), transition)
        anchor = None
        steps = None
        if previous:
            elapsed = (report.meta.report_end - previous.end).days
            # Bridge gaps only within a fiscal year whose start is known.
            # A missing annual boundary cannot establish the next fiscal start.
            remaining = 4 - previous.ordinal % 4
            steps = next((n for n in range(1, remaining + 1) if 80 * n <= elapsed <= 100 * n), None)
        if steps is not None:
            next_ordinal = previous.ordinal % 4 + steps
            expected_form = "10-K" if next_ordinal == 4 else "10-Q"
            if form == expected_form:
                # Only a calendar rooted in an annual or transition boundary may
                # override fp. A quarterly label alone is provisional and
                # must not turn later trailing facts into fiscal YTD facts.
                duration = durations[next_ordinal]
                anchor = previous.end + ONE_DAY if previous.ordinal == 4 else previous.fiscal_start
        # A known calendar bars a conflicting form or a cumulative quarter
        # beyond its established fiscal year. An independently observed annual
        # after a gap can re-establish a boundary if it does not overlap.
        if previous is not None and anchor is None and (
            steps is not None or form == "10-Q"
            or starts.get("FY") is None or starts["FY"] <= previous.end
        ):
            quarter = previous.end + ONE_DAY if steps == 1 else starts.get("Q")
            if quarter in report.start_candidates.get("Q", ()) and quarter > previous.end:
                yield _Period(report, quarter, "quarter", quarter, None)
            continue
        if duration is None:
            # No unambiguous filing-period metadata: do not infer an ordinal
            # from a trailing duration. There is no safe primary period.
            continue
        start = anchor if anchor in report.start_candidates.get(duration, ()) else (
            starts.get(duration) if anchor is None else None
        )
        if transition is not None and start is not None and start <= transition.end:
            start = None
        if start is None:
            if duration in ("6M", "9M"):
                quarter = previous.end + ONE_DAY if anchor is not None and steps == 1 else starts.get("Q")
                if (quarter in report.start_candidates.get("Q", ())
                        and (transition is None or quarter > transition.end)):
                    # A quarter-only presentation is not evidence of a YTD value.
                    yield _Period(report, quarter, "quarter", quarter, None)
                    if anchor is not None:
                        boundaries.setdefault(report.meta.cik, []).append(_Boundary(report, anchor, QUARTERS[duration]))
            continue
        ordinal = QUARTERS[duration]
        prior = preceding.get((report.meta.cik, start, ordinal - 1))
        if prior and prior.report.meta.available >= report.meta.available:
            prior = None
        if ordinal == 1:
            quarter_start = start
        elif anchor is not None and steps == 1:
            quarter_start = previous.end + ONE_DAY
        else:
            quarter_start = prior.end + ONE_DAY if prior else starts.get("Q")
        if quarter_start is not None and (
            not 80 <= (report.meta.report_end - quarter_start).days + 1 <= 100
            or (transition is not None and quarter_start <= transition.end)
        ):
            quarter_start = None
        p = _Period(report, start, edgar.YTD_KIND[duration], quarter_start, ordinal, prior)
        preceding[report.meta.cik, start, ordinal] = p
        if ordinal == 4 or anchor is not None:
            boundaries.setdefault(report.meta.cik, []).append(_Boundary(report, start, ordinal))
        yield p


@dataclass(frozen=True)
class IssuerFacts:
    """Selected observations and original source candidates for one configured issuer."""

    ticker: str
    since: date
    _reports: tuple[_Report, ...]
    _rules: dict[str, _Rule]
    _reviewed: dict[str, dict[str, dict[str, _Review]]]
    _ciks: tuple[int, ...]
    # Reported, not repaired: without a Submissions entry there is no verified
    # report end, document or acceptance time for these filings.
    unlisted_filings: tuple[UnlistedFiling, ...] = ()

    @cached_property
    def _by_accession(self) -> dict[str, _Report]:
        return {report.meta.accession: report for report in self._reports}

    def _review(
        self, accession: str, concept: str, presentation: Presentation, start: date, end: date,
    ) -> _Review | None:
        review = self._reviewed.get(accession, {}).get(concept, {}).get(presentation)
        return review if review and (review.start, review.end) == (start, end) else None

    def observations(self, *, view: View = "original", as_of: datetime | None = None) -> Iterator[Observation]:
        """Yield each fiscal YTD/FY observation, then its distinct standalone quarter.

        Q1 is emitted once. An as-of view applies matching amendment facts on a
        concept-by-concept basis. Later comparative facts remain accessible via
        comparatives() because the bulk data cannot establish why they changed.
        """
        reports = self._available(as_of)
        if view not in ("original", "as_of"):
            raise ValueError(f"unknown SEC view: {view}")
        amendments: _Amendments = {}
        originals: dict[tuple[date, str], _Report] = {}
        seen: dict[tuple[int, date, str], list[_Submission]] = {}
        for report in sorted(reports, key=lambda r: (r.meta.available, r.meta.accession)):
            m = report.meta
            if view == "as_of" or not m.amendment:
                group = seen.setdefault((m.cik, m.report_end, m.form.removesuffix("/A")), [])
                for other in group:
                    if _unordered(other, m):
                        kind = "Reposted" if other.repost or m.repost else "Simultaneous"
                        raise ValueError(f"{kind} SEC filings have no verified order: {other.accession}, {m.accession}.")
                group.append(m)
            # Submission-only identities participate in collision detection,
            # but ordinary metadata alone is not a period or amendment fact.
            if report.facts is None and m.form not in {"10-KT", "10-QT"}:
                continue
            if m.amendment:
                if view == "as_of":
                    amendments.setdefault((m.cik, m.report_end, m.form.removesuffix("/A")), []).append(report)
            else:
                key = (m.report_end, m.form)
                existing = originals.get(key)
                if existing is None or self._ciks.index(m.cik) > self._ciks.index(existing.meta.cik):
                    originals[key] = report
        for period in _periods(sorted(originals.values(), key=lambda report: report.meta.report_end)):
            if period.end < self.since:
                continue
            for concept, rule in self._rules.items():
                primary = self._select(period, concept, rule, "primary", amendments)
                yield primary
                if period.ordinal in (2, 3, 4) and period.quarter_start:
                    direct = self._select(period, concept, rule, "quarter", amendments)
                    yield self._quarter(period, rule, primary, direct, amendments)

    def comparatives(self, *, as_of: datetime | None = None) -> Iterator[FactSource]:
        """Yield tagged prior-period facts from later accessions, without assuming a restatement."""
        yield from self._revision_facts(as_of, amendments=False)

    def amendment_candidates(self, *, as_of: datetime | None = None) -> Iterator[FactSource]:
        """Yield own-period amendment facts, including candidates held by scope or unit checks."""
        yield from self._revision_facts(as_of, amendments=True)

    def _revision_facts(self, as_of: datetime | None, *, amendments: bool) -> Iterator[FactSource]:
        relevant = {tag for rule in self._rules.values() for tag in (*rule.tags, *rule.alternatives)}
        for report in self._available(as_of):
            if report.facts is None or (amendments and not report.meta.amendment):
                continue
            for tag, unit, start, end in sorted(k for k in report.facts.facts if k[2] is not None):
                own_period = end == report.meta.report_end
                if tag in relevant and self.since <= end <= report.meta.report_end and own_period == amendments:
                    yield from report.sources(tag, unit, start, end)

    def _available(self, as_of: datetime | None) -> tuple[_Report, ...]:
        if as_of is None:
            return self._reports
        if as_of.utcoffset() is None:
            raise ValueError("as_of must be a timezone-aware datetime")
        return tuple(r for r in self._reports if r.meta.available <= as_of)

    def _select(
        self, period: _Period, concept: str, rule: _Rule, presentation: Presentation,
        amendments: _Amendments, *, cutoff: datetime | None = None,
    ) -> Observation:
        m = period.report.meta
        start = period.start if presentation == "primary" else period.quarter_start
        kind = period.kind if presentation == "primary" else "quarter"
        latest = amendments.get((m.cik, m.report_end, m.form), ())
        reports = [period.report, *(r for r in latest if _follows(r.meta, m)
                                    and (cutoff is None or r.meta.available <= cutoff))]
        current = None
        skipped: list[_Report] = []
        for report in reversed(reports):
            if cutoff is not None and report.meta.available > cutoff:
                continue
            reviewed_presentation = presentation
            if (period.kind == "quarter" and period.ordinal is None
                    and self._review(report.meta.accession, concept, "quarter", start, period.end)):
                reviewed_presentation = "quarter"
            item = self._inspect(report, concept, rule, start, period.end, reviewed_presentation)
            if item is not None:
                current = item
                if concept in SHARE_CHECKS and item.status == "filed":
                    earlier = reports[:reports.index(report) + 1]
                    current = _check_share_vintage(earlier, skipped, concept, item.sources[0]) or item
                break
            skipped.append(report)
        selected = current or (
            _Selection("held", rule.reason) if rule.reason else _Selection("missing", "No exact-period fact was filed.")
        )
        value = selected.sources[0].value if selected.status == "filed" else None
        amount = Amount(value, EvidenceKind.DISCLOSED if selected.status == "filed" else None,
                        tuple(source.reference for source in selected.sources), selected.explanation)
        return Observation(self.ticker, concept, start, period.end, kind, rule.unit, rule.basis, rule.scope,
                           m.accession, amount, selected.sources, selected.status)

    def _inspect(
        self, report: _Report, concept: str, rule: _Rule, start: date, end: date, presentation: Presentation,
    ) -> _Selection | None:
        review = self._review(report.meta.accession, concept, presentation, start, end)
        tags = (review.tag,) if review and review.tag else rule.tags
        available = tuple(
            s for tag in tags for s in report.sources(tag, rule.unit, start, end, review.locator if review else "")
        )
        relevant = (*rule.tags, *rule.alternatives)
        if not available:
            alternatives = tuple(
                s for tag in relevant if tag not in tags for s in report.sources(tag, rule.unit, start, end)
            )
            if alternatives:
                return _Selection("held", rule.reason or "Alternate tag requires a qualified source rule.", alternatives)
            wrong_unit = report.other_unit_sources(relevant, rule.unit, start, end)
            if wrong_unit:
                return _Selection("held", f"Expected unit {rule.unit}.", wrong_unit)
            return None
        if rule.reason:
            return _Selection("held", rule.reason, available)
        if len({s.value for s in available}) > 1:
            return _Selection("held", "Conflicting values within this accession and exact period.", available)
        if rule.verify and review is None:
            return _Selection(
                "held", "The statement or expense scope has not been verified for this accession and period.", available,
            )
        return _Selection("filed", sources=available[:1])

    def _quarter(
        self, period: _Period, rule: _Rule, primary: Observation, direct: Observation, amendments: _Amendments,
    ) -> Observation:
        if direct.sources and primary.sources and direct.sources[0].accession != primary.sources[0].accession:
            # An amendment may change only one presentation. A stale quarter
            # cannot be treated as consistent with a separately revised YTD.
            return _held(direct, "Quarter and cumulative facts belong to different filing vintages.",
                         direct.sources + primary.sources)
        if direct.status != "missing" or not rule.additive:
            return direct
        if primary.status == "held":
            return _held(direct, primary.amount.explanation, primary.sources)
        if primary.status != "filed":
            return direct
        if rule.derivation_hold:
            return _held(direct, rule.derivation_hold, primary.sources)
        if not period.prior or period.prior.end + ONE_DAY != period.quarter_start:
            return direct
        current = primary.sources[0]
        prior = self._select(period.prior, direct.concept, rule, "primary", amendments, cutoff=current.available)
        if prior.status != "filed":
            return _held(direct, "Preceding cumulative fact is unavailable or its scope is unverified.", (
                primary.sources + prior.sources
            ))
        previous = prior.sources[0]
        sources = (current, previous)
        latest_prior = self._select(period.prior, direct.concept, rule, "primary", amendments)
        if latest_prior.sources != prior.sources or latest_prior.status != prior.status:
            return _held(direct, "Preceding cumulative fact has a later incompatible filing vintage.",
                         sources + latest_prior.sources)
        if (current.tag, current.cik, current.unit, current.start) != (
            previous.tag, previous.cik, previous.unit, previous.start,
        ):
            return _held(direct, "Cumulative inputs have different tags, fiscal starts, source CIKs or units.", sources)
        if previous.available >= current.available:
            return _held(direct, "Preceding cumulative fact was not available before the current filing.", sources)
        current_report = self._by_accession[current.accession]
        comparisons = current_report.sources(previous.tag, previous.unit, previous.start, previous.end)
        other_units = current_report.other_unit_sources((previous.tag,), previous.unit, previous.start, previous.end)
        if other_units or any(comparison.value != previous.value for comparison in comparisons):
            return _held(direct, "Current filing has a conflicting preceding-period fact.", sources + comparisons
                         + other_units)
        review = self._review(current.accession, direct.concept, "primary", current.start, current.end)
        if review is None or (review.prior_accession, review.prior_end) != (previous.accession, previous.end):
            return _held(direct, "The cumulative source pair has no exact-period comparability review.", sources)
        value = _difference(current.value, previous.value)
        if value < 0 and direct.concept != "net_business_acquisition_payments":
            return _held(direct, "Negative cumulative difference requires review of the filing scope or revision.",
                         sources)
        return replace(direct, status="derived", sources=sources, amount=Amount(
            value, EvidenceKind.DERIVED, tuple(s.reference for s in sources),
            f"{current.accession} cumulative through {current.end} less {previous.accession} "
            f"cumulative through {previous.end}.",
        ))


def _check_share_vintage(
    earlier: list[_Report], newer: list[_Report], concept: str, shares: FactSource,
) -> _Selection | None:
    """Reconcile the denominator against the latest exact-period evidence available at its vintage."""
    eps_tag, numerator_tag = SHARE_CHECKS[concept]
    start, end = shares.start, shares.end

    def dependency(tag: str, unit: str) -> tuple[FactSource, ...]:
        for report in reversed(earlier):
            candidates = report.sources(tag, unit, start, end) + report.other_unit_sources(
                (tag,), unit, start, end
            )
            if candidates:
                return candidates
        return ()

    eps = dependency(eps_tag, edgar.PER_SHARE)
    numerator = dependency(numerator_tag, edgar.MONEY)
    earnings = numerator or dependency("NetIncomeLoss", edgar.MONEY)
    dependencies = [(eps_tag, edgar.PER_SHARE, eps), (numerator_tag, edgar.MONEY, numerator)]
    if not numerator:
        dependencies.append(("NetIncomeLoss", edgar.MONEY, earnings))
    if any(s.unit != unit for _, unit, candidates in dependencies for s in candidates):
        return _Selection("held", "EPS or earnings evidence has an incompatible unit.", (shares, *earnings, *eps))
    evidence = [shares]
    for tag, unit, original in dependencies:
        for report in newer:
            revised = report.sources(tag, unit, start, end)
            wrong_unit = report.other_unit_sources((tag,), unit, start, end)
            if wrong_unit or (revised and {s.value for s in revised} != {s.value for s in original}):
                evidence.extend((*original, *revised, *wrong_unit))
    if len(evidence) > 1:
        return _Selection("held", "EPS or earnings evidence changed without a matching denominator vintage.",
                          tuple(dict.fromkeys(evidence)))
    return _check_shares(shares, eps, numerator, earnings)


def _check_shares(
    shares: FactSource, eps: tuple[FactSource, ...], numerator: tuple[FactSource, ...],
    earnings: tuple[FactSource, ...],
) -> _Selection | None:
    sources = (shares, *earnings, *eps)
    if shares.value <= 0:
        return _Selection("held", "A weighted-average EPS denominator must be positive.", sources)
    if len(earnings) > 1 or len(eps) > 1:
        return _Selection("held", "Conflicting exact-period earnings numerator or EPS evidence.", sources)
    if len(earnings) == len(eps) == 1:
        with localcontext(Context(prec=50)):
            reported = earnings[0].value
            implied = eps[0].value * shares.value
            gap = abs(reported - implied)
            rounding = Decimal("0.005") * shares.value
            ties = gap <= rounding + Decimal("0.05") * abs(reported)
            # Consolidated net income can differ from earnings available to
            # shareholders. Use it to flag scale discrepancies, with wider tolerance.
            inconsistent = (not ties) if numerator else gap > rounding + Decimal("0.9") * abs(reported)
        if inconsistent:
            return _Selection("held", "Reported shares do not reconcile in scale with same-period earnings and EPS.",
                              sources)
        # A zero/near-zero EPS tie can be consistent with rounding but
        # cannot positively establish the scale of a suspiciously small count.
        if ties and eps[0].value.copy_abs() > Decimal("0.005"):
            return None
    if shares.value < SMALL_DENOMINATOR:
        return _Selection("held", "Small share count lacks exact-period evidence of the reported share scale.", sources)
    return None


def _held(observation: Observation, reason: str, sources: tuple[FactSource, ...]) -> Observation:
    return replace(observation, status="held", sources=sources, amount=Amount(
        None, None, tuple(s.reference for s in sources), reason,
    ))


def _difference(current: Decimal, previous: Decimal) -> Decimal:
    exponent = min(current.as_tuple().exponent, previous.as_tuple().exponent)
    precision = max(current.adjusted(), previous.adjusted()) - exponent + 2
    return Context(prec=precision, Emax=MAX_EMAX, Emin=MIN_EMIN).subtract(current, previous)


def _json_member(archive: ZipFile, member: str) -> dict:
    with archive.open(member) as stream:
        return json.load(stream, parse_float=Decimal)


def _available_at(accession: str, accepted: datetime, filed: date) -> datetime:
    """When a filing was public: its acceptance, unless its accession shows a later repost.

    A repost keeps the original filing date under a new accession and acceptance
    time. A late acceptance alone is not proof: SEC can also move a filing date
    back after a failed transmission, and that filing was not public before its
    acceptance. So the accession must also be numbered in a later year than the
    filing date. The original's time of day is unknown, so use the end of that day.
    """
    numbered = re.fullmatch(r"\d{10}-(\d{2})-\d{6}", accession)
    if (numbered is None or datetime.strptime(numbered[1], "%y").year <= filed.year
            or accepted.astimezone(NEW_YORK).date() - filed <= REPOST_GAP):
        return accepted
    return datetime.combine(filed + ONE_DAY, time(), NEW_YORK).astimezone(UTC)


def _submission_rows(columns: dict, cik: int) -> Iterator[_Submission]:
    fields = ("accessionNumber", "form", "reportDate", "filingDate", "acceptanceDateTime", "primaryDocument")
    for accession, form, end, filed, accepted, document in zip(*(columns[k] for k in fields), strict=True):
        if edgar.report_form(form) and end:
            instant = datetime.fromisoformat(accepted)
            if instant.utcoffset() is None:
                raise ValueError(f"{accession}: submissions acceptance timestamp must have an offset")
            filing_date = date.fromisoformat(filed)
            available = _available_at(accession, instant, filing_date)
            yield _Submission(cik, accession, form, instant, available, date.fromisoformat(end), document, filing_date)


def _note_unlisted(
    unlisted: dict[str, UnlistedFiling], cik: int, entry: dict, listed: set[str], floor: date, *,
    period_end: bool,
) -> None:
    accession, filed, end = entry.get("accn"), entry.get("filed"), entry.get("end")
    # Older directories are not read, so only judge filings inside the loaded range:
    # like edgar.filings_of, skip an entry without a filing date.
    if (not accession or accession in listed or not edgar.report_form(entry.get("form") or "")
            or not filed or (filed := date.fromisoformat(filed)) < floor):
        return
    end = date.fromisoformat(end) if period_end and end else None
    known = unlisted.get(accession)
    ends = [d for d in (end, known.latest_period_end if known else None) if d is not None]
    unlisted[accession] = UnlistedFiling(cik, accession, entry["form"], filed, max(ends, default=None))


def _listed_reports(columns: dict) -> set[str]:
    return {a for a, form in zip(columns["accessionNumber"], columns["form"], strict=True) if edgar.report_form(form)}


def _read_reports(
    company: UsCompany, facts_zip: ZipFile, submissions_zip: ZipFile, since: date,
    unlisted: dict[str, UnlistedFiling],
) -> Iterator[_Report]:
    historical_floor = since - timedelta(days=380)
    for cik in (*company.predecessor_ciks, company.cik):
        name = f"CIK{cik:010d}.json"
        directory = _json_member(submissions_zip, name)["filings"]
        submissions = {r.accession: r for r in _submission_rows(directory["recent"], cik)}
        # A listed report without a report date is not used, but it is not missing either.
        listed = _listed_reports(directory["recent"])
        for entry in directory["files"]:
            if date.fromisoformat(entry["filingTo"]) >= historical_floor:
                columns = _json_member(submissions_zip, entry["name"])
                listed |= _listed_reports(columns)
                for report in _submission_rows(columns, cik):
                    submissions.setdefault(report.accession, report)
        source = _json_member(facts_zip, name)
        if int(source["cik"]) != cik:
            raise ValueError(f"{name}: unexpected Company Facts CIK")
        submissions = {a: r for a, r in submissions.items() if r.report_end >= historical_floor}
        # Every taxonomy names accessions; cover-page (dei) facts are not dated at a period end.
        for taxonomy, concepts in source["facts"].items():
            for body in concepts.values():
                for entries in body.get("units", {}).values():
                    for entry in entries:
                        _note_unlisted(unlisted, cik, entry, listed, historical_floor, period_end=taxonomy != "dei")
        fiscal_periods: dict[str, set[str]] = {}
        for body in source["facts"].get("us-gaap", {}).values():
            for unit, entries in body["units"].items():
                body["units"][unit] = [
                    entry for entry in entries
                    if (meta := submissions.get(entry.get("accn"))) and entry.get("form") == meta.form
                ]
                for entry in body["units"][unit]:
                    fp = entry.get("fp")
                    if isinstance(fp, str) and fp:
                        fiscal_periods.setdefault(entry["accn"], set()).add(fp)
        filings = edgar.filings_of(cik, source)
        for accession, facts in filings.items():
            yield _Report(submissions[accession], facts, frozenset(fiscal_periods.get(accession, ())))
        # Keep submission identities even without facts for collision checks.
        # Only original transition metadata is itself calendar evidence.
        for accession, meta in submissions.items():
            if accession not in filings:
                yield _Report(meta, None)


def load_sec_archive(
    archive_dir: Path, *, tickers: Iterable[str] | None = None,
    companies: Iterable[UsCompany] | None = None, tags_file: Path = TAGS_FILE,
) -> Iterator[IssuerFacts]:
    """Read only the requested SEC members. Defaults to the existing US roster and approved mapping."""
    config = yaml.safe_load(tags_file.read_text())
    roster = {company.ticker: company for company in (load_us_config().companies if companies is None else companies)}
    requested = tuple(dict.fromkeys(tickers)) if tickers is not None else tuple(roster)
    missing = set(requested) - roster.keys()
    if missing:
        raise ValueError(f"unknown configured US tickers: {', '.join(sorted(missing))}")
    with ZipFile(archive_dir / "companyfacts.zip") as facts_zip, ZipFile(archive_dir / "submissions.zip") as submissions_zip:
        for ticker in requested:
            overrides = config.get("issuers", {}).get(ticker, {})
            rules = {}
            for concept, raw in config["concepts"].items():
                values = raw | overrides.get(concept, {})
                values["tags"] = tuple(values["tags"])
                values["alternatives"] = tuple(values.get("alternatives", ()))
                rules[concept] = _Rule(**values)
            reviewed = {
                accession: {
                    concept: {presentation: _Review(**details) for presentation, details in presentations.items()}
                    for concept, presentations in concepts.items()
                }
                for accession, concepts in config.get("reviewed", {}).get(ticker, {}).items()
            }
            unlisted: dict[str, UnlistedFiling] = {}
            reports = tuple(_read_reports(roster[ticker], facts_zip, submissions_zip, config["from"], unlisted))
            yield IssuerFacts(
                ticker, config["from"], reports, rules, reviewed,
                (*roster[ticker].predecessor_ciks, roster[ticker].cik),
                tuple(sorted(unlisted.values(), key=lambda f: (f.filed, f.accession))),
            )
