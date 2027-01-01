// "Bank margins through rate cycles": the gate (no row, no panel and nothing read), every figure from an api view's row,
// the proxy labelled, a held or missing quarter saying why, and no wording that says a rate moved a margin. Test rows,
// not real figures.
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BankMarginsPanel, BankMarginsTable, chartSeries } from "@/components/company/BankMarginsPanel";
import { BANK_MARGINS_FIELD, bankMargins, bankMarginsShown, missingByReason, NO_FIGURE, niftyBanks, rbiCycles, repoOn } from "@/lib/equity/bank-margins";
import type { CompanyMetricRow, FieldPolicyRow, PolicyRateSettingRow, RateCycleRow, ScreenerRow } from "@/lib/queries/api";
import { readBankMargins, type BankMarginsData } from "@/lib/queries/bank-margins";
import type { EquityDb } from "@/lib/queries/equity";
import type { SectorPageData } from "@/lib/queries/rate";
import { bannedWordsIn } from "@/tests/banned-words";
import { fakeClient, type Store } from "@/tests/fake-postgrest";

let margins: BankMarginsData;
const sector: SectorPageData = { ok: false, readAt: "2027-01-01T09:00:00.000Z" };
vi.mock("@/lib/queries/bank-margins", async (orig) => ({ ...(await orig<typeof import("@/lib/queries/bank-margins")>()), readBankMarginsPanel: () => Promise.resolve(margins) }));
vi.mock("@/lib/queries/rate", async (orig) => ({ ...(await orig<typeof import("@/lib/queries/rate")>()), readSectorPage: () => Promise.resolve(sector) }));
vi.mock("@/lib/queries/shell", () => ({ readFreshness: () => Promise.resolve({ ok: false }) }));

const route = await import("@/app/screener/rate-decisions/page");
const text = (markup: string) => markup.replace(/<span class="sr-only">[^<]*<\/span>/g, "").replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
const render = async (): Promise<string> => {
  const el = route.default({ params: Promise.resolve({}), searchParams: Promise.resolve({}) } as Parameters<typeof route.default>[0]);
  const child = (el as { props: { children: { type: (p: unknown) => Promise<unknown>; props: unknown } } }).props.children;
  return renderToStaticMarkup((await child.type(child.props)) as React.ReactElement);
};

const CAUSAL = /\b(because|caused|causes|led to|due to|drove|drives|thanks to|as a result|boosted|squeezed|hurt|helped)\b/i;

const shown = (status: FieldPolicyRow["status"]): FieldPolicyRow[] => [{ field_key: BANK_MARGINS_FIELD, status, label: null }];

function company(over: Partial<ScreenerRow>): ScreenerRow {
  return { slug: "alpha", name: "Alpha Bank", short_name: "Alpha", market: "IN", peer_group_key: "banks", index_slugs: ["nifty-50"], ...over } as ScreenerRow;
}
function metric(over: Partial<CompanyMetricRow>): CompanyMetricRow {
  return {
    slug: "alpha", metric_key: "nim_proxy", basis: "standalone", period_kind: "quarter", period_end: "2025-03-31", value: 0.0336, state: "value",
    held_reason: null, label_kind: "proxy, annualised", source_key: "nse", ...over,
  } as CompanyMetricRow;
}
function repo(decision_date: string, value_pct: number): PolicyRateSettingRow {
  return { meeting_slug: `mpc-${decision_date}`, bank: "RBI", decision_date, instrument: "repo", value_pct, change_bps: -25 };
}
function cycle(over: Partial<RateCycleRow>): RateCycleRow {
  return {
    bank: "rbi", bank_name: "Reserve Bank of India", cycle_slug: "rbi-easing-2025-02", direction: "easing", first_decision_on: "2025-02-07",
    last_decision_on: "2025-06-06", status: "ended", moves: 3, total_change_bps: -100, rule_version: 1, ...over,
  };
}

