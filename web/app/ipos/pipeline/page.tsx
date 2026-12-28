// /ipos/pipeline: draft offer documents at SEBI. A returned row is one table for each section of api.ipo_pipeline.
// No row at all is one panel.
//
// Prerendered: nothing here reads the request, and every read is cached. HIDDEN behind site.ipo, the same gate
// as /ipos. A failed read is the error state, never a 404. Not in the menu, and never indexed. This fixed route
// is chosen ahead of /ipos/[slug], so a slug named pipeline cannot take its place. The document link leaves the
// site. The document's text is not copied onto the page.
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PageHeader } from "@/components/data/PageHeader";
import { IpoPipeline } from "@/components/ipo/IpoPipeline";
import { IpoTabs } from "@/components/ipo/IpoTabs";
import { ErrorPanel, Foot } from "@/components/policy/PanelFoot";
import { PREVIEW_FEEDS } from "@/lib/feeds";
import { ipoShown } from "@/lib/ipo/list";
import { PIPELINE_SECTIONS, pipelineAsOn, pipelinePdf, pipelineSource, pipelineSubtitle } from "@/lib/ipo/pipeline";
import type { TaskFreshnessRow } from "@/lib/queries/api";
import { readIpoGate, readIpoPipeline } from "@/lib/queries/ipo";
import { readFreshness } from "@/lib/queries/shell";
import { pageTitle } from "@/lib/site";

export const metadata: Metadata = {
  title: pageTitle("Pipeline"),
  description: "Draft offer documents at SEBI. Informational only, not investment advice.",
  robots: { index: false, follow: false },
};

function PipelineFoot({ asOn, freshness, now }: { asOn: string | null; freshness: TaskFreshnessRow[] | null; now: string }) {
  return <Foot sources={[pipelineSource(asOn)]} tasks={PREVIEW_FEEDS.ipoPipeline} dataTo={asOn} freshness={freshness} now={now} />;
}

export default async function Page() {
  const policies = await readIpoGate();
  if (!ipoShown(policies)) notFound();
  const [data, fresh] = await Promise.all([readIpoPipeline(), readFreshness()]);
  const freshness = fresh.ok ? fresh.tasks : null;
  const asOn = data.ok ? pipelineAsOn(data.rows) : null;
  const pdf = data.ok ? pipelinePdf(data.rows) : null;

  return (
    <>
      <PageHeader
        crumbs={["Company research", { label: "IPOs", href: "/ipos" }, "Pipeline"]}
        title="Pipeline"
        description={pipelineSubtitle(asOn)}
        meta={
          pdf ? (
            <a href={pdf} target="_blank" rel="noreferrer" className="inline-flex min-h-6 min-w-6 items-center text-ink-1 underline hover:text-ink-2">
              SEBI&apos;s document
            </a>
          ) : undefined
        }
      />
      <IpoTabs current="pipeline" />
      <div className="mt-6 flex flex-col gap-4">
        {data.ok ? (
          <IpoPipeline
            rows={data.rows}
            footers={PIPELINE_SECTIONS.map((section) => (
              <PipelineFoot key={section.id} asOn={asOn} freshness={freshness} now={data.readAt} />
            ))}
          />
        ) : (
          <ErrorPanel title="Pipeline" id="ipo-pipeline-error" footer={<PipelineFoot asOn={asOn} freshness={freshness} now={data.readAt} />} />
        )}
      </div>
    </>
  );
}
