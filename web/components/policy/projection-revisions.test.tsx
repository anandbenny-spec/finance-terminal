// ProjectionRevisionsPanel (#705): what the server renders for the opening period, and the page's section. The rows are
// stored ones (CPI, Q2 2026-27, dev, 29 Dec 2026).
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProjectionRevisionsPanel } from "@/components/policy/ProjectionRevisions";
import { revisionMeasures, type ProjectionHistoryRow } from "@/lib/policy/revisions";
import { PROJECTION_RESOLUTIONS, PROJECTION_ROWS } from "@/tests/projection-rows";

const stored: [string, number, number, string][] = [
  ["2025-12-05", 4.0, 232, "2025-2026/1633"],
  ["2026-10-07", 4.9, 237, "2026-2027/1264"],
  ["2026-02-06", 4.2, 233, "2025-2026/2053"],
];
const rows: ProjectionHistoryRow[] = stored.map(([vintage_date, value, document_id]) => ({
  series_key: "rbi.proj_cpi", vintage_date, target_label: "Q2 2026-27", target_start: "2026-07-01", target_end: "2026-09-30",
  value, value_low: null, value_high: null, label: null, document_id,
}));
const measures = revisionMeasures(rows, stored.map(([, , id, no]) => ({ id, title: `MPC resolution · Press Release: ${no}` })));
const html = renderToStaticMarkup(<ProjectionRevisionsPanel measures={measures} footer={<span>Source: Reserve Bank of India</span>} />);

