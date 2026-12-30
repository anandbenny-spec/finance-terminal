"""Phone alerts: `/api/admin/phone-alerts` (the gate, the checks, what is never returned) and the sender's SQL
(web/ops/alerts/store.mjs) run as `job_writer` against the test database, through Node and psql as the workflow runs it."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from ft.api import cmdbar as api
from ft.api.admin_auth import AdminUser, require_admin
from ft.api.app import app
from ft.api.cmdbar_admin import examples_store
from ft.cmdbar import route as route_mod

STORE = Path(__file__).resolve().parents[2] / "web" / "ops" / "alerts" / "store.mjs"
KEY, P256, AUTH = "K" * 87, "p" * 87, "a" * 22
PHONE = "https://fcm.googleapis.com/fcm/send/py-test"
ON = {"on": True, "endpoint": PHONE, "p256dh": P256, "auth": AUTH}


class Store(api.FunctionStore):
    def __init__(self, answer=None, fail=False):
        self.answer, self.fail, self.calls = answer or {"public_key": KEY, "devices": []}, fail, []

    def _rpc(self, fn, args, *, empty_ok=False):
        self.calls.append((fn, args))
        if self.fail:
            raise route_mod.StoreError(f"{fn}: Data API answered 404")
        return self.answer


def client(store, admin=True):
    app.dependency_overrides[examples_store] = lambda: store
    if admin:
        app.dependency_overrides[require_admin] = lambda: AdminUser("a", "a@example.com")
    return TestClient(app)


@pytest.fixture(autouse=True)
def clear():
    yield
    app.dependency_overrides.clear()


def test_without_an_admin_token_nothing_reaches_the_store():
    store = Store()
    c = client(store, admin=False)
    for headers in ({}, {"Authorization": "Bearer nonsense"}):
        assert c.get("/api/admin/phone-alerts", headers=headers).status_code in (401, 503)
        assert c.post("/api/admin/phone-alerts", headers=headers, json=ON).status_code in (401, 503)
    assert store.calls == []


def test_the_state_and_a_switch_on_and_off():
    store = Store()
    c = client(store)
    got = c.get("/api/admin/phone-alerts")
    assert got.status_code == 200 and got.headers["cache-control"] == "no-store"
    assert got.json() == {"public_key": KEY, "devices": []}
    assert c.post("/api/admin/phone-alerts", json=ON).status_code == 200
    assert c.post("/api/admin/phone-alerts", json={"on": False, "endpoint": PHONE}).status_code == 200
    assert store.calls[1:] == [
        ("phone_alerts_set", {"p_endpoint": PHONE, "p_p256dh": P256, "p_auth": AUTH, "p_on": True}),
        ("phone_alerts_set", {"p_endpoint": PHONE, "p_p256dh": None, "p_auth": None, "p_on": False})]


@pytest.mark.parametrize("body", [
    {}, {**ON, "on": "yes"}, {**ON, "endpoint": "http://fcm.googleapis.com/x"}, {**ON, "endpoint": "https://x/" + "a" * 3000},
    {**ON, "p256dh": "short"}, {**ON, "auth": None}, [ON], "x" * 5000,
])
def test_a_malformed_request_is_refused_before_the_store(body):
    store = Store()
    assert client(store).post("/api/admin/phone-alerts", json=body).status_code == 400
    assert store.calls == []


@pytest.mark.parametrize("store", [Store(fail=True), Store(answer={"devices": "x"}), Store(answer=["x"])])
def test_a_failing_or_odd_store_is_a_bare_503(store):
    r = client(store).get("/api/admin/phone-alerts")
    assert r.status_code == 503 and "404" not in r.text


# ---------------------------------------------------------------- the sender's SQL, as job_writer

def _node(code, url):
    return subprocess.run(["node", "--input-type=module", "-e", code, url], check=False, capture_output=True, text=True, timeout=60)

def test_the_senders_sql_runs_as_job_writer():
    conninfo = os.environ.get("TEST_PG_CONNINFO")
    if not conninfo:
        pytest.skip("TEST_PG_CONNINFO is not set")
    if not shutil.which("node") or not shutil.which("psql"):
        pytest.skip("node and psql are needed")
    info = psycopg.conninfo.conninfo_to_dict(conninfo)
    url = f"postgresql://job_writer@{info.get('host', 'localhost')}:{info.get('port', 5432)}/{info['dbname']}"
    with psycopg.connect(conninfo, user="postgres", autocommit=True) as db:
        db.execute("truncate ops.phone_alert_key, ops.phone_alert_device, ops.phone_alert_sent")
        script = f"""
          const {{ store }} = await import({json.dumps(STORE.as_uri())});
          const s = store(process.argv[1]);
          await s.publishKey({json.dumps(KEY)});
          await s.publishKey({json.dumps(KEY)});
          const before = await s.read();
          await s.handled(["it's:one", "two"], false);
          await s.handled(["two"], true);
          await s.handled([], true);
          console.log(JSON.stringify({{ before, after: await s.read() }}));
        """
        first = _node(script, url)
        assert first.returncode == 0, first.stderr
        got = json.loads(first.stdout)
        assert got["before"]["handled"] == [] and got["before"]["devices"] == []
        assert sorted(got["after"]["handled"]) == ["it's:one", "two"]

        db.execute("insert into ops.phone_alert_device (endpoint, p256dh, auth, public_key) values (%s, %s, %s, %s)",
                   (PHONE, P256, AUTH, KEY))
        second = _node(f"""
          const {{ store }} = await import({json.dumps(STORE.as_uri())});
          const s = store(process.argv[1]);
          const [phone] = (await s.read()).devices;
          await s.device(phone.id, "sent");
          await s.device(phone.id, "gone");
          console.log(JSON.stringify({{ phone, left: (await s.read()).devices }}));
        """, url)
        assert second.returncode == 0, second.stderr
        got = json.loads(second.stdout)
        assert got["phone"]["publicKey"] == KEY and got["phone"]["endpoint"] == PHONE and got["left"] == []
        assert db.execute("select last_sent_at is not null and disabled_at is not null from ops.phone_alert_device").fetchone()[0]
        db.execute("truncate ops.phone_alert_key, ops.phone_alert_device, ops.phone_alert_sent")

    broken = _node(f"const {{ store }} = await import({json.dumps(STORE.as_uri())});"
                   " await store('postgresql://job_writer:shh@localhost:1/x', []).read();", url)
    assert broken.returncode != 0 and "read: psql exit" in broken.stderr and ":shh@" not in broken.stderr
