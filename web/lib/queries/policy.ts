// web/lib/queries/policy.ts: every chart and table query the policy pages use (A1, #6; Review 01, N2), each a named
// function with its date range.
//
// The Data API returns at most 1,000 rows per request (supabase/config.toml `max_rows`) and cuts a longer list
// without an error. So every list here goes through `readAll` (an exact count, then `.range()` pages until it holds
// that many rows, or a thrown IncompleteReadError), and no query reads a long daily series whole when a smaller view
// answers it (Arch 01 §3, "Row limit"):
// - the Fed target range comes from `api.observation_steps` (FRED DFEDTARU/L as the days they changed: a few dozen
//   rows since 2019, not ~2,850 each from `api.observations`);
// - the Fed StatRow reads both bounds from `api.policy_meetings` (F22); the ticker tape reads `api.series_latest`
//   (F24; lib/queries/shell.ts, C2);
// - a daily market series (the long-rates chart, Pass 1b) is paged in full for its range by `readDailySeries`.
//
// The functions take the client, so pages pass the browser-key client and tests pass one whose fetch stands in for
// PostgREST. They throw on any failed or incomplete read; the page shows its error state (StateNote) and the reason
// goes to the server log only. Nothing here computes a figure: every number is a row the database returned.
import type { SupabaseClient } from "@supabase/supabase-js";
import type {
  AiCitationRow,
  AiOutputRow,
  ApiDatabase,
  DocumentChunkRow,
  DocumentDiffRow,
  DocumentRow,
  ForecastRow,
  IndiaActualRow,
  FieldPolicyRow,
  MarketReactionRow,
  ObservationRow,
  ObservationStepRow,
  PolicyMeetingRow,
  PolicyRateSettingDetailRow,
  PolicyRateSettingRow,
  PolicyVoteRow,
  SeriesRow,
} from "@/lib/queries/api";
import type { StripDiff, StripDocument } from "@/lib/policy/changestrip";
import { MEASURES, type ProjectionHistoryRow, type ResolutionTitle } from "@/lib/policy/revisions";
import type { DiffPairs } from "@/lib/policy/timeline";
import { IncompleteReadError, readAll, type PageResult } from "@/lib/queries/read";

export type PolicyDb = SupabaseClient<ApiDatabase, "api">;

/** An inclusive range of calendar dates, YYYY-MM-DD at both ends. */
export type DateRange = { from: string; to: string };

/** The tracker's whole span (Spec 01 §2: every meeting from 1 Jan 2019, plus each bank's last 2018 meeting). */
export const POLICY_START = "2019-01-01";

/** The two FRED series the Fed target range is drawn from (Spec 01 §4.2, "Policy rates since 2019"). */
export const FED_TARGET_SERIES = { upper: "fred.DFEDTARU", lower: "fred.DFEDTARL" } as const;

/** The RBI instruments the repo step and the corridor band are drawn from: SDF from Apr 2022, reverse repo before. */
export const RBI_CORRIDOR_INSTRUMENTS = ["repo", "reverse_repo", "sdf", "msf"] as const;

export type Bank = "Fed" | "RBI";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function checkRange(what: string, range: DateRange): void {
  if (!ISO_DATE.test(range.from) || !ISO_DATE.test(range.to)) {
    throw new RangeError(`${what}: dates must be YYYY-MM-DD, got ${range.from} … ${range.to}`);
  }
  if (range.from > range.to) throw new RangeError(`${what}: range starts after it ends (${range.from} … ${range.to})`);
}

/** At most one row (a `.limit(1)` read): the row, or null when there is none; throws on an error. */
async function readFirst<T>(what: string, query: PromiseLike<PageResult<T>>): Promise<T | null> {
  const page = await query;
  if (page.error) throw new IncompleteReadError(what, page.error.message);
  const data = page.data ?? [];
  if (data.length > 1) throw new IncompleteReadError(what, `expected at most one row, got ${data.length}`);
  return data[0] ?? null;
}

// ------------------------------------------------------------------ Policy rates since 2019 (the chart)

const STEP_COLUMNS = "series_key, obs_date, value, is_latest";

/** One step series for a range: the step in force when the range opens (if any), then every change in it. */
export type StepSeries = { seriesKey: string; steps: ObservationStepRow[] };

