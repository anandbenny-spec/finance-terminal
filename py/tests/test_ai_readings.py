"""The reading file of a Claude session (ft/ai/readings.py): no transcript text in the public repo, and each reference turns
back into our own copy's span. No database."""
import json

import pytest

from ft.ai import readings

TEXT = "Ravi Rao: We plan capital expenditure of 800 crore this year.\n\nAnil Shah: And the margin?"
CLEAR = {"model": "claude-sonnet-5-6", "calls": [{"slug": "acme-q2", "text_sha256": readings.sha(TEXT), "guidance_extraction": {
    "targets": [{"quote": "capital expenditure of 800 crore this year. Anil Shah:", "metric": "capex",
                 "metric_text": "capital expenditure", "value": 800, "low": None, "period_text": "this year",
                 "scope_text": None}], "stated_figures": []}}]}


def test_packing_leaves_no_transcript_text_and_unpacking_gives_back_our_own_spans():
    packed = readings.pack(CLEAR)
    assert readings.problems_in(packed) == [] and "expenditure" not in json.dumps(packed)
    item = readings.unpack(packed["calls"][0]["guidance_extraction"], TEXT)["targets"][0]
    assert item["quote"] == "capital expenditure of 800 crore this year.\n\nAnil Shah:"      # as our copy writes it
    assert (item["metric_text"], item["period_text"], item["value"], item["scope_text"]) == (
        "capital expenditure", "this year", 800, None)


@pytest.mark.parametrize("key", sorted(readings.TEXT_KEYS))
@pytest.mark.parametrize("blank", ["", "  \n "])
def test_a_blank_transcript_field_packs_as_null(key, blank):
    """T30's trial: 67 of 285 targets had `period_text` "", which refused the whole file."""
    doc = json.loads(json.dumps(CLEAR))
    doc["calls"][0]["guidance_extraction"]["targets"][0][key] = blank
    packed = readings.pack(doc)
    assert readings.problems_in(packed) == []
    assert readings.unpack(packed["calls"][0]["guidance_extraction"], TEXT)["targets"][0][key] is None


def test_a_quote_the_transcript_does_not_hold_is_refused():
    packed = readings.pack(CLEAR)
    with pytest.raises(readings.Unfound):
        readings.unpack(packed["calls"][0]["guidance_extraction"], TEXT.replace("800", "900"))


@pytest.mark.parametrize("change", [
    lambda t: t.update(quote="We plan capital expenditure"),          # a quote in clear
    lambda t: t.update(metric_text="capex"),                          # even one word, in a transcript field
    lambda t: t.update(note="management sounded confident"),          # prose under another key
])
def test_a_file_that_could_hold_text_is_refused_without_echoing_it(change):
    doc = readings.pack(CLEAR)
    change(doc["calls"][0]["guidance_extraction"]["targets"][0])
    bad = readings.problems_in(doc)
    assert bad and "capital" not in " ".join(bad) and "confident" not in " ".join(bad)


def test_every_committed_reading_holds_no_text():
    for p in readings.FOLDER.glob("*.json"):
        assert readings.problems_in(json.loads(p.read_text(encoding="utf-8"))) == [], p.name


def test_nothing_reaches_production_until_a_task_is_listed_and_a_second_session_checked_it(tmp_path):
    # Both trials passed and Anand said yes (31 Dec 2026): these two and no other task.
    assert readings.allowed_tasks("production") == {"guidance_extraction", "call_tone"}
    assert readings.allowed_tasks("production", tmp_path / "none.yaml") == frozenset()
    assert readings.allowed_tasks("dev", tmp_path / "none.yaml") == frozenset()
    (tmp_path / "a.json").write_text(json.dumps(readings.pack(CLEAR)), encoding="utf-8")
    assert [f["file"] for f in readings.load("dev", tmp_path)[0]] == ["a.json"]
    files, refused = readings.load("production", tmp_path)
    assert files == [] and refused[0].startswith("a.json: no checked_by")
