// web/lib/ipo/years.ts: the 1-to-5-year page's rows, filters and empty cells. Pure. Nothing here computes a
// figure. A median, a share or a gap in points is a stored field, or it is absent. A year is found by its
// `year` field, never by its place in the JSON list. A filter compares a stored value. Dates are read as
// YYYY-MM-DD strings. Nothing reads the visitor's clock, and nothing decides "too few" from a count: a null
// figure is already the database's answer.
import { formatCount } from "@/lib/format";
import { latestIsoDate, listingYear, UNCLASSIFIED } from "@/lib/ipo/list";
import type { IpoHorizonStatRow, IpoLeadRow, IpoYear, IpoYearsRow } from "@/lib/queries/api";

export const HORIZON_YEARS = [1, 2, 3, 4, 5] as const;
export type HorizonYear = (typeof HORIZON_YEARS)[number];
export const LEAD_YEARS = [2, 3, 4, 5] as const;
export type LeadYear = (typeof LEAD_YEARS)[number];

export const HORIZON_FEW = "Fewer than 5 IPOs";
export const LEAD_FEW = "Fewer than 10 IPOs";
export const NOT_REACHED = "Not reached yet";
export const STOPPED = "Stopped trading";
export const HELD_WORD = "Held";

export const AVERAGE_NOTE = "The average is pulled up by a few big winners. The median is the middle IPO.";
export const LEAD_NOTE =
  "Measured from the end of year 1, so the first year's lead isn't counted twice. A past pattern, not a forecast.";
export const PRICE_NOTE = "Price only: dividends are left out. Price shows what happened, not why.";

export const LEAD_GROUPS = [
  { group: "ahead", label: "Ahead of the Nifty 50 at year 1" },
  { group: "behind", label: "Not ahead at year 1" },
] as const;

/** "1 year", then "2 years" and on. The label of a stored year, not a date computed from the listing. */
export function afterLabel(year: number): string {
  return year === 1 ? "1 year" : `${year} years`;
}

function wholeYear(key: string): number | null {
  if (!/^\d+$/.test(key)) return null;
  const year = Number(key);
  return Number.isSafeInteger(year) ? year : null;
}

/**
 * Listing-year keys, newest first. "all" is the select's own first option and is left out. A key that is not a
 * whole year sorts last. `sort` is not this order: two keys are compared as numbers, so 1000 stays ahead of 999.
 */
export function horizonKeyOptions(rows: readonly Pick<IpoHorizonStatRow, "key">[]): string[] {
  const keys = new Set<string>();
  for (const row of rows) if (row.key !== "all") keys.add(row.key);
  return [...keys].sort((a, b) => {
    const aYear = wholeYear(a);
    const bYear = wholeYear(b);
    if (aYear !== null && bYear !== null && aYear !== bYear) return bYear - aYear;
    if (aYear !== null && bYear === null) return -1;
    if (aYear === null && bYear !== null) return 1;
    return a < b ? 1 : a > b ? -1 : 0;
  });
}

/** The row for this listing-year key and this year after listing. The list's order is not the year. */
export function horizonFor(rows: readonly IpoHorizonStatRow[], key: string, year: HorizonYear): IpoHorizonStatRow | undefined {
  return rows.find((row) => row.key === key && row.year === year);
}

/** The row for this group at this year. The list's order is not the year. */
export function leadFor(rows: readonly IpoLeadRow[], group: IpoLeadRow["group"], year: LeadYear): IpoLeadRow | undefined {
  return rows.find((row) => row.group === group && row.year === year);
}

/** The line under the IPOs count. Hidden unless `ended` is a whole number above 0. */
export function endedLine(ended: number): string | null {
  if (!Number.isInteger(ended) || ended <= 0) return null;
  return `${formatCount(ended)} more stopped trading first`;
}

export type AggregateCell =
  | { kind: "count"; value: number }
  | { kind: "return"; value: number }
  | { kind: "share"; value: number }
  | { kind: "points"; value: number }
  | { kind: "few" }
  | { kind: "unreached" };

function figure(value: number | null | undefined, present: AggregateCell): AggregateCell {
  return value == null ? { kind: "few" } : present;
}

/**
 * The IPOs column. `n` is the count. `issues` already includes the companies that stopped trading, so showing it
 * beside the line under this count would count them twice. A missing row has not been reached.
 */
export function horizonIpos(row: IpoHorizonStatRow | undefined): AggregateCell {
  if (!row) return { kind: "unreached" };
  return { kind: "count", value: row.n };
}

export function horizonReturn(
  row: IpoHorizonStatRow | undefined,
  field: "median" | "mean" | "median_nifty_50",
): AggregateCell {
  if (!row) return { kind: "unreached" };
  const value = row[field];
  return figure(value, { kind: "return", value: value ?? 0 });
}

export function horizonShare(
  row: IpoHorizonStatRow | undefined,
  field: "share_ahead" | "share_below_listing" | "share_below_issue",
): AggregateCell {
  if (!row) return { kind: "unreached" };
  const value = row[field];
  return figure(value, { kind: "share", value: value ?? 0 });
}

