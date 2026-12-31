// The front page (/, #152) rendered to HTML as the server sends it: its four sections in order, both banks, one bank's
// failed read leaving the other whole, every AI line cited, the RBI's documents named and never linked, and no panel
// blank. Test rows, not real decisions.
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FrontView } from "@/components/policy/FrontView";
import { TooltipProvider } from "@/components/ui/tooltip";
import { changesModel, numbersModel } from "@/lib/policy/changes";
import type { AiCitationRow, AiOutputRow, DocumentDiffRow, DocumentRow, FieldPolicyRow, PolicyMeetingRow, PolicyVoteRow } from "@/lib/queries/api";
import type { BankChanges, Front } from "@/lib/queries/front";
import type { LatestDecision, PolicyOverview } from "@/lib/queries/overview";

const html = (node: ReactNode) => renderToStaticMarkup(<TooltipProvider>{node}</TooltipProvider>);
const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
const NOW = "2026-10-24T03:00:00Z";

const POLICIES: FieldPolicyRow[] = [
  { field_key: "ai.doc_summary", status: "labelled", label: "AI summary" },
  { field_key: "ai.statement_diff_summary", status: "labelled", label: "AI summary" },
  { field_key: "ai.stance_extraction", status: "labelled", label: "AI-extracted" },
];

const FED: PolicyMeetingRow = {
  slug: "fomc-2026-09-17", bank: "Fed", status: "held", decision_date: "2026-09-17", decision_at: "2026-09-17T18:00:00+00:00",
  kind: "scheduled", is_rate_decision: true, meeting_no: null, minutes_due_on: "2026-10-08", policy_rate_pct: 3.5,
  policy_rate_change_bps: -25, stance: null, stance_display_label: null, dissent_count: 1, attribution: "Source: Federal Reserve Board",
  fed_target_lower_pct: 3.25, fed_target_upper_pct: 3.5,
};
const RBI: PolicyMeetingRow = {
  ...FED, slug: "mpc-2026-10-07", bank: "RBI", decision_date: "2026-10-07", decision_at: "2026-10-07T04:30:00+00:00", meeting_no: 61,
  minutes_due_on: "2026-10-21", policy_rate_pct: 5.5, policy_rate_change_bps: 25, stance: "calibrated tightening",
  stance_display_label: "AI-extracted", dissent_count: 0, attribution: "Source: Reserve Bank of India", fed_target_lower_pct: null, fed_target_upper_pct: null,
};
const vote = (slug: string, name: string, bps: number, dissent = false): PolicyVoteRow => ({
  meeting_slug: slug, member_slug: name, member_name: name, voted_change_bps: bps, stance_vote: null, is_dissent: dissent, dissent_text: null,
});
const doc = (id: number, bank: "Fed" | "RBI", date: string, slug: string, url: string): DocumentRow => ({
  id, doc_type: bank === "Fed" ? "fomc_statement" : "mpc_resolution", doc_type_label: bank === "Fed" ? "FOMC Statement" : "MPC Resolution",
  entity_slug: bank.toLowerCase(), event_slug: slug, title: "Decision document", source_url: url,
  attribution: bank === "Fed" ? "Source: Federal Reserve Board" : "Source: Reserve Bank of India", published_at: `${date}T12:00:00+00:00`, version_no: 1,
});
const FED_DOC = doc(2, "Fed", "2026-09-17", FED.slug, "https://www.federalreserve.gov/newsevents/pressreleases/monetary20260917a.htm");
const FED_BASE = doc(1, "Fed", "2026-07-29", "fomc-2026-07-29", "https://www.federalreserve.gov/newsevents/pressreleases/monetary20260729a.htm");
const RBI_DOC = doc(4, "RBI", "2026-10-07", RBI.slug, "https://rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=63742");
const RBI_BASE = doc(3, "RBI", "2026-08-06", "mpc-2026-08-06", "https://rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=63000");

