// The pipeline tables, rendered to the HTML the server sends. Test rows, not real companies.
// Every cell of a row starts on one line. No row at all is one panel, not six empty sections.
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

function tableWith(markup: string, header: string): string {
  const found = markup.split("<table").find((part) => part.includes(header));
  if (!found) throw new Error(`table missing: ${header}`);
  return `<table${found}`;
}

function headerIndex(table: string, header: string): number {
  const head = table.slice(table.indexOf("<thead"), table.indexOf("</thead>"));
  const headers = [...head.matchAll(/<th\b[\s\S]*?<\/th>/g)].map((match) => text(match[0]));
  const index = headers.indexOf(header);
  if (index < 0) throw new Error(headers.join(" | "));
  return index;
}

function rowCells(table: string, needle: string): string[] {
  const body = table.slice(table.indexOf("<tbody"), table.indexOf("</tbody>"));
  const row = [...body.matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((match) => match[0]).find((item) => text(item).includes(needle));
  if (!row) throw new Error(`${needle} missing`);
  return [...row.matchAll(/<td\b[\s\S]*?<\/td>/g)].map((match) => text(match[0]));
}

function cellAt(markup: string, tableHeader: string, rowNeedle: string, column: string): string {
  const table = tableWith(markup, tableHeader);
  const value = rowCells(table, rowNeedle)[headerIndex(table, column)];
  if (value === undefined) throw new Error(`${column} missing`);
  return value;
}

function classTokens(tag: string): string[] {
  const match = /class="([^"]*)"/.exec(tag);
  return match?.[1]?.split(/\s+/).filter((token) => token !== "") ?? [];
}

const TITLES = [
  "Under process",
  "Clarification awaited from the lead manager",
  "Exchange approval awaited",
  "Comments awaited from other regulators",
  "Kept in abeyance",
  "Observations issued, withdrawn or returned this week",
];

describe("an empty pipeline list", () => {
  it("shows one panel when the view returned no row", () => {
    const markup = render([]);
    expect(markup.match(/<h3\b/g)).toHaveLength(1);
    expect(markup).toContain(">Pipeline<");
    expect(text(markup)).toContain("No pipeline list is in the record yet.");
    expect(markup).not.toContain("<table");
    for (const title of TITLES) expect(markup).not.toContain(title);
    expect(markup).not.toContain("No company is in this section.");
  });

  it("keeps the six sections when at least one row came back", () => {
    const markup = render([row({ section: "abeyance", position: 1, company: "Only One" })]);
    expect(markup.match(/<h3\b/g)).toHaveLength(6);
    for (const title of TITLES) expect(text(markup)).toContain(title);
    expect(text(markup).match(/No company is in this section\./g)).toHaveLength(5);
    expect(markup).toContain("Only One");
    expect(markup).not.toContain("No pipeline list is in the record yet.");
  });
});

describe("lead manager", () => {
  it("shows the lead manager, not the issue type", () => {
    const markup = render([
      row({ section: "under_process", position: 1, company: "Apple Foods", lead_manager: "Alpha Capital", issue_type: "Offer for sale" }),
    ]);
    expect(cellAt(markup, "Lead manager", "Apple Foods", "Lead manager")).toBe("Alpha Capital");
    expect(cellAt(markup, "Lead manager", "Apple Foods", "Issue type")).toBe("Offer for sale");
  });
});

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
