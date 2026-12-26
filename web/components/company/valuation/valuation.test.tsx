// The Valuation tab rendered to HTML as the server sends it (2A-20): the lead panel for each status, the assumptions
// table with each input's date and source, the scenario read from the stored cell (no arithmetic, no price beside it),
// the gating (hidden until 2A-26), the IMF context and the banned-words scan (Spec 02A §5.9). Test rows, not real figures.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CompanyView } from "@/components/company/CompanyView";
import { ScenarioControls } from "@/components/company/valuation/ScenarioControls";
import { TooltipProvider } from "@/components/ui/tooltip";
import { gridOptions, IMF_CPI, IMF_GDP } from "@/lib/equity/valuation";
import { FEEDS } from "@/lib/feeds";
import type { TaskFreshnessRow } from "@/lib/queries/api";
import type { ValuationData } from "@/lib/queries/company";
import { bannedWordsIn } from "@/tests/banned-words";
import { company, page } from "@/tests/company-rows";
import { OPERATING_INPUTS, POLICIES, baselineRun, cell, forecast, grid, lenderRun, run } from "@/tests/valuation-rows";

const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
const valuation = (over: Partial<ValuationData> = {}): ValuationData => ({
  runs: [run("reverse_dcf"), baselineRun()],
  scenarios: grid(), policies: POLICIES, imf: [forecast(IMF_GDP, "2026-10-13", "2027", 6.5), forecast(IMF_CPI, "2026-10-13", "2027", 4.1)],
  series: [{ key: IMF_GDP, name: "GDP", market: "IN", attribution: "Source: IMF, World Economic Outlook" }, { key: "fred.INDIRLTLT01STM", name: "India 10-year", market: "IN", attribution: "Source: OECD, via FRED" }], ...over,
});
const html = (v: ValuationData | null, over: Parameters<typeof page>[0] = {}) =>
  renderToStaticMarkup(
    <TooltipProvider>
      <CompanyView data={page({ tab: "valuation", overview: null, valuation: v, ...over })} basis="consolidated" freshness={null} />
    </TooltipProvider>,
  );

const taskRows = (failed: string[] = []): TaskFreshnessRow[] =>
  [...new Set([...FEEDS.company, ...FEEDS.valuation])].map((task_key) => ({
    task_key, last_checked_at: "2026-11-08T10:48:00Z", last_success_at: "2026-11-08T10:48:00Z", status: failed.includes(task_key) ? "failed" : "ok",
  }));
const htmlFresh = (rows: TaskFreshnessRow[]) =>
  renderToStaticMarkup(
    <TooltipProvider>
      <CompanyView data={page({ tab: "valuation", overview: null, valuation: valuation() })} basis="consolidated" freshness={rows} />
    </TooltipProvider>,
  );

