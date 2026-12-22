"""Trial hygiene and arithmetic of the writer funnel study (validation/funnel/)."""

from __future__ import annotations

import json
from collections import defaultdict

import numpy as np
import pytest

from validation.funnel import run as funnel


class FakeData:
    """12 writers, 7 papers each, random theme likeness."""

    def __init__(self) -> None:
        rng = np.random.default_rng(1)
        self.by = defaultdict(list)
        ws = [f"w{i:02d}" for i in range(12) for _ in range(7)]
        for i, w in enumerate(ws):
            self.by[("build", w)].append(i)
        self.writer = np.array(ws)
        g = rng.random((len(ws), len(ws)))
        self.topic = {"build": (np.arange(len(ws)), (g + g.T) / 2)}


def test_no_paper_meets_itself_and_no_author_sits_in_the_outsider_class():
    D = FakeData()
    T = funnel.trials(D, "build")
    assert {t["cell"] for t in T} == {"same", "other_theme"}
    for t in T:
        assert t["x"] not in t["past"]
        assert {D.writer[i] for i in t["past"]} == {t["w"]}
        assert (D.writer[t["x"]] == t["w"]) == (t["kind"] == "own")
        for past, _ in t["outsider"]:
            assert not {D.writer[i] for i in past} & {t["w"], t["by"]}
            assert t["x"] not in past


def test_auc_and_rel():
    assert funnel.auc([2, 3], [0, 1]) == 1.0
    assert funnel.auc([1], [1]) == 0.5
    assert funnel.rel(3.0, np.array([0.0, 2.0])) == pytest.approx(2.0)


def test_answer_needs_both_sides_to_agree():
    c = dict(
        combo="letters+shapes+habits",
        reading="grid",
        scale={},
        floor=None,
        side_mean=[1.0, 1.0],
        cut_different=0.0,
        cut_like=2.0,
    )

    def t(pattern, habit):
        s = {"letters": pattern, "shapes": pattern, "habits": habit}
        return {"s_outsider": {k: (0, 0, v) for k, v in s.items()}}

    assert funnel.answer(t(-1, -1), c) == "different"
    assert funnel.answer(t(-3, 1.5), c) == "cant_tell"  # far off in total, but the habits disagree
    assert funnel.answer(t(3, 3), c) == "like"


def test_the_committed_report_says_fail():
    r = json.loads(funnel.REPORT.read_text(encoding="utf-8"))
    assert r["student_writing"] is False
    assert r["verdict"]["passed"] is False
    assert r["verdict"]["passed"] == all(r["verdict"]["legs"].values())
