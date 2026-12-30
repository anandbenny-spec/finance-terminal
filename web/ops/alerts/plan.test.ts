// What becomes a phone message, and what is only marked as handled.
import { describe, expect, it } from "vitest";
import { firstRead, plan, problems, SEND_WITHIN_DAYS } from "./plan.mjs";

const NOW = new Date("2026-12-30T06:00:00Z");
const notice = (id: string, date = "2026-12-29") => ({ id, title: `Title ${id}`, detail: `Detail ${id}.`, href: `/x/${id}`, date, source: "Source: NSE" });
const read = new Set([firstRead("policy"), firstRead("results"), firstRead("problems")]);

describe("plan", () => {
  it("sends nothing the first time a group is read, and marks it all as handled", () => {
    const out = plan([{ name: "policy", notices: [notice("a"), notice("b")] }], new Set(), 1, NOW);
    expect(out.messages).toEqual([]);
    expect(out.mark).toEqual([firstRead("policy"), "a", "b"]);
  });

  it("sends a new notice once, with its source", () => {
    const out = plan([{ name: "policy", notices: [notice("a"), notice("b")] }], new Set([...read, "a"]), 1, NOW);
    expect(out.mark).toEqual([]);
    expect(out.messages).toEqual([{ ids: ["b"], message: { title: "Title b", body: "Detail b.\nSource: NSE", path: "/x/b", tag: "b" } }]);
  });

  it("marks, and never sends, when no phone is on or the notice is older than a fortnight", () => {
    expect(plan([{ name: "policy", notices: [notice("a")] }], read, 0, NOW)).toEqual({ mark: ["a"], messages: [] });
    expect(SEND_WITHIN_DAYS).toBe(14);
    expect(plan([{ name: "policy", notices: [notice("old", "2026-12-15"), notice("edge", "2026-12-16")] }], read, 1, NOW).mark).toEqual(["old"]);
  });

  it("skips a group whose read failed, without marking it as read for the first time", () => {
    expect(plan([{ name: "results", notices: null }], new Set(), 1, NOW)).toEqual({ mark: [], messages: [] });
  });

  it("puts many results into one message", () => {
    const notices = ["a", "b", "c", "d"].map((id) => notice(id));
    const out = plan([{ name: "results", notices }], read, 1, NOW);
    expect(out.messages).toEqual([
      { ids: ["a", "b", "c", "d"], message: { title: "4 companies reported results", body: "Title a. Title b. Title c. Title d\nSource: NSE", path: "/earnings", tag: "a" } },
    ]);
    expect(plan([{ name: "results", notices: notices.slice(0, 3) }], read, 1, NOW).messages).toHaveLength(3);
  });
});

describe("problems", () => {
  it("names waiting company calls as that, not as a fault", () => {
    const [n] = problems({ alerts: [{ id: 3, key: "calls_waiting:42", task: "The cited summary", message: "2 company calls waiting" }], siteAnswers: true, failedRun: null }, "2027-01-03");
    expect(n).toMatchObject({ id: "problem:3", title: "Company calls waiting to be read", detail: "2 company calls waiting" });
  });

  const today = "2026-12-30";
  it("is empty when nothing is wrong", () => {
    expect(problems({ alerts: [], siteAnswers: true, failedRun: null }, today)).toEqual([]);
  });

  it("names an open alert, a failed run and a site that doesn't answer", () => {
    const out = problems({ alerts: [{ id: 7, task: "Fed statements", message: "failed" }], siteAnswers: false, failedRun: { id: "9", name: "daily" } }, today);
    expect(out.map((n: { id: string }) => n.id)).toEqual(["problem:7", "run:9", `site-down:${today}`]);
    expect(out.map((n: { title: string }) => n.title)).toEqual(["Site problem: Fed statements", "Site problem: the daily update failed", "The site isn't answering"]);
  });
});
