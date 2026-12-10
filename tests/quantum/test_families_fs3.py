"""Habit families counted once under an fs3 measurement (quantum/families_fs3.py).

Load-bearing properties, asserted directly:

  1. The sum of squared weights over the ACTIVE set is preserved (a
     redistribution, not a down-weighting that would lower every fs3 score).
  2. A family member left out of the comparison does not count toward k.
  3. Any measurement that is not an fs3 id is byte-identical to before.
  4. The characteristic and opportunity shadow previews still equal "on".
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from original.quantum import families_fs3, scoring
from original.quantum.families_fs3 import FAMILIES, apply_families, family_weight_factor
from original.quantum.scoring import _TIER_WEIGHT_VECTOR, ScoringConfig, score
from original.quantum.state import BaselineSample, StudentState

_MSL = ALL_FEATURE_CODES.index("mean_sentence_length")
_CDM = ALL_FEATURE_CODES.index("clause_depth_mean")
_MEMBERS = [_MSL, _CDM]
_OTHER_IDS = ("v1", "fs2", "matter", "fs2+matter", "para", "matter+para", "fs2+matter+para")
_FS3_IDS = ("fs3", "fs3+matter", "fs3+para", "fs3+matter+para")


def _all_active():
    return np.ones(FEATURE_DIM, dtype=bool)


# ── the factor ───────────────────────────────────────────────────────────────


def test_family_is_the_measured_one():
    assert FAMILIES == {"sentence_length": ("mean_sentence_length", "clause_depth_mean")}


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_sum_of_squares_is_preserved_over_the_active_set(seed):
    rng = np.random.default_rng(seed)
    active = rng.random(FEATURE_DIM) > 0.2
    active[_MEMBERS] = True
    w = _TIER_WEIGHT_VECTOR * rng.uniform(0.5, 2.0, FEATURE_DIM)
    f = family_weight_factor(w, active)
    assert f is not None
    np.testing.assert_allclose(np.sum((w * f)[active] ** 2), np.sum(w[active] ** 2), rtol=1e-12)
    # Inactive features are pinned at exactly 1.0.
    assert np.all(f[~active] == 1.0)
    # Each member carries 1/sqrt(2) of what a non-member with the same factor
    # base carries: the family counts once.
    other = np.flatnonzero(active & ~np.isin(np.arange(FEATURE_DIM), _MEMBERS))[0]
    np.testing.assert_allclose(f[_MSL] / f[other], 1 / np.sqrt(2), rtol=1e-12)
    np.testing.assert_allclose(f[_CDM] / f[other], 1 / np.sqrt(2), rtol=1e-12)
    # Not a down-weighting: everything outside the family gains a little.
    assert f[other] > 1.0


@pytest.mark.parametrize("left_out", _MEMBERS)
def test_a_member_left_out_does_not_count_toward_k(left_out):
    active = _all_active()
    active[left_out] = False
    assert family_weight_factor(_TIER_WEIGHT_VECTOR, active) is None
    assert apply_families(_TIER_WEIGHT_VECTOR, active) is _TIER_WEIGHT_VECTOR


def test_degenerate_weights_change_nothing():
    w = np.zeros(FEATURE_DIM)
    assert family_weight_factor(w, _all_active()) is None
    assert apply_families(w, _all_active()) is w


def test_apply_families_multiplies_by_the_factor():
    got = apply_families(_TIER_WEIGHT_VECTOR, _all_active())
    want = _TIER_WEIGHT_VECTOR * family_weight_factor(_TIER_WEIGHT_VECTOR, _all_active())
    np.testing.assert_array_equal(got, want)


# ── score() ──────────────────────────────────────────────────────────────────


def _state(seed=5, n=5):
    rng = np.random.default_rng(seed)
    state = StudentState(student_id="t1:fam")
    for i in range(n):
        v = np.clip(rng.normal(0.5, 0.05, FEATURE_DIM), 0.0, 1.0)
        v[_MSL] = 0.8 + 0.01 * i
        v[_CDM] = 0.7 + 0.01 * i
        state.add_sample(
            BaselineSample(
                text=f"baseline {i}",
                vector=v,
                provenance="proctored",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    return state


def _sub(seed=9):
    rng = np.random.default_rng(seed)
    v = np.clip(rng.normal(0.52, 0.05, FEATURE_DIM), 0.0, 1.0)
    v[_MSL] = 0.1  # short sentences: both members move together
    v[_CDM] = 0.2
    return v


def _score(measurement="fs3", mask=None, impostor_stats=None, **cfg):
    sub = _sub()
    return score(
        _state(),
        sub,
        {c: float(sub[i]) for i, c in enumerate(ALL_FEATURE_CODES)},
        submission_id="s1",
        impostor_stats=impostor_stats,
        unmeasured_mask=mask,
        scoring_config=ScoringConfig(measurement=measurement, **cfg),
    )


@pytest.fixture
def no_families(monkeypatch):
    """score() with the family step turned into identity: what fs3 scored
    before this change."""
    monkeypatch.setattr(scoring, "apply_families", lambda w, active: w)


@pytest.fixture
def spy(monkeypatch):
    calls = []
    real = families_fs3.apply_families

    def _spy(w, active):
        calls.append(np.array(active))
        return real(w, active)

    monkeypatch.setattr(scoring, "apply_families", _spy)
    return calls


@pytest.mark.parametrize("measurement", _OTHER_IDS)
def test_not_fs3_is_byte_identical_and_never_reweights(spy, measurement):
    got = _score(measurement)
    assert spy == []
    ref = score(
        _state(),
        _sub(),
        {c: float(_sub()[i]) for i, c in enumerate(ALL_FEATURE_CODES)},
        submission_id="s1",
        scoring_config=ScoringConfig(),
    )
    np.testing.assert_equal(dataclasses.asdict(got), dataclasses.asdict(ref))


@pytest.mark.parametrize("measurement", _FS3_IDS)
def test_fs3_counts_the_family_once(measurement, spy):
    on = _score(measurement)
    assert len(spy) == 1
    # Same z, only the weights differ: the score moves.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(scoring, "apply_families", lambda w, active: w)
        before = _score(measurement)
    assert on.authorship.deviation_score != before.authorship.deviation_score


def test_masked_member_under_fs3_leaves_the_weights_alone(no_families):
    mask = np.zeros(FEATURE_DIM, dtype=bool)
    mask[_CDM] = True
    before = _score("fs3", mask=mask, opportunity_mask="on")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(scoring, "apply_families", families_fs3.apply_families)
        after = _score("fs3", mask=mask, opportunity_mask="on")
    np.testing.assert_equal(dataclasses.asdict(after), dataclasses.asdict(before))


def test_opportunity_shadow_preview_equals_on_under_fs3():
    """The member left out under "on" makes k = 1 there, so the preview must
    use the narrowed set too (and differs from the live shadow score)."""
    mask = np.zeros(FEATURE_DIM, dtype=bool)
    mask[_CDM] = True
    shadow = _score("fs3", mask=mask, opportunity_mask="shadow")
    on = _score("fs3", mask=mask, opportunity_mask="on")
    assert shadow.opportunity_deviation_preview == pytest.approx(
        on.authorship.deviation_score, abs=1e-12
    )


def _stats(seed=7):
    rng = np.random.default_rng(seed)
    return np.full(FEATURE_DIM, 0.5), rng.uniform(0.03, 0.20, FEATURE_DIM)


@pytest.mark.parametrize("length_adaptive", [False, True])
def test_characteristic_shadow_preview_equals_on_under_fs3(length_adaptive):
    kw = dict(impostor_stats=_stats(), length_adaptive_weights=length_adaptive)
    shadow = _score("fs3", characteristic_weights="shadow", **kw)
    on = _score("fs3", characteristic_weights="on", **kw)
    assert on.characteristic_weighting_applied
    assert shadow.characteristic_deviation_preview == pytest.approx(
        on.authorship.deviation_score, abs=1e-12
    )


def test_opportunity_preview_with_characteristic_on_under_fs3():
    mask = np.zeros(FEATURE_DIM, dtype=bool)
    mask[_CDM] = True
    kw = dict(impostor_stats=_stats(), mask=mask, characteristic_weights="on")
    shadow = _score("fs3", opportunity_mask="shadow", **kw)
    on = _score("fs3", opportunity_mask="on", **kw)
    assert shadow.opportunity_deviation_preview == pytest.approx(
        on.authorship.deviation_score, abs=1e-12
    )


def test_typicality_is_withheld_when_the_family_is_reweighted():
    """loo_distances are computed under the unweighted reference."""
    v1 = _score("v1", typicality_scoring_enabled=True)
    fs3 = _score("fs3", typicality_scoring_enabled=True)
    assert v1.typicality_n > 0
    assert fs3.typicality_p_far is None
    assert fs3.typicality_n == 0
