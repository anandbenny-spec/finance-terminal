// The IPO list's read keeps the row-limit guard (CLAUDE.md §6): a list is read whole against its exact count or not at all.
// A failed field policy leaves policies null (the page answers 404). A failed list keeps the policies (the page can say so).
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fakeClient, type Row, type Store } from "@/tests/fake-postgrest";
import { IncompleteReadError } from "@/lib/queries/read";

const state = vi.hoisted(() => ({ profiles: [] as unknown[], store: {} as Store, client: true }));
vi.mock("next/cache", () => ({ cacheLife: (p: unknown) => state.profiles.push(p), cacheTag: () => undefined }));
vi.mock("@/lib/supabase/public", () => ({ publicClient: () => (state.client ? fakeClient(state.store).db : null) }));
vi.spyOn(console, "error").mockImplementation(() => undefined);

const { readIpos, readIpoPage } = await import("@/lib/queries/ipo");

function row(i: number): Row {
  return {
    slug: `ipo-${String(i).padStart(4, "0")}`,
    company: `Company ${i}`,
    symbol: null,
    status: "listed",
    open_date: "2024-01-01",
    close_date: "2024-01-03",
    listing_date: "2024-01-10",
    price_low: 100,
    price_high: 120,
    issue_price: 120,
    lot_size: 15,
    issue_rupees: 5_000_000_000,
    industry: "Banks",
    total_times: 1.5,
    times_derived: false,
    book_state: "final",
    book_as_on: null,
    listing_gain_open: null,
    listing_gain_close: null,
    listing_note: null,
    return_listing: null,
    return_issue: null,
    return_date: null,
    excess_nifty_ipo: null,
    excess_nifty_50: null,
    return_note: null,
    now_symbol: null,
    last_traded: null,
  };
}

const SHOWN = [{ field_key: "site.ipo", status: "shown", label: null }];

describe("readIpos", () => {
  it("reads every row whole against the exact count when the view holds more than one request (1,200)", async () => {
    const { db, seen } = fakeClient({ ipos: Array.from({ length: 1200 }, (_, i) => row(i)) });
    const rows = await readIpos(db);
    expect(rows).toHaveLength(1200);
    expect(new Set(rows.map((r) => r.slug)).size).toBe(1200);
    const pages = seen.filter((s) => s.view === "ipos");
    expect(pages.length).toBeGreaterThan(1);
    expect(pages.every((s) => s.countExact)).toBe(true);
    expect(pages.map((s) => s.params.get("order"))).toEqual(["slug.asc", "slug.asc"]);
    expect(pages.map((s) => Number(s.params.get("offset")))).toEqual([0, 1000]);
  });

  it("throws, never returns a cut list, when the view can't be read", async () => {
    const { db } = fakeClient({});
    await expect(readIpos(db)).rejects.toBeInstanceOf(IncompleteReadError);
  });
});

describe("readIpoPage", () => {
  beforeEach(() => {
    state.profiles = [];
    state.client = true;
    state.store = {};
  });

  it("returns the rows when the field policy and the list both read", async () => {
    state.store = { field_policy: SHOWN, ipos: [row(1)] };
    const out = await readIpoPage();
    expect(out.ok).toBe(true);
    if (!out.ok) return;
    expect(out.rows.map((r) => r.slug)).toEqual(["ipo-0001"]);
    expect(out.policies).toEqual(SHOWN);
    expect(state.profiles).toEqual(["minutesNoExpire"]);
  });

  it("leaves policies null when the field policy can't be read", async () => {
    state.store = { ipos: [row(1)] };
    const out = await readIpoPage();
    expect(out).toMatchObject({ ok: false, policies: null });
    expect(state.profiles.at(-1)).toBe("failedRead");
  });

  it("keeps the policies when the list can't be read", async () => {
    state.store = { field_policy: SHOWN };
    const out = await readIpoPage();
    expect(out.ok).toBe(false);
    if (out.ok) return;
    expect(out.policies).toEqual(SHOWN);
    expect(state.profiles.at(-1)).toBe("failedRead");
  });

  it("leaves policies null, without failedRead, when this build has no Data API", async () => {
    state.client = false;
    const out = await readIpoPage();
    expect(out).toMatchObject({ ok: false, policies: null });
    expect(state.profiles).not.toContain("failedRead");
  });
});
