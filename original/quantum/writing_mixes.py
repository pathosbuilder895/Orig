"""Two whole-paper comparisons: small everyday words, and grammar pairs (WRITING_MIXES).

Plain version, for a teacher. Everybody uses the same small words (the, of,
but, with) and puts the same kinds of words next to each other (a describing
word, then a noun). What differs is the balance: one writer leans on "but"
and "so", another on "of" and "which". No single small word says much, but
the whole balance does. Mosteller and Wallace (1963) settled who wrote the
disputed Federalist papers this way. This module compares the balance in the
new paper with the balance in the student's past papers.

Technical version. A paper's measured prose (the default cleaning: citations,
long quotations and lists of sources removed) gives two profiles: the rate
per 100 words of each word in the reference's word list, and the share of
each pair of neighbouring word classes in its pair list (spaCy ``pos_``;
punctuation is a class). Each entry becomes a z-score against a fixed group
of writers (``original/data/writing_mixes_v1.json``); the distance is
1 - cosine between the new paper's profile and the average profile of the
student's contributing past papers (cosine Delta, Evert et al. 2017).

``combine`` joins those two distances with the score they are added to
(today's ``deviation_score``, or the pattern distance's when PATTERN_DISTANCE
is on) by a fixed logistic formula, one per starting score, and maps the
result onto the product's bands, as ``pattern_distance.to_deviation_scale``
does. Evidence and limits: ``validation/writing_mixes/README.md``. Not
validated on student writing.
"""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..constants import ACTION_THRESHOLDS
from .pattern_distance import cosine_distance

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "writing_mixes_v1.json"
MIN_PAST_PAPERS = 3
MIN_WORDS = 200
BASES = ("v1", "fs3", "v1+pattern")
_CUT_KEYS = ("monitor", "schedule_conversation", "escalate")


@dataclass(frozen=True)
class MixDistances:
    """How far the new paper's two balances sit from the past papers' (0 to 2)."""

    small_words: float
    grammar_pairs: float


# ── the reference ─────────────────────────────────────────────────────────────


def _numbers(v: object, n: int, positive: bool = False) -> bool:
    if not isinstance(v, list) or len(v) != n:
        return False
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in v):
        return False
    return all(math.isfinite(x) and (not positive or x > 0) for x in v)


def _valid_base(b: object) -> bool:
    if not isinstance(b, dict):
        return False
    if not (
        _numbers(b.get("mean"), 3)
        and _numbers(b.get("sd"), 3, positive=True)
        and _numbers(b.get("coef"), 3)
        and _numbers([b.get("intercept")], 1)
    ):
        return False
    # A larger distance must never lower the result.
    if min(b["coef"]) < 0:
        return False
    cuts = b.get("cut_points")
    if not isinstance(cuts, dict) or not _numbers([cuts.get(k) for k in _CUT_KEYS], 3):
        return False
    m, s, e = (cuts[k] for k in _CUT_KEYS)
    return bool(0.0 < m < s < e < 1.0)


def _valid_profile(p: object) -> bool:
    if not isinstance(p, dict):
        return False
    items = p.get("items")
    if not isinstance(items, list) or not items or not all(isinstance(i, str) for i in items):
        return False
    n = len(items)
    return (
        len(set(items)) == n and _numbers(p.get("mean"), n) and _numbers(p.get("sd"), n, True)
    )


def _valid(ref: object) -> bool:
    if not isinstance(ref, dict) or not isinstance(ref.get("bases"), dict):
        return False
    if not _valid_profile(ref.get("small_words")) or not _valid_profile(ref.get("grammar_pairs")):
        return False
    return all(b in BASES and _valid_base(v) for b, v in ref["bases"].items())


@lru_cache(maxsize=4)
def _load(path: str) -> dict | None:
    try:
        ref = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return ref if _valid(ref) else None


