"""Measure every study document once and keep the vectors.

    .venv/bin/python -m validation.habit_weights.extract [--jobs 4]

Writes validation/habit_weights/vectors_<measurement>.npz (writer, group,
path, word count and the 109-wide vector per document). Measurement is the
default one (FEATURE_SET unset, as on the pilot) unless FEATURE_SET is set.

    .venv/bin/python -m validation.habit_weights.extract --measurement fs3

measures under a named measurement id instead (``features/feature_flags.py``
``MEASUREMENTS``) and, for a FEATURE_SET=3 id, also stores which habits each
document gave nothing to measure (``unmeasured``, one row per document, the
rule the score route uses), so the fit can leave those placeholders out.
"""

from __future__ import annotations

import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from validation.habit_weights.pools import MIN_WORDS, all_docs, read_text

OUT = Path(__file__).resolve().parent


def _one(args: tuple) -> tuple[str, int, np.ndarray | None, np.ndarray | None]:
    from original.constants import ALL_FEATURE_CODES
    from original.features import feature_flags as ff
    from original.features.pipeline import feature_vector
    from original.measurement import unmeasured_of
    from validation.habit_weights.pools import Doc

    *doc_args, measurement = args
    doc = Doc(*doc_args)
    text = read_text(doc)
    n = len(text.split())
    if n < MIN_WORDS:
        return doc.path, n, None, None
    if measurement is None:
        return doc.path, n, feature_vector(text), None
    with ff.measuring(measurement):
        vec = feature_vector(text)
    codes = set(unmeasured_of(text, measurement) or ())
    mask = np.array([c in codes for c in ALL_FEATURE_CODES], dtype=bool)
    return doc.path, n, vec, mask


def measurement_tag() -> str:
    fs = os.environ.get("FEATURE_SET", "1").strip() or "1"
    return "v1" if fs == "1" else f"fs{fs}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--measurement", default=None, help="a measurement id, e.g. fs3 or fs3+quote")
    a = ap.parse_args()
    docs = all_docs()
    rows = []
    with ProcessPoolExecutor(a.jobs) as ex:
        for i, (_path, n, vec, mask) in enumerate(
            ex.map(_one, [(d.writer, d.group, d.path, a.measurement) for d in docs], chunksize=4)
        ):
            if vec is not None:
                d = docs[i]
                rows.append((d.writer, d.group, d.path, n, vec, mask))
            if i % 50 == 0:
                print(f"{i}/{len(docs)}", flush=True)
    tag = measurement_tag() if a.measurement is None else a.measurement.replace("+", "_")
    out = OUT / f"vectors_{tag}.npz"
    arrays = dict(
        writer=np.array([r[0] for r in rows]),
        group=np.array([r[1] for r in rows]),
        path=np.array([r[2] for r in rows]),
        words=np.array([r[3] for r in rows]),
        X=np.vstack([r[4] for r in rows]),
    )
    if a.measurement is not None:
        arrays["measurement"] = np.array(a.measurement)
        if rows[0][5] is not None:
            arrays["unmeasured"] = np.vstack([r[5] for r in rows])
    np.savez_compressed(out, **arrays)
    print(f"wrote {out} ({len(rows)} documents)")


if __name__ == "__main__":
    main()
