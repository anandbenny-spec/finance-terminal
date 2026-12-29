// web/lib/admin/phone-alerts.ts: switches phone alerts on or off for the device in the admin's hand (Brief §8, ideas row 1;
// Anand, 30 Dec 2026: his phone only). The browser makes the address, /api/admin/phone-alerts stores it (migration 0062) and the
// `alerts` workflow sends to it. Browser only.
import { adminFetch, type AdminDeps } from "@/lib/admin/api";

export type PhoneAlerts =
  | { kind: "on" | "off"; publicKey: string }
  | { kind: "unsupported" | "blocked" | "not-ready" | "error" };

type Stored = { public_key: string | null; devices: string[] };

/** What the switch needs from the browser; the tests pass their own. */
export type Browser = {
  supported: () => boolean;
  permission: () => NotificationPermission;
  ask: () => Promise<NotificationPermission>;
  /** The worker's registration, or null; `register` adds it when it's missing. */
  registration: (register: boolean) => Promise<Pick<ServiceWorkerRegistration, "pushManager"> | null>;
};

const browser: Browser = {
  supported: () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window,
  permission: () => Notification.permission,
  ask: () => Notification.requestPermission(),
  registration: async (register) => {
    if (register) {
      await navigator.serviceWorker.register("/sw.js", { scope: "/", updateViaCache: "none" });
      return navigator.serviceWorker.ready;
    }
    return (await navigator.serviceWorker.getRegistration("/")) ?? null;
  },
};

const PATH = "/api/admin/phone-alerts";

export async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function readPhoneAlerts(deps?: AdminDeps, b: Browser = browser): Promise<PhoneAlerts> {
  if (!b.supported()) return { kind: "unsupported" };
  const r = await adminFetch<Stored>(PATH, {}, deps);
  if (!r.ok) return { kind: "error" };
  if (!r.body.public_key) return { kind: "not-ready" };
  if (b.permission() === "denied") return { kind: "blocked" };
  try {
    const subscription = await (await b.registration(false))?.pushManager.getSubscription();
    const on = subscription ? r.body.devices.includes(await sha256Hex(subscription.endpoint)) : false;
    return { kind: on ? "on" : "off", publicKey: r.body.public_key };
  } catch {
    return { kind: "error" };
  }
}

export async function switchOn(publicKey: string, deps?: AdminDeps, b: Browser = browser): Promise<PhoneAlerts> {
  try {
    // First, while the tap still counts: iPhones refuse the question after any other wait.
    const answer = await b.ask();
    if (answer !== "granted") return answer === "denied" ? { kind: "blocked" } : { kind: "off", publicKey };
    const push = (await b.registration(true))!.pushManager;
    // An address made for an earlier signing key can't be reused, and a browser refuses a second one beside it.
    await (await push.getSubscription())?.unsubscribe();
    const made = (await push.subscribe({ userVisibleOnly: true, applicationServerKey: publicKey })).toJSON();
    const r = await adminFetch<Stored>(PATH, { method: "POST", json: { on: true, endpoint: made.endpoint, p256dh: made.keys?.p256dh, auth: made.keys?.auth } }, deps);
    return r.ok ? { kind: "on", publicKey } : { kind: "error" };
  } catch {
    return { kind: "error" };
  }
}

export async function switchOff(publicKey: string, deps?: AdminDeps, b: Browser = browser): Promise<PhoneAlerts> {
  try {
    const subscription = await (await b.registration(false))?.pushManager.getSubscription();
    if (subscription) {
      const r = await adminFetch<Stored>(PATH, { method: "POST", json: { on: false, endpoint: subscription.endpoint } }, deps);
      if (!r.ok) return { kind: "error" };
      await subscription.unsubscribe();
    }
    return { kind: "off", publicKey };
  } catch {
    return { kind: "error" };
  }
}
