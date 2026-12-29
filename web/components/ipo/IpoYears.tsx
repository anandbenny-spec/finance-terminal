"use client";

// The three panels of /ipos/years. Every figure is a stored field of api.ipo_horizon_stats, api.ipo_lead or
// api.ipo_years, formatted by lib/format.ts. A year is found by its year field. A null figure reads "Too few".
// A year that is not in the list reads "Not reached yet". Nothing here averages, ranks or fills a gap with zero.
import Link from "next/link";
import { useMemo, useState, type ReactNode } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Delta } from "@/components/data/Delta";
import { Panel } from "@/components/data/Panel";
import { StateNote } from "@/components/data/StateNote";
import { changeOf } from "@/lib/delta";
import { industryOptions, lastTradedLine, listingYears, nowSymbolLine } from "@/lib/ipo/list";
import {
  afterLabel,
  applyYearFilters,
  AVERAGE_NOTE,
  endedLine,
  horizonFor,
  horizonIpos,
  horizonKeyOptions,
  horizonReturn,
  horizonShare,
  HORIZON_FEW,
  HORIZON_YEARS,
  LEAD_FEW,
  LEAD_GROUPS,
  LEAD_NOTE,
  LEAD_YEARS,
  leadFor,
  leadIpos,
  leadPoints,
  leadShare,
  NOT_REACHED,
  NO_YEAR_FILTERS,
  PRICE_NOTE,
  HELD_WORD,
  STOPPED,
  yearCell,
  yearSortValue,
  type AggregateCell,
  type HorizonYear,
  type YearCell,
  type YearFilters,
  type YearMeasure,
} from "@/lib/ipo/years";
import {
  formatCount,
  formatFraction,
  formatFractionChange,
  formatFractionPoints,
  formatPrice,
  formatTableDate,
  NOT_APPLICABLE,
  NOT_AVAILABLE,
  NOT_AVAILABLE_LABEL,
} from "@/lib/format";
import { titleCase } from "@/lib/title-case";
import type { IpoHorizonStatRow, IpoLeadRow, IpoYearsRow } from "@/lib/queries/api";

const SELECT =
  "h-8 min-h-6 min-w-6 max-w-full rounded-sm border border-line-input bg-raised px-2 text-read md:text-data text-ink-1 focus-visible:outline-2 focus-visible:outline-highlight";

const TOGETHER = "How have these IPOs done at each year after the first day?";
const LEAD_QUESTION = "Did a lead over the Nifty 50 at year 1 remain one later?";
const EVERY_QUESTION = "How has each IPO done 1 to 5 years after its first day?";

function TooFew({ reason }: { reason: string }) {
  return (
    <span title={reason}>
      <span aria-hidden>Too few</span>
      <span className="sr-only">Too few. {reason}</span>
    </span>
  );
}

function NotReached() {
  return <span>{NOT_REACHED}</span>;
}

function Aggregate({ cell, few }: { cell: AggregateCell; few: string }) {
  if (cell.kind === "unreached") return <NotReached />;
  if (cell.kind === "few") return <TooFew reason={few} />;
  if (cell.kind === "count") return formatCount(cell.value);
  if (cell.kind === "return") return <Delta change={changeOf(formatFractionChange(cell.value))} />;
  if (cell.kind === "share") return formatFraction(cell.value);
  return formatFractionPoints(cell.value);
}

function HorizonCount({ row }: { row: IpoHorizonStatRow | undefined }) {
  const cell = horizonIpos(row);
  if (cell.kind !== "count" || !row) return <NotReached />;
  const ended = endedLine(row.ended);
  return (
    <span className="inline-flex flex-col items-end">
      <span>{formatCount(cell.value)}</span>
      {ended && <span className="block text-meta text-ink-3">{ended}</span>}
    </span>
  );
}

function YearState({ cell }: { cell: Exclude<YearCell, { kind: "return" | "points" }> }) {
  if (cell.kind === "pending") {
    const title = cell.note ?? NOT_REACHED;
    return (
      <span title={title}>
        <span aria-hidden>{NOT_AVAILABLE}</span>
        <span className="sr-only">{cell.note ? `${NOT_REACHED}. ${cell.note}` : NOT_REACHED}</span>
      </span>
    );
  }
  if (cell.kind === "dash") {
    const title = cell.note ?? NOT_AVAILABLE_LABEL;
    return (
      <span title={title}>
        <span aria-hidden>{NOT_AVAILABLE}</span>
        <span className="sr-only">{cell.note ? `${NOT_AVAILABLE_LABEL}. ${cell.note}` : NOT_AVAILABLE_LABEL}</span>
      </span>
    );
  }
  if (cell.kind === "ended") return cell.note ? <span title={cell.note}>{STOPPED}</span> : <span>{STOPPED}</span>;
  if (cell.kind === "held") return cell.note ? <span title={cell.note}>{HELD_WORD}</span> : <span>{HELD_WORD}</span>;
  return (
    <span title={cell.note ?? undefined}>
      <span aria-hidden>{NOT_APPLICABLE}</span>
      {cell.note ? <span className="sr-only">{`${NOT_APPLICABLE}: ${cell.note}`}</span> : null}
    </span>
  );
}

