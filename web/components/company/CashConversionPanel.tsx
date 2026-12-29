"use client";

// Cash conversion (Brief §8 ideas row 6): cash from operations against profit for the period, by financial year and over
// five years, for Indian operating companies. Every figure is stored: profit and cash from operations are the filing's own
// lines (api.company_financials), the rest are api.company_metrics rows. Nothing here computes a figure or judges one.
import { useMemo, type ReactNode } from "react";
import { EmptyFigure } from "@/components/company/cells";
import { DataTable, type Column } from "@/components/data/DataTable";
import { Panel } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { StateNote } from "@/components/data/StateNote";
import { cashYears, metricByPeriod } from "@/lib/equity/company";
import { formatAmount, formatFraction, formatTableDate, type Currency } from "@/lib/format";
import type { CompanyFinancialRow, CompanyMetricRow } from "@/lib/queries/api";

/** The column for the five-year totals. */
const TOTAL = "five";

type Line = { id: string; label: string; cells: Map<string, ReactNode> };

function figure(key: string, m: CompanyMetricRow | undefined, currency: Currency): ReactNode {
  if (!m) return <EmptyFigure key={key} state="missing" />;
  if (m.state === "value" && m.value !== null) return m.unit === "fraction" ? formatFraction(m.value, 0) : formatAmount(m.value, currency);
  return <EmptyFigure key={key} state={m.state === "not_applicable" ? "not_applicable" : "held"} reason={m.held_reason} />;
}

export function CashConversionPanel({
  metrics,
  financials,
  currency,
  footer,
}: {
  metrics: CompanyMetricRow[];
  financials: CompanyFinancialRow[];
  currency: Currency;
  footer: ReactNode;
}) {
  const years = useMemo(() => cashYears(metrics), [metrics]);
  const latest = years[0];
  const stored = (key: string, end: string, basis: string) => metricByPeriod(metrics, key, "year", basis).get(end);
  const headline = latest && {
    cfo: stored("cfo_5y", latest.end, latest.basis),
    pat: stored("pat_5y", latest.end, latest.basis),
    ratio: stored("cash_conversion_5y", latest.end, latest.basis),
  };
  const notApplicable = latest ? stored("cash_conversion", latest.end, latest.basis) : undefined;

  const { columns, data } = useMemo(() => {
    const filed = (end: string, basis: string) => financials.find((r) => r.period_kind === "year" && r.period_end === end && r.basis === basis);
    const filedCell = (col: "pat" | "cfo", end: string, basis: string): ReactNode => {
      const value = filed(end, basis)?.[col] ?? null;
      return value === null ? <EmptyFigure key={end} state="missing" /> : formatAmount(value, currency);
    };
    const line = (id: string, label: string, yearCell: (end: string, basis: string) => ReactNode, totalKey?: string): Line => {
      const cells = new Map<string, ReactNode>(years.map((y) => [y.end, yearCell(y.end, y.basis)]));
      const last = years[0];
      if (last && totalKey) cells.set(TOTAL, figure(TOTAL, metricByPeriod(metrics, totalKey, "year", last.basis).get(last.end), currency));
      return { id, label, cells };
    };
    const metric = (key: string) => (end: string, basis: string) => figure(end, metricByPeriod(metrics, key, "year", basis).get(end), currency);
    const data: Line[] = [
      line("conversion", "Cash conversion", metric("cash_conversion"), "cash_conversion_5y"),
      line("pat", "Profit for the period", (e, b) => filedCell("pat", e, b), "pat_5y"),
      line("addback", "Add back: depreciation and finance costs", metric("cfo_addback"), "cfo_addback_5y"),
      line("remainder", "Working capital, tax and other", metric("cfo_remainder"), "cfo_remainder_5y"),
      line("cfo", "Cash from operations", (e, b) => filedCell("cfo", e, b), "cfo_5y"),
      line("receivables", "Rise in trade receivables", metric("receivables_change")),
      line("inventories", "Rise in inventories", metric("inventories_change")),
    ];
    const column = (id: string, header: string): Column<Line> => ({
      id,
      header,
      align: "right",
      cell: (l) => <span>{l.cells.get(id) ?? <EmptyFigure state="missing" />}</span>,
    });
    const columns: Column<Line>[] = [
      { id: "line", header: "Line", cell: (l) => <span className="text-ink-1">{l.label}</span> },
      column(TOTAL, "Five years"),
      ...years.map((y) => column(y.end, formatTableDate(y.end))),
    ];
    return { columns, data };
  }, [years, metrics, financials, currency]);

  // No rows yet (before the catalogue's migration and the next metrics run): no panel rather than an empty one.
  if (!latest) return null;

  const value = (m: CompanyMetricRow | undefined) => (m?.state === "value" ? m.value : null);
  const cfo = value(headline?.cfo);
  const pat = value(headline?.pat);
  const ratio = value(headline?.ratio);

  return (
    <Panel
      title="Cash conversion"
      titleId="panel-cash-conversion"
      subtitle="How much of its profit arrived as cash, over five financial years?"
      variant="flush"
      footer={footer}
    >
      {notApplicable?.state === "not_applicable" ? (
        <div className="p-3">
          <StateNote kind="empty">{notApplicable.held_reason}</StateNote>
        </div>
      ) : (
        <>
          <div className="border-b border-line px-3 py-2 text-data">
            {cfo !== null && pat !== null && ratio !== null ? (
              <>
                Over the five years to {formatTableDate(latest.end)}, cash from operations was {formatAmount(cfo, currency)} against
                profit of {formatAmount(pat, currency)} ({formatFraction(ratio, 0)}).
              </>
            ) : (
              <StateNote kind="held">{headline?.ratio?.held_reason ?? "A five-year figure isn't available."}</StateNote>
            )}{" "}
            <Qualifier>derived</Qualifier>
          </div>
          <DataTable
            columns={columns}
            rows={data}
            rowKey={(l) => l.id}
            caption="Cash conversion: cash from operations against profit for the period, over five years and by financial year, newest first"
            dense
            empty={<StateNote kind="empty">Nothing to show.</StateNote>}
          />
          <div className="border-t border-line px-3 py-2 text-meta text-ink-2">
            {latest.basis === "standalone" ? "Standalone" : "Consolidated"} figures. Cash conversion is cash from operations divided by profit for the period. Finance costs are the filing&apos;s own line.
            Working capital, tax and other is what is left after adding depreciation and finance costs to profit.
          </div>
        </>
      )}
    </Panel>
  );
}
