"""config/tasks.yaml loading and its sync into ops.task, and the run CLI's argument rules (Prompt 01 A2)."""
import contextlib
from datetime import timedelta

import psycopg
import pytest
from conftest import dsn

from ft.jobs import config
from ft.jobs.run import build_tasks, main, project_ref, refresh_force, resolve_trigger
from ft.jobs.runner import Task
from ft.jobs.tasks import registry

JOB, ADMIN = dsn("job_writer"), dsn("postgres")


def test_repo_config_loads():
    tasks = config.load()
    assert set(tasks) == {"policy.calendar", "policy.fed_documents", "policy.rbi_documents", "policy.market_series",
                          "policy.reactions", "policy.rate_cycles", "policy.ai_batch", "policy.actuals", "budget.papers", "site.quality_summary", "crypto.coingecko_markets", "equity.universe",
                          "equity.valuation_inputs", "equity.prices", "equity.filings", "equity.corporate_actions",
                          "equity.statements", "equity.shareholding", "equity.brsr", "equity.related_parties", "equity.segment_changes", "equity.kpi_tables", "equity.metrics", "equity.beta",
                          "equity.call_transcripts", "equity.call_text", "equity.calls_ai", "equity.rate_reactions",
                          "equity.results_reactions", "equity.valuation", "equity.snapshot", "equity.guidance_scores", "equity.call_scores",
                          "us.universe", "us.prices", "us.corporate_actions", "us.filings", "us.valuation_inputs",
                          "us.metrics", "us.beta", "us.valuation", "us.snapshot", "cmdbar.log_retention",
                          "cmdbar.examples", "ipo.issues", "ipo.pipeline", "ipo.subscription",
                          "ipo.listing_prices", "ipo.benchmark",
                          "ipo.corporate_actions", "ipo.performance"}
    # the due-rule names are kept as tasks.yaml writes them (Prompt 01 A2)
    # a daily rule may add the decision-day catch-up (#158: `every 16 hours or fomc_catch_up`; test_catch_up_rules.py)
    assert tasks["policy.fed_documents"].rules == {"daily": "every 16 hours or fomc_catch_up", "watch": "fomc_decision_day"}
    assert tasks["policy.rbi_documents"].rules["watch"] == "mpc_decision_day"
    assert tasks["policy.ai_batch"].rules["watch"] == "after_decision_document"
    assert tasks["policy.calendar"].min_interval == timedelta(days=25)
    assert tasks["policy.fed_documents"].min_interval == timedelta(hours=16)
    assert tasks["policy.fed_documents"].overdue_after == timedelta(days=3)
    # every task is enabled since Pass 1b built policy.reactions (#70); cmdbar.examples, which K-09 (#588) shipped disabled, is
    # enabled since K-11a (#626, Anand's OK of 17 Nov 2026); `enabled: false` is still honoured (below)
    assert [k for k, t in tasks.items() if not t.enabled] == []


def with_reactions_disabled(tmp_path):
    """The repo config with policy.reactions switched off, as it was until Pass 1b (#70): the disabled path's tests
    keep running against a real config."""
    f = tmp_path / "tasks.yaml"
    text = config.CONFIG.read_text()
    marker = "  overdue_after: 4 days\npolicy.ai_batch:"
    assert text.count(marker) == 1      # policy.reactions' last line, just before policy.ai_batch
    f.write_text(text.replace(marker, "  overdue_after: 4 days\n  enabled: false\npolicy.ai_batch:"))
    return f


@pytest.mark.parametrize("body, message", [
    ("a.b: {description: x, workflows: {hourly: every 1 hours}, overdue_after: 1 days}", "unknown workflow"),
    ("a.b: {description: x, workflows: {daily: when_ready}, overdue_after: 1 days}", "unknown due rule"),
    ("a.b: {description: x, workflows: {daily: every 0 hours}, overdue_after: 1 days}", "not an interval"),
    ("a.b: {description: x, workflows: {watch: fomc_decision_day}, overdue_after: 1 days}", "at least one `every"),
    ("a.b: {description: x, workflows: {daily: every 1 days}, overdue_after: 1 days, run_after: [c.d]}", "unknown tasks"),
    (("a.b: {description: x, workflows: {daily: every 1 days}, overdue_after: 1 days, uses_nse: true,"
      " visitor_refreshable: true}"), "never visitor-refreshable"),
    ("a.b: {description: x, workflows: {daily: every 1 days}, overdue_after: 1 days, enabled: 'no'}", "true or false"),
    ("a.b: {description: x, workflows: {daily: every 1 days}, overdue_after: soon}", "not an interval"),
    ("a.b: {description: x, workflows: {daily: every 1 days}, overdue_after: 1 days, schedule: x}", "unknown keys"),
    ("A.B: {description: x, workflows: {daily: every 1 days}, overdue_after: 1 days}", "lower case"),
])
def test_bad_config_is_refused(tmp_path, body, message):
    f = tmp_path / "tasks.yaml"
    f.write_text(body)
    with pytest.raises(config.ConfigError, match=message):
        config.load(f)


