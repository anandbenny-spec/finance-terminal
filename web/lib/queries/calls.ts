// web/lib/queries/calls.ts: what the company page's Earnings calls tab reads (2B-19, #182; Spec 02B §13.6, §13.7), from the
// `api` views of migration 0029 with the browser key only. Every list goes through readAll (an exact count against the Data
// API's 1,000-row cap, CLAUDE.md §6). Nothing here reads a transcript's text: a quote arrives only as a verified citation's
// (api.ai_citations), at most 400 characters. A failed read leaves the tab in its error state; the reason goes to the log.
import type { SupabaseClient } from "@supabase/supabase-js";
import { cacheLife, cacheTag } from "next/cache";
import { selectCall } from "@/lib/equity/calls";
import { RESULTS_FIELD } from "@/lib/equity/resultsMoves";
import { guidanceFiguresOpen, guidanceHitRateOpen, unattributedAll } from "@/lib/equity/guidance";
import { REMARKS_FIELD } from "@/lib/equity/remarks";
import { toneOpen } from "@/lib/equity/tone";
import type { AiCitationRow, ResultsMoveRow, AiOutputRow, ApiDatabase, CallFigureRow, CallToneRow, CallGuidanceRow, RemarksChangeRow, CitationPageRow, GuidanceHitRateRow, EarningsCallRow, EarningsLatestRow, EarningsListRow, FieldPolicyRow } from "@/lib/queries/api";
import { readFieldPolicy } from "@/lib/queries/policy";
import { readNiftyAttribution } from "@/lib/queries/rate";
import { readAll } from "@/lib/queries/read";
import { publicClient } from "@/lib/supabase/public";

type Db = SupabaseClient<ApiDatabase, "api">;

const CALL_COLUMNS =
  "company_slug, company_name, short_name, call_slug, fiscal_label, period_end, season_key, call_date, call_date_source, filed_at, exchange, route, status, official_url, transcript_document_id, summary_output_id, summary_state, figures_output_id, target_count, stated_figure_count, unknown_role_share, roles_partial, unattributed_targets, is_newest, is_latest_stored, is_default";
const FIGURE_COLUMNS =
  "kind, company_slug, call_slug, fiscal_label, metric, metric_label, metric_text, figure_kind, value, low, high, unit, direction, comparison, period_text, period_kind, period_start, period_end, basis, growth_basis, scope_text, speaker_role, ai_output_id, citation_no, page_first, page_last, page_url, extraction_label";
const OUTPUT_COLUMNS = "id, task, document_id, event_slug, scope, body, output_label, content, display_label, model, created_at";
const CITATION_COLUMNS = "ai_output_id, citation_no, claim_path, document_id, document_title, source_url, char_start, char_end, quote, text_public";

const GUIDANCE_COLUMNS =
  "company_slug, company_name, short_name, call_slug, fiscal_label, call_date, metric, metric_label, kind, value, low, high, unit, direction, comparison, period_text, period_kind, target_start, target_end, basis, growth_basis, scope_text, vintage_date, ai_output_id, citation_no, not_scored_reason, extraction_label, outcome_label, is_first, revision, counted, outcome, relation, actual, reason, first_call_slug, first_stated_on";

/** What readGuidanceRecord reads for the Guidance record panel (2B-19b, #267): the company's guidance rows, its hit-rate row (null while equity.guidance_hit_rate is hidden, #532), and their quotes' citations and pages. */
export type GuidanceRecordReads = {
  rows: CallGuidanceRow[];
  rate: GuidanceHitRateRow | null;
  citations: AiCitationRow[];
  pages: CitationPageRow[];
};

/** What the panel renders: those reads and the count left out, which readCallsTab derives from the calls it read (#342). */
export type GuidanceRecordData = GuidanceRecordReads & {
  /** The company's statements by speakers whose role couldn't be read (what api.earnings_latest.unattributed_targets_all gave before #342): null while the figures are held back. */
  unattributed: number | null;
};

/**
 * The results-day moves (#471): not read while equity.results_move is hidden (today's reads stay as they are; the merge is safe
 * before migration 0044 reaches production); the company's rows once it is shown or labelled; "error" when that one read failed,
 * which holds back only this panel (#328).
 */
export type ResultsMovesRead = { state: "hidden" } | { state: "error" } | { state: "ok"; rows: ResultsMoveRow[]; niftyAttribution: string | null };

