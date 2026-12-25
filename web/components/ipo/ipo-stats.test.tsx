// The statistics tables, rendered to the HTML the server sends. Test rows, not real figures.
// Every cell of a row starts on one line. The subscription IPOs column is n_gain, not issues.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { IpoStats } from "@/components/ipo/IpoStats";
import type { IpoStatRow } from "@/lib/queries/api";

const text = (markup: string) =>
  markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

function row(partial: Partial<IpoStatRow> & Pick<IpoStatRow, "kind" | "key" | "sort">): IpoStatRow {
  return {
    issues: 10,
    money: 1_000_000_000,
    money_issues: 10,
    n_gain: 10,
    median_open: 0.1,
    median_close: 0.05,
    share_below_open: 0.22,
    share_below_close: 0.41,
    ...partial,
  };
}

function render(rows: IpoStatRow[]) {
  return renderToStaticMarkup(<IpoStats rows={rows} yearFooter={null} subscriptionFooter={null} />);
}

function tableWith(markup: string, header: string): string {
  const found = markup.split("<table").find((part) => part.includes(header));
  if (!found) throw new Error(`table missing: ${header}`);
  return `<table${found}`;
}

function classTokens(tag: string): string[] {
  const match = /class="([^"]*)"/.exec(tag);
  return match?.[1]?.split(/\s+/).filter((token) => token !== "") ?? [];
}

function rowCellTags(table: string, needle: string): string[] {
  const body = table.slice(table.indexOf("<tbody"), table.indexOf("</tbody>"));
  const row = [...body.matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((match) => match[0]).find((item) => text(item).includes(needle));
  if (!row) throw new Error(`${needle} missing`);
  return [...row.matchAll(/<td\b[^>]*>/g)].map((match) => match[0]);
}

function headerCount(table: string): number {
  const head = table.slice(table.indexOf("<thead"), table.indexOf("</thead>"));
  return [...head.matchAll(/<th\b[\s\S]*?<\/th>/g)].length;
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

function expectAligned(markup: string, tableHeader: string, needle: string) {
  const table = tableWith(markup, tableHeader);
  const cells = rowCellTags(table, needle);
  expect(cells.length).toBe(headerCount(table));
  expect(cells.length).toBeGreaterThan(0);
  for (const cell of cells) expect(classTokens(cell), cell).toContain("align-top");
}

const ROWS = [
  row({ kind: "year", key: "2024", sort: 2, issues: 90, n_gain: 12 }),
  row({ kind: "bucket", key: "lt3", sort: 1, issues: 80, n_gain: 7 }),
];

describe("statistics row alignment", () => {
  const markup = render(ROWS);

  it("aligns every cell of a listing-year row to the top", () => {
    expectAligned(markup, ">Year<", "2024");
  });

  it("aligns every cell of a subscription row to the top", () => {
    expectAligned(markup, "Total subscription", "Under 3×");
  });
});

describe("closed below issue price", () => {
  it("shows the close share, not the share that opened below", () => {
    const markup = render(ROWS);
    expect(cellAt(markup, ">Year<", "2024", "Closed below issue price")).toBe("41.0%");
    expect(cellAt(markup, ">Year<", "2024", "Opened below issue price")).toBe("22.0%");
  });
});

describe("subscription IPOs", () => {
  it("shows n_gain after the bucket, not the issue count", () => {
    const markup = render(ROWS);
    const table = tableWith(markup, "Total subscription");
    const head = table.slice(table.indexOf("<thead"), table.indexOf("</thead>"));
    const headers = [...head.matchAll(/<th\b[\s\S]*?<\/th>/g)].map((match) => text(match[0]));
    expect(headers[0]).toBe("Total subscription");
    expect(headers[1]).toBe("IPOs");
    expect(cellAt(markup, "Total subscription", "Under 3×", "IPOs")).toBe("7");
    expect(rowCells(table, "Under 3×").join(" ")).not.toContain("80");
  });
});
