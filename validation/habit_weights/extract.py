"""Measure every study document once and keep the vectors.

    .venv/bin/python -m validation.habit_weights.extract [--jobs 4]

Writes validation/habit_weights/vectors_<measurement>.npz (writer, group,
path, word count and the 109-wide vector per document). Measurement is the
default one (FEATURE_SET unset, as on the pilot) unless FEATURE_SET is set.
"""

from __future__ import annotations

import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from validation.habit_weights.pools import MIN_WORDS, all_docs, read_text

OUT = Path(__file__).resolve().parent


def _one(args: tuple[str, str, str]) -> tuple[str, int, np.ndarray | None]:
    from original.features.pipeline import feature_vector
    from validation.habit_weights.pools import Doc

    doc = Doc(*args)
    text = read_text(doc)
    n = len(text.split())
    if n < MIN_WORDS:
        return doc.path, n, None
    return doc.path, n, feature_vector(text)


def measurement_tag() -> str:
    fs = os.environ.get("FEATURE_SET", "1").strip() or "1"
    return "v1" if fs == "1" else f"fs{fs}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    a = ap.parse_args()
    docs = all_docs()
    rows = []
    with ProcessPoolExecutor(a.jobs) as ex:
        for i, (path, n, vec) in enumerate(
            ex.map(_one, [(d.writer, d.group, d.path) for d in docs], chunksize=4)
        ):
            if vec is not None:
                d = docs[i]
                rows.append((d.writer, d.group, d.path, n, vec))
            if i % 50 == 0:
                print(f"{i}/{len(docs)}", flush=True)
    out = OUT / f"vectors_{measurement_tag()}.npz"
    np.savez_compressed(
        out,
        writer=np.array([r[0] for r in rows]),
        group=np.array([r[1] for r in rows]),
        path=np.array([r[2] for r in rows]),
        words=np.array([r[3] for r in rows]),
        X=np.vstack([r[4] for r in rows]),
    )
    print(f"wrote {out} ({len(rows)} documents)")


if __name__ == "__main__":
    main()
