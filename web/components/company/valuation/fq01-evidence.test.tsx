import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CompanyView } from "@/components/company/CompanyView";
import { TooltipProvider } from "@/components/ui/tooltip";
import { assumptionRows, baselineValue, valuationDependenciesShown } from "@/lib/equity/valuation";
import type { CompanyValuationRow, ValuationScenarioRow } from "@/lib/queries/api";
import { company, page } from "@/tests/company-rows";
import { baselineRun, cell, grid, lenderRun, POLICIES, run } from "@/tests/valuation-rows";
import engine from "@/tests/fixtures/fq01-engine-evidence.json";
import missingCagrApi from "@/tests/fixtures/fq01-missing-cagr-api.json";
import debtFreeApi from "@/tests/fixtures/fq01-missing-cagr-debt-free-api.json";
import { formatPrice } from "@/lib/format";

// The Python test re-generates these inputs using default_run, reverse_dcf and scenario_grid.
const baseline = baselineRun(engine.baseline);
const reverse = run("reverse_dcf", engine.reverse);
const codClosed = POLICIES.filter((p) => p.field_key !== "equity.cost_of_debt");
const gridCell = cell(engine.cell.growth, engine.cell.ebit_margin, engine.cell.wacc, engine.cell.value_per_share, {
  terminal_growth_assumption: engine.baseline.inputs.market.risk_free,
  scenario_axes: engine.axes,
});

// Synthetic rows captured from api.company_valuation and api.valuation_scenarios
// by the independent 3a86df5 verification after running the real engine and loader.
// Only the synthetic company slug and opaque revision token are normalized for the fixtures.
describe.each([
  { name: "with debt", payload: missingCagrApi, policies: POLICIES },
  { name: "debt-free with debt-cost policy closed", payload: debtFreeApi, policies: codClosed },
])("FQ-01 persisted missing-CAGR grid ($name)", ({ payload, policies }) => {
  const { parent, cell } = payload as { parent: CompanyValuationRow; cell: ValuationScenarioRow };
  const value = formatPrice(cell.value_per_share!, "INR");
  const renderApi = (scenario: ValuationScenarioRow, runs = [parent]) => renderToStaticMarkup(
    <TooltipProvider><CompanyView data={page({ company: company({ slug: parent.slug, name: parent.name }), tab: "valuation", overview: null, valuation: { runs, scenarios: [scenario], policies, imf: [], series: [] } })} basis="consolidated" freshness={null}/></TooltipProvider>,
  );

  it("renders the stored value and terminal evidence with no solved baseline", () => {
    expect(parent.revision_key).toBe(cell.revision_key);
    expect(parent.result).toBeNull();
    const html = renderApi(cell);
    expect(html).toContain(value);
    expect(html).toContain("Terminal growth: 6.00%");
    expect(html).toContain("test, as of 30 Oct 2026");
  });

  it.each([
    { value: "0.01" },
    { as_of: "2026-10-29" },
    { source: "Contradictory source" },
    { source: "test (equity.metrics)" },
    { value: "0.01", source: "Contradictory source" },
  ])("withholds the linked grid when only terminal metadata differs (%j)", (change) => {
    const scenario = { ...cell, terminal_growth_assumption: { ...cell.terminal_growth_assumption, ...change } };
    const html = renderApi(scenario);
    expect(html).toContain("inconsistent stored revision or valuation evidence");
    expect(html).not.toContain(value);
    expect(html).not.toContain("Terminal growth:");
  });
});

it("preserves a standalone persisted grid with its own complete terminal evidence", () => {
  const { parent, cell } = missingCagrApi as { parent: CompanyValuationRow; cell: ValuationScenarioRow };
  const unrelated = { ...parent, revision_key: "unrelated-revision" };
  for (const runs of [[], [unrelated]]) {
    const html = renderToStaticMarkup(
      <TooltipProvider><CompanyView data={page({ company: company({ slug: parent.slug, name: parent.name }), tab: "valuation", overview: null, valuation: { runs, scenarios: [cell], policies: POLICIES, imf: [], series: [] } })} basis="consolidated" freshness={null}/></TooltipProvider>,
    );
    expect(html).toContain(formatPrice(cell.value_per_share!, "INR"));
    expect(html).toContain("Terminal growth: 6.00%");
  }
});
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

