"use client";

// /budget's heading and its two tables for one Budget year. With more than one year stored, buttons pick the year; the
// newest is first and shown to begin with. With one year there is nothing to pick and no button.
import { useState, type ReactNode } from "react";
import { BudgetTable } from "@/components/budget/BudgetTable";
import { PageHeader } from "@/components/data/PageHeader";
import type { Budget } from "@/lib/budget";

export function BudgetYears({
  budgets,
  description,
  footer,
  initialYear,
}: {
  budgets: readonly Budget[];
  description: string;
  footer: ReactNode;
  /** The year already chosen, so a render can show a past one. The page leaves this unset. */
  initialYear?: string;
}) {
  const [year, setYear] = useState(initialYear);
  const budget = budgets.find((b) => b.year === year) ?? budgets[0];

  return (
    <>
      <PageHeader crumbs={["Policy", "Union Budget"]} title={`Union Budget ${budget.year}`} description={description} />
      {budgets.length > 1 && (
        <div role="group" aria-label="Budget year" className="mt-4 inline-flex max-w-full flex-wrap self-start overflow-hidden rounded-md border border-line">
          {budgets.map((b) => (
            <button
              key={b.year}
              type="button"
              aria-pressed={b.year === budget.year}
              onClick={() => setYear(b.year)}
              className="min-h-6 min-w-6 border-r border-line px-2.5 py-1 text-meta text-ink-2 last:border-r-0 hover:text-ink-1 aria-pressed:bg-active aria-pressed:text-ink-1"
            >
              {b.year}
            </button>
          ))}
        </div>
      )}
      <div key={budget.year} className="mt-6 flex flex-col gap-4">
        <BudgetTable
          title="Headline figures"
          id="budget-headline"
          question="How much will the government raise, spend and borrow? Rupees in crore."
          name="Figure"
          year={budget.year}
          rows={budget.headline}
          footer={footer}
        />
        <BudgetTable
          title="Ministries"
          id="budget-ministries"
          question="Where does the money go? Each ministry's net total, in rupees crore."
          name="Ministry"
          year={budget.year}
          rows={budget.ministries}
          footer={footer}
        />
        <p className="max-w-(--reading-width) text-meta text-ink-3">
          Changes are worked from unrounded figures, so they can differ by one from the figures shown. A ministry&apos;s
          revised estimate is not printed as one total, so it is added up from its demands for grants and marked derived.
          Page numbers are the PDF&apos;s own.
        </p>
      </div>
    </>
  );
}
