// The IPO list's read keeps the row-limit guard (CLAUDE.md §6): a list is read whole against its exact count or not at all.
// A failed field policy leaves policies null (the page answers 404). A failed list keeps the policies (the page can say so).
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fakeClient, type Row, type Store } from "@/tests/fake-postgrest";
import { IncompleteReadError } from "@/lib/queries/read";

const state = vi.hoisted(() => ({ profiles: [] as unknown[], store: {} as Store, client: true }));
vi.mock("next/cache", () => ({ cacheLife: (p: unknown) => state.profiles.push(p), cacheTag: () => undefined }));
vi.mock("@/lib/supabase/public", () => ({ publicClient: () => (state.client ? fakeClient(state.store).db : null) }));
vi.spyOn(console, "error").mockImplementation(() => undefined);

const { readIpos, readIpoPage, readIpoPrices, readIpoGate, readIpoExists, readIpoName, readIpoDetail, readIpoStatRows, readIpoStats, readIpoPipelineRows, readIpoPipeline, readIpoHorizonRows, readIpoLeadRows, readIpoYearRows, readIpoYears } = await import("@/lib/queries/ipo");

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

function price(i: number): Row {
  return {
    slug: "orklaindia",
    trade_date: `2020-01-${String((i % 28) + 1).padStart(2, "0")}`,
    close: 100 + i,
    is_weekly: i % 2 === 1,
    rel: 100 + i / 10,
    nifty_ipo_rel: i % 5 === 0 ? null : 100,
    nifty_50_rel: 100,
  };
}

const DETAIL: Row = {
  ...row(1),
  slug: "orklaindia",
  company: "Orkla India",
  isin: "INE000A00000",
  exchanges: ["NSE", "BSE"],
  registrar: "Link Intime",
  lead_managers: "Acme Capital",
  face_value: 1,
  split_kind: "both",
  fresh_shares: 1000,
  fresh_rupees: null,
  ofs_shares: null,
  ofs_rupees: 500_000_000,
  allotment_date: "2024-01-08",
  refund_date: null,
  demat_date: null,
  prospectus_url: "https://example.test/prospectus",
  prospectus_source: "NSE",
  company_slug: "orkla",
};

describe("readIpoPrices", () => {
  it("reads every close when the issue has more than one request (1,200)", async () => {
    const { db, seen } = fakeClient({ ipo_prices: Array.from({ length: 1200 }, (_, i) => price(i)) });
    const rows = await readIpoPrices(db, "orklaindia");
    expect(rows).toHaveLength(1200);
    const pages = seen.filter((s) => s.view === "ipo_prices");
    expect(pages.length).toBeGreaterThan(1);
    expect(pages.every((s) => s.countExact)).toBe(true);
    expect(pages.map((s) => s.params.get("order"))).toEqual(["trade_date.asc,is_weekly.asc", "trade_date.asc,is_weekly.asc"]);
    expect(pages.map((s) => Number(s.params.get("offset")))).toEqual([0, 1000]);
    expect(pages.every((s) => s.params.get("slug") === "eq.orklaindia")).toBe(true);
  });
});

