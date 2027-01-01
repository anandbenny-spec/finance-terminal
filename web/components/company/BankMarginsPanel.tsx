"use client";

// "Bank margins through rate cycles": one Nifty 50 bank at a time (a chart holds at most three series), its net interest
// margin proxy by quarter beside the RBI's repo rate at the same quarter ends, on one percent axis, with "View as table".
// Quarters with no figure say why in words under the chart and the table. Side by side only: nothing here says a rate
// moved a margin.
import dynamic from "next/dynamic";
import { ChartLine, Table2 } from "lucide-react";
import { useCallback, useMemo, useState, type ReactNode } from "react";
import { EmptyFigure } from "@/components/company/cells";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { StateNote } from "@/components/data/StateNote";
import type { ChartSeries } from "@/components/data/TimeSeriesChart";
import { missingByReason, PANEL_TITLE, type BankMargins, type MarginRow, type RbiCycle } from "@/lib/equity/bank-margins";
import { DIRECTION_LABEL } from "@/lib/equity/rate";
import { formatAxisNumber, formatBpsChange, formatDate, formatFraction, formatRate, formatTableDate } from "@/lib/format";
import { titleCase } from "@/lib/title-case";

const TimeSeriesChart = dynamic(() => import("@/components/data/TimeSeriesChart"), {
  ssr: false,
  loading: () => <div className="h-80 w-full" aria-hidden />,
});

const CHIP = "rounded-sm border border-line-strong px-2.5 py-1 text-meta aria-pressed:bg-highlight-wash aria-pressed:text-ink-1 text-ink-2 hover:bg-active";

export function chartSeries(rows: readonly MarginRow[]): ChartSeries[] {
  return [
    { id: "repo", kind: "step", entity: "rbi", data: rows.flatMap((r) => (r.repo === null ? [] : [{ time: r.quarterEnd, value: r.repo }])) },
    // The view returns a fraction; the axis is in percent, as the repo rate is.
    { id: "margin", kind: "line", entity: "third", data: rows.flatMap((r) => (r.margin === null ? [] : [{ time: r.quarterEnd, value: r.margin * 100 }])) },
  ];
}

const COLUMNS: Column<MarginRow>[] = [
  { id: "quarter", header: "Quarter ended", cell: (r) => <span className="font-mono">{formatTableDate(r.quarterEnd)}</span>, sortValue: (r) => r.quarterEnd },
  {
    id: "margin",
    header: "Net interest margin proxy (%)",
    align: "right",
    wrapHeader: true,
    cell: (r) => (r.margin === null ? <EmptyFigure state={r.marginState ?? "missing"} reason={r.marginReason} /> : formatAxisNumber(r.margin * 100)),
  },
  {
    id: "repo",
    header: "RBI repo rate at quarter end (%)",
    align: "right",
    wrapHeader: true,
    cell: (r) => (r.repo === null ? <EmptyFigure state="missing" /> : formatAxisNumber(r.repo)),
  },
];

export function BankMarginsTable({ bank }: { bank: BankMargins }) {
  const rows = useMemo(() => [...bank.rows].reverse(), [bank]);
  return (
    <DataTable
      columns={COLUMNS}
      rows={rows}
      rowKey={(r) => r.quarterEnd}
      caption={`${bank.name}: net interest margin proxy and the RBI repo rate by quarter, newest first`}
      initialSort={{ id: "quarter", desc: true }}
      dense
      scroll
      empty={<StateNote kind="empty">No quarters are published yet.</StateNote>}
    />
  );
}

function Readout({ row, label }: { row: MarginRow | undefined; label: string | null }) {
  if (!row) return null;
  return (
    <>
      <span className="font-mono text-ink-3">{formatTableDate(row.quarterEnd)}</span>
      <span className="inline-flex flex-wrap items-center gap-1.5">
        <i aria-hidden className="inline-block h-0.5 w-3.5 bg-series-3" />
        <b className="font-semibold text-ink-1">{row.margin === null ? <EmptyFigure state={row.marginState ?? "missing"} reason={row.marginReason} /> : formatFraction(row.margin, 2)}</b> Net interest margin
        <Qualifier>{label ?? "proxy"}</Qualifier>
      </span>
      <span className="inline-flex items-center gap-1.5">
        <i aria-hidden className="inline-block h-0.5 w-3.5 bg-series-2" />
        <b className="font-semibold text-ink-1">{formatRate(row.repo)}</b> RBI repo rate
      </span>
    </>
  );
}

