"""The Budget fetch probe: what it reports for a good paper, a refusal and a page served in a paper's place."""
import io

import httpx
import pytest
from pypdf import PdfWriter

from ft.budget import probe, reader
from ft.jobs.fetch import SITES, HttpClient, site_for


def blank_pdf() -> bytes:
    w, out = PdfWriter(), io.BytesIO()
    w.add_blank_page(width=200, height=200)
    w.write(out)
    return out.getvalue()


def run(handler, archive="", year=""):
    lines: list[str] = []
    http = HttpClient(transport=httpx.MockTransport(handler), sleep=lambda s: None)
    return probe.probe(http, archive, year, out=lines.append), lines


def test_the_budget_site_is_listed():
    for archive in ("", "2025-26"):
        for _, _, path in probe.PAPERS:
            assert site_for(probe.which(archive)[1] + path, SITES).key == "indiabudget"


def test_a_refusal_is_reported_and_fails():
    ok, lines = run(lambda request: httpx.Response(403, content=b"Access denied"))
    assert not ok and lines[-1] == "probe FAILED"
    assert all("403" in line for line in lines[:len(probe.PAPERS)])
    assert not any("Access denied" in line for line in lines)


def test_a_web_page_served_as_a_paper_fails_without_printing_it():
    ok, lines = run(lambda request: httpx.Response(200, content=b"<html>secret words</html>"))
    assert not ok and all("not a PDF" in line for line in lines[:len(probe.PAPERS)])
    assert not any("secret words" in line for line in lines)


def test_a_paper_of_another_year_fails():
    body = blank_pdf()
    ok, lines = run(lambda request: httpx.Response(200, content=body))
    assert not ok and "1 pages, names 2026-27: NO" in lines[0]


def test_a_named_paper_passes(monkeypatch):
    monkeypatch.setattr(probe, "read_pdf", lambda body, year: (3, True))
    monkeypatch.setattr(reader, "read_pdfs", lambda files, year: reader.BudgetRead(reader.fiscal_year(year)))
    ok, lines = run(lambda request: httpx.Response(200, content=b"%PDF-1.7"))
    assert ok and lines[-1] == "probe passed"


def test_the_year_pattern():
    assert all(probe.year_pattern(2026).search(s) for s in ("2026-2027", "2026-27", "Budget 2026 – 27"))
    assert not probe.year_pattern(2026).search("2025-2026")


def test_an_archive_year_goes_to_its_folder_and_nothing_else_does():
    assert probe.which("") == (probe.CURRENT_YEAR, probe.SITE + "doc/")
    assert probe.which("2025-26") == (2025, probe.SITE + "budget2025-26/doc/")
    for bad in ("2025", "2025-27", "../x", "2025-26/../../x"):
        with pytest.raises(ValueError):
            probe.which(bad)
    assert probe.which(year="2027-28") == (2027, probe.SITE + "doc/")     # Budget day: today's files, the new year
    with pytest.raises(ValueError):
        probe.which("2025-26", "2027-28")


def test_the_reader_runs_on_the_fetched_papers_and_a_failure_fails_the_probe(monkeypatch):
    def refuse(files, year):
        assert sorted(files) == ["glance", "ministries", "profile", "receipts"] and year == 2026
        raise reader.BudgetError("Receipt Budget: no page for abstract")

    monkeypatch.setattr(probe, "read_pdf", lambda body, year: (3, True))
    monkeypatch.setattr(reader, "read_pdfs", refuse)
    ok, lines = run(lambda request: httpx.Response(200, content=b"%PDF-1.7"))
    assert not ok and lines[-1] == "probe FAILED"
    assert "reader: BudgetError: Receipt Budget: no page for abstract" in lines
