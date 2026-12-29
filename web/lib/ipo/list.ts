// web/lib/ipo/list.ts: the IPO list's gate, order, filters and empty cells. Pure. Nothing here computes a figure
// for display. A filter compares a stored value, converted only into the unit its box is labelled in (full rupees
// against crore). A row with no value for a filtered field is left out. Dates are compared as YYYY-MM-DD strings
// or read in Asia/Kolkata from a stored instant. Nothing reads the visitor's clock.
import { parseBound } from "@/lib/equity/screener";
import { dateInZone, formatDate, formatReleaseTime } from "@/lib/format";
import type { FieldPolicyRow, IpoRow } from "@/lib/queries/api";

/** The field policy that shows the IPO pages. No row means hidden: the database fails closed, and so does the page. */
export const IPO_FIELD = "site.ipo";

const IST = "Asia/Kolkata" as const;

/** The two comparison indexes' own source lines (core.source and core.series carry the same words). */
export const NIFTY_IPO_SOURCE = "Source: NSE Indices";
export const NIFTY_50_SOURCE = "Source: NSE Indices, via Yahoo Finance";
/** One crore, in rupees. The issue-size boxes are labelled in crore; the row stores full rupees. */
const RUPEES_PER_CRORE = 10_000_000;

/** Whether the page is published: a row for the field with status `shown` or `labelled`. */
export function ipoShown(policies: readonly FieldPolicyRow[] | null): boolean {
  const row = policies?.find((p) => p.field_key === IPO_FIELD) ?? null;
  return row !== null && (row.status === "shown" || row.status === "labelled");
}

const OPEN_RANK = { open: 0, upcoming: 1, closed: 2 } as const;

/** The words for a row that is not yet listed. No colour goes with them. */
export function statusWord(status: keyof typeof OPEN_RANK): string {
  if (status === "open") return "Open";
  if (status === "upcoming") return "Upcoming";
  return "Awaiting listing";
}

/** Open, then upcoming, then closed and not yet listed. Within a status, the earlier open date, then slug. */
export function openRows(rows: readonly IpoRow[]): IpoRow[] {
  return rows
    .filter((row): row is IpoRow & { status: keyof typeof OPEN_RANK } => row.status !== "listed")
    .sort((a, b) => OPEN_RANK[a.status] - OPEN_RANK[b.status] || a.open_date.localeCompare(b.open_date) || a.slug.localeCompare(b.slug));
}

/** Listed rows, newest listing first. A row with no listing date sorts last; slug breaks a tie. */
export function listedRows(rows: readonly IpoRow[]): IpoRow[] {
  return rows
    .filter((row) => row.status === "listed")
    .sort((a, b) => (b.listing_date ?? "").localeCompare(a.listing_date ?? "") || a.slug.localeCompare(b.slug));
}

/** The listing year, taken from the stored date. Null when the row has no listing date. */
export function listingYear(row: { listing_date: string | null }): string | null {
  return row.listing_date !== null && /^\d{4}-\d{2}-\d{2}$/.test(row.listing_date) ? row.listing_date.slice(0, 4) : null;
}

/** What a missing NSE industry reads as: the list's filter, and the issue page's header. */
export const UNCLASSIFIED = "Unclassified";

export type IpoFilters = {
  /** A listing year, or null for every year. */
  year: string | null;
  /** An NSE industry, `UNCLASSIFIED` for a missing one, or null for every industry. */
  industry: string | null;
  /** Issue size in ₹ crore. Empty or not a number: that end is ignored. */
  sizeFrom: string;
  sizeTo: string;
};

export const NO_IPO_FILTERS: IpoFilters = { year: null, industry: null, sizeFrom: "", sizeTo: "" };

/** The crore box as full rupees, or null when the box is empty or not a number. Rounded to the rupee. */
function boundRupees(text: string): number | null {
  const crore = parseBound(text);
  return crore === null ? null : Math.round(crore * RUPEES_PER_CRORE);
}

export function filtersActive(filters: IpoFilters): boolean {
  return filters.year !== null || filters.industry !== null || boundRupees(filters.sizeFrom) !== null || boundRupees(filters.sizeTo) !== null;
}

