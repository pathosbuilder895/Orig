"""FEATURE_SET=3: does a habit with nothing to measure move the score?

    .venv/bin/python -m validation.fs3_unmeasured.run

Under FEATURE_SET=3 the extractor puts the bounds midpoint (0.5) in place of
every habit registered in ``features/opportunity.py`` whose paper gave it
fewer opportunities than its floor. Three arms, identical inputs:

  pinned    the stored values as they are (0.5 placeholders in the past
            papers and in the new paper), OPPORTUNITY_MASK off: the
            behaviour before this fix.
  new_only  the new paper's unmeasured habits leave the comparison
            (OPPORTUNITY_MASK=on); past papers' placeholders still enter
            their mean and spread.
  fixed     new_only, and each past paper's unmeasured habits are left out
            of that habit's mean and spread (``measurement._without_unmeasured``
            and ``StudentState._unmeasured_rows``): what scoring now does for
            an fs3 measurement.

Corpus: the dev authors of validation/corpus/
(validation/habit_accuracy/sample.py; holdout authors never read here).
One author = one pseudo-student: the first 4 x B words are 4 past papers of
B words, the rest is cut into new papers of L words (at most 10 per author),
no word on both sides. Other-writer trials: the first 3 new papers of every
other author against the same past papers. Flag = recommendation at
schedule_conversation or escalate under ScoringConfig() defaults.

Published prose and synthetic seminary papers, not student writing; one
corpus, no held-out lock. Descriptive, not a validation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from original.features import feature_flags as ff  # noqa: E402
from original.features.opportunity import mask_from_counts, opportunity_counts  # noqa: E402
from original.features.pipeline import extract_features, feature_vector  # noqa: E402
from original.measurement import _without_unmeasured  # noqa: E402
from original.quantum.scoring import ScoringConfig  # noqa: E402
from original.quantum.scoring import score as quantum_score  # noqa: E402
from original.quantum.state import BaselineSample, StudentState  # noqa: E402
from validation.short_regime.stats import auc  # noqa: E402

AUTHORS = [
    "burke",
    "douglass",
    "paine",
    "fed_hamilton",
    "fed_jay",
    *[f"seminary_{i:02d}" for i in (1, 2, 4, 5, 6, 8, 9, 11)],
]
CELLS = [(1200, 300), (1200, 600), (300, 300)]
N_BASELINE = 4
MAX_GENUINE = 10
IMPOSTOR_PER_PAIR = 3
FLAGGED = {"schedule_conversation", "escalate"}
MEASUREMENT = "fs3"

_CACHE: dict[str, tuple[np.ndarray, dict, dict]] = {}


def _features(text: str) -> tuple[np.ndarray, dict, dict]:
    key = hashlib.sha256(text.encode()).hexdigest()
    if key not in _CACHE:
        with ff.measuring(MEASUREMENT):
            _CACHE[key] = (feature_vector(text), extract_features(text), opportunity_counts(text))
    return _CACHE[key]


def _unmeasured(text: str) -> frozenset[str]:
    with ff.measuring(MEASUREMENT):
        mask = mask_from_counts(_features(text)[2])
    from original.constants import ALL_FEATURE_CODES

    return frozenset(c for c, m in zip(ALL_FEATURE_CODES, mask, strict=True) if m)


def _words(corpus_dir: Path, author: str) -> list[str]:
    files = sorted(corpus_dir.glob(f"{author}_*.txt"))
    return "\n".join(f.read_text(encoding="utf-8") for f in files).split()


def split_author(words: list[str], base_len: int, probe_len: int):
    cut = N_BASELINE * base_len
    baseline = [" ".join(words[i : i + base_len]) for i in range(0, cut, base_len)]
    rest = words[cut:]
    probes = [
        " ".join(rest[i : i + probe_len]) for i in range(0, len(rest) - probe_len + 1, probe_len)
    ]
    if len(probes) > MAX_GENUINE:
        step = len(probes) / MAX_GENUINE
        probes = [probes[int(k * step)] for k in range(MAX_GENUINE)]
    return baseline, probes


def _states(author: str, baseline: list[str]) -> tuple[StudentState, StudentState, int]:
    samples = [
        BaselineSample(text=t, vector=_features(t)[0], provenance="verified", auth_weight=1.0)
        for t in baseline
    ]
    pinned = StudentState(student_id=f"fs3u:{author}", samples=list(samples))
    unmeasured = [_unmeasured(t) for t in baseline]
    imputed, rows = _without_unmeasured(samples, unmeasured)
    fixed = StudentState(student_id=f"fs3u:{author}", samples=imputed)
    fixed._unmeasured_rows = rows
    return pinned, fixed, sum(len(u) for u in unmeasured)


def _one(state, text, mode, n_tokens):
    vec, fd, counts = _features(text)
    with ff.measuring(MEASUREMENT):
        mask = mask_from_counts(counts) if mode == "on" else None
        res = quantum_score(
            state=state,
            submission_vector=vec,
            feature_dict=fd,
            n_tokens=n_tokens,
            scoring_config=ScoringConfig(opportunity_mask=mode),
            unmeasured_mask=mask,
        )
    return float(res.authorship.deviation_score), res.recommendation.action in FLAGGED


def trial(pinned, fixed, text, n_tokens) -> dict:
    p = _one(pinned, text, "off", n_tokens)
    n = _one(pinned, text, "on", n_tokens)
    f = _one(fixed, text, "on", n_tokens)
    return {
        "pinned": p[0],
        "new_only": n[0],
        "fixed": f[0],
        "pinned_flag": p[1],
        "new_only_flag": n[1],
        "fixed_flag": f[1],
        "n_unmeasured": len(_unmeasured(text)),
    }


def run_cell(corpus_dir: Path, base_len: int, probe_len: int) -> list[dict]:
    material = {}
    for author in AUTHORS:
        words = _words(corpus_dir, author)
        if len(words) >= N_BASELINE * base_len + IMPOSTOR_PER_PAIR * probe_len:
            material[author] = split_author(words, base_len, probe_len)
    rows = []
    for author, (baseline, probes) in material.items():
        pinned, fixed, past_unmeasured = _states(author, baseline)
        for text in probes:
            rows.append(
                {
                    "kind": "genuine",
                    "author": author,
                    "past_unmeasured": past_unmeasured,
                    **trial(pinned, fixed, text, probe_len),
                }
            )
        for other, (_b, other_probes) in material.items():
            if other == author:
                continue
            for text in other_probes[:IMPOSTOR_PER_PAIR]:
                rows.append(
                    {
                        "kind": "other",
                        "author": author,
                        "past_unmeasured": past_unmeasured,
                        **trial(pinned, fixed, text, probe_len),
                    }
                )
    return rows


def summarise(rows: list[dict]) -> dict:
    g = [r for r in rows if r["kind"] == "genuine"]
    o = [r for r in rows if r["kind"] == "other"]
    out = {
        "genuine": len(g),
        "other": len(o),
        "authors": len({r["author"] for r in g}),
        "genuine_with_unmeasured": round(np.mean([r["n_unmeasured"] > 0 for r in g]), 3)
        if g
        else None,
        "mean_unmeasured_new": round(float(np.mean([r["n_unmeasured"] for r in g])), 2)
        if g
        else None,
        "mean_unmeasured_past_total": round(float(np.mean([r["past_unmeasured"] for r in g])), 2)
        if g
        else None,
    }
    for arm in ("pinned", "new_only", "fixed"):
        gd = np.array([r[arm] for r in g])
        od = np.array([r[arm] for r in o])
        out[arm] = {
            "mean_dev_genuine": round(float(gd.mean()), 4) if g else None,
            "mean_dev_other": round(float(od.mean()), 4) if o else None,
            "honest_flag_rate": round(float(np.mean([r[f"{arm}_flag"] for r in g])), 4)
            if g
            else None,
            "catch_rate": round(float(np.mean([r[f"{arm}_flag"] for r in o])), 4) if o else None,
            "auc": round(float(auc(gd, od)), 4) if g and o else None,
        }
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(_ROOT / "validation" / "corpus"))
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    report = {}
    for b, length in CELLS:
        rows = run_cell(Path(args.corpus), b, length)
        report[f"{b}/{length}"] = summarise(rows)
        print(f"cell past {b} / new {length}:", json.dumps(report[f"{b}/{length}"], indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