describe("ProjectionRevisionsPanel", () => {
  it("shows the first-to-latest change and the two meetings it runs between", () => {
    expect(html).toContain("First to latest: 4.0% to 4.9%");
    expect(html).toContain("+0.9 pp");
    expect(html).toContain("5 Dec 2025 to 7 Oct 2026");
  });

  it("lists the meetings oldest first, each linked to its page here and named by its press release", () => {
    const at = ["2025-12-05", "2026-02-06", "2026-10-07"].map((d) => html.indexOf(`/policy/rbi/${d}`));
    expect(at.every((i) => i > 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
    for (const [, , , no] of stored) expect(html).toContain(no);
  });

  it("never links out, and gives a forecast change no market colour", () => {
    expect(html).not.toMatch(/href="https?:/);
    expect(html).not.toMatch(/text-up|text-down/);
  });

  it("says so when nothing is stored", () => {
    expect(renderToStaticMarkup(<ProjectionRevisionsPanel measures={[]} footer={null} />)).toContain("No projections are on the site yet.");
  });
});

// The panel's text for periods whose history holds a half-year row (#706's review), rendered from every stored row.
describe("ProjectionRevisionsPanel where a meeting gave only the half-year", () => {
  const all = revisionMeasures(PROJECTION_ROWS, PROJECTION_RESOLUTIONS);
  const periods = all.flatMap((m) => m.periods.map((p) => ({ m, p })));
  const render = ({ m, p }: (typeof periods)[number]) =>
    renderToStaticMarkup(<ProjectionRevisionsPanel measures={[{ ...m, periods: [p], opening: p.key }]} footer={null} />);
  const at = (measure: "cpi" | "gdp", label: string) =>
    render(periods.find(({ m, p }) => m.key === `rbi.proj_${measure}` && p.label === label)!);
  // What a reader sees: screen-reader twins dropped, tags and React's text separators stripped.
  const text = (part: string) =>
    part.replace(/<span class="sr-only">.*?<\/span>/g, "").replace(/<!-- -->/g, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  const summary = (html: string) => text(/aria-live="polite">([\s\S]*?<\/p>)/.exec(html)![1]!);
  const tableRows = (html: string) =>
    html.match(/<tr[\s\S]*?<\/tr>/g)!.slice(1).map((row) => [...row.matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map((c) => text(c[1]!)));

  it("shows the sample Anand OK'd for CPI Q1 2020-21: four rows and the summary line", () => {
    const html = at("cpi", "Q1 2020-21");
    expect(tableRows(html)).toEqual([
      ["07 Aug 2019 Press Release: 2019-2020/364", "3.6%", "first"],
      ["04 Oct 2019 Press Release: 2019-2020/865", "3.6%", "0.0 pp"],
      ["05 Dec 2019 Press Release: 2019-2020/1350", "H1 only: 3.8–4.0%", "not worked out"],
      ["06 Feb 2020 Press Release: 2019-2020/1890", "H1 only: 5.0–5.4%", "not worked out"],
    ]);
    expect(summary(html)).toBe("Q1 figure: 3.6% on 4 Oct 2019. Later meetings gave only H1, latest 5.0–5.4% on 6 Feb 2020.");
  });

  it("leads with the quarter's last figure where later meetings gave only the half-year", () => {
    expect(summary(at("gdp", "Q1 2020-21"))).toBe("Q1 figure: 7.2% on 4 Oct 2019. Later meetings gave only H1, latest 5.5–6.0% on 6 Feb 2020.");
    expect(summary(at("cpi", "Q3 2019-20"))).toBe("Q3 figure: 3.9% on 7 Feb 2019. Later meetings gave only H2, latest 4.7–5.1% on 5 Dec 2019.");
    expect(summary(at("gdp", "Q3 2019-20"))).toBe("Q3 figure: 7.5% on 7 Feb 2019. Later meetings gave only H2, latest 4.9–5.5% on 5 Dec 2019.");
  });

  it("says earlier meetings gave only the half-year where the quarter has one figure of its own", () => {
    const html = at("gdp", "Q2 2019-20");
    expect(summary(html)).toBe("Q2 figure: 5.3% on 4 Oct 2019. Earlier meetings gave only H1.");
    // The one half-year projection that was a single figure reads the same way.
    expect(tableRows(html)[0]).toEqual(["05 Dec 2018 Press Release: 2018-2019/1299", "H1 only: 7.5%", "first"]);
  });

  it("compares the quarter's own figures and counts the other meetings, one or several", () => {
    const one = at("cpi", "Q3 2020-21");
    expect(summary(one)).toBe("First to latest: 3.2% to 6.8%, +3.6 pp 6 Feb 2020 to 4 Dec 2020. One other meeting gave only H2.");
    expect(tableRows(one).map((r) => r[2])).toEqual(["first", "not worked out", "not worked out"]);
    expect(summary(at("gdp", "Q1 2021-22"))).toBe("First to latest: 20.6% to 21.4%, +0.8 pp 9 Oct 2020 to 6 Aug 2021. Other meetings gave only H1.");
  });

  it("names the half-year in every such history, and gives no first-to-latest line when the newest row is one", () => {
    const halved = periods.filter(({ p }) => p.points.some((x) => x.halfOnly));
    expect(halved).toHaveLength(16);
    for (const each of halved) {
      const line = summary(render(each));
      expect(line).toContain(`gave only ${each.p.points.find((x) => x.halfOnly)!.halfOnly}`);
      if (each.p.points.at(-1)!.halfOnly) expect(line).not.toContain("First to latest");
    }
  });

  it("never reads a single meeting as current, in any period", () => {
    const single = periods.filter(({ p }) => p.points.length === 1);
    expect(single.length).toBeGreaterThan(0);
    for (const each of single) expect(summary(render(each))).toMatch(/^One meeting gave a figure: /);
    for (const each of periods) expect(summary(render(each))).not.toContain("so far");
  });

  it("words the footnote for the rows shown, without a 'previous meeting'", () => {
    const halved = at("cpi", "Q1 2020-21");
    const plain = at("cpi", "Q2 2026-27");
    for (const html of [halved, plain]) {
      expect(html).toContain("against the row above");
      expect(html).not.toContain("previous meeting");
    }
    expect(halved).toContain("None is worked out to or from a half-year figure");
    expect(plain).not.toContain("half-year");
  });
});
