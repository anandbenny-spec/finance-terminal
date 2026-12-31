"""Due rules (Architecture 02 §1.3; Prompt 01 A2), as config/tasks.yaml names them.

- `every <interval>`: in a scheduled workflow (`daily`, `weekly`, `watch`), since the task's last success **in a run
  GitHub started on its schedule** (`ops.job_run.trigger = 'schedule'`). A manual run of any workflow (a `backfill`, a
  `refresh`, or a `daily` or `weekly` started by hand) never stands in for the next scheduled one, so the schedule does
  what it would have done without it (issue #386, the skip trap). No such success means due ("never succeeded in a
  scheduled run"). Asked by any other workflow (a `refresh` keeping an NSE task's minimum interval, run.py's
  `refresh_force`) or by no workflow, it counts a success in any run, as before: every fetch counts against that
  interval. A task whose weekly pass reads more than its daily one (`Task.full_weekly`) counts, in the `weekly`
  workflow, only the weekly's own scheduled successes: a daily success never stands in for the full read (T62, 1 Jan
  2027: `ipo.issues`' weekly would have been skipped every week that a daily had run). On dev, where nothing is scheduled, every manual `daily` or `weekly` therefore finds its interval tasks due.
- `every <interval> or <catch-up>` (daily): that, or the named catch-up below applies. A catch-up that makes a daily
  task due carries no meeting: the daily runs its normal pass, which already takes any statement or resolution of the
  last 60 days that isn't stored.
- `fomc_decision_day` / `mpc_decision_day`: the bank's decision date is today in its own time zone, its decision
  document (the statement or the resolution) isn't stored, and the run is inside that meeting's watch window.
  **Catch-up** (issue #158): once the window has closed the rule stays due while the document isn't stored, until the
  end of the next calendar day in the bank's zone, so a `watch` that GitHub started late or never started still loads
  the decision. A catch-up `Due` carries its meeting, says "catch-up" in its reason and has no `until`: the watch loop
  does one pass for it and doesn't poll (nothing to poll towards).
- `after_decision_document`: a decision-day document is stored, the AI step hasn't succeeded in a watch run since it
  was stored, and the meeting's watch window is still open (the AI step polls like the fetch: Architecture 03 §1.3).
  Only watch runs count there: a daily, refresh or backfill run of the AI step sends nothing in real time (B7), so it
  mustn't stand in for the decision-day step. **Catch-up:** after the window closes, and until the same end of the next
  day, it is also due while the AI step hasn't succeeded in **any** run since the document was stored (once per stored
  document: a run of any kind that succeeded has done it, and an unchanged input is never sent twice: Arch 03 §1.3).

The watch window is anchored to the meeting's release time (core.event.occurs_at, else the bank's usual time),
not to when the run started, so a run started early isn't cut short and a delayed start still polls. It opens
LEAD before the release, so a manual start a few minutes early polls from the start; a run that starts earlier
than that (the other bank's scheduled watch, hours away) finds the task not due and exits.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ft.jobs.config import CATCH_UPS, every_interval, split_rule

LEAD = timedelta(minutes=10)
SCHEDULED = ("daily", "weekly", "watch")     # the workflows GitHub starts on a schedule (as ft/equity/guard.py's)


@dataclass(frozen=True)
class Bank:
    slug: str                # core.entity slug
    name: str                # in reasons and logs
    tz: ZoneInfo
    decision_doc: str        # core.doc_type of the decision document
    release: time            # the usual release time, local, when occurs_at isn't stored
    window: timedelta        # polling continues this long after the release (Architecture 02 §1.1)


BANKS = {
    "fomc_decision_day": Bank("fed", "FOMC", ZoneInfo("America/New_York"), "fomc_statement", time(14, 0),
                              timedelta(minutes=40)),
    "mpc_decision_day": Bank("rbi", "MPC", ZoneInfo("Asia/Kolkata"), "mpc_resolution", time(10, 0),
                             timedelta(minutes=60)),
}


@dataclass(frozen=True)
class Meeting:
    event_id: int
    slug: str
    bank: Bank
    decision_date: date
    release_at: datetime            # aware
    stored_at: datetime | None      # when its decision document was first stored, if it is

    @property
    def opens_at(self) -> datetime:
        return self.release_at - LEAD

    @property
    def closes_at(self) -> datetime:
        return self.release_at + self.bank.window

    @property
    def catch_up_ends(self) -> datetime:
        """The end of the next calendar day after the decision date, in the bank's zone."""
        return datetime.combine(self.decision_date + timedelta(days=2), time(0), tzinfo=self.bank.tz)

    def is_open(self, now: datetime) -> bool:
        return self.opens_at <= now < self.closes_at

    def in_catch_up(self, now: datetime) -> bool:
        """The watch window has closed, and the end of the next calendar day hasn't come."""
        return self.closes_at <= now < self.catch_up_ends


