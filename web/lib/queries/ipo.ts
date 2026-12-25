// web/lib/queries/ipo.ts: what /ipos reads. The page reads api.ipos only (the other IPO views are for later pages),
// through lib/queries/read.ts so a list is whole or not at all (CLAUDE.md §6: the Data API cuts a list at 1,000 rows
// without an error). The order is slug, the row's identity, so pages neither overlap nor skip.
//
// Cached for minutes ('use cache'). A failed read of the field policy leaves policies null, which the page treats
// as hidden (notFound). A failed read of the rows keeps the policies, so a shown page can say the panel failed.
// Nothing here computes a figure.
import type { SupabaseClient } from "@supabase/supabase-js";
import { cacheLife, cacheTag } from "next/cache";
import type { ApiDatabase, FieldPolicyRow, IpoRow } from "@/lib/queries/api";
import { readFieldPolicy, type PolicyDb } from "@/lib/queries/policy";
import { readAll } from "@/lib/queries/read";
import { publicClient } from "@/lib/supabase/public";

export type IpoDb = SupabaseClient<ApiDatabase, "api">;

const IPO_COLUMNS =
  "slug, company, symbol, status, open_date, close_date, listing_date, price_low, price_high, issue_price, lot_size, issue_rupees, industry, total_times, times_derived, book_state, book_as_on, listing_gain_open, listing_gain_close, listing_note, return_listing, return_issue, return_date, excess_nifty_ipo, excess_nifty_50, return_note, now_symbol, last_traded";

/** Every IPO, checked against the exact count. Ordered by slug, which identifies a row. */
export async function readIpos(db: IpoDb): Promise<IpoRow[]> {
  return readAll<IpoRow>("api.ipos", (from, to) =>
    db.from("ipos").select(IPO_COLUMNS, { count: "exact" }).order("slug").range(from, to),
  );
}

export type IpoPageData =
  | { ok: true; readAt: string; rows: IpoRow[]; policies: FieldPolicyRow[] }
  | { ok: false; readAt: string; policies: FieldPolicyRow[] | null };

/** Everything /ipos needs to decide the gate and draw the list. */
export async function readIpoPage(): Promise<IpoPageData> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("ipo", "ipos");
  const readAt = new Date().toISOString();
  const db = publicClient();
  if (!db) {
    console.error("[ipo] list read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { ok: false, readAt, policies: null };
  }
  let policies: FieldPolicyRow[];
  try {
    policies = await readFieldPolicy(db as PolicyDb);
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[ipo] field policy read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { ok: false, readAt, policies: null };
  }
  try {
    const rows = await readIpos(db);
    return { ok: true, readAt, rows, policies };
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[ipo] list read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { ok: false, readAt, policies };
  }
}
