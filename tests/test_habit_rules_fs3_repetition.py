"""FEATURE_SET=3: repetition, predictability and clusters (tier7), 2026-12-24.

Every expected value below was worked out by hand from the approved definition
(the open-questions answers of 2026-12-18) before the counter was changed. The
arithmetic is written beside each case.

* burstiness: SD of words per sentence over the mean; no reading under 5
  sentences.
* filler_hedge_cluster_rate: of the sentences with a softening word, the share
  with two or more; no reading under 5 such sentences.
* perplexity_proxy: share of words outside a published list of the about 3,000
  most used English words, names left out.
* repetition_gap_entropy, vocabulary_introduction_rate: read on every stretch
  of 250 words, not on back-to-back pieces.
* transition_predictability, repetition_gap_entropy: grammar words are never
  key words.
"""

from __future__ import annotations

import math

import pytest

from original.features import feature_flags as ff
from original.features import opportunity, tier7
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc
from validation.habit_accuracy import reference_sources as ref

with ff.measuring("fs3"):
    HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _read(fn, text: str) -> float:
    with ff.measuring("fs3"):
        return fn(TextDoc(text))


def _measured(code: str, text: str) -> bool:
    with ff.measuring("fs3"):
        return code not in opportunity.below_floor(opportunity.opportunity_counts(text))


# ── burstiness ───────────────────────────────────────────────────────────────

S4 = "The old farmer slept."  # 4 words
S8 = "The old farmer slept under the oak tree."  # 8
S12 = "The old farmer slept under the oak tree until his daughter called."  # 12


@pytest.mark.parametrize(
    "text, want",
    [
        # every sentence the same length: no spread at all
        (" ".join([S8] * 5), 0.0),
        # 4 8 12 8 8: mean 8, squared gaps 16+0+16+0+0 = 32, 32/5 = 6.4
        (" ".join([S4, S8, S12, S8, S8]), math.sqrt(6.4) / 8),
        # the order does not matter: this is spread, not alternation
        (" ".join([S12, S8, S8, S8, S4]), math.sqrt(6.4) / 8),
        # 4 4 4 12 12 12: mean 8, every gap 4
        (" ".join([S4] * 3 + [S12] * 3), 4 / 8),
        # "Dr." does not end a sentence: 4 8 8 8 and "Dr. Lee slept." 3 words;
        # mean 31/5 = 6.2, squares 4.84 + 3*3.24 + 10.24 = 24.8, 24.8/5 = 4.96
        (" ".join([S4, S8, S8, S8, "Dr. Lee slept."]), math.sqrt(4.96) / 6.2),
        # a title is not a sentence
        ("My Day at the Farm\n\n" + " ".join([S8] * 5), 0.0),
        # "1945" is a number, not a word: 8 8 8 8 7, mean 39/5 = 7.8,
        # squares 4*0.04 + 0.64 = 0.8, 0.8/5 = 0.16, SD 0.4
        (" ".join([S8] * 4 + ["In 1945 the old farmer slept under trees."]), 0.4 / 7.8),
        # a sentence ends inside a closing quotation mark
        (" ".join([S4, 'He said "Stop now."', S4, S4, S4]), 0.0),
        # a question and a shout are sentences too
        (" ".join(["Why did he sleep?", S4, "What a long day!", S4, S4]), 0.0),
        # a line on its own is a paragraph's sentence: 12 4 4 4 4
        # mean 5.6, squares 40.96 + 4*2.56 = 51.2, 51.2/5 = 10.24
        ("\n\n".join([S12, S4, S4, S4, S4]), 3.2 / 5.6),
    ],
)
def test_burstiness_by_hand(text, want):
    assert _read(tier7.burstiness, text) == pytest.approx(want, abs=1e-9)
    assert _measured("burstiness", text)


@pytest.mark.parametrize("n", [1, 3, 4])
def test_burstiness_needs_five_sentences(n):
    text = " ".join([S4, S12, S8, S4][:n])
    assert _read(tier7.burstiness, text) == 1.0
    assert not _measured("burstiness", text)


# ── softening words piled together ───────────────────────────────────────────

