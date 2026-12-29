// The Valuation tab's reading of the stored runs (2A-20): which run a company shows, every input a run stored with its
// date and source, the grid's centre and the cell a choice names, and the IMF context. No valuation maths is tested
// here because none runs in the browser: the cell read is the stored row, whatever its value.
import { describe, expect, it } from "vitest";
import { IMF_CPI, IMF_GDP, RESULTS_COUNT_NOTE, assumptionRows, baselineChoice, baselineValue, visitorText, cellOf, gridCentre, gridOptions, imfContext, leadKind, leadOf, num, runOf, storedInput } from "@/lib/equity/valuation";
import { OPERATING_INPUTS, baselineRun, forecast, grid, lenderRun, run } from "@/tests/valuation-rows";

describe("reading stored decimals", () => {
  it("reads strings and numbers, and nothing else", () => {
    expect(num("0.0531")).toBe(0.0531);
    expect(num(2)).toBe(2);
    expect(num("")).toBeNull();
    expect(num("x")).toBeNull();
    expect(num("0x1")).toBeNull();
    expect(num("1e-999")).toBeNull();
    expect(num(".0")).toBe(0);
    expect(num(null)).toBeNull();
    expect(storedInput({ value: "1.5", unit: "beta", as_of: "2026-10-30", source: "s" })).toMatchObject({ value: 1.5, unit: "beta", asOf: "2026-10-30", source: "s", held: null });
    expect(storedInput({ value: null, unit: "money", as_of: null, source: "s", held: "Not filed." })?.held).toBe("Not filed.");
    expect(storedInput("nope")).toBeNull();
  });
});

describe("which run leads", () => {
  it("reads a lender through its implied return on equity and everyone else through the reverse DCF", () => {
    expect(leadKind("lender")).toBe("implied_roe");
    for (const f of ["operating", "insurer", "mixed", null]) expect(leadKind(f)).toBe("reverse_dcf");
    expect(runOf([run("dcf_default"), run("reverse_dcf")], "reverse_dcf")?.kind).toBe("reverse_dcf");
    expect(runOf([], "reverse_dcf")).toBeNull();
  });
  it("takes the implied figure, the delivered one, the stored gap and the years from the run", () => {
    expect(leadOf(run("reverse_dcf"))).toMatchObject({ kind: "reverse_dcf", status: "solved", implied: 0.1213, delivered: 0.0912, gap: 0.0301, years: 5, label: "model-implied" });
    expect(leadOf(lenderRun())).toMatchObject({ kind: "implied_roe", implied: 0.153, delivered: 0.141, gap: 0.012, years: 3 });
  });
  it("has no gap when the engine stored none", () => {
    expect(leadOf(run("reverse_dcf", { inputs: { ...OPERATING_INPUTS, gap: undefined } })).gap).toBeNull();
    expect(leadOf(run("reverse_dcf", { inputs: null })).gap).toBeNull();
  });
});

