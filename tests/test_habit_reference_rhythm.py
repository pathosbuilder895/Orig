"""Hand-worked texts for the reference counters of rhythm, sound and endings.

Every expected number is worked out in the comments from the definition,
never taken from the code.

Stressed (1) and unstressed (0) syllables of the sentences used below; a
one-syllable content word is 1, a one-syllable grammar word 0:

HOME    The dog ran home.         0 1 1 1       4 syllables, 3 stressed
MAT     The cat sat on the mat.   0 1 1 0 0 1   6 syllables, 3 stressed
RIVER   He ran to the river.      0 1 0 0 1 0   6 syllables, 2 stressed
HER     He ran to her.            0 1 0 0       4 syllables, 1 stressed
ANIMAL  The man saw an animal.    0 1 1 0 1 0 0 7 syllables, 3 stressed
"""

import math

import pytest

from validation.habit_accuracy import reference_rhythm as ref
from validation.habit_accuracy.whole_paper import _spearman

HOME = "The dog ran home."
MAT = "The cat sat on the mat."
RIVER = "He ran to the river."
HER = "He ran to her."
ANIMAL = "The man saw an animal."
RAN = "He ran."  # 0 1

THIRD = 0.918296  # entropy of 1/3 and 2/3: (1/3)(1.584963) + (2/3)(0.584963)


def rep(*parts):
    """One paragraph: (sentence, times), ..."""
    return " ".join(s for s, n in parts for _ in range(n))


def near(x):
    return pytest.approx(x, abs=1e-4)


@pytest.mark.parametrize(
    "text, want",
    [
        # 20 syllables, 15 stressed: H(1/4) = 0.25*2 + 0.75*0.415037
        (rep((HOME, 5)), 0.811278),
        # 24 syllables, 12 stressed: half and half
        (rep((MAT, 4)), 1.0),
        # 24 syllables, 8 stressed: H(1/3)
        (rep((RIVER, 4)), THIRD),
        # 16 syllables: below 20
        (rep((HOME, 4)), None),
    ],
)
def test_stress_entropy_unigram(text, want):
    assert ref.stress_entropy_unigram(text) == (want if want is None else near(want))


@pytest.mark.parametrize(
    "text, want",
    [
        # 01 11 11: after either kind the next is always stressed
        (rep((HOME, 7)), 0.0),
        # 01 11 10 00 01: after 0 (3 of 5) stressed 2 of 3, after 1 (2 of 5)
        # stressed 1 of 2: 0.6*0.918296 + 0.4*1
        (rep((MAT, 4)), 0.950978),
        # 01 10 00 01 10: after 0 (3 of 5) 2 of 3; after 1 always unstressed
        (rep((RIVER, 4)), 0.550978),
        # 6 sentences of 3 pairs = 18: below 20
        (rep((HOME, 6)), None),
    ],
)
def test_stress_entropy_bigram(text, want):
    assert ref.stress_entropy_bigram(text) == (want if want is None else near(want))


@pytest.mark.parametrize(
    "text, want",
    [
        # the(AH) dog(AO) ran(AE) home(OW): 1 of 4; 13 sentences = 52 sounds
        (rep((HOME, 13)), 0.25),
        # AH AE AE AA AH AE: none; 54 sounds
        (rep((MAT, 9)), 0.0),
        # he(IY) ran(AE) to(UW) the(AH) ri(IH)ver(ER): 2 of 6; 54 sounds
        (rep((RIVER, 9)), 1 / 3),
        # 48 sounds: below 50
        (rep((HOME, 12)), None),
    ],
)
def test_vowel_sonority_ratio(text, want):
    assert ref.vowel_sonority_ratio(text) == (want if want is None else near(want))


