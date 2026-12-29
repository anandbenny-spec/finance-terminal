// VoteDotPlot's model (Design 01 §1.14; F23; Spec 01 §5.2 item 1): exact positions, the axis, hollow dissents.
import { describe, expect, it } from "vitest";
import type { PolicyMeetingRow, PolicyVoteRow } from "@/lib/queries/api";
import { NAME_ROWS, axisFor, dotPlot, nameSpots, summaryLine } from "@/lib/policy/votedots";

function meeting(over: Partial<PolicyMeetingRow>): PolicyMeetingRow {
  return {
    slug: "m", bank: "Fed", status: "held", decision_date: "2020-03-15", decision_at: null, kind: "scheduled",
    is_rate_decision: true, meeting_no: null, minutes_due_on: null, policy_rate_pct: null, policy_rate_change_bps: -25,
    stance: null, stance_display_label: null, dissent_count: 0, attribution: null, fed_target_lower_pct: null,
    fed_target_upper_pct: null, ...over,
  };
}

function vote(name: string, bps: number | null, over: Partial<PolicyVoteRow> = {}): PolicyVoteRow {
  return {
    meeting_slug: "m", member_slug: name.toLowerCase(), member_name: name, voted_change_bps: bps, stance_vote: null,
    is_dissent: false, dissent_text: null, document_id: 7, char_start: 10, char_end: 20, ...over,
  };
}

describe("axisFor", () => {
  it("is symmetric, ticks every 25 bps and at least ±50", () => {
    expect(axisFor([0, 25])).toEqual({ min: -50, max: 50, ticks: [-50, -25, 0, 25, 50] });
    expect(axisFor([-100]).ticks).toHaveLength(9);
    expect(axisFor([-40]).min).toBe(-50);
    expect(axisFor([-35, 0]).max).toBe(50);
    expect(axisFor([-60]).max).toBe(75);
  });
});

describe("dotPlot", () => {
  it("places each member at their exact vote and stacks equal votes upward", () => {
    const m = meeting({ policy_rate_change_bps: -25 });
    const plot = dotPlot(m, [vote("A", -25), vote("B", -25), vote("C", -50, { is_dissent: true }), vote("D", -25)])!;
    const at = (n: string) => plot.dots.find((d) => d.member === n)!;
    expect(at("C").at).toBe(-50);
    expect(at("A").level).toBe(0);
    expect(at("B").level).toBe(1);
    expect(at("D").level).toBe(2);
    expect(plot.maxLevel).toBe(2);
    expect(plot.dots.every((d) => !d.hollow)).toBe(true);
    expect(plot.summary).toBe("3 for a 25 bps cut · 1 preferred a 50 bps cut");
  });

  it("draws the RBI's off-grid moves where they are (35 and 40 bps)", () => {
    const m = meeting({ bank: "RBI", policy_rate_change_bps: -35 });
    const votes = ["A", "B", "C", "D", "E", "F"].map((n) => vote(n, -35, { stance_vote: "accommodative" }));
    const plot = dotPlot(m, votes)!;
    expect(new Set(plot.dots.map((d) => d.at))).toEqual(new Set([-35]));
    expect(plot.ticks).toEqual([-50, -25, 0, 25, 50]);
    expect(plot.summary).toBe("6 for a 35 bps cut");
    const m40 = meeting({ bank: "RBI", policy_rate_change_bps: -40 });
    expect(dotPlot(m40, votes.map((v) => ({ ...v, voted_change_bps: -40 })))!.summary).toBe("6 for a 40 bps cut");
  });

  it("widens the axis for the Fed's −100 in March 2020", () => {
    const plot = dotPlot(meeting({ policy_rate_change_bps: -100 }), [vote("A", -100), vote("B", -100)])!;
    expect([plot.min, plot.max]).toEqual([-100, 100]);
  });

  it("draws a dissent that isn't about the rate hollow, at the decision (Sep 2020 guidance; RBI stance)", () => {
    const m = meeting({ policy_rate_change_bps: 0 });
    const plot = dotPlot(m, [vote("A", 0), vote("B", 0, { is_dissent: true }), vote("C", null, { is_dissent: true })])!;
    const hollow = plot.dots.filter((d) => d.hollow).map((d) => d.member);
    expect(hollow).toEqual(["B", "C"]);
    expect(plot.dots.find((d) => d.member === "C")!.at).toBe(0);
    expect(plot.summary).toBe("1 for holding · 2 dissented, not on the rate");
    expect(plot.dots.find((d) => d.member === "B")!.lines).toContain("Dissent, not on the rate");
  });

  it("names the RBI stance vote and cites the passage", () => {
    const m = meeting({ bank: "RBI", policy_rate_change_bps: 0 });
    const votes = ["A", "B", "C", "D", "E"].map((n) => vote(n, 0, { stance_vote: "neutral" }));
    votes.push(vote("F", 0, { stance_vote: "against", is_dissent: true }));
    const plot = dotPlot(m, votes)!;
    const f = plot.dots.find((d) => d.member === "F")!;
    expect(f.hollow).toBe(true);
    expect(f.lines).toEqual(["Voted to hold", "voted against the stance", "Dissent, not on the rate: voted against the stance"]);
    expect(f.href).toBe("/documents/7?span=10-20#cited");
  });

  it("declines to draw what it can't place truthfully", () => {
    const m = meeting({});
    expect(dotPlot(m, [])).toBeNull();
    expect(dotPlot(meeting({ policy_rate_change_bps: null }), [vote("A", 0)])).toBeNull();
    expect(dotPlot(m, [vote("A", null)])).toBeNull(); // no rate vote and no stored dissent
    expect(dotPlot(meeting({ bank: "RBI" }), [vote("A", -25)])).toBeNull(); // fewer than six members
  });

  it("ignores other meetings' rows", () => {
    expect(dotPlot(meeting({}), [vote("A", -25, { meeting_slug: "other" })])).toBeNull();
  });
});

