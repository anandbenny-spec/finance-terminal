// The whole pass, with a stand-in database and push service: what is recorded decides what the next run sends.
import { describe, expect, it, vi } from "vitest";
import { deliver, retried, sendTest, TEST_MESSAGE } from "./deliver.mjs";
import { firstRead } from "./plan.mjs";

const NOW = new Date("2026-12-30T06:00:00Z");
const NOTICE = { id: "a", title: "Fed: rate held", detail: "Decided 29 Dec 2026.", href: "/policy", date: "2026-12-29", source: "Source: Federal Reserve" };
const phone = (id: number, publicKey = "KEY") => ({ id, endpoint: `https://fcm.googleapis.com/${id}`, p256dh: "p", auth: "a", publicKey });

function setup({ devices = [phone(1)], answer = ((): string => "sent") as (id: number) => string, handled = [firstRead("policy"), firstRead("problems")] as string[], notices = [NOTICE] as (typeof NOTICE)[] | null } = {}) {
  const recorded: [string[], boolean][] = [];
  const store = {
    publishKey: vi.fn(),
    read: async () => ({ handled, devices, alerts: [] }),
    handled: async (ids: string[], sent: boolean) => void (ids.length && recorded.push([ids, sent])),
    device: vi.fn(),
  };
  const send = vi.fn(async (_m: unknown, p: { id: number }) => answer(p.id));
  const run = () => deliver({ store, readGroups: async () => [{ name: "policy", notices }], siteAnswers: async () => true, send, publicKey: "KEY", failedRun: null, now: NOW });
  return { store, send, recorded, run };
}

describe("deliver", () => {
  it("publishes its key, sends a new notice and records it as sent", async () => {
    const t = setup();
    expect(await t.run()).toEqual({ unreadGroups: 0, phones: 1, skipped: 0, sent: 1, failed: 0 });
    expect(t.store.publishKey).toHaveBeenCalledWith("KEY");
    expect(t.recorded).toEqual([[["a"], true]]);
    expect(t.store.device).toHaveBeenCalledWith(1, "sent");
  });

  it("leaves a failed message unrecorded, so the next run tries it again", async () => {
    const t = setup({ answer: () => "failed" });
    expect((await t.run()).failed).toBe(1);
    expect(t.recorded).toEqual([]);
  });

  it("records it once any phone took it", async () => {
    const t = setup({ devices: [phone(1), phone(2)], answer: (id) => (id === 1 ? "failed" : "sent") });
    expect((await t.run()).sent).toBe(1);
    expect(t.recorded).toEqual([[["a"], true]]);
  });

  it("switches off a phone that no longer takes messages", async () => {
    const t = setup({ answer: () => "gone" });
    expect(await t.run()).toMatchObject({ sent: 0, failed: 0 });
    expect(t.store.device).toHaveBeenCalledWith(1, "gone");
    expect(t.recorded).toEqual([[["a"], false]]);
  });

  it("sends nothing to a phone switched on for another key", async () => {
    const t = setup({ devices: [phone(1, "OLD")] });
    expect((await t.run()).phones).toBe(0);
    expect(t.send).not.toHaveBeenCalled();
    expect(t.recorded).toEqual([[["a"], false]]);
  });

  it("reports a group it couldn't read", async () => {
    expect((await setup({ notices: null }).run()).unreadGroups).toBe(1);
  });
});

describe("sendTest", () => {
  it("sends the test message to each phone switched on for this key, records no notice and counts by push service", async () => {
    const t = setup({ devices: [phone(1), { ...phone(2), endpoint: "https://web.push.apple.com/x" }, phone(3, "OLD")] });
    expect(await sendTest({ store: t.store, send: t.send, publicKey: "KEY" })).toEqual({ phones: 2, sent: 2, failed: 0, gone: 0, services: { google: 1, apple: 1 } });
    expect(t.send.mock.calls.map(([message]) => message)).toEqual([TEST_MESSAGE, TEST_MESSAGE]);
    expect(t.recorded).toEqual([]);
  });
});

describe("retried", () => {
  const run = async (states: string[]) => {
    const send = vi.fn(async () => states.shift()!);
    const state = await retried(send, [1, 1], async () => {})("m", "p");
    return [state, send.mock.calls.length];
  };
  it("tries a failed send again, and no other answer", async () => {
    expect(await run(["failed", "sent"])).toEqual(["sent", 2]);
    expect(await run(["failed", "failed", "failed"])).toEqual(["failed", 3]);
    expect(await run(["gone"])).toEqual(["gone", 1]);
  });
});
