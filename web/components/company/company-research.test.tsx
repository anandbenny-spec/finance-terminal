// The front page's "Company Research" boxes (Anand, 29 Dec 2026), from the reads to the HTML: the company in each box is
// picked from the rows (the largest by market value with something to show, Indian companies only), a box with nothing to
// show or held back is left out, a failed read says so and leaves the others whole. A fake Data API stands in for
// Supabase, so a column or filter the reads name has to exist. Test rows, not real figures.
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { fakeClient, type Store } from "@/tests/fake-postgrest";
import { COMPANIES, kpiFlag, OPEN, policy, priced, researchStore, segmentFlag, stat, target } from "@/tests/research-rows";
import { TooltipProvider } from "@/components/ui/tooltip";
import { CompanyResearch } from "@/components/company/CompanyResearch";
import { bySize, droppedPick } from "@/lib/equity/research";
import type { FieldPolicyRow, KpiChangeRow, ScreenerRow } from "@/lib/queries/api";

vi.mock("next/cache", () => ({ cacheLife: () => undefined, cacheTag: () => undefined }));
vi.spyOn(console, "error").mockImplementation(() => undefined);

const { readResearch } = await import("@/lib/queries/research");

const NOW = "2026-12-29T03:00:00Z";
const html = (node: ReactNode) => renderToStaticMarkup(<TooltipProvider>{node}</TooltipProvider>);
const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
const read = (store: Store = researchStore()) => readResearch(fakeClient(store).db, NOW);
const draw = async (store?: Store) => {
  const out = html(<CompanyResearch research={await read(store)} freshness={[]} />);
  return { out, t: text(out) };
};
const without = (...keys: string[]): FieldPolicyRow[] => OPEN.filter((p) => !keys.includes(p.field_key));
const headings = (out: string) => [...out.matchAll(/<h3[^>]*>(.*?)<\/h3>/g)].map((m) => text(m[1]));
const ALL = ["What's Priced In", "Guidance Record", "Sectors on Decision Days", "What Stopped Being Reported"];

describe("which company a box names", () => {
  it("is the largest Indian company with something to show, never a dollar one", async () => {
    const r = await read();
    expect(r.pricedIn).toMatchObject({ kind: "ok", data: { company: { slug: "beta" } } });
    expect(r.guidance).toMatchObject({ kind: "ok", data: { company: { slug: "zeta" }, scored: 4 } });
    expect(r.dropped).toMatchObject({ kind: "ok", data: { company: { slug: "gamma" } } });
  });

  it("never ranks a dollar company with the rupee ones, however large its number", async () => {
    const r = await read(researchStore(OPEN, { kpi_changes: [kpiFlag("mega", "dropped"), kpiFlag("gamma", "dropped")] as never }));
    expect(r.dropped).toMatchObject({ kind: "ok", data: { company: { slug: "gamma" } } });
    expect(bySize(COMPANIES as unknown as ScreenerRow[]).map((c) => c.slug)).toEqual(["alpha", "beta", "gamma", "delta", "epsilon", "zeta"]);
  });

  it("picks on \"dropped\" alone, whatever rows it is given", () => {
    const order = bySize(COMPANIES as unknown as ScreenerRow[]);
    expect(droppedPick([kpiFlag("alpha", "missing")] as unknown as KpiChangeRow[], [], OPEN, order)).toBeNull();
  });

  it("lists the three latest scored targets, each with its quote", async () => {
    const r = await read();
    if (r.guidance.kind !== "ok") throw new Error("no guidance box");
    expect(r.guidance.data.rows.map((x) => x.period)).toEqual(["Period to 31 Mar 2026", "Period to 31 Mar 2025", "Period to 31 Mar 2024"]);
    expect(r.guidance.data.rows.every((x) => x.citation !== null)).toBe(true);
  });

  it("needs three scored targets for the guidance box", async () => {
    const r = await read(researchStore(OPEN, { call_guidance: [target("alpha", 4), target("alpha", 5)] as never }));
    expect(r.guidance).toEqual({ kind: "none" });
  });

  it("counts a repeated target once, and leaves revenue growth out (it can be scored against the wrong currency)", async () => {
    const repeated = [target("alpha", 4), target("alpha", 4, { call_slug: "q1-fy27", vintage_date: "2026-07-01" }), target("alpha", 5)];
    const growth = [target("alpha", 3, { metric: "revenue_growth" }), target("alpha", 6, { metric: "revenue_growth" })];
    const r = await read(researchStore(OPEN, { call_guidance: [...repeated, ...growth] as never }));
    expect(r.guidance).toEqual({ kind: "none" });
    // A changed figure for the same period is another target.
    const revised = await read(researchStore(OPEN, { call_guidance: [...repeated, target("alpha", 5, { high: 5 })] as never }));
    expect(revised.guidance).toMatchObject({ kind: "ok", data: { company: { slug: "alpha" }, scored: 3 } });
  });

  it("does not count a metric that is only missing this quarter as stopped", async () => {
    const r = await read(researchStore(OPEN, { kpi_changes: [kpiFlag("beta", "missing")] as never }));
    expect(r.dropped).toEqual({ kind: "none" });
  });

  it("counts a dropped segment only on the latest results on record", async () => {
    const latest = await read(researchStore(OPEN, { kpi_changes: [], segment_changes: [segmentFlag("delta")] as never }));
    expect(latest.dropped).toMatchObject({ kind: "ok", data: { company: { slug: "delta" }, segments: [{ segments_before: ["Old segment"] }] } });
    const older = await read(researchStore(OPEN, { kpi_changes: [], segment_changes: [segmentFlag("delta", { latest_filed_period: "2026-12-31" })] as never }));
    expect(older.dropped).toEqual({ kind: "none" });
  });

  it("takes the sector groups from the RBI's latest kind of decision, over one day", async () => {
    const r = await read();
    expect(r.sectors).toMatchObject({ kind: "ok", data: { decision: "hike", highest: { subjectName: "IT services" }, lowest: { subjectName: "Metals" } } });
    const one = await read(researchStore(OPEN, { rate_decision_stats: [stat("Banks", 0.35)] as never }));
    expect(one.sectors).toEqual({ kind: "none" });
  });

  it("uses a lender's figure, with its own headings, when the lender is the larger company", async () => {
    const { t } = await draw(researchStore(OPEN, { priced_in_lenders: [priced("alpha")] as never }));
    expect(t).toContain("Implied ROE");
    expect(t).toContain("Delivered ROE (5-FY average)");
  });
});