/**
 * The listed rows that match. A year filter uses the listing date only. An industry filter uses the NSE industry,
 * and `UNCLASSIFIED` matches a missing one. A size filter uses issue size; a row with no size is left out.
 */
export function applyIpoFilters(rows: readonly IpoRow[], filters: IpoFilters): IpoRow[] {
  const from = boundRupees(filters.sizeFrom);
  const to = boundRupees(filters.sizeTo);
  const sizeOn = from !== null || to !== null;
  return rows.filter((row) => {
    if (filters.year !== null && listingYear(row) !== filters.year) return false;
    if (filters.industry === UNCLASSIFIED) {
      if (row.industry !== null) return false;
    } else if (filters.industry !== null && row.industry !== filters.industry) return false;
    if (sizeOn) {
      if (row.issue_rupees === null) return false;
      if (from !== null && row.issue_rupees < from) return false;
      if (to !== null && row.issue_rupees > to) return false;
    }
    return true;
  });
}

/** Listing years present in the rows, newest first. */
export function listingYears(rows: readonly { listing_date: string | null }[]): string[] {
  const years = new Set<string>();
  for (const row of rows) {
    const year = listingYear(row);
    if (year) years.add(year);
  }
  return [...years].sort((a, b) => (a < b ? 1 : -1));
}

/** NSE industries present in the rows, A to Z, with "Unclassified" last when any row has none. */
export function industryOptions(rows: readonly { industry: string | null }[]): string[] {
  const names = new Set<string>();
  let missing = false;
  for (const row of rows) {
    if (row.industry === null) missing = true;
    else if (row.industry !== UNCLASSIFIED) names.add(row.industry);
  }
  const options = [...names].sort((a, b) => a.localeCompare(b, "en"));
  if (missing) options.push(UNCLASSIFIED);
  return options;
}

/** The latest YYYY-MM-DD among the dates. Anything else is ignored. No clock is read. */
export function latestIsoDate(dates: readonly (string | null | undefined)[]): string | null {
  let best: string | null = null;
  for (const date of dates) {
    if (date == null || !/^\d{4}-\d{2}-\d{2}$/.test(date)) continue;
    if (best === null || date > best) best = date;
  }
  return best;
}

/**
 * The newest book's day in the open panel, in IST. No book: null, and the footer shows only the checked time.
 * Open, close and listing dates are left out: they can still be to come. No clock is read.
 */
export function openDataTo(rows: readonly IpoRow[]): string | null {
  const dates: (string | null)[] = [];
  for (const row of openRows(rows)) {
    if (row.book_as_on) dates.push(dateInZone(row.book_as_on, IST));
  }
  return latestIsoDate(dates);
}

/** The latest date in the listed panel: listing, last traded, and the return's date. */
export function listedDataTo(rows: readonly IpoRow[]): string | null {
  const dates: (string | null)[] = [];
  for (const row of listedRows(rows)) dates.push(row.listing_date, row.last_traded, row.return_date);
  return latestIsoDate(dates);
}

/** The book's time, in IST, under a subscription multiple. The instant already carries its offset. */
export function bookTime(asOn: string): string {
  return `${formatDate(dateInZone(asOn, IST))}, ${formatReleaseTime(asOn, IST)}`;
}

export function nowSymbolLine(symbol: string): string {
  return `now ${symbol}`;
}

export function lastTradedLine(date: string): string {
  return `last traded ${formatDate(date)}`;
}

export type EmptyCell = { kind: "value" } | { kind: "na"; note: string } | { kind: "dash" } | { kind: "held" };

/** A held book reads "Held". Any other empty subscription is a dash: the book has no note of its own. */
export function subscriptionCell(row: IpoRow): EmptyCell {
  if (row.book_state === "held") return { kind: "held" };
  if (row.total_times === null) return { kind: "dash" };
  return { kind: "value" };
}

/** An empty number with a note reads "N/A"; with no note, a dash. A value is a value whatever the note says. */
export function notedCell(value: number | null, note: string | null): EmptyCell {
  if (value !== null) return { kind: "value" };
  if (note) return { kind: "na", note };
  return { kind: "dash" };
}
