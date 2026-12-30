// The company page's selection rules (2A-19): which tab and basis the URL names, which stored rows each panel shows,
// when the day's change and the earlier prices are held back, and how corporate actions are grouped.
import { describe, expect, it } from "vitest";
import {
  representedNote,
  basisOf, chooseBasis, companyHref, dayChange, DEFAULT_VIEW, metricByPeriod, pathParam, periodsOf, PERIODS, pickMetric, priceData, sourceLineFor,
  splitActions, tabOf, tabParam, TABS, viewParam,
} from "@/lib/equity/company";
import { action, company, financial, metric, price } from "@/tests/company-rows";

describe("tab and basis", () => {
  it("reads the tab and basis from the URL, defaulting to Overview and consolidated", () => {
    expect(tabOf(undefined)).toBe("overview");
    expect(tabOf("financials")).toBe("financials");
    expect(tabOf("valuation")).toBe("valuation");
    expect(tabOf("rates")).toBe("overview");
    expect(tabOf(["financials", "x"])).toBe("overview");
    expect(basisOf("standalone")).toBe("standalone");
    expect(basisOf("x")).toBe("consolidated");
  });
  it("names the source from the stored key, NSE when it is none we know", () => {
    expect(sourceLineFor("nse")).toBe("Source: NSE");
    expect(sourceLineFor("bse")).toBe("Source: BSE");
    expect(sourceLineFor(null)).toBe("Source: NSE");
  });
});

describe("priceData", () => {
  it("draws the adjusted closes oldest first and names the date earlier prices are held back to", () => {
    const d = priceData([price("2026-10-02", 110, 110), price("2026-09-29", 100, null), price("2026-09-30", 101, null), price("2026-10-01", 105, 105)]);
    expect(d.points.map((p) => p.time)).toEqual(["2026-10-01", "2026-10-02"]);
    expect(d.heldTo).toBe("2026-09-30");
    expect(d.rows[0].trade_date).toBe("2026-10-02"); // the table is newest first
    expect(d.from).toBe("2026-10-01");
    expect(d.to).toBe("2026-10-02");
  });
  it("has no held date when every price is adjusted, and no points when none is", () => {
    expect(priceData([price("2026-10-01", 1, 1)]).heldTo).toBeNull();
    expect(priceData([]).points).toEqual([]);
  });
  it("gives the table only the date, the close and the adjusted close, with the stored values (#575)", () => {
    const rows = [price("2026-10-02", 110, 110), price("2026-09-30", 101, null)];
    const d = priceData(rows);
    expect(d.rows).toEqual([
      { trade_date: "2026-10-02", close: rows[0].close, adj_close: 110 },
      { trade_date: "2026-09-30", close: rows[1].close, adj_close: null },
    ]);
    for (const r of d.rows) expect(Object.keys(r).sort()).toEqual(["adj_close", "close", "trade_date"]);
  });
});

describe("pickMetric", () => {
  it("takes the preferred period kind, the latest period end, and consolidated before standalone", () => {
    const rows = [
      metric("ebit_margin", { period_kind: "year", period_end: "2026-03-31", value: 0.2 }),
      metric("ebit_margin", { period_kind: "ttm", period_end: "2026-06-30", value: 0.25, basis: "standalone" }),
      metric("ebit_margin", { period_kind: "ttm", period_end: "2026-06-30", value: 0.26, basis: "consolidated" }),
      metric("ebit_margin", { period_kind: "ttm", period_end: "2026-03-31", value: 0.24 }),
    ];
    expect(pickMetric(rows, "ebit_margin", ["ttm", "year"])?.value).toBe(0.26);
    expect(pickMetric(rows, "ebit_margin", ["year"])?.value).toBe(0.2);
    expect(pickMetric(rows, "net_margin", ["ttm"])).toBeNull();
  });
  it("keys a bank metric's rows by period end for one basis", () => {
    const rows = [metric("roa", { period_kind: "quarter", basis: "standalone", period_end: "2026-06-30" }), metric("roa", { period_kind: "quarter", basis: "consolidated", period_end: "2026-06-30" })];
    expect(metricByPeriod(rows, "roa", "quarter", "standalone").size).toBe(1);
  });
});

