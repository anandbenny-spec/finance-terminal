// /policy: the RBI and Fed overview (C3; Spec 01 §4.2, the S rows; Design 01 §5.2). Where rates stand (StatRow and
// the rates chart), the latest decisions (a PolicyCard per bank: D13) and every decision since 2019. Every figure is
// a row an `api` view returned with the browser key (lib/queries/overview.ts), formatted by lib/format.ts; every
// panel says the question it answers and carries SourceLine and Freshness; no panel is ever blank (StateNote).
// No hawk/dove UI (D9). Pass 1b adds the decision-day moves (#70), long rates (#71) and the change strip (#89).
import type { Metadata } from "next";
import { Freshness } from "@/components/data/Freshness";
import { PageHeader } from "@/components/data/PageHeader";
import { Panel, PanelGrid } from "@/components/data/Panel";
import { Section } from "@/components/data/SectionHeading";
import { ChangeStrip } from "@/components/ai/ChangeStrip";
import { ForecastAccuracyPanel } from "@/components/policy/ForecastAccuracy";
import { HistoryPanel } from "@/components/policy/HistoryPanel";
import { ErrorPanel, Foot, latestOf } from "@/components/policy/PanelFoot";
import { PolicyCard } from "@/components/policy/PolicyCard";
import { ProjectionRevisionsPanel } from "@/components/policy/ProjectionRevisions";
import { RateStats } from "@/components/policy/RateStats";
import { ReactionsPanel } from "@/components/policy/ReactionsPanel";
import { LanguageTimelinePanel } from "@/components/policy/LanguageTimeline";
import { LongRatesPanel } from "@/components/policy/LongRatesPanel";
import { RatesPanel } from "@/components/policy/RatesPanel";
import { VotesOverTimePanel } from "@/components/policy/VotesOverTime";
import { DAILY_TASKS, FEEDS, PREVIEW_FEEDS, type TaskKey } from "@/lib/feeds";
import { formatDate } from "@/lib/format";
import { buildChangeStrips, stripScale } from "@/lib/policy/changestrip";
import { historyRows } from "@/lib/policy/decisions";
import { pressReleaseLabel } from "@/lib/policy/document";
import { reactionRows, reactionSources } from "@/lib/policy/reactions";
import { POLICY_SECTIONS } from "@/lib/policy/sections";
import { languageTimelineShown } from "@/lib/policy/timeline";
import { votesOverTime, votesOverTimeShown } from "@/lib/policy/votes-over-time";
import { readForecastAccuracy } from "@/lib/queries/forecast-accuracy";
import { readPolicyOverview } from "@/lib/queries/overview";
import { POLICY_START } from "@/lib/queries/policy";
import { readProjectionRevisions } from "@/lib/queries/revisions";
import { readFreshness, readNextMeetings } from "@/lib/queries/shell";
import { readLanguageTimeline } from "@/lib/queries/timeline";
import { panelFreshness } from "@/lib/shell/freshness";
import { pageTitle } from "@/lib/site";

export const metadata: Metadata = {
  title: pageTitle("RBI and Fed policy tracker"),
  description:
    "Every FOMC and MPC decision since 2019: what each bank decided, what changed in its statement and how its members voted. Informational only, not investment advice.",
};

const RBI_SOURCE = "Source: Reserve Bank of India";

