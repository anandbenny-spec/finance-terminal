// /ipos/[slug]: one mainboard IPO. Prerendered: nothing here reads the request, and every read is cached.
// HIDDEN behind site.ipo, the same gate as /ipos. Order: the gate (404 when it is hidden or unreadable), then
// whether the slug exists (404 when it does not), then the page. A failed read is the error state, never a 404.
// Not in the menu, and never indexed. The build names one slug, orklaindia. The title names the company.
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PageHeader } from "@/components/data/PageHeader";
import { IpoDetail } from "@/components/ipo/IpoDetail";
import { ErrorPanel, Foot } from "@/components/policy/PanelFoot";
import { PREVIEW_FEEDS } from "@/lib/feeds";
import { issueDataTo } from "@/lib/ipo/detail";
import { ipoShown } from "@/lib/ipo/list";
import type { TaskFreshnessRow } from "@/lib/queries/api";
import { readIpoDetail, readIpoExists, readIpoGate, readIpoName } from "@/lib/queries/ipo";
import { readFreshness } from "@/lib/queries/shell";
import { pageTitle } from "@/lib/site";

type Props = PageProps<"/ipos/[slug]">;

const NSE = "Source: NSE";
const SEBI = "Source: SEBI";
const DESCRIPTION = "What were this issue's terms, and how has it done since it listed?";
const TASKS = PREVIEW_FEEDS.ipos;

export function generateStaticParams(): { slug: string }[] {
  return [{ slug: "orklaindia" }];
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const shown = ipoShown(await readIpoGate());
  const name = shown ? await readIpoName(slug) : null;
  return {
    title: pageTitle(`${name ?? "IPO"}`),
    description: `${DESCRIPTION} Informational only, not investment advice.`,
    robots: { index: false, follow: false },
  };
}

function IpoError({ title = "IPO", freshness, now }: { title?: string; freshness: TaskFreshnessRow[] | null; now: string }) {
  return (
    <>
      <PageHeader crumbs={["Company research", { label: "IPOs", href: "/ipos" }, title]} title={title} description={DESCRIPTION} />
      <div className="mt-6">
        <ErrorPanel title={title} id="ipo-error" footer={<Foot sources={[NSE]} tasks={TASKS} dataTo={null} freshness={freshness} now={now} />} />
      </div>
    </>
  );
}

export default async function Page({ params }: Props) {
  const { slug } = await params;
  if (!ipoShown(await readIpoGate())) notFound();
  const exists = await readIpoExists(slug);
  if (exists === false) notFound();
  const freshPromise = readFreshness();
  if (exists === null) {
    const fresh = await freshPromise;
    return <IpoError freshness={fresh.ok ? fresh.tasks : null} now={new Date().toISOString()} />;
  }
  const [data, fresh] = await Promise.all([readIpoDetail(slug), freshPromise]);
  const freshness = fresh.ok ? fresh.tasks : null;
  if (!data.ok) return <IpoError title={(await readIpoName(slug)) ?? "IPO"} freshness={freshness} now={data.readAt} />;
  const dataTo = issueDataTo(data.detail, data.subscription, data.returns, data.prices);
  return (
    <>
      <PageHeader
        crumbs={["Company research", { label: "IPOs", href: "/ipos" }, data.detail.company]}
        title={data.detail.company}
        description={DESCRIPTION}
      />
      <IpoDetail
        detail={data.detail}
        subscription={data.subscription}
        returns={data.returns}
        prices={data.prices}
        foot={{
          dataTo,
          freshness,
          now: data.readAt,
          documentSources: data.detail.prospectus_source === "SEBI" ? [NSE, SEBI] : [NSE],
        }}
      />
    </>
  );
}
