import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CompanyView } from "@/components/company/CompanyView";
import { TooltipProvider } from "@/components/ui/tooltip";
import { assumptionRows, baselineValue, valuationDependenciesShown } from "@/lib/equity/valuation";
import type { CompanyValuationRow, ValuationScenarioRow } from "@/lib/queries/api";
import { page } from "@/tests/company-rows";
import { baselineRun, cell, lenderRun, POLICIES, run } from "@/tests/valuation-rows";
import engine from "@/tests/fixtures/fq01-engine-evidence.json";

// The Python test re-generates these inputs using default_run, reverse_dcf and scenario_grid.
const baseline = baselineRun(engine.baseline);
const reverse = run("reverse_dcf", engine.reverse);
const gridCell = cell(engine.cell.growth, engine.cell.ebit_margin, engine.cell.wacc, engine.cell.value_per_share, {
  terminal_growth_assumption: engine.baseline.inputs.market.risk_free,
  scenario_axes: engine.axes,
});
const codClosed = POLICIES.filter((p) => p.field_key !== "equity.cost_of_debt");
const render = (runs: CompanyValuationRow[], scenarios: ValuationScenarioRow[] = [], policies = POLICIES) => renderToStaticMarkup(
  <TooltipProvider><CompanyView data={page({ tab: "valuation", overview: null, valuation: { runs, scenarios, policies, imf: [], series: [] } })} basis="consolidated" freshness={null}/></TooltipProvider>,
);

describe("FQ-01 engine-generated publication evidence", () => {
  it("publishes the valid baseline and independent grid control", () => {
    expect(baselineValue(baseline)).toBe(176.9);
    expect(render([baseline], [gridCell])).toContain("176.90");
    expect(render([], [gridCell])).toContain("Model-implied value under selected assumptions");
    const missing = baselineRun({ status: "not_applicable", state: "not_applicable", result: null, inputs: engine.missing_cagr, reason: "Missing historical growth." });
    expect(render([missing], [gridCell])).toContain("Model-implied value under selected assumptions");
  });

  it.each([
    ["margin", { drivers: { ...engine.baseline.inputs.drivers, margin: "0.99" } }],
    ["effective tax", { drivers: { ...engine.baseline.inputs.drivers, tax_effective: "0.99" } }],
    ["sales to capital", { drivers: { ...engine.baseline.inputs.drivers, sales_to_capital: "99" } }],
    ["missing cost of equity", { capital: { ...engine.baseline.inputs.capital, cost_of_equity: null } }],
    ["overflowing finite JSON number", { capital: { ...engine.baseline.inputs.capital, weight_equity: 1e308 } }],
    ["contradictory weights", { capital: { ...engine.baseline.inputs.capital, weight_debt: "0.5" } }],
    ["both WACC copies", { drivers: { ...engine.baseline.inputs.drivers, wacc: "0.50" }, capital: { ...engine.baseline.inputs.capital, wacc: "0.50" } }],
    ["incorrect growth clamp attribution", { growth: { ...engine.baseline.inputs.growth, clamped: true } }],
    ["missing settings", { settings: undefined }],
    ["invalid grid setting", { settings: { ...engine.baseline.inputs.settings, grid_growth: ["-2", "0.10"] } }],
  ])("holds a solved baseline with %s without formatting the corrupt assumption", (_label, change) => {
    const bad = baselineRun({ ...engine.baseline, inputs: { ...engine.baseline.inputs, ...change } });
    expect(baselineValue(bad)).toBeNull();
    const html = render([bad], [gridCell]);
    expect(html).toContain("Stored baseline evidence is unavailable or inconsistent");
    expect(html).not.toContain("176.90");
    expect(html).not.toContain("99.00%");
  });

  it.each([
    { growth: -2 }, { growth: 0.123 }, { ebit_margin: 0.99 }, { wacc: 0.99 }, { scenario_axes: null },
  ])("holds independent malformed cells (%j)", (change) => {
    const bad = { ...gridCell, ...change, value_per_share: 777.77 };
    expect(render([], [bad])).not.toContain("777.77");
  });

  it("cannot round a zero-WACC grid step into a positive published value", () => {
    const bad = { ...gridCell, wacc: 1e-16, scenario_axes: { ...engine.axes, wacc: [0] }, value_per_share: 777.77,
      terminal_growth_assumption: { ...gridCell.terminal_growth_assumption, value: "-0.01" } };
    expect(render([], [bad])).not.toContain("777.77");
  });

  it("withholds a forged axis list that contradicts a revision-linked parent", () => {
    const bad = { ...gridCell, growth: 0.123, scenario_axes: { ...engine.axes, growth: [0.123] }, value_per_share: 777.77 };
    const html = render([baseline], [bad]);
    expect(html).toContain("inconsistent stored revision or valuation evidence");
    expect(html).not.toContain("777.77");
  });

  it("permits a genuine zero-debt reverse run with the debt-cost policy closed", () => {
    expect(valuationDependenciesShown(reverse, codClosed)).toBe(true);
    expect(render([reverse], [], codClosed)).toContain("Implied revenue growth a year");
  });

  it.each([
    ["foreign market and currency", { company: { ...engine.reverse.inputs.company, market: "US", currency: "USD" }, market: { ...engine.reverse.inputs.market, market: "US", currency: "USD" } }],
    ["foreign company", { company: { ...engine.reverse.inputs.company, key: "another-company" } }],
    ["wrong family", { company: { ...engine.reverse.inputs.company, family: "lender" } }],
    ["missing capital", { capital: undefined }],
    ["missing weight", { capital: { ...engine.reverse.inputs.capital, weight_debt: null } }],
    ["contradictory weight", { capital: { ...engine.reverse.inputs.capital, weight_debt: "0.1" } }],
    ["contradictory debt", { drivers: { ...engine.reverse.inputs.drivers, debt: "1" } }],
  ])("holds the debt-cost exception with %s", (_label, change) => {
    const bad = { ...reverse, inputs: { ...engine.reverse.inputs, ...change } };
    expect(valuationDependenciesShown(bad, codClosed)).toBe(false);
    expect(render([bad], [], codClosed)).not.toContain("Implied revenue growth a year");
  });

  it("holds the debt-cost exception for unsupported reverse model versions", () => {
    expect(render([{ ...reverse, model_version: "dcf-2" }], [], codClosed)).not.toContain("Implied revenue growth a year");
  });

  it("safely omits malformed paired weights and overflowing fractions on the reverse and lender assumption paths", () => {
    const bad = { ...reverse, inputs: { ...engine.reverse.inputs, capital: { ...engine.reverse.inputs.capital, weight_equity: 1e308, cost_of_equity: 1e308 } } };
    const rows = assumptionRows(bad);
    expect(rows.find((r) => r.id === "weights")).toBeUndefined();
    expect(rows.find((r) => r.id === "ke")).toBeUndefined();
    expect(render([bad])).not.toContain("Weights, equity and debt");
    const lender = lenderRun({ inputs: { model: { cost_of_equity: 1e308, terminal_growth: 1e308 } } });
    expect(assumptionRows(lender)).toEqual([]);
  });
});
