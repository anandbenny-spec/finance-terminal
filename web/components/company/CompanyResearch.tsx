// The front page's "Company Research" section (Anand, 29 Dec 2026): four boxes under What Changed, each one answer from a
// company view, with its way in. Every figure and name is a row the database returned (lib/queries/research.ts); the
// company in a box is picked from the rows, never typed in. A box with nothing to show is left out, and with none the
// section isn't there; a box whose read failed says so. Words for outcomes and flags; green and red only for the sector
// box's market moves (CLAUDE.md §5). One column on a phone, two from md, and an odd last box takes the row.
import Link from "next/link";
import type { ReactNode } from "react";
import { CitationChip } from "@/components/ai/CitationChip";
import { KPI_PILOT_LINE } from "@/components/company/KpiChangesPanel";
import { KIND_SENTENCE, KIND_TITLE } from "@/components/company/SegmentChangesPanel";
import { Delta } from "@/components/data/Delta";
import { Panel, PanelGrid, type PanelSpan } from "@/components/data/Panel";
import { Qualifier } from "@/components/data/Qualifier";
import { Section } from "@/components/data/SectionHeading";
import { Stat } from "@/components/data/Stat";
import { ErrorPanel, Foot } from "@/components/policy/PanelFoot";
import { changeOf } from "@/lib/delta";
import { companyHref, DAMODARAN, sourceLineFor } from "@/lib/equity/company";
import { GUIDANCE_INCOMPLETE } from "@/lib/equity/guidance";
import { NOT_A_FORECAST } from "@/lib/equity/rate";
import { MIN_BOX_TARGETS, type PricedInPick } from "@/lib/equity/research";
import { FEEDS, PREVIEW_FEEDS } from "@/lib/feeds";
import { formatCount, formatDate, formatFraction, formatFractionPoints, formatPctChange } from "@/lib/format";
import { decisionLine } from "@/lib/policy/decisions";
import type { TaskFreshnessRow } from "@/lib/queries/api";
import type { Box, CompanyResearch as Research, DroppedBox, GuidanceBox, SectorBox } from "@/lib/queries/research";

type Ctx = { freshness: TaskFreshnessRow[] | null; now: string };
type Draw = (span: PanelSpan) => ReactNode;

/** The box's company and why it is the one shown. */
function Company({ name, href, why }: { name: string; href: string; why: string }) {
  return (
    <p className="text-data text-ink-2">
      <Link prefetch={false} href={href} className="text-ui font-semibold text-ink-1 underline hover:text-ink-2">
        {name}
      </Link>
      {`, ${why}.`}
    </p>
  );
}

function More({ href, children }: { href: string; children: ReactNode }) {
  return (
    <p className="mt-3 text-data">
      <Link prefetch={false} href={href} className="text-ink-1 underline hover:text-ink-2">
        {children} →
      </Link>
    </p>
  );
}

function pricedIn(pick: PricedInPick, { freshness, now }: Ctx): Draw {
  const { company, row, family } = pick;
  const lender = family === "lender";
  return function PricedInBox(span) {
    return (
      <Panel
        key="priced-in"
        title="What's priced in"
        titleId="front-priced-in"
        span={span}
        qualifier={<Qualifier>{row.label ?? "model-implied"}</Qualifier>}
        subtitle={
          lender
            ? "What return on equity does the price imply, against what was delivered?"
            : "How much revenue growth does the price imply, against what was delivered?"
        }
        footer={<Foot sources={[sourceLineFor(row.source_key), DAMODARAN]} tasks={FEEDS.screenerImplied} dataTo={row.as_of} freshness={freshness} now={now} />}
      >
        <Company name={company.name} href={companyHref(company.slug, "valuation")} why="the largest Nifty 50 company by market value with a figure" />
        <div className="mt-3 grid grid-cols-1 gap-px bg-line sm:grid-cols-3">
          <Stat className="px-0 sm:pr-3" label={lender ? "Implied ROE" : "Implied growth (a year)"} value={formatFraction(row.implied)} />
          <Stat className="px-0 sm:px-3" label={lender ? "Delivered ROE (5-FY average)" : "Delivered 5-year revenue CAGR"} value={formatFraction(row.delivered)} />
          <Stat className="px-0 sm:pl-3" label={lender ? "Gap (points)" : "Gap (points a year)"} value={formatFractionPoints(row.gap)} />
        </div>
        <More href="/screener?view=priced-in">Every company</More>
      </Panel>
    );
  };
}

