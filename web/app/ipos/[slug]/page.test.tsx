// /ipos/[slug] is hidden behind site.ipo, then behind whether the slug exists. A failed read is the error
// state, never a 404. The build names one slug. The title names the company, and a hidden page does not read it.
import { isValidElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { IpoDetailRow, IpoSubscriptionRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";

const gate = vi.fn();
const exists = vi.fn<(slug: string) => Promise<boolean | null>>();
const name = vi.fn<(slug: string) => Promise<string | null>>();
const detail = vi.fn();
const freshness = vi.fn();
vi.mock("@/lib/queries/ipo", () => ({
  readIpoGate: () => gate(),
  readIpoExists: (slug: string) => exists(slug),
  readIpoName: (slug: string) => name(slug),
  readIpoDetail: (slug: string) => detail(slug),
}));
vi.mock("@/lib/queries/shell", () => ({ readFreshness: () => freshness() }));

const page = await import("@/app/ipos/[slug]/page");
const props = (slug: string) => ({ params: Promise.resolve({ slug }) }) as Parameters<typeof page.default>[0];
const NOT_FOUND = { digest: expect.stringContaining("404") };

const text = (markup: string) =>
  markup
    .replace(/<span class="sr-only">[^<]*<\/span>/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&#x27;/g, "'")
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ")
    .trim();

const policy = (status: "shown" | "labelled" | "hidden") => [{ field_key: "site.ipo", status, label: null }];
const TASKS = ["ipo.issues", "ipo.subscription", "ipo.listing_prices", "ipo.benchmark", "ipo.performance"].map((task_key) => ({
  task_key,
  last_checked_at: "2024-12-20T04:00:00Z",
  last_success_at: "2024-12-20T04:00:00Z",
  status: "ok" as const,
}));

function issue(partial: Partial<IpoDetailRow> = {}): IpoDetailRow {
  return {
    slug: "orklaindia",
    company: "Orkla India",
    symbol: "ORKLA",
    status: "listed",
    open_date: "2024-01-01",
    close_date: "2024-01-03",
    listing_date: "2024-01-10",
    price_low: 700,
    price_high: 742,
    issue_price: 742,
    lot_size: 20,
    issue_rupees: 5_000_000_000,
    industry: "Food",
    total_times: 2,
    times_derived: false,
    book_state: "final",
    book_as_on: "2026-12-17T20:30:00Z",
    listing_gain_open: 0.1,
    listing_gain_close: 0.1,
    listing_note: null,
    return_listing: 0.2,
    return_issue: 0.3,
    return_date: "2024-06-01",
    excess_nifty_ipo: null,
    excess_nifty_50: null,
    return_note: null,
    now_symbol: null,
    last_traded: null,
    isin: "INE000000000",
    exchanges: ["NSE"],
    registrar: "Link",
    lead_managers: "Alpha",
    face_value: 1,
    split_kind: "both",
    fresh_shares: 100,
    fresh_rupees: null,
    ofs_shares: null,
    ofs_rupees: null,
    allotment_date: null,
    refund_date: null,
    demat_date: null,
    prospectus_url: "https://example.test/p.pdf",
    prospectus_source: "SEBI",
    company_slug: null,
    ...partial,
  };
}

const book = (): IpoSubscriptionRow => ({
  slug: "orklaindia",
  book_date: "2024-01-03",
  as_on: null,
  is_final: true,
  sort: 1,
  category: "rii",
  label: "Retail Individual Investors(RIIs)",
  offered: 10,
  bid: 20,
  times: 2,
  times_derived: false,
});

describe("/ipos/[slug]", () => {
  beforeEach(() => {
    gate.mockReset();
    exists.mockReset();
    name.mockReset();
    detail.mockReset();
    freshness.mockReset();
    freshness.mockResolvedValue({ ok: true, tasks: TASKS, readAt: "2024-12-20T04:00:00Z" });
    name.mockResolvedValue("Orkla India");
  });

  it("answers 404 from the gate before it asks whether the slug exists", async () => {
    for (const policies of [null, [], [{ field_key: "site.command_bar", status: "shown", label: null }], policy("hidden")]) {
      gate.mockResolvedValue(policies);
      exists.mockResolvedValue(false);
      detail.mockResolvedValue({ ok: true, readAt: "2024-12-20T04:00:00Z", detail: issue(), subscription: [], returns: [], prices: [] });
      await expect(page.default(props("orklaindia"))).rejects.toMatchObject(NOT_FOUND);
      expect(exists).not.toHaveBeenCalled();
      expect(detail).not.toHaveBeenCalled();
      expect(name).not.toHaveBeenCalled();
      expect(freshness).not.toHaveBeenCalled();
      exists.mockClear();
      detail.mockClear();
      name.mockClear();
      freshness.mockClear();
    }
  });

  it("answers 404 when the slug is not an issue, and does not read the page", async () => {
    gate.mockResolvedValue(policy("shown"));
    exists.mockResolvedValue(false);
    await expect(page.default(props("missing"))).rejects.toMatchObject(NOT_FOUND);
    expect(exists).toHaveBeenCalledWith("missing");
    expect(gate.mock.invocationCallOrder[0]).toBeLessThan(exists.mock.invocationCallOrder[0]!);
    expect(detail).not.toHaveBeenCalled();
    expect(name).not.toHaveBeenCalled();
  });

  it("renders the error state, not a 404, when the existence read can't tell", async () => {
    gate.mockResolvedValue(policy("shown"));
    exists.mockResolvedValue(null);
    const out = await page.default(props("orklaindia"));
    expect(isValidElement(out)).toBe(true);
    expect(detail).not.toHaveBeenCalled();
    expect(name).not.toHaveBeenCalled();
    const markup = text(renderToStaticMarkup(out));
    expect(markup).toContain("Couldn't load this panel. Try again.");
    expect(markup).not.toContain("Issue Structure");
    expect(markup).not.toContain("Orkla India");
  });

  it("renders the error state, not a 404, when the issue read fails", async () => {
    gate.mockResolvedValue(policy("labelled"));
    exists.mockResolvedValue(true);
    detail.mockResolvedValue({ ok: false, readAt: "2024-12-20T04:00:00Z" });
    const out = await page.default(props("orklaindia"));
    expect(isValidElement(out)).toBe(true);
    expect(name).toHaveBeenCalledWith("orklaindia");
    const markup = text(renderToStaticMarkup(out));
    expect(markup).toContain("Couldn't load this panel. Try again.");
    expect(markup).toContain("Orkla India");
    expect(markup).not.toContain("Issue Structure");
  });

  it("names the company and dates the footers from the stored book, in IST", async () => {
    for (const status of ["shown", "labelled"] as const) {
      gate.mockResolvedValue(policy(status));
      exists.mockResolvedValue(true);
      detail.mockResolvedValue({
        ok: true,
        readAt: "2024-12-20T04:00:00Z",
        detail: issue(),
        subscription: [book()],
        returns: [],
        prices: [],
      });
      const markup = renderToStaticMarkup(await page.default(props("orklaindia")));
      const body = text(markup);
      expect(body).toContain("Orkla India");
      expect(body).toContain("What were this issue's terms, and how has it done since it listed?");
      expect(body).toContain("Issue Structure");
      expect(body).toContain("Data to 18 Dec 2026");
      expect(body).toContain("Source: SEBI");
      expect(markup.match(/Source: NSE(?! Indices)/g)).toHaveLength(7);
      // The performance panel compares with the two indexes, so it names both.
      expect(markup.match(/Source: NSE Indices/g)).toHaveLength(2);
      expect(bannedWordsIn(body)).toEqual([]);
      expect(markup.toLowerCase()).not.toContain("grey market");
    }
  });

  it("names one slug for the build and takes params only", () => {
    expect(page.generateStaticParams()).toEqual([{ slug: "orklaindia" }]);
    expect(page.default).toHaveLength(1);
  });
});

describe("the issue page's title", () => {
  beforeEach(() => {
    gate.mockReset();
    name.mockReset();
  });

  it("keeps the plain title, and does not read the name, when the page is hidden", async () => {
    name.mockResolvedValue("Orkla India");
    for (const policies of [null, [], policy("hidden")]) {
      gate.mockResolvedValue(policies);
      const meta = await page.generateMetadata(props("orklaindia"));
      expect(meta.title).toBe("IPO · Anand's Finance Terminal");
      expect(name).not.toHaveBeenCalled();
      name.mockClear();
    }
  });

  it("names the company when the page is shown, and stays plain when the name can't be read", async () => {
    gate.mockResolvedValue(policy("shown"));
    name.mockResolvedValue("Orkla India");
    const named = await page.generateMetadata(props("orklaindia"));
    expect(named.title).toBe("Orkla India · Anand's Finance Terminal");
    expect(name).toHaveBeenCalledWith("orklaindia");
    name.mockResolvedValue(null);
    expect((await page.generateMetadata(props("missing"))).title).toBe("IPO · Anand's Finance Terminal");
  });

  it("is never indexed", async () => {
    gate.mockResolvedValue(policy("shown"));
    name.mockResolvedValue("Orkla India");
    const meta = await page.generateMetadata(props("orklaindia"));
    expect(meta.robots).toEqual({ index: false, follow: false });
    expect(meta.description).toBe(
      "What were this issue's terms, and how has it done since it listed? Informational only, not investment advice.",
    );
  });
});
