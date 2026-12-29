// The issue page's rules: every split, both books, every return state, a price line that is not rescaled, and a
// missing Nifty IPO index. Figures are the ones the rows store.
import { describe, expect, it } from "vitest";
import {
  chartSeries,
  chosenBookDate,
  exchangesLabel,
  filedAmount,
  industryLabel,
  issueDataTo,
  issueListed,
  niftyIpoMissing,
  niftyIpoNote,
  NIFTY_IPO_AFTER,
  NIFTY_IPO_NONE,
  performanceRows,
  relativePoints,
  splitParts,
  stoppedTradingLine,
  subscriptionBook,
  RETURN_WORDS,
} from "@/lib/ipo/detail";
import type { IpoDetailRow, IpoPriceRow, IpoReturnRow, IpoSubscriptionRow } from "@/lib/queries/api";

function part(kind: IpoDetailRow["split_kind"], amounts: Partial<Pick<IpoDetailRow, "fresh_shares" | "fresh_rupees" | "ofs_shares" | "ofs_rupees">> = {}) {
  return splitParts({
    split_kind: kind,
    fresh_shares: null,
    fresh_rupees: null,
    ofs_shares: null,
    ofs_rupees: null,
    ...amounts,
  });
}

function book(partial: Partial<IpoSubscriptionRow> & Pick<IpoSubscriptionRow, "book_date" | "category" | "label" | "sort">): IpoSubscriptionRow {
  return {
    slug: "orklaindia",
    as_on: null,
    is_final: false,
    offered: 100,
    bid: 200,
    times: 2,
    times_derived: false,
    ...partial,
  };
}

function ret(partial: Partial<IpoReturnRow> & Pick<IpoReturnRow, "base" | "horizon" | "state">): IpoReturnRow {
  return {
    slug: "orklaindia",
    on_date: null,
    value: null,
    nifty_ipo: null,
    nifty_50: null,
    excess_nifty_ipo: null,
    excess_nifty_50: null,
    ...partial,
  };
}

function price(partial: Partial<IpoPriceRow> & Pick<IpoPriceRow, "trade_date" | "close">): IpoPriceRow {
  return { slug: "orklaindia", is_weekly: false, rel: null, nifty_ipo_rel: null, nifty_50_rel: null, ...partial };
}

describe("split kinds", () => {
  it("shows each filed part, in shares or rupees, with up to", () => {
    const both = part("both", { fresh_shares: 1_000_000, ofs_rupees: 5_000_000_000, ofs_shares: 10 });
    expect(both.fresh).toEqual({ kind: "amount", text: "up to 10,00,000 shares" });
    expect(both.ofs).toEqual({ kind: "amount", text: "up to 10 shares, up to ₹500 cr" });
    expect(part("fresh_only", { fresh_rupees: 2_000_000_000, ofs_shares: 99 }).ofs).toEqual({ kind: "none" });
    expect(part("fresh_only", { fresh_rupees: 2_000_000_000 }).fresh).toEqual({ kind: "amount", text: "up to ₹200 cr" });
    expect(part("ofs_only", { ofs_shares: 50, fresh_shares: 99 }).fresh).toEqual({ kind: "none" });
    expect(part("ofs_only", { ofs_shares: 50 }).ofs).toEqual({ kind: "amount", text: "up to 50 shares" });
  });

  it("reads N/A when the record does not state the split, even if a number is stored", () => {
    for (const kind of ["not_stated", "no_text"] as const) {
      const split = part(kind, { fresh_shares: 10, ofs_rupees: 10 });
      expect(split.fresh).toEqual({ kind: "unstated" });
      expect(split.ofs).toEqual({ kind: "unstated" });
    }
  });

  it("leaves a stated part blank when neither number was filed", () => {
    expect(part("both").fresh).toEqual({ kind: "blank" });
    expect(filedAmount(null, null)).toBeNull();
  });
});

