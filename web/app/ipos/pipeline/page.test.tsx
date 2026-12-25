// /ipos/pipeline is hidden behind site.ipo. A missing section is one line. Observations show last_text.
// The source line and the document link use the stored date and address, and only when the rows agree.
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SUGGESTED_PAGES } from "@/lib/cmdbar";
import { NAV } from "@/lib/shell/nav";
import type { IpoPipelineRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";

const gate = vi.fn();
const pipeline = vi.fn();
const freshness = vi.fn();
vi.mock("@/lib/queries/ipo", () => ({ readIpoGate: () => gate(), readIpoPipeline: () => pipeline() }));
vi.mock("@/lib/queries/shell", () => ({ readFreshness: () => freshness() }));

const page = await import("@/app/ipos/pipeline/page");
const NOT_FOUND = { digest: expect.stringContaining("404") };
const PDF = "https://www.sebi.gov.in/sebi_data/example.pdf";

const text = (markup: string) =>
  markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

function row(partial: Partial<IpoPipelineRow> & Pick<IpoPipelineRow, "section" | "position" | "company">): IpoPipelineRow {
  return {
    as_on: "2026-10-16",
    lead_manager: "Alpha Capital",
    issue_type: "Fresh issue",
    received_on: "2026-01-15",
    last_text: "DO NOT SHOW",
    last_on: "2026-03-01",
    pdf_url: PDF,
    ...partial,
  };
}

const ROWS: IpoPipelineRow[] = [
  row({ section: "under_process", position: 2, company: "Mango Mills" }),
  row({ section: "under_process", position: 1, company: "Beta Metals" }),
  row({ section: "under_process", position: 1, company: "Apple Foods" }),
  row({ section: "observations", position: 1, company: "Zee Optics", last_text: "Returned this week", last_on: "2026-10-01" }),
];

const policy = (status: "shown" | "labelled" | "hidden") => [{ field_key: "site.ipo", status, label: null }];
const TASKS = ["ipo.pipeline"].map((task_key) => ({
  task_key,
  last_checked_at: "2024-12-20T04:00:00Z",
  last_success_at: "2024-12-20T04:00:00Z",
  status: "ok" as const,
}));

function anchor(markup: string, href: string): string {
  return (markup.match(/<a\b[^>]*>/g) ?? []).find((tag) => tag.includes(`href="${href}"`)) ?? "";
}

function section(markup: string, id: string): string {
  const marker = `aria-labelledby="${id}"`;
  const from = markup.indexOf(marker);
  const next = markup.indexOf("aria-labelledby=", from + marker.length);
  return markup.slice(from, next === -1 ? undefined : next);
}

describe("/ipos/pipeline", () => {
  beforeEach(() => {
    gate.mockReset();
    pipeline.mockReset();
    freshness.mockReset();
    freshness.mockResolvedValue({ ok: true, tasks: TASKS, readAt: "2024-12-20T04:00:00Z" });
    pipeline.mockResolvedValue({ ok: true, readAt: "2024-12-20T04:00:00Z", rows: ROWS });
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
    expect(pipeline).not.toHaveBeenCalled();
  });

  it("renders once the row is shown or labelled", async () => {
    for (const status of ["shown", "labelled"] as const) {
      gate.mockResolvedValue(policy(status));
      const body = text(renderToStaticMarkup(await page.default()));
      expect(body).toContain("Draft offer documents at SEBI, as on 16 Oct 2026");
      expect(body).toContain("Apple Foods");
    }
  });

  it("says the page failed when the pipeline can't be read but the policy is shown", async () => {
    gate.mockResolvedValue(policy("shown"));
    pipeline.mockResolvedValue({ ok: false, readAt: "2024-12-20T04:00:00Z" });
    const body = text(renderToStaticMarkup(await page.default()));
    expect(body.match(/Couldn't load this panel\. Try again\./g)).toHaveLength(1);
    expect(body).not.toContain("Apple Foods");
    expect(body).not.toContain("as on");
  });

  it("shows one panel when the view returned no row at all", async () => {
    gate.mockResolvedValue(policy("shown"));
    pipeline.mockResolvedValue({ ok: true, readAt: "2024-12-20T04:00:00Z", rows: [] });
    const markup = renderToStaticMarkup(await page.default());
    const body = text(markup);
    expect(body).toContain("No pipeline list is in the record yet.");
    expect(body).not.toContain("Under process");
    expect(body).not.toContain("No company is in this section.");
    expect(markup.match(/<table\b/g)).toBeNull();
    expect(body.match(/Source: SEBI/g)).toHaveLength(1);
  });

  it("keeps the six sections in order, and a missing section is one line with no table", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    const body = text(markup);
    const titles = [
      "Under process",
      "Clarification awaited from the lead manager",
      "Exchange approval awaited",
      "Comments awaited from other regulators",
      "Kept in abeyance",
      "Observations issued, withdrawn or returned this week",
    ];
    titles.reduce((at, title) => {
      const next = body.indexOf(title);
      expect(next).toBeGreaterThan(at);
      return next;
    }, -1);
    const missing = section(markup, "ipo-pipe-abeyance");
    expect(text(missing)).toContain("No company is in this section.");
    expect(missing).not.toContain("<table");
    expect(text(markup).match(/No company is in this section\./g)).toHaveLength(4);
    const open = section(markup, "ipo-pipe-under_process");
    expect(open.indexOf("Apple Foods")).toBeLessThan(open.indexOf("Beta Metals"));
    expect(open.indexOf("Beta Metals")).toBeLessThan(open.indexOf("Mango Mills"));
    expect(open).toContain("<table");
    expect(text(open)).toContain("01 Mar 2026");
    expect(open).not.toContain("DO NOT SHOW");
  });

  it("shows last_text in observations and not the stored date", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    const observed = section(markup, "ipo-pipe-observations");
    expect(observed).toContain("Returned this week");
    expect(observed).not.toContain("01 Oct 2026");
    expect(text(observed)).toContain("Last communication");
  });

  it("names SEBI's date and links the document once, off this site", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    const body = text(markup);
    expect(body.match(/Source: SEBI, processing status as on 16 Oct 2026/g)).toHaveLength(6);
    expect(body).toContain("Data to 16 Oct 2026");
    expect(body).toContain("checked 20 Dec, 09:30 IST");
    expect(body).not.toContain("ipo.pipeline");
    const link = anchor(markup, PDF);
    expect(link).toContain('target="_blank"');
    expect(link).toContain('rel="noreferrer"');
    expect(markup.match(new RegExp(PDF.replace(/[.]/g, "\\."), "g"))).toHaveLength(1);
    expect(markup.match(/SEBI(?:&#x27;|')s document/g)).toHaveLength(1);
  });

  it("does not pick a date or a document when the rows disagree", async () => {
    gate.mockResolvedValue(policy("shown"));
    pipeline.mockResolvedValue({
      ok: true,
      readAt: "2024-12-20T04:00:00Z",
      rows: [
        row({ section: "abeyance", position: 1, company: "One", as_on: "2026-10-16", pdf_url: PDF }),
        row({ section: "abeyance", position: 2, company: "Two", as_on: "2026-01-02", pdf_url: "https://www.sebi.gov.in/other.pdf" }),
      ],
    });
    const body = text(renderToStaticMarkup(await page.default()));
    expect(body).toContain("Draft offer documents at SEBI.");
    expect(body).not.toContain("as on");
    expect(body).not.toContain("SEBI's document");
    expect(body).not.toContain("16 Oct 2026");
    expect(body).not.toContain("2 Jan 2026");
  });

  it("shows the tab row with Pipeline current", async () => {
    gate.mockResolvedValue(policy("shown"));
    const markup = renderToStaticMarkup(await page.default());
    expect(anchor(markup, "/ipos/pipeline")).toContain('aria-current="page"');
    expect(anchor(markup, "/ipos")).not.toContain("aria-current");
    expect(anchor(markup, "/ipos/years")).not.toContain("aria-current");
    expect(anchor(markup, "/ipos/statistics")).not.toContain("aria-current");
    const at = (href: string) => markup.indexOf(`href="${href}"`);
    expect(at("/ipos")).toBeLessThan(at("/ipos/years"));
    expect(at("/ipos/years")).toBeLessThan(at("/ipos/statistics"));
    expect(at("/ipos/statistics")).toBeLessThan(at("/ipos/pipeline"));
  });

  it("takes no props, so it stays prerendered, and it is never indexed", () => {
    expect(page.default).toHaveLength(0);
    expect(page.metadata.robots).toEqual({ index: false, follow: false });
    expect(page.metadata.description).toBe("Draft offer documents at SEBI. Informational only, not investment advice.");
  });

  it("uses none of the banned words and is not in the menu", async () => {
    gate.mockResolvedValue(policy("shown"));
    const body = text(renderToStaticMarkup(await page.default()));
    expect(bannedWordsIn(body)).toEqual([]);
    expect(body.toLowerCase()).not.toContain("grey market");
    const hrefs = NAV.flatMap((group) => group.items.flatMap((item) => [item.href, ...(item.sections ?? []).map((section) => section.href)]));
    expect(hrefs).not.toContain("/ipos/pipeline");
    expect(SUGGESTED_PAGES.map((link) => link.href)).not.toContain("/ipos/pipeline");
  });
});
