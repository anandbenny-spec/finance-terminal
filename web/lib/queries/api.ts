// web/lib/queries/api.ts: the `api` views the site reads, as their rows arrive from the Data API (PostgREST JSON:
// `numeric` as a number, `date` as YYYY-MM-DD, `timestamptz` as ISO 8601 with an offset). One type per view,
// written from the migrations (Arch 01a: 0006 and 0011); the views are the contract, so a column renamed there is
// renamed here. Only the columns pages select are listed.

/** api.series_latest (0011, F24): each published series' last and previous observation. */
export type SeriesLatestRow = {
  series_key: string;
  name: string;
  unit: string;
  frequency: string;
  last_date: string;
  last_value: number;
  prev_date: string | null;
  prev_value: number | null;
  change: number | null;
};

/** api.series (0006): a published series and its source line (the series' own attribution, else its source's). */
export type SeriesRow = {
  key: string;
  name: string;
  market: "IN" | "US" | "GLOBAL" | null;
  attribution: string | null;
};

/** api.next_meetings (0006): scheduled meetings from today (the database's date) on. */
export type NextMeetingRow = {
  bank: string;
  slug: string;
  decision_date: string;
  decision_at: string | null;
};

/** api.task_freshness (0011, F17): a task's last check and success; `stale` once runs stop, by itself. */
export type TaskFreshnessRow = {
  task_key: string;
  last_checked_at: string | null;
  last_success_at: string | null;
  status: "ok" | "stale" | "failed";
};

/** api.observation_steps (0011, N2): a step series as the days its value changed, plus its latest day. */
export type ObservationStepRow = {
  series_key: string;
  obs_date: string;
  value: number;
  is_latest: boolean;
};

/** api.observations (0006): one series × date; `label` is the series' label in force that day, if any. */
export type ObservationRow = {
  series_key: string;
  obs_date: string;
  value: number;
  label: string | null;
};

/** api.policy_meetings (0006, both Fed bounds from 0011: F22). */
export type PolicyMeetingRow = {
  slug: string;
  bank: string;
  status: string;
  decision_date: string;
  decision_at: string | null;
  kind: string;
  is_rate_decision: boolean;
  meeting_no: number | null;
  /** Read by the meeting page only (C4); other reads leave it out. */
  has_press_conference?: boolean | null;
  minutes_due_on: string | null;
  policy_rate_pct: number | null;
  policy_rate_change_bps: number | null;
  stance: string | null;
  stance_display_label: string | null;
  dissent_count: number;
  attribution: string | null;
  fed_target_lower_pct: number | null;
  fed_target_upper_pct: number | null;
};

/** api.policy_rate_settings with its citation and cross-check note, for the meeting page's rates table (C4). */
export type PolicyRateSettingDetailRow = PolicyRateSettingRow & {
  crosscheck: string | null;
  document_id: number;
  char_start: number | null;
  char_end: number | null;
};

/** api.market_reactions (0006): one market's move around one decision (policy.reactions, Pass 1b). `change` is in
 * basis points for yields and in percent otherwise (`change_unit`); the two observations it comes from are given. */
export type MarketReactionRow = {
  meeting_slug: string;
  series_key: string;
  series_name: string;
  pre_obs_date: string;
  post_obs_date: string;
  pre_value: number;
  post_value: number;
  change: number;
  change_unit: "bps" | "pct";
  is_surprise_measure: boolean;
  attribution: string | null;
};

/** api.document_chunks (0006): a document's text in order; the chunks reproduce it exactly (code-point offsets). */
export type DocumentChunkRow = {
  document_id: number;
  chunk_no: number;
  char_start: number;
  char_end: number;
  section: string | null;
  speaker: string | null;
  body: string;
};

/** api.document_diffs (0006): the sentence-matched diff against the previous statement (segments: diff version 2). */
export type DocumentDiffRow = {
  document_id: number;
  base_document_id: number;
  segments: unknown;
  words_added: number;
  words_removed: number;
};

/** api.forecasts (0006): a projection with its vintage and target period; `label` "AI-extracted" when it is. */
export type ForecastRow = {
  series_key: string;
  series_name: string;
  vintage_date: string;
  target_label: string;
  target_start: string | null;
  target_end: string | null;
  value: number | null;
  value_low: number | null;
  value_high: number | null;
  label: string | null;
  document_id: number | null;
  char_start: number | null;
  char_end: number | null;
};

/** api.policy_votes (0006): one row per voter per meeting, each cited to its passage. */
export type PolicyVoteRow = {
  meeting_slug: string;
  member_slug: string;
  member_name: string;
  voted_change_bps: number | null;
  stance_vote: string | null;
  is_dissent: boolean;
  dissent_text: string | null;
  /** The passage the vote was parsed from (VoteDotPlot's "Open the cited passage"); read with every vote row. */
  document_id?: number | null;
  char_start?: number | null;
  char_end?: number | null;
};

/** api.documents (0006): every published document version. */
export type DocumentRow = {
  id: number;
  doc_type: string;
  doc_type_label: string;
  entity_slug: string;
  event_slug: string | null;
  title: string;
  source_url: string | null;
  attribution: string | null;
  published_at: string | null;
  version_no: number;
};

/** api.ai_outputs (0006): published AI outputs whose field policy is shown or labelled (RLS: published only). */
export type AiOutputRow = {
  id: number;
  task: string;
  document_id: number | null;
  event_slug: string | null;
  scope: string;
  body: string | null;
  output_label: string | null;
  content: unknown;
  display_label: string | null;
  model: string;
  created_at: string;
};

/** api.ai_citations (0006): verified citations only, each quote rebuilt from our stored chunks. */
export type AiCitationRow = {
  ai_output_id: number;
  citation_no: number;
  claim_path: string;
  document_id: number | null;
  document_title: string | null;
  source_url: string | null;
  char_start: number | null;
  char_end: number | null;
  quote: string | null;
  /** False for a transcript (0023): no "Open in document", never the text. Undefined where the read didn't ask for it. */
  text_public?: boolean | null;
};

