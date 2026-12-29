// The Cash Conversion panel (Brief §8 row 6) as the server sends it. Test rows, not real figures.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CashConversionPanel } from "@/components/company/CashConversionPanel";
import { TooltipProvider } from "@/components/ui/tooltip";
import { cashYears } from "@/lib/equity/company";
import type { CompanyFinancialRow, CompanyMetricRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";
import { financial, metric } from "@/tests/company-rows";

const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();
const END = "2026-03-31";
const year = (key: string, value: number | null, over: Partial<CompanyMetricRow> = {}) =>
  metric(key, { period_kind: "year", period_end: END, value, unit: key.startsWith("cash_conversion") ? "fraction" : "inr", ...over });
const rows = [
  year("cash_conversion", 0.25), year("cash_conversion_5y", 0.59), year("cfo_5y", 122_616_000_000), year("pat_5y", 207_566_000_000),
  year("cfo_addback", 5_624_000_000), year("cfo_remainder", -50_833_000_000),
  year("cash_conversion", 1.17, { period_end: "2025-03-31" }),
];
const filed = [financial("year", END, { pat: 60_623_000_000, cfo: 15_414_000_000 })];
const html = (metrics: CompanyMetricRow[], financials: CompanyFinancialRow[] = filed) =>
  renderToStaticMarkup(
    <TooltipProvider>
      <CashConversionPanel metrics={metrics} financials={financials} currency="INR" footer={<span>source line</span>} />
    </TooltipProvider>,
  );

describe("cash conversion", () => {
  it("leads with the stored five-year figures, then the years newest first", () => {
    const t = text(html(rows));
    expect(t).toContain("cash from operations was ₹12,262 cr against profit of ₹20,757 cr (59%)");
    expect(t).toContain("25%");
    expect(t).toContain("−₹5,083 cr");
    expect(t).toContain("source line");
    expect(cashYears(rows).map((y) => y.end)).toEqual([END, "2025-03-31"]);
    expect(bannedWordsIn(t)).toEqual([]);
  });
  it("says why a five-year figure is held instead of showing one", () => {
    const held = rows.map((r) => (r.metric_key === "cash_conversion_5y" ? { ...r, value: null, state: "held" as const, held_reason: "The five financial years aren't all filed on one basis." } : r));
    const t = text(html(held));
    expect(t).toContain("The five financial years aren't all filed on one basis.");
    expect(t).not.toContain("against profit of");
  });
  it("gives only the reason where it doesn't apply", () => {
    const na = [year("cash_conversion", null, { state: "not_applicable", held_reason: "not meaningful for a lender" })];
    const t = text(html(na));
    expect(t).toContain("not meaningful for a lender");
    expect(t).not.toContain("Rise in inventories");
  });
  it("keeps to one basis, says which, and labels derived even when the five-year figure is held", () => {
    const mixed = [...rows, year("cash_conversion", 0.5, { period_end: "2022-03-31", basis: "standalone" })];
    expect(cashYears(mixed).map((y) => y.end)).toEqual([END, "2025-03-31"]);
    const held = mixed.map((r) => (r.metric_key === "cash_conversion_5y" ? { ...r, value: null, state: "held" as const, held_reason: "Held." } : r));
    const t = text(html(held));
    expect(t).toContain("Consolidated figures.");
    expect(t).toContain("derived");
  });
  it("shows no panel before there are rows", () => {
    expect(html([])).toBe("");
  });
});