function YearFigure({ cell }: { cell: YearCell }) {
  if (cell.kind === "return") {
    return (
      <span className="inline-flex flex-col items-end">
        <Delta change={changeOf(formatFractionChange(cell.value))} />
        {cell.under !== null && (
          <span className="text-meta text-ink-3">
            issue price <Delta change={changeOf(formatFractionChange(cell.under))} />
          </span>
        )}
      </span>
    );
  }
  if (cell.kind === "points") {
    return (
      <span className="inline-flex flex-col items-end">
        <span>{formatFractionPoints(cell.value)}</span>
        {cell.under !== null && (
          <span className="text-meta text-ink-3">
            Nifty 50 <Delta change={changeOf(formatFractionChange(cell.under))} />
          </span>
        )}
      </span>
    );
  }
  return <YearState cell={cell} />;
}

function Price({ value }: { value: number | null }) {
  if (value === null) {
    return (
      <span title={NOT_AVAILABLE_LABEL}>
        <span aria-hidden>{NOT_AVAILABLE}</span>
        <span className="sr-only">{NOT_AVAILABLE_LABEL}</span>
      </span>
    );
  }
  return formatPrice(value, "INR");
}

function CompanyName({ row }: { row: IpoYearsRow }) {
  return (
    <>
      <Link href={`/ipos/${row.slug}`} prefetch={false} className="inline-block min-h-6 min-w-6 max-w-full break-words text-ink-1 underline hover:text-ink-2">
        {row.company}
      </Link>
      {row.now_symbol && <span className="block text-meta text-ink-3">{nowSymbolLine(row.now_symbol)}</span>}
    </>
  );
}