describe("the issue page's reads", () => {
  beforeEach(() => {
    state.profiles = [];
    state.client = true;
    state.store = {};
  });

  it("returns the policy, or null when it can't be read, and does not mark a missing client as a failed read", async () => {
    state.store = { field_policy: SHOWN };
    await expect(readIpoGate()).resolves.toEqual(SHOWN);
    expect(state.profiles).toEqual(["minutesNoExpire"]);

    state.profiles = [];
    state.store = {};
    await expect(readIpoGate()).resolves.toBeNull();
    expect(state.profiles.at(-1)).toBe("failedRead");

    state.profiles = [];
    state.client = false;
    await expect(readIpoGate()).resolves.toBeNull();
    expect(state.profiles).toEqual(["minutesNoExpire"]);
  });

  it("says whether the slug exists, and null when the read fails", async () => {
    state.store = { ipo: [DETAIL] };
    await expect(readIpoExists("orklaindia")).resolves.toBe(true);
    await expect(readIpoName("orklaindia")).resolves.toBe("Orkla India");
    await expect(readIpoExists("other")).resolves.toBe(false);
    await expect(readIpoName("other")).resolves.toBeNull();

    state.profiles = [];
    state.store = {};
    await expect(readIpoExists("orklaindia")).resolves.toBeNull();
    expect(state.profiles.at(-1)).toBe("failedRead");

    state.profiles = [];
    state.client = false;
    await expect(readIpoExists("orklaindia")).resolves.toBeNull();
    await expect(readIpoName("orklaindia")).resolves.toBeNull();
    expect(state.profiles).not.toContain("failedRead");
  });

  it("returns the issue, its book, its returns and every price", async () => {
    state.store = {
      ipo: [DETAIL],
      ipo_subscription: [
        {
          slug: "orklaindia",
          book_date: "2024-01-03",
          as_on: null,
          is_final: true,
          sort: 1,
          category: "rii",
          label: "Retail Individual Investors(RIIs)",
          offered: 100,
          bid: 200,
          times: 2,
          times_derived: false,
        },
      ],
      ipo_returns: [
        {
          slug: "orklaindia",
          base: "listing_close",
          on_date: "2024-02-10",
          horizon: "m1",
          state: "ok",
          value: 0.1,
          nifty_ipo: 0.02,
          nifty_50: 0.01,
          excess_nifty_ipo: 0.08,
          excess_nifty_50: 0.09,
        },
      ],
      ipo_prices: Array.from({ length: 1200 }, (_, i) => price(i)),
    };
    const out = await readIpoDetail("orklaindia");
    expect(out.ok).toBe(true);
    if (!out.ok) return;
    expect(out.detail.company).toBe("Orkla India");
    expect(out.subscription.map((r) => r.label)).toEqual(["Retail Individual Investors(RIIs)"]);
    expect(out.returns).toHaveLength(1);
    expect(out.prices).toHaveLength(1200);
    expect(state.profiles).toEqual(["minutesNoExpire"]);
  });

  it("keeps a failed detail read as a failure, and a missing row as a miss without the failure profile", async () => {
    state.store = { ipo: [DETAIL] };
    const failed = await readIpoDetail("orklaindia");
    expect(failed.ok).toBe(false);
    expect(state.profiles.at(-1)).toBe("failedRead");

    state.profiles = [];
    state.store = { ipo: [], ipo_subscription: [], ipo_returns: [], ipo_prices: [] };
    const missing = await readIpoDetail("orklaindia");
    expect(missing.ok).toBe(false);
    expect(state.profiles).toEqual(["minutesNoExpire"]);
  });
});

function stat(i: number): Row {
  return {
    kind: i % 2 === 0 ? "year" : "bucket",
    key: String(2000 + i),
    sort: i,
    issues: i + 1,
    money: i * 10_000_000,
    money_issues: i,
    n_gain: 5,
    median_open: 0.1,
    median_close: 0.05,
    share_below_open: 0.2,
    share_below_close: 0.3,
  };
}

function pipeline(i: number): Row {
  return {
    as_on: "2026-10-16",
    section: "under_process",
    position: i,
    company: `Company ${String(i).padStart(4, "0")}`,
    lead_manager: "Alpha",
    issue_type: "Fresh",
    received_on: "2026-01-02",
    last_text: null,
    last_on: "2026-02-03",
    pdf_url: "https://www.sebi.gov.in/example.pdf",
  };
}

describe("readIpoStatRows", () => {
  it("reads every row whole against the exact count when the view holds more than one request (1,200)", async () => {
    const { db, seen } = fakeClient({ ipo_stats: Array.from({ length: 1200 }, (_, i) => stat(i)) });
    const rows = await readIpoStatRows(db);
    expect(rows).toHaveLength(1200);
    const pages = seen.filter((s) => s.view === "ipo_stats");
    expect(pages.length).toBeGreaterThan(1);
    expect(pages.every((s) => s.countExact)).toBe(true);
    expect(pages.map((s) => s.params.get("order"))).toEqual(["kind.asc,sort.asc,key.asc", "kind.asc,sort.asc,key.asc"]);
    expect(pages.map((s) => Number(s.params.get("offset")))).toEqual([0, 1000]);
    expect(pages[0]?.params.get("select")).toBe(
      "kind,key,sort,issues,money,money_issues,n_gain,median_open,median_close,share_below_open,share_below_close",
    );
  });

  it("throws, never returns a cut list, when the view can't be read", async () => {
    const { db } = fakeClient({});
    await expect(readIpoStatRows(db)).rejects.toBeInstanceOf(IncompleteReadError);
  });
});

