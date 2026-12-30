// The bell's list as a visitor gets it: both groups with their sources, the late-data line, and a state for every gap.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { NoticesList } from "@/components/shell/NoticesBell";
import type { Notices } from "@/lib/queries/notices";

const NOTICES: Notices = {
  policy: { ok: true, notices: [{ id: "decision:x", title: "Fed: Held at 3.50–3.75%", detail: "Decided 9 Dec 2026.", href: "/policy/fed/2026-12-09/changes", date: "2026-12-09", source: "Source: Federal Reserve Board" }] },
  results: { ok: true, notices: [{ id: "results:infy", title: "Infosys Ltd.: results", detail: "Filed 23 Oct 2026.", href: "/companies/infy/financials", date: "2026-10-23", source: "Source: NSE" }] },
};
const render = (notices: Notices, delay: string | null = null) =>
  renderToStaticMarkup(<NoticesList notices={notices} delay={delay} fresh={["results:infy"]} onFollow={() => {}} />);
const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ");

describe("NoticesList", () => {
  it("lists both groups, marks only the new one, and names each source", () => {
    const out = text(render(NOTICES));
    expect(out).toContain("Decided 9 Dec 2026.");
    expect(out).toContain("New · Filed 23 Oct 2026.");
    expect(out.match(/New ·/g)).toHaveLength(1);
    expect(out).toContain("Source: Federal Reserve Board");
    expect(out).toContain("Source: NSE");
  });
  it("says when data is late, and only then", () => {
    expect(text(render(NOTICES, "1 source delayed"))).toContain("Some data is late: 1 source delayed. The last good figures stay.");
    expect(text(render(NOTICES))).not.toContain("late");
  });
  it("is never blank: one group failed, the other empty", () => {
    const out = text(render({ policy: { ok: false }, results: { ok: true, notices: [] } }));
    expect(out).toContain("Couldn't load these.");
    expect(out).toContain("No results filed in the past 100 days.");
  });
});