const diff = (id: number, base: number, newSentence: string): DocumentDiffRow => ({
  document_id: id, base_document_id: base, words_added: 5, words_removed: 3,
  segments: {
    version: 2,
    pairs: [
      { kind: "same", topic: "Inflation", text: "Unchanged.", old_para: [1], new_para: [1] },
      { kind: "changed", topic: "Decision and guidance", old_para: [2], new_para: [2], ops: [{ op: "eq", text: "Decided to " }, { op: "del", text: "hold" }, { op: "ins", text: "cut" }, { op: "eq", text: "." }] },
      { kind: "added", topic: "Monitoring", text: newSentence, old_para: [], new_para: [3] },
      { kind: "added", topic: "Votes", text: "Voting for the action were A and B.", old_para: [], new_para: [4] },
      { kind: "removed", topic: "Growth", text: "A removed growth sentence.", old_para: [5], new_para: [] },
      { kind: "added", topic: "Other", text: "A fifth changed sentence.", old_para: [], new_para: [6] },
    ],
  },
});
const summary = (id: number, docId: number, text: string) => ({
  output: { id, task: "statement_diff_summary", document_id: docId, event_slug: null, scope: "", body: "", output_label: null, display_label: "What Changed", model: "claude-haiku-5-5", created_at: "2026-09-17T18:31:00+00:00", content: { bullets: [{ text, citations: [1] }] } } as AiOutputRow,
  citations: [{ ai_output_id: id, citation_no: 1, claim_path: "/bullets/0", document_id: docId, document_title: "Decision document", source_url: "https://www.federalreserve.gov/x.htm", char_start: 10, char_end: 60, quote: "decided to lower the target range" }] as AiCitationRow[],
});

const fedLatest: LatestDecision = {
  meeting: FED, votes: [...Array.from({ length: 11 }, (_, i) => vote(FED.slug, `Member ${i + 1}`, -25)), vote(FED.slug, "Miran", -50, true)],
  document: FED_DOC, summary: null, stance: null,
};
const rbiLatest: LatestDecision = { meeting: RBI, votes: [], document: RBI_DOC, summary: null, stance: null };

const fedChanges: BankChanges = {
  kind: "ok",
  model: changesModel({ bank: "Fed", m: FED, decisionDoc: FED_DOC, diff: diff(2, 1, "Fed monitoring sentence."), base: FED_BASE, summary: summary(11, 2, "The Committee moved from hold to cut.") }),
  numbers: { kind: "none" },
};
const rbiChanges: BankChanges = {
  kind: "ok",
  model: changesModel({ bank: "RBI", m: RBI, decisionDoc: RBI_DOC, diff: diff(4, 3, "RBI monitoring sentence."), base: RBI_BASE, summary: summary(12, 4, "The MPC raised the repo rate.") }),
  numbers: numbersModel({
    m: RBI,
    base: { ...RBI_BASE, event_slug: "mpc-2026-08-06" },
    current: { settings: [{ meeting_slug: RBI.slug, bank: "RBI", decision_date: RBI.decision_date, instrument: "repo", value_pct: 5.5, change_bps: 25 } as never], votes: [], projections: [] },
    earlier: { meeting: { ...RBI, slug: "mpc-2026-08-06", decision_date: "2026-08-06", policy_rate_pct: 5.25 }, settings: [{ meeting_slug: "mpc-2026-08-06", bank: "RBI", decision_date: "2026-08-06", instrument: "repo", value_pct: 5.25, change_bps: 0 } as never], votes: [], projections: [] },
    stance: { show: true, label: "AI-extracted" },
  }),
};

const no = { ok: false } as const;
const overview = (over: Partial<PolicyOverview> = {}): PolicyOverview => ({
  readAt: NOW,
  fieldPolicy: { ok: true, rows: POLICIES },
  history: { ok: true, decisions: [FED, RBI], votes: fedLatest.votes },
  fed: { ok: true, ...fedLatest },
  rbi: { ok: true, ...rbiLatest },
  rates: no, reactions: no, longRates: no,
  changes: { ok: true, documents: [{ id: 1, event_slug: "fomc-2026-07-29", version_no: 1 }, { id: 2, event_slug: FED.slug, version_no: 1 }], diffs: [] },
  ...over,
});
const front = (over: Partial<Front> = {}, o: Partial<PolicyOverview> = {}): Front => ({
  overview: overview(o),
  freshness: { ok: true, tasks: [], readAt: NOW },
  next: { ok: true, meetings: [{ bank: "Fed", slug: "fomc-2026-10-28", decision_date: "2026-10-28", decision_at: "2026-10-28T18:00:00+00:00" }] },
  fed: fedChanges,
  rbi: rbiChanges,
  research: { readAt: NOW, pricedIn: { kind: "none" }, guidance: { kind: "none" }, sectors: { kind: "none" }, dropped: { kind: "none" } },
  ...over,
});

