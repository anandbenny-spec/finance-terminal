// web/lib/equity/research.ts: the rules for the front page's "Company Research" boxes (Anand, 29 Dec 2026). Pure. Each
// company box names the largest company by market value among those that have something to show; no company is typed in
// anywhere. Only Indian companies are ranked, since ₹ and $ market values are never compared (CLAUDE.md §1, the currency
// guard). The sector box names the peer groups with the highest and lowest stored median on the RBI's latest kind of
// decision. Nothing here computes a figure: it picks which stored rows a box shows.
import { SEGMENT_FIELD, segmentModel } from "@/components/company/SegmentChangesPanel";
import { fieldPolicy, type FieldPolicies } from "@/components/data/Gated";
import { KPI_FIELD } from "@/lib/equity/kpi";
import { pricedInVisible, splitRanked } from "@/lib/equity/priced-in";
import { RATE_GATE, statRows, type StatRow } from "@/lib/equity/rate";
import type { CallGuidanceRow, KpiChangeRow, PricedInRow, RateDecisionStatRow, ScreenerRow, SegmentChangeRow } from "@/lib/queries/api";

/** A guidance box needs at least this many scored targets (Anand, 29 Dec 2026), each counted once (boxTargets). */
export const MIN_BOX_TARGETS = 3;
/** The scored targets the box lists: the latest by target period. */
export const BOX_TARGETS = 3;

export type BoxCompany = { slug: string; name: string };

/** The Indian companies with a market value, largest first: the order every company box picks in. */
export function bySize(rows: readonly ScreenerRow[]): BoxCompany[] {
  return rows
    .filter((r) => r.market === "IN" && r.market_cap !== null)
    .sort((a, b) => (b.market_cap as number) - (a.market_cap as number) || a.slug.localeCompare(b.slug))
    .map((r) => ({ slug: r.slug, name: r.short_name ?? r.name }));
}

const open = (policies: FieldPolicies, key: string): boolean => {
  const status = fieldPolicy(policies, key)?.status;
  return status === "shown" || status === "labelled";
};

export type PricedInPick = { company: BoxCompany; family: "operating" | "lender"; row: PricedInRow };

/** The largest company with a ranked figure, in either table; null while the view or that table's figure is held back. */
export function pricedInPick(
  priced: { operating: readonly PricedInRow[]; lenders: readonly PricedInRow[] },
  policies: FieldPolicies,
  order: readonly BoxCompany[],
): PricedInPick | null {
  if (!pricedInVisible(policies)) return null;
  const found = new Map<string, { family: PricedInPick["family"]; row: PricedInRow }>();
  const take = (family: PricedInPick["family"], rows: readonly PricedInRow[], gate: string) => {
    if (!open(policies, gate)) return;
    for (const row of splitRanked(rows).ranked) if (row.market === "IN") found.set(row.slug, { family, row });
  };
  take("operating", priced.operating, "equity.implied_growth");
  take("lender", priced.lenders, "equity.implied_roe");
  const company = order.find((c) => found.has(c.slug));
  return company ? { company, ...found.get(company.slug)! } : null;
}

export type BoxTarget = Pick<
  CallGuidanceRow,
  "company_slug" | "metric" | "scope_text" | "target_end" | "kind" | "value" | "low" | "high" | "direction" | "vintage_date"
>;

/**
 * The scored targets the box may count and list, in the order given.
 * Revenue growth is left out: it is often guided in constant currency, which no filing reports, and the scorer only sees that
 * when the quoted words say so (Infosys's FY26 guidance was scored against its rupee growth; found 29 Dec 2026).
 * A target repeated on several calls with the same figure is one target, shown as last stated; a changed figure is another.
 */
export function boxTargets<T extends BoxTarget>(rows: readonly T[]): T[] {
  const latest = new Map<string, T>();
  for (const r of rows) {
    if (r.metric === "revenue_growth") continue;
    const key = [r.company_slug, r.metric, r.scope_text, r.target_end, r.kind, r.value, r.low, r.high, r.direction].join("|");
    const seen = latest.get(key);
    if (!seen || (r.vintage_date ?? "") > (seen.vintage_date ?? "")) latest.set(key, r);
  }
  const kept = new Set(latest.values());
  return rows.filter((r) => kept.has(r));
}

/** The first company of `batch` with enough scored targets, given the scored rows of the batch's companies. */
export function guidancePick(batch: readonly BoxCompany[], scored: readonly BoxTarget[]): { company: BoxCompany; scored: number } | null {
  const counts = new Map<string, number>();
  for (const r of boxTargets(scored)) counts.set(r.company_slug, (counts.get(r.company_slug) ?? 0) + 1);
  const company = batch.find((c) => (counts.get(c.slug) ?? 0) >= MIN_BOX_TARGETS);
  return company ? { company, scored: counts.get(company.slug)! } : null;
}

export type DroppedPick = { company: BoxCompany; metrics: KpiChangeRow[]; segments: SegmentChangeRow[] };

/**
 * The largest company with a metric or segment marked "dropped". A metric "missing this quarter" is not counted: it is one
 * release without it, which doesn't show that the company stopped reporting it (only "dropped", two releases, does). A
 * segment counts only as the company page shows it: on the latest results on record (segmentModel). Null while both
 * fields are held back.
 */
export function droppedPick(
  kpiRows: readonly KpiChangeRow[],
  segmentRows: readonly SegmentChangeRow[],
  policies: FieldPolicies,
  order: readonly BoxCompany[],
): DroppedPick | null {
  const metrics = open(policies, KPI_FIELD) ? kpiRows.filter((r) => r.kind === "dropped") : [];
  const segmentsOf = (slug: string): SegmentChangeRow[] => {
    if (!open(policies, SEGMENT_FIELD)) return [];
    const model = segmentModel(
      segmentRows.filter((r) => r.company_slug === slug),
      policies,
    );
    return model.kind === "changed" ? model.flags.filter((f) => f.kind === "dropped") : [];
  };
  for (const company of order) {
    const found = { company, metrics: metrics.filter((r) => r.company_slug === company.slug), segments: segmentsOf(company.slug) };
    if (found.metrics.length > 0 || found.segments.length > 0) return found;
  }
  return null;
}

export type SectorPick = { decision: StatRow["decision"]; highest: StatRow; lowest: StatRow };

/** The peer groups with the highest and lowest median one-day move against the Nifty 50 on the RBI's decisions of the same
 * kind (cut, hold or hike) as its latest one; null while the figures are held back or fewer than two groups have them. */
export function sectorPick(stats: readonly RateDecisionStatRow[], latestChangeBps: number | null, policies: FieldPolicies): SectorPick | null {
  if (!open(policies, RATE_GATE) || latestChangeBps === null) return null;
  const decision = latestChangeBps > 0 ? "hike" : latestChangeBps < 0 ? "cut" : "hold";
  const rows = statRows(stats, "d1")
    .filter((r) => r.stat.subject_kind === "peer_group" && r.bank === "rbi" && r.decision === decision && !r.fewMoves)
    .sort((a, b) => (b.stat.median_excess_pct as number) - (a.stat.median_excess_pct as number) || a.subjectName.localeCompare(b.subjectName));
  return rows.length < 2 ? null : { decision, highest: rows[0], lowest: rows[rows.length - 1] };
}
