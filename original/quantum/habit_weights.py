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

The committed references are built by ``validation/habit_weights/build.py``
from published writers, crowd-sourced modern writers, synthetic and
public-domain theology writers and Claude-written papers, one per
measurement family: ``original/data/habit_reference_v1.json`` for the
default measurement and ``original/data/habit_reference_fs3_v1.json`` for
FEATURE_SET=3. A score's measurement id picks its family by its feature set
(``reference_family``): the splitter, paragraph and quote bits change which
words are measured, not what a habit counts, so ``fs3+matter+para+quote``
reads the fs3 reference and ``matter`` the v1 one; FEATURE_SET=2 has no
reference and abstains. None of it is student writing.
"""

from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..constants import ALL_FEATURE_CODES, FEATURE_DIM
from ..features.feature_flags import MEASUREMENTS

log = logging.getLogger(__name__)

FACTOR_MIN = 0.25
FACTOR_MAX = 2.0
_VAR_FLOOR = 1e-6
GROUPS = ("general", "theology", "ai")

_DATA = Path(__file__).resolve().parents[1] / "data"
REFERENCE_PATH = _DATA / "habit_reference_v1.json"
#: One reference per measurement family (``reference_family``).
REFERENCE_PATHS = {"v1": REFERENCE_PATH, "fs3": _DATA / "habit_reference_fs3_v1.json"}
#: The name the report-only reading gives each family's reference.
REFERENCE_NAMES = {"v1": "habit_reference_v1", "fs3": "habit_reference_fs3_v1"}
_FAMILY_OF_FEATURE_SET = {1: "v1", 3: "fs3"}


def reference_family(measurement: str) -> str | None:
    """The reference family a measurement id reads: its feature set's
    (``v1`` for FEATURE_SET=1 ids, ``fs3`` for FEATURE_SET=3 ids), whatever
    its splitter, paragraph and quote bits say. None (abstain) for
    FEATURE_SET=2 ids and unknown ids."""
    key = MEASUREMENTS.get(measurement)
    return None if key is None else _FAMILY_OF_FEATURE_SET.get(key[0])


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


def _masked_writer_stats(
    X: np.ndarray, writers: np.ndarray, M: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """``_writer_stats`` with the entries ``M`` marks (unmeasured) left out.

    Per habit: writer means over the papers that measured it (NaN for a
    writer with none), pooled within variance over those papers, and the
    harmonic mean papers per writer and the number of writers among those
    with at least one measured paper. Returns (means, within, n_h, n_w),
    the last two per habit."""
    names = sorted(set(writers.tolist()))
    D = X.shape[1]
    means, ss, dof, inv, n_w = [], np.zeros(D), np.zeros(D), np.zeros(D), np.zeros(D)
    for w in names:
        rows, ok = X[writers == w], ~M[writers == w]
        c = ok.sum(axis=0)
        m = np.where(c > 0, (rows * ok).sum(axis=0) / np.maximum(c, 1), np.nan)
        means.append(m)
        ss += (((rows - np.nan_to_num(m)) ** 2) * ok).sum(axis=0)
        dof += np.maximum(c - 1, 0)
        inv += np.where(c > 0, 1.0 / np.maximum(c, 1), 0.0)
        n_w += c > 0
    within = ss / np.maximum(dof, 1)
    n_h = np.where(inv > 0, n_w / np.where(inv > 0, inv, 1.0), 1.0)
    return np.vstack(means), within, n_h, n_w


def _masked_between(means: np.ndarray, within: np.ndarray, n_h: np.ndarray, n_w: np.ndarray):
    """Between-writer variance component per habit; 0 below two writers."""
    ok = n_w >= 2
    var = np.zeros(means.shape[1])
    if ok.any():
        var[ok] = np.nanvar(means[:, ok], axis=0, ddof=1)
    return np.where(ok, np.maximum(var - within / n_h, 0.0), 0.0)


def _fit_reference_masked(X, writers, groups, cohorts, M) -> dict:
    """``fit_reference`` for a measurement whose papers say which habits they
    could not measure (FEATURE_SET=3): each such entry is a placeholder (the
    bounds midpoint), not a measurement, so it is left out of every mean and
    spread here, as the score route leaves it out of a student's."""
    human = groups != "ai"
    counts = {w: int((writers == w).sum()) for w in set(writers[human].tolist())}
    keep = human & np.array([counts.get(w, 0) >= 2 for w in writers])
    wm, within, n_h, n_w = _masked_writer_stats(X[keep], writers[keep], M[keep])
    if cohorts is None:
        between = _masked_between(wm, within, n_h, n_w)
    else:
        cohorts = np.asarray(cohorts).astype(str)
        acc, wsum = np.zeros(X.shape[1]), np.zeros(X.shape[1])
        for c in sorted(set(cohorts[keep].tolist())):
            sel = keep & (cohorts == c)
            if len(set(writers[sel].tolist())) < 2:
                continue
            cm, cw, cn, cnw = _masked_writer_stats(X[sel], writers[sel], M[sel])
            weight = np.maximum(cnw - 1, 0)
            acc += weight * _masked_between(cm, cw, cn, cnw)
            wsum += weight
        between = acc / np.maximum(wsum, 1)
    ref = {
        "codes": list(ALL_FEATURE_CODES),
        "n_writers": len(set(writers[keep].tolist())),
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
            ok = ~M[sel]
            c = ok.sum(axis=0)
            mean = np.where(c > 0, (X[sel] * ok).sum(axis=0) / np.maximum(c, 1), 0.5)
            var = (((X[sel] - mean) ** 2) * ok).sum(axis=0) / np.maximum(c - 1, 1)
            ref["groups"][g] = {
                "n_writers": None,
                "n_documents": int(sel.sum()),
                "mean": mean.tolist(),
                "spread": np.sqrt(var).tolist() if sel.sum() > 1 else None,
            }
            continue
        gm, _, _, gn = _masked_writer_stats(X[sel], writers[sel], M[sel])
        mean = np.where(gn > 0, np.nanmean(np.where(gn > 0, gm, 0.0), axis=0), 0.5)
        spread = np.zeros(X.shape[1])
        two = gn >= 2
        if two.any():
            spread[two] = np.nanstd(gm[:, two], axis=0, ddof=1)
        ref["groups"][g] = {
            "n_writers": len(set(writers[sel].tolist())),
            "n_documents": int(sel.sum()),
            "mean": mean.tolist(),
            "spread": spread.tolist(),
        }
    return ref


def fit_reference(
    X: np.ndarray,
    writers: np.ndarray,
    groups: np.ndarray,
    cohorts: np.ndarray | None = None,
    unmeasured: np.ndarray | None = None,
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

    ``unmeasured`` (bool, same shape as ``X``, True = the paper gave that
    habit nothing to measure): FEATURE_SET=3 papers carry it; those entries
    are left out of every statistic (``_fit_reference_masked``). None keeps
    exactly the computation the v1 reference was built with.
    """
    X = np.asarray(X, dtype=np.float64)
    writers = np.asarray(writers).astype(str)
    groups = np.asarray(groups).astype(str)
    if unmeasured is not None:
        mask = np.asarray(unmeasured, dtype=bool)
        return _fit_reference_masked(X, writers, groups, cohorts, mask)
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


def _stale(ref: dict, named_by_hand: bool) -> bool:
    """True when an fs3 reference was built on other counting rules or other
    bounds than today's, so its spreads describe habits counted differently.
    A file named by ``HABIT_REFERENCE_PATH`` (the studies fit one on the spot)
    may leave them out; the committed file may not."""
    from ..features import norm_v3, text_rules

    said = ref.get("provenance") or {}
    for key, today in (
        ("rules_version", text_rules.RULES_VERSION),
        ("bounds_digest", norm_v3.bounds_digest()),
    ):
        built = said.get(key)
        if built != today and not (built is None and named_by_hand):
            _warn_stale(key, str(built), str(today))
            return True
    return False


@lru_cache(maxsize=8)  # once per mismatch, not once per score
def _warn_stale(key: str, built: str, today: str) -> None:
    log.warning(
        "The fs3 habit reference is not used: its %s is %s and today's is %s. "
        "HABIT_WEIGHTS has no effect on fs3 scores until you rebuild it "
        "(validation/habit_weights/build.py).",
        key,
        built,
        today,
    )


def load_reference(measurement: str = "v1") -> dict | None:
    """The committed reference for ``measurement``'s family
    (``reference_family``), or None (fail closed) if the family has none, or
    the file is missing, malformed, does not match the current habit list,
    was measured for another family, or (fs3) was built on other counting
    rules or bounds than today's (``_stale``). ``HABIT_REFERENCE_PATH`` replaces
    the file for every family; it is then used only for the family its
    ``measurement`` field names."""
    family = reference_family(measurement)
    if family is None:
        return None
    named = os.environ.get("HABIT_REFERENCE_PATH", "")
    ref = _load(named or str(REFERENCE_PATHS[family]))
    if ref is None or ref.get("measurement", "v1") != family:
        return None
    if family == "fs3" and _stale(ref, bool(named)):
        return None
    return ref


def habit_weight_factor(measurement: str = "v1") -> np.ndarray | None:
    """The per-habit factor, or None (the caller then changes nothing) when
    the measurement's family has no reference, the reference is missing or
    bad, or anything goes wrong."""
    try:
        ref = load_reference(measurement)
        if ref is None:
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
    measurement: str = "v1",
) -> dict | None:
    """Report-only: on the habits that tell writers apart best, is this
    paper nearer the student's own papers, the usual values of general or
    theology writers, or AI-written papers?

    For each of the ``top_k`` best-separating habits being compared, the
    paper's distance to the student's mean and to each reference group's
    mean is measured in units of the student's own spread, and the nearest
    one is counted. Never changes a score. None when the reference is
    missing. ``measurement`` picks the reference when ``ref`` is not given.
    """
    ref = ref if ref is not None else load_reference(measurement)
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
        "reference": REFERENCE_NAMES.get(ref.get("measurement", "v1"), "habit_reference_v1"),
    }
