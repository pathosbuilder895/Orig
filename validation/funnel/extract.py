"""Measure every paper the funnel study reads, once (see README.md).

    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.funnel.extract --jobs 4

Writes validation/funnel/papers.pkl (not committed): per paper the 109 habits
and rule D's two n-gram profiles. Measuring is not scoring; run.py decides
which writers are read. Not student writing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V = ROOT / "validation"
RJ = V / "adversarial/corpus/riddell_juola"
OUT = HERE / "papers.pkl"
MIN_WORDS = 300
CUT_WORDS = 500


def first_words(text: str, n: int = CUT_WORDS) -> str:
    """The first n words, line and paragraph breaks kept."""
    spans = [m.end() for m in re.finditer(r"\S+", text)]
    return text if len(spans) <= n else text[: spans[n - 1]]


def is_check(rj_id: str) -> bool:
    """Odd sha256 = the G9P hold-out half (validation/habit_weights/pools.py)."""
    return int(hashlib.sha256(rj_id.encode()).hexdigest(), 16) % 2 == 1


def papers() -> list[dict]:
    """Every paper: set, writer, theme label (None for Riddell-Juola) and text."""
    out = []
    for f in sorted((RJ / "baselines").glob("*/*.txt")):
        t = f.read_text(encoding="utf-8")
        if len(t.split()) >= MIN_WORDS:
            s = "check" if is_check(f.parent.name) else "build"
            out.append(dict(set=s, writer=f.parent.name, theme=None, id=f.stem, text=t))
    for f in sorted((RJ / "control").glob("*.txt")):
        t = f.read_text(encoding="utf-8")
        out.append(dict(set="prompt", writer=f.stem, theme="prompt", id=f"prompt_{f.stem}", text=t))
    m = json.loads((V / "pan20_cross_fandom/manifest.json").read_text(encoding="utf-8"))
    for e in m["entries"]:
        t = first_words((V / "pan20_cross_fandom/corpus" / e["filename"]).read_text("utf-8"))
        out.append(
            dict(set="fandom", writer=e["author_id"], theme=e["prompt"], id=e["filename"], text=t)
        )
    m = json.loads((V / "public_authors/cross_work_manifest.json").read_text(encoding="utf-8"))
    for e in m["entries"]:
        t = first_words((V / "public_authors/cross_work_corpus" / e["filename"]).read_text("utf-8"))
        out.append(
            dict(set="works", writer=e["author_id"], theme=e["work_id"], id=e["filename"], text=t)
        )
    return out


def _one(text: str) -> tuple[np.ndarray, dict, dict]:
    from original.constants import ALL_FEATURE_CODES
    from original.features.pipeline import extract_features
    from original.rule_d.textprofile import vectorizers

    fd = extract_features(text)
    v = vectorizers()
    x = np.array([fd[c] for c in ALL_FEATURE_CODES], dtype=np.float64)
    return x, v["char"].profile(text), v["masked"].profile(text)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    P = papers()
    with ProcessPoolExecutor(a.jobs) as ex:
        for k, (p, r) in enumerate(
            zip(P, ex.map(_one, [p["text"] for p in P], chunksize=4), strict=True)
        ):
            p["x"], p["char"], p["masked"] = r
            if k % 200 == 0:
                print(f"{k}/{len(P)}", flush=True)
    with OUT.open("wb") as f:
        pickle.dump(P, f)
    print(f"wrote {OUT} ({len(P)} papers)")


if __name__ == "__main__":
    main()
