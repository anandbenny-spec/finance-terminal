// The IPO list's gate, order, filters and empty cells. Test rows, not real figures.
import { describe, expect, it } from "vitest";
import {
  applyIpoFilters,
  bookTime,
  filtersActive,
  industryOptions,
  ipoShown,
  lastTradedLine,
  listedDataTo,
  listedRows,
  listingYears,
  NO_IPO_FILTERS,
  notedCell,
  nowSymbolLine,
  openDataTo,
  openRows,
  statusWord,
  subscriptionCell,
  UNCLASSIFIED,
  type IpoFilters,
} from "@/lib/ipo/list";
import type { IpoRow } from "@/lib/queries/api";

function ipo(partial: Partial<IpoRow> & Pick<IpoRow, "slug" | "company" | "status">): IpoRow {
  return {
    symbol: null,
    open_date: "2024-01-01",
    close_date: "2024-01-03",
    listing_date: partial.status === "listed" ? "2024-01-10" : null,
    price_low: 100,
    price_high: 120,
    issue_price: 120,
    lot_size: 15,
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

const rows = [
  ipo({ slug: "open-late", company: "Open Late", status: "open", open_date: "2026-03-01" }),
  ipo({ slug: "open-early", company: "Open Early", status: "open", open_date: "2026-01-01" }),
  ipo({ slug: "soon", company: "Soon", status: "upcoming", open_date: "2026-04-01" }),
  ipo({ slug: "wait", company: "Wait", status: "closed", open_date: "2025-12-01" }),
  ipo({ slug: "new", company: "New", status: "listed", listing_date: "2024-06-01", industry: "Software", issue_rupees: 2_000_000_000 }),
  ipo({ slug: "old", company: "Old", status: "listed", listing_date: "2016-02-01", open_date: "2024-06-01", industry: null, issue_rupees: 8_000_000_000 }),
  ipo({ slug: "nodate", company: "No Date", status: "listed", listing_date: null, industry: null, issue_rupees: null }),
  ipo({ slug: "mid", company: "Mid", status: "listed", listing_date: "2020-05-01", industry: "Banks", issue_rupees: 5_000_000_000 }),
];

const slugs = (filters: IpoFilters) => applyIpoFilters(listedRows(rows), filters).map((row) => row.slug);

describe("ipoShown", () => {
  const row = (status: "shown" | "labelled" | "hidden", field_key = "site.ipo") => ({ field_key, status, label: null });

  it("is hidden with no row, a hidden row, a different field, or a failed read", () => {
    expect(ipoShown(null)).toBe(false);
    expect(ipoShown([])).toBe(false);
    expect(ipoShown([row("hidden")])).toBe(false);
    expect(ipoShown([row("shown", "site.command_bar")])).toBe(false);
  });

  it("is shown for a shown or labelled row", () => {
    expect(ipoShown([row("shown")])).toBe(true);
    expect(ipoShown([row("labelled")])).toBe(true);
  });
});

describe("the two panels", () => {
  it("orders open, then upcoming, then awaiting listing, by open date", () => {
    expect(openRows(rows).map((row) => row.slug)).toEqual(["open-early", "open-late", "soon", "wait"]);
    expect(statusWord("open")).toBe("Open");
    expect(statusWord("upcoming")).toBe("Upcoming");
    expect(statusWord("closed")).toBe("Awaiting listing");
  });

  it("orders listed rows newest first and leaves a row with no listing date last", () => {
    expect(listedRows(rows).map((row) => row.slug)).toEqual(["new", "mid", "old", "nodate"]);
  });
});

describe("filters", () => {
  it("returns every listed row when nothing is set", () => {
    expect(slugs(NO_IPO_FILTERS)).toEqual(["new", "mid", "old", "nodate"]);
    expect(filtersActive(NO_IPO_FILTERS)).toBe(false);
    expect(filtersActive({ ...NO_IPO_FILTERS, sizeFrom: "abc" })).toBe(false);
  });

  it("filters by the listing year and leaves out a row with no listing date", () => {
    expect(slugs({ ...NO_IPO_FILTERS, year: "2024" })).toEqual(["new"]);
    expect(slugs({ ...NO_IPO_FILTERS, year: "2016" })).toEqual(["old"]);
    // Old listed in 2016 and opened in 2024: the year is the listing year, not the open date.
    expect(slugs({ ...NO_IPO_FILTERS, year: "2024" })).not.toContain("old");
  });

  it("filters by NSE industry, and a missing industry is Unclassified", () => {
    expect(slugs({ ...NO_IPO_FILTERS, industry: "Software" })).toEqual(["new"]);
    expect(slugs({ ...NO_IPO_FILTERS, industry: "Banks" })).toEqual(["mid"]);
    expect(slugs({ ...NO_IPO_FILTERS, industry: UNCLASSIFIED })).toEqual(["old", "nodate"]);
    expect(industryOptions(listedRows(rows))).toEqual(["Banks", "Software", UNCLASSIFIED]);
  });

  it("filters issue size in crore and leaves out a row with no size", () => {
    expect(slugs({ ...NO_IPO_FILTERS, sizeFrom: "400", sizeTo: "600" })).toEqual(["mid"]);
    expect(slugs({ ...NO_IPO_FILTERS, sizeFrom: "700" })).toEqual(["old"]);
    expect(slugs({ ...NO_IPO_FILTERS, sizeTo: "300" })).toEqual(["new"]);
    expect(slugs({ ...NO_IPO_FILTERS, sizeFrom: "1" })).not.toContain("nodate");
    expect(filtersActive({ ...NO_IPO_FILTERS, sizeTo: "300" })).toBe(true);
  });

  it("keeps an issue whose size is exactly the from bound, and leaves out one rupee less", () => {
    const exact = ipo({ slug: "exact", company: "Exact", status: "listed", listing_date: "2024-03-01", issue_rupees: 4_000_000_000 });
    const below = ipo({ slug: "below", company: "Below", status: "listed", listing_date: "2024-02-01", issue_rupees: 3_999_999_999 });
    expect(applyIpoFilters([exact, below], { ...NO_IPO_FILTERS, sizeFrom: "400" }).map((row) => row.slug)).toEqual(["exact"]);
  });

  it("keeps an issue whose size is exactly the to bound, and leaves out one rupee more", () => {
    const exact = ipo({ slug: "exact", company: "Exact", status: "listed", listing_date: "2024-03-01", issue_rupees: 4_000_000_000 });
    const above = ipo({ slug: "above", company: "Above", status: "listed", listing_date: "2024-02-01", issue_rupees: 4_000_000_001 });
    expect(applyIpoFilters([exact, above], { ...NO_IPO_FILTERS, sizeTo: "400" }).map((row) => row.slug)).toEqual(["exact"]);
  });

  it("lists the listing years newest first", () => {
    expect(listingYears(listedRows(rows))).toEqual(["2024", "2020", "2016"]);
  });
});

describe("dates and empty cells", () => {
  it("dates the open panel from the newest book's day in IST, and from nothing else", () => {
    const live = ipo({
      slug: "live",
      company: "Live",
      status: "open",
      open_date: "2027-06-01",
      close_date: "2027-06-03",
      listing_date: "2027-06-10",
      book_as_on: "2026-12-17T20:30:00Z",
    });
    const earlier = ipo({
      slug: "earlier",
      company: "Earlier",
      status: "upcoming",
      open_date: "2028-01-01",
      close_date: "2028-01-03",
      listing_date: "2028-01-10",
      book_as_on: "2026-12-01T10:00:00+05:30",
    });
    // 20:30 UTC is the next calendar day in IST. The later open, close and listing dates are not used.
    expect(openDataTo([earlier, live])).toBe("2026-12-18");
    const noBook = ipo({
      slug: "soon",
      company: "Soon",
      status: "upcoming",
      open_date: "2027-04-01",
      close_date: "2027-04-03",
      listing_date: "2027-04-10",
      book_as_on: null,
    });
    expect(openDataTo([noBook])).toBeNull();
    expect(openDataTo([])).toBeNull();
    const listedBook = ipo({
      slug: "old",
      company: "Old",
      status: "listed",
      listing_date: "2024-01-10",
      book_as_on: "2026-12-17T20:30:00Z",
    });
    expect(openDataTo([listedBook])).toBeNull();
    expect(bookTime("2026-12-17T11:30:00+05:30")).toBe("17 Dec 2026, 11:30 IST");
  });

  it("dates the listed panel from the listing, the last trade and the return, and keeps the newest", () => {
    const traded = ipo({
      slug: "listed",
      company: "Listed",
      status: "listed",
      listing_date: "2024-01-10",
      last_traded: "2025-10-27",
      return_date: "2025-01-01",
    });
    expect(listedDataTo([traded])).toBe("2025-10-27");
    const returned = ipo({
      slug: "returned",
      company: "Returned",
      status: "listed",
      listing_date: "2024-01-10",
      last_traded: "2025-01-01",
      return_date: "2025-10-27",
    });
    expect(listedDataTo([returned])).toBe("2025-10-27");
    expect(lastTradedLine("2025-10-27")).toBe("last traded 27 Oct 2025");
    expect(nowSymbolLine("LTM")).toBe("now LTM");
  });

  it("reads a held book as Held, and any other empty subscription as a dash", () => {
    expect(subscriptionCell(ipo({ slug: "h", company: "H", status: "listed", book_state: "held", total_times: 9.17 }))).toEqual({ kind: "held" });
    expect(subscriptionCell(ipo({ slug: "n", company: "N", status: "listed", book_state: "none", total_times: null }))).toEqual({ kind: "dash" });
    expect(subscriptionCell(ipo({ slug: "v", company: "V", status: "listed", total_times: 9.17 }))).toEqual({ kind: "value" });
  });

  it("reads an empty number as N/A when it has a note and as a dash when it does not, and a value either way", () => {
    expect(notedCell(null, "Listed on BSE first.")).toEqual({ kind: "na", note: "Listed on BSE first." });
    expect(notedCell(null, null)).toEqual({ kind: "dash" });
    expect(notedCell(0.2, "Listed on BSE first.")).toEqual({ kind: "value" });
  });
});
