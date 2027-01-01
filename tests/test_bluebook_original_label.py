"""Collections sends a teacher to Original's reading and always says it is in testing.

NORTH_STAR rule 10: wherever a teacher is pointed at an Original result, the
screen says plainly that Original is in its testing phase. Collections no longer
marks an exam itself (tests/test_exam_mark_removed.py), so the sentence sits
under the list that offers "Compare with past writing". It is the one the
Original suite shows (``NOTICE`` in ``demo/original/live.js``); Collections is a
separate bundle, so it keeps its own copy, and these tests keep the two the same.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BLUEBOOK = ROOT / "demo" / "bluebook"
LIVE_JS = ROOT / "demo" / "original" / "live.js"

NOTICE = (
    "Testing phase: Original is not yet validated on real student writing. "
    "Treat any result as a reason for a conversation, never as evidence."
)
COMPARE_NOTE = (
    "Original does not mark booklets for you. Open a booklet and choose Compare with past writing. "
    "You will see one of three readings: consistent, can't tell, or different."
)


def _jsx() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(BLUEBOOK.glob("*.jsx"))}


def test_bluebook_label_is_the_sentence_the_original_suite_shows():
    live = LIVE_JS.read_text(encoding="utf-8")
    suite = re.search(r"var NOTICE = '([^']+)';", live)
    assert suite and suite.group(1) == NOTICE
    assert f"export const ORIGINAL_TESTING_NOTICE = '{NOTICE}';" in _jsx()["components.jsx"]


def test_the_label_is_written_once_in_bluebook_source():
    written = {name: text.count(NOTICE) for name, text in _jsx().items() if NOTICE in text}
    assert written == {"components.jsx": 1}


def test_the_submissions_list_says_once_what_the_compare_link_gives_and_carries_the_label():
    assert f'export const COMPARE_NOTE = "{COMPARE_NOTE}";' in _jsx()["components.jsx"]
    results = _jsx()["Results.jsx"]
    assert results.count("{COMPARE_NOTE} {ORIGINAL_TESTING_NOTICE}") == 1


def test_the_committed_bundle_carries_the_label():
    bundle = (BLUEBOOK / "bluebook.bundle.js").read_text(encoding="utf-8")
    assert NOTICE in bundle, "rebuild: cd demo/bluebook && npm run build"
    assert COMPARE_NOTE in bundle