NONE = "The farmer walked to the market and sold his corn."
ONE = "Perhaps the farmer walked to the market."
ONE_B = "The farmer probably sold his corn."
TWO = "It may perhaps rain on the farm tomorrow."  # may, perhaps
THREE = "It might possibly seem strange to the farmer."  # might, possibly, seem


@needs_spacy
@pytest.mark.parametrize(
    "sentences, hedged, piled",
    [
        ([ONE] * 5, 5, 0),
        ([TWO] * 5, 5, 5),
        ([ONE, ONE_B, ONE, TWO, TWO], 5, 2),
        # three in one sentence are one pile, not two
        ([ONE, ONE_B, ONE, ONE_B, THREE], 5, 1),
        # sentences with no softening word are not counted at all
        ([ONE, NONE, ONE_B, NONE, ONE, NONE, TWO, NONE, TWO, NONE], 5, 2),
        # softening words in neighbouring sentences are not piled together
        ([ONE, ONE_B, ONE, ONE_B, ONE, ONE_B], 6, 0),
        # the month of May is not a softening word
        ([ONE, ONE_B, ONE, ONE_B, "Perhaps the farmer left in May 2019."], 5, 0),
        # permission is not softening: one ("perhaps"), not two
        ([ONE, ONE_B, ONE, TWO, "Perhaps the farmer said that you may go home."], 5, 1),
        # one softening phrase of several words is one
        ([ONE, ONE_B, ONE, ONE_B, "To some extent the farmer was right."], 5, 0),
        # the parts of the paper do not matter: all piles in the last paragraph
        ([NONE] * 30 + [ONE, ONE_B, ONE, TWO, TWO], 5, 2),
    ],
)
def test_piled_hedges_by_hand(sentences, hedged, piled):
    text = " ".join(sentences)
    with ff.measuring("fs3"):
        assert tier7.hedge_opportunities(TextDoc(text)) == hedged
    assert _read(tier7.filler_hedge_cluster_rate, text) == pytest.approx(piled / hedged)
    # counted right, but never compared: too few papers hold five (SET_ASIDE_V3)
    assert not _measured("filler_hedge_cluster_rate", text)


@needs_spacy
def test_piled_hedges_need_five_hedged_sentences():
    text = " ".join([TWO] * 4 + [NONE] * 40)
    assert _read(tier7.filler_hedge_cluster_rate, text) == 0.0
    assert not _measured("filler_hedge_cluster_rate", text)


def test_overlapping_hedge_spans_are_one(monkeypatch):
    from original.features import tier3

    text = "Aaaa bbbb cccc dddd. Eeee ffff gggg."
    # 0-9 and 5-9 overlap: one softening phrase. 21-25 and 31-35: two.
    monkeypatch.setattr(tier3, "hedge_spans", lambda doc: [(0, 9), (5, 9), (21, 25), (31, 35)])
    with ff.measuring("fs3"):
        assert tier7._hedges_per_sentence(TextDoc(text)) == [1, 2]


# ── words outside the most common ────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, outside, words",
    [
        ("The dog ran to the house.", 0, 6),
        ("The lemur ran to the house.", 1, 6),
        # an uncommon word counts every time it is used
        ("The lemur saw the other lemur.", 2, 6),
        # a name inside a sentence is not a word choice: 5 words left
        ("We visited Reykjavik with a lemur.", 1, 5),
        # nor is a name that opens the sentence
        ("Steinbeck wrote about a lemur.", 1, 4),
        # nor a common name: "met" and "in" and "the" and "house", with "I"
        ("I met John in the house.", 0, 5),
        # "I" and "I'm" are words, though they are capitals
        ("Today I think I'm tired.", 0, 5),
        # a capital that only opens a sentence is not a name. Outside the list:
        # photosynthesis. On it: the, green, plant, and feed, whose form is "feeds"
        ("Photosynthesis feeds the green plant.", 1, 5),
        # a capital after an opening quotation mark opens a sentence too
        ('She said, "Lemurs eat fruit."', 1, 5),
        # numbers are not words
        ("In 1845 the war ended.", 0, 4),
        # contractions of common words are common, whichever apostrophe
        ("They don\u2019t know and it won't matter.", 0, 7),
        # the ending of a possessive is not a rarer word
        ("The horse's house was cold.", 0, 5),
        ("The lemur's house was cold.", 1, 5),
        # a title is not read
        ("Zygote Metaphors\n\nThe dog ran to the house.", 0, 6),
    ],
)
def test_uncommon_words_by_hand(text, outside, words):
    with ff.measuring("fs3"):
        assert tier7.frequency_exposure(TextDoc(text)) == words
    # Read from 100 words up (2026-12-24): the same text over and over has the
    # same share.
    assert _read(tier7.perplexity_proxy, "\n\n".join([text] * 40)) == pytest.approx(outside / words)


