"""Scoring rule D rows in the battery's row schema."""
from __future__ import annotations

import json
import random

import numpy as np
import pytest

from original.rule_d import core
from validation.adversarial import report, rule_d_score
from validation.adversarial.profiles import VictimProfile
from validation.adversarial.rule_d_classes import Classmate, ReadingPlan
from validation.adversarial.rule_d_inputs import ProfileCache
from validation.adversarial.rule_d_score import (
    CLEAR_ACTION,
    FLAG_ACTION,
    OBS_FIELDS,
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


def test_word_counts_follow_the_documents_rule_d_scored(monkeypatch):
    """G-A2 checks its length match from word counts, so rule D's rows carry the
    existing row's: holdout counts for the observed holdouts only (aligned with the
    holdout scores), impostor counts at every position (aligned with the impostor
    lists, which `kept_impostors` filters)."""
    monkeypatch.setattr(
        rule_d_score, "floor_reason",
        lambda text, c, p: "too short" if text == "short text" else None,
    )
    monkeypatch.setattr(rule_d_score.core, "observe", lambda *a: _obs(1.0))
    cell = _cell(["b " + WORDS], ["h " + WORDS, "short text"], ["i " + WORDS, "short text"])
    counted = _existing(holdout_words=[301, 2], impostor_words=[301, 2])
    row = _go(cell, counted, _plan(_cls(), 2))
    assert row["holdout_scores"] == [1.0] and row["holdout_words"] == [301]
    assert row["impostor_words"] == [301, 2]
    assert report.kept_impostors(row, "impostor_words") == [301]

    assert {"holdout_words", "impostor_words"}.isdisjoint(_go(cell, _existing(), _plan(_cls(), 2)))
    dry = _go(cell, counted, _plan(_cls(), 2), dry=True)
    assert dry["holdout_words"] == [] and dry["impostor_words"] == []
    refused = _go(cell, {**counted, "scoring_refused": True}, _plan(_cls(), 2))
    assert refused["holdout_words"] == [] and refused["impostor_words"] == []
    with pytest.raises(ValueError, match="holdout_words has 1 counts for 2 documents"):
        _go(cell, _existing(holdout_words=[301]), _plan(_cls(), 2))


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


# ── claimed_in_class (item 3, ruling R27) ──────────────────────────────────


def test_claimed_in_class_counts_claimed_papers_the_admitted_class_also_has(monkeypatch):
    _patch(monkeypatch, lambda *a: _obs(1.0))
    cls = _cls(3, 2)
    shared = cls[1].papers[0]
    cell = _cell(["b " + WORDS, shared, shared], ["h " + WORDS], [])
    assert _go(cell, _existing(), _plan(cls, 0))["claimed_in_class"] == 2
    # a claimed paper the drift gate held is not claimed
    assert _go(cell, _existing(held_baseline_indices=[1]), _plan(cls, 0))["claimed_in_class"] == 1
    # a classmate paper the drift gate held is not in the class
    held = FakeAdmission({cls[1].papers: [0]})
    assert _go(cell, _existing(), _plan(cls, 0), held)["claimed_in_class"] == 0
    # a refused cell claims nothing
    assert _go(cell, _existing(scoring_refused=True), _plan(cls, 0))["claimed_in_class"] == 0
    # only the genuine class counts, not an impostor document's own class
    other = ReadingPlan("outside_writer", cls[2:], (cls,))
    assert _go(_cell(["b " + WORDS, shared], [], ["i " + WORDS]), _existing(), other)[
        "claimed_in_class"
    ] == 0


def test_claimed_in_class_is_written_in_a_dry_run(monkeypatch):
    cls = _cls(3, 2)
    cell = _cell(["b " + WORDS, cls[0].papers[1]], ["h " + WORDS], [])
    assert _go(cell, _existing(), _plan(cls, 0), dry=True)["claimed_in_class"] == 1


# ── Compact observations (item 10) ─────────────────────────────────────────


def test_an_observation_keeps_only_the_spec_fields(monkeypatch):
    full = core.Observation(
        status="observed", index=1.25, reads_less_like_student=True, summary="prose",
        configuration="matched_1200_1200", configuration_note="note", threshold=-1.244517,
        components={"character_profile": 0.1}, reads_like=["x"], reads_less_like=["y"],
        confidence_note="conf", classmates=3, classmate_papers=6,
    )
    _patch(monkeypatch, lambda *a: full)
    cell = _cell(["b " + WORDS], ["h " + WORDS], ["i " + WORDS])
    row = _go(cell, _existing(), _plan(_cls(), 1))
    for o in row["holdout_obs"] + row["impostor_obs"]:
        assert o == {k: full.as_dict()[k] for k in OBS_FIELDS}
    assert set(OBS_FIELDS) == {
        "status", "reason", "index", "threshold", "reads_less_like_student",
        "configuration", "components", "classmates", "classmate_papers",
    }


# ── Real ProfileCache profiles through real core.observe (item 11) ─────────

_VOCAB = (
    "the of and to in that it is was for on are as with his they at be this from have "
    "or by one had not but what all were when we there can an which their said if do "
    "will each about how up out them then she many some so these would other into has "
    "more her two like him see time could no make than first been its who now people "
    "made over did down only way find use may water long little very after words called "
    "just where most know get through back much go good new write our me man too any "
    "day same right look think also around another came come work three must because "
    "does part even place well such here take why help put different away again off "
    "went old number great tell men say small every found still between name should "
    "home big give air line set own under read last never us left end along while "
    "might next sound below saw something thought both few those always show large"
).split()


def _essay(seed: int, words: int = 330) -> str:
    """Synthetic prose with sentences, commas and the odd semicolon; each seed a writer."""
    rng = random.Random(seed)
    vocab = rng.sample(_VOCAB, 120)
    out, n = [], 0
    while n < words:
        length = rng.randint(6, 22)
        sentence = [rng.choice(vocab) for _ in range(length)]
        if length > 10 and rng.random() < 0.5:
            sentence[length // 2] += ","
        mark = ";" if rng.random() < 0.1 else ("?" if rng.random() < 0.1 else ".")
        out.append(" ".join(sentence).capitalize() + mark)
        n += length
    return " ".join(out)


class NoneHeld:
    def held(self, texts):
        return []


def test_real_profiles_through_real_observe():
    """`core.observe` on `ProfileCache` profiles, as the opening will run it: three
    classmates with six papers between them, every paper over 300 words."""
    cls = tuple(
        Classmate(f"p{i}", tuple(_essay(100 + 10 * i + j) for j in range(2))) for i in range(3)
    )
    cell = _cell(
        [_essay(1), _essay(2), _essay(3)],
        [_essay(4)],
        [_essay(200), cls[1].papers[0], _essay(201)],  # the middle one leaks
    )
    (row,) = score_cell(
        cell, _existing(), [_plan(cls, 3)], cache=ProfileCache(), admission=NoneHeld(),
        dry_run=False,
    )
    assert row["leaked_positions"] == [1] and row["inconclusive_positions"] == []
    assert row["class_size"] == 3 and row["claimed_in_class"] == 0
    observed = [o for o in row["holdout_obs"] + row["impostor_obs"] if o["status"] != "leaked"]
    assert len(observed) == 3
    for o in observed:
        assert o["status"] == "observed" and set(o) == set(OBS_FIELDS)
        assert isinstance(o["index"], float) and isinstance(o["reads_less_like_student"], bool)
        assert o["configuration"] == "matched_300_300"
        assert o["threshold"] == core.THRESHOLDS["matched_300_300"]
        assert (o["classmates"], o["classmate_papers"]) == (3, 6)
        assert set(o["components"]) == {
            "character_profile", "word_shape_profile", "original_features"
        }

    def act(o):
        return FLAG_ACTION if o["reads_less_like_student"] else CLEAR_ACTION

    assert row["holdout_actions"] == [act(o) for o in row["holdout_obs"]]
    assert row["holdout_scores"] == [o["index"] for o in row["holdout_obs"]]
    imp = row["impostor_obs"]
    assert row["impostor_actions"] == [act(imp[0]), CLEAR_ACTION, act(imp[2])]
    assert row["impostor_scores"] == [imp[0]["index"], None, imp[2]["index"]]
    assert row["impostor_in_baseline"] == [1]
    assert report.kept_impostors(row, "impostor_scores") == [imp[0]["index"], imp[2]["index"]]
    json.dumps(row)  # what the opening writes
