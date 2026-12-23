"""The two habit lists a teacher sees hold only habits the score used.

On 272 pilot-style readings, 22% of the listed habits were not in the score at
all (2026-12-22): a habit with one value in every past paper is left out of
the distance, yet it could head the list "furthest from their usual range".
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM, FEATURE_TIER, TIER_WEIGHTS
from original.quantum import scoring
from original.quantum.state import BaselineSample, StudentState

_IDX = {code: i for i, code in enumerate(ALL_FEATURE_CODES)}
CONSTANT = "source_integration_style"


def _state(seed: int, n: int = 3) -> StudentState:
    rng = np.random.default_rng(seed)
    state = StudentState(student_id="t:listed")
    for i in range(n):
        v = np.clip(rng.normal(0.5, 0.08, size=FEATURE_DIM), 0.0, 1.0)
        v[_IDX[CONSTANT]] = 0.3  # the same number in every past paper
        state.add_sample(
            BaselineSample(text=f"paper {i}", vector=v, provenance="proctored", auth_weight=1.0)
        )
    return state


def _paper(seed: int) -> np.ndarray:
    v = np.clip(np.random.default_rng(seed + 500).normal(0.5, 0.2, size=FEATURE_DIM), 0.0, 1.0)
    v[_IDX[CONSTANT]] = 1.0  # and very different in the new one
    return v


def _score(state, v, **config):
    return scoring.score(
        state=state,
        submission_vector=v,
        feature_dict={c: float(v[i]) for i, c in enumerate(ALL_FEATURE_CODES)},
        submission_id="p",
        n_tokens=600,
        scoring_config=scoring.ScoringConfig(**config),
    )


@pytest.mark.parametrize("seed", range(5))
def test_only_habits_the_score_used_are_listed_in_the_scores_order(seed):
    state, v = _state(seed), _paper(seed)
    out = _score(state, v).interference
    active = state.active_feature_mask
    assert not active[_IDX[CONSTANT]]
    shown = [f.code for f in out.constructive_features + out.destructive_features]
    assert shown and CONSTANT not in shown
    assert all(active[_IDX[c]] for c in shown)

    z = np.clip((v - state.baseline_mean) / state.baseline_std, -4, 4)
    share = {
        c: abs(float(z[i]) * TIER_WEIGHTS[FEATURE_TIER[c]])
        for i, c in enumerate(ALL_FEATURE_CODES)
        if active[i]
    }
    sizes = [share[f.code] for f in out.destructive_features]
    assert sizes == sorted(sizes, reverse=True)
    assert sizes[0] == pytest.approx(max(share.values()))
    assert out.score_sizes == pytest.approx(share)


def test_the_sizes_add_up_to_the_distance_and_are_not_serialised():
    state, v = _state(1), _paper(1)
    out = _score(state, v)
    sizes = np.array(list(out.interference.score_sizes.values()))
    rms = float(np.sqrt(np.mean(sizes**2)))
    plain = np.tanh(rms / scoring._DEVIATION_TANH_DIVISOR)
    # Before the trajectory adjustment, which only scales it.
    assert 0 < out.authorship.deviation_score <= 1
    assert out.authorship.deviation_score == pytest.approx(plain, rel=0.3)
    assert "score_sizes" not in dataclasses.asdict(out)["interference"]


@pytest.mark.parametrize("seed", range(5))
def test_nothing_but_the_lists_moves(seed, monkeypatch):
    """Distance, action, tier_breakdown and anomalies are the same bytes with
    and without the filter; so is everything but the lists and the sentence
    that names the first listed habit."""
    state, v = _state(seed), _paper(seed)
    now = dataclasses.asdict(_score(state, v))
    real = scoring._decompose

    def unfiltered(*args, active=None, weight_vec=None, **kwargs):
        return real(*args, **kwargs)

    monkeypatch.setattr(scoring, "_decompose", unfiltered)
    before = dataclasses.asdict(_score(state, v))
    assert repr(now["authorship"]) == repr(before["authorship"])
    assert now["recommendation"]["action"] == before["recommendation"]["action"]
    assert now["recommendation"]["confidence"] == before["recommendation"]["confidence"]
    for key in ("tier_breakdown", "broken_entanglements", "total_probability"):
        assert repr(now["interference"][key]) == repr(before["interference"][key])
    for d in (now, before):
        d.pop("interference")
        d.pop("recommendation")
        d["feature_vector"] = list(d["feature_vector"])
        d["baseline_vector"] = list(d["baseline_vector"])
    assert repr(now) == repr(before)


def test_a_habit_with_no_weight_is_not_listed():
    state, v = _state(2), _paper(2)
    first = _score(state, v).interference.destructive_features[0].code
    weights = np.array([TIER_WEIGHTS[FEATURE_TIER[c]] for c in ALL_FEATURE_CODES])
    weights[_IDX[first]] = 0.0
    out = scoring.score(
        state=state,
        submission_vector=v,
        feature_dict={c: float(v[i]) for i, c in enumerate(ALL_FEATURE_CODES)},
        submission_id="p",
        n_tokens=600,
        adaptive_weights=weights,
        scoring_config=scoring.ScoringConfig(),
    )
    assert first not in [f.code for f in out.interference.destructive_features]
