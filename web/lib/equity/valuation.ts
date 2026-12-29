// web/lib/equity/valuation.ts: the Valuation tab's reading of the stored runs (2A-20; Spec 02A §8, §5.7, §5.9). Pure.
// Nothing here computes a valuation: the reverse DCF, the implied ROE and the scenario grid are solved in Python and
// stored (CLAUDE.md §1: no number the database didn't return). This file only picks which run a company shows, reads
// the inputs a run stored (each with its value, unit, as-of date and source) into the assumptions table's rows, and
// finds the grid's centre and the cell a visitor's three choices name.
import { formatCount, formatDate, formatFraction, formatShare, type Market } from "@/lib/format";
import type { CompanyValuationRow, FieldPolicyRow, ForecastRow, ValuationScenarioRow } from "@/lib/queries/api";

type Json = Record<string, unknown>;

const rec = (v: unknown): Json | null => (v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Json) : null);

/** A stored decimal (the engine writes them as strings) or number as a number; null for anything else. */
export function num(v: unknown): number | null {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string" && v.length <= 128 && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,2})?$/.test(v) && Number.isFinite(Number(v))) return Number(v);
  return null;
}

const text = (v: unknown): string | null => (typeof v === "string" && v.trim() !== "" ? v : null);

/** Use the same calendar validation as the display formatters. */
export function calendarDate(v: unknown): string | null {
  const date = text(v);
  if (!date) return null;
  try { formatDate(date); } catch { return null; }
  return date;
}

/** One input the engine stored: a value with its unit, as-of date and source, or the reason it is held. */
export type StoredInput = { value: number | null; unit: string; asOf: string | null; source: string; held: string | null; detail: Json };

export function storedInput(v: unknown): StoredInput | null {
  const r = rec(v);
  if (!r) return null;
  const asOf = calendarDate(r.as_of);
  const unit = text(r.unit);
  const source = text(r.source);
  const held = text(r.held);
  const value = num(r.value);
  const invalid = !unit || !source || (r.as_of != null && !asOf) || (r.held != null && !held) || (unit === "fraction" && value !== null && !Number.isFinite(value * 100));
  return {
    value: invalid || held ? null : value,
    unit: unit ?? "",
    asOf,
    source: source ?? "",
    held: held ?? (invalid ? "Stored input evidence is unavailable or inconsistent." : null),
    detail: rec(r.detail) ?? {},
  };
}

// ---------------------------------------------------------------------------------------------------------------
// Which run

export type RunKind = "reverse_dcf" | "implied_roe";

/** A lender is read through the return on equity its price implies, everyone else through the reverse DCF. */
export function leadKind(family: string | null | undefined): RunKind {
  return family === "lender" ? "implied_roe" : "reverse_dcf";
}

export function runOf(rows: readonly CompanyValuationRow[], kind: CompanyValuationRow["kind"]): CompanyValuationRow | null {
  return rows.find((r) => r.kind === kind) ?? null;
}

const fraction = (v: unknown): number | null => {
  const n = num(v);
  return n !== null && Number.isFinite(n * 100) ? n : null;
};

// Decimal values from the engine are serialized with 28 digits; allow only arithmetic rounding.
const close = (actual: number | null, expected: number): boolean =>
  actual !== null && Number.isFinite(expected) && Math.abs(actual - expected) <= Math.max(1e-15, Math.abs(expected) * 1e-12);

function observed(raw: unknown, unit: string): number | null {
  const input = storedInput(raw);
  return input && input.unit === unit && input.asOf && !input.held ? input.value : null;
}

/** A stored finite decimal as an exact scaled integer (digits × 10^-scale), for the comparisons the engine makes in
 *  Decimal: binary floating point can land one ulp on the wrong side of a bound (0.0303 + 0.06 = 0.09029999999999999). */
type Exact = { digits: bigint; scale: number };
const [ZERO, TWO, TEN] = [BigInt(0), BigInt(2), BigInt(10)];

function exactOf(raw: unknown): Exact | null {
  const text = typeof raw === "number" ? (Number.isFinite(raw) ? String(raw) : null) : typeof raw === "string" ? raw : null;
  if (text === null || num(text) === null) return null;
  const m = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(text);
  if (!m) return null;
  const [, sign, whole, frac = "", exp = "0"] = m;
  let digits = BigInt(`${sign}${whole}${frac}` === sign ? "0" : `${sign}${whole || "0"}${frac}`);
  let scale = frac.length - Number(exp);
  if (scale < 0) { digits *= TEN ** BigInt(-scale); scale = 0; }
  return { digits, scale };
}

const exactAt = (x: Exact, scale: number): bigint => x.digits * TEN ** BigInt(scale - x.scale);
const exactAdd = (a: Exact, b: Exact): Exact => { const scale = Math.max(a.scale, b.scale); return { digits: exactAt(a, scale) + exactAt(b, scale), scale }; };
const exactMul = (a: Exact, b: Exact): Exact => ({ digits: a.digits * b.digits, scale: a.scale + b.scale });
const exactCmp = (a: Exact, b: Exact): number => { const scale = Math.max(a.scale, b.scale); const d = exactAt(a, scale) - exactAt(b, scale); return d < ZERO ? -1 : d > ZERO ? 1 : 0; };

