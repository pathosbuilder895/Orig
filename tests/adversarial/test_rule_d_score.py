"""Scoring rule D rows in the battery's row schema."""
from __future__ import annotations

import numpy as np
import pytest

from original.rule_d import core
from validation.adversarial import report, rule_d_score
from validation.adversarial.profiles import VictimProfile
from validation.adversarial.rule_d_classes import Classmate, ReadingPlan
from validation.adversarial.rule_d_score import (
    CLEAR_ACTION,
    FLAG_ACTION,
    floor_reason,
    score_cell,
)

WORDS = " ".join(f"w{i}" for i in range(300))


class FakeCache:
    def vector(self, text):
        return np.zeros(3)

    def profile(self, text, label):
        return {"text": text, "label": label, "words": core.word_count(text)}


class FakeAdmission:
    def __init__(self, held=None):
        self.map = held or {}

    def held(self, texts):
        return list(self.map.get(tuple(texts), []))


def _cell(baselines, holdouts, impostors):
    prof = VictimProfile(
        victim_id="v1", baselines=baselines, genuine_holdout=holdouts, impostor_docs=impostors
    )
    return report.Cell(corpus="c", kind="k", n=len(baselines), attack="none", profile=prof)


def _existing(**kw):
    row = {
        "corpus": "c", "kind": "k", "n": 3, "victim_id": "v1", "injected_indices": [],
        "impostor_in_baseline": [], "held_baseline_indices": [], "scoring_refused": False,
        "mean_baseline_std": 0.1,
    }
    row.update(kw)
    return row


def _cls(n=3, papers=2):
    return tuple(Classmate(f"p{i}", tuple(f"p{i} paper {j} " + WORDS for j in range(papers))) for i in range(n))


def _plan(cls, n_imp):
    return ReadingPlan("classmate_essay", cls, tuple(cls for _ in range(n_imp)))


def _obs(index, flag=False):
    return core.Observation(status="observed", index=index, reads_less_like_student=flag)


def _patch(monkeypatch, fn):
    calls = []

    def fake(text, vec, claimed, peers):
        calls.append((text, claimed, peers))
        return fn(text, claimed, peers)

    monkeypatch.setattr(rule_d_score.core, "observe", fake)
    monkeypatch.setattr(rule_d_score, "floor_reason", lambda *a: None)
    return calls


def _go(cell, existing, plan, adm=None, dry=False):
    return score_cell(cell, existing, [plan], cache=FakeCache(), admission=adm or FakeAdmission(), dry_run=dry)[0]


def test_refused_cell_is_refused_not_scored(monkeypatch):
    calls = _patch(monkeypatch, lambda *a: _obs(1.0))
    cell = _cell(["b1 " + WORDS], ["h " + WORDS], ["i " + WORDS])
    row = _go(cell, _existing(scoring_refused=True, impostor_in_baseline=[0]), _plan(_cls(), 1))
    assert calls == []
    assert row["holdout_obs"] == [{"status": "refused"}]
    assert row["impostor_obs"] == [{"status": "refused"}]
    for k in ("holdout_actions", "holdout_scores", "impostor_actions", "impostor_scores"):
        assert row[k] == []
    assert row["impostor_in_baseline"] == [0]


def test_held_papers_are_left_out(monkeypatch):
    calls = _patch(monkeypatch, lambda *a: _obs(1.0))
    bases = ["b0 " + WORDS, "b1 " + WORDS, "b2 " + WORDS]
    cell = _cell(bases, ["h " + WORDS], [])
    row = _go(cell, _existing(held_baseline_indices=[1]), _plan(_cls(), 0))
    claimed = calls[0][1]
    assert [c["text"] for c in claimed] == [bases[0], bases[2]]
    assert row["holdout_scores"] == [1.0]


def test_classmate_with_every_paper_held_drops_out(monkeypatch):
    calls = _patch(monkeypatch, lambda *a: _obs(1.0))
    cls = _cls(3, 2)
    adm = FakeAdmission({cls[0].papers: [0, 1]})
    cell = _cell(["b " + WORDS], ["h " + WORDS], [])
    row = _go(cell, _existing(), _plan(cls, 0), adm)
    assert "p0" not in calls[0][2]
    assert set(calls[0][2]) == {"p1", "p2"}
    assert row["class_size"] == 2
    assert row["class_ids"] == ["p1", "p2"]


def test_below_floor_is_inconclusive_not_an_error(monkeypatch):
    monkeypatch.setattr(rule_d_score.core, "observe", core.observe)
    cell = _cell(["b " + WORDS], ["h " + WORDS], ["i " + WORDS])
    row = _go(cell, _existing(), _plan(_cls(2, 3), 1))
    assert row["holdout_obs"][0]["status"] == "inconclusive"
    assert row["impostor_obs"][0]["status"] == "inconclusive"
    assert row["n_inconclusive"] == 2
    assert row["holdout_scores"] == [] and row["impostor_scores"] == [None]
    assert report.kept_impostors(row, "impostor_scores") == []
    assert row["impostor_in_baseline"] == [0]
    assert row["inconclusive_positions"] == [0]


def test_leaks_and_inconclusive_keep_positions_aligned(monkeypatch):
    cls = _cls()
    leak = cls[0].papers[0]
    imps = [leak, "short text", "fine " + WORDS]
    monkeypatch.setattr(
        rule_d_score, "floor_reason",
        lambda text, c, p: "too short" if text == "short text" else None,
    )
    monkeypatch.setattr(rule_d_score.core, "observe", lambda *a: _obs(2.5, True))
    cell = _cell(["b " + WORDS], [], imps)
    row = _go(cell, _existing(), _plan(cls, 3))
    assert row["impostor_obs"][0]["status"] == "leaked"
    assert row["impostor_in_baseline"] == [0, 1]
    assert len(row["impostor_scores"]) == 3
    assert report.kept_impostors(row, "impostor_scores") == [2.5]
    assert row["leaked_positions"] == [0]
    assert row["inconclusive_positions"] == [1]
    assert row["impostor_actions"][0] == CLEAR_ACTION and row["impostor_scores"][0] is None


