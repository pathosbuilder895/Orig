"""Measure every study paper (and its short openings) once and keep the vectors.

    .venv/bin/python -m validation.steady_habits.extract [--jobs 4]

Writes validation/steady_habits/vectors.npz (not committed): per row the
writer, genre, home flag, cohort, key, length tag ("whole", "250", "400"),
word count, the 109-wide vector and the opportunity mask (habits with
nothing to measure). Default measurement (v1), as on the pilot.
"""

from __future__ import annotations

import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from validation.steady_habits.pools import SHORT_LENGTHS, SHORT_MIN_WHOLE, all_papers, excerpt

OUT = Path(__file__).resolve().parent / "vectors.npz"


def _one(text: str) -> tuple[np.ndarray, np.ndarray]:
    from original.features.opportunity import unmeasured_mask
    from original.features.pipeline import feature_vector

    return feature_vector(text), unmeasured_mask(text)


def jobs() -> list[tuple[int, str, str]]:
    """(paper index, length tag, text) for every measurement to make."""
    out = []
    for i, p in enumerate(all_papers()):
        out.append((i, "whole", p.text))
        if len(p.text.split()) >= SHORT_MIN_WHOLE:
            for n in SHORT_LENGTHS:
                ex = excerpt(p.text, n)
                if ex:
                    out.append((i, str(n), ex))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    a = ap.parse_args()
    papers = all_papers()
    todo = jobs()
    rows = []
    with ProcessPoolExecutor(a.jobs) as ex:
        for k, (vec, mask) in enumerate(ex.map(_one, [t for _, _, t in todo], chunksize=2)):
            i, tag, text = todo[k]
            p = papers[i]
            rows.append(
                (p.writer, p.genre, p.home, p.cohort, p.key, tag, len(text.split()), vec, mask)
            )
            if k % 50 == 0:
                print(f"{k}/{len(todo)}", flush=True)
    np.savez_compressed(
        OUT,
        writer=np.array([r[0] for r in rows]),
        genre=np.array([r[1] for r in rows]),
        home=np.array([r[2] for r in rows]),
        cohort=np.array([r[3] for r in rows]),
        key=np.array([r[4] for r in rows]),
        tag=np.array([r[5] for r in rows]),
        words=np.array([r[6] for r in rows]),
        X=np.vstack([r[7] for r in rows]),
        M=np.vstack([r[8] for r in rows]),
    )
    print(f"wrote {OUT} ({len(rows)} measurements)")


if __name__ == "__main__":
    main()