/** A decimal rounded half-up (away from zero) to cents, as dcf.py's cents() does. */
function exactCents(x: Exact): Exact {
  if (x.scale <= 2) return x;
  const unit = TEN ** BigInt(x.scale - 2), negative = x.digits < ZERO;
  const magnitude = negative ? -x.digits : x.digits;
  let q = magnitude / unit;
  if ((magnitude % unit) * TWO >= unit) q += BigInt(1);
  return { digits: negative ? -q : q, scale: 2 };
}

/** The engine's debt-cost label (capital.py: raw < floor, raw > floor + spread), compared exactly. raw is the finance
 *  cost over average borrowings, so raw < bound is cost × 2 < bound × (opening + closing), with no division to round. */
function debtCostBound(cost: unknown, opening: unknown, closing: unknown, floor: unknown, spread: unknown): "floor" | "cap" | null | undefined {
  const [c, o, k, f, s] = [cost, opening, closing, floor, spread].map(exactOf);
  if (!c || !o || !k || !f || !s) return undefined;
  const twice = exactMul(c, { digits: TWO, scale: 0 }), debt = exactAdd(o, k);
  if (exactCmp(twice, exactMul(f, debt)) < 0) return "floor";
  if (exactCmp(twice, exactMul(exactAdd(f, s), debt)) > 0) return "cap";
  return null;
}

function modelSteps(raw: unknown): number[] | null {
  if (!Array.isArray(raw) || !raw.length) return null;
  const values = raw.map(fraction);
  return values.every((v): v is number => v !== null) && new Set(values).size === values.length ? values : null;
}

/** Check the dcf-1 assumptions against their source operands; no projected value is calculated here. */
function operatingEvidence(run: CompanyValuationRow, requireDerived: boolean) {
  const inputs = rec(run.inputs);
  const company = rec(inputs?.company), market = rec(inputs?.market), settings = rec(inputs?.settings);
  const drivers = rec(inputs?.drivers), capital = rec(inputs?.capital);
  if (run.model_version !== "dcf-1" || run.valuation_family !== "operating" || !company || !market || !settings ||
      company.key !== run.slug || company.family !== "operating" ||
      (company.held !== undefined && (!Array.isArray(company.held) || company.held.length !== 0)) ||
      [company, market].some((identity) => identity.market !== run.market || identity.currency !== run.currency)) return null;
  const companyMoney = ["revenue_ttm", "ebit_ttm", "revenue_3fy", "ebit_3fy", "opening_capital_3fy", "market_cap",
    "tax_3fy", "pbt_3fy", "cash_and_investments", "debt", "nci"];
  const money = companyMoney.map((key) => observed(company[key], "money"));
  if (!money.every((v): v is number => v !== null) || money.slice(0, 6).some((v) => v <= 0)) return null;
  const [revenue, , rev3, ebit3, openingCapital, marketCap, tax, pbt, cash, debt, nci] = money;
  const shares = observed(company.shares, "shares"), beta = observed(company.beta, "beta");
  const rf = observed(market.risk_free, "fraction"), erp = observed(market.erp, "fraction"), marginal = observed(market.marginal_tax, "fraction");
  const taxCap = fraction(settings.max_effective_tax), spread = fraction(settings.kd_spread);
  const clamp = Array.isArray(settings.growth_clamp) && settings.growth_clamp.length === 2 ? settings.growth_clamp.map(fraction) : [];
  const [low, high] = clamp;
  const growthSteps = modelSteps(settings.grid_growth), marginSteps = modelSteps(settings.grid_margin_steps), waccSteps = modelSteps(settings.grid_wacc_steps);
  if (debt < 0 || shares === null || shares <= 0 || beta === null || rf === null || rf <= -1 || erp === null ||
      marginal === null || marginal < 0 || marginal > 1 || taxCap === null || taxCap <= 0 || taxCap >= 1 ||
      spread === null || spread <= 0 || low == null || high == null || low <= -1 || low >= high ||
      !growthSteps || growthSteps.some((step) => step <= -1) || !marginSteps || !waccSteps) return null;
  const taxRate = pbt > 0 ? tax / pbt : marginal;
  const effective = taxRate >= 0 && taxRate <= taxCap ? taxRate : marginal;
  const ke = rf + beta * erp, we = marketCap / (marketCap + debt), wd = debt / (marketCap + debt);
  let kd: number | null = null, raw: number | null = null, bound: string | null = null, wacc = ke;
  if (debt > 0) {
    const cost = observed(company.finance_cost_fy, "money"), opening = observed(company.debt_opening_fy, "money"), closing = observed(company.debt_closing_fy, "money");
    const floor = observed(market.gross_yield, "fraction");
    if (cost === null || opening === null || closing === null || opening + closing <= 0 || floor === null) return null;
    raw = cost / ((opening + closing) / 2);
    kd = Math.min(Math.max(raw, floor), floor + spread);
    const exact = debtCostBound(rec(company.finance_cost_fy)?.value, rec(company.debt_opening_fy)?.value,
      rec(company.debt_closing_fy)?.value, rec(market.gross_yield)?.value, settings.kd_spread);
    if (exact === undefined) return null;
    bound = exact;
    wacc = we * ke + wd * kd * (1 - marginal);
  }
  const margin = ebit3 / rev3, salesToCapital = rev3 / openingCapital;
  if (![margin, salesToCapital, wacc, effective, ke].every(Number.isFinite) ||
      (requireDerived && (wacc <= 0 || wacc <= rf))) return null;
  if (requireDerived || inputs?.drivers !== undefined || inputs?.capital !== undefined) {
    if (!drivers || !capital) return null;
    const weights = [num(capital.weight_equity), num(capital.weight_debt)];
    if (weights.some((v) => v === null || v < 0 || v > 1) || !weights[0] || (debt > 0 && !weights[1]) ||
        !close((weights[0] ?? 0) + (weights[1] ?? 0), 1) ||
        (debt === 0 && (weights[0] !== 1 || weights[1] !== 0)) ||
        (capital.cost_of_debt_bounded ?? null) !== bound) return null;
    const exact = { revenue0: revenue, cash, debt, nci, shares, tax_marginal: marginal, terminal_growth: rf };
    if (Object.entries(exact).some(([key, value]) => num(drivers[key]) !== value)) return null;
    const derived = { margin, sales_to_capital: salesToCapital, tax_effective: effective, wacc };
    if ((num(drivers.margin) ?? 0) <= 0 || (num(drivers.sales_to_capital) ?? 0) <= 0 ||
        Object.entries(derived).some(([key, value]) => !close(num(drivers[key]), value))) return null;
    const expected = { cost_of_equity: ke, weight_equity: we, weight_debt: wd, wacc, cost_of_debt: kd, cost_of_debt_raw: raw };
    if (Object.entries(expected).some(([key, value]) => value === null ? capital[key] != null : !close(num(capital[key]), value))) return null;
    if ([drivers.margin, drivers.tax_effective, drivers.wacc, capital.cost_of_equity, capital.wacc].some((v) => fraction(v) === null) ||
        num(drivers.wacc) !== num(capital.wacc)) return null;
  }
  return { company, low, high, debt, rf, wacc, margin, growthSteps, marginSteps, waccSteps };
}

