// One pass of the sender: read, plan, send, record. Every part it talks to is passed in, so deliver.test.ts runs the whole pass.
// Returns counts only (run logs are public). A message is recorded once a phone took it, or once no phone is left to take it;
// one that failed stays unrecorded, so the next run tries again.
import { plan, problems } from "./plan.mjs";

export async function deliver({ store, readGroups, siteAnswers, send, publicKey, failedRun, now = new Date() }) {
  await store.publishKey(publicKey);
  const { handled, devices, alerts } = await store.read();
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(now);
  const groups = [
    ...(await readGroups(now)),
    { name: "problems", notices: problems({ alerts, siteAnswers: await siteAnswers(), failedRun }, today) },
  ];
  // A phone switched on for an earlier signing key can't be reached with this one; the admin page shows it as off.
  let phones = devices.filter((d) => d.publicKey === publicKey);
  const { mark, messages } = plan(groups, new Set(handled), phones.length, now);
  await store.handled(mark, false);
  const count = { unreadGroups: groups.filter((g) => g.notices === null).length, phones: phones.length, skipped: mark.length, sent: 0, failed: 0 };
  for (const { ids, message } of messages) {
    let took = false;
    let failed = false;
    for (const phone of [...phones]) {
      const state = await send(message, phone);
      if (state === "failed") {
        failed = true;
        continue;
      }
      if (state === "gone") phones = phones.filter((p) => p !== phone);
      if (state === "sent") took = true;
      await store.device(phone.id, state);
    }
    if (took || !failed) await store.handled(ids, took);
    count[took ? "sent" : failed ? "failed" : "skipped"] += 1;
  }
  return count;
}