function guidance(box: GuidanceBox, { freshness, now }: Ctx): Draw {
  const record = `${companyHref(box.company.slug, "calls")}#panel-guidance-record`;
  return function GuidanceRecordBox(span) {
    return (
      <Panel
        key="guidance"
        title="Guidance record"
        titleId="front-guidance"
        span={span}
        qualifier={<Qualifier>{box.outcomeLabel ? `AI-extracted, ${box.outcomeLabel}` : "AI-extracted"}</Qualifier>}
        subtitle={`When management gave measurable targets, did the company deliver them? ${GUIDANCE_INCOMPLETE}`}
        footer={<Foot sources={box.sources} tasks={PREVIEW_FEEDS.calls} dataTo={box.dataTo} freshness={freshness} now={now} />}
      >
        <Company name={box.company.name} href={record} why={`the largest Nifty 50 company by market value with at least ${MIN_BOX_TARGETS} scored targets`} />
        <p className="mt-3 text-meta text-ink-2">
          {box.scored > box.rows.length
            ? `The latest ${formatCount(box.rows.length)} of ${formatCount(box.scored)}`
            : formatCount(box.scored)}{" "}
          scored targets besides revenue growth, which is left out here: it is often guided in constant currency, which the filings don&apos;t report. A target
          repeated across calls is counted once.
        </p>
        <ul className="mt-1 flex flex-col divide-y divide-line">
          {box.rows.map((r) => (
            <li key={r.key} className="py-2">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="text-data font-semibold text-ink-1">{r.metric}</span>
                <span className="text-data text-ink-1">{r.outcome}</span>
              </div>
              <div className="text-data text-ink-2">
                {r.period}: stated {r.figure}, actual {r.actual} {r.citation && <CitationChip citation={r.citation} />}
              </div>
            </li>
          ))}
        </ul>
        <More href={record}>The full record</More>
      </Panel>
    );
  };
}

function Move({ label, row }: { label: string; row: SectorBox["highest"] }) {
  return (
    <li className="flex flex-wrap items-baseline justify-between gap-x-3 py-2">
      <span className="text-data text-ink-2">
        {label}: <span className="font-semibold text-ink-1">{row.subjectName}</span>
      </span>
      <span className="flex items-baseline gap-3 font-mono text-data">
        <Delta change={changeOf(formatPctChange(row.stat.median_excess_pct))} />
        <span className="text-ink-3">{formatCount(row.n)} decisions</span>
      </span>
    </li>
  );
}

function sectors(box: SectorBox, { freshness, now }: Ctx): Draw {
  const did = { cut: "cut", hold: "held", hike: "raised" }[box.decision];
  const line = decisionLine(box.latest);
  return function SectorsBox(span) {
    return (
      <Panel
        key="sectors"
        title="Sectors on decision days"
        titleId="front-sectors"
        span={span}
        subtitle={`Which sectors moved most against the Nifty 50 on the days the RBI ${did} the repo rate?`}
        footer={<Foot sources={box.sources} tasks={FEEDS.rateSensitivity} dataTo={null} freshness={freshness} now={now} />}
      >
        <p className="text-data text-ink-2">
          Latest RBI decision, {formatDate(box.latest.decision_date)}
          {line ? `: ${line}.` : "."}
        </p>
        <ul className="mt-2 flex flex-col divide-y divide-line">
          <Move label="Highest" row={box.highest} />
          <Move label="Lowest" row={box.lowest} />
        </ul>
        <p className="mt-2 text-meta text-ink-2">
          Each figure is a sector&apos;s median 1-day move less the Nifty 50&apos;s, excluding dividends, over every such decision since 1 January 2019. {NOT_A_FORECAST}
        </p>
        <More href="/screener/rate-decisions">Every sector</More>
      </Panel>
    );
  };
}

