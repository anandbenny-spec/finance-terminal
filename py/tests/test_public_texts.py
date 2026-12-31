"""Claims in the README and the demo script that had gone wrong (issue 672, section 6). A test can't read prose for
truth, so this holds only these three sentences to what the code does."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
README = " ".join((ROOT / "README.md").read_text("utf-8").split())
DEMO = " ".join((ROOT / "docs" / "DEMO.md").read_text("utf-8").split())


def test_the_readme_says_the_command_bar_calls_a_model_live():
    assert (ROOT / "py" / "src" / "ft" / "cmdbar" / "route.py").exists()       # while there is a command bar
    assert "makes no live AI call" not in README
    assert "The one live use of AI is the command bar" in README


def test_the_runbook_says_the_same():
    runbook = " ".join((ROOT / "docs" / "OPERATIONS.md").read_text("utf-8").split())
    assert "makes no live AI call" not in runbook
    assert "the one live use of AI is the command bar" in runbook


def test_the_readme_claims_no_hand_checking_while_a_set_was_labelled_by_a_model():
    labels = (ROOT / "py" / "config" / "eval" / "sets" / "earnings_tone_2.labels.json").read_text("utf-8")
    assert "no label was set by a person" in yaml.safe_load(labels)["labelled_by"]
    assert "hand-checked" not in README


def test_neither_says_about_lists_every_source():
    about = (ROOT / "web" / "app" / "about" / "page.tsx").read_text("utf-8")
    assert 'note="RBI and Fed policy tracker"' in about            # it lists the tracker's sources only
    for name, text in (("README", README), ("DEMO", DEMO)):
        assert "lists every source" not in text and "The full list, with each source line" not in text, name
