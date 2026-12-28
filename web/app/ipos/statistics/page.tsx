// /ipos/statistics: how mainboard IPOs opened and closed on the day they listed, by year and by subscription.
//
// Prerendered: nothing here reads the request, and every read is cached. HIDDEN behind site.ipo, the same gate
// as /ipos. A failed read is the error state, never a 404. Not in the menu, and never indexed. This fixed route
// is chosen ahead of /ipos/[slug], so a slug named statistics cannot take its place.
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PageHeader } from "@/components/data/PageHeader";
import { IpoStats } from "@/components/ipo/IpoStats";
import { IpoTabs } from "@/components/ipo/IpoTabs";
import { ErrorPanel, Foot } from "@/components/policy/PanelFoot";
import { PREVIEW_FEEDS } from "@/lib/feeds";
import { ipoShown } from "@/lib/ipo/list";
import type { TaskFreshnessRow } from "@/lib/queries/api";
import { readIpoGate, readIpoStats } from "@/lib/queries/ipo";
import { readFreshness } from "@/lib/queries/shell";
import { pageTitle } from "@/lib/site";

export const metadata: Metadata = {
  title: pageTitle("Statistics"),
  description: "How have mainboard IPOs done on the day they listed? Informational only, not investment advice.",
  robots: { index: false, follow: false },
};

const NSE = "Source: NSE";
const DESCRIPTION = "How have mainboard IPOs done on the day they listed?";

function StatsFoot({ freshness, now }: { freshness: TaskFreshnessRow[] | null; now: string }) {
  return <Foot sources={[NSE]} tasks={PREVIEW_FEEDS.ipoStats} dataTo={null} freshness={freshness} now={now} />;
}

export default async function Page() {
  const policies = await readIpoGate();
  if (!ipoShown(policies)) notFound();
  const [data, fresh] = await Promise.all([readIpoStats(), readFreshness()]);
  const freshness = fresh.ok ? fresh.tasks : null;

  return (
    <>
      <PageHeader crumbs={["Company research", { label: "IPOs", href: "/ipos" }, "Statistics"]} title="Statistics" description={DESCRIPTION} />
      <IpoTabs current="statistics" />
      <div className="mt-6 flex flex-col gap-4">
        {data.ok ? (
          <IpoStats
            rows={data.rows}
            yearFooter={<StatsFoot freshness={freshness} now={data.readAt} />}
            subscriptionFooter={<StatsFoot freshness={freshness} now={data.readAt} />}
          />
        ) : (
          <>
            <ErrorPanel title="By listing year" id="ipo-by-year" footer={<StatsFoot freshness={freshness} now={data.readAt} />} />
            <ErrorPanel title="By total subscription" id="ipo-by-subscription" footer={<StatsFoot freshness={freshness} now={data.readAt} />} />
          </>
        )}
      </div>
    </>
  );
}
