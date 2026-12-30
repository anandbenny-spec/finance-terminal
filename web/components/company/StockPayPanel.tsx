"use client";

// Stock pay and dilution (Brief §8 ideas row 5), US companies: three fiscal years and their total. Every figure is stored in
// api.stock_pay (0065, 0067); nothing here computes one. A blank figure says why, in the cell and, where it is held, below the
// table (a phone has no tooltip). No verdict: the panel sets the figures side by side.
import type { ReactNode } from "react";
import { EmptyFigure } from "@/components/company/cells";
import { FilingLink } from "@/components/company/StatementTable";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { StateNote } from "@/components/data/StateNote";
import { stockPayYears } from "@/lib/equity/company";
import { formatAmount, formatFraction, formatSharesMillion, formatTableDate, type Currency } from "@/lib/format";
import type { CompanyFinancialRow, StockPayRow } from "@/lib/queries/api";

const TOTAL = "three";

type Line = { id: string; label: ReactNode; cells: Map<string, ReactNode> };

/** A stored figure, or why there is none: held with its reason, else not filed. */
type Cell = { value: number | null; held?: string | null };

type Spec = {
  id: string;
  label: string;
  derived?: boolean;
  format: (value: number, currency: Currency) => string;
  year: (row: StockPayRow, ebitReason: string | null) => Cell;
  total: (row: StockPayRow) => Cell;
};

const money = (value: number, currency: Currency) => formatAmount(value, currency);
const count = (value: number) => formatSharesMillion(value);

const NEEDS_ALL = "Needs the shares bought back and a share count change for all three years, with no share split affecting them.";

/** The view's reason for a count of zero reads as if none were filed; a filed zero says what it is. */
const NONE_BOUGHT = "No shares were bought back in this year.";

const SPECS: Spec[] = [
  {
    id: "operating",
    label: "Operating profit",
    format: money,
    year: (r, reason) => ({ value: r.operating_income, held: r.operating_income === null ? reason : null }),
    total: (r) => ({ value: r.operating_income_3y }),
  },
  { id: "stock_pay", label: "Stock pay", format: money, year: (r) => ({ value: r.stock_pay }), total: (r) => ({ value: r.stock_pay_3y }) },
  {
    id: "before",
    label: "Before stock pay",
    derived: true,
    format: money,
    year: (r) => ({ value: r.before_stock_pay }),
    total: (r) => ({ value: r.before_stock_pay_3y }),
  },
  { id: "cash", label: "Buyback cash", format: money, year: (r) => ({ value: r.buyback_cash }), total: (r) => ({ value: r.buyback_cash_3y }) },
  {
    id: "bought",
    label: "Shares bought back",
    format: count,
    // The view blanks the count in a split year; its share change reason then says so.
    year: (r) => ({
      value: r.shares_repurchased,
      held: r.shares_repurchased === null && r.share_change_held_reason?.startsWith("A share split") ? r.share_change_held_reason : null,
    }),
    total: (r) => ({ value: r.shares_repurchased_3y, held: r.shares_repurchased_3y === null ? NEEDS_ALL : null }),
  },
  {
    id: "change",
    label: "Share count change",
    derived: true,
    format: (v) => formatSharesMillion(v, true),
    year: (r) => ({ value: r.share_change, held: r.share_change_held_reason }),
    total: (r) => ({
      value: r.share_change_3y,
      held: r.share_change_3y === null ? "Needs a share change for all three years, counted the same way." : null,
    }),
  },
  {
    id: "offset",
    label: "New shares vs bought back",
    derived: true,
    format: (v) => formatFraction(v, 0),
    year: (r) => ({ value: r.buyback_offset, held: r.shares_repurchased === 0 ? NONE_BOUGHT : r.buyback_offset_held_reason }),
    total: (r) => ({
      value: r.buyback_offset_3y,
      held:
        r.buyback_offset_3y === null
          ? "Needs shares bought back and year-end share counts for all three years, with no split, and a count that fell by no more than the shares bought."
          : null,
    }),
  },
];

const dates = (ends: readonly string[]) => ends.map(formatTableDate).join(", ");

function view(cell: Cell, spec: Spec, currency: Currency, key: string): ReactNode {
  if (cell.value !== null) return spec.format(cell.value, currency);
  return <EmptyFigure key={key} state={cell.held ? "held" : "missing"} reason={cell.held} />;
}

const SPECS_OFFSET = SPECS.find((s) => s.id === "offset")!;