describe("readIpoStats", () => {
  beforeEach(() => {
    state.profiles = [];
    state.client = true;
    state.store = {};
  });

  it("returns the rows when the view reads", async () => {
    state.store = { ipo_stats: [stat(1)] };
    const out = await readIpoStats();
    expect(out.ok).toBe(true);
    if (!out.ok) return;
    expect(out.rows).toHaveLength(1);
    expect(state.profiles).toEqual(["minutesNoExpire"]);
  });

  it("is a failure, kept on failedRead, when the view can't be read", async () => {
    const out = await readIpoStats();
    expect(out.ok).toBe(false);
    expect(state.profiles.at(-1)).toBe("failedRead");
  });

  it("is a failure without failedRead when this build has no Data API", async () => {
    state.client = false;
    const out = await readIpoStats();
    expect(out.ok).toBe(false);
    expect(state.profiles).not.toContain("failedRead");
  });
});

describe("readIpoPipelineRows", () => {
  it("reads a 120-row pipeline in one request and a longer one across pages", async () => {
    const short = fakeClient({ ipo_pipeline: Array.from({ length: 120 }, (_, i) => pipeline(i)) });
    expect(await readIpoPipelineRows(short.db)).toHaveLength(120);
    expect(short.seen.filter((s) => s.view === "ipo_pipeline")).toHaveLength(1);

    const { db, seen } = fakeClient({ ipo_pipeline: Array.from({ length: 1200 }, (_, i) => pipeline(i)) });
    const rows = await readIpoPipelineRows(db);
    expect(rows).toHaveLength(1200);
    const pages = seen.filter((s) => s.view === "ipo_pipeline");
    expect(pages.length).toBeGreaterThan(1);
    expect(pages.every((s) => s.countExact)).toBe(true);
    expect(pages.map((s) => s.params.get("order"))).toEqual(["section.asc,position.asc,company.asc", "section.asc,position.asc,company.asc"]);
    expect(pages.map((s) => Number(s.params.get("offset")))).toEqual([0, 1000]);
    expect(pages[0]?.params.get("select")).toBe("as_on,section,position,company,lead_manager,issue_type,received_on,last_text,last_on,pdf_url");
  });

  it("throws, never returns a cut list, when the view can't be read", async () => {
    const { db } = fakeClient({});
    await expect(readIpoPipelineRows(db)).rejects.toBeInstanceOf(IncompleteReadError);
  });
});

describe("readIpoPipeline", () => {
  beforeEach(() => {
    state.profiles = [];
    state.client = true;
    state.store = {};
  });

  it("returns the rows when the view reads", async () => {
    state.store = { ipo_pipeline: [pipeline(1)] };
    const out = await readIpoPipeline();
    expect(out.ok).toBe(true);
    if (!out.ok) return;
    expect(out.rows[0]?.company).toBe("Company 0001");
    expect(state.profiles).toEqual(["minutesNoExpire"]);
  });

  it("is a failure, kept on failedRead, when the view can't be read", async () => {
    const out = await readIpoPipeline();
    expect(out.ok).toBe(false);
    expect(state.profiles.at(-1)).toBe("failedRead");
  });

  it("is a failure without failedRead when this build has no Data API", async () => {
    state.client = false;
    const out = await readIpoPipeline();
    expect(out.ok).toBe(false);
    expect(state.profiles).not.toContain("failedRead");
  });
});

function horizon(i: number): Row {
  return {
    key: i % 2 === 0 ? "all" : String(2016 + (i % 9)),
    sort: i,
    year: (i % 5) + 1,
    issues: 10 + i,
    n: 8 + i,
    ended: i % 3,
    mean: 0.2,
    median: 0.1,
    median_nifty_50: 0.05,
    median_excess: 0.04,
    share_ahead: 0.6,
    share_below_listing: 0.2,
    share_below_issue: 0.3,
  };
}

function lead(i: number): Row {
  return {
    group: i % 2 === 0 ? "ahead" : "behind",
    year: (i % 4) + 2,
    n: 20 + i,
    ended: 0,
    share_ahead: 0.5,
    median_excess: 0.02,
  };
}

function yearRow(i: number): Row {
  return {
    slug: `ipo-${String(i).padStart(4, "0")}`,
    company: `Company ${i}`,
    symbol: null,
    now_symbol: null,
    listing_date: "2020-01-15",
    industry: "Banks",
    issue_price: 100,
    listing_close: 120,
    last_traded: null,
    note: null,
    years: [],
  };
}

