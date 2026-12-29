// ProjectionRevisionsPanel (#705): what the server renders for the opening period, and the page's section. The rows are
// stored ones (CPI, Q2 2026-27, dev, 29 Dec 2026).
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProjectionRevisionsPanel } from "@/components/policy/ProjectionRevisions";
import { revisionMeasures, type ProjectionHistoryRow } from "@/lib/policy/revisions";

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
