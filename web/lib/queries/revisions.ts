// web/lib/queries/revisions.ts: what "How the RBI's projections moved" reads (#705), from `api` views with the browser
// key only, through lib/queries/policy.ts's guarded reads. Cached for minutes like the rest of /policy, and what is
// cached is the panel's text, not the rows. A failed read leaves only that panel in its error state.
import { cacheLife, cacheTag } from "next/cache";
import { revisionMeasures, type RevisionMeasure } from "@/lib/policy/revisions";
import { attempt, failed } from "@/lib/queries/overview";
import { readProjectionHistory, readResolutionTitles } from "@/lib/queries/policy";
import type { Read } from "@/lib/queries/shell";
import { publicClient } from "@/lib/supabase/public";

export type ProjectionRevisions = Read<{ measures: RevisionMeasure[]; latest: string | null }>;

const UNCONFIGURED = "NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set";

export async function readProjectionRevisions(): Promise<ProjectionRevisions> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("policy", "policy-revisions");
  const db = publicClient();
  if (!db) return failed("projection revisions", UNCONFIGURED);
  const read = await attempt("projection revisions", async () => {
    const [rows, resolutions] = await Promise.all([readProjectionHistory(db), readResolutionTitles(db)]);
    const latest = rows.reduce<string | null>((max, r) => (max === null || r.vintage_date > max ? r.vintage_date : max), null);
    return { measures: revisionMeasures(rows, resolutions), latest };
  });
  if (!read.ok) cacheLife("failedRead");
  return read;
}
