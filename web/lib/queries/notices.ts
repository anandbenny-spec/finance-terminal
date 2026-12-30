// web/lib/queries/notices.ts: what the top bar's notifications read, from `api` views with the browser key, each list whole
// or not at all (readAll). Cached for minutes like the rest of the shell, so a decision `watch` stores shows within a couple
// of minutes. The two groups fail on their own; reasons go to the server log only. Indian companies only: the US pages
// aren't released (lib/feeds.ts, PREVIEW_FEEDS).
import type { SupabaseClient } from "@supabase/supabase-js";
import { cacheLife, cacheTag } from "next/cache";
import { MINUTES_TYPES, policyNotices, resultsNotices, type Notice, type NoticeDocument, type NoticeFiling, type NoticeMetric } from "@/lib/notices";
import type { ApiDatabase } from "@/lib/queries/api";
import { readDecisions } from "@/lib/queries/policy";
import { readAll } from "@/lib/queries/read";
import type { Read } from "@/lib/queries/shell";
import { publicClient } from "@/lib/supabase/public";

type NoticesDb = SupabaseClient<ApiDatabase, "api">;
export type NoticeGroup = Read<{ notices: Notice[] }>;
export type Notices = { policy: NoticeGroup; results: NoticeGroup };

const DAY_MS = 86_400_000;
/** How far back each group reads: a year of meetings (more than the bell lists), and one results season. */
const POLICY_DAYS = 370;
const RESULTS_DAYS = 100;

/** The UTC day `days` before `now`: a bound for a read, never shown. */
function dayBefore(now: Date, days: number): string {
  // eslint-disable-next-line no-restricted-syntax -- a read's lower or upper bound in UTC, not a date a visitor sees
  return new Date(now.getTime() - days * DAY_MS).toISOString().slice(0, 10);
}

export async function loadPolicyNotices(db: NoticesDb, now: Date): Promise<Notice[]> {
  const since = dayBefore(now, POLICY_DAYS);
  const [meetings, documents] = await Promise.all([
    readDecisions(db, { from: since, to: dayBefore(now, 0) }),
    readAll<NoticeDocument>("api.documents minutes", (from, to) =>
      db
        .from("documents")
        .select("doc_type, event_slug, title, attribution, published_at", { count: "exact" })
        .in("doc_type", Object.keys(MINUTES_TYPES))
        .gte("published_at", since)
        .order("event_slug")
        .order("version_no")
        .range(from, to),
    ),
  ]);
  return policyNotices(meetings, documents);
}

export async function loadResultsNotices(db: NoticesDb, now: Date): Promise<Notice[]> {
  const filings = await readAll<NoticeFiling>("api.company_financials filed", (from, to) =>
    db
      .from("company_financials")
      .select("slug, basis, period_end, filed_at, attribution", { count: "exact" })
      .eq("market", "IN")
      .eq("period_kind", "quarter")
      .gte("filed_at", dayBefore(now, RESULTS_DAYS))
      .order("slug")
      .order("basis")
      .order("period_end")
      .range(from, to),
  );
  if (filings.length === 0) return [];
  const metrics = await readAll<NoticeMetric>("api.company_metrics growth", (from, to) =>
    db
      .from("company_metrics")
      .select("slug, name, metric_key, basis, period_end, value, state", { count: "exact" })
      .eq("market", "IN")
      .eq("period_kind", "quarter")
      .in("metric_key", ["revenue_yoy", "pat_owners_yoy"])
      .in("period_end", [...new Set(filings.map((f) => f.period_end))].sort())
      .order("slug")
      .order("metric_key")
      .order("basis")
      .order("period_end")
      .range(from, to),
  );
  return resultsNotices(filings, metrics);
}

function failed(what: string, error: unknown): { ok: false } {
  console.error(`[notices] ${what} read failed: ${error instanceof Error ? error.message : String(error)}`);
  return { ok: false };
}

async function group(what: string, notices: Promise<Notice[]>): Promise<NoticeGroup> {
  try {
    return { ok: true, notices: await notices };
  } catch (error) {
    return failed(what, error);
  }
}

export async function readNotices(): Promise<Notices> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("shell", "notices");
  const db = publicClient();
  if (!db) {
    const none = failed("notifications", "NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { policy: none, results: none };
  }
  const now = new Date();
  const [policy, results] = await Promise.all([group("policy", loadPolicyNotices(db, now)), group("results", loadResultsNotices(db, now))]);
  if (!policy.ok || !results.ok) cacheLife("failedRead");
  return { policy, results };
}
