"""equity.calls_ai: the cited summaries and the extracted figures of the stored earnings calls, precomputed through the Batch API
(Spec 02B §5.5-§5.6, §5.9, §13.3, §13.5-§13.6; jobs 2B-11, #174, and 2B-13, #176). The one task of module (c) that spends
(`CLAUDE.md` §6's AI-run rules apply to its `refresh` and `backfill`); the embeddings and the rolling window (§5.4) are after
18 Nov.

**What may spend (30 Dec 2026).** Only the tasks in `config/ai_paid.yaml` are planned and sent: today the extraction and
the tone scores, not the summaries (Anand's one $5 top-up is for reading new calls). A run with no window and no one task
named scores tone for each company's newest call too.

**What it asks for.** Two requests for every published, stored transcript (a call whose event is `stored` and published, not held,
with its document published and chunked, and neither source suppressed): the document the call row points at, never a revised
version registered later (§13.3).
- `call_summary`: for a call that lacks a published summary from the current prompt version. A new prompt version therefore asks
  again for the calls summarised under the old one, and a published summary of the current version is never asked for twice.
  **Only each company's newest call, unless the run names a window (#370; Review 02c F3-04).** A run with no `--since` or
  `--until` (`daily`, `weekly`, `watch`, `refresh`, a backfill without either) asks for the summary of each company's newest
  stored call only: the call the site lists as its latest stored one (`api.earnings_calls.is_latest_stored`: by the quarter's
  end, then the filing time; only calls a visitor can see count). So a new prompt version is no instruction to an unattended
  run to redo the history: on Sunday the `weekly` asks for at most one summary a company. A backfill that names a window keeps
  the old rule, every stored call filed in it, so the history is still summarised on purpose (`summary_scope`). The guidance
  extraction and the tone scores are asked for as before, for every call: the rule is the summary's alone, and it doesn't
  depend on the prompt version.
- `guidance_extraction` (`ft/ai/guidance_extraction.py`, the prompt `config/prompts/guidance_extraction/v1.md`): for a call that
  has neither a published output of the current prompt version nor a draft one marked `no_targets` (a call on which nothing was
  found is final for that version). Its call needs the company's fiscal-year end month (`equity.company`), a call date and its
  stored speaker turns, which every call from 2B-09 has; one without any is named in the `call_guidance` line and not asked for.

A backfill's `--since` and `--until` limit the run to calls filed in that range (a weekly run has none). Each request is sent
through the shared batch steps (`ft/ai/batch.py`: submit, poll for up to 15 minutes, collect, store each billed reply at once,
retry once with a note, then reject with an alert, never resend an unchanged input). Roles don't gate either task (Spec 02B.1
C1, C10): every stored call is summarised and extracted; a role-held call (`unknown_role_share` above `turns.ROLE_HOLD_SHARE`)
may leave a summary list out, and what participants whose role couldn't be read said goes in a third list (the summary) or in the
separate guidance list (`equity.guidance.speaker_role = 'unknown'`), never attributed to management and never scored. One
published output per task and transcript (target: the document; scope `''`); a later one supersedes it.

**Writing the extraction.** A reply that passes the checks and holds at least one item with a verified citation is published
with its citations, and its rows are written in the same transaction: an `equity.guidance` row per target (every row states its
`speaker_role`, set from the turn its quote lies in), an `equity.stated_figure` row per stated figure, and
`equity.earnings_call.guidance_targets` (the management targets shown, duplicates out). A reply with no item in either list (or
every item dropped) stays a draft with `status_reason = 'no_targets'` (the database refuses to publish an output without a
verified citation), sets `guidance_targets = 0` unless the call already has a published output, and shows "No measurable targets
found on this call". Items that fail a check are dropped and counted by reason, never retried; only a reply that isn't the
schema's JSON is retried. No `core.forecast` row is written (that is #177, after 18 Nov). **The rows of a superseded output stay**
(store once, never lose): a reader of `equity.guidance` or `equity.stated_figure` joins `core.ai_output` and takes the published
one, as the `api` views do.

**The summary's route (2B-11c, #301; Anand, 6 Nov 2026).** Prompts v1 to v5 ran on the citations route; **v6 to v9 are the
structured route**: the model returns each bullet as its own sentence plus the passages that state its point, as the schema's JSON
(`config/prompts/call_summary/v6.schema.json`, which v7 to v9 share), and `ft/ai/call_summary.py`'s `check_json` finds each quote in
our copy of the transcript. The stored output, its citations and its checks are the same on both routes. v7 (#178, 8 Nov 2026)
is v6 plus a rule that a guidance verb ("reiterated", "raised", "cut" and the like) is in a bullet only if its quote says so; v8 (the v8 round,
8 Nov 2026) adds four rules (a speaker's hedge stays a hedge, a recalled target is not a fresh expectation, no weight word the
speaker did not use, a cause applies only to the part it was attached to) and a check in code (`ft/ai/call_summary.py`,
`firm_verb_problem`); v9 (#178, the v9 round, 8 Nov 2026) adds three rules (a change announced for a later date
stays in the future, an exclusion stays with its figure, an extent word the speaker used stays) and a second check in code
(`extent_word_problem`); **v11, the current one on this branch (#178, the Opus round, 10 Nov 2026), is v9's text plus the Fable review's
picks, written by Opus 5.5 at effort high** (one passage per claim, five word checks, prompt rules, a closing self-check, the required
lists stated plainly: `ft/ai/call_summary.py`, `MODEL_OF`, `STRICT_FROM`). A call whose summary is a published v5 to v9 (or a v10 of
the Sonnet round, on dev) is asked for again under v11 and keeps that summary unless the v11 reply is published.

**Copied text (2B-11c, #301).** A summary bullet may not carry the transcript's own words: `ft/ai/call_summary.py`'s rule cuts a
copied end off a new reply's bullet before anything is stored, and fails a bullet that copies anywhere else (the usual retry
path). Every run also **re-checks the published summaries of the current prompt version that were stored before the rule**
(their content has no `echo_rule`), with no AI call and no request: a bullet's copied end is cut and the output is
**superseded** by a new one (same prompt version, same citations, `cost_usd` 0, `"recheck": "echo-1"` in its content; the old row
stays as the record), or, if a bullet fails, replaced by a **rejection** with the reason (the call then shows "Summary not
generated yet"), or, if nothing changes, left alone and nothing is written, so a second re-check writes nothing. With `ai=off`
(the workflow leaves the keys out) a run does only this. It honours a backfill's `--since` and `--until`.

**One task only (2B-13b, #302; Anand, 5 Nov 2026).** A backfill can be limited to one of the two tasks: the environment
variable `CALLS_AI_TASK` (the backfill workflow's `calls_ai_task` input) is `both` (the default, and what every other run uses),
`call_summary` or `guidance_extraction`. The limit applies to what a run *asks for* (and to the summaries' re-check, which an
extraction-only run skips); the open batches of an earlier run are still read for both tasks. `--task` was taken by the runner's
task key, so the option has its own name.

**The extraction's re-run (#511, 2B-15d; the #445 pattern, decided by Claude under the standing delegation of 24 Oct 2026; #533,
2B-15f, 14 Nov 2026: the re-run's version is v6, whose replies are checked with `ge.V6_RULES`' rules, and v1's as before).**
`PROMPT_VERSION` keeps `guidance_extraction` at v1 for every scheduled run, so production's weekly asks for nothing new. A
backfill limited to the extraction (`CALLS_AI_TASK=guidance_extraction`) with `CALLS_AI_GUIDANCE_RERUN` (the backfill workflow's
`guidance_rerun` input) set to `all` sends `GUIDANCE_RERUN_VERSION` for each call whose published extraction was made with
another version, and for nothing else: no call without a published extraction, no summary, no tone. `price` does the same
choice and builds the same requests, then sends nothing and needs no key: the `guidance_rerun` check reports the requests,
their estimated input tokens and the worst case (the run estimate's rule: one retry each at the batch price). A re-run reply
supersedes the published output only when it passes every check in code and holds at least one item, as any extraction does
(`_store_guidance`); a reply that finds nothing stays a `no_targets` draft and a rejected one stays rejected, and in both cases
the old output stays published. The old output and its rows stay, superseded (`CLAUDE.md` §3). A call still published at an
earlier round's version (`GUIDANCE_RERUN_EARLIER`: v5 on dev) is taken by the re-run and left alone by every other run. Only the projects in
`GUIDANCE_RERUN_TARGETS` take it: dev, until #533 part 3 adds production with Anand's dated OK. A published or `no_targets`
output of `GUIDANCE_RERUN_VERSION` counts as done for a later run of either version, so neither re-asks it. A batch still open
when the poll ends is collected by a run with the same input (another run would store it as stale).

**The re-run of the calls whose turns changed (#554, 2B-09c; #542's step 8).** A call is asked for again only when it lacks a
published output of the current prompt version, so a change to a call's turns or roles (#542, PR #551: an inline generic label
opens a turn) reaches no output already published on it. A backfill limited to one task (`CALLS_AI_TASK`: `call_summary`,
`guidance_extraction` or `call_tone`) with `CALLS_AI_TURNS_RERUN` (the backfill workflow's `turns_rerun` input) set to `all` asks
again, at the task's current prompt version, for each call whose published output of that version was made from another input
than the one the call gives now: the request built from the call as it is now (and its retry, where the stored first attempt was
retried with a note: `_next_step`) has another `input_sha256` than the output's (`_turns_choice`). Every request reads the turns
(the extraction's and the structured summary's marker lines, the citations route's roster, the tone's management passages), so a
call whose turns didn't change builds the same request and is never chosen. A call with no published output of the version is
looked at through its final outputs of that version, a `no_targets` draft or a rejection, and is chosen when none of them was made
from an input the call gives now (Anand, 15 Nov 2026, about 19:10 IST: the three extractions that found nothing and NTPC's newest
call's summary, rejected twice, on the calls #542 changed); a reply that passes then publishes, superseding an older version's
output if the call shows one. Counted and never chosen: an output of another version (dev's extractions are v6, #533), an output
with no input hash, a call that can't be asked for now (no longer eligible, no turns, a role-held call's tone). A run in which
every output of the version looked at would be chosen is refused before
anything is sent: that is a changed prompt file or request format, which changes every input, not turns (decided by Claude under
the standing delegation of 24 Oct 2026; the alternative, sending them, would re-ask calls whose turns didn't change). Refused
too, before anything is sent: any workflow but a backfill, a run not limited to one task, and a run with #511's re-run or a tone
set. `price` makes the same choice and builds the same requests, then sends nothing and needs no key. A reply supersedes the
published output only when it passes every check (an extraction's: and holds an item), as any reply does; otherwise the old
output stays published, and its rows with it. Dev and production both take it (production on Anand's dated OK on its price).

**The re-ask of a summary rejected by hand (#621, 2B-11d; Anand's yes to night queue #649, 24 Dec 2026, is his answer to its
step 2).** A published output is frozen, so a summary Anand rejected by hand (`status_reason` starting "Rejected by Anand": outputs
2171 and 2249, each a bullet the copied-text rule had cut to a stub) leaves its call with "Summary not generated yet", and nothing
asks for it again: its request is answered, and an unchanged input is never resent. A backfill limited to the summary
(`CALLS_AI_TASK=call_summary`) with `CALLS_AI_REASK_REJECTED` set to `all` asks
again, at the current prompt version, for each call that has a v11 summary rejected by hand and no published v11 summary, and for
no other call. The request carries a note naming the newest such output and its reason (`reask_note`), so its input differs from
the answered one in a recorded way and "never resend an unchanged input" still holds. A summary only the code rejected is never
chosen, and a re-ask is asked at most as often as any request (a first attempt and one retry): once both are answered, the call
isn't sent again by this path, whatever their outcome (decided by Claude under the standing delegation of 24 Oct 2026; the
alternative, "the newest output is the hand rejection", would also drop a re-ask's own retry). Off unless a run names it; refused
before anything is sent in any other workflow, in a run not limited to the summary, and with #511's or #554's re-run or a tone set.
`price` chooses and prices the same requests and sends nothing. A reply is published only when it passes every check, #613's
included; otherwise the call keeps no summary. Production's run needs Anand's dated OK on its price. The backfill workflow's input
for it is `reask_rejected`.

**Limits (§5.5).** A transcript whose request is estimated above 60,000 tokens is skipped with a warning naming it
(`calls_too_long`); the wrapper itself refuses anything over 100,000.

**A run over the $5 run limit sends what fits (#373, 2B-15c; Anand's option 1, 17 Nov 2026, 21:28 IST).** The run estimate is
each new target's worst case (its request and a retry, at full `max_tokens` and the batch price; about $0.42 to $0.48 a v11
summary). Where `policy.ai_batch` sends nothing when the total passes `RUN_LIMIT_USD`, this task (`partial_send`) sends the
longest prefix that fits, in a fixed order (`_send_order`): the guidance extractions first, then the summaries, then the tone
scores, then the retries (a target's second attempt in a later run); each group newest filing first. The rest get the outcome
`budget`; they still lack an output, so the next run takes them, and a busy results week drains over a few weekly runs with
no one splitting the backlog by hand. A run's own retries (already in its estimate) still go. A run within the limit keeps its
own order (filing order), as before; the send order is for a run over it. The order of the checks is unchanged (AI available,
then the run estimate, then the monthly switch, request by request), and no run sends more than $5 of worst case. When the monthly switch (`ai_monthly_budget_usd`) is lower than what is left of the run limit, it is
what stops sending: the `ai_spend` check names which stop left how many targets (`stopped_by`, `waiting_run_limit`,
`waiting_monthly_switch`, `sent_requests`), and each alert raised (`ai_run_estimate`, `ai_budget:<month>`) gives its own counts.

**Session readings (30 Dec 2026).** Before anything is asked of the API, a run stores the readings a Claude session made
(`config/readings/`, `ft/ai/readings.py`, `config/readings.yaml`: which tasks load on which project), so a call they answer
is never paid for. With no paid budget (`ai_monthly_budget_usd` 0) the budget alerts are replaced by one that says how many
calls wait to be read (`calls_waiting:<newest document>`), which reaches the admin's phone.

**Degrade (S2, #197).** With no key, a refused key, no credit, or `ai=off` (the workflow leaves the key out),
`AIUnavailable` is caught before anything is sent and between requests: every target without an outcome is skipped ("skipped:
AI unavailable", the `ai_available` warning and one alert a month), nothing new is published, every stored reply and every
published output stays, and the run is green. A call without a summary then shows "Summary not generated yet" (§13.3).

Checks, B blocking, W warning:
- (B) `outputs_stored`: each summary published in this run is on its transcript, has every bullet cited, and each bullet's
  citations are verified and inside the published text;
- (B) `citation_roles`: the role rules, run again on what is stored (the output's citations against `equity.call_turn`);
- (B) `echo_clean`: the re-check's summaries and the summaries published in this run, read back from the database against their
  transcripts: no published bullet holds a verbatim run over `MAX_ECHO_CHARS` characters (its detail names the longest run left);
- (W) `echo_recheck`: what the re-check found and wrote (counts, bullets cut and failed by list, the calls that lost their
  summary by company and quarter); a warning when a call lost its summary or a transcript couldn't be read back whole;
- (B) `guidance_stored`: each extraction stored in this run has its citations and its rows, one each per item (or, with no item,
  is a `no_targets` draft with no row), and the call's `guidance_targets` is the count of its management targets shown;
- (B) `guidance_items`: each stored row again, against the transcript: its span is at most 400 code points and inside one turn
  whose role is the row's `speaker_role` (a stated figure's: management), a row of the separate list passes the content test,
  and its figures are in its quote;
- (W) `guidance_dropped_<reason>`: items dropped, one line per reason (the four of Spec 02B.1 C3 always; the others when
  there are any);
- (W) `citation_integrity`: no reply finally rejected in this run, and the month's rejected share under 10% (Arch 03 §1.9);
- (W) `calls_too_long`: transcripts skipped for their length, named;
- (W) `ai_spend`, `ai_available`, `batches`: as `policy.ai_batch`'s;
- (W) `session_readings`: readings stored, and those left out (a file refused, a transcript that isn't the one read, a quote
  not found, a reply of the wrong shape);
- (W) `call_summaries`, `call_guidance`: what the run found and did (counts; always pass).
- (W) `guidance_rerun`: on a re-run of the extraction (#511), the outputs it chose by id, and its price or its outcomes.
- (W) `turns_rerun`: on a re-run of the calls whose turns changed (#554), the outputs it chose (ids and event slugs; those of calls
  with no published output of the version also apart), what it left and why, and its price or its outcomes; blocking when the run
  was refused (every output of the version would have been chosen).
- (W) `reask_rejected`: on a re-ask of the summaries rejected by hand (#621), the calls it chose with the rejected output each
  names, the calls it couldn't ask for, and its price or its outcomes.
"""
from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from ft.ai import batch, paid, readings, summaries
from ft.ai import call_summary as cs
from ft.ai import call_tone as ct
from ft.ai import guidance_extraction as ge
from ft.ai.batch import (
    BATCH_POLL_SECONDS,
    BatchSteps,
    Call,
    RunState,
    batches_check,
    spend_alerts,
    spend_check,
)
from ft.ai.call_summary import CallDoc, Turn
from ft.ai.client import Reply, Request, Usage, load_prompt, load_schema
from ft.ai.guidance_extraction import Metrics
from ft.equity.calls.turns import ROLE_HOLD_SHARE
from ft.equity.guard import equity_due
from ft.jobs.due import Due
from ft.jobs.runner import Alert, Check, Context, Task
from ft.jobs.tasks import register
from ft.jobs.tasks.ai_batch import AI_REASONS, INTEGRITY_LIMIT, INTEGRITY_MIN_TARGETS

