// web/lib/queries/ipo.ts: what the IPO pages read. /ipos reads api.ipos. /ipos/[slug] reads api.ipo,
// api.ipo_subscription, api.ipo_returns and api.ipo_prices. /ipos/statistics reads api.ipo_stats.
// /ipos/pipeline reads api.ipo_pipeline. /ipos/years reads api.ipo_horizon_stats, api.ipo_lead and api.ipo_years.
// Lists go through lib/queries/read.ts so a list is whole or not at all (CLAUDE.md §6: the Data API cuts a list at
// 1,000 rows without an error). Each list has a total order, so pages neither overlap nor skip. A price history is
// read with readAll: one issue can run past one page. The pipeline is about 120 rows today and is still read whole,
// so a longer list is not cut at 1,000. The years list is about 565 rows and is read whole the same way.
//
// Cached for minutes ('use cache'). A failed read of the field policy leaves policies null, which the page treats
// as hidden (notFound). A failed read of the list keeps the policies, so a shown list can say the panel failed.
// A failed read on the issue, statistics, pipeline or years page is its error state, never a 404. Nothing here
// computes a figure. api.ipo_stats mixes years and subscription buckets in one view; the page splits them.
// api.ipo_years stores each anniversary in a JSON list; the page finds an entry by its year field.
import type { SupabaseClient } from "@supabase/supabase-js";
import { cacheLife, cacheTag } from "next/cache";
import type { ApiDatabase, FieldPolicyRow, IpoDetailRow, IpoHorizonStatRow, IpoLeadRow, IpoPipelineRow, IpoPriceRow, IpoReturnRow, IpoRow, IpoStatRow, IpoSubscriptionRow, IpoYearsRow } from "@/lib/queries/api";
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

const DETAIL_COLUMNS =
  "slug, company, symbol, status, open_date, close_date, listing_date, price_low, price_high, issue_price, lot_size, issue_rupees, industry, total_times, times_derived, book_state, book_as_on, listing_gain_open, listing_gain_close, listing_note, return_listing, return_issue, return_date, excess_nifty_ipo, excess_nifty_50, return_note, now_symbol, last_traded, isin, exchanges, registrar, lead_managers, face_value, split_kind, fresh_shares, fresh_rupees, ofs_shares, ofs_rupees, allotment_date, refund_date, demat_date, prospectus_url, prospectus_source, company_slug";

const ENTRY_COLUMNS = "slug, company";

const SUBSCRIPTION_COLUMNS = "slug, book_date, as_on, is_final, sort, category, label, offered, bid, times, times_derived";

const RETURN_COLUMNS = "slug, base, on_date, horizon, state, value, nifty_ipo, nifty_50, excess_nifty_ipo, excess_nifty_50";

const PRICE_COLUMNS = "slug, trade_date, close, is_weekly, rel, nifty_ipo_rel, nifty_50_rel";

/** One issue's offer row, or null when the slug is not in api.ipo. Throws when the read fails. */
export async function readIpo(db: IpoDb, slug: string): Promise<IpoDetailRow | null> {
  const { data, error } = await db.from("ipo").select(DETAIL_COLUMNS).eq("slug", slug).limit(1);
  if (error) throw new Error(`api.ipo: ${error.message}`);
  return data?.[0] ?? null;
}

/** Every category of every day's book, oldest day first. Throws when the read is incomplete. */
export async function readIpoSubscription(db: IpoDb, slug: string): Promise<IpoSubscriptionRow[]> {
  return readAll<IpoSubscriptionRow>("api.ipo_subscription", (from, to) =>
    db
      .from("ipo_subscription")
      .select(SUBSCRIPTION_COLUMNS, { count: "exact" })
      .eq("slug", slug)
      .order("book_date")
      .order("sort")
      .order("category")
      .range(from, to),
  );
}

/** Every horizon, from the issue price and from the first day's close. Throws when the read is incomplete. */
export async function readIpoReturns(db: IpoDb, slug: string): Promise<IpoReturnRow[]> {
  return readAll<IpoReturnRow>("api.ipo_returns", (from, to) =>
    db
      .from("ipo_returns")
      .select(RETURN_COLUMNS, { count: "exact" })
      .eq("slug", slug)
      .order("base")
      .order("horizon")
      .order("on_date")
      .range(from, to),
  );
}

