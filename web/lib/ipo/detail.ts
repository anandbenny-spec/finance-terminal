// web/lib/ipo/detail.ts: the issue page's pure rules. Nothing here reads a view or computes a figure the row
// didn't already store. A split is shown as filed. A book is the later final day, or the newest day when none is final.
// A return cell shows its state, or the stored numbers, and a null number stays null. Relative prices are plotted
// as stored: they already start at 100, and this file does not rescale them.
import { dateInZone, formatCount, formatDate, formatRupeesAsCrore } from "@/lib/format";
import { latestIsoDate, UNCLASSIFIED } from "@/lib/ipo/list";
import type { IpoDetailRow, IpoPriceRow, IpoReturnRow, IpoRow, IpoSubscriptionRow } from "@/lib/queries/api";

const IST = "Asia/Kolkata" as const;

/** An issue that has listed. The page then shows the listing stats and the performance section. */
export function issueListed(status: IpoRow["status"]): boolean {
  return status === "listed";
}

/** The NSE industry, or "Unclassified" when the record has none. */
export function industryLabel(industry: string | null): string {
  return industry ?? UNCLASSIFIED;
}

/** Exchanges joined as filed. Empty when the record names none. */
export function exchangesLabel(exchanges: readonly string[]): string | null {
  const text = exchanges.map((name) => name.trim()).filter((name) => name !== "").join(", ");
  return text === "" ? null : text;
}

/** A company that no longer trades. The date is the stored last session. */
export function stoppedTradingLine(date: string): string {
  return `No trades on NSE since ${formatDate(date)}`;
}

export const SPLIT_NOTE = "NSE's record doesn't state the split.";

export type FiledPart = { kind: "none" } | { kind: "unstated" } | { kind: "blank" } | { kind: "amount"; text: string };

/** The filed amount, in shares or rupees or both, each with "up to". Null when neither number was filed. */
export function filedAmount(shares: number | null, rupees: number | null): string | null {
  const parts: string[] = [];
  if (shares !== null) parts.push(`up to ${formatCount(shares, "IN")} shares`);
  if (rupees !== null) parts.push(`up to ${formatRupeesAsCrore(rupees)}`);
  return parts.length === 0 ? null : parts.join(", ");
}

function statedPart(shares: number | null, rupees: number | null): FiledPart {
  const text = filedAmount(shares, rupees);
  return text === null ? { kind: "blank" } : { kind: "amount", text };
}

/**
 * Fresh issue and offer for sale. `both`, `fresh_only` and `ofs_only` show each part as filed; the part the
 * record says does not exist reads "None". `not_stated` and `no_text` read "N/A" with `SPLIT_NOTE`.
 */
export function splitParts(row: Pick<IpoDetailRow, "split_kind" | "fresh_shares" | "fresh_rupees" | "ofs_shares" | "ofs_rupees">): {
  fresh: FiledPart;
  ofs: FiledPart;
} {
  if (row.split_kind === "not_stated" || row.split_kind === "no_text") return { fresh: { kind: "unstated" }, ofs: { kind: "unstated" } };
  if (row.split_kind === "fresh_only") return { fresh: statedPart(row.fresh_shares, row.fresh_rupees), ofs: { kind: "none" } };
  if (row.split_kind === "ofs_only") return { fresh: { kind: "none" }, ofs: statedPart(row.ofs_shares, row.ofs_rupees) };
  return { fresh: statedPart(row.fresh_shares, row.fresh_rupees), ofs: statedPart(row.ofs_shares, row.ofs_rupees) };
}

export const HELD_BOOK = "Held: NSE's record of this book is damaged.";
export const NO_BOOK = "Not in NSE's issue record.";
/** One filed day whose chosen rows are final. */
export const ONE_DAY_BOOK = "Final figures. Day-by-day figures exist only for issues tracked while open.";
/** One filed day whose chosen rows are not final. The day-by-day table needs a second day. */
export const ONE_DAY_NOT_FINAL = "Not final yet. The day-by-day table starts with the second day's book.";
/** The line between the category table and the day-by-day table. */
export const DAY_BY_DAY = "Day by day, times subscribed";

