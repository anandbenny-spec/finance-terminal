"""Independently sample protected Calls responses and score recovery against primary manifests."""
import argparse
import hashlib
import http.client
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from time import monotonic, sleep


WITHHELD = json.loads((Path(__file__).resolve().parents[2] / "web/lib/calls-delivery/unavailable.json").read_text())
MAX_BODY = 16 * 1024**2
PATH = re.compile(r"/companies/[a-z0-9-]+/calls(?:/[a-z0-9-]{1,40})?|/earnings")
SEGMENT_URL = re.compile(r"(.*)\.segments(/.*)\.segment\.rsc")
GRACE = {"clockExpired": "clock", "superseded": "data"}
DIGEST = re.compile(r"[0-9a-f]{64}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def when(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.tzinfo is not None, "timeline timestamps must include a UTC offset")
    return parsed


def targets(default, quarter, segments):
    require(PATH.fullmatch(default) and PATH.fullmatch(quarter) and
            default.startswith("/companies/") and default.endswith("/calls") and
            quarter.rsplit("/", 1)[0] == default, "expected one fixture default and one of its quarters")
    require(all(re.fullmatch(r"/[a-zA-Z0-9_@/?=+.$%()\[\]-]+", segment) for segment in segments),
            "invalid segment request header")
    return [(path, variant) for path in (default, quarter, "/earnings")
            for variant in ("html", "rsc", *(f"segment:{s}" for s in sorted(
                {"/_tree", "/_index"} | (set(segments) if path == quarter else set()))))]


def withheld(path, variant):
    """The one body a withheld response may have: the static page for a document, the plain line for navigation."""
    if variant != "html":
        return WITHHELD["navigation"].encode()
    company = re.fullmatch(r"/companies/([a-z0-9-]+)/calls(?:/[a-z0-9-]+)?", path)
    link = WITHHELD["company"].replace("{slug}", company[1]) if company else ""
    return WITHHELD["page"].replace("{company}", link).encode()


def guarded_path(path):
    segment = SEGMENT_URL.fullmatch(path)
    if segment:
        return PATH.fullmatch(segment[1]) is not None
    return PATH.fullmatch(path.removesuffix(".rsc")) is not None


def observe(args):
    require(re.fullmatch(r"[a-z0-9-]+\.vercel\.app", args.hostname), "expected protected Vercel deployment hostname")
    bypass = os.environ.get("CALLS_PREVIEW_BYPASS", "")
    require(bool(bypass) and 1 <= args.seconds <= 3600, "set preview bypass and a bounded capture duration")
    paths = targets(args.default, args.quarter, args.segment)
    stop = monotonic() + args.seconds
    lock = Lock()

    def sample(path, variant, stream):
        headers = {"x-vercel-protection-bypass": bypass, "Cache-Control": "no-cache", "Accept-Encoding": "identity"}
        if variant != "html":
            headers["RSC"] = "1"
        if variant.startswith("segment:"):
            headers["Next-Router-Prefetch"] = "1"
            headers["Next-Router-Segment-Prefetch"] = variant.removeprefix("segment:")
        while monotonic() < stop:
            started = utc_now()
            conn = http.client.HTTPSConnection(args.hostname, timeout=8)
            try:
                conn.request("GET", path, headers=headers)
                response = conn.getresponse()
                body = response.read(MAX_BODY + 1)
                require(len(body) <= MAX_BODY, "probe response exceeds size limit")
                record = {
                    "status": response.status, "sha256": hashlib.sha256(body).hexdigest(),
                    "withheldOnly": body == withheld(path, variant), "cacheControl": response.getheader("cache-control"),
                    "contentType": response.getheader("content-type"), "providerId": response.getheader("x-vercel-id"),
                    "requestId": response.getheader("x-calls-request-id"), "renderId": response.getheader("x-calls-render-id"),
                    "revision": response.getheader("x-calls-revision"), "digest": response.getheader("x-calls-sha256"),
                    "completedAt": response.getheader("x-calls-completed-at"),
                }
            except (OSError, http.client.HTTPException) as error:
                record = {"error": type(error).__name__}
            finally:
                conn.close()
            with lock:
                stream.write(json.dumps(dict(record, started=started, received=utc_now(), path=path, variant=variant)) + "\n")
                stream.flush()
            sleep(2)

    with args.output.open("x") as stream, ThreadPoolExecutor(max_workers=len(paths)) as pool:
        futures = [pool.submit(sample, path, variant, stream) for path, variant in paths]
        for future in futures:
            future.result()


def score(args):
    timeline = json.loads(args.timeline.read_text())
    invalidation = when(timeline["invalidation"])
    records = [json.loads(line) for line in args.capture.read_text().splitlines()]
    visitor_logs, audit_result = audit_attempts(args, records)
    scenarios = {"daily-dispatch": 5, "missed-dispatch": 40, "skipped-sweep": 40, "expiry": 40,
                 "data-update": 40, "interrupted-worker": 40}
    limit = scenarios[timeline["scenario"]]
    dispatch, runner, restore = (when(timeline[field]) for field in ("dispatch", "runnerStart", "restore"))
    require(invalidation <= dispatch <= runner <= restore, "invalid dispatch or startup timeline")
    paths = targets(timeline["default"], timeline["quarter"], timeline.get("segments", []))
    require(all((row["path"], row["variant"]) in paths for row in records),
            "unexpected route or variant in capture")
    manifest = {(item["path"], item["variant"]): item for item in timeline["manifest"]}
    require(len(manifest) == len(timeline["manifest"]) and set(manifest) == set(paths),
            "primary manifest must include every scored route and variant exactly once")
    first = {}
    providers = set()
    started_before_manifest_completion = 0
    for path, variant in paths:
        label = f"{path} {variant}"
        expected = manifest[path, variant]
        require(DIGEST.fullmatch(expected["digest"]), f"missing primary digest for {label}")
        published = when(expected["completedAt"])
        require(restore <= published, f"manifest preceded the measured restore for {label}")
        samples = sorted((r for r in records if (r["path"], r["variant"]) == (path, variant)),
                         key=lambda r: when(r["received"]))
        require(any(r.get("status") == 200 and when(r["received"]) < invalidation for r in samples),
                f"missing pre-invalidation baseline for {label}")
        withdrawals = []
        # A clock deadline, or new data that corrects and removes nothing, keeps the last page for up to 2 hours
        # (lib/calls-delivery/grace.mjs, migration 0059), and these scenarios' 40-minute limit falls inside that. The
        # reader logs which it was. Any other invalidation withdraws it at once.
        keeps = {"expiry": "clockExpired", "data-update": "superseded"}.get(timeline["scenario"])
        previous = [r for r in samples if r.get("status") == 200 and when(r["received"]) < invalidation][-1]
        kept = 0
        for sample in samples:
            started, received = (when(sample[key]) for key in ("started", "received"))
            require(started <= received, f"response preceded request for {label}")
            recovery_attempt = started >= invalidation
            if recovery_attempt:
                providers.add(sample["providerId"])
            # The reader emits the values returned by the primary for a verified
            # artifact, or "pending revision" when that statement found no manifest.
            # Manifest completedAt is assigned before commit, so neither it nor
            # client send time can establish what the primary statement saw.
            outcomes = [message for message in visitor_logs[sample["providerId"]]
                        if "digest" in message or "status" in message]
            require(len(outcomes) == 1, f"missing or ambiguous primary read outcome for {label}")
            result = outcomes[0]
            if sample.get("status") == 503:
                require(not (keeps and recovery_attempt), f"page withdrawn inside the {GRACE.get(keeps)} grace for {label}")
                directives = (sample.get("cacheControl") or "").split(",")
                require(sample["withheldOnly"] is True and "no-store" in {d.strip().lower() for d in directives},
                        f"unsafe 503 for {label}")
                require(result.get("status") == 503 and result.get("reason") == "pending revision",
                        f"503 without a missing current manifest for {label}")
                if recovery_attempt:
                    withdrawals.append(started)
                continue
            require(sample.get("status") == 200, f"unexpected probe result for {label}")
            content_type = "text/html" if variant == "html" else "text/x-component"
            require("status" not in result and
                    (sample.get("contentType") or "").split(";")[0] == content_type and
                    sample["sha256"] == sample.get("digest") and
                    all(sample.get(key) and sample[key] == result.get(key)
                        for key in ("digest", "renderId", "revision")),
                    f"200 did not match the primary read for {label}")
            if not recovery_attempt:
                continue
            if keeps and started < published and all(
                    sample[key] == previous[key] for key in ("digest", "renderId", "revision")):
                require(result.get(keeps) is True, f"the kept page was not logged as {keeps} for {label}")
                kept += 1
                continue
            require(all(sample[key] == expected[key] for key in ("digest", "renderId", "revision")) and
                    abs((published - when(sample["completedAt"])).total_seconds()) < .001,
                    f"incorrect or stale 200 for {label}")
            started_before_manifest_completion += started < published
            first.setdefault(label, received)
        require(label in first, f"no digest-matched 200 for {label}")
        if keeps:
            require(kept, f"no kept page observed after the invalidation for {label}")
        else:
            require(any(started < first[label] for started in withdrawals),
                    f"missing withdrawal observation for {label}")
    elapsed = {label: (received - invalidation).total_seconds() for label, received in first.items()}
    slowest = max(elapsed, key=elapsed.get)
    print(json.dumps({"scenario": timeline["scenario"], "limitMinutes": limit, "slowest": slowest,
                      "seconds": elapsed, "firstCorrect": {k: v.isoformat() for k, v in first.items()},
                      "providerIds": sorted(providers),
                      "startedBeforeManifestCompletion200s": started_before_manifest_completion,
                      "visitorAudit": audit_result}, indent=2))
    require(elapsed[slowest] <= limit * 60, "preview recovery exceeded approved limit")


def baseline(args):
    snapshot = json.loads(args.snapshot.read_text())
    segments = snapshot["segments"]
    paths = targets(snapshot["default"], snapshot["quarter"], segments)
    require(len(paths) == 13 and len(segments) == 1, "expected one extra quarter evidence segment")
    manifest = {(item["path"], item["variant"]): item for item in snapshot["manifest"]}
    require(len(snapshot["manifest"]) == len(manifest) and set(manifest) == set(paths),
            "primary baseline manifest must include all 13 variants exactly once")
    sampled_at = when(snapshot["sampledAt"])
    records = [json.loads(line) for line in args.capture.read_text().splitlines()]
    require(all((row["path"], row["variant"]) in manifest and
                sampled_at <= when(row["started"]) <= when(row["received"]) for row in records),
            "unexpected baseline variant or request outside the manifest snapshot")
    positive = json.loads(args.positive_control.read_text())
    require(when(positive["started"]) <= when(positive["received"]) < when(args.cover_through),
            "log window must extend past completion of the cold-page control")
    visitor_logs, audit_result = audit_attempts(args, records)
    first = []
    for path, variant in paths:
        label = f"{path} {variant}"
        sample = min((row for row in records if row["path"] == path and row["variant"] == variant
                      and row["status"] == 200), key=lambda row: when(row["received"]), default=None)
        require(sample is not None, f"missing first baseline 200 for {label}")
        expected = manifest[path, variant]
        published = when(expected["completedAt"])
        outcomes = [message for message in visitor_logs[sample["providerId"]]
                    if "digest" in message or "status" in message]
        content_type = "text/html" if variant == "html" else "text/x-component"
        require(published <= sampled_at and DIGEST.fullmatch(expected["digest"]) and
                len(outcomes) == 1 and "status" not in outcomes[0] and
                (sample.get("contentType") or "").split(";")[0] == content_type and
                sample["sha256"] == expected["digest"] and
                all(expected[key] and expected[key] == sample.get(key) == outcomes[0].get(key)
                    for key in ("digest", "revision", "renderId")) and
                abs((published - when(sample["completedAt"])).total_seconds()) < .001,
                f"first baseline 200 did not match the primary manifest for {label}")
        first.append({key: sample[key] for key in ("path", "variant", "digest", "revision", "renderId",
                                                  "completedAt", "providerId", "requestId", "started", "received")})
    print(json.dumps({"baselineVariants": len(first), "first200": first, "visitorAudit": audit_result}, indent=2))


def audit(args):
    samples = [json.loads(line) for line in args.capture.read_text().splitlines()]
    _, result = audit_attempts(args, samples)
    print(json.dumps(result))


def audit_attempts(args, samples):
    positive = json.loads(args.positive_control.read_text())
    require(samples and positive["status"] == 200 and not guarded_path(positive["path"]),
            "expected visitor probes and a successful ordinary-page positive control")
    start = min(when(record["started"]) for record in [*samples, positive])
    end = when(args.cover_through)
    require(end > max(when(record["received"]) for record in samples), "log window must extend past the probes")

    def read_stream(files, record_type):
        intervals = []
        by_request = {}
        for path in files:
            records = [json.loads(line) for line in path.read_text().splitlines()]
            require(records, "missing Vercel export summary")
            summary = records.pop()
            require(summary["type"] == "summary" and summary["recordsReturned"] == len(records) and
                    summary["excludedIntervals"] == [] and summary["pagination"]["hasMore"] is False and
                    summary["pagination"]["next"] is None, "incomplete Vercel export")
            intervals.append(tuple(when(summary["timeRange"][edge]) for edge in ("start", "end")))
            for record in records:
                data = record["data"]
                require(record["type"] == record_type and data["deploymentId"] == args.deployment and
                        not data.get("truncated"), "unexpected deployment or incomplete log record")
                request_records = by_request.setdefault(data.get("requestId"), [])
                if data not in request_records:
                    request_records.append(data)
        through = start
        for left, right in sorted(intervals):
            if left <= through:
                through = max(through, right)
        require(through >= end, f"incomplete {record_type} coverage through {end.isoformat()}")
        return by_request

    requests = read_stream(args.requests, "request")
    runtime = read_stream(args.runtime, "log")
    seen = set()
    seen_visitor = set()
    visitor_logs = {}
    for sample in [*samples, positive]:
        require(sample.get("providerId") and (sample is positive or sample.get("requestId")),
                "missing visitor attempt correlation")
        request_id = sample["providerId"].split("::")[-1]
        require(request_id and request_id not in seen, f"reused provider request ID {request_id}")
        seen.add(request_id)
        access = requests.get(request_id, [])
        require(len(access) == 1 and access[0]["requestPath"] == sample["path"] and
                access[0]["httpStatus"] == sample["status"], f"missing or ambiguous access log for {request_id}")
        if sample is not positive:
            require(sample["requestId"] not in seen_visitor, f"reused visitor request ID for {request_id}")
            seen_visitor.add(sample["requestId"])
            messages = []
            for row in runtime.get(request_id, []):
                raw = row.get("message") or ""
                if "calls-visitor" not in raw:
                    continue
                message = json.loads(raw)
                if message.get("phase") != "calls-visitor":
                    continue
                require(all(message.get(key) == sample[key] for key in ("requestId", "path", "variant")),
                        f"mismatched visitor log for {request_id}")
                messages.append(message)
            require(sum(message.get("event") == "arrival" for message in messages) == 1,
                    f"missing or ambiguous visitor arrival for {request_id}")
            visitor_logs[sample["providerId"]] = messages

    for request_id, rows in requests.items():
        if request_id not in seen:
            require(not any(guarded_path(row["requestPath"]) and start <= when(row["timestamp"]) <= end
                            for row in rows), f"unmatched guarded access for {request_id}")

    positive_id = positive["providerId"].split("::")[-1]
    control_reads = 0
    for request_id, rows in runtime.items():
        for row in rows:
            raw = row.get("message") or ""
            if "calls-api-outbound" not in raw and "render-start" not in raw:
                continue
            if not start <= when(row["timestamp"]) <= end:
                continue
            message = json.loads(raw)
            require(message.get("phase") == "calls-api-outbound" and request_id == positive_id,
                    f"unexpected render or Data API read for {request_id}")
            control_reads += 1
    require(control_reads, "missing logged Data API positive control")
    return visitor_logs, {"visitorRequests": len(samples), "visitorRenders": 0, "visitorDataApiReads": 0,
                          "positiveControlReads": control_reads, "coveredThrough": end.isoformat()}


def log_arguments(parser):
    parser.add_argument("--deployment", required=True)
    parser.add_argument("--cover-through", required=True)
    parser.add_argument("--requests", type=Path, nargs="+", required=True)
    parser.add_argument("--runtime", type=Path, nargs="+", required=True)



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    probe = commands.add_parser("observe")
    probe.add_argument("hostname")
    probe.add_argument("default")
    probe.add_argument("quarter")
    probe.add_argument("output", type=Path)
    probe.add_argument("--seconds", type=int, required=True)
    probe.add_argument("--segment", action="append", default=[], help="extra quarter segment carrying fixture evidence")
    grade = commands.add_parser("score")
    grade.add_argument("capture", type=Path)
    grade.add_argument("timeline", type=Path)
    grade.add_argument("--positive-control", type=Path, required=True)
    log_arguments(grade)
    check = commands.add_parser("baseline")
    check.add_argument("capture", type=Path)
    check.add_argument("snapshot", type=Path)
    check.add_argument("--positive-control", type=Path, required=True)
    log_arguments(check)
    logs = commands.add_parser("audit")
    logs.add_argument("capture", type=Path)
    logs.add_argument("positive_control", type=Path)
    log_arguments(logs)
    args = parser.parse_args()
    try:
        {"observe": observe, "score": score, "baseline": baseline, "audit": audit}[args.command](args)
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f"preview probe: {error}")


if __name__ == "__main__":
    main()