# call_summary v11 runs on Opus 5.5 at effort high (ft/ai/call_summary.py, MODEL_OF), about 40 times Haiku's price
# (config/ai_prices.yaml). Anand decided on 10 Nov 2026, 19:09 IST that the summaries ship as labelled paraphrases with their
# quotes in view (#178), so v11 is merged to main (#370 part 2a, with his OK in the session, 11 Nov 2026). A run with no date
# window asks for each company's newest call only (#370, `summary_scope`), and §7's $5 run estimate still holds about 10 calls a run
# (a run with more sends what fits and leaves the rest to the next: #373, `partial_send`).
# call_tone v3 on Haiku 5.5 passed the tone gate's second round (#175; 10 Nov 2026: 25 of 30 on earnings_tone_2, no reversals), so
# it is the tone prompt. v1 (Haiku) and v2 (v1's text on Sonnet) failed the first set; v4 and v5 (v3's text on Sonnet and Opus) were
# never needed. A tone run is still opt-in (CALLS_AI_TASK=call_tone): no scheduled run asks for tone.
PROMPT_VERSION = {cs.TASK: "v11", ge.TASK: "v1", ct.TASK: "v3"}
IST = "Asia/Kolkata"
SHOWN = 12
GUIDANCE_RERUN_VERSION = "v6"       # #533 (2B-15f): the round's version, sent only by the re-run (module docstring); #511's was v5
GUIDANCE_RERUN_EARLIER = ("v5",)    # earlier rounds' versions: dev still holds published v5 outputs (`_calls`, `ge_done`)
GUIDANCE_RERUN_ENV = "CALLS_AI_GUIDANCE_RERUN"   # empty or 'none' (the default) | 'price' | 'all'
GUIDANCE_RERUN_TARGETS = ("dev",)   # #533 part 3 adds 'production', with Anand's dated OK on its price
TURNS_RERUN_ENV = "CALLS_AI_TURNS_RERUN"   # empty or 'none' (the default) | 'price' | 'all': the calls whose turns changed (#554)
REASK_ENV = "CALLS_AI_REASK_REJECTED"   # empty or 'none' (the default) | 'price' | 'all': the summaries rejected by hand (#621)
REASK_FROM = "Rejected by Anand"     # how a hand rejection's `status_reason` starts (#185, #542: outputs 2171 and 2249)
ONLY_ENV = "CALLS_AI_TASK"            # both (the default) | call_summary | guidance_extraction | call_tone: limits what a run asks for (#302)
TONE_SET_ENV = "CALLS_AI_TONE_SET"    # empty (the default) | earnings_tone: a tone-only run limited to that evaluation set's calls (#175)
_SETS_DIR = Path(__file__).resolve().parents[4] / "config" / "eval" / "sets"
TONE_SETS = {name: _SETS_DIR / f"{name}_items.json" for name in ("earnings_tone", "earnings_tone_2")}


NEWEST, ALL = "newest", "all"         # which calls a run asks a summary for (#370): `summary_scope`


def summary_scope(since: date | None, until: date | None) -> str:
    """Which calls a run asks a `call_summary` for (#370; Review 02c F3-04; decided by Claude under the standing delegation of
    24 Oct 2026, the alternative being an `ops.setting`): `all`, every stored call lacking a published summary of the current
    prompt version, only when the run names a window (a backfill's `--since` or `--until`); otherwise `newest`, each company's
    newest stored call. In code, not a setting: no migration and nothing to flip. No run can name calls today (`refresh` and
    `backfill` have no such input; the task's `scope` is the tests' filter on the data), so the window is the one way to ask
    for the history; an input naming calls, if one is added, should join it."""
    return ALL if since is not None or until is not None else NEWEST


def only_task(env=None) -> str | None:
    """The one task a run is limited to, or None for both. A bad value stops the run before anything is sent."""
    v = ((os.environ if env is None else env).get(ONLY_ENV) or "both").strip()
    if v not in ("both", cs.TASK, ge.TASK, ct.TASK):
        raise ValueError(f"{ONLY_ENV} must be both, {cs.TASK} or {ge.TASK} (or {ct.TASK}), not {v!r}")
    return None if v == "both" else v


def guidance_rerun(workflow: str, target: str, only: str | None, env=None) -> str | None:
    """The extraction's re-run a run asks for (`CALLS_AI_GUIDANCE_RERUN`, #511): None for none (empty or 'none', what every
    scheduled run has), 'price' (choose and price, send nothing) or 'all'. Given to any workflow but a backfill, to a run not
    limited to the extraction, or on a project outside `GUIDANCE_RERUN_TARGETS`, it stops the run before anything is sent."""
    v = ((os.environ if env is None else env).get(GUIDANCE_RERUN_ENV) or "").strip()
    if v in ("", "none"):
        return None
    if v not in ("price", "all"):
        raise ValueError(f"{GUIDANCE_RERUN_ENV} must be none, price or all, not {v!r}")
    if workflow != "backfill":
        raise ValueError(f"{GUIDANCE_RERUN_ENV}: the re-run of {ge.TASK} runs only in a backfill, not {workflow!r}")
    if only != ge.TASK:
        raise ValueError(f"{GUIDANCE_RERUN_ENV} needs {ONLY_ENV}={ge.TASK}")
    if target not in GUIDANCE_RERUN_TARGETS:
        raise ValueError(f"{GUIDANCE_RERUN_ENV}: the re-run to {GUIDANCE_RERUN_VERSION} runs on "
                         f"{', '.join(GUIDANCE_RERUN_TARGETS)} only, not {target!r} (#533 part 3)")
    return v


def turns_rerun(workflow: str, only: str | None, env=None) -> str | None:
    """The re-run of the calls whose turns changed (`CALLS_AI_TURNS_RERUN`, #554): None for none (empty or 'none', what every
    scheduled run has), 'price' (choose and price, send nothing) or 'all'. Given to any workflow but a backfill, to a run not
    limited to one task, or together with #511's re-run or a tone set, it stops the run before anything is sent. Any project
    takes it: it sends the task's current prompt version, so no prompt changes (production's run needs Anand's dated OK)."""
    e = os.environ if env is None else env
    v = (e.get(TURNS_RERUN_ENV) or "").strip()
    if v in ("", "none"):
        return None
    if v not in ("price", "all"):
        raise ValueError(f"{TURNS_RERUN_ENV} must be none, price or all, not {v!r}")
    if workflow != "backfill":
        raise ValueError(f"{TURNS_RERUN_ENV}: the re-run of the calls whose turns changed runs only in a backfill, not {workflow!r}")
    if only is None:
        raise ValueError(f"{TURNS_RERUN_ENV} needs {ONLY_ENV} set to one task: {cs.TASK}, {ge.TASK} or {ct.TASK}")
    if (e.get(GUIDANCE_RERUN_ENV) or "").strip() not in ("", "none"):
        raise ValueError(f"{TURNS_RERUN_ENV} and {GUIDANCE_RERUN_ENV} don't run together: one asks the current version again, "
                         f"the other {GUIDANCE_RERUN_VERSION}")
    if (e.get(TONE_SET_ENV) or "").strip():
        raise ValueError(f"{TURNS_RERUN_ENV} and {TONE_SET_ENV} don't run together: the re-run chooses its own calls")
    return v


