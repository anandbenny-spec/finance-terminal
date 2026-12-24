# Calls response preparation

The visitor-facing Next server serves prepared Calls and earnings responses from PostgreSQL. The reader checks the current manifest on the primary on each HTTP request and verifies the digest of the response bytes. The reader uses a dedicated login that inherits `calls_artifact_reader`. Run the preparation worker separately, using a login that inherits `calls_artifact_worker` and the same immutable Next build, deployment ID and anonymous Data API settings as the visitor application.

| Setting | Use |
|---|---|
| `CALLS_BUILD_ID` | Makes a build a prepared one. An immutable identifier containing the full commit SHA, supplied to `next build`, that deployment and its worker. Never a Vercel project variable. |
| `CALLS_READER_DATABASE_URL` | Direct or session-pooled primary connection, with TLS certificate verification for a hosted target. |
| `CALLS_READER_DB_CA`, `CALLS_WORKER_DB_CA` | PEM CA for a hosted database. Required for one; the connection URL then has no query string. |
| `CALLS_TARGET` | The worker's and the bundle's project, `dev` or `production`. Required for a hosted one. |
| `CALLS_WORKER_DATABASE_URL` | Direct or session-pooled primary connection for the advisory lock, queue and manifest writes. |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Existing anonymous Data API settings, set consistently at build and worker runtime. |
| `CALLS_DRAIN_TIMEOUT_MS` | Wall-clock budget for `--drain`, 180 seconds by default and 50 minutes at most. |
| `CALLS_RENDER_TIMEOUT_MS` | Optional hard deadline per operation, 45 seconds by default. The worker uses a separate watchdog and a database expiry five seconds later. |

Run `node ops/calls-delivery/worker.mjs` from `web/` under a service supervisor. The worker polls for outstanding revisions and backs off failed attempts. Its renderer binds a private loopback address and accepts only requests carrying the worker's one-process secret. The `CALLS_PRIVATE_RENDERER` flag is internal to that process. A public server starts without it.

The migration creates separate company and earnings revisions. One company revision covers its default and all published quarter paths, including evidence from its earlier calls. The discovery window displayed by an empty company page depends on the earnings revision. Header changes follow their company, except changes shared across headers, such as index membership. Gate and source visibility changes use a shared revision because their dependencies can include indirect citations, prior calls, shared guidance rates, index results and the shell. A withdrawal makes older artifacts invisible to the reader immediately after commit, and ordinary new data does so after 2 hours (below). While no artifact may be served the reader returns 503 with no-store: a small static page for a visit (the site's name, a line saying the page is being updated, a home link and, on a Calls tab, a link to the company's overview), and a plain line for navigation inside the site, on which the router loads the address as a page. Both come from `web/lib/calls-delivery/unavailable.json`, with no database read and no figure. A valid-shaped quarter absent from a complete current manifest redirects temporarily to the prepared company default.

The worker samples the next clock deadline before reading the anonymous views. Task staleness, results waiting periods and day rollover can change the response without a database write. The worker stores that deadline plus the 2-hour grace below, and rejects an attempt that crosses its deadline and prepares a replacement.

On a protected preview, start capturing deployment logs before making any visitor requests. The first fixture URL should be fetched only after its manifest is ready. Save its completion time, digest, revision, render ID, arrival time and request ID. Keep a separate request to a cold ordinary page as a positive control for `calls-api-outbound`. Match its transport log using the hosting provider's request ID. Look for both visitor-attributed and unattributed outbound requests for each guarded visit, including after response completion. Missing access records or a missing positive control make the hosted result inconclusive.

The worker holds one database advisory lock across each attempt. It renders and validates one path at a time. The worker publishes a company's complete validated set in one transaction, under locks on the current revisions and its render token. If the process disappears, another worker takes over after the previous deadline and resumes the pending revisions. A deployment can have its own worker during staging or rollback. The database still admits one active attempt at a time.

## Ordinary and prepared builds

