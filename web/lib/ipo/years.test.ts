// The 1-to-5-year page's rows, filters and empty cells. Test rows, not real figures.
// A year is found by its year field. A null figure is "too few". A count is never turned into that word here.
import { describe, expect, it } from "vitest";
import {
  afterLabel,
  allFiveWithoutFigure,
  applyYearFilters,
  endedLine,
  hasFiveYears,
  horizonFor,
  horizonIpos,
  horizonKeyOptions,
  horizonReturn,
  horizonShare,
  leadFor,
  leadIpos,
  leadPoints,
  leadShare,
  yearCell,
  yearSortValue,
  yearsDataTo,
  NO_YEAR_FILTERS,
} from "@/lib/ipo/years";
import { UNCLASSIFIED } from "@/lib/ipo/list";
import type { IpoHorizonStatRow, IpoLeadRow, IpoYear, IpoYearsRow } from "@/lib/queries/api";

function horizon(partial: Partial<IpoHorizonStatRow> & Pick<IpoHorizonStatRow, "key" | "year">): IpoHorizonStatRow {
  return {
    sort: 0,
    issues: 66,
    n: 40,
    ended: 0,
    mean: 0.2,
    median: 0.1,
    median_nifty_50: 0.05,
    median_excess: 0.04,
    share_ahead: 0.55,
    share_below_listing: 0.22,
    share_below_issue: 0.3,
    ...partial,
  };
}

function lead(partial: Partial<IpoLeadRow> & Pick<IpoLeadRow, "group" | "year">): IpoLeadRow {
  return { n: 30, ended: 4, share_ahead: 0.5, median_excess: 0.04, ...partial };
}

function entry(partial: Partial<IpoYear> & Pick<IpoYear, "year">): IpoYear {
  return { on_date: null, state: "ok", value: null, from_issue: null, nifty_50: null, excess_nifty_50: null, ...partial };
}

function ipo(partial: Partial<IpoYearsRow> & Pick<IpoYearsRow, "slug" | "company">): IpoYearsRow {
  return {
    symbol: null,
    now_symbol: null,
    listing_date: "2020-06-01",
    industry: "Banks",
    issue_price: 100,
    listing_close: 110,
    last_traded: null,
    note: null,
    years: [],
    ...partial,
  };
}

const NULLS = { mean: null, median: null, median_nifty_50: null, median_excess: null, share_ahead: null, share_below_listing: null, share_below_issue: null };

describe("horizon keys and rows", () => {
  const rows = [
    horizon({ key: "999", year: 1, sort: 1, median: 0.01 }),
    horizon({ key: "all", year: 5, sort: 9, median: 0.5 }),
    horizon({ key: "beta", year: 1, sort: 0 }),
    horizon({ key: "2016", year: 2, sort: 80, median: 0.16 }),
    horizon({ key: "1000", year: 1, sort: 3, median: 0.1 }),
    horizon({ key: "2024", year: 1, sort: 1, median: 0.24 }),
    horizon({ key: "2024", year: 5, sort: 99, median: 0.99 }),
    horizon({ key: "all", year: 1, sort: 0, median: 0.11 }),
  ];

  it("lists listing years newest first, as numbers, and leaves all and sort out of that order", () => {
    expect(horizonKeyOptions(rows)).toEqual(["2024", "2016", "1000", "999", "beta"]);
  });

  it("finds a year by its year field, not by its place in the list or by sort", () => {
    expect(horizonFor(rows, "2024", 1)?.median).toBe(0.24);
    expect(horizonFor(rows, "2024", 5)?.median).toBe(0.99);
    expect(horizonFor(rows, "all", 1)?.median).toBe(0.11);
    expect(horizonFor(rows, "2024", 3)).toBeUndefined();
    expect(horizonFor(rows, "2016", 1)).toBeUndefined();
  });
});

