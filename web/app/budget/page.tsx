// /budget: what does the Union Budget plan to raise and spend, and how does that compare with last year's revised
// estimate?
//
// Prerendered: nothing here reads the request, and every read is cached ('use cache'), so the page is built ahead.
// HIDDEN until Anand sets core.field_policy's site.budget row to shown or labelled (fails closed, like every gated
// field). No row, a hidden row or a failed read of the policy answers 404, and the page is never indexed. It is not in
// the menu. The Budget papers are named and never linked. Every figure is a field of api.budget.
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { BudgetTable } from "@/components/budget/BudgetTable";
import { PageHeader } from "@/components/data/PageHeader";
import { StateNote } from "@/components/data/StateNote";
import { ErrorPanel, Foot } from "@/components/policy/PanelFoot";
import { BUDGET_SOURCE, budgetShown, latestBudget } from "@/lib/budget";
import { PREVIEW_FEEDS } from "@/lib/feeds";
import { readBudgetPage } from "@/lib/queries/budget";
import { readFreshness } from "@/lib/queries/shell";
import { pageTitle } from "@/lib/site";

const DESCRIPTION = "What does the Union Budget plan to raise and spend, and how does that compare with last year's revised estimate?";

export const metadata: Metadata = {
  title: pageTitle("Union Budget"),
  description: `${DESCRIPTION} Informational only, not investment advice.`,
  robots: { index: false, follow: false },
};

export default async function Page() {
  const [data, fresh] = await Promise.all([readBudgetPage(), readFreshness()]);
  if (!budgetShown(data.policies)) notFound();
  const footer = (
    <Foot sources={[BUDGET_SOURCE]} tasks={PREVIEW_FEEDS.budget} dataTo={null} freshness={fresh.ok ? fresh.tasks : null} now={data.readAt} />
  );
  const budget = data.ok ? latestBudget(data.rows) : null;

  return (
    <>
      <PageHeader crumbs={["Policy", "Union Budget"]} title={budget ? `Union Budget ${budget.year}` : "Union Budget"} description={DESCRIPTION} />
      <div className="mt-6 flex flex-col gap-4">
        {!data.ok ? (
          <ErrorPanel title="Headline figures" id="budget-headline" footer={footer} />
        ) : !budget ? (
          <StateNote kind="unavailable">No Budget figures are available.</StateNote>
        ) : (
          <>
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
          </>
        )}
      </div>
    </>
  );
}