function LeadTable({ rows }: { rows: readonly IpoLeadRow[] }) {
  const caption = "Whether a lead over the Nifty 50 at year 1 remained one later";
  return (
    <div className="relative overflow-x-auto" role="region" aria-label={caption} tabIndex={0}>
      <table className="w-full border-collapse text-data">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 z-10 bg-raised">
          <tr>
            <th
              rowSpan={2}
              scope="col"
              className="sticky left-0 z-10 h-8 border-b border-line-strong bg-raised px-3 text-left text-meta font-medium text-ink-2 max-md:max-w-44 max-md:whitespace-normal"
            >
              After
            </th>
            {LEAD_GROUPS.map((group) => (
              <th key={group.group} colSpan={3} scope="colgroup" className="h-8 border-b border-line-strong px-3 text-left text-meta font-medium text-ink-2">
                {group.label}
              </th>
            ))}
          </tr>
          <tr>
            {LEAD_GROUPS.map((group) =>
              ["IPOs", "Ahead since year 1", "Median difference (points)"].map((header) => (
                <th
                  key={`${group.group}:${header}`}
                  scope="col"
                  className="h-8 border-b border-line-strong px-3 text-right text-meta font-medium whitespace-normal text-ink-2"
                >
                  {header}
                </th>
              )),
            )}
          </tr>
        </thead>
        <tbody>
          {LEAD_YEARS.map((year) => (
            <tr key={year} className="group border-b border-line last:border-b-0 hover:bg-raised">
              <th
                scope="row"
                className="sticky left-0 h-8 bg-panel px-3 text-left align-top font-normal text-ink-1 group-hover:bg-raised max-md:max-w-44 max-md:whitespace-normal"
              >
                {afterLabel(year)}
              </th>
              {LEAD_GROUPS.map((group) => {
                const row = leadFor(rows, group.group, year);
                return (
                  <LeadCells key={group.group} row={row} />
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LeadCells({ row }: { row: IpoLeadRow | undefined }) {
  const cells = [
    ["ipos", leadIpos(row)],
    ["share", leadShare(row)],
    ["points", leadPoints(row)],
  ] as const;
  return (
    <>
      {cells.map(([id, cell]) => (
        <td key={id} className="h-8 px-3 text-right align-top whitespace-normal text-ink-1">
          <Aggregate cell={cell} few={LEAD_FEW} />
        </td>
      ))}
    </>
  );
}

function noteLine(note: string) {
  return <p className="border-t border-line px-3 py-2 text-meta text-ink-2">{note}</p>;
}

export function IpoYears({
  horizon,
  lead,
  years,
  horizonFooter,
  leadFooter,
  everyFooter,
  initialKey = "all",
  initialFilters = NO_YEAR_FILTERS,
  initialMeasure = "return",
  initialSort = { id: "listed", desc: true },
}: {
  horizon: readonly IpoHorizonStatRow[];
  lead: readonly IpoLeadRow[];
  years: readonly IpoYearsRow[];
  horizonFooter: ReactNode;
  leadFooter: ReactNode;
  everyFooter: ReactNode;
  /** The listing-year key already chosen, so a render can show one year. The page leaves this unset. */
  initialKey?: string;
  /** Filters already set, so a render can show a narrowed list. The page leaves this unset. */
  initialFilters?: YearFilters;
  /** Which figure the year columns show. The page leaves this unset, so the first view is the return. */
  initialMeasure?: YearMeasure;
  /** The every-IPO table's first sort. The page leaves this unset, so the newest listing is first. */
  initialSort?: { id: string; desc: boolean };
}) {
  const keys = useMemo(() => horizonKeyOptions(horizon), [horizon]);
  const [key, setKey] = useState(initialKey);
  const selected = key === "all" || keys.includes(key) ? key : "all";
  const [filters, setFilters] = useState<YearFilters>(initialFilters);
  const [measure, setMeasure] = useState<YearMeasure>(initialMeasure);
  const shown = useMemo(() => applyYearFilters(years, filters), [years, filters]);
  const yearOptions = useMemo(() => listingYears(years), [years]);
  const industries = useMemo(() => industryOptions(years), [years]);

  const horizonColumns = useMemo<Column<{ year: HorizonYear }>[]>(
    () => [
      { id: "after", header: "After", alignTop: true, cell: (row) => afterLabel(row.year) },
      {
        id: "ipos",
        header: "IPOs",
        align: "right",
        alignTop: true,
        cell: (row) => <HorizonCount row={horizonFor(horizon, selected, row.year)} />,
      },
      {
        id: "median",
        header: "Median return",
        align: "right",
        alignTop: true,
        wrapHeader: true,
        cell: (row) => <Aggregate cell={horizonReturn(horizonFor(horizon, selected, row.year), "median")} few={HORIZON_FEW} />,
      },
      {
        id: "mean",
        header: "Average return",
        align: "right",
        alignTop: true,
        wrapHeader: true,
        cell: (row) => <Aggregate cell={horizonReturn(horizonFor(horizon, selected, row.year), "mean")} few={HORIZON_FEW} />,
      },
      {
        id: "nifty",
        header: "Median Nifty 50",
        align: "right",
        alignTop: true,
        wrapHeader: true,
        cell: (row) => <Aggregate cell={horizonReturn(horizonFor(horizon, selected, row.year), "median_nifty_50")} few={HORIZON_FEW} />,
      },
      {
        id: "ahead",
        header: "Ahead of Nifty 50",
        align: "right",
        alignTop: true,
        wrapHeader: true,
        cell: (row) => <Aggregate cell={horizonShare(horizonFor(horizon, selected, row.year), "share_ahead")} few={HORIZON_FEW} />,
      },
      {
        id: "below_close",
        header: "Below first-day close",
        align: "right",
        alignTop: true,
        wrapHeader: true,
        cell: (row) => <Aggregate cell={horizonShare(horizonFor(horizon, selected, row.year), "share_below_listing")} few={HORIZON_FEW} />,
      },
      {
        id: "below_issue",
        header: "Below issue price",
        align: "right",
        alignTop: true,
        wrapHeader: true,
        cell: (row) => <Aggregate cell={horizonShare(horizonFor(horizon, selected, row.year), "share_below_issue")} few={HORIZON_FEW} />,
      },
    ],
    [horizon, selected],
  );

  const yearColumns = useMemo<Column<IpoYearsRow>[]>(() => {
    const yearsAfter: Column<IpoYearsRow>[] = HORIZON_YEARS.map((year) => ({
      id: `y${year}`,
      header: afterLabel(year),
      align: "right" as const,
      alignTop: true,
      wrapHeader: true,
      wrapCell: true,
      sortValue: (row: IpoYearsRow) => yearSortValue(row, year, measure),
      cell: (row: IpoYearsRow) => <YearFigure cell={yearCell(row, year, measure)} />,
    }));
    return [
      {
        id: "company",
        header: "Company",
        alignTop: true,
        wrapCell: true,
        sortValue: (row) => row.company.toLowerCase(),
        cell: (row) => <CompanyName row={row} />,
      },
      {
        id: "listed",
        header: "Listed",
        alignTop: true,
        sortValue: (row) => `${row.listing_date} ${row.slug}`,
        cell: (row) => (
          <>
            {formatTableDate(row.listing_date)}
            {row.last_traded && <span className="block text-meta text-ink-3">{lastTradedLine(row.last_traded)}</span>}
          </>
        ),
      },
      {
        id: "issue",
        header: "Issue price",
        align: "right",
        alignTop: true,
        sortValue: (row) => row.issue_price,
        cell: (row) => <Price value={row.issue_price} />,
      },
      {
        id: "close",
        header: "First-day close",
        align: "right",
        alignTop: true,
        sortValue: (row) => row.listing_close,
        cell: (row) => <Price value={row.listing_close} />,
      },
      ...yearsAfter,
    ];
  }, [measure]);

  const horizonLines = HORIZON_YEARS.map((year) => ({ year }));

  return (
    <>
      <Panel title="All IPOs together" titleId="ipo-years-together" variant="flush" subtitle={TOGETHER} footer={horizonFooter}>
        {horizon.length === 0 ? (
          <div className="p-3">
            <StateNote kind="empty">No year after listing is in the record yet.</StateNote>
          </div>
        ) : (
          <>
            <div className="border-b border-line px-3 py-3">
              <label className="flex min-w-0 flex-wrap items-center gap-2 text-meta text-ink-2">
                Listing year
                <select name="horizon-year" value={selected} onChange={(event) => setKey(event.target.value)} className={SELECT}>
                  <option value="all">All Years</option>
                  {keys.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <DataTable
              columns={horizonColumns}
              rows={horizonLines}
              rowKey={(row) => String(row.year)}
              caption="All IPOs together, one to five years after listing"
              focusable
              empty={null}
            />
            {noteLine(AVERAGE_NOTE)}
          </>
        )}
      </Panel>
      <Panel title="Does an early lead last?" titleId="ipo-years-lead" variant="flush" subtitle={LEAD_QUESTION} footer={leadFooter}>
        {lead.length === 0 ? (
          <div className="p-3">
            <StateNote kind="empty">No later year is in the record yet.</StateNote>
          </div>
        ) : (
          <>
            <LeadTable rows={lead} />
            {noteLine(LEAD_NOTE)}
          </>
        )}
      </Panel>
      <Panel
        title="Every IPO"
        titleId="ipo-years-every"
        variant="flush"
        subtitle={
          years.length === 0 ? (
            EVERY_QUESTION
          ) : (
            <>
              {EVERY_QUESTION}{" "}
              <span role="status">
                {formatCount(shown.length)} of {formatCount(years.length)} IPOs
              </span>
            </>
          )
        }
        footer={everyFooter}
      >
        {years.length === 0 ? (
          <div className="p-3">
            <StateNote kind="empty">No IPO is in the record yet.</StateNote>
          </div>
        ) : (
          <>
            <div className="flex flex-col gap-3 border-b border-line px-3 py-3">
              <div role="group" aria-label="Figure" className="inline-flex self-start overflow-hidden rounded-md border border-line">
                {(
                  [
                    ["return", "Return"],
                    ["excess", "Against Nifty 50"],
                  ] as const
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    aria-pressed={measure === id}
                    onClick={() => setMeasure(id)}
                    className="min-h-6 min-w-6 border-r border-line px-2.5 py-1 text-meta text-ink-2 last:border-r-0 hover:text-ink-1 aria-pressed:bg-active aria-pressed:text-ink-1"
                  >
                    {label}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
                <label className="flex min-w-0 flex-wrap items-center gap-2 text-meta text-ink-2">
                  Listing year
                  <select
                    name="listing-year"
                    value={filters.year ?? ""}
                    onChange={(event) => setFilters((current) => ({ ...current, year: event.target.value || null }))}
                    className={SELECT}
                  >
                    <option value="">All Years</option>
                    {yearOptions.map((year) => (
                      <option key={year} value={year}>
                        {year}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex min-w-0 flex-wrap items-center gap-2 text-meta text-ink-2">
                  NSE industry
                  <select
                    name="industry"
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
                <label className="flex min-h-6 min-w-6 items-center gap-2 text-meta text-ink-2">
                  <input
                    type="checkbox"
                    name="five-years"
                    checked={filters.fiveYears}
                    onChange={(event) => setFilters((current) => ({ ...current, fiveYears: event.target.checked }))}
                    className="min-h-6 min-w-6 accent-highlight"
                  />
                  Only IPOs with 5 years
                </label>
              </div>
            </div>
            <DataTable
              columns={yearColumns}
              rows={shown}
              rowKey={(row) => row.slug}
              caption="Every IPO, one to five years after listing"
              initialSort={initialSort}
              scroll
              focusable
              empty={<StateNote kind="empty">No IPO matches these filters.</StateNote>}
            />
            {noteLine(PRICE_NOTE)}
          </>
        )}
      </Panel>
    </>
  );
}