describe("the front page (/)", () => {
  const out = html(<FrontView front={front()} />);
  const t = text(out);

  it("leads with the positioning, the way the site works and the two buttons", () => {
    expect(out).toMatch(/<h1[^>]*>An AI research terminal for Indian and US markets and the Fed–RBI policy cycle\.<\/h1>/);
    expect(t).toContain("Start Here");
    expect(t).toContain("Every FOMC and RBI decision since 2019");
    expect(t).toContain("An AI line that can't be cited isn't shown");
    expect(t).toContain("Every figure names its source and date");
    expect(t).toContain("End-of-day data, checked daily");
    expect(out).toContain('href="/policy"');
    expect(out).toContain('href="/policy#history"');
    expect(t).toContain("Open the RBI and Fed tracker");
    expect(t).toContain("Every decision since 2019");
  });

  it("carries the guided tour's three targets on its sections (#91)", () => {
    for (const id of ["front-what-changed", "front-votes", "front-change-strip"]) expect(out).toMatch(new RegExp(`<section data-tour="${id}"`));
    // The sections draw whatever the reads returned, so the targets exist even when a panel failed.
    const failed = html(<FrontView front={front({ fed: { kind: "error" } }, { fed: no, history: no, changes: no, fieldPolicy: no })} />);
    for (const id of ["front-what-changed", "front-votes", "front-change-strip"]) expect(failed).toContain(`data-tour="${id}"`);
  });

  it("puts Company Research under What Changed when a box has something to show", () => {
    const research: Front["research"] = { readAt: NOW, pricedIn: { kind: "error" }, guidance: { kind: "none" }, sectors: { kind: "none" }, dropped: { kind: "none" } };
    const heads = [...html(<FrontView front={front({ research })} />).matchAll(/<h2[^>]*>(.*?)<\/h2>/g)].map((m) => text(m[1]));
    expect(heads[0]).toContain("What Changed in the Latest Statements");
    expect(heads[1]).toContain("Company Research");
    expect(heads[2]).toContain("How the Members Voted");
  });

  it("names the features under its head, leaving out a company link with nothing to open", () => {
    const links = (markup: string) => markup.match(/<nav aria-label="Features".*?<\/nav>/)?.[0] ?? "";
    const row = links(out);
    expect(out.indexOf('aria-label="Features"')).toBeLessThan(out.indexOf('id="front-what-changed"'));
    for (const href of ["#front-what-changed", "/screener?view=priced-in", "/screener/rate-decisions", "/earnings"]) expect(row).toContain(`href="${href}"`);
    expect(text(row)).not.toMatch(/Guidance Record|What Stopped Being Reported/);

    const company = { slug: "infy", name: "Infosys Ltd." } as never;
    const research: Front["research"] = {
      readAt: NOW,
      pricedIn: { kind: "none" },
      sectors: { kind: "none" },
      guidance: { kind: "ok", data: { company, scored: 0, rows: [], outcomeLabel: null, sources: [], dataTo: null } },
      dropped: { kind: "ok", data: { company, metrics: [], segments: [], sources: [], tasks: [], dataTo: null } },
    };
    const full = links(html(<FrontView front={front({ research })} />));
    expect(full).toContain('href="/companies/infy/calls#panel-guidance-record"');
    expect(full).toContain('href="/companies/infy/financials#panel-segment-changes"');
  });

  it("has its four sections in this order", () => {
    const heads = [...out.matchAll(/<h2[^>]*>(.*?)<\/h2>/g)].map((m) => text(m[1]).replace(/ The bank's own words.*| One dot per member.*/, ""));
    expect(heads).toEqual(["What Changed in the Latest Statements", "How the Members Voted", "How Much Each Statement Changed", "Where Rates Stand"]);
  });

  it("shows each bank's What Changed: decision, tally, release time, cited summary, three Key changes rows and the link to the rest", () => {
    expect(t).toContain("FOMC Statement 17 Sep 2026 vs 29 Jul 2026");
    expect(t).toContain("MPC Resolution 7 Oct 2026 vs 6 Aug 2026");
    expect(t).toContain("Cut 25 bps to 3.25–3.50%");
    expect(t).toContain("Hike 25 bps to 5.50%");
    expect(t).toContain("Statement 14:00 ET (23:30 IST)");
    expect(t).toMatch(/What Changed .*The Committee moved from hold to cut\. \[1\]/);
    expect(t).toMatch(/What Changed .*The MPC raised the repo rate\. \[1\]/);
    expect(t).toContain("Numbers That Changed");
    // three rows, in Key changes' own order (decision first), then the others
    expect(t).toContain("Fed monitoring sentence.");
    expect(t).not.toContain("A fifth changed sentence.");
    expect(t.match(/2 other sentences changed · See all changes →/g)).toHaveLength(2);
    expect(out).toContain('href="/policy/fed/2026-09-17/changes"');
    expect(out).toContain('href="/policy/rbi/2026-10-07/changes"');
    expect(out).toContain("border-t-series-1");
    expect(out).toContain("border-t-series-2");
  });

  it("shows the Fed's votes and the RBI's honest pending note, not an older meeting", () => {
    expect(t).toContain("Vote 11–1 · Dissent: Miran (preferred −50 bps)");
    expect(t).toContain("The minutes were due on 21 Oct 2026. Each member's vote isn't on the site yet.");
  });

  it("puts where rates stand last, ending in the way into the tracker", () => {
    expect(t).toMatch(/Fed funds target range .*3\.25–3\.50.*RBI repo rate .*5\.50/);
    expect(t).toContain("Next FOMC 28 Oct 2026");
    expect(t).toMatch(/Open the RBI and Fed tracker →\s*$/);
  });

  it("never links the RBI's pages, shows no hawk/dove and no verdict", () => {
    expect(out).not.toContain("rbi.org.in");
    expect(t).not.toMatch(/hawk|dove|buy|sell|upside/i);
    expect(t).toContain("Source: Reserve Bank of India · MPC Resolution · 7 Oct 2026");
  });

  it("is marked informational: no panel is blank and every panel has a source line", () => {
    expect((out.match(/<section[^>]*aria-labelledby="panel-/g) ?? []).length).toBeGreaterThanOrEqual(4);
    expect(t).toContain("Source: Federal Reserve Board");
  });
});

describe("the front page between a tally statement and its minutes (#159)", () => {
  const OCT: PolicyMeetingRow = {
    ...FED, slug: "fomc-2026-10-28", decision_date: "2026-10-28", decision_at: "2026-10-28T18:00:00+00:00", minutes_due_on: "2026-11-18",
    policy_rate_pct: 3.5, policy_rate_change_bps: 0, dissent_count: 2,
  };
  const NOTE = "Each member's vote is published in the minutes, due 18 Nov 2026.";
  const latest = (votes: PolicyVoteRow[], meeting: PolicyMeetingRow = OCT): Partial<PolicyOverview> => ({
    fed: { ok: true, ...fedLatest, meeting, votes },
    history: { ok: true, decisions: [meeting, RBI], votes },
  });
  const page = (votes: PolicyVoteRow[], meeting?: PolicyMeetingRow) => {
    const out = html(<FrontView front={front({}, latest(votes, meeting))} />);
    return { out, t: text(out) };
  };

  it("shows the dissenters and the minutes copy in both the What Changed and the votes panels, with no count", () => {
    const { out, t } = page([vote(OCT.slug, "Lisa D. Cook", 25, true), vote(OCT.slug, "Beth M. Hammack", 25, true)]);
    const line = `Dissent: Lisa D. Cook (preferred +25 bps), Beth M. Hammack (preferred +25 bps) ${NOTE}`;
    expect(t.split(line)).toHaveLength(3); // twice: the statement panel's Vote row, and "How the members voted"
    expect(t).not.toContain("Votes aren't published yet.");
    expect(t).not.toMatch(/Vote \d+–\d+/);
    expect(out).not.toContain("hollow dot"); // no dot plot for a partial meeting
  });

  it("shows only the copy when the statement named nobody", () => {
    const { t } = page([]);
    expect(t.split(NOTE)).toHaveLength(3);
    expect(t).not.toContain("Dissent:");
    expect(t).not.toContain("Votes aren't published yet.");
  });

  it("is the tally line again, with the dot plot, once the minutes add the members who voted for", () => {
    const full = [...Array.from({ length: 10 }, (_, i) => vote(OCT.slug, `Member ${i + 1}`, 0)), vote(OCT.slug, "Lisa D. Cook", 25, true), vote(OCT.slug, "Beth M. Hammack", 25, true)];
    const { t } = page(full);
    expect(t).toContain("Vote 10–2 · Dissent: Lisa D. Cook (preferred +25 bps), Beth M. Hammack (preferred +25 bps)");
    expect(t).not.toContain(NOTE); // the minutes are in: nothing left to wait for
  });
});

describe("the front page when a read fails", () => {
  it("leaves the other bank's What Changed whole when one bank's part failed", () => {
    const t = text(html(<FrontView front={front({ fed: { kind: "error" } })} />));
    expect(t).toContain("Couldn't load this panel. Try again.");
    expect(t).toContain("The MPC raised the repo rate. [1]");
    expect(t).toContain("Cut 25 bps to 3.25–3.50%"); // the Fed's decision (from the overview) still shows
  });

  it("says why when there is no earlier document to compare, or no document yet", () => {
    const a = text(html(<FrontView front={front({ rbi: { kind: "no-earlier" } })} />));
    expect(a).toContain("There's no earlier resolution on the site to compare this one with.");
    const b = text(html(<FrontView front={front({ fed: { kind: "no-document" } })} />));
    expect(b).toContain("The decision document isn't on the site yet.");
  });

  it("shows no-decision and a failed overview as states, never blank, and the rest of the page still renders", () => {
    const t = text(html(<FrontView front={front({ fed: { kind: "no-decision" } }, { fed: no, history: no, changes: no, fieldPolicy: no })} />));
    expect(t).toContain("No decision is published yet.");
    expect(t).toContain("Couldn't load this panel. Try again.");
    expect(t).toContain("Where Rates Stand");
    expect(t).toContain("Couldn't load this rate.");
  });

  it("hides the AI summary when its field policy is missing (fail closed), keeping the sentences", () => {
    const t = text(html(<FrontView front={front({}, { fieldPolicy: { ok: true, rows: [] } })} />));
    expect(t).not.toContain("The Committee moved from hold to cut.");
    expect(t).toContain("Fed monitoring sentence.");
  });
});

describe("the front page's What Changed panels keep their own height (R05-4, #434)", () => {
  // The panels share a grid row; without self-start the shorter one stretches to the taller one's height.
  const own = (markup: string, id: string) => {
    const tag = markup.match(new RegExp(`<section[^>]*aria-labelledby="${id}"[^>]*>`));
    return tag ? tag[0] : "";
  };
  const both = (markup: string) => {
    for (const id of ["panel-front-changes-fed", "panel-front-changes-rbi"]) {
      expect(own(markup, id)).toContain("self-start");
    }
  };
  it("is self-start on both panels when the summaries are published", () => both(html(<FrontView front={front()} />)));
  it("is self-start when a bank's part failed", () => both(html(<FrontView front={front({ fed: { kind: "error" } })} />)));
  it("is self-start when there is no earlier document, or no document yet", () => {
    both(html(<FrontView front={front({ rbi: { kind: "no-earlier" } })} />));
    both(html(<FrontView front={front({ fed: { kind: "no-document" } })} />));
  });
  it("is self-start when no decision is published", () => {
    both(html(<FrontView front={front({ fed: { kind: "no-decision" } }, { fed: no, history: no, changes: no, fieldPolicy: no })} />));
  });
});

describe("the front page's Where Rates Stand footer checks on the daily tasks (#440)", () => {
  const row = (task_key: string, last_success_at: string, status: "ok" | "failed" = "ok") => ({ task_key, status, last_success_at, last_checked_at: last_success_at });
  const rowsWith = (calendarStatus: "ok" | "failed") => [
    row("policy.calendar", "2026-10-01T10:00:00Z", calendarStatus),
    row("policy.fed_documents", "2026-10-23T22:40:00Z"),
    row("policy.rbi_documents", "2026-10-23T22:40:00Z"),
    row("policy.ai_batch", "2026-10-23T22:40:00Z"),
  ];
  const section = (calendarStatus: "ok" | "failed") => {
    const f = front({ freshness: { ok: true, tasks: rowsWith(calendarStatus), readAt: NOW } });
    const markup = html(<FrontView front={f} />);
    return text(markup.slice(markup.indexOf('id="front-where-rates-stand"')));
  };

  it("reads the daily tasks' time, not the calendar's October date", () => {
    const t = section("ok");
    expect(t).toContain("checked 24 Oct, 04:10 IST");
    expect(t).not.toContain("checked 1 Oct");
  });

  it("still reads Update delayed when the calendar failed", () => {
    expect(section("failed")).toContain("Update delayed");
  });
});
