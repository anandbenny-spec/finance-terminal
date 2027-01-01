// lib/budget.ts: the gate, the names, the year before and the source line.
import { describe, expect, it } from "vitest";
import { budgetShown, budgets, lineName, previousYear, sourceText } from "@/lib/budget";
import type { BudgetRow } from "@/lib/queries/api";

describe("the Budget page's helpers", () => {
  it("hides without a shown or labelled site.budget row", () => {
    expect(budgetShown(null)).toBe(false);
    expect(budgetShown([])).toBe(false);
    expect(budgetShown([{ field_key: "site.budget", status: "hidden", label: null }])).toBe(false);
    expect(budgetShown([{ field_key: "site.budget", status: "shown", label: null }])).toBe(true);
  });

  it("names a ministry as a title and keeps a headline's own label", () => {
    expect(lineName({ kind: "ministry", line: "MINISTRY OF CONSUMER AFFAIRS, FOOD AND PUBLIC DISTRIBUTION" }).label).toBe(
      "Ministry of Consumer Affairs, Food and Public Distribution",
    );
    expect(lineName({ kind: "headline", line: "total_expenditure" }).label).toBe("Total spending");
  });

  it("works out the year before", () => {
    expect(previousYear("2026-27")).toBe("2025-26");
    expect(previousYear("2100-01")).toBe("2099-00");
  });

  it("lists the stored Budgets newest first, each in its papers' order", () => {
    expect(budgets([])).toEqual([]);
    const row = (budget_year: string, line: string, position: number) => ({ budget_year, kind: "headline", line, position }) as BudgetRow;
    const got = budgets([row("2025-26", "b", 2), row("2026-27", "a", 1), row("2025-26", "a", 1)]);
    expect(got.map((g) => [g.year, g.headline.map((r) => r.line)])).toEqual([
      ["2026-27", ["a"]],
      ["2025-26", ["a", "b"]],
    ]);
  });

  it("gives one source when both figures are on one page", () => {
    const both = {
      budget_year: "2026-27",
      be_paper: "Budget at a Glance",
      be_page: 4,
      be_last_page: 4,
      re_paper: "Budget at a Glance",
      re_page: 4,
      re_last_page: 4,
    } as BudgetRow;
    expect(sourceText(both)).toBe("Budget at a Glance, p. 4");
    expect(sourceText({ ...both, be_paper: null, be_page: null })).toBe("2025-26: Budget at a Glance, p. 4");
    expect(sourceText({ ...both, be_paper: null, be_page: null, re_paper: null, re_page: null })).toBeNull();
  });
});