/** The lead table's IPOs column is `n`. There is no issue count on that view. A missing row has not been reached. */
export function leadIpos(row: IpoLeadRow | undefined): AggregateCell {
  if (!row) return { kind: "unreached" };
  return { kind: "count", value: row.n };
}

export function leadShare(row: IpoLeadRow | undefined): AggregateCell {
  if (!row) return { kind: "unreached" };
  const value = row.share_ahead;
  return figure(value, { kind: "share", value: value ?? 0 });
}

export function leadPoints(row: IpoLeadRow | undefined): AggregateCell {
  if (!row) return { kind: "unreached" };
  const value = row.median_excess;
  return figure(value, { kind: "points", value: value ?? 0 });
}

/** One anniversary, found by `year`. A list that is not an array has none. Position is never used. */
export function yearEntry(row: IpoYearsRow, year: HorizonYear): IpoYear | undefined {
  if (!Array.isArray(row.years)) return undefined;
  return row.years.find((item) => item.year === year);
}

export type YearMeasure = "return" | "excess";

export type YearCell =
  | { kind: "return"; value: number; under: number | null; note: string | null }
  | { kind: "points"; value: number; under: number | null; note: string | null }
  | { kind: "pending" | "ended" | "held" | "na" | "dash"; note: string | null };

function topFigure(entry: IpoYear | undefined, measure: YearMeasure): number | null {
  if (!entry || entry.state !== "ok") return null;
  const value = measure === "return" ? entry.value : entry.excess_nifty_50;
  return value == null ? null : value;
}

/** True when none of the five years has the figure this view shows on top. */
export function allFiveWithoutFigure(row: IpoYearsRow, measure: YearMeasure): boolean {
  return HORIZON_YEARS.every((year) => topFigure(yearEntry(row, year), measure) === null);
}

function cellNote(row: IpoYearsRow, measure: YearMeasure): string | null {
  if (!allFiveWithoutFigure(row, measure)) return null;
  return row.note;
}

/**
 * What one year cell shows. A state other than `ok` replaces the numbers, even when a number was stored.
 * A missing entry is pending: that year is not in the list yet. `no_issue_price` reads "N/A", as on the issue page.
 * The row note is the tooltip only when all five top figures of this view are null.
 */
export function yearCell(row: IpoYearsRow, year: HorizonYear, measure: YearMeasure): YearCell {
  const note = cellNote(row, measure);
  const entry = yearEntry(row, year);
  if (!entry || entry.state === "pending") return { kind: "pending", note };
  if (entry.state === "ended") return { kind: "ended", note };
  if (entry.state === "held") return { kind: "held", note };
  if (entry.state === "missing" || entry.state === "no_issue_price") return { kind: "na", note };
  const value = measure === "return" ? entry.value : entry.excess_nifty_50;
  if (value == null) return { kind: "dash", note };
  if (measure === "return") return { kind: "return", value, under: entry.from_issue ?? null, note };
  return { kind: "points", value, under: entry.nifty_50 ?? null, note };
}

/** The number a year column sorts by: the figure on top, or null when the cell has none. */
export function yearSortValue(row: IpoYearsRow, year: HorizonYear, measure: YearMeasure): number | null {
  const cell = yearCell(row, year, measure);
  return cell.kind === "return" || cell.kind === "points" ? cell.value : null;
}

/**
 * An IPO has five years when the year-5 entry exists and is not pending. Pending, and a missing entry, have not
 * reached that anniversary. Ended, held, missing and a year with no issue price have reached it.
 */
export function hasFiveYears(row: IpoYearsRow): boolean {
  const entry = yearEntry(row, 5);
  return entry !== undefined && entry.state !== "pending";
}

export type YearFilters = {
  /** A listing year, or null for every year. */
  year: string | null;
  /** An NSE industry, `UNCLASSIFIED` for a missing one, or null for every industry. */
  industry: string | null;
  /** Keep only IPOs whose year-5 entry has been reached. */
  fiveYears: boolean;
};

export const NO_YEAR_FILTERS: YearFilters = { year: null, industry: null, fiveYears: false };

export function applyYearFilters(rows: readonly IpoYearsRow[], filters: YearFilters): IpoYearsRow[] {
  return rows.filter((row) => {
    if (filters.year !== null && listingYear(row) !== filters.year) return false;
    if (filters.industry === UNCLASSIFIED) {
      if (row.industry !== null) return false;
    } else if (filters.industry !== null && row.industry !== filters.industry) return false;
    if (filters.fiveYears && !hasFiveYears(row)) return false;
    return true;
  });
}

/** The latest stored date on the every-IPO list: listing, last traded, and each year's own date. */
export function yearsDataTo(rows: readonly IpoYearsRow[]): string | null {
  const dates: (string | null)[] = [];
  for (const row of rows) {
    dates.push(row.listing_date, row.last_traded);
    if (!Array.isArray(row.years)) continue;
    for (const year of row.years) dates.push(year.on_date);
  }
  return latestIsoDate(dates);
}