export function StockPayPanel({
  rows,
  financials,
  currency,
  footer,
}: {
  /** Null when the read failed. */
  rows: StockPayRow[] | null;
  /** The statement rows, for why a year's operating profit is blank. */
  financials: CompanyFinancialRow[];
  currency: Currency;
  footer: ReactNode;
}) {
  const years = stockPayYears(rows ?? []);
  const newest = years[0];
  const ebitReason = (end: string) =>
    financials.find((f) => f.period_kind === "year" && f.period_end === end && f.basis === "consolidated")?.ebit_derived_held_reason ??
    "No operating income line is read from this year's filing.";

  const columns: Column<Line>[] = [
    { id: "line", header: "Line", cell: (l) => <span className="text-ink-1">{l.label}</span> },
    ...[{ id: TOTAL, header: "Three years" }, ...years.map((y) => ({ id: y.period_end, header: formatTableDate(y.period_end) }))].map<Column<Line>>(
      ({ id, header }) => ({ id, header, align: "right", cell: (l) => <span>{l.cells.get(id)}</span> }),
    ),
  ];
  const data: Line[] = SPECS.map((spec) => ({
    id: spec.id,
    label: (
      <span className="block max-md:w-32">
        {spec.label} {spec.derived && <Qualifier>derived</Qualifier>}
      </span>
    ),
    cells: new Map<string, ReactNode>([
      [TOTAL, newest ? view(spec.total(newest), spec, currency, TOTAL) : null],
      ...years.map<[string, ReactNode]>((y) => [y.period_end, view(spec.year(y, ebitReason(y.period_end)), spec, currency, y.period_end)]),
    ]),
  }));
  data.push({
    id: "filing",
    label: "Filing",
    cells: new Map(years.map((y) => [y.period_end, <FilingLink key={y.period_end} row={y} />])),
  });

  // Why a year's figures are held, one line per reason, visible because a phone has no tooltip. A held share count change
  // holds the buyback comparison too, so that year gets one line for both.
  const held = new Map<string, { what: string; reason: string; ends: string[] }>();
  const note = (what: string, reason: string | null, end: string) => {
    if (!reason) return;
    const key = `${what}|${reason}`;
    const line = held.get(key) ?? { what, reason, ends: [] };
    line.ends.push(end);
    held.set(key, line);
  };
  for (const y of years) {
    if (y.operating_income === null) note("Operating profit", ebitReason(y.period_end), y.period_end);
    if (y.share_change === null) note("Share counts", y.share_change_held_reason, y.period_end);
    else if (y.buyback_offset === null) note("New shares vs bought back", SPECS_OFFSET.year(y, null).held ?? null, y.period_end);
  }
  const cover = years.filter((y) => y.share_change !== null && y.share_basis === "cover_page").map((y) => y.period_end);
  const beforeSplit = years.filter((y) => y.shares_before_later_split).map((y) => y.period_end);

  return (
    <Panel
      title="Stock pay and dilution"
      titleId="panel-stock-pay"
      subtitle="How much did stock pay cost, and how far did new shares offset the buybacks?"
      variant="flush"
      footer={footer}
    >
      {!rows || years.length === 0 ? (
        <div className="p-3">
          {!rows ? (
            <StateNote kind="error">Couldn&apos;t load this panel. Try again.</StateNote>
          ) : (
            <StateNote kind="unavailable">No stock pay figures are published for this company yet.</StateNote>
          )}
        </div>
      ) : (
        <>
          <DataTable
            columns={columns}
            rows={data}
            rowKey={(l) => l.id}
            caption="Stock pay and dilution: operating profit, stock pay, buybacks and shares outstanding over three fiscal years and each year, newest first"
            dense
            focusable
            empty={<StateNote kind="empty">Nothing to show.</StateNote>}
          />
          <div className="flex flex-col gap-1 border-t border-line px-3 py-2 text-meta text-ink-2">
            {[...held].map(([key, line]) => (
              <p key={key}>
                {line.what}, year to {dates(line.ends)}: {line.reason}
              </p>
            ))}
            {cover.length > 0 && (
              <p>
                For the year to {dates(cover)}, the share change compares the counts on the filings&apos; cover pages, dated after each year end.
              </p>
            )}
            {beforeSplit.length > 0 && <p>Share counts for the year to {dates(beforeSplit)} are as filed, before a later share split.</p>}
            <p>Operating profit is the statement&apos;s own line, with stock pay counted as a cost. Before stock pay adds it back.</p>
            <p>New shares vs bought back is the shares issued as a percentage of the shares bought back.</p>
            <p>The percentage is approximate where a company files share counts rounded to millions, and can be far off when the numbers are small.</p>
            <p>
              Each year&apos;s figures come from that year&apos;s own filings; later reports sometimes restate them. New shares include
              those issued for any reason: stock pay, acquisitions or conversions.
            </p>
          </div>
        </>
      )}
    </Panel>
  );
}
