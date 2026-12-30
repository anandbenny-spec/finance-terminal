"""policy.actuals: the curated list's checks, and the task through the runner against the test database as job_writer."""
import copy
from datetime import date

import psycopg
import pytest
import yaml
from conftest import dsn

from ft.jobs.runner import run
from ft.jobs.tasks.india_actuals import PolicyActuals
from ft.policy import actuals

JOB, ADMIN = dsn("job_writer"), dsn("postgres")
TODAY = date(2026, 12, 30)


def raw():
    return yaml.safe_load(actuals.CONFIG.read_text())


def test_the_committed_list_is_valid_and_matches_the_approved_sample():
    rows = actuals.load(today=TODAY)
    values = {(r.variable, r.start): str(r.value) for r in rows}
    assert values["cpi", date(2025, 7, 1)] == "1.55"          # the first estimate, not the later final 1.61
    assert values["cpi", date(2026, 1, 1)] == "2.75"
    assert [values["gdp", date(y, m, 1)] for y, m in ((2025, 4), (2025, 7), (2025, 10), (2026, 1))] == [
        "7.8", "8.2", "7.8", "7.8"]


def test_the_older_releases_keep_the_first_estimate_and_the_two_lockdown_gaps():
    rows = actuals.load(today=TODAY)
    values = {(r.variable, r.start): str(r.value) for r in rows}
    assert min(r.start for r in rows if r.variable == "cpi") == date(2018, 10, 1)
    assert min(r.start for r in rows if r.variable == "gdp") == date(2018, 10, 1)
    assert ("cpi", date(2020, 4, 1)) not in values and ("cpi", date(2020, 5, 1)) not in values
    assert set(raw()["gaps"]["cpi"]) == {"2020-04", "2020-05"}
    # where the next release revised the figure, the first one is kept: June 2020 (later 6.23), July 2020 (6.73)
    assert (values["cpi", date(2020, 6, 1)], values["cpi", date(2020, 7, 1)]) == ("6.09", "6.93")
    assert values["gdp", date(2020, 4, 1)] == "-23.9"         # later revised to -24.4


@pytest.mark.parametrize("change, message", [
    (lambda d: d["cpi"].append(dict(d["cpi"][0])), "listed twice"),
    (lambda d: d["cpi"].pop(3), "is missing"),
    (lambda d: d["gdp"][0].update(released_on=date(2026, 10, 30)), "days after the period"),
    (lambda d: d["cpi"][0].update(base_year="2012"), "base year"),
    (lambda d: d["cpi"][0].update(url="https://www.rbi.org.in/x"), "MoSPI's or PIB's"),
    (lambda d: d["cpi"][0].update(value="55.4"), "outside"),
    (lambda d: d["gdp"][0].update(quarter="2026-08"), "not a quarter"),
])
def test_a_fault_refuses_the_whole_list(change, message):
    data = copy.deepcopy(raw())
    change(data)
    with pytest.raises(actuals.ActualsError, match=message):
        actuals.parse(data, TODAY)


def test_a_named_gap_is_allowed():
    data = copy.deepcopy(raw())
    dropped = data["cpi"].pop(3)
    data["gaps"]["cpi"][dropped["month"]] = "not published"
    assert len(actuals.parse(data, TODAY)) == len(data["cpi"]) + len(data["gdp"])


@pytest.mark.db
def test_the_task_loads_once_and_logs_a_change(tmp_path):
    f = tmp_path / "actuals.yaml"

    class Test(PolicyActuals):
        key, curated_path, workflows = "test.actuals", f, ("refresh",)
    f.write_text(actuals.CONFIG.read_text())
    count = "select count(*) from policy.actual"
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("""insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
                     values ('test.actuals', 'test', 'actuals test', '{weekly}', '1 day', '3 days', false)
                     on conflict (key) do nothing""")
    try:
        assert run(JOB, "refresh", [Test()], force=True) == 0
        with psycopg.connect(ADMIN) as c:
            assert c.execute(count).fetchone()[0] == len(actuals.load(f))
        assert run(JOB, "refresh", [Test()], force=True) == 0          # nothing changed: nothing logged
        f.write_text(f.read_text().replace('value: "5.54"', 'value: "5.55"', 1))   # Sep 2026, the first such
        assert run(JOB, "refresh", [Test()], force=True) == 0
        with psycopg.connect(ADMIN) as c:
            old = c.execute("select old_row->>'value' from policy.actual_revision where variable = 'cpi'").fetchall()
            assert old == [("5.54",)]
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as c:
            c.execute("delete from policy.actual_revision")
            c.execute("delete from policy.actual")
