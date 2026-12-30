// /companies/[slug] rendered to HTML as the server sends it (2A-19): the header, the held-back prices note, the key
// figures (including a lender's N/A figures and told-apart held states), the peers table, the statements with their
// dated filing links, the basis toggle, the promoter and corporate-action panels, and the banned-words scan over the
// site's own text (Spec 02A §5.9). Test rows, not real figures.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CompanyView } from "@/components/company/CompanyView";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { TaskFreshnessRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";
import { action, company, financial, metric, page, peer, price, promoter } from "@/tests/company-rows";

const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
const FRESH: TaskFreshnessRow[] | null = null;
const html = (data: ReturnType<typeof page>, basis: "consolidated" | "standalone" = "consolidated") =>
  renderToStaticMarkup(
    <TooltipProvider>
      <CompanyView data={data} basis={basis} freshness={FRESH} />
    </TooltipProvider>,
  );

describe("the header", () => {
  const out = html(page());
  it("names the company, its identifiers, curated peer group and index chips", () => {
    const t = text(out);
    expect(t).toContain("Tata Consultancy Services Ltd.");
    expect(t).toContain("TCS");
    expect(t).toContain("INE467B01029");
    expect(t).toContain("532540");
    expect(t).toContain("IT services curated");
    expect(t).toContain("Nifty 50");
  });
  it("wraps the peer group's label and its qualifier as a pair, so the chip is never wider than its column (#541)", () => {
    expect(out).toContain("inline-flex max-w-full flex-wrap");
    expect(out).toContain("min-w-0 break-words");
    for (const label of ["Exchanges and capital-market infrastructure", "Lenders other than banks, and financial holding companies"]) {
      const long = html(page({ company: company({ peer_group_label: label }) }));
      expect(long).toContain("inline-flex max-w-full flex-wrap");
      expect(text(long)).toContain(`${label} curated`);
    }
    const us = html(page({ company: company({ market: "US", currency: "USD", peer_group_label: "Banks, investment banks and card lenders" }) }));
    expect(us).toContain("inline-flex max-w-full flex-wrap");
    expect(text(us)).toContain("Banks, investment banks and card lenders curated");
  });
  it("shows the last close with its date and the day's change with a sign and a triangle", () => {
    const t = text(out);
    expect(t).toContain("₹3,456.70");
    expect(t).toContain("Close on 30 Oct 2026");
    expect(t).toContain("+1.67%");
    expect(out).toContain("up 1.67 percent");
    expect(out).toContain("<svg");
  });
  it("holds the day's change back across a split and says why", () => {
    const t = text(html(page({ actions: [action({ kind: "split", ex_date: "2026-10-30" })] })));
    expect(t).not.toContain("+1.67%");
    expect(t).toContain("Day's change held back");
  });
  it("holds the day's change back across a US spin-off and names it in the note", () => {
    const spinOff = action({ kind: "other", ex_date: "2026-10-30", factor_status: "held" });
    const t = text(html(page({ actions: [spinOff] })));
    expect(t).not.toContain("+1.67%");
    expect(t).toContain("spin-off");
  });
  it("offers the Overview, Financials, Valuation and Rate Decisions tabs, the current one marked (2A-25 adds the last)", () => {
    expect(out).toContain('aria-current="page"');
    expect(out).toContain('href="/companies/tcs/financials"');
    expect(out).toContain('href="/companies/tcs/valuation"');
    expect(out).toContain('href="/companies/tcs/rate-decisions"');
  });
  it("says Source: NSE and carries no link to module 1's pages", () => {
    expect(text(out)).toContain("Source: NSE");
    expect(out).not.toContain('href="/policy');
  });
});

