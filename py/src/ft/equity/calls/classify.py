"""Classifying an exchange announcement as a transcript, an intimation, an audio/video notice or other (Spec 02B
§5.1; job 2B-06). Ported from the audit kit's `kit/concalls.py` (V1.2); the keywords are in
`config/equity/call_classifier.yaml`.

A transcript is an announcement whose subject or file name says "transcript" and which is not an audio/video notice
or an intimation. Future-tense mentions ("the transcript will be uploaded") are ignored for the notice tests only.
"Intimation" in a file name alone is not used. The first page of a file (the third source of the kit's rule) is read
by job 2B-07, only for company-seasons with no transcript found here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlparse

import yaml

CONFIG = Path(__file__).resolve().parents[4] / "config" / "equity" / "call_classifier.yaml"
KINDS = ("transcript", "intimation", "audio_video", "other")


@dataclass(frozen=True)
class Classification:
    kind: str          # one of KINDS
    why: str           # which text decided it


@dataclass(frozen=True)
class _Rules:
    transcript_terms: tuple[str, ...]
    future: tuple[re.Pattern, ...]
    audio_video: tuple[str, ...]
    intimation: tuple[re.Pattern, ...]
    file_intimation: re.Pattern
    general_meeting: tuple[re.Pattern, ...]
    general_meeting_short: tuple[re.Pattern, ...]


@lru_cache(maxsize=1)
def rules() -> _Rules:
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return _Rules(tuple(cfg["transcript_terms"]), tuple(re.compile(p) for p in cfg["future_transcript_patterns"]),
                  tuple(cfg["audio_video_terms"]), tuple(re.compile(p) for p in cfg["intimation_patterns"]),
                  re.compile(cfg["file_intimation_pattern"]),
                  tuple(re.compile(p) for p in cfg["general_meeting_patterns"]),
                  tuple(re.compile(p) for p in cfg["general_meeting_short_patterns"]))


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("’", "'")).strip().lower()


def file_name(url: str | None) -> str:
    """The last path segment of an attachment URL, percent-decoded ('' for none)."""
    return unquote(urlparse(url).path.rsplit("/", 1)[-1]) if url else ""


def file_words(name: str | None) -> str:
    """'INDUSINDBK1_28042026203725_Transcript_of_Earning_Call.pdf' → 'indusindbk1 28042026203725 transcript of earning
    call' (camelCase split, separators to spaces, lower case)."""
    stem = re.sub(r"\.(pdf|zip|htm|html)$", "", name or "", flags=re.IGNORECASE)
    stem = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem)
    return re.sub(r"[_\-.+%]+", " ", stem).lower()


def says_transcript(text: str | None, strip_future: bool = False) -> bool:
    t = _norm(text)
    r = rules()
    if not any(term in t for term in r.transcript_terms):
        return False
    if strip_future:
        for p in r.future:
            t = p.sub(" ", t)
    return any(term in t for term in r.transcript_terms)


def is_audio_video(text: str | None) -> bool:
    t = _norm(text)
    return any(re.search(rf"\b{re.escape(w)}", t) for w in rules().audio_video) and not says_transcript(t, strip_future=True)


def is_intimation(text: str | None) -> bool:
    t = _norm(text)
    return any(p.search(t) for p in rules().intimation) and not says_transcript(t, strip_future=True)


def _meeting_words(text: str | None) -> str:
    """`text` split the way a file name needs and lower-cased: camelCase and digit-to-capital boundaries
    ("80thAGMTranscript" -> "80th AGM Transcript"), separators to spaces."""
    t = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text or "")
    t = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", t.replace("’", "'"))
    return re.sub(r"[\s_\-.+%/\\]+", " ", t).strip().lower()


def is_general_meeting(text: str | None, *, short: bool = True) -> bool:
    """Does `text` (a subject, a file name, the header of a first page) name an annual or extraordinary general meeting
    (#285 rule 3)? The terms are in `call_classifier.yaml`. A bare "AGM" or "EGM" counts only where `short` is true (a subject
    or a file name): on a first page "AGM (Finance)" under a cover letter's signature is an Assistant General Manager."""
    t = _meeting_words(text)
    return any(p.search(t) for p in rules().general_meeting) or (short and any(p.search(t) for p in rules().general_meeting_short))


@dataclass(frozen=True)
class _Parent:
    own: tuple[re.Pattern, ...]
    subsidiaries: tuple[re.Pattern, ...]


@lru_cache(maxsize=1)
def subsidiary_rules() -> dict[str, _Parent]:
    """`call_classifier.yaml`'s `subsidiary_calls`, by company slug (#490)."""
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return {slug: _Parent(tuple(re.compile(p) for p in v["own"]), tuple(re.compile(p) for p in v["subsidiaries"]))
            for slug, v in (cfg.get("subsidiary_calls") or {}).items()}


def _first(patterns: tuple[re.Pattern, ...], text: str) -> int | None:
    return min((m.start() for p in patterns if (m := p.search(text))), default=None)


def names_subsidiary(slug: str, text: str | None) -> bool:
    """Does `text` (a subject or a file name) name one of the company's curated subsidiaries (#490)? A company with no
    curated subsidiary never does."""
    parent = subsidiary_rules().get(slug)
    return parent is not None and _first(parent.subsidiaries, _meeting_words(text)) is not None


def is_subsidiary_header(slug: str, text: str | None) -> bool:
    """Is a first page's header (the text before the first speaker label) a subsidiary's call (#490)? It names one of the
    company's curated subsidiaries, and names it before the company itself, or doesn't name the company at all. The parent's
    own call names itself first, even when it lists a subsidiary's officers further down its header."""
    parent = subsidiary_rules().get(slug)
    if parent is None:
        return False
    t = _meeting_words(text)
    sub, own = _first(parent.subsidiaries, t), _first(parent.own, t)
    return sub is not None and (own is None or sub < own)


def classify(subject: str | None, filename: str | None = "") -> Classification:
    """The kit's V1.2 rule on the subject and the file name."""
    fw = file_words(filename)
    s_says, f_says = says_transcript(subject), says_transcript(fw)
    if is_audio_video(subject):
        return Classification("audio_video", "subject is an audio/video notice")
    if is_intimation(subject):
        return Classification("intimation", "subject is an intimation")
    if s_says or f_says:
        return Classification("transcript", "subject" if s_says else "file name")
    if any(re.search(rf"\b{re.escape(w)}", fw) for w in rules().audio_video):
        return Classification("audio_video", "file name is an audio/video notice")
    if rules().file_intimation.search(fw):
        return Classification("intimation", "file name is a call schedule or invitation")
    return Classification("other", "")