/** api.field_policy (0006): how a gated field shows; no row means hidden (fail closed). */
export type FieldPolicyRow = {
  field_key: string;
  status: "shown" | "labelled" | "hidden";
  label: string | null;
};

/** api.policy_rate_settings (0006): every rate in force after a decision, one row per instrument. */
export type PolicyRateSettingRow = {
  meeting_slug: string;
  bank: string;
  decision_date: string;
  instrument: "fed_target_lower" | "fed_target_upper" | "repo" | "reverse_repo" | "sdf" | "msf" | "bank_rate" | "crr";
  value_pct: number;
  change_bps: number;
};

/** api.quality_summary (0021, ACC-1): counts by module and period, no task names, run ids or error text. `value` is a
 * count, or a share from 0 to 1 for `freshness_on_time_share` (`n` = the task-days it is out of; `label` "derived"). */
export type QualitySummaryRow = {
  module: string;
  period: "30d" | "90d" | "all";
  measure: string;
  value: number;
  n: number | null;
  label: "derived" | null;
  as_of: string;
};

/** api.eval_summary (0004): the passing evaluation runs, site-wide (no module column). */
export type EvalSummaryRow = {
  eval_set: string;
  model: string;
  metric: string;
  value: number;
  n_items: number | null;
  run_at: string;
};

/** One column's note on a snapshot row (api.screener `notes`): its label and the reason it is held back, either may be null. */
export type ScreenerNote = { label: string | null; reason: string | null };

/** api.screener (0024; the ticker from 0041): one row per company from its latest weekly snapshot. Ratios are fractions; money in full units of `currency`. */
export type ScreenerRow = {
  slug: string;
  name: string;
  short_name: string | null;
  /** India's identifier; null for a US company (0041). */
  nse_symbol: string | null;
  market: "IN" | "US";
  currency: "INR" | "USD";
  peer_group_key: string | null;
  peer_group_label: string | null;
  snapshot_date: string;
  price: number | null;
  price_date: string | null;
  market_cap: number | null;
  shares: number | null;
  pe_ttm: number | null;
  pb: number | null;
  ev: number | null;
  ev_ebit: number | null;
  ev_sales: number | null;
  dividend_yield: number | null;
  roe: number | null;
  ebit_margin: number | null;
  revenue_cagr_3y: number | null;
  revenue_cagr_5y: number | null;
  debt_to_equity: number | null;
  promoter_pct: number | null;
  beta: number | null;
  return_1y: number | null;
  traded_value_median_3m: number | null;
  implied_growth: number | null;
  delivered_growth: number | null;
  growth_gap: number | null;
  implied_roe: number | null;
  delivered_roe: number | null;
  roe_gap: number | null;
  valuation_family: string | null;
  notes: Record<string, ScreenerNote> | null;
  ebit_label: string | null;
  beta_label: string | null;
  implied_growth_label: string | null;
  implied_roe_label: string | null;
  index_slugs: string[] | null;
  source_key: string;
  /** A US company's ticker (0041); null for India. Optional: older test rows and reads that don't select it leave it out. */
  ticker?: string | null;
};

/** api.index_members (0024; the ticker from 0041): each index's latest member set. */
export type IndexMemberRow = {
  index_slug: string;
  index_name: string;
  snapshot_date: string;
  slug: string;
  name: string;
  short_name: string | null;
  nse_symbol: string | null;
  market: "IN" | "US";
  currency: "INR" | "USD";
};

type Num = number | null;

/** api.companies (0024; the ticker and CIK from 0041): one row per company: its identifiers, peer group, index memberships and the last two closes. */
export type CompanyRow = {
  slug: string;
  name: string;
  short_name: string | null;
  market: "IN" | "US";
  currency: "INR" | "USD";
  isin: string | null;
  /** India's identifier; null for a US company (0041). */
  nse_symbol: string | null;
  bse_code: string | null;
  nse_industry: string | null;
  peer_group_key: string | null;
  peer_group_label: string | null;
  peer_group_label_kind: string | null;
  valuation_family: string | null;
  family_note: string | null;
  fy_end_month: number | null;
  price_exchange: string;
  listed_on: string | null;
  index_slugs: string[] | null;
  index_as_of: string | null;
  last_close: Num;
  last_close_date: string | null;
  previous_close: Num;
  previous_close_date: string | null;
  price_source_key: string | null;
  /** A US company's ticker and SEC CIK (0041); null for India. Optional: older test rows leave them out. */
  ticker?: string | null;
  cik?: string | null;
};

/** api.company_prices (0024): one row per session; `adj_close` is null while a held corporate action lies after it. */
export type CompanyPriceRow = {
  slug: string;
  market: "IN" | "US";
  currency: "INR" | "USD";
  trade_date: string;
  exchange: string;
  close: number;
  volume: Num;
  traded_value: Num;
  adj_close: Num;
  adj_held: boolean;
  source_key: string;
};

/** api.company_metrics (0024): one row per metric, basis, period kind and period end. `state` tells a held value from a not-applicable one. */
export type CompanyMetricRow = {
  slug: string;
  name: string;
  market: "IN" | "US";
  currency: "INR" | "USD";
  metric_key: string;
  label: string;
  unit: string | null;
  basis: string;
  period_kind: string;
  period_end: string;
  as_of: string;
  value: Num;
  label_kind: string | null;
  held_reason: string | null;
  state: "value" | "held" | "not_applicable";
  source_key: string;
};

/** api.peer_comps (0024): a company's peers (row_kind 'peer') and the median of those peers (row_kind 'median'). */
export type PeerCompRow = {
  company_slug: string;
  market: "IN" | "US";
  currency: "INR" | "USD";
  peer_group_key: string;
  row_kind: "peer" | "median";
  peer_slug: string | null;
  peer_name: string | null;
  peer_short_name: string | null;
  peer_nse_symbol: string | null;
  snapshot_date: string | null;
  pe_ttm: Num;
  pb: Num;
  ev_ebit: Num;
  ev_sales: Num;
  roe: Num;
  ebit_margin: Num;
  revenue_cagr_3y: Num;
  peer_count: Num;
  median_n: Record<string, number> | null;
  median_note: string | null;
  source_key: string;
  /** A US peer's ticker (0041); null for India. */
  peer_ticker?: string | null;
};