/** Every close, daily or weekly, oldest first. One issue can be longer than one Data API page. */
export async function readIpoPrices(db: IpoDb, slug: string): Promise<IpoPriceRow[]> {
  return readAll<IpoPriceRow>("api.ipo_prices", (from, to) =>
    db
      .from("ipo_prices")
      .select(PRICE_COLUMNS, { count: "exact" })
      .eq("slug", slug)
      .order("trade_date")
      .order("is_weekly")
      .range(from, to),
  );
}

/** The field policy, or null when it can't be read. No client and a failed read are both null: the page answers 404. */
export async function readIpoGate(): Promise<FieldPolicyRow[] | null> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("ipo");
  const db = publicClient();
  if (!db) {
    console.error("[ipo] field policy read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return null;
  }
  try {
    return await readFieldPolicy(db as PolicyDb);
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[ipo] field policy read failed: ${error instanceof Error ? error.message : String(error)}`);
    return null;
  }
}

type IpoEntry = { ok: true; row: { slug: string; company: string } | null } | { ok: false; error: string; client: boolean };

/** The issue's identity, read once per slug for the existence check and the tab title. */
async function readIpoEntry(slug: string): Promise<IpoEntry> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("ipo", `ipo-${slug}`);
  const db = publicClient();
  if (!db) return { ok: false, error: "NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set", client: false };
  try {
    const { data, error } = await db.from("ipo").select(ENTRY_COLUMNS).eq("slug", slug).limit(1);
    if (error) throw new Error(error.message);
    return { ok: true, row: data?.[0] ?? null };
  } catch (error) {
    cacheLife("failedRead");
    return { ok: false, error: error instanceof Error ? error.message : String(error), client: true };
  }
}

/** Whether api.ipo has this slug. Null when the read failed: the page shows its error state, not a 404. */
export async function readIpoExists(slug: string): Promise<boolean | null> {
  const entry = await readIpoEntry(slug);
  if (!entry.ok) {
    console.error(`[ipo] ${slug} existence read failed: ${entry.error}`);
    return null;
  }
  return entry.row !== null;
}

/** The company's name, for the tab title. Null when no issue has the slug or the read fails. */
export async function readIpoName(slug: string): Promise<string | null> {
  const entry = await readIpoEntry(slug);
  if (!entry.ok) {
    if (entry.client) console.error(`[ipo] ${slug} name read failed: ${entry.error}`);
    return null;
  }
  return entry.row?.company ?? null;
}

export type IpoDetailData =
  | {
      ok: true;
      readAt: string;
      detail: IpoDetailRow;
      subscription: IpoSubscriptionRow[];
      returns: IpoReturnRow[];
      prices: IpoPriceRow[];
    }
  | { ok: false; readAt: string };

/** Everything the issue page draws after the gate and the existence check. A failure is the error state. */
export async function readIpoDetail(slug: string): Promise<IpoDetailData> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("ipo", `ipo-${slug}`);
  const readAt = new Date().toISOString();
  const db = publicClient();
  if (!db) {
    console.error("[ipo] detail read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { ok: false, readAt };
  }
  try {
    const detail = await readIpo(db, slug);
    if (!detail) return { ok: false, readAt };
    const [subscription, returns, prices] = await Promise.all([
      readIpoSubscription(db, slug),
      readIpoReturns(db, slug),
      readIpoPrices(db, slug),
    ]);
    return { ok: true, readAt, detail, subscription, returns, prices };
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[ipo] detail read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { ok: false, readAt };
  }
}

const STAT_COLUMNS =
  "kind, key, sort, issues, money, money_issues, n_gain, median_open, median_close, share_below_open, share_below_close";

const PIPELINE_COLUMNS =
  "as_on, section, position, company, lead_manager, issue_type, received_on, last_text, last_on, pdf_url";

/** Every statistics row, years and buckets together. Ordered so a page boundary cannot skip a row. */
export async function readIpoStatRows(db: IpoDb): Promise<IpoStatRow[]> {
  return readAll<IpoStatRow>("api.ipo_stats", (from, to) =>
    db.from("ipo_stats").select(STAT_COLUMNS, { count: "exact" }).order("kind").order("sort").order("key").range(from, to),
  );
}

/** Every pipeline row. Ordered by section, then position, then company, so pages neither overlap nor skip. */
export async function readIpoPipelineRows(db: IpoDb): Promise<IpoPipelineRow[]> {
  return readAll<IpoPipelineRow>("api.ipo_pipeline", (from, to) =>
    db
      .from("ipo_pipeline")
      .select(PIPELINE_COLUMNS, { count: "exact" })
      .order("section")
      .order("position")
      .order("company")
      .range(from, to),
  );
}

export type IpoStatsData = { ok: true; readAt: string; rows: IpoStatRow[] } | { ok: false; readAt: string };

/** Everything /ipos/statistics draws after the gate. A failure is the error state, never a 404. */
export async function readIpoStats(): Promise<IpoStatsData> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("ipo", "ipo-stats");
  const readAt = new Date().toISOString();
  const db = publicClient();
  if (!db) {
    console.error("[ipo] stats read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { ok: false, readAt };
  }
  try {
    return { ok: true, readAt, rows: await readIpoStatRows(db) };
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[ipo] stats read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { ok: false, readAt };
  }
}

export type IpoPipelineData = { ok: true; readAt: string; rows: IpoPipelineRow[] } | { ok: false; readAt: string };

/** Everything /ipos/pipeline draws after the gate. A failure is the error state, never a 404. */
export async function readIpoPipeline(): Promise<IpoPipelineData> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("ipo", "ipo-pipeline");
  const readAt = new Date().toISOString();
  const db = publicClient();
  if (!db) {
    console.error("[ipo] pipeline read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { ok: false, readAt };
  }
  try {
    return { ok: true, readAt, rows: await readIpoPipelineRows(db) };
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[ipo] pipeline read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { ok: false, readAt };
  }
}

const HORIZON_COLUMNS =
  "key,sort,year,issues,n,ended,mean,median,median_nifty_50,median_excess,share_ahead,share_below_listing,share_below_issue";

const LEAD_COLUMNS = "group,year,n,ended,share_ahead,median_excess";

const YEAR_COLUMNS = "slug,company,symbol,now_symbol,listing_date,industry,issue_price,listing_close,last_traded,note,years";

/** Every horizon row. Ordered by key, then year, then sort, so a page boundary cannot skip a row. */
export async function readIpoHorizonRows(db: IpoDb): Promise<IpoHorizonStatRow[]> {
  return readAll<IpoHorizonStatRow>("api.ipo_horizon_stats", (from, to) =>
    db.from("ipo_horizon_stats").select(HORIZON_COLUMNS, { count: "exact" }).order("key").order("year").order("sort").range(from, to),
  );
}

/** Every lead row. Ordered by group, then year, so pages neither overlap nor skip. */
export async function readIpoLeadRows(db: IpoDb): Promise<IpoLeadRow[]> {
  return readAll<IpoLeadRow>("api.ipo_lead", (from, to) =>
    db.from("ipo_lead").select(LEAD_COLUMNS, { count: "exact" }).order("group").order("year").range(from, to),
  );
}

/** Every IPO's year record. Ordered by slug, which identifies a row. The page sorts by listing date itself. */
export async function readIpoYearRows(db: IpoDb): Promise<IpoYearsRow[]> {
  return readAll<IpoYearsRow>("api.ipo_years", (from, to) =>
    db.from("ipo_years").select(YEAR_COLUMNS, { count: "exact" }).order("slug").range(from, to),
  );
}

export type IpoYearsData =
  | { ok: true; readAt: string; horizon: IpoHorizonStatRow[]; lead: IpoLeadRow[]; years: IpoYearsRow[] }
  | { ok: false; readAt: string };

/** Everything /ipos/years draws after the gate. One failed view fails the page: the error state, never a 404. */
export async function readIpoYears(): Promise<IpoYearsData> {
  "use cache";
  cacheLife("minutesNoExpire");
  cacheTag("ipo", "ipo-years");
  const readAt = new Date().toISOString();
  const db = publicClient();
  if (!db) {
    console.error("[ipo] years read failed: NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY isn't set");
    return { ok: false, readAt };
  }
  try {
    const [horizon, lead, years] = await Promise.all([readIpoHorizonRows(db), readIpoLeadRows(db), readIpoYearRows(db)]);
    return { ok: true, readAt, horizon, lead, years };
  } catch (error) {
    cacheLife("failedRead");
    console.error(`[ipo] years read failed: ${error instanceof Error ? error.message : String(error)}`);
    return { ok: false, readAt };
  }
}
