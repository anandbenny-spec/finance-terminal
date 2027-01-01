// What /budget reads: the view is not read while the page is hidden, a failed field policy leaves policies null (the
// page answers 404), a failed read of the rows keeps the policies, and the rows are read whole against their count.
import { beforeEach, describe, expect, it, vi } from "vitest";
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

const row = (i: number): Row => ({ budget_year: "2098-99", line: `line-${String(i).padStart(4, "0")}`, kind: "ministry", position: i });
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