def test_existing_leaks_are_kept_and_claimed_sha_leaks(monkeypatch):
    _patch(monkeypatch, lambda *a: _obs(1.0))
    base = "b " + WORDS
    cell = _cell([base], ["h " + WORDS], [base, "x " + WORDS])
    row = _go(cell, _existing(impostor_in_baseline=[1]), _plan(_cls(), 2))
    assert row["leaked_positions"] == [0, 1]
    assert row["impostor_in_baseline"] == [0, 1]


def test_flag_maps_to_monitor(monkeypatch):
    seq = iter([_obs(3.0, True), _obs(-1.0, False)])
    _patch(monkeypatch, lambda *a: next(seq))
    cell = _cell(["b " + WORDS], ["h1 " + WORDS, "h2 " + WORDS], [])
    row = _go(cell, _existing(), _plan(_cls(), 0))
    assert row["holdout_actions"] == [FLAG_ACTION, CLEAR_ACTION]
    assert row["holdout_scores"] == [3.0, -1.0]


def _fixture(n_peers, per, words):
    claimed = [{"words": 400}]
    peers = {f"p{i}": [{"words": 400}] * per for i in range(n_peers)}
    return " ".join(["w"] * words), claimed, peers


def _text(words):
    return " ".join(["w"] * words)


def _peers(n_students, n_papers):
    out = {f"p{i}": [] for i in range(n_students)}
    for j in range(n_papers):
        out[f"p{j % n_students}"].append({"words": 400})
    return out


def test_floor_reason_agrees_with_observe():
    claimed = [{"words": 400}]
    below = [
        ("none", _text(400), [], _peers(5, 5)),
        ("two students", _text(400), claimed, _peers(2, 6)),
        ("four papers", _text(400), claimed, _peers(3, 4)),
        ("short", _text(200), claimed, _peers(3, 5)),
        ("249 words", _text(249), claimed, _peers(3, 5)),
    ]
    for name, text, cl, peers in below:
        obs = core.observe(text, np.zeros(3), cl, peers)
        assert obs.status == "inconclusive", name
        assert floor_reason(text, cl, peers) == obs.reason, name


def test_floor_reason_boundary_clears_where_observe_gets_past_its_floors():
    claimed = [{"words": 400}]
    text, peers = _text(250), _peers(3, 5)
    assert floor_reason(text, claimed, peers) is None
    # Fake profiles carry no n-gram profiles, so getting past the floors raises
    # rather than returning observe's own inconclusive result.
    with pytest.raises(KeyError):
        core.observe(text, np.zeros(3), claimed, peers)
    assert floor_reason(text, [], peers) is not None


def test_dry_run_never_calls_observe_and_writes_no_index(monkeypatch):
    def boom(*a):
        raise AssertionError("observe called")

    monkeypatch.setattr(rule_d_score.core, "observe", boom)
    cls = _cls()
    cell = _cell(["b " + WORDS], ["h " + WORDS, "tiny"], [cls[0].papers[0], "i " + WORDS])
    row = _go(cell, _existing(), _plan(cls, 2), dry=True)
    for o in row["holdout_obs"] + row["impostor_obs"]:
        assert "index" not in o and "reads_less_like_student" not in o
    assert row["holdout_obs"][0] == {"status": "dry_run", "reason": None}
    assert row["holdout_obs"][1]["status"] == "inconclusive"
    assert row["impostor_obs"][0]["status"] == "leaked"
    assert row["impostor_in_baseline"] == [0]
    for k in ("holdout_actions", "holdout_scores", "impostor_actions", "impostor_scores"):
        assert row[k] == []


class RecordingCache(FakeCache):
    def __init__(self):
        self.vectors = []

    def vector(self, text):
        self.vectors.append(text)
        return super().vector(text)


def test_dry_run_extracts_vectors_only_for_documents_that_clear_the_floor(monkeypatch):
    """R20: a dry run extracts every scored document a real run would score, so an
    extraction failure surfaces before the opening, and still computes no outcome."""

    def boom(*a):
        raise AssertionError("observe called")

    monkeypatch.setattr(rule_d_score.core, "observe", boom)
    cls = _cls()
    clear_h, clear_i, short = "h " + WORDS, "i " + WORDS, "tiny"
    cell = _cell(["b " + WORDS], [clear_h, short], [cls[0].papers[0], clear_i, short])
    cache = RecordingCache()
    (row,) = score_cell(
        cell, _existing(), [_plan(cls, 3)], cache=cache, admission=FakeAdmission(), dry_run=True
    )
    assert cache.vectors == [clear_h, clear_i]
    assert [o["status"] for o in row["holdout_obs"]] == ["dry_run", "inconclusive"]
    assert [o["status"] for o in row["impostor_obs"]] == ["leaked", "dry_run", "inconclusive"]
    for o in row["holdout_obs"] + row["impostor_obs"]:
        assert "index" not in o and "reads_less_like_student" not in o
    assert row["holdout_obs"][0] == {"status": "dry_run", "reason": None}

    refused = RecordingCache()
    score_cell(
        cell, _existing(scoring_refused=True), [_plan(cls, 3)],
        cache=refused, admission=FakeAdmission(), dry_run=True,
    )
    assert refused.vectors == []
