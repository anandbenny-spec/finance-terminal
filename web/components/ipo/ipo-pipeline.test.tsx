// The pipeline tables, rendered to the HTML the server sends. Test rows, not real companies.
// Every cell of a row starts on one line.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { IpoPipeline } from "@/components/ipo/IpoPipeline";
import type { IpoPipelineRow } from "@/lib/queries/api";

const text = (markup: string) =>
  markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

function row(partial: Partial<IpoPipelineRow> & Pick<IpoPipelineRow, "section" | "position" | "company">): IpoPipelineRow {
  return {
    as_on: "2026-10-16",
    lead_manager: "Alpha Capital",
    issue_type: "Offer for sale",
    received_on: "2026-01-15",
    last_text: null,
    last_on: "2026-03-01",
    pdf_url: "https://www.sebi.gov.in/sebi_data/example.pdf",
    ...partial,
  };
}

function render(rows: IpoPipelineRow[]) {
  return renderToStaticMarkup(<IpoPipeline rows={rows} footers={[null, null, null, null, null, null]} />);
}

function classTokens(tag: string): string[] {
  const match = /class="([^"]*)"/.exec(tag);
  return match?.[1]?.split(/\s+/).filter((token) => token !== "") ?? [];
}

describe("pipeline row alignment", () => {
  it("aligns every cell of a row to the top", () => {
    const markup = render([row({ section: "under_process", position: 1, company: "Apple Foods" })]);
    const table = markup.slice(markup.indexOf("<table"), markup.indexOf("</table>"));
    const head = table.slice(table.indexOf("<thead"), table.indexOf("</thead>"));
    const headers = [...head.matchAll(/<th\b[\s\S]*?<\/th>/g)];
    const body = table.slice(table.indexOf("<tbody"), table.indexOf("</tbody>"));
    const line = [...body.matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((match) => match[0]).find((item) => text(item).includes("Apple Foods"));
    const cells = [...(line ?? "").matchAll(/<td\b[^>]*>/g)].map((match) => match[0]);
    expect(cells.length).toBe(headers.length);
    expect(cells.length).toBeGreaterThan(0);
    for (const cell of cells) expect(classTokens(cell), cell).toContain("align-top");
  });
});
