// The two panels of /ipos, rendered to the HTML the server sends. Test rows, not real figures.
// An empty cell is "N/A" with the row's note, or a dash when it has none. A held book reads "Held".
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { IpoList } from "@/components/ipo/IpoList";
import { EN_DASH, NOT_AVAILABLE } from "@/lib/format";
import { NO_IPO_FILTERS } from "@/lib/ipo/list";
import type { IpoRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";

const text = (markup: string) =>
  markup
    .replace(/<span class="sr-only">[^<]*<\/span>/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&#x27;/g, "'")
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ")
    .trim();

function ipo(partial: Partial<IpoRow> & Pick<IpoRow, "slug" | "company" | "status">): IpoRow {
  return {
    symbol: null,
    open_date: "2026-01-01",
    close_date: "2026-01-03",
    listing_date: partial.status === "listed" ? "2024-01-10" : null,
    price_low: 700,
    price_high: 742,
    issue_price: 742,
    lot_size: 20,
    issue_rupees: 5_000_000_000,
    industry: "Banks",
    total_times: 1.5,
    times_derived: false,
    book_state: "final",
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

const LONG = "A".repeat(60);
const BOOK = "2026-12-17T11:30:00+05:30";

const rows: IpoRow[] = [
  ipo({
    slug: "live",
    company: "Live Book",
    status: "open",
    open_date: "2026-12-15",
    close_date: "2026-12-17",
    price_low: 700,
    price_high: 742,
    total_times: 9.17,
    times_derived: true,
    book_state: "live",
    book_as_on: BOOK,
  }),
  ipo({
    slug: "soon",
    company: "No Price",
    status: "upcoming",
    open_date: "2026-04-01",
    price_low: null,
    price_high: null,
    issue_price: null,
    issue_rupees: null,
    total_times: null,
    book_state: "none",
  }),
  ipo({ slug: "wait", company: "Closed One", status: "closed", open_date: "2025-12-01", price_low: 100, price_high: 100 }),
  ipo({
    slug: "gain",
    company: "Gain Co",
    status: "listed",
    listing_date: "2024-06-01",
    industry: "Software",
    issue_rupees: 2_000_000_000,
    listing_gain_open: 0.2,
    listing_gain_close: 0.15,
    listing_note: "This note does not replace a value.",
    return_listing: 0.123,
    return_issue: 0.2,
    excess_nifty_ipo: 0.04,
    excess_nifty_50: -0.01,
  }),
  ipo({
    slug: "loss",
    company: "Loss Co",
    status: "listed",
    listing_date: "2024-01-15",
    listing_gain_open: -0.1,
    listing_gain_close: -0.05,
    return_listing: -0.08,
    excess_nifty_ipo: 0.04,
    excess_nifty_50: 0.04,
    book_as_on: BOOK,
    total_times: 3,
  }),
  ipo({
    slug: "held-price",
    company: "Held Price",
    status: "listed",
    listing_date: "2023-03-01",
    listing_note: "Price withheld.",
    return_note: null,
  }),
  ipo({
    slug: "bse",
    company: "Bse First",
    status: "listed",
    listing_date: "2022-02-01",
    industry: null,
    issue_rupees: null,
    listing_note: "Listed on BSE first.",
    return_note: "Listed on BSE first.",
  }),
  ipo({
    slug: "held-book",
    company: "Held Book",
    status: "listed",
    listing_date: "2021-05-01",
    book_state: "held",
    total_times: 9.17,
    issue_price: null,
  }),
  ipo({
    slug: "renamed",
    company: LONG,
    status: "listed",
    listing_date: "2020-08-01",
    now_symbol: "LTM",
    last_traded: "2025-10-27",
    return_listing: null,
    return_issue: 0.05,
    return_note: "No close on the first day.",
  }),
];

function html(list: IpoRow[] = rows, filters = NO_IPO_FILTERS, initialSort?: { id: string; desc: boolean }) {
  return renderToStaticMarkup(
    <IpoList rows={list} openFooter="Source: NSE" listedFooter="Source: NSE" initialFilters={filters} initialSort={initialSort} />,
  );
}

function listedTable(markup: string): string {
  const parts = markup.split("<table");
  const found = parts.find((part) => part.includes("Against Nifty IPO"));
  if (!found) throw new Error("listed table missing");
  return `<table${found}`;
}

function headerIndex(table: string, header: string): number {
  const head = table.slice(table.indexOf("<thead"), table.indexOf("</thead>"));
  const headers = [...head.matchAll(/<th\b[\s\S]*?<\/th>/g)].map((match) => text(match[0]));
  const index = headers.indexOf(header);
  if (index < 0) throw new Error(headers.join(" | "));
  return index;
}

function rowCells(table: string, company: string): string[] {
  const body = table.slice(table.indexOf("<tbody"), table.indexOf("</tbody>"));
  const row = [...body.matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((match) => match[0]).find((item) => item.includes(company));
  if (!row) throw new Error(`${company} missing`);
  return [...row.matchAll(/<td\b[\s\S]*?<\/td>/g)].map((match) => text(match[0]));
}

function at(markup: string, names: readonly string[]): number[] {
  return names.map((name) => markup.indexOf(`>${name}<`));
}

function between(markup: string, start: string, end: string): string {
  const from = markup.indexOf(start);
  const to = markup.indexOf(end, from + start.length);
  return markup.slice(from, to === -1 ? undefined : to);
}

describe("open and upcoming", () => {
  const markup = html();

  it("orders open, then upcoming, then awaiting listing, in those words and with no colour", () => {
    const open = between(markup, "Open and upcoming", "Listed since 2016");
    const live = open.indexOf("Live Book");
    const soon = open.indexOf("No Price");
    const closed = open.indexOf("Closed One");
    expect(live).toBeGreaterThan(-1);
    expect(live).toBeLessThan(soon);
    expect(soon).toBeLessThan(closed);
    expect(open).toContain("Open");
    expect(open).toContain("Upcoming");
    expect(open).toContain("Awaiting listing");
    expect(open).not.toContain("text-up");
    expect(open).not.toContain("text-down");
  });

  it("shows the price band, one price when the ends match, a dash when there is none, and the book's time", () => {
    expect(markup).toContain(`₹700.00${EN_DASH}₹742.00`);
    const closed = between(markup, "Closed One", "Listed since 2016");
    expect(closed).toContain("₹100.00");
    expect(closed).not.toContain(EN_DASH);
    expect(markup).toContain('title="Not available"');
    expect(markup).toContain("9.17×");
    expect(markup).toContain("derived");
    expect(markup).toContain('title="This multiple is derived."');
    expect(markup).toContain("17 Dec 2026, 11:30 IST");
    expect(markup.split("17 Dec 2026, 11:30 IST")).toHaveLength(2);
  });

  it("shows a dash when the low of a price band is above the high", () => {
    const inverted = html([ipo({ slug: "bad", company: "Inverted Band", status: "open", price_low: 800, price_high: 700, issue_price: 10 })]);
    const open = between(inverted, "Open and upcoming", "Listed since 2016");
    expect(open).toContain("Inverted Band");
    expect(open).toContain('title="Not available"');
    expect(open).not.toContain("₹800.00");
    expect(open).not.toContain("₹700.00");
    expect(open).not.toContain(EN_DASH);
  });

  it("says when nothing is open or announced", () => {
    const listedOnly = rows.filter((row) => row.status === "listed");
    expect(text(html(listedOnly))).toContain("No mainboard IPO is open or announced right now.");
  });
});

describe("listed since 2016", () => {
  const markup = html();

  it("lists the newest listing first and counts the rows", () => {
    const listed = markup.slice(markup.indexOf("Listed since 2016"));
    expect(listed.indexOf("01 Jun 2024")).toBeLessThan(listed.indexOf("15 Jan 2024"));
    expect(text(markup)).toContain("6 of 6 IPOs");
  });

  it("shows a gain and a loss as deltas, the issue-price return under since listing, and the against columns as points", () => {
    const gain = between(markup, "Gain Co", "Loss Co");
    expect(gain).toContain("text-up");
    expect(gain).toContain("+20.0%");
    expect(gain).toContain("+15.0%");
    expect(gain).toContain("from issue price");
    expect(gain).toContain("+12.3%");
    expect(gain).toContain("−1.0 pts");
    expect(gain).not.toContain("This note does not replace a value.");
    const loss = between(markup, "Loss Co", "Held Price");
    expect(loss).toContain("text-down");
    expect(loss).not.toContain("text-up");
    expect(loss.match(/\+4\.0 pts/g)).toHaveLength(2);
  });

  it("reads an empty cell as N/A with its own note, or a dash when that cell has no note", () => {
    const held = between(markup, "Held Price", "Bse First");
    expect(held.match(/N\/A: Price withheld\./g)).toHaveLength(2);
    expect(held).toContain('title="Not available"');
    expect(held).not.toContain("N/A: Not available");
    const bse = between(markup, "Bse First", "Held Book");
    expect(bse).toContain('title="Listed on BSE first."');
    expect(bse.match(/N\/A: Listed on BSE first\./g)?.length).toBeGreaterThan(1);
    const book = between(markup, "Held Book", LONG);
    expect(book).toContain(">Held<");
    expect(book).not.toContain("9.17×");
    expect(book).toContain('title="Not available"');
  });

  it("puts a changed symbol under the name and the last trade under the listing date", () => {
    const renamed = markup.slice(markup.lastIndexOf(`href="/ipos/renamed"`));
    expect(renamed).toContain(LONG);
    expect(renamed).toContain("now LTM");
    expect(renamed).toContain("last traded 27 Oct 2025");
    expect(renamed).toContain("from issue price");
    expect(renamed).toContain("+5.0%");
    expect(renamed).toContain('title="No close on the first day."');
    const link = markup.match(/<a [^>]*href="\/ipos\/renamed"[^>]*>/)?.[0] ?? "";
    expect(link).toContain("break-words");
    expect(link).toContain("min-h-6");
    expect(link).toContain("min-w-6");
    expect(link).toContain("inline-block");
  });

  it("filters by listing year, industry and issue size, and leaves a row out when the filtered field is empty", () => {
    expect(text(html(rows, { ...NO_IPO_FILTERS, year: "2024" }))).toContain("2 of 6 IPOs");
    expect(text(html(rows, { ...NO_IPO_FILTERS, year: "2024" }))).toContain("Gain Co");
    expect(text(html(rows, { ...NO_IPO_FILTERS, year: "2024" }))).not.toContain("Bse First");
    expect(text(html(rows, { ...NO_IPO_FILTERS, industry: "Unclassified" }))).toContain("1 of 6 IPOs");
    expect(text(html(rows, { ...NO_IPO_FILTERS, industry: "Unclassified" }))).toContain("Bse First");
    expect(text(html(rows, { ...NO_IPO_FILTERS, industry: "Software" }))).toContain("Gain Co");
    expect(text(html(rows, { ...NO_IPO_FILTERS, industry: "Software" }))).not.toContain("Loss Co");
    const sized = text(html(rows, { ...NO_IPO_FILTERS, sizeFrom: "400", sizeTo: "600" }));
    expect(sized).toContain("4 of 6 IPOs");
    expect(sized).not.toContain("Gain Co");
    expect(sized).not.toContain("Bse First");
    const none = html(rows, { ...NO_IPO_FILTERS, year: "1999" });
    expect(text(none)).toContain("No IPO matches these filters.");
    expect(text(none)).toContain("0 of 6 IPOs");
    expect(none).toContain("Returns are price only");
  });

  it("says when nothing has listed, and does not show the returns note or the filters", () => {
    const openOnly = rows.filter((row) => row.status !== "listed");
    const out = html(openOnly);
    expect(text(out)).toContain("No mainboard IPO listed since 2016 is in the record yet.");
    expect(out).not.toContain("Returns are price only");
    expect(out).not.toContain("Listing year");
  });

  it("sorts a held book as an empty subscription, not by its hidden multiple", () => {
    const sorted = [
      ipo({ slug: "one", company: "Shown One", status: "listed", listing_date: "2024-01-01", book_state: "final", total_times: 1 }),
      ipo({ slug: "held", company: "Held Middle", status: "listed", listing_date: "2024-01-02", book_state: "held", total_times: 50 }),
      ipo({ slug: "hundred", company: "Shown Hundred", status: "listed", listing_date: "2024-01-03", book_state: "final", total_times: 100 }),
    ];
    const ascMarkup = html(sorted, NO_IPO_FILTERS, { id: "times", desc: false });
    const ascTable = listedTable(ascMarkup);
    const held = rowCells(ascTable, "Held Middle")[headerIndex(ascTable, "Subscribed")] ?? "";
    expect(held).toContain("Held");
    expect(held).not.toContain("50");
    const asc = at(ascMarkup, ["Shown One", "Shown Hundred", "Held Middle"]);
    expect(asc.every((index) => index > -1)).toBe(true);
    expect(asc[0]).toBeLessThan(asc[1]);
    expect(asc[1]).toBeLessThan(asc[2]);
    const desc = at(html(sorted, NO_IPO_FILTERS, { id: "times", desc: true }), ["Shown Hundred", "Shown One", "Held Middle"]);
    expect(desc.every((index) => index > -1)).toBe(true);
    expect(desc[0]).toBeLessThan(desc[1]);
    expect(desc[1]).toBeLessThan(desc[2]);
  });

  it("sorts a missing since-listing figure last in both directions", () => {
    const listed = [
      ipo({ slug: "up", company: "Up Ten", status: "listed", listing_date: "2024-03-01", return_listing: 0.1 }),
      ipo({ slug: "none", company: "No Figure", status: "listed", listing_date: "2024-02-01", return_listing: null }),
      ipo({ slug: "down", company: "Down Ten", status: "listed", listing_date: "2024-01-01", return_listing: -0.1 }),
    ];
    const ascMarkup = html(listed, NO_IPO_FILTERS, { id: "since", desc: false });
    const ascTable = listedTable(ascMarkup);
    const since = (company: string) => rowCells(ascTable, company)[headerIndex(ascTable, "Since listing")] ?? "";
    expect(since("Up Ten")).toContain("+10.0%");
    expect(since("Down Ten")).toContain("−10.0%");
    expect(since("No Figure")).toContain(NOT_AVAILABLE);
    const asc = at(ascMarkup, ["Down Ten", "Up Ten", "No Figure"]);
    expect(asc.every((index) => index > -1)).toBe(true);
    expect(asc[0]).toBeLessThan(asc[1]);
    expect(asc[1]).toBeLessThan(asc[2]);
    const desc = at(html(listed, NO_IPO_FILTERS, { id: "since", desc: true }), ["Up Ten", "Down Ten", "No Figure"]);
    expect(desc.every((index) => index > -1)).toBe(true);
    expect(desc[0]).toBeLessThan(desc[1]);
    expect(desc[1]).toBeLessThan(desc[2]);
  });

  it("shows Against Nifty IPO from excess_nifty_ipo, and Against Nifty 50 from excess_nifty_50", () => {
    const split = ipo({
      slug: "split",
      company: "Split Points",
      status: "listed",
      listing_date: "2024-06-01",
      excess_nifty_ipo: 0.11,
      excess_nifty_50: 0.22,
    });
    const table = listedTable(html([split]));
    const cells = rowCells(table, "Split Points");
    const ipoColumn = cells[headerIndex(table, "Against Nifty IPO")] ?? "";
    const fiftyColumn = cells[headerIndex(table, "Against Nifty 50")] ?? "";
    expect(ipoColumn).toContain("+11.0 pts");
    expect(ipoColumn).not.toContain("+22.0 pts");
    expect(fiftyColumn).toContain("+22.0 pts");
    expect(fiftyColumn).not.toContain("+11.0 pts");
  });

  it("sorts Against Nifty 50 by excess_nifty_50, not by excess_nifty_ipo", () => {
    const crossed = [
      ipo({ slug: "low", company: "Low Fifty", status: "listed", listing_date: "2024-01-01", excess_nifty_50: 0.1, excess_nifty_ipo: 0.9 }),
      ipo({ slug: "high", company: "High Fifty", status: "listed", listing_date: "2024-02-01", excess_nifty_50: 0.5, excess_nifty_ipo: 0.01 }),
    ];
    const names = ["Low Fifty", "High Fifty"] as const;
    const asc = at(html(crossed, NO_IPO_FILTERS, { id: "nifty_50", desc: false }), names);
    expect(asc[0]).toBeGreaterThan(-1);
    expect(asc[0]).toBeLessThan(asc[1]);
  });

  it("keeps the returns note under the table", () => {
    expect(text(html())).toContain(
      "Returns are price only, measured from the first day's closing price, with the issue price beside it. Issue size is derived: shares valued at the final price. IPOs listed only on BSE aren't covered.",
    );
  });
});

describe("the page's own words", () => {
  it("uses none of the banned words, and never says grey market", () => {
    const markup = [html(), html(rows.filter((row) => row.status === "listed")), html([], NO_IPO_FILTERS), html(rows, { ...NO_IPO_FILTERS, year: "1999" })].join("\n");
    expect(bannedWordsIn(text(markup))).toEqual([]);
    expect(markup.toLowerCase()).not.toContain("grey market");
  });
});
