// How the RBI's projections moved (#705): meetings in date order, the change figures, and which periods are listed.
// Every row below is a stored one (api.forecasts and api.documents, dev, 29 Dec 2026), given out of order on purpose.
import { describe, expect, it } from "vitest";
import { PROJECTION_RESOLUTIONS, PROJECTION_ROWS } from "@/tests/projection-rows";
import { NOT_WORKED_OUT, revisionMeasures, type ProjectionHistoryRow, type ResolutionTitle } from "./revisions";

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

// Over every stored row (tests/projection-rows.ts), so a whole kind of fault is refused, not one quarter (#706's review).
// Which half-year covers a quarter is read here from the labels, not from the dates the code itself uses.
describe("revisionMeasures over every stored row", () => {
  const HALF_OF: Record<string, string> = { Q1: "H1", Q2: "H1", Q3: "H2", Q4: "H2" };
  const measures = revisionMeasures(PROJECTION_ROWS, PROJECTION_RESOLUTIONS);
  const quarters = measures.flatMap((m) =>
    m.periods.filter((p) => p.kind === "quarter").map((p) => ({ key: m.key, name: `${m.key} ${p.label}`, p })),
  );
  const own = (key: string, label: string) => PROJECTION_ROWS.filter((r) => r.series_key === key && r.target_label === label);

  it("leaves no meeting out of a quarter's history: its own figures and every half-year that covers it", () => {
    for (const { key, name, p } of quarters) {
      const [quarter, fy] = p.label.split(" ");
      const gave = [...own(key, p.label), ...own(key, `${HALF_OF[quarter!]} ${fy}`)].map((r) => r.vintage_date);
      expect({ name, dates: p.points.map((x) => x.date) }).toEqual({ name, dates: [...new Set(gave)].sort() });
    }
    // The counts the review and a query on dev gave, so an empty loop or a thinned fixture can't pass.
    expect(quarters).toHaveLength(66);
    expect(quarters.filter(({ p }) => p.points.some((x) => x.halfOnly))).toHaveLength(16);
  });

  it("marks a row half-year only exactly when the meeting gave the quarter no figure of its own", () => {
    for (const { key, name, p } of quarters) {
      const given = new Set(own(key, p.label).map((r) => r.vintage_date));
      expect({ name, half: p.points.map((x) => x.halfOnly !== null) }).toEqual({ name, half: p.points.map((x) => !given.has(x.date)) });
    }
  });

  it("never puts a half-year into a financial year", () => {
    const years = measures.flatMap((m) => m.periods.filter((p) => p.kind === "year").flatMap((p) => p.points));
    expect(years.length).toBeGreaterThan(0);
    expect(years.filter((x) => x.halfOnly !== null)).toEqual([]);
  });

  it("works out no change to or from a half-year row, and a change everywhere else", () => {
    for (const { name, p } of quarters) {
      p.points.forEach((point, i) => {
        const above = p.points[i - 1];
        const expected = !above ? "first" : point.halfOnly || above.halfOnly ? "none" : "figure";
        const got = point.change === null ? "first" : point.change === NOT_WORKED_OUT ? "none" : "figure";
        expect({ name, date: point.date, got }).toEqual({ name, date: point.date, got: expected });
      });
    }
  });

  it("takes first to latest from the period's own figures only", () => {
    const number = (text: string) => Number(text.replace("−", "-").replace(" pp", ""));
    for (const { key, name, p } of quarters) {
      const figures = own(key, p.label)
        .sort((a, b) => a.vintage_date.localeCompare(b.vintage_date))
        .map((r) => r.value!);
      const expected = figures.length > 1 ? Math.round((figures.at(-1)! - figures[0]!) * 10) / 10 : null;
      expect({ name, change: p.change === null ? null : number(p.change) }).toEqual({ name, change: expected });
    }
  });

  it("gives CPI Q1 2020-21 as the sample Anand OK'd (#706, 29 Dec 2026)", () => {
    const q1 = quarters.find((q) => q.name === "rbi.proj_cpi Q1 2020-21")!.p;
    expect(q1.points.map((x) => [x.date, x.halfOnly, x.value, x.change, x.pressRelease])).toEqual([
      ["2019-08-07", null, "3.6%", null, "2019-2020/364"],
      ["2019-10-04", null, "3.6%", "0.0 pp", "2019-2020/865"],
      ["2019-12-05", "H1", "3.8–4.0%", NOT_WORKED_OUT, "2019-2020/1350"],
      ["2020-02-06", "H1", "5.0–5.4%", NOT_WORKED_OUT, "2019-2020/1890"],
    ]);
  });
});
