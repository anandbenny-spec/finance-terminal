"""Can GitHub's runners fetch the Union Budget papers, and can the reader read them? Run by the manual workflow
`budget-probe` (`python -m ft.budget.probe`). Every request goes through the shared HTTP client (pacing, retries).

No database, no storage, no secret. The log shows, for each paper, the HTTP status, the size, the start of the file's
SHA-256, its page count and whether its first pages name the Budget year asked for; then what `ft.budget.reader` made
of the four: how many figures, and which lines it held back. It never prints a figure or any of the paper's text.

Which papers: by default the site's current ones, read as the latest Budget known here. BUDGET_YEAR ("2027-28") reads
the current ones as that year, for Budget day itself. BUDGET_ARCHIVE ("2025-26", the site's archive folder) reads an
earlier year's, to try the reader on a layout it wasn't written against. Exit status 1 when a paper can't be fetched or
read.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import sys
from collections import Counter

from pypdf import PdfReader

from ft.budget import reader
from ft.jobs.fetch import FetchError, HttpClient

SITE = "https://www.indiabudget.gov.in/"
PAPERS = (      # (the reader's key, the name in the log, the path under the Budget's doc/ folder)
    ("glance", "Budget at a Glance", "Budget_at_Glance/budget_at_a_glance.pdf"),
    ("receipts", "Receipt Budget abstract", "rec/ar.pdf"),
    ("profile", "Expenditure Profile", "eb/vol1.pdf"),
    ("ministries", "Ministry summary", "eb/sumsbe.pdf"),
)
CURRENT_YEAR = 2026     # the latest Budget published (2026-27)
ARCHIVE = re.compile(r"(20\d\d)-(\d\d)")
YEAR_PAGES = 5


def which(archive: str = "", year: str = "") -> tuple[int, str]:
    """The Budget's first year and its doc/ folder's address. Only a "2025-26" shaped name is accepted."""
    if archive and year:
        raise ValueError("give BUDGET_ARCHIVE or BUDGET_YEAR, not both")
    asked = archive or year
    if not asked:
        return CURRENT_YEAR, f"{SITE}doc/"
    m = ARCHIVE.fullmatch(asked)
    if not m or reader.fiscal_year(int(m.group(1))) != asked:
        raise ValueError("BUDGET_ARCHIVE and BUDGET_YEAR take a year such as 2025-26")
    return int(m.group(1)), f"{SITE}budget{archive}/doc/" if archive else f"{SITE}doc/"


def year_pattern(year: int) -> re.Pattern:
    return re.compile(rf"{year}\s*[-–]\s*(?:20)?{(year + 1) % 100:02d}")


def read_pdf(body: bytes, year: int) -> tuple[int, bool]:
    """The page count, and whether the first pages name the Budget year. Raises ValueError when the bytes aren't a
    PDF."""
    if not body.startswith(b"%PDF"):
        raise ValueError("not a PDF")
    try:
        pages = PdfReader(io.BytesIO(body)).pages
        text = " ".join(pages[i].extract_text() or "" for i in range(min(YEAR_PAGES, len(pages))))
        return len(pages), bool(year_pattern(year).search(text))
    except Exception as e:      # pypdf raises many types for a damaged file; the probe only reports that it failed
        raise ValueError(f"unreadable PDF ({type(e).__name__})") from e


def report(files: dict[str, bytes], year: int, out=print) -> bool:
    """What the reader makes of the four papers: counts and line names only."""
    try:
        read = reader.read_pdfs(files, year)
    except reader.BudgetError as e:     # its messages name a paper and a line, never a figure
        out(f"reader: {type(e).__name__}: {e}")
        return False
    ministries = len({m.ministry for m in read.ministries})
    held = sorted(f"{h.name} {h.estimate}" for h in read.held)
    out(f"reader: {len(read.figures)} headline figures, {len(read.ministries)} ministry figures for {ministries} "
        f"ministries, {len(held)} held")
    for name in held:
        out(f"reader held: {name}")
    return True


def probe(http: HttpClient, archive: str = "", year: str = "", out=print) -> bool:
    year, base = which(archive, year)
    counts: Counter = Counter()
    files: dict[str, bytes] = {}
    ok = True
    for key, name, path in PAPERS:
        try:
            r = http.get(base + path, stats=counts)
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
            pages, named = read_pdf(r.body, year)
        except ValueError as e:
            out(f"{line}, {e}")
            ok = False
            continue
        out(f"{line}, {pages} pages, names {reader.fiscal_year(year)}: {'yes' if named else 'NO'}")
        files[key] = r.body
        ok = ok and named
    if len(files) == len(PAPERS):
        ok = report(files, year, out) and ok
    out(f"HTTP: {dict(sorted(counts.items()))}")
    out("probe passed" if ok else "probe FAILED")
    return ok


def main() -> int:
    archive, year = (os.environ.get(k, "").strip() for k in ("BUDGET_ARCHIVE", "BUDGET_YEAR"))
    return 0 if probe(HttpClient(), archive, year) else 1


if __name__ == "__main__":
    sys.exit(main())
