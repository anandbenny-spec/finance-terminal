// `node ops/alerts/run.mjs` from web/: sends the admin's phone alerts once (.github/workflows/alerts.yml; README.md).
import "./load.mjs";
import { setTimeout as delay } from "node:timers/promises";
import { deliver, retried, sendTest } from "./deliver.mjs";
import { send, signingKey } from "./push.mjs";
import { store } from "./store.mjs";

const SITE = "https://finance-terminal-phi.vercel.app";

const fail = (message) => {
  console.log(`::error title=alerts::${message}`);
  process.exit(1);
};
const env = (name) => process.env[name]?.trim() || fail(`${name} is not set`);

const database = env("JOB_DATABASE_URL");
process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY = env("SITE_BROWSER_KEY");
if (!process.env.NEXT_PUBLIC_SUPABASE_URL) {
  // The pooler login names the project (job_writer.<project-ref>), so the reads can't come from another one.
  const ref = /^postgres(?:ql)?:\/\/job_writer\.([a-z0-9]{20}):/.exec(database)?.[1] ?? fail("JOB_DATABASE_URL does not name a project");
  process.env.NEXT_PUBLIC_SUPABASE_URL = `https://${ref}.supabase.co`;
}
let signer;
try {
  signer = signingKey(env("ALERTS_SIGNING_KEY"));
} catch {
  fail("ALERTS_SIGNING_KEY is not a P-256 private key in PEM form");
}

const { loadPolicyNotices, loadResultsNotices } = await import("../../lib/queries/notices.ts");
const { publicClient } = await import("../../lib/supabase/public.ts");
const db = publicClient();

async function readGroups(now) {
  const read = async (name, load) => {
    try {
      try {
        return { name, notices: await load(db, now) };
      } catch {
        await delay(20_000);
        return { name, notices: await load(db, now) };
      }
    } catch {
      console.log(`::warning title=alerts::the ${name} read failed`);
      return { name, notices: null };
    }
  };
  return [await read("policy", loadPolicyNotices), await read("results", loadResultsNotices)];
}

async function siteAnswers() {
  for (let i = 0; i < 3; i++) {
    if (i) await delay(20_000);
    try {
      if ((await fetch(SITE, { signal: AbortSignal.timeout(20_000) })).ok) return true;
    } catch {
      // Tried again below.
    }
  }
  return false;
}

// Only a scheduled run's failure: whoever starts one by hand is watching it.
const { RUN_ID: id, RUN_NAME: name, RUN_EVENT: event, RUN_CONCLUSION: conclusion } = process.env;
const failedRun = event === "schedule" && ["failure", "timed_out", "startup_failure"].includes(conclusion) ? { id, name } : null;

const push = retried((message, phone) => send(message, phone, signer, SITE));
try {
  if (process.env.SEND_TEST === "true") {
    const count = await sendTest({ store: store(database), send: push, publicKey: signer.publicKey });
    // A public log: counts and push services only, as a notice so the run's page shows them.
    console.log(`::notice title=test alert::${JSON.stringify(count)}`);
    if (count.sent === 0) fail("no phone took the test alert");
  } else {
    const count = await deliver({ store: store(database), readGroups, siteAnswers, failedRun, publicKey: signer.publicKey, send: push });
    console.log(JSON.stringify(count));
    if (count.failed || count.unreadGroups) fail("some messages or reads failed; the next run tries them again");
  }
} catch (error) {
  // Still busy after every wait: the data jobs hold the connections. Nothing is lost, so this is no reason to send mail.
  if (error instanceof Error && error.message.endsWith("database busy") && process.env.SEND_TEST !== "true") {
    console.log(`::warning title=alerts::${error.message}; the next run does this work`);
    process.exit(0);
  }
  fail(error instanceof Error && /^(read|publish key|record|device): /.test(error.message) ? error.message : "the run failed");
}
