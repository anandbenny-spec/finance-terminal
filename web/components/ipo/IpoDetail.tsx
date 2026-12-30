"use client";

// One mainboard IPO. Every figure is a stored field formatted by lib/format.ts. An issue that has not listed
// shows the offer, the dates, the book and the prospectus: the listing stats and the performance section stay off.
// The price chart is a child so its series array keeps its identity while the pointer moves.
import Link from "next/link";
import type { ReactNode } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Delta } from "@/components/data/Delta";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { Stat, StatRow } from "@/components/data/Stat";
import { StateNote } from "@/components/data/StateNote";
import { Foot } from "@/components/policy/PanelFoot";
import { changeOf } from "@/lib/delta";
import { PREVIEW_FEEDS } from "@/lib/feeds";
import { priceBandText } from "@/lib/ipo/band";
import {
  DAY_BY_DAY,
  HELD_BOOK,
  NO_BOOK,
  ONE_DAY_BOOK,
  ONE_DAY_NOT_FINAL,
  SPLIT_NOTE,
  exchangesLabel,
  industryLabel,
  issueListed,
  performanceRows,
  splitParts,
  stoppedTradingLine,
  subscriptionBook,
  type FiledPart,
  type IndexChoice,
  type PerformanceRow,
  type ReturnCell,
  type ReturnFigures,
} from "@/lib/ipo/detail";
import { bookTime, notedCell, nowSymbolLine, subscriptionCell, NIFTY_50_SOURCE, NIFTY_IPO_SOURCE } from "@/lib/ipo/list";
import {
  NOT_APPLICABLE,
  NOT_AVAILABLE,
  NOT_AVAILABLE_LABEL,
  formatCount,
  formatDate,
  formatFractionChange,
  formatFractionPoints,
  formatMultiple,
  formatPrice,
  formatRupeesAsCrore,
  formatTableDate,
} from "@/lib/format";
import type { IpoDetailRow, IpoPriceRow, IpoReturnRow, IpoSubscriptionRow, TaskFreshnessRow } from "@/lib/queries/api";
import { IpoPriceChart } from "@/components/ipo/IpoPriceChart";

const TIMETABLE = "per SEBI's T+3 timetable";
const TASKS = PREVIEW_FEEDS.ipos;
/** The one-day sentence and the day-by-day line. Same note, with the one-day sentence's top border. */
const BOOK_NOTE = "border-t border-line px-3 py-3 text-data text-ink-2";

export type IpoFoot = {
  dataTo: string | null;
  freshness: TaskFreshnessRow[] | null;
  now: string;
  /** The prospectus panel. NSE, and SEBI when the file is SEBI's. */
  documentSources: string[];
};

function PanelFoot({ foot, sources }: { foot: IpoFoot; sources: string[] }) {
  return <Foot sources={sources} tasks={TASKS} dataTo={foot.dataTo} freshness={foot.freshness} now={foot.now} />;
}

function Dash() {
  return (
    <span title={NOT_AVAILABLE_LABEL}>
      <span aria-hidden>{NOT_AVAILABLE}</span>
      <span className="sr-only">{NOT_AVAILABLE_LABEL}</span>
    </span>
  );
}

function Na({ note }: { note: string }) {
  return (
    <span title={note}>
      <span aria-hidden>{NOT_APPLICABLE}</span>
      <span className="sr-only">
        {NOT_APPLICABLE}: {note}
      </span>
    </span>
  );
}

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-meta text-ink-2">{label}</dt>
      <dd className="mt-0.5 text-data break-words text-ink-1">{children}</dd>
    </div>
  );
}

function PartValue({ part }: { part: FiledPart }) {
  if (part.kind === "none") return <span>None</span>;
  if (part.kind === "unstated") return <Na note={SPLIT_NOTE} />;
  if (part.kind === "blank") return <Dash />;
  return <span>{part.text}</span>;
}

function Count({ value }: { value: number | null }) {
  if (value === null) return <Dash />;
  return formatCount(value, "IN");
}

function Times({ row }: { row: IpoSubscriptionRow }) {
  if (row.times === null) return <Dash />;
  return (
    <span>
      {formatMultiple(row.times, "IN", 2)}
      {row.times_derived && (
        <span title="This multiple is derived.">
          <Qualifier className="ml-1">derived</Qualifier>
        </span>
      )}
    </span>
  );
}