/** The published baseline per share, never a projection field or a sensitivity cell. */
export function baselineValue(run: CompanyValuationRow | null): number | null {
  if (!run || !calendarDate(run.as_of) || run.kind !== "dcf_default" || run.status !== "solved" || run.state !== "value") return null;
  const evidence = operatingEvidence(run, true);
  if (!evidence) return null;
  const drivers = rec(rec(run.inputs)?.drivers), growth = rec(rec(run.inputs)?.growth);
  const cagr = observed(evidence.company.revenue_cagr_3y, "fraction");
  const wacc = fraction(drivers?.wacc);
  if (wacc === null || wacc <= 0 || wacc <= evidence.rf || cagr === null || fraction(growth?.revenue_cagr_3y) !== cagr ||
      fraction(growth?.used) !== Math.min(Math.max(cagr, evidence.low), evidence.high) ||
      growth?.clamped !== (fraction(growth?.used) !== cagr)) return null;
  // The published baseline is its stored projection rounded to cents (FQ-01 P1, 25 Dec 2026). The database replays
  // the model itself before it publishes; this keeps a row whose two copies disagree off the page.
  const projected = exactOf(rec(rec(run.inputs)?.projection)?.per_share), result = exactOf(run.result);
  if (!projected || !result || exactCmp(exactCents(projected), result) !== 0) return null;
  return num(run.result);
}

/** Model figures depend on beta, and operating DCF on debt cost unless the stored run proves zero debt. */
export function valuationDependenciesShown(run: CompanyValuationRow | null, policies: readonly FieldPolicyRow[], lender = false): boolean {
  const shown = (key: string) => {
    const matches = policies.filter((p) => p.field_key === key);
    return matches.length === 1 && (matches[0].status === "shown" || matches[0].status === "labelled");
  };
  if (!shown("equity.beta")) return false;
  if (lender || shown("equity.cost_of_debt")) return true;
  if (!run || (run.kind !== "reverse_dcf" && run.kind !== "dcf_default")) return false;
  const evidence = operatingEvidence(run, run.status === "solved");
  const wacc = fraction(rec(rec(run.inputs)?.drivers)?.wacc);
  return evidence?.debt === 0 && (run.status !== "solved" || (wacc !== null && wacc > 0 && wacc > evidence.rf));
}