async function readSteps(db: PolicyDb, seriesKey: string, range: DateRange): Promise<StepSeries> {
  const what = `api.observation_steps ${seriesKey} ${range.from}…${range.to}`;
  const [carryIn, inRange] = await Promise.all([
    readFirst<ObservationStepRow>(
      `${what} (in force on ${range.from})`,
      db
        .from("observation_steps")
        .select(STEP_COLUMNS)
        .eq("series_key", seriesKey)
        .lt("obs_date", range.from)
        .order("obs_date", { ascending: false })
        .limit(1),
    ),
    readAll<ObservationStepRow>(what, (from, to) =>
      db
        .from("observation_steps")
        .select(STEP_COLUMNS, { count: "exact" })
        .eq("series_key", seriesKey)
        .gte("obs_date", range.from)
        .lte("obs_date", range.to)
        .order("obs_date")
        .range(from, to),
    ),
  ]);
  return { seriesKey, steps: carryIn ? [carryIn, ...inRange] : inRange };
}

/**
 * The Fed target range band: FRED DFEDTARU and DFEDTARL from `api.observation_steps`, never `api.observations`
 * (N2). Each series starts with the step in force when the range opens, so the band is drawn from its first day.
 */
export async function readFedTargetSteps(
  db: PolicyDb,
  range: DateRange,
): Promise<{ upper: StepSeries; lower: StepSeries }> {
  checkRange("readFedTargetSteps", range);
  const [upper, lower] = await Promise.all([
    readSteps(db, FED_TARGET_SERIES.upper, range),
    readSteps(db, FED_TARGET_SERIES.lower, range),
  ]);
  return { upper, lower };
}

const SETTING_COLUMNS = "meeting_slug, bank, decision_date, instrument, value_pct, change_bps";

/**
 * The RBI repo step and corridor band: the rates set at each MPC meeting (`api.policy_rate_settings`), the
 * settings in force when the range opens first (the last decision before it), then every decision in the range.
 */
export async function readRbiRateSettings(db: PolicyDb, range: DateRange): Promise<PolicyRateSettingRow[]> {
  checkRange("readRbiRateSettings", range);
  const what = `api.policy_rate_settings RBI ${range.from}…${range.to}`;
  const settings = (from: string, to: string) =>
    readAll<PolicyRateSettingRow>(`${what} (${from}…${to})`, (start, end) =>
      db
        .from("policy_rate_settings")
        .select(SETTING_COLUMNS, { count: "exact" })
        .eq("bank", "RBI")
        .in("instrument", [...RBI_CORRIDOR_INSTRUMENTS])
        .gte("decision_date", from)
        .lte("decision_date", to)
        .order("decision_date")
        .order("instrument")
        .range(start, end),
    );
  const before = await readFirst<Pick<PolicyRateSettingRow, "decision_date">>(
    `${what} (in force on ${range.from})`,
    db
      .from("policy_rate_settings")
      .select("decision_date")
      .eq("bank", "RBI")
      .in("instrument", [...RBI_CORRIDOR_INSTRUMENTS])
      .lt("decision_date", range.from)
      .order("decision_date", { ascending: false })
      .limit(1),
  );
  const [carryIn, inRange] = await Promise.all([
    before ? settings(before.decision_date, before.decision_date) : Promise.resolve([]),
    settings(range.from, range.to),
  ]);
  return [...carryIn, ...inRange];
}

const MEETING_COLUMNS =
  "slug, bank, status, decision_date, decision_at, kind, is_rate_decision, meeting_no, minutes_due_on, policy_rate_pct, policy_rate_change_bps, stance, stance_display_label, dissent_count, attribution, fed_target_lower_pct, fed_target_upper_pct";

/**
 * Every held rate decision in the range, both banks, oldest first: the chart's decision markers and the history
 * table ("Every decision since 2019"). Optionally one bank only.
 */
export async function readDecisions(db: PolicyDb, range: DateRange, bank?: Bank): Promise<PolicyMeetingRow[]> {
  checkRange("readDecisions", range);
  return readAll<PolicyMeetingRow>(`api.policy_meetings ${bank ?? "both banks"} ${range.from}…${range.to}`, (from, to) => {
    let query = db
      .from("policy_meetings")
      .select(MEETING_COLUMNS, { count: "exact" })
      .eq("status", "held")
      .eq("is_rate_decision", true)
      .gte("decision_date", range.from)
      .lte("decision_date", range.to);
    if (bank) query = query.eq("bank", bank);
    return query.order("decision_date").order("slug").range(from, to);
  });
}