describe("readIpoHorizonRows", () => {
  it("reads every row whole against the exact count when the view holds more than one request (1,200)", async () => {
    const { db, seen } = fakeClient({ ipo_horizon_stats: Array.from({ length: 1200 }, (_, i) => horizon(i)) });
    const rows = await readIpoHorizonRows(db);
    expect(rows).toHaveLength(1200);
    const pages = seen.filter((s) => s.view === "ipo_horizon_stats");
    expect(pages.length).toBeGreaterThan(1);
    expect(pages.every((s) => s.countExact)).toBe(true);
    expect(pages.map((s) => s.params.get("order"))).toEqual(["key.asc,year.asc,sort.asc", "key.asc,year.asc,sort.asc"]);
    expect(pages.map((s) => Number(s.params.get("offset")))).toEqual([0, 1000]);
    expect(pages[0]?.params.get("select")).toBe(
      "key,sort,year,issues,n,ended,mean,median,median_nifty_50,median_excess,share_ahead,share_below_listing,share_below_issue",
    );
  });

  it("throws, never returns a cut list, when the view can't be read", async () => {
    const { db } = fakeClient({});
    await expect(readIpoHorizonRows(db)).rejects.toBeInstanceOf(IncompleteReadError);
  });
});

describe("readIpoLeadRows", () => {
  it("reads every row whole against the exact count, ordered by group then year", async () => {
    const { db, seen } = fakeClient({ ipo_lead: Array.from({ length: 1200 }, (_, i) => lead(i)) });
    const rows = await readIpoLeadRows(db);
    expect(rows).toHaveLength(1200);
    const pages = seen.filter((s) => s.view === "ipo_lead");
    expect(pages.length).toBeGreaterThan(1);
    expect(pages.every((s) => s.countExact)).toBe(true);
    expect(pages.map((s) => s.params.get("order"))).toEqual(["group.asc,year.asc", "group.asc,year.asc"]);
    expect(pages.map((s) => Number(s.params.get("offset")))).toEqual([0, 1000]);
    expect(pages[0]?.params.get("select")).toBe("group,year,n,ended,share_ahead,median_excess");
  });

  it("throws, never returns a cut list, when the view can't be read", async () => {
    const { db } = fakeClient({});
    await expect(readIpoLeadRows(db)).rejects.toBeInstanceOf(IncompleteReadError);
  });
});

describe("readIpoYearRows", () => {
  it("reads every row whole against the exact count, ordered by slug, and keeps the years list", async () => {
    const stored = Array.from({ length: 1200 }, (_, i) => yearRow(i));
    stored[3] = { ...yearRow(3), years: [{ year: 5, on_date: null, state: "pending", value: null, from_issue: null, nifty_50: null, excess_nifty_50: null }] };
    const { db, seen } = fakeClient({ ipo_years: stored });
    const rows = await readIpoYearRows(db);
    expect(rows).toHaveLength(1200);
    expect(rows.find((row) => row.slug === "ipo-0003")?.years).toEqual([
      { year: 5, on_date: null, state: "pending", value: null, from_issue: null, nifty_50: null, excess_nifty_50: null },
    ]);
    const pages = seen.filter((s) => s.view === "ipo_years");
    expect(pages.length).toBeGreaterThan(1);
    expect(pages.every((s) => s.countExact)).toBe(true);
    expect(pages.map((s) => s.params.get("order"))).toEqual(["slug.asc", "slug.asc"]);
    expect(pages.map((s) => Number(s.params.get("offset")))).toEqual([0, 1000]);
    expect(pages[0]?.params.get("select")).toBe("slug,company,symbol,now_symbol,listing_date,industry,issue_price,listing_close,last_traded,note,years");
  });

  it("throws, never returns a cut list, when the view can't be read", async () => {
    const { db } = fakeClient({});
    await expect(readIpoYearRows(db)).rejects.toBeInstanceOf(IncompleteReadError);
  });
});

describe("readIpoYears", () => {
  beforeEach(() => {
    state.profiles = [];
    state.client = true;
    state.store = {};
  });

  it("returns the three views when each of them reads", async () => {
    state.store = { ipo_horizon_stats: [horizon(1)], ipo_lead: [lead(1)], ipo_years: [yearRow(1)] };
    const out = await readIpoYears();
    expect(out.ok).toBe(true);
    if (!out.ok) return;
    expect(out.horizon).toHaveLength(1);
    expect(out.lead[0]?.group).toBe("behind");
    expect(out.years[0]?.slug).toBe("ipo-0001");
    expect(state.profiles).toEqual(["minutesNoExpire"]);
  });

  it("is a failure, kept on failedRead, when any one view can't be read", async () => {
    state.store = { ipo_lead: [lead(1)], ipo_years: [yearRow(1)] };
    const out = await readIpoYears();
    expect(out.ok).toBe(false);
    expect(state.profiles.at(-1)).toBe("failedRead");
  });

  it("is a failure without failedRead when this build has no Data API", async () => {
    state.client = false;
    const out = await readIpoYears();
    expect(out.ok).toBe(false);
    expect(state.profiles).not.toContain("failedRead");
  });
});
