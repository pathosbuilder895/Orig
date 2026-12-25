"""Habit audit 2026-12-10, part C: paper-length and sentence-length artifacts
in four FEATURE_SET=3 habits.

* subordination_ratio: dependent clauses per 100 words, not per sentence
  (per sentence it restated sentence length, r 0.73).
* vocabulary_introduction_rate and repetition_gap_entropy: read on
  stretches of 250 words and averaged (whole-paper readings grew with paper
  length, r 0.39 and 0.37 with log length). Since 2026-12-24 every stretch of
  250 words is read, not back-to-back pieces: those left up to 249 closing
  words unread, and ten words added at the top re-cut every piece.
* filler_hedge_cluster_rate: softening words piled into one sentence, read on
  the same hedges "Use of
  hedging words" counts under fs3 (``tier3.hedge_spans``).

With FEATURE_SET unset, 1 or 2 every value is what it was.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2, tier3, tier5, tier7
from original.features.tier1 import TextDoc

with ff.measuring("fs3"):
    HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _filler(n: int, start: int = 0) -> list[str]:
    """n distinct made-up content words, each used once."""
    letters = "bcdfghjklmnpqrstvwxz"
    out = []
    i = start
    while len(out) < n:
        a, b, c = letters[i % 20], letters[(i // 20) % 20], letters[(i // 400) % 20]
        out.append(f"{a}o{b}a{c}u")
        i += 1
    return out


def _place(words: list[str], uses: dict[str, list[int]]) -> list[str]:
    words = list(words)
    for word, positions in uses.items():
        for p in positions:
            words[p] = word
    return words


def _text(words: list[str]) -> str:
    return " ".join(words) + "."


_REPEATED = ["river", "stone", "garden", "window", "letter"]


# ── the stretches ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "n, want",
    [
        (0, (0, 0)),
        (100, (0, 0)),  # 100 words or fewer: not read
        (101, (1, 101)),  # no full stretch: the whole text
        (249, (1, 249)),
        (250, (1, 250)),
        (251, (2, 250)),  # words 1-250 and 2-251
        (499, (250, 250)),  # the last stretch ends at the last word
        (760, (511, 250)),
    ],
)
def test_stretches(n, want):
    assert tier7._v3_stretches(n) == want
    count, size = want
    assert count == 0 or count - 1 + size == n


# ── subordination_ratio ──────────────────────────────────────────────────────

NESTED = "I know that she said that he thought that it rained."  # 11 words, 3 clauses


@needs_spacy
def test_subordination_is_per_100_words():
    with ff.measuring("fs3"):
        assert tier5.subordination_ratio(TextDoc(NESTED)) == pytest.approx(3 / 11 * 100)


@needs_spacy
def test_subordination_does_not_follow_sentence_length():
    """One clause in a short sentence, then the same clause with the
    sentence made longer: per sentence both read 1, per 100 words the
    longer one is lower, since its clause has more words around it."""
    short = "The dog that barked woke me up."  # 7 words, 1 clause
    long = "The old brown dog that barked so loudly woke all of us up at dawn."  # 15
    with ff.measuring("fs3"):
        assert tier5.subordination_ratio(TextDoc(short)) == pytest.approx(100 / 7)
        assert tier5.subordination_ratio(TextDoc(long)) == pytest.approx(100 / 15)


@needs_spacy
def test_subordination_words_come_from_the_sentences_read():
    """A two-word heading is not a sentence: its words are not counted."""
    with ff.measuring("fs3"):
        plain = tier5.subordination_ratio(TextDoc(NESTED))
        headed = tier5.subordination_ratio(TextDoc("Chapter Two\n\n" + NESTED))
    assert headed == pytest.approx(plain)


@needs_spacy
def test_subordination_no_sentence_reads_zero():
    with ff.measuring("fs3"):
        assert tier5.subordination_ratio(TextDoc("Chapter Two")) == 0.0


@needs_spacy
@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_subordination_unchanged_outside_fs3(measurement):
    with ff.measuring(measurement):
        doc = TextDoc(NESTED + " When I got home, I ate dinner because I was hungry.")
        tags = tier5._get_pos_tags(doc)
        want = sum(1 for t in tags if t == "SCONJ") / doc.sentence_count
        assert tier5.subordination_ratio(doc) == want


# ── vocabulary_introduction_rate ─────────────────────────────────────────────


def _vocab(words: list[str], measurement: str = "fs3") -> float:
    with ff.measuring(measurement):
        return tier7.vocabulary_introduction_rate(TextDoc(_text(words)))


def _unit() -> list[str]:
    """250 words: 50 new words, then the same 50 again four more times
    (front-loaded vocabulary)."""
    first = _filler(50)
    return first * 5


@pytest.mark.parametrize("n", [0, 50, 100])
def test_vocab_too_short_is_neutral(n):
    assert _vocab(_filler(n)) == 0.5


def test_vocab_short_paper_is_read_whole():
    words = _filler(60) * 2 + _filler(30, start=100)  # 150 words
    with ff.measuring("fs3"):
        doc = TextDoc(_text(words))
        assert tier7.vocabulary_introduction_rate(doc) == pytest.approx(
            tier7._introduction_auc(doc.lower_words)
        )


def test_vocab_last_words_are_read():
    """249 closing words that bring only new words lower the reading. (They
    were left out until 2026-12-24.)"""
    unit = _unit()
    assert _vocab(unit + _filler(249, start=1000)) < _vocab(unit)


def test_vocab_does_not_grow_with_length():
    """The same pattern repeated with fresh words in each 250 reads the same
    whatever the paper's length. Over the whole paper it fell with length: the
    longer paper keeps bringing in new words."""
    pieces = [[f"{w}{k}" for w in _unit()] for k in "abcdefgh"]
    short = sum(pieces[:2], [])
    long = sum(pieces, [])
    assert _vocab(long) == pytest.approx(_vocab(short), rel=0.01)
    assert _vocab(long, "v1") < _vocab(short, "v1")  # the old reading moved


def test_vocab_stretches_are_averaged():
    """251 words: the mean of words 1-250 and words 2-251."""
    words = _unit() + ["zebra"]
    a = tier7._introduction_auc(words[:250])
    b = tier7._introduction_auc(words[1:])
    assert a != b
    assert _vocab(words) == pytest.approx((a + b) / 2)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_vocab_unchanged_outside_fs3(measurement):
    words = _unit() + _filler(300, start=3000)
    with ff.measuring(measurement):
        doc = TextDoc(_text(words))
        assert tier7.vocabulary_introduction_rate(doc) == tier7._introduction_auc(doc.lower_words)
        assert tier7.vocabulary_introduction_rate(TextDoc("Too short to read.")) == 0.5


# ── repetition_gap_entropy ───────────────────────────────────────────────────


def _even_piece(start: int) -> list[str]:
    """250 words, five content words each used every 50 words: CV 0."""
    return _place(
        _filler(250, start=start),
        {w: [5 + k + 50 * j for j in range(5)] for k, w in enumerate(_REPEATED)},
    )


def _bunched_piece(start: int) -> list[str]:
    """250 words, five content words each used four times in a row and once
    more near the end: CV well above 1."""
    return _place(
        _filler(250, start=start),
        {w: [10 + 20 * k + j for j in range(4)] + [240 + k] for k, w in enumerate(_REPEATED)},
    )


def _rep(words: list[str], measurement: str = "fs3") -> float:
    with ff.measuring(measurement):
        return tier7.repetition_gap_entropy(TextDoc(_text(words)))


def test_repetition_stretches_are_averaged():
    """251 words: the mean of words 1-250 and words 2-251."""
    bunched = _bunched_piece(0)
    bunched[0] = "river"  # one more use, in the first stretch only
    words = bunched + ["zoqaru"]
    a, b = _rep(words[:250]), _rep(words[1:])
    assert a != pytest.approx(b)
    assert _rep(words) == pytest.approx((a + b) / 2)
    assert _rep(_even_piece(0)) == pytest.approx(0.0, abs=1e-9)


def test_repetition_does_not_grow_with_length():
    two = _bunched_piece(0) + _bunched_piece(1000)
    eight = sum((_bunched_piece(1000 * k) for k in range(8)), [])
    assert _rep(eight) == pytest.approx(_rep(two), rel=0.01)


def test_repetition_stretch_below_five_repeats_left_out():
    """Words 1-250 hold five repeated words, words 2-251 only four (the first
    "river" is gone): only the first stretch is read."""
    words = _place(
        _filler(251, start=5000),
        {"river": [0, 100], **{w: [10 + k, 200 + k] for k, w in enumerate(_REPEATED[1:])}},
    )
    assert _rep(words) == pytest.approx(_rep(words[:250]))
    with ff.measuring("fs3"):
        assert tier7.repetition_opportunities(TextDoc(_text(words))) == 5
        doc = TextDoc(_text(words[1:]))
        assert tier7.repetition_gap_entropy(doc) == 0.0
        assert tier7.repetition_opportunities(doc) == 4


def test_repetition_opportunities_is_the_best_piece():
    """Two halves, each with 4 repeated words but 8 over the paper: no stretch
    holds more than 4, so the count stays below the floor."""
    a = _place(_filler(250), {w: [10 + k, 200 + k] for k, w in enumerate(_REPEATED[:4])})
    others = ["meadow", "candle", "harbor", "pillar"]
    b = _place(_filler(250, start=600), {w: [10 + k, 200 + k] for k, w in enumerate(others)})
    with ff.measuring("fs3"):
        doc = TextDoc(_text(a + b))
        assert tier7.repetition_opportunities(doc) == 4
        assert tier7.repetition_gap_entropy(doc) == 0.0
    with ff.measuring("v1"):
        assert tier7.repetition_opportunities(TextDoc(_text(a + b))) == 8  # whole paper


def test_repetition_short_paper_read_whole_or_not_at_all():
    whole = _place(
        _filler(200), {w: [10 + 30 * j + k for j in range(5)] for k, w in enumerate(_REPEATED)}
    )
    assert _rep(whole) == pytest.approx(0.0, abs=1e-9)  # read: every gap 30
    with ff.measuring("fs3"):
        assert tier7.repetition_opportunities(TextDoc(_text(whole))) == 5
    tiny = _place(_filler(90), {w: [k, 10 + k, 20 + k] for k, w in enumerate(_REPEATED)})
    with ff.measuring("fs3"):
        doc = TextDoc(_text(tiny))
        assert tier7.repetition_gap_entropy(doc) == 0.0
        assert tier7.repetition_opportunities(doc) == 0


def _v1_gap_entropy(words: list[str]) -> float:
    """The v1 reading, written out: entropy (bits) of the gaps between
    uses of each content word of four letters or more, over the paper."""
    import math
    from collections import Counter

    from original.constants import FUNCTION_WORDS

    positions: dict[str, list[int]] = {}
    for i, w in enumerate(words):
        if len(w) >= 4 and w not in FUNCTION_WORDS:
            positions.setdefault(w, []).append(i)
    gaps = Counter(b - a for p in positions.values() for a, b in zip(p, p[1:], strict=False))
    total = sum(gaps.values())
    return -sum(c / total * math.log2(c / total) for c in gaps.values())


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_repetition_unchanged_outside_fs3(measurement):
    words = _bunched_piece(0) + _even_piece(1000) + _filler(30, start=4000)
    with ff.measuring(measurement):
        doc = TextDoc(_text(words))
        assert tier7.repetition_gap_entropy(doc) == pytest.approx(
            _v1_gap_entropy(doc.lower_words), abs=1e-12
        )
        assert tier7.repetition_opportunities(doc) == 5  # every word repeated, over the paper


# ── filler_hedge_cluster_rate: the fs3 hedge finder ──────────────────────────

_PLAIN = "The farmer walked to the market and sold his corn."  # 10 words
_SOME = "The old farmer walked there for some fifty years now."  # 10 words, 1 hedge


def _hedge_paper(hedged: set[int], n_sentences: int = 50) -> str:
    return " ".join(_SOME if i in hedged else _PLAIN for i in range(n_sentences))


@needs_spacy
def test_piled_hedges_use_the_fs3_hedge_count():
    """ "some fifty years" is a hedge (an approximator) to the fs3 "Use of
    hedging words" count and not to the fs2 finder: this habit reads it too.
    One in each of six sentences, so none is piled (counted per sentence since
    2026-12-24, no longer per 100 words)."""
    text = _hedge_paper({0, 1, 2, 3, 4, 5})
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert len(lexicon_v2.hedge_spans(doc)) == 0
        assert len(tier3.hedge_spans(doc)) == 6
        assert tier7.hedge_opportunities(doc) == 6
        assert tier7._hedges_per_sentence(doc) == [1] * 6
        assert tier7.filler_hedge_cluster_rate(doc) == 0.0


def test_piled_hedges_read_tier3_spans(monkeypatch):
    calls = []

    def fake(doc):
        calls.append(doc)
        return [(0, 3), (4, 10)]  # two in the first sentence

    monkeypatch.setattr(tier3, "hedge_spans", fake)
    with ff.measuring("fs3"):
        doc = TextDoc(_hedge_paper(set()))
        assert tier7.hedge_opportunities(doc) == 1
        assert tier7._hedges_per_sentence(doc) == [2]
    assert calls == [doc, doc]


@needs_spacy
@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_hedge_opportunities_unchanged_outside_fs3(measurement):
    text = _hedge_paper({0, 10}) + " Perhaps it rained. It may be so."
    with ff.measuring(measurement):
        doc = TextDoc(text)
        assert tier7.hedge_opportunities(doc) == len(lexicon_v2.hedge_spans(doc))


def test_repetition_function_words_not_counted():
    words = _place(_bunched_piece(0), {"with": [100, 110, 120, 130], "there": [150, 160, 170]})
    with ff.measuring("fs3"):
        assert tier7.repetition_opportunities(TextDoc(_text(words))) == 5
