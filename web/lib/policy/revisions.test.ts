// How the RBI's projections moved (#705): meetings in date order, the change figures, and which periods are listed.
// Every row below is a stored one (api.forecasts and api.documents, dev, 29 Dec 2026), given out of order on purpose.
import { describe, expect, it } from "vitest";
import { revisionMeasures, type ProjectionHistoryRow, type ResolutionTitle } from "./revisions";

const QUARTER_ENDS: Record<string, [string, string]> = {
  "Q2 2026-27": ["2026-07-01", "2026-09-30"],
  "Q2 2027-28": ["2027-07-01", "2027-09-30"],
  "FY 2026-27": ["2026-04-01", "2027-03-31"],
  "FY 2020-21": ["2020-04-01", "2021-03-31"],
  "H2 2018-19": ["2018-10-01", "2019-03-31"],
};

function row(measure: "cpi" | "gdp", period: string, vintage: string, value: number | null, doc: number, range?: [number, number]): ProjectionHistoryRow {
  const [start, end] = QUARTER_ENDS[period]!;
  return {
    series_key: `rbi.proj_${measure}`, vintage_date: vintage, target_label: period, target_start: start, target_end: end,
    value, value_low: range?.[0] ?? null, value_high: range?.[1] ?? null, label: null, document_id: doc,
  };
}

const RELEASES: ResolutionTitle[] = (
  [
    [189, "2018-2019/1299"], [196, "2019-2020/1890"], [200, "2020-2021/453"], [201, "2020-2021/720"],
    [232, "2025-2026/1633"], [233, "2025-2026/2053"], [234, "2026-2027/36"], [235, "2026-2027/385"],
    [236, "2026-2027/809"], [237, "2026-2027/1264"], [9361, "2026-2027/1638"],
  ] as const
).map(([id, no]) => ({ id, title: `MPC resolution · Press Release: ${no}` }));

const ROWS: ProjectionHistoryRow[] = [
  // CPI, Q2 2026-27: six meetings.
  row("cpi", "Q2 2026-27", "2026-08-05", 4.7, 236),
  row("cpi", "Q2 2026-27", "2025-12-05", 4.0, 232),
  row("cpi", "Q2 2026-27", "2026-10-07", 4.9, 237),
  row("cpi", "Q2 2026-27", "2026-04-08", 4.4, 234),
  row("cpi", "Q2 2026-27", "2026-06-05", 5.1, 235),
  row("cpi", "Q2 2026-27", "2026-02-06", 4.2, 233),
  row("cpi", "FY 2026-27", "2026-12-04", 5.3, 9361),
  row("cpi", "FY 2026-27", "2026-10-07", 5.2, 237),
  row("cpi", "Q2 2027-28", "2026-12-04", 5.3, 9361),
  row("cpi", "H2 2018-19", "2018-12-05", null, 189, [2.7, 3.2]),
  // GDP, FY 2020-21: a fall below zero, then a rise.
  row("gdp", "FY 2020-21", "2020-12-04", -7.5, 201),
  row("gdp", "FY 2020-21", "2020-02-06", 6.0, 196),
  row("gdp", "FY 2020-21", "2020-10-09", -9.5, 200),
];

const [cpi, gdp] = revisionMeasures(ROWS, RELEASES);
const period = (m: typeof cpi, label: string) => m!.periods.find((p) => p.label === label)!;

describe("revisionMeasures", () => {
  it("puts the meetings in date order, each with its press release", () => {
    const q2 = period(cpi, "Q2 2026-27");
    expect(q2.points.map((p) => [p.date, p.value, p.pressRelease])).toEqual([
      ["2025-12-05", "4.0%", "2025-2026/1633"],
      ["2026-02-06", "4.2%", "2025-2026/2053"],
      ["2026-04-08", "4.4%", "2026-2027/36"],
      ["2026-06-05", "5.1%", "2026-2027/385"],
      ["2026-08-05", "4.7%", "2026-2027/809"],
      ["2026-10-07", "4.9%", "2026-2027/1264"],
    ]);
  });

  it("works out each meeting's change and the first-to-latest change in percentage points", () => {
    const q2 = period(cpi, "Q2 2026-27");
    expect(q2.points.map((p) => p.change)).toEqual([null, "+0.2 pp", "+0.2 pp", "+0.7 pp", "−0.4 pp", "+0.2 pp"]);
    expect(q2.change).toBe("+0.9 pp");
  });

  it("keeps the signs across zero, and takes first to latest from the two ends, not the last step", () => {
    const fy = period(gdp, "FY 2020-21");
    expect(fy.points.map((p) => p.value)).toEqual(["6.0%", "−9.5%", "−7.5%"]);
    expect(fy.points.map((p) => p.change)).toEqual([null, "−15.5 pp", "+2.0 pp"]);
    expect(fy.change).toBe("−13.5 pp");
  });

  it("marks only the meetings held after the period's last day", () => {
    expect(period(cpi, "Q2 2026-27").points.map((p) => p.periodOver)).toEqual([false, false, false, false, false, true]);
  });

  it("gives no first-to-latest change after one meeting", () => {
    expect(period(cpi, "Q2 2027-28").change).toBeNull();
  });

  it("lists years then quarters, latest first, and leaves the half-years out", () => {
    expect(cpi!.periods.map((p) => p.label)).toEqual(["FY 2026-27", "Q2 2027-28", "Q2 2026-27"]);
  });

  it("opens on the financial year the latest meeting fell in", () => {
    expect(cpi!.opening).toBe("2026-04-01..2027-03-31");
    expect(gdp!.opening).toBe("2020-04-01..2021-03-31");
  });

  it("shows a range as a range and gives it no change", () => {
    const ranged = revisionMeasures(
      [row("cpi", "Q2 2026-27", "2025-12-05", 4.0, 232), row("cpi", "Q2 2026-27", "2026-02-06", null, 233, [4.1, 4.3])],
      RELEASES,
    )[0]!.periods[0]!;
    expect(ranged.points[1]!.value).toBe("4.1–4.3%");
    expect(ranged.points[1]!.change).toBe("—");
    expect(ranged.change).toBe("—");
  });

  it("leaves out a measure with no rows", () => {
    expect(revisionMeasures([], RELEASES)).toEqual([]);
  });
});
