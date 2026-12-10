"""Comparison habits: do they tell a writer's own paper from someone else's?

The seven comparison habits (``constants.MUSICAL_COMPARISON_CODES`` +
``COMPARISON_CODES``) compare one paper with a student's past papers. They
never enter the score; teachers see this paper's value as "not compared". A
comparison that means anything should read differently when the paper is the
same writer's than when it is someone else's, compared with the same past
papers. On the dev papers only (``sample.papers("dev")``; the holdout authors
are never opened), for each author with at least four papers:

* a fold takes 3 of the author's papers as "past papers" and a 4th as
  "this paper" (same author), and one paper by a different author of the same
  kind (seminary with seminary, published with published) as "this paper"
  against the same past papers (other author);
* AUC per habit, in the direction the habit's name gives (a divergence is
  higher for the other author; a likelihood, proximity or consistency is
  higher for the same author). 0.5 = no better than chance; below 0.5 = the
  wrong way round. Ties count half.

Also reported per habit: how often it gives no reading (0.5), whether raw
values exceed ``NORM_BOUNDS``, Spearman with this paper's word count, and rank
agreement (Spearman) of the engine's raw value with a small independent
reference written from the textbook formula (the G test of homogeneity by
``scipy`` for the divergences, cosine by hand for topics, on a separate
tokenisation of the stored text); and whether the argument-step order in a
held-out paper is more likely than the same steps shuffled.

    .venv/bin/python -m validation.habit_accuracy.comparison_check --measurement fs3
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from original.constants import (
    COMPARISON_CODES,
    FUNCTION_WORDS,
    MUSICAL_COMPARISON_CODES,
    NORM_BOUNDS,
)
from original.features import comparison_v3, pipeline
from original.features import feature_flags as ff
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

from .sample import author_of, papers

ROOT = Path(__file__).resolve().parents[2]
RESULTS = Path(__file__).parent / "results"
CODES = list(MUSICAL_COMPARISON_CODES) + list(COMPARISON_CODES)
#: Codes where a higher value means "more different".
HIGHER_IS_DIFFERENT = {"char_trigram_profile_divergence", "function_word_profile_divergence"}
PAPERS_PER_AUTHOR = 7
FOLDS_PER_AUTHOR = 4
SEED = 20261207


# ── Engine values (the same code compute_full_features runs, cached) ────────


def _install_caches() -> None:
    """Cache each paper's profile so a paper used in several folds is read once.
    ``build_aggregate_baseline_profiles`` and ``comparison_v3.compare`` look the
    profile functions up by module name, so the cached versions are used."""
    if getattr(pipeline.extract_profiles, "_cached", False):
        return
    raw_v1 = pipeline.extract_profiles
    raw_v3 = comparison_v3.paper_profile

    @functools.cache
    def v1(text: str, _key=None):
        return raw_v1(text)

    @functools.cache
    def v3(text: str, _key=None):
        return raw_v3(text)

    def cached_v1(text):
        return v1(text, ff.cache_key())

    def cached_v3(text):
        return v3(text, ff.cache_key())

    cached_v1._cached = True  # type: ignore[attr-defined]
    pipeline.extract_profiles = cached_v1
    comparison_v3.paper_profile = cached_v3


def engine_values(text: str, past: list[str]) -> tuple[dict, dict]:
    """(0-1 values, raw values) of the seven codes, as ``compute_full_features``
    computes them under the measurement in force."""
    if ff.text_v3():
        norm = comparison_v3.compare(text, past)
        this = comparison_v3.paper_profile(text)
        prev = [comparison_v3.paper_profile(t) for t in past]
        raw = comparison_v3.raw_comparisons(this, prev)
        return norm, raw
    sub = pipeline.extract_profiles(text)
    base = pipeline.build_aggregate_baseline_profiles(past)
    raw2 = pipeline.compute_comparison_features(sub, base)
    norm = dict(pipeline.normalise_comparison_features(raw2))
    norm.update(pipeline.compute_tier9_comparison(sub, base))
    try:
        norm.update(pipeline.compute_tier10_comparison(sub, base))
    except ValueError:
        # v1 stacks each past paper's own TF-IDF columns; when one past paper
        # has under 300 distinct words the shapes differ and it raises, so
        # compute_full_features raises and context/pipeline.py falls back to
        # extract_features: every comparison code is the 0.5 placeholder.
        norm = {c: 0.5 for c in CODES}
        return norm, {c: None for c in CODES} | {"_v1_error": True}
    norm.update(pipeline.compute_tier11_comparison(sub, base))
    raw = {c: norm[c] for c in CODES}
    raw.update(raw2)
    return norm, raw


# ── Independent references (textbook formulas, own tokenisation) ────────────


def _excess_jsd(p: Counter, q: Counter) -> float:
    """Chance-corrected divergence from the textbook G test of homogeneity:
    (G - dof) / (2 N ln 2), floored at 0, with G from ``scipy`` on the 2 x K
    table (Grosse et al. 2002: G = 2 N ln 2 times the size-weighted JSD)."""
    from scipy.stats import chi2_contingency

    keys = sorted(k for k in set(p) | set(q) if p.get(k, 0) + q.get(k, 0) > 0)
    table = np.array([[p.get(k, 0) for k in keys], [q.get(k, 0) for k in keys]], dtype=float)
    g, _, dof, _ = chi2_contingency(table, correction=False, lambda_="log-likelihood")
    return max((g - dof) / (2 * table.sum() * math.log(2)), 0.0)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+(?:['’][a-z]+)?", text.lower())


def _ref_trigrams(text: str) -> Counter:
    t = " ".join(text.lower().split())
    return Counter(t[i : i + 3] for i in range(len(t) - 2))


_STOP = FUNCTION_WORDS | {"not", "all", "any", "more", "most", "such", "some", "very", "also"}


def _ref_content(text: str) -> Counter:
    return Counter(w for w in _words(text) if len(w) > 3 and w not in _STOP)


def _cos(a: Counter, b: Counter) -> float:
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def references(text: str, past: list[str]) -> dict[str, float]:
    """Chance-corrected divergence (bits) of character 3-grams and of function
    words, and raw-count cosine of content words, this paper against the past papers
    pooled. Read from the stored text with no preprocessing."""
    tri = Counter()
    fw = Counter()
    content = Counter()
    for t in past:
        tri.update(_ref_trigrams(t))
        fw.update(w for w in _words(t) if w in FUNCTION_WORDS)
        content.update(_ref_content(t))
    return {
        "char_trigram_profile_divergence": _excess_jsd(_ref_trigrams(text), tri),
        "function_word_profile_divergence": _excess_jsd(
            Counter(w for w in _words(text) if w in FUNCTION_WORDS), fw
        ),
        "semantic_centroid_proximity": _cos(_ref_content(text), content),
    }


# ── Statistics ───────────────────────────────────────────────────────────────


def auc(same: list[float], other: list[float], higher_is_same: bool) -> float | None:
    if not same or not other:
        return None
    wins = 0.0
    for s in same:
        for o in other:
            if s == o:
                wins += 0.5
            elif (s > o) == higher_is_same:
                wins += 1
    return round(wins / (len(same) * len(other)), 3)


def spearman(a: list[float], b: list[float]) -> float | None:
    from scipy.stats import spearmanr

    pairs = [(x, y) for x, y in zip(a, b, strict=True) if x is not None and y is not None]
    if len(pairs) < 5 or len({x for x, _ in pairs}) < 2:
        return None
    return round(float(spearmanr(*zip(*pairs, strict=True)).statistic), 3)


# ── Step order versus shuffled ───────────────────────────────────────────────


def step_order_gain(sequences: dict[str, list[list[str]]], rng: random.Random) -> dict:
    """Mean log-likelihood per step of a held-out paper's real step order under
    the Markov model of the author's 3 past papers (add-0.1, as
    ``tier9.compute_tier9_comparison``), minus the mean over 200 shuffles of
    the same steps. 0 = order carries nothing beyond which steps are used."""
    from original.features.tier9 import _MOVE_IDX

    def ll(m, s):
        return float(
            np.mean(
                [math.log(m[_MOVE_IDX[a]][_MOVE_IDX[b]]) for a, b in zip(s, s[1:], strict=False)]
            )
        )

    gains = []
    for seqs in sequences.values():
        for i in range(len(seqs) - 3):
            past, this = seqs[i : i + 3], seqs[i + 3]
            if len(this) < 3:
                continue
            m = np.full((6, 6), 0.1)
            for s in past:
                for a, b in zip(s, s[1:], strict=False):
                    m[_MOVE_IDX[a]][_MOVE_IDX[b]] += 1
            m /= m.sum(axis=1, keepdims=True)
            shuffled = []
            for _ in range(200):
                t = this[:]
                rng.shuffle(t)
                shuffled.append(ll(m, t))
            gains.append(ll(m, this) - float(np.mean(shuffled)))
    g = np.array(gains)
    return {
        "folds": len(gains),
        "mean_gain_nats_per_step": round(float(g.mean()), 4) if len(g) else None,
        "sd": round(float(g.std()), 4) if len(g) else None,
        "share_above_zero": round(float((g > 0).mean()), 3) if len(g) else None,
    }


def _moves(text: str) -> list[str]:
    from original.features.tier9 import _build_move_sequence, move_sequence_v3

    prose, _ = preprocess(text)
    doc = TextDoc(prose)
    return move_sequence_v3(doc) if ff.text_v3() else _build_move_sequence(doc)


# ── Run ──────────────────────────────────────────────────────────────────────


def _family(author: str) -> str:
    return "seminary" if author.startswith("seminary_") else "published"


def folds(seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    by_author: dict[str, list[Path]] = defaultdict(list)
    for p in papers("dev"):
        by_author[author_of(p.name)].append(p)
    chosen = {}
    for author in sorted(by_author):
        ps = sorted(by_author[author])
        rng.shuffle(ps)
        if len(ps) >= 4:
            chosen[author] = ps[:PAPERS_PER_AUTHOR]
    out = []
    for author, ps in chosen.items():
        others = [a for a in chosen if a != author and _family(a) == _family(author)]
        for i in range(min(FOLDS_PER_AUTHOR, len(ps) - 3)):
            past = [ps[(i + k) % len(ps)] for k in range(3)]
            this = ps[(i + 3) % len(ps)]
            other_author = rng.choice(others)
            other = rng.choice(chosen[other_author])
            out.append(
                {"author": author, "past": past, "same": this, "other": other,
                 "other_author": other_author}
            )  # fmt: skip
    return out


def run(measurement: str) -> dict:
    _install_caches()
    trials = folds()
    rows = []
    with ff.measuring(measurement):
        for f in trials:
            past = [p.read_text() for p in f["past"]]
            for kind in ("same", "other"):
                text = f[kind].read_text()
                norm, raw = engine_values(text, past)
                rows.append(
                    {"author": f["author"], "kind": kind, "paper": f[kind].name,
                     "past": [p.name for p in f["past"]], "value": norm, "raw": raw,
                     "words": len(text.split()),
                     "reference": references(text, past)}
                )  # fmt: skip
        seqs: dict[str, list[list[str]]] = defaultdict(list)
        for f in trials:
            for p in f["past"] + [f["same"]]:
                if p.name not in {n for n, _ in seqs[f["author"]]}:
                    seqs[f["author"]].append((p.name, _moves(p.read_text())))
        order = step_order_gain(
            {a: [s for _, s in v] for a, v in seqs.items()}, random.Random(SEED)
        )
    habits = {}
    for code in CODES:
        same = [r["value"][code] for r in rows if r["kind"] == "same"]
        other = [r["value"][code] for r in rows if r["kind"] == "other"]
        raws = [r["raw"][code] for r in rows]
        lo, hi = NORM_BOUNDS[code]
        entry = {
            "auc_same_vs_other": auc(same, other, code not in HIGHER_IS_DIFFERENT),
            "no_reading_share": round(sum(v == 0.5 for v in same + other) / len(rows), 3),
            "raw_outside_norm_bounds": sum(
                1 for v in raws if v is not None and not (lo <= v <= hi)
            ),
            "raw_range": [
                round(min(v for v in raws if v is not None), 4),
                round(max(v for v in raws if v is not None), 4),
            ]
            if any(v is not None for v in raws)
            else None,
        }
        # A comparison that follows this paper's length restates length.
        entry["spearman_with_this_paper_words"] = spearman(
            [r["raw"][code] for r in rows], [r["words"] for r in rows]
        )
        ref_rows = [r for r in rows if code in r["reference"]]
        if ref_rows:
            entry["reference_spearman"] = spearman(
                [r["raw"][code] for r in ref_rows], [r["reference"][code] for r in ref_rows]
            )
            entry["reference_auc"] = auc(
                [r["reference"][code] for r in ref_rows if r["kind"] == "same"],
                [r["reference"][code] for r in ref_rows if r["kind"] == "other"],
                code not in HIGHER_IS_DIFFERENT,
            )
        habits[code] = entry
    return {
        "measurement": measurement,
        "split": "dev",
        "trials_where_compute_full_features_raised": sum(
            1 for r in rows if r["raw"].get("_v1_error")
        ),
        "folds": len(trials),
        "authors": sorted({f["author"] for f in trials}),
        "design": f"{PAPERS_PER_AUTHOR} papers per author, up to {FOLDS_PER_AUTHOR} folds of "
        "3 past + 1 same-author paper, other author of the same kind, seed " + str(SEED),
        "habits": habits,
        "step_order_vs_shuffled": order,
        "trials": [
            {k: r[k] for k in ("author", "kind", "paper", "past")}
            | {"value": {c: round(r["value"][c], 4) for c in CODES}}
            for r in rows
        ],
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--measurement", default="v1", choices=sorted(ff.MEASUREMENTS))
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    result = run(args.measurement)
    out = args.out or RESULTS / f"comparison_{args.measurement}_dev.json"
    out.write_text(json.dumps(result, indent=1) + "\n")
    for code, h in result["habits"].items():
        print(f"{code:36s} {h}")
    print("step order vs shuffled:", result["step_order_vs_shuffled"])
    print("wrote", out.relative_to(ROOT) if out.is_relative_to(ROOT) else out)


if __name__ == "__main__":
    main()
