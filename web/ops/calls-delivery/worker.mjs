// Run from web/ against the immutable build also used by the visitor server.
import { Client } from "pg";
import { readFile } from "node:fs/promises";
import { Worker } from "node:worker_threads";
import { setTimeout as delay } from "node:timers/promises";
import { installReadTrace } from "../../lib/calls-delivery/trace.ts";
import { anonymousApi, planScope, startRenderer } from "./render.mjs";
import { claimWorker, confirmQueue, extendAttempt, finishAttempt, pendingScopes, publish, releaseWorker, startAttempt } from "./queue.mjs";

const args = process.argv.slice(2);
const drain = args.length === 1 && args[0] === "--drain";
if (args.length && !drain) throw Error("usage: worker.mjs [--drain]");

const build = process.env.CALLS_BUILD_ID;
const connectionString = process.env.CALLS_WORKER_DATABASE_URL;
const renderMs = Number(process.env.CALLS_RENDER_TIMEOUT_MS ?? 45_000);
const drainMs = Number(process.env.CALLS_DRAIN_TIMEOUT_MS ?? 180_000);
const leaseMs = renderMs + 5_000;
const maxAttempts = 3;
if (!build || !connectionString || !Number.isSafeInteger(renderMs) || renderMs < 1_000 || renderMs > 120_000 ||
    (drain && (!Number.isSafeInteger(drainMs) || drainMs < 1_000 || drainMs > 600_000))) {
  throw Error("set CALLS_BUILD_ID, CALLS_WORKER_DATABASE_URL and valid preparation deadlines");
}

const log = (event, fields = {}) => console.info(JSON.stringify({
  phase: "calls-preparation", at: new Date().toISOString(), event, build, ...fields,
}));
const deadline = drain ? performance.now() + drainMs : Infinity;
let stopping = false;
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => { stopping = true; });

if ((await readFile(".next/BUILD_ID", "utf8")).trim() !== build) {
  throw Error("worker must use the same Next build as the visitor deployment");
}
const read = anonymousApi();
const ssl = process.env.CALLS_PREVIEW_DEPLOYMENT_ID ? previewTls(connectionString) : undefined;

// The watchdog retains an independent timer while Next is running or the DB is stalled.
const watchdog = new Worker(new URL("./watchdog.mjs", import.meta.url));
watchdog.on("error", () => process.kill(process.pid, "SIGKILL"));
const db = new Client({
  connectionString, ssl, application_name: "calls-artifact-worker", connectionTimeoutMillis: 4_000,
  statement_timeout: 10_000, ...(drain && { query_timeout: 11_000 }),
});

let renderer;
let scopes;
let empty = false;
const retries = new Map();

function arm(operationDeadline = Infinity) {
  const at = Math.min(deadline, operationDeadline);
  watchdog.postMessage(Number.isFinite(at) ? {
    at: at + (at === deadline ? 1_000 : 0),
    message: JSON.stringify({ phase: "calls-preparation", event: "unfinished", build,
      reason: at === deadline ? "drain-timeout" : "operation-timeout", lastKnownScopes: scopes ?? null }),
  } : null);
}

db.on("error", () => {
  log("unfinished", { reason: "database-disconnected", lastKnownScopes: scopes ?? null });
  process.kill(process.pid, "SIGKILL");
});

try {
  arm();
  await db.connect();
  if (drain) await db.query("set lock_timeout = '2s'");
  if (!drain) renderer = await startRenderer(build);
  log("worker-start", { drain, deployment: process.env.CALLS_PREVIEW_DEPLOYMENT_ID });
  while (!stopping && performance.now() < deadline) {
    let didWork = false;
    if (await claimWorker(db)) {
      try {
        const pending = await pendingScopes(db, build);
        scopes = pending.map((task) => task.scope);
        arm();
        if (drain && !pending.length) {
          await confirmQueue(db);
          empty = !stopping && performance.now() < deadline;
          break;
        }
        if (drain && pending.every((task) => exhausted(task))) break;
        didWork = await runPending(pending);
      } finally {
        await releaseWorker(db);
      }
    }
    if (!didWork) await delay(Math.max(0, Math.min(500, deadline - performance.now())));
  }
} catch (error) {
  if (!drain) throw error;
  log("unfinished", { reason: error.code ?? error.name, lastKnownScopes: scopes ?? null });
  process.exitCode = 1;
} finally {
  if (drain && !empty && !process.exitCode) {
    log("unfinished", {
      reason: stopping ? "interrupted" : performance.now() >= deadline ? "drain-timeout" : "retry-limit",
      lastKnownScopes: scopes ?? null,
    });
    process.exitCode = 1;
  }
  try {
    if (renderer) await renderer.close();
  } finally {
    await db.end();
    await watchdog.terminate();
  }
}
if (drain && empty && !process.exitCode) log("drained", { pending: 0 });

