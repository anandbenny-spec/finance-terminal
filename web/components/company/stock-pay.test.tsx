// The Stock Pay and Dilution panel (Brief §8 row 5) as the server sends it. Test rows, not real figures.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { StockPayPanel } from "@/components/company/StockPayPanel";
import { TooltipProvider } from "@/components/ui/tooltip";
import { stockPayYears } from "@/lib/equity/company";
import type { StockPayRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";
import { financial } from "@/tests/company-rows";

const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();

function year(end: string, over: Partial<StockPayRow> = {}): StockPayRow {
  return {
    slug: "us-x", market: "US", currency: "USD", period_start: null, period_end: end, operating_income: 1_000_000_000, stock_pay: 100_000_000,
    before_stock_pay: 1_100_000_000, buyback_cash: 500_000_000, shares_repurchased: 5_000_000, share_change: -3_000_000, share_basis: "year_end",
    shares_before_later_split: false, share_change_held_reason: null, buyback_offset: 0.4, buyback_offset_held_reason: null,
    operating_income_3y: null, stock_pay_3y: null, before_stock_pay_3y: null, buyback_cash_3y: null, shares_repurchased_3y: null,
    share_change_3y: null, buyback_offset_3y: null, filed_at: `${end}T10:00:00+00:00`, source_url: `https://www.sec.gov/${end}`, source_key: "sec", ...over,
  };
}
const rows = [
  year("2022-12-31", { operating_income: 7_000_000 }),
  year("2023-12-31", { share_change: 2_000_000, buyback_offset: 1.4 }),
  year("2024-12-31"),
  year("2025-12-31", {
    operating_income_3y: 3_000_000_000, stock_pay_3y: 300_000_000, before_stock_pay_3y: 3_300_000_000, buyback_cash_3y: 1_500_000_000,
    shares_repurchased_3y: 15_000_000, share_change_3y: -4_000_000, buyback_offset_3y: 0.7333,
  }),
];
const html = (given: StockPayRow[] | null, financials = [financial("year", "2025-12-31", { market: "US", currency: "USD" })]) =>
  renderToStaticMarkup(
    <TooltipProvider>
      <StockPayPanel rows={given} financials={financials} currency="USD" footer={<span>source line</span>} />
    </TooltipProvider>,
  );

describe("stock pay and dilution", () => {
  it("shows the three-year total and the latest three years, newest first, with signed share changes", () => {
    const t = text(html(rows));
    expect(stockPayYears(rows).map((r) => r.period_end)).toEqual(["2025-12-31", "2024-12-31", "2023-12-31"]);
    expect(t).not.toContain("$7 mn");
    expect(t).toContain("$3,300 mn");
    expect(t).toContain("15.0 mn");
    expect(t).toContain("−4.0 mn");
    expect(t).toContain("+2.0 mn");
    expect(t).toContain("73%");
    expect(t).toContain("140%");
    expect(t).toContain("derived");
    expect(t).toContain("source line");
    expect(t).toContain("that year's own filings");
    expect(t).toContain("The percentage is approximate where a company files share counts rounded to millions, and can be far off when the numbers are small.");
    expect(html(rows)).toContain('href="https://www.sec.gov/2025-12-31"');
    expect(bannedWordsIn(t)).toEqual([]);
  });
  it("writes out why a figure is held, and marks a split year and a cover-page change", () => {
    const t = text(
      html([
        year("2023-12-31", { shares_before_later_split: true }),
        year("2024-12-31", { share_basis: "cover_page", buyback_offset: null, buyback_offset_held_reason: "Year-end share counts aren't filed." }),
        year("2025-12-31", {
          share_change: null, share_change_held_reason: "A share split falls in this year.", shares_repurchased: null, buyback_offset: null,
          buyback_offset_held_reason: "A share split falls in this year.",
        }),
      ]),
    );
    expect(t).toContain("Share counts, year to 31 Dec 2025: A share split falls in this year.");
    expect(t).toContain("New shares vs bought back, year to 31 Dec 2024: Year-end share counts aren't filed.");
    expect(t).toContain("For the year to 31 Dec 2024, the share change compares the counts on the filings' cover pages");
    expect(t).toContain("Share counts for the year to 31 Dec 2023 are as filed, before a later share split.");
  });
  it("gives the statement's reason for a blank operating profit, and calls an unfiled figure not available", () => {
    const blank = [year("2025-12-31", { operating_income: null, before_stock_pay: null, stock_pay: null })];
    const t = text(html(blank, [financial("year", "2025-12-31", { market: "US", currency: "USD", ebit_derived_held_reason: "The statement has no operating income line." })]));
    expect(t).toContain("Operating profit, year to 31 Dec 2025: The statement has no operating income line.");
    expect(t).not.toContain("Stock pay, year to");
    expect(t).toContain("Not available");
    expect(text(html(blank, []))).toContain("No operating income line is read from this year's filing.");
  });
  it("says no shares were bought back where the filing gives zero, not that it gives no count", () => {
    const t = text(html([year("2025-12-31", { shares_repurchased: 0, buyback_offset: null, buyback_offset_held_reason: "The filing data gives no count of shares bought back." })]));
    expect(t).toContain("No shares were bought back in this year.");
    expect(t).not.toContain("gives no count");
  });
  it("names both causes of a blank three-year count of shares bought back: a held year or a split", () => {
    const t = text(html([year("2023-12-31", { share_change: null, share_change_held_reason: "Held." }), year("2024-12-31"), year("2025-12-31")]));
    expect(t).toContain("Held: Needs the shares bought back and a share count change for all three years, with no share split affecting them.");
  });
  it("says so when the figures can't be read or there are none", () => {
    expect(text(html(null))).toContain("Couldn't load this panel.");
    expect(text(html([]))).toContain("No stock pay figures are published");
  });
});