describe("summaryLine", () => {
  it("words holds and hikes", () => {
    expect(summaryLine(25, [vote("A", 25), vote("B", 0, { is_dissent: true })])).toBe("1 for a 25 bps hike · 1 preferred to hold");
  });
});

describe("nameSpots", () => {
  const rbi = (change: number) => meeting({ bank: "RBI", policy_rate_change_bps: change });

  it("keeps the 4 Dec 2026 names inside the axis and off the dots", () => {
    const plot = dotPlot(rbi(50), [
      vote("Nagesh Kumar", 25, { is_dissent: true }), vote("Ram Singh", 50, { is_dissent: true, stance_vote: "neutral" }),
      vote("A", 50), vote("B", 50), vote("C", 50), vote("D", 50),
    ])!;
    expect(nameSpots(plot.dots, plot.min, plot.max).map((n) => [n.member, n.at, n.lift, n.anchor])).toEqual([
      ["Nagesh Kumar", 25, 0, "end"],
      ["Ram Singh", 50, 4, "end"],
    ]);
  });

  it("does so for every way six members can vote", () => {
    const moves = [-50, -25, 0, 25, 50];
    const faults: string[] = [];
    for (let code = 0; code < moves.length ** 6; code++) {
      const bps = [0, 1, 2, 3, 4, 5].map((i) => moves[Math.floor(code / moves.length ** i) % moves.length]);
      for (const decision of moves) {
        // Every other vote than the decision dissents; the first also dissents on the stance.
        const plot = dotPlot(rbi(decision), bps.map((v, i) => vote(`M${i}`, v, { is_dissent: v !== decision || i === 0 })));
        if (!plot || plot.dots.filter((d) => d.dissent).length > 3) continue;
        const half = (plot.max - plot.min) / 2;
        const spans = nameSpots(plot.dots, plot.min, plot.max).map((n) => {
          const from = n.at - { start: 0, middle: half / 2, end: half }[n.anchor];
          return { ...n, from, to: from + half };
        });
        for (const n of spans) {
          if (n.from < plot.min || n.to > plot.max) faults.push(`${bps} at ${decision}: ${n.member} leaves the axis`);
          if (plot.dots.some((d) => d.at >= n.from && d.at <= n.to && d.level > n.lift)) faults.push(`${bps} at ${decision}: ${n.member} covers a dot`);
          if (spans.some((o) => o.key !== n.key && o.from < n.to && n.from < o.to && Math.abs(o.lift - n.lift) < NAME_ROWS)) {
            faults.push(`${bps} at ${decision}: ${n.member} covers a name`);
          }
        }
      }
    }
    expect(faults.slice(0, 5)).toEqual([]);
  });
});
