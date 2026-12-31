// /screener's table and filters rendered to HTML as the server sends them (2A-18): every empty cell says something,
// the held-back model columns follow api.field_policy (a missing row hides them), figures are formatted by the figure's
// market, and no verdict wording appears (Spec 02A §5.9). Test rows, not real figures.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ScreenerView } from "@/components/screener/ScreenerView";
import { TooltipProvider } from "@/components/ui/tooltip";
import { offeredIndexes } from "@/lib/equity/screener";
import type { FieldPolicyRow, IndexMemberRow } from "@/lib/queries/api";
import { indexesOf } from "@/lib/queries/equity";
import { bannedWordsIn } from "@/tests/banned-words";
import { row } from "@/tests/screener-rows";

const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
const rows = [
  row("tcs", { short_name: "TCS", nse_symbol: "TCS", market_cap: 1.2345e13, price: 3456.7, pe_ttm: 25.43, return_1y: -0.0412 }),
  row("loss", {
    short_name: "LOSS", nse_symbol: "LOSS", pe_ttm: null, ev_ebit: null, debt_to_equity: null,
    notes: { pe_ttm: { label: null, reason: "Profit is not positive." }, debt_to_equity: { label: null, reason: "N/A: not meaningful for a lender" } },
  }),
];
const SHOWN: FieldPolicyRow[] = [
  { field_key: "equity.implied_growth", status: "labelled", label: "model-implied" },
  { field_key: "equity.implied_roe", status: "labelled", label: "model-implied" },
];
const html = (policies: FieldPolicyRow[], data = rows) =>
  renderToStaticMarkup(
    <TooltipProvider>
      <ScreenerView rows={data} indexes={[{ slug: "nifty-50", name: "Nifty 50" }]} policies={policies} footer={<span>Source: NSE</span>} />
    </TooltipProvider>,
  );

