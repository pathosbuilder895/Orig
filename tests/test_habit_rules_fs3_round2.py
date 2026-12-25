"""FEATURE_SET=3, second round of habit repairs (2026-12-24).

Every expected number was worked out by hand from the approved definitions
before the counters were changed, and the working stands next to it.
"""

from __future__ import annotations

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import prosodic, text_rules, tier3, tier7, tier16
from original.features.preprocess import preprocess
from original.features.rarefaction import expected_different_share
from original.features.tier1 import TextDoc

needs_spacy = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)


def _tier16(text: str) -> dict[str, float]:
    with ff.measuring("fs3"):
        return tier16.extract_tier16(preprocess(text)[1])


# ── Different words among a few drawn at random ──────────────────────────────


@pytest.mark.parametrize(
    "words, k, want",
    [
        ("show note argue find claim", 5, 1.0),  # all five drawn, five different
        ("show show show show show", 5, 1 / 5),
        ("show show argue note find", 5, 4 / 5),
        # Six verbs, a a a b b c, draw 5 = leave one of the 6 out. "c" is missed
        # when it is the one left out (1 in 6), a and b never: 2 + 5/6.
        ("a a a b b c", 5, (2 + 5 / 6) / 5),
        # Eight, two of them twice: a single is missed C(7,5)/C(8,5) = 21/56, a
        # pair C(6,5)/C(8,5) = 6/56. 4 x 35/56 + 2 x 50/56 = 240/56.
        ("a a b b c d e f", 5, 240 / 56 / 5),
    ],
)
def test_expected_different_share(words, k, want):
    assert expected_different_share(words.split(), k) == pytest.approx(want)


LIST = (
    "\n\nWorks Cited\nSmith, Ann. Cold Rivers. Elm Press, 2004.\nLee, Omar. Dry Land. Oak, 2010.\n"
)
FIVE = (
    "Smith shows that ice moves. Lee shows that soil dries. Smith argues that ice sings. "
    "Lee suggests that soil sleeps. Smith believes that ice dreams. "
)


@needs_spacy
def test_verb_variety_is_four_different_in_five_and_does_not_grow_with_length():
    assert _tier16(FIVE + LIST)["signal_verb_entropy"] == pytest.approx(4 / 5)
    # The same five verbs four times over (20: show 8, the others 4 each).
    # C(20,5) = 15504; missed: show C(12,5) = 792, another C(16,5) = 4368.
    want = ((1 - 792 / 15504) + 3 * (1 - 4368 / 15504)) / 5
    assert _tier16(FIVE * 4 + LIST)["signal_verb_entropy"] == pytest.approx(want)


# ── Naming sources in the sentence ───────────────────────────────────────────


@needs_spacy
def test_naming_the_source_reads_high():
    named = (
        "Smith argues that ice moves (1). Lee says that soil dries (2). "
        "Smith notes that it is cold (3)."
    )
    brackets = "Ice moves (Smith 1). Soil dries (Lee 2). It is cold (Smith 3)."
    assert _tier16(named + LIST)["citation_position_pref"] == 1.0
    assert _tier16(brackets + LIST)["citation_position_pref"] == 0.0
    mixed = "Smith argues that ice moves (1). Soil dries (Lee 2). It is cold (Smith 3)."
    assert _tier16(mixed + LIST)["citation_position_pref"] == pytest.approx(1 / 3)


# ── A set-off quotation without its own citation ─────────────────────────────

OWN = "The speech is short, and every word in it was picked with care by a tired man."  # 17
QUOTE = (
    "It is for us the living rather to be dedicated here to the unfinished work which they who "
    "fought here have thus far so nobly advanced and it is rather for us to be here dedicated to "
    "the great task remaining before us that they gave"
)  # 46 words


@needs_spacy
@pytest.mark.parametrize(
    "quoted, words",
    [
        (f"    {QUOTE}. (Smith 2)", 46),  # MLA: after the full stop
        (f"    {QUOTE} (Smith, 2004, p. 2).", 46),  # before it
        (f"    {QUOTE}. (Smith 2; Lee 4)", 46),  # two sources in one bracket
        (f"> {QUOTE}. (Smith 2)", 46),
        (f"{QUOTE}. (Smith 2)", 46),  # the indent lost in a paste
        # The quotation's own bracket is part of what is quoted: 46 + 3 words.
        (f"    (as we know) {QUOTE}. (Smith 2)", 49),
        (f"    {QUOTE} (as we know).", 49),
    ],
)
def test_a_set_off_quotation_is_counted_without_its_citation(quoted, words):
    text = f"{OWN}\n\nLincoln ends:\n\n{quoted}\n\n{OWN}\n"
    with ff.measuring("fs3"):
        cd = preprocess(text)[1]
        assert tier16.citations_v3(cd.body, cd.full_text).block_quote_words == words


@needs_spacy
def test_the_quotation_rate_leaves_the_citation_out_of_both_counts():
    # 17 + 2 + 17 = 36 words of the writer's, 46 quoted: 46 in 82.
    text = f"{OWN}\n\nLincoln ends:\n\n    {QUOTE}. (Smith 2)\n\n{OWN}\n"
    assert _tier16(text)["block_quote_rate"] == pytest.approx(46 / 82 * 1000)


