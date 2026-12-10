"""Weight each habit by how well it tells writers apart (HABIT_WEIGHTS).

Plain version, for a teacher: some habits differ a lot from one writer to
the next and little between papers by the same writer (how often someone
uses dashes, say). Those are good evidence of who wrote a paper. Others move
about as much between one writer's own papers as between different writers,
or are shared by everyone writing in the same kind of paper (passive voice
in theology papers). Those are weak evidence. Today every habit in a group
counts the same. This module gives each habit a weight from measured data:
how much writers differ on it, compared with how much one writer's own
papers differ.

Technical version. For each habit i, over a reference set of writers:

* ``within_var[i]``: pooled variance of a writer's papers around that
  writer's own mean;
* ``between_var[i]``: variance of the writer means, less the share of it the
  within variance explains (``within_var / n``, n the harmonic mean of papers
  per writer), floored at 0: the one-way ANOVA variance component;
* ``r[i] = between_var / within_var``.

``score()`` adds ``w[i]**2 * z[i]**2`` with z the paper's distance from the
student's mean in units of the student's spread. If z is N(0, 1) for the
student's own paper and N(0, 1 + r) for another writer's, the log-likelihood
ratio per habit is ``0.5 * z**2 * r / (1 + r)`` plus a constant, so the
weight on ``z**2`` that best separates the two is ``r / (1 + r)``:
``factor = sqrt(r / (1 + r))``. Factors are divided by their median over
measured habits and clipped to ``[FACTOR_MIN, FACTOR_MAX]``, and the score
route then rescales the weight vector so the sum of squared weights over the
habits being compared is unchanged (the rule ``CHARACTERISTIC_WEIGHTS`` and
``families_fs3`` follow): the weights are moved between habits, the overall
size of the score is not.

The same reference also stores, per group of writers ("general",
"theology", "ai"), each habit's mean and between-writer spread. Those feed
two report-only readings that never change a score:
``genre_distinctness_factor`` (how far a student sits from their genre's
norm on each habit) and ``reference_reading`` (whether a paper sits nearer
the student, the genre norm or AI-written papers on the habits that count).

The committed reference (``original/data/habit_reference_v1.json``) is built
by ``validation/habit_weights/build.py`` from published writers, crowd-sourced
modern writers, synthetic and public-domain theology writers and Claude-written
papers. None of it is student writing.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..constants import ALL_FEATURE_CODES, FEATURE_DIM

FACTOR_MIN = 0.25
FACTOR_MAX = 2.0
_VAR_FLOOR = 1e-6
GROUPS = ("general", "theology", "ai")

REFERENCE_PATH = Path(__file__).resolve().parents[1] / "data" / "habit_reference_v1.json"


def _writer_stats(X: np.ndarray, writers: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, int]:
    """(writer means, pooled within variance, harmonic mean papers/writer, n writers)."""
    names = sorted(set(writers.tolist()))
    means, ss, dof, counts = [], np.zeros(X.shape[1]), 0, []
    for w in names:
        rows = X[writers == w]
        m = rows.mean(axis=0)
        means.append(m)
        ss += ((rows - m) ** 2).sum(axis=0)
        dof += len(rows) - 1
        counts.append(len(rows))
    within = ss / max(dof, 1)
    n_h = len(counts) / float(np.sum(1.0 / np.asarray(counts, dtype=float)))
    return np.vstack(means), within, n_h, len(names)


def fit_reference(
    X: np.ndarray, writers: np.ndarray, groups: np.ndarray, cohorts: np.ndarray | None = None
) -> dict:
    """Reference statistics from documents ``X`` (n, FEATURE_DIM).

    Separation (``r``) is fitted over every human writer (group != "ai")
    with at least 2 papers. Per-group means and spreads are kept for each
    group present. AI papers form one group, not one writer each.

    ``cohorts`` (one label per document, e.g. one source of writers):
    when given, the between-writer variance is measured inside each cohort
    and pooled (weighted by writers less one), so a habit that differs
    between whole sources of writing, rather than between writers of one
    source, does not count as telling writers apart. A class of students
    writing the same assignment is one cohort.
    """
    X = np.asarray(X, dtype=np.float64)
    writers = np.asarray(writers).astype(str)
    groups = np.asarray(groups).astype(str)
    human = groups != "ai"
    counts = {w: int((writers == w).sum()) for w in set(writers[human].tolist())}
    keep = human & np.array([counts.get(w, 0) >= 2 for w in writers])
    wm, within, n_h, n_w = _writer_stats(X[keep], writers[keep])
    if cohorts is None:
        between = np.maximum(wm.var(axis=0, ddof=1) - within / n_h, 0.0)
    else:
        cohorts = np.asarray(cohorts).astype(str)
        acc, wsum = np.zeros(X.shape[1]), 0
        for c in sorted(set(cohorts[keep].tolist())):
            sel = keep & (cohorts == c)
            if len(set(writers[sel].tolist())) < 2:
                continue
            cm, cw, cn, cnw = _writer_stats(X[sel], writers[sel])
            acc += (cnw - 1) * np.maximum(cm.var(axis=0, ddof=1) - cw / cn, 0.0)
            wsum += cnw - 1
        between = acc / max(wsum, 1)
    ref = {
        "codes": list(ALL_FEATURE_CODES),
        "n_writers": n_w,
        "n_documents": int(keep.sum()),
        "within_var": within.tolist(),
        "between_var": between.tolist(),
        "groups": {},
    }
    for g in GROUPS:
        sel = groups == g
        if not sel.any():
            continue
        if g == "ai":
            ref["groups"][g] = {
                "n_writers": None,
                "n_documents": int(sel.sum()),
                "mean": X[sel].mean(axis=0).tolist(),
                "spread": X[sel].std(axis=0, ddof=1).tolist() if sel.sum() > 1 else None,
            }
            continue
        gm, gwithin, _, gn = _writer_stats(X[sel], writers[sel])
        ref["groups"][g] = {
            "n_writers": gn,
            "n_documents": int(sel.sum()),
            "mean": gm.mean(axis=0).tolist(),
            "spread": (gm.std(axis=0, ddof=1) if gn > 1 else np.zeros(X.shape[1])).tolist(),
        }
    return ref


def _median_clip(raw: np.ndarray, measured: np.ndarray) -> np.ndarray:
    out = np.ones(FEATURE_DIM, dtype=np.float64)
    if not measured.any():
        return out
    med = float(np.median(raw[measured]))
    if med <= 0:
        return out
    out[measured] = np.clip(raw[measured] / med, FACTOR_MIN, FACTOR_MAX)
    return out


def discrimination_factor(ref: dict) -> np.ndarray:
    """Per-habit multiplier ``sqrt(r/(1+r))``, median 1, clipped.

    Habits with no measured spread at all (constant placeholders, such as
    the disabled keystroke and uniformity groups) keep exactly 1.0; they are
    not in any comparison anyway.
    """
    within = np.asarray(ref["within_var"], dtype=np.float64)
    between = np.asarray(ref["between_var"], dtype=np.float64)
    measured = (within > _VAR_FLOOR) | (between > _VAR_FLOOR)
    r = between / np.maximum(within, _VAR_FLOOR)
    raw = np.sqrt(r / (1.0 + r))
    return _median_clip(raw, measured)


def genre_distinctness_factor(baseline_mean: np.ndarray, ref: dict, group: str) -> np.ndarray:
    """Per-habit multiplier for how far this student sits from the genre norm.

    ``d = (student mean - genre mean) / genre between-writer spread`` and the
    factor is ``sqrt(1 + d**2)``, median 1, clipped: a habit on which the
    student writes like everyone in their genre counts less, one on which
    they stand out counts more. Report-only today (see the study).
    """
    g = ref["groups"].get(group)
    if g is None:
        return np.ones(FEATURE_DIM, dtype=np.float64)
    spread = np.asarray(g["spread"], dtype=np.float64)
    measured = spread > np.sqrt(_VAR_FLOOR)
    d = np.zeros(FEATURE_DIM)
    d[measured] = (np.asarray(baseline_mean)[measured] - np.asarray(g["mean"])[measured]) / spread[
        measured
    ]
    return _median_clip(np.sqrt(1.0 + d**2), measured)


def preserve_sum_of_squares(
    base: np.ndarray, factor: np.ndarray, active: np.ndarray
) -> np.ndarray | None:
    """``base * factor`` rescaled so ``sum(w**2)`` over ``active`` equals the base's.

    None when nothing would change or the active weights are degenerate, so
    the caller can skip the multiply and stay bit-for-bit what it was.
    """
    active = np.asarray(active, dtype=bool)
    base = np.asarray(base, dtype=np.float64)
    if not active.any() or np.all(factor[active] == 1.0):
        return None
    numer = float(np.sum(base[active] ** 2))
    w = base * factor
    denom = float(np.sum(w[active] ** 2))
    if numer <= 0.0 or denom <= 0.0:
        return None
    out = base.copy()
    out[active] = w[active] * np.sqrt(numer / denom)
    return out


def _vector_ok(v: object, nonneg: bool) -> bool:
    if not isinstance(v, list) or len(v) != FEATURE_DIM:
        return False
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        return False
    a = np.asarray(v, dtype=np.float64)
    return bool(np.all(np.isfinite(a)) and (not nonneg or np.all(a >= 0)))


def _valid(ref: object) -> bool:
    if not isinstance(ref, dict) or ref.get("codes") != list(ALL_FEATURE_CODES):
        return False
    if not all(_vector_ok(ref.get(k), True) for k in ("within_var", "between_var")):
        return False
    groups = ref.get("groups")
    if not isinstance(groups, dict):
        return False
    for g in groups.values():
        if not isinstance(g, dict) or not _vector_ok(g.get("mean"), False):
            return False
        if g.get("spread") is not None and not _vector_ok(g.get("spread"), True):
            return False
    return True


@lru_cache(maxsize=4)
def _load(path: str) -> dict | None:
    try:
        ref = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return ref if _valid(ref) else None


def load_reference() -> dict | None:
    """The committed reference, or None (fail closed) if it is missing,
    malformed, or does not match the current habit list."""
    return _load(os.environ.get("HABIT_REFERENCE_PATH", "") or str(REFERENCE_PATH))


def habit_weight_factor(measurement: str = "v1") -> np.ndarray | None:
    """The per-habit factor, or None (the caller then changes nothing) when
    the reference is missing or bad, was measured with a different
    measurement than this score uses, or anything goes wrong."""
    try:
        ref = load_reference()
        if ref is None or ref.get("measurement", "v1") != measurement:
            return None
        f = discrimination_factor(ref)
        return f if np.all(np.isfinite(f)) else None
    except Exception:  # a weighting must never fail a request off would serve
        return None


def reference_reading(
    submission: np.ndarray,
    baseline_mean: np.ndarray,
    baseline_std: np.ndarray,
    active: np.ndarray,
    top_k: int = 20,
    ref: dict | None = None,
) -> dict | None:
    """Report-only: on the habits that tell writers apart best, is this
    paper nearer the student's own papers, the usual values of general or
    theology writers, or AI-written papers?

    For each of the ``top_k`` best-separating habits being compared, the
    paper's distance to the student's mean and to each reference group's
    mean is measured in units of the student's own spread, and the nearest
    one is counted. Never changes a score. None when the reference is
    missing.
    """
    ref = ref if ref is not None else load_reference()
    if ref is None:
        return None
    factor = discrimination_factor(ref)
    if not np.all(np.isfinite(factor)):
        return None
    active = np.asarray(active, dtype=bool)
    idx = [int(i) for i in np.argsort(-factor, kind="stable") if active[i]][:top_k]
    sigma = np.maximum(np.asarray(baseline_std, dtype=np.float64), 1e-3)
    sub = np.asarray(submission, dtype=np.float64)
    mu = np.asarray(baseline_mean, dtype=np.float64)
    groups = {
        g: np.asarray(ref["groups"][g]["mean"], dtype=np.float64)
        for g in GROUPS
        if g in ref.get("groups", {})
    }
    counts = {"student": 0, **{g: 0 for g in groups}}
    habits = []
    for i in idx:
        dist = {"student": float(abs(sub[i] - mu[i]) / sigma[i])}
        for g, m in groups.items():
            dist[g] = float(abs(sub[i] - m[i]) / sigma[i])
        nearest = min(dist, key=dist.get)
        counts[nearest] += 1
        habits.append(
            {
                "code": ALL_FEATURE_CODES[i],
                "weight": round(float(factor[i]), 3),
                "nearest": nearest,
                "distance": {k: round(v, 3) for k, v in dist.items()},
            }
        )
    return {
        "habits_compared": len(idx),
        "nearest_counts": counts,
        "habits": habits,
        "reference": "habit_reference_v1",
    }
