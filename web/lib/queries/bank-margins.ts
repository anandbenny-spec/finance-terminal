// web/lib/queries/bank-margins.ts: what the "Bank margins through rate cycles" panel reads, from `api` views with the browser
// key only, through lib/queries/read.ts's guarded reads (CLAUDE.md §6). The gate is read first: while `site.bank_margins`
// has no shown row, nothing else is read and the panel isn't on the page. Nothing here computes a figure.
import { cacheLife, cacheTag } from "next/cache";
import { bankMargins, bankMarginsShown, niftyBanks, rbiCycles, RBI_SOURCE, type BankMargins, type RbiCycle } from "@/lib/equity/bank-margins";
import { sourceLineFor } from "@/lib/equity/company";
import type { CompanyMetricRow, PolicyRateSettingRow } from "@/lib/queries/api";
import { readScreener, type EquityDb } from "@/lib/queries/equity";
import { readFieldPolicy, type PolicyDb } from "@/lib/queries/policy";
import { readRateCycles, type RateDb } from "@/lib/queries/rate";
import { readAll } from "@/lib/queries/read";
import { publicClient } from "@/lib/supabase/public";

export type BankMarginsData =
  /** Not on the page. `ok` is false when the gate itself couldn't be read, which hides the panel too. */
  | { shown: false; ok: boolean; readAt: string }
  | { shown: true; ok: false; readAt: string }
  | { shown: true; ok: true; readAt: string; banks: BankMargins[]; cycles: RbiCycle[]; cyclesHeld: boolean; sources: string[] };

export async function readBankMargins(db: EquityDb, readAt: string): Promise<BankMarginsData> {
  try {
    if (!bankMarginsShown(await readFieldPolicy(db as unknown as PolicyDb))) return { shown: false, ok: true, readAt };
  } catch (error) {
    console.error(`[bank-margins] field policy read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { shown: false, ok: false, readAt };
  }
  try {
    const banks = niftyBanks(await readScreener(db));
    const slugs = banks.map((b) => b.slug);
    const [metrics, settings, cycleRows] = await Promise.all([
      slugs.length === 0
        ? Promise.resolve<CompanyMetricRow[]>([])
        : readAll<CompanyMetricRow>("api.company_metrics nim_proxy", (from, to) =>
            db
              .from("company_metrics")
              .select("*", { count: "exact" })
              .in("slug", slugs)
              .eq("metric_key", "nim_proxy")
              .eq("basis", "standalone")
              .eq("period_kind", "quarter")
              .order("slug")
              .order("period_end")
              .range(from, to),
          ),
      readAll<PolicyRateSettingRow>("api.policy_rate_settings RBI repo", (from, to) =>
        db
          .from("policy_rate_settings")
          .select("meeting_slug, bank, decision_date, instrument, value_pct, change_bps", { count: "exact" })
          .eq("bank", "RBI")
          .eq("instrument", "repo")
          .order("decision_date")
          .order("meeting_slug")
          .range(from, to),
      ),
      readRateCycles(db as unknown as RateDb),
    ]);
    const data = bankMargins(banks, metrics, settings);
    const quarters = data[0]?.rows ?? [];
    const { cycles, held } = rbiCycles(cycleRows, quarters[0]?.quarterEnd ?? null, quarters.at(-1)?.quarterEnd ?? null);
    const sources = [...metrics.map((m) => sourceLineFor(m.source_key)), RBI_SOURCE];
    return { shown: true, ok: true, readAt, banks: data, cycles, cyclesHeld: held, sources: [...new Set(sources)] };
  } catch (error) {
    console.error(`[bank-margins] read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { shown: true, ok: false, readAt };
  }
}

/** The panel's data, cached for minutes like the page it sits on. */
export async function readBankMarginsPanel(): Promise<BankMarginsData> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("equity", "bank-margins");
  const readAt = new Date().toISOString();
  const db = publicClient();
  if (!db) return { shown: false, ok: true, readAt };
  const data = await readBankMargins(db, readAt);
  if (!data.ok) cacheLife("failedRead");
  return data;
}