def reask_rejected(workflow: str, only: str | None, env=None) -> str | None:
    """The re-ask of the summaries rejected by hand (`CALLS_AI_REASK_REJECTED`, #621): None for none (empty or 'none', what every
    scheduled run has), 'price' (choose and price, send nothing) or 'all'. Given to any workflow but a backfill, to a run not
    limited to the summary, or together with #511's or #554's re-run or a tone set, it stops the run before anything is sent."""
    e = os.environ if env is None else env
    v = (e.get(REASK_ENV) or "").strip()
    if v in ("", "none"):
        return None
    if v not in ("price", "all"):
        raise ValueError(f"{REASK_ENV} must be none, price or all, not {v!r}")
    if workflow != "backfill":
        raise ValueError(f"{REASK_ENV}: the re-ask of the summaries rejected by hand runs only in a backfill, not {workflow!r}")
    if only != cs.TASK:
        raise ValueError(f"{REASK_ENV} needs {ONLY_ENV}={cs.TASK}")
    for other in (GUIDANCE_RERUN_ENV, TURNS_RERUN_ENV):
        if (e.get(other) or "").strip() not in ("", "none"):
            raise ValueError(f"{REASK_ENV} and {other} don't run together: each chooses its own calls")
    if (e.get(TONE_SET_ENV) or "").strip():
        raise ValueError(f"{REASK_ENV} and {TONE_SET_ENV} don't run together: each chooses its own calls")
    return v


def reask_note(output_id: int, reason: str) -> str:
    """The re-ask's note (#621): the rejected output and why, in the request, so its input differs from the answered one."""
    return (f"an earlier summary of this call (output {output_id}) was published and then rejected by hand on review. "
            f"The reviewer's reason: {reason.strip()}")


def tone_set_documents(only: str | None, target: str, env=None) -> list[int] | None:
    """The documents of the evaluation set a tone-only run is limited to (`CALLS_AI_TONE_SET`; #175, the tone gate's Sonnet round),
    or None for no limit. The set's items name their chunks, so its calls are the documents those chunks are in. A value other than
    a known set, one given to a run that isn't limited to `call_tone`, or one given to a run on any project but dev (the set holds
    dev's document ids: Review 02a F1-03) stops the run before anything is sent."""
    v = ((os.environ if env is None else env).get(TONE_SET_ENV) or "").strip()
    if not v:
        return None
    if v not in TONE_SETS:
        raise ValueError(f"{TONE_SET_ENV} must be empty or one of {sorted(TONE_SETS)}, not {v!r}")
    if only != ct.TASK:
        raise ValueError(f"{TONE_SET_ENV} limits a tone run: it needs {ONLY_ENV}={ct.TASK}")
    if target != "dev":
        raise ValueError(f"{TONE_SET_ENV}: the set holds dev's document ids, so it runs on dev only, not {target!r}")
    ids = sorted({int(i["document_id"]) for i in json.loads(TONE_SETS[v].read_text(encoding="utf-8"))["items"]})
    if not ids:
        raise ValueError(f"{TONE_SET_ENV}={v}: the set has no items")
    return ids


