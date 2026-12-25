"""Package and restore the attested, protected Vercel build whose Calls pages the worker prepares.

CALLS_TARGET picks the project, dev or production; nothing here falls back from one to the other.
"""
import argparse
import base64
import hashlib
import io
import json
import os
import platform
import posixpath
import re
import subprocess
import tarfile
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen


NODE = "v24.22.0"
PLATFORM = "linux-x64-glibc"
# The same file the reader and the worker check their connections against.
TARGETS = json.loads((Path(__file__).resolve().parents[2] / "web/lib/calls-delivery/targets.json").read_text())
MANIFEST = "calls-build.json"
REQUIRED_FILES = (
    "BUILD_ID", "build-manifest.json", "prerender-manifest.json",
    "routes-manifest.json", "required-server-files.json", "server/app-paths-manifest.json",
)
MAX_BYTES = 512 * 1024**2


def require(condition, message):
    if not condition:
        raise ValueError(message)


def setting(name, pattern):
    value = os.environ.get(name, "")
    require(re.fullmatch(pattern, value), f"missing or invalid {name}")
    return value


def target():
    name = setting("CALLS_TARGET", "|".join(TARGETS))
    return name, TARGETS[name]


def digest_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def command(*args, cwd=None):
    return subprocess.check_output(args, text=True, cwd=cwd).strip()


def runtime():
    require(command("node", "-v") == NODE and platform.system() == "Linux" and
            platform.machine() == "x86_64" and platform.libc_ver()[0] == "glibc",
            "runtime must be pinned Node on Linux x64 glibc")


def source(root):
    sha = setting("CALLS_SOURCE_SHA", r"[0-9a-f]{40}")
    require(command("git", "rev-parse", "HEAD", cwd=root) == sha and
            not command("git", "status", "--porcelain", "--untracked-files=no", cwd=root),
            "checkout differs from reviewed source")
    return sha


def anonymous_settings():
    name, project = target()
    key = setting("NEXT_PUBLIC_SUPABASE_ANON_KEY", r"[A-Za-z0-9_.-]+")
    url = os.environ.get("NEXT_PUBLIC_SUPABASE_URL", "")
    require(url == f"https://{project['ref']}.supabase.co", f"the Data API URL is not {name}'s")
    if not key.startswith("sb_publishable_"):
        fields = key.split(".")
        require(len(fields) == 3, f"expected {name}'s anonymous API key")
        claims = json.loads(base64.urlsafe_b64decode(fields[1] + "=" * (-len(fields[1]) % 4)))
        require(claims.get("role") == "anon" and claims.get("ref") == project["ref"],
                f"expected {name}'s anonymous API key")
    return hashlib.sha256(canonical([url, key])).hexdigest()


def validate_link(path, target):
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    require(not target.startswith("/") and resolved.split("/")[0] in {".next", "node_modules"},
            "build symlink points outside the restored build or locked dependencies")


def inventory(web, *, resolve_links=True):
    web = web.resolve(strict=True)
    build = web / ".next"
    require(build.is_dir() and not build.is_symlink(), "missing .next directory")
    require(all((build / name).is_file() and not (build / name).is_symlink()
                for name in REQUIRED_FILES), "missing or invalid Next manifest")
    require(any((build / "server/chunks").rglob("*.js")) and
            any((build / "static/chunks").rglob("*.js")), "missing Next server or client chunks")

    def visit(path):
        name = path.relative_to(web).as_posix()
        if path.is_symlink():
            target = os.readlink(path)
            validate_link(name, target)
            if resolve_links:
                actual = path.resolve(strict=True)
                require(any(actual.is_relative_to(web / base) for base in (".next", "node_modules")),
                        "build symlink resolves outside the reviewed runtime")
            yield name, ["symlink", target]
        elif path.is_dir():
            yield name, ["directory"]
            for child in sorted(path.iterdir()):
                if child != build / "cache":
                    yield from visit(child)
        else:
            require(path.is_file(), "unsupported build entry")
            yield name, ["file", digest_file(path)]

    return dict(visit(build))