function exhausted(task) {
  const retry = retries.get(task.scope);
  return retry?.key === taskKey(task) && retry.count >= maxAttempts;
}

async function runPending(pending) {
  const task = pending.find((row) => {
    const retry = retries.get(row.scope);
    return !(drain && exhausted(row)) && (!retry || retry.key !== taskKey(row) || retry.at <= Date.now());
  });
  if (!task || stopping || performance.now() >= deadline) return false;
  if (!renderer) {
    arm(performance.now() + renderMs);
    try {
      renderer = await startRenderer(build);
    } finally {
      arm();
    }
  }
  if (stopping || performance.now() >= deadline) return false;
  const attempt = await startAttempt(db, leaseMs);
  if (!attempt) return false;
  const { token, valid_until: validUntil } = attempt;

  try {
    const planId = `${build}/${token}:plan`;
    log("plan-start", { token, scope: task.scope, requestId: planId });
    const plan = await guarded(token, () => installReadTrace().run(
      { requestId: planId, phase: "preparation" }, () => planScope(read, task.scope),
    ));
    const parts = [];
    for (const [path, expected] of plan.routes) {
      if (stopping || performance.now() >= deadline) return true;
      parts.push(...await guarded(token, async () => {
        const started = performance.now();
        const requestId = `${build}/${token}:${path}`;
        process.env.CALLS_PREPARATION_REQUEST_ID = requestId;
        log("render-start", { token, path, requestId });
        try {
          return await renderer.render(path, expected, requestId);
        } finally {
          delete process.env.CALLS_PREPARATION_REQUEST_ID;
          log("render-end", { token, path, requestId, elapsedMs: Math.round(performance.now() - started) });
        }
      }));
    }
    if (stopping || performance.now() >= deadline) return true;
    const installed = await guarded(token, () => publish(db, build, task, token, { ...plan, parts, validUntil }));
    log(installed ? "publish" : "superseded", {
      token, scope: task.scope, revision: task.revision, sharedRevision: task.shared_revision,
      paths: plan.routes.length, bytes: parts.reduce((size, part) => size + part.body.length, 0),
    });
    if (drain && !installed) throw Error("publication superseded");
    retries.delete(task.scope);
  } catch (error) {
    const prior = retries.get(task.scope);
    const key = taskKey(task);
    const count = prior?.key === key ? prior.count + 1 : 1;
    retries.set(task.scope, { key, count, at: Date.now() + Math.min(30_000, 500 * 2 ** Math.min(count, 6)) });
    log(drain && count >= maxAttempts ? "retry-exhausted" : "retry", { token, scope: task.scope, count, error: error.message });
  } finally {
    await finishAttempt(db, token);
  }
  return true;
}

function taskKey(task) {
  return [task.revision, task.shared_revision, task.list_revision].join("/");
}

async function guarded(token, operation) {
  // Arm the local watchdog before extending the DB expiry. Takeover is
  // delayed past this deadline even if the worker loses its DB connection.
  arm(performance.now() + renderMs);
  try {
    await extendAttempt(db, token, leaseMs);
    return await operation();
  } finally {
    arm();
  }
}

function previewTls(dsn) {
  const project = "dnfulsczzpedutbmaxao";
  const api = `https://${project}.supabase.co`;
  const ca = process.env.CALLS_PREVIEW_DB_CA;
  if (!URL.canParse(dsn)) throw Error("invalid preview worker connection URL");
  const target = new URL(dsn);
  const login = decodeURIComponent(target.username);
  const direct = target.hostname === `db.${project}.supabase.co` && /^calls_[a-z0-9_]+$/.test(login);
  const session = /^[a-z0-9-]+\.pooler\.supabase\.com$/.test(target.hostname) &&
    new RegExp(`^calls_[a-z0-9_]+\\.${project}$`).test(login);
  if (!drain || !/^dpl_[a-zA-Z0-9]+$/.test(process.env.CALLS_PREVIEW_DEPLOYMENT_ID) ||
      process.env.NEXT_PUBLIC_SUPABASE_URL !== api || !ca?.includes("-----BEGIN CERTIFICATE-----") ||
      !["postgres:", "postgresql:"].includes(target.protocol) || !(direct || session) ||
      target.port !== "5432" || !target.password || target.search || target.hash) {
    throw Error("invalid preview-only TLS worker configuration");
  }
  return { ca, rejectUnauthorized: true };
}
