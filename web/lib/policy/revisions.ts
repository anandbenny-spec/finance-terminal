// web/lib/policy/revisions.ts: how the RBI's CPI inflation and real GDP growth projections for one quarter or financial
// year moved from meeting to meeting (#705; Brief §8, ideas row 8). Pure: stored rows in, text out, every number through
// lib/format.ts.
//
// - A period is a target's own first and last day: three months is a quarter, twelve a financial year. The half-year
//   projections of 2018–2021 are neither, so they aren't listed as periods.
// - A meeting that gave a quarter only inside its half-year is still part of that quarter's history, as its own row
//   holding the half-year's figure (#706's review: leaving it out made "latest" stale and pinned changes on the wrong
//   meeting). Neither end of a half-year range is taken to be the quarter's.
// - Meetings run in date order. A change is from the row above, and none is worked out to or from a half-year row.
//   "First to latest" is the period's own latest figure minus its own first. Both are in percentage points, to the
//   figures' one decimal.
// - A change needs a single figure at both ends: a range has none ("—").
import { NOT_AVAILABLE, formatAxisChange, formatProjection } from "@/lib/format";
import { pressReleaseNo } from "@/lib/policy/document";
import type { DocumentRow, ForecastRow } from "@/lib/queries/api";

export const MEASURES = [
  { key: "rbi.proj_cpi", name: "CPI inflation" },
  { key: "rbi.proj_gdp", name: "Real GDP growth" },
] as const;

export type ProjectionHistoryRow = Pick<
  ForecastRow,
  "series_key" | "vintage_date" | "target_label" | "target_start" | "target_end" | "value" | "value_low" | "value_high" | "label" | "document_id"
>;

export type ResolutionTitle = Pick<DocumentRow, "id" | "title">;

/** The change column beside a half-year row: it covers two quarters, so there's nothing like for like to subtract. */
export const NOT_WORKED_OUT = "not worked out";

export type RevisionPoint = {
  /** The meeting's decision date, YYYY-MM-DD. */
  date: string;
  value: string;
  /** "H1" or "H2" where the meeting gave this quarter only inside that half-year, and `value` is the half-year's. */
  halfOnly: string | null;
  /** From the row above; null at the first one; NOT_WORKED_OUT where this row or the one above is half-year only. */
  change: string | null;
  pressRelease: string | null;
  /** "AI-extracted", or null for a parsed figure. */
  label: string | null;
  /** The meeting came after the period's last day. */
  periodOver: boolean;
};

export type RevisionPeriod = {
  /** First and last day: the same key in both measures. */
  key: string;
  label: string;
  kind: "year" | "quarter";
  end: string;
  /** Oldest meeting first. */
  points: RevisionPoint[];
  /** First to latest of the period's own figures; null when only one meeting has given one. */
  change: string | null;
};

export type RevisionMeasure = {
  key: string;
  name: string;
  /** Financial years, then quarters, each latest first. */
  periods: RevisionPeriod[];
  /** The period the panel opens on: the financial year the latest meeting fell in. */
  opening: string | null;
};

function monthsIn(start: string, end: string): number {
  const month = (d: string) => Number(d.slice(0, 4)) * 12 + Number(d.slice(5, 7));
  return month(end) - month(start) + 1;
}

function kindOf(start: string, end: string): RevisionPeriod["kind"] | null {
  const months = monthsIn(start, end);
  return months === 3 ? "quarter" : months === 12 ? "year" : null;
}

const byMeeting = (a: ProjectionHistoryRow, b: ProjectionHistoryRow) => a.vintage_date.localeCompare(b.vintage_date);

function change(from: number | null, to: number | null): string {
  if (from === null || to === null) return NOT_AVAILABLE;
  // Both are one-decimal figures: rounding takes the float's tail off the difference.
  return `${formatAxisChange(Math.round((to - from) * 10) / 10, 1)} pp`;
}

function periodsOf(rows: readonly ProjectionHistoryRow[], releases: ReadonlyMap<number, string | null>): RevisionPeriod[] {
  const byPeriod = new Map<string, ProjectionHistoryRow[]>();
  for (const row of rows) {
    if (row.target_start === null || row.target_end === null) continue;
    const key = `${row.target_start}..${row.target_end}`;
    const list = byPeriod.get(key);
    if (list) list.push(row);
    else byPeriod.set(key, [row]);
  }
  const halves = rows.filter((r) => r.target_start !== null && r.target_end !== null && monthsIn(r.target_start, r.target_end) === 6);
  const periods: RevisionPeriod[] = [];
  for (const [key, list] of byPeriod) {
    const [start, end] = key.split("..") as [string, string];
    const kind = kindOf(start, end);
    if (!kind) continue;
    const own = [...list].sort(byMeeting);
    const first = own[0]!;
    const latest = own.at(-1)!;
    // The meetings that gave this period only inside a half-year (only a quarter fits in one, never a year).
    const given = new Set(own.map((r) => r.vintage_date));
    const within = new Set(halves.filter((h) => h.target_start! <= start && h.target_end! >= end && !given.has(h.vintage_date)));
    const meetings = [...own, ...within].sort(byMeeting);
    periods.push({
      key,
      label: latest.target_label,
      kind,
      end,
      points: meetings.map((row, i) => {
        const above = meetings[i - 1];
        return {
          date: row.vintage_date,
          value: row.value !== null ? formatProjection(row.value) : formatProjection(row.value_low, row.value_high),
          halfOnly: within.has(row) ? row.target_label.split(" ")[0]! : null,
          change: !above ? null : within.has(row) || within.has(above) ? NOT_WORKED_OUT : change(above.value, row.value),
          pressRelease: row.document_id === null ? null : releases.get(row.document_id) ?? null,
          label: row.label,
          periodOver: row.vintage_date > end,
        };
      }),
      change: own.length > 1 ? change(first.value, latest.value) : null,
    });
  }
  return periods.sort((a, b) => (a.kind === b.kind ? b.end.localeCompare(a.end) : a.kind === "year" ? -1 : 1));
}

/** Both measures' periods, each with its meetings; a measure with no rows is left out. */
export function revisionMeasures(rows: readonly ProjectionHistoryRow[], resolutions: readonly ResolutionTitle[]): RevisionMeasure[] {
  const releases = new Map(resolutions.map((d) => [d.id, pressReleaseNo(d)]));
  return MEASURES.flatMap(({ key, name }) => {
    const own = rows.filter((r) => r.series_key === key);
    const periods = periodsOf(own, releases);
    if (periods.length === 0) return [];
    const latest = own.reduce((max, r) => (r.vintage_date > max ? r.vintage_date : max), "");
    const current = periods.find((p) => p.kind === "year" && p.key.split("..")[0]! <= latest && latest <= p.end);
    return [{ key, name, periods, opening: (current ?? periods[0]!).key }];
  });
}