@dataclass(frozen=True)
class Due:
    due: bool
    reason: str
    meeting: Meeting | None = None    # decision-day rules: the meeting being watched (or caught up)
    until: datetime | None = None     # decision-day rules: when the watch window closes (None for a catch-up)
    catch_up: bool = False            # decision-day rules: the window has closed; one pass, no polling


def local(ts: datetime, bank: Bank) -> str:
    return ts.astimezone(bank.tz).strftime("%Y-%m-%d %H:%M %Z")


_MEETING = """
select e.id, e.slug, e.occurs_at, coalesce(e.ends_on, e.starts_on) as last_day,
       (select min(d.created_at) from core.document d where d.event_id = e.id and d.doc_type = %(doc)s) as stored_at
from core.event e
join core.entity b on b.id = e.entity_id and b.kind = 'central_bank'
join policy.meeting m on m.event_id = e.id
where e.event_type = 'policy_meeting' and b.slug = %(bank)s and e.status <> 'cancelled' and m.is_rate_decision
  and coalesce((e.occurs_at at time zone %(tz)s)::date, coalesce(e.ends_on, e.starts_on)) = %(day)s
order by e.occurs_at nulls last, e.id
limit 1"""


def decision_meeting(db, bank: Bank, day: date) -> Meeting | None:
    """The bank's rate-decision meeting whose decision date, in the bank's time zone, is `day`."""
    row = db.execute(_MEETING, {"doc": bank.decision_doc, "bank": bank.slug, "tz": bank.tz.key, "day": day}).fetchone()
    if row is None:
        return None
    event_id, slug, occurs_at, last_day, stored_at = row
    release_at = occurs_at or datetime.combine(last_day, bank.release, tzinfo=bank.tz)
    return Meeting(event_id, slug, bank, release_at.astimezone(bank.tz).date(), release_at, stored_at)


def meetings_on(db, day: date) -> list[Meeting]:
    """Every decision meeting on `day` (each bank's own calendar date), earliest release first."""
    found = [m for b in BANKS.values() if (m := decision_meeting(db, b, day))]
    return sorted(found, key=lambda m: m.release_at)


def _last_success(db, task_key: str, workflow: str | None = None, *, scheduled: bool = False) -> datetime | None:
    """The task's latest success: in any run; in `workflow`'s runs; or (`scheduled`) in runs GitHub started on a
    schedule (ops.job_run.trigger = 'schedule', which run.py records for every cron start)."""
    if workflow is None and not scheduled:
        return db.execute("select max(finished_at) from ops.task_run where task_key = %s and status = 'success'",
                          (task_key,)).fetchone()[0]
    if scheduled:
        return db.execute("""select max(t.finished_at) from ops.task_run t join ops.job_run j on j.id = t.job_run_id
                              where t.task_key = %s and t.status = 'success' and j.trigger = 'schedule'
                                and (%s::text is null or j.workflow = %s)""",
                          (task_key, workflow, workflow)).fetchone()[0]
    return db.execute("""select max(t.finished_at) from ops.task_run t join ops.job_run j on j.id = t.job_run_id
                          where t.task_key = %s and t.status = 'success' and j.workflow = %s""",
                      (task_key, workflow)).fetchone()[0]


def _catch_up(m: Meeting, what: str) -> Due:
    return Due(True, f"{m.slug}: catch-up, {what} (the {m.bank.name} watch window closed at {local(m.closes_at, m.bank)}; "
                     f"catching up until {local(m.catch_up_ends, m.bank)})", meeting=m, catch_up=True)


