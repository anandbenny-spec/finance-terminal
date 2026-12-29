// The top bar's notifications: reads them (lib/queries/notices.ts) and the freshness the status bar shows, and hands both to
// the bell. The fallback holds the bell's place, so the bar doesn't shift.
import { Suspense } from "react";
import { NoticesBell } from "@/components/shell/NoticesBell";
import { liveTasks } from "@/lib/feeds";
import { readNotices } from "@/lib/queries/notices";
import { readFreshness } from "@/lib/queries/shell";
import { summarise } from "@/lib/shell/freshness";

async function LoadedBell() {
  const [notices, freshness] = await Promise.all([readNotices(), readFreshness()]);
  const summary = freshness.ok ? summarise(freshness.tasks, liveTasks(), freshness.readAt) : null;
  return <NoticesBell notices={notices} delay={summary?.state === "behind" ? summary.text : null} />;
}

export function NoticesSlot() {
  return (
    <Suspense fallback={<span aria-hidden className="size-8 shrink-0 max-sm:-mr-2" />}>
      <LoadedBell />
    </Suspense>
  );
}