def fingerprint(root, files):
    build_id = (root / "web/.next/BUILD_ID").read_text().strip()
    sha = source(root)
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", build_id) and sha in build_id,
            ".next/BUILD_ID must name the reviewed commit")
    return {
        "callsTarget": target()[0],
        "callsBuildId": build_id,
        "callsSourceSha": sha,
        "callsNextSha256": hashlib.sha256(canonical(files)).hexdigest(),
        "callsAnonSha256": anonymous_settings(),
        "callsLockSha256": digest_file(root / "web/package-lock.json"),
        "callsNode": NODE,
        "callsPlatform": PLATFORM,
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def require_protection(hostname):
    require(re.fullmatch(r"[a-z0-9-]+\.vercel\.app", hostname), "invalid deployment hostname")
    try:
        with build_opener(NoRedirect).open(f"https://{hostname}/", timeout=10):
            raise ValueError("deployment admitted an unauthenticated request")
    except HTTPError as error:
        redirect = urlsplit(error.headers.get("location", ""))
        vercel_login = (error.code in (302, 303, 307) and
                        (redirect.scheme, redirect.netloc, redirect.path) == ("https", "vercel.com", "/sso-api"))
        require(error.headers.get("x-vercel-id") and (error.code == 401 or vercel_login),
                "could not confirm Vercel authentication")


def deployment(expected):
    deployment_id = setting("CALLS_DEPLOYMENT_ID", r"dpl_[a-zA-Z0-9]+")
    project_id = setting("CALLS_VERCEL_PROJECT_ID", r"prj_[a-zA-Z0-9]+")
    _, project = target()
    token = setting("VERCEL_TOKEN", r"[A-Za-z0-9_.-]+")
    query = urlencode({"teamId": os.environ["VERCEL_TEAM_ID"]}) if os.getenv("VERCEL_TEAM_ID") else ""
    req = Request(f"https://api.vercel.com/v13/deployments/{deployment_id}?{query}",
                  headers={"Authorization": f"Bearer {token}"})
    with urlopen(req, timeout=15) as response:
        data = json.load(response)
    require(data.get("id") == deployment_id and data.get("projectId") == project_id and
            data.get("readyState") == "READY" and "target" in data and
            (data["target"] or "preview") == project["vercel"],
            f"deployment is missing or is not a {project['vercel']} deployment")
    require(data.get("alias") == [], "deployment must not be on any public address yet")
    require(all(data.get("meta", {}).get(k) == v for k, v in expected.items()),
            "deployment lacks matching immutable build provenance")
    require_protection(data["url"])
    return {"deployment": deployment_id, "project": project_id, "hostname": data["url"], "meta": expected}


def pack(root, output):
    # Packaging compares bytes and link names with the deployment's Linux
    # fingerprint. The builder and the restoring runner resolve the links.
    files = inventory(root / "web", resolve_links=False)
    attestation = deployment(fingerprint(root, files))
    require(output.name == f"{attestation['deployment']}.tar.gz",
            "archive name must use the immutable deployment ID")
    created = False
    try:
        with output.open("xb") as stream:
            created = True
            with tarfile.open(fileobj=stream, mode="w:gz") as archive:
                payload = canonical(attestation)
                info = tarfile.TarInfo(MANIFEST)
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
                for name in files:
                    # Record each regular file independently, including shared inodes.
                    archive.inodes.clear()
                    archive.add(root / "web" / name, arcname=name, recursive=False)
        require(output.stat().st_size <= MAX_BYTES, "archive exceeds size limit")
        require(inventory(root / "web", resolve_links=False) == files, "build changed during packaging")
    except BaseException:
        if created:
            output.unlink()
        raise
    print(digest_file(output))


def restore(root, bundle):
    sha = setting("CALLS_ARCHIVE_SHA256", r"[0-9a-f]{64}")
    deployment_id = setting("CALLS_DEPLOYMENT_ID", r"dpl_[a-zA-Z0-9]+")
    project_id = setting("CALLS_VERCEL_PROJECT_ID", r"prj_[a-zA-Z0-9]+")
    require(bundle.stat().st_size <= MAX_BYTES and digest_file(bundle) == sha,
            "archive size or SHA-256 mismatch")
    require(bundle.name == f"{deployment_id}.tar.gz", "wrong archive name")
    web = root / "web"
    require(not os.path.lexists(web / ".next"), "restore requires a fresh .next directory")
    with tarfile.open(bundle, "r:gz") as archive:
        record = archive.next()
        require(record and record.name == MANIFEST and record.isfile() and record.size <= 8192,
                "missing build provenance")
        attestation = json.load(archive.extractfile(record))
        require(attestation["deployment"] == deployment_id and attestation["project"] == project_id,
                "wrong deployment or project")
        meta = attestation["meta"]
        require(meta["callsTarget"] == target()[0] and meta["callsSourceSha"] == source(root) and
                meta["callsNode"] == NODE and
                meta["callsPlatform"] == PLATFORM and meta["callsAnonSha256"] == anonymous_settings() and
                meta["callsLockSha256"] == digest_file(web / "package-lock.json"),
                "runtime, lockfile, source or anonymous API settings differ")
        require_protection(attestation["hostname"])

        seen = {}
        for entry in archive:
            if entry is record:
                continue
            path = PurePosixPath(entry.name)
            require(path.parts and path.parts[0] == ".next" and path.as_posix() == entry.name and
                    ".." not in path.parts and path.parts[:2] != (".next", "cache") and
                    path not in seen and (path == PurePosixPath(".next") or seen.get(path.parent)),
                    "unexpected archive path")
            require(entry.isdir() or entry.isfile() or entry.issym(), "unsupported archive entry")
            if entry.issym():
                validate_link(entry.name, entry.linkname)
            seen[path] = entry.isdir()
            archive.extract(entry, web, filter="data")

    require(fingerprint(root, inventory(web)) == meta, "restored .next content or BUILD_ID differs")
    print(meta["callsBuildId"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("fingerprint", "pack", "restore"))
    parser.add_argument("checkout", type=Path)
    parser.add_argument("bundle", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        if args.operation != "pack":
            runtime()
        root = args.checkout.resolve(strict=True)
        if args.operation == "fingerprint":
            print(json.dumps(fingerprint(root, inventory(root / "web"))))
        else:
            require(args.bundle is not None, "archive path is required")
            (pack if args.operation == "pack" else restore)(root, args.bundle)
    except (ValueError, OSError, RuntimeError, EOFError, KeyError, TypeError, tarfile.TarError,
            subprocess.SubprocessError) as error:
        if type(error) is ValueError:
            parser.exit(1, f"calls bundle: {error}\n")
        parser.exit(1, f"calls bundle: validation failed ({type(error).__name__})\n")


if __name__ == "__main__":
    main()
