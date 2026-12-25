// /ipos is hidden behind site.ipo: no row, a hidden row, or a failed read of the policy answers 404.
// A shown or labelled row renders the page. A failed list, with the policy already read, says the panels failed.
// The page takes no props, so it stays prerendered, and it is never indexed. Nothing else links here.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SUGGESTED_PAGES } from "@/lib/cmdbar";
import { NAV } from "@/lib/shell/nav";
import type { IpoRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";

const readIpoPage = vi.fn();
const readFreshness = vi.fn();
vi.mock("@/lib/queries/ipo", () => ({ readIpoPage: () => readIpoPage() }));
vi.mock("@/lib/queries/shell", () => ({ readFreshness: () => readFreshness() }));

const page = await import("@/app/ipos/page");
const NOT_FOUND = { digest: expect.stringContaining("404") };

const text = (markup: string) =>
  markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

function row(partial: Partial<IpoRow> & Pick<IpoRow, "slug" | "company" | "status">): IpoRow {
  return {
    symbol: null,
    open_date: "2026-12-15",
    close_date: "2026-12-17",
    listing_date: null,
    price_low: null,
    price_high: null,
    issue_price: null,
    lot_size: null,
    issue_rupees: null,
    industry: null,
    total_times: null,
    times_derived: false,
    book_state: "none",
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
    ...partial,
  };
}

const policy = (status: "shown" | "labelled" | "hidden") => [{ field_key: "site.ipo", status, label: null }];
const LIVE = row({
  slug: "live",
  company: "Live Book",
  status: "open",
  book_as_on: "2026-12-17T20:30:00Z",
});
const LISTED = row({
  slug: "old",
  company: "Old List",
  status: "listed",
  listing_date: "2024-01-10",
});
const TASKS = ["ipo.issues", "ipo.subscription", "ipo.listing_prices", "ipo.benchmark", "ipo.performance"].map((task_key) => ({
  task_key,
  last_checked_at: "2024-12-20T04:00:00Z",
  last_success_at: "2024-12-20T04:00:00Z",
  status: "ok" as const,
}));

const shown = (status: "shown" | "labelled" = "shown") => ({
  ok: true as const,
  readAt: "2024-12-20T04:00:00Z",
  rows: [LIVE, LISTED],
  policies: policy(status),
});

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name === ".next") continue;
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name)) out.push(full);
  }
  return out;
}