/** The statement lines api.company_financials carries (full units of the reporting currency; ratios as fractions). */
export const FINANCIAL_LINES = [
  "revenue", "other_income", "total_income", "employee_cost", "dna", "finance_cost", "total_expenses", "pbt", "tax", "pat",
  "pat_owners", "pat_nci", "eps_basic", "eps_diluted", "total_assets", "cash", "bank_balances_other", "current_investments",
  "noncurrent_investments", "trade_receivables", "inventories", "total_equity", "equity_owners", "borrowings_current",
  "borrowings_noncurrent", "borrowings_total", "investments_total", "trade_payables", "cfo", "cfi", "cff", "capex", "dividends_paid", "interest_earned",
  "interest_expended", "operating_profit", "provisions", "gnpa_ratio", "nnpa_ratio", "cet1_ratio", "deposits", "advances",
  "gross_premium", "net_premium", "ebit_derived",
] as const;
export type FinancialLine = (typeof FINANCIAL_LINES)[number];

/** api.company_financials (0024): one row per basis, period kind and period end (the latest filing for it). */
export type CompanyFinancialRow = {
  slug: string;
  market: "IN" | "US";
  currency: "INR" | "USD";
  basis: "consolidated" | "standalone";
  period_kind: "quarter" | "half_year" | "nine_months" | "year" | "instant";
  period_start: string | null;
  period_end: string;
  ebit_derived_label: string | null;
  ebit_derived_held_reason: string | null;
  ebit_derived_state: "value" | "held" | "not_applicable" | null;
  format: string | null;
  audited: boolean | null;
  filed_at: string | null;
  /** The date SEC assigns a US filing (0057); null for an Indian filing, until filled, and before 0057 reaches the database. */
  filing_date?: string | null;
  source_url: string | null;
  source_key: string;
  attribution: string | null;
} & Record<FinancialLine, Num>;

/** api.company_corporate_actions (0024; status from 2A-08b): a company's corporate actions with each price factor's status. */
export type CorporateActionRow = {
  slug: string;
  market: "IN" | "US";
  currency: "INR" | "USD";
  kind: string;
  ex_date: string | null;
  record_date: string | null;
  subject: string | null;
  ratio_new: Num;
  ratio_old: Num;
  face_value_old: Num;
  face_value_new: Num;
  dividend_per_share: Num;
  rights_price: Num;
  exchange: string;
  status: string;
  title: string | null;
  source_url: string | null;
  factor_status: "applied" | "held" | "none";
  price_factor: Num;
  factor_reason: string | null;
  source_key: string;
  attribution: string | null;
};

/** api.company_promoter_holding (0025): the latest filed promoter holding per company and quarter. */
export type PromoterHoldingRow = {
  slug: string;
  as_of: string;
  promoter_pct: Num;
  promoter_shares: Num;
  total_shares: Num;
  filed_at: string | null;
  source_url: string | null;
  source_key: string;
  correction: "percent_for_fraction" | null;
  label_kind: string | null;
  filed_pct: Num;
  share_ratio_pct: Num;
  nse_pct: Num;
};

/**
 * api.segment_changes (0038, #409; 0049, #569): a company's reportable segments in its latest compared quarter (consolidated, as filed)
 * against the four quarters before it. One row per flag (state `changed`) or one row with the state. No row at all while field
 * policy `equity.segment_changes` is hidden. `segments_before` and `segments_after` are the affected segments as filed: before
 * from the previous quarter, after from the latest. Read through components/company/SegmentChangesPanel.tsx.
 */
export type SegmentChangeRow = {
  company_slug: string;
  company_name: string;
  /** The latest quarter compared. */
  period_end: string;
  state: "changed" | "single_segment" | "none_flagged" | "not_compared" | null;
  /** not_compared only: "N of the 4 earlier quarters have a line-up". */
  state_reason: string | null;
  quarters_compared: number;
  change_no: number | null;
  kind: "dropped" | "merged" | "renamed" | "multi_to_single" | "single_to_multi" | "other" | null;
  segments_before: string[] | null;
  segments_after: string[] | null;
  /** merged only: the new segment's revenue over the absent ones' summed revenue in the previous quarter. */
  revenue_ratio: Num;
  previous_period_end: string | null;
  latest_filing_url: string | null;
  latest_filed_at: string | null;
  previous_filing_url: string | null;
  previous_filed_at: string | null;
  rule_version: number | null;
  /** The latest filing's exchange: nse or bse. */
  source_key: string | null;
  /**
   * 0049 (#569): the company's latest stored consolidated results quarter. It is later than `period_end` when a later filing gave
   * no line-up (Coal India's Sep 2026 filing, which neither the statements nor the segment task dates).
   */
  latest_filed_period: string | null;
};

/**
 * api.kpi_changes (0047, #512): the KPI-table pilot's flags (DD-05, #513), one row per flag: a metric the company's results
 * release (press release, fact sheet or data sheet) reported in earlier quarters and doesn't carry in this one. No row at all
 * while field policy `equity.kpi_changes` is hidden, and a flag only once a judge has confirmed it against the same documents
 * (DD-07, #515). The quotes are verified quotes into the quarter's stored call transcript (at most 400 characters), never the
 * release's text. Read through components/company/KpiChangesPanel.tsx.
 */