export type BookColumn = { category: string; label: string };

export type SubscriptionBook = {
  /** The later final day's rows, or the newest day's when no day is final. Filed sort order. */
  chosen: IpoSubscriptionRow[];
  /** Every book date, oldest first. */
  days: string[];
  /** Every category, in filed sort order. The label is the one on the newest day that has it. */
  columns: BookColumn[];
};

/** The later final day if any row is final, otherwise the newest day. Null when there are no rows. */
export function chosenBookDate(rows: readonly IpoSubscriptionRow[]): string | null {
  let newest: string | null = null;
  let finalDay: string | null = null;
  for (const row of rows) {
    if (newest === null || row.book_date > newest) newest = row.book_date;
    if (row.is_final && (finalDay === null || row.book_date > finalDay)) finalDay = row.book_date;
  }
  return finalDay ?? newest;
}

/** The category table and, when more than one day was filed, the columns of the day-by-day table. */
export function subscriptionBook(rows: readonly IpoSubscriptionRow[]): SubscriptionBook {
  const day = chosenBookDate(rows);
  const chosen = rows
    .filter((row) => row.book_date === day)
    .sort((a, b) => a.sort - b.sort || a.label.localeCompare(b.label) || a.category.localeCompare(b.category));
  const days = [...new Set(rows.map((row) => row.book_date))].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  const meta = new Map<string, { label: string; sort: number; date: string }>();
  for (const row of rows) {
    const prev = meta.get(row.category);
    if (!prev || row.book_date > prev.date) meta.set(row.category, { label: row.label, sort: row.sort, date: row.book_date });
  }
  const columns = [...meta.entries()]
    .map(([category, item]) => ({ category, label: item.label, sort: item.sort }))
    .sort((a, b) => a.sort - b.sort || a.label.localeCompare(b.label) || a.category.localeCompare(b.category))
    .map(({ category, label }) => ({ category, label }));
  return { chosen, days, columns };
}

export const RETURN_HORIZONS = [
  ["m1", "1 month"],
  ["m3", "3 months"],
  ["m6", "6 months"],
  ["y1", "1 year"],
  ["y2", "2 years"],
  ["y3", "3 years"],
  ["y4", "4 years"],
  ["y5", "5 years"],
  ["latest", "Latest"],
] as const;

export type ReturnHorizon = (typeof RETURN_HORIZONS)[number][0];

/** The words a return cell shows when its state is not `ok`. */
export const RETURN_WORDS = {
  pending: "Not reached yet",
  ended: "Stopped trading",
  held: "Held while a share action is checked",
  missing: "Not traded",
  no_issue_price: "N/A",
} as const;

export type ReturnFigures = {
  value: number | null;
  nifty50: number | null;
  niftyIpo: number | null;
  excess50: number | null;
  excessIpo: number | null;
};

export type ReturnCell = { kind: "absent" } | { kind: "words"; text: string } | { kind: "figures"; figures: ReturnFigures };

/** One base at one horizon. A state other than `ok` replaces the numbers, even when a number was stored. */
export function returnCell(row: IpoReturnRow | undefined): ReturnCell {
  if (!row) return { kind: "absent" };
  if (row.state !== "ok") return { kind: "words", text: RETURN_WORDS[row.state] };
  return {
    kind: "figures",
    figures: {
      value: row.value,
      nifty50: row.nifty_50,
      niftyIpo: row.nifty_ipo,
      excess50: row.excess_nifty_50,
      excessIpo: row.excess_nifty_ipo,
    },
  };
}

export type PerformanceRow = { horizon: ReturnHorizon; label: string; close: ReturnCell; issue: ReturnCell };

/** The nine horizons, each from the first day's close and from the issue price. A missing row stays absent. */
export function performanceRows(rows: readonly IpoReturnRow[]): PerformanceRow[] {
  return RETURN_HORIZONS.map(([horizon, label]) => ({
    horizon,
    label,
    close: returnCell(rows.find((row) => row.horizon === horizon && row.base === "listing_close")),
    issue: returnCell(rows.find((row) => row.horizon === horizon && row.base === "issue")),
  }));
}