def load_reference() -> dict | None:
    """The committed reference, or None (fail closed) when missing or malformed.
    ``WRITING_MIXES_PATH`` overrides the path (tests and studies)."""
    return _load(os.environ.get("WRITING_MIXES_PATH", "") or str(DATA_PATH))


# ── measuring a paper ─────────────────────────────────────────────────────────


@lru_cache(maxsize=256)
def _counts(text: str) -> tuple[int, dict[str, int], int, dict[str, int]]:
    """(words, word counts, tokens, word-class pair counts) of the measured
    prose. Always the default cleaning, whatever measurement the score uses,
    so one reference fits every paper."""
    from ..features import feature_flags as ff
    from ..features.preprocess import preprocess
    from ..features.spacy_model import load_view

    with ff.measuring("v1"):
        prose, _ = preprocess(text)
    doc = load_view(("parser", "ner", "lemmatizer"))(prose)
    words = [t.lower_ for t in doc if t.is_alpha or t.like_num]
    classes = ["CC" if t.pos_ == "CCONJ" else t.pos_ for t in doc if not t.is_space]
    pairs = Counter(f"{a}>{b}" for a, b in zip(classes, classes[1:], strict=False))
    return len(words), dict(Counter(words)), len(classes), dict(pairs)


def profiles(text: str, ref: dict) -> tuple[np.ndarray, np.ndarray] | None:
    """The two z-scored profiles of one paper, or None under ``MIN_WORDS``."""
    n, words, m, pairs = _counts(text)
    if n < MIN_WORDS:
        return None
    out = []
    for key, counts, scale in (
        ("small_words", words, 100.0 / n),
        ("grammar_pairs", pairs, 1.0 / m),
    ):
        p = ref[key]
        x = np.array([counts.get(i, 0) * scale for i in p["items"]], dtype=np.float64)
        out.append((x - np.asarray(p["mean"])) / np.asarray(p["sd"]))
    return out[0], out[1]


def mix_distances(new_text: str, past_texts: list[str], ref: dict | None) -> MixDistances | None:
    """Both distances, or None (abstain) with no reference, fewer than
    ``MIN_PAST_PAPERS`` past papers, or any paper too short or without text."""
    if ref is None or len(past_texts) < MIN_PAST_PAPERS:
        return None
    new = profiles(new_text, ref)
    if new is None:
        return None
    past = [profiles(t or "", ref) for t in past_texts]
    if any(p is None for p in past):
        return None
    d = [
        cosine_distance(new[k], np.mean([p[k] for p in past], axis=0))  # type: ignore[index]
        for k in (0, 1)
    ]
    return MixDistances(small_words=d[0], grammar_pairs=d[1])


# ── joining them to the score ─────────────────────────────────────────────────


def base_key(measurement: str, pattern_applied: bool) -> str:
    """Which starting score the formula is for. An id the reference has no
    formula for makes the reading abstain."""
    return f"{measurement}+pattern" if pattern_applied else measurement


def joined(base_score: float, d: MixDistances, b: dict) -> float:
    """The joined distance, 0 to 1."""
    x = (np.array([base_score, d.small_words, d.grammar_pairs]) - np.asarray(b["mean"])) / (
        np.asarray(b["sd"])
    )
    return float(1.0 / (1.0 + math.exp(-(float(b["intercept"]) + float(x @ np.asarray(b["coef"]))))))


def combine(base_score: float, d: MixDistances, ref: dict, key: str) -> float | None:
    """The joined distance on the ``deviation_score`` scale (the reference's
    cut points land on the product's band edges), or None when the reference
    has no formula for this starting score."""
    b = ref["bases"].get(key)
    if b is None:
        return None
    c = b["cut_points"]
    xs = [0.0, *(float(c[k]) for k in _CUT_KEYS), 1.0]
    ys = [0.0, *(float(ACTION_THRESHOLDS[k][0]) for k in _CUT_KEYS), 1.0]
    return float(np.clip(np.interp(joined(base_score, d, b), xs, ys), 0.0, 1.0))