// FQ-01 P2 (25 Dec 2026): the engine labels the cost of debt with Decimal arithmetic. At a 0.0303 floor and a 0.06
// spread, binary floating point sums the cap to 0.09029999999999999, so a raw cost of exactly 0.0903 must still read as
// unbounded. Each case is the engine's own run (regenerated by the Python test), at the bound and one rupee either side.
describe("FQ-01 debt-cost bound at and beside the cap and the floor", () => {
  it("covers equality and both neighbours at each bound", () => {
    expect(engine.bounds.map((b) => [b.name, b.bounded])).toEqual([
      ["cap_below", null], ["cap_equal", null], ["cap_above", "cap"],
      ["floor_below", "floor"], ["floor_equal", null], ["floor_above", null],
    ]);
  });

  it.each(engine.bounds.map((b) => [b.name, b] as const))("publishes the engine's baseline (%s) through server rendering", (_name, b) => {
    const run = baselineRun({ ...engine.baseline, result: b.result, inputs: b.inputs });
    expect(baselineValue(run)).toBe(b.result);
    const html = render([run]);
    expect(html).toContain(formatPrice(b.result, "INR"));
    expect(html).not.toContain("Stored baseline evidence is unavailable or inconsistent");
  });

  it.each(engine.bounds.map((b) => [b.name, b] as const))("still holds a baseline whose stored label contradicts the engine (%s)", (_name, b) => {
    const wrong = b.bounded === null ? (b.name.startsWith("cap") ? "cap" : "floor") : null;
    const run = baselineRun({ ...engine.baseline, result: b.result, inputs: { ...b.inputs, capital: { ...b.inputs.capital, cost_of_debt_bounded: wrong } } });
    expect(baselineValue(run)).toBeNull();
    expect(render([run])).not.toContain(formatPrice(b.result, "INR"));
  });
});

// FQ-01 P1 (25 Dec 2026): the database replays dcf-1 before it publishes a baseline or a cell. The page keeps the
// check it can make without computing a valuation: the baseline must be its stored projection rounded to cents.
describe("FQ-01 baseline against its stored projection", () => {
  it("publishes the engine's baseline, whose projection rounds to it", () => {
    expect(engine.baseline.inputs.projection.per_share).toMatch(/^176\.904/);
    expect(baselineValue(baseline)).toBe(176.9);
  });

  it.each([12345.67, 176.91, 176.89])("holds a baseline replaced alone (%s) beside the original projection", (forged) => {
    const bad = baselineRun({ ...engine.baseline, result: forged });
    expect(baselineValue(bad)).toBeNull();
    const html = render([bad], [gridCell]);
    expect(html).toContain("Stored baseline evidence is unavailable or inconsistent");
    expect(html).not.toContain(formatPrice(forged, "INR"));
  });

  it("holds a solved baseline with no stored projection", () => {
    const inputs: Record<string, unknown> = { ...engine.baseline.inputs };
    delete inputs.projection;
    expect(baselineValue(baselineRun({ ...engine.baseline, inputs }))).toBeNull();
  });
});

// FQ-01 re-review (26 Dec 2026), finding 2: the page deploys on merge and migration 0060 is pushed by hand, so for a while
// the new page reads the views as they were before it: no revision key, no terminal assumption and no axes in the row.
describe("FQ-01 page on the views from before 0060", () => {
  const before = <T extends CompanyValuationRow | ValuationScenarioRow>(row: T): T => {
    const old = { ...row } as Record<string, unknown>;
    for (const key of ["revision_key", "terminal_growth_assumption", "scenario_axes"]) delete old[key];
    return old as T;
  };
  const panel = (html: string, id: string) => {
    const from = html.slice(html.indexOf(`aria-labelledby="${id}"`));
    return from.slice(0, from.indexOf("</section>") + 1 || undefined);
  };
  const oldGrid = grid().map(before);
  const missingCagr = before(baselineRun({ status: "not_applicable", state: "not_applicable", result: null, inputs: engine.missing_cagr, reason: "Missing historical growth." }));

  it.each([
    ["a solved baseline", [before(baseline)]],
    ["no baseline", []],
    ["a baseline without historical growth", [missingCagr]],
  ])("says the stored grid is delayed, never that none is stored, beside %s", (_label, runs) => {
    const html = panel(render(runs, oldGrid), "panel-scenario");
    expect(html).toContain("Update delayed");
    expect(html).toContain('data-state-kind="delayed"');
    expect(html).not.toContain("No scenario grid is stored");
    expect(html).not.toContain("Missing historical growth.");
    expect(html).not.toContain("1,111.00");
  });

  it("holds a baseline the database hasn't replayed, with its assumptions", () => {
    for (const run of [before(baseline), { ...baseline, revision_key: null }]) {
      const html = panel(render([run], oldGrid), "panel-baseline");
      expect(html).toContain("Update delayed");
      expect(html).toContain('data-state-kind="delayed"');
      expect(html).not.toContain("176.90");
      expect(html).not.toContain("Model-implied baseline value");
    }
    expect(panel(render([baseline], [gridCell]), "panel-baseline")).toContain("176.90");
  });

  it("delays the whole grid when one row carries no axes", () => {
    const html = panel(render([], grid().map((r, i) => (i ? r : { ...r, scenario_axes: null }))), "panel-scenario");
    expect(html).toContain("Update delayed");
    expect(html).not.toContain("1,111.00");
  });

  it("still says so when no grid is stored, and keeps a held grid held", () => {
    expect(panel(render([baseline]), "panel-scenario")).toContain("No scenario grid is stored for this company yet.");
    const held = oldGrid.map((r) => ({ ...r, state: "held" as const, growth: null, ebit_margin: null, wacc: null, value_per_share: null }));
    const html = panel(render([], held), "panel-scenario");
    expect(html).toContain('data-state-kind="held"');
    expect(html).not.toContain("Update delayed");
  });
});
