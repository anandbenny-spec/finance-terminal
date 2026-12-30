// Which notices become phone messages (pure; plan.test.ts). A group is { name, notices } or, when its read failed,
// { name, notices: null }: a failed read is skipped, never taken for "nothing new".
//
// - The first time a group is read, everything in it is already old: it is marked as handled and nothing is sent.
// - With no phone switched on, new notices are marked as handled too, so switching one on doesn't release a backlog.
// - A notice dated more than SEND_WITHIN_DAYS ago isn't news on a phone (a late or restored row): handled, not sent.
// - Many at once become one message, so a results day isn't thirty buzzes.
export const SEND_WITHIN_DAYS = 14;
const DAY_MS = 86_400_000;
const COMBINE = {
  policy: { over: 3, title: (n) => `${n} policy updates`, path: "/policy" },
  results: { over: 3, title: (n) => `${n} companies reported results`, path: "/earnings" },
  problems: { over: 1, title: (n) => `${n} problems with the site`, path: "/admin/health" },
};
const cut = (text, most) => (Array.from(text).length > most ? `${Array.from(text).slice(0, most - 1).join("")}…` : text);

export const firstRead = (name) => `first-read:${name}`;

export function plan(groups, handled, devices, now = new Date()) {
  const mark = [];
  const messages = [];
  // eslint-disable-next-line no-restricted-syntax -- a lower bound a fortnight back, never shown: a few hours either way don't matter
  const oldest = new Date(now.getTime() - SEND_WITHIN_DAYS * DAY_MS).toISOString().slice(0, 10);
  for (const { name, notices } of groups) {
    if (notices === null) continue;
    const first = !handled.has(firstRead(name));
    if (first) mark.push(firstRead(name));
    const fresh = [];
    for (const n of notices) {
      if (handled.has(n.id)) continue;
      if (first || devices === 0 || n.date < oldest) mark.push(n.id);
      else fresh.push(n);
    }
    const rule = COMBINE[name];
    if (fresh.length > rule.over) {
      const sources = [...new Set(fresh.map((n) => n.source).filter(Boolean))];
      messages.push({
        ids: fresh.map((n) => n.id),
        message: { title: rule.title(fresh.length), body: withSource(fresh.map((n) => n.title).join(". "), sources.join("; ")), path: rule.path, tag: fresh[0].id },
      });
    } else {
      for (const n of fresh) {
        messages.push({ ids: [n.id], message: { title: cut(n.title, 120), body: withSource(n.detail, n.source), path: n.href, tag: n.id } });
      }
    }
  }
  return { mark, messages };
}

function withSource(text, source) {
  return source ? `${cut(text, 500)}\n${cut(source, 200)}` : cut(text, 500);
}

/** The site's own problems as notices, for the admin only. */
export function problems({ alerts, siteAnswers, failedRun }, today) {
  const out = alerts.map((a) => ({
    id: `problem:${a.id}`,
    // Not a fault: calls wait for a reading in a Claude session (py ft/jobs/tasks/equity_calls_ai.py).
    title: a.key?.startsWith("calls_waiting:") ? "Company calls waiting to be read" : a.task ? `Site problem: ${a.task}` : "Site problem",
    detail: a.message,
    href: "/admin/health",
    date: today,
    source: null,
  }));
  if (failedRun) {
    out.push({ id: `run:${failedRun.id}`, title: `Site problem: the ${failedRun.name} update failed`, detail: "The last good data stays on the site.", href: "/admin/health", date: today, source: null });
  }
  if (!siteAnswers) {
    out.push({ id: `site-down:${today}`, title: "The site isn't answering", detail: "Three tries in a row failed.", href: "/", date: today, source: null });
  }
  return out;
}
