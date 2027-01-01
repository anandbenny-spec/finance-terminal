// web/lib/equity/bank-margins.ts: the "Bank margins through rate cycles" panel's gate and reading rules. Pure. Nothing here
// computes a figure: the net interest margin proxy is `api.company_metrics` (nim_proxy, standalone, by quarter), the repo
// rate is `api.policy_rate_settings` (as set at MPC meetings) and the cycles are `api.rate_cycles`. This file picks the
// Nifty 50 banks, the repo rate in force at each quarter end and the cycles that reach the quarters shown, and says why a
// figure is missing.
import type { TaskKey } from "@/lib/feeds";
import type { CompanyMetricRow, FieldPolicyRow, PolicyRateSettingRow, RateCycleRow, ScreenerRow } from "@/lib/queries/api";

/** The field policy that shows the panel. No row, or a hidden one, means no panel at all. */
export const BANK_MARGINS_FIELD = "site.bank_margins";

/** The tasks behind the panel's figures, each already counted by a live surface (lib/feeds.ts). */
export const BANK_MARGINS_TASKS = ["equity.statements", "equity.metrics", "policy.rbi_documents", "policy.rate_cycles"] as const satisfies readonly TaskKey[];

export const PANEL_TITLE = "Bank margins through rate cycles";
export const NO_FIGURE = "No figure is stored for this quarter.";
export const NO_REASON = "Held, with no reason recorded.";
export const NO_RATE = "No RBI decision is on record by this date.";
export const RBI_SOURCE = "Source: Reserve Bank of India";

export function bankMarginsShown(policies: readonly FieldPolicyRow[]): boolean {
  const row = policies.find((p) => p.field_key === BANK_MARGINS_FIELD);
  return row !== undefined && (row.status === "shown" || row.status === "labelled");
}

export type Bank = { slug: string; name: string };

/** The Nifty 50's banks (the screener's `banks` peer group), by name. */
export function niftyBanks(rows: readonly ScreenerRow[]): Bank[] {
  return rows
    .filter((r) => r.market === "IN" && r.peer_group_key === "banks" && (r.index_slugs ?? []).includes("nifty-50"))
    .map((r) => ({ slug: r.slug, name: r.short_name ?? r.name }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

export type MarginRow = {
  quarterEnd: string;
  /** The proxy as a fraction, as the view returns it; null when there is none to show. */
  margin: number | null;
  /** Why there is none: held back, not applicable, or no stored row. Null when there is a figure. */
  marginState: "held" | "not_applicable" | "missing" | null;
  marginReason: string | null;
  /** The repo rate (percent) in force at the quarter end. */
  repo: number | null;
};

export type BankMargins = Bank & { label: string | null; rows: MarginRow[] };

/** The repo rate in force on a day: the latest decision on or before it. */
export function repoOn(settings: readonly PolicyRateSettingRow[], day: string): number | null {
  let latest: PolicyRateSettingRow | null = null;
  for (const s of settings) {
    if (s.instrument !== "repo" || s.decision_date > day) continue;
    if (latest === null || s.decision_date > latest.decision_date) latest = s;
  }
  return latest?.value_pct ?? null;
}

/**
 * One row a quarter for each bank, oldest first. The quarters are those any of the banks has a stored figure for, so a
 * quarter one bank lacks still shows, with the reason.
 */
export function bankMargins(banks: readonly Bank[], metrics: readonly CompanyMetricRow[], settings: readonly PolicyRateSettingRow[]): BankMargins[] {
  const own = metrics.filter((m) => m.metric_key === "nim_proxy" && m.basis === "standalone" && m.period_kind === "quarter");
  const quarters = [...new Set(own.map((m) => m.period_end))].sort();
  return banks.map((bank) => {
    const stored = new Map(own.filter((m) => m.slug === bank.slug).map((m) => [m.period_end, m]));
    return {
      ...bank,
      label: [...stored.values()].find((m) => m.label_kind)?.label_kind ?? null,
      rows: quarters.map((quarterEnd) => {
        const m = stored.get(quarterEnd);
        const margin = m && m.state === "value" ? m.value : null;
        return {
          quarterEnd,
          margin,
          marginState: margin !== null ? null : !m ? "missing" : m.state === "not_applicable" ? "not_applicable" : "held",
          marginReason: margin !== null ? null : m ? (m.held_reason ?? NO_REASON) : NO_FIGURE,
          repo: repoOn(settings, quarterEnd),
        };
      }),
    };
  });
}

export type RbiCycle = {
  slug: string;
  direction: "easing" | "tightening";
  firstOn: string;
  lastOn: string | null;
  ongoing: boolean;
  moves: number | null;
  totalBps: number | null;
};

/**
 * The RBI's cycles inside the quarters shown, oldest first: begun by `to`, and ongoing or with a move on or after `from`.
 * A cycle that began after the last quarter shown has no margin beside it, so it is left out. `held` is
 * true when the view returns the cycles with their fields blank (`equity.rate_sensitivity` hidden).
 */
export function rbiCycles(rows: readonly RateCycleRow[], from: string | null, to: string | null): { cycles: RbiCycle[]; held: boolean } {
  const rbi = rows.filter((r) => r.bank === "rbi");
  const cycles = rbi
    .flatMap<RbiCycle>((r) =>
      r.direction === null || r.first_decision_on === null
        ? []
        : [
            {
              slug: r.cycle_slug,
              direction: r.direction,
              firstOn: r.first_decision_on,
              lastOn: r.last_decision_on,
              ongoing: r.status === "ongoing",
              moves: r.moves,
              totalBps: r.total_change_bps,
            },
          ],
    )
    .filter((c) => from !== null && to !== null && c.firstOn <= to && (c.ongoing || (c.lastOn ?? c.firstOn) >= from))
    .sort((a, b) => a.firstOn.localeCompare(b.firstOn));
  return { cycles, held: rbi.length > 0 && rbi.every((r) => r.direction === null) };
}

/** The quarters with no figure, grouped by reason, so the reason is on the page and not only in a tooltip. */
export function missingByReason(rows: readonly MarginRow[]): { what: string; reason: string; quarters: string[] }[] {
  const out = new Map<string, { what: string; reason: string; quarters: string[] }>();
  const add = (what: string, reason: string, quarter: string) => {
    const key = `${what}|${reason}`;
    const group = out.get(key) ?? { what, reason, quarters: [] };
    group.quarters.push(quarter);
    out.set(key, group);
  };
  for (const r of rows) {
    if (r.margin === null) add("Margin proxy", r.marginReason ?? NO_REASON, r.quarterEnd);
    if (r.repo === null) add("Repo rate", NO_RATE, r.quarterEnd);
  }
  return [...out.values()];
}