const SETTINGS = [repo("2024-12-06", 6.5), repo("2025-02-07", 6.25), repo("2025-04-09", 6.0), repo("2025-06-06", 5.5)];
const METRICS = [
  metric({ period_end: "2024-12-31", value: 0.033 }),
  metric({}),
  metric({ period_end: "2025-06-30", value: null, state: "held", held_reason: "Held back until its checks pass." }),
  metric({ slug: "beta", period_end: "2024-12-31", value: 0.041 }),
  metric({ slug: "beta" }),
];
const BANKS = [{ slug: "alpha", name: "Alpha" }, { slug: "beta", name: "Beta" }];

describe("the gate", () => {
  it("shows only with a shown or labelled row of its own", () => {
    expect(bankMarginsShown([])).toBe(false);
    expect(bankMarginsShown(shown("hidden"))).toBe(false);
    expect(bankMarginsShown([{ field_key: "equity.nim_proxy", status: "shown", label: null }])).toBe(false);
    expect(bankMarginsShown(shown("shown"))).toBe(true);
    expect(bankMarginsShown(shown("labelled"))).toBe(true);
  });

  const client = (store: Store) => {
    const { db, seen } = fakeClient(store);
    return { db: db as EquityDb, seen };
  };
  const store = (field_policy: FieldPolicyRow[]): Store => ({
    field_policy: field_policy as unknown as Store[string],
    screener: [company({}), company({ slug: "beta", short_name: "Beta" }), company({ slug: "it", peer_group_key: "it" })] as unknown as Store[string],
    company_metrics: METRICS as unknown as Store[string],
    policy_rate_settings: SETTINGS as unknown as Store[string],
    rate_cycles: [cycle({})] as unknown as Store[string],
  });

  it("reads the field policy and nothing else while there is no row", async () => {
    const { db, seen } = client(store([{ field_key: "equity.nim_proxy", status: "shown", label: null }]));
    expect((await readBankMargins(db, "2027-01-01T09:00:00.000Z")).shown).toBe(false);
    expect(seen.map((r) => r.view)).toEqual(["field_policy"]);
  });

  it("reads each figure from an api view once the row is there", async () => {
    const { db, seen } = client(store(shown("shown")));
    const data = await readBankMargins(db, "2027-01-01T09:00:00.000Z");
    expect(data.shown && data.ok).toBe(true);
    if (!data.shown || !data.ok) return;
    expect(data.banks.map((b) => b.slug)).toEqual(["alpha", "beta"]);
    expect(data.banks[0].rows.map((r) => [r.quarterEnd, r.margin, r.repo])).toEqual([
      ["2024-12-31", 0.033, 6.5],
      ["2025-03-31", 0.0336, 6.25],
      ["2025-06-30", null, 5.5],
    ]);
    expect(data.sources).toEqual(["Source: NSE", "Source: Reserve Bank of India"]);
    expect(new Set(seen.map((r) => r.view))).toEqual(new Set(["field_policy", "screener", "company_metrics", "policy_rate_settings", "rate_cycles"]));
  });

  it("puts no panel on the page while hidden, and the panel when shown", async () => {
    margins = { shown: false, ok: true, readAt: "2027-01-01T09:00:00.000Z" };
    expect(text(await render())).not.toContain("Bank Margins Through Rate Cycles");
    margins = { shown: true, ok: false, readAt: "2027-01-01T09:00:00.000Z" };
    expect(text(await render())).toContain("Bank Margins Through Rate Cycles");
  });
});

