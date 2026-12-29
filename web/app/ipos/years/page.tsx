// /ipos/years: how each IPO since 2016 has done 1, 2, 3, 4 and 5 years after its first day, against the Nifty 50.
//
// Prerendered: nothing here reads the request, and every read is cached. HIDDEN behind site.ipo, the same gate
// as /ipos. A failed read is the error state, never a 404. Not in the menu, and never indexed. This fixed route
// is chosen ahead of /ipos/[slug], so a slug named years cannot take its place. Every figure is a stored field.
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PageHeader } from "@/components/data/PageHeader";
import { IpoTabs } from "@/components/ipo/IpoTabs";
import { IpoYears } from "@/components/ipo/IpoYears";
import { ErrorPanel, Foot } from "@/components/policy/PanelFoot";
import { PREVIEW_FEEDS } from "@/lib/feeds";
import { ipoShown, NIFTY_50_SOURCE } from "@/lib/ipo/list";
import { yearsDataTo } from "@/lib/ipo/years";
import type { TaskFreshnessRow } from "@/lib/queries/api";
import { readIpoGate, readIpoYears } from "@/lib/queries/ipo";
import { readFreshness } from "@/lib/queries/shell";
import { pageTitle } from "@/lib/site";

const DESCRIPTION = "How has each IPO since 2016 done 1, 2, 3, 4 and 5 years after its first day, against the Nifty 50?";

export const metadata: Metadata = {
  title: pageTitle("1 to 5 years after listing"),
  description: `${DESCRIPTION} Informational only, not investment advice.`,
  robots: { index: false, follow: false },
};

const NSE = "Source: NSE";

function YearsFoot({ dataTo, freshness, now }: { dataTo: string | null; freshness: TaskFreshnessRow[] | null; now: string }) {
  return <Foot sources={[NSE, NIFTY_50_SOURCE]} tasks={PREVIEW_FEEDS.ipoStats} dataTo={dataTo} freshness={freshness} now={now} />;
}

export default async function Page() {
  const policies = await readIpoGate();
  if (!ipoShown(policies)) notFound();
  const [data, fresh] = await Promise.all([readIpoYears(), readFreshness()]);
  const freshness = fresh.ok ? fresh.tasks : null;
  const foot = (dataTo: string | null) => <YearsFoot dataTo={dataTo} freshness={freshness} now={data.readAt} />;

  return (
    <>
      <PageHeader
        crumbs={["Company research", { label: "IPOs", href: "/ipos" }, "1 to 5 years"]}
        title="1 to 5 years after listing"
        description={DESCRIPTION}
      />
      <IpoTabs current="years" />
      <div className="mt-6 flex flex-col gap-4">
        {data.ok ? (
          <IpoYears
            horizon={data.horizon}
            lead={data.lead}
            years={data.years}
            horizonFooter={foot(null)}
            leadFooter={foot(null)}
            everyFooter={foot(yearsDataTo(data.years))}
          />
        ) : (
          <>
            <ErrorPanel title="All IPOs together" id="ipo-years-together" footer={foot(null)} />
            <ErrorPanel title="Does an early lead last?" id="ipo-years-lead" footer={foot(null)} />
            <ErrorPanel title="Every IPO" id="ipo-years-every" footer={foot(null)} />
          </>
        )}
      </div>
    </>
  );
}
