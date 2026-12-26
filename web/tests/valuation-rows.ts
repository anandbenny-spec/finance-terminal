// Test rows shaped like the valuation views (test data, not real figures), shared by the Valuation tab's tests.
import type { CompanyValuationRow, FieldPolicyRow, ForecastRow, ValuationScenarioRow } from "@/lib/queries/api";

const input = (value: string | null, unit: string, asOf: string | null, source: string, extra: object = {}) => ({ value, unit, as_of: asOf, source, ...extra });

export const GRID_SETTINGS = { growth_clamp: ["-0.05", "0.25"], kd_spread: "0.06", max_effective_tax: "0.5",
  grid_growth: ["0.05", "0.075", "0.1"], grid_margin_steps: ["-0.03", "0", "0.03"], grid_wacc_steps: ["-0.01", "0", "0.01"] };
export const SCENARIO_AXES = { model_version: "dcf-1", growth: [0.05, 0.075, 0.1], margin: [0.2112, 0.2412, 0.2712], wacc: [0.10668682784, 0.11668682784, 0.12668682784] };

export const OPERATING_INPUTS = {
  company: {
    key: "tcs", market: "IN", currency: "INR", family: "operating",
    revenue_ttm: input("2500000000000", "money", "2026-06-30", "revenue over the last four quarters (filings)"),
    ebit_ttm: input("600000000000", "money", "2026-06-30", "EBIT over the last four quarters (filings)"),
    revenue_3fy: input("6300000000000", "money", "2026-03-31", "Revenue over the last three financial years (filings)"),
    pbt_3fy: input("1000000000000", "money", "2026-03-31", "Profit before tax (filings)"),
    cash_and_investments: input("50000000000", "money", "2026-03-31", "Cash and investments (filings)"),
    debt: input("30000000000", "money", "2026-03-31", "Borrowings (filings)"),
    nci: input("0", "money", "2026-03-31", "Non-controlling interests (filings)"),
    debt_opening_fy: input("28000000000", "money", "2025-03-31", "Opening borrowings (filings)"),
    debt_closing_fy: input("30000000000", "money", "2026-03-31", "Closing borrowings (filings)"),
    ebit_3fy: input("1519560000000", "money", "2026-03-31", "derived EBIT over the last three financial years (filings)"),
    tax_3fy: input("251100000000", "money", "2026-03-31", "tax expense over the last three financial years (filings)"),
    opening_capital_3fy: input("3500000000000", "money", "2026-03-31", "invested capital at the start of each year (filings)"),
    finance_cost_fy: input("1450000000", "money", "2026-03-31", "finance costs in the latest financial year (filings)"),
    market_cap: input("1470000000000", "money", "2026-10-30", "market capitalisation at the latest close"),
    beta: input("0.9", "beta", "2026-10-30", "bottom-up beta: Damodaran's India industry beta relevered at market D/E", { detail: { industry: "Software (System and Application)" } }),
    shares: input("3600000000", "shares", "2026-10-30", "shares outstanding today"),
  },
  market: {
    market: "IN", currency: "INR",
    risk_free: input("0.0531", "fraction", "2026-09-01", "India 10-year government bond yield (FRED, OECD, monthly) less India's sovereign default spread (Aswath Damodaran, NYU Stern, ctryprem)", { detail: { india_10y_pct: "7.06", default_spread_pct: "1.75", spread_edition: "2026-07-01" } }),
    gross_yield: input("0.0706", "fraction", "2026-09-01", "Gross government bond yield"),
    erp: input("0.0721", "fraction", "2026-10-01", "Implied equity risk premium of a mature market plus India's country risk premium (Aswath Damodaran, NYU Stern)", { detail: { mature_erp_pct: "4.30", india_crp_pct: "2.91", crp_edition: "2026-07-01" } }),
    marginal_tax: input("0.25168", "fraction", "2026-04-01", "Income-tax Act 2025, section 200"),
  },
  settings: GRID_SETTINGS,
  price: input("3456.7", "money", "2026-10-30", "closing price on NSE"),
  delivered: input("0.0912", "fraction", "2026-03-31", "revenue growth a year over the last five financial years", { detail: { years: 5, basis: "consolidated" } }),
  drivers: { revenue0: "2500000000000", cash: "50000000000", debt: "30000000000", nci: "0", shares: "3600000000", margin: "0.2412", tax_effective: "0.2511", tax_marginal: "0.25168", sales_to_capital: "1.8", wacc: "0.11668682784", terminal_growth: "0.0531" },
  capital: { cost_of_equity: "0.11799", cost_of_debt: "0.0706", cost_of_debt_raw: "0.05", cost_of_debt_bounded: "floor", weight_equity: "0.98", weight_debt: "0.02", wacc: "0.11668682784" },
  notes: { tax_rate_years_1_5: "The three-year effective rate" },
  gap: "0.0301",
};

