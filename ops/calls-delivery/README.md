# Calls response preparation

The visitor-facing Next server serves prepared Calls and earnings responses from PostgreSQL. The reader checks the current manifest on the primary on each HTTP request and verifies the digest of the response bytes. The reader uses a dedicated login that inherits `calls_artifact_reader`. Run the preparation worker separately, using a login that inherits `calls_artifact_worker` and the same immutable Next build, deployment ID and anonymous Data API settings as the visitor application.

| Setting | Use |
|---|---|
| `CALLS_BUILD_ID` | An immutable identifier supplied to `next build`, the visitor server and the preparation process. |
| `CALLS_READER_DATABASE_URL` | Direct or session-pooled primary connection, with TLS certificate verification for a hosted target. |
| `CALLS_PREVIEW_READER_DB_CA` | PEM CA for the hosted preview reader. Supply the connection URL without a query string when using this CA. |
| `CALLS_WORKER_DATABASE_URL` | Direct or session-pooled primary connection for the advisory lock, queue and manifest writes. |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Existing anonymous Data API settings, set consistently at build and worker runtime. |
| `CALLS_DRAIN_TIMEOUT_MS` | Wall-clock budget for `--drain`, 180 seconds by default. |
| `CALLS_RENDER_TIMEOUT_MS` | Optional hard deadline per operation, 45 seconds by default. The worker uses a separate watchdog and a database expiry five seconds later. |

Run `node ops/calls-delivery/worker.mjs` from `web/` under a service supervisor. The worker polls for outstanding revisions and backs off failed attempts. Its renderer binds a private loopback address and accepts only requests carrying the worker's one-process secret. The `CALLS_PRIVATE_RENDERER` flag is internal to that process. A public server starts without it.

The migration creates separate company and earnings revisions. One company revision covers its default and all published quarter paths, including evidence from its earlier calls. The discovery window displayed by an empty company page depends on the earnings revision. Header changes follow their company, except changes shared across headers, such as index membership. Gate and source visibility changes use a shared revision because their dependencies can include indirect citations, prior calls, shared guidance rates, index results and the shell. An artifact with an obsolete revision is invisible to the reader immediately after commit. While a revision is pending the reader returns 503 with no-store. A valid-shaped quarter absent from a complete current manifest redirects temporarily to the prepared company default.

The worker samples the next clock deadline before reading the anonymous views. Task staleness, results waiting periods and day rollover can change the response without a database write. The reader withdraws expired responses, and the worker rejects an attempt that crosses its deadline and prepares a replacement.

On a protected preview, start capturing deployment logs before making any visitor requests. The first fixture URL should be fetched only after its manifest is ready. Save its completion time, digest, revision, render ID, arrival time and request ID. Keep a separate request to a cold ordinary page as a positive control for `calls-api-outbound`. Match its transport log using the hosting provider's request ID. Look for both visitor-attributed and unattributed outbound requests for each guarded visit, including after response completion. Missing access records or a missing positive control make the hosted result inconclusive.

The worker holds one database advisory lock across each attempt. It renders and validates one path at a time. The worker publishes a company's complete validated set in one transaction, under locks on the current revisions and its render token. If the process disappears, another worker takes over after the previous deadline and resumes the pending revisions. A deployment can have its own worker during staging or rollback. The database still admits one active attempt at a time.

## Protected preview automation

`worker.mjs --drain` uses the same advisory lock, database render lease and atomic publish as the supervised worker. It exits zero after reading an empty queue under the advisory lock and checking the queue is initialized. It attempts a failing scope and revision at most three times per invocation, backs off between attempts and keeps working on other scopes. A deadline, interrupted run or exhausted retry budget exits nonzero and logs the last observed pending scopes. An unavailable lock can leave the backlog unknown. An abruptly killed worker leaves its database lease to expire before another worker can take over. The next drain reads durable revisions from the primary, including expired manifests.

### Storage, capacity and protected configuration