describe("ScreenerView", () => {
  it("carries the guided tour's target on the table panel (#91)", () => {
    expect(html(SHOWN)).toContain('data-tour="screener-table"');
    expect(html([], [])).toContain('data-tour="screener-table"'); // and with no rows
  });

  it("orders the index buttons numerically: 50, 100, 200", () => {
    const members = ["nifty-200", "nifty-100", "nifty-50"].map((slug) => ({ index_slug: slug, index_name: `Nifty ${slug.slice(6)}` }) as IndexMemberRow);
    const idx = indexesOf(members);
    expect(idx.map((i) => i.name)).toEqual(["Nifty 50", "Nifty 100", "Nifty 200"]);
    const t = text(renderToStaticMarkup(<TooltipProvider><ScreenerView rows={rows} indexes={idx} policies={[]} footer={null} /></TooltipProvider>));
    expect(t.indexOf("Nifty 50")).toBeLessThan(t.indexOf("Nifty 100"));
    expect(t.indexOf("Nifty 100")).toBeLessThan(t.indexOf("Nifty 200"));
  });

  it("drops a broader index chip that every company is in, since it would change nothing (#672)", () => {
    const every = [row("a", { index_slugs: ["nifty-50", "nifty-100", "nifty-200"] }), row("b", { index_slugs: ["nifty-50", "nifty-100", "nifty-200"] })];
    const chips = ["nifty-50", "nifty-100", "nifty-200"].map((slug) => ({ slug, name: `Nifty ${slug.slice(6)}` }));
    expect(offeredIndexes(chips, every).map((i) => i.name)).toEqual(["Nifty 50"]);
    // Once a company outside an index is listed, that index's chip narrows the list and comes back.
    expect(offeredIndexes(chips, [...every, row("c", { index_slugs: ["nifty-200"] })]).map((i) => i.name)).toEqual(["Nifty 50", "Nifty 100"]);
    const t = text(renderToStaticMarkup(<TooltipProvider><ScreenerView rows={every} indexes={chips} policies={[]} footer={null} /></TooltipProvider>));
    expect(t).not.toMatch(/Nifty 100|Nifty 200/);
  });

  it("formats each figure by its market: rupees in crore with Indian grouping, true minus, a Delta with a triangle", () => {
    const out = html([]);
    expect(out).toContain("₹12,34,500 cr");
    expect(out).toContain("₹3,456.70");
    expect(out).toContain("25.4×");
    expect(out).toContain("−4.1%");
    expect(out).toContain("down 4.1 percent");
    expect(out).toContain('href="/companies/tcs"');
  });
  it("names the shareholding filings behind market cap with their dates, only when every market cap has one (#679)", () => {
    const from = (day: string) => ({ market_cap: { label: `share count from the shareholding filing for ${day}`, reason: null } });
    const two = [row("a", { notes: from("2026-09-30") }), row("b", { notes: from("2026-10-30") })];
    expect(text(html([], two))).toContain("from each company's shareholding filing for 30 Sep 2026 to 30 Oct 2026. P/E uses the results filing's count");
    expect(text(html([], two.slice(0, 1)))).toContain("shareholding filing for 30 Sep 2026. P/E");
    expect(text(html([], [...two, row("c", {})]))).not.toContain("shareholding filing");
    expect(text(html([]))).not.toContain("shareholding filing");
  });
  it("underlines each company name as a link, with its target unchanged (R05-7)", () => {
    expect(html([])).toMatch(/<a[^>]*class="[^"]*\bunderline\b[^"]*"[^>]*href="\/companies\/tcs"|<a[^>]*href="\/companies\/tcs"[^>]*class="[^"]*\bunderline\b/);
  });
  it("reads an empty cell as Held with its reason, N/A with its reason, or a dash with a label, never blank", () => {
    const out = html([]);
    expect(out).toContain('title="Profit is not positive."');
    expect(text(out)).toContain("Held: Profit is not positive.");
    expect(text(out)).toContain("N/A: N/A: not meaningful for a lender");
    expect(out).toContain('title="Not available"');
  });
  it("hides the model-implied columns when their policy is hidden or missing, and says so", () => {
    for (const policies of [[], [{ field_key: "equity.implied_growth", status: "hidden", label: null } as FieldPolicyRow]]) {
      const out = text(html(policies));
      expect(out).not.toContain("Implied growth");
      expect(out).not.toContain("Implied ROE");
      expect(out).toContain("model-implied columns (implied growth, implied ROE) are held back");
    }
  });
  it("shows them, labelled in the header, once their policies show them", () => {
    const out = text(html(SHOWN, [row("a", { implied_growth: 0.12, delivered_growth: 0.08, growth_gap: 0.04, implied_growth_label: "model-implied" })]));
    expect(out).toContain("Implied growth (model-implied)");
    expect(out).toContain("12.0%");
    expect(out).toContain("+4.0 pts");
    expect(out).not.toContain("are held back");
  });
  it("carries the snapshot date, the count, the filters, the source line and a caption, and no blank state", () => {
    const out = text(html([]));
    expect(out).toContain("Weekly snapshot of 30 Oct 2026");
    expect(out).toContain("2 of 2 companies");
    expect(out).toContain("Nifty 50");
    expect(out).toContain("Source: NSE");
    expect(out).toContain("Clear filters");
    expect(html([], [])).toContain("No company matches these filters.");
  });
  it("uses no verdict wording on the page (Spec 02A §5.9)", () => {
    expect(bannedWordsIn(text(html(SHOWN)))).toEqual([]);
    expect(bannedWordsIn("An overvalued stock with upside: buy")).toEqual(["overvalued", "upside", "buy"]);
  });
});

// #620: the screener keeps a company that has left the Nifty 50, so its question doesn't call every row a member.
describe("the screener's question", () => {
  it("asks about Indian companies", () => {
    expect(text(html(SHOWN))).toContain("Which Indian companies fit my filters");
  });
});
