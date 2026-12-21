// Exercise the real ScenarioControls state setters and re-render after each selection without adding a DOM dependency.
// The Radix presentation layer is replaced here with controlled test fields; keyboard/focus behavior is not tested.
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { ScenarioControls } from "@/components/company/valuation/ScenarioControls";
import { gridOptions } from "@/lib/equity/valuation";
import { grid } from "@/tests/valuation-rows";

const state = vi.hoisted(() => ({ active: false, cursor: 0, values: [] as string[], select: new Map<string, (v: string) => void>() }));
vi.mock("react", async (original) => {
  const react = await original<typeof import("react")>();
  return { ...react, useState: (initial: string) => {
    if (!state.active) return react.useState(initial);
    const i = state.cursor++;
    state.values[i] ??= initial;
    return [state.values[i], (value: string) => { state.values[i] = value; }];
  } };
});
vi.mock("@/components/ui/select", () => ({
  Select: ({ children, onValueChange }: { children: ReactNode; onValueChange: (v: string) => void }) => {
    // Field order is growth, margin, WACC; the only select instances in ScenarioControls.
    state.select.set(["growth", "margin", "wacc"][state.select.size], onValueChange);
    return <>{children}</>;
  },
  SelectTrigger: ({ children }: { children: ReactNode }) => <>{children}</>,
  SelectValue: ({ children }: { children: ReactNode }) => <>{children}</>,
  SelectContent: () => null,
  SelectItem: () => null,
}));

const initial = { growth: 0.075, margin: 0.2412, wacc: 0.11668682784 };
const rows = grid();
function render(cells = rows) {
  state.cursor = 0;
  state.select.clear();
  state.active = true;
  // Invoke only this component with the isolated hook harness, then render its real child components normally.
  let tree;
  try {
    tree = ScenarioControls({ rows: cells, options: gridOptions(rows), initial, currency: "INR" });
  } finally {
    state.active = false;
  }
  return renderToStaticMarkup(tree);
}

describe("selecting a stored scenario", () => {
  beforeEach(() => { state.values = []; });
  it("changes each axis while preserving the other selections and reads only the selected stored cell", () => {
    expect(render()).toContain("₹1,111.00");
    state.select.get("growth")!("0.1");
    expect(render()).toContain("₹1,211.00");
    state.select.get("margin")!("0.2112");
    expect(render()).toContain("₹1,201.00");
    state.select.get("wacc")!("0.10668682784");
    expect(render()).toContain("₹1,200.00");
    state.select.get("growth")!("0.075");
    expect(render()).toContain("₹1,100.00");
  });
  it("selects a held cell or a missing combination without falling back to the starting value", () => {
    const selected = rows.map((r) => r.value_per_share === 1211 ? { ...r, state: "held" as const, reason: "Held for checks." } : r);
    expect(render(selected)).toContain("₹1,111.00");
    state.select.get("growth")!("0.1");
    expect(render(selected)).toContain("Held for checks.");
    expect(render(selected)).not.toContain("₹1,211.00");
    expect(render(selected.filter((r) => r.value_per_share !== 1211))).toContain("The stored grid has no value for this combination.");
  });
});