@pytest.mark.parametrize(
    "text, want",
    [
        # 0 1 1 1 = 3 of 4
        (rep((HOME, 8)), 0.75),
        # last four of MAT 1 0 0 1 = 2, of HOME 3: (4*2 + 4*3) / 32
        (rep((MAT, 4), (HOME, 4)), 0.625),
        # last four of ANIMAL 0 1 0 0 = 1, of RIVER 0 0 1 0 = 1; the two
        # 2-syllable sentences are left out: 8 / 32
        (rep((ANIMAL, 4), (RAN, 2), (RIVER, 4)), 0.25),
        # 7 sentences of four syllables and one of two: below 8
        (rep((HOME, 7), (RAN, 1)), None),
    ],
)
def test_clausula_shape_preference(text, want):
    assert ref.clausula_shape_preference(text) == (want if want is None else near(want))


@pytest.mark.parametrize(
    "text, want",
    [
        # home stressed 6 times, river unstressed twice
        (rep((HOME, 6), (RIVER, 2)), 0.75),
        # "her" is a grammar word: never stressed
        (rep((HER, 8)), 0.0),
        # a particle, "not" and "so" are stressed, "her" is not: 6 of 8
        (rep(("The boy gave up.", 2), ("They did not.", 2), ("I think so.", 2), (HER, 2)), 0.75),
        (rep((HOME, 7)), None),
    ],
)
def test_clausulae_consistency(text, want):
    assert ref.clausulae_consistency(text) == (want if want is None else near(want))


@pytest.mark.parametrize(
    "text, want",
    [
        # grammar / last / next to last / earlier, two each: 2 bits
        (rep((HER, 2), (HOME, 2), (RIVER, 2), (ANIMAL, 2)), 0.0),
        # one type: 0 bits
        (rep((HOME, 8)), 1.0),
        # two types, half each: 1 bit, 1 - 1/2
        (rep((HOME, 4), (RIVER, 4)), 0.5),
        # "himself" is stressed on its last syllable but is a grammar word, so
        # it goes with "her": one type
        (rep((HER, 4), ("He did it himself.", 4)), 1.0),
        (rep((HOME, 7)), None),
    ],
)
def test_clausula_type_consistency(text, want):
    assert ref.clausula_type_consistency(text) == (want if want is None else near(want))


@pytest.mark.parametrize(
    "text, want",
    [
        # 2, 4, 6: mean 4, SD sqrt(8/3) = 1.632993
        (rep((RAN, 1), (HOME, 1), (MAT, 1)), 0.408248),
        # 4, 4, 4
        (rep((HOME, 3)), 0.0),
        # 2, 2, 2, 6: mean 3, SD sqrt(12/4) = 1.732051
        (rep((RAN, 3), (MAT, 1)), 0.577350),
        (rep((RAN, 1), (MAT, 1)), None),
    ],
)
def test_breath_group_variance(text, want):
    assert ref.breath_group_variance(text) == (want if want is None else near(want))


P75, P50, P25 = rep((HOME, 5)), rep((MAT, 4)), rep((HER, 5))  # share stressed


@pytest.mark.parametrize(
    "paragraphs, want",
    [
        ([P50, P50, P50], 1.0),
        # .75 .50 .25: mean .5, SD sqrt(.125/3) = .204124, CV .408248
        ([P75, P50, P25], 0.591752),
        # .75 .50 .50: mean .583333, SD sqrt(.0416667/3) = .117851, CV .202031
        ([P75, P50, P50], 0.797969),
        # the third paragraph has 4 syllables and does not count: two left
        ([P75, P50, HOME], None),
    ],
)
def test_metric_flatness_score(paragraphs, want):
    got = ref.metric_flatness_score("\n\n".join(paragraphs))
    assert got == (want if want is None else near(want))


@pytest.mark.parametrize(
    "text, want",
    [
        # last 3 of 12 have 3 words, the rest 6: r = 1/2, 1 - 1/4
        (rep((MAT, 9), ("He ran fast.", 3)), 0.75),
        # all alike: r = 1
        (rep((MAT, 12)), 0.5),
        # r = 6/2 = 3: 1 - 1.5 is clipped to 0
        (rep((RAN, 9), (MAT, 3)), 0.0),
        # 14/4 = 3.5, taken as 4: the four short ones are exactly the end
        (rep((MAT, 10), ("He ran fast.", 4)), 0.75),
        (rep((MAT, 11)), None),
    ],
)
def test_arc_resolution_score(text, want):
    assert ref.arc_resolution_score(text) == (want if want is None else near(want))


