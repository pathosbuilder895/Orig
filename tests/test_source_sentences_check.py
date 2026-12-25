"""The comparison in validation/source_sentences, and that its sets do not get worse."""

import json

import pytest

from original.features.tier5 import is_spacy_available
from validation.source_sentences import run


def test_every_marked_sentence_is_in_its_paper_once():
    for name in run.SETS:
        for file, marked in json.loads((run.HERE / f"{name}.json").read_text()).items():
            text = run._path(name, file).read_text(encoding="utf-8")
            for s in marked["yes"] + marked["carried_on"]:
                assert text.count(s) == 1, (name, file, s)


def test_a_mark_on_an_open_sentence_is_neither_right_nor_wrong():
    text = "Marsh argues so. She adds more. Rain fell. Lee agrees too."
    marked = {
        "yes": ["Marsh argues so.", "Lee agrees too."],
        "carried_on": ["She adds more."],
        "arguable": [],
    }
    found = [(0, 16), (17, 31), (32, 42)]
    assert run.compare(text, marked, found) == {
        "found": ["Marsh argues so."],
        "missed": ["Lee agrees too."],
        "wrong": ["Rain fell."],
    }


@pytest.mark.skipif(not is_spacy_available(), reason="needs en_core_web_sm")
@pytest.mark.parametrize(
    "name, missed, wrong", [("testA", 4, 1), ("testB", 5, 0), ("testC", 6, 0), ("testD", 5, 0)]
)
def test_no_worse_than_when_it_was_repaired(name, missed, wrong):
    total = run.score(name)
    assert len(total["missed"]) <= missed and len(total["wrong"]) <= wrong