describe("dayChange", () => {
  it("is the ratio of the two closes the view returns", () => {
    const d = dayChange(company(), []);
    expect(d.kind).toBe("value");
    if (d.kind === "value") expect(d.ratio).toBeCloseTo(3456.7 / 3400 - 1, 12);
  });
  it("is held when a split, bonus or consolidation went ex between the two sessions, but not for a dividend or an earlier split", () => {
    expect(dayChange(company(), [action({ kind: "split", ex_date: "2026-10-30" })]).kind).toBe("held");
    expect(dayChange(company(), [action({ kind: "bonus", ex_date: "2026-10-30" })]).kind).toBe("held");
    expect(dayChange(company(), [action({ kind: "dividend", ex_date: "2026-10-30" })]).kind).toBe("value");
    expect(dayChange(company(), [action({ kind: "split", ex_date: "2026-10-29" })]).kind).toBe("value");
  });
  it("is held when a demerger or rights issue went ex between the two sessions (Grok's audit 1, finding 3)", () => {
    // closes of 1,000 then 700 with a demerger ex on the second day: the -30% is the demerged business leaving the price
    const fell = company({ previous_close: 1000, last_close: 700 });
    expect(dayChange(fell, [action({ kind: "demerger", ex_date: "2026-10-30" })]).kind).toBe("held");
    expect(dayChange(fell, [action({ kind: "rights", ex_date: "2026-10-30" })]).kind).toBe("held");
    expect(dayChange(fell, [action({ kind: "demerger", ex_date: "2026-10-30", status: "withdrawn" })]).kind).toBe("value");
    expect(dayChange(fell, [action({ kind: "rights", ex_date: "2026-10-29" })]).kind).toBe("value");
  });
  it("is held when a US spin-off went ex between the two sessions: kind \"other\" with a factor (review of #667, finding 2)", () => {
    // 3M on 1 Apr 2024 and Honeywell on 29 Jun 2026 are stored this way; India's "other" rows have no factor
    const fell = company({ market: "US", currency: "USD", previous_close: 1000, last_close: 886 });
    const other = (over: Partial<ReturnType<typeof action>>) => dayChange(fell, [action({ kind: "other", ex_date: "2026-10-30", ...over })]).kind;
    expect(other({ factor_status: "held" })).toBe("held");
    expect(other({ factor_status: "applied" })).toBe("held");
    expect(other({ factor_status: "none" })).toBe("value");
    expect(other({ factor_status: "held", status: "withdrawn" })).toBe("value");
    expect(other({ factor_status: "held", ex_date: "2026-10-29" })).toBe("value");
  });
  it("is absent without two closes", () => {
    expect(dayChange(company({ previous_close: null }), []).kind).toBe("none");
    expect(dayChange(company({ last_close_date: null }), []).kind).toBe("none");
  });
});

describe("periods and basis", () => {
  const rows = [
    ...["2025-12-31", "2026-03-31", "2026-06-30", "2025-09-30", "2025-06-30", "2025-03-31", "2024-12-31", "2024-09-30", "2024-06-30"].map((e) => financial("quarter", e)),
    financial("quarter", "2026-06-30", { basis: "standalone" }),
    financial("half_year", "2025-09-30", { cfo: 5 }),
    financial("year", "2026-03-31", { cfo: 9 }),
    financial("year", "2025-03-31", { cfo: null }),
  ];
  it("takes the newest eight quarters on the basis, newest first", () => {
    const q = periodsOf(rows, "consolidated", PERIODS.quarterly);
    expect(q).toHaveLength(8);
    expect(q[0].period_end).toBe("2026-06-30");
    expect(q.every((r) => r.basis === "consolidated")).toBe(true);
  });
  it("keeps only the half-years and years that carry a cash flow", () => {
    expect(periodsOf(rows, "consolidated", PERIODS.cashFlow, "cfo").map((r) => r.period_end)).toEqual(["2026-03-31", "2025-09-30"]);
  });
  it("falls back to the basis that has rows, and says so", () => {
    const only = [financial("quarter", "2026-06-30", { basis: "standalone" })];
    expect(chooseBasis(only, "consolidated")).toEqual({ basis: "standalone", available: ["standalone"], fellBack: true });
    expect(chooseBasis(rows, "standalone")).toMatchObject({ basis: "standalone", fellBack: false });
    expect(chooseBasis([], "consolidated")).toMatchObject({ basis: "consolidated", fellBack: false });
  });
});

describe("splitActions", () => {
  it("puts announced actions with an ex-date ahead apart from the rest, and drops withdrawn ones", () => {
    const list = [
      action({ status: "announced", ex_date: "2026-11-20", subject: "Dividend A" }),
      action({ status: "announced", ex_date: "2026-10-01", subject: "Dividend B" }),
      action({ status: "effective", ex_date: "2026-07-01", subject: "Dividend C" }),
      action({ status: "withdrawn", ex_date: "2026-12-01", subject: "Dividend D" }),
    ];
    const { upcoming, past } = splitActions(list, "2026-10-31");
    expect(upcoming.map((a) => a.subject)).toEqual(["Dividend A"]);
    expect(past.map((a) => a.subject)).toEqual(["Dividend B", "Dividend C"]);
  });
});

