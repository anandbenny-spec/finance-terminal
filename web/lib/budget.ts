// web/lib/budget.ts: /budget's gate, order, names and source lines. Pure. Nothing here computes a figure: the change
// and its percentage come from api.budget.
import { formatPageRange } from "@/lib/format";
import type { BudgetRow, FieldPolicyRow } from "@/lib/queries/api";
import { titleCase } from "@/lib/title-case";

/** The field policy that shows the page. No row, or a hidden one, means hidden, as the database's row policy does. */
export const BUDGET_FIELD = "site.budget";

export const BUDGET_SOURCE = "Source: Union Budget, Ministry of Finance";

export function budgetShown(policies: readonly FieldPolicyRow[] | null): boolean {
  const row = policies?.find((p) => p.field_key === BUDGET_FIELD) ?? null;
  return row !== null && (row.status === "shown" || row.status === "labelled");
}

const HEADLINE: Record<string, { label: string; note?: string }> = {
  total_expenditure: { label: "Total spending" },
  revenue_receipts: { label: "Revenue receipts" },
  net_tax_revenue: { label: "Net tax revenue", note: "The Centre's share" },
  non_tax_revenue: { label: "Non-tax revenue" },
  capital_expenditure: { label: "Capital spending" },
  interest_payments: { label: "Interest payments" },
  fiscal_deficit: { label: "Fiscal deficit" },
  revenue_deficit: { label: "Revenue deficit" },
  gross_market_borrowing: { label: "Gross market borrowing" },
  net_market_borrowing: { label: "Net market borrowing", note: "After buyback and switching" },
};

/** A row's name: a headline figure's label, or the ministry's printed capitals as a title. */
export function lineName(row: Pick<BudgetRow, "kind" | "line">): { label: string; note?: string } {
  if (row.kind === "ministry") return { label: titleCase(row.line.toLowerCase()) };
  return HEADLINE[row.line] ?? { label: row.line };
}

/** The year before a Budget year: `2026-27` → `2025-26`. */
export function previousYear(year: string): string {
  const start = Number(year.slice(0, 4)) - 1;
  return `${start}-${String((start + 1) % 100).padStart(2, "0")}`;
}

export type Budget = { year: string; headline: BudgetRow[]; ministries: BudgetRow[] };

/** Every stored Budget, newest first: each one's rows split by kind and kept in its papers' order. */
export function budgets(rows: readonly BudgetRow[]): Budget[] {
  const years = [...new Set(rows.map((r) => r.budget_year))].sort().reverse();
  return years.map((year) => {
    const of = (kind: BudgetRow["kind"]) =>
      rows.filter((r) => r.budget_year === year && r.kind === kind).sort((a, b) => a.position - b.position);
    return { year, headline: of("headline"), ministries: of("ministry") };
  });
}

function paperAndPage(paper: string | null, page: number | null, last: number | null): string | null {
  return paper !== null && page !== null ? `${paper}, ${formatPageRange(page, last)}` : null;
}

/** Where a row's two figures are printed: the paper and the PDF's page. One line when both are on the same page. */
export function sourceText(row: BudgetRow): string | null {
  const now = paperAndPage(row.be_paper, row.be_page, row.be_last_page);
  const before = paperAndPage(row.re_paper, row.re_page, row.re_last_page);
  if (now === before) return now;
  const lastYear = before && `${previousYear(row.budget_year)}: ${before}`;
  return [now, lastYear].filter(Boolean).join("; ");
}
