// The issue page's sections, rendered to the HTML the server sends. Test rows, not real figures.
// A split follows split_kind. A book is the final day, or the held and missing sentences. One filed day
// says the figures are final only when that day's rows are. A return state replaces a stored number.
// Relative prices are copied: a stored 100 stays 100.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { IpoDetail, type IpoFoot } from "@/components/ipo/IpoDetail";
import { IpoPriceChart } from "@/components/ipo/IpoPriceChart";
import { EN_DASH } from "@/lib/format";
import { NIFTY_IPO_AFTER, NIFTY_IPO_NONE, ONE_DAY_BOOK, ONE_DAY_NOT_FINAL, RELATIVE_NOTE, SPLIT_NOTE } from "@/lib/ipo/detail";
import type { IpoDetailRow, IpoPriceRow, IpoReturnRow, IpoSubscriptionRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";

const text = (markup: string) =>
  markup
    .replace(/<span class="sr-only">[^<]*<\/span>/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&#x27;/g, "'")
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ")
    .trim();

const foot: IpoFoot = {
  dataTo: "2026-12-18",
  freshness: null,
  now: "2024-12-20T04:00:00Z",
  documentSources: ["Source: NSE", "Source: SEBI"],
};

function issue(partial: Partial<IpoDetailRow> = {}): IpoDetailRow {
  return {
    slug: "orklaindia",
    company: "Orkla India",
    symbol: "ORKLA",
    status: "listed",
    open_date: "2025-10-01",
    close_date: "2025-10-03",
    listing_date: "2025-10-08",
    price_low: 700,
    price_high: 742,
    issue_price: 10,
    lot_size: 20,
    issue_rupees: 5_000_000_000,
    industry: null,
    total_times: 8.5,
    times_derived: true,
    book_state: "final",
    book_as_on: "2026-12-17T20:30:00Z",
    listing_gain_open: 0.1,
    listing_gain_close: 0.12,
    listing_note: null,
    return_listing: 0.2,
    return_issue: 0.3,
    return_date: "2025-12-01",
    excess_nifty_ipo: null,
    excess_nifty_50: null,
    return_note: null,
    now_symbol: "LTM",
    last_traded: "2025-10-27",
    isin: "INE000000000",
    exchanges: ["NSE", "BSE"],
    registrar: "Link Intime",
    lead_managers: "Alpha Capital\nBeta Capital",
    face_value: 1,
    split_kind: "both",
    fresh_shares: 1000,
    fresh_rupees: 1_230_000_000,
    ofs_shares: 2000,
    ofs_rupees: null,
    allotment_date: "2025-10-06",
    refund_date: "2025-10-06",
    demat_date: "2025-10-07",
    prospectus_url: "https://example.test/p.pdf",
    prospectus_source: "SEBI",
    company_slug: "orkla-india",
    ...partial,
  };
}

function book(partial: Partial<IpoSubscriptionRow> & Pick<IpoSubscriptionRow, "book_date" | "label">): IpoSubscriptionRow {
  return {
    slug: "orklaindia",
    as_on: null,
    is_final: false,
    sort: 1,
    category: "rii",
    offered: 100,
    bid: 200,
    times: 2,
    times_derived: false,
    ...partial,
  };
}

function ret(partial: Partial<IpoReturnRow> & Pick<IpoReturnRow, "horizon" | "state">): IpoReturnRow {
  return {
    slug: "orklaindia",
    base: "listing_close",
    on_date: "2025-12-01",
    value: null,
    nifty_ipo: null,
    nifty_50: null,
    excess_nifty_ipo: null,
    excess_nifty_50: null,
    ...partial,
  };
}

function price(partial: Partial<IpoPriceRow> & Pick<IpoPriceRow, "trade_date" | "close">): IpoPriceRow {
  return {
    slug: "orklaindia",
    is_weekly: false,
    rel: 100,
    nifty_ipo_rel: 100,
    nifty_50_rel: 100,
    ...partial,
  };
}

function render(partial: Partial<IpoDetailRow> = {}, extra?: { subscription?: IpoSubscriptionRow[]; returns?: IpoReturnRow[]; prices?: IpoPriceRow[]; initialTable?: boolean; initialIndex?: "nifty50" | "niftyIpo" }) {
  return renderToStaticMarkup(
    <IpoDetail
      detail={issue(partial)}
      subscription={extra?.subscription ?? []}
      returns={extra?.returns ?? []}
      prices={extra?.prices ?? []}
      foot={foot}
      initialIndex={extra?.initialIndex}
      initialTable={extra?.initialTable}
    />,
  );
}

function tableWith(markup: string, header: string): string {
  const found = markup.split("<table").find((part) => part.includes(header));
  if (!found) throw new Error(`table missing: ${header}`);
  return `<table${found}`;
}

function headerIndex(table: string, header: string): number {
  const head = table.slice(table.indexOf("<thead"), table.indexOf("</thead>"));
  const headers = [...head.matchAll(/<th\b[\s\S]*?<\/th>/g)].map((match) => text(match[0]));
  const index = headers.indexOf(header);
  if (index < 0) throw new Error(headers.join(" | "));
  return index;
}

function rowCells(table: string, needle: string): string[] {
  const body = table.slice(table.indexOf("<tbody"), table.indexOf("</tbody>"));
  const row = [...body.matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((match) => match[0]).find((item) => text(item).includes(needle));
  if (!row) throw new Error(`${needle} missing`);
  return [...row.matchAll(/<td\b[\s\S]*?<\/td>/g)].map((match) => text(match[0]));
}

function cellAt(markup: string, tableHeader: string, rowNeedle: string, column: string): string {
  const table = tableWith(markup, tableHeader);
  const cells = rowCells(table, rowNeedle);
  const value = cells[headerIndex(table, column)];
  if (value === undefined) throw new Error(`${column} missing`);
  return value;
}

function classTokens(tag: string): string[] {
  const match = /class="([^"]*)"/.exec(tag);
  return match?.[1]?.split(/\s+/).filter((token) => token !== "") ?? [];
}

function labelled(markup: string, label: string): string {
  const at = markup.indexOf(`>${label}<`);
  if (at < 0) throw new Error(`${label} missing`);
  const dd = markup.indexOf("<dd", at);
  const end = markup.indexOf("</dd>", dd);
  return text(markup.slice(dd, end));
}

describe("the issue header, dates and documents", () => {
  it("names the filing, the renamed symbol, and a company that stopped trading", () => {
    const body = text(render());
    expect(body).toContain("ORKLA now LTM");
    expect(body).toContain("INE000000000");
    expect(body).toContain("Unclassified");
    expect(body).toContain("NSE, BSE");
    expect(body).toContain("Alpha Capital Beta Capital");
    expect(body).toContain("Link Intime");
    expect(body).toContain("No trades on NSE since 27 Oct 2025");
    expect(body).not.toContain("last traded");
    expect(render()).toContain('href="/companies/orkla-india"');
    expect(body).toContain("Company page");
  });

  it("hides the company link and the stopped-trading line when neither was filed", () => {
    const body = text(render({ company_slug: null, last_traded: null, now_symbol: null, industry: "Food" }));
    expect(body).not.toContain("Company page");
    expect(body).not.toContain("No trades on NSE since");
    expect(body).not.toContain("now LTM");
    expect(body).toContain("Food");
  });

  it("shows Refunds from the refund date, not the demat date", () => {
    const markup = render({ allotment_date: "2025-10-06", refund_date: "2025-10-08", demat_date: "2025-10-10" });
    expect(labelled(markup, "Allotment")).toContain("6 Oct 2025");
    expect(labelled(markup, "Refunds")).toContain("8 Oct 2025");
    expect(labelled(markup, "Refunds")).not.toContain("10 Oct 2025");
    expect(labelled(markup, "Refunds")).not.toContain("6 Oct 2025");
    expect(labelled(markup, "Demat credit")).toContain("10 Oct 2025");
  });

  it("shows the middle dates only when they are filed, each marked as SEBI's timetable", () => {
    const filed = text(render());
    expect(filed.match(/per SEBI's T\+3 timetable/g)).toHaveLength(3);
    expect(filed).toContain("6 Oct 2025");
    expect(filed).toContain("7 Oct 2025");
    const open = text(render({ allotment_date: null, refund_date: null, demat_date: null }));
    expect(open).not.toContain("Allotment");
    expect(open).not.toContain("Refunds");
    expect(open).not.toContain("Demat credit");
    expect(open).not.toContain("per SEBI's T+3 timetable");
    expect(open).toContain("1 Oct 2025");
    expect(open).toContain("3 Oct 2025");
  });

  it("links the prospectus with its source, and hides the panel when there is no file", () => {
    const filed = text(render());
    expect(filed).toContain("Prospectus");
    expect(filed).toContain("SEBI");
    expect(filed).toContain("Where is the prospectus?");
    const hidden = text(render({ prospectus_url: null, prospectus_source: null }));
    expect(hidden).not.toContain("Where is the prospectus?");
    expect(hidden).not.toContain("Prospectus");
  });
});

describe("issue structure", () => {
  function priceBand(markup: string): string {
    const at = markup.indexOf(">Price band<");
    return markup.slice(at, markup.indexOf("</dd>", at));
  }

  it("shows the price band, and a dash when the low is above the high", () => {
    expect(priceBand(render())).toContain(`₹700.00${EN_DASH}₹742.00`);
    const inverted = priceBand(render({ price_low: 800, price_high: 700 }));
    expect(inverted).toContain('title="Not available"');
    expect(inverted).not.toContain("800");
    expect(inverted).not.toContain("700");
    expect(inverted).not.toContain(EN_DASH);
  });

  it("shows the stored issue size, not a product of the shares and the price", () => {
    const body = text(render());
    expect(body).toContain("₹500 cr");
    expect(render()).toContain("Shares valued at the final price.");
    expect(body).not.toContain("₹1,000");
  });

  it("shows both parts as filed, in shares and rupees, each with up to", () => {
    const body = text(render({ split_kind: "both", fresh_shares: 1234567, fresh_rupees: 1_230_000_000, ofs_shares: 89, ofs_rupees: 50_000_000 }));
    expect(body).toContain("up to 12,34,567 shares, up to ₹123 cr");
    expect(body).toContain("up to 89 shares, up to ₹5 cr");
    expect(body).not.toContain("None");
    expect(body).not.toContain(SPLIT_NOTE);
  });

  it("reads the part the record says does not exist as None, even when an amount was stored", () => {
    const fresh = text(render({ split_kind: "fresh_only", fresh_shares: 1000, fresh_rupees: null, ofs_shares: 1234567, ofs_rupees: 9_900_000_000 }));
    expect(fresh).toContain("up to 1,000 shares");
    expect(fresh).toContain("None");
    expect(fresh).not.toContain("12,34,567");
    expect(fresh).not.toContain("₹990 cr");
    const ofs = text(render({ split_kind: "ofs_only", fresh_shares: 1234567, fresh_rupees: 9_900_000_000, ofs_shares: null, ofs_rupees: 50_000_000 }));
    expect(ofs).toContain("None");
    expect(ofs).toContain("up to ₹5 cr");
    expect(ofs).not.toContain("12,34,567");
  });

  it("reads not_stated and no_text as N/A, and ignores amounts that were stored beside them", () => {
    for (const kind of ["not_stated", "no_text"] as const) {
      const body = text(render({ split_kind: kind, fresh_shares: 2222, fresh_rupees: 3330000000, ofs_shares: 4444, ofs_rupees: 5550000000 }));
      expect(body).toContain("N/A");
      expect(body).toContain(SPLIT_NOTE);
      expect(body).not.toContain("2,222");
      expect(body).not.toContain("4,444");
      expect(body).not.toContain("None");
      expect(body).not.toContain("up to");
    }
  });

  it("leaves a stated part blank when neither number was filed", () => {
    const body = text(render({ split_kind: "both", fresh_shares: null, fresh_rupees: null, ofs_shares: null, ofs_rupees: null }));
    expect(body).not.toContain("None");
    expect(body).not.toContain("up to");
    expect(body).not.toContain(SPLIT_NOTE);
  });
});

describe("subscription", () => {
  const retail = "Retail Individual Investors(RIIs)";

  it("says the book is held, and does not draw the rows under it", () => {
    const body = text(render({ book_state: "held" }, { subscription: [book({ book_date: "2025-10-03", label: "Zebra Category", is_final: true, times: 9 })] }));
    expect(body).toContain("Held: NSE's record of this book is damaged.");
    expect(body).not.toContain("Zebra Category");
    expect(body).not.toContain("9.00×");
  });

  it("says the book is not in NSE's record", () => {
    const body = text(render({ book_state: "none" }, { subscription: [book({ book_date: "2025-10-03", label: "Quartz Category", times: 4 })] }));
    expect(body).toContain("Not in NSE's issue record.");
    expect(body).not.toContain("Quartz Category");
  });

  it("with one book date, says day-by-day figures were not tracked", () => {
    const markup = render(
      { book_state: "final" },
      { subscription: [book({ book_date: "2025-10-03", label: retail, is_final: true, times: 8.88, times_derived: true })] },
    );
    const body = text(markup);
    expect(body).toContain(ONE_DAY_BOOK);
    expect(body).not.toContain("subscription by day");
    expect(body).toContain(retail);
    expect(body).toContain("8.88×");
    expect(body).toContain("derived");
    expect(markup).toContain("This multiple is derived.");
    expect(body).not.toMatch(/\brii\b/);
  });

  it("with one final day, keeps the final-figures sentence even when the issue is still open", () => {
    const body = text(
      render(
        { status: "open", book_state: "live", listing_date: null },
        { subscription: [book({ book_date: "2027-03-01", label: retail, is_final: true, times: 4.5 })] },
      ),
    );
    expect(body).toContain("Final figures. Day-by-day figures exist only for issues tracked while open.");
    expect(body).not.toContain("Not final yet");
  });

  it("with one day where only some categories are final, says the book is not final yet", () => {
    const body = text(
      render(
        { book_state: "live" },
        {
          subscription: [
            book({ book_date: "2025-10-03", label: "Qualified Institutional Buyers(QIBs)", category: "qib", sort: 1, is_final: true, times: 3 }),
            book({ book_date: "2025-10-03", label: retail, category: "rii", sort: 2, is_final: false, times: 1.25 }),
          ],
        },
      ),
    );
    expect(body).toContain(ONE_DAY_NOT_FINAL);
    expect(body).not.toContain(ONE_DAY_BOOK);
  });

  it("with one day that is not final, says the book is not final yet", () => {
    const body = text(
      render(
        { status: "listed", book_state: "final" },
        { subscription: [book({ book_date: "2025-10-03", label: retail, is_final: false, times: 1.25 })] },
      ),
    );
    expect(body).toContain("Not final yet. The day-by-day table starts with the second day's book.");
    expect(body).not.toContain("Final figures");
  });

  it("aligns every cell of a subscription row to the top", () => {
    const markup = render(
      { book_state: "final" },
      { subscription: [book({ book_date: "2025-10-03", label: retail, is_final: true, offered: 1111, bid: 2222, times: 3.5 })] },
    );
    const table = tableWith(markup, "Offered");
    const body = table.slice(table.indexOf("<tbody"), table.indexOf("</tbody>"));
    const rows = [...body.matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((match) => [...match[0].matchAll(/<td\b[^>]*>/g)].map((tag) => tag[0]));
    expect(rows.length).toBeGreaterThan(0);
    for (const cells of rows) {
      expect(cells).toHaveLength(4);
      for (const cell of cells) expect(classTokens(cell).join(" "), cell).toContain("align-top");
    }
  });

  it("shows Offered from the shares offered, not the shares bid", () => {
    const markup = render(
      { book_state: "final" },
      { subscription: [book({ book_date: "2025-10-03", label: retail, is_final: true, offered: 1111, bid: 2222, times: 3.5 })] },
    );
    expect(cellAt(markup, "Offered", retail, "Offered")).toBe("1,111");
    expect(cellAt(markup, "Offered", retail, "Bid")).toBe("2,222");
    expect(cellAt(markup, "Offered", retail, "Times")).toBe("3.50×");
  });

  it("an open issue with one live book never says the figures are final", () => {
    const body = text(
      render(
        { status: "open", book_state: "live", listing_date: null },
        { subscription: [book({ book_date: "2025-10-03", label: retail, is_final: false, times: 1.25 })] },
      ),
    );
    expect(body).not.toContain("Final figures");
    expect(body).toContain("Not final yet. The day-by-day table starts with the second day's book.");
    expect(body).toContain(retail);
    expect(body).toContain("1.25×");
  });

  it("with two or more dates, draws the final day and a day-by-day table of times", () => {
    const rows = [
      book({ book_date: "2025-10-04", label: retail, is_final: false, times: 7.77, sort: 2, category: "rii" }),
      book({ book_date: "2025-10-03", label: retail, is_final: true, times: 8.88, sort: 2, category: "rii" }),
      book({ book_date: "2025-10-03", label: "Qualified Institutional Buyers(QIBs)", is_final: true, times: 3, sort: 1, category: "qib" }),
    ];
    const markup = render({ book_state: "final" }, { subscription: rows });
    const body = text(markup);
    const category = markup.indexOf("the final or newest subscription book");
    const line = markup.indexOf("Day by day, times subscribed");
    const byDay = markup.indexOf("subscription by day, times only");
    expect(category).toBeGreaterThan(-1);
    expect(line).toBeGreaterThan(category);
    expect(byDay).toBeGreaterThan(line);
    expect(markup).toContain('<p class="border-t border-line px-3 py-3 text-data text-ink-2">Day by day, times subscribed</p>');
    expect(body).toContain("Orkla India: the final or newest subscription book");
    expect(body).toContain("Orkla India: subscription by day, times only");
    expect(body).not.toContain(ONE_DAY_BOOK);
    expect(body.match(/8\.88×/g)).toHaveLength(2);
    expect(body.match(/7\.77×/g)).toHaveLength(1);
    expect(body).toContain(retail);
    expect(body).not.toMatch(/\brii\b/);
    expect(body.indexOf("Qualified Institutional Buyers(QIBs)")).toBeLessThan(body.indexOf(retail));
  });

  it("with a live book and no rows, draws neither the one-day sentence nor the missing-book sentence", () => {
    const body = text(render({ book_state: "live", total_times: null }));
    expect(body).toContain("No category is in this book.");
    expect(body).not.toContain(ONE_DAY_BOOK);
    expect(body).not.toContain("Not in NSE's issue record.");
  });
});

describe("returns and the price chart", () => {
  const returns: IpoReturnRow[] = [
    ret({ horizon: "m1", state: "pending", value: 0.33 }),
    ret({ horizon: "m3", state: "ended", value: 0.44 }),
    ret({ horizon: "m6", state: "held", value: 0.55 }),
    ret({ horizon: "y1", state: "missing", value: 0.66 }),
    ret({ horizon: "y2", state: "no_issue_price", value: 0.77 }),
    ret({ horizon: "y3", state: "ok", value: 0.1, nifty_50: null, nifty_ipo: 0.2, excess_nifty_50: null, excess_nifty_ipo: null }),
    ret({ horizon: "latest", state: "ok", base: "issue", value: 0.25, nifty_50: 0.05, nifty_ipo: null, excess_nifty_50: 0.04, excess_nifty_ipo: null }),
  ];

  it("replaces a stored number with the state's words, and leaves a null figure as a dash", () => {
    const body = text(render({}, { returns }));
    expect(body.match(/Not reached yet/g)).toHaveLength(1);
    expect(body.match(/Stopped trading/g)).toHaveLength(1);
    expect(body.match(/Held while a share action is checked/g)).toHaveLength(1);
    expect(body.match(/Not traded/g)).toHaveLength(1);
    expect(body).not.toContain("+33.0%");
    expect(body).not.toContain("+44.0%");
    expect(body).not.toContain("+55.0%");
    expect(body).not.toContain("+66.0%");
    expect(body).not.toContain("+77.0%");
    expect(body).toContain("+10.0%");
    expect(body).toContain("+20.0%");
    expect(body).toContain("+25.0%");
    expect(body).toContain("+4.0 pts");
    expect(body).not.toContain("+0.0%");
    expect(body).toContain("2 years N/A");
    expect(body).toContain("4 years");
    expect(body).toContain("Close, return");
    expect(body).toContain("Issue price, vs Nifty IPO");
  });

  it("reads Nifty 50 from the Nifty 50 return in both column groups", () => {
    const markup = render(
      {},
      {
        returns: [
          ret({
            horizon: "y1",
            state: "ok",
            base: "listing_close",
            value: 0.51,
            nifty_50: 0.11,
            nifty_ipo: 0.22,
            excess_nifty_50: 0.013,
            excess_nifty_ipo: 0.024,
          }),
          ret({
            horizon: "y1",
            state: "ok",
            base: "issue",
            value: 0.61,
            nifty_50: 0.33,
            nifty_ipo: 0.44,
            excess_nifty_50: 0.035,
            excess_nifty_ipo: 0.046,
          }),
        ],
      },
    );
    expect([
      cellAt(markup, "Close, Nifty 50", "1 year", "Close, Nifty 50"),
      cellAt(markup, "Close, Nifty 50", "1 year", "Issue price, Nifty 50"),
    ]).toEqual(["+11.0%", "+33.0%"]);
    expect([
      cellAt(markup, "Close, Nifty 50", "1 year", "Close, Nifty IPO"),
      cellAt(markup, "Close, Nifty 50", "1 year", "Issue price, Nifty IPO"),
    ]).toEqual(["+22.0%", "+44.0%"]);
  });

  it("copies the relatives into the table, and does not rescale a line that already starts at 100", () => {
    const prices = [
      price({ trade_date: "2025-10-08", close: 80, rel: 100, nifty_50_rel: 100, nifty_ipo_rel: 100 }),
      price({ trade_date: "2025-10-09", close: 120, rel: 150, nifty_50_rel: 110, nifty_ipo_rel: null }),
    ];
    const markup = renderToStaticMarkup(<IpoPriceChart prices={prices} name="Orkla India" initialTable />);
    const body = text(markup);
    expect(body).toContain("100.00");
    expect(body).toContain("150.00");
    expect(body).toContain("110.00");
    expect(body).not.toContain("1.50");
    expect(body).toContain(RELATIVE_NOTE);
    expect(body).toContain("Close (₹)");
    expect(markup).toMatch(/aria-pressed="true"[^>]*>Nifty 50</);
    expect(markup).toMatch(/aria-pressed="false"[^>]*>Nifty IPO</);
    expect(markup).toContain('aria-label="View as chart"');
  });

  it("presses Nifty IPO when that index is selected", () => {
    const prices = [price({ trade_date: "2025-10-08", close: 80, rel: 100, nifty_50_rel: 100, nifty_ipo_rel: 105 })];
    const markup = renderToStaticMarkup(<IpoPriceChart prices={prices} name="Orkla India" initialIndex="niftyIpo" />);
    expect(markup).toMatch(/aria-pressed="true"[^>]*>Nifty IPO</);
    expect(markup).toMatch(/aria-pressed="false"[^>]*>Nifty 50</);
    expect(markup).toContain('aria-label="Index"');
    expect(text(markup)).toContain("105.00");
    expect(text(markup)).not.toContain(NIFTY_IPO_AFTER);
  });

  it("hides the index buttons when no price carries a Nifty IPO value", () => {
    const prices = [
      price({ trade_date: "2025-10-08", close: 80, rel: 100, nifty_50_rel: 100, nifty_ipo_rel: null }),
      price({ trade_date: "2025-10-09", close: 90, rel: 112, nifty_50_rel: 101, nifty_ipo_rel: null }),
    ];
    const markup = renderToStaticMarkup(<IpoPriceChart prices={prices} name="Orkla India" />);
    const body = text(markup);
    // These prices are from 2025, so "starts after this listing" would be false.
    expect(body).toContain(NIFTY_IPO_NONE);
    expect(body).not.toContain(NIFTY_IPO_AFTER);
    expect(markup).not.toContain('aria-label="Index"');
    expect(body).toContain("112.00");
    expect(body).not.toContain("1.12");
  });

  it("says nothing about the Nifty IPO index when no close is published", () => {
    const body = text(renderToStaticMarkup(<IpoPriceChart prices={[]} name="Orkla India" />));
    expect(body).toContain("No closing prices are published for this issue.");
    expect(body).not.toContain(NIFTY_IPO_AFTER);
    expect(body).not.toContain(RELATIVE_NOTE);
  });
});

describe("an issue that has not listed", () => {
  it("shows the offer, the dates, the book and the prospectus, and not the listing or the performance", () => {
    const markup = render(
      { status: "open", listing_date: null },
      {
        returns: [ret({ horizon: "m1", state: "ok", value: 0.5 })],
        prices: [price({ trade_date: "2025-10-08", close: 80 })],
      },
    );
    const body = text(markup);
    expect(body).toContain("Who issued the shares, and who ran the offer?");
    expect(body).toContain("Key Dates");
    expect(body).toContain("Issue Structure");
    expect(body).toContain("How much of the issue was bid for?");
    expect(body).toContain("Where is the prospectus?");
    expect(body).not.toContain("Listing gain at close");
    expect(body).not.toContain("How has the share done?");
    expect(body).not.toContain(RELATIVE_NOTE);
    expect(body).not.toContain("+50.0%");
    expect(markup.match(/Source: NSE/g)).toHaveLength(5);
    expect(bannedWordsIn(body)).toEqual([]);
  });
});

describe("listing stats", () => {
  it("shows the issue price, the subscription, the listing gain and the return since listing", () => {
    const body = text(render({ book_state: "final" }));
    expect(body).toContain("Issue price");
    expect(body).toContain("₹10.00");
    expect(body).toContain("Subscribed");
    expect(body).toContain("8.50×");
    expect(body).toContain("derived");
    expect(body).toContain("Listing gain at close");
    expect(body).toContain("+12.0%");
    expect(body).toContain("Since listing");
    expect(body).toContain("+20.0%");
    expect(body).toContain("from issue price");
    expect(body).toContain("+30.0%");
    expect(body).toContain("1 Dec 2025");
  });

  it("says from issue price with a dash when that return was not stored", () => {
    const body = text(render({ return_issue: null, return_listing: null, return_note: null }));
    expect(body).toContain("from issue price");
    expect(body).not.toContain("+0.0%");
  });
});