describe("the section", () => {
  it("has the four boxes, each with its company, its way in and its source", async () => {
    const { out, t } = await draw();
    expect(text(/<h2[^>]*>(.*?)<\/h2>/.exec(out)![1])).toContain("Company Research");
    expect(headings(out)).toEqual(ALL);
    for (const href of ["/companies/beta/valuation", "/screener?view=priced-in", "/companies/zeta/calls#panel-guidance-record", "/screener/rate-decisions", "/companies/gamma/financials#panel-kpi-changes"]) {
      expect(out).toContain(`href="${href}"`);
    }
    expect(t).toContain("30.0%");
    expect(t).toContain("The latest 3 of 4 scored targets besides revenue growth");
    expect(t).not.toContain("Federal Reserve");
    expect(t).toContain("Missed (below the range)");
    expect(t).toContain("Moves on decision days, not a forecast.");
    expect(t).toContain("14,402 people in Q4 FY26");
    expect(t.match(/Source: /g)!.length).toBeGreaterThanOrEqual(4);
    // The hit rate is held back: no tally of delivered against missed anywhere.
    expect(t).not.toMatch(/hit rate|\d+ delivered|\d+ missed/);
  });

  it("leaves a held box out, and gives an odd last box the whole row", async () => {
    const { out } = await draw(researchStore(without("equity.guidance_outcome")));
    expect(headings(out)).toEqual(ALL.filter((h) => h !== "Guidance Record"));
    expect(out.match(/md:col-span-12/g)).toHaveLength(1);
  });

  it("fails closed: with no field released there is no section", async () => {
    const { out } = await draw(researchStore([policy("ai.doc_summary")]));
    expect(out).toBe("");
  });

  it("says a failed box couldn't load and keeps the others", async () => {
    const store = researchStore();
    delete store.rate_decision_stats;
    const { out, t } = await draw(store);
    expect(headings(out)).toEqual(ALL);
    expect(t).toContain("Couldn't load this panel. Try again.");
    expect(t).toContain("14,402 people in Q4 FY26");
  });

  it("says every box couldn't load when the companies can't be read", async () => {
    const store = researchStore();
    delete store.screener;
    const r = await read(store);
    expect([r.pricedIn, r.guidance, r.sectors, r.dropped].map((b) => b.kind)).toEqual(["error", "error", "error", "error"]);
  });
});
