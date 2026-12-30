"""Measure the study's papers once (v1 and fs3), keep vectors and texts.

    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.writing_mixes.extract [--jobs 4]

Writes validation/writing_mixes/papers.pkl (not committed). Only the writers
``validation/habit_weights/pools.py`` already opened for development, plus
those writers' one set-topic essay (riddell_juola ``control``). Papers are cut
at a paragraph (or sentence) end near 600 words; a second copy of each
writer's later papers is cut near 300. Not student writing.
"""

from __future__ import annotations

import argparse
import pickle
import re
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from validation.habit_weights.pools import all_docs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "papers.pkl"
CONTROL = "validation/adversarial/corpus/riddell_juola/control"
N_PAST, N_NEW = 3, 6


def cut(text: str, n: int) -> str:
    out: list[str] = []
    k = 0
    for p in re.split(r"\n\s*\n", text):
        w = len(p.split())
        if k >= n / 2 and k + w > n * 1.25:
            break
        if k + w > n * 1.5:  # one very long paragraph: stop at a sentence end
            q = " ".join(p.split()[: max(0, n - k)])
            ends = list(re.finditer(r"[.?!][\"')]?\s", q))
            out.append(q[: ends[-1].end()].strip() if ends else q)
            break
        out.append(p)
        k += w
        if k >= n:
            break
    return "\n\n".join(out).strip()


def jobs() -> list[tuple[str, str, str, int]]:
    docs = [(d.writer, d.group, d.path) for d in all_docs()]
    out = [(w, g, p, 600) for w, g, p in docs]
    by = defaultdict(list)
    for w, g, p in docs:
        if g != "ai":
            by[w].append(p)
    out += [
        (w, "short", p, 300) for w, ps in by.items() for p in sorted(ps)[N_PAST : N_PAST + N_NEW]
    ]
    for p in sorted((ROOT / CONTROL).glob("*.txt")):
        if f"rj_{p.stem}" in by:
            out.append((f"rj_{p.stem}", "set_topic", str(p.relative_to(ROOT)), 600))
    return out


def _one(a: tuple[str, str, str, int]) -> dict | None:
    from original.features import feature_flags as ff
    from original.features.pipeline import feature_vector
    from original.measurement import unmeasured_of

    w, g, p, n = a
    text = cut((ROOT / p).read_text(encoding="utf-8", errors="replace"), n)
    if len(text.split()) < 220:
        return None
    with ff.measuring("v1"):
        v1 = feature_vector(text)
    with ff.measuring("fs3"):
        fs3 = feature_vector(text)
    return {
        "writer": w, "group": g, "path": p, "words": len(text.split()), "text": text,
        "v1": np.asarray(v1), "fs3": np.asarray(fs3),
        "unmeasured": sorted(unmeasured_of(text, "fs3") or ()),
    }  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    todo = jobs()
    rows = []
    with ProcessPoolExecutor(a.jobs) as ex:
        for i, r in enumerate(ex.map(_one, todo, chunksize=4)):
            if r is not None:
                rows.append(r)
            if i % 100 == 0:
                print(f"{i}/{len(todo)}", flush=True)
    OUT.write_bytes(pickle.dumps(rows))
    print(f"wrote {OUT} ({len(rows)} of {len(todo)})")


if __name__ == "__main__":
    main()
