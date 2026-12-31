"""The five signs of a false flag (original/flag_signs.py).

* a student's own way of writing lights the signs, a classmate's paper does not;
* no two classes need the same count: small ones need four signs, others three;
* the habits come from past papers only; examples are really in both papers;
* they travel inside the staff-only class reading, name nobody, show no percentage;
* a fault in them never costs the class reading.
"""

# ruff: noqa: E501
from __future__ import annotations

import json

import numpy as np
import pytest

from original import class_reading as cr
from original import flag_signs as fs
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM

LINES = (1.90, 3.68)
OWN = (
    "I kind of like it, but the garden was a bit of a mess (honestly). Though we tried, it rained! "
)
MATE = (
    "It is very good but we do not know. Although they could, they went home; it was a long day. "
)


def _paper(text, commas=0.5, n=6):
    v = np.full(FEATURE_DIM, 0.5)
    v[ALL_FEATURE_CODES.index("comma_rate")] = commas
    return fs.marks(text * n, v)


def _class(n):
    return [
        [
            _paper(MATE + f"Player{chr(97 + i)} arrived. ", 0.4 + 0.01 * ((i + k) % 5))
            for k in range(3)
        ]
        for i in range(n)
    ]


PAST = [_paper(OWN, 0.8 + 0.01 * k) for k in range(3)]


def _read(new, n=14, total=5.0):
    return fs.read(new, PAST, _class(n), total, LINES)


def _by_key(r):
    return {s["key"]: s for s in r["signs"]}


def test_the_students_own_paper_shows_the_pattern_with_real_examples():
    r = _read(_paper(OWN, 0.8))
    s = _by_key(r)
    assert r["pattern"] == "false_flag" and r["lit"] >= r["needed"] == 3
    assert r["summary"] == f"{r['lit']} of 5 signs point to a false flag."
    assert s["typing"]["on"] and s["phrases"]["on"] and s["class"]["on"]
    assert s["habits"]["on"] and s["habits"]["examples"] == ["more commas"]
    assert s["phrases"]["examples"] and all(e in OWN.lower() for e in s["phrases"]["examples"])
    assert "garden" in s["words"]["examples"]


def test_a_classmates_paper_does_not():
    r = _read(_paper(MATE, 0.4), total=0.0)
    s = _by_key(r)
    assert (r["lit"], r["pattern"]) == (0, "none")
    assert r["summary"] == "0 of 5 signs point to a false flag."
    assert s["habits"]["changed"] == ["more commas"]


def test_one_or_two_signs_say_it_cannot_tell():
    r = _read(_paper(MATE, 0.4), total=5.0)
    assert (r["lit"], r["pattern"]) == (1, "cant_tell")
    assert r["summary"] == "1 of 5 signs points to a false flag. Not enough to tell."


def test_a_small_class_needs_four_signs(monkeypatch):
    monkeypatch.setitem(fs.LINES, "words", 1e9)
    monkeypatch.setitem(fs.LINES, "phrases", 1e9)
    own = _paper(OWN, 0.8)
    big, small = _read(own, 12), _read(own, 11)
    assert big["lit"] == small["lit"] == 3
    assert (big["needed"], big["pattern"]) == (3, "false_flag")
    assert (small["needed"], small["pattern"]) == (4, "cant_tell")


def test_no_steady_difference_from_the_class_leaves_the_habits_sign_off():
    same = [_paper(OWN, 0.42)] * 3
    r = fs.read(_paper(OWN, 0.42), same, [[_paper(MATE, 0.42)] * 3] * 12, 0.0, LINES)
    assert _by_key(r)["habits"] == {
        "key": "habits",
        "name": fs.NAMES["habits"],
        "on": False,
        "examples": [],
        "changed": [],
    }


def test_only_the_first_500_words_and_the_newest_three_papers_are_read():
    long = fs.marks(OWN + "plain " * 600 + "zebra", np.zeros(FEATURE_DIM))
    assert "zebra" not in long.words
    assert fs.marks("I don\u2019t know", np.zeros(FEATURE_DIM)).typing[3].tolist() == [1, 0]
    old = _paper(MATE, 0.4)
    new = _paper(OWN, 0.8)
    assert fs.read(new, [old, *PAST], _class(14), 5.0, LINES) == _read(new)


@pytest.fixture
def papers():
    rng = np.random.default_rng(1)

    def make(text):
        p = {i: float(x) for i, x in enumerate(rng.standard_normal(30))}
        return cr.Paper(cr.pack(p), cr.pack(p), np.full(FEATURE_DIM, 0.5), text=text)

    return [make(OWN * 5) for _ in range(3)], [[make(MATE * 5) for _ in range(2)] for _ in range(8)]


def test_it_rides_in_the_class_reading_without_names_or_percentages(papers):
    past, mates = papers
    r = cr.read(past[0], past, mates)
    block = cr._signs(past[0], past, mates, r)
    assert block["needed"] == 4 and len(block["signs"]) == 5
    assert "%" not in json.dumps(block["summary"])
    json.dumps(block)  # plain values only


def test_a_fault_never_costs_the_class_reading(papers, monkeypatch, caplog):
    past, mates = papers
    r = cr.read(past[0], past, mates)
    monkeypatch.setattr(fs, "read", lambda *a: 1 / 0)
    assert cr._signs(past[0], past, mates, r) is None
    assert "signs of a false flag failed" in caplog.text
