"""Same-assignment classmates comparison (CLASSMATE_COMPARISON) on a corpus
where one assignment can be simulated.

    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.classmates.run [--past 3] [--seed 20261212]

Corpus: validation/adversarial/corpus/riddell_juola (CC0; see its
PROVENANCE.md). Every participant of one study condition answered the SAME
prompt, and each also has their own earlier writing (baselines/<id>/). So a
condition is one "assignment", its participants are the "class", and each
participant's earlier writing is their "past papers". Not student writing.

Conditions used as assignments:
  control      21 writers, "describe your neighbourhood", no special instruction
  imitation    17 writers with past writing, told to write like Cormac McCarthy
  obfuscation  27 writers, told to hide their own style
plus a NO-SHIFT check: each control writer's next own past-writing piece
stands in for the "assignment" paper, so nothing about the task changed.

The rules (original/classmates.py: moved = more than 1 step of the writer's
own spread; whole class = more than half of the classmates compared moved
the same way; floors 3 classmates and 3 past papers) were written before
this script first ran and were not changed after.

Trials:
  honest  writer A's own assignment paper against A's past papers; the class
          is every other writer in the condition (or a random class of 5).
  other   writer B's assignment paper read as if A wrote it, against A's
          past papers; the class is everyone except A and B.
"""

from __future__ import annotations

import argparse
import json
import os
import random
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RJ = ROOT / "validation/adversarial/corpus/riddell_juola"
OUT = Path(__file__).resolve().parent
CONDITIONS = ("control", "imitation", "obfuscation")
MAX_OWN = 6  # own past pieces measured per writer (the next one is the no-shift paper)


def _past_paths(wid: str) -> list[Path]:
    return sorted((RJ / "baselines" / wid).glob("*.txt"))


def _vectors(cache: Path) -> dict[str, list[float]]:
    from original.features.pipeline import feature_vector

    have = json.loads(cache.read_text()) if cache.exists() else {}
    todo = []
    for cond in CONDITIONS:
        for p in sorted((RJ / cond).glob("*.txt")):
            if (RJ / "baselines" / p.stem).is_dir():
                todo.append(p)
                todo += _past_paths(p.stem)[: MAX_OWN + 1]
    todo = list(dict.fromkeys(todo))
    for i, p in enumerate(todo):
        key = str(p.relative_to(ROOT))
        if key not in have:
            have[key] = [float(x) for x in feature_vector(p.read_text(encoding="utf-8"))]
        if i % 50 == 0:
            print(f"measured {i}/{len(todo)}", flush=True)
    cache.write_text(json.dumps(have, sort_keys=True))
    return have


class _S:  # a stand-in for BaselineSample: only what classmates.read needs
    def __init__(self, v):
        self.vector = np.asarray(v, dtype=float)
        self.auth_weight = 1.0


def _auc(pos: list[float], neg: list[float]) -> float:
    """P(other > honest), ties half."""
    if not pos or not neg:
        return float("nan")
    gt = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return gt / (len(pos) * len(neg))


def _mean(xs):
    return float(np.mean(xs)) if xs else float("nan")


def _feats(r):
    pos = r["position"]
    frac = (pos["place"] - 1) / (pos["of"] - 1) if pos else float("nan")
    share = r["whole_class_count"] / r["habits_moved"] if r["habits_moved"] else float("nan")
    return r["habits_moved"], r["only_this_student_count"], frac, share


def _bootstrap(rows, rng, reps: int = 1000):
    """95% intervals by resampling claimed writers: the gain in AUC from counting
    only-this-student habits instead of every moved habit, and the honest share
    of moved habits marked whole class."""
    by = {}
    for kind in ("honest", "other"):
        for r in rows[kind]:
            by.setdefault(r["_writer"], {"honest": [], "other": []})[kind].append(_feats(r))
    ids = sorted(by)
    gains, shares = [], []
    for _ in range(reps):
        pick = [rng.choice(ids) for _ in ids]
        h = [f for w in pick for f in by[w]["honest"]]
        o = [f for w in pick for f in by[w]["other"]]
        gains.append(_auc([f[1] for f in o], [f[1] for f in h]) - _auc([f[0] for f in o], [f[0] for f in h]))
        sh = [f[3] for f in h if f[3] == f[3]]
        shares.append(float(np.mean(sh)) if sh else float("nan"))
    q = lambda xs: [round(float(np.nanpercentile(xs, 2.5)), 3), round(float(np.nanpercentile(xs, 97.5)), 3)]
    return {"auc_gain_only_vs_moved": q(gains), "honest_share_whole_class": q(shares)}


