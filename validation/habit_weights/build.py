"""Build original/data/habit_reference_v1.json from the study vectors.

    .venv/bin/python -m validation.habit_weights.build

Uses every document ``extract.py`` measured (writers declared in pools.py),
both study halves together. The file is plain JSON: per-habit within-writer
and between-writer variance (the habit weights come from these), and the
mean and spread of each reference group (general writers, theology writers,
AI-written papers).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from original.quantum.habit_weights import REFERENCE_PATH, discrimination_factor, fit_reference

HERE = Path(__file__).resolve().parent


def main() -> None:
    z = np.load(HERE / "vectors_v1.npz")
    cohorts = np.array([
        "ai" if g == "ai" else "theology" if g == "theology" else "crowd" if w.startswith("rj_") else "published"
        for w, g in zip(z["writer"].tolist(), z["group"].tolist())
    ])
    # Between-writer spread measured inside each source of writers (study
    # arm "fisher_cohort"): a class is one source.
    ref = fit_reference(z["X"], z["writer"], z["group"], cohorts)

    def r6(v):
        return [round(float(x), 6) for x in v] if v is not None else None

    ref["within_var"] = r6(ref["within_var"])
    ref["between_var"] = r6(ref["between_var"])
    for g in ref["groups"].values():
        g["mean"] = r6(g["mean"])
        g["spread"] = r6(g["spread"])
    ref["schema_version"] = 1
    ref["measurement"] = "v1"
    ref["between_var_pooled_within"] = ["crowd", "published", "theology"]
    ref["provenance"] = {
        "built_by": "validation/habit_weights/build.py",
        "writers": "validation/habit_weights/pools.py",
        "study": "validation/habit_weights/report_v1.json",
        "note": "Published, crowd-sourced, theology and Claude-written text. Not student writing.",
    }
    REFERENCE_PATH.write_text(json.dumps(ref, indent=1) + "\n", encoding="utf-8")
    f = discrimination_factor(ref)
    print(f"wrote {REFERENCE_PATH}: {ref['n_writers']} writers, {ref['n_documents']} papers, "
          f"factor range {f.min():.2f}-{f.max():.2f}")


if __name__ == "__main__":
    main()