def test_the_list_is_the_published_one():
    words = tier7._common_words()
    assert len(words) == 3018
    assert {"the", "because", "student", "horse", "however", "don't", "walked"} <= words
    assert not {"lemur", "zygote", "photosynthesis", "loneliness", "metaphor"} & words
    assert all(w == w.lower() and w.replace("'", "").isalpha() for w in words)


def test_no_list_means_not_measured(monkeypatch):
    monkeypatch.setattr(tier7, "_COMMON_WORDS", frozenset())
    text = "The dog ran to the house."
    assert _read(tier7.perplexity_proxy, text) == 0.0
    assert not _measured("perplexity_proxy", text)


# ── helpers for the 250-word stretches ───────────────────────────────────────


def _filler(n: int, start: int = 0) -> list[str]:
    """n different made-up words."""
    letters = "bcdfghjklmnpqrstvwxz"
    return [
        f"{letters[i % 20]}o{letters[(i // 20) % 20]}a{letters[(i // 400) % 20]}u"
        for i in range(start, start + n)
    ]


def _text(words: list[str]) -> str:
    return " ".join(words) + "."


def _vocab(words: list[str]) -> float:
    return _read(tier7.vocabulary_introduction_rate, _text(words))


# ── how early new words appear ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "words, want",
    [
        # every word new: 0.1, 0.2, ... 1.0, average 0.55
        (_filler(250), 0.55),
        # all 50 different words in the first 50: 25/50, then 1 nine times
        (_filler(50) * 5, 9.5 / 10),
        # all 25 in the first tenth: 1 every time
        (_filler(25) * 10, 1.0),
        # the same 25 words five times, then 125 new ones: 25 five times, then
        # 50 75 100 125 150, over 150: 625 / 1500
        (_filler(25) * 5 + _filler(125, 500), 625 / 1500),
        # new words first, then only repeats: 25 50 75 100 125 and 125 five
        # times, over 125: 1000 / 1250
        (_filler(125) + _filler(125), 0.8),
        # 120 words, 60 different ones twice: tenths of 12 words, 12 24 36 48 60
        # and 60 five times: 480 / 600
        (_filler(60) * 2, 0.8),
        # 149 words, all new, read whole: still a straight line. Tenths end at
        # 14.9, 29.8 ... so 15 30 45 60 75 90 105 120 135 149 words are in: 824/1490
        (_filler(149), 824 / 1490),
        # a longer paper of only new words reads the same as a short one
        (_filler(900), 0.55),
        # the same ten words over and over: all in at the first tenth
        (_filler(10) * 30, 1.0),
        # one word repeated is not new, whatever its capital
        ([w.capitalize() if i % 2 else w for i, w in enumerate(_filler(50) * 5)], 0.95),
    ],
)
def test_vocabulary_by_hand(words, want):
    assert _vocab(words) == pytest.approx(want)


def test_vocabulary_reads_the_end_of_the_paper():
    """The last 249 words of a 499-word paper used to be left out."""
    a = _vocab(_filler(499))
    b = _vocab(_filler(250) + _filler(10, 900) * 24 + _filler(9, 900))
    assert a == pytest.approx(0.55)
    assert b > a


def test_vocabulary_too_short():
    text = _text(_filler(100))
    assert _read(tier7.vocabulary_introduction_rate, text) == 0.5
    assert not _measured("vocabulary_introduction_rate", text)


