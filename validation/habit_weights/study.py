"""Does weighting habits by how well they tell writers apart help?

    .venv/bin/python -m validation.habit_weights.study [--vectors vectors_v1.npz]

Reads the vectors written by ``extract.py`` (writers declared in pools.py).
Nothing here is a hold-out: the human writers are split in two by a hash of
their name, weights are fitted on one half and tested on the other, then the
halves swap. Every number in the report comes from writers the weights were
not fitted on.

Arms (each one a weight vector handed to ``quantum.score`` as
``adaptive_weights``, everything else the pilot default):

* ``tier``: the shipped tier weights (what the pilot uses today).
* ``fisher``: tier weights times the per-habit separation factor, with
  writers of every source pooled.
* ``fisher_cohort``: the same, with the between-writer spread measured
  inside each source of writers and pooled (what ships).
* ``genre``: tier weights times a per-student factor for how far the student
  sits from the genre norm on each habit (theology writers against the
  theology reference, others against the general one).
* ``fisher+genre``: both.

Trials per test writer: 3 past papers, up to 3 of their other papers
(honest), 3 papers by other writers of the same source and half ("other":
crowd-sourced modern writers, published writers, or theology writers, the
classroom case), 3 by writers of another source ("cross"), and up to 3
AI-written papers from the test half of the AI papers ("ai").
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from original.quantum.habit_weights import (
    discrimination_factor,
    fit_reference,
    genre_distinctness_factor,
    preserve_sum_of_squares,
    reference_reading,
)
from original.quantum.scoring import _TIER_WEIGHT_VECTOR, ScoringConfig
from original.quantum.scoring import score as quantum_score
from original.quantum.state import BaselineSample, StudentState
from validation.short_regime.stats import auc

HERE = Path(__file__).resolve().parent
N_BASE = 3
N_PROBE = 3


def _h(s: str) -> int:
    return int(hashlib.sha256(s.encode()).hexdigest(), 16)


def load(path: Path):
    z = np.load(path)
    return z["writer"], z["group"], z["path"], z["words"], z["X"]


def _state(name: str, X: np.ndarray) -> StudentState:
    st = StudentState(student_id=f"hw:{name}")
    for i, v in enumerate(X):
        st.add_sample(BaselineSample(text="", vector=v, provenance="verified",
                                     auth_weight=1.0, assignment=f"a{i}"))
    return st


def _score(st: StudentState, v: np.ndarray, w: np.ndarray, words: int) -> float:
    fd = dict(zip(ALL_FEATURE_CODES, v.tolist()))
    r = quantum_score(state=st, submission_vector=v, feature_dict=fd, n_tokens=int(words),
                      adaptive_weights=w, scoring_config=ScoringConfig())
    return float(r.authorship.deviation_score)


def _pick(rng_key: str, items: list, k: int) -> list:
    return sorted(items, key=lambda x: _h(f"{rng_key}:{x}"))[:k]


def run(vectors: Path) -> dict:
    writer, group, path, words, X = load(vectors)
    human = sorted({w for w, g in zip(writer, group) if g != "ai"})
    by_w: dict[str, list[int]] = defaultdict(list)
    for i, w in enumerate(writer):
        by_w[w].append(i)
    ai_idx = by_w["ai"]
    gof = {w: group[by_w[w][0]] for w in human}
    cohort_of = {w: ("theology" if gof[w] == "theology" else ("crowd" if w.startswith("rj_") else "published"))
                 for w in human}
    cohort_of["ai"] = "ai"
    cohorts = np.array([cohort_of[w] for w in writer])
    fold = {w: _h(f"fold:{w}") % 2 for w in human}

    arms = ("tier", "fisher", "fisher_cohort", "genre", "fisher+genre")
    trials: list[dict] = []
    weights_by_fold = {}
    for test_fold in (0, 1):
        fit = [w for w in human if fold[w] != test_fold]
        test = [w for w in human if fold[w] == test_fold and len(by_w[w]) >= N_BASE + 1]
        ai_fit = [i for i in ai_idx if _h(f"aifold:{path[i]}") % 2 != test_fold]
        ai_test = [i for i in ai_idx if _h(f"aifold:{path[i]}") % 2 == test_fold]
        fit_rows = [i for w in fit for i in by_w[w]] + ai_fit
        ref = fit_reference(X[fit_rows], writer[fit_rows], group[fit_rows])
        dfac = discrimination_factor(ref)
        ref_c = fit_reference(X[fit_rows], writer[fit_rows], group[fit_rows], cohorts[fit_rows])
        cfac = discrimination_factor(ref_c)
        weights_by_fold[test_fold] = dfac
        for w in test:
            rows = sorted(by_w[w], key=lambda i: path[i])
            base, probes = rows[:N_BASE], rows[N_BASE:N_BASE + N_PROBE]
            st = _state(w, X[base])
            g = "theology" if gof[w] == "theology" else "general"
            gfac = genre_distinctness_factor(st.baseline_mean, ref, g)
            act = st.active_feature_mask
            T = _TIER_WEIGHT_VECTOR

            def _w(f: np.ndarray) -> np.ndarray:
                out = preserve_sum_of_squares(T, f, act)
                return T if out is None else out

            wv = {"tier": T, "fisher": _w(dfac), "fisher_cohort": _w(cfac), "genre": _w(gfac),
                  "fisher+genre": _w(dfac * gfac)}
            others = [o for o in test if o != w]
            same = [o for o in others if cohort_of[o] == cohort_of[w]]
            cross = [o for o in others if cohort_of[o] != cohort_of[w]]
            kinds = [("honest", probes)]
            # "other": another writer of the same source (the classroom case:
            # same kind of writing). "cross": another source entirely.
            kinds.append(("other", [by_w[o][_h(f"{w}:{o}") % len(by_w[o])]
                                    for o in _pick(w, same, N_PROBE)]))
            kinds.append(("cross", [by_w[o][_h(f"c{w}:{o}") % len(by_w[o])]
                                    for o in _pick("c" + w, cross, N_PROBE)]))
            kinds.append(("ai", _pick("ai" + w, ai_test, N_PROBE)))
            for kind, idxs in kinds:
                for i in idxs:
                    t = {"writer": w, "writer_genre": g, "kind": kind, "fold": test_fold}
                    for a in arms:
                        t[a] = _score(st, X[i], wv[a], words[i])
                    rd = reference_reading(X[i], st.baseline_mean, st.baseline_std,
                                           st.active_feature_mask, ref=ref_c)
                    n = max(rd["habits_compared"], 1)
                    t["near_ai"] = rd["nearest_counts"]["ai"] / n
                    t["near_genre"] = (rd["nearest_counts"].get("general", 0)
                                       + rd["nearest_counts"].get("theology", 0)) / n
                    t["near_student"] = rd["nearest_counts"]["student"] / n
                    trials.append(t)

    def rates(sel: list[dict], arm: str) -> dict:
        hon = [t[arm] for t in sel if t["kind"] == "honest"]
        out = {"n_honest": len(hon),
               "honest_monitor_plus": float(np.mean([d >= 0.40 for d in hon])) if hon else None,
               "honest_conversation_plus": float(np.mean([d >= 0.60 for d in hon])) if hon else None}
        for kind in ("other", "cross", "ai"):
            neg = [t[arm] for t in sel if t["kind"] == kind]
            if not neg or not hon:
                continue
            out[f"n_{kind}"] = len(neg)
            out[f"auc_{kind}"] = float(auc(hon, neg))
            out[f"{kind}_caught_conversation_plus"] = float(np.mean([d >= 0.60 for d in neg]))
        return out

    report = {"vectors": vectors.name, "n_trials": len(trials), "arms": {}}
    for a in arms:
        report["arms"][a] = {
            "all": rates(trials, a),
            "theology_writers": rates([t for t in trials if t["writer_genre"] == "theology"], a),
        }
    # Report-only reading: share of the top habits on which the paper sits
    # nearer AI papers (or the genre norm) than the student's own mean.
    hon = [t for t in trials if t["kind"] == "honest"]
    report["reading"] = {}
    for kind in ("other", "cross", "ai"):
        neg = [t for t in trials if t["kind"] == kind]
        report["reading"][kind] = {
            f"auc_{m}": float(auc([t[m] for t in hon], [t[m] for t in neg]))
            for m in ("near_ai", "near_genre")
        } | {"auc_not_near_student": float(auc([-t["near_student"] for t in hon],
                                              [-t["near_student"] for t in neg]))}
    report["reading"]["mean_share"] = {
        kind: {m: float(np.mean([t[m] for t in trials if t["kind"] == kind]))
               for m in ("near_student", "near_genre", "near_ai")}
        for kind in ("honest", "other", "cross", "ai")}
    report["arms_by_cohort"] = {
        c: {a: rates([t for t in trials if cohort_of[t["writer"]] == c], a) for a in arms}
        for c in ("crowd", "published", "theology")}
    # Writer-level bootstrap of the AUC gain, fisher vs tier, other-writer trials.
    ws = sorted({t["writer"] for t in trials})
    rng = np.random.default_rng(20261210)
    by = defaultdict(list)
    for t in trials:
        by[t["writer"]].append(t)
    boots = [[t for w in rng.choice(ws, len(ws)) for t in by[w]] for _ in range(500)]
    report["auc_gain_vs_tier_95ci"] = {}
    for arm in ("fisher", "fisher_cohort"):
        for kind in ("other", "cross", "ai"):
            gains = []
            for samp in boots:
                hon = [t for t in samp if t["kind"] == "honest"]
                neg = [t for t in samp if t["kind"] == kind]
                if hon and neg:
                    gains.append(auc([t[arm] for t in hon], [t[arm] for t in neg])
                                 - auc([t["tier"] for t in hon], [t["tier"] for t in neg]))
            report["auc_gain_vs_tier_95ci"][f"{arm}:{kind}"] = [
                round(float(np.percentile(gains, 2.5)), 4), round(float(np.percentile(gains, 97.5)), 4)]
    top = np.argsort(-weights_by_fold[0])
    report["fold0_top_habits"] = [(ALL_FEATURE_CODES[i], round(float(weights_by_fold[0][i]), 3))
                                  for i in top[:12]]
    report["fold0_bottom_habits"] = [(ALL_FEATURE_CODES[i], round(float(weights_by_fold[0][i]), 3))
                                     for i in top[::-1][:12] if weights_by_fold[0][i] > 0]
    report["n_writers_tested"] = len(ws)
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vectors", default="vectors_v1.npz")
    a = ap.parse_args()
    rep = run(HERE / a.vectors)
    out = HERE / f"report_{a.vectors.replace('vectors_', '').replace('.npz', '')}.json"
    out.write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps(rep, indent=2))
    assert FEATURE_DIM == len(ALL_FEATURE_CODES)


if __name__ == "__main__":
    main()
