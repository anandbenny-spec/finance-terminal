"use client";

// The two panels of /ipos. Every figure is a stored field formatted by lib/format.ts. An empty cell reads "N/A"
// with the row's note, or a dash when it has none. A held book reads "Held". Filters run in the browser over the
// rows the page read. Company links go to /ipos/<slug>.
import Link from "next/link";
import { useMemo, useState, type ReactNode } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Delta } from "@/components/data/Delta";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { StateNote } from "@/components/data/StateNote";
import { changeOf } from "@/lib/delta";
import { priceBandText } from "@/lib/ipo/band";
import {
  applyIpoFilters,
  bookTime,
  filtersActive,
  industryOptions,
  lastTradedLine,
  listedRows,
  listingYears,
  NO_IPO_FILTERS,
  notedCell,
  nowSymbolLine,
  openRows,
  statusWord,
  subscriptionCell,
  type IpoFilters,
} from "@/lib/ipo/list";
import {
  formatCount,
  formatFractionChange,
  formatFractionPoints,
  formatMultiple,
  formatPrice,
  formatRupeesAsCrore,
  formatTableDate,
  NOT_APPLICABLE,
  NOT_AVAILABLE,
  NOT_AVAILABLE_LABEL,
} from "@/lib/format";
import { titleCase } from "@/lib/title-case";
import type { IpoRow } from "@/lib/queries/api";

const INPUT =
  "h-8 min-h-6 min-w-6 w-24 rounded-sm border border-line-input bg-raised px-2 text-read md:text-data text-ink-1 placeholder:text-ink-3 focus-visible:outline-2 focus-visible:outline-highlight";
const SELECT =
  "h-8 min-h-6 min-w-6 max-w-full rounded-sm border border-line-input bg-raised px-2 text-read md:text-data text-ink-1 focus-visible:outline-2 focus-visible:outline-highlight";

const RETURNS_NOTE =
  "Returns are price only, measured from the first day's closing price, with the issue price beside it. Issue size is derived: shares valued at the final price. IPOs listed only on BSE aren't covered. Nifty IPO values before 19 Jul 2024 are back-calculated by NSE Indices.";

function Dash() {
  return (
    <span title={NOT_AVAILABLE_LABEL}>
      <span aria-hidden>{NOT_AVAILABLE}</span>
      <span className="sr-only">{NOT_AVAILABLE_LABEL}</span>
    </span>
  );
}

function Noted({ note }: { note: string | null }) {
  const cell = notedCell(null, note);
  if (cell.kind !== "na") return <Dash />;
  return (
    <span title={cell.note}>
      <span aria-hidden>{NOT_APPLICABLE}</span>
      <span className="sr-only">
        {NOT_APPLICABLE}: {cell.note}
      </span>
    </span>
  );
}

function Gain({ value, note }: { value: number | null; note: string | null }) {
  if (notedCell(value, note).kind !== "value") return <Noted note={note} />;
  return <Delta change={changeOf(formatFractionChange(value))} />;
}

function Points({ value, note }: { value: number | null; note: string | null }) {
  if (notedCell(value, note).kind !== "value") return <Noted note={note} />;
  return formatFractionPoints(value);
}

function CompanyName({ row }: { row: IpoRow }) {
  return (
    <>
      <Link href={`/ipos/${row.slug}`} prefetch={false} className="inline-block min-h-6 min-w-6 max-w-full break-words text-ink-1 underline hover:text-ink-2">
        {row.company}
      </Link>
      {row.now_symbol && <span className="block text-meta text-ink-3">{nowSymbolLine(row.now_symbol)}</span>}
    </>
  );
}

function Subscribed({ row, withTime }: { row: IpoRow; withTime: boolean }) {
  const cell = subscriptionCell(row);
  if (cell.kind === "held") return <span>Held</span>;
  if (cell.kind !== "value" || row.total_times === null) return <Dash />;
  const time = withTime && row.book_as_on ? bookTime(row.book_as_on) : null;
  return (
    <span className="inline-flex flex-col items-end">
      <span>
        {formatMultiple(row.total_times, "IN", 2)}
        {row.times_derived && (
          <span title="This multiple is derived.">
            <Qualifier className="ml-1">derived</Qualifier>
          </span>
        )}
      </span>
      {time && <span className="block text-meta text-ink-3">{time}</span>}
    </span>
  );
}

