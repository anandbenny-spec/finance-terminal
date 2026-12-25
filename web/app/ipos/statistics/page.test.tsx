// /ipos/statistics is hidden behind site.ipo. A shown row renders the two tables. A failed read says so.
// The page takes no props. Years render newest first. Buckets render in sort order. Too few is a word.
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SUGGESTED_PAGES } from "@/lib/cmdbar";
import { NAV } from "@/lib/shell/nav";
import type { IpoStatRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";

const gate = vi.fn();
const stats = vi.fn();
const freshness = vi.fn();
vi.mock("@/lib/queries/ipo", () => ({ readIpoGate: () => gate(), readIpoStats: () => stats() }));
vi.mock("@/lib/queries/shell", () => ({ readFreshness: () => freshness() }));

const page = await import("@/app/ipos/statistics/page");
const NOT_FOUND = { digest: expect.stringContaining("404") };

const text = (markup: string) =>
  markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

function row(partial: Partial<IpoStatRow> & Pick<IpoStatRow, "kind" | "key" | "sort">): IpoStatRow {
  return {
    issues: 10,
    money: 1_000_000_000,
    money_issues: 10,
    n_gain: 10,
    median_open: 0.1,
    median_close: 0.05,
    share_below_open: 0.2,
    share_below_close: 0.25,
    ...partial,
  };
}

const withheld = { median_open: null, median_close: null, share_below_open: null, share_below_close: null };
const ROWS: IpoStatRow[] = [
  row({ kind: "year", key: "999", sort: 1, issues: 3, money_issues: 3, money: 30_000_000_000 }),
  row({ kind: "year", key: "1000", sort: 2, issues: 4, money_issues: 4, money: 40_000_000_000 }),
  row({ kind: "bucket", key: "ge50", sort: 4 }),
  row({ kind: "bucket", key: "lt3", sort: 1 }),
  row({ kind: "year", key: "2016", sort: 0, issues: 4, money_issues: 4, money: 50_000_000_000, n_gain: 4, ...withheld }),
  row({ kind: "bucket", key: "other", sort: 0, issues: 1 }),
  row({ kind: "bucket", key: "10to50", sort: 3 }),
  row({
    kind: "year",
    key: "2024",
    sort: 9,
    issues: 90,
    money_issues: 88,
    money: 1_625_170_000_000,
    median_open: 0.123,
    median_close: -0.041,
    share_below_open: 0.22,
    share_below_close: 0.4,
  }),
  row({ kind: "year", key: "2020", sort: 5, median_open: 0.1, median_close: null, share_below_open: null, share_below_close: null, n_gain: 4 }),
  row({ kind: "bucket", key: "none", sort: 5, issues: 14 }),
  row({ kind: "bucket", key: "3to10", sort: 2 }),
];

const policy = (status: "shown" | "labelled" | "hidden") => [{ field_key: "site.ipo", status, label: null }];
const TASKS = ["ipo.issues", "ipo.performance"].map((task_key) => ({
  task_key,
  last_checked_at: "2024-12-20T04:00:00Z",
  last_success_at: "2024-12-20T04:00:00Z",
  status: "ok" as const,
}));

function anchor(markup: string, href: string): string {
  return (markup.match(/<a\b[^>]*>/g) ?? []).find((tag) => tag.includes(`href="${href}"`)) ?? "";
}

describe("/ipos/statistics", () => {
  beforeEach(() => {
    gate.mockReset();
    stats.mockReset();
    freshness.mockReset();
    freshness.mockResolvedValue({ ok: true, tasks: TASKS, readAt: "2024-12-20T04:00:00Z" });
    stats.mockResolvedValue({ ok: true, readAt: "2024-12-20T04:00:00Z", rows: ROWS });
  });

  it("answers 404 when no site.ipo row exists, the row is hidden, or the policy can't be read", async () => {
    gate.mockResolvedValue([]);
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
    gate.mockResolvedValue([{ field_key: "site.command_bar", status: "shown", label: null }]);
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
    gate.mockResolvedValue(policy("hidden"));
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
    gate.mockResolvedValue(null);
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
    expect(stats).not.toHaveBeenCalled();
  });

  it("renders once the row is shown or labelled", async () => {
    for (const status of ["shown", "labelled"] as const) {
      gate.mockResolvedValue(policy(status));
      const markup = renderToStaticMarkup(await page.default());
      expect(text(markup)).toContain("By listing year");
      expect(text(markup)).toContain("By total subscription");
    }
  });

  it("says the panels failed when the statistics can't be read but the policy is shown", async () => {
    gate.mockResolvedValue(policy("shown"));
    stats.mockResolvedValue({ ok: false, readAt: "2024-12-20T04:00:00Z" });
    const markup = renderToStaticMarkup(await page.default());
    expect(text(markup).match(/Couldn't load this panel\. Try again\./g)).toHaveLength(2);
    expect(markup).not.toContain("Too few");
    expect(markup).not.toContain("₹1,62,517 cr");
  });

  it("lists years newest first, including a short year after a longer one", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    const at = (year: string) => markup.indexOf(`>${year}<`);
    expect(at("2024")).toBeGreaterThan(-1);
    expect(at("2024")).toBeLessThan(at("2020"));
    expect(at("2020")).toBeLessThan(at("2016"));
    expect(at("2016")).toBeLessThan(at("1000"));
    expect(at("1000")).toBeLessThan(at("999"));
  });

  it("lists the subscription buckets in sort order, and not in the text order of the keys", async () => {
    gate.mockResolvedValue(policy("shown"));
    const body = text(renderToStaticMarkup(await page.default()));
    const at = (label: string) => body.indexOf(label);
    expect(at("Under 3×")).toBeLessThan(at("3× to under 10×"));
    expect(at("3× to under 10×")).toBeLessThan(at("10× to under 50×"));
    expect(at("10× to under 50×")).toBeLessThan(at("50× and over"));
    expect(body).not.toContain("other");
  });

  it("shows the money in crore, the derived tag, and how many IPOs it covers", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    const body = text(markup);
    expect(body).toContain("₹1,62,517 cr");
    expect(body).toContain("88 of 90 IPOs");
    expect(body).toContain("derived");
    expect(markup).toContain('title="Issue size is derived: shares valued at the final price."');
    expect(body).not.toContain("4 of 4 IPOs");
  });

  it("says Too few when the four listing-day figures are null, and not when one of them is present", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    expect(markup.match(/aria-hidden="true">Too few<\/span>/g)).toHaveLength(4);
    expect(markup).toContain("Fewer than 5 IPOs with a listing price");
    const partial = markup.slice(markup.indexOf(">2020<"), markup.indexOf(">2016<"));
    expect(partial).toContain("+10.0%");
    expect(partial).not.toContain("Too few");
    const share = markup.match(/<td[^>]*>22\.0%<\/td>/)?.[0] ?? "";
    expect(share).not.toContain("text-up");
    expect(share).not.toContain("text-down");
    expect(markup).toContain("text-up");
    expect(markup).toContain("−4.1%");
  });

  it("turns the none bucket into a sentence and states the two notes", async () => {
    gate.mockResolvedValue(policy("shown"));
    const body = text(renderToStaticMarkup(await page.default()));
    expect(body).toContain("14 IPOs have no usable subscription record.");
    expect(body).toContain("A past pattern, not a forecast.");
    expect(body).toContain("BSE's list starts in 2017, so 2016's count can't be checked against it.");
    expect(body.match(/14 IPOs have no usable subscription record\./g)).toHaveLength(1);
  });

  it("checks the statistics tasks and does not invent a data-to date", async () => {
    gate.mockResolvedValue(policy("shown"));
    const body = text(renderToStaticMarkup(await page.default()));
    expect(body).toContain("Source: NSE");
    expect(body).toContain("checked 20 Dec, 09:30 IST");
    expect(body).not.toContain("checked 20 Dec 2024");
    expect(body).not.toContain("Data to");
    expect(body).not.toContain("ipo.issues");
    expect(body).not.toContain("ipo.performance");
  });

  it("shows the tab row with Statistics current", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    expect(anchor(markup, "/ipos/statistics")).toContain('aria-current="page"');
    expect(anchor(markup, "/ipos")).not.toContain("aria-current");
    expect(anchor(markup, "/ipos/years")).not.toContain("aria-current");
    expect(anchor(markup, "/ipos/pipeline")).not.toContain("aria-current");
    const at = (href: string) => markup.indexOf(`href="${href}"`);
    expect(at("/ipos")).toBeLessThan(at("/ipos/years"));
    expect(at("/ipos/years")).toBeLessThan(at("/ipos/statistics"));
    expect(at("/ipos/statistics")).toBeLessThan(at("/ipos/pipeline"));
  });

  it("takes no props, so it stays prerendered, and it is never indexed", () => {
    expect(page.default).toHaveLength(0);
    expect(page.metadata.robots).toEqual({ index: false, follow: false });
    expect(page.metadata.description).toBe("How have mainboard IPOs done on the day they listed? Informational only, not investment advice.");
  });

  it("uses none of the banned words and is not in the menu", async () => {
    gate.mockResolvedValue(policy("shown"));
    const body = text(renderToStaticMarkup(await page.default()));
    expect(bannedWordsIn(body)).toEqual([]);
    expect(body.toLowerCase()).not.toContain("grey market");
    const hrefs = NAV.flatMap((group) => group.items.flatMap((item) => [item.href, ...(item.sections ?? []).map((section) => section.href)]));
    expect(hrefs).not.toContain("/ipos/statistics");
    expect(SUGGESTED_PAGES.map((link) => link.href)).not.toContain("/ipos/statistics");
  });
});