/** The field policy that gates a run's figures (Spec 02A §3.3). */
export const GATE: Record<CompanyValuationRow["kind"], string> = {
  reverse_dcf: "equity.implied_growth",
  implied_roe: "equity.implied_roe",
  dcf_default: "equity.dcf_scenario",
};

// ---------------------------------------------------------------------------------------------------------------
// The lead panel

export type Lead = {
  kind: RunKind;
  /** solved, no_solution or not_applicable; null while the model fields are hidden. */
  status: CompanyValuationRow["status"];
  implied: number | null;
  delivered: number | null;
  /** The gap the engine stored (implied − delivered, in fractions); null when either side is missing. */
  gap: number | null;
  /** How many years the delivered figure covers, where the engine stored it. */
  years: number | null;
  reason: string | null;
  deliveredReason: string | null;
  label: string | null;
  asOf: string;
};

export function leadOf(run: CompanyValuationRow): Lead {
  const inputs = rec(run.inputs) ?? {};
  const delivered = storedInput(run.kind === "implied_roe" ? rec(inputs.lender)?.delivered_roe : inputs.delivered);
  const years = num(delivered?.detail.years) ?? num(delivered?.detail.n);
  return {
    kind: run.kind === "implied_roe" ? "implied_roe" : "reverse_dcf",
    status: run.status,
    implied: fraction(run.result),
    delivered: fraction(run.delivered),
    gap: fraction(inputs.gap),
    years,
    reason: run.reason,
    deliveredReason: run.delivered_reason,
    label: run.result_label,
    asOf: run.as_of,
  };
}

// ---------------------------------------------------------------------------------------------------------------
// The assumptions table

export type AssumptionKind = "fraction" | "money" | "price" | "shares" | "beta" | "multiple";

export type AssumptionRow = {
  id: string;
  label: string;
  kind: AssumptionKind;
  value: number | null;
  /** A figure shown as two parts (the weights of equity and debt), pre-split. */
  value2?: number | null;
  held: string | null;
  asOf: string | null;
  source: string;
  derived: boolean;
  /** One sentence of how it was built, from the stored detail. */
  note: string | null;
};

const DRIVER_SOURCE = "Derived by the model from the filings";
const CAPITAL_SOURCE = "Derived by the model from company and market inputs";

/** Independent gates are checked before assumption rows cross the server/client boundary. */
export function publishedAssumptions(rows: AssumptionRow[], policies: readonly FieldPolicyRow[]): AssumptionRow[] {
  const shown = (key: string) => {
    const matches = policies.filter((p) => p.field_key === key);
    return matches.length === 1 && (matches[0].status === "shown" || matches[0].status === "labelled");
  };
  return rows.filter((r) => (r.id !== "beta" && r.id !== "ke" || shown("equity.beta")) && (r.id !== "kd" || shown("equity.cost_of_debt")));
}

const INTERNAL_KEY = "(?:equity|us|policy|core|ops|site|ai|semantic|api)\\.[a-z_]+";

/**
 * A stored source, held reason or note in visitor words (Review 05, finding 3; CLAUDE.md §4: visitors never see task
 * names). It only removes or renames: a task key (`equity.metrics`) goes with its brackets or its "; ", Damodaran's two
 * files are named in words, and what the removal leaves (empty brackets, a dangling "; ", double spaces) is tidied.
 */
export function visitorText(value: string): string;
export function visitorText(value: string | null): string | null;
export function visitorText(value: string | null): string | null {
  if (value === null) return null;
  return value
    .replace(/ERPbymonth, ctryprem/g, "implied equity risk premium by month; country risk premiums")
    .replace(/ERPbymonth/g, "implied equity risk premium by month")
    .replace(/ctryprem(?:[A-Za-z]+\d+)?/g, "country risk premiums")
    .replace(new RegExp(`\\s*;\\s*${INTERNAL_KEY}(?=\\s*\\))`, "g"), "")
    .replace(new RegExp(`\\s*\\(\\s*${INTERNAL_KEY}\\s*\\)`, "g"), "")
    .replace(new RegExp(`\\b${INTERNAL_KEY}\\b`, "g"), "")
    .replace(/\(\s*\)/g, "")
    .replace(/\s*;\s*(?=[;)])/g, "")
    .replace(/\s{2,}/g, " ")
    .replace(/\s+([,.;)])/g, "$1")
    .trim();
}

function inVisitorWords(row: AssumptionRow): AssumptionRow {
  return { ...row, source: visitorText(row.source), held: visitorText(row.held), note: visitorText(row.note) };
}

/** The page's market cap and P/B count every share issued; the model keeps the results filing's count (#679). */
export const RESULTS_COUNT_NOTE = "On the latest results filing's share count, so it can differ from the company's market cap and P/B, which also count the shares that filing leaves out";

