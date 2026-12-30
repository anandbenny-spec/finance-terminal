// The forecast accuracy panel: the quarter arithmetic (lib/policy/forecast-accuracy.ts) on the figures of the sample
// Anand OK'd (T20, 30 Dec 2026: stored projections and MoSPI's first releases), and what the server renders.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ForecastAccuracyPanel } from "@/components/policy/ForecastAccuracy";
import { accuracyMeasures, NO_ACTUAL_REASONS } from "@/lib/policy/forecast-accuracy";
import type { ProjectionHistoryRow } from "@/lib/policy/revisions";
import type { IndiaActualRow } from "@/lib/queries/api";
import { beforeMigration } from "@/lib/queries/forecast-accuracy";

const quarter = (series: "cpi" | "gdp", label: string, start: string, end: string, figures: [string, number][]): ProjectionHistoryRow[] =>
  figures.map(([vintage_date, value], i) => ({
    series_key: `rbi.proj_${series}`, vintage_date, target_label: label, target_start: start, target_end: end,
    value, value_low: null, value_high: null, label: null, document_id: i + 1,
  }));

const month = (period: string, value: number, released_on: string, base_year: string): IndiaActualRow => ({
  variable: "cpi", period_start: `${period}-01`, period_end: `${period}-28`, value, released_on,
  release_url: `https://www.mospi.gov.in/${period}`, base_year, attribution: "Source: MoSPI, via PIB",
});
const gdp = (start: string, end: string, value: number, released_on: string, base_year: string): IndiaActualRow => ({
  variable: "gdp", period_start: start, period_end: end, value, released_on,
  release_url: "https://www.pib.gov.in/x", base_year, attribution: "Source: MoSPI, via PIB",
});

const PROJECTIONS = [
  ...quarter("cpi", "Q1 2025-26", "2025-04-01", "2025-06-30", [["2024-08-08", 4.4], ["2025-02-07", 4.5], ["2025-06-06", 2.9]]),
  ...quarter("cpi", "Q4 2025-26", "2026-01-01", "2026-03-31", [["2025-02-07", 4.2], ["2025-12-05", 2.9], ["2026-02-06", 3.2]]),
  ...quarter("cpi", "Q1 2020-21", "2020-04-01", "2020-06-30", [["2019-10-04", 3.6]]),
  ...quarter("cpi", "Q3 2026-27", "2026-10-01", "2026-12-31", [["2026-08-05", 5.9]]),
  ...quarter("gdp", "Q1 2025-26", "2025-04-01", "2025-06-30", [["2024-08-08", 7.2], ["2025-02-07", 6.7], ["2025-08-06", 6.5]]),
];
const ACTUALS = [
  month("2020-03", 5.91, "2020-04-13", "2012"),
  month("2020-06", 6.09, "2020-07-13", "2012"),
  month("2025-04", 3.16, "2025-05-13", "2012"),
  month("2025-05", 2.82, "2025-06-12", "2012"),
  month("2025-06", 2.1, "2025-07-14", "2012"),
  month("2026-01", 2.75, "2026-02-12", "2024"),
  month("2026-02", 3.21, "2026-03-12", "2024"),
  month("2026-03", 3.4, "2026-04-13", "2024"),
  gdp("2025-04-01", "2025-06-30", 7.8, "2025-08-29", "2011-12"),
];
const TITLES = [1, 2, 3].map((id) => ({ id, title: `MPC resolution · Press Release: 2024-2025/10${id}` }));
const measures = accuracyMeasures(PROJECTIONS, ACTUALS, TITLES, "2026-12-30");
const [cpi, growth] = measures;
const row = (label: string) => cpi!.rows.find((r) => r.quarter === label)!;

