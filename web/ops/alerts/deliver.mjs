// One pass of the sender: read, plan, send, record. Every part it talks to is passed in, so deliver.test.ts runs the whole pass.
// `sendTest` sends one test message to every switched-on phone instead: nothing is read from the site or recorded.
// Returns counts only (run logs are public). A message is recorded once a phone took it, or once no phone is left to take it;
// one that failed stays unrecorded, so the next run tries again.
import { setTimeout as delay } from "node:timers/promises";
import { plan, problems } from "./plan.mjs";

export const TEST_MESSAGE = { title: "Test alert", body: "Phone alerts from the finance terminal are working.", path: "/", tag: "test" };
const SERVICES = [[".apple.com", "apple"], ["fcm.googleapis.com", "google"], ["mozilla.com", "mozilla"], ["windows.com", "windows"]];
const service = (endpoint) => SERVICES.find(([end]) => new URL(endpoint).hostname.endsWith(end))?.[1] ?? "other";

export async function sendTest({ store, send, publicKey }) {
  const { devices } = await store.read();
  const count = { phones: 0, sent: 0, failed: 0, gone: 0, services: {} };
  for (const phone of devices.filter((d) => d.publicKey === publicKey)) {
    const state = await send(TEST_MESSAGE, phone);
    count.phones += 1;
    count[state] += 1;
    count.services[service(phone.endpoint)] = (count.services[service(phone.endpoint)] ?? 0) + 1;
    await store.device(phone.id, state);
  }
  return count;
}

/** A push service that fails once is usually fine a moment later; only a send that keeps failing counts. */
export const retried = (send, waits = [5_000, 15_000], wait = (ms) => delay(ms)) => async (message, phone) => {
  let state = await send(message, phone);
  for (const ms of waits) {
    if (state !== "failed") break;
    await wait(ms);
    state = await send(message, phone);
  }
  return state;
};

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