describe("subscription", () => {
  const retail = book({ book_date: "2024-01-02", category: "rii", label: "Retail Individual Investors(RIIs)", sort: 1, times: 1.5 });
  const institutions = book({ book_date: "2024-01-02", category: "nii", label: "Non Institutional Investors", sort: 2, times: 4 });
  const later = book({ book_date: "2024-01-03", category: "rii", label: "Retail Individual Investors(RIIs)", sort: 1, times: 9.17, is_final: true });

  it("uses the final day when one is filed, and the newest day otherwise", () => {
    expect(chosenBookDate([retail, institutions, later])).toBe("2024-01-03");
    expect(chosenBookDate([retail, institutions])).toBe("2024-01-02");
    const view = subscriptionBook([institutions, retail, later]);
    expect(view.chosen.map((row) => row.category)).toEqual(["rii"]);
    expect(view.days).toEqual(["2024-01-02", "2024-01-03"]);
    expect(view.columns.map((column) => column.label)).toEqual(["Retail Individual Investors(RIIs)", "Non Institutional Investors"]);
  });

  it("takes the later final day when two days are final, in either stored order", () => {
    const early = book({ book_date: "2024-01-02", category: "rii", label: "Retail Individual Investors(RIIs)", sort: 1, is_final: true, times: 1.5 });
    const later = book({ book_date: "2024-01-05", category: "qib", label: "Qualified Institutional Buyers(QIBs)", sort: 2, is_final: true, times: 9.25 });
    expect([chosenBookDate([early, later]), chosenBookDate([later, early])]).toEqual(["2024-01-05", "2024-01-05"]);
  });

  it("keeps one day as a single book and orders categories by the filed sort, not the label", () => {
    const view = subscriptionBook([institutions, retail]);
    expect(view.days).toEqual(["2024-01-02"]);
    expect(view.chosen.map((row) => row.label)).toEqual(["Retail Individual Investors(RIIs)", "Non Institutional Investors"]);
  });
});

describe("return states", () => {
  it("names every state and keeps a null figure null while another figure is set", () => {
    const rows = performanceRows([
      ret({ base: "listing_close", horizon: "m1", state: "pending", value: 0.2 }),
      ret({ base: "issue", horizon: "m1", state: "no_issue_price", value: 0.2 }),
      ret({ base: "listing_close", horizon: "m3", state: "ended", value: 0.5 }),
      ret({ base: "issue", horizon: "m3", state: "held" }),
      ret({ base: "listing_close", horizon: "m6", state: "missing" }),
      ret({ base: "issue", horizon: "m6", state: "ok", value: null, nifty_50: 0.01, nifty_ipo: null, excess_nifty_50: null, excess_nifty_ipo: 0.04 }),
      ret({ base: "listing_close", horizon: "latest", state: "ok", value: 0.2, nifty_50: 0.1, nifty_ipo: 0.05, excess_nifty_50: 0.1, excess_nifty_ipo: 0.15 }),
    ]);
    const byHorizon = new Map(rows.map((row) => [row.horizon, row]));
    expect(rows.map((row) => row.label)).toEqual(["1 month", "3 months", "6 months", "1 year", "2 years", "3 years", "4 years", "5 years", "Latest"]);
    expect(byHorizon.get("m1")?.close).toEqual({ kind: "words", text: RETURN_WORDS.pending });
    expect(byHorizon.get("m1")?.issue).toEqual({ kind: "words", text: "N/A" });
    expect(byHorizon.get("m3")?.close).toEqual({ kind: "words", text: "Stopped trading" });
    expect(byHorizon.get("m3")?.issue).toEqual({ kind: "words", text: "Held while a share action is checked" });
    expect(byHorizon.get("m6")?.close).toEqual({ kind: "words", text: "Not traded" });
    expect(byHorizon.get("m6")?.issue).toEqual({
      kind: "figures",
      figures: { value: null, nifty50: 0.01, niftyIpo: null, excess50: null, excessIpo: 0.04 },
    });
    expect(byHorizon.get("y1")?.close).toEqual({ kind: "absent" });
    expect(byHorizon.get("latest")?.close).toMatchObject({ kind: "figures", figures: { value: 0.2, niftyIpo: 0.05 } });
  });
});

