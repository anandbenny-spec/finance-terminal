// web/lib/notices.ts: the notifications in the top bar's bell (Brief §8, ideas row 1; Anand, 30 Dec 2026). Pure: rows the
// site already publishes in, notices out; the reads live in lib/queries/notices.ts.
//
// - Three kinds: a bank's rate decision, its minutes, and a company's quarterly results. No AI text and no stance (a notice
//   has no room for a citation), and nothing a page doesn't already show: every notice links to the page with the detail.
// - A decision without a decision line (its rate or change isn't stored) is left out: absent, not guessed (CLAUDE.md §1).
// - A company has one notice, for its latest quarter. An older quarter filed again is not news: results are due 45 days after
//   a quarter ends (60 after the last one), so a filing more than RESULTS_WITHIN_DAYS after it is a later copy (dev holds
//   one: Coal India's March 2026 quarter, filed on 12 Oct 2026).
// - "New" is kept by notice id, not by time: results load weekly, so one filed on Tuesday can arrive after a visit on
//   Thursday, and a "last visited" time would hide it. The ids stay in the visitor's own browser.
import { companyHref } from "@/lib/equity/company";
import { dateInZone, filingDay, formatDate, formatFractionChange, type EventZone } from "@/lib/format";
import { decisionLine, meetingTabHref } from "@/lib/policy/decisions";
import type { CompanyFinancialRow, CompanyMetricRow, DocumentRow, PolicyMeetingRow } from "@/lib/queries/api";
import type { Bank } from "@/lib/queries/policy";

export type Notice = { id: string; title: string; detail: string; href: string; date: string; source: string | null };

/** The most notices each group holds: four of policy, so company results are a short scroll away, and over half the companies. */
export const POLICY_NOTICES = 4;
export const RESULTS_NOTICES = 30;
export const RESULTS_WITHIN_DAYS = 75;

export const MINUTES_TYPES: Record<string, Bank> = { fomc_minutes: "Fed", mpc_minutes: "RBI" };
const ZONE: Record<Bank, EventZone> = { Fed: "America/New_York", RBI: "Asia/Kolkata" };

export type NoticeMeeting = PolicyMeetingRow;
export type NoticeDocument = Pick<DocumentRow, "doc_type" | "event_slug" | "title" | "attribution" | "published_at">;
export type NoticeFiling = Pick<CompanyFinancialRow, "slug" | "basis" | "period_end" | "filed_at" | "attribution">;
export type NoticeMetric = Pick<CompanyMetricRow, "slug" | "name" | "metric_key" | "basis" | "period_end" | "value" | "state">;

const newest = (a: Notice, b: Notice) => (a.date === b.date ? a.id.localeCompare(b.id) : a.date < b.date ? 1 : -1);

export function policyNotices(meetings: readonly NoticeMeeting[], documents: readonly NoticeDocument[]): Notice[] {
  const out: Notice[] = [];
  for (const m of meetings) {
    const line = decisionLine(m);
    if (line === null) continue;
    out.push({
      id: `decision:${m.slug}`,
      title: `${m.bank}: ${line}`,
      detail: `Decided ${formatDate(m.decision_date)}.`,
      href: meetingTabHref(m.bank as Bank, m.decision_date, "changes"),
      date: m.decision_date,
      source: m.attribution,
    });
  }
  const bySlug = new Map(meetings.map((m) => [m.slug, m]));
  for (const d of documents) {
    const bank = MINUTES_TYPES[d.doc_type];
    const m = d.event_slug ? bySlug.get(d.event_slug) : undefined;
    const id = `minutes:${d.event_slug}`;
    // A corrected text is a new version of the same minutes, so the same notice.
    if (!bank || !m || !d.published_at || out.some((n) => n.id === id)) continue;
    const day = dateInZone(d.published_at, ZONE[bank]);
    out.push({
      id,
      title: `${bank}: minutes published`,
      // The stored title names the document, its meeting's date and, for the RBI, the press-release number.
      detail: `${d.title}. Published ${formatDate(day)}.`,
      href: meetingTabHref(bank, m.decision_date, "minutes"),
      date: day,
      source: d.attribution,
    });
  }
  return out.sort(newest).slice(0, POLICY_NOTICES);
}

/** "revenue +10.7%", or null when the figure is held back or doesn't apply. */
function growth(word: string, m: NoticeMetric | undefined): string | null {
  if (!m || m.state !== "value" || m.value === null) return null;
  // Growth is stored only when the figure a year earlier was positive, so a fall of more than all of it is a loss.
  if (Number(m.value) < -1) return `${word} turned to a loss`;
  return `${word} ${formatFractionChange(m.value)}`;
}

export function resultsNotices(filings: readonly NoticeFiling[], metrics: readonly NoticeMetric[]): Notice[] {
  const latest = new Map<string, NoticeFiling>();
  for (const f of filings) {
    if (!f.filed_at || Date.parse(f.filed_at) - Date.parse(f.period_end) > RESULTS_WITHIN_DAYS * 86_400_000) continue;
    const held = latest.get(f.slug);
    const better = !held || f.period_end > held.period_end || (f.period_end === held.period_end && f.basis === "consolidated" && held.basis !== "consolidated");
    if (better) latest.set(f.slug, f);
  }
  const out: Notice[] = [];
  for (const f of latest.values()) {
    const own = metrics.filter((m) => m.slug === f.slug && m.basis === f.basis && m.period_end === f.period_end);
    const day = filingDay(f.filed_at, "IN");
    if (own.length === 0 || !day) continue; // no name or no filing day yet: the next load brings them
    const moves = [
      growth("revenue", own.find((m) => m.metric_key === "revenue_yoy")),
      growth("profit", own.find((m) => m.metric_key === "pat_owners_yoy")),
    ].filter((x): x is string => x !== null);
    const change = moves.join(", ");
    out.push({
      id: `results:${f.slug}:${f.period_end}`,
      title: `${own[0].name}: results for the quarter to ${formatDate(f.period_end)}`,
      detail: [
        change ? `${change[0].toUpperCase()}${change.slice(1)} compared with a year earlier${f.basis === "standalone" ? " (standalone)" : ""}.` : "",
        `Filed ${formatDate(day)}.`,
      ].filter(Boolean).join(" "),
      href: companyHref(f.slug, "financials", f.basis === "standalone" ? "standalone" : undefined),
      date: day,
      source: f.attribution,
    });
  }
  return out.sort(newest).slice(0, RESULTS_NOTICES);
}

// ------------------------------------------------------------------ What this browser has seen

export const SEEN_KEY = "ft.notices.seen";
export type SeenStore = Pick<Storage, "getItem" | "setItem">;

/** The ids already seen, or null when nothing is stored (a first visit) or the browser refuses storage. */
export function readSeen(store: SeenStore | null): string[] | null {
  try {
    const value: unknown = JSON.parse(store?.getItem(SEEN_KEY) ?? "null");
    return Array.isArray(value) ? value.filter((x): x is string => typeof x === "string") : null;
  } catch {
    return null;
  }
}

/** Remembers the current ids as seen. Only current ones are kept, so the list can't grow. */
export function writeSeen(store: SeenStore | null, ids: readonly string[]): void {
  try {
    store?.setItem(SEEN_KEY, JSON.stringify(ids));
  } catch {
    // blocked or full storage: the bell still lists everything, without a count
  }
}

/** The notices not seen yet. On a first visit nothing is new: the count means "since you last looked". */
export function unseen(ids: readonly string[], seen: readonly string[] | null): string[] {
  return seen === null ? [] : ids.filter((id) => !seen.includes(id));
}
