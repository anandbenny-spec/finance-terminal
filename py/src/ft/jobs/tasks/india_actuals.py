"""policy.actuals: India's first published CPI inflation and real GDP growth (config/india_actuals.yaml, checked by
ft/policy/actuals.py) into policy.actual (migration 0068). It fetches nothing. A changed value or link updates the row,
and the table's trigger keeps the old one; a job can't delete, so a row dropped from the file stays and fails the run.

A project that doesn't have migration 0068 yet is skipped with a warning, so the weekly run stays green there.
"""
from __future__ import annotations

from zoneinfo import ZoneInfo

from ft.jobs.runner import Check, Context, Task
from ft.jobs.tasks import register
from ft.policy import actuals

INDIA = ZoneInfo("Asia/Kolkata")

UPSERT = """
insert into policy.actual (variable, period_start, period_end, value, released_on, release_url, base_year, task_run_id)
values (%s, %s, %s, %s, %s, %s, %s, %s)
on conflict (variable, period_start) do update
   set value = excluded.value, released_on = excluded.released_on, release_url = excluded.release_url,
       base_year = excluded.base_year, task_run_id = excluded.task_run_id
 where (policy.actual.value, policy.actual.released_on, policy.actual.release_url, policy.actual.base_year)
       is distinct from (excluded.value, excluded.released_on, excluded.release_url, excluded.base_year)
"""


@register
class PolicyActuals(Task):
    key = "policy.actuals"
    curated_path = actuals.CONFIG      # tests point this at their own file

    def __init__(self):
        self.missing_table = False

    def fetch(self, ctx: Context) -> list[actuals.Actual]:
        return actuals.load(self.curated_path, ctx.now.astimezone(INDIA).date())

    def load(self, tx, rows: list[actuals.Actual], task_run_id) -> int:
        self.missing_table = tx.execute("select to_regclass('policy.actual') is null").fetchone()[0]
        if self.missing_table:
            return 0
        changed = 0
        for r in rows:
            changed += tx.execute(UPSERT, (r.variable, r.start, r.end, r.value, r.released_on, r.url, r.base_year,
                                           task_run_id)).rowcount
        return changed

    def checks(self, tx, rows, task_run_id) -> list[Check]:
        if self.missing_table:
            return [Check("table", False, "policy.actual isn't in this project yet (migration 0068)", blocking=False)]
        listed = {(r.variable, r.start) for r in rows}
        stored = set(tx.execute("select variable, period_start from policy.actual").fetchall())
        return [Check("periods", stored == listed, f"{len(listed - stored)} listed periods not stored, "
                      f"{len(stored - listed)} stored periods no longer listed")]
