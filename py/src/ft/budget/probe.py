"""Can GitHub's runners fetch the Union Budget papers, and does their text read? Run by the manual workflow
`budget-probe` (`python -m ft.budget.probe`). Every request goes through the shared HTTP client (pacing, retries).

No database, no storage, no secret. The log shows, for each paper, the HTTP status, the size, the start of the file's
SHA-256, its page count and whether its first pages name the 2026-27 Budget. It never prints a figure or any of the
paper's text. Exit status 1 when a paper can't be fetched or read.
"""
from __future__ import annotations

import hashlib
import io
import re
import sys
from collections import Counter

from pypdf import PdfReader

from ft.jobs.fetch import FetchError, HttpClient

BASE = "https://www.indiabudget.gov.in/doc/"
PAPERS = (
    ("Budget at a Glance", "Budget_at_Glance/budget_at_a_glance.pdf"),
    ("Receipt Budget abstract", "rec/ar.pdf"),
    ("Expenditure Profile", "eb/vol1.pdf"),
    ("Ministry summary", "eb/sumsbe.pdf"),
)
YEAR = re.compile(r"2026\s*[-–]\s*(?:20)?27")
YEAR_PAGES = 5


def read_pdf(body: bytes) -> tuple[int, bool]:
    """The page count, and whether the first pages name 2026-27. Raises ValueError when the bytes aren't a PDF."""
    if not body.startswith(b"%PDF"):
        raise ValueError("not a PDF")
    try:
        pages = PdfReader(io.BytesIO(body)).pages
        text = " ".join(pages[i].extract_text() or "" for i in range(min(YEAR_PAGES, len(pages))))
        return len(pages), bool(YEAR.search(text))
    except Exception as e:      # pypdf raises many types for a damaged file; the probe only reports that it failed
        raise ValueError(f"unreadable PDF ({type(e).__name__})") from e


def probe(http: HttpClient, out=print) -> bool:
    counts: Counter = Counter()
    ok = True
    for name, path in PAPERS:
        try:
            r = http.get(BASE + path, stats=counts)
        except FetchError as e:
            out(f"{name}: not fetched ({str(e)[:160]})")
            ok = False
            continue
        line = f"{name}: HTTP {r.status}, {len(r.body)} bytes, sha256 {hashlib.sha256(r.body).hexdigest()[:12]}"
        if r.status != 200:
            out(line)
            ok = False
            continue
        try:
            pages, named = read_pdf(r.body)
        except ValueError as e:
            out(f"{line}, {e}")
            ok = False
            continue
        out(f"{line}, {pages} pages, names 2026-27: {'yes' if named else 'NO'}")
        ok = ok and named
    out(f"HTTP: {dict(sorted(counts.items()))}")
    out("probe passed" if ok else "probe FAILED")
    return ok


def main() -> int:
    return 0 if probe(HttpClient()) else 1


if __name__ == "__main__":
    sys.exit(main())