function fromInput(id: string, label: string, kind: AssumptionKind, input: StoredInput | null, note: string | null = null): AssumptionRow | null {
  if (!input) return null;
  const expectedUnit = kind === "price" ? "money" : kind;
  if (input.unit !== expectedUnit) return { id, label, kind, value: null, held: "Stored input unit is unavailable or inconsistent.", asOf: input.asOf, source: input.source, derived: false, note: null };
  return { id, label, kind, value: input.value, held: input.held, asOf: input.asOf, source: input.source, derived: false, note };
}

function derived(
  id: string,
  label: string,
  kind: AssumptionKind,
  value: unknown,
  asOf: string | null,
  source: string,
  note: string | null = null,
): AssumptionRow | null {
  const v = num(value);
  if (v === null || (kind === "fraction" && !Number.isFinite(v * 100))) return null;
  return { id, label, kind, value: v, held: null, asOf, source, derived: true, note };
}

const pct = (v: unknown, decimals = 2): string | null => {
  const n = num(v);
  return n === null ? null : formatShare(n, decimals);
};

/** A stored edition label: a date is shown as one, anything else as stored. */
function edition(v: unknown): string | null {
  const t = text(v);
  if (!t) return null;
  return /^\d{4}-\d{2}-\d{2}$/.test(t) ? (calendarDate(t) ? formatDate(t) : null) : t;
}

function riskFreeNote(d: Json): string | null {
  const y = pct(d.india_10y_pct);
  const s = pct(d.default_spread_pct);
  if (!y || !s) return null;
  const ed = edition(d.spread_edition);
  return `10-year government yield ${y} less the default spread ${s}${ed ? ` (Damodaran edition of ${ed})` : ""}`;
}

function erpNote(d: Json): string | null {
  const m = pct(d.mature_erp_pct);
  const c = pct(d.india_crp_pct);
  if (!m || !c) return null;
  const ed = edition(d.crp_edition);
  return `Implied mature-market premium ${m} plus India's country risk premium ${c}${ed ? ` (Damodaran edition of ${ed})` : ""}`;
}

/** What the weights' debt is, by market: India's results filings carry no lease liabilities; a US filing does, and the US
 * model doesn't count them (py/src/ft/equity/us_inputs.py, Spec 02A.1 §5.4). */
const WEIGHTS_NOTE: Record<Market, string> = {
  IN: "Market capitalisation and borrowings; borrowings exclude lease liabilities (not in results filings)",
  US: "Market capitalisation and debt as filed; lease liabilities aren't counted",
};

