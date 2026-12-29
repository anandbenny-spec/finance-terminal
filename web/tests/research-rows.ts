// Test rows for the front page's "Company Research" boxes. Made-up figures, not real companies' results.
import { call, citation, pageRow } from "@/tests/call-rows";
import type { Row, Store } from "@/tests/fake-postgrest";
import type { FieldPolicyRow } from "@/lib/queries/api";

export const policy = (field_key: string, status: FieldPolicyRow["status"] = "shown", label: string | null = null): FieldPolicyRow => ({ field_key, status, label });

export const OPEN: FieldPolicyRow[] = [
  "site.priced_in",
  "equity.implied_growth",
  "equity.implied_roe",
  "ai.guidance_extraction",
  "equity.guidance_outcome",
  "equity.rate_sensitivity",
  "equity.kpi_changes",
  "equity.segment_changes",
].map((k) => policy(k));

const company = (slug: string, name: string, market_cap: number, market: "IN" | "US" = "IN") => ({
  slug, name: `${name} Ltd.`, short_name: name, market, currency: market === "IN" ? "INR" : "USD", market_cap,
  peer_group_key: "it", peer_group_label: "IT services", snapshot_date: "2026-12-24",
});

// Largest first among the Indian ones: Alpha, Beta, Gamma, Delta, Epsilon, Zeta. "Mega" is a US company with a larger
// number in dollars: it must never be ranked against them.
export const COMPANIES = [
  company("mega", "Mega", 9_000_000, "US"),
  company("alpha", "Alpha", 600),
  company("beta", "Beta", 500),
  company("gamma", "Gamma", 400),
  company("delta", "Delta", 300),
  company("epsilon", "Epsilon", 200),
  company("zeta", "Zeta", 100),
];

export const priced = (slug: string, over: Record<string, unknown> = {}) => ({
  slug, name: slug, short_name: slug, nse_symbol: null, market: "IN", currency: "INR", peer_group_key: null, valuation_family: null,
  as_of: "2026-12-24", state: "value", reason: null, implied: 0.3, delivered: 0.1, gap: 0.2, delivered_years: 5, delivered_reason: null,
  label: "model-implied", gap_rank: 1, source_key: "nse", ticker: null, ...over,
});

export const target = (company_slug: string, n: number, over: Record<string, unknown> = {}) => ({
  company_slug, company_name: company_slug, short_name: company_slug, call_slug: "q2-fy27", fiscal_label: "Q2 FY27", call_date: "2026-10-12",
  metric: "ebit_margin", metric_label: `EBIT margin ${n}`, kind: "range", value: null, low: 3, high: 4, unit: "pct", direction: null,
  comparison: null, period_text: `FY2${n}`, period_kind: "fiscal_year", target_start: null, target_end: `202${n}-03-31`, basis: "consolidated",
  growth_basis: null, scope_text: null, vintage_date: "2026-10-12", ai_output_id: 8000 + n, citation_no: 1, not_scored_reason: null,
  extraction_label: "AI-extracted", outcome_label: "derived", is_first: null, revision: null, counted: null, outcome: "delivered",
  relation: "within", actual: 3.5, reason: null, first_call_slug: null, first_stated_on: null, ...over,
});

export const stat = (subject_name: string, median: number, over: Record<string, unknown> = {}) => ({
  subject_kind: "peer_group", subject_key: subject_name.toLowerCase(), subject_name, bank: "rbi", decision: "hike", window_key: "d1", n: 8,
  mean_excess_pct: median, median_excess_pct: median, p25_excess_pct: median, p75_excess_pct: median, share_positive: 0.5, attribution: null, ...over,
});

export const kpiFlag = (company_slug: string, kind: "missing" | "dropped", over: Record<string, unknown> = {}) => ({
  company_slug, company_name: company_slug, period_end: "2026-09-30", fiscal_label: "Q2 FY27", metric_label: "Workforce by role",
  dict_key: "workforce", kind, last_value: 14402, last_value_unit: "people", last_value_quarter: "Q4 FY26", corporate_action_note: null,
  reason_stated: false, reason_quote: null, reason_page: null, analyst_asked: false, analyst_quote: null, analyst_page: null,
  current_document_url: "https://example.test/q2.pdf", current_filed_at: "2026-10-12T12:00:00+00:00", current_quarter: "Q2 FY27",
  previous_document_urls: ["https://example.test/q1.pdf"], rule_version: "r1", source_key: "nse", ...over,
});

export const segmentFlag = (company_slug: string, over: Record<string, unknown> = {}) => ({
  company_slug, company_name: company_slug, period_end: "2026-09-30", state: "changed", state_reason: null, quarters_compared: 4, change_no: 1,
  kind: "dropped", segments_before: ["Old segment"], segments_after: [], revenue_ratio: null, previous_period_end: "2026-06-30",
  latest_filing_url: null, latest_filed_at: "2026-10-12T12:00:00+00:00", previous_filing_url: null, previous_filed_at: null, rule_version: "r1",
  source_key: "nse", latest_filed_period: "2026-09-30", ...over,
});

const meeting = {
  slug: "mpc-2026-12-04", bank: "RBI", status: "held", decision_date: "2026-12-04", decision_at: "2026-12-04T04:30:00+00:00", kind: "scheduled",
  is_rate_decision: true, meeting_no: 62, minutes_due_on: null, policy_rate_pct: 6, policy_rate_change_bps: 50, stance: null,
  stance_display_label: null, dissent_count: 0, attribution: "Source: Reserve Bank of India", fed_target_lower_pct: null, fed_target_upper_pct: null,
};

export function researchStore(policies: FieldPolicyRow[] = OPEN, over: Store = {}): Store {
  return {
    screener: COMPANIES,
    field_policy: policies,
    // Beta is the largest with a ranked figure: Alpha's is held back, and Mega is in dollars.
    priced_in_operating: [
      priced("alpha", { state: "held", gap: null, gap_rank: null }),
      priced("beta", { gap_rank: 2 }),
      priced("gamma", { gap_rank: 1 }),
      priced("mega", { market: "US", currency: "USD", gap_rank: 3 }),
    ],
    priced_in_lenders: [],
    // Alpha has two scored targets and a pending one; Zeta (the second batch of five) has four.
    call_guidance: [
      target("alpha", 4), target("alpha", 5), target("alpha", 6, { outcome: "pending" }),
      target("zeta", 3), target("zeta", 4), target("zeta", 5), target("zeta", 6, { outcome: "missed", relation: "below", actual: 2 }),
    ],
    earnings_calls: [{ ...call(), company_slug: "zeta", call_slug: "q2-fy27", filed_at: "2026-10-12T12:00:00+00:00" }],
    ai_citations: [8003, 8004, 8005, 8006].map((id) => citation(1, { ai_output_id: id })),
    citation_pages: [8003, 8004, 8005, 8006].map((id) => pageRow(1, 3, 3, { ai_output_id: id })),
    rate_decision_stats: [stat("Banks", 0.35), stat("IT services", 0.41), stat("Metals", -0.71), stat("Power", 2, { decision: "cut" }), stat("Telecom", 3, { window_key: "d5" })],
    policy_meetings: [meeting],
    series: [{ key: "yf.^NSEI", name: "Nifty 50", market: "IN", attribution: "Source: NSE" }],
    // Beta's metric is only missing this quarter; Gamma's is dropped.
    kpi_changes: [kpiFlag("beta", "missing"), kpiFlag("gamma", "dropped")],
    segment_changes: [],
    ...over,
  } as unknown as Record<string, Row[]>;
}