describe("the Overview", () => {
  it("names the date earlier prices are held back to", () => {
    const t = text(html(page({ overview: { prices: [price("2026-09-30", 100, null), price("2026-10-01", 105, 105)], metrics: [], peers: [] } })));
    expect(t).toContain("Prices up to 30 Sep 2026 are held back while a corporate action is checked.");
    expect(t).toContain("Price, Excluding Dividends");
  });
  it("says there are no prices yet when none are stored", () => {
    expect(text(html(page()))).toContain("No prices are published for this company yet.");
  });
  it("shows each key figure as stored, with its label, and told-apart held and N/A states", () => {
    const metrics = [
      metric("pe_ttm", { value: 25.43 }),
      metric("pb", { value: 9.1, period_end: "2026-10-30" }),
      metric("ev_ebit_ttm", { state: "held", value: null, held_reason: "The balance sheet and the last four quarters are on different bases." }),
      metric("dividend_yield", { value: 0.0123, basis: "none" }),
      metric("roe", { period_kind: "year", period_end: "2026-03-31", value: 0.4512 }),
      metric("ebit_margin", { period_kind: "ttm", period_end: "2026-06-30", value: 0.2412, label_kind: "derived" }),
      metric("net_margin", { period_kind: "ttm", state: "not_applicable", value: null, held_reason: "not meaningful for a lender" }),
      metric("beta_regression", { value: 0.845 }),
      metric("beta_bottom_up", { value: 0.91, label_kind: "bottom-up, relevered" }),
    ];
    const out = html(page({ overview: { prices: [], metrics, peers: [] } }));
    const t = text(out);
    expect(t).toContain("25.4×");
    expect(t).toContain("9.1×");
    expect(t).toContain("1.23%");
    expect(t).toContain("45.1%");
    expect(t).toContain("24.1% derived");
    expect(t).toContain("0.85");
    expect(t).toContain("bottom-up, relevered");
    expect(t).toContain("Held The balance sheet and the last four quarters are on different bases.");
    expect(t).toContain("N/A not meaningful for a lender");
    expect(t).toContain("Source: Aswath Damodaran, NYU Stern");
  });
  it("reads a lender's EV/EBIT as N/A and the peers' EV columns too", () => {
    const lender = page({
      company: company({ valuation_family: "lender", slug: "hdfcbank", name: "HDFC Bank Ltd." }),
      overview: { prices: [], metrics: [], peers: [peer("icicibank", { ev_ebit: null, ev_sales: null })] },
    });
    const t = text(html(lender));
    expect(t).toContain("N/A Not meaningful for a lender or an insurer.");
    expect(t.match(/N\/A/g)!.length).toBeGreaterThanOrEqual(4);
  });
  it("lists the peers with a median row, or the stored note when there are too few", () => {
    const peers = [peer("infy"), peer("wipro", { pe_ttm: null }), { ...peer("x"), row_kind: "median" as const, peer_slug: null, peer_name: null, peer_short_name: null, pe_ttm: 23.1, peer_count: 4 }];
    const t = text(html(page({ overview: { prices: [], metrics: [], peers } })));
    expect(t).toContain("INFY");
    expect(t).toContain("Median of the other members (4)");
    expect(t).toContain("23.1×");
    expect(t).toContain("Not available");
    const few = [peer("infy"), { ...peer("x"), row_kind: "median" as const, peer_slug: null, pe_ttm: null, peer_count: 1, median_note: "Too few peers in the Nifty 50 for a median" }];
    const fewText = text(html(page({ overview: { prices: [], metrics: [], peers: few } })));
    expect(fewText).toContain("Too few peers covered here for a median.");
    expect(fewText).not.toContain("in the Nifty 50 for a median");
    expect(html(page({ overview: { prices: [], metrics: [], peers } }))).toContain('href="/companies/infy"');
  });
  it("says so when the company has no peer group", () => {
    const t = text(html(page({ company: company({ peer_group_label: null, peer_group_key: null }) })));
    expect(t).toContain("No peer group is published for this company.");
  });
});