function ReturnNumber({ cell, field }: { cell: ReturnCell; field: keyof ReturnFigures }) {
  if (cell.kind === "absent") return <Dash />;
  if (cell.kind === "words") {
    if (field !== "value") {
      return (
        <span title={cell.text}>
          <span aria-hidden>{NOT_AVAILABLE}</span>
          <span className="sr-only">{cell.text}</span>
        </span>
      );
    }
    return <span>{cell.text}</span>;
  }
  const value = cell.figures[field];
  if (value === null) return <Dash />;
  if (field === "excess50" || field === "excessIpo") return formatFractionPoints(value);
  return <Delta change={changeOf(formatFractionChange(value))} />;
}

function returnColumns(prefix: string, id: string, pick: (row: PerformanceRow) => ReturnCell): Column<PerformanceRow>[] {
  const fields: { field: keyof ReturnFigures; header: string }[] = [
    { field: "value", header: `${prefix}, return` },
    { field: "nifty50", header: `${prefix}, Nifty 50` },
    { field: "niftyIpo", header: `${prefix}, Nifty IPO` },
    { field: "excess50", header: `${prefix}, vs Nifty 50` },
    { field: "excessIpo", header: `${prefix}, vs Nifty IPO` },
  ];
  return fields.map(({ field, header }) => ({
    id: `${id}-${field}`,
    header,
    align: "right" as const,
    alignTop: true,
    wrapHeader: true,
    wrapCell: field === "value",
    cell: (row: PerformanceRow) => <ReturnNumber cell={pick(row)} field={field} />,
  }));
}

const PERFORMANCE_COLUMNS: Column<PerformanceRow>[] = [
  { id: "horizon", header: "Horizon", alignTop: true, cell: (row) => row.label },
  ...returnColumns("Close", "close", (row) => row.close),
  ...returnColumns("Issue price", "issue", (row) => row.issue),
];

function ListingStats({ detail }: { detail: IpoDetailRow }) {
  const subscribed = subscriptionCell(detail);
  const gain = notedCell(detail.listing_gain_close, detail.listing_note);
  const since = notedCell(detail.return_listing, detail.return_note);
  return (
    <StatRow>
      <Stat label="Issue price" value={detail.issue_price === null ? <Dash /> : formatPrice(detail.issue_price, "INR")} />
      <Stat
        label="Subscribed"
        value={
          subscribed.kind === "held" ? (
            "Held"
          ) : subscribed.kind === "value" && detail.total_times !== null ? (
            <span>
              {formatMultiple(detail.total_times, "IN", 2)}
              {detail.times_derived && (
                <span title="This multiple is derived.">
                  <Qualifier className="ml-1">derived</Qualifier>
                </span>
              )}
            </span>
          ) : (
            <Dash />
          )
        }
        asOf={detail.book_as_on ? bookTime(detail.book_as_on) : undefined}
      />
      <Stat
        label="Listing gain at close"
        value={gain.kind === "value" ? <Delta change={changeOf(formatFractionChange(detail.listing_gain_close))} /> : gain.kind === "na" ? <Na note={gain.note} /> : <Dash />}
      />
      <Stat
        label="Since listing"
        value={since.kind === "value" ? <Delta change={changeOf(formatFractionChange(detail.return_listing))} /> : since.kind === "na" ? <Na note={since.note} /> : <Dash />}
        context={
          <span>
            from issue price{" "}
            {detail.return_issue !== null ? <Delta change={changeOf(formatFractionChange(detail.return_issue))} /> : <Dash />}
          </span>
        }
        asOf={detail.return_date ? formatDate(detail.return_date) : undefined}
      />
    </StatRow>
  );
}

function KeyDates({ detail }: { detail: IpoDetailRow }) {
  const middle = (
    [
      ["Allotment", detail.allotment_date],
      ["Refunds", detail.refund_date],
      ["Demat credit", detail.demat_date],
    ] as const
  ).filter((item): item is [(typeof item)[0], string] => item[1] !== null);
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 md:grid-cols-3">
      <Item label="Opens">
        <span className="font-mono">{formatDate(detail.open_date)}</span>
      </Item>
      <Item label="Closes">
        <span className="font-mono">{formatDate(detail.close_date)}</span>
      </Item>
      {middle.map(([label, date]) => (
        <Item key={label} label={label}>
          <span className="font-mono">{formatDate(date)}</span>
          <span className="mt-0.5 block text-meta text-ink-3">{TIMETABLE}</span>
        </Item>
      ))}
      <Item label="Listing">
        <span className="font-mono">{detail.listing_date ? formatDate(detail.listing_date) : <Dash />}</span>
      </Item>
    </dl>
  );
}