def test_a_task_the_schedule_never_runs_is_marked_hand_run():
    """A task whose due() refuses a scheduled workflow outright would read "Update delayed" once its window passes,
    with nothing late, unless its config says it is hand-run (which sets the window to the data's cadence)."""
    configs = config.load()
    refused = set()
    for task in build_tasks(configs, registry())[0]:
        for wf in configs[task.key].workflows:
            refuses = False                       # a due() that reads the database doesn't refuse by rule
            with contextlib.suppress(AttributeError):
                refuses = not task.due(None, wf).due   # no database: only a refusal by rule answers without one
            if refuses:
                refused.add(task.key)
    assert refused == {k for k, t in configs.items() if t.hand_run} == {"equity.kpi_tables", "budget.papers"}


def test_a_hand_run_task_needs_a_long_window(tmp_path):
    f = tmp_path / "tasks.yaml"
    f.write_text("a.b: {description: x, workflows: {weekly: every 6 days}, overdue_after: 10 days, hand_run: true}")
    with pytest.raises(config.ConfigError, match="hand-run task needs"):
        config.load(f)


@pytest.mark.db
def test_sync_updates_the_public_stale_window():
    """The row visitors read takes a changed window without its task running again."""
    tasks = config.load()
    with psycopg.connect(JOB, autocommit=True) as c:
        config.sync(c, tasks)
    with psycopg.connect(ADMIN, autocommit=True) as c:
        # The row as the pilot's one hand run left it (a fresh database has none: the task never ran there).
        c.execute("""insert into core.task_freshness (task_key, label, status, last_success_at, stale_after)
                     values ('equity.kpi_tables', 'KPI pilot', 'ok', now() - interval '40 days', interval '10 days')
                     on conflict (task_key) do update set status = excluded.status,
                       last_success_at = excluded.last_success_at, stale_after = excluded.stale_after""")
    with psycopg.connect(JOB, autocommit=True) as c:
        config.sync(c, tasks)
    with psycopg.connect(ADMIN) as c:
        row = c.execute("""select f.stale_after, v.status from core.task_freshness f
                           join api.task_freshness v using (task_key) where task_key = 'equity.kpi_tables'""").fetchone()
    assert row == (timedelta(days=100), "ok")


@pytest.mark.db
def test_sync_mirrors_the_config_into_ops_task(tmp_path):
    disabled = config.load(with_reactions_disabled(tmp_path))
    tasks = config.load()
    try:
        with psycopg.connect(JOB, autocommit=True) as c:
            config.sync(c, disabled)
        with psycopg.connect(ADMIN) as c:
            off = c.execute("select enabled from ops.task where key = 'policy.reactions'").fetchone()[0]
            off_health = c.execute("select is_overdue from ops.task_health where key = 'policy.reactions'").fetchone()[0]
    finally:
        with psycopg.connect(JOB, autocommit=True) as c:
            config.sync(c, tasks)
            config.sync(c, tasks)                 # idempotent
    assert off is False
    assert off_health is False                    # disabled: the health page doesn't flag it
    with psycopg.connect(ADMIN) as c:
        rows = {r[0]: r[1:] for r in c.execute(
            "select key, workflows, due_rules, run_after, min_interval, overdue_after, enabled from ops.task")}
    for key, t in tasks.items():
        assert rows[key] == (list(t.workflows), t.rules, list(t.run_after), t.min_interval, t.overdue_after, t.enabled)
    assert rows["policy.fed_documents"][1] == {"daily": "every 16 hours or fomc_catch_up", "watch": "fomc_decision_day"}
    assert rows["policy.reactions"][-1] is True


def test_build_tasks_configures_registered_classes_and_names_the_rest(tmp_path):
    class Fed(Task):
        key = "policy.fed_documents"
    tasks, missing = build_tasks(config.load(with_reactions_disabled(tmp_path)),
                                 {"policy.fed_documents": Fed, "policy.reactions": Fed})
    assert [t.key for t in tasks] == ["policy.fed_documents"]     # reactions is disabled, so it isn't built
    fed = tasks[0]
    assert fed.workflows == ("daily", "watch") and fed.rules["watch"] == "fomc_decision_day"
    assert fed.run_after == ("policy.calendar",) and fed.min_interval == timedelta(hours=16)
    # cmdbar.examples is named since K-11a (#626) enabled it: a disabled task is neither built nor named
    assert sorted(missing) == ["budget.papers", "cmdbar.examples", "cmdbar.log_retention", "crypto.coingecko_markets", "equity.beta", "equity.brsr", "equity.call_scores", "equity.call_text", "equity.call_transcripts", "equity.calls_ai", "equity.corporate_actions",
                               "equity.filings", "equity.guidance_scores", "equity.kpi_tables",
                               "equity.metrics", "equity.prices", "equity.rate_reactions", "equity.related_parties", "equity.results_reactions", "equity.segment_changes",
                               "equity.shareholding", "equity.snapshot", "equity.statements", "equity.universe",
                               "equity.valuation", "equity.valuation_inputs",
                               "ipo.benchmark", "ipo.corporate_actions", "ipo.issues", "ipo.listing_prices", "ipo.performance", "ipo.pipeline",
                               "ipo.subscription", "policy.actuals", "policy.ai_batch", "policy.calendar", "policy.market_series",
                               "policy.rate_cycles", "policy.rbi_documents", "site.quality_summary", "us.beta",
                               "us.corporate_actions", "us.filings", "us.metrics", "us.prices", "us.snapshot",
                               "us.universe", "us.valuation", "us.valuation_inputs"]