describe("the Valuation tab", () => {
  // #355: the tab's figures are the stored runs, so a failed equity.valuation run must show "Update delayed" (the run's own as_of stays as the date).
  it("says Update delayed while equity.valuation's last run failed, and not when every task is ok", () => {
    expect(text(htmlFresh(taskRows(["equity.valuation"])))).toContain("Update delayed");
    expect(text(htmlFresh(taskRows()))).not.toContain("Update delayed");
  });

  it("is a tab in the URL, marked current", () => {
    const out = html(valuation());
    expect(out).toContain('href="/companies/tcs/valuation"');
    expect(text(out)).toContain("What growth does today's price imply?");
  });

  describe("the lead panel", () => {
    it("shows the implied growth, the delivered growth, the stored gap and the years, labelled model-implied", () => {
      const t = text(html(valuation()));
      expect(t).toContain("Implied revenue growth a year, years 1 to 5 12.1% model-implied");
      expect(t).toContain("Delivered revenue growth, 5-year CAGR 9.1%");
      expect(t).toContain("Gap, implied less delivered +3.0 pts a year");
      expect(t).toContain("Years of history 5");
      expect(t).toContain("It describes what the price implies, not what will happen.");
    });
    it("reads a lender through its implied return on equity", () => {
      const def = run("dcf_default", { valuation_family: "lender", status: "not_applicable", state: "not_applicable", result: null, inputs: null, reason: "A lender's debt is its raw material, so an operating-cash-flow model doesn't apply." });
      const t = text(html(valuation({ runs: [lenderRun(), def], scenarios: [] }), { company: company({ valuation_family: "lender" }) }));
      expect(t).toContain("What return on equity does the price imply?");
      expect(t).toContain("Implied return on equity 15.3% model-implied");
      expect(t).toContain("Delivered return on equity, average 14.1%");
      expect(t).toContain("Years of history 3");
      expect(t).toContain("A lender's debt is its raw material, so an operating-cash-flow model doesn't apply.");
    });
    it("tells a no-solution and a not-applicable run in the stored sentence, with no figures", () => {
      const none = text(html(valuation({ runs: [run("reverse_dcf", { status: "no_solution", state: "held", result: null, reason: "At its 3-year return on capital of 9%, below its cost of capital of 10%, faster growth lowers the model's value, so no growth rate matches the price." })] })));
      expect(none).toContain("faster growth lowers the model's value, so no growth rate matches the price.");
      expect(none).not.toContain("Implied revenue growth");
      const na = text(html(valuation({ runs: [run("reverse_dcf", { valuation_family: "insurer", status: "not_applicable", state: "not_applicable", result: null, delivered: null, reason: "Book value doesn't capture an insurer's value; embedded value is v2." })] }), { company: company({ valuation_family: "insurer" }) }));
      expect(na).toContain("Book value doesn't capture an insurer's value; embedded value is v2.");
    });
    it("shows a held delivered figure as Held with its reason", () => {
      const t = text(html(valuation({ runs: [run("reverse_dcf", { delivered: null, delivered_reason: "A merger falls inside the window.", inputs: { ...run("reverse_dcf").inputs, gap: undefined, delivered: { value: null, unit: "fraction", as_of: null, source: "s", held: "A merger falls inside the window." } } })] })));
      expect(t).toContain("Delivered revenue growth, 5-year CAGR Held A merger falls inside the window.");
      expect(t).toContain("Gap, implied less delivered —");
    });
    it("says so when no run is published", () => {
      expect(text(html(valuation({ runs: [] })))).toContain("No valuation has been published for this company yet.");
    });
  });

  describe("gating", () => {
    it("holds every model-implied part back while the policies hide them, or have no row", () => {
      for (const policies of [[], POLICIES.map((p) => ({ ...p, status: "hidden" as const }))]) {
        const t = text(html(valuation({ policies })));
        expect(t).toContain("Model-implied figures are held back until their checks pass.");
        expect(t).not.toContain("Implied revenue growth a year");
        expect(t).not.toContain("Latest close");
        expect(t).not.toContain("Model-implied baseline value");
        expect(t).not.toContain("Model-implied value under selected assumptions");
      }
    });
  });

  describe("stored DCF baseline", () => {
    it("shows the exact stored result and inputs separately from the off-step starting scenario", () => {
      const markup = html(valuation());
      const baseline = text(markup.slice(markup.indexOf('aria-labelledby="panel-baseline"'), markup.indexOf('aria-labelledby="panel-scenario"')));
      const scenario = text(markup.slice(markup.indexOf('aria-labelledby="panel-scenario"')));
      expect(baseline).toContain("Model-implied baseline value ₹1,345.67 per share");
      expect(baseline).toContain("Baseline price date 30 Oct 2026");
      expect(baseline).toContain("Historical revenue growth, 3-year CAGR 8.12%");
      expect(baseline).toContain("Revenue growth a year, years 1 to 5 8.12%");
      expect(baseline).toContain("EBIT margin, last three financial years 24.12%");
      expect(baseline).toContain("Cost of capital (WACC) 11.67%");
      expect(baseline).toContain("Terminal growth 5.31%");
      expect(baseline).toContain("Revenue growth moves to this rate in years 6 to 10. In perpetuity, return on capital equals WACC.");
      expect(scenario).toContain("Starting grid steps are closest to the stored baseline assumptions.");
      expect(scenario).toContain("One or more initial steps differ from the baseline.");
      expect(scenario).toContain("Revenue growth a year, years 1 to 5 7.50%");
      expect(scenario).toContain("EBIT margin 24.12%");
      expect(scenario).toContain("Cost of capital (WACC) 11.67%");
      expect(scenario).toContain("Model-implied value under selected assumptions ₹1,111.00 per share");
      expect(scenario).not.toMatch(/\(default\)|\(3-year level\)|\(model's own\)/);
      expect(scenario).not.toContain("₹1,345.67");
      expect(baseline).not.toContain("₹1,111.00");
    });
    it("identifies starting steps that exactly match the baseline inputs", () => {
      const def = baselineRun();
      const t = text(html(valuation({ runs: [run("reverse_dcf"), baselineRun({ result: 1111, inputs: { ...def.inputs, growth: { used: "0.075", revenue_cagr_3y: "0.0812", clamped: true }, settings: { ...OPERATING_INPUTS.settings, growth_clamp: ["-0.05", "0.075"] }, projection: { per_share: "1111.0012" } } })] })));
      expect(t).toContain("The initial steps match the baseline inputs.");
      expect(t).not.toContain("One or more initial steps differ from the baseline.");
    });
    it("gates the baseline and grid independently of the reverse DCF", () => {
      for (const status of ["hidden", "missing"]) {
        const policies = POLICIES.filter((p) => p.field_key !== "equity.dcf_scenario");
        if (status === "hidden") policies.push({ field_key: "equity.dcf_scenario", status: "hidden", label: null });
        const t = text(html(valuation({ policies })));
        expect(t).toContain("Implied revenue growth a year");
        expect(t).toContain("Model-implied figures are held back until their checks pass.");
        expect(t).not.toContain("₹1,345.67");
        expect(t).not.toContain("₹1,111.00");
        expect(t).not.toContain("8.12%");
      }
      const t = text(html(valuation({ policies: POLICIES.filter((p) => ["equity.dcf_scenario", "equity.beta", "equity.cost_of_debt"].includes(p.field_key)) })));
      expect(t).toContain("₹1,345.67");
      expect(t).toContain("₹1,111.00");
      expect(t).not.toContain("Implied revenue growth a year");
    });
    it("keeps the solved baseline visible when a grid is absent", () => {
      const t = text(html(valuation({ scenarios: [] })));
      expect(t).toContain("₹1,345.67 per share");
      expect(t).toContain("No scenario grid is stored for this company yet.");
    });
    it("does not substitute a scenario when the baseline is missing", () => {
      const t = text(html(valuation({ runs: [run("reverse_dcf")] })));
      expect(t).toContain("No baseline DCF value has been published for this company yet.");
      expect(t).not.toContain("Model-implied baseline value");
      expect(t).toContain("₹1,111.00 per share");
      expect(t).toContain("Starting grid steps are the middle available steps.");
    });
    it("withholds a solved historical result without its assumptions", () => {
      const t = text(html(valuation({ runs: [run("reverse_dcf"), baselineRun({ inputs: null })] })));
      expect(t).not.toContain("₹1,345.67 per share");
      expect(t).toContain("Stored baseline evidence is unavailable or inconsistent.");
      expect(t).not.toContain("₹1,111.00");
      expect(t).toContain("inconsistent stored revision or valuation evidence");
    });
    it("permits stored scenarios when a missing historical growth input prevents a baseline", () => {
      const t = text(html(valuation({ runs: [run("reverse_dcf"), baselineRun({ status: "not_applicable", state: "not_applicable", result: null, reason: "Three years of revenue history are unavailable." })] })));
      expect(t).toContain("Three years of revenue history are unavailable.");
      expect(t).not.toContain("₹1,345.67");
      expect(t).toContain("Starting grid steps are the middle available steps.");
      expect(t).toContain("₹1,111.00 per share");
    });
    it("holds both values when the baseline or the entire grid is held", () => {
      for (const v of [valuation({ runs: [run("reverse_dcf"), baselineRun({ state: "held", reason: "Held for checks." })] }), valuation({ scenarios: grid().map((c) => ({ ...c, state: "held", value_per_share: null })) })]) {
        const t = text(html(v));
        expect(t).not.toContain("₹1,345.67");
        expect(t).not.toContain("₹1,111.00");
        expect(t).not.toContain("8.12%");
        expect(t).toContain("Model-implied figures are held back until their checks pass.");
      }
    });
    it("keeps separate stored dates and avoids using baseline hints for a differently dated grid", () => {
      const t = text(html(valuation({ runs: [run("reverse_dcf"), baselineRun({ as_of: "2026-11-06" })] })));
      expect(t).toContain("Baseline price date 6 Nov 2026");
      expect(t).toContain("Grid price date 30 Oct 2026");
      expect(t).toContain("The baseline and scenario grid have different stored dates.");
      expect(t).toContain("Starting grid steps are the middle available steps.");
      expect(t).not.toContain("Starting grid steps are closest");
    });
    it("does not combine cells from different run dates", () => {
      const scenarios = grid().map((c, i) => i === 0 ? { ...c, as_of: "2026-11-06" } : c);
      const t = text(html(valuation({ scenarios })));
      expect(t).toContain("The scenario grid contains different run dates. Update delayed.");
      expect(t).toContain("₹1,345.67 per share");
      expect(t).not.toContain("Model-implied value under selected assumptions");
    });
    it("keeps the last good baseline and grid visible when updates are delayed", () => {
      const t = text(htmlFresh(taskRows(["equity.valuation"])));
      expect(t).toContain("₹1,345.67 per share");
      expect(t).toContain("₹1,111.00 per share");
      expect(t).toContain("Baseline price date 30 Oct 2026");
      expect(t).toContain("Update delayed");
    });
  });

  describe("the assumptions table", () => {
    const t = text(html(valuation()));
    it("shows each input with its value, date and source", () => {
      expect(t).toContain("Latest close ₹3,456.70 30 Oct 2026 closing price on NSE");
      expect(t).toContain("Revenue, last four quarters ₹2,50,000 cr 30 Jun 2026");
      expect(t).toContain("Risk-free rate 5.31% 01 Sep 2026");
      expect(t).toContain("India 10-year government bond yield (FRED, OECD, monthly)");
      expect(t).toContain("10-year government yield 7.06% less the default spread 1.75%");
      expect(t).toContain("Equity risk premium 7.21% 01 Oct 2026");
      expect(t).toContain("Beta, bottom-up 0.90");
      expect(t).toContain("Industry: Software (System and Application)");
      expect(t).toContain("Cost of debt, before tax 7.06%");
      expect(t).toContain("Bounded up to the gross 10-year yield");
      expect(t).toContain("98.0% equity, 2.0% debt");
      expect(t).toContain("Cost of capital (WACC) 11.67%");
      expect(t).toContain("Terminal growth 5.31%");
      expect(t).toContain("Shares outstanding today 3,60,00,00,000");
      expect(t).toContain("borrowings exclude lease liabilities (not in results filings)");
    });
    it("marks the derived figures", () => {
      expect(t).toContain("derived Derived by the model from the filings");
    });
    it("carries the source lines for NSE, Damodaran and FRED", () => {
      expect(t).toContain("Source: NSE · Source: Aswath Damodaran, NYU Stern · Source: OECD, via FRED");
    });
  });

  describe("the IMF context", () => {
    it("shows the stored forecasts side by side with the edition named, and the series' own source line", () => {
      const t = text(html(valuation()));
      expect(t).toContain("World Economic Outlook, released 13 Oct 2026");
      expect(t).toContain("2027 6.5 4.1");
      expect(t).toContain("Source: IMF, World Economic Outlook");
    });
    it("says so when the forecasts can't be read, and the rest of the tab stands", () => {
      const t = text(html(valuation({ imf: null, series: null })));
      expect(t).toContain("The IMF's forecasts for India aren't published here yet.");
      expect(t).toContain("Implied revenue growth");
    });
  });

  describe("set your own scenario", () => {
    const options = gridOptions(grid());
    const centre = { growth: 0.075, margin: 0.2412, wacc: 0.11668682784 };
    const scenario = (initial = centre, rows = grid()) => text(renderToStaticMarkup(<ScenarioControls rows={rows} options={options} initial={initial} currency="INR" />));
    it("shows the stored cell's value under the required label, exactly as stored", () => {
      const t = scenario();
      expect(t).toContain("Model-implied value under selected assumptions");
      expect(t).toContain("₹1,111.00 per share");
      expect(scenario({ growth: 0.1, margin: 0.2112, wacc: 0.10668682784 })).toContain("₹1,200.00 per share");
    });
    it("shows the scenario label once when the stored label repeats it", () => {
      const label = "Model-implied value under selected assumptions";
      const t = scenario(centre, grid().map((c) => ({ ...c, label })));
      expect(t.split(label).length - 1).toBe(1);
    });
    it("never shows the price, a comparison or an upside", () => {
      const t = scenario();
      expect(t).not.toContain("3,456.70");
      expect(bannedWordsIn(t)).toEqual([]);
      expect(t).not.toMatch(/%\s*(above|below)|versus|vs\./i);
    });
    it("drops the value's own side padding so it shares the controls' left edge (#483)", () => {
      const out = renderToStaticMarkup(<ScenarioControls rows={grid()} options={options} initial={centre} currency="INR" />);
      expect(out).toMatch(/class="[^"]*\bp-3\b[^"]*\bpx-0\b[^"]*"[^>]*><div class="text-meta text-ink-2">Model-implied value/);
    });
    it("gives the value no colour", () => {
      const out = renderToStaticMarkup(<ScenarioControls rows={grid()} options={options} initial={centre} currency="INR" />);
      expect(out).not.toMatch(/text-(up|down)\b/);
    });
    it("shows a null cell's stored reason, and says so for a combination the grid skipped", () => {
      const rows = [...grid().filter((r) => !(r.growth === 0.075 && r.ebit_margin === 0.2412 && r.wacc === 0.11668682784)), cell(0.075, 0.2412, 0.11668682784, null, { reason: "The cost of capital isn't above the terminal growth rate, so the model has no terminal value." })];
      expect(scenario(centre, rows)).toContain("The cost of capital isn't above the terminal growth rate");
      expect(scenario(centre, grid().filter((r) => r.growth !== 0.075))).toContain("The stored grid has no value for this combination.");
    });
    it("does not show a per-share value for a held cell", () => {
      const rows = grid().map((c) => c.value_per_share === 1111 ? { ...c, state: "held" as const, reason: "Held for checks." } : c);
      const t = scenario(centre, rows);
      expect(t).toContain("Held for checks.");
      expect(t).not.toContain("₹1,111.00");
    });
    it("names its three controls and starts from the grid's centre in the tab", () => {
      const t = text(html(valuation()));
      for (const label of ["Revenue growth a year, years 1 to 5", "EBIT margin", "Cost of capital (WACC)"]) expect(t).toContain(label);
      expect(t).toContain("₹1,111.00 per share");
    });
    it("says why there is no grid for a company the model doesn't run on", () => {
      const t = text(html(valuation({ scenarios: [], runs: [run("reverse_dcf"), run("dcf_default", { status: "not_applicable", state: "not_applicable", reason: "EBIT over the last four quarters is zero or negative.", result: null, inputs: null })] })));
      expect(t).toContain("EBIT over the last four quarters is zero or negative.");
    });
  });

  it("shows the Source column in visitor words: no task name or Damodaran file key reaches the page (Review 05, finding 3)", () => {
    const dirty = (src: string) => ({ value: "3456.7", unit: "money", as_of: "2026-10-30", source: src, held: null, detail: {} });
    const inputs = { ...OPERATING_INPUTS, price: dirty("the latest close (Source: NSE; equity.metrics)"), market: { ...(OPERATING_INPUTS as { market: object }).market, erp: dirty("Implied premium (Aswath Damodaran, NYU Stern: ERPbymonth, ctryprem)") } };
    const out = text(html(valuation({ runs: [run("reverse_dcf", { inputs })] })));
    expect(out).toContain("the latest close (Source: NSE)");
    expect(out).toContain("NYU Stern: implied equity risk premium by month; country risk premiums)");
    expect(out).not.toMatch(/\b(equity|us|policy|core|ops|site|ai|semantic|api)\.[a-z_]+\b/);
    expect(out).not.toMatch(/ERPbymonth|ctryprem/);
  });
  it("finds no banned word in the site's own text, for either kind of company", () => {
    expect(bannedWordsIn(text(html(valuation())))).toEqual([]);
    expect(bannedWordsIn(text(html(valuation({ runs: [lenderRun()] }), { company: company({ valuation_family: "lender" }) })))).toEqual([]);
  });
});

// FQ-01 independent review regressions: API-shaped rows may predate a policy/family change or come from different revisions.
describe("FQ-01 publication and revision regressions", () => {
  const scenarioText = (v: ValuationData) => {
    const markup = html(v);
    return text(markup.slice(markup.indexOf('aria-labelledby="panel-scenario"')));
  };
  it("does not disclose independently hidden or missing beta and cost-of-debt assumptions", () => {
    const absent = POLICIES.filter((p) => p.field_key !== "equity.beta" && p.field_key !== "equity.cost_of_debt");
    for (const policies of [absent, [...absent, { field_key: "equity.beta", status: "hidden" as const, label: null }, { field_key: "equity.cost_of_debt", status: "hidden" as const, label: null }]]) {
      const t = text(html(valuation({ policies })));
      expect(t).not.toContain("Beta, bottom-up 0.90");
      expect(t).not.toContain("Industry: Software (System and Application)");
      expect(t).not.toContain("Cost of debt, before tax 7.06%");
      expect(t).not.toContain("Bounded up to the gross 10-year yield");
    }
  });
  it.each(["lender", "insurer", "mixed", null])("does not publish stale operating DCFs for current family %s", (family) => {
    const t = text(html(valuation(), { company: company({ valuation_family: family }) }));
    expect(t).not.toContain("₹1,345.67");
    expect(t).not.toContain("₹1,111.00");
    expect(t).toContain("Operating DCF is not applicable");
  });
  it("never links independently fetched same-date revisions just because the three visible inputs match", () => {
    const def = baselineRun();
    const v = valuation({ runs: [baselineRun({ revision_key: "fixture-dcf-revision-b", inputs: { ...def.inputs, growth: { used: "0.075", revenue_cagr_3y: "0.0812", clamped: true }, settings: { ...OPERATING_INPUTS.settings, growth_clamp: ["-0.05", "0.075"] } } })] });
    // Same price date and exactly the same grid coordinates, but the stored value is different.
    expect(scenarioText(v)).not.toContain("The initial steps match the baseline inputs.");
    expect(scenarioText(v)).toContain("cannot verify");
  });
  it("identifies terminal growth as unavailable for an unlinked grid instead of implying baseline assumptions apply", () => {
    const t = scenarioText(valuation({ runs: [baselineRun({ as_of: "2026-11-06", revision_key: "fixture-dcf-revision-b" })], scenarios: grid().map((r) => ({ ...r, terminal_growth_assumption: null })) }));
    expect(t).toContain("Terminal growth assumption is unavailable");
    expect(t).not.toContain("5.31%");
  });
});

describe("FQ-01 revision-linked grid evidence", () => {
  const section = (v: ValuationData, over: Parameters<typeof page>[0] = {}) => {
    const markup = html(v, over);
    return text(markup.slice(markup.indexOf('aria-labelledby="panel-scenario"')));
  };
  it("shows the grid's own rate and source with no baseline or an unrelated baseline", () => {
    const scenarios = grid().map((r) => ({ ...r, terminal_growth_assumption: { value: "0.0442", unit: "fraction", as_of: "2026-09-15", source: "Stored grid rate" } }));
    for (const runs of [[], [baselineRun({ status: "not_applicable", state: "not_applicable", result: null, revision_key: "fixture-unrelated" })], [baselineRun({ as_of: "2026-11-06", revision_key: "fixture-newer" })]]) {
      const t = section(valuation({ runs, scenarios }));
      expect(t).toContain("Terminal growth: 4.42% (set equal to the risk-free rate; Stored grid rate, as of 15 Sep 2026)");
      expect(t).not.toContain("5.31%");
      expect(t).toContain("₹1,111.00 per share");
    }
  });
  it("never uses baseline hints for a legacy grid without revision metadata, even with matching dates", () => {
    const t = section(valuation({ scenarios: grid().map((r) => ({ ...r, revision_key: null })) }));
    expect(t).toContain("cannot verify");
    expect(t).toContain("Starting grid steps are the middle available steps.");
    expect(t).toContain("Terminal growth assumption is unavailable");
  });
  it("holds mixed revisions, even on a single price date, and refuses cross-currency or cross-company grids", () => {
    for (const scenarios of [
      grid().map((r, i) => i === 0 ? { ...r, revision_key: "other" } : r),
      grid().map((r, i) => i === 0 ? { ...r, revision_key: null } : r),
      grid().map((r, i) => i === 0 ? { ...r, currency: "USD" as const } : r),
      grid().map((r, i) => i === 0 ? { ...r, slug: "other" } : r),
    ]) {
      const t = section(valuation({ scenarios }));
      expect(t).toContain("inconsistent stored revision or valuation evidence");
      expect(t).not.toContain("₹1,111.00");
    }
  });
  it("does not vouch for contradictory values at the exact baseline coordinates, even with a matching revision", () => {
    const def = baselineRun();
    const t = section(valuation({ runs: [baselineRun({ inputs: { ...def.inputs, growth: { used: "0.075", revenue_cagr_3y: "0.0812", clamped: true }, settings: { ...OPERATING_INPUTS.settings, growth_clamp: ["-0.05", "0.075"] } } })] }));
    expect(t).toContain("inconsistent stored revision or valuation evidence");
    expect(t).not.toContain("The initial steps match the baseline inputs.");
    expect(t).not.toContain("₹1,111.00");
  });
  it("holds grid values when terminal evidence is inconsistent or missing", () => {
    for (const scenarios of [grid().map((r, i) => i ? r : { ...r, terminal_growth_assumption: null }), grid().map((r, i) => i ? r : { ...r, terminal_growth_assumption: { ...OPERATING_INPUTS.market.risk_free, source: "A different source" } })]) {
      const t = section(valuation({ scenarios }));
      expect(t).toContain("Terminal growth assumption is unavailable");
      expect(t).not.toContain("5.31%");
      expect(t).not.toContain("₹1,111.00 per share");
    }
  });
  it("does not claim an exact baseline match when its cell is absent, null, or duplicated", () => {
    const def = baselineRun();
    const exact = baselineRun({ result: 1111, inputs: { ...def.inputs, growth: { used: "0.075", revenue_cagr_3y: "0.0812", clamped: true }, settings: { ...OPERATING_INPUTS.settings, growth_clamp: ["-0.05", "0.075"] }, projection: { per_share: "1111.0012" } } });
    const missing = grid().filter((r) => r.value_per_share !== 1111);
    const t = section(valuation({ runs: [exact], scenarios: missing }));
    expect(t).toContain("No verified grid value is stored at the baseline inputs.");
    expect(t).not.toContain("The initial steps match the baseline inputs.");
    for (const scenarios of [grid().map((r) => r.value_per_share === 1111 ? { ...r, state: "not_applicable" as const, value_per_share: null } : r), [...grid(), grid()[0]]]) {
      const t = section(valuation({ runs: [exact], scenarios }));
      expect(t).toContain("inconsistent stored revision or valuation evidence");
      expect(t).not.toContain("The initial steps match the baseline inputs.");
    }
  });
  it("withholds invalid terminal economics and nonfinite values without throwing", () => {
    for (const scenarios of [
      [cell(0.075, 0.2412, 0.04, 777.77)],
      [cell(0.075, 0.2412, 0.11668682784, Infinity)],
      [cell(0.075, 0.2412, 0, 777.77, { terminal_growth_assumption: { ...OPERATING_INPUTS.market.risk_free, value: "-0.01" } })],
      [cell(0.075, 0.2412, -0.005, 777.77, { terminal_growth_assumption: { ...OPERATING_INPUTS.market.risk_free, value: "-0.01" } })],
      grid().map((r) => ({ ...r, terminal_growth_assumption: { ...OPERATING_INPUTS.market.risk_free, as_of: "2026-02-30" } })),
      grid().map((r) => ({ ...r, terminal_growth_assumption: { ...OPERATING_INPUTS.market.risk_free, value: "NaN" } })),
    ]) {
      const t = section(valuation({ runs: [], scenarios }));
      expect(t).not.toContain("per share");
    }
  });
  it("refuses contradictory terminal growth in a linked snapshot", () => {
    const scenarios = grid().map((r) => ({ ...r, terminal_growth_assumption: { ...OPERATING_INPUTS.market.risk_free, value: 0.04 } }));
    const t = section(valuation({ scenarios }));
    expect(t).toContain("inconsistent stored revision or valuation evidence");
    expect(t).not.toContain("₹1,111.00");
  });
  it("does not render a baseline with contradictory stored currency", () => {
    const def = baselineRun();
    const t = text(html(valuation({ runs: [baselineRun({ inputs: { ...def.inputs, company: { ...OPERATING_INPUTS.company, market: "US", currency: "USD" } } })] })));
    expect(t).not.toContain("₹1,345.67");
  });
  it("holds unsupported models and missing or malformed required baseline source inputs", () => {
    const def = baselineRun();
    for (const bad of [baselineRun({ model_version: "dcf-2" }), baselineRun({ inputs: {
      ...def.inputs, company: { ...OPERATING_INPUTS.company, market: "IN", currency: "INR", family: "operating", ebit_ttm: undefined },
    } })]) {
      const t = text(html(valuation({ runs: [bad] })));
      expect(t).not.toContain("₹1,345.67");
    }
  });
  it("holds a baseline whose stored share count conflicts with the model driver", () => {
    const def = baselineRun();
    const t = text(html(valuation({ runs: [baselineRun({ inputs: { ...def.inputs, company: { ...OPERATING_INPUTS.company, market: "IN", currency: "INR", family: "operating", shares: { ...OPERATING_INPUTS.company.shares, value: "1" } } } })] })));
    expect(t).not.toContain("₹1,345.67");
  });
  it("holds dependent model output when beta or required debt cost is held", () => {
    for (const missing of [["equity.beta"], ["equity.cost_of_debt"], ["equity.beta", "equity.cost_of_debt"]]) {
      const t = text(html(valuation({ policies: POLICIES.filter((p) => !missing.includes(p.field_key)) })));
      expect(t).toContain("Model-implied figures are held back until their checks pass.");
      expect(t).not.toContain("₹1,345.67");
      expect(t).not.toContain("₹1,111.00");
      expect(t).not.toContain("Implied revenue growth a year");
      expect(t).not.toContain("Cost of debt, before tax 7.06%");
      expect(t).not.toContain("Beta, bottom-up 0.90");
    }
    const debtFree = baselineRun({ inputs: {
      ...baselineRun().inputs,
      company: { ...OPERATING_INPUTS.company, market: "IN", currency: "INR", family: "operating", revenue_cagr_3y: { value: "0.0812", unit: "fraction", source: "Synthetic historical growth", as_of: "2026-03-31" },
        debt: { unit: "money", value: "0", source: "Synthetic debt", as_of: "2026-10-30" } },
      capital: { ...OPERATING_INPUTS.capital, weight_debt: "0", weight_equity: "1", cost_of_debt: null, cost_of_debt_raw: null, cost_of_debt_bounded: null, wacc: "0.11799" },
      drivers: { ...OPERATING_INPUTS.drivers, debt: "0", wacc: "0.11799" },
    } });
    const codClosed = POLICIES.filter((p) => p.field_key !== "equity.cost_of_debt");
    const scenarios = grid().map((r) => {
      const wacc = r.wacc! + 0.11799 - 0.11668682784;
      return { ...r, wacc, scenario_axes: { ...r.scenario_axes, wacc: [0.10799, 0.11799, 0.12799] } };
    });
    const beta = text(html(valuation({ runs: [debtFree], policies: codClosed, scenarios })));
    expect(beta).toContain("Beta, bottom-up 0.90");
    expect(beta).toContain("Model-implied baseline value ₹1,345.67");
    expect(beta).toContain("₹1,111.00");
    expect(beta).not.toContain("Cost of debt, before tax 7.06%");
    const stale = text(html(valuation({ runs: [debtFree], policies: codClosed, scenarios: scenarios.map((r) => ({ ...r, revision_key: "other" })) })));
    expect(stale).toContain("Model-implied baseline value ₹1,345.67");
    expect(stale).not.toContain("₹1,111.00");
    const lender = (policies: typeof POLICIES) => text(html(valuation({ runs: [lenderRun()], scenarios: [], policies }), { company: company({ valuation_family: "lender" }) }));
    expect(lender(codClosed)).toContain("Implied return on equity 15.3%");
    const heldLender = lender(POLICIES.filter((p) => p.field_key !== "equity.beta"));
    expect(heldLender).not.toContain("Industry beta, as published 1.05");
    expect(heldLender).not.toContain("Cost of equity 12.86%");
    expect(heldLender).not.toContain("Implied return on equity 15.3%");
  });
  it("does not format a foreign-currency baseline as the company's own currency", () => {
    const t = text(html(valuation({ runs: [baselineRun({ currency: "USD", market: "US" })] })));
    expect(t).not.toContain("Model-implied baseline value");
    expect(t).not.toContain("₹1,345.67");
  });
});