function SinceListing({ row }: { row: IpoRow }) {
  const main = notedCell(row.return_listing, row.return_note);
  const fromIssue = row.return_issue;
  if (main.kind !== "value" && fromIssue === null) return <Noted note={row.return_note} />;
  return (
    <span className="inline-flex flex-col items-end">
      {main.kind === "value" ? <Delta change={changeOf(formatFractionChange(row.return_listing))} /> : <Noted note={row.return_note} />}
      {fromIssue !== null && (
        <span className="text-meta text-ink-3">
          from issue price <Delta change={changeOf(formatFractionChange(fromIssue))} />
        </span>
      )}
    </span>
  );
}

function PriceBand({ row }: { row: IpoRow }) {
  const band = priceBandText(row.price_low, row.price_high, "INR");
  if (band === null) return <Dash />;
  return band;
}

function IssuePrice({ row }: { row: IpoRow }) {
  if (row.issue_price === null) return <Dash />;
  return formatPrice(row.issue_price, "INR");
}

function IssueSize({ row }: { row: IpoRow }) {
  if (row.issue_rupees === null) return <Dash />;
  return formatRupeesAsCrore(row.issue_rupees);
}

export function IpoList({
  rows,
  openFooter,
  listedFooter,
  initialFilters = NO_IPO_FILTERS,
  initialSort = { id: "listed", desc: true },
}: {
  rows: IpoRow[];
  openFooter: ReactNode;
  listedFooter: ReactNode;
  /** Filters already set, so a render can show a narrowed list. The page leaves this unset. */
  initialFilters?: IpoFilters;
  /** The listed table's first sort. The page leaves this unset. */
  initialSort?: { id: string; desc: boolean };
}) {
  const open = useMemo(() => openRows(rows), [rows]);
  const listed = useMemo(() => listedRows(rows), [rows]);
  const [filters, setFilters] = useState<IpoFilters>(initialFilters);
  const shown = useMemo(() => applyIpoFilters(listed, filters), [listed, filters]);
  const years = useMemo(() => listingYears(listed), [listed]);
  const industries = useMemo(() => industryOptions(listed), [listed]);
  const active = filtersActive(filters);

  const openColumns: Column<IpoRow>[] = [
    { id: "company", header: "Company", alignTop: true, cell: (row) => <CompanyName row={row} /> },
    {
      id: "status",
      header: "Status",
      alignTop: true,
      cell: (row) => (row.status === "listed" ? "" : statusWord(row.status)),
    },
    { id: "opens", header: "Opens", alignTop: true, cell: (row) => formatTableDate(row.open_date) },
    { id: "closes", header: "Closes", alignTop: true, cell: (row) => formatTableDate(row.close_date) },
    { id: "band", header: "Price band", align: "right", alignTop: true, cell: (row) => <PriceBand row={row} /> },
    { id: "size", header: "Issue size", align: "right", alignTop: true, cell: (row) => <IssueSize row={row} /> },
    { id: "times", header: "Subscribed", align: "right", alignTop: true, cell: (row) => <Subscribed row={row} withTime /> },
  ];

  const listedColumns: Column<IpoRow>[] = [
    {
      id: "company",
      header: "Company",
      alignTop: true,
      sortValue: (row) => row.company.toLowerCase(),
      cell: (row) => <CompanyName row={row} />,
    },
    {
      id: "listed",
      header: "Listed",
      alignTop: true,
      sortValue: (row) => (row.listing_date ? `${row.listing_date} ${row.slug}` : null),
      cell: (row) => (
        <>
          {row.listing_date ? formatTableDate(row.listing_date) : <Dash />}
          {row.last_traded && <span className="block text-meta text-ink-3">{lastTradedLine(row.last_traded)}</span>}
        </>
      ),
    },
    { id: "issue_price", header: "Issue price", align: "right", alignTop: true, sortValue: (row) => row.issue_price, cell: (row) => <IssuePrice row={row} /> },
    { id: "issue_size", header: "Issue size", align: "right", alignTop: true, sortValue: (row) => row.issue_rupees, cell: (row) => <IssueSize row={row} /> },
    {
      id: "times",
      header: "Subscribed",
      align: "right",
      alignTop: true,
      // A held book hides its multiple, so the column does not sort by that hidden figure.
      sortValue: (row) => (subscriptionCell(row).kind === "held" ? null : row.total_times),
      cell: (row) => <Subscribed row={row} withTime={false} />,
    },
    {
      id: "gain_open",
      header: "Listing gain (open)",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.listing_gain_open,
      cell: (row) => <Gain value={row.listing_gain_open} note={row.listing_note} />,
    },
    {
      id: "gain_close",
      header: "Listing gain (close)",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.listing_gain_close,
      cell: (row) => <Gain value={row.listing_gain_close} note={row.listing_note} />,
    },
    {
      id: "since",
      header: "Since listing",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.return_listing,
      cell: (row) => <SinceListing row={row} />,
    },
    {
      id: "nifty_ipo",
      header: "Against Nifty IPO",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.excess_nifty_ipo,
      cell: (row) => <Points value={row.excess_nifty_ipo} note={row.return_note} />,
    },
    {
      id: "nifty_50",
      header: "Against Nifty 50",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.excess_nifty_50,
      cell: (row) => <Points value={row.excess_nifty_50} note={row.return_note} />,
    },
  ];

  return (
    <>
      <Panel title="Open and upcoming" titleId="ipos-open" variant="flush" subtitle="Which mainboard IPOs are open or coming?" footer={openFooter}>
        {open.length === 0 ? (
          <div className="p-3">
            <StateNote kind="empty">No mainboard IPO is open or announced right now.</StateNote>
          </div>
        ) : (
          <DataTable columns={openColumns} rows={open} rowKey={(row) => row.slug} caption="Open and upcoming mainboard IPOs" focusable empty={null} />
        )}
      </Panel>
      <Panel
        title="Listed since 2016"
        titleId="ipos-listed"
        variant="flush"
        subtitle={
          <>
            How has each one since 2016 done since it listed?{" "}
            <span role="status">
              {formatCount(shown.length)} of {formatCount(listed.length)} IPOs
            </span>
          </>
        }
        footer={listedFooter}
      >
        {listed.length === 0 ? (
          <div className="p-3">
            <StateNote kind="unavailable">No mainboard IPO listed since 2016 is in the record yet.</StateNote>
          </div>
        ) : (
          <>
            <div className="flex flex-col gap-3 border-b border-line px-3 py-3">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
                <label className="flex min-w-0 flex-wrap items-center gap-2 text-meta text-ink-2">
                  Listing year
                  <select
                    value={filters.year ?? ""}
                    onChange={(event) => setFilters((current) => ({ ...current, year: event.target.value || null }))}
                    className={SELECT}
                  >
                    <option value="">All Years</option>
                    {years.map((year) => (
                      <option key={year} value={year}>
                        {year}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex min-w-0 flex-wrap items-center gap-2 text-meta text-ink-2">
                  NSE industry
                  <select
                    value={filters.industry ?? ""}
                    onChange={(event) => setFilters((current) => ({ ...current, industry: event.target.value || null }))}
                    className={SELECT}
                  >
                    <option value="">All Industries</option>
                    {industries.map((industry) => (
                      <option key={industry} value={industry}>
                        {titleCase(industry)}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <fieldset className="flex flex-wrap items-center gap-2">
                <legend className="mb-1 text-meta text-ink-2">Issue size (₹ crore)</legend>
                <input
                  type="text"
                  inputMode="decimal"
                  aria-label="Issue size from, ₹ crore"
                  placeholder="From"
                  value={filters.sizeFrom}
                  onChange={(event) => setFilters((current) => ({ ...current, sizeFrom: event.target.value }))}
                  className={INPUT}
                />
                <span aria-hidden className="text-ink-3">
                  to
                </span>
                <input
                  type="text"
                  inputMode="decimal"
                  aria-label="Issue size to, ₹ crore"
                  placeholder="To"
                  value={filters.sizeTo}
                  onChange={(event) => setFilters((current) => ({ ...current, sizeTo: event.target.value }))}
                  className={INPUT}
                />
              </fieldset>
              <div>
                <button
                  type="button"
                  onClick={() => setFilters(NO_IPO_FILTERS)}
                  disabled={!active}
                  className="h-8 min-h-6 min-w-6 rounded-md border border-line-input px-3 text-ui text-ink-1 hover:bg-active disabled:opacity-50"
                >
                  Clear filters
                </button>
              </div>
            </div>
            <DataTable
              columns={listedColumns}
              rows={shown}
              rowKey={(row) => row.slug}
              caption="Mainboard IPOs listed since 2016"
              initialSort={initialSort}
              scroll
              empty={<StateNote kind="empty">No IPO matches these filters.</StateNote>}
            />
            <p className="border-t border-line px-3 py-2 text-meta text-ink-2">{RETURNS_NOTE}</p>
          </>
        )}
      </Panel>
    </>
  );
}