def test_trigger_and_project_ref():
    assert resolve_trigger(None, {"GITHUB_EVENT_NAME": "schedule"}) == "schedule"
    assert resolve_trigger("cli", {"GITHUB_EVENT_NAME": "schedule"}) == "schedule"
    assert resolve_trigger(None, {"GITHUB_EVENT_NAME": "workflow_dispatch"}) == "cli"   # a manual dispatch
    assert resolve_trigger("admin", {"GITHUB_EVENT_NAME": "workflow_dispatch"}) == "admin"
    assert resolve_trigger(None, {}) == "cli"
    pooler = "postgresql://job_writer.abcdefghijklmnopqrst@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
    assert project_ref(pooler) == "abcdefghijklmnopqrst"
    assert project_ref("host=localhost dbname=ft user=job_writer") is None


def test_refresh_skips_the_due_check_except_an_nse_tasks_minimum_interval():
    t = Task(); t.key, t.rules, t.min_interval = "x.y", {"weekly": "every 7 days"}, timedelta(days=7)
    assert refresh_force(t, False) is True and "refresh" not in t.rules
    t.uses_nse = True
    assert refresh_force(t, True) is True and "refresh" not in t.rules       # --force from the CLI
    assert refresh_force(t, False) is False and t.rules["refresh"] == "every 10080 minutes"


@pytest.mark.parametrize("argv, env, message", [
    (["--workflow", "refresh"], {}, "needs --task"),
    (["--workflow", "backfill", "--since", "2019-01-01"], {}, "needs --task"),
    (["--workflow", "daily", "--request-id", "4"], {}, "for refresh runs"),
    (["--workflow", "daily", "--since", "2019-01-01"], {}, "for backfill runs"),
    (["--workflow", "backfill", "--task", "policy.calendar", "--since", "2020-01-02", "--until", "2020-01-01"], {},
     "after --until"),
    (["--workflow", "watch", "--as-of", "2026-09-17", "--target", "production"], {}, "dev project only"),
    (["--workflow", "daily", "--as-of", "2026-09-17"], {}, "dev project only"),
    (["--workflow", "daily"], {"GITHUB_EVENT_NAME": "schedule"}, "always targets production"),
    (["--workflow", "refresh", "--task", "policy.nope"], {}, "unknown task"),
    (["--workflow", "refresh", "--task", "policy.reactions", "--config", "DISABLED"], {}, "disabled"),
    (["--workflow", "refresh", "--task", "policy.calendar"], {}, "isn't built yet"),
    (["--workflow", "weekly", "--task", "policy.fed_documents"], {}, "doesn't run in the weekly"),
    (["--workflow", "daily"], {"JOB_DATABASE_URL": " "}, "JOB_DATABASE_URL is not set"),
    (["--workflow", "daily", "--as-of", "28-10-2026"], {}, "not a date"),
])
def test_cli_refuses_bad_arguments(capsys, tmp_path, argv, env, message):
    argv = [str(with_reactions_disabled(tmp_path)) if a == "DISABLED" else a for a in argv]

    class Fed(Task):
        key = "policy.fed_documents"
    with pytest.raises(SystemExit) as e:
        main(argv, env=env, registry={"policy.fed_documents": Fed})
    assert e.value.code == 2 and message in capsys.readouterr().err


def test_blank_workflow_inputs_mean_not_given(capsys):
    # The workflows pass blank inputs as "" (e.g. --as-of "" on a scheduled watch); blank means not given.
    with pytest.raises(SystemExit):
        main(["--workflow", "watch", "--as-of", "", "--request-id", "", "--git-sha", "", "--github-run-id", ""],
             env={}, registry={})
    assert "JOB_DATABASE_URL is not set" in capsys.readouterr().err


def test_only_prices_and_corporate_actions_run_daily_among_the_company_tasks():
    """Anand, 8 Dec 2026: closing prices and corporate actions daily (weekly as the fallback); the rest stays weekly."""
    tasks = config.load()
    daily = {"equity.prices", "equity.corporate_actions", "us.prices", "us.corporate_actions"}
    assert {k for k, t in tasks.items() if k.startswith(("equity.", "us.")) and "daily" in t.rules} == daily
    for k in daily:
        assert tasks[k].rules == {"daily": "every 16 hours", "weekly": "every 6 days"}
        assert tasks[k].overdue_after.days == 3