// R05-9b (12 Nov 2026): the tab and its view are path segments, so every company page is built ahead and cached.
describe("the company page's addresses", () => {
  it("builds the bare slug for the Overview and a path for every other tab", () => {
    expect(companyHref("tcs", "overview")).toBe("/companies/tcs");
    expect(TABS.map((t) => companyHref("tcs", t.id))).toEqual([
      "/companies/tcs",
      "/companies/tcs/financials",
      "/companies/tcs/valuation",
      "/companies/tcs/rate-decisions",
      "/companies/tcs/calls",
    ]);
  });
  it("builds each tab's view in the path and leaves out a view the tab doesn't take", () => {
    expect(companyHref("tcs", "financials", "standalone")).toBe("/companies/tcs/financials/standalone");
    expect(companyHref("tcs", "rate-decisions", "d5")).toBe("/companies/tcs/rate-decisions/d5");
    expect(companyHref("tcs", "calls", "q2-fy27")).toBe("/companies/tcs/calls/q2-fy27");
    expect(companyHref("tcs", "financials", "d5")).toBe("/companies/tcs/financials");
    expect(companyHref("tcs", "financials", "consolidated")).toBe("/companies/tcs/financials");
    expect(companyHref("tcs", "valuation", "standalone")).toBe("/companies/tcs/valuation");
    expect(companyHref("tcs", "calls", "../x")).toBe("/companies/tcs/calls");
    expect(companyHref("tcs", "overview", "standalone")).toBe("/companies/tcs");
  });
  it("never builds a query string", () => {
    for (const tab of TABS) for (const view of [undefined, "standalone", "d5", "q2-fy27"]) expect(companyHref("tcs", tab.id, view)).not.toContain("?");
  });
  it("reads a tab segment, and no segment for the Overview or the value chain", () => {
    expect(tabParam("calls")).toBe("calls");
    expect(tabParam("rate-decisions")).toBe("rate-decisions");
    expect(tabParam("overview")).toBeNull();
    expect(tabParam("value-chain")).toBeNull();
    expect(tabParam("nonsense")).toBeNull();
    expect(tabParam(undefined)).toBeNull();
  });
  it("reads a view only under the tab that takes it; no segment is the default view", () => {
    expect(viewParam("financials", undefined)).toEqual(DEFAULT_VIEW);
    expect(viewParam("financials", "standalone")).toEqual({ ...DEFAULT_VIEW, basis: "standalone" });
    expect(viewParam("rate-decisions", "d5")).toEqual({ ...DEFAULT_VIEW, window: "d5" });
    expect(viewParam("calls", "q2-fy27")).toEqual({ ...DEFAULT_VIEW, call: "q2-fy27" });
    expect(viewParam("financials", "d5")).toBeNull();
    expect(viewParam("financials", "consolidated")).toBeNull();
    expect(viewParam("rate-decisions", "d1")).toBeNull();
    expect(viewParam("rate-decisions", "standalone")).toBeNull();
    expect(viewParam("valuation", "standalone")).toBeNull();
    expect(viewParam("calls", "../x")).toBeNull();
  });
  it("reads a whole path: one or two segments, both valid", () => {
    expect(pathParam(["calls", "q2-fy27"])).toEqual({ tab: "calls", view: { ...DEFAULT_VIEW, call: "q2-fy27" } });
    expect(pathParam(["valuation"])).toEqual({ tab: "valuation", view: DEFAULT_VIEW });
    for (const bad of [undefined, [], ["overview"], ["value-chain"], ["valuation", "x"], ["calls", "q2", "x"]]) expect(pathParam(bad)).toBeNull();
  });
  it("round-trips: every link the builder makes is a path the route reads back", () => {
    for (const [tab, view] of [["financials", "standalone"], ["rate-decisions", "d5"], ["calls", "q1-fy27"], ["valuation", undefined]] as const) {
      const [, , , ...path] = companyHref("tcs", tab, view).split("/");
      expect(pathParam(path)?.tab).toBe(tab);
    }
  });
});

describe("representedNote (#675)", () => {
  const rows = (yearRevenue: number) => [
    { ...financial("year", "2026-03-31"), revenue: yearRevenue, pbt: 80 },
    ...["2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31"].map((end) => ({ ...financial("quarter", end), revenue: 100_000_000_000, pbt: 20 })),
  ];

  it("names the year whose quarters don't add up to it, above both the quarters and the years", () => {
    const all = rows(460_000_000_000);
    const quarters = all.slice(1).reverse();
    expect(representedNote(all, quarters)).toContain("for the year to 31 Mar 2026");
    expect(representedNote(all, [all[0]!, { ...financial("year", "2025-03-31") }])).toContain("31 Mar 2026");
  });

  it("says nothing when they add up, or when the change is older than everything shown", () => {
    const all = rows(400_000_000_000);
    expect(representedNote(all, all.slice(1).reverse())).toBeNull();
    const apart = rows(460_000_000_000);
    expect(representedNote(apart, [{ ...financial("quarter", "2026-06-30") }])).toBeNull();
  });
});
