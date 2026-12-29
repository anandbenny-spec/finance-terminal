// The bell's notices: what is left out, how results read, and what counts as new. The rows are shaped like dev's (30 Dec 2026).
import { describe, expect, it } from "vitest";
import {
  policyNotices, readSeen, resultsNotices, RESULTS_NOTICES, SEEN_KEY, unseen, writeSeen,
  type NoticeDocument, type NoticeFiling, type NoticeMeeting, type NoticeMetric,
} from "@/lib/notices";

const meeting = (over: Partial<NoticeMeeting>): NoticeMeeting => ({
  slug: "mpc-2026-12-04", bank: "RBI", status: "held", decision_date: "2026-12-04", decision_at: "2026-12-04T04:30:00Z", kind: "scheduled",
  is_rate_decision: true, meeting_no: 60, minutes_due_on: "2026-12-18", policy_rate_pct: 5.25, policy_rate_change_bps: -25, stance: null,
  stance_display_label: null, dissent_count: 0, attribution: "Source: Reserve Bank of India", fed_target_lower_pct: null, fed_target_upper_pct: null, ...over,
});
const MINUTES: NoticeDocument = {
  doc_type: "mpc_minutes", event_slug: "mpc-2026-12-04", title: "MPC minutes, 4 Dec 2026 · Press Release: 2026-2027/1743",
  attribution: "Source: Reserve Bank of India", published_at: "2026-12-17T18:30:00Z",
};
const filing = (slug: string, over: Partial<NoticeFiling> = {}): NoticeFiling => ({
  slug, basis: "consolidated", period_end: "2026-09-30", filed_at: "2026-10-23T14:49:37Z", attribution: "Source: NSE", ...over,
});
const metric = (slug: string, key: string, value: number | null, over: Partial<NoticeMetric> = {}): NoticeMetric => ({
  slug, name: "Infosys Ltd.", metric_key: key, basis: "consolidated", period_end: "2026-09-30", value, state: value === null ? "held" : "value", ...over,
});

describe("policyNotices", () => {
  it("lists a decision and its minutes, newest first, dated in the bank's own zone", () => {
    const [minutes, decision] = policyNotices([meeting({})], [MINUTES]);
    expect(decision).toMatchObject({ title: "RBI: Cut 25 bps to 5.25%", detail: "Decided 4 Dec 2026.", date: "2026-12-04", href: "/policy/rbi/2026-12-04/changes" });
    expect(minutes.date).toBe("2026-12-18"); // 18:30 UTC on the 17th is the 18th in India
    expect(minutes.detail).toBe("MPC minutes, 4 Dec 2026 · Press Release: 2026-2027/1743. Published 18 Dec 2026.");
  });

  it("leaves out a decision whose change isn't stored, and gives corrected minutes one notice", () => {
    expect(policyNotices([meeting({ policy_rate_change_bps: null })], [])).toEqual([]);
    expect(policyNotices([meeting({})], [MINUTES, MINUTES])).toHaveLength(2);
  });
});

describe("resultsNotices", () => {
  it("says the change on a year earlier, in the figures the site stores", () => {
    const [n] = resultsNotices([filing("infy")], [metric("infy", "revenue_yoy", 0.10685547314), metric("infy", "pat_owners_yoy", 0.062330255296)]);
    expect(n).toMatchObject({
      title: "Infosys Ltd.: results for the quarter to 30 Sep 2026", detail: "Revenue +10.7%, profit +6.2% compared with a year earlier. Filed 23 Oct 2026.",
      href: "/companies/infy/financials", source: "Source: NSE",
    });
  });

  it("leaves a held figure out and calls a fall of more than all the profit a loss", () => {
    const detail = (r: number | null, p: number | null) => resultsNotices([filing("x")], [metric("x", "revenue_yoy", r), metric("x", "pat_owners_yoy", p)])[0].detail;
    expect(detail(0.2592, null)).toBe("Revenue +25.9% compared with a year earlier. Filed 23 Oct 2026.");
    expect(detail(0.2558, -1.4229)).toBe("Revenue +25.6%, profit turned to a loss compared with a year earlier. Filed 23 Oct 2026.");
    expect(detail(null, null)).toBe("Filed 23 Oct 2026.");
  });

  it("keeps one notice a company: its latest quarter, consolidated before standalone", () => {
    const filings = [
      filing("infy", { basis: "standalone" }), filing("infy"),
      filing("infy", { period_end: "2026-06-30", filed_at: "2026-11-20T10:00:00Z" }), // an older quarter, filed again later
    ];
    const out = resultsNotices(filings, [metric("infy", "revenue_yoy", 0.1), metric("infy", "revenue_yoy", 0.9, { basis: "standalone" })]);
    expect(out.map((n) => n.id)).toEqual(["results:infy:2026-09-30"]);
    expect(out[0].detail).toContain("+10.0%");
  });

  it("leaves out an old quarter filed again when nothing newer is stored (Coal India on dev)", () => {
    const again = filing("coalindia", { period_end: "2026-03-31", filed_at: "2026-10-12T10:37:26Z" });
    expect(resultsNotices([again], [metric("coalindia", "revenue_yoy", 0.1, { period_end: "2026-03-31" })])).toEqual([]);
  });

  it("marks standalone figures and links to them", () => {
    const [n] = resultsNotices([filing("sbilife", { basis: "standalone" })], [metric("sbilife", "pat_owners_yoy", 0.11, { basis: "standalone" })]);
    expect(n.detail).toContain("compared with a year earlier (standalone).");
    expect(n.href).toBe("/companies/sbilife/financials/standalone");
  });

  it("stops at its limit", () => {
    const slugs = Array.from({ length: 50 }, (_, i) => `c${i}`);
    expect(resultsNotices(slugs.map((s) => filing(s)), slugs.map((s) => metric(s, "revenue_yoy", 0.1)))).toHaveLength(RESULTS_NOTICES);
  });
});

describe("what counts as new", () => {
  const store = (initial?: string) => {
    const data = new Map(initial === undefined ? [] : [[SEEN_KEY, initial]]);
    return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) };
  };
  it("is nothing on a first visit, then whatever wasn't there last time, however old its own date", () => {
    const s = store();
    expect(unseen(["a"], readSeen(s))).toEqual([]);
    writeSeen(s, ["a"]);
    expect(unseen(["a", "filed-before-the-visit"], readSeen(s))).toEqual(["filed-before-the-visit"]);
  });
  it("survives damaged or blocked storage", () => {
    expect(readSeen(store("{oops"))).toBeNull();
    expect(readSeen(null)).toBeNull();
    const blocked = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
    expect(readSeen(blocked)).toBeNull();
    expect(() => writeSeen(blocked, ["a"])).not.toThrow();
  });
});
