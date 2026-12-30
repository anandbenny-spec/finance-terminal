"""Readings of company calls made in a Claude session (Anand, 30 Dec 2026): the reading file and how it is turned back into a
reply that `equity.calls_ai` checks and stores like any other. No money is spent: the output records the reading model and
cost 0.

**The file** (`config/readings/*.json`) is committed to a public repo, so it holds **no transcript text**: every string that
comes from the transcript (`TEXT_KEYS`) is `{"n": length, "h": sha256}` of the text with its whitespace collapsed, and the
loader finds that span in our own copy of the transcript (in any case, except for a quote). `problems_in` refuses a file holding any other string with a space
in it, so prose can't be committed by mistake (`tests/test_ai_readings.py` runs it over every file in the folder).

    {"model": "claude-sonnet-5-6", "checked_by": "claude-opus-5-6",
     "calls": [{"slug": "...", "text_sha256": "<the whole transcript's>",
                "guidance_extraction": <the prompt's JSON reply>, "call_tone": <the prompt's JSON reply>}]}

The session writes that shape with the text in clear to a file of its own (never committed) and packs it:
`python -m ft.ai.readings pack reading.clear.json config/readings/<date>-<name>.json`. How to read a call:
`config/readings/README.md`.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

from ft.ai.citations import _ws_map
from ft.ai.client import CONFIG

FOLDER = CONFIG / "readings"
SETTINGS = CONFIG / "readings.yaml"
TEXT_KEYS = frozenset({"quote", "metric_text", "period_text", "scope_text"})
TASKS = ("guidance_extraction", "call_tone")
_PLAIN = re.compile(r"[A-Za-z0-9_.\-]{0,120}")       # enum values, slugs, hashes, model names: nothing with a space
_HASH = re.compile(r"[0-9a-f]{64}")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _as_compared(text: str, key: str) -> str:
    """A quote is compared exactly; a name, period or scope in any case ("Revenue" for the speaker's "revenue")."""
    return text if key == "quote" else text.lower()


def ref(text: str, key: str) -> dict:
    flat = " ".join(text.split())
    return {"n": len(flat), "h": sha(_as_compared(flat, key))}


def pack(value, key: str | None = None):
    """The clear reading with every transcript string replaced by its reference."""
    if isinstance(value, dict):
        return {k: pack(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [pack(v, key) for v in value]
    if key in TEXT_KEYS and isinstance(value, str):
        return ref(value, key) if value.strip() else None     # "" and null mean the same to the checks
    return value


class Unfound(ValueError):
    """A reference that matches no span of this transcript."""


def unpack(value, text: str, key: str | None = None, _map: tuple | None = None):
    """The reply with each reference replaced by the span of `text` it names (the first, as our copy writes it: the checks
    that follow require a quote to occur exactly once). Raises `Unfound`."""
    flat, back = _map or _ws_map(text)
    if key in TEXT_KEYS and isinstance(value, dict):
        n, h = value.get("n"), value.get("h")
        for i in range(len(flat) - n + 1):
            if sha(_as_compared(flat[i:i + n], key)) == h:
                return text[back[i]:back[i + n - 1] + 1]
        raise Unfound(f"a {key} of {n} characters isn't in the transcript")
    if isinstance(value, dict):
        return {k: unpack(v, text, k, (flat, back)) for k, v in value.items()}
    if isinstance(value, list):
        return [unpack(v, text, key, (flat, back)) for v in value]
    return value


def _strings(value, key: str | None, path: str):
    """What in `value` could carry text: a transcript field that isn't a reference, or any string with more than a token."""
    if key in TEXT_KEYS:
        good = value is None or (isinstance(value, dict) and set(value) == {"n", "h"} and isinstance(value["n"], int)
                                 and 0 < value["n"] <= 400 and isinstance(value["h"], str) and _HASH.fullmatch(value["h"]))
        if not good:
            yield f"{path}: not a reference to a span of the transcript"
    elif isinstance(value, dict):
        for k, v in value.items():
            if not _PLAIN.fullmatch(k):
                yield f"{path}: a key that isn't a field name"
            yield from _strings(v, k, f"{path}/{k if _PLAIN.fullmatch(k) else '?'}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _strings(v, key, f"{path}/{i}")
    elif isinstance(value, str) and not _PLAIN.fullmatch(value):
        yield f"{path}: a string that could hold text"


def problems_in(doc) -> list[str]:
    """Why a reading file can't be used (empty: it can). Never echoes a value: run logs are public."""
    if not isinstance(doc, dict) or not isinstance(doc.get("model"), str) or not isinstance(doc.get("calls"), list):
        return ["not {model, calls: [...]}"]
    out = list(_strings(doc, None, ""))
    for i, c in enumerate(doc["calls"]):
        if (not isinstance(c, dict) or not isinstance(c.get("slug"), str) or not isinstance(c.get("text_sha256"), str)
                or set(c) - {"slug", "text_sha256", *TASKS}):
            out.append(f"/calls/{i}: not {{slug, text_sha256, {', '.join(TASKS)}}}")
    return out


def allowed_tasks(target: str, path: Path = SETTINGS) -> frozenset[str]:
    """The tasks whose readings load on this project (config/readings.yaml). No file or no list: none."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return frozenset()
    return frozenset(data.get({"dev": "dev_tasks", "production": "production_tasks"}.get(target, "")) or ())


def load(target: str, folder: Path = FOLDER) -> tuple[list[dict], list[str]]:
    """The files that may load on `target`, oldest name first, and what was refused (by file name)."""
    files, refused = [], []
    for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            refused.append(f"{p.name}: not JSON")
            continue
        bad = problems_in(doc)
        if not bad and target == "production" and not doc.get("checked_by"):
            bad = ["no checked_by: a second session checks a reading before it reaches the site"]
        if bad:
            refused.append(f"{p.name}: {bad[0]}")
        else:
            files.append({**doc, "file": p.name})
    return files, refused


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] != "pack":
        print("usage: python -m ft.ai.readings pack <clear.json> <config/readings/name.json>", file=sys.stderr)
        return 2
    doc = pack(json.loads(Path(argv[1]).read_text(encoding="utf-8")))
    bad = problems_in(doc)
    if bad:
        print("\n".join(bad), file=sys.stderr)
        return 1
    Path(argv[2]).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