@pytest.mark.parametrize(
    "endings, want",
    [
        # question, dots, contrast word; plain: 3 of 4
        (["Who knows?", "He waited...", "But he left.", HOME], 0.75),
        # contrast inside the sentence does not count; a dash does: 1 of 4
        (["He ran, but he fell.", "He was tired though.", HOME, "And then he \u2013"], 0.25),
        # the adverbs are not contrast, the comma one is: 1 of 5
        (
            ["Yet another man came.", "Still waters run deep.", "However, he left.", HOME, MAT],
            0.2,
        ),
        ([HOME, MAT, RIVER], 0.0),
        # two paragraphs: below 3
        (["Who knows?", HOME], None),
    ],
)
def test_catastrophe_index(endings, want):
    text = "\n\n".join(f"{MAT} {end}" for end in endings)
    assert ref.catastrophe_index(text) == (want if want is None else near(want))


def test_catastrophe_index_leaves_out_one_sentence_paragraphs():
    # Two paragraphs of 2 sentences and three of 1 sentence: below the floor.
    text = "\n\n".join([f"{MAT} Who knows?"] * 2 + ["Who knows?"] * 3)
    assert ref.catastrophe_index(text) is None


@pytest.mark.parametrize(
    "text, want",
    [
        # 10 doors, 2 bare
        (rep(("He opened door slowly.", 2), ("He opened the door slowly.", 8)), 0.2),
        # 10 books, 5 bare
        (rep(("She read book about Paul.", 5), ("She read a book about Paul.", 5)), 0.5),
        # correct English: judged nouns are store, teacher, car, teacher,
        # student, friend, letter, city, city, hat, door, door; school, face,
        # hand are never judged
        (
            "I went to the store. They met face to face at school. He works as teacher. "
            "He came by car. Teacher and student agreed. His old friend wrote my letter. "
            "City after city fell. He stood hat in hand. She goes door to door.",
            0.0,
        ),
        # 9 doors: below 10
        (rep(("He opened door slowly.", 9)), None),
    ],
)
def test_article_omission_rate(text, want):
    assert ref.article_omission_rate(text) == (want if want is None else near(want))


@pytest.mark.parametrize(
    "text, want",
    [
        # 1 mirrored pair in 10 sentences
        (rep(("We should eat to live, not live to eat.", 1), (HOME, 9)), 10.0),
        # across two adjoining sentences: 1 pair in 10 sentences
        (rep(("The church shaped the state. The state shaped the church.", 1), (MAT, 8)), 10.0),
        # 2 in 10
        (
            rep(
                ("When the going gets tough, the tough get going.", 1),
                ("The first shall be last, and the last shall be first.", 1),
                (MAT, 8),
            ),
            20.0,
        ),
        # words repeat, in the same order or without an echo: none
        (
            rep(
                ("The church shaped the state, and the church kept the law.", 1),
                ("I love God, and God is what I need.", 1),
                (HOME, 8),
            ),
            0.0,
        ),
        (rep(("We should eat to live, not live to eat.", 9)), None),
    ],
)
def test_chiasmus_rate(text, want):
    assert ref.chiasmus_rate(text) == (want if want is None else near(want))


def test_chiasmus_never_crosses_a_paragraph():
    text = f"{rep((HOME, 4))} The church shaped the state.\n\nThe state shaped the church. "
    assert ref.chiasmus_rate(text + rep((HOME, 4))) == 0.0


SPLICE = "It was late, we went home."
START, MIDDLE, END = f"{SPLICE} {MAT} {HOME}", f"{MAT} {SPLICE} {HOME}", f"{MAT} {HOME} {SPLICE}"