def _recent(db, bank: Bank, now: datetime) -> list[Meeting]:
    """The bank's decision meetings of today and yesterday in its own zone, today's first: a catch-up reaches into the
    next calendar day, so yesterday's meeting is still in play."""
    day = now.astimezone(bank.tz).date()
    return [m for d in (day, day - timedelta(days=1)) if (m := decision_meeting(db, bank, d)) is not None]


def _decision_day(db, bank: Bank, now: datetime) -> Due:
    meetings = _recent(db, bank, now)
    if not meetings:
        return Due(False, f"not an {bank.name} decision day")
    first: Due | None = None
    for m in meetings:
        if m.stored_at is not None:
            d = Due(False, f"{m.slug}: the {bank.decision_doc} is stored")
        elif now < m.opens_at:
            d = Due(False, f"{m.slug}: too early, the watch window opens at {local(m.opens_at, bank)}")
        elif m.is_open(now):
            return Due(True, f"{m.slug}: {bank.name} decision day, watching until {local(m.closes_at, bank)}",
                       meeting=m, until=m.closes_at)
        else:
            return _catch_up(m, f"the {bank.decision_doc} isn't stored")
        first = first or d
    return first


def _after_decision_document(db, task_key: str, now: datetime) -> Due:
    reasons = []
    for bank in BANKS.values():
        for m in _recent(db, bank, now):
            if m.stored_at is None:
                reasons.append(f"{m.slug}: the {bank.decision_doc} isn't stored yet")
            elif m.is_open(now):
                if (last := _last_success(db, task_key, "watch")) is not None and last > m.stored_at:
                    reasons.append(f"{m.slug}: already ran after the {bank.decision_doc} was stored")
                else:
                    return Due(True, f"{m.slug}: the {bank.decision_doc} is stored", meeting=m, until=m.closes_at)
            elif m.in_catch_up(now):
                if (last := _last_success(db, task_key)) is not None and last > m.stored_at:
                    reasons.append(f"{m.slug}: already ran after the {bank.decision_doc} was stored")
                else:
                    return _catch_up(m, f"the {bank.decision_doc} is stored and the AI step hasn't run since")
            else:
                reasons.append(f"{m.slug}: outside the watch window")
    return Due(False, "; ".join(reasons) or "not a decision day")


def evaluate(db, task_key: str, rule: str, now: datetime, workflow: str | None = None, *,
             full_weekly: bool = False) -> Due:
    """Is the task due under `rule` at `now` (aware)? `db` is the runner's control connection; `workflow` is the
    workflow asking (Task.due names it): in a scheduled one an `every` rule counts only scheduled successes. With
    `full_weekly` (Task.full_weekly) the weekly counts only weekly ones: its pass reads more than the daily's."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if (interval := every_interval(rule)) is not None:
        _, extra = split_rule(rule)
        scheduled = workflow in SCHEDULED
        own = "weekly" if full_weekly and workflow == "weekly" else None
        last = _last_success(db, task_key, own, scheduled=True) if scheduled else _last_success(db, task_key)
        if last is None:
            return Due(True, "never succeeded in a scheduled run" if scheduled else "never succeeded")
        age, what = now - last, "last scheduled success" if scheduled else "last success"
        d = Due(age >= interval, f"{what} {age} ago (rule: {rule})")
        if d.due or extra is None:
            return d
        # The catch-up of a named rule makes the daily pass due, whatever the interval says. Only a catch-up counts: a
        # window that is open belongs to the watch. The pass carries no meeting: it is the daily's own, normal pass.
        c = evaluate(db, task_key, CATCH_UPS[extra], now)
        if c.due and c.catch_up:
            return Due(True, c.reason + f" ({what} {age} ago)", catch_up=True)
        return Due(False, f"{d.reason}; {c.reason}")
    if rule in BANKS:
        return _decision_day(db, BANKS[rule], now)
    if rule == "after_decision_document":
        return _after_decision_document(db, task_key, now)
    raise ValueError(f"unknown due rule {rule!r}")


def utcnow() -> datetime:
    return datetime.now(UTC)
