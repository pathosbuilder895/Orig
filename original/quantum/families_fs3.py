"""Habit families counted once in the score, under FEATURE_SET=3 ("fs3") only.

``deviation_score`` is ``tanh(rms_z / D)`` with ``rms_z`` a weighted RMS of
per-feature z (``scoring._rms_z_from_z``); nothing decorrelates the features.
When several habits are, within one writer, mostly the same signal, a paper
that moves that one signal moves all of them, and the signal enters the score
once per member. The 2026-12-10 habit audit found sentence length doing this:
a 411-word paper averaging 8.7 words per sentence, against past papers near
35, moved about six habits that all follow sentence length.

Under fs3 the audit's counting fixes already took most of that family apart
(sentence-length variation set aside, burstiness a coefficient of variation,
subordination and pronoun density per 100 words). What remains was measured
on 2026-12-10 over 432 documents by 43 writers (a sample drawn from
validation/corpus/, validation/public_authors/ and
validation/habit_accuracy/corpus_fresh12/; published prose, synthetic
seminary papers and AI text, not student writing): within-writer Pearson r
with ``mean_sentence_length`` of each measurement's 0-1 value, a habit
belonging to the family at ``|r| >= 0.5``.
Two qualify: ``mean_sentence_length`` itself and ``clause_depth_mean``
(r = +0.66). The next is ``passive_voice_ratio`` at +0.44.

``family_weight_factor`` scales the weight of each family member by
``1 / sqrt(k)``, k being the members still compared for this paper (in the
``active`` set the caller passes, so a member left out of the comparison
does not count), then rescales every active weight by one constant so the
sum of squared weights over the active set is what it was. Like
``CHARACTERISTIC_WEIGHTS`` (``scoring._characteristic_weight_factor``) it
redistributes weight and does not shrink ``rms_z`` on average: a plain
down-weighting would lower every fs3 score, and the mean-1.0 normalisation
recorded at ``LENGTH_WEIGHT_SCHEDULE`` in ``constants.py`` shows how such a
shift moves every action.
"""

from __future__ import annotations

import numpy as np

from ..constants import ALL_FEATURE_CODES, FEATURE_DIM

#: Habit families, each counted once. Membership is the measured one above;
#: re-measure before adding a member.
FAMILIES: dict[str, tuple[str, ...]] = {
    "sentence_length": ("mean_sentence_length", "clause_depth_mean"),
}

_FAMILY_INDICES: tuple[np.ndarray, ...] = tuple(
    np.array([ALL_FEATURE_CODES.index(c) for c in members], dtype=np.intp)
    for members in FAMILIES.values()
)


def family_weight_factor(base_weight_vec: np.ndarray, active: np.ndarray) -> np.ndarray | None:
    """Per-feature multiplier for ``base_weight_vec``, or None to change nothing.

    None when no family has two or more members in ``active`` (one member is
    already counted once), or when the active weights are degenerate
    (``sum(w**2) == 0`` before or after), so the caller can skip the multiply
    and stay bit-for-bit what it was. Inactive features keep exactly 1.0.
    """
    active = np.asarray(active, dtype=bool)
    base = np.asarray(base_weight_vec, dtype=np.float64)
    factor = np.ones(FEATURE_DIM, dtype=np.float64)
    changed = False
    for idx in _FAMILY_INDICES:
        members = idx[active[idx]]
        if len(members) >= 2:
            factor[members] = 1.0 / np.sqrt(len(members))
            changed = True
    if not changed:
        return None
    numer = float(np.sum(base[active] ** 2))
    denom = float(np.sum((base[active] * factor[active]) ** 2))
    if numer <= 0.0 or denom <= 0.0:
        return None
    factor[active] *= float(np.sqrt(numer / denom))
    return factor


def apply_families(weight_vec: np.ndarray, active: np.ndarray) -> np.ndarray:
    """``weight_vec`` with the families counted once over ``active``, or
    ``weight_vec`` itself (the same object) when ``family_weight_factor``
    changes nothing."""
    factor = family_weight_factor(weight_vec, active)
    return weight_vec if factor is None else weight_vec * factor
