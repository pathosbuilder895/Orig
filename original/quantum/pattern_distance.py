"""Read a paper by the pattern of its habits (PATTERN_DISTANCE).

Plain version, for a teacher: today Original adds up how far each habit of
the new paper moved from the student's past papers. A short paper, or a
paper on a new topic, moves many habits a little whoever wrote it, and those
small moves add up. Research on telling writers apart (Evert et al. 2017)
found that the **pattern** works better: which habits a writer uses more
than most writers and which less. This reading compares that pattern in the
new paper with the pattern in the past papers, and ignores how strongly the
paper differs overall. Habits that stay steady on short papers and across
kinds of writing count more (``original/steady_habits.py``).

Technical version. Each paper's habits become z-scores against a fixed
population of writers (``original/data/pattern_distance_v1.json``: per-habit
mean and spread, floored at 0.005), multiplied by the weights ``score()``
already uses for the comparison, further multiplied by the steadiness factor
with the sum of squared weights over the compared habits kept (the
``HABIT_WEIGHTS`` rule), over ``score()``'s active set. The distance is
1 - cosine between the new paper's profile and the mean profile of the
student's contributing past papers (cosine Delta), so it runs from 0 to 2.

To keep every reader of ``deviation_score`` (the action bands, the plain
words, the 0-100 number) working unchanged, ``to_deviation_scale`` maps the
distance piecewise linearly so that the study's own cut points land on the
product's band edges (``ACTION_THRESHOLDS``): 0 -> 0, monitor -> 0.40,
schedule_conversation -> 0.60, escalate -> 0.75, 2 -> 1.

Evidence: ``validation/scoring_variants/`` (arm F), cut points chosen on the
G9P derivation writers for 5% of own papers at schedule_conversation or
above, tested once on the hold-out. Not student writing.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..constants import ACTION_THRESHOLDS, ALL_FEATURE_CODES, FEATURE_DIM

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "pattern_distance_v1.json"
MIN_PAST_PAPERS = 3
MAX_DISTANCE = 2.0
_CUT_KEYS = ("monitor", "schedule_conversation", "escalate")


def _vector_ok(v: object, positive: bool) -> bool:
    if not isinstance(v, list) or len(v) != FEATURE_DIM:
        return False
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        return False
    a = np.asarray(v, dtype=np.float64)
    return bool(np.all(np.isfinite(a)) and (not positive or np.all(a > 0)))


def _valid(ref: object) -> bool:
    if not isinstance(ref, dict) or ref.get("codes") != list(ALL_FEATURE_CODES):
        return False
    if not _vector_ok(ref.get("mean"), False) or not _vector_ok(ref.get("sd"), True):
        return False
    cuts = ref.get("cut_points")
    if not isinstance(cuts, dict):
        return False
    try:
        vals = [float(cuts[k]) for k in _CUT_KEYS]
    except (KeyError, TypeError, ValueError):
        return False
    return bool(0.0 < vals[0] < vals[1] < vals[2] < MAX_DISTANCE)


@lru_cache(maxsize=4)
def _load(path: str) -> dict | None:
    try:
        ref = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return ref if _valid(ref) else None


def load_reference(measurement: str = "v1") -> dict | None:
    """The committed reference, or None (fail closed) when it is missing,
    malformed, or was measured with another measurement than this score's.
    ``PATTERN_DISTANCE_PATH`` overrides the path (tests and studies)."""
    ref = _load(os.environ.get("PATTERN_DISTANCE_PATH", "") or str(DATA_PATH))
    if ref is None or ref.get("measurement", "v1") != measurement:
        return None
    return ref


def _steady_weights(weight_vec: np.ndarray, active: np.ndarray) -> np.ndarray:
    from ..steady_habits import steadiness_factor
    from .habit_weights import preserve_sum_of_squares

    f = steadiness_factor()
    if f is None:
        return weight_vec
    out = preserve_sum_of_squares(weight_vec, f, active)
    return weight_vec if out is None else out


def cosine_distance(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 1.0
    return float(np.clip(1.0 - float(np.dot(a, b)) / (na * nb), 0.0, MAX_DISTANCE))


def pattern_distance(
    submission_vector: np.ndarray,
    past_vectors: np.ndarray,
    weight_vec: np.ndarray,
    active: np.ndarray,
    ref: dict,
) -> float | None:
    """Cosine distance between the new paper's habit pattern and the mean
    pattern of the past papers, or None (abstain) with fewer than
    ``MIN_PAST_PAPERS`` past papers or nothing compared."""
    past = np.asarray(past_vectors, dtype=np.float64)
    if past.ndim != 2 or past.shape[0] < MIN_PAST_PAPERS or past.shape[1] != FEATURE_DIM:
        return None
    act = np.asarray(active, dtype=bool)
    if not act.any():
        return None
    mean = np.asarray(ref["mean"], dtype=np.float64)
    sd = np.asarray(ref["sd"], dtype=np.float64)
    w = _steady_weights(np.asarray(weight_vec, dtype=np.float64), act) * act
    sub = (np.asarray(submission_vector, dtype=np.float64) - mean) / sd * w
    base = (past - mean) / sd
    return cosine_distance(sub, base.mean(axis=0) * w)


def to_deviation_scale(d: float, ref: dict) -> float:
    """Map a pattern distance onto the deviation_score scale so the study's
    cut points land on the product's band edges."""
    c = ref["cut_points"]
    xs = [0.0, float(c["monitor"]), float(c["schedule_conversation"]), float(c["escalate"])]
    ys = [
        0.0,
        float(ACTION_THRESHOLDS["monitor"][0]),
        float(ACTION_THRESHOLDS["schedule_conversation"][0]),
        float(ACTION_THRESHOLDS["escalate"][0]),
    ]
    xs.append(MAX_DISTANCE)
    ys.append(1.0)
    return float(np.clip(np.interp(d, xs, ys), 0.0, 1.0))


# The product's bands, in the form scoring._recommend reads an override in.
# Under "on" the mapped score is read against these, ahead of an admin-tuned
# set (a tuned set was made on today's deviation_score, not on this scale).
PATTERN_ACTION_THRESHOLDS = {
    "no_action": float(ACTION_THRESHOLDS["no_action"][1]),
    "monitor": float(ACTION_THRESHOLDS["monitor"][1]),
    "escalate": float(ACTION_THRESHOLDS["escalate"][0]),
}