Use GitHub release assets in the dedicated [private preview storage repository](https://github.com/anandbenny-spec/finance-terminal-calls-preview). Actions are disabled in the storage repository. The workflow runs on a standard Linux x64 runner in the public application repository. GitHub documents free standard public runners and unlimited release bandwidth. Keep archives at or below 512 MiB and retain the active and rollback deployments. Verify the dev Supabase and Vercel plan and quota headroom for automation and the fixture probes before recording zero-overage approval. [Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage) · [Release limits](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)

Configure the GitHub `calls-preview` environment for trusted workflow refs only. Enter the variables and secrets there, except the sweep switch, which belongs at repository level so the job condition can read it. Before activation, verify that the runner can see the private repository and download the approved release with the scoped credential. Check that the same asset is inaccessible without authentication. Keep the provider's build provenance, reviewed Git SHA, storage verification and quota approval with the trial evidence.

| Setting | Value |
|---|---|
| `CALLS_PREVIEW_ZERO_OVERAGE` | `approved` after the capacity and privacy checks. |
| `CALLS_PREVIEW_ASSET_REPO` | `anandbenny-spec/finance-terminal-calls-preview`. |
| `CALLS_PREVIEW_DEPLOYMENT_ID` | Protected Vercel `dpl_…` for the dev preview. |
| `CALLS_PREVIEW_VERCEL_PROJECT_ID` | Vercel project ID from the protected deployment metadata. |
| `CALLS_PREVIEW_SOURCE_SHA` | Full independently reviewed commit that includes this worker. |
| `CALLS_PREVIEW_ARCHIVE_SHA256` | Independently reviewed SHA-256 of the private deployment bundle. |
| `CALLS_PREVIEW_ANON_URL` | `https://dnfulsczzpedutbmaxao.supabase.co`. |
| `DEV_CALLS_PREVIEW_ASSET_TOKEN` | GitHub token with Contents read on the private storage repository only. |
| `DEV_CALLS_PREVIEW_ANON_KEY` | The same dev anonymous or publishable key used at build time. |
| `DEV_CALLS_PREVIEW_WORKER_DATABASE_URL` | Preview-only `calls_…` worker login on the dev primary or session pooler, with explicit port 5432 and TLS settings supplied separately. |
| `DEV_CALLS_PREVIEW_DB_CA` | PEM CA for the dev database endpoint. |
| `CALLS_PREVIEW_SWEEP` | Repository variable. Set to `on` to enable the default-branch sweep every 15 minutes. |

The download step authenticates to the private release and checks the asset digest. The runner verifies the archive and the extracted tree, including symlink targets, against immutable deployment provenance. It checks the reviewed source, lockfile, `.next/BUILD_ID`, Linux x64 glibc, Node 24.22.0, and the hash of the dev anonymous API settings. It installs from `npm ci` with the architecture-specific optional packages and imports the native Next runtime before the worker starts. The database credential enters only in the last step. The worker accepts only the dev tenant's direct or session endpoint and validates the server certificate and hostname.

Manual runs, daily callbacks and sweeps share one concurrency group. A dev daily writer invokes the reusable workflow after its step exits, including a nonzero exit after partial writes. Daily production and failures before the writer starts run no follow-up. The sweep covers other writers, missed or canceled callbacks and time-based expiry. GitHub can delay or skip scheduled work or replace a pending concurrent invocation. Each later run reads the same durable queue, and the trial measures actual end-to-end delays. GitHub requires the dispatch workflow on the default branch before standalone manual dispatch is available. [Workflow triggers](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows) · [Concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)

### Attest and package the deployment

Use the audited Linux x64 glibc builder and Node 24.22.0 with the reviewed source, pinned lockfile, preview API settings and unique build ID. Retain the exact `web/.next` from the build used to deploy the protected prebuilt candidate. Calculate the build fingerprint immediately after that build.

```sh
python3 ops/calls-delivery/preview-bundle.py fingerprint .
```

Attach every returned key and value as Vercel deployment metadata when creating that same protected preview from the prebuilt output. Record the immutable ID returned by Vercel and save the builder's provenance. Confirm deployment protection and dev routing in Vercel's deployment API before any authenticated probe. Require Preview and an empty alias list. Vercel can promote a project's first deployment even when the CLI requests Preview. Packaging can run on another host from the preserved build tree because it checks the Linux fingerprint and does not execute the build. Package with `CALLS_PREVIEW_DEPLOYMENT_ID`, `CALLS_PREVIEW_VERCEL_PROJECT_ID`, `CALLS_PREVIEW_SOURCE_SHA`, the build's anonymous settings and the operator's `VERCEL_TOKEN` set privately. Set `VERCEL_TEAM_ID` when using a team-scoped deployment.

```sh
bundle="$CALLS_PREVIEW_DEPLOYMENT_ID.tar.gz"
python3 ops/calls-delivery/preview-bundle.py pack . "$bundle"
gh release create "$CALLS_PREVIEW_DEPLOYMENT_ID" "$bundle" \
  --repo anandbenny-spec/finance-terminal-calls-preview \
  --title "$CALLS_PREVIEW_DEPLOYMENT_ID" --notes "Protected dev build"
```

The packer checks READY preview metadata and unauthenticated Vercel protection. The archive contains framework manifests, the server and browser chunks and their symlinks, excluding `.next/cache` scratch state. Symlinks can resolve inside the restored build or to locked dependencies installed by the runner. Keep the archive private because the framework manifests contain preview material. If the exact deployment tree or matching build-time provenance is missing, use a new attested protected deployment for the trial. [Prebuilt deployment](https://vercel.com/docs/cli/deploy) · [Deployment metadata API](https://vercel.com/docs/rest-api/deployments/get-a-deployment-by-id-or-url)

### Protected fixture acceptance

Use an approved dev fixture window with the trial role, queue and protection bypass. Record deployment ID, run IDs and synchronized UTC clocks. Start access and runtime log capture for the entire immutable deployment before the first probe, including all aliases, and retain complete overlapping exports through post-response work. Use whole-second window boundaries for the Vercel request export. Its request ID can be the final component of the response's `x-vercel-id`. Make a cold ordinary-page request and retain the provider request ID and at least one matching `calls-api-outbound` log entry as a positive control.

Run the probes from a separate process or runner before the invalidating commit or the exact primary `valid_until`. Supply the protection bypass via the process environment. Start with a 200 baseline for every variant. Choose an extra quarter segment that a saved pre-invalidation manifest proves contains the synthetic evidence.

```sh
python3 ops/calls-delivery/preview-probe.py observe "$PREVIEW_HOST" \
  "$FIXTURE_DEFAULT" "$FIXTURE_QUARTER" "$CAPTURE_JSONL" \
  --seconds "$CAPTURE_SECONDS" --segment "$EVIDENCE_SEGMENT"
```

For a baseline-only trial, snapshot the primary manifest before probing. Save a JSON object with `sampledAt` (the primary UTC timestamp), `default`, `quarter`, `segments` (one extra quarter segment) and `manifest` (13 records with `path`, `variant`, `digest`, `revision`, `renderId` and `completedAt`). Retain separate evidence that the extra quarter segment contains the synthetic fixture evidence. Include the control response receipt timestamp as `received` in its JSON file. After capturing the cold-page control and both complete log exports, verify the first 200 per variant against that snapshot and the correlated reader log.

```sh
python3 ops/calls-delivery/preview-probe.py baseline "$CAPTURE_JSONL" "$BASELINE_SNAPSHOT_JSON" \
  --positive-control "$POSITIVE_CONTROL_JSON" \
  --deployment "$CALLS_PREVIEW_DEPLOYMENT_ID" --cover-through "$LOG_END_UTC" \
  --requests "$EVIDENCE_DIR"/requests-*.jsonl --runtime "$EVIDENCE_DIR"/runtime-*.jsonl
```

For each scenario below, record the database commit timestamp and acknowledgment or the manifest's exact `valid_until`. Where commit timestamps are unavailable, use the primary timestamp sampled immediately before COMMIT as the conservative scoring start. Record the callback's queued timestamp or sweep dispatch, runner start, completed restore, each true `publish` event, manifest completion, and the first correct 200 per route and variant. Record the failed or skipped invocation IDs for recovery scenarios and the killed worker's lease deadline.

| Scenario | Exercise | Maximum from invalidation |
|---|---|---|
| `daily-dispatch` | Daily dev write, including a run that commits fixture mutations and then fails. | 5 minutes |
| `missed-dispatch` | Commit from another approved dev writer with no callback. Wait for the scheduled sweep. | 40 minutes |
| `skipped-sweep` | Withhold the immediate callback and deliberately skip one scheduled sweep. Wait for its successor. | 40 minutes |
| `expiry` | Let a current fixture manifest reach `valid_until` without a write. | 40 minutes |
| `interrupted-worker` | Interrupt the active worker inside a render. Observe withdrawal, lease expiry and recovery on the next eligible invocation. | 40 minutes |

Exercise event withdrawal, document withdrawal and field closure in separate fixture changes. Snapshot the published responses independently from the primary and verify the expected quarter selection, evidence visibility and earnings row. Use a private timeline JSON with `scenario`, `default`, `quarter`, `segments` (the extra quarter segment paths), `invalidation`, `dispatch`, `runnerStart`, `restore`, and `manifest`. For each scored variant supply `path`, `variant`, `digest`, `revision`, `renderId` and `completedAt` from the primary manifest and response. Bind each completion to its publish log using the build, render token and revisions. Run the scorer separately for every invalidation.

Supply the positive control's `path`, `started`, `status` and `providerId` in a separate JSON file. The scorer audits the complete deployment-wide request and runtime exports through a timestamp after post-response work.

```sh
python3 ops/calls-delivery/preview-probe.py score "$CAPTURE_JSONL" "$TIMELINE_JSON" \
  --positive-control "$POSITIVE_CONTROL_JSON" \
  --deployment "$CALLS_PREVIEW_DEPLOYMENT_ID" --cover-through "$LOG_END_UTC" \
  --requests "$EVIDENCE_DIR"/requests-*.jsonl --runtime "$EVIDENCE_DIR"/runtime-*.jsonl
```

The scorer measures receipt of the slowest correct default, quarter or `/earnings` response across HTML, Flight and segments, including dispatch, runner queue, startup, restore and render time. The reader's per-request lookup of the current manifest on the primary determines the expected outcome. A request sent before publication can return 200 if the read saw the committed current manifest and the response body digest, revision and render ID match. A read that finds no current manifest must return the generic withdrawal body with status 503 and `Cache-Control: no-store`. Manifest `completedAt` records completion inside the publisher's transaction. The correlated reader log establishes what the request saw after PostgreSQL visibility rules applied.

Run the log audit by itself when a scenario lacks a recovered manifest.

```sh
python3 ops/calls-delivery/preview-probe.py audit "$CAPTURE_JSONL" "$POSITIVE_CONTROL_JSON" \
  --deployment "$CALLS_PREVIEW_DEPLOYMENT_ID" --cover-through "$LOG_END_UTC" \
  --requests "$EVIDENCE_DIR"/requests-*.jsonl --runtime "$EVIDENCE_DIR"/runtime-*.jsonl
```

The audit requires one provider access record and a matching application request ID, path and variant for every probe, complete export coverage, and a logged Data API positive control. It rejects unmatched guarded access and any other render or Data API event in the captured deployment. Attribute preparation activity separately to the worker's request IDs. Restore the fixture and verify its original state and gate settings before closing the trial.

Before provisioning a fresh protected preview for the scheduled scenarios, measure consecutive 15-minute slots in an isolated scheduler with a marker for one deliberately skipped worker and its next eligible launch. Retain the scheduled slot, GitHub run creation time and runner start for each. Allow for the wait to the missed or skipped slot and reserve time for runner startup, bundle restore and rendering within the 40-minute scenario limit.

Production and Oracle Cloud are outside this preview rollout.

## Repeat the isolated verification

Use a fresh loopback PostgreSQL cluster with pgvector and btree_gist, plus PostgREST exposing only `api` and configured with `db-anon-role=anon`. Create a database named `calls620`. Apply `supabase/tests/mock_supabase_roles.sql`, every migration in order, `supabase/tests/test_fixture.sql` and [fixture.sql](fixture.sql), in that order. The fixture commits its changes. It retains the seeded `ai.call_summary` setting and uses a synthetic quote and figure gated by `ai.guidance_extraction`. After a failed run, use a fresh fixture for another full run.

Run the verifier from `web/` after `npm ci`. This example uses a local trust-authenticated PostgreSQL cluster on 44620 and PostgREST on 44621.

```sh
CALLS_VERIFY_DATABASE_URL=postgresql://postgres@127.0.0.1:44620/calls620 \
CALLS_READER_DATABASE_URL=postgresql://calls_reader_test@127.0.0.1:44620/calls620 \
CALLS_WORKER_DATABASE_URL=postgresql://calls_worker_test@127.0.0.1:44620/calls620 \
CALLS_VERIFY_POSTGREST_URL=http://127.0.0.1:44621 \
CALLS_VERIFY_CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' \
CALLS_VERIFY_EVIDENCE=/tmp/calls620-verification.json \
node ops/calls-delivery/verify.mjs
```

The verifier starts its own Next build, public reader and workers. Its Data API adapter forwards requests to the real PostgREST views as `anon`, records reads and injects a panel failure and a pause for the worker race tests.

## Production acceptance still required

Keep this build off public traffic until the release and production tests are separately approved. Confirm the migration number on [#30](https://github.com/anandbenny-spec/finance-terminal/issues/30), set up the reader and worker logins, and verify that every deployed candidate hostname goes through the guard. Inventory legacy deployments that predate the guard before relying on withdrawal. Verify all 50 published Indian Nifty defaults and each distinct published quarter from the current anonymous roster, including companies with no calls. Complete the readiness check on the same immutable deployment ID used for promotion. A rollback candidate needs prepared responses for the current revisions.

For #620 part 3, keep the three rounds of eight simultaneous first visitor requests to distinct cold default URLs, with 24 predeclared picks and no previous public fetch or prefetch. Use the Mac's built-in browser from `/about` and the issue's same-origin `fetch` with `cache: "no-store"`. The owner decision about counting the first non-preparation visitor request remains part of the release review. Require 8/8 HTTP 200 and zero “Couldn't load” in every round. Inspect matching Vercel warning/error logs within the one-hour window. Require zero statement timeouts for `api.call_figures`, `api.call_guidance`, `api.ai_outputs`, `api.ai_citations`, `api.citation_pages` and `api.remarks_changes`. Report `api.results_moves` separately. Match each response by request ID, deployment, revision, render ID, digest and pre-request completion to the prepared manifest and complete access logs. Any visitor-linked render or Data API read fails the run. After a failed round, use a fresh deployment and three fresh rounds under the issue's stop rule.

Retain the [0009 dev timing check](../../supabase/dev-sql/0009_calls_tab_cold_reads.sql) at under 300 ms per read for at least eight companies, the green CI counts, and the issue handoff. Later #185 testing and any `ai.call_summary` re-flip have their own approval and stop rule. [Issue #620](https://github.com/anandbenny-spec/finance-terminal/issues/620) · [Approved design](https://github.com/anandbenny-spec/finance-terminal/issues/620#issuecomment-7130230554)
