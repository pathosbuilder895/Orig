"""How often a paper falls outside a writer's "usual range", by rule.

    python -m validation.baseline_intervals.run

Question: Writing State counts the habits of a new paper that sit outside the
writer's usual range (``evidence.range_counts``). Today that range is the
lowest to highest of the past papers. With BASELINE_INTERVALS=on it is a 90%
prediction interval (``evidence.prediction_interval``). For each rule, what
share of habits does an honest paper show outside, what share does another
writer's paper show, and how well does that share tell them apart?

Theory: with n past papers, a new paper by the same writer falls outside the
lowest-to-highest range on one habit with probability 2/(n+1), so 50% at
n = 3; the interval is built to hold 90% of a writer's papers, so about 10%
(less where the spread floor widens it).

Design, fixed before the first run
----------------------------------
* Corpus: ``validation/corpus/``, the same 13 pseudo-students as
  ``validation/opportunity_mask/run.py`` (published authors and synthetic
  seminary papers, not student writing). One author = one pseudo-student.
* 3 past papers of B words, the first 3 x B words of the author's text; the
  rest cut into new papers of B words. No word on both sides; no randomness.
* Cells: B = 600 and B = 1200 (equal lengths, so length is not the cause).
* Genuine trial: an author's new paper against their own past papers (at most
  10 per author). Other-writer trial: the first 3 new papers of every other
  author against those past papers.
* Habits: the measured kinds ``range_counts`` counts (``feature_info``).
* Three rules on identical vectors: ``min_max``; ``interval`` (spread
  floored at max(0.005, 0.15/sqrt(n)), the score's own floor; not used);
  ``interval_nofloor`` (spread floored at 0.005 only: the rule the pages use,
  ``evidence.INTERVAL_SPREAD_FLOOR``).
* Reported per rule: mean share of habits outside for genuine and for other
  writers, and AUC (P(other writer's share > genuine share), ties half).
  Descriptive only: no criterion is passed or failed here.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from original.constants import ALL_FEATURE_CODES  # noqa: E402
from original.evidence import feature_info, prediction_interval  # noqa: E402
from original.features.pipeline import feature_vector  # noqa: E402
from validation.short_regime.stats import auc  # noqa: E402

AUTHORS = [
    "burke",
    "douglass",
    "lincoln",
    "paine",
    "fed_hamilton",
    "fed_madison",
    "fed_jay",
    *[f"seminary_{i:02d}" for i in range(6, 12)],
]
CELLS = (600, 1200)
N_PAST = 3
MAX_GENUINE = 10
OTHER_PER_PAIR = 3
RULES = ("min_max", "interval", "interval_nofloor")

_CACHE: dict[str, np.ndarray] = {}


def _vec(text: str) -> np.ndarray:
    if text not in _CACHE:
        _CACHE[text] = np.asarray(feature_vector(text), dtype=float)
    return _CACHE[text]


def _words(corpus_dir: Path, author: str) -> list[str]:
    files = sorted(corpus_dir.glob(f"{author}_*.txt"))
    return "\n".join(f.read_text(encoding="utf-8") for f in files).split()


def split_author(words: list[str], length: int) -> tuple[list[str], list[str]]:
    cut = N_PAST * length
    past = [" ".join(words[i : i + length]) for i in range(0, cut, length)]
    rest = words[cut:]
    new = [" ".join(rest[i : i + length]) for i in range(0, len(rest) - length + 1, length)]
    if len(new) > MAX_GENUINE:
        step = len(new) / MAX_GENUINE
        new = [new[int(k * step)] for k in range(MAX_GENUINE)]
    return past, new


def _bounds(past: list[float], rule: str) -> tuple[float, float]:
    if rule == "min_max":
        return min(past), max(past)
    found = prediction_interval(
        past, floor=0.005 if rule == "interval_nofloor" else max(0.005, 0.15 / math.sqrt(len(past)))
    )
    assert found is not None
    return found


def shares_outside(this: np.ndarray, past_rows: list[np.ndarray], dims: list[int]) -> dict:
    out = {}
    for rule in RULES:
        n_out = 0
        for d in dims:
            lo, hi = _bounds([float(r[d]) for r in past_rows], rule)
            if not (lo - 1e-9 <= this[d] <= hi + 1e-9):
                n_out += 1
        out[rule] = n_out / len(dims)
    return out


def run_cell(corpus_dir: Path, length: int, dims: list[int]) -> list[dict]:
    material = {}
    for author in AUTHORS:
        words = _words(corpus_dir, author)
        if len(words) < (N_PAST + OTHER_PER_PAIR) * length:
            continue
        material[author] = split_author(words, length)
    rows = []
    for author, (past, new) in material.items():
        past_rows = [_vec(t) for t in past]
        for text in new:
            rows.append(
                {
                    "kind": "genuine",
                    "claimed": author,
                    "writer": author,
                    **shares_outside(_vec(text), past_rows, dims),
                }
            )
        for other, (_p, other_new) in material.items():
            if other == author:
                continue
            for text in other_new[:OTHER_PER_PAIR]:
                rows.append(
                    {
                        "kind": "other",
                        "claimed": author,
                        "writer": other,
                        **shares_outside(_vec(text), past_rows, dims),
                    }
                )
    return rows


def summarise(rows: list[dict], n_habits: int) -> dict:
    gen = [r for r in rows if r["kind"] == "genuine"]
    oth = [r for r in rows if r["kind"] == "other"]
    out = {
        "n_genuine": len(gen),
        "n_other": len(oth),
        "n_authors": len({r["claimed"] for r in rows}),
        "habits_compared": n_habits,
    }
    for rule in RULES:
        g = np.array([r[rule] for r in gen])
        o = np.array([r[rule] for r in oth])
        out[rule] = {
            "genuine_share_outside": round(float(g.mean()), 4),
            "other_share_outside": round(float(o.mean()), 4),
            "genuine_habits_outside_mean": round(float(g.mean()) * n_habits, 1),
            "other_habits_outside_mean": round(float(o.mean()) * n_habits, 1),
            "auc": round(auc(g, o), 4),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=_ROOT / "validation" / "corpus")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    info = feature_info()
    dims = [d for d, c in enumerate(ALL_FEATURE_CODES) if info[c]["kind"] == "measured"]
    report = {"design": {"n_past": N_PAST, "cells": list(CELLS), "rules": list(RULES)}, "cells": {}}
    for length in CELLS:
        rows = run_cell(args.corpus, length, dims)
        report["cells"][str(length)] = summarise(rows, len(dims))
        print(json.dumps({str(length): report["cells"][str(length)]}, indent=2), flush=True)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