@pytest.mark.parametrize(
    "paragraphs, want",
    [
        # all four at the start: entropy 0
        ([START] * 4, 1.0),
        # two in each third: entropy log2(3)
        ([START, MIDDLE, END] * 2, 0.0),
        # half start, half end: 1 - 1/1.584963
        ([START, START, END, END], 0.369070),
        # three splices
        ([START, MIDDLE, END], None),
        # paragraphs of two sentences do not count
        ([f"{SPLICE} {MAT}"] * 6, None),
    ],
)
def test_error_topology_consistency(paragraphs, want):
    got = ref.error_topology_consistency("\n\n".join(paragraphs))
    assert got == (want if want is None else near(want))


@pytest.mark.parametrize(
    "sentence",
    [
        "When it was late, we went home.",
        "It was late, and we went home.",
        "It was late, so we went home.",
        "It was late; we went home.",
        "I came, I saw, I conquered.",
        "It is cold, isn't it?",
        "The more I read, the less I know.",
        "He left, she said.",
    ],
)
def test_correct_commas_are_not_splices(sentence):
    # Four paragraphs that would reach the floor if the sentence were a splice.
    assert ref.error_topology_consistency("\n\n".join([f"{sentence} {MAT} {HOME}"] * 4)) is None


# --------------------------------------------------------------------------
# Text handling
# --------------------------------------------------------------------------


def test_hard_wrapped_lines_are_joined():
    text = (
        "The old man walked down to the sea and looked at the\n"
        "water for a long time before he spoke to the boy who\n"
        "had followed him.\n"
        "The boy did not answer, because he had seen the ship\n"
        "come in and he knew what it would mean for them all\n"
        "that night. He ran.\n"
    )
    got = ref._paper(text)
    assert [len(p) for p in got] == [1, 2]
    assert got[0][0].endswith("spoke to the boy who had followed him.")
    # With a blank line elsewhere, the lines of one block stay one paragraph.
    assert [len(p) for p in ref._paper(text + "\nHe left the town.\n")] == [3, 1]


def test_headings_and_block_quotations_are_not_sentences():
    text = (
        f"The Meaning of Grace\n\n{MAT} {HOME}\n\nWhat Is Grace?\n\n{RIVER}\n\n"
        f"> {ANIMAL}\n\n    {ANIMAL}\n    {ANIMAL}\n\n{HER}"
    )
    assert ref._paper(text) == ((MAT, HOME), (RIVER,), (HER,))


def test_titles_and_initials_do_not_end_a_sentence():
    text = (
        "Dr. J. S. Bach met St. Paul in Rome. So am I. He left early (Smith 45). See "
        "Col. 3 for more. No. He lives in the U.S. They left."
    )
    assert ref._paper(text) == (
        (
            "Dr. J. S. Bach met St. Paul in Rome.",
            "So am I.",
            "He left early.",
            "See Col. 3 for more.",
            "No.",
            "He lives in the U.S.",
            "They left.",
        ),
    )


def test_numbers_are_read_aloud():
    # nineteen forty-five; three hundred sixteen
    assert ref._number_words(1945) == ["nineteen", "forty", "five"]
    assert ref._number_words(316) == ["three", "hundred", "sixteen"]


def test_spearman_gives_ties_their_average_rank():
    # Ranks 1 2.5 2.5 4 5 and 1 2 3 4 5, both mean 3. Products of deviations:
    # 4 + .5 + 0 + 1 + 4 = 9.5; squares 9.5 and 10; 9.5 / sqrt(95).
    assert _spearman([1, 2, 2, 3, 4], [1, 2, 3, 4, 5]) == near(9.5 / math.sqrt(95))
    # The order of tied papers must not matter.
    assert _spearman([0, 0, 0, 1, 2], [3, 1, 2, 4, 5]) == near(
        _spearman([0, 0, 0, 1, 2], [1, 2, 3, 4, 5])
    )
    assert _spearman([1, 1, 1, 1, 1], [1, 2, 3, 4, 5]) is None
