"use client";

// "How the RBI's projections moved" (#705): one panel, a measure and a period chosen with two selects, one row per
// meeting that gave a figure for that period, oldest first, and the change from first to latest. The rows are text the
// server built (lib/policy/revisions.ts). Each meeting links to its page on this site, and the resolution is named by
// RBI's press-release number, never linked. A forecast change is a neutral Delta: no green or red (CLAUDE.md §5).
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Delta } from "@/components/data/Delta";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { StateNote } from "@/components/data/StateNote";
import { changeOf } from "@/lib/delta";
import { NOT_AVAILABLE, formatDate, formatTableDate } from "@/lib/format";
import { meetingHref } from "@/lib/policy/decisions";
import type { RevisionMeasure, RevisionPeriod, RevisionPoint } from "@/lib/policy/revisions";

const SELECT = "h-8 rounded-md border border-line-input bg-raised px-2 text-read md:text-data text-ink-1 hover:border-ink-3";

function Change({ text, className }: { text: string; className?: string }) {
  return text === NOT_AVAILABLE ? text : <Delta change={changeOf(text)} tone="neutral" className={className} />;
}

const COLUMNS: Column<RevisionPoint>[] = [
  {
    id: "meeting",
    header: "Meeting",
    wrapCell: true,
    cell: (p) => (
      <span className="block py-1">
        <Link prefetch={false} href={meetingHref("RBI", p.date)} className="whitespace-nowrap text-ink-1 underline">
          {formatTableDate(p.date)}
        </Link>
        {p.pressRelease && (
          <span className="block text-meta text-ink-3 md:ml-3 md:inline">
            Press Release: <span className="whitespace-nowrap">{p.pressRelease}</span>
          </span>
        )}
      </span>
    ),
  },
  {
    id: "value",
    header: "Projection",
    align: "right",
    cell: (p) => (
      <span className="inline-flex items-center gap-1.5">
        {p.label && <Qualifier>{p.label}</Qualifier>}
        <span>
          {p.value}
          {p.periodOver && (
            <>
              <span aria-hidden>*</span>
              <span className="sr-only">, given after the period ended</span>
            </>
          )}
        </span>
      </span>
    ),
  },
  {
    id: "change",
    header: "Change",
    align: "right",
    cell: (p) => (p.change === null ? <span className="text-ink-3">first</span> : <Change text={p.change} />),
  },
];

function Summary({ period }: { period: RevisionPeriod }) {
  const first = period.points[0]!;
  const latest = period.points.at(-1)!;
  if (period.change === null) {
    return (
      <p className="text-read text-ink-1">
        One meeting so far: {first.value} on {formatDate(first.date)}.
      </p>
    );
  }
  return (
    <p className="text-read text-ink-1">
      First to latest: {first.value} to {latest.value}, <Change text={period.change} className="align-bottom" />
      <span className="block text-meta text-ink-3">
        {formatDate(first.date)} to {formatDate(latest.date)}
      </span>
    </p>
  );
}

export function ProjectionRevisionsPanel({
  measures,
  footer,
  refresh,
}: {
  measures: RevisionMeasure[];
  footer: ReactNode;
  refresh?: readonly string[];
}) {
  const [measureKey, setMeasure] = useState<string | null>(null);
  const [periodKey, setPeriod] = useState<string | null>(null);
  const measure = measures.find((m) => m.key === measureKey) ?? measures[0];
  // The chosen period stays when the measure changes, if that measure has it.
  const period =
    measure?.periods.find((p) => p.key === periodKey) ?? measure?.periods.find((p) => p.key === measure.opening) ?? measure?.periods[0];

  return (
    <Panel
      title="RBI projections, meeting by meeting"
      titleId="panel-projection-revisions"
      subtitle="How has the projection for one quarter or financial year changed from meeting to meeting?"
      market="IN"
      variant="flush"
      footer={footer}
      refresh={refresh}
    >
      {!measure || !period ? (
        <div className="p-3">
          <StateNote kind="unavailable">No projections are on the site yet.</StateNote>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-y border-line px-3 py-2">
            <label className="flex items-center gap-1.5 text-meta text-ink-2">
              Measure
              <select className={SELECT} value={measure.key} onChange={(e) => setMeasure(e.target.value)}>
                {measures.map((m) => (
                  <option key={m.key} value={m.key}>
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-1.5 text-meta text-ink-2">
              Period
              <select className={SELECT} value={period.key} onChange={(e) => setPeriod(e.target.value)}>
                {(["year", "quarter"] as const).map((kind) => (
                  <optgroup key={kind} label={kind === "year" ? "Financial years" : "Quarters"}>
                    {measure.periods
                      .filter((p) => p.kind === kind)
                      .map((p) => (
                        <option key={p.key} value={p.key}>
                          {p.label}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            </label>
          </div>
          <div className="px-3 py-2" aria-live="polite">
            <Summary period={period} />
          </div>
          <DataTable
            columns={COLUMNS}
            rows={period.points}
            rowKey={(p) => p.date}
            caption={`${measure.name}, ${period.label}: the RBI's projection at each meeting`}
            // At 320 px a long figure can push the table past the panel: it scrolls inside, by keyboard too.
            focusable
            empty={<StateNote kind="unavailable">No projections are on the site for this period.</StateNote>}
          />
          <p className="border-t border-line px-3 py-2 text-meta text-ink-3">
            Changes are derived from the projections: each is against the previous meeting that gave a figure for this
            period, in percentage points (pp).
            {period.points.some((p) => p.periodOver) && ` * Given after the period ended on ${formatDate(period.end)}.`}
          </p>
        </>
      )}
    </Panel>
  );
}