describe("assumptionRows", () => {
  const rows = assumptionRows(run("reverse_dcf"));
  const byId = (id: string) => rows.find((r) => r.id === id)!;
  it("lists every input the model uses, each with its value, as-of date and source", () => {
    expect(rows.map((r) => r.id)).toEqual(["price", "revenue", "margin", "tax-near", "tax-far", "s2c", "rf", "erp", "beta", "ke", "kd", "weights", "wacc", "gt", "shares"]);
    for (const r of rows) {
      expect(r.source, r.id).not.toBe("");
      if (r.id === "ke" || r.id === "wacc") expect(r.asOf, r.id).toBeNull();
      else expect(r.asOf, r.id).not.toBeNull();
    }
    expect(byId("price")).toMatchObject({ value: 3456.7, asOf: "2026-10-30", kind: "price" });
    expect(byId("revenue")).toMatchObject({ value: 2.5e12, asOf: "2026-06-30" });
    expect(byId("rf")).toMatchObject({ value: 0.0531, asOf: "2026-09-01" });
    expect(byId("erp")).toMatchObject({ value: 0.0721, asOf: "2026-10-01" });
  });
  it("says in words how the risk-free rate, the premium and the cost of debt were built, from the stored detail", () => {
    expect(byId("rf").note).toBe("10-year government yield 7.06% less the default spread 1.75% (Damodaran edition of 1 Jul 2026)");
    expect(byId("erp").note).toBe("Implied mature-market premium 4.30% plus India's country risk premium 2.91% (Damodaran edition of 1 Jul 2026)");
    expect(byId("kd").note).toBe("Bounded up to the gross 10-year yield");
    expect(byId("beta").note).toBe("Industry: Software (System and Application)");
    expect(byId("weights")).toMatchObject({ value: 0.98, value2: 0.02 });
  });
  it("marks what the model derived, and not what the filings or the market gave", () => {
    expect(byId("margin").derived).toBe(true);
    expect(byId("wacc").derived).toBe(true);
    expect(byId("price").derived).toBe(false);
    expect(byId("beta").derived).toBe(false);
  });
  it("carries a held input's reason instead of a value", () => {
    const held = run("reverse_dcf", { inputs: { ...OPERATING_INPUTS, company: { ...OPERATING_INPUTS.company, shares: { value: null, unit: "shares", as_of: null, source: "s", held: "Shares outstanding today aren't stored." } } } });
    expect(assumptionRows(held).find((r) => r.id === "shares")).toMatchObject({ value: null, held: "Shares outstanding today aren't stored." });
  });
  it("reads a lender's inputs", () => {
    expect(assumptionRows(lenderRun()).map((r) => r.id)).toEqual(["price", "pb", "rf", "erp", "beta", "ke", "g", "delivered"]);
    // The Overview's P/B counts every share issued, so the model's own P/B says which count it is on (#679).
    expect(assumptionRows(lenderRun()).find((r) => r.id === "pb")?.note).toBe(RESULTS_COUNT_NOTE);
    expect(assumptionRows(run("reverse_dcf")).find((r) => r.id === "shares")?.note).toBe(RESULTS_COUNT_NOTE);
    expect(assumptionRows(run("reverse_dcf"), "US").find((r) => r.id === "shares")?.note).toBeNull();
  });
  it("has no rows when the inputs are hidden", () => {
    expect(assumptionRows(run("reverse_dcf", { inputs: null }))).toEqual([]);
  });
});

describe("the scenario grid", () => {
  const rows = grid();
  it("offers the distinct values the grid holds", () => {
    expect(gridOptions(rows)).toEqual({ growth: [0.05, 0.075, 0.1], margin: [0.2112, 0.2412, 0.2712], wacc: [0.10668682784, 0.11668682784, 0.12668682784] });
  });
  it("starts at the 3-year margin, the model's WACC and the growth step nearest the default run's", () => {
    const def = run("dcf_default", { inputs: { growth: { used: "0.0812" }, drivers: { margin: "0.2412", wacc: "0.11668682784" } } });
    expect(gridCentre(gridOptions(rows), def)).toEqual({ growth: 0.075, margin: 0.2412, wacc: 0.11668682784 });
  });
  it("starts at the middle value when there is no default run, and nowhere when the grid is empty", () => {
    expect(gridCentre(gridOptions(rows), null)).toEqual({ growth: 0.075, margin: 0.2412, wacc: 0.11668682784 });
    expect(gridCentre(gridOptions([]), null)).toBeNull();
  });
  it("reads the stored cell a choice names, not a computed one, and null for a skipped combination", () => {
    expect(cellOf(rows, { growth: 0.075, margin: 0.2412, wacc: 0.11668682784 })?.value_per_share).toBe(1111);
    expect(cellOf(rows, { growth: 0.1, margin: 0.2112, wacc: 0.10668682784 })?.value_per_share).toBe(1200);
    expect(cellOf(rows, { growth: 0.2, margin: 0.2112, wacc: 0.10668682784 })).toBeNull();
  });
});

