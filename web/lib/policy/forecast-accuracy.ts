// web/lib/policy/forecast-accuracy.ts: how the RBI's CPI inflation and real GDP growth projections for each quarter compare with
// the figure MoSPI first published (RBI forecast accuracy; plan approved by Anand, 30 Dec 2026). Pure: stored rows in,
// text out, every number through lib/format.ts.
//
// - Actual: the first estimate, never a later revision. A CPI quarter is the mean of its three monthly rates to one
//   decimal (derived); a month missing leaves the quarter without an actual.
// - Projections: each meeting's figure for the quarter, or, where it gave the quarter only inside a half-year, the
//   half-year's, marked H1 or H2 (as revisions.ts does, #706: leaving it out made a stale figure look like the latest).
//   A financial year's figure never counts. "First" is the earliest such meeting, "Before quarter" the last on or before
//   the quarter's first day, "Final" the last before the actual came out. A quarter no meeting ever gave on its own
//   isn't listed.
// - Miss: actual minus the before-quarter projection, in percentage points. A half-year figure, a range, or no
//   projection gives none.
// - A new base year: labelled where the actual's base differs from the one in use when the projection was made (the base
//   of the latest release by then). Figures are never converted.
// - Only quarters that have ended are listed, newest first.
import { NOT_AVAILABLE, formatAxisChange, formatProjection } from "@/lib/format";
import { pressReleaseNo } from "@/lib/policy/document";
import { MEASURES, type ProjectionHistoryRow, type ResolutionTitle } from "@/lib/policy/revisions";
import type { IndiaActualRow } from "@/lib/queries/api";

const VARIABLES = { "rbi.proj_cpi": "cpi", "rbi.proj_gdp": "gdp" } as const;

/** Why a CPI quarter has no first figure at all, by the quarter's first day (MoSPI's release of 13 July 2020). */
export const NO_ACTUAL_REASONS: Record<string, string> = {
  "cpi:2020-04-01": "MoSPI released no all-India CPI inflation rate for April or May 2020, during the lockdown.",
};

export type AccuracyProjection = {
  /** The meeting's decision date, YYYY-MM-DD. */
  date: string;
  value: string;
  /** "H1" or "H2" where the meeting gave the quarter only inside that half-year, and `value` is the half-year's. */
  halfOnly: string | null;
  pressRelease: string | null;
  /** "AI-extracted", or null for a parsed figure. */
  label: string | null;
};

export type AccuracyRow = {
  /** The quarter's first day. */
  key: string;
  quarter: string;
  first: AccuracyProjection | null;
  before: AccuracyProjection | null;
  final: AccuracyProjection | null;
  actual: { value: string; releasedOn: string; url: string } | null;
  /** Why there's no actual, where there's none. */
  missing: string | null;
  miss: string | null;
  /** The bases, where the projection and the actual are on different ones. */
  base: { then: string; now: string } | null;
};

export type AccuracyMeasure = { key: string; name: string; rows: AccuracyRow[]; derived: boolean };

type Actual = { value: number; releasedOn: string; url: string; base: string };

const round1 = (n: number) => Math.round(n * 10) / 10;

/** The quarter's actual from the releases, or null where a month (CPI) or the quarter (GDP) isn't there. */
function actualOf(releases: readonly IndiaActualRow[], start: string, end: string, variable: "cpi" | "gdp"): Actual | null {
  const inside = releases.filter((r) => r.period_start >= start && r.period_end <= end);
  if (inside.length !== (variable === "cpi" ? 3 : 1)) return null;
  const last = inside.reduce((a, b) => (b.released_on > a.released_on ? b : a));
  // Monthly rates have two decimals: summing hundredths keeps a float's tail out of the rounding.
  const value = variable === "cpi" ? Math.round(inside.reduce((sum, r) => sum + Math.round(r.value * 100), 0) / 30) / 10 : round1(last.value);
  return { value, releasedOn: last.released_on, url: last.release_url, base: last.base_year };
}

