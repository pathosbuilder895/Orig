"""Step 3: does leaning on the steady habits help? (README.md)

    .venv/bin/python -m validation.steady_habits.evaluate [--jobs 4]

Reads only the G9P hold-out writers (validation/proxy_bands/manifest.json,
split "holdout"), which the study never opened. Each trial is scored in
process with ``quantum.scoring.score`` on the pilot's settings (no peer
model, typicality off), against a fresh state holding the writer's 3 past
papers, as G9P does through the API. Cells: same length (the G9P trials),
short (the same new papers cut to their opening 250 words), new genre (the
hold-out writers' neighbourhood essays).

Arms:
  today         every habit, today's weights
  habit_weights HABIT_WEIGHTS=on with the shipped reference (for comparison)
  steady_weight HABIT_WEIGHTS=on with a reference whose factor is the
                steadiness factor of original/data/steady_habits_v1.json
                (the same machinery, so the arm is exactly what a flag
                reusing it would do)
and, from the vectors alone, the share of habits outside the past-paper
range counted over every habit vs over the steadiest habits only (the
pre-registered steady list came back empty; see README "Addendum").

Writes evaluation_v1.json and checks today's arm against the recorded G9P
actions (validation/proxy_band_rates.json) on the same-length cell.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from original.constants import ALL_FEATURE_CODES
from validation.steady_habits.pools import excerpt
from validation.steady_habits.study import DATA, measured_codes

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = ROOT / "validation/proxy_bands/manifest.json"
RECORDED = ROOT / "validation/proxy_band_rates.json"
RJ_CONTROL = ROOT / "validation/adversarial/corpus/riddell_juola/control"
HIGH = ("schedule_conversation", "escalate")
SEVERITY = {"no_action": 0, "monitor": 1, "schedule_conversation": 2, "escalate": 3}
SHORT_WORDS = 250
N_OTHER_GENRE = 3


def _h(s: str) -> int:
    return int(hashlib.sha256(s.encode()).hexdigest(), 16)


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def trials() -> list[dict]:
    """Every (cell, writer, kind, paper, past) on the hold-out."""
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    writers = {k: v for k, v in m["writers"].items() if v["split"] == "holdout"}
    out = []
    for i, t in enumerate(m["trials"]):
        if t["writer"] not in writers:
            continue
        base = {
            "writer": t["writer"],
            "pool": writers[t["writer"]]["pool"],
            "kind": t["kind"],
            "past": writers[t["writer"]]["past"],
            "g9p_trial": i,
        }
        out.append({**base, "cell": "same", "paper": t["paper"], "cut": None})
        if len(_read(t["paper"]).split()) >= SHORT_WORDS * 1.5:
            out.append({**base, "cell": "short", "paper": t["paper"], "cut": SHORT_WORDS})
    ctl = sorted(
        w for w in writers if w.startswith("rj_") and (RJ_CONTROL / f"{w[3:]}.txt").exists()
    )
    for w in ctl:
        base = {
            "writer": w,
            "pool": writers[w]["pool"],
            "past": writers[w]["past"],
            "cell": "genre",
            "cut": None,
            "g9p_trial": None,
        }
        out.append(
            {**base, "kind": "own", "paper": str((RJ_CONTROL / f"{w[3:]}.txt").relative_to(ROOT))}
        )
        others = sorted((o for o in ctl if o != w), key=lambda o: _h(f"steady-genre:{w}:{o}"))
        for o in others[:N_OTHER_GENRE]:
            out.append(
                {
                    **base,
                    "kind": "other",
                    "paper": str((RJ_CONTROL / f"{o[3:]}.txt").relative_to(ROOT)),
                }
            )
    return out


def _text_of(rel: str, cut: int | None) -> str:
    t = _read(rel)
    return t if cut is None else (excerpt(t, cut) or t)


def _measure(arg: tuple[str, int | None]) -> tuple[np.ndarray, dict]:
    from original.features.pipeline import extract_features, feature_vector

    t = _text_of(*arg)
    return feature_vector(t), extract_features(t)


def vectors(
    ts: list[dict], jobs: int
) -> dict[tuple[str, int | None], tuple[np.ndarray, dict, int]]:
    need = sorted(
        {(t["paper"], t["cut"]) for t in ts} | {(p, None) for t in ts for p in t["past"]},
        key=lambda x: (x[0], x[1] or 0),
    )
    out = {}
    with ProcessPoolExecutor(jobs) as ex:
        for k, (v, fd) in zip(need, ex.map(_measure, need, chunksize=2), strict=True):
            out[k] = (v, fd, len(_text_of(*k).split()))
    return out


def steady_reference(path: Path) -> None:
    """A HABIT_WEIGHTS reference whose discrimination factor equals the
    steadiness factor: within 1 and between f^2/(1-f^2) on the compared
    habits gives sqrt(r/(1+r)) = f before the median and clip, and every
    other habit 0/0, so it keeps 1.0 and stays out of the median."""
    data = json.loads(DATA.read_text(encoding="utf-8"))
    codes = set(measured_codes())
    f = np.asarray(data["factor"], dtype=float)
    fmax = float(f.max()) * 1.0001
    within, between = [], []
    for c, x in zip(ALL_FEATURE_CODES, f, strict=True):
        if c in codes:
            s = x / fmax  # rescaled into (0, 1); the median step undoes it
            within.append(1.0)
            between.append(s * s / (1 - s * s))
        else:
            within.append(0.0)
            between.append(0.0)
    ref = {
        "codes": list(ALL_FEATURE_CODES),
        "n_writers": 0,
        "n_documents": 0,
        "within_var": within,
        "between_var": between,
        "groups": {},
    }
    path.write_text(json.dumps(ref), encoding="utf-8")


@contextmanager
def env(**kv):
    saved = {k: os.environ.get(k) for k in kv}
    os.environ.update({k: v for k, v in kv.items() if v is not None})
    for k, v in kv.items():
        if v is None:
            os.environ.pop(k, None)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        from original.quantum import habit_weights

        habit_weights._load.cache_clear()


def score_all(ts: list[dict], vec: dict) -> list[dict]:
    from original.quantum.scoring import ScoringConfig
    from original.quantum.scoring import score as quantum_score
    from original.quantum.state import BaselineSample, StudentState

    cfg = ScoringConfig.from_env()
    out = []
    for i, t in enumerate(ts):
        st = StudentState(student_id=f"steady:{i}")
        for j, p in enumerate(t["past"]):
            v, _, _ = vec[(p, None)]
            st.add_sample(
                BaselineSample(
                    text="", vector=v, provenance="verified", auth_weight=1.0, assignment=f"a{j}"
                )
            )
        v, fd, n = vec[(t["paper"], t["cut"])]
        r = quantum_score(
            state=st, submission_vector=v, feature_dict=fd, n_tokens=n, scoring_config=cfg
        )
        out.append(
            {
                "deviation": float(r.authorship.deviation_score),
                "action": r.recommendation.action,
                "habit_weights_applied": bool(getattr(r, "habit_weights_applied", False)),
            }
        )
    return out


def outside_share(t: dict, vec: dict, idx: list[int]) -> float:
    P = np.vstack([vec[(p, None)][0] for p in t["past"]])[:, idx]
    x = vec[(t["paper"], t["cut"])][0][idx]
    lo, hi = P.min(axis=0), P.max(axis=0)
    return float(np.mean((x < lo - 1e-9) | (x > hi + 1e-9)))


def auc(own: list[float], other: list[float]) -> float | None:
    if not own or not other:
        return None
    a, b = np.asarray(own), np.asarray(other)
    gt = (b[:, None] > a[None, :]).sum() + 0.5 * (b[:, None] == a[None, :]).sum()
    return round(float(gt / (len(a) * len(b))), 4)


def wilson(k: int, n: int) -> list[float]:
    if n == 0:
        return [0.0, 1.0]
    z = 1.96
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(float(c - h), 4), round(float(c + h), 4)]


def summarize(ts: list[dict], arms: dict[str, list[dict]], shares: dict[str, list[float]]) -> dict:
    out = {}
    for cell in ("same", "short", "genre"):
        sel = [i for i, t in enumerate(ts) if t["cell"] == cell]
        own = [i for i in sel if ts[i]["kind"] == "own"]
        oth = [i for i in sel if ts[i]["kind"] == "other"]
        res = {
            "n_own": len(own),
            "n_other": len(oth),
            "n_writers": len({ts[i]["writer"] for i in sel}),
        }
        for arm, recs in arms.items():
            ko = sum(recs[i]["action"] in HIGH for i in own)
            kt = sum(recs[i]["action"] in HIGH for i in oth)
            res[arm] = {
                "own_conversation_plus": round(ko / max(len(own), 1), 4),
                "own_conversation_plus_ci": wilson(ko, len(own)),
                "other_conversation_plus": round(kt / max(len(oth), 1), 4),
                "other_conversation_plus_ci": wilson(kt, len(oth)),
                "own_monitor_plus": round(
                    sum(SEVERITY[recs[i]["action"]] >= 1 for i in own) / max(len(own), 1), 4
                ),
                "auc": auc(
                    [recs[i]["deviation"] for i in own], [recs[i]["deviation"] for i in oth]
                ),
                "mean_dev_own": round(float(np.mean([recs[i]["deviation"] for i in own])), 4)
                if own
                else None,
                "mean_dev_other": round(float(np.mean([recs[i]["deviation"] for i in oth])), 4)
                if oth
                else None,
            }
        bar = 0.9 * 2 / (3 + 1)
        for name, sh in shares.items():
            res[f"count_{name}"] = {
                "auc": auc([sh[i] for i in own], [sh[i] for i in oth]),
                "own_mean_share_outside": round(float(np.mean([sh[i] for i in own])), 4)
                if own
                else None,
                "other_mean_share_outside": round(float(np.mean([sh[i] for i in oth])), 4)
                if oth
                else None,
                "own_at_or_under_bar": round(
                    sum(sh[i] <= bar + 1e-9 for i in own) / max(len(own), 1), 4
                ),
                "other_at_or_under_bar": round(
                    sum(sh[i] <= bar + 1e-9 for i in oth) / max(len(oth), 1), 4
                ),
            }
        out[cell] = res
    return out


def matched_and_bootstrap(
    records: list[dict],
    arms=("habit_weights", "steady_weight"),
    n_boot: int = 2000,
    seed: int = 20261212,
) -> dict:
    """Descriptive extras from the records, per cell: each arm's catch of
    other writers' papers at the cut point that flags the same share of own
    papers as today's arm does at "worth a conversation"; and a writer-level
    bootstrap 95% interval of each arm's AUC gain over today."""
    rng = np.random.default_rng(seed)
    out = {}
    for cell in ("same", "short", "genre"):
        rs = [r for r in records if r["cell"] == cell]
        own = [r for r in rs if r["kind"] == "own"]
        oth = [r for r in rs if r["kind"] == "other"]
        if not own or not oth:
            continue
        k = sum(r["today_action"] in HIGH for r in own)
        res = {"own_flagged_today": k, "n_own": len(own)}
        for arm in ("today", *arms):
            d_own = sorted((r[f"{arm}_deviation"] for r in own), reverse=True)
            cut = d_own[k - 1] if k > 0 else float("inf")
            res[f"{arm}_catch_at_matched_own_rate"] = round(
                sum(r[f"{arm}_deviation"] >= cut for r in oth) / len(oth), 4
            )
        writers = sorted({r["writer"] for r in rs})
        by = {w: [r for r in rs if r["writer"] == w] for w in writers}
        for arm in arms:
            gains = []
            for _ in range(n_boot):
                pick = [r for w in rng.choice(writers, size=len(writers)) for r in by[w]]
                o = [r for r in pick if r["kind"] == "own"]
                t = [r for r in pick if r["kind"] == "other"]
                if not o or not t:
                    continue
                a1 = auc([r[f"{arm}_deviation"] for r in o], [r[f"{arm}_deviation"] for r in t])
                a0 = auc([r["today_deviation"] for r in o], [r["today_deviation"] for r in t])
                gains.append(a1 - a0)
            res[f"{arm}_auc_gain_ci"] = [
                round(float(np.percentile(gains, 2.5)), 4),
                round(float(np.percentile(gains, 97.5)), 4),
            ]
        out[cell] = res
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument(
        "--summarize-only",
        action="store_true",
        help="recompute the descriptive extras from evaluation_v1.json",
    )
    a = ap.parse_args()
    if a.summarize_only:
        path = HERE / "evaluation_v1.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        report["extras"] = matched_and_bootstrap(report["records"])
        path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(report["extras"], indent=1))
        return
    ts = trials()
    vec = vectors(ts, a.jobs)
    data = json.loads(DATA.read_text(encoding="utf-8"))
    pilot = {
        "TYPICALITY_SCORING": "0",
        "NULL_MODEL": "none",
        "FEATURE_SET": None,
        "OPPORTUNITY_MASK": None,
        "LENGTH_MATCHED_BASELINE": None,
    }
    arms = {}
    with env(**pilot, HABIT_WEIGHTS="off"):
        arms["today"] = score_all(ts, vec)
    with env(**pilot, HABIT_WEIGHTS="on", HABIT_REFERENCE_PATH=None):
        arms["habit_weights"] = score_all(ts, vec)
    with tempfile.TemporaryDirectory() as td:
        ref = Path(td) / "steady_reference.json"
        steady_reference(ref)
        with env(**pilot, HABIT_WEIGHTS="on", HABIT_REFERENCE_PATH=str(ref)):
            arms["steady_weight"] = score_all(ts, vec)
    codes = measured_codes()
    all_idx = [ALL_FEATURE_CODES.index(c) for c in codes]
    st_idx = [ALL_FEATURE_CODES.index(c) for c in data["steadiest"]]
    shares = {
        "all": [outside_share(t, vec, all_idx) for t in ts],
        "steadiest": [outside_share(t, vec, st_idx) for t in ts],
    }

    # Fidelity: today's arm against the recorded G9P actions, same trials.
    rec = json.loads(RECORDED.read_text(encoding="utf-8"))["records"]
    by_trial = {r["trial"]: r for r in rec}
    agree = n = 0
    dev_gap = []
    for t, r in zip(ts, arms["today"], strict=True):
        if t["cell"] == "same" and t["g9p_trial"] in by_trial:
            g = by_trial[t["g9p_trial"]]
            n += 1
            agree += g["action"] == r["action"]
            dev_gap.append(abs(g["deviation_score"] - r["deviation"]))

    report = {
        "study": "steady_habits_v1 evaluation",
        "student_writing": False,
        "writers": "G9P hold-out only (validation/proxy_bands/manifest.json split holdout)",
        "steady_habits_preregistered": data["steady"],
        "steadiest_habits": data["steadiest"],
        "fidelity_vs_recorded_g9p": {
            "n": n,
            "same_action": agree,
            "max_abs_deviation_gap": round(max(dev_gap), 6) if dev_gap else None,
        },
        "cells": summarize(ts, arms, shares),
        "records": [
            {
                **{k: t[k] for k in ("cell", "writer", "pool", "kind", "paper", "cut")},
                **{f"{arm}_action": arms[arm][i]["action"] for arm in arms},
                **{f"{arm}_deviation": round(arms[arm][i]["deviation"], 5) for arm in arms},
                "share_outside_all": round(shares["all"][i], 4),
                "share_outside_steadiest": round(shares["steadiest"][i], 4),
            }
            for i, t in enumerate(ts)
        ],
    }
    report["extras"] = matched_and_bootstrap(report["records"])
    (HERE / "evaluation_v1.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "records"}, indent=1))


if __name__ == "__main__":
    main()
