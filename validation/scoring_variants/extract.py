"""Measure every G9P paper once (and the 250-word openings) and keep them.

    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.scoring_variants.extract [--jobs 3]

Writes validation/scoring_variants/vectors.npz (not committed): one row per
(paper, cut) with the feature dict as a 109-wide vector in
``ALL_FEATURE_CODES`` order and the word count. Default measurement (v1),
as on the pilot. Every paper the G9P manifest names is measured, derivation
and hold-out alike: measuring is not scoring, and run.py reads the
hold-out rows only in its hold-out phase.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from validation.steady_habits.pools import excerpt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = ROOT / "validation/proxy_bands/manifest.json"
OUT = HERE / "vectors.npz"
SHORT_WORDS = 250


def text_of(rel: str, cut: int | None) -> str:
    t = (ROOT / rel).read_text(encoding="utf-8")
    return t if cut is None else (excerpt(t, cut) or t)


def short_ok(rel: str) -> bool:
    """Same rule as the steady-habits evaluation: the paper is cut only when
    it holds at least 1.5 times the cut."""
    return len(text_of(rel, None).split()) >= SHORT_WORDS * 1.5


def jobs() -> list[tuple[str, int | None]]:
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    need: set[tuple[str, int | None]] = set()
    for w in m["writers"].values():
        need |= {(p, None) for p in w["past"]}
    for t in m["trials"]:
        need.add((t["paper"], None))
        if short_ok(t["paper"]):
            need.add((t["paper"], SHORT_WORDS))
    return sorted(need, key=lambda x: (x[0], x[1] or 0))


def _one(arg: tuple[str, int | None]) -> np.ndarray:
    from original.constants import ALL_FEATURE_CODES
    from original.features.pipeline import extract_features

    fd = extract_features(text_of(*arg))
    return np.array([fd[c] for c in ALL_FEATURE_CODES], dtype=np.float64)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    todo = jobs()
    X = []
    with ProcessPoolExecutor(a.jobs) as ex:
        for k, v in enumerate(ex.map(_one, todo, chunksize=2)):
            X.append(v)
            if k % 50 == 0:
                print(f"{k}/{len(todo)}", flush=True)
    np.savez_compressed(
        OUT,
        paper=np.array([p for p, _ in todo]),
        cut=np.array([c or 0 for _, c in todo]),
        words=np.array([len(text_of(*k).split()) for k in todo]),
        X=np.vstack(X),
    )
    print(f"wrote {OUT} ({len(todo)} measurements)")


if __name__ == "__main__":
    main()
