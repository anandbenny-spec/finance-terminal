// /budget: what does the Union Budget plan to raise and spend, and how does that compare with the year before's
// revised estimate? Every stored year is on the one page (BudgetYears).
//
// Prerendered: nothing here reads the request, and every read is cached ('use cache'), so the page is built ahead.
// HIDDEN until Anand sets core.field_policy's site.budget row to shown or labelled (fails closed, like every gated
// field). No row, a hidden row or a failed read of the policy answers 404, and the page is never indexed. It is not in
// the menu. The Budget papers are named and never linked. Every figure is a field of api.budget.
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { BudgetYears } from "@/components/budget/BudgetYears";
import { PageHeader } from "@/components/data/PageHeader";
import { StateNote } from "@/components/data/StateNote";
import { ErrorPanel, Foot } from "@/components/policy/PanelFoot";
import { BUDGET_SOURCE, budgetShown, budgets } from "@/lib/budget";
import { PREVIEW_FEEDS } from "@/lib/feeds";
import { readBudgetPage } from "@/lib/queries/budget";
import { readFreshness } from "@/lib/queries/shell";
import { pageTitle } from "@/lib/site";

const DESCRIPTION = "What does the Union Budget plan to raise and spend, and how does that compare with the year before's revised estimate?";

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
  const stored = data.ok ? budgets(data.rows) : [];
  if (stored.length > 0) return <BudgetYears budgets={stored} description={DESCRIPTION} footer={footer} />;

  return (
    <>
      <PageHeader crumbs={["Policy", "Union Budget"]} title="Union Budget" description={DESCRIPTION} />
      <div className="mt-6 flex flex-col gap-4">
        {!data.ok ? (
          <ErrorPanel title="Headline figures" id="budget-headline" footer={footer} />
        ) : (
          <StateNote kind="unavailable">No Budget figures are available.</StateNote>
        )}
      </div>
    </>
  );
}