export type KpiChangeRow = {
  company_slug: string;
  company_name: string;
  /** The flagged quarter's end, and its fiscal label ("Q2 FY27"). */
  period_end: string;
  fiscal_label: string;
  /** The curated display name of the metric. */
  metric_label: string;
  dict_key: string;
  kind: "missing" | "dropped" | "renamed_or_redefined";
  /** The value as last reported, in the unit as printed; null when it is held back. */
  last_value: Num;
  last_value_unit: string | null;
  last_value_quarter: string | null;
  corporate_action_note: string | null;
  reason_stated: boolean;
  reason_quote: string | null;
  reason_page: number | null;
  analyst_asked: boolean;
  analyst_quote: string | null;
  analyst_page: number | null;
  current_document_url: string | null;
  current_filed_at: string | null;
  current_quarter: string | null;
  /** The earlier documents the metric was reported in, oldest first. */
  previous_document_urls: string[] | null;
  rule_version: number;
  /** The current document's exchange: nse or bse. */
  source_key: string | null;
};

/** A BRSR field's state in api.value_chain: `ok`, `held` (with its reason), `absent` (not in the filing), `zero` (filed as 0), `not_shown` (a top-10 share whose parent share is 0, held or absent). Null while the field is hidden. */
export type ValueChainState = "ok" | "held" | "absent" | "zero" | "not_shown";

/**
 * api.value_chain (0034, VC-02): one row per company × fiscal year × card field, from the year's own BRSR filing. `value` is in
 * percent for kind `share` and a whole number for `count`; every gated column is null while `equity.brsr_values` is hidden. `change`
 * is the difference from the previous own year (percentage points for a share, a count difference for a count), null across a
 * boundary change, a year of other than 12 months or a missing value; `change_reason` says which. `restated` and `next_comparative`
 * carry the next year's filing's comparative where it differs. Read through components/company/value-chain/.
 */
export type ValueChainRow = {
  company_slug: string;
  company_name: string;
  short_name: string | null;
  market: "IN" | "US";
  currency: "INR" | "USD";
  valuation_family: string | null;
  fy_label: string;
  fy_start: string;
  fy_end: string;
  field_key: string;
  field_no: number;
  label: string;
  item_ref: string;
  kind: "share" | "count";
  value: Num;
  state: ValueChainState | null;
  state_reason: string | null;
  restated: boolean | null;
  next_comparative: Num;
  assured: boolean | null;
  assurance: "reasonable" | "limited" | null;
  change: Num;
  change_reason: "no_previous_year" | "boundary_change" | "not_12_months" | "previous_value_unavailable" | null;
  boundary: "standalone" | "consolidated";
  format_version: string;
  months: number;
  exchange: "NSE" | "BSE";
  source_key: string;
  filed_at: string | null;
  list_url: string | null;
  values_label: string | null;
};

/** api.value_chain_products (0034): the company's products and their share of turnover (percent) per shown filing; null columns while `equity.brsr_values` is hidden. */
export type ValueChainProductRow = {
  company_slug: string;
  fy_label: string;
  fy_start: string;
  fy_end: string;
  boundary: "standalone" | "consolidated";
  exchange: "NSE" | "BSE";
  source_key: string;
  filed_at: string | null;
  list_url: string | null;
  line_no: number;
  description: string | null;
  nic_code: string | null;
  share_of_turnover_pct: Num;
};

/** api.value_chain_group (0034): the group companies and the share held (percent) per shown filing; null columns while either policy is hidden. */
export type ValueChainGroupRow = {
  company_slug: string;
  fy_label: string;
  fy_start: string;
  fy_end: string;
  boundary: "standalone" | "consolidated";
  exchange: "NSE" | "BSE";
  source_key: string;
  filed_at: string | null;
  list_url: string | null;
  line_no: number;
  name: string | null;
  relation: string | null;
  share_held_pct: Num;
};

/**
 * api.related_party_top (0034, 0040): the company's own five largest related-party counterparties for sales and for purchases of goods
 * or services per fiscal year, a counterparty's spellings counted as one. `value` is in rupees; `period_from` and `period_to` are the
 * filings' span, which can be less than the fiscal year. Null columns while `equity.rpt_counterparties` is hidden.
 */
export type RelatedPartyTopRow = {
  company_slug: string;
  company_name: string;
  currency: "INR" | "USD";
  fy_label: string;
  fy_end_year: number;
  basis: "standalone" | "consolidated";
  txn_type: "Sale of goods or services" | "Purchase of goods or services";
  rank: number;
  counterparty: string | null;
  relationship: string | null;
  value: Num;
  period_from: string;
  period_to: string;
  source_keys: string[];
};

/** api.value_chain_peers (0034): the latest shown year's card fields for the company's peer group, one row per peer × field (the company's own row included, `is_self`); the median only from three peers on its boundary. */
export type ValueChainPeerRow = {
  company_slug: string;
  peer_slug: string;
  peer_name: string;
  peer_short_name: string | null;
  is_self: boolean;
  fy_label: string;
  boundary: "standalone" | "consolidated";
  same_basis: boolean;
  field_key: string;
  field_no: number;
  label: string;
  item_ref: string;
  kind: "share" | "count";
  value: Num;
  state: ValueChainState | null;
  median_n: number | null;
  median: Num;
};

/** api.segments (0034): the latest fiscal year's consolidated revenue by reportable segment (rupees) and each segment's share (percent); one `single_segment` row for a single-segment filer. Null columns while `equity.segments` is hidden. */
export type SegmentRow = {
  company_slug: string;
  company_name: string;
  currency: "INR" | "USD";
  fy_label: string;
  period_start: string;
  period_end: string;
  line_no: number;
  reporting: "single" | "multi";
  state: "ok" | "single_segment" | null;
  description: string | null;
  revenue: Num;
  share_of_total_pct: Num;
  source_key: string;
};

