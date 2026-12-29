// web/lib/queries/research.ts: what the front page's "Company Research" boxes read (Anand, 29 Dec 2026), from the reads the
// screener, company and sector pages already use, plus two lists across companies (scored guidance targets and dropped
// metrics or segments). `api` views with the browser key only. Each box is read on its own: a failed one says it couldn't
// load and leaves the others whole, and one with nothing to show (or held back) is left out. The company in a box is
// picked here from the rows (lib/equity/research.ts), never typed in.
import type { SupabaseClient } from "@supabase/supabase-js";
import { cacheLife, cacheTag } from "next/cache";
import { fieldPolicy } from "@/components/data/Gated";
import { SEGMENT_FIELD } from "@/components/company/SegmentChangesPanel";
import { callSourceLines } from "@/lib/equity/calls";
import { sourceLineFor } from "@/lib/equity/company";
import { guidanceGroups, scoredTargets, type GuidanceRow } from "@/lib/equity/guidance";
import { KPI_FIELD, kpiModel, type KpiFlagView } from "@/lib/equity/kpi";
import { pricedInVisible } from "@/lib/equity/priced-in";
import { DECISION_SOURCES, RATE_GATE, rateSources } from "@/lib/equity/rate";
import {
  BOX_TARGETS,
  boxTargets,
  bySize,
  droppedPick,
  guidancePick,
  pricedInPick,
  sectorPick,
  type BoxCompany,
  type BoxTarget,
  type PricedInPick,
  type SectorPick,
} from "@/lib/equity/research";
import { PREVIEW_FEEDS, type TaskKey } from "@/lib/feeds";
import { dateInZone, formatDate } from "@/lib/format";
import type { ApiDatabase, FieldPolicyRow, KpiChangeRow, PolicyMeetingRow, SegmentChangeRow } from "@/lib/queries/api";
import {
  GUIDANCE_OUTCOME_FIELD,
  guidanceRecordOpen,
  readCompanyCalls,
  readGuidanceRecord,
  readOutputCitations,
  readOutputPages,
} from "@/lib/queries/calls";
import { readPricedIn, readScreener } from "@/lib/queries/equity";
import { readFieldPolicy, readLatestDecision, type PolicyDb } from "@/lib/queries/policy";
import { readNiftyAttribution, readRateStats } from "@/lib/queries/rate";
import { readAll } from "@/lib/queries/read";
import { publicClient } from "@/lib/supabase/public";

export type ResearchDb = SupabaseClient<ApiDatabase, "api">;

/** How many companies, in size order, one scored-targets read covers: a visitor's read has 3 seconds (#620). */
export const GUIDANCE_BATCH = 5;

export type Box<T> = { kind: "none" } | { kind: "error" } | { kind: "ok"; data: T };

export type GuidanceBox = {
  company: BoxCompany;
  /** How many scored targets the box may show (boxTargets); it lists the latest few of them. */
  scored: number;
  rows: GuidanceRow[];
  /** The outcomes' own stored label, when the field has one. */
  outcomeLabel: string | null;
  sources: string[];
  dataTo: string | null;
};

export type SectorBox = SectorPick & { latest: PolicyMeetingRow; sources: string[] };

export type DroppedBox = {
  company: BoxCompany;
  metrics: KpiFlagView[];
  segments: SegmentChangeRow[];
  sources: string[];
  tasks: TaskKey[];
  dataTo: string | null;
};

export type CompanyResearch = {
  readAt: string;
  pricedIn: Box<PricedInPick>;
  guidance: Box<GuidanceBox>;
  sectors: Box<SectorBox>;
  dropped: Box<DroppedBox>;
};

const NONE = { kind: "none" } as const;
const ERROR = { kind: "error" } as const;

async function box<T>(what: string, read: () => Promise<T | null>): Promise<Box<T>> {
  try {
    const data = await read();
    return data === null ? NONE : { kind: "ok", data };
  } catch (error) {
    console.error(`[research] ${what} read failed: ${error instanceof Error ? error.message : String(error)}`);
    return ERROR;
  }
}

/** The scored rows of these companies (the view gives an outcome only while equity.guidance_outcome is shown). */
async function readScoredTargets(db: ResearchDb, slugs: string[]): Promise<BoxTarget[]> {
  return readAll<BoxTarget>("api.call_guidance scored", (from, to) =>
    db
      .from("call_guidance")
      .select("company_slug, metric, scope_text, target_end, kind, value, low, high, direction, vintage_date", { count: "exact" })
      .in("company_slug", slugs)
      .in("outcome", ["delivered", "missed"])
      .order("company_slug")
      .order("call_slug")
      .order("metric")
      .order("citation_no")
      .range(from, to),
  );
}