def study(vec, cond: str, n_past: int, class_size: int | None, rng: random.Random, no_shift=False):
    from original import classmates as cm

    writers = []
    for p in sorted((RJ / cond).glob("*.txt")):
        past = _past_paths(p.stem)
        if len(past) < n_past + (1 if no_shift else 0):
            continue
        past_v = [_S(vec[str(q.relative_to(ROOT))]) for q in past[:n_past]]
        paper = (
            vec[str(past[n_past].relative_to(ROOT))] if no_shift else vec[str(p.relative_to(ROOT))]
        )
        writers.append((p.stem, past_v, np.asarray(paper)))
    own = {w: cm.read(paper, past) for w, past, paper in writers}

    def klass(exclude):
        ids = [w for w, _, _ in writers if w not in exclude]
        if class_size is not None and len(ids) > class_size:
            ids = rng.sample(ids, class_size)
        return [own[w] for w in ids]

    rows = {"honest": [], "other": []}
    for a, past_a, paper_a in writers:
        res = cm.compare(own[a], klass({a}))
        res["_writer"] = a
        rows["honest"].append(res)
        others = [w for w in writers if w[0] != a]
        for b, _, paper_b in rng.sample(others, min(3, len(others))):
            res = cm.compare(cm.read(paper_b, past_a), klass({a, b}))
            res["_writer"] = a
            rows["other"].append(res)

    def summ(rs):
        moved = [r["habits_moved"] for r in rs]
        whole = [r["whole_class_count"] for r in rs]
        only = [r["only_this_student_count"] for r in rs]
        share = [r["whole_class_count"] / r["habits_moved"] for r in rs if r["habits_moved"]]
        pos = [r["position"] for r in rs if r["position"]]
        frac = [(p["place"] - 1) / (p["of"] - 1) for p in pos]
        return {
            "trials": len(rs),
            "mean_habits_moved": round(_mean(moved), 2),
            "mean_whole_class": round(_mean(whole), 2),
            "mean_only_this_student": round(_mean(only), 2),
            "mean_share_marked_whole_class": round(_mean(share), 3),
            "furthest_share": round(_mean([p["place"] == p["of"] for p in pos]), 3),
            "mean_place_fraction": round(_mean(frac), 3),
            "_moved": moved,
            "_only": only,
            "_frac": frac,
        }

    h, o = summ(rows["honest"]), summ(rows["other"])
    boot = _bootstrap(rows, random.Random(rng.random()))
    out = {
        "condition": cond + (" (no shift: next own piece)" if no_shift else ""),
        "writers": len(writers),
        "past_papers": n_past,
        "class_size": class_size or "all others",
        "honest": {k: v for k, v in h.items() if not k.startswith("_")},
        "other": {k: v for k, v in o.items() if not k.startswith("_")},
        "auc_other_vs_honest": {
            "habits_moved": round(_auc(o["_moved"], h["_moved"]), 3),
            "only_this_student": round(_auc(o["_only"], h["_only"]), 3),
            "place_in_class": round(_auc(o["_frac"], h["_frac"]), 3),
        },
        "writer_bootstrap_95": boot,
    }
    return out


def main() -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261212)
    a = ap.parse_args()
    vec = _vectors(OUT / "vectors_v1.json")
    results = []
    for n_past in (3, 5):
        for cond in CONDITIONS:
            for size in (None, 5):
                results.append(study(vec, cond, n_past, size, random.Random(a.seed)))
        for size in (None, 5):
            results.append(study(vec, "control", n_past, size, random.Random(a.seed), no_shift=True))
    report = {
        "study": "classmates-2026-12-12",
        "seed": a.seed,
        "corpus": "validation/adversarial/corpus/riddell_juola (not student writing)",
        "rules": {
            "move_steps": 1.0,
            "whole_class_share": "more than half of classmates compared",
            "min_classmates": 3,
        },
        "results": results,
    }
    path = OUT / "report_2026-12-12.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    for r in results:
        print(
            f"{r['condition']:<40} past={r['past_papers']} class={r['class_size']!s:<10} "
            f"honest moved={r['honest']['mean_habits_moved']:5.2f} whole={r['honest']['mean_share_marked_whole_class']:.2f} "
            f"only={r['honest']['mean_only_this_student']:5.2f} | other moved={r['other']['mean_habits_moved']:5.2f} "
            f"whole={r['other']['mean_share_marked_whole_class']:.2f} only={r['other']['mean_only_this_student']:5.2f} | "
            f"AUC moved={r['auc_other_vs_honest']['habits_moved']} only={r['auc_other_vs_honest']['only_this_student']} "
            f"place={r['auc_other_vs_honest']['place_in_class']} furthest h/o={r['honest']['furthest_share']}/{r['other']['furthest_share']} "
            f"boot={r['writer_bootstrap_95']}"
        )
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