export type IndexChoice = "nifty50" | "niftyIpo";

export type RelativeSeries = { id: string; entity: "IN" | "third"; data: { time: string; value: number }[] };

/**
 * True when this issue has prices and none of them carries a Nifty IPO value. An empty history is not that case:
 * there is nothing to place before the index.
 */
export function niftyIpoMissing(prices: readonly IpoPriceRow[]): boolean {
  return prices.length > 0 && prices.every((row) => row.nifty_ipo_rel === null);
}

/** Relative points as stored, oldest first. A null is left out. A later row for the same day replaces an earlier one. */
export function relativePoints(prices: readonly IpoPriceRow[], key: "rel" | "nifty_50_rel" | "nifty_ipo_rel"): { time: string; value: number }[] {
  const sorted = [...prices].sort((a, b) => a.trade_date.localeCompare(b.trade_date) || Number(a.is_weekly) - Number(b.is_weekly));
  const byTime = new Map<string, number | null>();
  for (const row of sorted) byTime.set(row.trade_date, row[key]);
  const points: { time: string; value: number }[] = [];
  for (const [time, value] of byTime) {
    if (value !== null) points.push({ time, value });
  }
  return points;
}

/**
 * The company line and one index. At most two series. Values are copied, not rebased: a stored 100 stays 100.
 * An index with no values is left out.
 */
export function chartSeries(prices: readonly IpoPriceRow[], index: IndexChoice): RelativeSeries[] {
  const series: RelativeSeries[] = [];
  const company = relativePoints(prices, "rel");
  if (company.length > 0) series.push({ id: "company", entity: "IN", data: company });
  const indexPoints = relativePoints(prices, index === "nifty50" ? "nifty_50_rel" : "nifty_ipo_rel");
  if (indexPoints.length > 0) series.push({ id: index === "nifty50" ? "nifty-50" : "nifty-ipo", entity: "third", data: indexPoints });
  return series;
}

export const NIFTY_IPO_AFTER = "The Nifty IPO index starts in January 2017, after this listing.";

export const NIFTY_IPO_NONE = "No Nifty IPO comparison is available for this issue.";

/** Why the Nifty IPO line is missing. Only an issue listed before 2017 is older than the index. */
export function niftyIpoNote(prices: readonly IpoPriceRow[]): string {
  const before = prices.some((row) => row.trade_date < "2017-01-01");
  return before ? NIFTY_IPO_AFTER : NIFTY_IPO_NONE;
}

export const RELATIVE_NOTE =
  "100 is the first day's closing price, and each index's close that day. One close a week after the first 13 months. Nifty IPO values before 19 Jul 2024 are back-calculated by NSE Indices.";

/**
 * The latest date of a book, a price or a return. Opening, closing, listing, allotment, refund and demat dates
 * are left out: they can still be to come. A book's instant is its day in IST. No clock is read.
 */
export function issueDataTo(
  detail: Pick<IpoDetailRow, "open_date" | "close_date" | "listing_date" | "allotment_date" | "refund_date" | "demat_date" | "last_traded" | "return_date" | "book_as_on">,
  subscription: readonly Pick<IpoSubscriptionRow, "book_date" | "as_on">[],
  returns: readonly Pick<IpoReturnRow, "on_date">[],
  prices: readonly Pick<IpoPriceRow, "trade_date">[],
): string | null {
  const dates: (string | null)[] = [detail.last_traded, detail.return_date];
  if (detail.book_as_on) dates.push(dateInZone(detail.book_as_on, IST));
  for (const row of subscription) {
    dates.push(row.book_date);
    if (row.as_on) dates.push(dateInZone(row.as_on, IST));
  }
  for (const row of returns) dates.push(row.on_date);
  for (const row of prices) dates.push(row.trade_date);
  return latestIsoDate(dates);
}