// ------------------------------------------------------------------ Where rates stand (the StatRow)

/**
 * A bank's latest held rate decision, for the StatRow: the Fed's target range is both bounds from
 * `api.policy_meetings` (`fed_target_lower_pct`, `fed_target_upper_pct`: F22), the RBI's repo rate is
 * `policy_rate_pct`. Null when the bank has no held decision yet; the panel then shows its empty state.
 */
export async function readLatestDecision(db: PolicyDb, bank: Bank): Promise<PolicyMeetingRow | null> {
  return readFirst<PolicyMeetingRow>(
    `api.policy_meetings latest ${bank} decision`,
    db
      .from("policy_meetings")
      .select(MEETING_COLUMNS)
      .eq("bank", bank)
      .eq("status", "held")
      .eq("is_rate_decision", true)
      .order("decision_date", { ascending: false })
      .order("slug", { ascending: false })
      .limit(1),
  );
}

// ------------------------------------------------------------------ Daily market series (paged, never cut)

/**
 * A daily series for a range, every row, from `api.observations`, paged with `.range()` against an exact count
 * (the long-rates chart, Pass 1b, joins here). Step series don't come through here: use `readFedTargetSteps`.
 */
export async function readDailySeries(db: PolicyDb, seriesKey: string, range: DateRange): Promise<ObservationRow[]> {
  checkRange("readDailySeries", range);
  return readAll<ObservationRow>(`api.observations ${seriesKey} ${range.from}…${range.to}`, (from, to) =>
    db
      .from("observations")
      .select("series_key, obs_date, value, label", { count: "exact" })
      .eq("series_key", seriesKey)
      .gte("obs_date", range.from)
      .lte("obs_date", range.to)
      .order("obs_date")
      .range(from, to),
  );
}

// ------------------------------------------------------------------ Decision-day moves (Pass 1b, #70)

const REACTION_COLUMNS =
  "meeting_slug, series_key, series_name, pre_obs_date, post_obs_date, pre_value, post_value, change, change_unit, is_surprise_measure, attribution";

/**
 * Every market reaction the database holds (api.market_reactions: about 110 decisions × 3 or 6 series), read whole
 * against an exact count (readAll), by meeting then series. The page keeps the ones for the decisions it lists.
 */
export async function readReactions(db: PolicyDb): Promise<MarketReactionRow[]> {
  return readAll<MarketReactionRow>("api.market_reactions", (from, to) =>
    db.from("market_reactions").select(REACTION_COLUMNS, { count: "exact" }).order("meeting_slug").order("series_key").range(from, to),
  );
}

/** One meeting's market reactions (api.market_reactions: at most six rows), read whole against an exact count. */
export async function readMeetingReactions(db: PolicyDb, slug: string): Promise<MarketReactionRow[]> {
  return readAll<MarketReactionRow>(`api.market_reactions ${slug}`, (from, to) =>
    db.from("market_reactions").select(REACTION_COLUMNS, { count: "exact" }).eq("meeting_slug", slug).order("series_key").range(from, to),
  );
}

// ------------------------------------------------------------------ Votes, documents and AI outputs (C3)

const VOTE_COLUMNS =
  "meeting_slug, member_slug, member_name, voted_change_bps, stance_vote, is_dissent, dissent_text, document_id, char_start, char_end";

/** Slugs per request: keeps each `in.(…)` filter's URL short (a meeting slug is 15 characters). */
const SLUGS_PER_REQUEST = 40;

/**
 * Every vote at the given meetings (api.policy_votes), by meeting then member. The slugs go in batches of 40, each
 * batch read whole (readAll), so ~110 meetings × up to 12 voters never meets the 1,000-row cut unseen.
 */
export async function readVotes(db: PolicyDb, slugs: readonly string[]): Promise<PolicyVoteRow[]> {
  const unique = [...new Set(slugs)].sort();
  const batches: string[][] = [];
  for (let i = 0; i < unique.length; i += SLUGS_PER_REQUEST) batches.push(unique.slice(i, i + SLUGS_PER_REQUEST));
  const pages = await Promise.all(
    batches.map((batch, i) =>
      readAll<PolicyVoteRow>(`api.policy_votes (batch ${i + 1} of ${batches.length})`, (from, to) =>
        db
          .from("policy_votes")
          .select(VOTE_COLUMNS, { count: "exact" })
          .in("meeting_slug", batch)
          .order("meeting_slug")
          .order("member_slug")
          .range(from, to),
      ),
    ),
  );
  return pages.flat();
}