# ── how bunched-up repeated words are ────────────────────────────────────────

KEYS = ["river", "stone", "garden", "window", "letter"]


def _place(n: int, uses: dict[str, list[int]]) -> list[str]:
    words = _filler(n)
    for word, positions in uses.items():
        for p in positions:
            words[p] = word
    return words


def _spacing(words: list[str]) -> float:
    return _read(tier7.repetition_gap_entropy, _text(words))


_TWICE = {w: [10 * k, 10 * k + 10 * (k + 1) + 3] for k, w in enumerate(KEYS)}


def _cv(values: list[float]) -> float:
    m = sum(values) / len(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / len(values)) / m


@pytest.mark.parametrize(
    "uses, want",
    [
        # five words, five uses each, 50 words apart: perfectly even
        ({w: [k + 50 * j for j in range(5)] for k, w in enumerate(KEYS)}, 0.0),
        # each used twice, gaps 13 23 33 43 53: mean 33, squares
        # 400+100+0+100+400 = 1000, /5 = 200
        (_TWICE, math.sqrt(200) / 33),
        # each used 4 times: gaps 1 1 100. Every word uses the same scale 4/250.
        # mean 34, squares 33^2 + 33^2 + 66^2 = 6534, /3 = 2178
        (
            {w: [20 * k, 20 * k + 1, 20 * k + 2, 20 * k + 102] for k, w in enumerate(KEYS)},
            math.sqrt(2178) / 34,
        ),
        # different counts: four words twice, 25 apart (25 * 2/250 = 0.2), and
        # one word five times, 50 apart (50 * 5/250 = 1, four gaps)
        (
            {
                **{w: [10 * k, 10 * k + 25] for k, w in enumerate(KEYS[:4])},
                "letter": [49, 99, 149, 199, 249],
            },
            _cv([0.2] * 4 + [1.0] * 4),
        ),
        # grammar words are not key words, however they repeat
        (
            {**_TWICE, "under": [200, 201, 202, 240], "himself": [210, 211, 245]},
            math.sqrt(200) / 33,
        ),
        ({**_TWICE, "being": [200, 201, 240], "cannot": [210, 211, 245]}, math.sqrt(200) / 33),
        ({**_TWICE, "though": [200, 201, 240], "everything": [210, 245]}, math.sqrt(200) / 33),
        # nor are words under four letters
        ({**_TWICE, "dog": [200, 201, 202, 240]}, math.sqrt(200) / 33),
        # a word used once has no spacing
        ({**_TWICE, "candle": [200]}, math.sqrt(200) / 33),
    ],
)
def test_spacing_by_hand(uses, want):
    text = _text(_place(250, uses))
    assert _read(tier7.repetition_gap_entropy, text) == pytest.approx(want, abs=1e-9)
    assert _measured("repetition_gap_entropy", text)


@needs_spacy
def test_spacing_reads_forms_of_a_word_as_one():
    """garden / gardens, 23 apart: the same gaps as garden / garden."""
    words = _place(250, _TWICE)
    at = _TWICE["garden"][1]
    # a real phrase around it, so the parse can read it as a plural noun
    words[at - 2 : at + 2] = ["saw", "the", "gardens", "again"]
    assert _spacing(words) == pytest.approx(math.sqrt(200) / 33)


def test_four_repeated_words_are_not_enough():
    text = _text(_place(250, {w: _TWICE[w] for w in KEYS[:4]}))
    assert not _measured("repetition_gap_entropy", text)


def test_bunched_reads_higher_than_spread():
    spread = {w: [k + 60 * j for j in range(4)] for k, w in enumerate(KEYS)}
    middle = {w: [k * 9, k * 9 + 40, k * 9 + 70, k * 9 + 200] for k, w in enumerate(KEYS)}
    bunch = {w: [k * 9, k * 9 + 1, k * 9 + 3, k * 9 + 200] for k, w in enumerate(KEYS)}
    a, b, c = (_spacing(_place(250, u)) for u in (spread, middle, bunch))
    assert a < b < c


