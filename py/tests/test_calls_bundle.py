"""The deployed Calls build the worker restores (#620): one target each, one commit each, and nothing changed since."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("calls_bundle", ROOT / "ops/calls-delivery/bundle.py")
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)
DEPLOYMENT, PROJECT = "dpl_fixture", "prj_fixture"


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null", *args],
                          cwd=root, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    (root / "web").mkdir(parents=True)
    (root / "web/package-lock.json").write_text("{}")
    (root / ".gitignore").write_text(".next/\n")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "fixture")
    sha = git(root, "rev-parse", "HEAD")
    build = root / "web/.next"
    for name in bundle.REQUIRED_FILES + ("server/chunks/a.js", "static/chunks/b.js"):
        (build / name).parent.mkdir(parents=True, exist_ok=True)
        (build / name).write_text("{}")
    (build / "BUILD_ID").write_text(f"calls-{sha}-1")
    settings(monkeypatch, "production")
    monkeypatch.setenv("CALLS_SOURCE_SHA", sha)
    monkeypatch.setenv("CALLS_DEPLOYMENT_ID", DEPLOYMENT)
    monkeypatch.setenv("CALLS_VERCEL_PROJECT_ID", PROJECT)
    monkeypatch.setenv("VERCEL_TOKEN", "token")
    monkeypatch.setattr(bundle, "require_protection", lambda hostname: None)
    return root


def settings(monkeypatch, name):
    monkeypatch.setenv("CALLS_TARGET", name)
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_URL", f"https://{bundle.TARGETS[name]['ref']}.supabase.co")
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_ANON_KEY", f"sb_publishable_{name}")


def vercel(monkeypatch, root, **changes):
    """Vercel's answer for the fixture deployment."""
    meta = bundle.fingerprint(root, bundle.inventory(root / "web"))
    answer = {"id": DEPLOYMENT, "projectId": PROJECT, "readyState": "READY", "target": "production", "alias": [],
              "url": "fixture.vercel.app", "meta": meta} | changes

    class Response:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self, *_): return json.dumps(answer).encode()
    monkeypatch.setattr(bundle, "urlopen", lambda *_a, **_k: Response())


def packed(monkeypatch, root, tmp_path):
    vercel(monkeypatch, root)
    archive = tmp_path / f"{DEPLOYMENT}.tar.gz"
    bundle.pack(root, archive)
    monkeypatch.setenv("CALLS_ARCHIVE_SHA256", bundle.digest_file(archive))
    (root / "web/.next").rename(tmp_path / "original")
    return archive


def test_a_production_build_is_packed_and_restored_unchanged(checkout, monkeypatch, tmp_path, capsys):
    archive = packed(monkeypatch, checkout, tmp_path)
    bundle.restore(checkout, archive)
    assert capsys.readouterr().out.splitlines()[-1] == (checkout / "web/.next/BUILD_ID").read_text()


def test_one_targets_build_cannot_be_restored_for_the_other(checkout, monkeypatch, tmp_path):
    archive = packed(monkeypatch, checkout, tmp_path)
    settings(monkeypatch, "dev")
    with pytest.raises(ValueError, match="settings differ"):
        bundle.restore(checkout, archive)


def test_a_changed_archive_is_refused(checkout, monkeypatch, tmp_path):
    archive = packed(monkeypatch, checkout, tmp_path)
    archive.write_bytes(archive.read_bytes() + b"x")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        bundle.restore(checkout, archive)


@pytest.mark.parametrize("change", [{"target": None}, {"target": "preview"}, {"projectId": "prj_other"}, {"readyState": "ERROR"},
                                    {"alias": ["finance-terminal-phi.vercel.app"]}, {"meta": {}}])
def test_a_production_bundle_needs_a_staged_production_deployment(checkout, monkeypatch, tmp_path, change):
    vercel(monkeypatch, checkout, **change)
    with pytest.raises(ValueError, match="deployment"):
        bundle.pack(checkout, tmp_path / f"{DEPLOYMENT}.tar.gz")


def test_a_dev_bundle_refuses_a_production_deployment(checkout, monkeypatch, tmp_path):
    settings(monkeypatch, "dev")
    vercel(monkeypatch, checkout, target="production")
    with pytest.raises(ValueError, match="not a preview deployment"):
        bundle.pack(checkout, tmp_path / f"{DEPLOYMENT}.tar.gz")


def test_the_build_id_must_name_the_reviewed_commit(checkout):
    (checkout / "web/.next/BUILD_ID").write_text("calls-1")
    with pytest.raises(ValueError, match="must name the reviewed commit"):
        bundle.fingerprint(checkout, {})


@pytest.mark.parametrize("name", ["", "staging", "Production"])
def test_an_unknown_target_is_refused(monkeypatch, name):
    monkeypatch.setenv("CALLS_TARGET", name)
    with pytest.raises(ValueError, match="CALLS_TARGET"):
        bundle.target()


def test_the_other_projects_data_api_is_refused(monkeypatch):
    settings(monkeypatch, "production")
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_URL", f"https://{bundle.TARGETS['dev']['ref']}.supabase.co")
    with pytest.raises(ValueError, match="not production's"):
        bundle.anonymous_settings()