const shown = (row: ProjectionHistoryRow | undefined, releases: ReadonlyMap<number, string | null>): AccuracyProjection | null =>
  row
    ? {
        date: row.vintage_date,
        value: row.value !== null ? formatProjection(row.value) : formatProjection(row.value_low, row.value_high),
        halfOnly: isHalf(row) ? row.target_label.split(" ")[0]! : null,
        pressRelease: row.document_id === null ? null : (releases.get(row.document_id) ?? null),
        label: row.label,
      }
    : null;

function monthsIn(start: string, end: string): number {
  const month = (d: string) => Number(d.slice(0, 4)) * 12 + Number(d.slice(5, 7));
  return month(end) - month(start) + 1;
}

const isHalf = (p: ProjectionHistoryRow) => monthsIn(p.target_start!, p.target_end!) === 6;

function rowsOf(
  projections: readonly ProjectionHistoryRow[],
  releases: readonly IndiaActualRow[],
  variable: "cpi" | "gdp",
  today: string,
  numbers: ReadonlyMap<number, string | null>,
): AccuracyRow[] {
  const byQuarter = new Map<string, ProjectionHistoryRow[]>();
  for (const p of projections) {
    if (p.target_start === null || p.target_end === null || monthsIn(p.target_start, p.target_end) !== 3) continue;
    if (p.target_end >= today) continue;
    const list = byQuarter.get(p.target_start);
    if (list) list.push(p);
    else byQuarter.set(p.target_start, [p]);
  }
  const halves = projections.filter((p) => p.target_start !== null && p.target_end !== null && isHalf(p));
  const released = [...releases].sort((a, b) => a.released_on.localeCompare(b.released_on));
  return [...byQuarter]
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([start, list]) => {
      const end = list[0]!.target_end!;
      // A meeting that gave both the quarter and its half-year counts by the quarter's figure.
      const given = new Set(list.map((p) => p.vintage_date));
      const within = halves.filter((h) => h.target_start! <= start && h.target_end! >= end && !given.has(h.vintage_date));
      const own = [...list, ...within].sort((a, b) => a.vintage_date.localeCompare(b.vintage_date));
      const actual = actualOf(releases, start, end, variable);
      const before = own.findLast((p) => p.vintage_date <= start);
      const final = own.findLast((p) => !actual || p.vintage_date < actual.releasedOn);
      const baseThen = before && released.findLast((r) => r.released_on <= before.vintage_date)?.base_year;
      return {
        key: start,
        quarter: list[0]!.target_label,
        first: shown(own[0], numbers),
        before: shown(before, numbers),
        final: shown(final, numbers),
        actual: actual ? { value: formatProjection(actual.value), releasedOn: actual.releasedOn, url: actual.url } : null,
        missing: actual ? null : (NO_ACTUAL_REASONS[`${variable}:${start}`] ?? "No first figure is on the site for this quarter yet."),
        miss:
          actual && before && !isHalf(before) && before.value !== null
            ? `${formatAxisChange(round1(actual.value - before.value), 1)} pp`
            : actual
              ? NOT_AVAILABLE
              : null,
        base: actual && baseThen && baseThen !== actual.base ? { then: baseThen, now: actual.base } : null,
      };
    });
}

/**
 * Both measures' quarters; a measure with no first figures loaded is left out, so nothing is listed before the load.
 * `today` is YYYY-MM-DD: a quarter still running isn't listed.
 */
export function accuracyMeasures(
  projections: readonly ProjectionHistoryRow[],
  actuals: readonly IndiaActualRow[],
  resolutions: readonly ResolutionTitle[],
  today: string,
): AccuracyMeasure[] {
  const numbers = new Map(resolutions.map((d) => [d.id, pressReleaseNo(d)]));
  return MEASURES.flatMap(({ key, name }) => {
    const variable = VARIABLES[key];
    const releases = actuals.filter((a) => a.variable === variable);
    if (releases.length === 0) return [];
    // Quarters older than the first release on file aren't "missing a figure": they're outside what was collected.
    const from = releases.reduce((min, r) => (r.period_start < min ? r.period_start : min), releases[0]!.period_start);
    const rows = rowsOf(projections.filter((p) => p.series_key === key), releases, variable, today, numbers).filter((r) => r.key >= from);
    return rows.length === 0 ? [] : [{ key, name, rows, derived: variable === "cpi" }];
  });
}