/** api.company_valuation (0024): a company's latest run of each kind. `status` is null while the model fields are hidden; `inputs` is the run's stored inputs. */
export type CompanyValuationRow = {
  slug: string;
  name: string;
  market: "IN" | "US";
  currency: "INR" | "USD";
  valuation_family: string | null;
  kind: "reverse_dcf" | "implied_roe" | "dcf_default";
  as_of: string;
  status: "solved" | "no_solution" | "not_applicable" | null;
  state: "value" | "held" | "not_applicable";
  reason: string | null;
  price: Num;
  result: Num;
  result_label: string | null;
  delivered: Num;
  delivered_reason: string | null;
  inputs: Record<string, unknown> | null;
  model_version: string | null;
  source_key: string;
  /** Optional during rollout of FQ-01; null when held or ineligible. Never rendered. */
  revision_key?: string | null;
};

/** api.priced_in_operating and api.priced_in_lenders (0024): one row per company, latest run. Ranked by gap (implied minus delivered); `gap_rank` is null for a held-back or N/A row, whose `reason` says why. Operating: growth as a fraction a year; lenders: ROE as a fraction. */
export type PricedInRow = {
  slug: string;
  name: string;
  short_name: string | null;
  nse_symbol: string | null;
  market: "IN" | "US";
  currency: "INR" | "USD";
  peer_group_key: string | null;
  valuation_family: string | null;
  as_of: string;
  state: "value" | "held" | "not_applicable";
  reason: string | null;
  implied: Num;
  delivered: Num;
  gap: Num;
  delivered_years: Num;
  delivered_reason: string | null;
  label: string | null;
  gap_rank: Num;
  source_key: string;
  /** A US company's ticker (0041); null for India. */
  ticker?: string | null;
};

/** api.valuation_scenarios (0024): one stored cell of the latest default run's grid (growth × EBIT margin × WACC, fractions). */
export type ValuationScenarioRow = {
  slug: string;
  name: string;
  market: "IN" | "US";
  currency: "INR" | "USD";
  as_of: string;
  growth: Num;
  ebit_margin: Num;
  wacc: Num;
  value_per_share: Num;
  state: "value" | "held" | "not_applicable";
  reason: string | null;
  label: string | null;
  /** Opaque revision of the grid parent and its own stored terminal assumption (FQ-01). */
  revision_key?: string | null;
  terminal_growth_assumption?: Record<string, unknown> | null;
  scenario_axes?: Record<string, unknown> | null;
};

/** api.rate_decision_stats (0026): per company or peer group, bank, decision class and window: the excess-move statistics. Every figure is null while the field `equity.rate_sensitivity` is hidden; the statistics are null where n < 5 (the moves are listed instead). Excess moves are in percentage points of price change, excluding dividends. */
export type RateDecisionStatRow = {
  subject_kind: "company" | "peer_group";
  subject_key: string;
  subject_name: string;
  bank: "fed" | "rbi";
  decision: "cut" | "hold" | "hike";
  window_key: "d1" | "d5";
  n: number | null;
  mean_excess_pct: Num;
  median_excess_pct: Num;
  p25_excess_pct: Num;
  p75_excess_pct: Num;
  /** A fraction, 0 to 1. */
  share_positive: Num;
  attribution: string | null;
};

/** api.rate_decision_moves (0026): one move per company (or peer group) and rate decision since 1 Jan 2019, per window. Percent, excluding dividends. */
export type RateDecisionMoveRow = {
  subject_kind: "company" | "peer_group";
  subject_key: string;
  subject_name: string;
  currency: "INR" | "USD" | null;
  bank: "fed" | "rbi";
  event_slug: string;
  meeting_date: string;
  decision: "cut" | "hold" | "hike";
  policy_change_bps: number | null;
  window_key: "d1" | "d5";
  pre_date: string | null;
  post_date: string | null;
  own_change_pct: Num;
  nifty_change_pct: Num;
  excess_pct: Num;
  members: number | null;
  attribution: string | null;
};

/** api.results_moves (0044): one row per company, results filing (from 1 Jan 2025) and window, with the company's move, the Nifty 50's and the excess; a left-out window has no figure and a reason. Percent, excluding dividends. No row while equity.results_move is hidden. */
export type ResultsMoveRow = {
  company_slug: string;
  company_name: string;
  currency: "INR" | "USD";
  results_slug: string;
  /** The earnings call linked to the results filing; null when no call is. */
  call_slug: string | null;
  fiscal_label: string | null;
  /** The release (dissemination) time. */
  occurs_at: string;
  window_key: "d1" | "d5";
  pre_date: string | null;
  post_date: string | null;
  own_change_pct: Num;
  nifty_change_pct: Num;
  excess_pct: Num;
  left_out_reason: "waiting" | "held_factor" | "dividend" | "no_price" | "dates_differ" | "no_index" | null;
  attribution: string | null;
};

/** api.rate_cycles (0026): each bank's rate cycles (two or more moves in one direction). */
export type RateCycleRow = {
  bank: "fed" | "rbi";
  bank_name: string;
  cycle_slug: string;
  direction: "easing" | "tightening" | null;
  first_decision_on: string | null;
  last_decision_on: string | null;
  status: string | null;
  moves: number | null;
  total_change_bps: number | null;
  rule_version: number | null;
};

/** api.company_rate_cycles (0026): a company's move over each rate cycle's span, the Nifty 50's and the excess (percent). */
export type CompanyRateCycleRow = {
  company_slug: string;
  company_name: string;
  currency: "INR" | "USD";
  bank: "fed" | "rbi";
  cycle_slug: string;
  direction: "easing" | "tightening" | null;
  status: string | null;
  is_ongoing: boolean | null;
  pre_date: string | null;
  post_date: string | null;
  own_change_pct: Num;
  nifty_change_pct: Num;
  excess_pct: Num;
  attribution: string | null;
};

type View<Row> = { Row: Row; Relationships: [] };