# ── The last quarter ─────────────────────────────────────────────────────────


def _of_lengths(lengths) -> TextDoc:
    return TextDoc(" ".join("We " + "walk " * (n - 2) + "home." for n in lengths))


@pytest.mark.parametrize(
    "n, last",
    [(12, 3), (13, 3), (14, 4), (15, 4), (16, 4), (17, 4), (18, 5), (19, 5), (20, 5), (23, 6)],
)  # 14 / 4 = 3.5 and 18 / 4 = 4.5: a half goes up
def test_the_last_quarter_is_the_nearest_whole_number(n, last):
    # The last quarter's sentences have 5 words, the rest 10: half as long, 0.75.
    lengths = [10] * (n - last) + [5] * last
    with ff.measuring("fs3"):
        doc = _of_lengths(lengths)
        assert prosodic._arc_resolution_score(doc) == pytest.approx(0.75)
        quarters = ev._arc_quarters(doc)
    assert quarters == [10.0, 10.0, 10.0, 5.0]


def test_the_page_shows_the_same_quarters_the_score_reads():
    # 14 sentences: 10 and the last 4. The 10 are shown as 4, 3 and 3.
    lengths = [4, 4, 4, 4, 6, 6, 6, 9, 9, 9, 5, 5, 5, 7]
    with ff.measuring("fs3"):
        doc = _of_lengths(lengths)
        assert ev._arc_quarters(doc) == [4.0, 6.0, 9.0, 5.5]
        # first ten: 61 words, 6.1 each; 1 - (5.5 / 6.1) / 2
        assert prosodic._arc_resolution_score(doc) == pytest.approx(1 - 5.5 / 6.1 / 2)
        assert ev._arc_quarters(_of_lengths([5] * 11)) is None
        shown = ev.build_breakdown("arc_resolution_score", doc.text, [])
    assert "under 12 sentences" in shown["too_short"]
    with ff.measuring("v1"):
        doc = _of_lengths(lengths)
        # v1: 14 // 4 = 3, the last quarter takes the other 5:
        # 4 4 4 | 4 6 6 | 6 9 9 | 9 5 5 5 7
        assert ev._arc_quarters(doc) == [4.0, 5.3, 8.0, 6.2]
        shown = ev.build_breakdown("arc_resolution_score", doc.text, [])
    assert "under 8 sentences" in shown["too_short"]


# ── A full stop after a capital letter, and "pg." ────────────────────────────


@pytest.mark.parametrize(
    "text, count",
    [
        ("My uncle fought in World War I. The war ended in 1918.", 2),
        ("Oranges have vitamin C. It keeps you well.", 2),
        ("Oranges have vitamin C. Lemons have it too.", 2),
        ("We went with Plan B. Nobody liked it.", 2),
        ("I got a B. Maria got an A. We were happy.", 3),
        ("Nobody was as tall as I. My brother was close.", 2),
        ('She takes vitamin C. "It works," she says.', 2),
        ("John Stuart Mill, or J. S. Mill, wrote it. We read it.", 2),
        ("John F. Kennedy spoke. We listened.", 2),
        ("The poem by T. S. Eliot is long. We read it.", 2),
        ("We read C. S. Lewis at school. It was fun.", 2),
        ("The poet A. Lind lives here. She is old.", 2),
        ("George W. Bush won. He was glad.", 2),
        ("They had no windows, as pg. 12 says. Pay went up (pgs. 70-77). It fell.", 3),
        ("The film was rated PG. We liked it.", 2),
        ("It says so on Pg. 12 of the book. We looked.", 2),
    ],
)
def test_sentences_around_single_capitals_and_page_marks(text, count):
    assert len(text_rules.split_sentences(text)) == count, text_rules.split_sentences(text)


# ── "It may perhaps be asked" ────────────────────────────────────────────────


def _hedges(text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b].lower() for a, b in tier3.hedge_spans(doc)]


@needs_spacy
@pytest.mark.parametrize(
    "text, want",
    [
        ("It may perhaps be asked why we came.", ["may", "perhaps"]),
        ("It may perhaps be urged that the law is old.", ["may", "perhaps"]),
        ("It may, perhaps, be asked why we came.", ["may", "perhaps"]),
        (
            "It may possibly be asked why we came.",
            ["may"],
        ),  # "possibly" after a modal never counted
        ("The question may be asked by any member.", []),  # permission
        ("The hall may be used until nine.", []),
        ("You may go now.", []),
    ],
)
def test_may_next_to_perhaps_is_a_doubt(text, want):
    assert _hedges(text) == want


@needs_spacy
def test_may_perhaps_is_two_softening_words_in_one_sentence():
    # Five softened sentences, one with two softening words: 1 in 5.
    text = (
        "It may perhaps be asked why we came. Perhaps it rained. It seems cold. "
        "Maybe they left. This is probably true."
    )
    with ff.measuring("fs3"):
        assert tier7.filler_hedge_cluster_rate(TextDoc(text)) == pytest.approx(1 / 5)
