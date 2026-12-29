// web/lib/policy/revisions.ts: how the RBI's CPI inflation and real GDP growth projections for one quarter or financial
// year moved from meeting to meeting (#705; Brief §8, ideas row 8). Pure: stored rows in, text out, every number through
// lib/format.ts.
//
// - A period is a target's own first and last day: three months is a quarter, twelve a financial year. The half-year
//   projections of 2018–2021 are neither, so they aren't listed.
// - Meetings run in date order. A change is from the meeting before that gave a figure for the same period; "first to
//   latest" is the latest figure minus the first. Both are in percentage points, to the figures' one decimal.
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

export type RevisionPoint = {
  /** The meeting's decision date, YYYY-MM-DD. */
  date: string;
  value: string;
  /** From the meeting before; null at the first one. */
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
  /** First to latest; null when only one meeting has given a figure. */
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

function kindOf(start: string, end: string): RevisionPeriod["kind"] | null {
  const month = (d: string) => Number(d.slice(0, 4)) * 12 + Number(d.slice(5, 7));
  const months = month(end) - month(start) + 1;
  return months === 3 ? "quarter" : months === 12 ? "year" : null;
}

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
  const periods: RevisionPeriod[] = [];
  for (const [key, list] of byPeriod) {
    const [start, end] = key.split("..") as [string, string];
    const kind = kindOf(start, end);
    if (!kind) continue;
    const meetings = [...list].sort((a, b) => a.vintage_date.localeCompare(b.vintage_date));
    const first = meetings[0]!;
    const latest = meetings.at(-1)!;
    periods.push({
      key,
      label: latest.target_label,
      kind,
      end,
      points: meetings.map((row, i) => ({
        date: row.vintage_date,
        value: row.value !== null ? formatProjection(row.value) : formatProjection(row.value_low, row.value_high),
        change: i === 0 ? null : change(meetings[i - 1]!.value, row.value),
        pressRelease: row.document_id === null ? null : releases.get(row.document_id) ?? null,
        label: row.label,
        periodOver: row.vintage_date > end,
      })),
      change: meetings.length > 1 ? change(first.value, latest.value) : null,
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
