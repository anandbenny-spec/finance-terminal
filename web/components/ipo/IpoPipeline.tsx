"use client";

// The six sections of /ipos/pipeline when the view returned a row. No row at all is one panel, not six empty
// sections. A section with no row of its own is one line, not an empty table. Every cell is a stored field of
// api.ipo_pipeline. The observations section's last column is last_text. The others show last_on. The document's
// own text is not copied here. Each section gets its own footer: a server-rendered footer is shown once, so the
// page passes one per section. The empty panel uses the first of those.
import type { ReactNode } from "react";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Panel } from "@/components/data/Panel";
import { StateNote } from "@/components/data/StateNote";
import { PIPELINE_SECTIONS, sectionRows, type PipelineSectionId } from "@/lib/ipo/pipeline";
import { formatTableDate, NOT_AVAILABLE, NOT_AVAILABLE_LABEL } from "@/lib/format";
import type { IpoPipelineRow } from "@/lib/queries/api";

const EMPTY = "No company is in this section.";
const NONE = "No pipeline list is in the record yet.";

function Dash() {
  return (
    <span title={NOT_AVAILABLE_LABEL}>
      <span aria-hidden>{NOT_AVAILABLE}</span>
      <span className="sr-only">{NOT_AVAILABLE_LABEL}</span>
    </span>
  );
}

function columns(section: PipelineSectionId): Column<IpoPipelineRow>[] {
  const observations = section === "observations";
  return [
    {
      id: "company",
      header: "Company",
      alignTop: true,
      cell: (row) => <span className="inline-block max-w-full break-words">{row.company}</span>,
    },
    { id: "lead", header: "Lead manager", alignTop: true, wrapCell: true, cell: (row) => row.lead_manager },
    { id: "type", header: "Issue type", alignTop: true, wrapCell: true, cell: (row) => row.issue_type },
    { id: "received", header: "Received", alignTop: true, cell: (row) => formatTableDate(row.received_on) },
    {
      id: "last",
      header: "Last communication",
      alignTop: true,
      wrapCell: observations,
      cell: (row) => {
        if (observations) {
          if (!row.last_text) return <Dash />;
          return <span className="inline-block max-w-full break-words">{row.last_text}</span>;
        }
        return row.last_on ? formatTableDate(row.last_on) : <Dash />;
      },
    },
  ];
}

export function IpoPipeline({ rows, footers }: { rows: readonly IpoPipelineRow[]; footers: readonly ReactNode[] }) {
  if (rows.length === 0) {
    return (
      <Panel title="Pipeline" titleId="ipo-pipeline-empty" variant="flush" footer={footers[0]}>
        <div className="p-3">
          <StateNote kind="empty">{NONE}</StateNote>
        </div>
      </Panel>
    );
  }
  return (
    <>
      {PIPELINE_SECTIONS.map((section, index) => {
        const inSection = sectionRows(rows, section.id);
        return (
          <Panel key={section.id} title={section.title} titleId={`ipo-pipe-${section.id}`} variant="flush" subtitle={section.question} footer={footers[index]}>
            {inSection.length === 0 ? (
              <div className="p-3">
                <StateNote kind="empty">{EMPTY}</StateNote>
              </div>
            ) : (
              <DataTable
                columns={columns(section.id)}
                rows={inSection}
                rowKey={(row) => `${row.section}:${row.position}:${row.company}`}
                caption={section.title}
                scroll
                focusable
                empty={null}
              />
            )}
          </Panel>
        );
      })}
    </>
  );
}
