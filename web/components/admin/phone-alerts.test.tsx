// The admin's switch: every state says something, and switching on stores exactly what the browser made.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { PhoneAlertsSwitch } from "@/components/admin/PhoneAlerts";
import type { AdminDeps } from "@/lib/admin/api";
import { readPhoneAlerts, sha256Hex, switchOff, switchOn, type Browser, type PhoneAlerts } from "@/lib/admin/phone-alerts";

const ENDPOINT = "https://web.push.apple.com/abc";
const html = (state: PhoneAlerts | null) => renderToStaticMarkup(<PhoneAlertsSwitch state={state} busy={false} onSwitch={() => {}} />);

function server(body: unknown, status = 200) {
  const fetch = vi.fn<typeof globalThis.fetch>(async () => new Response(JSON.stringify(body), { status }));
  const deps: AdminDeps = { token: async () => "t", fetch };
  return { fetch, deps };
}

function device({ permission = "granted" as NotificationPermission, existing = false } = {}): Browser & { unsubscribed: () => boolean } {
  let gone = false;
  const subscription = {
    endpoint: ENDPOINT,
    unsubscribe: async () => (gone = true),
    toJSON: () => ({ endpoint: ENDPOINT, keys: { p256dh: "P", auth: "A" } }),
  };
  const pushManager = { getSubscription: async () => (existing ? subscription : null), subscribe: async () => subscription };
  return {
    supported: () => true,
    permission: () => permission,
    ask: async () => permission,
    registration: async () => ({ pushManager }) as unknown as ServiceWorkerRegistration,
    unsubscribed: () => gone,
  };
}

describe("readPhoneAlerts", () => {
  it("is on only when this device's address is stored", async () => {
    const stored = await sha256Hex(ENDPOINT);
    expect(await readPhoneAlerts(server({ public_key: "K", devices: [stored] }).deps, device({ existing: true }))).toEqual({ kind: "on", publicKey: "K" });
    expect(await readPhoneAlerts(server({ public_key: "K", devices: ["other"] }).deps, device({ existing: true }))).toEqual({ kind: "off", publicKey: "K" });
  });

  it("says why it can't be switched on", async () => {
    const ok = server({ public_key: "K", devices: [] }).deps;
    expect(await readPhoneAlerts(ok, { ...device(), supported: () => false })).toEqual({ kind: "unsupported" });
    expect(await readPhoneAlerts(ok, device({ permission: "denied" }))).toEqual({ kind: "blocked" });
    expect(await readPhoneAlerts(server({ public_key: null, devices: [] }).deps, device())).toEqual({ kind: "not-ready" });
    expect(await readPhoneAlerts(server({}, 503).deps, device())).toEqual({ kind: "error" });
  });
});

describe("switching", () => {
  it("stores the address and keys the browser made", async () => {
    const s = server({ public_key: "K", devices: [] });
    expect(await switchOn("K", s.deps, device())).toEqual({ kind: "on", publicKey: "K" });
    expect(JSON.parse(String(s.fetch.mock.calls[0][1]?.body))).toEqual({ on: true, endpoint: ENDPOINT, p256dh: "P", auth: "A" });
  });

  it("stores nothing when permission isn't given", async () => {
    const s = server({});
    expect(await switchOn("K", s.deps, device({ permission: "denied" }))).toEqual({ kind: "blocked" });
    expect(s.fetch).not.toHaveBeenCalled();
  });

  it("switches off on the server before forgetting the address, and keeps it if that fails", async () => {
    const ok = device({ existing: true });
    expect(await switchOff("K", server({}).deps, ok)).toEqual({ kind: "off", publicKey: "K" });
    expect(ok.unsubscribed()).toBe(true);
    const failed = device({ existing: true });
    expect(await switchOff("K", server({}, 503).deps, failed)).toEqual({ kind: "error" });
    expect(failed.unsubscribed()).toBe(false);
  });
});

describe("the switch", () => {
  it.each(["unsupported", "blocked", "not-ready", "error"] as const)("is never blank: %s", (kind) => {
    expect(html({ kind }).length).toBeGreaterThan(40);
    expect(html({ kind })).not.toContain("<button");
  });

  it("offers on and off, and says it is checking", () => {
    expect(html({ kind: "off", publicKey: "K" })).toContain("Switch on for this device");
    expect(html({ kind: "on", publicKey: "K" })).toContain("Switch off");
    expect(html(null)).toContain("Checking this phone");
  });
});
