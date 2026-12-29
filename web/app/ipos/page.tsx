// /ipos: which mainboard IPOs are open or coming, and how has each one since 2016 done since it listed?
//
// Prerendered: nothing here reads the request, and every read is cached ('use cache'), so the page is built ahead.
// HIDDEN until Anand inserts a site.ipo row in core.field_policy with status shown or labelled (fails closed, like
// every gated field). No row, a hidden row or a failed read of the policy answers 404, and the page is never indexed.
// It is not in the menu. A tab row links IPOs, 1 to 5 years, Statistics and Pipeline. Company links go to /ipos/<slug>.
// Every figure is a field of api.ipos.
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PageHeader } from "@/components/data/PageHeader";
import { IpoList } from "@/components/ipo/IpoList";
import { IpoTabs } from "@/components/ipo/IpoTabs";
import { ErrorPanel, Foot } from "@/components/policy/PanelFoot";
import { NIFTY_50_SOURCE, NIFTY_IPO_SOURCE, listedDataTo, openDataTo, ipoShown } from "@/lib/ipo/list";
import { PREVIEW_FEEDS } from "@/lib/feeds";
import { readIpoPage } from "@/lib/queries/ipo";
import { readFreshness } from "@/lib/queries/shell";
import { pageTitle } from "@/lib/site";

export const metadata: Metadata = {
  title: pageTitle("IPOs"),
  description:
    "Which mainboard IPOs are open or coming, and how has each one since 2016 done since it listed? Informational only, not investment advice.",
  robots: { index: false, follow: false },
};

const NSE = "Source: NSE";
const DESCRIPTION = "Which mainboard IPOs are open or coming, and how has each one since 2016 done since it listed?";

export default async function Page() {
  const [data, fresh] = await Promise.all([readIpoPage(), readFreshness()]);
  if (!ipoShown(data.policies)) notFound();
  const freshness = fresh.ok ? fresh.tasks : null;
  const now = data.readAt;
  const tasks = PREVIEW_FEEDS.ipos;
  const openFooter = (
    <Foot sources={[NSE]} tasks={tasks} dataTo={data.ok ? openDataTo(data.rows) : null} freshness={freshness} now={now} />
  );
  const listedFooter = (
    <Foot sources={[NSE, NIFTY_IPO_SOURCE, NIFTY_50_SOURCE]} tasks={tasks} dataTo={data.ok ? listedDataTo(data.rows) : null} freshness={freshness} now={now} />
  );

  return (
    <>
      <PageHeader crumbs={["Company research", "IPOs"]} title="IPOs" description={DESCRIPTION} />
      <IpoTabs current="ipos" />
      <div className="mt-6 flex flex-col gap-4">
        {data.ok ? (
          <IpoList rows={data.rows} openFooter={openFooter} listedFooter={listedFooter} />
        ) : (
          <>
            <ErrorPanel title="Open and upcoming" id="ipos-open" footer={openFooter} />
            <ErrorPanel title="Listed since 2016" id="ipos-listed" footer={listedFooter} />
          </>
        )}
      </div>
    </>
  );
}