def _names(items: list[str]) -> str:
    return "; ".join(items[:SHOWN]) + (f"; and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


@dataclass
class Work:
    """One target: the summary, or the extracted figures, of one stored call."""
    task: str
    call: CallDoc
    slug: str                         # the call's event slug, for the checks' messages
    event_id: int = 0                 # the call's event and its company: the extraction's rows
    entity_id: int = 0
    schema: dict | None = None        # the JSON schema of a request on the json route: the extraction's, or the summary's (v6 on)
    metrics: Metrics | None = None    # the extraction's metric map and switch
    passages: tuple = ()              # the tone request's management passages (`ft.ai.call_tone.Passage`)
    filed: date | None = None         # the day the transcript was filed (IST): a partial send's order, newest first (#373)
    reask: str | None = None          # a summary's re-ask note (#621, `reask_note`): part of every request built for it

    @property
    def target(self) -> str:
        return f"{self.task}:doc-{self.call.document_id}"

    @property
    def document_id(self) -> int:
        return self.call.document_id

    def request(self, prompt, note: str | None = None) -> Request:
        if self.task == ge.TASK:
            return ge.guidance_request(self.call, prompt, self.schema, note=note)
        if self.task == ct.TASK:
            return ct.tone_request(self.call, self.passages, prompt, self.schema, note=note)
        if self.reask:                                    # #621: the re-ask's note, and a retry's after it
            note = self.reask if not note else f"{self.reask}\nThen this answer couldn't be published either: {note}"
        return cs.call_summary_request(self.call, prompt, note=note, schema=self.schema)

    def check(self, req: Request, reply: Reply, *, session_reading: bool = False):
        if self.task == ge.TASK:
            return ge.check(ge.answer_of(reply), self.call, self.metrics, version=req.prompt.version,
                            session_reading=session_reading)
        if self.task == ct.TASK:
            return ct.check(ct.answer_of(reply), self.passages)
        if req.spec.route == "json":                      # the summary's structured route (prompts from v6)
            return cs.check_json(cs.answer_of(reply), self.call, version=req.prompt.version)
        return cs.check(reply, req.sources, self.call.turns, role_held=self.call.role_held)


@dataclass
class Fetched(RunState):
    """The batch steps' run state (`ft.ai.batch.RunState`) and what is this task's own."""
    wanted: int = 0                                          # calls that lacked a published summary at the start
    wanted_guidance: int = 0                                 # calls that lacked their extraction at the start
    not_paid: list[str] = field(default_factory=list)        # tasks asked of this run that may not spend (ai_paid.yaml)
    no_guidance: list[str] = field(default_factory=list)     # calls that can't be extracted (no month, date or turns): slugs
    too_big: list[tuple[Work, int]] = field(default_factory=list)   # skipped for their length: (work, estimated tokens)
    since: date | None = None                                # the run's range (a backfill), for the re-check of stored summaries
    until: date | None = None
    only: str | None = None                                  # the one task this run asks for (None: both), #302
    summaries: str = ALL                                     # which calls it asks a summary for: NEWEST or ALL (#370)
    rerun: str | None = None                                 # the extraction's re-run (#511): None, 'price' or 'all'
    rerun_record: dict | None = None                         # what the re-run chose and priced (ids and counts only)
    turns: str | None = None                                 # the re-run of the calls whose turns changed (#554): None, 'price' or 'all'
    turns_record: dict | None = None                         # what it chose, left and priced (ids, slugs and counts only)
    reask: str | None = None                                 # the re-ask of the summaries rejected by hand (#621): None, 'price' or 'all'
    reask_record: dict | None = None                         # what it chose, left and priced (ids, slugs and counts only)
    readings_record: dict | None = None                      # the session readings looked at (file names, slugs, counts)


@dataclass
class EchoRun:
    """What one run's re-check of the stored summaries found and wrote (`EquityCallsAi._echo_recheck`)."""
    looked: int = 0                                          # published summaries of the current version without the stamp
    unchanged: int = 0
    superseded: int = 0                                      # re-written with their copied ends cut
    rejected: int = 0                                        # replaced by a rejection: a bullet failed
    cut: Counter = field(default_factory=Counter)            # bullets cut, by list
    failed: Counter = field(default_factory=Counter)         # bullets that failed, by list
    unclean: int = 0                                         # cut bullets whose lead-in doesn't end at a clause end
    reasons: Counter = field(default_factory=Counter)        # failures by reason, up to its first bracket
    lost: list[str] = field(default_factory=list)            # the calls that lost their summary: 'company quarter'
    unreadable: list[str] = field(default_factory=list)      # calls whose transcript couldn't be read back whole
    docs: list[int] = field(default_factory=list)            # the transcripts looked at (`echo_clean` reads them back)

    @property
    def written(self) -> int:
        return self.superseded + self.rejected


def state(o) -> str:
    """An outcome's state for the counts: an extraction that found nothing is `no_targets`, not `published`."""
    if o.status == "published" and o.work.task == ge.TASK and all(c.checked.empty for c in o.calls if c.ok):
        return "no_targets"
    return o.status


@register
class EquityCallsAi(BatchSteps, Task):
    key = "equity.calls_ai"
    requires = "equity.earnings_call"
    # `scope` (tests: only the calls with these event slugs), `claude`, `sleep` and `monotonic` (tests inject) are
    # `BatchSteps`'.
    partial_send = True                   # #373: a run over the $5 run limit sends what fits (`_send_order`), not nothing

    def __init__(self):
        self._last: Fetched | None = None
        self._echo = EchoRun()
        self._ge_version: str | None = None    # the extraction's version this run asks for: the re-run's, or PROMPT_VERSION's

    def ge_version(self) -> str:
        return self._ge_version or PROMPT_VERSION.get(ge.TASK, "")

    def due(self, db, workflow: str, now=None) -> Due:
        return equity_due(db, self.key, workflow, super().due(db, workflow, now), requires=self.requires)

    def _send_order(self, w: Work, step) -> tuple:
        """A partial send's order (#373; Anand's option 1, 17 Nov 2026): first attempts before retries (a target's next attempt
        after a reply rejected in an earlier run); within each, the guidance extractions (cheap, and they feed guidance against
        delivery), then the summaries, then the tone scores (a tone run is opt-in and runs alone, so it never shares a run with
        the other two); each newest filing first (the IST day the transcript was filed, else the call's day; then the newer
        event)."""
        day = w.filed or w.call.day
        return (step.attempt > 1, {ge.TASK: 0, cs.TASK: 1}.get(w.task, 2), -(day.toordinal() if day else 0), -w.event_id,
                w.document_id)

    def _scoped_documents(self) -> tuple[str, list] | None:
        if self.scope is None:
            return None
        return ("""select ec.transcript_document_id from equity.earnings_call ec join core.event e on e.id = ec.event_id
                    where e.slug = any(%s)""", [sorted(self.scope)])

    # ------------------------------------------------------------------ reading what's there
    metrics: Metrics | None = None        # tests inject; otherwise config/equity/guidance_metrics.yaml, read at each run

    def _calls(self, db, *, doc_ids: list[int] | None = None, lacking: bool = True,
               since: date | None = None, until: date | None = None, skipped: list[str] | None = None,
               tone: bool = True, newest_only: bool = False, tone_newest_only: bool = False) -> list[Work]:
        """The stored calls as targets, a summary and an extraction each. `lacking`: only those without a published summary, or
        without an extraction (published, or a draft that found nothing) from the current prompt version (what to ask for);
        otherwise every call that could be asked for (a late result looks its target up so). `skipped` collects the slugs of
        the calls that can't be extracted. `tone`: also the tone targets (`call_tone`, a published output of the current
        prompt version lacking); `fetch` passes it only for a run limited to that task, so no other run reads the chunks.
        `newest_only` (#370, `summary_scope`): with `lacking`, a summary only for each company's newest stored call; the
        extraction and tone targets are unchanged. `tone_newest_only`: the same limit for tone (a scheduled run, so tone's
        older, never-scored calls aren't paid for unasked). Without `lacking` it changes nothing, so a late result for an older call
        (a backfill's batch collected by the next `weekly`) still finds its target."""
        where = ["ev.status = 'stored'", "ev.is_published", "ec.status_reason is null", "d.is_published",
                 "d.chunked_at is not null", "(es.id is null or not es.is_suppressed)", "not ds.is_suppressed", "n.market = 'IN'"]
        guidance = ge.TASK in PROMPT_VERSION            # a task with no prompt version listed isn't asked for
        tone = tone and ct.TASK in PROMPT_VERSION
        newest_only = newest_only and lacking
        # The extraction is done for a call with a published (or `no_targets`) output of the version this run asks for, or of the
        # re-run's version (#511: a call re-run to it is never asked again by a run of the older version). An earlier round's
        # version counts as done too, except for the re-run itself, which is what takes such a call to the current version
        # (#533: without this an ordinary run on dev would ask v1 again for every call still published at v5).
        earlier = () if self._ge_version else GUIDANCE_RERUN_EARLIER
        ge_done = sorted({self.ge_version(), GUIDANCE_RERUN_VERSION, *earlier}) if guidance else [""]
        args: list = [PROMPT_VERSION[cs.TASK], ge_done, PROMPT_VERSION.get(ct.TASK, "")]   # the lateral's placeholders come first
        if lacking:
            summarised = "(f.has_summary or not f.is_newest)" if newest_only else "f.has_summary"   # nothing to ask on an older call
            done = f"{summarised} and f.has_extraction" if guidance else summarised
            where.append(f"not ({done} and f.has_tone)" if tone else f"not ({done})")
        if doc_ids is not None:
            where.append("d.id = any(%s)"); args.append(doc_ids)
        elif self.scope is not None:
            where.append("ev.slug = any(%s)"); args.append(sorted(self.scope))
        if since is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date >= %s"); args.append(since)
        if until is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date <= %s"); args.append(until)
        rows = db.execute(
            f"""select ec.event_id, ev.slug, ec.fiscal_label, ec.call_date, (ec.filed_at at time zone '{IST}')::date,
                       d.id, d.char_count, n.name, ec.unknown_role_share,
                       (select string_agg(c.body, '' order by c.chunk_no) from core.chunk c where c.document_id = d.id),
                       ec.entity_id, co.fy_end_month, f.has_summary, f.has_extraction, f.has_tone, f.is_newest
                  from equity.earnings_call ec
                  join core.event ev on ev.id = ec.event_id
                  join core.document d on d.id = ec.transcript_document_id
                  join core.entity n on n.id = ec.entity_id
                  left join equity.company co on co.entity_id = ec.entity_id
                  left join core.source es on es.id = ev.source_id
                  join core.source ds on ds.id = d.source_id
                  cross join lateral (
                    select exists (select 1 from core.ai_output o where o.task = 'call_summary' and o.document_id = d.id
                                      and o.status = 'published' and o.prompt_version = %s) as has_summary,
                           exists (select 1 from core.ai_output o where o.task = 'guidance_extraction' and o.document_id = d.id
                                      and o.prompt_version = any(%s)
                                      and (o.status = 'published' or (o.status = 'draft' and o.status_reason = 'no_targets')))
                             as has_extraction,
                           exists (select 1 from core.ai_output o where o.task = 'call_tone' and o.document_id = d.id
                                      and o.status = 'published' and o.prompt_version = %s) as has_tone,
                           -- #370: the newest stored call of the company, as the site orders its calls (is_latest_stored
                           -- in api.earnings_calls: quarter end, then filing time, then event; only calls a visitor can see)
                           coalesce(ec.event_id = (
                             select ec2.event_id from equity.earnings_call ec2
                               join core.event ev2 on ev2.id = ec2.event_id
                               join core.source es2 on es2.id = ev2.source_id and not es2.is_suppressed
                               left join core.document d2 on d2.id = ec2.transcript_document_id
                               left join core.source ds2 on ds2.id = d2.source_id
                              where ec2.entity_id = ec.entity_id and ev2.status = 'stored' and ev2.is_published
                                and (ec2.transcript_document_id is null
                                     or (d2.is_published and ds2.id is not null and not ds2.is_suppressed))
                              order by ec2.period_end desc nulls last, ec2.filed_at desc, ec2.event_id desc
                              limit 1), false) as is_newest) f
                 where {' and '.join(where)}
                 order by ec.filed_at, ec.event_id""", args).fetchall()
        turns: dict[int, list[Turn]] = {}
        if rows:
            for did, no, a, b, speaker, role, section in db.execute(
                    """select document_id, turn_no, char_start, char_end, speaker, role, section from equity.call_turn
                        where document_id = any(%s) order by document_id, turn_no""", ([r[5] for r in rows],)).fetchall():
                turns.setdefault(did, []).append(Turn(no, a, b, speaker, role, section))
        chunks: dict[int, list[ct.Chunk]] = {}
        if rows and tone:
            for did, no, a, b in db.execute(
                    "select document_id, chunk_no, char_start, char_end from core.chunk where document_id = any(%s) order by 1, 2",
                    ([r[5] for r in rows],)).fetchall():
                chunks.setdefault(did, []).append(ct.Chunk(no, a, b))
        tone_schema = load_schema(ct.TASK, PROMPT_VERSION[ct.TASK]) if tone else None
        metrics = self.metrics or ge.load_metrics()
        schema = load_schema(ge.TASK, self.ge_version()) if guidance else None
        summary_schema = (load_schema(cs.TASK, PROMPT_VERSION[cs.TASK])
                          if cs.route_of(PROMPT_VERSION[cs.TASK]) == "json" else None)     # v1-v5 have none
        out = []
        for (event_id, slug, label, call_date, filed, did, chars, company, share, text, entity_id, fy_end, has_s, has_x, has_t,
             newest) in rows:
            if text is None or len(text) != chars:
                continue                                       # the database refuses this at commit; never send it
            title = f"{company} · {label or 'earnings call'} transcript"
            held = share is not None and float(share) > ROLE_HOLD_SHARE         # strictly greater, as the rules and the views
            call = CallDoc(did, text, title, company, label, call_date or filed, tuple(turns.get(did, ())), held, fy_end)
            if not (lacking and (has_s or (newest_only and not newest))):
                out.append(Work(cs.TASK, call, slug, event_id, entity_id, summary_schema, filed=filed))
            if tone and not held and not (lacking and (has_t or (tone_newest_only and not newest))):
                items = ct.passages(call, chunks.get(did, ()))
                if items:                                  # never for a role-held call (Spec 02B.1); none to score: no request
                    out.append(Work(ct.TASK, call, slug, event_id, entity_id, tone_schema, passages=tuple(items),
                                    filed=filed))
            if not guidance or (lacking and has_x):
                continue
            if call.day is None or fy_end is None or not call.turns:
                if skipped is not None:
                    skipped.append(slug)
                continue
            out.append(Work(ge.TASK, call, slug, event_id, entity_id, schema, metrics, filed=filed))
        return out

    # ------------------------------------------------------------------ fetch (network; outputs stored as they come)
    def fetch(self, ctx: Context) -> Fetched:
        db = ctx.fetcher.db
        f = Fetched("batch", budget=batch.monthly_budget(db), month_spend=batch.month_spend(db), since=ctx.since,
                    until=ctx.until, only=only_task(), summaries=summary_scope(ctx.since, ctx.until))
        f.turns = turns_rerun(ctx.workflow, f.only)                     # None unless a backfill asks for #554's re-run
        f.rerun = guidance_rerun(ctx.workflow, ctx.target, f.only)     # None unless a dev backfill asks for #511's re-run
        f.reask = reask_rejected(ctx.workflow, f.only)                 # None unless a backfill asks for #621's re-ask
        self._ge_version = GUIDANCE_RERUN_VERSION if f.rerun else None
        prompts = {t: load_prompt(t, v) for t, v in PROMPT_VERSION.items()}
        if ge.TASK in prompts:                                          # a task with no prompt version listed isn't asked for
            prompts[ge.TASK] = load_prompt(ge.TASK, self.ge_version())
        doc_ids = tone_set_documents(f.only, ctx.target)    # None unless a tone-only run on dev names an evaluation set (#175)
        if f.rerun:
            doc_ids, f.rerun_record = self._rerun_documents(db, ctx.since, ctx.until)
        if f.turns:                                         # #554: the calls whose request changed, at the current version
            works, f.turns_record = self._turns_choice(db, f.only, prompts, ctx.since, ctx.until)
        elif f.reask:                                       # #621: the calls whose summary was rejected by hand
            works, f.reask_record = self._reask_choice(db, ctx.since, ctx.until)
        else:
            # A run with no window and no one task named (the weekly) also scores the tone of each company's newest call.
            scheduled_tone = f.only is None and f.summaries == NEWEST
            works = [w for w in self._calls(db, doc_ids=doc_ids, since=ctx.since, until=ctx.until, skipped=f.no_guidance,
                                            tone=f.only == ct.TASK or scheduled_tone, newest_only=f.summaries == NEWEST,
                                            tone_newest_only=scheduled_tone)
                     if (f.only is None and (w.task != ct.TASK or scheduled_tone)) or f.only == w.task]
        if not (f.rerun == "price" or f.turns == "price" or f.reask == "price"):   # a price sends nothing: price it all
            allowed = paid.paid_tasks()                     # config/ai_paid.yaml: an unpaid task isn't even planned
            f.not_paid = sorted({w.task for w in works if w.task not in allowed})
            works = [w for w in works if w.task in allowed]
        f.wanted = sum(1 for w in works if w.task == cs.TASK)
        f.wanted_guidance = sum(1 for w in works if w.task == ge.TASK)
        for w in works:
            est = w.request(prompts[w.task]).estimated_tokens()
            if est > cs.MAX_ESTIMATED_TOKENS:
                f.too_big.append((w, est))                      # §5.5: skipped with a warning naming it
            else:
                f.targets.append(w)
        if f.rerun == "price":                              # #511: the price of the re-run; nothing is sent, no key is read
            f.rerun_record.update(self._rerun_price(f, prompts))
            return f
        if f.turns == "price":                              # #554: the same, for the calls whose turns changed
            f.turns_record.update(self._rerun_price(f, prompts, f.only))
            return f
        if f.reask == "price":                              # #621: the same, for the summaries rejected by hand
            f.reask_record.update(self._rerun_price(f, prompts, cs.TASK))
            return f
        if not (f.rerun or f.turns or f.reask):             # a session's readings first: what they answer costs nothing
            self._load_readings(ctx, f, prompts)
        # Weekly, refresh and backfill all use the Batch API: submitted, polled for up to 15 minutes, otherwise
        # collected by the next run. The open batches of an earlier run are read first, even with nothing new to ask.
        self._batch_path(ctx, f, prompts, poll=BATCH_POLL_SECONDS)
        return f

    readings_folder: Path | None = None       # tests inject; otherwise config/readings and config/readings.yaml
    readings_settings: Path | None = None

    def _load_readings(self, ctx: Context, f: Fetched, prompts) -> None:
        """Store the session readings (`ft/ai/readings.py`) that answer a target of this run, through the checks and the
        storing a paid reply goes through: the same request, so the same input hash, with the reading model and cost 0.
        Nothing is stored unless the transcript is the one read (its hash), every quote is found and the reply passes: a
        reading that doesn't is named and left, and the file can be fixed and loaded again."""
        files, refused = readings.load(ctx.target, self.readings_folder or readings.FOLDER)
        if not files and not refused:
            return
        allowed = readings.allowed_tasks(ctx.target, self.readings_settings or readings.SETTINGS)
        db = ctx.fetcher.db
        record: dict = {"stored": 0, "refused_files": refused, "text_changed": [], "failed": []}
        f.readings_record = record
        targets = {(w.slug, w.task): w for w in f.targets}
        for doc in files:
            for c in doc["calls"]:
                for task in (t for t in readings.TASKS if t in c and t in allowed):
                    w = targets.get((c["slug"], task))
                    if w is None:                          # answered already, or not asked for in this run
                        continue
                    name = f"{c['slug']} {task} ({doc['file']})"
                    if readings.sha(w.call.text) != c["text_sha256"]:
                        record["text_changed"].append(name)
                        continue
                    plan = self._next_step(db, w, prompts[task])
                    if plan.step is None:
                        continue
                    cid, req, attempt = plan.built[-1]
                    try:
                        answer = readings.unpack(c[task], w.call.text)
                    except readings.Unfound as e:
                        record["failed"].append(f"{name}: {e}")
                        continue
                    reply = Reply(doc["model"], f"session-reading:{doc['file']}", "end_turn", Usage(), Decimal(0),
                                  [SimpleNamespace(type="text", text=json.dumps(answer, ensure_ascii=False))])
                    call = Call(cid, req, attempt, reply=reply)
                    call.checked = w.check(req, reply, session_reading=True)
                    if not call.ok:
                        record["failed"].append(f"{name}: {len(call.reasons())} problems in the reply's shape")
                        continue
                    with db.transaction():
                        if not self._claim(db, w, req, cid):
                            continue
                        db.execute("update ops.ai_request set model = %s where custom_id = %s", (doc["model"], cid))
                        self._store(db, w, call, ctx.task_run_id, None)
                    f.outcome(w, "published").calls.append(call)
                    record["stored"] += 1

    def _rerun_documents(self, db, since: date | None, until: date | None) -> tuple[list[int], dict]:
        """The re-run's calls (#511): those whose published extraction was made with a version other than
        `GUIDANCE_RERUN_VERSION` (within a backfill's window, and the tests' scope), and the record of the choice: ids and
        counts only."""
        where = ["o.task = %s", "o.status = 'published'", "o.scope = ''"]
        args: list = [ge.TASK]
        if self.scope is not None:
            where.append("ev.slug = any(%s)"); args.append(sorted(self.scope))
        if since is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date >= %s"); args.append(since)
        if until is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date <= %s"); args.append(until)
        rows = db.execute(f"""select o.document_id, o.id, o.prompt_version
                                from core.ai_output o
                                join equity.earnings_call ec on ec.transcript_document_id = o.document_id
                                join core.event ev on ev.id = ec.event_id
                               where {' and '.join(where)}
                               order by o.document_id""", args).fetchall()
        older = [(doc_id, out_id, v) for doc_id, out_id, v in rows if v != GUIDANCE_RERUN_VERSION]
        record = {"task": ge.TASK, "version": GUIDANCE_RERUN_VERSION, "published": len(rows), "older": len(older),
                  "older_by_version": dict(sorted(Counter(v for *_, v in older).items())),
                  "outputs": [out_id for _, out_id, _ in older]}
        return [doc_id for doc_id, *_ in older], record

    def _turns_choice(self, db, task: str, prompts, since: date | None, until: date | None) -> tuple[list[Work], dict]:
        """#554's choice: the targets of `task` whose published output of the current prompt version was made from another
        input than the one the call gives now (within a backfill's window, and the tests' scope), and the record of the choice:
        output ids, event slugs and counts only. The input is compared through `_next_step`, which builds the first attempt and,
        where the stored first attempt was retried with a note, the retry: an output published by the retry matches it. An
        output with no input hash is never chosen (nothing shows its input changed).

        A call with no published output of the current version is looked at through its final ones of that version (Anand,
        15 Nov 2026, about 19:10 IST): a `no_targets` draft (an extraction that found nothing) or a rejection. It is chosen
        when none of them was made from an input the call gives now, so a call whose turns didn't change matches its own
        answered requests and is never chosen. If every output looked at would be chosen, none is: the record says why and the
        `turns_rerun` check fails (module docstring)."""
        version = PROMPT_VERSION[task]
        final = ("(o.status = 'published' or (o.prompt_version = %s and (o.status = 'rejected' "
                 "or (o.status = 'draft' and o.status_reason = 'no_targets'))))")
        where = ["o.task = %s", final, "o.scope = ''"]
        args: list = [task, version]
        if self.scope is not None:
            where.append("ev.slug = any(%s)"); args.append(sorted(self.scope))
        if since is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date >= %s"); args.append(since)
        if until is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date <= %s"); args.append(until)
        rows = db.execute(f"""select o.document_id, o.id, o.prompt_version, o.input_sha256, ev.slug, o.status
                                from core.ai_output o
                                join equity.earnings_call ec on ec.transcript_document_id = o.document_id
                                join core.event ev on ev.id = ec.event_id
                               where {' and '.join(where)}
                               order by o.document_id, o.id""", args).fetchall()
        published = [r for r in rows if r[5] == "published"]
        current = [r for r in published if r[2] == version]
        with_current = {r[0] for r in current}
        finals: dict[int, list] = {}                       # a call with no published output of the version: its final ones
        for r in rows:
            if r[5] != "published" and r[0] not in with_current:
                finals.setdefault(r[0], []).append(r)
        works = {w.document_id: w for w in self._calls(db, doc_ids=sorted(with_current | finals.keys()), lacking=False,
                                                       tone=task == ct.TASK) if w.task == task}

        def inputs(w: Work) -> set[bytes]:
            return {req.input_sha256 for _, req, _ in self._next_step(db, w, prompts[task]).built}

        chosen: list[tuple[Work, int]] = []
        unchanged, no_hash, cannot, unpublished = 0, [], [], []
        for doc_id, out_id, _, sha, slug, _ in current:
            w = works.get(doc_id)
            if w is None:                                  # not eligible now, no turns or fiscal-year end, a role-held tone
                cannot.append(f"{slug} (output {out_id})")
            elif sha is None:
                no_hash.append(f"{slug} (output {out_id})")
            elif bytes(sha) in inputs(w):
                unchanged += 1
            else:
                chosen.append((w, out_id))
        for doc_id, outs in finals.items():
            out_id, slug = outs[-1][1], outs[-1][4]        # named by its latest final output
            hashes = {bytes(r[3]) for r in outs if r[3] is not None}
            w = works.get(doc_id)
            if w is None:
                cannot.append(f"{slug} (output {out_id})")
            elif not hashes:
                no_hash.append(f"{slug} (output {out_id})")
            elif hashes & inputs(w):                       # one of its answered requests is the call's input now
                unchanged += 1
            else:
                chosen.append((w, out_id))
                unpublished.append(slug)
        chosen.sort(key=lambda c: c[0].document_id)
        record = {"task": task, "version": version, "published": len(published), "current_version": len(current),
                  "without_published": len(finals),
                  "other_versions": dict(sorted(Counter(r[2] for r in published if r[2] != version).items())),
                  "unchanged": unchanged, "changed": len(chosen), "outputs": [o for _, o in chosen],
                  "calls": [w.slug for w, _ in chosen], "calls_without_published": sorted(unpublished),
                  "cannot_ask": cannot, "no_input_hash": no_hash, "refused": None}
        if chosen and not unchanged:
            record["refused"] = (f"every one of the {len(chosen)} {task} {version} outputs looked at has another "
                                 "input: a changed prompt file or request format, not turns; nothing is sent")
            return [], record
        return [w for w, _ in chosen], record

    def _reask_notes(self, db, doc_ids: list[int] | None = None, since: date | None = None,
                     until: date | None = None) -> dict[int, tuple[int, str, str]]:
        """#621: for each call with a summary of the current version rejected by hand and no published one of that version,
        (the newest such output's id, its note, the call's event slug); within a backfill's window, the tests' scope, or
        `doc_ids` (a late result looking its target up)."""
        version = PROMPT_VERSION[cs.TASK]
        where = ["o.task = %s", "o.prompt_version = %s", "o.scope = ''", "o.status = 'rejected'", "o.status_reason like %s",
                 """not exists (select 1 from core.ai_output p where p.task = o.task and p.document_id = o.document_id
                                   and p.scope = '' and p.status = 'published' and p.prompt_version = o.prompt_version)"""]
        args: list = [cs.TASK, version, REASK_FROM + "%"]
        if doc_ids is not None:
            where.append("o.document_id = any(%s)"); args.append(doc_ids)
        elif self.scope is not None:
            where.append("ev.slug = any(%s)"); args.append(sorted(self.scope))
        if since is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date >= %s"); args.append(since)
        if until is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date <= %s"); args.append(until)
        rows = db.execute(f"""select o.document_id, o.id, o.status_reason, ev.slug
                                from core.ai_output o
                                join equity.earnings_call ec on ec.transcript_document_id = o.document_id
                                join core.event ev on ev.id = ec.event_id
                               where {' and '.join(where)}
                               order by o.document_id, o.id""", args).fetchall()
        return {doc_id: (out_id, reask_note(out_id, reason), slug) for doc_id, out_id, reason, slug in rows}   # the newest wins

    def _reask_choice(self, db, since: date | None, until: date | None) -> tuple[list[Work], dict]:
        """#621's choice: the summary targets of the calls `_reask_notes` names, each carrying its note, and the record of the
        choice: output ids, event slugs and counts only. A call that can't be asked for now (no longer eligible) is named."""
        notes = self._reask_notes(db, since=since, until=until)
        works = {w.document_id: w for w in self._calls(db, doc_ids=sorted(notes), lacking=False, tone=False)
                 if w.task == cs.TASK}
        chosen, cannot = [], []
        for doc_id, (out_id, note, slug) in sorted(notes.items()):
            w = works.get(doc_id)
            if w is None:
                cannot.append(f"{slug} (output {out_id})")
            else:
                chosen.append((replace(w, reask=note), out_id))
        record = {"task": cs.TASK, "version": PROMPT_VERSION[cs.TASK], "rejected_by_hand": len(notes),
                  "outputs": [o for _, o in chosen], "calls": [w.slug for w, _ in chosen], "cannot_ask": cannot}
        return [w for w, _ in chosen], record

    def _rerun_price(self, f: Fetched, prompts, task: str = ge.TASK) -> dict:
        """What the re-run would send, priced by the run estimate's rule (each request's worst case at the batch price, plus a
        retry each at worst), without sending anything. `task`: the extraction for #511's re-run, the run's task for #554's."""
        reqs = [w.request(prompts[w.task]) for w in f.targets if w.task == task]
        worst = sum((self._worst_case(r, batch=True) for r in reqs), Decimal(0))
        return {"mode": "price", "requests": len(reqs), "too_long": len(f.too_big),
                "estimated_input_tokens": sum(r.estimated_tokens() for r in reqs),
                "worst_case_usd": str(worst.quantize(Decimal("0.0001"))),
                "run_estimate_usd": str((2 * worst).quantize(Decimal("0.0001"))),
                "run_limit_usd": str(self.run_limit()), "sent": 0}

    # ------------------------------------------------------------------ storing a billed reply (one transaction)
    def _store(self, tx, w: Work, call: Call, task_run_id: int, retry_note: str | None) -> None:
        """One billed reply: its output, and either its citations and publication (superseding the earlier published
        output: one per task and target, Architecture 01 §1.4) or its rejection; the request's final status."""
        req, reply = call.request, call.reply
        if req.task == ge.TASK:
            return self._store_guidance(tx, w, call, task_run_id, retry_note)
        if req.task == ct.TASK:
            return self._store_tone(tx, w, call, task_run_id, retry_note)
        if call.checked is None:                       # the reply didn't end its turn
            content, body, cites = {"attempt": call.attempt, "stop_reason": reply.stop_reason,
                                    "problems": call.reasons(), "bullets": []}, None, []
        else:
            content, body, cites = summaries.content(call.checked, attempt=call.attempt, reply=reply)
            content["echo_rule"] = cs.ECHO_RULE              # checked under the copied-text rule (the re-check skips it)
        content["message_id"] = reply.message_id
        if retry_note:
            content["retry_note"] = retry_note
        out_id = tx.execute(
            """insert into core.ai_output (task, document_id, content, body, status, model, prompt_key, prompt_version,
                                           input_sha256, input_tokens, output_tokens, cost_usd, task_run_id)
               values (%s, %s, %s, %s, 'draft', %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
            (req.task, w.document_id, json.dumps(content, ensure_ascii=False), body, reply.model, req.prompt.key,
             req.prompt.version, req.input_sha256, reply.usage.prompt_tokens, reply.usage.output, reply.cost_usd,
             task_run_id)).fetchone()[0]
        call.output_id = out_id
        if call.ok:
            with tx.cursor() as cur:
                cur.executemany(
                    """insert into core.ai_citation (ai_output_id, citation_no, claim_path, kind, document_id,
                                                     char_start, char_end, verified)
                       values (%s, %s, %s, 'document_span', %s, %s, %s, true)""",
                    [(out_id, i + 1, path, c.document_id, c.start, c.end) for i, (path, c) in enumerate(cites)])
            tx.execute("""update core.ai_output set status = 'superseded', status_reason = %s
                           where task = %s and document_id = %s and scope = '' and status = 'published' and id <> %s""",
                       (f"superseded by output {out_id}", req.task, w.document_id, out_id))
            tx.execute("update core.ai_output set status = 'published' where id = %s", (out_id,))
            status, reason = "succeeded", None
        else:
            reason = (("retried: " if retry_note else "rejected: ") + "; ".join(call.reasons()))[:1000]
            tx.execute("update core.ai_output set status = 'rejected', status_reason = %s where id = %s", (reason, out_id))
            status = "rejected"
        tx.execute("update ops.ai_request set status = %s, ai_output_id = %s, reject_reason = %s where custom_id = %s",
                   (status, out_id, reason, call.custom_id))

    def _store_tone(self, tx, w: Work, call: Call, task_run_id: int, retry_note: str | None) -> None:
        """One billed tone reply: its output, and either its citations and publication (superseding the earlier published
        output) or its rejection. The call's tone itself is `equity.call_scores`'s, read from the published output."""
        req, reply, checked = call.request, call.reply, call.checked
        if checked is None:                            # the reply didn't end its turn
            content = {"scores": [], "evidence": [], "attempt": call.attempt, "stop_reason": reply.stop_reason,
                       "problems": call.reasons()}
        else:
            content = ct.content(checked, attempt=call.attempt, reply=reply)
        content["message_id"] = reply.message_id
        if retry_note:
            content["retry_note"] = retry_note
        out_id = tx.execute(
            """insert into core.ai_output (task, document_id, content, body, status, model, prompt_key, prompt_version,
                                           input_sha256, input_tokens, output_tokens, cost_usd, task_run_id)
               values (%s, %s, %s, null, 'draft', %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
            (req.task, w.document_id, json.dumps(content, ensure_ascii=False), reply.model, req.prompt.key,
             req.prompt.version, req.input_sha256, reply.usage.prompt_tokens, reply.usage.output, reply.cost_usd,
             task_run_id)).fetchone()[0]
        call.output_id = out_id
        reason = None
        if call.ok:
            with tx.cursor() as cur:
                cur.executemany(
                    """insert into core.ai_citation (ai_output_id, citation_no, claim_path, kind, document_id,
                                                     char_start, char_end, verified)
                       values (%s, %s, %s, 'document_span', %s, %s, %s, true)""",
                    [(out_id, i + 1, path, w.document_id, a, b) for i, (path, (a, b)) in enumerate(checked.citations)])
            tx.execute("""update core.ai_output set status = 'superseded', status_reason = %s
                           where task = %s and document_id = %s and scope = '' and status = 'published' and id <> %s""",
                       (f"superseded by output {out_id}", req.task, w.document_id, out_id))
            tx.execute("update core.ai_output set status = 'published' where id = %s", (out_id,))
            status = "succeeded"
        else:
            reason = (("retried: " if retry_note else "rejected: ") + "; ".join(call.reasons()))[:1000]
            tx.execute("update core.ai_output set status = 'rejected', status_reason = %s where id = %s", (reason, out_id))
            status = "rejected"
        tx.execute("update ops.ai_request set status = %s, ai_output_id = %s, reject_reason = %s where custom_id = %s",
                   (status, out_id, reason, call.custom_id))

    def _store_guidance(self, tx, w: Work, call: Call, task_run_id: int, retry_note: str | None) -> None:
        """One billed extraction reply: its output; then, if it holds an item, its citations, its rows and its publication
        (superseding the earlier published output), or, if it holds none, a draft marked `no_targets`; or its rejection."""
        req, reply, checked = call.request, call.reply, call.checked
        if checked is None:                            # the reply didn't end its turn
            content = {"targets": [], "stated_figures": [], "attempt": call.attempt, "stop_reason": reply.stop_reason,
                       "problems": call.reasons()}
        else:
            content = ge.content(checked, attempt=call.attempt, reply=reply, metrics=w.metrics)
        content["message_id"] = reply.message_id
        if retry_note:
            content["retry_note"] = retry_note
        out_id = tx.execute(
            """insert into core.ai_output (task, document_id, content, body, status, model, prompt_key, prompt_version,
                                           input_sha256, input_tokens, output_tokens, cost_usd, task_run_id)
               values (%s, %s, %s, null, 'draft', %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
            (req.task, w.document_id, json.dumps(content, ensure_ascii=False), reply.model, req.prompt.key,
             req.prompt.version, req.input_sha256, reply.usage.prompt_tokens, reply.usage.output, reply.cost_usd,
             task_run_id)).fetchone()[0]
        call.output_id = out_id
        reason = None
        if call.ok and not checked.empty:
            with tx.cursor() as cur:
                cur.executemany(
                    """insert into core.ai_citation (ai_output_id, citation_no, claim_path, kind, document_id,
                                                     char_start, char_end, verified)
                       values (%s, %s, %s, 'document_span', %s, %s, %s, true)""",
                    [(out_id, i + 1, path, c.document_id, c.start, c.end) for i, (path, c) in enumerate(checked.citations)])
            self._insert_items(tx, w, out_id, checked)
            tx.execute("""update core.ai_output set status = 'superseded', status_reason = %s
                           where task = %s and document_id = %s and scope = '' and status = 'published' and id <> %s""",
                       (f"superseded by output {out_id}", req.task, w.document_id, out_id))
            tx.execute("update core.ai_output set status = 'published' where id = %s", (out_id,))
            tx.execute("update equity.earnings_call set guidance_targets = %s where event_id = %s",
                       (checked.management_targets, w.event_id))
            status = "succeeded"
        elif call.ok:                                  # nothing found (or everything dropped): a draft, never published
            tx.execute("update core.ai_output set status_reason = 'no_targets' where id = %s", (out_id,))
            tx.execute("""update equity.earnings_call set guidance_targets = 0
                           where event_id = %s and not exists (select 1 from core.ai_output o where o.task = %s
                                                                and o.document_id = %s and o.status = 'published')""",
                       (w.event_id, req.task, w.document_id))
            status = "succeeded"
        else:
            reason = (("retried: " if retry_note else "rejected: ") + "; ".join(call.reasons()))[:1000]
            tx.execute("update core.ai_output set status = 'rejected', status_reason = %s where id = %s", (reason, out_id))
            status = "rejected"
        tx.execute("update ops.ai_request set status = %s, ai_output_id = %s, reject_reason = %s where custom_id = %s",
                   (status, out_id, reason, call.custom_id))

    @staticmethod
    def _insert_items(tx, w: Work, out_id: int, checked: ge.Checked) -> None:
        """The rows of a checked extraction: management targets first, then the separate list, then the stated figures, each in
        document order, so a duplicate's row refers to a row already written. No `core.forecast` row (#177)."""
        d, call = (lambda v: None if v is None else Decimal(v)), w.call
        ids: dict[int, int] = {}
        for i, t in enumerate(checked.targets):
            ids[i] = tx.execute(
                """insert into equity.guidance (call_event_id, entity_id, ai_output_id, citation_no, document_id, char_start,
                                                char_end, metric, metric_label, metric_text, kind, value, low, high, unit,
                                                direction, comparison, period_text, period_kind, target_start, target_end,
                                                basis, growth_basis, scope_text, vintage_date, duplicate_of, not_scored_reason,
                                                speaker_role)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                           %s, %s, %s) returning id""",
                (w.event_id, w.entity_id, out_id, t["citation_no"], call.document_id, *t["span"], t["metric"],
                 t["metric_label"], t["metric_text"], t["kind"], d(t["value"]), d(t["low"]), d(t["high"]), t["unit"],
                 t["direction"], t["comparison"], t["period_text"], t["period_kind"],
                 date.fromisoformat(t["target_start"]) if t["target_start"] else None,
                 date.fromisoformat(t["target_end"]) if t["target_end"] else None, t["basis"], t["growth_basis"],
                 t["scope_text"], call.day, None if t["duplicate_of"] is None else ids[t["duplicate_of"]],
                 t["not_scored_reason"], t["speaker_role"])).fetchone()[0]
        ids = {}
        for i, s in enumerate(checked.stated):
            ids[i] = tx.execute(
                """insert into equity.stated_figure (call_event_id, entity_id, ai_output_id, citation_no, document_id,
                                                     char_start, char_end, metric, metric_label, metric_text, value, unit,
                                                     period_text, period_kind, period_start, period_end, basis, growth_basis,
                                                     scope_text, duplicate_of)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
                (w.event_id, w.entity_id, out_id, s["citation_no"], call.document_id, *s["span"], s["metric"],
                 s["metric_label"], s["metric_text"], Decimal(s["value"]), s["unit"], s["period_text"], s["period_kind"],
                 date.fromisoformat(s["period_start"]), date.fromisoformat(s["period_end"]), s["basis"], s["growth_basis"],
                 s["scope_text"], None if s["duplicate_of"] is None else ids[s["duplicate_of"]])).fetchone()[0]

    def _entry(self, db, cid: str, doc_id: int | None, prompts, index: dict):
        """(work, request, attempt) for a stored custom_id, from its call as it is now; None if the request no longer
        matches (a new prompt version, a changed transcript, a call no longer eligible: stale)."""
        if doc_id is None:
            return None
        if doc_id not in index:
            index[doc_id] = {}
            works = self._calls(db, doc_ids=[doc_id], lacking=False, tone=True)
            reask = self._reask_notes(db, doc_ids=[doc_id]).get(doc_id)        # #621: a re-ask's requests carry its note
            if reask is not None:
                works += [replace(w, reask=reask[1]) for w in works if w.task == cs.TASK]
            for w in works:
                for c, req, attempt in self._next_step(db, w, prompts[w.task]).built:
                    index[doc_id][c] = (w, req, attempt)
        return index[doc_id].get(cid)

    @staticmethod
    def _insert_bare(db, cid: str, reply: Reply, task_run_id: int, spend: Decimal, reason: str, extra: dict,
                     retry_note: str | None) -> None:
        task, doc_id, sha, version = db.execute(
            "select ai_task, document_id, input_sha256, prompt_version from ops.ai_request where custom_id = %s",
            (cid,)).fetchone()
        empty = ({"targets": [], "stated_figures": []} if task == ge.TASK
                 else {"scores": [], "evidence": []} if task == ct.TASK else {"bullets": []})
        content = {**empty, **extra, "stop_reason": reply.stop_reason, "message_id": reply.message_id}
        if retry_note:
            content["retry_note"] = retry_note
        out_id = db.execute(
            """insert into core.ai_output (task, document_id, content, body, status, model, prompt_key, prompt_version,
                                           input_sha256, input_tokens, output_tokens, cost_usd, task_run_id)
               values (%s, %s, %s, null, 'draft', %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
            (task, doc_id, json.dumps(content), reply.model, task, version, sha, reply.usage.prompt_tokens,
             reply.usage.output, reply.cost_usd, task_run_id)).fetchone()[0]
        db.execute("update core.ai_output set status = 'rejected', status_reason = %s where id = %s", (reason, out_id))
        db.execute("""update ops.ai_request set status = 'rejected', ai_output_id = %s, reject_reason = %s
                       where custom_id = %s""", (out_id, reason, cid))
        db.execute("update ops.task_run set ai_cost_usd = %s where id = %s",
                   (spend.quantize(Decimal("0.0001")), task_run_id))

    # ------------------------------------------------------------------ load: everything was stored as it came
    def load(self, tx, f: Fetched, task_run_id) -> int:
        self._last = f
        n = sum(1 for o in f.outcomes for c in o.calls if c.output_id is not None)
        self._echo = self._echo_recheck(tx, f, task_run_id) if f.only not in (ge.TASK, ct.TASK) else EchoRun()    # extraction only: no summary work
        return n + f.batch.results["stale"] + f.batch.results["unstorable"] + self._echo.written   # the stale and unstorable ones stored bare

    # ------------------------------------------------------------------ the copied-text re-check (no AI)
    def _echo_where(self, f: Fetched) -> tuple[list[str], list]:
        where = ["o.task = %s", "o.status = 'published'", "o.scope = ''", "o.prompt_version = %s"]
        args: list = [cs.TASK, PROMPT_VERSION[cs.TASK]]
        if self.scope is not None:
            where.append("ev.slug = any(%s)"); args.append(sorted(self.scope))
        if f.since is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date >= %s"); args.append(f.since)
        if f.until is not None:
            where.append(f"(ec.filed_at at time zone '{IST}')::date <= %s"); args.append(f.until)
        return where, args

    @staticmethod
    def _transcript(tx, doc_id: int, chars: int) -> str | None:
        """The canonical text of a document as its chunks hold it, or None if it isn't whole (`char_count`)."""
        text = tx.execute("select string_agg(c.body, '' order by c.chunk_no) from core.chunk c where c.document_id = %s",
                          (doc_id,)).fetchone()[0]
        return text if text is not None and len(text) == chars else None

    def _echo_recheck(self, tx, f: Fetched, task_run_id: int) -> EchoRun:
        """The published summaries of the current prompt version that were stored before the copied-text rule (no `echo_rule`
        in their content), each checked against its transcript: unchanged, or superseded by the same bullets with their copied
        ends cut, or replaced by a rejection when a bullet fails (see the module docstring). One at a time, so only one
        transcript is held."""
        where, args = self._echo_where(f)
        where.append("o.content ->> 'echo_rule' is distinct from %s"); args.append(cs.ECHO_RULE)
        rows = tx.execute(
            f"""select o.id, o.document_id, o.content, o.model, o.prompt_key, o.prompt_version, o.input_sha256, n.name,
                       ec.fiscal_label, d.char_count
                  from core.ai_output o
                  join equity.earnings_call ec on ec.transcript_document_id = o.document_id
                  join core.event ev on ev.id = ec.event_id
                  join core.entity n on n.id = ec.entity_id
                  join core.document d on d.id = o.document_id
                 where {' and '.join(where)}
                 order by o.id""", args).fetchall()
        run = EchoRun()
        for out_id, doc_id, content, model, prompt_key, version, sha, company, label, chars in rows:
            name = f"{company} {label or 'call'}"
            text = self._transcript(tx, doc_id, chars)
            if text is None:
                run.unreadable.append(name)
                continue
            run.looked += 1
            run.docs.append(doc_id)
            spans = {no: (a, b) for no, a, b in tx.execute(
                "select citation_no, char_start, char_end from core.ai_citation where ai_output_id = %s and verified",
                (out_id,)).fetchall()}
            r = cs.recheck_content(content, spans, text, summaries.match_form(text))
            lists = [b.get("list") or "none" for b in content.get("bullets") or []]
            run.cut.update(lists[i] for i in r.cut)
            run.failed.update(lists[i] for i in r.failed)
            run.unclean += len(r.unclean)
            run.reasons.update(why.split(" (")[0] for why in r.failed.values())
            if r.verdict == "unchanged":
                run.unchanged += 1
                continue
            self._echo_write(tx, out_id, doc_id, content, (model, prompt_key, version, sha), r, task_run_id)
            if r.failed:
                run.rejected += 1
                run.lost.append(name)
            else:
                run.superseded += 1
        return run

    @staticmethod
    def _echo_write(tx, old_id: int, doc_id: int, content: dict, parts: tuple, r: cs.Rechecked, task_run_id: int) -> None:
        """One re-checked output replaced (store once, never lose: the old row stays, superseded). Written like a stored reply
        (`_store`): a draft, its citations (copied from the old output), then the old one superseded and this one published;
        or, if a bullet fails, a rejected output and the old one superseded, so the call has no published summary."""
        model, prompt_key, version, sha = parts
        new = {**content, "bullets": r.bullets, "recheck": cs.ECHO_RULE, "echo_rule": cs.ECHO_RULE}
        reasons = [f"bullet {i + 1}: {why}" for i, why in sorted(r.failed.items())]
        if r.failed:
            new["bullets"] = []
            new["problems"] = reasons
            new["dropped"] = [{"text": r.bullets[i]["text"], "problem": why} for i, why in sorted(r.failed.items())]
        else:
            new["echo_cut"] = r.cut
        out_id = tx.execute(
            """insert into core.ai_output (task, document_id, content, body, status, model, prompt_key, prompt_version,
                                           input_sha256, input_tokens, output_tokens, cost_usd, task_run_id)
               values (%s, %s, %s, %s, 'draft', %s, %s, %s, %s, null, null, 0, %s) returning id""",
            (cs.TASK, doc_id, json.dumps(new, ensure_ascii=False), None if r.failed else "\n".join(b["text"] for b in r.bullets),
             model, prompt_key, version, sha, task_run_id)).fetchone()[0]
        if r.failed:
            reason = ("rejected: re-check " + cs.ECHO_RULE + ": " + "; ".join(reasons))[:1000]
            tx.execute("update core.ai_output set status = 'rejected', status_reason = %s where id = %s", (reason, out_id))
            tx.execute("update core.ai_output set status = 'superseded', status_reason = %s where id = %s",
                       (f"superseded by output {out_id} (re-check {cs.ECHO_RULE}: a bullet copies transcript text)", old_id))
            return
        tx.execute("""insert into core.ai_citation (ai_output_id, citation_no, claim_path, kind, document_id, char_start, char_end,
                                                    verified)
                      select %s, citation_no, claim_path, kind, document_id, char_start, char_end, verified
                        from core.ai_citation where ai_output_id = %s""", (out_id, old_id))
        tx.execute("update core.ai_output set status = 'superseded', status_reason = %s where id = %s",
                   (f"superseded by output {out_id} (re-check {cs.ECHO_RULE}: copied text cut)", old_id))
        tx.execute("update core.ai_output set status = 'published' where id = %s", (out_id,))

    def _echo_checks(self, tx, f: Fetched, fresh: Sequence[int] = ()) -> list[Check]:
        """The re-check's two checks: what is stored for each transcript looked at, read back against its text (blocking), and
        the counts (a warning when a call lost its summary or a transcript couldn't be read). `fresh`: the summaries published in
        this run (a reply of the current prompt version), read back the same way."""
        run = self._echo
        where, args = self._echo_where(f)
        where.append("o.document_id = any(%s)"); args.append(run.docs)
        left, longest, bad = 0, 0, []
        if run.docs:
            rows = tx.execute(
                f"""select o.id, o.document_id, o.content, n.name, ec.fiscal_label, d.char_count
                      from core.ai_output o
                      join equity.earnings_call ec on ec.transcript_document_id = o.document_id
                      join core.event ev on ev.id = ec.event_id
                      join core.entity n on n.id = ec.entity_id
                      join core.document d on d.id = o.document_id
                     where {' and '.join(where)}
                     order by o.id""", args).fetchall()
            for out_id, doc_id, content, company, label, chars in rows:
                text = self._transcript(tx, doc_id, chars)
                if text is None:
                    bad.append(f"{company} {label}: its transcript can't be read back whole")
                    continue
                spans = {no: (a, b) for no, a, b in tx.execute(
                    "select citation_no, char_start, char_end from core.ai_citation where ai_output_id = %s and verified",
                    (out_id,)).fetchall()}
                r = cs.recheck_content(content, spans, text, summaries.match_form(text))
                left += 1
                longest = max(longest, r.longest)
                if r.verdict != "unchanged":
                    bad.append(f"{company} {label} (output {out_id}): bullets {sorted({*r.cut, *r.failed})} still hold copied text")
        for out_id in fresh:
            row = tx.execute(
                """select o.document_id, o.content, n.name, ec.fiscal_label, d.char_count
                     from core.ai_output o
                     join equity.earnings_call ec on ec.transcript_document_id = o.document_id
                     join core.entity n on n.id = ec.entity_id
                     join core.document d on d.id = o.document_id
                    where o.id = %s""", (out_id,)).fetchone()
            if row is None:
                bad.append(f"output {out_id}: not found on a transcript")
                continue
            doc_id, content, company, label, chars = row
            text = self._transcript(tx, doc_id, chars)
            if text is None:
                bad.append(f"{company} {label}: its transcript can't be read back whole")
                continue
            form = summaries.match_form(text)
            left += 1
            for i, b in enumerate((content or {}).get("bullets") or []):
                run_len = summaries.longest_copied(summaries.match_form(b["text"]), form)
                longest = max(longest, run_len)
                if run_len > cs.MAX_ECHO_CHARS:
                    bad.append(f"{company} {label} (output {out_id}): bullet {i + 1} holds a verbatim run of {run_len} characters")
        clean = Check("echo_clean", not bad,
                      "; ".join(bad[:SHOWN]) or f"{left} published summaries looked at: no bullet holds a verbatim run over "
                      f"{cs.MAX_ECHO_CHARS} characters (the longest left: {longest})")
        detail = {"rule": cs.ECHO_RULE, "looked": run.looked, "unchanged": run.unchanged, "superseded": run.superseded,
                  "rejected": run.rejected, "bullets_cut": dict(sorted(run.cut.items())),
                  "bullets_failed": dict(sorted(run.failed.items())), "cut_without_clause_end": run.unclean,
                  "failures_by_reason": dict(sorted(run.reasons.items())), "lost_publication": sorted(run.lost),
                  "transcript_unreadable": sorted(run.unreadable), "published_left": left, "longest_verbatim_run_left": longest}
        return [clean, Check("echo_recheck", not (run.rejected or run.unreadable), json.dumps(detail), blocking=False)]

    # ------------------------------------------------------------------ checks (same transaction)
    @staticmethod
    def _waiting_alerts(db, f: Fetched) -> list[Alert]:
        """With no paid budget, the calls that wait to be read in a Claude session (targets and tone): one `error` alert,
        which `alerts.yml` sends to the admin's phone. Its key names the newest waiting document, so a later call raises a
        new one (a phone gets each alert once); every other open one is resolved, all of them when nothing waits."""
        waiting = {w.document_id for o in f.outcomes if o.status in ("budget", "skipped")
                   for w in (o.work,) if w.task in (ge.TASK, ct.TASK)} if f.budget <= 0 else set()
        key = f"calls_waiting:{max(waiting)}" if waiting else None
        out = [Alert(k, False) for (k,) in db.execute(
            "select dedupe_key from ops.alert where resolved_at is null and dedupe_key like 'calls_waiting:%%'").fetchall()
            if k != key]
        if key:
            n = len(waiting)
            out.append(Alert(key, True, "error",
                             f"{n} company call{'s' if n != 1 else ''} waiting to be read for targets and tone. In Claude, "
                             "open the Finance Terminal project and say: read the new company calls. Nothing is charged."))
        return out

    def checks(self, tx, f: Fetched, task_run_id) -> list[Check]:
        out: list[Check] = []
        published = [(o.work, c.output_id) for o in f.outcomes if o.status == "published" and o.work.task == cs.TASK
                     for c in o.calls if c.ok]
        wrong, roles = [], []
        for w, out_id in published:
            # A later run may have superseded it already; what matters is that it was published on its transcript with
            # every bullet cited by verified citations inside the published text.
            row = tx.execute(
                """select o.status, o.document_id, o.content,
                          (select count(distinct c.claim_path) from core.ai_citation c
                             join core.document d on d.id = c.document_id
                            where c.ai_output_id = o.id and c.verified and d.is_published and c.char_end <= d.char_count)
                     from core.ai_output o where o.id = %s""", (out_id,)).fetchone()
            bullets = (row[2] or {}).get("bullets") if row else None
            good = (row is not None and row[0] in ("published", "superseded") and bullets and len(bullets) == row[3]
                    and row[1] == w.document_id)
            if not good:
                wrong.append(f"{w.target}: {row[:2] if row else None}")
                continue
            # The role rules again, on what is stored: each bullet's citations together, against the call's turns.
            # A named speaker must have spoken one of those turns, so the question and the answer of one analysts
            # bullet are one check: the answer alone would fail a bullet that names the analyst.
            turns = [Turn(*r) for r in tx.execute(
                """select turn_no, char_start, char_end, speaker, role, section from equity.call_turn
                    where document_id = %s order by turn_no""", (w.document_id,)).fetchall()]
            answers = cs.answer_turns(turns)
            by_path: dict[str, list] = {}
            for path, a, b in tx.execute("""select claim_path, char_start, char_end from core.ai_citation
                                             where ai_output_id = %s order by citation_no""", (out_id,)).fetchall():
                by_path.setdefault(path, []).append(summaries.Cited(w.document_id, a, b, "stored"))
            for path, cited in by_path.items():
                bullet = bullets[int(path.rsplit("/", 1)[1])]
                kind = bullet.get("list")
                if kind not in cs.LISTS:
                    roles.append(f"{w.target}: {path} sits under no list")
                elif problem := cs.role_problem(kind, cited, turns, answers, bullet.get("text") or ""):
                    roles.append(f"{w.target}: {path}: {problem}")
        out.append(Check("outputs_stored", not wrong, "; ".join(wrong) or f"{len(published)} published, every bullet cited"))
        out.append(Check("citation_roles", not roles, "; ".join(roles) or
                         f"{len(published)} published, every citation on a turn its list allows"))
        out += self._echo_checks(tx, f, [out_id for _, out_id in published])

        c = Counter(o.status for o in f.outcomes if o.work.task == cs.TASK)
        mapping: Counter = Counter()
        for o in f.outcomes:
            for call in o.calls:
                if call.checked:
                    mapping.update(call.checked.mapping)
        rejected = [o for o in f.outcomes if o.status == "rejected"]
        month = tx.execute(
            """select count(*) filter (where r.status = 'rejected' and r.reject_reason like 'rejected:%%'),
                      count(*) filter (where r.status = 'succeeded' or r.reject_reason like 'rejected:%%')
                 from ops.ai_request r where r.ai_task = any(%s) and r.created_at >= date_trunc('month', now())""",
            ([cs.TASK, ge.TASK, ct.TASK],)).fetchone()
        rate = Decimal(month[0]) / Decimal(month[1]) if month[1] else Decimal(0)
        detail = {"run": dict(sorted(c.items())), "citations": dict(sorted(mapping.items())),
                  "month": {"rejected": month[0], "targets": month[1], "rate": f"{rate:.3f}"},
                  "rejected": [f"{o.work.target}: {o.reason}" for o in rejected]}
        out.append(Check("citation_integrity", not rejected and not (month[1] >= INTEGRITY_MIN_TARGETS
                                                                    and rate >= INTEGRITY_LIMIT),
                         json.dumps(detail), blocking=False))
        # A call too long for its summary is too long for its extraction too: named once.
        too_long, named = [], set()
        for w, est in f.too_big:
            if w.slug not in named:
                named.add(w.slug)
                too_long.append(f"{w.slug} (about {est:,} tokens, over {cs.MAX_ESTIMATED_TOKENS:,}; skipped)")
        for o in f.outcomes:
            if o.status == "too_long" and o.work.slug not in named:
                named.add(o.work.slug)
                too_long.append(f"{o.work.slug} ({o.reason})")
        out.append(Check("calls_too_long", not too_long, _names(too_long) or "no transcript over the length limit",
                         blocking=False))
        out.append(spend_check(f, partial=self.partial_send))
        reason = f.unavailable
        out.append(Check("ai_available", reason is None, json.dumps({
            "outcome": None if reason is None else f"skipped: AI unavailable ({reason})",
            "claude": f.unavailable, "skipped_targets": [o.work.target for o in f.outcomes if o.status == "skipped"],
            "budget_stopped": f.stopped == "budget"}), blocking=False))
        out.append(batches_check(f))
        scope = ("the calls whose turns changed (#554's re-run)" if f.turns
                 else "the calls whose summary was rejected by hand (#621's re-ask)" if f.reask
                 else "each company's newest call only (no window named, #370)" if f.summaries == NEWEST
                 else "every call in the run's window")
        out.append(Check("call_summaries", True,
                         f"{f.wanted} calls lacked a published summary at the start; this run: "
                         + (", ".join(f"{n} {s}" for s, n in sorted(c.items())) or "nothing to do")
                         + f"; summaries asked for: {scope}"
                         + (f"; not paid for, nothing sent: {', '.join(f.not_paid)}" if f.not_paid else ""), blocking=False))
        out += self._guidance_checks(tx, f)
        out += self._tone_checks(tx, f)
        if f.turns is not None:                            # #554: what the re-run chose, priced or did (ids, slugs and counts)
            counts = Counter(state(o) for o in f.outcomes if o.work.task == f.only)
            done = {**(f.turns_record or {}), "mode": f.turns,
                    "outcomes": dict(sorted(counts.items())) if f.turns == "all" else {}}
            refused = done.get("refused") is not None
            out.append(Check("turns_rerun", not refused, json.dumps(done, separators=(",", ":")), blocking=refused))
        if f.reask is not None:                            # #621: what the re-ask chose, priced or did (ids, slugs and counts)
            counts = Counter(state(o) for o in f.outcomes if o.work.task == cs.TASK)
            done = {**(f.reask_record or {}), "mode": f.reask,
                    "outcomes": dict(sorted(counts.items())) if f.reask == "all" else {}}
            out.append(Check("reask_rejected", True, json.dumps(done, separators=(",", ":")), blocking=False))
        if (r := f.readings_record) is not None:
            out.append(Check("session_readings", not (r["refused_files"] or r["text_changed"] or r["failed"]),
                             json.dumps(r), blocking=False))
        return out

    def _tone_checks(self, tx, f: Fetched) -> list[Check]:
        """The tone reply's checks: each output stored in this run, read back, has a score for every passage it was sent, every
        score in range, and verified citations; drops counted by reason (numbers only)."""
        done = [(o.work, c) for o in f.outcomes if o.status == "published" and o.work.task == ct.TASK for c in o.calls if c.ok]
        if not done and not any(o.work.task == ct.TASK for o in f.outcomes):
            return []
        wrong = []
        for w, call in done:
            row = tx.execute("""select o.content, (select count(*) from core.ai_citation c where c.ai_output_id = o.id and c.verified)
                                  from core.ai_output o where o.id = %s and o.status = 'published'""", (call.output_id,)).fetchone()
            if row is None:
                wrong.append(f"{w.slug}: not published")
                continue
            scores = row[0].get("scores") or []
            if len(scores) != len(w.passages) or any(s.get("score") not in ct.SCORES for s in scores):
                wrong.append(f"{w.slug}: {len(scores)} scores for {len(w.passages)} passages, or one out of range")
            elif row[1] < 1:
                wrong.append(f"{w.slug}: no verified citation")
        drops: Counter = Counter()
        for o in f.outcomes:
            if o.work.task == ct.TASK:
                for call in o.calls:
                    if call.checked is not None:
                        drops.update(call.checked.drops)
        out = [Check("tone_stored", not wrong, "; ".join(wrong) or f"{len(done)} stored, each with a score per passage and its citations")]
        for key, label in ct.DROPS.items():
            if drops[key]:
                out.append(Check(f"tone_dropped_{key}", True, f"{drops[key]} evidence items dropped: {label}", blocking=False))
        counts = Counter(o.status for o in f.outcomes if o.work.task == ct.TASK)
        out.append(Check("call_tone", True, "this run: " + (", ".join(f"{n} {s}" for s, n in sorted(counts.items())) or "nothing to do"),
                         blocking=False))
        return out

    def _guidance_checks(self, tx, f: Fetched) -> list[Check]:
        """The extraction's checks: what is stored for each reply stored in this run, each stored row again against the
        transcript, and the drops counted by reason."""
        out: list[Check] = []
        done = [(o.work, c) for o in f.outcomes if o.status == "published" and o.work.task == ge.TASK
                for c in o.calls if c.ok]
        wrong, bad = [], []
        for w, call in done:
            chk, text = call.checked, w.call.text
            row = tx.execute(
                """select o.status, o.status_reason,
                          (select count(*) from core.ai_citation c join core.document d on d.id = c.document_id
                            where c.ai_output_id = o.id and c.verified and d.is_published and c.char_end <= d.char_count),
                          (select count(*) from equity.guidance g where g.ai_output_id = o.id),
                          (select count(*) from equity.stated_figure s where s.ai_output_id = o.id),
                          (select ec.guidance_targets from equity.earnings_call ec where ec.event_id = %s)
                     from core.ai_output o where o.id = %s""", (w.event_id, call.output_id)).fetchone()
            if row is None:
                wrong.append(f"{w.target}: no output {call.output_id}")
                continue
            status, why, cited, n_g, n_s, shown = row
            if chk.empty:
                good = (status, why, cited, n_g, n_s) == ("draft", "no_targets", 0, 0, 0)
            else:
                good = (status in ("published", "superseded") and cited == n_g + n_s == len(chk.targets) + len(chk.stated)
                        and n_g == len(chk.targets) and n_s == len(chk.stated)
                        and (status != "published" or shown == chk.management_targets))
            if not good:
                wrong.append(f"{w.target}: {row}")
                continue
            turns = [Turn(*r) for r in tx.execute(
                """select turn_no, char_start, char_end, speaker, role, section from equity.call_turn
                    where document_id = %s order by turn_no""", (w.document_id,)).fetchall()]
            rows = [(f"target {i}", r, "target") for i, r in enumerate(tx.execute(
                """select speaker_role, char_start, char_end, metric, kind, value, low, high from equity.guidance
                    where ai_output_id = %s order by id""", (call.output_id,)).fetchall())]
            rows += [(f"stated figure {i}", ("management", a, b, m, "point", v, None, None), "stated") for i, (a, b, m, v)
                     in enumerate(tx.execute("""select char_start, char_end, metric, value from equity.stated_figure
                                                 where ai_output_id = %s order by id""", (call.output_id,)).fetchall())]
            for name, (role, a, b, metric, kind, value, low, high), _ in rows:
                quote, hit = text[a:b], [t for t in turns if t.char_start < b and a < t.char_end]
                if b - a > ge.MAX_QUOTE:
                    problem = f"its quote is {b - a} code points, over {ge.MAX_QUOTE}"
                elif len(hit) != 1 or a < hit[0].char_start or b > hit[0].char_end or hit[0].role != role:
                    problem = f"its quote isn't inside one turn whose role is {role}"
                elif role == "unknown" and not ge.passes_content_test(quote):
                    problem = "its quote fails the content test of the separate list"
                elif not ge.figures_ok(quote, metric, kind, value, low, high, written=chk.written_figures):  # the same reader
                    problem = "a figure isn't in its quote"
                else:
                    continue
                bad.append(f"{w.target}: {name} {problem}")
        out.append(Check("guidance_stored", not wrong,
                         "; ".join(wrong) or f"{len(done)} stored, each with its citations, its rows and its count"))
        out.append(Check("guidance_items", not bad,
                         "; ".join(bad) or f"{len(done)} stored, every row's quote in a turn its list allows, its figures in it"))
        drops: Counter = Counter()
        for o in f.outcomes:
            if o.work.task == ge.TASK:
                for call in o.calls:
                    if call.checked is not None:
                        drops.update(call.checked.drops)
        always = ("analyst_turn", "moderator_turn", "across_turns", "content_test")      # Spec 02B.1 C3
        for key, label in ge.DROPS.items():
            if key in always or drops[key]:
                out.append(Check(f"guidance_dropped_{key}", True, f"{drops[key]} items dropped: {label}", blocking=False))
        counts = Counter(state(o) for o in f.outcomes if o.work.task == ge.TASK)
        skipped = (f"; not requested, no fiscal-year end month, call date or speaker turns: {_names(f.no_guidance)}"
                   if f.no_guidance else "")
        out.append(Check("call_guidance", True,
                         f"{f.wanted_guidance} calls lacked their extraction at the start; this run: "
                         + (", ".join(f"{n} {s}" for s, n in sorted(counts.items())) or "nothing to do") + skipped,
                         blocking=False))
        if f.rerun is not None:                            # #511: what the re-run chose, priced or did (ids and counts only)
            done = {**(f.rerun_record or {}), "mode": f.rerun,
                    "outcomes": dict(sorted(counts.items())) if f.rerun == "all" else {}}
            out.append(Check("guidance_rerun", True, json.dumps(done, separators=(",", ":")), blocking=False))
        return out

    # ------------------------------------------------------------------ alerts (after the load)
    def alerts(self, db) -> list[Alert]:
        """From the stored state, not just this run, for each target: a request finally rejected raises
        `ai_rejected:<task>:<document>`; a published output (an extraction that found nothing counts) resolves it."""
        f = self._last
        if f is None:
            return []
        out: list[Alert] = []
        for task in (cs.TASK, ge.TASK, ct.TASK):
            targets = [w for w in f.targets if w.task == task]
            if not targets:
                continue
            ids = sorted({w.document_id for w in targets})
            bad = dict(db.execute(
                """select r.document_id, max(r.reject_reason) from ops.ai_request r
                    where r.document_id = any(%s) and r.ai_task = %s and r.status = 'rejected'
                      and r.reject_reason like 'rejected:%%' group by r.document_id""", (ids, task)).fetchall())
            for w in targets:
                done = db.execute("""select 1 from core.ai_output where task = %s and document_id = %s
                                      and (status = 'published' or (status = 'draft' and status_reason = 'no_targets'))""",
                                  (task, w.document_id)).fetchone() is not None
                key = f"ai_rejected:{task}:{w.document_id}"
                if done:
                    out.append(Alert(key, False))
                elif w.document_id in bad:
                    out.append(Alert(key, True, "warn", f"{w.target} ({w.call.title}): {bad[w.document_id]}"))
        if f.targets and f.budget > 0:                     # with no paid budget, the waiting-calls alert says it instead
            out += spend_alerts(f, self.run_limit(), partial=self.partial_send)
        if f.only is None and f.summaries == NEWEST and not (f.rerun or f.turns or f.reask):
            out += self._waiting_alerts(db, f)
        month = datetime.now(UTC).strftime("%Y-%m")
        out.append(Alert(f"ai_unavailable:calls:{month}", f.unavailable is not None, "warn",
                         f"AI paused ({AI_REASONS.get(f.unavailable, f.unavailable)}): call summaries and extracted figures are skipped; "
                         "published summaries and the data are unchanged"))
        return out
