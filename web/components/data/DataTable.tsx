"use client";

// DataTable (Design 01 §1.6, §4.4): the only file that imports TanStack Table (pinned at v8.21; v9 postdates the
// build model's training), so an upgrade touches this file alone. A sticky header on raised (meta 500, ink-2, units
// in the header), 32 px rows (28 dense), data size, hairline dividers, hover raised. Numbers right-aligned, text
// left. Sorting shown by an icon and aria-sort. A row that links has a real anchor in its first cell. Below md the
// table scrolls sideways inside its panel, with the first column sticky. Cells arrive formatted (lib/format.ts):
// this component never formats a number.
// Below md the sticky first column is at most 176 px wide and its text wraps (12 Nov 2026): a long company name made
// it 359 px on a 375 px phone, wider than the 341 px the table had, so the other columns scrolled under it and the
// screener showed nothing but names. A short first column (a date) is unchanged.
// `scroll` (Anand, 28 Oct 2026: the page shouldn't run on for screens): a long table stops at --table-max-h and the
// rest of its rows scroll inside the panel, under the sticky header (Design 01 §5.4 already scrolls panels inside
// themselves). The scroller is a named, focusable region, so a keyboard can scroll it too (WCAG 2.1.1); its focus
// ring sits inside the edge, since the panel clips anything outside. The scroller is also `relative`: a cell's
// screen-reader text (sr-only) is absolutely positioned, and without a positioned ancestor it escapes the scroller's
// clip and sits at its row's offset in the page, so every row scrolled out of view stretched the page with black
// space below the footer (Anand's report, 28 Oct 2026; the same reason TapeScroller is `relative`). The plain,
// sideways-only scroller is `relative` too (3 Nov 2026, #132): a wide table's sr-only caption sat at the table's
// width, so SBI's Bank ratios table (1,245 px) stretched /companies/sbin/financials to 899 px at 320 px.
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import { cn } from "cn";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";

export type Column<Row> = {
  id: string;
  header: string;
  cell: (row: Row) => ReactNode;
  /** Numbers right-aligned (Design 01 §4.4). */
  align?: "left" | "right";
  /** A value to sort by; columns without one don't sort. */
  sortValue?: (row: Row) => string | number | null;
  /**
   * A null sort value goes last whether the column is ascending or descending. Without this, a null sorts as a
   * value (first when ascending). Year cells with no figure use it. Other tables are unchanged.
   */
  missingLast?: boolean;
  /** Let the header text run over two lines (a long header must not push the table past its panel; #303). */
  wrapHeader?: boolean;
  /** Let this column's cells wrap (long text such as a peer group's members; numbers never wrap). */
  wrapCell?: boolean;
  /** Top-align this column's cells, so rows of sentences of different lengths start on one line (the language timeline, #509). */
  alignTop?: boolean;
};

export function DataTable<Row>({
  columns,
  rows,
  rowKey,
  caption,
  initialSort,
  dense = false,
  scroll = false,
  focusable = false,
  expandRows = false,
  empty,
}: {
  columns: Column<Row>[];
  rows: Row[];
  rowKey: (row: Row) => string;
  /** Read by screen readers; the panel title says the same on screen. */
  caption: string;
  initialSort?: { id: string; desc: boolean };
  dense?: boolean;
  /** Cap the height at --table-max-h; the other rows scroll inside the panel under the sticky header. */
  scroll?: boolean;
  /** A sideways-only table wider than a phone: a named, focusable region, so a keyboard can scroll it (WCAG 2.1.1). */
  focusable?: boolean;
  /** Let a two-line cell grow past the 32 px row. Off, the fixed height clips the second line. */
  expandRows?: boolean;
  /** What to show when no row matches (a StateNote). */
  empty: ReactNode;
}) {
  const [sorting, setSorting] = useState<SortingState>(initialSort ? [initialSort] : []);
  const defs = useMemo<ColumnDef<Row>[]>(
    () =>
      columns.map((c) => ({
        id: c.id,
        header: c.header,
        accessorFn: (row: Row) => {
          const value = c.sortValue?.(row) ?? null;
          // sortUndefined: "last" only sees undefined, and it runs before a descending sort flips the order.
          return c.missingLast && value === null ? undefined : value;
        },
        enableSorting: Boolean(c.sortValue),
        sortUndefined: "last",
        cell: (ctx) => c.cell(ctx.row.original),
      })),
    [columns],
  );
  const table = useReactTable({
    data: rows,
    columns: defs,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getRowId: rowKey,
  });
  const align = new Map(columns.map((c) => [c.id, c.align ?? "left"]));
  const wrapHeader = new Set(columns.filter((c) => c.wrapHeader).map((c) => c.id));
  const wrapCell = new Set(columns.filter((c) => c.wrapCell).map((c) => c.id));
  const alignTop = new Set(columns.filter((c) => c.alignTop).map((c) => c.id));

  return (
    <div
      className={cn(scroll ? "relative max-h-(--table-max-h) overflow-auto focus-visible:-outline-offset-2" : "relative overflow-x-auto")}
      {...((scroll || focusable) && { role: "region", "aria-label": caption, tabIndex: 0 })}
    >
      <table className="w-full border-collapse text-data">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 z-10 bg-raised">
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              {group.headers.map((header, i) => {
                const sorted = header.column.getIsSorted();
                const right = align.get(header.column.id) === "right";
                const label = flexRender(header.column.columnDef.header, header.getContext());
                return (
                  <th
                    key={header.id}
                    scope="col"
                    aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined}
                    className={cn(
                      "h-8 border-b border-line-strong px-3 text-meta font-medium text-ink-2",
                      wrapHeader.has(header.column.id) ? "whitespace-normal" : "whitespace-nowrap",
                      right ? "text-right" : "text-left",
                      i === 0 && "sticky left-0 z-10 bg-raised max-md:max-w-44 max-md:whitespace-normal",
                    )}
                  >
                    {header.column.getCanSort() ? (
                      <button
                        type="button"
                        onClick={header.column.getToggleSortingHandler()}
                        className={cn("inline-flex min-h-6 items-center gap-1 hover:text-ink-1", right && "flex-row-reverse")}
                      >
                        {label}
                        {sorted === "asc" ? (
                          <ArrowUp aria-hidden className="size-3" />
                        ) : sorted === "desc" ? (
                          <ArrowDown aria-hidden className="size-3" />
                        ) : (
                          <ArrowUpDown aria-hidden className="size-3 text-ink-3" />
                        )}
                      </button>
                    ) : (
                      label
                    )}
                  </th>
                );
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr key={row.id} className="group border-b border-line last:border-b-0 hover:bg-raised">
              {row.getVisibleCells().map((cell, i) => (
                <td
                  key={cell.id}
                  className={cn(
                    "px-3 text-ink-1",
                    wrapCell.has(cell.column.id) ? "whitespace-normal" : "whitespace-nowrap",
                    dense ? "h-7" : expandRows ? "min-h-8" : "h-8",
                    align.get(cell.column.id) === "right" ? "text-right" : "text-left",
                    alignTop.has(cell.column.id) && "align-top",
                    i === 0 && "sticky left-0 bg-panel group-hover:bg-raised max-md:max-w-44 max-md:whitespace-normal",
                  )}
                >
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <div className="p-3">{empty}</div>}
    </div>
  );
}