/** The decision document of each bank: the FOMC statement, the MPC resolution. */
export const DECISION_DOC_TYPES = { Fed: "fomc_statement", RBI: "mpc_resolution" } as const;

const DOCUMENT_COLUMNS = "id, doc_type, doc_type_label, entity_slug, event_slug, title, source_url, attribution, published_at, version_no";

/** A meeting's decision document, its latest version (a changed text is a new version), or null if none is stored. */
export async function readDecisionDocument(db: PolicyDb, slug: string, bank: Bank): Promise<DocumentRow | null> {
  return readFirst<DocumentRow>(
    `api.documents decision document of ${slug}`,
    db
      .from("documents")
      .select(DOCUMENT_COLUMNS)
      .eq("event_slug", slug)
      .eq("doc_type", DECISION_DOC_TYPES[bank])
      .order("version_no", { ascending: false })
      .limit(1),
  );
}

const OUTPUT_COLUMNS = "id, task, document_id, event_slug, scope, body, output_label, content, display_label, model, created_at";

/**
 * The published output of an AI task for one target (a document, or a meeting), or null. The view lists only
 * published outputs whose field policy is shown or labelled, and the database keeps one per task and target.
 */
export async function readAiOutput(
  db: PolicyDb,
  task: string,
  target: { documentId: number } | { eventSlug: string },
): Promise<AiOutputRow | null> {
  let query = db.from("ai_outputs").select(OUTPUT_COLUMNS).eq("task", task).eq("scope", "");
  query = "documentId" in target ? query.eq("document_id", target.documentId) : query.eq("event_slug", target.eventSlug);
  return readFirst<AiOutputRow>(`api.ai_outputs ${task} ${JSON.stringify(target)}`, query.order("id").limit(1));
}

const CITATION_COLUMNS = "ai_output_id, citation_no, claim_path, document_id, document_title, source_url, char_start, char_end, quote";

/** Every verified citation of an output, by number; each quote is rebuilt from our stored text by the view. */
export async function readCitations(db: PolicyDb, outputId: number): Promise<AiCitationRow[]> {
  return readAll<AiCitationRow>(`api.ai_citations of output ${outputId}`, (from, to) =>
    db
      .from("ai_citations")
      .select(CITATION_COLUMNS, { count: "exact" })
      .eq("ai_output_id", outputId)
      .order("citation_no")
      .range(from, to),
  );
}

/** Every field policy row (a few dozen): what <Gated> decides from. A field without a row is hidden. */
export async function readFieldPolicy(db: PolicyDb): Promise<FieldPolicyRow[]> {
  return readAll<FieldPolicyRow>("api.field_policy", (from, to) =>
    db.from("field_policy").select("field_key, status, label", { count: "exact" }).order("field_key").range(from, to),
  );
}

/** Published series by key, with their source lines (the series' own attribution, else its source's). */
export async function readSeriesInfo(db: PolicyDb, keys: readonly string[]): Promise<SeriesRow[]> {
  return readAll<SeriesRow>(`api.series ${keys.join(", ")}`, (from, to) =>
    db
      .from("series")
      .select("key, name, market, attribution", { count: "exact" })
      .in("key", [...keys])
      .order("key")
      .range(from, to),
  );
}

// ------------------------------------------------------------------ The meeting page (C4)

/** A meeting by its slug, whatever its status (held, scheduled, or a 2018 baseline); null if there's none. */
export async function readMeeting(db: PolicyDb, slug: string): Promise<PolicyMeetingRow | null> {
  return readFirst<PolicyMeetingRow>(
    `api.policy_meetings ${slug}`,
    db.from("policy_meetings").select(`${MEETING_COLUMNS}, has_press_conference`).eq("slug", slug).limit(1),
  );
}

/** The bank's meetings just before and after a date (any status but cancelled), for the header's links. */
export async function readAdjacentMeetings(
  db: PolicyDb,
  bank: Bank,
  date: string,
): Promise<{ previous: PolicyMeetingRow | null; next: PolicyMeetingRow | null }> {
  const side = (before: boolean) => {
    const base = db.from("policy_meetings").select(MEETING_COLUMNS).eq("bank", bank).neq("status", "cancelled");
    return readFirst<PolicyMeetingRow>(
      `api.policy_meetings ${bank} ${before ? "before" : "after"} ${date}`,
      (before ? base.lt("decision_date", date) : base.gt("decision_date", date))
        .order("decision_date", { ascending: !before })
        .limit(1),
    );
  };
  const [previous, next] = await Promise.all([side(true), side(false)]);
  return { previous, next };
}