describe("stored DCF baseline", () => {
  it("uses the published per-share result and exact drivers, independently of the closest grid cell", () => {
    const baseline = baselineRun();
    expect(baselineValue(baseline)).toBe(1345.67);
    expect(baselineChoice(baseline)).toEqual({ growth: 0.0812, margin: 0.2412, wacc: 0.11668682784 });
    const centre = gridCentre(gridOptions(grid()), baseline)!;
    expect(centre.growth).toBe(0.075);
    expect(cellOf(grid(), centre)?.value_per_share).toBe(1111);
    const rows = assumptionRows(baseline);
    expect(rows.find((r) => r.id === "growth-used")).toMatchObject({ value: 0.0812, asOf: "2026-03-31" });
    expect(rows.find((r) => r.id === "gt")).toMatchObject({ value: 0.0531 });
    expect(rows.find((r) => r.id === "price")).toBeUndefined();
  });
  it("reads the actual projected growth, with the historical figure and stored clamp", () => {
    const baseline = baselineRun();
    const clamped = baselineRun({ inputs: { ...baseline.inputs, growth: { revenue_cagr_3y: "0.0812", used: "0.05", clamped: true }, settings: { ...OPERATING_INPUTS.settings, growth_clamp: ["-0.05", "0.05"] } } });
    const rows = assumptionRows(clamped);
    expect(rows.find((r) => r.id === "growth-history")?.value).toBe(0.0812);
    expect(rows.find((r) => r.id === "growth-used")).toMatchObject({ value: 0.05, note: "Historical growth limited to the model's range (−5.00% to 5.00%)." });
    expect(gridCentre(gridOptions(grid()), clamped)?.growth).toBe(0.05);
  });
  it("holds unavailable results and never recovers one from projection JSON", () => {
    for (const run of [null, baselineRun({ state: "held" }), baselineRun({ status: null }), baselineRun({ status: "not_applicable" }), baselineRun({ result: null })]) {
      expect(baselineValue(run)).toBeNull();
      expect(baselineChoice(run)).toBeNull();
    }
    const projected = (per_share: string) => ({ ...baselineRun().inputs, projection: { per_share } });
    expect(baselineValue(baselineRun({ result: 0, inputs: projected("0.0049") }))).toBe(0);
    expect(baselineValue(baselineRun({ result: -12.34, inputs: projected("-12.3449") }))).toBe(-12.34);
    expect(baselineChoice(baselineRun({ inputs: null }))).toBeNull();
  });
});

describe("imfContext", () => {
  const rows = [
    forecast(IMF_GDP, "2026-04-14", "2027", 6.1), forecast(IMF_GDP, "2026-10-13", "2026", 6.3), forecast(IMF_GDP, "2026-10-13", "2027", 6.5),
    forecast(IMF_GDP, "2026-10-13", "2028", 6.4), forecast(IMF_CPI, "2026-10-13", "2027", 4.1), forecast(IMF_CPI, "2026-10-13", "2028", null),
    ...["2029", "2030", "2031", "2032"].map((y) => forecast(IMF_GDP, "2026-10-13", y, 6)),
  ];
  it("shows the newest edition's next five years side by side, as published", () => {
    const ctx = imfContext(rows, "2026-10-31")!;
    expect(ctx.vintage).toBe("2026-10-13");
    expect(ctx.years.map((y) => y.year)).toEqual(["2026", "2027", "2028", "2029", "2030"]);
    expect(ctx.years[1]).toEqual({ year: "2027", gdp: 6.5, cpi: 4.1 });
    expect(ctx.years[2]).toEqual({ year: "2028", gdp: 6.4, cpi: null });
  });
  it("has none without forecasts", () => {
    expect(imfContext([], "2026-10-31")).toBeNull();
  });
});

