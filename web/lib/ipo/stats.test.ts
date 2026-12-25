// The statistics view mixes years and buckets. Years go newest first. Buckets follow `sort`, never the text of
// the key. "none" is a sentence. A withheld listing-day record is the four nulls together.
import { describe, expect, it } from "vitest";
import { bucketLabel, bucketRows, gainsWithheld, moneyCoverage, noSubscriptionSentences, yearNumber, yearRows } from "@/lib/ipo/stats";
import type { IpoStatRow } from "@/lib/queries/api";

function row(partial: Partial<IpoStatRow> & Pick<IpoStatRow, "kind" | "key" | "sort">): IpoStatRow {
  return {
    issues: 10,
    money: 1_000_000_000,
    money_issues: 10,
    n_gain: 10,
    median_open: 0.1,
    median_close: 0.05,
    share_below_open: 0.2,
    share_below_close: 0.3,
    ...partial,
  };
}

describe("yearRows", () => {
  it("lists years newest first, and does not follow sort or the text of the key", () => {
    const rows = [
      row({ kind: "year", key: "999", sort: 1 }),
      row({ kind: "year", key: "1000", sort: 2 }),
      row({ kind: "bucket", key: "lt3", sort: 0 }),
      row({ kind: "year", key: "2024", sort: 9 }),
      row({ kind: "year", key: "2016", sort: 0 }),
    ];
    expect(yearRows(rows).map((item) => item.key)).toEqual(["2024", "2016", "1000", "999"]);
    expect(yearNumber("2024")).toBe(2024);
    expect(yearNumber("2016a")).toBeNull();
  });
});

describe("bucketRows", () => {
  it("follows sort, not the text of the key or the label", () => {
    const rows = [
      row({ kind: "bucket", key: "ge50", sort: 4 }),
      row({ kind: "bucket", key: "lt3", sort: 1 }),
      row({ kind: "year", key: "2024", sort: 0 }),
      row({ kind: "bucket", key: "10to50", sort: 3 }),
      row({ kind: "bucket", key: "none", sort: 5, issues: 14 }),
      row({ kind: "bucket", key: "3to10", sort: 2 }),
      row({ kind: "bucket", key: "other", sort: 0 }),
    ];
    expect(bucketRows(rows).map((item) => item.key)).toEqual(["lt3", "3to10", "10to50", "ge50"]);
    expect(bucketRows(rows).map((item) => bucketLabel(item.key))).toEqual([
      "Under 3×",
      "3× to under 10×",
      "10× to under 50×",
      "50× and over",
    ]);
  });

  it("follows a reversed sort instead of the usual label order", () => {
    const rows = [
      row({ kind: "bucket", key: "lt3", sort: 4 }),
      row({ kind: "bucket", key: "3to10", sort: 3 }),
      row({ kind: "bucket", key: "10to50", sort: 2 }),
      row({ kind: "bucket", key: "ge50", sort: 1 }),
    ];
    expect(bucketRows(rows).map((item) => bucketLabel(item.key))).toEqual([
      "50× and over",
      "10× to under 50×",
      "3× to under 10×",
      "Under 3×",
    ]);
  });

  it("refuses a label for a key that is not one of the four", () => {
    expect(() => bucketLabel("none")).toThrow(RangeError);
    expect(() => bucketLabel("10to50 ")).toThrow(RangeError);
  });
});

describe("gainsWithheld", () => {
  const empty = { median_open: null, median_close: null, share_below_open: null, share_below_close: null };

  it("is withheld only when all four listing-day figures are null", () => {
    expect(gainsWithheld(row({ kind: "year", key: "2016", sort: 1, ...empty, n_gain: 5 }))).toBe(true);
    expect(gainsWithheld(row({ kind: "year", key: "2016", sort: 1, ...empty, n_gain: 4 }))).toBe(true);
    expect(gainsWithheld(row({ kind: "year", key: "2024", sort: 2, median_open: 0.1, median_close: null, share_below_open: null, share_below_close: null, n_gain: 4 }))).toBe(false);
  });
});

describe("moneyCoverage", () => {
  it("names the IPOs in the total only when that is fewer than the year's IPOs, and never when the money is missing", () => {
    expect(moneyCoverage(row({ kind: "year", key: "2024", sort: 1, money: 1_625_170_000_000, money_issues: 88, issues: 90 }))).toBe("88 of 90 IPOs");
    expect(moneyCoverage(row({ kind: "year", key: "2024", sort: 1, money: 1_000_000_000, money_issues: 90, issues: 90 }))).toBeNull();
    expect(moneyCoverage(row({ kind: "year", key: "2024", sort: 1, money: 1_000_000_000, money_issues: 91, issues: 90 }))).toBeNull();
    expect(moneyCoverage(row({ kind: "year", key: "2024", sort: 1, money: null, money_issues: 88, issues: 90 }))).toBeNull();
  });
});

describe("noSubscriptionSentences", () => {
  it("turns the none bucket into a sentence and leaves a zero count out", () => {
    const rows = [
      row({ kind: "bucket", key: "none", sort: 2, issues: 14 }),
      row({ kind: "bucket", key: "none", sort: 1, issues: 0 }),
      row({ kind: "bucket", key: "lt3", sort: 0, issues: 3 }),
      row({ kind: "bucket", key: "none", sort: 3, issues: 1 }),
    ];
    expect(noSubscriptionSentences(rows)).toEqual([
      "14 IPOs have no usable subscription record.",
      "1 IPO has no usable subscription record.",
    ]);
  });
});