A build made without `CALLS_BUILD_ID` is an ordinary one: Calls and `/earnings` render as they did before #620, slow first loads included. Every merge to `main` makes one, so a merge can't put a 503 on the live site (Anand, 23 Dec 2026). This changes the approved design, which refused unprepared pages on every hostname; that rule now holds for prepared builds only.

A build made with `CALLS_BUILD_ID` is a prepared one. `next.config.ts` fixes that when the build is made, so a missing runtime setting gives a 503 and never a live render. An ID that doesn't name the commit Vercel is building is ignored, so one left behind as a project variable can't switch a later merge on.

While automatic promotion is on, a merge replaces a promoted prepared build with an ordinary one: the site keeps working, without prepared pages. Turn automatic promotion off before relying on prepared pages, and before `ai.call_summary` is shown again (#185).

## When a page is withdrawn

| What happened | What a visitor gets |
|---|---|
| A gate or a source changed, something published was withdrawn, or a value was corrected | 503 at once, until the replacement is ready |
| New data arrived that corrects and removes nothing | The last page, for at most 2 hours from the first change it lacks, while its replacement is prepared (Anand, 23 Dec 2026). The reader logs `superseded: true` |
| Only the clock passed the page's deadline | The last page, for at most 2 hours, in the same way. The reader logs `clockExpired: true` |
| The 2 hours ran out | 503 until the replacement is ready |

**The clock's 2 hours** are the worker's: it stores the deadline plus 2 hours in `valid_until`, and a page is due for its rebuild from the deadline itself.

**New data's 2 hours** are the database's (migration 0059). Every change still moves a revision, so every change queues a rebuild, and the worker still installs a page only if nothing at all moved while it was prepared. `calls_delivery.change` records when each revision began. A page prepared at revision N stops being served 2 hours after N + 1 began, so later changes can't move the limit. `revision.withdrawn` is the newest revision that was a withdrawal, and a page older than it is never served. `calls_delivery.page_state` puts the two together, and the worker rebuilds withdrawn pages first, then the ones closest to their limit.

`calls_delivery.removes()` decides which kind a change is, row by row (Anand chose this over a list of tables, 23 Dec 2026):

| Keeps the page for up to 2 hours | Removes it at once |
|---|---|
| A new row: a price, an observation, a corporate action, a filing, a call, a meeting | A changed or deleted value |
| A named field that was empty and is filled in, such as a call's date or its word count, and fields no page shows (which run or parser wrote the row) | Any other field filled in: one that marks a duplicate, or says why something is held back, hides something |
| A step forward: scheduled to held, announced to effective, pending to scored, pending to parsed, a website-only call given its transcript, unpublished to published | Unpublished, withdrawn, cancelled, superseded or rejected, and a new version of a published document |
| Task freshness, a failed run included | A price factor that is held |
| A move around a rate decision or cycle, which Calls doesn't show | A gate or a source, whatever changed |
| What a score was worked out from: its evidence, market map and rule version | A call linked to a transcript that isn't published yet, which the public views hide |
| A company leaving the Nifty 50, which arrives as new membership rows: its data is kept, and its index label may lag (Anand, 24 Dec 2026) | A watched table emptied with `truncate` |

Anything the function doesn't name removes the page at once, a table hooked up by a later migration included.

**A migration that changes what Calls or `/earnings` shows must withdraw the pages itself.** The triggers watch rows: replacing a view or a function (the rule for which summaries may be shown, say) changes no row, so every prepared page would stay. End such a migration with:

```sql
select calls_delivery.invalidate(array['@shared']);
```

A migration that adds a table those pages read also adds both triggers to it, `calls_revision` and `calls_truncate`, as 0058 and 0059 do.

A normal weekday load writes only the first kind, so its pages stay up. A weekly one does too, except for the companies whose stored data it corrects or replaces. Two consequences to know: for up to 2 hours a page can say its data is current after a task has failed, and a load that outlasts the 2 hours before the worker catches up still ends in 503.

## Targets and connections

`web/lib/calls-delivery/targets.json` names the two projects. The reader, the worker and `bundle.py` all read it, and nothing falls back from one project to the other. A hosted connection must match one project in its Data API URL, its host or pooler region, and its login (`calls620_reader` for the reader and `calls620_worker` for the worker, on either), on port 5432, with a CA certificate that is current. The server's certificate and host name are always verified. Vercel's production site accepts production only, and a preview accepts dev only.

## The worker run

`worker.mjs --drain` uses the same advisory lock, database render lease and atomic publish as the supervised worker. It exits zero after reading an empty queue under the advisory lock and checking that the queue is initialized. It tries a failing scope and revision at most three times per run, backs off between attempts and keeps working on other scopes. A deadline, an interruption or an exhausted retry budget exits nonzero and logs the last observed pending scopes. A killed worker leaves its database lease to expire before another can take over. The next drain reads durable revisions from the primary.

[`calls-worker.yml`](../../.github/workflows/calls-worker.yml) runs it on a free standard runner: manual start only, `dev` by default. A production run also needs the repository variable `CALLS_PRODUCTION_WORKER` set to `on`, and `main`. The drain has 45 minutes and the job 60; a full rebuild took about 30 in the December drills. Runs for one target never overlap.

Each target has a GitHub environment, `calls-preview` for dev and `calls-production`, limited to `main`, holding these names:

| Variable or secret | Value |
|---|---|
| `CALLS_DEPLOYMENT_ID`, `CALLS_VERCEL_PROJECT_ID` | The deployment being prepared and its Vercel project. |
| `CALLS_SOURCE_SHA`, `CALLS_ARCHIVE_SHA256` | The reviewed commit, and the SHA-256 that `bundle.py pack` printed. |
| `CALLS_ASSET_REPO` | The private storage repository, `anandbenny-spec/finance-terminal-calls-preview`. |
| `CALLS_ANON_URL` | The target's Supabase URL. |
| `CALLS_ASSET_TOKEN` (secret) | GitHub token with Contents read on the storage repository only. |
| `CALLS_ANON_KEY` (secret) | The browser key used when the build was made. |
| `CALLS_WORKER_DATABASE_URL`, `CALLS_WORKER_DB_CA` (secrets) | The worker login's session connection, and the database's CA. |
| `CALLS_PING_URL` (secret, production) | The dead-man check for the alert below. |

The run downloads the build by its digest, checks the archive and every restored file against the deployment's own provenance, installs the locked dependencies, and gives the database login to the drain step alone.

## The timer and the alert

[`web/ops/calls-timer`](../../web/ops/calls-timer) is a Cloudflare Worker that starts `calls-worker` for production (Anand, 23 Dec 2026; `pg_net` stays off). It has no web address and no database access, and holds one secret. It ships off: `crons = []`. After staging is approved, turning it on is three steps:

1. Create a fine-grained GitHub token for this repository only, with Actions read and write and an end date.
2. Set `crons = ["*/15 * * * *"]` in `wrangler.toml` through a pull request.
3. From `web/ops/calls-timer`:

```sh
npx wrangler@4 login
npx wrangler@4 deploy
npx wrangler@4 secret put GITHUB_ACTIONS_TOKEN
```

Only a run that emptied the queue pings `CALLS_PING_URL`. Give that Healthchecks check a period of 60 minutes and a grace of 30, so the email comes inside the 2-hour clock grace, whether the timer, the workflow or the queue is stuck. A production run with no ping address fails rather than skipping the alert.

### Attest and package the deployment

Use a Linux x64 glibc builder and Node 24.22.0 with the reviewed source, the pinned lockfile, the target's anonymous settings, and a build ID of the form `calls-<full commit SHA>-<run>`. Retain the exact `web/.next` from the build used to deploy the protected prebuilt candidate. Calculate the build fingerprint immediately after that build, with `CALLS_TARGET` and `CALLS_SOURCE_SHA` set.

```sh
python3 ops/calls-delivery/bundle.py fingerprint .
```

Attach every returned key and value as Vercel deployment metadata when creating that same deployment from the prebuilt output. Dev's is a protected Preview. Production's is a production deployment kept off every public address. Record the immutable ID that Vercel returns and save the builder's provenance. The packer requires a READY deployment of the target's kind, matching metadata, an empty alias list and Vercel's sign-in protection. Whether Vercel reports a staged production deployment with an empty alias list is unconfirmed: check it at staging. Package with `CALLS_DEPLOYMENT_ID`, `CALLS_VERCEL_PROJECT_ID`, the build's settings and the operator's `VERCEL_TOKEN` set privately, plus `VERCEL_TEAM_ID` for a team's deployment.

```sh
bundle="$CALLS_DEPLOYMENT_ID.tar.gz"
python3 ops/calls-delivery/bundle.py pack . "$bundle"
gh release create "$CALLS_DEPLOYMENT_ID" "$bundle" \
  --repo anandbenny-spec/finance-terminal-calls-preview \
  --title "$CALLS_DEPLOYMENT_ID" --notes "Protected build"
```

Keep the archive private, at or below 512 MiB, because the framework manifests contain preview material. Keep the active and rollback deployments. It excludes `.next/cache`. Symlinks can resolve only inside the restored build or to locked dependencies. If the exact deployment tree or matching provenance is missing, make a new attested deployment. [Prebuilt deployment](https://vercel.com/docs/cli/deploy) · [Deployment metadata API](https://vercel.com/docs/rest-api/deployments/get-a-deployment-by-id-or-url)

### Protected fixture acceptance

Use an approved dev fixture window with the trial role, queue and protection bypass. Record deployment ID, run IDs and synchronized UTC clocks. Start access and runtime log capture for the entire immutable deployment before the first probe, including all aliases, and retain complete overlapping exports through post-response work. Use whole-second window boundaries for the Vercel request export. Its request ID can be the final component of the response's `x-vercel-id`. Make a cold ordinary-page request and retain the provider request ID and at least one matching `calls-api-outbound` log entry as a positive control.

Run the probes from a separate process or runner before the invalidating commit or the clock deadline. Supply the protection bypass via the process environment. Start with a 200 baseline for every variant. Choose an extra quarter segment that a saved pre-invalidation manifest proves contains the synthetic evidence.

```sh
python3 ops/calls-delivery/preview-probe.py observe "$PREVIEW_HOST" \
  "$FIXTURE_DEFAULT" "$FIXTURE_QUARTER" "$CAPTURE_JSONL" \
  --seconds "$CAPTURE_SECONDS" --segment "$EVIDENCE_SEGMENT"
```

For a baseline-only trial, snapshot the primary manifest before probing. Save a JSON object with `sampledAt` (the primary UTC timestamp), `default`, `quarter`, `segments` (one extra quarter segment) and `manifest` (13 records with `path`, `variant`, `digest`, `revision`, `renderId` and `completedAt`). Retain separate evidence that the extra quarter segment contains the synthetic fixture evidence. Include the control response receipt timestamp as `received` in its JSON file. After capturing the cold-page control and both complete log exports, verify the first 200 per variant against that snapshot and the correlated reader log.

```sh
python3 ops/calls-delivery/preview-probe.py baseline "$CAPTURE_JSONL" "$BASELINE_SNAPSHOT_JSON" \
  --positive-control "$POSITIVE_CONTROL_JSON" \
  --deployment "$CALLS_DEPLOYMENT_ID" --cover-through "$LOG_END_UTC" \
  --requests "$EVIDENCE_DIR"/requests-*.jsonl --runtime "$EVIDENCE_DIR"/runtime-*.jsonl
```

For each scenario below, record the database commit timestamp and acknowledgment or the clock deadline. Where commit timestamps are unavailable, use the primary timestamp sampled immediately before COMMIT as the conservative scoring start. Record the callback's queued timestamp or sweep dispatch, runner start, completed restore, each true `publish` event, manifest completion, and the first correct 200 per route and variant. Record the failed or skipped invocation IDs for recovery scenarios and the killed worker's lease deadline.

| Scenario | Exercise | Maximum from invalidation |
|---|---|---|
| `daily-dispatch` | Daily dev write, including a run that commits fixture mutations and then fails. | 5 minutes |
| `missed-dispatch` | Commit from another approved dev writer with no callback. Wait for the scheduled sweep. | 40 minutes |
| `skipped-sweep` | Withhold the immediate callback and deliberately skip one scheduled sweep. Wait for its successor. | 40 minutes |
| `expiry` | Let a fixture page reach its clock deadline without a write. The invalidation is the deadline, which is 2 hours before the stored `valid_until`. The old page must stay up until its replacement. | 40 minutes |
| `data-update` | Commit new data that corrects and removes nothing, such as a day's prices. The old page must stay up, logged as superseded, until its replacement. | 40 minutes |
| `interrupted-worker` | Interrupt the active worker inside a render. Observe withdrawal, lease expiry and recovery on the next eligible invocation. | 40 minutes |

The other scenarios measure a withdrawal, so their write must be one that removes pages at once (above). `data-update` is the opposite: its write must only add data.

Exercise event withdrawal, document withdrawal and field closure in separate fixture changes. Snapshot the published responses independently from the primary and verify the expected quarter selection, evidence visibility and earnings row. Use a private timeline JSON with `scenario`, `default`, `quarter`, `segments` (the extra quarter segment paths), `invalidation`, `dispatch`, `runnerStart`, `restore`, and `manifest`. For each scored variant supply `path`, `variant`, `digest`, `revision`, `renderId` and `completedAt` from the primary manifest and response. Bind each completion to its publish log using the build, render token and revisions. Run the scorer separately for every invalidation.

Supply the positive control's `path`, `started`, `status` and `providerId` in a separate JSON file. The scorer audits the complete deployment-wide request and runtime exports through a timestamp after post-response work.

```sh
python3 ops/calls-delivery/preview-probe.py score "$CAPTURE_JSONL" "$TIMELINE_JSON" \
  --positive-control "$POSITIVE_CONTROL_JSON" \
  --deployment "$CALLS_DEPLOYMENT_ID" --cover-through "$LOG_END_UTC" \
  --requests "$EVIDENCE_DIR"/requests-*.jsonl --runtime "$EVIDENCE_DIR"/runtime-*.jsonl
```

The scorer measures receipt of the slowest correct default, quarter or `/earnings` response across HTML, Flight and segments, including dispatch, runner queue, startup, restore and render time. The reader's per-request lookup of the current manifest on the primary determines the expected outcome. A request sent before publication can return 200 if the read saw the committed current manifest and the response body digest, revision and render ID match. In the `expiry` and `data-update` scenarios the previous page, logged as clock-expired or superseded, counts as correct until its replacement is published, and a 503 fails the run. Otherwise a read that finds no current manifest must return exactly the withdrawal body for its path and variant (above) with status 503 and `Cache-Control: no-store`. Manifest `completedAt` records completion inside the publisher's transaction. The correlated reader log establishes what the request saw after PostgreSQL visibility rules applied.

Run the log audit by itself when a scenario lacks a recovered manifest.

```sh
python3 ops/calls-delivery/preview-probe.py audit "$CAPTURE_JSONL" "$POSITIVE_CONTROL_JSON" \
  --deployment "$CALLS_DEPLOYMENT_ID" --cover-through "$LOG_END_UTC" \
  --requests "$EVIDENCE_DIR"/requests-*.jsonl --runtime "$EVIDENCE_DIR"/runtime-*.jsonl
```

The audit requires one provider access record and a matching application request ID, path and variant for every probe, complete export coverage, and a logged Data API positive control. It rejects unmatched guarded access and any other render or Data API event in the captured deployment. Attribute preparation activity separately to the worker's request IDs. Restore the fixture and verify its original state and gate settings before closing the trial.

Before provisioning a fresh protected preview for the scheduled scenarios, measure consecutive 15-minute slots in an isolated scheduler with a marker for one deliberately skipped worker and its next eligible launch. Retain the scheduled slot, GitHub run creation time and runner start for each. Allow for the wait to the missed or skipped slot and reserve time for runner startup, bundle restore and rendering within the 40-minute scenario limit.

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
