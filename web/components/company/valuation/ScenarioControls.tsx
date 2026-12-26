"use client";

// "Set your own scenario" (2A-20; Spec 02A §8, §5.7, §10 decision 7): three selects (growth, EBIT margin, WACC) over the
// grid the weekly run stored. The value shown is the stored cell the three choices name, labelled "Model-implied value
// under selected assumptions": no valuation maths runs here, no comparison with the price (which this panel never
// shows), no upside, and no colour on the value (Brief §11). A combination the grid skipped, or a cell with no value,
// says so with its stored reason.
import { useState, type ReactNode } from "react";
import { Qualifier } from "@/components/data/Qualifier";
import { Stat } from "@/components/data/Stat";
import { StateNote } from "@/components/data/StateNote";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { calendarDate, cellOf, gridTerminal, scenarioValue, visitorText, type GridChoice, type GridOptions, type GridTerminal } from "@/lib/equity/valuation";
import { formatDate, formatFraction, formatPrice, type Currency } from "@/lib/format";
import type { ValuationScenarioRow } from "@/lib/queries/api";

export const SCENARIO_LABEL = "Model-implied value under selected assumptions";

function Field({ id, label, value, options, onChange }: { id: string; label: string; value: string; options: { value: string; label: string }[]; onChange: (v: string) => void }) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="mb-1 block text-meta text-ink-2">
        {label}
      </label>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger id={id} aria-label={label}>
          <SelectValue>{options.find((o) => o.value === value)?.label}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

export function ScenarioControls({
  rows,
  options,
  initial,
  currency,
  baseline = null,
  terminal = gridTerminal(rows),
}: {
  rows: ValuationScenarioRow[];
  options: GridOptions;
  initial: GridChoice;
  currency: Currency;
  baseline?: GridChoice | null;
  terminal?: GridTerminal | null;
}) {
  const [growth, setGrowth] = useState(String(initial.growth));
  const [margin, setMargin] = useState(String(initial.margin));
  const [wacc, setWacc] = useState(String(initial.wacc));
  const list = (values: number[]) => values.map((v) => ({ value: String(v), label: formatFraction(v, 2) }));
  const cell = cellOf(rows, { growth: Number(growth), margin: Number(margin), wacc: Number(wacc) });
  const storedValue = scenarioValue(cell, terminal);
  const initialCell = cellOf(rows, initial);
  const initialMatchesBaseline = baseline && initial.growth === baseline.growth && initial.margin === baseline.margin && initial.wacc === baseline.wacc;
  const baselineNote = initialMatchesBaseline
    ? scenarioValue(initialCell, terminal) !== null ? "The initial steps match the baseline inputs." : "No verified grid value is stored at the baseline inputs."
    : "One or more initial steps differ from the baseline.";

  let context: ReactNode;
  let value = "—";
  if (!cell) {
    context = <StateNote kind="empty">The stored grid has no value for this combination.</StateNote>;
  } else if (storedValue === null) {
    context = <StateNote kind={cell.state === "held" ? "held" : "unavailable"}>{visitorText(cell.reason) ?? (cell.state === "held" ? "Held back until its checks pass." : "No value exists at these assumptions.")}</StateNote>;
  } else {
    value = formatPrice(storedValue, currency);
    context = cell.label && cell.label !== SCENARIO_LABEL ? <Qualifier>{cell.label}</Qualifier> : undefined;
  }

  return (
    <div className="grid gap-4 p-3 md:grid-cols-3">
      <p className="text-data text-ink-2 md:col-span-3">
        {baseline
          ? `Starting grid steps are closest to the stored baseline assumptions. ${baselineNote}`
          : "Starting grid steps are the middle available steps."} Choose any available combination.
      </p>
      <Field id="scenario-growth" label="Revenue growth a year, years 1 to 5" value={growth} options={list(options.growth)} onChange={setGrowth} />
      <Field id="scenario-margin" label="EBIT margin" value={margin} options={list(options.margin)} onChange={setMargin} />
      <Field id="scenario-wacc" label="Cost of capital (WACC)" value={wacc} options={list(options.wacc)} onChange={setWacc} />
      <p className="text-meta text-ink-2 md:col-span-3">{terminal ? <>Terminal growth: {formatFraction(terminal.value, 2)} (set equal to the risk-free rate; {visitorText(terminal.source)}{terminal.asOf ? `, as of ${formatDate(terminal.asOf)}` : ""}). Growth moves to this rate in years 6 to 10.</> : "Terminal growth assumption is unavailable for this stored grid."} {terminal && "The selected EBIT margin stays constant, and the terminal return on capital equals the selected WACC."}</p>
      <div className="md:col-span-3" aria-live="polite">
        <Stat className="px-0" label={SCENARIO_LABEL} value={value} unit={storedValue !== null ? "per share" : undefined} context={context} asOf={calendarDate(cell?.as_of) ? `Grid price date ${formatDate(cell?.as_of)}` : undefined} />
      </div>
    </div>
  );
}
