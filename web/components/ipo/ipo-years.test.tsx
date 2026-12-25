// The three panels of /ipos/years, rendered to the HTML the server sends. Test rows, not real figures.
// A null figure reads "Too few". A missing year reads "Not reached yet". A year is found by its year field.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { IpoYears } from "@/components/ipo/IpoYears";
import { AVERAGE_NOTE, LEAD_NOTE, PRICE_NOTE } from "@/lib/ipo/years";
import type { IpoHorizonStatRow, IpoLeadRow, IpoYear, IpoYearsRow } from "@/lib/queries/api";
import { bannedWordsIn } from "@/tests/banned-words";

const text = (markup: string) =>
  markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

const visible = (markup: string) =>
  text(markup.replace(/ title="[^"]*"/g, "").replace(/<span class="sr-only">[\s\S]*?<\/span>/g, ""));

function horizon(partial: Partial<IpoHorizonStatRow> & Pick<IpoHorizonStatRow, "key" | "year">): IpoHorizonStatRow {
  return {
    sort: 0,
    issues: 10,
    n: 10,
    ended: 0,
    mean: 0.01,
    median: 0.01,
    median_nifty_50: 0.01,
    median_excess: 0.01,
    share_ahead: 0.01,
    share_below_listing: 0.01,
    share_below_issue: 0.01,
    ...partial,
  };
}

function lead(partial: Partial<IpoLeadRow> & Pick<IpoLeadRow, "group" | "year">): IpoLeadRow {
  return { n: 10, ended: 0, share_ahead: 0.5, median_excess: 0.01, ...partial };
}

function entry(partial: Partial<IpoYear> & Pick<IpoYear, "year" | "state">): IpoYear {
  return { on_date: null, value: null, from_issue: null, nifty_50: null, excess_nifty_50: null, ...partial };
}

function ipo(partial: Partial<IpoYearsRow> & Pick<IpoYearsRow, "slug" | "company">): IpoYearsRow {
  return {
    symbol: null,
    now_symbol: null,
    listing_date: "2024-06-01",
    industry: "Banks",
    issue_price: 250,
    listing_close: 310.5,
    last_traded: null,
    note: null,
    years: [],
    ...partial,
  };
}

const blank = { mean: null, median: null, median_nifty_50: null, median_excess: null, share_ahead: null, share_below_listing: null, share_below_issue: null };

const HORIZON: IpoHorizonStatRow[] = [
  horizon({ key: "beta", year: 1, sort: 80, issues: 2 }),
  horizon({ key: "999", year: 1, sort: 100, issues: 3 }),
  horizon({ key: "1000", year: 1, sort: 1, issues: 4 }),
  horizon({ key: "2016", year: 1, sort: 50, issues: 7, n: 17, median: 0.5 }),
  horizon({ key: "2024", year: 1, sort: 0, issues: 9 }),
  horizon({
    key: "all",
    year: 5,
    sort: 5,
    issues: 8,
    n: 8,
    ended: 0,
    median: 0.42,
    mean: 0.42,
    median_nifty_50: 0.42,
    median_excess: 0.77,
    share_ahead: 0.42,
    share_below_listing: 0.42,
    share_below_issue: 0.42,
  }),
  horizon({
    key: "all",
    year: 1,
    sort: 1,
    issues: 66,
    n: 41,
    ended: 5,
    median: 0.123,
    mean: -0.041,
    median_nifty_50: 0.081,
    median_excess: 0.77,
    share_ahead: 0.55,
    share_below_listing: 0.22,
    share_below_issue: 0.3,
  }),
  horizon({ key: "all", year: 2, sort: 2, issues: 12, n: 80, ended: 0, ...blank }),
];

const LEAD: IpoLeadRow[] = [
  lead({ group: "behind", year: 2, n: 9, ended: 8, share_ahead: 0.4, median_excess: null }),
  lead({ group: "ahead", year: 2, n: 100, ended: 8, share_ahead: null, median_excess: 0.04 }),
];

const STATES = ipo({
  slug: "states",
  company: "State Co",
  listing_date: "2024-12-06",
  years: [
    entry({ year: 1, state: "pending", value: 0.5, excess_nifty_50: 0.33 }),
    entry({ year: 2, state: "ended", value: 0.5, excess_nifty_50: 0.33 }),
    entry({ year: 3, state: "held", value: 0.5, excess_nifty_50: 0.33 }),
    entry({ year: 4, state: "missing", value: 0.5, excess_nifty_50: 0.33 }),
    entry({ year: 5, state: "no_issue_price", value: 0.5, excess_nifty_50: 0.33 }),
  ],
});

const BLANK_OK = ipo({
  slug: "blank-ok",
  company: "Blank Ok",
  listing_date: "2024-12-05",
  note: "No closes stored.",
  years: ([1, 2, 3, 4, 5] as const).map((year) => entry({ year, state: "ok", value: null, excess_nifty_50: null, from_issue: 0.2 })),
});

const NOTED = ipo({
  slug: "noted",
  company: "Noted Co",
  listing_date: "2024-12-04",
  note: "Book is closed.",
  years: [],
});

const ONE = ipo({
  slug: "one-figure",
  company: "One Figure",
  listing_date: "2024-12-03",
  note: "Should stay hidden.",
  years: [
    entry({ year: 1, state: "ok", value: 0.11, from_issue: 0.05, excess_nifty_50: null, nifty_50: 0.08 }),
    entry({ year: 2, state: "pending" }),
  ],
});

const BOTH = ipo({
  slug: "both",
  company: "Both Co",
  now_symbol: "ACME",
  last_traded: "2024-11-02",
  listing_date: "2024-06-01",
  issue_price: 250,
  listing_close: 310.5,
  years: [
    entry({ year: 5, state: "ok", value: 0.5, from_issue: 0.5, nifty_50: 0.5, excess_nifty_50: 0.5 }),
    entry({ year: 1, state: "ok", value: 0.123, from_issue: -0.02, nifty_50: 0.081, excess_nifty_50: 0.04 }),
  ],
});

const EXCESS_ONLY = ipo({
  slug: "excess-only",
  company: "Excess Only",
  listing_date: "2024-05-01",
  years: [entry({ year: 1, state: "ok", value: null, from_issue: 0.2, nifty_50: 0.08, excess_nifty_50: 0.04 })],
});

const SORTS: IpoYearsRow[] = [
  ipo({
    slug: "sort-pending",
    company: "Sort Pending",
    years: [entry({ year: 1, state: "pending", value: 0.99, from_issue: 0.99, excess_nifty_50: 0.99 })],
  }),
  ipo({
    slug: "sort-high",
    company: "Sort High",
    years: [entry({ year: 1, state: "ok", value: 0.9, from_issue: 0.01, nifty_50: 0.01, excess_nifty_50: 0.1 })],
  }),
  ipo({
    slug: "sort-zero",
    company: "Sort Zero",
    years: [entry({ year: 1, state: "ok", value: 0, from_issue: 0.8, nifty_50: 0.8, excess_nifty_50: 0 })],
  }),
  ipo({
    slug: "sort-low",
    company: "Sort Low",
    years: [entry({ year: 1, state: "ok", value: 0.2, from_issue: 0.9, nifty_50: 0.9, excess_nifty_50: 0.5 })],
  }),
  ipo({
    slug: "sort-blank",
    company: "Sort Blank",
    years: [entry({ year: 1, state: "ok", value: null, from_issue: 0.7, excess_nifty_50: null })],
  }),
];

const FILTERS: IpoYearsRow[] = [
  ipo({ slug: "bank-2024", company: "Bank Twenty", listing_date: "2024-06-01", industry: "Banks", years: [entry({ year: 5, state: "ended" })] }),
  ipo({ slug: "chem-2016", company: "Chem Sixteen", listing_date: "2016-03-01", industry: "Chemicals", years: [entry({ year: 5, state: "pending" })] }),
  ipo({ slug: "none-2024", company: "No Industry", listing_date: "2024-01-01", industry: null, years: [entry({ year: 1, state: "ok", value: 0.01 })] }),
  ipo({
    slug: "five-ones",
    company: "Five Ones",
    listing_date: "2024-02-01",
    industry: "Banks",
    years: [1, 1, 1, 1, 1].map(() => entry({ year: 1, state: "ok", value: 0.01 })),
  }),
  ipo({
    slug: "no-price",
    company: "No Price Year",
    listing_date: "2016-08-01",
    industry: "Chemicals",
    years: [entry({ year: 5, state: "no_issue_price", value: 0.5 })],
  }),
];

function html(props: Partial<Parameters<typeof IpoYears>[0]> = {}) {
  return renderToStaticMarkup(
    <IpoYears horizon={HORIZON} lead={LEAD} years={[STATES, BLANK_OK, NOTED, ONE, BOTH, EXCESS_ONLY]} horizonFooter={null} leadFooter={null} everyFooter={null} {...props} />,
  );
}

function chosenOption(select: string): string {
  const match = [...select.matchAll(/<option([^>]*)>([^<]*)<\/option>/g)].find((item) => item[1].includes("selected"));
  return match?.[2] ?? "";
}

function panel(markup: string, title: string, next: string | null) {
  const start = markup.indexOf(`>${title}<`);
  const end = next === null ? markup.length : markup.indexOf(`>${next}<`, start + title.length);
  return markup.slice(start, end === -1 ? markup.length : end);
}

function rowSlice(markup: string, label: string) {
  const start = markup.indexOf(`>${label}<`);
  const from = markup.lastIndexOf("<tr", start);
  const to = markup.indexOf("</tr>", start);
  return markup.slice(from, to);
}

describe("All IPOs together", () => {
  const markup = html();
  const together = panel(markup, "All IPOs together", "Does an early lead last?");

  it("lists listing years newest first, as numbers, with All years selected", () => {
    const select = together.match(/<select[^>]*name="horizon-year"[^>]*>[\s\S]*?<\/select>/)?.[0] ?? "";
    const options = [...select.matchAll(/<option[^>]*>([^<]*)<\/option>/g)].map((match) => match[1]);
    expect(options).toEqual(["All years", "2024", "2016", "1000", "999", "beta"]);
    expect(chosenOption(select)).toBe("All years");
  });

  it("shows the chosen year's stored row, found by its year, and the line under the count", () => {
    const first = rowSlice(together, "1 year");
    expect(text(first)).toContain("41");
    expect(text(first)).toContain("5 more stopped trading first");
    expect(text(first)).toContain("+12.3%");
    expect(text(first)).toContain("−4.1%");
    expect(text(first)).toContain("+8.1%");
    expect(text(first)).toContain("55.0%");
    expect(text(first)).toContain("22.0%");
    expect(text(first)).toContain("30.0%");
    expect(text(first)).not.toContain("66");
    expect(text(first)).not.toContain("+42.0%");
    expect(text(together)).not.toContain("+77.0");
    expect(text(together)).not.toContain("77.0%");
    const share = together.match(/<td[^>]*>55\.0%<\/td>/)?.[0] ?? "";
    expect(share).not.toContain("text-up");
    expect(share).not.toContain("text-down");
    expect(together).toContain("text-up");
    expect(together).toContain("text-down");
    const year = rowSlice(together, "5 years");
    expect(text(year)).toContain("8");
    expect(text(year)).toContain("+42.0%");
    expect(together.indexOf(">1 year<")).toBeLessThan(together.indexOf(">2 years<"));
    expect(together.indexOf(">2 years<")).toBeLessThan(together.indexOf(">5 years<"));
  });

  it("says Too few when the figure is null, and Not reached yet when that year has no row", () => {
    const second = rowSlice(together, "2 years");
    expect(second.match(/aria-hidden="true">Too few<\/span>/g)).toHaveLength(6);
    expect(second).toContain('title="Fewer than 5 IPOs"');
    expect(text(second)).toContain("80");
    expect(text(second)).not.toContain("more stopped trading first");
    expect(text(second)).not.toContain("12");
    const third = rowSlice(together, "3 years");
    expect(text(third)).toContain("Not reached yet");
    expect(third).not.toContain("Too few");
    expect(together).toContain(AVERAGE_NOTE);
  });

  it("shows n, and the stopped-trading line stays under it without counting those companies again", () => {
    const markup = html({
      horizon: [
        horizon({ key: "all", year: 1, issues: 300, n: 294, ended: 5, median: 0.1 }),
        horizon({ key: "all", year: 2, issues: 6, n: 4, ended: 0, ...blank }),
      ],
      lead: [],
      years: [],
    });
    const together = panel(markup, "All IPOs together", "Does an early lead last?");
    const first = rowSlice(together, "1 year");
    expect(text(first)).toContain("294");
    expect(text(first)).toContain("5 more stopped trading first");
    expect(text(markup)).not.toContain("300");
    const second = text(rowSlice(together, "2 years"));
    expect(second).toContain("4");
    expect(second).toContain("Too few");
    expect(second).not.toContain("6");
  });

  it("shows another listing year when that key is selected", () => {
    const chosen = panel(html({ initialKey: "2016" }), "All IPOs together", "Does an early lead last?");
    const select = chosen.match(/<select[^>]*name="horizon-year"[^>]*>[\s\S]*?<\/select>/)?.[0] ?? "";
    expect(chosenOption(select)).toBe("2016");
    expect(text(rowSlice(chosen, "1 year"))).toContain("17");
    expect(text(rowSlice(chosen, "1 year"))).not.toContain("66");
    expect(text(rowSlice(chosen, "1 year"))).not.toContain("41");
    expect(text(rowSlice(chosen, "2 years"))).toContain("Not reached yet");
  });
});

describe("Does an early lead last?", () => {
  const leadPanel = panel(html(), "Does an early lead last?", "Every IPO");

  it("reads each group by its name and says Too few only where the figure is null", () => {
    const row = text(rowSlice(leadPanel, "2 years"));
    expect(row).toMatch(/2 years.*100.*Too few.*\+4\.0 pts.*9.*40\.0%.*Too few/);
    expect(leadPanel.match(/aria-hidden="true">Too few<\/span>/g)).toHaveLength(2);
    expect(leadPanel).toContain('title="Fewer than 10 IPOs"');
    expect(leadPanel).not.toContain("Fewer than 5 IPOs");
    const points = leadPanel.match(/<td[^>]*>\+4\.0 pts<\/td>/)?.[0] ?? "";
    expect(points).not.toBe("");
    expect(points).not.toContain("text-up");
    expect(points).not.toContain("text-down");
    const share = leadPanel.match(/<td[^>]*>40\.0%<\/td>/)?.[0] ?? "";
    expect(share).not.toContain("text-up");
    expect(text(rowSlice(leadPanel, "3 years"))).toContain("Not reached yet");
    expect(rowSlice(leadPanel, "3 years")).not.toContain("Too few");
    expect(text(leadPanel)).not.toContain("stopped trading");
    expect(text(leadPanel)).not.toContain("8 more");
    expect(text(leadPanel)).toContain(LEAD_NOTE);
  });
});

describe("Every IPO", () => {
  const markup = html();
  const every = panel(markup, "Every IPO", null);

  it("shows each state in the return view, and hides a stored number", () => {
    const state = markup.slice(markup.indexOf('href="/ipos/states"'), markup.indexOf('href="/ipos/blank-ok"'));
    expect(state).toContain('title="Not reached yet"');
    expect(state).toContain(">Not reached yet<");
    expect(visible(state)).toContain("Stopped trading");
    expect(visible(state)).toContain("Held");
    expect(visible(state).match(/N\/A/g)?.length).toBe(2);
    expect(state).not.toContain("+50.0%");
    expect(state).not.toContain("+33.0");
    const blank = markup.slice(markup.indexOf('href="/ipos/blank-ok"'), markup.indexOf('href="/ipos/noted"'));
    expect(blank.match(/title="No closes stored\."/g)?.length).toBe(5);
    expect(blank).toContain("Not available. No closes stored.");
    expect(visible(blank)).not.toContain("No closes stored.");
    const noted = markup.slice(markup.indexOf('href="/ipos/noted"'), markup.indexOf('href="/ipos/one-figure"'));
    expect(noted.match(/title="Book is closed\."/g)?.length).toBe(5);
    expect(noted).toContain("Not reached yet. Book is closed.");
    const one = markup.slice(markup.indexOf('href="/ipos/one-figure"'), markup.indexOf('href="/ipos/both"'));
    expect(one).toContain("+11.0%");
    expect(one).toContain("issue price");
    expect(one).toContain("+5.0%");
    expect(one).not.toContain('title="Should stay hidden."');
    expect(one).toContain('title="Not reached yet"');
  });

  it("shows each state in the Nifty 50 view, with the gap in points and no colour", () => {
    const out = html({ initialMeasure: "excess" });
    const state = out.slice(out.indexOf('href="/ipos/states"'), out.indexOf('href="/ipos/blank-ok"'));
    expect(state).toContain('title="Not reached yet"');
    expect(visible(state)).toContain("Stopped trading");
    expect(visible(state)).toContain("Held");
    expect(visible(state).match(/N\/A/g)?.length).toBe(2);
    expect(state).not.toContain("+33.0");
    expect(state).not.toContain("+50.0%");
    const both = out.slice(out.indexOf('href="/ipos/both"'), out.indexOf('href="/ipos/excess-only"'));
    expect(both).toContain("<span>+4.0 pts</span>");
    expect(both).toContain("Nifty 50");
    expect(both).toContain("+8.1%");
    expect(both).not.toContain("issue price");
    const top = both.match(/<span>\+4\.0 pts<\/span>/)?.[0] ?? "";
    expect(top).not.toContain("text-up");
    const only = out.slice(out.indexOf('href="/ipos/excess-only"'));
    expect(only).toContain("<span>+4.0 pts</span>");
    expect(only).toContain("Nifty 50");
    expect(only).toContain("+8.0%");
    const returnView = markup.slice(markup.indexOf('href="/ipos/excess-only"'));
    expect(returnView).not.toContain("+4.0 pts");
    expect(returnView).not.toContain("Nifty 50");
    expect(markup).toMatch(/aria-pressed="true"[^>]*>Return</);
    expect(markup).toMatch(/aria-pressed="false"[^>]*>Against Nifty 50</);
    expect(out).toMatch(/aria-pressed="false"[^>]*>Return</);
    expect(out).toMatch(/aria-pressed="true"[^>]*>Against Nifty 50</);
  });

  it("sorts a year by the figure on top and leaves a cell with none last, in either direction", () => {
    const order = (desc: boolean, measure: "return" | "excess" = "return") => {
      const out = html({ years: SORTS, initialMeasure: measure, initialSort: { id: "y1", desc } });
      return ["Sort Zero", "Sort Low", "Sort High", "Sort Pending", "Sort Blank"].map((name) => out.indexOf(`>${name}<`));
    };
    const asc = order(false);
    expect(asc[0]).toBeLessThan(asc[1]);
    expect(asc[1]).toBeLessThan(asc[2]);
    expect(asc[2]).toBeLessThan(asc[3]);
    expect(asc[2]).toBeLessThan(asc[4]);
    const desc = order(true);
    expect(desc[2]).toBeLessThan(desc[1]);
    expect(desc[1]).toBeLessThan(desc[0]);
    expect(desc[0]).toBeLessThan(desc[3]);
    expect(desc[0]).toBeLessThan(desc[4]);
    const excess = order(false, "excess");
    expect(excess[0]).toBeLessThan(excess[2]);
    expect(excess[2]).toBeLessThan(excess[1]);
    expect(excess[1]).toBeLessThan(excess[3]);
    expect(excess[1]).toBeLessThan(excess[4]);
  });

  it("keeps the figure switch as wide as its two buttons", () => {
    const group = markup.match(/<div role="group" aria-label="Figure" class="([^"]*)"/)?.[1]?.split(" ") ?? [];
    expect(group).toContain("self-start");
    expect(group).toContain("inline-flex");
    const parent = markup.match(/<div class="([^"]*)">\s*<div role="group" aria-label="Figure"/)?.[1]?.split(" ") ?? [];
    expect(parent).toEqual(expect.arrayContaining(["flex", "flex-col"]));
  });

  it("lets the company name wrap, and gives the link no fixed width", () => {
    const cell = markup.match(/<td\b[^>]*>(?:(?!<\/td>)[\s\S])*href="\/ipos\/both"[\s\S]*?<\/td>/)?.[0] ?? "";
    const tdClass = cell.match(/^<td\b[^>]*class="([^"]*)"/)?.[1]?.split(" ") ?? [];
    expect(tdClass).toContain("whitespace-normal");
    expect(tdClass).not.toContain("whitespace-nowrap");
    const link = markup.match(/<a [^>]*href="\/ipos\/both"[^>]*>/)?.[0] ?? "";
    const linkClass = link.match(/class="([^"]*)"/)?.[1]?.split(" ") ?? [];
    expect(linkClass.filter((token) => token.startsWith("w-"))).toEqual([]);
  });

  it("sorts First-day close by the close, not by the issue price", () => {
    const rows = [
      ipo({ slug: "dear-close", company: "Dear Close", listing_date: "2020-01-02", issue_price: 10, listing_close: 500 }),
      ipo({ slug: "cheap-close", company: "Cheap Close", listing_date: "2020-01-01", issue_price: 500, listing_close: 10 }),
    ];
    const out = html({ years: rows, initialSort: { id: "close", desc: false } });
    expect(out.indexOf(">Cheap Close<")).toBeLessThan(out.indexOf(">Dear Close<"));
  });

  it("lists the newest listing first, and a missing price is a dash", () => {
    const rows = [
      ipo({ slug: "old", company: "Old Co", listing_date: "2016-01-02", issue_price: null, listing_close: null }),
      ipo({ slug: "new", company: "New Co", listing_date: "2024-08-01" }),
    ];
    const out = html({ years: rows });
    expect(out.indexOf(">New Co<")).toBeLessThan(out.indexOf(">Old Co<"));
    const old = out.slice(out.indexOf('href="/ipos/old"'), out.indexOf(PRICE_NOTE));
    expect(old).toContain('title="Not available"');
    expect(old).not.toContain("₹0.00");
  });

  it("finds a year by its year field, and links the company with the symbol and the last trade", () => {
    const both = markup.slice(markup.indexOf('href="/ipos/both"'), markup.indexOf('href="/ipos/excess-only"'));
    const year1 = both.indexOf("+12.3%");
    const year5 = both.indexOf("+50.0%");
    expect(year1).toBeGreaterThan(-1);
    expect(year1).toBeLessThan(year5);
    expect(both).toContain("issue price");
    expect(both).toContain("−2.0%");
    expect(both).toContain("now ACME");
    expect(both).toContain("last traded 2 Nov 2024");
    expect(both).toContain("01 Jun 2024");
    expect(both).toContain("₹250.00");
    expect(both).toContain("₹310.50");
    const link = markup.match(/<a [^>]*href="\/ipos\/both"[^>]*>/)?.[0] ?? "";
    expect(link).toContain("underline");
    expect(link).toContain("min-h-6");
    expect(link).toContain("min-w-6");
    expect(link).toContain("break-words");
    expect(link).toContain("inline-block");
  });

  it("filters by listing year, industry and a reached fifth year, and counts the rows", () => {
    expect(text(every)).toContain("6 of 6 IPOs");
    const year = text(html({ years: FILTERS, initialFilters: { year: "2016", industry: null, fiveYears: false } }));
    expect(year).toContain("2 of 5 IPOs");
    expect(year).toContain("Chem Sixteen");
    expect(year).toContain("No Price Year");
    expect(year).not.toContain("Bank Twenty");
    const industry = text(html({ years: FILTERS, initialFilters: { year: null, industry: "Banks", fiveYears: false } }));
    expect(industry).toContain("Bank Twenty");
    expect(industry).toContain("Five Ones");
    expect(industry).not.toContain("Chem Sixteen");
    const missing = text(html({ years: FILTERS, initialFilters: { year: null, industry: "Unclassified", fiveYears: false } }));
    expect(missing).toContain("1 of 5 IPOs");
    expect(missing).toContain("No Industry");
    expect(missing).not.toContain("Bank Twenty");
    const five = text(html({ years: FILTERS, initialFilters: { year: null, industry: null, fiveYears: true } }));
    expect(five).toContain("2 of 5 IPOs");
    expect(five).toContain("Bank Twenty");
    expect(five).toContain("No Price Year");
    expect(five).not.toContain("Chem Sixteen");
    expect(five).not.toContain("Five Ones");
    expect(five).not.toContain("No Industry");
    const none = html({ years: FILTERS, initialFilters: { year: "1999", industry: null, fiveYears: false } });
    expect(text(none)).toContain("0 of 5 IPOs");
    expect(text(none)).toContain("No IPO matches these filters.");
    expect(none).toContain(PRICE_NOTE);
    const options = html({ years: FILTERS }).match(/<select[^>]*name="industry"[^>]*>[\s\S]*?<\/select>/)?.[0] ?? "";
    expect([...options.matchAll(/<option[^>]*>([^<]*)<\/option>/g)].map((match) => match[1])).toEqual(["All industries", "Banks", "Chemicals", "Unclassified"]);
  });

  it("states the price note and uses none of the verdict words beside a company", () => {
    expect(every).toContain(PRICE_NOTE);
    const stripped = text(markup).replace(AVERAGE_NOTE, "");
    expect(stripped).not.toMatch(/winner|loser|\bgood\b|\bbad\b/i);
    expect(bannedWordsIn(text(markup))).toEqual([]);
    expect(text(markup).toLowerCase()).not.toContain("grey market");
    expect(visible(every)).not.toMatch(/winner|loser|\bgood\b|\bbad\b/i);
  });
});

describe("row height", () => {
  it("uses h-8 on every cell, not a minimum height a browser ignores on a table cell", () => {
    const cells = [...html().matchAll(/<(?:td|th)\b[^>]*class="([^"]*)"/g)];
    expect(cells.length).toBeGreaterThan(0);
    for (const cell of cells) {
      const tokens = cell[1]?.split(" ") ?? [];
      expect(tokens).toContain("h-8");
      expect(tokens).not.toContain("min-h-8");
    }
  });
});

describe("empty years panels", () => {
  it("says what is missing and does not invent five empty rows or a note", () => {
    const markup = html({ horizon: [], lead: [], years: [] });
    expect(text(markup)).toContain("No year after listing is in the record yet.");
    expect(text(markup)).toContain("No later year is in the record yet.");
    expect(text(markup)).toContain("No IPO is in the record yet.");
    expect(markup).not.toContain("Too few");
    expect(markup).not.toContain("Not reached yet");
    expect(markup).not.toContain(AVERAGE_NOTE);
    expect(markup).not.toContain(LEAD_NOTE);
    expect(markup).not.toContain(PRICE_NOTE);
    expect(markup).not.toContain("of 0 IPOs");
  });
});