/**
 * The Tone panel's reads (#482): not made while ai.call_tone is hidden (today's reads stay as they are, so the merge is safe before migration
 * 0045 reaches production); the company's api.call_tone rows once it is shown or labelled, with the selected call's output, citations and
 * pages for its evidence; "error" when those reads failed, which holds back only this panel (#328).
 */
export type ToneRead =
  | { state: "hidden" }
  | { state: "error" }
  | { state: "ok"; rows: CallToneRow[]; output: AiOutputRow | null; citations: AiCitationRow[]; pages: CitationPageRow[] };

export type CallsTabData = {
  calls: EarningsCallRow[];
  selected: EarningsCallRow | null;
  policies: FieldPolicyRow[];
  /** The selected call's summary output, when the view gives one (its field is shown or labelled). */
  summary: AiOutputRow | null;
  figures: CallFigureRow[];
  /** The verified citations of the summary's and the figures' outputs. */
  citations: AiCitationRow[];
  pages: CitationPageRow[];
  /** The Guidance record panel's rows (company-wide, not the selected call's); null when its own reads failed (#328), and the panel then says so. */
  guidance: GuidanceRecordData | null;
  /** The results-day moves panel's rows (company-wide; the panel picks the selected call's). */
  results: ResultsMovesRead;
  /** The Tone panel's reads (company-wide rows, the selected call's evidence); "hidden" without a read while the field is hidden. */
  tone: ToneRead;
  /** api.remarks_changes for this company, every call (#388); null when its own read failed, and the panel then says so. Empty while the field is hidden. */
  remarks: RemarksChangeRow[] | null;
  /** With no call: the company's earnings_latest row, whose window says what the transcript discovery covered. */
  latest: EarningsLatestRow | null;
};

export async function readCompanyCalls(db: Db, slug: string): Promise<EarningsCallRow[]> {
  return readAll<EarningsCallRow>("api.earnings_calls", (from, to) =>
    db
      .from("earnings_calls")
      .select(CALL_COLUMNS, { count: "exact" })
      .eq("company_slug", slug)
      .order("period_end", { ascending: false })
      .order("call_slug")
      .range(from, to),
  );
}

const RESULTS_COLUMNS =
  "company_slug, company_name, currency, results_slug, call_slug, fiscal_label, occurs_at, window_key, pre_date, post_date, own_change_pct, nifty_change_pct, excess_pct, left_out_reason, attribution";

/** The company's rows of api.results_moves, read whole against the exact count, filtered to the company (the view answers well inside anon's 3 s that way). */
export async function readResultsMoves(db: Db, slug: string): Promise<ResultsMoveRow[]> {
  return readAll<ResultsMoveRow>("api.results_moves", (from, to) =>
    db
      .from("results_moves")
      .select(RESULTS_COLUMNS, { count: "exact" })
      .eq("company_slug", slug)
      .order("occurs_at")
      .order("results_slug")
      .order("window_key")
      .range(from, to),
  );
}

const REMARKS_COLUMNS =
  "company_slug, call_slug, fiscal_label, period_end, filed_at, exchange, base_call_slug, base_fiscal_label, base_period_end, words_base, words_new, words_added, words_removed, similarity, new_speakers, label, pairs, policy_label";

/** The company's opening-remarks comparisons (#388): one row per call with a previous call, read whole against the exact count. */
export async function readRemarksChanges(db: Db, slug: string): Promise<RemarksChangeRow[]> {
  return readAll<RemarksChangeRow>("api.remarks_changes", (from, to) =>
    db
      .from("remarks_changes")
      .select(REMARKS_COLUMNS, { count: "exact" })
      .eq("company_slug", slug)
      .order("period_end", { ascending: false })
      .order("call_slug")
      .range(from, to),
  );
}

