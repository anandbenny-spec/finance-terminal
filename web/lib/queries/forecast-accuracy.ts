// web/lib/queries/forecast-accuracy.ts: what "RBI forecast accuracy" reads: the RBI's projections (api.forecasts) and MoSPI's
// first figures (api.india_actuals, 0069), from `api` views with the browser key only. Cached for minutes like the rest
// of /policy, and what is cached is the panel's text, not the rows. A failed read leaves only that panel in its error
// state. No first figures (before the first load) is an empty list, not a failure, and so is a project that doesn't have
// api.india_actuals yet: migration 0069 is applied after the merge (on production only with Anand's typed approval).
import { cacheLife, cacheTag } from "next/cache";
import { accuracyMeasures, type AccuracyMeasure } from "@/lib/policy/forecast-accuracy";
import { attempt, failed } from "@/lib/queries/overview";
import { readIndiaActuals, readProjectionHistory, readResolutionTitles } from "@/lib/queries/policy";
import type { Read } from "@/lib/queries/shell";
import { publicClient } from "@/lib/supabase/public";

export type ForecastAccuracy = Read<{ measures: AccuracyMeasure[]; latest: string | null; attribution: string | null }>;

const UNCONFIGURED = "NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set";

/** PostgREST's answer for a view the project doesn't have yet (PGRST205); any other failure stays a failure. */
export function beforeMigration(error: unknown): never[] {
  if (error instanceof Error && error.message.includes("Could not find the table 'api.india_actuals'")) return [];
  throw error;
}

export async function readForecastAccuracy(): Promise<ForecastAccuracy> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("policy", "policy-accuracy");
  const db = publicClient();
  if (!db) return failed("forecast accuracy", UNCONFIGURED);
  const read = await attempt("forecast accuracy", async () => {
    const [projections, actuals, resolutions] = await Promise.all([
      readProjectionHistory(db),
      readIndiaActuals(db).catch(beforeMigration),
      readResolutionTitles(db),
    ]);
    const latest = actuals.reduce<string | null>((max, r) => (max === null || r.released_on > max ? r.released_on : max), null);
    // A quarter counts as ended by the day in India.
    const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
    return { measures: accuracyMeasures(projections, actuals, resolutions, today), latest, attribution: actuals[0]?.attribution ?? null };
  });
  if (!read.ok) cacheLife("failedRead");
  return read;
}
