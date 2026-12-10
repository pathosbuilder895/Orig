"""QUOTE_STRIP_ENABLED: how many words leave the measured prose, and does
honest vs other-writer separation move?

    .venv/bin/python -m validation.quote_strip.run [--out report.json]

Two arms, identical inputs, every paper (past and new) measured the same way
in each arm: ``v1`` (today's rules: quotations over 40 words and indented
blocks left out) and ``quote`` (also every double-quoted quotation of 8 words
or more, ``features/quotes.py``).

Corpus: the dev authors of validation/corpus/ (the list in
validation/fs3_unmeasured/run.py; holdout authors never read here).

1. Words removed: each whole dev paper measured under both arms; words in
   the measured prose under ``v1`` minus under ``quote``.
2. Separation: one author = one pseudo-student, built as in
   validation/fs3_unmeasured/run.py: the author's papers joined, the first
   4 x B words are 4 past papers of B words, the rest cut into new papers of
   L words (at most 10 per author), no word on both sides; other-writer
   trials are the first 3 new papers of every other author. Slices are cut
   by words, so a quotation cut at a slice edge has no closing mark and is
   kept (the rule fails safe). Flag = schedule_conversation or escalate
   under ScoringConfig() defaults. AUC of deviation_score, genuine vs other;
   the 95% interval of the AUC difference resamples authors (1,000 draws,
   seed 20261210).

Published prose and synthetic seminary papers, not student writing; one
corpus, no held-out lock. Descriptive, not a validation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from original.features import feature_flags as ff  # noqa: E402
from original.features.pipeline import extract_features, feature_vector  # noqa: E402
from original.features.preprocess import preprocess  # noqa: E402
from original.quantum.scoring import ScoringConfig  # noqa: E402
from original.quantum.scoring import score as quantum_score  # noqa: E402
from original.quantum.state import BaselineSample, StudentState  # noqa: E402
from validation.fs3_unmeasured.run import (  # noqa: E402
    AUTHORS,
    FLAGGED,
    IMPOSTOR_PER_PAIR,
    N_BASELINE,
    _words,
    split_author,
)
from validation.short_regime.stats import auc  # noqa: E402

ARMS = ("v1", "quote")
CELLS = [(1200, 600), (600, 600)]
SEED = 20261210
_CACHE: dict[tuple[str, str], tuple[np.ndarray, dict]] = {}


def _features(text: str, arm: str):
    key = (hashlib.sha256(text.encode()).hexdigest(), arm)
    if key not in _CACHE:
        with ff.measuring(arm):
            _CACHE[key] = (feature_vector(text), extract_features(text))
    return _CACHE[key]


def words_removed(corpus: Path) -> dict:
    per_author: dict[str, list[tuple[int, int]]] = {}
    for author in AUTHORS:
        for f in sorted(corpus.glob(f"{author}_*.txt")):
            text = f.read_text(encoding="utf-8")
            with ff.measuring("v1"):
                before = len(preprocess(text)[0].split())
            with ff.measuring("quote"):
                after = len(preprocess(text)[0].split())
            per_author.setdefault(author, []).append((before - after, before))
    allrows = [r for rows in per_author.values() for r in rows]
    gone = [d for d, _ in allrows]
    return {
        "papers": len(allrows),
        "papers_with_removal": sum(d > 0 for d in gone),
        "median_words_removed": statistics.median(gone),
        "max_words_removed": max(gone),
        "mean_words_removed": round(statistics.mean(gone), 1),
        "share_of_measured_words_removed": round(sum(gone) / sum(n for _, n in allrows), 4),
        "by_author": {
            a: {
                "papers": len(rows),
                "median": statistics.median(d for d, _ in rows),
                "max": max(d for d, _ in rows),
                "share": round(sum(d for d, _ in rows) / sum(n for _, n in rows), 4),
            }
            for a, rows in per_author.items()
        },
    }


def _state(author: str, baseline: list[str], arm: str) -> StudentState:
    samples = [
        BaselineSample(text=t, vector=_features(t, arm)[0], provenance="verified", auth_weight=1.0)
        for t in baseline
    ]
    return StudentState(student_id=f"qs:{author}", samples=samples)


def _score(state: StudentState, text: str, arm: str, n_tokens: int) -> tuple[float, bool]:
    vec, fd = _features(text, arm)
    with ff.measuring(arm):
        res = quantum_score(
            state=state,
            submission_vector=vec,
            feature_dict=fd,
            n_tokens=n_tokens,
            scoring_config=ScoringConfig(),
        )
    return float(res.authorship.deviation_score), res.recommendation.action in FLAGGED


def run_cell(corpus: Path, base_len: int, probe_len: int) -> list[dict]:
    material = {}
    for author in AUTHORS:
        words = _words(corpus, author)
        if len(words) >= N_BASELINE * base_len + IMPOSTOR_PER_PAIR * probe_len:
            material[author] = split_author(words, base_len, probe_len)
    rows = []
    for author, (baseline, probes) in material.items():
        states = {arm: _state(author, baseline, arm) for arm in ARMS}
        trials = [("genuine", t, author) for t in probes] + [
            ("other", t, other)
            for other, (_b, other_probes) in material.items()
            if other != author
            for t in other_probes[:IMPOSTOR_PER_PAIR]
        ]
        for kind, text, writer in trials:
            row = {"kind": kind, "author": author, "writer": writer}
            for arm in ARMS:
                row[arm], row[f"{arm}_flag"] = _score(states[arm], text, arm, probe_len)
            rows.append(row)
    return rows


def _auc(rows: list[dict], arm: str) -> float:
    g = [r[arm] for r in rows if r["kind"] == "genuine"]
    o = [r[arm] for r in rows if r["kind"] == "other"]
    return float(auc(np.array(g), np.array(o)))


def summarise(rows: list[dict], exclude: frozenset[str] = frozenset()) -> dict:
    rows = [r for r in rows if r["author"] not in exclude and r["writer"] not in exclude]
    g = [r for r in rows if r["kind"] == "genuine"]
    o = [r for r in rows if r["kind"] == "other"]
    out: dict = {"genuine": len(g), "other": len(o), "authors": len({r["author"] for r in g})}
    for arm in ARMS:
        out[arm] = {
            "auc": round(_auc(rows, arm), 4),
            "honest_flag_rate": round(float(np.mean([r[f"{arm}_flag"] for r in g])), 4),
            "catch_rate": round(float(np.mean([r[f"{arm}_flag"] for r in o])), 4),
            "mean_dev_genuine": round(float(np.mean([r[arm] for r in g])), 4),
            "mean_dev_other": round(float(np.mean([r[arm] for r in o])), 4),
        }
    authors = sorted({r["author"] for r in g})
    rng = np.random.default_rng(SEED)
    diffs = []
    for _ in range(1000):
        pick = rng.choice(authors, size=len(authors), replace=True)
        sample = [r for a in pick for r in rows if r["author"] == a]
        if {r["kind"] for r in sample} == {"genuine", "other"}:
            diffs.append(_auc(sample, "quote") - _auc(sample, "v1"))
    out["auc_diff"] = round(out["quote"]["auc"] - out["v1"]["auc"], 4)
    out["auc_diff_95"] = [round(float(np.percentile(diffs, p)), 4) for p in (2.5, 97.5)]
    out["mean_abs_dev_change_genuine"] = round(
        float(np.mean([abs(r["quote"] - r["v1"]) for r in g])), 4
    )
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(_ROOT / "validation" / "corpus"))
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    corpus = Path(args.corpus)
    report: dict = {"words_removed": words_removed(corpus)}
    print(json.dumps(report["words_removed"], indent=1))
    for b, length in CELLS:
        rows = run_cell(corpus, b, length)
        key = f"{b}/{length}"
        report[key] = {
            "all": summarise(rows),
            # paine's papers are mostly a novel's dialogue: the writer's own
            # words inside quotation marks (README, "Dialogue").
            "without_paine": summarise(rows, frozenset({"paine"})),
        }
        print(f"cell past {b} / new {length}:", json.dumps(report[key], indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