function IssueStructure({ detail }: { detail: IpoDetailRow }) {
  const split = splitParts(detail);
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3">
      <Item label="Price band">{priceBandText(detail.price_low, detail.price_high, "INR") ?? <Dash />}</Item>
      <Item label="Lot size">{detail.lot_size === null ? <Dash /> : formatCount(detail.lot_size, "IN")}</Item>
      <Item label="Face value">{detail.face_value === null ? <Dash /> : formatPrice(detail.face_value, "INR")}</Item>
      <Item label="Issue size">
        {detail.issue_rupees === null ? (
          <Dash />
        ) : (
          <span className="inline-flex max-w-full flex-wrap items-center gap-x-1.5 gap-y-0.5">
            <span>{formatRupeesAsCrore(detail.issue_rupees)}</span>
            <span title="Shares valued at the final price.">
              <Qualifier>derived</Qualifier>
            </span>
          </span>
        )}
      </Item>
      <Item label="Fresh issue">
        <PartValue part={split.fresh} />
      </Item>
      <Item label="Offer for sale">
        <PartValue part={split.ofs} />
      </Item>
    </dl>
  );
}

function Subscription({ detail, rows }: { detail: IpoDetailRow; rows: IpoSubscriptionRow[] }) {
  if (detail.book_state === "held") {
    return (
      <div className="p-3">
        <StateNote kind="held">{HELD_BOOK}</StateNote>
      </div>
    );
  }
  if (detail.book_state === "none") {
    return (
      <div className="p-3">
        <StateNote kind="unavailable">{NO_BOOK}</StateNote>
      </div>
    );
  }
  const book = subscriptionBook(rows);
  // One filed day. The sentence follows those rows' is_final, not the issue's status and not the clock.
  const oneDayFinal = book.chosen.length > 0 && book.chosen.every((row) => row.is_final);
  const columns: Column<IpoSubscriptionRow>[] = [
    { id: "category", header: "Category", alignTop: true, wrapCell: true, cell: (row) => row.label },
    { id: "offered", header: "Offered", align: "right", alignTop: true, cell: (row) => <Count value={row.offered} />, sortValue: (row) => row.offered },
    { id: "bid", header: "Bid", align: "right", alignTop: true, cell: (row) => <Count value={row.bid} />, sortValue: (row) => row.bid },
    { id: "times", header: "Times", align: "right", alignTop: true, cell: (row) => <Times row={row} />, sortValue: (row) => row.times },
  ];
  const days = book.days.map((book_date) => ({
    book_date,
    cells: Object.fromEntries(rows.filter((row) => row.book_date === book_date).map((row) => [row.category, row])),
  }));
  const dayColumns: Column<(typeof days)[number]>[] = [
    { id: "date", header: "Date", cell: (row) => <span className="font-mono">{formatTableDate(row.book_date)}</span>, sortValue: (row) => row.book_date },
    ...book.columns.map((column) => ({
      id: column.category,
      header: column.label,
      align: "right" as const,
      wrapHeader: true,
      cell: (row: (typeof days)[number]) => {
        const cell = row.cells[column.category];
        return cell ? <Times row={cell} /> : <Dash />;
      },
    })),
  ];
  return (
    <>
      <DataTable
        columns={columns}
        rows={book.chosen}
        rowKey={(row) => row.category}
        caption={`${detail.company}: the final or newest subscription book`}
        empty={<StateNote kind="empty">No category is in this book.</StateNote>}
      />
      {book.days.length >= 2 ? (
        <p className={BOOK_NOTE}>{DAY_BY_DAY}</p>
      ) : book.days.length === 1 ? (
        <p className={BOOK_NOTE}>{oneDayFinal ? ONE_DAY_BOOK : ONE_DAY_NOT_FINAL}</p>
      ) : null}
      {book.days.length >= 2 ? (
        <DataTable
          columns={dayColumns}
          rows={days}
          rowKey={(row) => row.book_date}
          caption={`${detail.company}: subscription by day, times only`}
          focusable
          empty={<StateNote kind="empty">No category is in this book.</StateNote>}
        />
      ) : null}
    </>
  );
}