/** Every input a run stored, as the assumptions table's rows (value, as-of date, source), in the order they enter the model. */
export function assumptionRows(run: CompanyValuationRow, companyMarket: Market = "IN"): AssumptionRow[] {
  const inputs = rec(run.inputs);
  if (!inputs) return [];
  const market = rec(inputs.market) ?? {};
  const rows: (AssumptionRow | null)[] = [];
  const rf = storedInput(market.risk_free);
  const erp = storedInput(market.erp);
  if (run.kind === "implied_roe") {
    const lender = rec(inputs.lender) ?? {};
    const model = rec(inputs.model) ?? {};
    rows.push(
      fromInput("price", "Latest close", "price", storedInput(lender.price)),
      fromInput("pb", "Price to book", "multiple", storedInput(lender.pb), companyMarket === "IN" ? RESULTS_COUNT_NOTE : null),
      fromInput("rf", "Risk-free rate", "fraction", rf, rf?.detail ? riskFreeNote(rf.detail) : null),
      fromInput("erp", "Equity risk premium", "fraction", erp, erp?.detail ? erpNote(erp.detail) : null),
      fromInput("beta", "Industry beta, as published", "beta", storedInput(lender.beta)),
      derived("ke", "Cost of equity", "fraction", model.cost_of_equity, null, CAPITAL_SOURCE, "Risk-free rate plus beta times the equity risk premium; inputs have their own observation dates"),
      derived("g", "Terminal growth", "fraction", model.terminal_growth, rf?.asOf ?? null, DRIVER_SOURCE, "Set equal to the risk-free rate"),
      fromInput("delivered", "Delivered return on equity, average", "fraction", storedInput(lender.delivered_roe)),
    );
    return rows.filter((r): r is AssumptionRow => r !== null).map(inVisitorWords);
  }
  const company = rec(inputs.company) ?? {};
  const drivers = rec(inputs.drivers) ?? {};
  const capital = rec(inputs.capital) ?? {};
  const notes = rec(inputs.notes) ?? {};
  const ebit3 = storedInput(company.ebit_3fy);
  const tax3 = storedInput(company.tax_3fy);
  const cap3 = storedInput(company.opening_capital_3fy);
  const beta = storedInput(company.beta);
  const industry = text(beta?.detail.industry) ?? text(beta?.detail.damodaran_industry);
  const fin = storedInput(company.finance_cost_fy);
  const mcap = storedInput(company.market_cap);
  const bound = text(capital.cost_of_debt_bounded);
  const baseline = run.kind === "dcf_default";
  if (baseline) {
    const growth = rec(inputs.growth) ?? {};
    const historical = storedInput(company.revenue_cagr_3y);
    const clamp = rec(inputs.settings)?.growth_clamp;
    const low = Array.isArray(clamp) ? fraction(clamp[0]) : null;
    const high = Array.isArray(clamp) ? fraction(clamp[1]) : null;
    const clampNote = low !== null && high !== null ? ` (${formatFraction(low, 2)} to ${formatFraction(high, 2)})` : "";
    rows.push(
      historical
        ? fromInput("growth-history", "Historical revenue growth, 3-year CAGR", "fraction", historical)
        : derived("growth-history", "Historical revenue growth, 3-year CAGR", "fraction", growth.revenue_cagr_3y, null, DRIVER_SOURCE),
      derived("growth-used", "Revenue growth a year, years 1 to 5", "fraction", growth.used, historical?.asOf ?? null, DRIVER_SOURCE,
        growth.clamped === true ? `Historical growth limited to the model's range${clampNote}.` : growth.clamped === false ? "Historical growth used without adjustment." : null),
    );
  }
  rows.push(
    baseline ? null : fromInput("price", "Latest close", "price", storedInput(inputs.price)),
    fromInput("revenue", "Revenue, last four quarters", "money", storedInput(company.revenue_ttm)),
    derived("margin", "EBIT margin, last three financial years", "fraction", drivers.margin, ebit3?.asOf ?? null, DRIVER_SOURCE, baseline ? "EBIT divided by revenue, summed over the three years. Held constant throughout the projection and in perpetuity." : "EBIT divided by revenue, summed over the three years"),
    derived("tax-near", "Tax rate, years 1 to 5", "fraction", drivers.tax_effective, tax3?.asOf ?? null, DRIVER_SOURCE, text(notes.tax_rate_years_1_5)),
    derived("tax-far", "Tax rate, year 10 on", "fraction", drivers.tax_marginal, storedInput(market.marginal_tax)?.asOf ?? null, storedInput(market.marginal_tax)?.source ?? DRIVER_SOURCE, "The marginal rate; the rate moves to it in a straight line"),
    derived("s2c", "Sales to capital", "multiple", drivers.sales_to_capital, cap3?.asOf ?? null, DRIVER_SOURCE, "Revenue divided by invested capital at the start of each year, over three years"),
    fromInput("rf", "Risk-free rate", "fraction", rf, rf?.detail ? riskFreeNote(rf.detail) : null),
    fromInput("erp", "Equity risk premium", "fraction", erp, erp?.detail ? erpNote(erp.detail) : null),
    fromInput("beta", "Beta, bottom-up", "beta", beta, industry ? `Industry: ${industry}` : null),
    derived("ke", "Cost of equity", "fraction", capital.cost_of_equity, null, CAPITAL_SOURCE, "Risk-free rate plus beta times the equity risk premium; inputs have their own observation dates"),
    derived(
      "kd",
      "Cost of debt, before tax",
      "fraction",
      capital.cost_of_debt,
      fin?.asOf ?? null,
      DRIVER_SOURCE,
      bound === "floor" ? "Bounded up to the gross 10-year yield" : bound === "cap" ? "Bounded down to that yield plus the spread cap" : companyMarket === "US" ? "Interest expense over average debt" : "Finance costs over average borrowings",
    ),
  );
  const we = num(capital.weight_equity);
  const wd = num(capital.weight_debt);
  const equityValue = observed(company.market_cap, "money"), debtValue = observed(company.debt, "money");
  if (we !== null && wd !== null && we > 0 && we <= 1 && wd >= 0 && wd <= 1 && close(we + wd, 1) &&
      equityValue !== null && equityValue > 0 && debtValue !== null && debtValue >= 0 &&
      (debtValue === 0 ? we === 1 && wd === 0 : wd > 0 && close(we, equityValue / (equityValue + debtValue)) &&
        close(wd, debtValue / (equityValue + debtValue)))) {
    rows.push({ id: "weights", label: "Weights, equity and debt", kind: "fraction", value: we, value2: wd, held: null, asOf: mcap?.asOf ?? null, source: DRIVER_SOURCE, derived: true, note: WEIGHTS_NOTE[companyMarket] });
  }
  rows.push(
    derived("wacc", "Cost of capital (WACC)", "fraction", baseline ? drivers.wacc : capital.wacc ?? drivers.wacc, null, CAPITAL_SOURCE, "Blends the cost of equity and after-tax cost of debt using their capital weights. Used to discount future cash flows. Inputs have their own observation dates."),
    derived("gt", "Terminal growth", "fraction", drivers.terminal_growth, rf?.asOf ?? null, baseline ? rf?.source || "Stored model assumption" : DRIVER_SOURCE, baseline ? "Set equal to the risk-free rate. Revenue growth moves to this rate in years 6 to 10. In perpetuity, return on capital equals WACC." : "Set equal to the risk-free rate"),
    fromInput("shares", "Shares outstanding today", "shares", storedInput(company.shares), companyMarket === "IN" ? RESULTS_COUNT_NOTE : null),
  );
  if (baseline) {
    rows.push(
      fromInput("cash", companyMarket === "US" ? "Cash and cash equivalents (excludes marketable securities)" : "Cash and investments", "money", storedInput(company.cash_and_investments)),
      fromInput("debt", "Debt", "money", storedInput(company.debt)),
      fromInput("nci", "Non-controlling interests", "money", storedInput(company.nci)),
    );
  }
  return rows.filter((r): r is AssumptionRow => r !== null).map(inVisitorWords);
}