# ── a reading does not hang on where the pieces happen to fall ───────────────


def _paper() -> list[str]:
    """700 words whose key words and new words come and go in passages."""
    out: list[str] = []
    for k in range(14):
        block = _filler(50, 100 * k)
        for j, w in enumerate(KEYS):
            block[j * 3 + k % 5] = w if k % 3 else f"{w}{'abc'[k // 5]}"
        out += block if k % 4 else block[:25] * 2
    return out


@pytest.mark.parametrize("fn", [tier7.vocabulary_introduction_rate, tier7.repetition_gap_entropy])
def test_a_short_opening_sentence_barely_moves_the_reading(fn):
    """Back-to-back pieces were cut at 250, 500, ... so ten words added at the
    top re-cut every piece: on 104 published papers, leaving out the first 50
    words gave a nearly unrelated order of papers (rank agreement 0.43)."""
    base = _read(fn, _text(_paper()))
    for n in (5, 10, 20):
        moved = _read(fn, _text(_filler(n, 5000) + _paper()))
        assert moved == pytest.approx(base, rel=0.03)


# ── word overlap between neighbouring paragraphs ─────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "paragraphs, want",
    [
        # farmer feed horse / horse carry farmer: 2 shared, 3 and 3 words
        (["The farmer fed the horse.", "The horse carried the farmer."], 2 / 3),
        # nothing shared
        (["The farmer fed the horse.", "A candle burned near the window."], 0.0),
        # the same paragraph twice
        (["The farmer fed the horse."] * 2, 1.0),
        # word forms are one word: horses / horse, feeds / fed
        (["The farmer feeds his horses.", "The farmer fed one horse."], 1.0),
        # only grammar words shared
        (["Under the bridge the farmer slept.", "Under a roof the candle burned."], 0.0),
        (["The farmer fed the horse himself.", "The king himself burned a candle."], 0.0),
        (["The farmer cannot feed the horse.", "The king cannot burn a candle."], 0.0),
        (["The farmer slept though it rained.", "A candle burned though nobody came."], 0.0),
        # a heading between them does not part them
        (
            ["The farmer fed the horse.", "Chapter Two", "The horse carried the farmer."],
            2 / 3,
        ),
        # counts matter: horse twice in the first. farmer 1 feed 1 horse 2
        # (length sqrt 6) with horse 1 carry 1 farmer 1 (sqrt 3): 3 / sqrt 18
        (
            ["The farmer fed the horse and the horse.", "The horse carried the farmer."],
            3 / math.sqrt(18),
        ),
        # neighbours only: A B A shares nothing next door
        (
            [
                "The farmer fed the horse.",
                "A candle burned near the window.",
                "The farmer fed the horse.",
            ],
            0.0,
        ),
        # mean over pairs: 2/3 then 0
        (
            [
                "The farmer fed the horse.",
                "The horse carried the farmer.",
                "A candle burned near the window.",
            ],
            1 / 3,
        ),
    ],
)
def test_overlap_by_hand(paragraphs, want):
    text = "\n\n".join(paragraphs)
    assert _read(tier7.transition_predictability, text) == pytest.approx(want)
    assert _measured("transition_predictability", text)


F, H = "The farmer fed the horse.", "The horse carried the farmer."


