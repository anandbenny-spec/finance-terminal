"use client";

// The admin's switch for alerts on the phone they are holding (lib/admin/phone-alerts.ts). On /admin only, after login: visitors
// have no such switch, and the API refuses anyone else. Each state says what to do next.
import { useEffect, useState } from "react";
import { StateNote } from "@/components/data/StateNote";
import { readPhoneAlerts, switchOff, switchOn, type PhoneAlerts as State } from "@/lib/admin/phone-alerts";

const NOTE: Record<Exclude<State["kind"], "on" | "off">, { kind: "unavailable" | "error"; text: string }> = {
  unsupported: { kind: "unavailable", text: "This browser can't show alerts. On an iPhone, add the site to the Home Screen and open it from there." },
  blocked: { kind: "unavailable", text: "Notifications are blocked for this site. Allow them in the browser's settings, then open this page again." },
  "not-ready": { kind: "unavailable", text: "Alerts aren't set up yet: the alerts workflow hasn't run." },
  error: { kind: "error", text: "Couldn't reach the alerts switch. Open this page again to retry." },
};

export function PhoneAlertsSwitch({ state, busy, onSwitch }: { state: State | null; busy: boolean; onSwitch: () => void }) {
  if (state === null) return <StateNote kind="empty">Checking this phone…</StateNote>;
  if (state.kind !== "on" && state.kind !== "off") return <StateNote kind={NOTE[state.kind].kind}>{NOTE[state.kind].text}</StateNote>;
  const on = state.kind === "on";
  return (
    <div className="flex flex-col items-start gap-2">
      <p className="text-ink-2">
        {on ? "On for this device: " : "Off for this device. It would get "}rate decisions, minutes, company results and problems with the site{on ? "." : ", also while the site is closed."}
      </p>
      <button type="button" disabled={busy} onClick={onSwitch} className="h-8 rounded-md border border-line-input px-3 text-ui text-ink-1 hover:bg-active disabled:opacity-50">
        {on ? "Switch off" : "Switch on for this device"}
      </button>
    </div>
  );
}

export function PhoneAlerts() {
  const [state, setState] = useState<State | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let here = true;
    readPhoneAlerts().then((s) => here && setState(s));
    return () => {
      here = false;
    };
  }, []);

  async function onSwitch() {
    if (state?.kind !== "on" && state?.kind !== "off") return;
    setBusy(true);
    setState(await (state.kind === "on" ? switchOff : switchOn)(state.publicKey));
    setBusy(false);
  }

  return (
    <section aria-labelledby="phone-alerts" className="flex flex-col gap-2 border-t border-line pt-3">
      <h3 id="phone-alerts" className="text-ui font-medium text-ink-1">
        Phone Alerts
      </h3>
      <div aria-live="polite">
        <PhoneAlertsSwitch state={state} busy={busy} onSwitch={onSwitch} />
      </div>
    </section>
  );
}