describe("the Financials tab", () => {
  const quarters = ["2026-06-30", "2026-03-31", "2025-12-31"].map((e) => financial("quarter", e, { ebit_derived: e === "2026-03-31" ? null : 1.1e11, ebit_derived_state: e === "2026-03-31" ? "held" : "value", ebit_derived_held_reason: e === "2026-03-31" ? "Held back until its checks pass." : null }));
  const base = (over: Partial<ReturnType<typeof page>> = {}) =>
    page({
      tab: "financials",
      overview: null,
      financials: { financials: [...quarters, financial("year", "2026-03-31"), financial("instant", "2026-03-31", { total_assets: 1.5e12, borrowings_current: 1e9 }), financial("half_year", "2025-09-30", { cfo: 8e10 })], metrics: [], promoter: [] },
      ...over,
    });
  it("holds profit to owners where the filed lines don't add up to the profit (Tech Mahindra, Q4 FY25)", () => {
    // as filed: other comprehensive income's split on the two profit-attribution lines; published owners' profit ₹1,167 cr
    const bad = financial("quarter", "2025-03-31", { format: "ind_as", pat: 1.1419e10, pat_owners: 2.026e9, pat_nci: 3e7 });
    const good = financial("quarter", "2026-09-30", { format: "ind_as", pat: 1.61e10, pat_owners: 1.586e10, pat_nci: 2.4e8 });
    const t = text(html(base({ financials: { financials: [bad, good], metrics: [], promoter: [] } })));
    expect(t).not.toContain("₹203 cr");
    expect(t).toContain("₹1,586 cr");
    expect(t).toContain("Held: The filing");
    // once 0070 is applied the view sends the row blank and flagged: the reason still shows
    const flagged = financial("quarter", "2025-03-31", { format: "ind_as", pat: 1.1419e10, pat_owners: null, pat_nci: null, owners_held: true });
    expect(text(html(base({ financials: { financials: [flagged], metrics: [], promoter: [] } })))).toContain("Held: The filing");
  });
  it("shows the statements in crore with dated columns linked to their filings, EBIT labelled derived", () => {
    const out = html(base());
    const t = text(out);
    expect(t).toContain("Quarterly Results");
    expect(t).toContain("Annual Results");
    expect(t).toContain("Balance Sheet");
    expect(t).toContain("Cash Flow");
    expect(t).toContain("30 Jun 2026");
    expect(t).toContain("₹65,000 cr");
    expect(t).toContain("EBIT derived");
    expect(t).toContain("Held: Held back until its checks pass.");
    expect(out).toContain('href="https://example.test/filing/2026-06-30"');
    expect(t).toContain("Filed 30 Jun 2026");
    expect(t).toContain("Borrowings exclude lease liabilities (not in results filings).");
  });
  // Regression (Grok's figures check, 30 Dec 2026): a bank's filed profit for the period (17,312) read as its net profit,
  // beside the 16,333 attributable to owners that the bank reports.
  it("shows profit attributable to owners beside the filed profit, and says why lines can differ from the printed statement", () => {
    const rows = [financial("quarter", "2026-09-30", { pat: 1.73119e11, pat_owners: 1.63332e11, pat_nci: 9.787e9 })];
    for (const valuation_family of ["operating", "lender"] as const) {
      const t = text(html(base({ company: company({ valuation_family }), financials: { financials: rows, metrics: [], promoter: [] } })));
      expect(t).toMatch(/Profit for the period ₹17,312 cr Profit attributable to owners ₹16,333 cr/);
      expect(t).toContain("can leave out the share of associates' profit");
    }
    const insurer = text(html(base({ company: company({ valuation_family: "insurer" }), financials: { financials: rows, metrics: [], promoter: [] } })));
    expect(insurer).not.toContain("Profit attributable to owners");
  });
  // Regression (Grok's figures check, 30 Dec 2026): earnings per share filed before a split sat beside figures after it.
  it("says which split or bonus the filed earnings per share isn't adjusted for, only when it falls inside the periods shown", () => {
    const rows = [financial("quarter", "2026-06-30", { eps_basic: 5.51 }), financial("quarter", "2025-09-30", { eps_basic: 22.47 })];
    const shown = (ex_date: string) =>
      text(html(base({ financials: { financials: rows, metrics: [], promoter: [] }, actions: [action({ kind: "split", ex_date })] })));
    expect(shown("2026-01-14")).toContain("isn't adjusted for the change in share count on 14 Jan 2026");
    expect(shown("2025-09-01")).not.toContain("isn't adjusted for the change in share count");
  });
  it("renders the basis toggle in the path and falls back, with a note, to the basis that has rows", () => {
    const out = html(base());
    expect(out).toContain('href="/companies/tcs/financials/standalone"');
    const standaloneOnly = base({ financials: { financials: [financial("quarter", "2026-06-30", { basis: "standalone" })], metrics: [], promoter: [] } });
    const t = text(html(standaloneOnly, "consolidated"));
    expect(t).toContain("No consolidated statements are published for this company; showing standalone.");
  });
  it("shows a lender's bank ratios on the standalone basis, ROA annualised and the NIM proxy labelled", () => {
    const bankRows = [financial("quarter", "2026-06-30", { basis: "standalone", format: "bank", interest_earned: 9e11, gnpa_ratio: 0.0124, nnpa_ratio: 0.0031, cet1_ratio: 0.1725 })];
    const metrics = [
      metric("roa", { period_kind: "quarter", basis: "standalone", period_end: "2026-06-30", value: 0.0112, label_kind: "annualised" }),
      metric("nim_proxy", { period_kind: "quarter", basis: "standalone", period_end: "2026-06-30", value: 0.031, label_kind: "proxy, annualised" }),
    ];
    const out = html(page({ tab: "financials", overview: null, company: company({ valuation_family: "lender" }), financials: { financials: bankRows, metrics, promoter: [] } }));
    const t = text(out);
    expect(t).toContain("Bank Ratios");
    expect(t).toContain("Gross NPA ratio");
    expect(t).toContain("1.24%");
    expect(t).toContain("17.25%");
    expect(t).toContain("Return on assets annualised");
    expect(t).toContain("1.12%");
    expect(t).toContain("Net interest margin proxy, annualised");
    expect(t).toContain("3.10%");
    expect(t).toContain("Interest earned");
  });
  it("has no bank ratios panel for a company that isn't a lender", () => {
    expect(text(html(base()))).not.toContain("Bank Ratios");
  });
  it("tells the promoter note for a corrected quarter in words, linked to the filing, and a missing view", () => {
    const rows = [promoter("2021-12-31", { promoter_pct: 66.13, correction: "percent_for_fraction", label_kind: "derived", filed_pct: 6613, share_ratio_pct: 66.13, nse_pct: 66.1 }), promoter("2026-06-30")];
    const withNote = html(base({ financials: { financials: quarters, metrics: [], promoter: rows } }));
    const t = text(withNote);
    expect(t).toContain("Filed as 6,613%");
    expect(t).toContain("shown as 66.13%");
    expect(t).toContain("66.13% derived");
    expect(t).toContain("72.30%");
    expect(withNote).toContain('href="https://example.test/sh/2021-12-31"');
    expect(text(html(base({ financials: { financials: quarters, metrics: [], promoter: null } })))).toContain("Promoter holding isn't published yet.");
  });
  it("shows a filing's day in India, never the stored instant's UTC date (the Filed dates were a day early; #191's page check)", () => {
    // NSE's submission date is stored as midnight IST (18:30 UTC the day before); a results filing can be broadcast after midnight IST.
    const rows = [promoter("2026-09-30", { filed_at: "2026-10-19T18:30:00+00:00" }), promoter("2026-06-30", { filed_at: "2026-07-17T18:30:00+00:00" })];
    const lateNight = [financial("quarter", "2026-06-30", { filed_at: "2026-07-24T19:10:00+00:00" })];
    const t = text(html(base({ financials: { financials: lateNight, metrics: [], promoter: rows } })));
    for (const day of ["20 Oct 2026", "18 Jul 2026", "Filed 25 Jul 2026", "Latest filing 25 Jul 2026"]) expect(t).toContain(day);
    for (const dayBefore of ["19 Oct 2026", "17 Jul 2026", "24 Jul 2026"]) expect(t).not.toContain(dayBefore);
  });
  it("lists upcoming corporate actions apart, says when none are announced, and tells each factor's status in words", () => {
    const list = [
      action({ status: "announced", ex_date: "2026-11-20", subject: "Dividend - Rs 11 Per Share" }),
      action({ kind: "bonus", ex_date: "2024-06-01", subject: "Bonus 1:1", factor_status: "applied", price_factor: 0.5, dividend_per_share: null }),
      action({ kind: "split", ex_date: "2023-06-01", subject: "Face Value Split", factor_status: "held", factor_reason: "Under review: the ratio disagrees.", dividend_per_share: null }),
    ];
    const t = text(html(base({ actions: list })));
    expect(t).toContain("Upcoming");
    expect(t).toContain("20 Nov 2026");
    expect(t).toContain("Announced");
    expect(t).toContain("Applied to earlier prices");
    expect(t).toContain("Under review");
    expect(t).toContain("Bonus issue");
    expect(text(html(base()))).toContain("No corporate action is announced with an ex-date ahead.");
  });
});

describe("the banned-words scan", () => {
  it("finds none in the site's own text on either tab, even with a corporate action quoted as filed", () => {
    const overview = html(page({ overview: { prices: [price("2026-10-01", 1, 1)], metrics: [metric("pe_ttm")], peers: [peer("infy")] } }));
    const financials = html(
      page({
        tab: "financials",
        overview: null,
        financials: { financials: [financial("quarter", "2026-06-30")], metrics: [], promoter: [promoter("2026-06-30")] },
        actions: [action({ kind: "buyback", subject: "Buy Back of Shares" })],
      }),
    );
    expect(bannedWordsIn(text(overview))).toEqual([]);
    // The one quoted subject is source text and is skipped, exactly as the scan is defined (Spec 02A §5.9).
    expect(bannedWordsIn(text(financials).replace("Buy Back of Shares", ""))).toEqual([]);
  });
});