@needs_spacy
@pytest.mark.parametrize(
    "text, want",
    [
        # "farmer's" is the word farmer: farmer horse sleep / farmer feed horse,
        # 2 shared of 3 and 3
        ("The farmer's horse slept there.\n\n" + F, 2 / 3),
        # italics typed as "_horse_" hide no word
        ("The farmer fed the _horse_.\n\n" + H, 2 / 3),
        # "sees" and "see" are one word of three letters: farmer see horse, both
        ("The farmer sees the horse.\n\nThe horse did see the farmer.", 1.0),
        # numerals carry no topic: farmer sleep / candle burn
        ("The first two farmers slept.\n\nThe first two candles burned.", 0.0),
        # a heading in capitals with a full stop is no paragraph
        (F + "\n\nBE KIND TO EVERY HORSE.\n\n" + H, 2 / 3),
        # nor is a table
        (F + "\n\nHORSE | COST | YEARS OF WORK\n\n" + H, 2 / 3),
        # nor a quotation set off from the text
        (F + " A song says:\n\n    \"A candle burned near the window.\"\n\n" + H,
         # farmer feed horse song say / horse carry farmer: 2 over root 15
         2 / math.sqrt(15)),
        # one paragraph broken by a heading in the middle of its sentence, then
        # H: farmer 3 feed 2 horse 2 need 1 candle 1 (root 19), 3 + 2 shared
        ("The farmer fed the horse and the farmer fed the horse because the farmer"
         "\n\nTHE ONE LESSON\n\nneeded a candle there."
         "\n\n" + H, 5 / math.sqrt(19 * 3)),
        # a quoted line of dialogue at the margin is a paragraph of the story
        (F + "\n\n\"The horse carried the farmer.\"", 2 / 3),
        # every paragraph opens with an indent: none is a quotation
        ("    " + F + "\n\n    \"The horse carried the farmer.\"", 2 / 3),
    ],
)  # fmt: skip
def test_what_a_paragraph_and_a_word_are(text, want):
    """Found by reading the papers where the counter and the independent
    reference differed most (2026-12-24); each value worked out by hand."""
    assert _read(tier7.transition_predictability, text) == pytest.approx(want)


@needs_spacy
@pytest.mark.parametrize(
    "text, by_hand, fault",
    [
        # "No reading under two paragraphs" (approved 2026-12-18): two make one
        # pair. Seven development papers have exactly two paragraphs.
        (F + "\n\n" + H, 2 / 3, "asks for three paragraphs"),
        # A paragraph has five words or more. The reference adds the pair
        # "Is It Dark?" / F, which shares nothing: (0 + 2/3 + 2/3) / 3.
        ("Is It Dark?\n\n" + "\n\n".join([F, H, F]), 2 / 3, "reads a four-word title"),
        ("\n\n".join([F, H, F]) + "\n\n\"Yes, it is dark.\"", 2 / 3, "reads a four-word line"),
    ],
)  # fmt: skip
def test_where_the_reference_departs_from_the_approved_definition(text, by_hand, fault):
    """Proof by hand that these gaps are the reference's (its file is left as
    it is). It also takes "thee", "thou" and "thy" for content words, and reads
    "learns" and "learn" as two words for repetition spacing, where the
    approved definition counts dictionary forms."""
    assert _read(tier7.transition_predictability, text) == pytest.approx(by_hand)
    got = ref.transition_predictability(text)
    assert got is None or abs(got - by_hand) > 0.1, fault


@needs_spacy
def test_every_use_of_a_word_counts_in_its_spacing():
    """Four letters are asked of the dictionary form. "sees" used to count and
    "see" not, so the gap between two "sees" ran over the "see" between them;
    "Harper's" was another word than "Harper", and "God's" had four letters."""
    text = "Harper sees God's farm. We see it too. She sees Harper's horse. They fed horses."
    with ff.measuring("fs3"):
        _, places = tier7._repetition_words(TextDoc(preprocess(text)[0]))
    # Harper0 sees1 God's2 farm3 We4 see5 it6 too7 She8 sees9 Harper's10 horse11
    # They12 fed13 horses14: "fed" is "feed", four letters.
    assert places == [
        (0, "harper"), (3, "farm"), (10, "harper"), (11, "horse"), (13, "feed"), (14, "horse"),
    ]  # fmt: skip


# ── the other measurements are untouched ─────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_other_measurements_never_reach_the_new_rules(measurement, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("an fs3 rule ran outside FEATURE_SET=3")

    text = "\n\n".join([" ".join([S4, S8, TWO, ONE]), " ".join([S12, THREE, ONE_B])] * 8)
    with ff.measuring(measurement):
        before = tier7.extract_tier7(TextDoc(preprocess(text)[0]))
        for name in ("_common_words", "_v3_stretches", "_hedges_per_sentence", "_v3_content"):
            monkeypatch.setattr(tier7, name, boom)
        assert tier7.extract_tier7(TextDoc(preprocess(text)[0])) == before
