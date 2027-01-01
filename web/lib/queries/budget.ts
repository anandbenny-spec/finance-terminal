// web/lib/queries/budget.ts: what /budget reads: the field policy, then api.budget. Cached for minutes ('use cache').
// The view is not read while the page is hidden. A failed read of the policy leaves it null, which the page treats as
// hidden; a failed read of the rows keeps the policy, so a shown page can say its panels failed.
import type { SupabaseClient } from "@supabase/supabase-js";
import { cacheLife, cacheTag } from "next/cache";
import { budgetShown } from "@/lib/budget";
import type { ApiDatabase, BudgetRow, FieldPolicyRow } from "@/lib/queries/api";
import { readFieldPolicy, type PolicyDb } from "@/lib/queries/policy";
import { readAll } from "@/lib/queries/read";
import { publicClient } from "@/lib/supabase/public";

export type BudgetDb = SupabaseClient<ApiDatabase, "api">;

const COLUMNS =
  "budget_year, kind, line, position, be_amount, re_amount, change, change_fraction, be_share_of_gdp, re_share_of_gdp, be_paper, be_page, be_last_page, re_paper, re_page, re_last_page, re_derived";

/** Every stored line of every Budget, checked against the exact count (the Data API cuts a list at 1,000 rows). */
export async function readBudgetRows(db: BudgetDb): Promise<BudgetRow[]> {
  return readAll<BudgetRow>("api.budget", (from, to) =>
    db.from("budget").select(COLUMNS, { count: "exact" }).order("budget_year").order("line").range(from, to),
  );
}

export type BudgetPageData =
  | { ok: true; readAt: string; rows: BudgetRow[]; policies: FieldPolicyRow[] }
  | { ok: false; readAt: string; policies: FieldPolicyRow[] | null };

export async function readBudgetPage(): Promise<BudgetPageData> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("budget");
  const readAt = new Date().toISOString();
  const db = publicClient();
  if (!db) {
    console.error("[budget] read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { ok: false, readAt, policies: null };
  }
  let policies: FieldPolicyRow[];
  try {
    policies = await readFieldPolicy(db as PolicyDb);
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[budget] field policy read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { ok: false, readAt, policies: null };
  }
  if (!budgetShown(policies)) return { ok: true, readAt, rows: [], policies };
  try {
    return { ok: true, readAt, rows: await readBudgetRows(db), policies };
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[budget] read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { ok: false, readAt, policies };
  }
}