export function IpoDetail({
  detail,
  subscription,
  returns,
  prices,
  foot,
  initialIndex,
  initialTable,
}: {
  detail: IpoDetailRow;
  subscription: IpoSubscriptionRow[];
  returns: IpoReturnRow[];
  prices: IpoPriceRow[];
  foot: IpoFoot;
  /** Set by a test so the chart's other index or its table is in the first render. The page leaves both unset. */
  initialIndex?: IndexChoice;
  initialTable?: boolean;
}) {
  const listed = issueListed(detail.status);
  const split = splitParts(detail);
  const rows = performanceRows(returns);
  return (
    <div className="mt-6 flex flex-col gap-4">
      <Panel
        title="The issue"
        titleId="ipo-issue"
        subtitle="Who issued the shares, and who ran the offer?"
        footer={<PanelFoot foot={foot} sources={["Source: NSE"]} />}
      >
        <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
          <Item label="Symbol">
            <span className="font-mono">{detail.symbol ?? <Dash />}</span>
            {detail.now_symbol && <span className="ml-2 text-meta text-ink-3">{nowSymbolLine(detail.now_symbol)}</span>}
          </Item>
          <Item label="ISIN">{detail.isin ? <span className="font-mono">{detail.isin}</span> : <Dash />}</Item>
          <Item label="NSE industry">{industryLabel(detail.industry)}</Item>
          <Item label="Exchanges">{exchangesLabel(detail.exchanges) ?? <Dash />}</Item>
          <div className="sm:col-span-2">
            <Item label="Lead managers">{detail.lead_managers ? <span className="whitespace-pre-line">{detail.lead_managers}</span> : <Dash />}</Item>
          </div>
          <div className="sm:col-span-2">
            <Item label="Registrar">{detail.registrar ? <span className="whitespace-pre-line">{detail.registrar}</span> : <Dash />}</Item>
          </div>
          {detail.company_slug && (
            <Item label="Company">
              <Link href={`/companies/${detail.company_slug}`} prefetch={false} className="inline-block min-h-6 min-w-6 text-ink-1 underline hover:text-ink-2">
                Company page
              </Link>
            </Item>
          )}
        </dl>
        {detail.last_traded && <p className="mt-3 text-data text-ink-2">{stoppedTradingLine(detail.last_traded)}</p>}
      </Panel>

      {listed && (
        <Panel title="Listing" titleId="ipo-listing" subtitle="What did the shares list at, and where are they now?" variant="flush" footer={<PanelFoot foot={foot} sources={["Source: NSE"]} />}>
          <ListingStats detail={detail} />
        </Panel>
      )}

      <Panel title="Key dates" titleId="ipo-dates" subtitle="When does each step of the issue fall?" footer={<PanelFoot foot={foot} sources={["Source: NSE"]} />}>
        <KeyDates detail={detail} />
      </Panel>

      <Panel title="Issue structure" titleId="ipo-structure" subtitle="How is the issue made up?" footer={<PanelFoot foot={foot} sources={["Source: NSE"]} />}>
        <IssueStructure detail={detail} />
        {split.fresh.kind === "unstated" && <p className="mt-3 text-meta text-ink-3">{SPLIT_NOTE}</p>}
      </Panel>

      <Panel title="Subscription" titleId="ipo-subscription" subtitle="How much of the issue was bid for?" variant="flush" footer={<PanelFoot foot={foot} sources={["Source: NSE"]} />}>
        <Subscription detail={detail} rows={subscription} />
      </Panel>

      {listed && (
        <Panel
          title="Performance"
          titleId="ipo-performance"
          subtitle="How has the share done? The first columns are from the first day's close, then from the issue price. Differences are in points."
          variant="flush"
          footer={<PanelFoot foot={foot} sources={["Source: NSE", NIFTY_IPO_SOURCE, NIFTY_50_SOURCE]} />}
        >
          <DataTable
            columns={PERFORMANCE_COLUMNS}
            rows={rows}
            rowKey={(row) => row.horizon}
            caption={`${detail.company}: returns from the first day's close and from the issue price`}
            focusable
            empty={<StateNote kind="empty">No return is published for this issue.</StateNote>}
          />
          <IpoPriceChart prices={prices} name={detail.company} initialIndex={initialIndex} initialTable={initialTable} />
        </Panel>
      )}

      {detail.prospectus_url && (
        <Panel title="Documents" titleId="ipo-documents" subtitle="Where is the prospectus?" footer={<PanelFoot foot={foot} sources={foot.documentSources} />}>
          <a href={detail.prospectus_url} target="_blank" rel="noreferrer" className="inline-flex min-h-6 min-w-6 items-center text-ink-1 underline hover:text-ink-2">
            Prospectus
          </a>
          {detail.prospectus_source && <span className="ml-2 text-meta text-ink-3">{detail.prospectus_source}</span>}
        </Panel>
      )}
    </div>
  );
}
