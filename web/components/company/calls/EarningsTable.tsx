"use client";

// The /earnings table (2B-20, #183; Spec 02B §13.7): a row per Nifty 50 company with its newest published call. Cells are text
// api.earnings_latest returned, worded by lib/equity/calls.ts; the first cell is the company's link to its Earnings calls tab.
// Status is the second column, so a phone shows it beside the company. Sortable by company and call date, newest call first by default. No colour: a call's status is words.
import Link from "next/link";
import { DataTable, type Column } from "@/components/data/DataTable";
import { StateNote } from "@/components/data/StateNote";
import { companyHref } from "@/lib/equity/company";
import { listDateKey, listDateText, listStatusText, noTranscriptNote } from "@/lib/equity/calls";
import type { EarningsListRow } from "@/lib/queries/api";

export function callsTabHref(companySlug: string): string {
  return companyHref(companySlug, "calls");
}

export function EarningsTable({ rows }: { rows: EarningsListRow[] }) {
  const columns: Column<EarningsListRow>[] = [
    {
      id: "company",
      header: "Company",
      cell: (r) => (
        <Link href={callsTabHref(r.company_slug)} prefetch={false} className="text-ink-1 underline">
          {r.short_name ?? r.company_name}
        </Link>
      ),
      sortValue: (r) => (r.short_name ?? r.company_name).toLowerCase(),
    },
    {
      id: "status",
      header: "Status",
      cell: (r) => {
        const note = noTranscriptNote(r);
        return (
          <>
            <span>{listStatusText(r)}</span>
            {note && <span className="block text-meta text-ink-3">{note}</span>}
          </>
        );
      },
    },
    { id: "quarter", header: "Quarter", cell: (r) => r.fiscal_label ?? "Not available" },
    { id: "date", header: "Call date", cell: (r) => listDateText(r) ?? "Not available", sortValue: (r) => listDateKey(r) },
  ];
  return (
    <DataTable
      columns={columns}
      rows={rows}
      rowKey={(r) => r.company_slug}
      caption="The latest earnings call of each Indian company covered here"
      initialSort={{ id: "date", desc: true }}
      scroll
      focusable
      empty={<StateNote kind="empty">No companies to list yet.</StateNote>}
    />
  );
}