// ---------------------------------------------------------------------------------------------------------------
// The scenario grid

export type GridOptions = { growth: number[]; margin: number[]; wacc: number[] };
export type GridChoice = { growth: number; margin: number; wacc: number };

/** A grid may exist without a solved baseline. Use the exact inputs only when they were published. */
export function baselineChoice(run: CompanyValuationRow | null): GridChoice | null {
  if (baselineValue(run) === null) return null;
  const inputs = rec(run?.inputs);
  const growth = num(rec(inputs?.growth)?.used);
  const margin = num(rec(inputs?.drivers)?.margin);
  const wacc = num(rec(inputs?.drivers)?.wacc);
  return growth === null || margin === null || wacc === null ? null : { growth, margin, wacc };
}

const sortedUnique = (values: readonly (number | null)[]): number[] => [...new Set(values.filter((v): v is number => typeof v === "number" && Number.isFinite(v * 100)))].sort((a, b) => a - b);

/** The distinct growth, margin and WACC values the stored grid holds. */
export function gridOptions(rows: readonly ValuationScenarioRow[]): GridOptions {
  const valid = rows.filter((r) => scenarioCoordinates(r));
  return {
    growth: sortedUnique(valid.map((r) => r.growth)),
    margin: sortedUnique(valid.map((r) => r.ebit_margin)),
    wacc: sortedUnique(valid.map((r) => r.wacc)),
  };
}

function nearest(values: readonly number[], hint: number | null): number {
  if (hint === null) return values[Math.floor((values.length - 1) / 2)];
  return values.reduce((best, v) => (Math.abs(v - hint) < Math.abs(best - hint) ? v : best));
}

/** The grid's starting steps nearest the published baseline inputs, or the middle steps if those inputs are unavailable. */
export function gridCentre(options: GridOptions, defaultRun: CompanyValuationRow | null): GridChoice | null {
  if (options.growth.length === 0 || options.margin.length === 0 || options.wacc.length === 0) return null;
  const choice = baselineChoice(defaultRun);
  return {
    growth: nearest(options.growth, choice?.growth ?? null),
    margin: nearest(options.margin, choice?.margin ?? null),
    wacc: nearest(options.wacc, choice?.wacc ?? null),
  };
}


/** No connection is inferred from matching dates, model versions or three visible drivers. */
export function gridRevision(rows: readonly ValuationScenarioRow[]): string | null {
  const key = text(rows[0]?.revision_key);
  return key !== null && rows.every((r) => r.revision_key === key) ? key : null;
}

export type GridTerminal = { value: number; source: string; asOf: string | null; axes: GridOptions };

/** The terminal assumption travels with each grid row, including when the default valuation is N/A.
 * Reject missing or inconsistent evidence, not just differently dated baseline inputs. */
export function gridTerminal(rows: readonly ValuationScenarioRow[]): GridTerminal | null {
  if (!gridRevision(rows)) return null;
  const read = (r: ValuationScenarioRow): GridTerminal | null => {
    if (r.state === "held") return null;
    const input = storedInput(r.terminal_growth_assumption);
    const raw = rec(r.terminal_growth_assumption);
    const axes = readScenarioAxes(r);
    if (!input || input.value === null || input.held || raw?.unit !== "fraction" || !input.source || !input.asOf || !axes) return null;
    return { value: input.value, asOf: input.asOf, source: input.source, axes };
  };
  const published = rows.filter((r) => r.state !== "held");
  const first = published[0] && read(published[0]);
  if (!first || !visitorText(first.source) || first.value <= -1) return null;
  return published.every((r) => {
    const t = read(r);
    return t !== null && t.value === first.value && t.source === first.source && t.asOf === first.asOf && sameAxes(t.axes, first.axes);
  }) ? first : null;
}

function readScenarioAxes(row: ValuationScenarioRow): GridOptions | null {
  const axes = rec(row.scenario_axes);
  if (axes?.model_version !== "dcf-1") return null;
  const growth = modelSteps(axes.growth), margin = modelSteps(axes.margin), wacc = modelSteps(axes.wacc);
  return growth && growth.every((g) => g > -1) && margin && wacc ? { growth, margin, wacc } : null;
}