describe("accuracyMeasures", () => {
  it("averages a CPI quarter's three first rates and measures the miss from the projection made before it began", () => {
    const q = row("Q1 2025-26");
    expect([q.first?.value, q.before?.value, q.final?.value, q.actual?.value, q.miss]).toEqual(["4.4%", "4.5%", "2.9%", "2.7%", "−1.8 pp"]);
    expect([q.actual?.releasedOn, q.base]).toEqual(["2025-07-14", null]);
  });

  it("takes GDP's single first estimate", () => {
    const q = growth!.rows[0]!;
    expect([q.first?.value, q.before?.value, q.final?.value, q.actual?.value, q.miss]).toEqual(["7.2%", "6.7%", "6.5%", "7.8%", "+1.1 pp"]);
  });

  it("labels a quarter projected on the old base and published on the new one, and converts nothing", () => {
    const q = row("Q4 2025-26");
    expect([q.actual?.value, q.miss, q.base]).toEqual(["3.1%", "+0.2 pp", { then: "2012", now: "2024" }]);
  });

  it("shows no actual for a quarter with months missing, and says why", () => {
    const q = row("Q1 2020-21");
    expect([q.actual, q.miss, q.missing]).toEqual([null, null, NO_ACTUAL_REASONS["cpi:2020-04-01"]]);
  });

  // The stored rows for CPI Q1 2020-21 (dev, 30 Dec 2026): after October 2019's quarter figure, two meetings gave only
  // the half-year (#706's fault, found again by PR #745's review).
  it("takes a later meeting's half-year figure over an earlier quarter figure, marks it and works out no miss", () => {
    const half = (vintage_date: string, value_low: number, value_high: number): ProjectionHistoryRow => ({
      series_key: "rbi.proj_cpi", vintage_date, target_label: "H1 2020-21", target_start: "2020-04-01", target_end: "2020-09-30",
      value: null, value_low, value_high, label: null, document_id: 2,
    });
    const year: ProjectionHistoryRow = { ...half("2020-03-27", 9, 9), target_label: "FY 2020-21", target_end: "2021-03-31" };
    const months = ["04", "05", "06"].map((m) => month(`2020-${m}`, 6, `2020-${Number(m) + 1 < 10 ? "0" : ""}${Number(m) + 1}-13`, "2012"));
    const [m] = accuracyMeasures(
      [...quarter("cpi", "Q1 2020-21", "2020-04-01", "2020-06-30", [["2019-10-04", 3.6]]), half("2019-12-05", 3.8, 4.0), half("2020-02-06", 5.0, 5.4), year],
      months, TITLES, "2026-12-30",
    );
    const q = m!.rows[0]!;
    expect([q.quarter, q.first?.value, q.first?.halfOnly]).toEqual(["Q1 2020-21", "3.6%", null]);
    expect([q.before?.value, q.before?.halfOnly, q.before?.date]).toEqual(["5.0–5.4%", "H1", "2020-02-06"]);
    expect([q.final?.date, q.actual?.value, q.miss]).toEqual(["2020-02-06", "6.0%", "—"]);
    const out = renderToStaticMarkup(<ForecastAccuracyPanel measures={[m!]} footer={null} />);
    expect(out).toContain("H1 only: ");
    expect(out).not.toContain("pp</span>");
  });

  it("names each projection's press release", () => {
    expect(row("Q1 2025-26").before?.pressRelease).toBe("2024-2025/102");
  });

  it("reads a project without the view as nothing loaded, and no other failure", () => {
    expect(beforeMigration(new Error("api.india_actuals: Could not find the table 'api.india_actuals' in the schema cache"))).toEqual([]);
    expect(() => beforeMigration(new Error("statement timeout"))).toThrow("statement timeout");
  });

  it("leaves out a quarter still running, and lists newest first", () => {
    expect(cpi!.rows.map((r) => r.quarter)).toEqual(["Q4 2025-26", "Q1 2025-26", "Q1 2020-21"]);
  });

  it("lists nothing before any first figure is loaded", () => {
    expect(accuracyMeasures(PROJECTIONS, [], TITLES, "2026-12-30")).toEqual([]);
  });
});

describe("ForecastAccuracyPanel", () => {
  const html = renderToStaticMarkup(<ForecastAccuracyPanel measures={measures} footer={<span>Source: MoSPI, via PIB</span>} />);

  it("links a release to MoSPI or PIB and a projection to its meeting here, never to RBI", () => {
    expect(html).toContain('href="https://www.mospi.gov.in/2025-06"');
    expect(html).toContain('href="/policy/rbi/2025-02-07"');
    expect(html).not.toContain("rbi.org.in");
  });

  it("labels the CPI figure derived and the new base, and gives a miss no market colour", () => {
    expect(html).toContain("Actual (derived)");
    expect(html).toContain("New base");
    expect(html).toContain("April or May 2020");
    expect(html).not.toMatch(/text-up|text-down/);
  });

  it("says so when nothing is loaded", () => {
    expect(renderToStaticMarkup(<ForecastAccuracyPanel measures={[]} footer={null} />)).toContain("No first-published figures are on the site yet.");
  });
});
