"""The class reading keeps the results it was checked at (CLASS_READING).

Two locks, each with a failing case beside it:
* the real measuring code and module, run on 26 real people's texts in this
  repository (validation/class_reading/guard.py), must stay within a small drift;
* the saved totals of check F (208 authors, numbers only) must still turn into
  95.1% own papers cleared and 90.6% others caught through the module's lines.

If one fails, a change to how papers are counted or compared moved the reading.
Rerun check F (``python -m validation.class_reading.authors``) before saving new
numbers; do not loosen the limits to get green.
"""

from __future__ import annotations

import csv
import json

import numpy as np
import pytest

from original import class_reading as cr
from validation.class_reading import authors, guard


@pytest.fixture(scope="module")
def study():
    docs = guard.documents()
    return docs, [authors.measured(d["text"]) for d in docs]


def test_the_reading_still_holds_on_real_writers(study):
    docs, papers = study
    assert len(docs) == guard.PEOPLE * guard.TEXTS
    rows = guard.readings(docs, papers)
    saved = json.loads(guard.SAVED.read_text())
    assert guard.problems(rows, saved) == []
    # A small push on every reading is caught even while the rates still look fine.
    pushed = [(a, b, c + 2 * guard.DRIFT) for a, b, c in rows]
    assert any("moved" in p for p in guard.problems(pushed, saved))


def test_the_lock_fails_when_the_names_are_mixed_up(study):
    docs, papers = study
    names = np.random.default_rng(0).permutation([d["writer"] for d in docs])
    mixed = [dict(d, writer=str(w)) for d, w in zip(docs, names, strict=True)]
    found = guard.problems(guard.readings(mixed, papers), json.loads(guard.SAVED.read_text()))
    assert any(p.startswith("own_cleared") for p in found), found


def _check_f():
    with (guard.HERE / "check_f_1000.csv").open(encoding="utf-8") as f:
        return [(int(r["own"]), int(r["words"]), float(r["total"])) for r in csv.DictReader(f)]


def test_the_lines_still_give_the_checked_result():
    rows = _check_f()
    assert (sum(r[0] for r in rows), len(rows)) == (408, 1448)
    assert authors.rates(rows) == pytest.approx(
        dict(own_cleared=95.1, others_caught=90.6, own_less_like=2.0, others_like=5.3), abs=0.06
    )


def test_a_line_that_stops_rising_is_noticed(monkeypatch):
    monkeypatch.setattr(cr, "LINE_RISE", 0.0)
    assert authors.rates(_check_f())["others_caught"] < 88
