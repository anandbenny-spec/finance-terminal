"""Exercise the hosted scorer with correlated probe, access and primary-read records."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

PROBE = Path(__file__).resolve().parents[2] / "ops/calls-delivery/preview-probe.py"
DEFAULT = "/companies/calls-fixture/calls"
QUARTER = f"{DEFAULT}/q1-fy27"
DEPLOYMENT = "dpl_fixture"
PUBLISHED = 30
ORIGIN = datetime(2026, 12, 6, tzinfo=UTC)


def at(seconds):
    return (ORIGIN + timedelta(seconds=seconds)).isoformat()


class PreviewProbeTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.samples = []
        self.next_request = 0
        self.access = []
        self.runtime = []
        self.timeline = {
            "scenario": "daily-dispatch", "default": DEFAULT, "quarter": QUARTER,
            "invalidation": at(10), "dispatch": at(11), "runnerStart": at(12), "restore": at(14),
            "manifest": [],
        }
        for path in (DEFAULT, QUARTER, "/earnings"):
            for variant in ("html", "rsc", "segment:/_index", "segment:/_tree"):
                current = {"digest": "a" * 64, "revision": "2.1", "renderId": "build/2"}
                previous = {"digest": "b" * 64, "revision": "1.1", "renderId": "build/1"}
                self.timeline["manifest"].append(dict(current, path=path, variant=variant, completedAt=at(PUBLISHED)))
                self.attempt(path, variant, 2, 3, 200, previous, 2.5)
                # This request saw no manifest, but its response arrived after recovery.
                self.attempt(path, variant, 23, 34, 503, {"status": 503, "reason": "pending revision"}, 25)
                self.attempt(path, variant, 28, 33, 200, current, 32)

        self.positive = {"path": "/about", "started": at(4), "status": 200, "providerId": "edge::control"}
        self.access.append(self.log("request", "control", "/about", 4.1, httpStatus=200))
        self.runtime.append(self.log("log", "control", "/about", 4.2,
                                     message=json.dumps({"phase": "calls-api-outbound"})))

    def log(self, kind, request_id, path, time, **fields):
        return {"type": kind, "data": dict(fields, requestId=request_id, requestPath=path,
                                          timestamp=at(time), deploymentId=DEPLOYMENT)}

    def attempt(self, path, variant, started, received, status, read, read_time):
        request_id = f"r{self.next_request}"
        self.next_request += 1
        full_id = f"edge::{request_id}"
        sample = {"path": path, "variant": variant, "started": at(started), "received": at(received),
                  "requestId": full_id, "providerId": full_id, "status": status}
        if status == 200:
            sample.update(read, sha256=read["digest"], completedAt=at(1 if started < 10 else PUBLISHED),
                          contentType="text/html" if variant == "html" else "text/x-component")
        else:
            sample.update(withheldOnly=True, cacheControl="private, no-store, max-age=0")
        self.samples.append(sample)
        self.access.append(self.log("request", request_id, path, started + .1, httpStatus=status))
        context = {"phase": "calls-visitor", "requestId": full_id, "path": path, "variant": variant}
        self.runtime.append(self.log("log", request_id, path, started + .2,
                                     message=json.dumps(dict(context, event="arrival"))))
        self.runtime.append(self.log("log", request_id, path, read_time, message=json.dumps(dict(context, **read))))

    def write(self, name, data):
        path = self.directory / name
        path.write_text(data)
        return str(path)

    def lines(self, name, records, *, export=False):
        if export:
            records = [*records, {"type": "summary", "recordsReturned": len(records), "excludedIntervals": [],
                                  "pagination": {"hasMore": False, "next": None},
                                  "timeRange": {"start": at(0), "end": at(400)}}]
        return self.write(name, "".join(json.dumps(record) + "\n" for record in records))

    def score(self):
        return subprocess.run([
            sys.executable, str(PROBE), "score", self.lines("probes", self.samples),
            self.write("timeline", json.dumps(self.timeline)), "--positive-control",
            self.write("control", json.dumps(self.positive)), "--deployment", DEPLOYMENT,
            "--cover-through", at(400), "--requests", self.lines("access", self.access, export=True),
            "--runtime", self.lines("runtime", self.runtime, export=True),
        ], capture_output=True, text=True, check=False)

    def baseline_setup(self):
        self.samples = self.samples[::3]
        ids = {sample["providerId"].split("::")[-1] for sample in self.samples} | {"control"}
        self.access = [row for row in self.access if row["data"]["requestId"] in ids]
        self.runtime = [row for row in self.runtime if row["data"]["requestId"] in ids]
        evidence = "segment:/quarter-evidence"
        read = {key: self.samples[0][key] for key in ("digest", "revision", "renderId")}
        self.attempt(QUARTER, evidence, 2, 3, 200, read, 2.5)
        self.positive["received"] = at(5)
        self.snapshot = {
            "default": DEFAULT, "quarter": QUARTER, "segments": ["/quarter-evidence"], "sampledAt": at(1.5),
            "manifest": [{key: sample[key] for key in ("path", "variant", "digest", "revision", "renderId",
                                                       "completedAt")} for sample in self.samples],
        }

    def baseline(self):
        return subprocess.run([
            sys.executable, str(PROBE), "baseline", self.lines("probes", self.samples),
            self.write("snapshot", json.dumps(self.snapshot)), "--positive-control",
            self.write("control", json.dumps(self.positive)), "--deployment", DEPLOYMENT,
            "--cover-through", at(400), "--requests", self.lines("access", self.access, export=True),
            "--runtime", self.lines("runtime", self.runtime, export=True),
        ], capture_output=True, text=True, check=False)

    def test_baseline_matches_first_200_for_all_13_variants(self):
        self.baseline_setup()
        check = self.baseline()
        self.assertEqual(check.returncode, 0, check.stderr)
        result = json.loads(check.stdout)
        self.assertEqual(result["baselineVariants"], 13)
        self.assertIn("segment:/quarter-evidence", {row["variant"] for row in result["first200"]})

    def test_baseline_rejects_a_bad_first_200_even_if_a_later_200_matches(self):
        self.baseline_setup()
        evidence = self.samples[-1]
        read = {key: evidence[key] for key in ("digest", "revision", "renderId")}
        self.attempt(QUARTER, evidence["variant"], 6, 7, 200, read, 6.5)
        evidence["sha256"] = "0" * 64
        check = self.baseline()
        self.assertNotEqual(check.returncode, 0)
        self.assertIn("first baseline 200 did not match", check.stderr)

    def test_baseline_requires_an_ordinary_page_positive_control(self):
        self.baseline_setup()
        path = DEFAULT + ".rsc"
        self.positive["path"] = path
        self.access[-2]["data"]["requestPath"] = path
        check = self.baseline()
        self.assertNotEqual(check.returncode, 0)
        self.assertIn("ordinary-page positive control", check.stderr)

    def test_baseline_rejects_unmatched_guarded_url_forms(self):
        self.baseline_setup()
        for path in (DEFAULT + ".rsc", QUARTER + ".segments/quarter-evidence.segment.rsc", "/earnings.rsc"):
            with self.subTest(path=path):
                self.access.append(self.log("request", "extra", path, 2.1, httpStatus=200))
                check = self.baseline()
                self.assertNotEqual(check.returncode, 0)
                self.assertIn("unmatched guarded access", check.stderr)
                self.access.pop()

    def test_current_read_allows_crossing_200_and_missing_read_allows_overlapping_503(self):
        score = self.score()
        self.assertEqual(score.returncode, 0, score.stderr)
        result = json.loads(score.stdout)
        self.assertEqual(result["startedBeforeManifestCompletion200s"], 12)
        self.assertEqual(max(result["seconds"].values()), 23)
        self.assertEqual(result["visitorAudit"]["visitorRequests"], 36)

    def test_matching_http_200_fails_when_primary_had_no_current_manifest(self):
        outcome = self.runtime[5]["data"]
        message = json.loads(outcome["message"])
        for field in ("digest", "revision", "renderId"):
            del message[field]
        outcome["message"] = json.dumps(dict(message, status=503, reason="pending revision"))
        outcome["timestamp"] = at(29)
        score = self.score()
        self.assertNotEqual(score.returncode, 0)
        self.assertIn("200 did not match the primary read", score.stderr)

    def test_the_only_withheld_bodies_are_the_static_page_and_the_navigation_line(self):
        spec = importlib.util.spec_from_file_location("preview_probe", PROBE)
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        for path, link in (("/companies/tcs/calls", b'href="/companies/tcs"'),
                           ("/companies/tcs/calls/q1-fy27", b'href="/companies/tcs"'), ("/earnings", None)):
            page = probe.withheld(path, "html")
            self.assertTrue(page.startswith(b"<!doctype html>"), path)
            self.assertIn(b"This page is being updated. Please try again in a few minutes.", page)
            if link:
                self.assertIn(link, page)
            else:
                self.assertNotIn(b"/companies/", page)
            for variant in ("rsc", "segment:/_tree"):
                self.assertEqual(probe.withheld(path, variant), b"Prepared page temporarily unavailable")

    def test_missing_manifest_requires_generic_body_and_no_store(self):
        withdrawal = self.samples[1]
        for field, invalid in (("withheldOnly", False), ("cacheControl", "private, max-age=0")):
            with self.subTest(field=field):
                original = withdrawal[field]
                withdrawal[field] = invalid
                score = self.score()
                self.assertNotEqual(score.returncode, 0)
                self.assertIn("unsafe 503", score.stderr)
                withdrawal[field] = original

    def test_response_metadata_must_match_the_same_primary_read(self):
        for field in ("revision", "renderId", "sha256", "requestId"):
            with self.subTest(field=field):
                sample = self.samples[2]
                original = sample[field]
                sample[field] = "incorrect"
                score = self.score()
                self.assertNotEqual(score.returncode, 0)
                self.assertIn("mismatched visitor log" if field == "requestId" else "primary read", score.stderr)
                sample[field] = original

    def expiry(self, scenario="expiry", logged="clockExpired"):
        """The same samples, with the clock (or ordinary new data) as the only cause: the old page is kept until its
        replacement is ready."""
        self.timeline["scenario"] = scenario
        for index in range(1, len(self.samples), 3):
            sample, before = self.samples[index], self.samples[index - 1]
            kept = {key: before[key] for key in ("digest", "revision", "renderId")}
            for field in ("withheldOnly", "cacheControl"):
                sample.pop(field)
            sample.update(kept, status=200, sha256=kept["digest"], completedAt=before["completedAt"],
                          contentType=before["contentType"])
            self.access[index]["data"]["httpStatus"] = 200
            outcome = self.runtime[2 * index + 1]["data"]
            message = json.loads(outcome["message"])
            del message["status"], message["reason"]
            outcome["message"] = json.dumps(dict(message, **kept, **{logged: True}))

    def test_expiry_accepts_the_kept_page_until_its_replacement(self):
        self.expiry()
        score = self.score()
        self.assertEqual(score.returncode, 0, score.stderr)

    def test_a_data_update_accepts_the_kept_page_only_when_logged_as_superseded(self):
        self.expiry("data-update", "superseded")
        score = self.score()
        self.assertEqual(score.returncode, 0, score.stderr)
        self.timeline["scenario"] = "expiry"
        score = self.score()
        self.assertNotEqual(score.returncode, 0)
        self.assertIn("not logged as clockExpired", score.stderr)

    def test_a_data_update_rejects_a_withdrawal_inside_the_grace(self):
        self.timeline["scenario"] = "data-update"
        score = self.score()
        self.assertNotEqual(score.returncode, 0)
        self.assertIn("withdrawn inside the data grace", score.stderr)

    def test_a_kept_page_counts_only_for_expiry(self):
        self.expiry()
        self.timeline["scenario"] = "daily-dispatch"
        score = self.score()
        self.assertNotEqual(score.returncode, 0)
        self.assertIn("incorrect or stale 200", score.stderr)

    def test_expiry_rejects_a_withdrawal_inside_the_grace(self):
        self.timeline["scenario"] = "expiry"
        score = self.score()
        self.assertNotEqual(score.returncode, 0)
        self.assertIn("withdrawn inside the clock grace", score.stderr)

    def test_expiry_rejects_the_old_page_after_its_replacement(self):
        self.expiry()
        stale = {key: self.samples[0][key] for key in ("digest", "revision", "renderId")}
        self.attempt(DEFAULT, "html", 40, 41, 200, stale, 40.5)
        self.samples[-1]["completedAt"] = at(1)
        score = self.score()
        self.assertNotEqual(score.returncode, 0)
        self.assertIn("incorrect or stale 200", score.stderr)

    def test_late_recovery_still_fails(self):
        self.samples[-1]["received"] = at(311)
        score = self.score()
        self.assertNotEqual(score.returncode, 0)
        self.assertIn("recovery exceeded approved limit", score.stderr)

    def test_stale_primary_revision_cannot_count_as_recovery(self):
        sample = self.samples[2]
        sample["revision"] = "1.1"
        outcome = self.runtime[5]["data"]
        outcome["message"] = json.dumps(dict(json.loads(outcome["message"]), revision="1.1"))
        score = self.score()
        self.assertNotEqual(score.returncode, 0)
        self.assertIn("incorrect or stale 200", score.stderr)

    def test_post_response_render_or_api_read_still_fails(self):
        for phase in ("render-start", "calls-api-outbound"):
            with self.subTest(phase=phase):
                self.runtime.append(self.log("log", "r2", DEFAULT, 35, message=json.dumps({"phase": phase})))
                score = self.score()
                self.assertNotEqual(score.returncode, 0)
                self.assertIn("unexpected render or Data API read", score.stderr)
                self.runtime.pop()
