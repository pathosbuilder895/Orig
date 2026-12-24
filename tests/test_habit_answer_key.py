"""The two answer-key papers (validation/habit_answer_key/).

Every place where Original and the hand key disagree must have a written
verdict in verdicts.json. A rule change that adds a new miss, or fixes an old
one, fails here until the verdicts (and the report) are brought up to date:
rerun ``FEATURE_SET=3 python -m validation.habit_answer_key.run``.
"""

from __future__ import annotations

import json

import pytest

from validation.habit_answer_key import run as hk


@pytest.fixture(scope="module")
def out(monkeypatch_module):
    monkeypatch_module.setenv("FEATURE_SET", "3")
    return hk.run()


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def _differences(r: hk.HabitResult) -> list[str]:
    texts = [m["text"] for m in r.missed] + list(r.extra) + [t["text"] for t in r.traps]
    if r.word_count_diffs:
        texts.append("*")
    return texts


def test_the_key_covers_every_locatable_habit_for_every_paper():
    from original import evidence

    key = json.loads((hk.HERE / "answer_key.json").read_text())
    assert set(key["papers"]) == {"grade5_narrative", "grade10_argument", "grade8_book_report"}
    for habits in key["papers"].values():
        assert set(habits) == set(evidence.LOCATABLE)


def test_every_key_text_is_found_in_its_paper(out):
    for data in out["papers"].values():
        assert [r.note for r in data["results"] if r.note] == []


def test_every_difference_has_a_verdict(out):
    verdicts = {(v["paper"], v["habit"], v["text"]) for v in out["verdicts"]["items"]}
    unexplained = [
        (paper, r.code, t)
        for paper, data in out["papers"].items()
        for r in data["results"]
        for t in _differences(r)
        if (paper, r.code, t) not in verdicts
    ]
    assert unexplained == []


def test_no_verdict_is_stale(out):
    live = {
        (paper, r.code, t)
        for paper, data in out["papers"].items()
        for r in data["results"]
        for t in _differences(r)
    }
    stale = [
        (v["paper"], v["habit"], v["text"])
        for v in out["verdicts"]["items"]
        if (v["paper"], v["habit"], v["text"]) not in live
    ]
    assert stale == []  # a difference went away: update verdicts.json and the report


def test_every_habit_can_be_pointed_to(out):
    for data in out["papers"].values():
        assert [r.code for r in data["results"] if r.unplaced] == []


def test_verdict_kinds_are_known(out):
    kinds = set(out["verdicts"]["kinds"])
    assert {v["verdict"] for v in out["verdicts"]["items"]} <= kinds
    assert kinds == set(hk.KIND_TITLES)


def test_the_held_out_first_run_stays_on_record():
    """The held-out paper's first result (before any rule was changed for
    it) is the honest one and must not be overwritten by later runs."""
    key = json.loads((hk.HERE / "answer_key.json").read_text())
    first = key["held_out"]["first_run"]
    assert key["held_out"]["paper"] in key["papers"]
    assert (first["agrees"], first["of"]) == (32, 36)
    assert len(first["differences"]) == first["of"] - first["agrees"]


def test_every_key_correction_says_why():
    key = json.loads((hk.HERE / "answer_key.json").read_text())
    for item in key["corrections"]["items"]:
        assert item["why"] and item["was"] != item["now"]