/** Every rate a meeting set, with its passage and cross-check note. */
export async function readMeetingSettings(db: PolicyDb, slug: string): Promise<PolicyRateSettingDetailRow[]> {
  return readAll<PolicyRateSettingDetailRow>(`api.policy_rate_settings ${slug}`, (from, to) =>
    db
      .from("policy_rate_settings")
      .select(`${SETTING_COLUMNS}, crosscheck, document_id, char_start, char_end`, { count: "exact" })
      .eq("meeting_slug", slug)
      .order("instrument")
      .range(from, to),
  );
}

/** Every document of a meeting, every version (the page keeps each type's latest). */
export async function readMeetingDocuments(db: PolicyDb, slug: string): Promise<DocumentRow[]> {
  return readAll<DocumentRow>(`api.documents of ${slug}`, (from, to) =>
    db
      .from("documents")
      .select(DOCUMENT_COLUMNS, { count: "exact" })
      .eq("event_slug", slug)
      .order("doc_type")
      .order("version_no")
      .range(from, to),
  );
}

/** One document by id, or null. */
export async function readDocument(db: PolicyDb, id: number): Promise<DocumentRow | null> {
  return readFirst<DocumentRow>(`api.documents ${id}`, db.from("documents").select(DOCUMENT_COLUMNS).eq("id", id).limit(1));
}

/** The RBI's projections published with one resolution (vintage = its decision date). */
export async function readProjections(db: PolicyDb, vintage: string): Promise<ForecastRow[]> {
  return readAll<ForecastRow>(`api.forecasts vintage ${vintage}`, (from, to) =>
    db
      .from("forecasts")
      .select(
        "series_key, series_name, vintage_date, target_label, target_start, target_end, value, value_low, value_high, label, document_id, char_start, char_end",
        { count: "exact" },
      )
      .in("series_key", ["rbi.proj_cpi", "rbi.proj_gdp"])
      .eq("vintage_date", vintage)
      .order("series_key")
      .order("target_start")
      .order("target_label")
      .range(from, to),
  );
}

/** A document's chunks in order (a minutes or transcript runs to a few dozen); their bodies rebuild its text. */
export async function readChunks(db: PolicyDb, documentId: number): Promise<DocumentChunkRow[]> {
  return readAll<DocumentChunkRow>(`api.document_chunks of ${documentId}`, (from, to) =>
    db
      .from("document_chunks")
      .select("document_id, chunk_no, char_start, char_end, section, speaker, body", { count: "exact" })
      .eq("document_id", documentId)
      .order("chunk_no")
      .range(from, to),
  );
}

/** The diff of a statement or resolution against the one before it, or null (a baseline has none). */
export async function readDiff(db: PolicyDb, documentId: number): Promise<DocumentDiffRow | null> {
  return readFirst<DocumentDiffRow>(
    `api.document_diffs of ${documentId}`,
    db
      .from("document_diffs")
      .select("document_id, base_document_id, segments, words_added, words_removed")
      .eq("document_id", documentId)
      .limit(1),
  );
}

// ------------------------------------------------------------------ How much each statement changed (ChangeStrip)

/** Every stored RBI projection, all meetings, in primary-key order so pages can't overlap (the revisions panel, #705). */
export async function readProjectionHistory(db: PolicyDb): Promise<ProjectionHistoryRow[]> {
  return readAll<ProjectionHistoryRow>("api.forecasts projection history", (from, to) =>
    db
      .from("forecasts")
      .select("series_key, vintage_date, target_label, target_start, target_end, value, value_low, value_high, label, document_id", {
        count: "exact",
      })
      .in("series_key", MEASURES.map((m) => m.key))
      .order("series_key")
      .order("vintage_date")
      .order("target_start")
      .order("target_end")
      .range(from, to),
  );
}