export function run(kind: CompanyValuationRow["kind"], over: Partial<CompanyValuationRow> = {}): CompanyValuationRow {
  return {
    slug: "tcs", name: "TCS", market: "IN", currency: "INR", valuation_family: "operating", kind, as_of: "2026-10-30", status: "solved", state: "value", reason: null,
    price: 3456.7, result: 0.1213, result_label: "model-implied", delivered: 0.0912, delivered_reason: null, inputs: OPERATING_INPUTS, model_version: "dcf-1", source_key: "nse", ...over,
  };
}

export function lenderRun(over: Partial<CompanyValuationRow> = {}): CompanyValuationRow {
  return run("implied_roe", {
    valuation_family: "lender", result: 0.153, delivered: 0.141, inputs: {
      lender: { pb: input("2.4", "multiple", "2026-10-30", "price-to-book"), beta: input("1.05", "beta", "2026-10-30", "the industry's levered beta"), price: input("1700", "money", "2026-10-30", "closing price on NSE"), delivered_roe: input("0.141", "fraction", "2026-03-31", "average return on equity", { detail: { n: 3 } }) },
      market: OPERATING_INPUTS.market, model: { cost_of_equity: "0.1286", terminal_growth: "0.0531" }, gap: "0.012",
    }, ...over,
  });
}

/** Baseline growth falls between the grid's 7.5% and 10% steps, and its stored value differs from either cell. */
export function baselineRun(over: Partial<CompanyValuationRow> = {}): CompanyValuationRow {
  return run("dcf_default", {
    result: 1345.67,
    revision_key: "fixture-dcf-revision-a",
    inputs: {
      ...OPERATING_INPUTS,
      market: { ...OPERATING_INPUTS.market, market: "IN", currency: "INR" },
      company: { ...OPERATING_INPUTS.company, market: "IN", currency: "INR", family: "operating", revenue_cagr_3y: input("0.0812", "fraction", "2026-03-31", "Revenue growth over the last three financial years (filings)") },
      growth: { revenue_cagr_3y: "0.0812", used: "0.0812", clamped: false },
      settings: GRID_SETTINGS,
      projection: { per_share: "1345.674" },
    },
    ...over,
  });
}

export function cell(growth: number, margin: number, wacc: number, value: number | null, over: Partial<ValuationScenarioRow> = {}): ValuationScenarioRow {
  return { slug: "tcs", name: "TCS", market: "IN", currency: "INR", as_of: "2026-10-30", revision_key: "fixture-dcf-revision-a", terminal_growth_assumption: OPERATING_INPUTS.market.risk_free, scenario_axes: SCENARIO_AXES, growth, ebit_margin: margin, wacc, value_per_share: value, state: value === null ? "not_applicable" : "value", reason: value === null ? "No value exists at these assumptions." : null, label: "model-implied", ...over };
}

/** A small grid: 3 growth steps × 3 margins × 3 WACCs; each cell's value encodes its position so a test can tell which was read. */
export function grid(): ValuationScenarioRow[] {
  const out: ValuationScenarioRow[] = [];
  [0.05, 0.075, 0.1].forEach((g, i) => [0.2112, 0.2412, 0.2712].forEach((m, j) => SCENARIO_AXES.wacc.forEach((w, k) => out.push(cell(g, m, w, 1000 + i * 100 + j * 10 + k)))));
  return out;
}

export const POLICIES: FieldPolicyRow[] = [
  { field_key: "equity.beta", status: "labelled", label: "derived" },
  { field_key: "equity.cost_of_debt", status: "labelled", label: "derived" },
  { field_key: "equity.implied_growth", status: "labelled", label: "model-implied" },
  { field_key: "equity.implied_roe", status: "labelled", label: "model-implied" },
  { field_key: "equity.dcf_scenario", status: "labelled", label: "model-implied" },
];

export function forecast(key: string, vintage: string, year: string, value: number | null): ForecastRow {
  return { series_key: key, series_name: key, vintage_date: vintage, target_label: year, target_start: `${year}-01-01`, target_end: `${year}-12-31`, value, value_low: null, value_high: null, label: null, document_id: null, char_start: null, char_end: null };
}