describe("the price lines", () => {
  const prices = [
    price({ trade_date: "2024-02-01", close: 110, rel: 110, nifty_50_rel: null, nifty_ipo_rel: 105 }),
    price({ trade_date: "2024-01-01", close: 100, rel: 100, nifty_50_rel: 100, nifty_ipo_rel: 100 }),
  ];

  it("copies the stored relatives and does not rescale them", () => {
    expect(relativePoints(prices, "rel")).toEqual([
      { time: "2024-01-01", value: 100 },
      { time: "2024-02-01", value: 110 },
    ]);
    const nifty50 = chartSeries(prices, "nifty50");
    expect(nifty50.map((series) => series.entity)).toEqual(["IN", "third"]);
    expect(nifty50[0]?.data).toEqual([
      { time: "2024-01-01", value: 100 },
      { time: "2024-02-01", value: 110 },
    ]);
    expect(nifty50[1]?.data).toEqual([{ time: "2024-01-01", value: 100 }]);
    expect(chartSeries(prices, "niftyIpo")[1]?.data).toEqual([
      { time: "2024-01-01", value: 100 },
      { time: "2024-02-01", value: 105 },
    ]);
    expect(chartSeries(prices, "nifty50").length).toBeLessThanOrEqual(2);
  });

  it("treats an issue whose every Nifty IPO value is null as before that index", () => {
    const early = [price({ trade_date: "2016-06-01", close: 50, rel: 100, nifty_50_rel: 100, nifty_ipo_rel: null })];
    expect(niftyIpoMissing(early)).toBe(true);
    expect(niftyIpoMissing([])).toBe(false);
    expect(niftyIpoNote(early)).toBe(NIFTY_IPO_AFTER);
    expect(niftyIpoNote([price({ trade_date: "2023-06-01", close: 50 })])).toBe(NIFTY_IPO_NONE);
    expect(niftyIpoMissing(prices)).toBe(false);
    expect(chartSeries(early, "nifty50").map((series) => series.id)).toEqual(["company", "nifty-50"]);
  });

  it("lets a later row for the same day replace the earlier value, including a null", () => {
    const rows = [
      price({ trade_date: "2024-01-01", close: 100, rel: 100 }),
      price({ trade_date: "2024-01-01", close: 100, rel: null, is_weekly: true }),
    ];
    expect(relativePoints(rows, "rel")).toEqual([]);
  });
});

describe("the header's lines", () => {
  it("names an unclassified industry, the exchanges as filed, and the last trade", () => {
    expect(industryLabel(null)).toBe("Unclassified");
    expect(industryLabel("Banks")).toBe("Banks");
    expect(exchangesLabel(["NSE", "BSE"])).toBe("NSE, BSE");
    expect(exchangesLabel([])).toBeNull();
    expect(stoppedTradingLine("2025-10-27")).toBe("No trades on NSE since 27 Oct 2025");
    expect(issueListed("listed")).toBe(true);
    for (const status of ["upcoming", "open", "closed"] as const) expect(issueListed(status)).toBe(false);
  });

  it("dates the issue from books, prices and returns, and leaves out dates that can still be to come", () => {
    const detail = {
      open_date: "2027-06-01",
      close_date: "2027-06-03",
      listing_date: "2027-06-10",
      allotment_date: "2027-06-08",
      refund_date: "2027-06-09",
      demat_date: "2027-06-09",
      last_traded: null,
      return_date: null,
      book_as_on: "2026-12-17T20:30:00Z",
    };
    // 20:30 UTC is the next calendar day in IST. The later timetable dates are not used.
    expect(issueDataTo(detail, [], [], [])).toBe("2026-12-18");
    expect(issueDataTo({ ...detail, book_as_on: null }, [], [], [])).toBeNull();
    expect(
      issueDataTo(
        { ...detail, book_as_on: null, last_traded: "2025-10-27", return_date: "2025-11-01" },
        [{ book_date: "2025-10-03", as_on: "2025-10-03T18:30:00Z" }],
        [{ on_date: "2025-12-01" }],
        [{ trade_date: "2025-10-20" }],
      ),
    ).toBe("2025-12-01");
  });
});