function Missing({ rows }: { rows: readonly MarginRow[] }) {
  const groups = missingByReason(rows);
  if (groups.length === 0) return null;
  return (
    <ul className="px-3 pt-2 text-meta text-ink-2">
      {groups.map((g) => (
        <li key={`${g.what}|${g.reason}`}>
          {g.what} not shown for {g.quarters.map(formatDate).join(", ")}: {g.reason}
        </li>
      ))}
    </ul>
  );
}

function cycleLine(c: RbiCycle): string {
  const span = c.ongoing || c.lastOn === null ? `from ${formatDate(c.firstOn)}, ongoing` : `${formatDate(c.firstOn)} to ${formatDate(c.lastOn)}`;
  const size = c.moves === null || c.totalBps === null ? "" : `: ${c.moves} moves, ${formatBpsChange(c.totalBps)} in all`;
  return `${DIRECTION_LABEL[c.direction]}, ${span}${size}`;
}

function Cycles({ cycles, held }: { cycles: readonly RbiCycle[]; held: boolean }) {
  return (
    <div className="px-3 pt-3 text-meta text-ink-2">
      <h4 className="font-semibold text-ink-1">{titleCase("RBI rate cycles in these quarters")}</h4>
      {held ? (
        <StateNote kind="held">Rate cycles are held back until their checks pass.</StateNote>
      ) : cycles.length === 0 ? (
        <StateNote kind="empty">No RBI rate cycle reaches these quarters.</StateNote>
      ) : (
        <ul>
          {cycles.map((c) => (
            <li key={c.slug}>{cycleLine(c)}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function BankMarginsPanel({ banks, cycles, cyclesHeld, footer }: { banks: BankMargins[]; cycles: RbiCycle[]; cyclesHeld: boolean; footer: ReactNode }) {
  const [slug, setSlug] = useState(banks[0]?.slug ?? "");
  const [asTable, setAsTable] = useState(false);
  const [hovered, setHovered] = useState<string | null>(null);
  const onHover = useCallback((d: string | null) => setHovered(d), []);
  const bank = banks.find((b) => b.slug === slug) ?? banks[0];
  const series = useMemo(() => chartSeries(bank?.rows ?? []), [bank]);
  const has = bank !== undefined && bank.rows.length > 0;

  const toggle = (
    <button
      type="button"
      onClick={() => setAsTable((v) => !v)}
      aria-pressed={asTable}
      aria-label={asTable ? "View as chart" : "View as table"}
      title={asTable ? "View as chart" : "View as table"}
      className="grid size-7 place-items-center rounded-md text-ink-2 hover:bg-active hover:text-ink-1"
    >
      {asTable ? <ChartLine aria-hidden className="size-4" /> : <Table2 aria-hidden className="size-4" />}
    </button>
  );

  return (
    <Panel
      title={PANEL_TITLE}
      titleId="panel-bank-margins"
      subtitle="Where was each Nifty 50 bank's margin as the RBI's repo rate stood higher or lower?"
      actions={has ? toggle : undefined}
      variant="flush"
      footer={footer}
    >
      {!has ? (
        <div className="p-3">
          <StateNote kind="unavailable">No bank margin figures are published yet.</StateNote>
        </div>
      ) : (
        <>
          <div role="group" aria-label="Bank" className="flex flex-wrap gap-2 px-3 pt-1 pb-2">
            {banks.map((b) => (
              <button key={b.slug} type="button" aria-pressed={b.slug === bank.slug} onClick={() => setSlug(b.slug)} className={CHIP}>
                {b.name}
              </button>
            ))}
          </div>
          {asTable ? (
            <BankMarginsTable bank={bank} />
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 pt-1 text-data text-ink-2" aria-live="off">
                <Readout row={bank.rows.find((r) => r.quarterEnd === hovered) ?? bank.rows.at(-1)} label={bank.label} />
              </div>
              <div className="px-3 pt-2 pb-1">
                <TimeSeriesChart
                  series={series}
                  onHover={onHover}
                  label={`${bank.name}: net interest margin proxy and the RBI repo rate at each quarter end, in percent. View as table for the values.`}
                />
              </div>
            </>
          )}
          <Missing rows={bank.rows} />
          <Cycles cycles={cycles} held={cyclesHeld} />
          <div className="px-3 pt-3 pb-2 text-meta text-ink-2">
            <p className="mb-1">
              The proxy is a quarter&apos;s net interest income, annualised, over the average of the segment assets at its two ends, from standalone filings. It can differ from the margin a bank publishes.
            </p>
            <p>The two lines are shown side by side. Many things move a bank&apos;s margin besides the repo rate.</p>
          </div>
        </>
      )}
    </Panel>
  );
}