/** api.earnings_calls (0029): one row per published earnings call; counts and output ids are null while their field is held back. */
export type EarningsCallRow = {
  company_slug: string;
  company_name: string;
  short_name: string | null;
  call_slug: string;
  fiscal_label: string;
  period_end: string | null;
  season_key: string | null;
  call_date: string | null;
  call_date_source: string | null;
  filed_at: string | null;
  exchange: string | null;
  route: string | null;
  status: string;
  official_url: string | null;
  transcript_document_id: number | null;
  summary_output_id: number | null;
  summary_state: "available" | "held_back" | "not_generated";
  figures_output_id: number | null;
  target_count: number | null;
  stated_figure_count: number | null;
  unknown_role_share: number | null;
  roles_partial: boolean | null;
  unattributed_targets: number | null;
  is_newest: boolean;
  is_latest_stored: boolean;
  is_default: boolean;
};

/**
 * api.remarks_changes (0036, #388): one row per earnings call with a previous call; how much of the opening remarks' wording changed.
 * No row while field policy `equity.remarks_change` is hidden. `pairs` is the stored jsonb: at most 5 pairs, each side at most 400
 * characters; read it only through lib/equity/remarks.ts.
 */
export type RemarksChangeRow = {
  company_slug: string;
  call_slug: string;
  fiscal_label: string;
  period_end: string | null;
  filed_at: string | null;
  exchange: string | null;
  base_call_slug: string;
  base_fiscal_label: string;
  base_period_end: string | null;
  words_base: number;
  words_new: number;
  words_added: number;
  words_removed: number;
  /** A fraction, 0 to 1: the share of the wording unchanged (numbers masked). */
  similarity: number;
  new_speakers: string[];
  label: "largely_rewritten" | "new_speaker" | null;
  pairs: unknown;
  policy_label: string | null;
};

/**
 * api.call_tone (0045): one row per published call that has a tone score (Spec 02B §5.7). Empty while ai.call_tone is hidden. The mean is
 * on a -2 to +2 scale; the change fields are null where either call is held or the previous call is not published. No transcript text:
 * the evidence quotes come through api.ai_outputs (content.evidence) and api.ai_citations.
 */
export type CallToneRow = {
  company_slug: string;
  call_slug: string;
  fiscal_label: string;
  period_end: string | null;
  call_date: string | null;
  filed_at: string | null;
  exchange: string | null;
  ai_output_id: number | null;
  n: number | null;
  mean: number | null;
  sd: number | null;
  opening_n: number | null;
  opening_mean: number | null;
  answers_n: number | null;
  answers_mean: number | null;
  prev_call_slug: string | null;
  prev_fiscal_label: string | null;
  delta: number | null;
  se_delta: number | null;
  change: "more_positive" | "more_negative" | "little_changed" | null;
  held_reason: string | null;
  rule_version: string;
  policy_label: string | null;
};

/** api.call_figures (0029): a target (kind 'target') or a figure management stated (kind 'stated') on a call, with its quote's page. */
export type CallFigureRow = {
  kind: "target" | "stated";
  company_slug: string;
  call_slug: string;
  fiscal_label: string;
  metric: string;
  metric_label: string | null;
  metric_text: string | null;
  figure_kind: string | null;
  value: number | null;
  low: number | null;
  high: number | null;
  unit: string | null;
  direction: string | null;
  comparison: string | null;
  period_text: string | null;
  period_kind: string | null;
  period_start: string | null;
  period_end: string | null;
  basis: string | null;
  growth_basis: string | null;
  scope_text: string | null;
  speaker_role: "management" | "unknown";
  ai_output_id: number;
  citation_no: number;
  page_first: number | null;
  page_last: number | null;
  page_url: string | null;
  extraction_label: string | null;
};

/** api.earnings_latest (0029), the columns the tab reads: the window the transcript discovery covered, on a `none_found` row. */
export type EarningsLatestRow = {
  company_slug: string;
  status: string;
  window_from: string | null;
  window_to: string | null;
};

/** api.earnings_latest (0029), the columns /earnings reads: a company's newest published call, or status `none_found` with the window covered. */
export type EarningsListRow = EarningsLatestRow & {
  company_name: string;
  short_name: string | null;
  call_slug: string | null;
  fiscal_label: string | null;
  call_date: string | null;
  filed_at: string | null;
  exchange: string | null;
  route: string | null;
  summary_state: "available" | "held_back" | "not_generated" | null;
  roles_partial: boolean | null;
};

/**
 * api.call_guidance (0027, 0028, 0048): one row per guidance target management stated on a call; the outcome columns are null while
 * equity.guidance_outcome is hidden, and is_first, revision, counted, first_call_slug and first_stated_on also while equity.guidance_hit_rate is.
 */
export type CallGuidanceRow = {
  company_slug: string;
  company_name: string;
  short_name: string | null;
  call_slug: string;
  fiscal_label: string;
  call_date: string | null;
  metric: string;
  metric_label: string | null;
  kind: string | null;
  value: number | null;
  low: number | null;
  high: number | null;
  unit: string | null;
  direction: string | null;
  comparison: string | null;
  period_text: string | null;
  period_kind: string | null;
  target_start: string | null;
  target_end: string | null;
  basis: string | null;
  growth_basis: string | null;
  scope_text: string | null;
  vintage_date: string | null;
  ai_output_id: number;
  citation_no: number;
  not_scored_reason: string | null;
  extraction_label: string | null;
  outcome_label: string | null;
  is_first: boolean | null;
  revision: "first" | "raised" | "cut" | "reiterated" | "restated" | null;
  counted: boolean | null;
  outcome: "delivered" | "missed" | "pending" | "not_scored" | null;
  relation: "within" | "above" | "below" | "at_or_past" | "short_of" | "moved_as_said" | "moved_against" | null;
  actual: number | null;
  reason: string | null;
  first_call_slug: string | null;
  first_stated_on: string | null;
};

/** api.guidance_hit_rates (0027, 0028, 0048): delivered and missed counts per scope; `rate` is null below 5 scored targets; no rows while equity.guidance_hit_rate is hidden. */
export type GuidanceHitRateRow = {
  scope: "company" | "peer_group" | "nifty50";
  scope_key: string;
  scope_label: string;
  delivered: number;
  missed: number;
  n: number;
  rate: number | null;
  first_stated_from: string | null;
  periods_to: string | null;
  outcome_label: string | null;
};