describe("the figures", () => {
  it("takes the Nifty 50's banks only", () => {
    const rows = [company({}), company({ slug: "it", peer_group_key: "it" }), company({ slug: "small", index_slugs: ["nifty-200"] }), company({ slug: "us", market: "US" })];
    expect(niftyBanks(rows)).toEqual([{ slug: "alpha", name: "Alpha" }]);
  });

  it("takes the repo rate in force on the day", () => {
    expect(repoOn(SETTINGS, "2025-02-07")).toBe(6.25);
    expect(repoOn(SETTINGS, "2025-02-06")).toBe(6.5);
    expect(repoOn(SETTINGS, "2024-01-01")).toBeNull();
  });

  it("says why a held or missing quarter has no figure", () => {
    const [alpha, beta] = bankMargins(BANKS, METRICS, SETTINGS);
    expect(alpha.rows[2]).toMatchObject({ margin: null, marginState: "held", marginReason: "Held back until its checks pass." });
    expect(beta.rows[2]).toMatchObject({ margin: null, marginState: "missing", marginReason: NO_FIGURE });
    expect(missingByReason(beta.rows)).toEqual([{ what: "Margin proxy", reason: NO_FIGURE, quarters: ["2025-06-30"] }]);
  });

  it("keeps only the cycles inside the quarters shown, and says when they are held", () => {
    const old = cycle({ cycle_slug: "rbi-tightening-2022-05", direction: "tightening", first_decision_on: "2022-05-04", last_decision_on: "2023-02-08" });
    const now = cycle({ cycle_slug: "rbi-tightening-2026-10", direction: "tightening", first_decision_on: "2026-10-07", last_decision_on: null, status: "ongoing" });
    const fed = cycle({ bank: "fed", cycle_slug: "fed-easing-2025" });
    const slugs = (to: string) => rbiCycles([old, now, cycle({}), fed], "2024-12-31", to).cycles.map((c) => c.slug);
    // A cycle that began after the last quarter shown isn't "in these quarters" (seen in the 375 px check, 1 Jan 2027).
    expect(slugs("2026-09-30")).toEqual(["rbi-easing-2025-02"]);
    expect(slugs("2026-12-31")).toEqual(["rbi-easing-2025-02", "rbi-tightening-2026-10"]);
    expect(rbiCycles([cycle({ direction: null })], "2024-12-31", "2026-09-30")).toEqual({ cycles: [], held: true });
  });

  it("draws the repo rate and the proxy in percent, leaving a missing quarter out", () => {
    const [alpha] = bankMargins(BANKS, METRICS, SETTINGS);
    const [rate, margin] = chartSeries(alpha.rows);
    expect(rate.data).toHaveLength(3);
    expect(margin.data).toEqual([{ time: "2024-12-31", value: 0.033 * 100 }, { time: "2025-03-31", value: 0.0336 * 100 }]);
  });
});

describe("the panel", () => {
  const data = () => bankMargins(BANKS, METRICS, SETTINGS);
  beforeEach(() => {
    margins = { shown: false, ok: true, readAt: "2027-01-01T09:00:00.000Z" };
  });
  const panel = (cyclesHeld = false) =>
    text(renderToStaticMarkup(<BankMarginsPanel banks={data()} cycles={rbiCycles([cycle({})], "2024-12-31", "2025-06-30").cycles} cyclesHeld={cyclesHeld} footer="Source: NSE · Source: Reserve Bank of India" />));

  it("labels the proxy, gives the held reason in words, lists the cycle and offers the table", () => {
    const out = panel();
    expect(out).toContain("proxy, annualised");
    expect(out).toContain("Margin proxy not shown for 30 Jun 2025: Held back until its checks pass.");
    expect(out).toContain("Easing, 7 Feb 2025 to 6 Jun 2025: 3 moves, −100 bps in all");
    expect(out).toContain("can differ from the margin a bank publishes");
    expect(renderToStaticMarkup(<BankMarginsPanel banks={data()} cycles={[]} cyclesHeld={false} footer={null} />)).toContain('aria-label="View as table"');
    expect(panel(true)).toContain("Rate cycles are held back until their checks pass.");
  });

  it("says nothing about a rate causing a change, and uses no verdict word", () => {
    const out = panel();
    expect(out).not.toMatch(CAUSAL);
    expect(bannedWordsIn(out)).toEqual([]);
  });

  it("tables each quarter newest first", () => {
    const out = text(renderToStaticMarkup(<BankMarginsTable bank={data()[0]} />));
    expect(out).toMatch(/30 Jun 2025 Held 5\.50 31 Mar 2025 3\.36 6\.25 31 Dec 2024 3\.30 6\.50/);
  });

  it("says so when no figure is published", () => {
    expect(text(renderToStaticMarkup(<BankMarginsPanel banks={[]} cycles={[]} cyclesHeld={false} footer={null} />))).toContain("No bank margin figures are published yet.");
  });
});
