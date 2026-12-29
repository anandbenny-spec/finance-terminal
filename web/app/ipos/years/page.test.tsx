// /ipos/years is hidden behind site.ipo. A shown row renders the three panels. A failed read says so.
// The page takes no props. The fixed route stays ahead of /ipos/[slug].
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SUGGESTED_PAGES } from "@/lib/cmdbar";
import { NAV } from "@/lib/shell/nav";
import type { IpoYearsRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";

const gate = vi.fn();
const years = vi.fn();
const freshness = vi.fn();
vi.mock("@/lib/queries/ipo", () => ({ readIpoGate: () => gate(), readIpoYears: () => years() }));
vi.mock("@/lib/queries/shell", () => ({ readFreshness: () => freshness() }));

const page = await import("@/app/ipos/years/page");
const NOT_FOUND = { digest: expect.stringContaining("404") };

const text = (markup: string) =>
  markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

const ROW: IpoYearsRow = {
  slug: "sample",
  company: "Sample Co",
  symbol: null,
  now_symbol: null,
  listing_date: "2020-01-02",
  industry: null,
  issue_price: 100,
  listing_close: 110,
  last_traded: "2024-03-01",
  note: null,
  years: [
    {
      year: 1,
      on_date: "2024-06-15",
      state: "ok",
      value: 0.1,
      from_issue: 0.2,
      nifty_50: 0.05,
      excess_nifty_50: 0.05,
    },
  ],
};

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

describe("/ipos/years", () => {
  beforeEach(() => {
    gate.mockReset();
    years.mockReset();
    freshness.mockReset();
    freshness.mockResolvedValue({ ok: true, tasks: TASKS, readAt: "2024-12-20T04:00:00Z" });
    years.mockResolvedValue({ ok: true, readAt: "2024-12-20T04:00:00Z", horizon: [], lead: [], years: [ROW] });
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
    expect(years).not.toHaveBeenCalled();
  });

  it("renders once the row is shown or labelled", async () => {
    for (const status of ["shown", "labelled"] as const) {
      gate.mockResolvedValue(policy(status));
      const body = text(renderToStaticMarkup(await page.default()));
      expect(body).toContain("1 to 5 Years After Listing");
      expect(body).toContain("How has each IPO since 2016 done 1, 2, 3, 4 and 5 years after its first day, against the Nifty 50?");
      expect(body).toContain("All IPOs Together");
      expect(body).toContain("Does an Early Lead Last?");
      expect(body).toContain("Every IPO");
    }
  });

  it("says the panels failed when the years can't be read but the policy is shown", async () => {
    gate.mockResolvedValue(policy("shown"));
    years.mockResolvedValue({ ok: false, readAt: "2024-12-20T04:00:00Z" });
    const markup = renderToStaticMarkup(await page.default());
    const body = text(markup);
    expect(body.match(/Couldn't load this panel\. Try again\./g)).toHaveLength(3);
    expect(markup).not.toContain("Too few");
    expect(markup).not.toContain("The average is pulled up");
    expect(markup).not.toContain("Measured from the end of year 1");
    expect(markup).not.toContain("Price only");
    expect(body).not.toContain("Data to");
  });

  it("dates only the every-IPO panel, from the latest stored date, and names NSE", async () => {
    gate.mockResolvedValue(policy("shown"));
    const body = text(renderToStaticMarkup(await page.default()));
    expect(body.match(/Data to 15 Jun 2024/g)).toHaveLength(1);
    expect(body).not.toContain("Data to 2 Jan 2020");
    expect(body).not.toContain("Data to 1 Mar 2024");
    expect(body.match(/Source: NSE(?! Indices)/g)).toHaveLength(3);
    expect(body.match(/Source: NSE Indices, via Yahoo Finance/g)).toHaveLength(3);
    expect(body.match(/checked 20 Dec, 09:30 IST/g)).toHaveLength(3);
    expect(body).not.toContain("checked 20 Dec 2024");
    expect(body).not.toContain("ipo.issues");
    expect(body).not.toContain("ipo.performance");
  });

  it("shows the tab row with 1 to 5 Years second and current", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    expect(anchor(markup, "/ipos/years")).toContain('aria-current="page"');
    expect(anchor(markup, "/ipos")).not.toContain("aria-current");
    expect(anchor(markup, "/ipos/statistics")).not.toContain("aria-current");
    expect(anchor(markup, "/ipos/pipeline")).not.toContain("aria-current");
    const at = (href: string) => markup.indexOf(`href="${href}"`);
    expect(at("/ipos")).toBeLessThan(at("/ipos/years"));
    expect(at("/ipos/years")).toBeLessThan(at("/ipos/statistics"));
    expect(at("/ipos/statistics")).toBeLessThan(at("/ipos/pipeline"));
  });

  it("takes no props, so it stays prerendered, and it is never indexed", () => {
    expect(page.default).toHaveLength(0);
    expect(page.metadata.robots).toEqual({ index: false, follow: false });
    expect(page.metadata.title).toBe("1 to 5 Years After Listing · Anand's Finance Terminal");
    expect(page.metadata.description).toBe(
      "How has each IPO since 2016 done 1, 2, 3, 4 and 5 years after its first day, against the Nifty 50? Informational only, not investment advice.",
    );
  });

  it("uses none of the banned words and is not in the menu", async () => {
    gate.mockResolvedValue(policy("shown"));
    const body = text(renderToStaticMarkup(await page.default()));
    expect(bannedWordsIn(body)).toEqual([]);
    expect(body.toLowerCase()).not.toContain("grey market");
    const hrefs = NAV.flatMap((group) => group.items.flatMap((item) => [item.href, ...(item.sections ?? []).map((section) => section.href)]));
    expect(hrefs).not.toContain("/ipos/years");
    expect(SUGGESTED_PAGES.map((link) => link.href)).not.toContain("/ipos/years");
  });
});
