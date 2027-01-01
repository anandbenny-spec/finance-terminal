"use client";

// One panel of /budget: a line, this year's estimate, last year's revised one, the change and where they are printed.
// Every figure is a field of api.budget formatted by lib/format.ts. A fiscal change carries its sign and a neutral
// triangle, never green or red (CLAUDE.md §5). A side that is held back reads "Held".
import type { ReactNode } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Delta } from "@/components/data/Delta";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { StateNote } from "@/components/data/StateNote";
import { lineName, previousYear, sourceText } from "@/lib/budget";
import { changeOf } from "@/lib/delta";
import { formatCrore, formatCroreChange, formatFractionChange, formatPercentLevel, NOT_AVAILABLE, NOT_AVAILABLE_LABEL } from "@/lib/format";
import type { BudgetRow } from "@/lib/queries/api";

function Dash() {
  return (
    <span title={NOT_AVAILABLE_LABEL}>
      <span aria-hidden>{NOT_AVAILABLE}</span>
      <span className="sr-only">{NOT_AVAILABLE_LABEL}</span>
    </span>
  );
}

function Amount({ value, share, derived }: { value: number | null; share: number | null; derived?: boolean }) {
  if (value === null) return <span title="Held back while a check is open.">Held</span>;
  return (
    <span className="inline-flex flex-col items-end">
      <span className="whitespace-nowrap">{formatCrore(value)}</span>
      {share !== null && <span className="text-meta whitespace-nowrap text-ink-3">{formatPercentLevel(share, "IN", 1)} of GDP</span>}
      {derived && (
        <span title="Added up from the ministry's demands for grants.">
          <Qualifier>derived</Qualifier>
        </span>
      )}
    </span>
  );
}

function columns(year: string, name: string): Column<BudgetRow>[] {
  return [
    {
      id: "line",
      header: name,
      wrapCell: true,
      cell: (r) => {
        const { label, note } = lineName(r);
        return (
          <>
            {label}
            {note && <span className="block text-meta text-ink-3">{note}</span>}
          </>
        );
      },
    },
    { id: "be", header: `Budget ${year}`, align: "right", cell: (r) => <Amount value={r.be_amount} share={r.be_share_of_gdp} />, sortValue: (r) => r.be_amount },
    {
      id: "re",
      header: `Revised ${previousYear(year)}`,
      align: "right",
      cell: (r) => <Amount value={r.re_amount} share={r.re_share_of_gdp} derived={r.re_derived} />,
      sortValue: (r) => r.re_amount,
    },
    {
      id: "change",
      header: "Change",
      align: "right",
      cell: (r) => (r.change === null ? <Dash /> : <Delta tone="neutral" change={changeOf(formatCroreChange(r.change), { unit: "crore rupees" })} />),
      sortValue: (r) => r.change,
    },
    {
      id: "pct",
      header: "Change %",
      align: "right",
      cell: (r) => (r.change_fraction === null ? <Dash /> : <Delta tone="neutral" change={changeOf(formatFractionChange(r.change_fraction))} />),
      sortValue: (r) => r.change_fraction,
    },
    { id: "source", header: "Source", wrapCell: true, cell: (r) => <span className="block min-w-48 text-meta text-ink-3">{sourceText(r) ?? <Dash />}</span> },
  ];
}

export function BudgetTable({
  title,
  id,
  question,
  name,
  year,
  rows,
  footer,
}: {
  title: string;
  id: string;
  question: string;
  name: string;
  year: string;
  rows: BudgetRow[];
  footer: ReactNode;
}) {
  return (
    <Panel title={title} titleId={id} subtitle={question} variant="flush" footer={footer}>
      <DataTable
        columns={columns(year, name)}
        rows={rows}
        rowKey={(r) => r.line}
        caption={`${title}, Budget ${year} against the revised estimate for ${previousYear(year)}, in rupees crore`}
        scroll
        empty={<StateNote kind="unavailable">No figures are available.</StateNote>}
      />
    </Panel>
  );
}