describe("horizon cells", () => {
  it("shows n, not issues, and a null figure as too few even when n is large", () => {
    const row = horizon({ key: "all", year: 1, issues: 66, n: 100, ended: 5, ...NULLS, median: null });
    expect(horizonIpos(row)).toEqual({ kind: "count", value: 100 });
    expect(horizonIpos(horizon({ key: "all", year: 1, issues: 300, n: 294, ended: 5 }))).toEqual({ kind: "count", value: 294 });
    expect(horizonReturn(row, "median")).toEqual({ kind: "few" });
    expect(horizonReturn(row, "mean")).toEqual({ kind: "few" });
    expect(horizonShare(row, "share_ahead")).toEqual({ kind: "few" });
  });

  it("shows a stored figure when n is under 5, including a zero", () => {
    const row = horizon({ key: "2024", year: 2, n: 3, issues: 8, median: 0, mean: -0.041, share_below_listing: 0.22, median_nifty_50: null });
    expect(horizonReturn(row, "median")).toEqual({ kind: "return", value: 0 });
    expect(horizonReturn(row, "mean")).toEqual({ kind: "return", value: -0.041 });
    expect(horizonReturn(row, "median_nifty_50")).toEqual({ kind: "few" });
    expect(horizonShare(row, "share_below_listing")).toEqual({ kind: "share", value: 0.22 });
    expect(horizonIpos(row)).toEqual({ kind: "count", value: 3 });
    expect(horizonIpos(horizon({ key: "all", year: 2, issues: 6, n: 4 }))).toEqual({ kind: "count", value: 4 });
  });

  it("calls a missing row not reached, and never a zero", () => {
    expect(horizonIpos(undefined)).toEqual({ kind: "unreached" });
    expect(horizonReturn(undefined, "mean")).toEqual({ kind: "unreached" });
    expect(horizonShare(undefined, "share_below_issue")).toEqual({ kind: "unreached" });
  });

  it("writes the stopped-trading line only when ended is a whole number above 0", () => {
    expect(endedLine(5)).toBe("5 more stopped trading first");
    expect(endedLine(1200)).toBe("1,200 more stopped trading first");
    expect(endedLine(0)).toBeNull();
    expect(endedLine(-3)).toBeNull();
    expect(endedLine(1.5)).toBeNull();
  });
});

describe("lead cells", () => {
  const rows = [
    lead({ group: "behind", year: 5, n: 9, share_ahead: 0.4, median_excess: null }),
    lead({ group: "ahead", year: 2, n: 100, share_ahead: null, median_excess: 0.04 }),
    lead({ group: "ahead", year: 5, n: 12, share_ahead: 0.25, median_excess: -0.01 }),
  ];

  it("finds a group by its year field, not by its place in the list", () => {
    expect(leadFor(rows, "ahead", 5)?.share_ahead).toBe(0.25);
    expect(leadFor(rows, "behind", 5)?.n).toBe(9);
    expect(leadFor(rows, "ahead", 4)).toBeUndefined();
    expect(leadFor(rows, "behind", 2)).toBeUndefined();
  });

  it("says too few for a null figure, and not because n is under 10", () => {
    const few = leadFor(rows, "ahead", 2);
    const small = leadFor(rows, "behind", 5);
    expect(leadIpos(few)).toEqual({ kind: "count", value: 100 });
    expect(leadShare(few)).toEqual({ kind: "few" });
    expect(leadPoints(few)).toEqual({ kind: "points", value: 0.04 });
    expect(leadShare(small)).toEqual({ kind: "share", value: 0.4 });
    expect(leadPoints(small)).toEqual({ kind: "few" });
    expect(leadIpos(undefined)).toEqual({ kind: "unreached" });
    expect(leadShare(undefined)).toEqual({ kind: "unreached" });
  });
});

describe("one IPO's years", () => {
  const scrambled = ipo({
    slug: "scramble",
    company: "Scramble",
    note: "Price withheld.",
    years: [
      entry({ year: 5, state: "pending", value: 0.99, from_issue: 0.5, excess_nifty_50: 0.8, nifty_50: 0.7 }),
      entry({ year: 2, state: "ended", value: 0.5, excess_nifty_50: 0.5 }),
      entry({ year: 4, state: "missing", value: 0.4, excess_nifty_50: 0.4 }),
      entry({ year: 3, state: "held", value: 0.3, excess_nifty_50: 0.3 }),
      entry({ year: 1, state: "ok", value: 0.123, from_issue: 0.123, nifty_50: 0.081, excess_nifty_50: 0.04 }),
    ],
  });

  it("reads each year by its year field, and a state other than ok hides the stored number", () => {
    expect(yearCell(scrambled, 1, "return")).toEqual({ kind: "return", value: 0.123, under: 0.123, note: null });
    expect(yearCell(scrambled, 1, "excess")).toEqual({ kind: "points", value: 0.04, under: 0.081, note: null });
    expect(yearCell(scrambled, 5, "return")).toEqual({ kind: "pending", note: null });
    expect(yearCell(scrambled, 2, "excess")).toEqual({ kind: "ended", note: null });
    expect(yearCell(scrambled, 3, "return")).toEqual({ kind: "held", note: null });
    expect(yearCell(scrambled, 4, "excess")).toEqual({ kind: "na", note: null });
    expect(yearSortValue(scrambled, 1, "return")).toBe(0.123);
    expect(yearSortValue(scrambled, 1, "excess")).toBe(0.04);
    expect(yearSortValue(scrambled, 5, "return")).toBeNull();
    expect(yearSortValue(scrambled, 2, "excess")).toBeNull();
  });

  it("sorts by the figure on top, not by the line under it, and keeps a zero", () => {
    const row = ipo({
      slug: "zero",
      company: "Zero",
      years: [entry({ year: 1, state: "ok", value: 0, from_issue: 0.9, excess_nifty_50: -0.02, nifty_50: 0.081 })],
    });
    expect(yearSortValue(row, 1, "return")).toBe(0);
    expect(yearCell(row, 1, "return")).toMatchObject({ under: 0.9 });
    expect(yearSortValue(row, 1, "excess")).toBe(-0.02);
    expect(yearCell(row, 1, "excess")).toMatchObject({ under: 0.081 });
  });

  it("uses the row note as the tooltip only when all five top figures are null", () => {
    const empty = ipo({
      slug: "empty",
      company: "Empty",
      note: "Price withheld.",
      years: [
        entry({ year: 1, state: "missing" }),
        entry({ year: 2, state: "no_issue_price", value: 0.77 }),
        entry({ year: 3, state: "ok", value: null, excess_nifty_50: null }),
      ],
    });
    expect(allFiveWithoutFigure(empty, "return")).toBe(true);
    expect(yearCell(empty, 1, "return")).toEqual({ kind: "na", note: "Price withheld." });
    expect(yearCell(empty, 2, "excess")).toEqual({ kind: "na", note: "Price withheld." });
    expect(yearCell(empty, 3, "return")).toEqual({ kind: "dash", note: "Price withheld." });
    expect(yearCell(empty, 5, "return")).toEqual({ kind: "pending", note: "Price withheld." });
    expect(yearCell(scrambled, 5, "return").note).toBeNull();
  });

  it("drops the note in a view that still has a figure", () => {
    const row = ipo({
      slug: "one",
      company: "One Side",
      note: "Price withheld.",
      years: [entry({ year: 1, state: "ok", value: null, excess_nifty_50: 0.04, nifty_50: 0.081 })],
    });
    expect(yearCell(row, 1, "return")).toEqual({ kind: "dash", note: "Price withheld." });
    expect(yearCell(row, 1, "excess")).toEqual({ kind: "points", value: 0.04, under: 0.081, note: null });
  });

  it("labels the years", () => {
    expect(afterLabel(1)).toBe("1 year");
    expect(afterLabel(5)).toBe("5 years");
  });
});