/** api.earnings_latest (0029): the count of a company's forward-looking statements by speakers whose role couldn't be read; null while the figures are held back. */
export type UnattributedRow = { company_slug: string; unattributed_targets_all: number | null };

/** api.citation_pages (0029): the PDF page(s) of a verified transcript citation; no row where the document has no page map. */
export type CitationPageRow = {
  ai_output_id: number;
  citation_no: number;
  page_first: number;
  page_last: number;
  page_url: string;
};

// IPO tracker. The database views (0064) match these rows name for name.
// Dates are YYYY-MM-DD. Instants (`book_as_on`, `as_on`) are ISO 8601 with an offset. Money is full rupees.
// `return_listing`, `excess_nifty_ipo` and `excess_nifty_50` are measured from the first day's closing price.
// `return_issue` is measured from the issue price. `now_symbol` is set only when the symbol changed.
// `last_traded` is set only when the company no longer trades. Listing gains and returns are fractions (0.2 is 20%).

/** api.ipos: one mainboard IPO. The list page reads this view and no other IPO view. */
export type IpoRow = {
  slug: string;
  company: string;
  symbol: string | null;
  status: "upcoming" | "open" | "closed" | "listed";
  open_date: string;
  close_date: string;
  listing_date: string | null;
  price_low: Num;
  price_high: Num;
  issue_price: Num;
  lot_size: Num;
  issue_rupees: Num;
  industry: string | null;
  total_times: Num;
  times_derived: boolean;
  book_state: "final" | "live" | "held" | "none";
  book_as_on: string | null;
  listing_gain_open: Num;
  listing_gain_close: Num;
  listing_note: string | null;
  return_listing: Num;
  return_issue: Num;
  return_date: string | null;
  excess_nifty_ipo: Num;
  excess_nifty_50: Num;
  return_note: string | null;
  now_symbol: string | null;
  last_traded: string | null;
};

/** api.ipo: one IPO's offer terms, dates and prospectus. The issue page reads this; the list does not. */
export type IpoDetailRow = IpoRow & {
  isin: string | null;
  exchanges: string[];
  registrar: string | null;
  lead_managers: string | null;
  face_value: Num;
  split_kind: "both" | "fresh_only" | "ofs_only" | "not_stated" | "no_text";
  fresh_shares: Num;
  fresh_rupees: Num;
  ofs_shares: Num;
  ofs_rupees: Num;
  allotment_date: string | null;
  refund_date: string | null;
  demat_date: string | null;
  prospectus_url: string | null;
  prospectus_source: "NSE" | "SEBI" | null;
  company_slug: string | null;
};

/** api.ipo_subscription: one category of one day's book. */
export type IpoSubscriptionRow = {
  slug: string;
  book_date: string;
  as_on: string | null;
  is_final: boolean;
  sort: number;
  category: string;
  label: string;
  offered: Num;
  bid: Num;
  times: Num;
  times_derived: boolean;
};

/** api.ipo_returns: one horizon of one IPO, from the issue price or the first day's close. */
export type IpoReturnRow = {
  slug: string;
  base: "issue" | "listing_close";
  on_date: string | null;
  horizon: "m1" | "m3" | "m6" | "y1" | "y2" | "y3" | "y4" | "y5" | "latest";
  state: "ok" | "pending" | "ended" | "missing" | "held" | "no_issue_price";
  value: Num;
  nifty_ipo: Num;
  nifty_50: Num;
  excess_nifty_ipo: Num;
  excess_nifty_50: Num;
};

/** api.ipo_prices: one close, daily or weekly, and the relative lines beside it. `close` is a price, never null. */
export type IpoPriceRow = {
  slug: string;
  trade_date: string;
  close: number;
  is_weekly: boolean;
  rel: Num;
  nifty_ipo_rel: Num;
  nifty_50_rel: Num;
};

/** One year of api.ipo_years. */
export type IpoYear = {
  year: 1 | 2 | 3 | 4 | 5;
  on_date: string | null;
  state: IpoReturnRow["state"];
  value: Num;
  from_issue: Num;
  nifty_50: Num;
  excess_nifty_50: Num;
};

/** api.ipo_years: an IPO's issue and listing prices and each year since. */
export type IpoYearsRow = {
  slug: string;
  company: string;
  symbol: string | null;
  now_symbol: string | null;
  listing_date: string;
  industry: string | null;
  issue_price: Num;
  listing_close: Num;
  last_traded: string | null;
  note: string | null;
  years: IpoYear[];
};

/** api.ipo_horizon_stats: how a year's IPOs have done, already aggregated. */
export type IpoHorizonStatRow = {
  key: string;
  sort: number;
  year: 1 | 2 | 3 | 4 | 5;
  issues: number;
  n: number;
  ended: number;
  mean: Num;
  median: Num;
  median_nifty_50: Num;
  median_excess: Num;
  share_ahead: Num;
  share_below_listing: Num;
  share_below_issue: Num;
};

/** api.ipo_lead: the share ahead of the Nifty 50 at each year from 2 on. */
export type IpoLeadRow = {
  group: "ahead" | "behind";
  year: 2 | 3 | 4 | 5;
  n: number;
  ended: number;
  share_ahead: Num;
  median_excess: Num;
};

/** api.ipo_stats: a year's or a size bucket's listing-day record. `money` is full rupees. */
export type IpoStatRow = {
  kind: "year" | "bucket";
  key: string;
  sort: number;
  issues: number;
  money: Num;
  money_issues: number;
  n_gain: number;
  median_open: Num;
  median_close: Num;
  share_below_open: Num;
  share_below_close: Num;
};

/** api.ipo_pipeline: one company in one section of the offer pipeline. */
export type IpoPipelineRow = {
  as_on: string;
  section: "under_process" | "clarification" | "exchange_approval" | "other_regulators" | "abeyance" | "observations";
  position: number;
  company: string;
  lead_manager: string;
  issue_type: string;
  received_on: string;
  last_text: string | null;
  last_on: string | null;
  pdf_url: string;
};

