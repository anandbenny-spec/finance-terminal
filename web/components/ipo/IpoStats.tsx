"use client";

// The two tables of /ipos/statistics. Every figure is a stored field of api.ipo_stats, formatted by lib/format.ts.
// Years and buckets arrive in one list and are split here. A missing figure is a dash. When the four listing-day
// figures are all null, each of those cells is the word "Too few". Shares are plain percentages, with no colour.
import type { ReactNode } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Delta } from "@/components/data/Delta";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { StateNote } from "@/components/data/StateNote";
import { changeOf } from "@/lib/delta";
import { bucketLabel, bucketRows, gainsWithheld, moneyCoverage, noSubscriptionSentences, yearNumber, yearRows } from "@/lib/ipo/stats";
import { formatCount, formatFraction, formatFractionChange, formatRupeesAsCrore, NOT_AVAILABLE, NOT_AVAILABLE_LABEL } from "@/lib/format";
import type { IpoStatRow } from "@/lib/queries/api";

const FEW = "Fewer than 5 IPOs with a listing price";
const PATTERN = "A past pattern, not a forecast.";
const BSE = "BSE's list starts in 2017, so 2016's count can't be checked against it.";

function Dash() {
  return (
    <span title={NOT_AVAILABLE_LABEL}>
      <span aria-hidden>{NOT_AVAILABLE}</span>
      <span className="sr-only">{NOT_AVAILABLE_LABEL}</span>
    </span>
  );
}

function TooFew() {
  return (
    <span title={FEW}>
      <span aria-hidden>Too few</span>
      <span className="sr-only">Too few. {FEW}</span>
    </span>
  );
}

function Median({ row, value }: { row: IpoStatRow; value: number | null }) {
  if (gainsWithheld(row)) return <TooFew />;
  if (value === null) return <Dash />;
  return <Delta change={changeOf(formatFractionChange(value))} />;
}

function Share({ row, value }: { row: IpoStatRow; value: number | null }) {
  if (gainsWithheld(row)) return <TooFew />;
  if (value === null) return <Dash />;
  return formatFraction(value);
}

function Money({ row }: { row: IpoStatRow }) {
  if (row.money === null) return <Dash />;
  const coverage = moneyCoverage(row);
  return (
    <span className="inline-flex flex-col items-end">
      <span>
        {formatRupeesAsCrore(row.money)}
        <span title="Issue size is derived: shares valued at the final price.">
          <Qualifier className="ml-1">derived</Qualifier>
        </span>
      </span>
      {coverage && <span className="block text-meta text-ink-3">{coverage}</span>}
    </span>
  );
}

function gainColumns(): Column<IpoStatRow>[] {
  return [
    {
      id: "open",
      header: "Median listing gain (open)",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.median_open,
      cell: (row) => <Median row={row} value={row.median_open} />,
    },
    {
      id: "close",
      header: "Median listing gain (close)",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.median_close,
      cell: (row) => <Median row={row} value={row.median_close} />,
    },
    {
      id: "below_open",
      header: "Opened below issue price",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.share_below_open,
      cell: (row) => <Share row={row} value={row.share_below_open} />,
    },
    {
      id: "below_close",
      header: "Closed below issue price",
      align: "right",
      alignTop: true,
      wrapHeader: true,
      sortValue: (row) => row.share_below_close,
      cell: (row) => <Share row={row} value={row.share_below_close} />,
    },
  ];
}

export function IpoStats({
  rows,
  yearFooter,
  subscriptionFooter,
}: {
  rows: readonly IpoStatRow[];
  yearFooter: ReactNode;
  subscriptionFooter: ReactNode;
}) {
  const years = yearRows(rows);
  const buckets = bucketRows(rows);
  const gaps = noSubscriptionSentences(rows);
  const yearColumns: Column<IpoStatRow>[] = [
    { id: "year", header: "Year", alignTop: true, sortValue: (row) => yearNumber(row.key), cell: (row) => row.key },
    { id: "ipos", header: "IPOs", align: "right", alignTop: true, sortValue: (row) => row.issues, cell: (row) => formatCount(row.issues) },
    { id: "money", header: "Money raised", align: "right", alignTop: true, sortValue: (row) => row.money, cell: (row) => <Money row={row} /> },
    ...gainColumns(),
  ];
  const bucketColumns: Column<IpoStatRow>[] = [
    { id: "bucket", header: "Total subscription", alignTop: true, sortValue: (row) => row.sort, cell: (row) => bucketLabel(row.key) },
    // n_gain is how many IPOs the four figures are made of. issues is the wider count, and it is not this column.
    { id: "ipos", header: "IPOs", align: "right", alignTop: true, sortValue: (row) => row.n_gain, cell: (row) => formatCount(row.n_gain) },
    ...gainColumns(),
  ];

  return (
    <>
      <Panel title="By listing year" titleId="ipo-by-year" variant="flush" subtitle="How did each listing year's IPOs open and close?" footer={yearFooter}>
        {years.length === 0 ? (
          <div className="p-3">
            <StateNote kind="empty">No listing year is in the record yet.</StateNote>
          </div>
        ) : (
          <DataTable columns={yearColumns} rows={years} rowKey={(row) => `year:${row.key}:${row.sort}`} caption="Listing-day record by year" initialSort={{ id: "year", desc: true }} focusable empty={null} />
        )}
      </Panel>
      <Panel
        title="By total subscription"
        titleId="ipo-by-subscription"
        variant="flush"
        subtitle="How did listing-day gains differ by total subscription?"
        footer={subscriptionFooter}
      >
        {buckets.length === 0 ? (
          <div className="p-3">
            <StateNote kind="empty">No subscription group is in the record yet.</StateNote>
          </div>
        ) : (
          <DataTable
            columns={bucketColumns}
            rows={buckets}
            rowKey={(row) => `bucket:${row.key}:${row.sort}`}
            caption="Listing-day record by total subscription"
            initialSort={{ id: "bucket", desc: false }}
            focusable
            empty={null}
          />
        )}
        {gaps.map((sentence, index) => (
          <p key={`${index}:${sentence}`} className="border-t border-line px-3 py-2 text-meta text-ink-2">
            {sentence}
          </p>
        ))}
      </Panel>
      <div className="flex flex-col gap-1 text-meta text-ink-2">
        <p>{PATTERN}</p>
        <p>{BSE}</p>
      </div>
    </>
  );
}