describe("filters and the latest date", () => {
  const rows = [
    ipo({ slug: "new", company: "New", listing_date: "2024-06-01", industry: "Software", years: [entry({ year: 5, state: "pending" })] }),
    ipo({ slug: "old", company: "Old", listing_date: "2016-02-01", industry: null, years: [entry({ year: 1, state: "ok", value: 0.1 })] }),
    ipo({
      slug: "full",
      company: "Full",
      listing_date: "2016-08-01",
      industry: "Banks",
      years: [entry({ year: 4, state: "ok", value: 0.2 }), entry({ year: 5, state: "ended", value: 0.2 })],
    }),
    ipo({ slug: "na", company: "No Price", listing_date: "2020-01-02", industry: "Banks", years: [entry({ year: 5, state: "no_issue_price" })] }),
    ipo({ slug: "held", company: "Held Co", listing_date: "2020-05-01", industry: "Software", years: [entry({ year: 5, state: "missing" })] }),
  ];

  const slugs = (filters: Parameters<typeof applyYearFilters>[1]) => applyYearFilters(rows, filters).map((row) => row.slug);

  it("filters by the listing year, not by another date", () => {
    expect(slugs({ ...NO_YEAR_FILTERS, year: "2024" })).toEqual(["new"]);
    expect(slugs({ ...NO_YEAR_FILTERS, year: "2016" })).toEqual(["old", "full"]);
  });

  it("filters by NSE industry, and Unclassified matches a missing one", () => {
    expect(slugs({ ...NO_YEAR_FILTERS, industry: "Software" })).toEqual(["new", "held"]);
    expect(slugs({ ...NO_YEAR_FILTERS, industry: UNCLASSIFIED })).toEqual(["old"]);
    expect(slugs({ ...NO_YEAR_FILTERS, industry: "Banks" })).toEqual(["full", "na"]);
  });

  it("keeps only IPOs whose year 5 has been reached, found by the year field", () => {
    expect(hasFiveYears(rows[0]!)).toBe(false);
    expect(hasFiveYears(rows[1]!)).toBe(false);
    expect(hasFiveYears(rows[2]!)).toBe(true);
    expect(hasFiveYears(rows[3]!)).toBe(true);
    expect(hasFiveYears(rows[4]!)).toBe(true);
    expect(slugs({ ...NO_YEAR_FILTERS, fiveYears: true })).toEqual(["full", "na", "held"]);
  });

  it("takes the latest stored date and ignores anything that is not a date", () => {
    const dated = [
      ipo({ slug: "a", company: "A", listing_date: "2020-01-15", last_traded: "2025-10-27", years: [entry({ year: 1, on_date: "2026-12-18" })] }),
      ipo({ slug: "b", company: "B", listing_date: "2024-06-01", years: [entry({ year: 2, on_date: "not-a-date" })] }),
    ];
    expect(yearsDataTo(dated)).toBe("2026-12-18");
    expect(yearsDataTo([])).toBeNull();
  });
});
