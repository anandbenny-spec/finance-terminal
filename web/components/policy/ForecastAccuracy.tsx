"use client";

// "RBI forecast accuracy": one row per ended quarter, newest first, with the RBI's projections beside the figure MoSPI
// first published. The columns a phone shows without scrolling come first (quarter, projection before it began, actual,
// miss). The rows are text the server built (lib/policy/forecast-accuracy.ts). A projection's date links to its meeting's page
// here, where the RBI document is named (never linked); a release date links to MoSPI's or PIB's copy. A miss is a
// neutral Delta: no green or red (CLAUDE.md §5).
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Delta } from "@/components/data/Delta";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { StateNote } from "@/components/data/StateNote";
import { changeOf } from "@/lib/delta";
import { NOT_AVAILABLE, formatTableDate } from "@/lib/format";
import type { AccuracyMeasure, AccuracyProjection, AccuracyRow } from "@/lib/policy/forecast-accuracy";
import { meetingHref } from "@/lib/policy/decisions";
import { titleCase } from "@/lib/title-case";

const SELECT = "h-8 rounded-md border border-line-input bg-raised px-2 text-read md:text-data text-ink-1 hover:border-ink-3";

// On a phone a date's year goes under its day and month, so the miss stays on screen.
function ShortDate({ date }: { date: string }) {
  const [day, month, year] = formatTableDate(date).split(" ");
  return (
    <>
      <span className="max-md:block">{`${day} ${month} `}</span>
      {year}
    </>
  );
}

function Projection({ projection }: { projection: AccuracyProjection | null }) {
  if (!projection) return <span className="text-ink-3">{NOT_AVAILABLE}</span>;
  return (
    <span className="block py-1">
      <span className="block">
        {projection.label && <Qualifier className="mr-1">{projection.label}</Qualifier>}
        {/* On a phone "H1 only:" sits above its figure, so the miss stays on screen. */}
        {projection.halfOnly && <span className="max-md:block">{`${projection.halfOnly} only: `}</span>}
        {projection.value}
      </span>
      <Link prefetch={false} href={meetingHref("RBI", projection.date)} className="block text-meta whitespace-nowrap text-ink-3 underline">
        <span className="sr-only">Meeting of </span>
        <ShortDate date={projection.date} />
      </Link>
      {projection.pressRelease && (
        <span className="block text-meta text-ink-3">
          {/* Four short lines' worth on a phone, so the column stays as narrow as its dates. */}
          <span className="max-md:block">Press </span>
          <span className="max-md:block">Release: </span>
          <span className="max-md:block">{`${projection.pressRelease.split("/")[0]}/`}</span>
          {projection.pressRelease.split("/")[1]}
        </span>
      )}
    </span>
  );
}

function columns(derived: boolean): Column<AccuracyRow>[] {
  return [
    {
      id: "quarter",
      header: "Quarter",
      wrapCell: true,
      cell: (r) => (
        <span className="block py-1">
          {/* On a phone the year goes under the quarter, so the miss stays on screen. */}
          <span className="block whitespace-nowrap">
            <span className="max-md:block">{r.quarter.split(" ")[0]} </span>
            {r.quarter.split(" ")[1]}
          </span>
          {r.base && <Qualifier>New base</Qualifier>}
        </span>
      ),
    },
    { id: "before", header: "Before quarter", align: "right", wrapHeader: true, cell: (r) => <Projection projection={r.before} /> },
    {
      id: "actual",
      header: derived ? "Actual (derived)" : "Actual",
      align: "right",
      wrapHeader: true,
      cell: (r) =>
        r.actual ? (
          <span className="block py-1">
            <span className="block">{r.actual.value}</span>
            <a href={r.actual.url} className="block text-meta whitespace-nowrap text-ink-3 underline" rel="noreferrer" target="_blank">
              <span className="sr-only">Released </span>
              <ShortDate date={r.actual.releasedOn} />
            </a>
          </span>
        ) : (
          <span className="text-ink-3">
            {NOT_AVAILABLE}
            <span aria-hidden>*</span>
          </span>
        ),
    },
    {
      id: "miss",
      header: "Miss",
      align: "right",
      cell: (r) =>
        r.miss === null || r.miss === NOT_AVAILABLE ? (
          <span className="text-ink-3">{NOT_AVAILABLE}</span>
        ) : (
          <Delta change={changeOf(r.miss)} tone="neutral" />
        ),
    },
    { id: "first", header: "First", align: "right", cell: (r) => <Projection projection={r.first} /> },
    { id: "final", header: "Final", align: "right", cell: (r) => <Projection projection={r.final} /> },
  ];
}

export function ForecastAccuracyPanel({
  measures,
  footer,
  refresh,
}: {
  measures: AccuracyMeasure[];
  footer: ReactNode;
  refresh?: readonly string[];
}) {
  const [measureKey, setMeasure] = useState<string | null>(null);
  const measure = measures.find((m) => m.key === measureKey) ?? measures[0];
  const missing = measure?.rows.filter((r) => r.missing) ?? [];
  const bases = measure?.rows.find((r) => r.base)?.base;

  return (
    <Panel
      title="RBI projections against first figures"
      titleId="panel-forecast-accuracy"
      subtitle="How far was the RBI's projection from the inflation and growth first published for each quarter?"
      market="IN"
      variant="flush"
      footer={footer}
      refresh={refresh}
    >
      {!measure ? (
        <div className="p-3">
          <StateNote kind="unavailable">No first-published figures are on the site yet.</StateNote>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-y border-line px-3 py-2">
            <label className="flex items-center gap-1.5 text-meta text-ink-2">
              Measure
              <select className={SELECT} value={measure.key} onChange={(e) => setMeasure(e.target.value)}>
                {measures.map((m) => (
                  <option key={m.key} value={m.key}>
                    {titleCase(m.name)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <DataTable
            key={measure.key}
            columns={columns(measure.derived)}
            rows={measure.rows}
            rowKey={(r) => r.key}
            caption={`${measure.name}: the RBI's projections and the first published figure, quarter by quarter`}
            scroll
            empty={<StateNote kind="unavailable">No quarters to compare yet.</StateNote>}
          />
          <div className="space-y-1 border-t border-line px-3 py-2 text-meta text-ink-3">
            <p>
              Miss is derived: actual minus the last projection made on or before the quarter&apos;s first day, in percentage points (pp).
              Final is the last projection before the actual came out.
            </p>
            <p>
              Actual is the figure as MoSPI first published it, not a later revision.
              {measure.derived && " A CPI quarter is the mean of its three monthly first rates, to one decimal."}
            </p>
            {bases && <p>New base: projected on base year {bases.then}, published on {bases.now}. Neither figure is converted.</p>}
            {missing.map((r) => (
              <p key={r.key}>
                * {r.quarter}: {r.missing}
              </p>
            ))}
            {measure.rows.some((r) => r.before === null) && (
              <p>{NOT_AVAILABLE} under Before quarter: no meeting had given a figure for the quarter or its half-year by its first day.</p>
            )}
            {measure.rows.some((r) => r.first?.halfOnly || r.before?.halfOnly || r.final?.halfOnly) && (
              <p>
                H1 or H2 only: the meeting gave no figure for the quarter alone, so this is the half-year&apos;s. No miss is worked out
                against it.
              </p>
            )}
            <p>Quarters for which no meeting ever gave a figure of their own aren&apos;t listed.</p>
          </div>
        </>
      )}
    </Panel>
  );
}
