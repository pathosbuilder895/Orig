"""Do habit weights help under the newer measurement (FEATURE_SET=3)?

    .venv/bin/python -m validation.habit_weights.study_fs3

Reads ``vectors_fs3.npz`` (and ``vectors_fs3_quote.npz`` when present),
written by ``extract.py --measurement fs3`` / ``--measurement fs3+quote``.
Same writers, same two-fold writer split and same trials as ``study.py``
(the v1 study): writers split in two by a hash of their name, the reference
fitted on one half and tested on the other, then the halves swap.

Unlike ``study.py``, every score here goes through the real flag path, as
the score route runs it for an fs3 measurement: past papers' unmeasured
habits left out of their mean and spread (``measurement._without_unmeasured``),
the new paper's unmeasured habits left out of the comparison (the opportunity
mask, always on under fs3), the sentence-length family counted once, and
``HABIT_WEIGHTS`` off or on with the fold's reference loaded through
``HABIT_REFERENCE_PATH``. The action is read against
``FS3_ACTION_THRESHOLDS`` by ``score()`` itself.

Arms:

* ``off``: HABIT_WEIGHTS=off (what fs3 scores today).
* ``on``: HABIT_WEIGHTS=on, reference fitted on the fold's fit writers under fs3.
* ``quote_off`` / ``quote_on``: the same on fs3+quote vectors, the reference
  still the fs3 one (the mapping rule: +quote reads its base's reference).
* ``quote_on_own``: fs3+quote with a reference fitted on fs3+quote vectors
  (is a separate reference needed?).

Criteria are pre-registered in README.md ("fs3 study") and evaluated by
``verdict()`` below exactly as written there.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np

from original.constants import ALL_FEATURE_CODES
from original.features import feature_flags as ff
from original.measurement import _without_unmeasured
from original.quantum import habit_weights as hw
from original.quantum.scoring import ScoringConfig
from original.quantum.scoring import score as quantum_score
from original.quantum.state import BaselineSample, StudentState
from validation.habit_weights.study import N_BASE, N_PROBE, _h, _pick
from validation.short_regime.stats import auc

HERE = Path(__file__).resolve().parent
FLAGGED = {"schedule_conversation", "escalate"}
MONITOR_PLUS = FLAGGED | {"monitor"}
N_BOOT = 1000
SEED = 20261217


def load(path: Path) -> dict:
    z = np.load(path)
    return {k: z[k] for k in z.files}


def _codes(mask_row: np.ndarray) -> frozenset[str]:
    return frozenset(c for c, m in zip(ALL_FEATURE_CODES, mask_row, strict=True) if m)


def _state(name: str, X: np.ndarray, M: np.ndarray) -> StudentState:
    samples = [
        BaselineSample(
            text="", vector=v, provenance="verified", auth_weight=1.0, assignment=f"a{i}"
        )
        for i, v in enumerate(X)
    ]
    samples, rows = _without_unmeasured(samples, [_codes(m) for m in M])
    st = StudentState(student_id=f"hwfs3:{name}", samples=samples)
    st._unmeasured_rows = rows
    return st


def _score(st, v, mask, words, measurement, mode) -> tuple[float, str]:
    fd = dict(zip(ALL_FEATURE_CODES, v.tolist(), strict=True))
    with ff.measuring(measurement):
        r = quantum_score(
            state=st,
            submission_vector=v,
            feature_dict=fd,
            n_tokens=int(words),
            scoring_config=ScoringConfig(
                opportunity_mask="on", measurement=measurement, habit_weights=mode
            ),
            unmeasured_mask=mask,
        )
    return float(r.authorship.deviation_score), r.recommendation.action


def _write_ref(ref: dict, directory: Path, name: str) -> Path:
    ref = dict(ref)
    ref["measurement"] = "fs3"
    p = directory / f"{name}.json"
    p.write_text(json.dumps(ref), encoding="utf-8")
    return p


def _use(path: Path) -> None:
    os.environ["HABIT_REFERENCE_PATH"] = str(path)


def run(vectors: Path, quote_vectors: Path | None) -> dict:
    d = load(vectors)
    writer, group, path, words, X, M = (
        d["writer"],
        d["group"],
        d["path"],
        d["words"],
        d["X"],
        d["unmeasured"],
    )
    q = None
    if quote_vectors is not None and quote_vectors.exists():
        dq = load(quote_vectors)
        pos = {p: i for i, p in enumerate(dq["path"].tolist())}
        if all(p in pos for p in path.tolist()):
            order = [pos[p] for p in path.tolist()]
            q = {"X": dq["X"][order], "M": dq["unmeasured"][order], "words": dq["words"][order]}
    human = sorted({w for w, g in zip(writer, group, strict=True) if g != "ai"})
    by_w: dict[str, list[int]] = defaultdict(list)
    for i, w in enumerate(writer):
        by_w[w].append(i)
    ai_idx = by_w["ai"]
    gof = {w: group[by_w[w][0]] for w in human}
    cohort_of = {
        w: (
            "theology"
            if gof[w] == "theology"
            else ("crowd" if w.startswith("rj_") else "published")
        )
        for w in human
    }
    cohort_of["ai"] = "ai"
    cohorts = np.array([cohort_of[w] for w in writer])
    fold = {w: _h(f"fold:{w}") % 2 for w in human}

    arms = ["off", "on"] + (["quote_off", "quote_on", "quote_on_own"] if q is not None else [])
    trials: list[dict] = []
    factors = {}
    tmp = Path(tempfile.mkdtemp(prefix="hwfs3_"))
    saved_env = os.environ.get("HABIT_REFERENCE_PATH")
    try:
        for test_fold in (0, 1):
            fit = [w for w in human if fold[w] != test_fold]
            test = [w for w in human if fold[w] == test_fold and len(by_w[w]) >= N_BASE + 1]
            ai_fit = [i for i in ai_idx if _h(f"aifold:{path[i]}") % 2 != test_fold]
            ai_test = [i for i in ai_idx if _h(f"aifold:{path[i]}") % 2 == test_fold]
            fit_rows = [i for w in fit for i in by_w[w]] + ai_fit
            ref = hw.fit_reference(
                X[fit_rows], writer[fit_rows], group[fit_rows], cohorts[fit_rows], M[fit_rows]
            )
            ref_path = _write_ref(ref, tmp, f"fold{test_fold}")
            factors[test_fold] = hw.discrimination_factor(ref)
            own_path = None
            if q is not None:
                ref_q = hw.fit_reference(
                    q["X"][fit_rows],
                    writer[fit_rows],
                    group[fit_rows],
                    cohorts[fit_rows],
                    q["M"][fit_rows],
                )
                own_path = _write_ref(ref_q, tmp, f"fold{test_fold}_quote")
            for w in test:
                rows = sorted(by_w[w], key=lambda i: path[i])
                base, probes = rows[:N_BASE], rows[N_BASE : N_BASE + N_PROBE]
                st = _state(w, X[base], M[base])
                st_q = _state(w, q["X"][base], q["M"][base]) if q is not None else None
                g = "theology" if gof[w] == "theology" else "general"
                others = [o for o in test if o != w]
                same = [o for o in others if cohort_of[o] == cohort_of[w]]
                cross = [o for o in others if cohort_of[o] != cohort_of[w]]
                kinds = [("honest", probes)]
                kinds.append(
                    (
                        "other",
                        [by_w[o][_h(f"{w}:{o}") % len(by_w[o])] for o in _pick(w, same, N_PROBE)],
                    )
                )
                kinds.append(
                    (
                        "cross",
                        [
                            by_w[o][_h(f"c{w}:{o}") % len(by_w[o])]
                            for o in _pick("c" + w, cross, N_PROBE)
                        ],
                    )
                )
                kinds.append(("ai", _pick("ai" + w, ai_test, N_PROBE)))
                for kind, idxs in kinds:
                    for i in idxs:
                        t = {
                            "writer": w,
                            "cohort": cohort_of[w],
                            "writer_genre": g,
                            "kind": kind,
                            "fold": test_fold,
                            "n_unmeasured": int(M[i].sum()),
                        }
                        _use(ref_path)
                        for arm, mode in (("off", "off"), ("on", "on")):
                            t[arm], t[arm + "_action"] = _score(
                                st, X[i], M[i], words[i], "fs3", mode
                            )
                        if q is not None:
                            for arm, mode in (("quote_off", "off"), ("quote_on", "on")):
                                t[arm], t[arm + "_action"] = _score(
                                    st_q, q["X"][i], q["M"][i], q["words"][i], "fs3+quote", mode
                                )
                            _use(own_path)
                            t["quote_on_own"], t["quote_on_own_action"] = _score(
                                st_q, q["X"][i], q["M"][i], q["words"][i], "fs3+quote", "on"
                            )
                        trials.append(t)
    finally:
        if saved_env is None:
            os.environ.pop("HABIT_REFERENCE_PATH", None)
        else:
            os.environ["HABIT_REFERENCE_PATH"] = saved_env
    return summarise(trials, arms, factors)


def rates(sel: list[dict], arm: str) -> dict:
    hon = [t for t in sel if t["kind"] == "honest"]
    out = {"n_honest": len(hon)}
    if hon:
        out["honest_conversation_plus"] = float(
            np.mean([t[arm + "_action"] in FLAGGED for t in hon])
        )
        out["honest_monitor_plus"] = float(
            np.mean([t[arm + "_action"] in MONITOR_PLUS for t in hon])
        )
    for kind in ("other", "cross", "ai"):
        neg = [t for t in sel if t["kind"] == kind]
        if not neg or not hon:
            continue
        out[f"n_{kind}"] = len(neg)
        out[f"auc_{kind}"] = float(auc([t[arm] for t in hon], [t[arm] for t in neg]))
        out[f"{kind}_caught_conversation_plus"] = float(
            np.mean([t[arm + "_action"] in FLAGGED for t in neg])
        )
    return out


def _boot(trials: list[dict], pairs: list[tuple[str, str]]) -> dict:
    ws = sorted({t["writer"] for t in trials})
    by = defaultdict(list)
    for t in trials:
        by[t["writer"]].append(t)
    rng = np.random.default_rng(SEED)
    acc = defaultdict(list)
    for _ in range(N_BOOT):
        samp = [t for w in rng.choice(ws, len(ws)) for t in by[w]]
        hon = [t for t in samp if t["kind"] == "honest"]
        for a, b in pairs:
            for kind in ("other", "cross", "ai"):
                neg = [t for t in samp if t["kind"] == kind]
                if hon and neg:
                    acc[f"{a}-{b}:auc_{kind}"].append(
                        auc([t[a] for t in hon], [t[a] for t in neg])
                        - auc([t[b] for t in hon], [t[b] for t in neg])
                    )
            if hon:
                acc[f"{a}-{b}:honest_conversation_plus"].append(
                    float(np.mean([t[a + "_action"] in FLAGGED for t in hon]))
                    - float(np.mean([t[b + "_action"] in FLAGGED for t in hon]))
                )
    return {
        k: [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)]
        for k, v in acc.items()
    }


def verdict(report: dict, on: str, off: str) -> dict:
    """The pre-registered criteria (README.md, "fs3 study")."""
    a, b = report["arms"][on]["all"], report["arms"][off]["all"]
    ci = report["intervals_95"]
    g_other = a["auc_other"] - b["auc_other"]
    c1_gain = ci[f"{on}-{off}:auc_other"][0] > 0
    c1_no_loss = g_other >= 0
    c2 = ci[f"{on}-{off}:auc_ai"][0] > -0.01
    c3 = a["honest_conversation_plus"] <= b["honest_conversation_plus"] + 0.01
    harm = ci[f"{on}-{off}:auc_other"][1] < 0 or not c2 or not c3
    if c1_gain and c2 and c3:
        v = "PASS"
    elif harm:
        v = "HARM"
    elif c1_no_loss:
        v = "NO_HARM_NO_GAIN"
    else:
        v = "UNINFORMATIVE"
    return {
        "C1_same_source_gain_interval_above_0": c1_gain,
        "C1_point_gain": round(g_other, 4),
        "C2_ai_no_loss": c2,
        "C3_honest_flags_not_up": c3,
        "verdict": v,
        "wire": v in ("PASS", "NO_HARM_NO_GAIN"),
    }


def summarise(trials: list[dict], arms: list[str], factors: dict) -> dict:
    report: dict = {
        "measurement": "fs3",
        "n_trials": len(trials),
        "n_writers_tested": len({t["writer"] for t in trials}),
        "trials_by_kind": {
            k: sum(t["kind"] == k for t in trials) for k in ("honest", "other", "cross", "ai")
        },
        "cut_points": "FS3_ACTION_THRESHOLDS (read by score())",
        "arms": {},
    }
    for a in arms:
        report["arms"][a] = {
            "all": rates(trials, a),
            "theology_writers": rates([t for t in trials if t["writer_genre"] == "theology"], a),
        }
    report["arms_by_cohort"] = {
        c: {a: rates([t for t in trials if t["cohort"] == c], a) for a in arms}
        for c in ("crowd", "published", "theology")
    }
    pairs = [("on", "off")]
    if "quote_on" in arms:
        pairs += [
            ("quote_on", "quote_off"),
            ("quote_on_own", "quote_off"),
            ("quote_on_own", "quote_on"),
        ]
    report["intervals_95"] = _boot(trials, pairs)
    report["verdict_fs3"] = verdict(report, "on", "off")
    if "quote_on" in arms:
        report["verdict_fs3_quote"] = verdict(report, "quote_on", "quote_off")
        own = report["intervals_95"]["quote_on_own-quote_on:auc_other"]
        report["quote_separate_reference_needed"] = bool(own[0] > 0.01)
    top = np.argsort(-factors[0])
    report["fold0_top_habits"] = [
        (ALL_FEATURE_CODES[i], round(float(factors[0][i]), 3)) for i in top[:12]
    ]
    report["fold0_bottom_habits"] = [
        (ALL_FEATURE_CODES[i], round(float(factors[0][i]), 3))
        for i in top[::-1][:12]
        if factors[0][i] > 0
    ]
    report["mean_unmeasured_per_paper"] = round(
        float(np.mean([t["n_unmeasured"] for t in trials])), 2
    )
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vectors", default="vectors_fs3.npz")
    ap.add_argument("--quote-vectors", default="vectors_fs3_quote.npz")
    a = ap.parse_args()
    rep = run(HERE / a.vectors, HERE / a.quote_vectors if a.quote_vectors else None)
    out = HERE / "report_fs3.json"
    out.write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps({k: rep[k] for k in rep if k.startswith("verdict") or k == "arms"}, indent=2))


if __name__ == "__main__":
    main()
