"""Teacher papers promise only what Original does.

They said results were "monitored" for students still learning English (nothing
monitors them), that a keystroke record exists (rule 6: none is kept) and that
the reading is "the evidence" (rule 1: it never is).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = [
    ROOT / "docs" / n
    for n in ("PROFESSOR_QUICKSTART.md", "canvas_developer_key.md", "PROCTOR_SCRIPT.md")
]
PAGES = sorted((ROOT / "demo" / "original").glob("*.html")) + [ROOT / "demo" / "landing.html"]


def _flat(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8").replace("\n>", " "))


@pytest.mark.parametrize("path", DOCS + PAGES, ids=lambda p: p.name)
def test_nothing_claims_results_or_students_are_monitored(path):
    text = _flat(path)
    for hit in re.finditer(r"(?<!No one )monitored for|(?<!No one )monitors its results", text):
        raise AssertionError(text[max(0, hit.start() - 80) : hit.end() + 80])


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_the_docs_carry_none_of_the_untrue_lines(path):
    text = _flat(path)
    for gone in (
        "keystroke record",
        "Authenticity",
        "103",
        "150\u2013250",
        "integrity process",
        "is the evidence",
        "four recommendations",
        "four-tier",
        "context system compensates",
    ):
        assert gone not in text, gone


def test_the_docs_say_what_is_true_instead():
    quick, canvas, proctor = (_flat(p) for p in DOCS)
    assert (
        "We have not tested Original on their writing, and nobody is checking for unfair results."
        in quick
    )
    assert "Collections does not record keystrokes." in quick
    assert 'A paper under 300 words always reads "Can\'t tell".' in quick
    assert "It can never decide one." in canvas
    assert "Original's reading is not evidence either." in proctor
    assert "Your teacher may compare this writing with your past work." in proctor