function sameAxes(actual: GridOptions | null, expected: GridOptions): boolean {
  return actual !== null && (["growth", "margin", "wacc"] as const).every((axis) =>
    actual[axis].length === expected[axis].length && actual[axis].every((v, i) => axis === "growth" ? v === expected[axis][i] : close(v, expected[axis][i])));
}

/** A linked parent's fixed inputs substantiate the grid axes and terminal observation, even without historical CAGR. */
export function linkedGridEvidenceMatch(run: CompanyValuationRow, rows: readonly ValuationScenarioRow[], terminal: GridTerminal | null): boolean {
  const evidence = operatingEvidence(run, run.status === "solved");
  if (!evidence) return false;
  const riskFree = storedInput(rec(rec(run.inputs)?.market)?.risk_free);
  if (terminal && (evidence.rf !== terminal.value || riskFree?.asOf !== terminal.asOf || riskFree?.source !== terminal.source)) return false;
  const expected = { growth: evidence.growthSteps, margin: evidence.marginSteps.map((step) => evidence.margin + step),
    wacc: evidence.waccSteps.map((step) => evidence.wacc + step) };
  return rows.every((row) => sameAxes(readScenarioAxes(row), expected));
}

function scenarioCoordinates(row: ValuationScenarioRow, axes = readScenarioAxes(row)): boolean {
  return axes !== null && typeof row.growth === "number" && row.growth > -1 && axes.growth.includes(row.growth) &&
    typeof row.ebit_margin === "number" && row.ebit_margin > 0 && axes.margin.some((m) => m > 0 && close(row.ebit_margin, m)) &&
    typeof row.wacc === "number" && axes.wacc.some((w) => close(row.wacc, w));
}

/** A published number must have finite coordinates and valid terminal economics. */
export function scenarioValue(row: ValuationScenarioRow | null, terminal: GridTerminal | null): number | null {
  if (!row || row.state !== "value" || !calendarDate(row.as_of) || !terminal ||
      typeof row.growth !== "number" || typeof row.ebit_margin !== "number" || typeof row.wacc !== "number" ||
      !Number.isFinite(row.growth * 100) || !Number.isFinite(row.ebit_margin * 100) || !Number.isFinite(row.wacc * 100) ||
      row.ebit_margin <= 0 || row.wacc <= 0 || row.wacc <= terminal.value || terminal.value <= -1 || !scenarioCoordinates(row, terminal.axes) ||
      !terminal.axes.wacc.some((w) => w > 0 && w > terminal.value && close(row.wacc, w))) return null;
  return typeof row.value_per_share === "number" && Number.isFinite(row.value_per_share) ? row.value_per_share : null;
}

export const cellKey = (g: number | null, m: number | null, w: number | null): string => `${g}|${m}|${w}`;

/** The stored cell a choice names, or null when the grid skipped that combination. */
export function cellOf(rows: readonly ValuationScenarioRow[], choice: GridChoice): ValuationScenarioRow | null {
  const key = cellKey(choice.growth, choice.margin, choice.wacc);
  return rows.find((r) => cellKey(r.growth, r.ebit_margin, r.wacc) === key) ?? null;
}

// ---------------------------------------------------------------------------------------------------------------
// The IMF context

export type ImfYear = { year: string; gdp: number | null; cpi: number | null };
export type ImfContext = { vintage: string; years: ImfYear[] } | null;

export const IMF_GDP = "imf.NGDP_RPCH.IND";
export const IMF_CPI = "imf.PCPIPCH.IND";

/** The newest edition's forecasts of India's real GDP growth and CPI inflation for the next five years, side by side; no arithmetic on them. */
export function imfContext(rows: readonly ForecastRow[], today: string): ImfContext {
  const firstYear = today.slice(0, 4);
  const newest = (key: string): string | null => rows.filter((r) => r.series_key === key).map((r) => r.vintage_date).sort().at(-1) ?? null;
  const gdpV = newest(IMF_GDP);
  const cpiV = newest(IMF_CPI);
  const vintage = [gdpV, cpiV].filter((v): v is string => v !== null).sort().at(-1) ?? null;
  if (!vintage) return null;
  const pick = (key: string, v: string | null) => new Map(rows.filter((r) => r.series_key === key && r.vintage_date === v).map((r) => [r.target_label, r.value]));
  const gdp = pick(IMF_GDP, gdpV);
  const cpi = pick(IMF_CPI, cpiV);
  const years = [...new Set([...gdp.keys(), ...cpi.keys()])].filter((y) => y >= firstYear).sort().slice(0, 5);
  return { vintage, years: years.map((year) => ({ year, gdp: gdp.get(year) ?? null, cpi: cpi.get(year) ?? null })) };
}

// ---------------------------------------------------------------------------------------------------------------

/** A stored count of shares for the table: whole shares, grouped by the company's market. */
export function sharesText(value: number, market: Market): string {
  return formatCount(Math.round(value), market);
}