/** Reads the moves only when the field is shown or labelled; a failed read is logged and holds back only the panel. */
async function readResults(db: Db, slug: string, policies: readonly FieldPolicyRow[]): Promise<ResultsMovesRead> {
  const policy = policies.find((p) => p.field_key === RESULTS_FIELD);
  if (!policy || policy.status === "hidden") return { state: "hidden" };
  try {
    // One after the other, as every read of the tab is (#620).
    const rows = await readResultsMoves(db, slug);
    const niftyAttribution = await readNiftyAttribution(db);
    return { state: "ok", rows, niftyAttribution };
  } catch (error) {
    console.error(`[company] ${slug} results moves read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { state: "error" };
  }
}

const TONE_COLUMNS =
  "company_slug, call_slug, fiscal_label, period_end, call_date, filed_at, exchange, ai_output_id, n, mean, sd, opening_n, opening_mean, answers_n, answers_mean, prev_call_slug, prev_fiscal_label, delta, se_delta, change, held_reason, rule_version, policy_label";

/** The company's rows of api.call_tone, read whole against the exact count, filtered to the company (the view answers well inside anon's 3 s that way). */
export async function readCallTone(db: Db, slug: string): Promise<CallToneRow[]> {
  return readAll<CallToneRow>("api.call_tone", (from, to) =>
    db
      .from("call_tone")
      .select(TONE_COLUMNS, { count: "exact" })
      .eq("company_slug", slug)
      .order("period_end", { ascending: false })
      .order("call_slug")
      .range(from, to),
  );
}

export async function readCallFigures(db: Db, slug: string, call: string): Promise<CallFigureRow[]> {
  return readAll<CallFigureRow>("api.call_figures", (from, to) =>
    db
      .from("call_figures")
      .select(FIGURE_COLUMNS, { count: "exact" })
      .eq("company_slug", slug)
      .eq("call_slug", call)
      .order("kind")
      .order("period_end")
      .order("metric")
      .order("citation_no")
      .range(from, to),
  );
}

export async function readOutputCitations(db: Db, ids: readonly number[]): Promise<AiCitationRow[]> {
  if (ids.length === 0) return [];
  return readAll<AiCitationRow>(`api.ai_citations of outputs ${ids.join(",")}`, (from, to) =>
    db
      .from("ai_citations")
      .select(CITATION_COLUMNS, { count: "exact" })
      .in("ai_output_id", [...ids])
      .order("ai_output_id")
      .order("citation_no")
      .range(from, to),
  );
}

export async function readOutputPages(db: Db, ids: readonly number[]): Promise<CitationPageRow[]> {
  if (ids.length === 0) return [];
  return readAll<CitationPageRow>(`api.citation_pages of outputs ${ids.join(",")}`, (from, to) =>
    db
      .from("citation_pages")
      .select("ai_output_id, citation_no, page_first, page_last, page_url", { count: "exact" })
      .in("ai_output_id", [...ids])
      .order("ai_output_id")
      .order("citation_no")
      .range(from, to),
  );
}

/** A field the panels show (CallsTab's rule): it has a row and its status isn't hidden. No row means hidden (fails closed). */
function open(policies: readonly FieldPolicyRow[], key: string): boolean {
  const p = policies.find((x) => x.field_key === key);
  return p !== undefined && p.status !== "hidden";
}

/** The Guidance record panel shows rows only when the figures and their outcomes are both released (CallsTab's GuidanceRecord); otherwise it says "held back" and reads nothing (#516). */
export const GUIDANCE_OUTCOME_FIELD = "equity.guidance_outcome";
export function guidanceRecordOpen(policies: readonly FieldPolicyRow[]): boolean {
  return guidanceFiguresOpen(policies) && open(policies, GUIDANCE_OUTCOME_FIELD);
}

/** The record while it is held back: nothing read, nothing to show (the panel's held note doesn't use it). */
const HELD_RECORD: GuidanceRecordReads = { rows: [], rate: null, citations: [], pages: [] };

/**
 * The company's guidance rows and hit rate (#267). Every list is read whole against the exact count. Their quotes' citations and pages
 * are read by readCallsTab with the selected call's (#516). The count left out is not read here: api.earnings_latest builds every call
 * of every company to give it (#329), so readCallsTab derives it from the calls it already holds (#342). The hit rate is read only
 * when `withRate` (equity.guidance_hit_rate shown or labelled, #532): while that key is hidden the view has no rows, so nothing is asked.
 */
export async function readGuidanceRecord(db: Db, slug: string, withRate = true): Promise<Pick<GuidanceRecordReads, "rows" | "rate">> {
  // One read after the other (#620): the tab never has two of its reads in flight at once.
  const rows = await readAll<CallGuidanceRow>("api.call_guidance", (from, to) =>
    db
      .from("call_guidance")
      .select(GUIDANCE_COLUMNS, { count: "exact" })
      .eq("company_slug", slug)
      .order("target_end", { ascending: false })
      .order("metric")
      .order("call_slug")
      .order("citation_no")
      .range(from, to),
  );
  const rates = withRate
    ? await readAll<GuidanceHitRateRow>("api.guidance_hit_rates", (from, to) =>
        db
          .from("guidance_hit_rates")
          .select("scope, scope_key, scope_label, delivered, missed, n, rate, first_stated_from, periods_to, outcome_label", { count: "exact" })
          .eq("scope", "company")
          .eq("scope_key", slug)
          .order("scope_key")
          .range(from, to),
      )
    : [];
  return { rows, rate: rates[0] ?? null };
}

/** Logs a panel's failed read and gives the value that holds back only that panel (#328). */
function failed<T>(slug: string, what: string, value: T): (error: unknown) => T {
  return (error: unknown) => {
    console.error(`[company] ${slug} ${what} read failed: ${error instanceof Error ? error.message : String(error)}`);
    return value;
  };
}

const ids = (xs: ReadonlyArray<number | null | undefined>): number[] => [...new Set(xs.filter((n): n is number => n != null))].sort((a, b) => a - b);

async function readOutputs(db: Db, idList: readonly number[]): Promise<AiOutputRow[]> {
  if (idList.length === 0) return [];
  return readAll<AiOutputRow>(`api.ai_outputs ${idList.join(",")}`, (from, to) =>
    db.from("ai_outputs").select(OUTPUT_COLUMNS, { count: "exact" }).in("id", [...idList]).order("id").range(from, to),
  );
}

/**
 * The tab's reads (§13.7), in three waves (#516), and one read at a time (#620):
 *   1. the company's calls and the field policies, which every other read depends on;
 *   2. the selected call's figures, the opening-remarks rows, the guidance record, the results-day moves and the tone rows, each only
 *      while its field is released (a held field's panel says "held back" without data, so its view isn't read at all);
 *   3. one read each of the AI outputs (the summary's and the tone's), their citations and their pages, for every output the page
 *      quotes (the summary, the figures, the guidance record's rows, the tone).
 * Why one at a time (#620, measured on dev as a visitor on 17 Nov 2026): a cold tab's reads cost about 0.45 to 0.75 s of database
 * time in all, and wave 2 fired five of the dearest at once, so several tabs first-loaded together put 20 to 40 of them on the free
 * plan's shared CPU and each passed the visitor role's 3 s limit waiting its turn. In series a tab adds one statement at a time and
 * takes about as long as the sum of its reads. A failed figures read now also stops the tab before the rest of wave 2 starts, where
 * the other reads used to keep running for nothing.
 * With no published call for the company, only wave 1 and the discovery window are read. A failed calls list or policy read, or a
 * failed read of the selected call's own summary, figures or their quotes, throws (the tab's error state); every other panel fails
 * on its own (#328).
 */
export async function readCallsTab(db: Db, slug: string, call: string | undefined): Promise<CallsTabData> {
  const calls = await readCompanyCalls(db, slug);
  const policies = await readFieldPolicy(db);
  const selected = selectCall(calls, call);
  if (!selected) {
    const latest = await readAll<EarningsLatestRow>("api.earnings_latest", (from, to) =>
      db
        .from("earnings_latest")
        .select("company_slug, status, window_from, window_to", { count: "exact" })
        .eq("company_slug", slug)
        .order("company_slug")
        .range(from, to),
    );
    // No call, so none of the call's panels renders: nothing else is read (#516), and nothing here failed.
    const guidance = { ...HELD_RECORD, unattributed: unattributedAll(calls, guidanceFiguresOpen(policies)) };
    return { calls, selected, policies, summary: null, figures: [], citations: [], pages: [], guidance, results: { state: "hidden" }, tone: { state: "hidden" }, remarks: [], latest: latest[0] ?? null };
  }

  // Wave 2, one read after the other (#620). The figures come first: they are the tab's own, so a failure throws before the rest
  // starts. The guidance record and the remarks fail on their own (#328): their views have timed out when the calls list had loaded fine.
  const figures = selected.figures_output_id !== null ? await readCallFigures(db, slug, selected.call_slug) : [];
  const remarks = open(policies, REMARKS_FIELD) ? await readRemarksChanges(db, slug).catch(failed(slug, "remarks changes", null)) : [];
  const record = guidanceRecordOpen(policies)
    ? await readGuidanceRecord(db, slug, guidanceHitRateOpen(policies)).catch(failed(slug, "guidance record", null))
    : HELD_RECORD;
  const results = await readResults(db, slug, policies);
  const toneRows = toneOpen(policies) ? await readCallTone(db, slug).catch(failed(slug, "tone", null)) : null;
  const toneId = toneRows?.find((r) => r.call_slug === selected.call_slug)?.ai_output_id ?? null;

  // Wave 3: one read of each kind for every output the page quotes, one after the other (#620). The call's own outputs come first:
  // if any of these reads fails while the call has a summary or figures, the tab fails (as before #516); with neither, only the
  // record's and tone's panels do.
  const callIds = ids([selected.summary_output_id, selected.figures_output_id]);
  const recordIds = record ? ids(record.rows.map((r) => r.ai_output_id)) : [];
  const quoted = ids([...callIds, ...recordIds, toneId]);
  const outputIds = ids([selected.summary_output_id, toneId]);
  let quotes: { outputs: AiOutputRow[]; citations: AiCitationRow[]; pages: CitationPageRow[] } | null;
  try {
    const outputs = await readOutputs(db, outputIds);
    const citations = await readOutputCitations(db, quoted);
    const pages = await readOutputPages(db, quoted);
    quotes = { outputs, citations, pages };
  } catch (error) {
    if (callIds.length > 0) throw error;
    quotes = failed(slug, "quotes of the guidance record and tone", null)(error);
  }
  const of = <T extends { ai_output_id: number }>(rows: readonly T[], want: readonly number[]): T[] => rows.filter((r) => want.includes(r.ai_output_id));

  const guidance: GuidanceRecordData | null =
    record && quotes
      ? { ...record, citations: of(quotes.citations, recordIds), pages: of(quotes.pages, recordIds), unattributed: unattributedAll(calls, guidanceFiguresOpen(policies)) }
      : record === HELD_RECORD
        ? { ...HELD_RECORD, unattributed: unattributedAll(calls, guidanceFiguresOpen(policies)) }
        : null;
  const tone: ToneRead = !toneOpen(policies)
    ? { state: "hidden" }
    : toneRows === null || (toneId !== null && quotes === null)
      ? { state: "error" }
      : toneId === null
        ? { state: "ok", rows: toneRows, output: null, citations: [], pages: [] }
        : {
            state: "ok",
            rows: toneRows,
            output: quotes!.outputs.find((o) => o.id === toneId) ?? null,
            citations: of(quotes!.citations, [toneId]),
            pages: of(quotes!.pages, [toneId]),
          };
  const summary = selected.summary_output_id !== null ? (quotes!.outputs.find((o) => o.id === selected.summary_output_id) ?? null) : null;
  return {
    calls,
    selected,
    policies,
    summary,
    figures,
    citations: quotes ? of(quotes.citations, callIds) : [],
    pages: quotes ? of(quotes.pages, callIds) : [],
    guidance,
    results,
    tone,
    remarks,
    latest: null,
  };
}

const LIST_COLUMNS =
  "company_slug, company_name, short_name, call_slug, fiscal_label, call_date, filed_at, exchange, route, status, summary_state, roles_partial, window_from, window_to";

/**
 * Each India company's row of api.earnings_latest (the Nifty 50), read whole against the exact count (CLAUDE.md §6).
 * The view builds a row for every published company, so since the Dow 30 were published (#407) it also holds 30 US rows with
 * no call. US calls are out of scope (Spec 02A.1 §1) and the discovery never searched US filings, so a US row's "No transcript
 * found" would state something untrue (#636): only the slugs api.companies gives with market 'IN' are kept. Both reads run
 * together; if either fails, the list fails whole.
 */
export async function readEarningsList(db: Db): Promise<EarningsListRow[]> {
  const [india, rows] = await Promise.all([
    readAll<{ slug: string }>("api.companies (market IN)", (from, to) =>
      db.from("companies").select("slug", { count: "exact" }).eq("market", "IN").order("slug").range(from, to),
    ),
    readAll<EarningsListRow>("api.earnings_latest", (from, to) =>
      db.from("earnings_latest").select(LIST_COLUMNS, { count: "exact" }).order("company_slug").range(from, to),
    ),
  ]);
  const slugs = new Set(india.map((c) => c.slug));
  return rows.filter((r) => slugs.has(r.company_slug));
}

export type EarningsListData = { ok: true; readAt: string; rows: EarningsListRow[] } | { ok: false; readAt: string };

/** What /earnings renders: the list whole or not at all; a failed read leaves the page in its error state. */
export async function readEarningsListPage(): Promise<EarningsListData> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("equity", "earnings");
  const readAt = new Date().toISOString();
  const db = publicClient();
  if (!db) {
    console.error("[earnings] list read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { ok: false, readAt };
  }
  try {
    return { ok: true, readAt, rows: await readEarningsList(db) };
  } catch (error) {
    cacheLife("failedRead");
    console.error("[earnings] list read failed: " + (error instanceof Error ? error.message : String(error)));
    return { ok: false, readAt };
  }
}