/** CPI (monthly) and GDP (quarterly) growth as MoSPI first published them (the forecast accuracy panel, 0069). */
export async function readIndiaActuals(db: PolicyDb): Promise<IndiaActualRow[]> {
  return readAll<IndiaActualRow>("api.india_actuals", (from, to) =>
    db
      .from("india_actuals")
      .select("variable, period_start, period_end, value, released_on, release_url, base_year, attribution", { count: "exact" })
      .order("variable")
      .order("period_start")
      .range(from, to),
  );
}

/** Every MPC resolution's title, for its press-release number (RBI is named by it, never linked). */
export async function readResolutionTitles(db: PolicyDb): Promise<ResolutionTitle[]> {
  return readAll<ResolutionTitle>("api.documents MPC resolutions", (from, to) =>
    db.from("documents").select("id, title", { count: "exact" }).eq("doc_type", "mpc_resolution").order("id").range(from, to),
  );
}

/**
 * What ChangeStrip reads (Pass 1b, #89), for /policy and the front page: every version of both banks' decision
 * documents (the FOMC statement, the MPC resolution), and their diffs with only the stored word counts and
 * `segments->words` (the two texts' lengths), not the diffs' sentences. Both lists are paged against an exact count.
 */
export async function readStatementChanges(db: PolicyDb): Promise<{ documents: StripDocument[]; diffs: StripDiff[] }> {
  const documents = await readAll<StripDocument>("api.documents decision documents", (from, to) =>
    db
      .from("documents")
      .select("id, event_slug, version_no", { count: "exact" })
      .in("doc_type", Object.values(DECISION_DOC_TYPES))
      .order("id")
      .range(from, to),
  );
  const ids = documents.map((d) => d.id);
  // Each id list is a short URL (a few dozen rows a bank), but a long list is read in slices of 200 to keep it so.
  const diffs: StripDiff[] = [];
  for (let i = 0; i < ids.length; i += 200) {
    const slice = ids.slice(i, i + 200);
    diffs.push(
      ...(await readAll<StripDiff>(`api.document_diffs of ${slice.length} decision documents`, (from, to) =>
        db
          .from("document_diffs")
          .select<string, StripDiff>("document_id, words_added, words_removed, words:segments->words", { count: "exact" })
          .in("document_id", slice)
          .order("document_id")
          .range(from, to),
      )),
    );
  }
  return { documents, diffs };
}

// ------------------------------------------------------------------ How the wording moved (the language timeline, #509)

/**
 * The most diffs one request reads. A diff's pairs run to tens of kilobytes (the RBI's resolutions average about 36 KB of
 * JSON, the Fed's statements about 6 KB), so the pairs are read a dozen at a time: a page stays well inside the Data
 * API's response and anon's 3 s statement timeout, and each page is still checked against an exact count (readAll).
 */
export const TIMELINE_PAGE_ROWS = 12;

/** A page of pairs over this many bytes is refused: the read fails and the panel says so, rather than slowing the page. */
export const TIMELINE_PAGE_MAX_BYTES = 2_000_000;

/**
 * The stored pairs of the given diffs (`segments->version` and `segments->pairs`, not the counts), `TIMELINE_PAGE_ROWS`
 * at a time, in document order. The caller cuts the cells it needs from them and drops the pairs (lib/queries/timeline.ts).
 */
export async function readDecisionDiffPairs(db: PolicyDb, documentIds: readonly number[]): Promise<DiffPairs[]> {
  const out: DiffPairs[] = [];
  // The id list is a short URL (a few dozen documents a bank), but a long one is read in slices of 200 to keep it so.
  for (let i = 0; i < documentIds.length; i += 200) {
    const slice = documentIds.slice(i, i + 200);
    const what = `api.document_diffs pairs of ${slice.length} decision documents`;
    out.push(
      ...(await readAll<DiffPairs>(
        what,
        async (from, to) => {
          const page = await db
            .from("document_diffs")
            .select<string, DiffPairs>("document_id, base_document_id, version:segments->version, pairs:segments->pairs", { count: "exact" })
            .in("document_id", slice)
            .order("document_id")
            .range(from, to);
          const bytes = page.data ? new TextEncoder().encode(JSON.stringify(page.data)).length : 0;
          if (bytes > TIMELINE_PAGE_MAX_BYTES) {
            throw new IncompleteReadError(what, `a page of ${page.data?.length ?? 0} diffs is ${bytes} bytes, over the ${TIMELINE_PAGE_MAX_BYTES}-byte limit`);
          }
          return page;
        },
        TIMELINE_PAGE_ROWS,
      )),
    );
  }
  return out;
}