function dropped(box: DroppedBox, { freshness, now }: Ctx): Draw {
  const metrics = box.metrics.length > 0;
  const full = `${companyHref(box.company.slug, "financials")}#${metrics ? "panel-kpi-changes" : "panel-segment-changes"}`;
  return function DroppedBoxPanel(span) {
    return (
      <Panel
        key="dropped"
        title="What stopped being reported"
        titleId="front-dropped"
        span={span}
        qualifier={metrics ? <Qualifier>AI-extracted, pilot</Qualifier> : undefined}
        subtitle="What did a company report before and has since left out?"
        footer={<Foot sources={box.sources} tasks={box.tasks} dataTo={box.dataTo} freshness={freshness} now={now} />}
      >
        <Company name={box.company.name} href={full} why="the largest Nifty 50 company by market value with a dropped metric or segment" />
        <ul className="mt-2 flex flex-col divide-y divide-line">
          {box.metrics.map((f) => (
            <li key={f.key} className="py-2">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="text-data font-semibold text-ink-1">{f.metric}</span>
                <span className="text-data text-ink-1">{f.title}</span>
              </div>
              <div className="text-data text-ink-2">
                {f.quarter}: {f.sentence} Last reported: {f.last}.
              </div>
              <div className="text-data text-ink-2">
                {f.reason.citation ? (
                  <>
                    A reason was stated <CitationChip citation={f.reason.citation} />
                  </>
                ) : (
                  `${f.reason.text}.`
                )}
              </div>
            </li>
          ))}
          {box.segments.map((s) => (
            <li key={`segment-${s.change_no}`} className="py-2">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="text-data font-semibold text-ink-1">{(s.segments_before ?? []).join(", ")}</span>
                <span className="text-data text-ink-1">{KIND_TITLE.dropped} segment</span>
              </div>
              <div className="text-data text-ink-2">
                Quarter ended {formatDate(s.period_end)}: {KIND_SENTENCE.dropped}
              </div>
            </li>
          ))}
        </ul>
        {metrics && <p className="mt-2 text-meta text-ink-2">{KPI_PILOT_LINE}</p>}
        <More href={full}>The full detail</More>
      </Panel>
    );
  };
}

export function CompanyResearch({ research, freshness }: { research: Research; freshness: TaskFreshnessRow[] | null }) {
  const ctx: Ctx = { freshness, now: research.readAt };
  const draw = <T,>(box: Box<T>, title: string, id: string, ok: (data: T, ctx: Ctx) => Draw): Draw | null => {
    if (box.kind === "none") return null;
    if (box.kind === "error") {
      return function Failed(span) {
        return <ErrorPanel key={id} title={title} id={id} span={span} />;
      };
    }
    return ok(box.data, ctx);
  };
  const boxes = [
    draw(research.pricedIn, "What's priced in", "front-priced-in", pricedIn),
    draw(research.guidance, "Guidance record", "front-guidance", guidance),
    draw(research.sectors, "Sectors on decision days", "front-sectors", sectors),
    draw(research.dropped, "What stopped being reported", "front-dropped", dropped),
  ].filter((b): b is Draw => b !== null);
  if (boxes.length === 0) return null;
  return (
    <Section id="front-company-research" title="Company research" note="Companies picked from the data, never by hand.">
      <PanelGrid>{boxes.map((b, i) => b(boxes.length % 2 === 1 && i === boxes.length - 1 ? 12 : 6))}</PanelGrid>
    </Section>
  );
}
