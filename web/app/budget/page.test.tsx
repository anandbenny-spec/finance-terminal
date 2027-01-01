// /budget is hidden behind site.budget: no row, a hidden row or a failed read of the policy answers 404. A shown row
// renders the headline table and the ministries from made-up rows. It is never indexed, and nothing links to it or to
// the Budget's papers.
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BudgetYears } from "@/components/budget/BudgetYears";
import { budgets } from "@/lib/budget";
import { SUGGESTED_PAGES } from "@/lib/cmdbar";
import type { BudgetRow } from "@/lib/queries/api";
import { NAV } from "@/lib/shell/nav";
import { bannedWordsIn } from "@/tests/banned-words";

const readBudgetPage = vi.fn();
const readFreshness = vi.fn();
vi.mock("@/lib/queries/budget", () => ({ readBudgetPage: () => readBudgetPage() }));
vi.mock("@/lib/queries/shell", () => ({ readFreshness: () => readFreshness() }));

const page = await import("@/app/budget/page");
const NOT_FOUND = { digest: expect.stringContaining("404") };
const READ_AT = "2027-01-05T04:00:00Z";

const text = (markup: string) =>
  markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

function row(partial: Partial<BudgetRow> & Pick<BudgetRow, "line" | "kind">): BudgetRow {
  return {
    budget_year: "2098-99",
    position: 1,
    be_amount: 110000,
    re_amount: 100000,
    change: 10000,
    change_fraction: 0.1,
    be_share_of_gdp: null,
    re_share_of_gdp: null,
    be_paper: "Budget at a Glance",
    be_page: 3,
    be_last_page: 3,
    re_paper: "Budget at a Glance",
    re_page: 3,
    re_last_page: 3,
    re_derived: false,
    ...partial,
  };
}

const ROWS: BudgetRow[] = [
  row({ kind: "headline", line: "fiscal_deficit", position: 7, be_share_of_gdp: 4.3, re_share_of_gdp: 4.4 }),
  row({ kind: "headline", line: "total_expenditure", position: 1 }),
  row({
    kind: "headline",
    line: "non_tax_revenue",
    position: 4,
    re_amount: null,
    change: null,
    change_fraction: null,
    re_paper: null,
    re_page: null,
    re_last_page: null,
  }),
  row({
    kind: "ministry",
    line: "MINISTRY OF ROAD TRANSPORT AND HIGHWAYS",
    change: -1434.4,
    change_fraction: -0.002,
    be_paper: "Expenditure Budget",
    re_paper: "Expenditure Profile",
    re_page: 301,
    re_last_page: 302,
    re_derived: true,
  }),
  row({ kind: "headline", line: "total_expenditure", budget_year: "2097-98", be_amount: 999 }),
];

const policy = (status: "shown" | "labelled" | "hidden") => [{ field_key: "site.budget", status, label: null }];
const shown = (status: "shown" | "labelled" = "shown", rows = ROWS) => ({
  ok: true as const,
  readAt: READ_AT,
  rows,
  policies: policy(status),
});

describe("/budget", () => {
  beforeEach(() => {
    readBudgetPage.mockReset();
    readFreshness.mockReset();
    readFreshness.mockResolvedValue({ ok: true, tasks: [], readAt: READ_AT });
  });

  it("answers 404 when no site.budget row exists, the row is hidden, or the policy can't be read", async () => {
    for (const policies of [[], policy("hidden"), [{ field_key: "site.ipo", status: "shown", label: null }]]) {
      readBudgetPage.mockResolvedValue({ ok: true, readAt: READ_AT, rows: ROWS, policies });
      await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
    }
    readBudgetPage.mockResolvedValue({ ok: false, readAt: READ_AT, policies: null });
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
  });

  it("shows the newest Budget's headline figures and ministries, each with its source", async () => {
    for (const status of ["shown", "labelled"] as const) {
      readBudgetPage.mockResolvedValue(shown(status));
      const markup = renderToStaticMarkup(await page.default());
      const words = text(markup);
      expect(words).toContain("Union Budget 2098-99");
      expect(words).toContain("Budget 2098-99");
      expect(words).toContain("Revised 2097-98");
      expect(words.indexOf("Total spending")).toBeLessThan(words.indexOf("Fiscal deficit"));
      expect(words).toContain("Ministry of Road Transport and Highways");
      expect(words).toContain("1,10,000");
      expect(words).toContain("+10,000");
      expect(words).toContain("−1,434");
      expect(words).toContain("4.3% of GDP");
      expect(words).toContain("derived");
      expect(words).toContain("Held");
      expect(words).toContain("Expenditure Budget, p. 3; 2097-98: Expenditure Profile, pp. 301–302");
      expect(words).not.toContain("999");
      expect(markup).toContain('aria-label="Budget year"');
      expect(markup).toMatch(/aria-pressed="true"[^>]*>2098-99</);
      expect(markup).toMatch(/aria-pressed="false"[^>]*>2097-98</);
      expect(markup).not.toContain("indiabudget.gov.in");
      expect(bannedWordsIn(words)).toEqual([]);
    }
  });

  it("offers no year buttons while only one Budget is stored", async () => {
    readBudgetPage.mockResolvedValue(shown("shown", ROWS.filter((r) => r.budget_year === "2098-99")));
    expect(renderToStaticMarkup(await page.default())).not.toContain('aria-label="Budget year"');
  });

  it("shows a past year's rows when it is the one chosen", () => {
    const words = text(
      renderToStaticMarkup(<BudgetYears budgets={budgets(ROWS)} description="d" footer={null} initialYear="2097-98" />),
    );
    expect(words).toContain("Union Budget 2097-98");
    expect(words).toContain("Revised 2096-97");
    expect(words).toContain("999");
    expect(words).not.toContain("1,10,000");
  });

  it("says so when there is no figure, and when the figures can't be read", async () => {
    readBudgetPage.mockResolvedValue(shown("shown", []));
    expect(text(renderToStaticMarkup(await page.default()))).toContain("No Budget figures are available.");
    readBudgetPage.mockResolvedValue({ ok: false, readAt: READ_AT, policies: policy("shown") });
    expect(text(renderToStaticMarkup(await page.default()))).toContain("Couldn't load this panel. Try again.");
  });

  it("is never indexed and nothing leads to it", () => {
    expect(page.metadata.robots).toEqual({ index: false, follow: false });
    expect(JSON.stringify(NAV)).not.toContain("/budget");
    expect(JSON.stringify(SUGGESTED_PAGES)).not.toContain("/budget");
  });
});
