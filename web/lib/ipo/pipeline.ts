// web/lib/ipo/pipeline.ts: how /ipos/pipeline lays out api.ipo_pipeline. Sections are always these six, in this
// order, whether or not the view returned a row for one. Rows inside a section follow `position`. The date and
// the document link are used only when every row agrees. A disagreeing row is not picked past. Nothing here
// copies the document's text.
import { formatDate } from "@/lib/format";
import type { IpoPipelineRow } from "@/lib/queries/api";

export const PIPELINE_SECTIONS = [
  { id: "under_process", title: "Under process", question: "Which draft offer documents are under process?" },
  { id: "clarification", title: "Clarification awaited from the lead manager", question: "Which draft offer documents are waiting on the lead manager?" },
  { id: "exchange_approval", title: "Exchange approval awaited", question: "Which draft offer documents are waiting on an exchange?" },
  { id: "other_regulators", title: "Comments awaited from other regulators", question: "Which draft offer documents are waiting on another regulator?" },
  { id: "abeyance", title: "Kept in abeyance", question: "Which draft offer documents are kept in abeyance?" },
  { id: "observations", title: "Observations issued, withdrawn or returned this week", question: "Which draft offer documents had an observation issued, withdrawn or returned this week?" },
] as const;

export type PipelineSectionId = (typeof PIPELINE_SECTIONS)[number]["id"];

/** The rows of one section, by position, then by company when two share a position. An unknown section is never asked for. */
export function sectionRows(rows: readonly IpoPipelineRow[], section: PipelineSectionId): IpoPipelineRow[] {
  return rows
    .filter((row) => row.section === section)
    .sort((a, b) => a.position - b.position || a.company.localeCompare(b.company));
}

/** The status date when every row carries the same one. Null when the list is empty or the dates differ. */
export function pipelineAsOn(rows: readonly IpoPipelineRow[]): string | null {
  if (rows.length === 0) return null;
  const date = rows[0]?.as_on;
  if (!date || !rows.every((row) => row.as_on === date)) return null;
  return date;
}

/** The document link when every row carries the same http(s) address. Anything else is not opened. */
export function pipelinePdf(rows: readonly IpoPipelineRow[]): string | null {
  if (rows.length === 0) return null;
  const url = rows[0]?.pdf_url;
  if (!url || !/^https?:\/\//.test(url) || !rows.every((row) => row.pdf_url === url)) return null;
  return url;
}

/** The page subtitle. The date is the stored `as_on`, written by formatDate. No date is invented. */
export function pipelineSubtitle(asOn: string | null): string {
  return asOn === null ? "Draft offer documents at SEBI." : `Draft offer documents at SEBI, as on ${formatDate(asOn)}`;
}

/** The panel source line. The date is the same stored `as_on`. */
export function pipelineSource(asOn: string | null): string {
  return asOn === null ? "Source: SEBI" : `Source: SEBI, processing status as on ${formatDate(asOn)}`;
}