export default async function PolicyPage() {
  const [o, fresh, next, revisions, accuracy] = await Promise.all([
    readPolicyOverview(),
    readFreshness(),
    readNextMeetings(),
    readProjectionRevisions(),
    readForecastAccuracy(),
  ]);
  const now = o.readAt;
  const freshness = fresh.ok ? fresh.tasks : null;
  const policies = o.fieldPolicy.ok ? o.fieldPolicy.rows : null;
  const decisions = o.history.ok ? o.history.decisions : null;
  const fed = o.fed.ok ? o.fed : null;
  const rbi = o.rbi.ok ? o.rbi : null;
  const foot = (sources: (string | null | undefined)[], tasks: readonly TaskKey[], dataTo: string | null, checkedTasks?: readonly string[]) => (
    <Foot sources={sources} tasks={tasks} dataTo={dataTo} freshness={freshness} now={now} checkedTasks={checkedTasks} />
  );
  const fedSource = fed?.meeting?.attribution ?? "Source: Federal Reserve Board";
  const rbiSource = rbi?.meeting?.attribution ?? RBI_SOURCE;
  const allTasks = [...new Set(Object.entries(FEEDS).filter(([k]) => k.startsWith("policy")).flatMap(([, t]) => t))];
  const pageFresh = panelFreshness(freshness, allTasks, null, now, DAILY_TASKS);
  const stanceLabel = policies?.find((p) => p.field_key === "ai.stance_extraction" && p.status === "labelled")?.label ?? null;
  const rbiDoc = rbi?.document;
  const history = o.history.ok ? o.history : null;
  const strips = o.changes.ok && o.history.ok ? buildChangeStrips(o.history.decisions, o.changes.documents, o.changes.diffs) : null;
  // Hidden until Anand flips `site.language_timeline` (#509): with no row nothing is read for it.
  const timeline = languageTimelineShown(policies) ? await readLanguageTimeline() : null;

  return (
    <>
      <PageHeader
        crumbs={["Macro and policy", "RBI and Fed"]}
        title="RBI and Fed policy tracker"
        description="Every FOMC and MPC decision since 2019: what each bank decided, what changed in its statement and how its members voted."
        meta={
          <>
            <span>Sources: Federal Reserve · Reserve Bank of India · FRED</span>
            <Freshness freshness={pageFresh} />
          </>
        }
      />

      <Section {...POLICY_SECTIONS.whereRatesStand}>
        <PanelGrid>
          <Panel
            label="Where the two policy rates stand now, and the next meetings"
            variant="flush"
            footer={foot([fedSource, rbiSource], FEEDS.policyRatesStand, latestOf(fed?.meeting?.decision_date, rbi?.meeting?.decision_date), DAILY_TASKS)}
          >
            <RateStats fed={fed} rbi={rbi} decisions={decisions} policies={policies} meetings={next.ok ? next.meetings : null} />
          </Panel>
          {o.rates.ok ? (
            <RatesPanel
              fed={o.rates.fed}
              rbi={o.rates.rbi}
              decisions={decisions ?? []}
              from={POLICY_START}
              refresh={FEEDS.policyRatesChart}
              footer={foot(
                [...o.rates.series.map((s) => s.attribution), RBI_SOURCE],
                FEEDS.policyRatesChart,
                latestOf(...o.rates.fed.upper.steps.map((s) => s.obs_date), ...o.rates.rbi.map((s) => s.decision_date)),
              )}
            />
          ) : (
            <ErrorPanel title="Policy rates since 2019" id="panel-rates" refresh={FEEDS.policyRatesChart} />
          )}
          {o.longRates.ok ? (
            <LongRatesPanel
              us={o.longRates.us}
              india={o.longRates.india}
              from={POLICY_START}
              refresh={FEEDS.policyLongRates}
              footer={foot(
                o.longRates.series.map((s) => s.attribution),
                FEEDS.policyLongRates,
                latestOf(o.longRates.us.at(-1)?.obs_date, o.longRates.india.at(-1)?.obs_date),
              )}
            />
          ) : (
            <ErrorPanel title="Long rates: US vs India 10-year" id="panel-long-rates" refresh={FEEDS.policyLongRates} />
          )}
        </PanelGrid>
      </Section>

      <Section {...POLICY_SECTIONS.latestDecisions}>
        <PanelGrid>
          <PolicyCard
            bank="Fed"
            latest={fed}
            policies={policies}
            now={now}
            footer={foot([fedSource], FEEDS.policyLatestFed, fed?.meeting?.decision_date ?? null)}
          />
          <PolicyCard
            bank="RBI"
            latest={rbi}
            policies={policies}
            now={now}
            footer={foot(
              // RBI documents are named, never linked (Anand, 24 Oct 2026): the source line names the document, its date
              // and RBI's press-release number (Brief §6.2).
              [rbiDoc && rbi?.meeting
                ? [rbiSource, rbiDoc.doc_type_label, formatDate(rbi.meeting.decision_date), pressReleaseLabel(rbiDoc)]
                    .filter(Boolean).join(" · ")
                : rbiSource],
              FEEDS.policyLatestRbi,
              rbi?.meeting?.decision_date ?? null,
            )}
          />
        </PanelGrid>
      </Section>

      <Section id={POLICY_SECTIONS.statementChanges.id} title={POLICY_SECTIONS.statementChanges.title}>
        <PanelGrid>
          {o.changes.ok && o.history.ok ? (
            <ChangeStrip
              strips={strips!}
              scale={stripScale(strips!)}
              refresh={FEEDS.policyChanges}
              footer={foot(
                // The counts are of the banks' own documents; the shares are ours, derived from the counts.
                [fedSource, rbiSource],
                FEEDS.policyChanges,
                latestOf(...strips!.flatMap((s) => s.bars.map((b) => b.date))),
              )}
            />
          ) : (
            <ErrorPanel title="How much each statement changed" id="panel-change-strip" refresh={FEEDS.policyChanges} />
          )}
        </PanelGrid>
      </Section>

      {votesOverTimeShown(policies) && (
        // Hidden until Anand flips `site.votes_over_time` (#508): with no row nothing here renders or reads.
        <Section id={POLICY_SECTIONS.votesOverTime.id} title={POLICY_SECTIONS.votesOverTime.title}>
          <PanelGrid>
            {history ? (
              (["Fed", "RBI"] as const).map((bank) => {
                const data = votesOverTime(bank, history.decisions, history.votes, o.readAt);
                return (
                  <VotesOverTimePanel
                    key={bank}
                    data={data}
                    refresh={FEEDS.policyHistory}
                    footer={foot([bank === "Fed" ? fedSource : rbiSource], FEEDS.policyHistory, data.latest)}
                  />
                );
              })
            ) : (
              <ErrorPanel title="How members voted over time" id="panel-votes-over-time" refresh={FEEDS.policyHistory} />
            )}
          </PanelGrid>
        </Section>
      )}

      {timeline && (
        <Section id={POLICY_SECTIONS.languageTimeline.id} title={POLICY_SECTIONS.languageTimeline.title}>
          <PanelGrid>
            {(
              [
                { read: timeline.rbi, bank: "RBI", source: `${rbiSource} · MPC resolutions` },
                { read: timeline.fed, bank: "Fed", source: `${fedSource} · FOMC statements` },
              ] as const
            ).map(({ read, bank, source }) =>
              read.ok ? (
                <LanguageTimelinePanel
                  key={bank}
                  data={read.timeline}
                  refresh={FEEDS.policyChanges}
                  footer={foot([source], FEEDS.policyChanges, read.timeline.latest)}
                />
              ) : (
                <ErrorPanel
                  key={bank}
                  title={`${bank}: how the wording moved`}
                  id={`panel-language-timeline-${bank === "RBI" ? "rbi" : "fed"}`}
                  span={12}
                  market={bank === "RBI" ? "IN" : "US"}
                  refresh={FEEDS.policyChanges}
                />
              ),
            )}
          </PanelGrid>
        </Section>
      )}

      <Section {...POLICY_SECTIONS.projectionRevisions}>
        <PanelGrid>
          {revisions.ok ? (
            <ProjectionRevisionsPanel
              measures={revisions.measures}
              refresh={FEEDS.policyProjections}
              footer={foot([`${rbiSource} · MPC resolutions`], FEEDS.policyProjections, revisions.latest)}
            />
          ) : (
            <ErrorPanel
              title="RBI projections, meeting by meeting"
              id="panel-projection-revisions"
              market="IN"
              refresh={FEEDS.policyProjections}
            />
          )}
        </PanelGrid>
      </Section>

      <Section id={POLICY_SECTIONS.forecastAccuracy.id} title={POLICY_SECTIONS.forecastAccuracy.title}>
        <PanelGrid>
          {accuracy.ok ? (
            <ForecastAccuracyPanel
              measures={accuracy.measures}
              refresh={PREVIEW_FEEDS.policyAccuracy}
              // With nothing loaded there's nothing to date, and no run yet to call late.
              footer={
                accuracy.measures.length > 0
                  ? foot([accuracy.attribution, `${rbiSource} · MPC resolutions`], [...FEEDS.policyProjections, ...PREVIEW_FEEDS.policyAccuracy], accuracy.latest)
                  : foot([`${rbiSource} · MPC resolutions`], [], null)
              }
            />
          ) : (
            <ErrorPanel
              title="RBI projections against first figures"
              id="panel-forecast-accuracy"
              market="IN"
              refresh={PREVIEW_FEEDS.policyAccuracy}
            />
          )}
        </PanelGrid>
      </Section>

      <Section {...POLICY_SECTIONS.history}>
        <PanelGrid>
          {o.history.ok ? (
            <HistoryPanel
              rows={historyRows(o.history.decisions, o.history.votes, o.readAt)}
              stanceLabel={stanceLabel}
              footer={foot([fedSource, rbiSource], FEEDS.policyHistory, latestOf(...o.history.decisions.map((d) => d.decision_date)))}
              refresh={FEEDS.policyHistory}
            />
          ) : (
            <ErrorPanel title="Every decision since 2019" id="panel-history" refresh={FEEDS.policyHistory} />
          )}
          {o.history.ok && o.reactions.ok ? (
            <ReactionsPanel
              rows={reactionRows(historyRows(o.history.decisions, o.history.votes, o.readAt), o.reactions.rows, o.reactions.series)}
              footer={foot(
                reactionSources(o.reactions.series),
                FEEDS.policyReactions,
                latestOf(...o.reactions.rows.map((r) => r.post_obs_date)),
              )}
              refresh={FEEDS.policyReactions}
            />
          ) : (
            <ErrorPanel title="Decision-day moves" id="panel-reactions" refresh={FEEDS.policyReactions} />
          )}
        </PanelGrid>
      </Section>
    </>
  );
}
