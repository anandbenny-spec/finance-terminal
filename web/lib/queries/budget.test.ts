// What /budget reads: the view is not read while the page is hidden, a failed field policy leaves policies null (the
// page answers 404), a failed read of the rows keeps the policies, and the rows are read whole against their count.
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { BudgetRow } from "@/lib/queries/api";
import { fakeClient, type Row, type Store } from "@/tests/fake-postgrest";

const state = vi.hoisted(() => ({ store: {} as Store, seen: [] as { view: string }[] }));
vi.mock("next/cache", () => ({ cacheLife: () => undefined, cacheTag: () => undefined }));
vi.mock("@/lib/supabase/public", () => ({
  publicClient: () => {
    const client = fakeClient(state.store);
    state.seen = client.seen;
    return client.db;
  },
}));
vi.spyOn(console, "error").mockImplementation(() => undefined);

const { readBudgetPage } = await import("@/lib/queries/budget");

// Every column the query asks for: the fake refuses one that the view lacks, as the Data API does.
const row = (i: number): Row => {
  const line: BudgetRow = {
    budget_year: "2098-99",
    kind: "ministry",
    line: `line-${String(i).padStart(4, "0")}`,
    position: i,
    be_amount: 2,
    re_amount: 1,
    change: 1,
    change_fraction: 1,
    be_share_of_gdp: null,
    re_share_of_gdp: null,
    be_paper: "Expenditure Budget",
    be_page: 1,
    be_last_page: 1,
    re_paper: "Expenditure Profile",
    re_page: 2,
    re_last_page: 2,
    re_derived: true,
  };
  return line;
};
const policy = (status: string): Row[] => [{ field_key: "site.budget", status, label: null }];
const asked = (view: string) => state.seen.filter((s) => s.view === view).length;

describe("readBudgetPage", () => {
  beforeEach(() => {
    state.store = {};
  });

  it("does not read the view while the page is hidden", async () => {
    for (const policies of [[], policy("hidden")]) {
      state.store = { field_policy: policies, budget: [row(1)] };
      const data = await readBudgetPage();
      expect(data).toMatchObject({ ok: true, rows: [] });
      expect(asked("budget")).toBe(0);
    }
  });

  it("reads every row once the page is shown", async () => {
    state.store = { field_policy: policy("shown"), budget: Array.from({ length: 1200 }, (_, i) => row(i)) };
    const data = await readBudgetPage();
    expect(data.ok && data.rows.length).toBe(1200);
  });

  it("keeps the policies when the rows can't be read, and none when the policy can't", async () => {
    state.store = { field_policy: policy("shown") };
    expect(await readBudgetPage()).toMatchObject({ ok: false, policies: policy("shown") });
    state.store = { budget: [row(1)] };
    expect(await readBudgetPage()).toMatchObject({ ok: false, policies: null });
  });
});