describe("/ipos", () => {
  beforeEach(() => {
    readIpoPage.mockReset();
    readFreshness.mockReset();
    readFreshness.mockResolvedValue({ ok: true, tasks: TASKS, readAt: "2024-12-20T04:00:00Z" });
  });

  it("answers 404 when no site.ipo row exists, the row is hidden, or the policy can't be read", async () => {
    readIpoPage.mockResolvedValue({ ok: true, readAt: "2024-12-20T04:00:00Z", rows: [], policies: [] });
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
    readIpoPage.mockResolvedValue({ ok: true, readAt: "2024-12-20T04:00:00Z", rows: [LIVE], policies: [{ field_key: "site.command_bar", status: "shown", label: null }] });
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
    readIpoPage.mockResolvedValue({ ok: true, readAt: "2024-12-20T04:00:00Z", rows: [LIVE], policies: policy("hidden") });
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
    readIpoPage.mockResolvedValue({ ok: false, readAt: "2024-12-20T04:00:00Z", policies: null });
    await expect(page.default()).rejects.toMatchObject(NOT_FOUND);
  });

  it("renders once the row is shown or labelled", async () => {
    for (const status of ["shown", "labelled"] as const) {
      readIpoPage.mockResolvedValue(shown(status));
      const markup = renderToStaticMarkup(await page.default());
      expect(text(markup)).toContain("IPOs");
      expect(text(markup)).toContain("Live Book");
      expect(text(markup)).toContain("Old List");
    }
  });

  it("says the panels failed when the list can't be read but the policy is shown", async () => {
    readIpoPage.mockResolvedValue({ ok: false, readAt: "2024-12-20T04:00:00Z", policies: policy("shown") });
    const markup = renderToStaticMarkup(await page.default());
    expect(text(markup)).toContain("Couldn't load this panel. Try again.");
    expect(text(markup).match(/Couldn't load this panel\. Try again\./g)).toHaveLength(2);
    expect(markup).not.toContain("Live Book");
  });

  it("dates the open panel in IST and omits the year from a check in the same year", async () => {
    readIpoPage.mockResolvedValue(shown());
    const markup = text(renderToStaticMarkup(await page.default()));
    // 20:30 UTC on 17 Dec is 18 Dec in IST, from the book's instant. The check is 09:30 IST on 20 Dec 2024, the same year as readAt.
    expect(markup).toContain("Data to 18 Dec 2026");
    expect(markup).toContain("Data to 10 Jan 2024");
    expect(markup).toContain("checked 20 Dec, 09:30 IST");
    expect(markup).not.toContain("checked 20 Dec 2024");
    expect(markup).toContain("Source: NSE");
  });

  it("shows only the checked time when the open panel has no book", async () => {
    readIpoPage.mockResolvedValue({
      ok: true,
      readAt: "2024-12-20T04:00:00Z",
      rows: [row({ slug: "soon", company: "Soon Co", status: "upcoming", open_date: "2027-04-01", close_date: "2027-04-03", listing_date: "2027-04-10" })],
      policies: policy("shown"),
    });
    const markup = text(renderToStaticMarkup(await page.default()));
    expect(markup).toContain("Soon Co");
    expect(markup).toContain("1 Apr 2027");
    expect(markup).not.toContain("Data to");
    expect(markup).toContain("checked 20 Dec, 09:30 IST");
  });

  it("takes no props, so it can't read the query string and stays prerendered", () => {
    expect(page.default).toHaveLength(0);
  });

  it("shows the IPO tab row, with IPOs as the current page", async () => {
    readIpoPage.mockResolvedValue(shown());
    const markup = renderToStaticMarkup(await page.default());
    const tags = markup.match(/<a\b[^>]*>/g) ?? [];
    const tag = (href: string) => tags.find((item) => item.includes(`href="${href}"`)) ?? "";
    expect(tag("/ipos")).toContain('aria-current="page"');
    expect(tag("/ipos/years")).not.toContain("aria-current");
    expect(tag("/ipos/statistics")).not.toContain("aria-current");
    expect(tag("/ipos/pipeline")).not.toContain("aria-current");
    const at = (href: string) => markup.indexOf(`href="${href}"`);
    expect(at("/ipos")).toBeLessThan(at("/ipos/years"));
    expect(at("/ipos/years")).toBeLessThan(at("/ipos/statistics"));
    expect(at("/ipos/statistics")).toBeLessThan(at("/ipos/pipeline"));
    expect(markup).toContain(">IPOs<");
    expect(markup).toContain(">1 to 5 years<");
    expect(markup).toContain(">Statistics<");
    expect(markup).toContain(">Pipeline<");
  });

  it("is never indexed", () => {
    expect(page.metadata.robots).toEqual({ index: false, follow: false });
    expect(page.metadata.description).toBe(
      "Which mainboard IPOs are open or coming, and how has each one since 2016 done since it listed? Informational only, not investment advice.",
    );
  });

  it("uses none of the banned words", async () => {
    readIpoPage.mockResolvedValue(shown());
    const markup = renderToStaticMarkup(await page.default());
    expect(bannedWordsIn(text(markup))).toEqual([]);
    expect(markup.toLowerCase()).not.toContain("grey market");
    expect(text(markup)).toContain("Which mainboard IPOs are open or coming, and how has each one since 2016 done since it listed?");
  });

  it("is not in the menu, the command bar's suggestions, or a link on any other page", () => {
    const hrefs = NAV.flatMap((group) => group.items.flatMap((item) => [item.href, ...(item.sections ?? []).map((section) => section.href)]));
    expect(hrefs).not.toContain("/ipos");
    expect(SUGGESTED_PAGES.map((link) => link.href)).not.toContain("/ipos");
    const web = resolve(__dirname, "../..");
    const skip = [join(web, "app/ipos"), join(web, "components/ipo")];
    const hits: string[] = [];
    for (const file of [...walk(join(web, "app")), ...walk(join(web, "components")), ...walk(join(web, "lib"))]) {
      if (skip.some((dir) => file.startsWith(dir))) continue;
      const src = readFileSync(file, "utf8");
      if (/href=["']\/ipos["'/]/.test(src) || /href:\s*["']\/ipos["']/.test(src)) hits.push(file.slice(web.length + 1));
    }
    expect(hits).toEqual([]);
  });
});