describe("visitorText (Review 05, finding 3): stored sources in visitor words", () => {
  const INTERNAL = /\b(equity|us|policy|core|ops|site|ai|semantic|api)\.[a-z_]+\b/;
  // Every string py/src/ft/equity/assemble.py and us_inputs.py store today, India and US.
  const STORED: [string, string][] = [
    ["the latest close (Source: NSE; equity.metrics)", "the latest close (Source: NSE)"],
    ["market capitalisation at the latest close (Source: NSE; equity.metrics)", "market capitalisation at the latest close (Source: NSE)"],
    ["the latest close (Source: Nasdaq; equity.metrics)", "the latest close (Source: Nasdaq)"],
    ["bottom-up beta: Damodaran's India industry beta relevered at market D/E (equity.beta)", "bottom-up beta: Damodaran's India industry beta relevered at market D/E"],
    ["bottom-up beta: Damodaran's US industry beta relevered at market D/E (equity.beta)", "bottom-up beta: Damodaran's US industry beta relevered at market D/E"],
    ["the industry's levered beta: Damodaran's India industry beta, not relevered (equity.beta)", "the industry's levered beta: Damodaran's India industry beta, not relevered"],
    ["the industry's levered beta: Damodaran's US industry beta, not relevered (equity.beta)", "the industry's levered beta: Damodaran's US industry beta, not relevered"],
    ["price-to-book: market capitalisation ÷ equity to owners at the latest balance sheet (Source: NSE; equity.metrics)", "price-to-book: market capitalisation ÷ equity to owners at the latest balance sheet (Source: NSE)"],
    ["India 10-year government bond yield (FRED, OECD, monthly) less India's sovereign default spread (Aswath Damodaran, NYU Stern, ctryprem)", "India 10-year government bond yield (FRED, OECD, monthly) less India's sovereign default spread (Aswath Damodaran, NYU Stern, country risk premiums)"],
    ["Implied equity risk premium of a mature market plus India's country risk premium (Aswath Damodaran, NYU Stern: ERPbymonth, ctryprem)", "Implied equity risk premium of a mature market plus India's country risk premium (Aswath Damodaran, NYU Stern: implied equity risk premium by month; country risk premiums)"],
    ["Implied equity risk premium of a mature market, with no country risk premium (Aswath Damodaran, NYU Stern: ERPbymonth)", "Implied equity risk premium of a mature market, with no country risk premium (Aswath Damodaran, NYU Stern: implied equity risk premium by month)"],
    ["shares outstanding today: the latest stored count less share actions since (equity.metrics)", "shares outstanding today: the latest stored count less share actions since"],
    ["revenue growth a year over the last three financial years (equity.metrics)", "revenue growth a year over the last three financial years"],
    ["revenue growth a year over the last five financial years (equity.metrics)", "revenue growth a year over the last five financial years"],
  ];
  it("removes every task name and names Damodaran's two files in words, and nothing else", () => {
    for (const [stored, shown] of STORED) {
      const out = visitorText(stored);
      expect(out).toBe(shown);
      expect(out).not.toMatch(INTERNAL);
      expect(out).not.toMatch(/ERPbymonth|ctryprem/);
    }
  });
  it("leaves a string with no internal name unchanged, and keeps null", () => {
    for (const s of ["Derived by the model from the filings", "India 10-year government bond yield (FRED, OECD, monthly)", "Implied equity risk premium of a mature market"]) expect(visitorText(s)).toBe(s);
    expect(visitorText(null)).toBeNull();
  });
  it("cleans the source, held and note text of every row the table shows", () => {
    const dirty = run("reverse_dcf", {
      inputs: { ...OPERATING_INPUTS, price: { value: "3456.7", unit: "money", as_of: "2026-10-30", source: "the latest close (Source: NSE; equity.metrics)", held: null, detail: {} } },
    });
    for (const r of assumptionRows(dirty)) {
      for (const t of [r.source, r.held, r.note]) expect(t ?? "").not.toMatch(INTERNAL);
    }
    expect(assumptionRows(dirty).find((r) => r.id === "price")?.source).toBe("the latest close (Source: NSE)");
  });
});

it("does not date composite costs of capital to a single risk-free observation or book date", () => {
  for (const run of [baselineRun(), lenderRun()]) {
    const rows = assumptionRows(run);
    expect(rows.find((r) => r.id === "ke")?.asOf).toBeNull();
    if (run.kind === "dcf_default") expect(rows.find((r) => r.id === "wacc")?.asOf).toBeNull();
  }
});
it("names US baseline cash according to the engine's cash-only definition", () => {
  const def = baselineRun();
  const inputs = { ...OPERATING_INPUTS, ...def.inputs, company: { ...OPERATING_INPUTS.company, cash_and_investments: { value: "12345", unit: "money", source: "SEC EDGAR", as_of: "2026-09-30" } } };
  expect(assumptionRows(baselineRun({ market: "US", currency: "USD", inputs }), "US").find((r) => r.id === "cash")?.label).toBe("Cash and cash equivalents (excludes marketable securities)");
});