async function guidanceBox(db: ResearchDb, policies: FieldPolicyRow[], order: BoxCompany[]): Promise<GuidanceBox | null> {
  if (!guidanceRecordOpen(policies)) return null;
  let pick: ReturnType<typeof guidancePick> = null;
  for (let at = 0; at < order.length && !pick; at += GUIDANCE_BATCH) {
    const batch = order.slice(at, at + GUIDANCE_BATCH);
    pick = guidancePick(batch, await readScoredTargets(db, batch.map((c) => c.slug)));
  }
  if (!pick) return null;
  const record = await readGuidanceRecord(db, pick.company.slug, false);
  const targets = boxTargets(scoredTargets(record.rows));
  const latest = targets.slice(0, BOX_TARGETS);
  if (latest.length === 0) return null;
  const outputs = [...new Set(latest.map((r) => r.ai_output_id))].sort((a, b) => a - b);
  const citations = await readOutputCitations(db, outputs);
  const pages = await readOutputPages(db, outputs);
  const calls = await readCompanyCalls(db, pick.company.slug);
  const used = calls.filter((c) => latest.some((r) => r.call_slug === c.call_slug));
  const outcome = fieldPolicy(policies, GUIDANCE_OUTCOME_FIELD);
  return {
    company: pick.company,
    scored: targets.length,
    // The period's end, not the speaker's words for it: "the financial year" says nothing outside its call.
    rows: guidanceGroups(latest, citations, pages).scored.map((r, i) => {
      const end = latest[i].target_end;
      return end ? { ...r, period: `Period to ${formatDate(end)}` } : r;
    }),
    outcomeLabel: outcome?.status === "labelled" ? outcome.label : null,
    sources: [...new Set((used.length > 0 ? used : [null]).flatMap((c) => callSourceLines(c)))],
    dataTo: used.map((c) => (c.filed_at ? dateInZone(c.filed_at, "Asia/Kolkata") : null)).filter((d): d is string => d !== null).sort().at(-1) ?? null,
  };
}

async function sectorBox(db: ResearchDb, policies: FieldPolicyRow[]): Promise<SectorBox | null> {
  const gate = fieldPolicy(policies, RATE_GATE)?.status;
  if (gate !== "shown" && gate !== "labelled") return null;
  const [stats, latest, attribution] = await Promise.all([
    readRateStats(db, "peer_group"),
    readLatestDecision(db as PolicyDb, "RBI"),
    readNiftyAttribution(db),
  ]);
  if (!latest) return null;
  const pick = sectorPick(stats, latest.policy_rate_change_bps, policies);
  // The box is about RBI days only, so the Fed isn't one of its sources.
  return pick ? { ...pick, latest, sources: rateSources(attribution).filter((s) => s !== DECISION_SOURCES[0]) } : null;
}

async function droppedBox(db: ResearchDb, policies: FieldPolicyRow[], order: BoxCompany[]): Promise<DroppedBox | null> {
  const open = (key: string) => ["shown", "labelled"].includes(fieldPolicy(policies, key)?.status ?? "hidden");
  if (!open(KPI_FIELD) && !open(SEGMENT_FIELD)) return null;
  const [kpiRows, segmentRows] = await Promise.all([
    open(KPI_FIELD)
      ? readAll<KpiChangeRow>("api.kpi_changes", (from, to) =>
          db.from("kpi_changes").select("*", { count: "exact" }).eq("kind", "dropped").order("company_slug").order("period_end").order("dict_key").range(from, to),
        )
      : [],
    open(SEGMENT_FIELD)
      ? readAll<SegmentChangeRow>("api.segment_changes", (from, to) =>
          db.from("segment_changes").select("*", { count: "exact" }).eq("kind", "dropped").order("company_slug").order("change_no").range(from, to),
        )
      : [],
  ]);
  const pick = droppedPick(kpiRows, segmentRows, policies, order);
  if (!pick) return null;
  let metrics: KpiFlagView[] = [];
  if (pick.metrics.length > 0) {
    const model = kpiModel(pick.metrics, await readCompanyCalls(db, pick.company.slug), false);
    if (model.kind !== "flags") throw new Error(`the metric flags of ${pick.company.slug} can't be shown`);
    metrics = model.flags;
  }
  const rows = [...pick.metrics, ...pick.segments];
  return {
    company: pick.company,
    metrics,
    segments: pick.segments,
    sources: [...new Set(rows.map((r) => sourceLineFor(r.source_key)))],
    tasks: [...(metrics.length > 0 ? PREVIEW_FEEDS.kpiChanges : []), ...(pick.segments.length > 0 ? PREVIEW_FEEDS.segmentChanges : [])],
    dataTo: rows.map((r) => r.period_end).sort().at(-1) ?? null,
  };
}

/** The four boxes from one database client; `readCompanyResearch` is the cached read the page uses. */
export async function readResearch(db: ResearchDb, readAt: string): Promise<CompanyResearch> {
  let order: BoxCompany[];
  let policies: FieldPolicyRow[];
  try {
    const [screener, rows] = await Promise.all([readScreener(db), readFieldPolicy(db as PolicyDb)]);
    order = bySize(screener);
    policies = rows;
  } catch (error) {
    console.error(`[research] screener or field policy read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { readAt, pricedIn: ERROR, guidance: ERROR, sectors: ERROR, dropped: ERROR };
  }
  const [pricedIn, guidance, sectors, dropped] = await Promise.all([
    box("priced in", async () => (pricedInVisible(policies) ? pricedInPick(await readPricedIn(db), policies, order) : null)),
    box("guidance", () => guidanceBox(db, policies, order)),
    box("sectors", () => sectorBox(db, policies)),
    box("dropped", () => droppedBox(db, policies, order)),
  ]);
  return { readAt, pricedIn, guidance, sectors, dropped };
}

/** A box that couldn't be read: the page is then kept for seconds, not minutes (#499). */
export function researchReadFailed(research: CompanyResearch): boolean {
  return [research.pricedIn, research.guidance, research.sectors, research.dropped].some((b) => b.kind === "error");
}

export async function readCompanyResearch(): Promise<CompanyResearch> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("equity", "screener", "earnings", "rate-sensitivity", "policy", "field-policy");
  const readAt = new Date().toISOString(); // read inside the cache, as lib/queries/equity.ts does
  const db = publicClient();
  if (!db) {
    console.error("[research] read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { readAt, pricedIn: ERROR, guidance: ERROR, sectors: ERROR, dropped: ERROR };
  }
  const research = await readResearch(db, readAt);
  if (researchReadFailed(research)) cacheLife("failedRead");
  return research;
}
