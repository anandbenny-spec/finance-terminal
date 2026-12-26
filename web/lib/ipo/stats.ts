// web/lib/ipo/stats.ts: how /ipos/statistics lays out api.ipo_stats. The view mixes listing years and subscription
// buckets in one list. Years are newest first, by the year in the key, not by the text of the key and not by
// `sort`. Buckets stay in `sort` order. The key "none" is not a row. Nothing here adds, averages or fills a
// missing figure. A missing number stays null.
import { formatCount } from "@/lib/format";
import type { IpoStatRow } from "@/lib/queries/api";

/** The subscription buckets, in the order their `sort` values use. The label is the only wording for a key. */
export const SUBSCRIPTION_BUCKETS = [
  { key: "lt3", label: "Under 3×" },
  { key: "3to10", label: "3× to under 10×" },
  { key: "10to50", label: "10× to under 50×" },
  { key: "ge50", label: "50× and over" },
] as const;

export const NO_SUBSCRIPTION_KEY = "none";

const BUCKET_RANK = new Map<string, number>(SUBSCRIPTION_BUCKETS.map((bucket, index) => [bucket.key, index]));

/** The year a year-row's key names, or null when the key is not a whole year. */
export function yearNumber(key: string): number | null {
  if (!/^\d+$/.test(key)) return null;
  const year = Number(key);
  return Number.isSafeInteger(year) ? year : null;
}

/** Listing-year rows, newest year first. A key that is not a year sorts last. `sort` is not the order. */
export function yearRows(rows: readonly IpoStatRow[]): IpoStatRow[] {
  return rows
    .filter((row) => row.kind === "year")
    .sort((a, b) => {
      const byYear = (yearNumber(b.key) ?? Number.NEGATIVE_INFINITY) - (yearNumber(a.key) ?? Number.NEGATIVE_INFINITY);
      return byYear || a.sort - b.sort || a.key.localeCompare(b.key);
    });
}

/** The four subscription buckets, in `sort` order. "none" and any other key are left out. Text order is not used. */
export function bucketRows(rows: readonly IpoStatRow[]): IpoStatRow[] {
  return rows
    .filter((row) => row.kind === "bucket" && BUCKET_RANK.has(row.key))
    .sort((a, b) => a.sort - b.sort || (BUCKET_RANK.get(a.key) ?? 0) - (BUCKET_RANK.get(b.key) ?? 0));
}

/** The label for a known bucket key. */
export function bucketLabel(key: string): string {
  const bucket = SUBSCRIPTION_BUCKETS.find((item) => item.key === key);
  if (!bucket) throw new RangeError(`bucketLabel: unknown subscription bucket "${key}"`);
  return bucket.label;
}

/** The four listing-day figures are withheld together. One null among them is not this case. */
export function gainsWithheld(row: IpoStatRow): boolean {
  return row.median_open === null && row.median_close === null && row.share_below_open === null && row.share_below_close === null;
}

/**
 * How many of the year's IPOs the money covers, when that is fewer than the IPOs. Null when the money itself is
 * missing, or when every IPO is in the total. Never invents a zero.
 */
export function moneyCoverage(row: IpoStatRow): string | null {
  if (row.money === null) return null;
  if (!Number.isInteger(row.money_issues) || !Number.isInteger(row.issues)) return null;
  if (row.money_issues < 0 || row.issues < 0) return null;
  if (row.money_issues >= row.issues) return null;
  return `${formatCount(row.money_issues)} of ${formatCount(row.issues)} IPOs`;
}

/** One sentence for a "none" bucket. A count of one is singular. Zero and a negative count are left out. */
export function noSubscriptionSentences(rows: readonly IpoStatRow[]): string[] {
  return rows
    .filter((row) => row.kind === "bucket" && row.key === NO_SUBSCRIPTION_KEY && Number.isInteger(row.issues) && row.issues > 0)
    .sort((a, b) => a.sort - b.sort)
    .map((row) =>
      row.issues === 1 ? "1 IPO has no usable subscription record." : `${formatCount(row.issues)} IPOs have no usable subscription record.`,
    );
}
