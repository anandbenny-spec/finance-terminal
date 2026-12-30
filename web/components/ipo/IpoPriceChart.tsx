"use client";

// The issue's price against one index, both already rebased to 100 in the view. This file does not rescale them.
// The series array is memoised: TimeSeriesChart rebuilds when that array's identity changes (its header comment).
// At most two lines, one axis. "View as table" lists the close and the three stored relatives.
import dynamic from "next/dynamic";
import { ChartLine, Table2 } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { StateNote } from "@/components/data/StateNote";
import type { ChartSeries } from "@/components/data/TimeSeriesChart";
import {
  RELATIVE_NOTE,
  chartSeries,
  niftyIpoMissing,
  niftyIpoNote,
  type IndexChoice,
} from "@/lib/ipo/detail";
import { NOT_AVAILABLE, NOT_AVAILABLE_LABEL, formatAxisNumber, formatPrice, formatTableDate } from "@/lib/format";
import type { IpoPriceRow } from "@/lib/queries/api";

const TimeSeriesChart = dynamic(() => import("@/components/data/TimeSeriesChart"), {
  ssr: false,
  loading: () => <div className="h-80 w-full" aria-hidden />,
});

type PriceTableRow = IpoPriceRow & { key: string };

function Dash() {
  return (
    <span title={NOT_AVAILABLE_LABEL}>
      <span aria-hidden>{NOT_AVAILABLE}</span>
      <span className="sr-only">{NOT_AVAILABLE_LABEL}</span>
    </span>
  );
}

function Rel({ value }: { value: number | null }) {
  if (value === null) return <Dash />;
  return formatAxisNumber(value);
}

const COLUMNS: Column<PriceTableRow>[] = [
  { id: "date", header: "Date", cell: (row) => <span className="font-mono">{formatTableDate(row.trade_date)}</span>, sortValue: (row) => row.trade_date },
  { id: "close", header: "Close (₹)", align: "right", cell: (row) => formatPrice(row.close, "INR"), sortValue: (row) => row.close },
  { id: "rel", header: "Share", align: "right", cell: (row) => <Rel value={row.rel} />, sortValue: (row) => row.rel },
  { id: "nifty50", header: "Nifty 50", align: "right", cell: (row) => <Rel value={row.nifty_50_rel} />, sortValue: (row) => row.nifty_50_rel },
  { id: "niftyIpo", header: "Nifty IPO", align: "right", cell: (row) => <Rel value={row.nifty_ipo_rel} />, sortValue: (row) => row.nifty_ipo_rel },
];

export function IpoPriceChart({
  prices,
  name,
  initialIndex = "nifty50",
  initialTable = false,
}: {
  prices: IpoPriceRow[];
  name: string;
  /** Set by a test so the other index or the table is in the first render. The page leaves both unset. */
  initialIndex?: IndexChoice;
  initialTable?: boolean;
}) {
  const [index, setIndex] = useState<IndexChoice>(initialIndex);
  const [asTable, setAsTable] = useState(initialTable);
  const [hovered, setHovered] = useState<string | null>(null);
  const onHover = useCallback((date: string | null) => setHovered(date), []);
  const missingIpo = niftyIpoMissing(prices);
  const choice: IndexChoice = missingIpo ? "nifty50" : index;
  const series = useMemo<ChartSeries[]>(
    () => chartSeries(prices, choice).map((s) => ({ id: s.id, kind: "line", entity: s.entity, data: s.data })),
    [prices, choice],
  );
  const rows = useMemo<PriceTableRow[]>(() => prices.map((row, i) => ({ ...row, key: `${row.trade_date}:${row.is_weekly}:${i}` })), [prices]);
  const indexId = choice === "nifty50" ? "nifty-50" : "nifty-ipo";
  const indexName = choice === "nifty50" ? "Nifty 50" : "Nifty IPO";
  const dates = series.flatMap((s) => s.data.map((point) => point.time));
  const last = dates.reduce<string | null>((best, day) => (best === null || day > best ? day : best), null);
  const readDate = hovered ?? last;
  const at = (id: string) => {
    const point = readDate ? series.find((s) => s.id === id)?.data.find((row) => row.time === readDate) : undefined;
    return point && "value" in point ? point.value : null;
  };
  const hasIndex = series.some((s) => s.id === indexId);

  if (prices.length === 0) {
    return (
      <div className="border-t border-line p-3">
        <StateNote kind="unavailable">No closing prices are published for this issue.</StateNote>
      </div>
    );
  }

  const toggle = (
    <button
      type="button"
      onClick={() => setAsTable((value) => !value)}
      aria-pressed={asTable}
      aria-label={asTable ? "View as chart" : "View as table"}
      title={asTable ? "View as chart" : "View as table"}
      className="grid size-7 min-h-6 min-w-6 place-items-center rounded-md text-ink-2 hover:bg-active hover:text-ink-1"
    >
      {asTable ? <ChartLine aria-hidden className="size-4" /> : <Table2 aria-hidden className="size-4" />}
    </button>
  );

  return (
    <div className="border-t border-line">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3 pt-2.5">
        {!asTable && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-data text-ink-2">
            {readDate && <span className="font-mono text-ink-3">{formatTableDate(readDate)}</span>}
            <span className="inline-flex items-center gap-1.5">
              <i aria-hidden className="inline-block h-0.5 w-3.5 bg-series-2" />
              <b className="font-semibold text-ink-1">{at("company") === null ? NOT_AVAILABLE : formatAxisNumber(at("company"))}</b> {name}
            </span>
            {hasIndex && (
              <span className="inline-flex items-center gap-1.5">
                <i aria-hidden className="inline-block h-0.5 w-3.5 bg-series-3" />
                <b className="font-semibold text-ink-1">{at(indexId) === null ? NOT_AVAILABLE : formatAxisNumber(at(indexId))}</b> {indexName}
              </span>
            )}
          </div>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {missingIpo ? (
            <p className="text-meta text-ink-2">{niftyIpoNote(prices)}</p>
          ) : (
            <div role="group" aria-label="Index" className="flex overflow-hidden rounded-md border border-line">
              {(
                [
                  ["nifty50", "Nifty 50"],
                  ["niftyIpo", "Nifty IPO"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={choice === id}
                  onClick={() => setIndex(id)}
                  className="min-h-6 min-w-6 border-r border-line px-2.5 py-1 text-meta text-ink-2 last:border-r-0 hover:text-ink-1 aria-pressed:bg-active aria-pressed:text-ink-1"
                >
                  {label}
                </button>
              ))}
            </div>
          )}
          {toggle}
        </div>
      </div>
      {asTable ? (
        <DataTable
          columns={COLUMNS}
          rows={rows}
          rowKey={(row) => row.key}
          caption={`${name}: closing price, and the share, Nifty 50 and Nifty IPO each set to 100 on the first day`}
          initialSort={{ id: "date", desc: true }}
          dense
          scroll
          focusable
          empty={<StateNote kind="empty">No closing prices are published for this issue.</StateNote>}
        />
      ) : (
        <div className="px-3 pt-2 pb-1">
          <TimeSeriesChart series={series} onHover={onHover} label={`${name} and ${indexName}, each set to 100 on the first day. View as table for the values.`} />
        </div>
      )}
      <p className="px-3 pt-1 pb-3 text-meta text-ink-3">{RELATIVE_NOTE}</p>
    </div>
  );
}
