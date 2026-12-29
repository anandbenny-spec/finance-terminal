"use client";

// The bell in the top bar (Anand, 30 Dec 2026): a 32 px icon button like the theme switch, with a count of what arrived
// since this browser last opened it, and a popover listing rate decisions, minutes and company results. When some of the
// site's data is late, a line at the top says so (the status bar's own words). What has been seen is kept in this browser
// only (lib/notices.ts). Opening the bell marks everything seen; the "New" words stay until it closes.
import { Bell } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, useSyncExternalStore } from "react";
import { SourceLine } from "@/components/data/SourceLine";
import { StateNote } from "@/components/data/StateNote";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { readSeen, SEEN_KEY, unseen, writeSeen, type SeenStore } from "@/lib/notices";
import type { NoticeGroup, Notices } from "@/lib/queries/notices";
import { titleCase } from "@/lib/title-case";

const SEEN_EVENT = "ft-notices-seen";

function storage(): SeenStore | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(SEEN_EVENT, onChange);
  window.addEventListener("storage", onChange); // another tab opened its bell
  return () => {
    window.removeEventListener(SEEN_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** The stored text itself, so the snapshot is stable between reads. */
function snapshot(): string | null {
  try {
    return storage()?.getItem(SEEN_KEY) ?? null;
  } catch {
    return null;
  }
}

function Group({ title, group, empty, fresh, onFollow }: { title: string; group: NoticeGroup; empty: string; fresh: readonly string[]; onFollow: () => void }) {
  return (
    <section aria-label={title} className="border-t border-line pt-2">
      <h2 className="text-ui font-semibold text-ink-1">{titleCase(title)}</h2>
      {!group.ok ? (
        <StateNote kind="error">Couldn&apos;t load these.</StateNote>
      ) : group.notices.length === 0 ? (
        <StateNote kind="empty">{empty}</StateNote>
      ) : (
        <>
          <ul className="divide-y divide-line">
            {group.notices.map((n) => (
              <li key={n.id} className="py-2">
                <Link prefetch={false} href={n.href} onClick={onFollow} className="block text-ink-1 underline">
                  {n.title}
                </Link>
                <p className="text-meta text-ink-2">
                  {fresh.includes(n.id) && <span className="font-semibold text-ink-1">New · </span>}
                  {n.detail}
                </p>
              </li>
            ))}
          </ul>
          <p className="text-meta text-ink-3">
            <SourceLine lines={group.notices.map((n) => n.source)} />
          </p>
        </>
      )}
    </section>
  );
}

/** The popover's contents (kept apart so it can be rendered in tests). */
export function NoticesList({ notices, delay, fresh, onFollow }: { notices: Notices; delay: string | null; fresh: readonly string[]; onFollow: () => void }) {
  return (
    <div className="space-y-3">
      {delay && <StateNote kind="delayed">{`Some data is late: ${delay}. The last good figures stay.`}</StateNote>}
      <Group title="Fed and RBI" group={notices.policy} empty="No decisions in the past year." fresh={fresh} onFollow={onFollow} />
      <Group title="Company Results" group={notices.results} empty="No results filed in the past 100 days." fresh={fresh} onFollow={onFollow} />
    </div>
  );
}

export function NoticesBell({ notices, delay }: { notices: Notices; delay: string | null }) {
  const [open, setOpen] = useState(false);
  const [fresh, setFresh] = useState<string[]>([]);
  const stored = useSyncExternalStore(subscribe, snapshot, () => null);
  const ids = [notices.policy, notices.results].flatMap((g) => (g.ok ? g.notices.map((n) => n.id) : []));
  // A group that failed to load keeps what was seen of it: its notices must not all come back as new.
  const complete = notices.policy.ok && notices.results.ok;
  const count = unseen(ids, stored === null ? null : readSeen({ getItem: () => stored, setItem: () => {} })).length;

  const markSeen = () => {
    const kept = complete ? [] : (readSeen(storage()) ?? []);
    writeSeen(storage(), [...new Set([...kept, ...ids])]);
    window.dispatchEvent(new Event(SEEN_EVENT));
  };

  // A first visit starts the count from here; a partial load would make the rest look new next time, so it waits.
  useEffect(() => {
    if (complete && readSeen(storage()) === null) {
      writeSeen(storage(), ids);
      window.dispatchEvent(new Event(SEEN_EVENT));
    }
  });

  const onOpenChange = (next: boolean) => {
    if (next) {
      setFresh(unseen(ids, readSeen(storage())));
      markSeen();
    }
    setOpen(next);
  };

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={count > 0 ? `Notifications, ${count} new` : "Notifications"}
          className="relative grid size-8 shrink-0 max-sm:-mr-2 place-items-center rounded-md text-ink-1 hover:bg-raised"
        >
          <Bell aria-hidden className="size-4" />
          {count > 0 && (
            <span aria-hidden data-notices-count className="absolute top-0 right-0 min-w-4 rounded-full bg-highlight px-1 text-center font-mono text-meta leading-4 text-highlight-ink">
              {count > 9 ? "9+" : count}
            </span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" aria-label="Notifications" className="max-h-96 overflow-y-auto">
        <NoticesList notices={notices} delay={delay} fresh={fresh} onFollow={() => setOpen(false)} />
      </PopoverContent>
    </Popover>
  );
}