/** The slice of the `api` schema typed so far, for supabase-js: the shell's views (C2), the policy pages' (A1, C3, C4, Pass 1b). */
/** api.stock_pay (0065, 0067): US companies, one row per fiscal year. A blank figure was not filed or is held with its reason;
 * the `_3y` totals are set on a row only where it and the two years before are consecutive and hold the figure. */
export type StockPayRow = {
  slug: string;
  market: "IN" | "US";
  currency: "INR" | "USD";
  period_start: string | null;
  period_end: string;
  operating_income: Num;
  stock_pay: Num;
  before_stock_pay: Num;
  buyback_cash: Num;
  shares_repurchased: Num;
  share_change: Num;
  share_basis: "year_end" | "cover_page" | null;
  shares_before_later_split: boolean;
  share_change_held_reason: string | null;
  buyback_offset: Num;
  buyback_offset_held_reason: string | null;
  operating_income_3y: Num;
  stock_pay_3y: Num;
  before_stock_pay_3y: Num;
  buyback_cash_3y: Num;
  shares_repurchased_3y: Num;
  share_change_3y: Num;
  buyback_offset_3y: Num;
  filed_at: string | null;
  filing_date?: string | null;
  source_url: string | null;
  source_key: string | null;
};

/** api.india_actuals (0069): a CPI month or GDP quarter, year on year in percent, as MoSPI first published it. */
export type IndiaActualRow = {
  variable: "cpi" | "gdp";
  period_start: string;
  period_end: string;
  value: number;
  released_on: string;
  release_url: string;
  base_year: string;
  attribution: string;
};

/** api.budget (migration 0072): one line of one Union Budget. Amounts are rupees crore. A side that is held back is null
 * throughout, and so is the change. `line` is a headline key, or a ministry's name as the papers print it. */
export type BudgetRow = {
  budget_year: string;
  kind: "headline" | "ministry";
  line: string;
  position: number;
  be_amount: number | null;
  re_amount: number | null;
  change: number | null;
  change_fraction: number | null;
  be_share_of_gdp: number | null;
  re_share_of_gdp: number | null;
  be_paper: string | null;
  be_page: number | null;
  be_last_page: number | null;
  re_paper: string | null;
  re_page: number | null;
  re_last_page: number | null;
  re_derived: boolean;
};

export type ApiDatabase = {
  api: {
    Tables: { [_ in never]: never };
    Views: {
      series_latest: View<SeriesLatestRow>;
      series: View<SeriesRow>;
      next_meetings: View<NextMeetingRow>;
      task_freshness: View<TaskFreshnessRow>;
      observation_steps: View<ObservationStepRow>;
      observations: View<ObservationRow>;
      policy_meetings: View<PolicyMeetingRow>;
      policy_rate_settings: View<PolicyRateSettingDetailRow>;
      document_chunks: View<DocumentChunkRow>;
      document_diffs: View<DocumentDiffRow>;
      forecasts: View<ForecastRow>;
      india_actuals: View<IndiaActualRow>;
      policy_votes: View<PolicyVoteRow>;
      documents: View<DocumentRow>;
      ai_outputs: View<AiOutputRow>;
      ai_citations: View<AiCitationRow>;
      field_policy: View<FieldPolicyRow>;
      market_reactions: View<MarketReactionRow>;
      quality_summary: View<QualitySummaryRow>;
      eval_summary: View<EvalSummaryRow>;
      screener: View<ScreenerRow>;
      index_members: View<IndexMemberRow>;
      companies: View<CompanyRow>;
      company_prices: View<CompanyPriceRow>;
      company_metrics: View<CompanyMetricRow>;
      peer_comps: View<PeerCompRow>;
      company_financials: View<CompanyFinancialRow>;
      stock_pay: View<StockPayRow>;
      company_corporate_actions: View<CorporateActionRow>;
      company_promoter_holding: View<PromoterHoldingRow>;
      segment_changes: View<SegmentChangeRow>;
      kpi_changes: View<KpiChangeRow>;
      value_chain: View<ValueChainRow>;
      value_chain_products: View<ValueChainProductRow>;
      value_chain_group: View<ValueChainGroupRow>;
      related_party_top: View<RelatedPartyTopRow>;
      value_chain_peers: View<ValueChainPeerRow>;
      segments: View<SegmentRow>;
      company_valuation: View<CompanyValuationRow>;
      valuation_scenarios: View<ValuationScenarioRow>;
      priced_in_operating: View<PricedInRow>;
      priced_in_lenders: View<PricedInRow>;
      rate_decision_stats: View<RateDecisionStatRow>;
      rate_decision_moves: View<RateDecisionMoveRow>;
      results_moves: View<ResultsMoveRow>;
      rate_cycles: View<RateCycleRow>;
      company_rate_cycles: View<CompanyRateCycleRow>;
      earnings_calls: View<EarningsCallRow>;
      call_figures: View<CallFigureRow>;
      remarks_changes: View<RemarksChangeRow>;
      call_tone: View<CallToneRow>;
      earnings_latest: View<EarningsListRow & UnattributedRow>;
      citation_pages: View<CitationPageRow>;
      call_guidance: View<CallGuidanceRow>;
      guidance_hit_rates: View<GuidanceHitRateRow>;
      budget: View<BudgetRow>;
      ipos: View<IpoRow>;
      ipo: View<IpoDetailRow>;
      ipo_subscription: View<IpoSubscriptionRow>;
      ipo_returns: View<IpoReturnRow>;
      ipo_prices: View<IpoPriceRow>;
      ipo_years: View<IpoYearsRow>;
      ipo_horizon_stats: View<IpoHorizonStatRow>;
      ipo_lead: View<IpoLeadRow>;
      ipo_stats: View<IpoStatRow>;
      ipo_pipeline: View<IpoPipelineRow>;
    };
    Functions: { [_ in never]: never };
  };
};
