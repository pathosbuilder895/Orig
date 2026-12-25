"""Hand-worked cases for five habits under FEATURE_SET=3 (2026-12-24):

arc_resolution_score        shorter sentences toward the end
catastrophe_index           share of paragraphs that end open
article_omission_rate       singular count nouns missing a, an or the
chiasmus_rate               words repeated in reverse order (A-B-B-A)
error_topology_consistency  where comma splices fall (and the splices it reads)

Every expected value was worked out from the definition before the counter was
changed. Definitions: the owner-approved open-question answers of 2026-12-18
(numbers 27, 30, 45, 46) and, for the mirrored words, card 84 of the same
registry with Dubremetz & Nivre 2018.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import pipeline, prosodic
from original.features.opportunity import opportunity_counts
from original.features.tier1 import TextDoc

try:
    from original.features.spacy_model import shared_nlp

    _HAS_SPACY = shared_nlp() is not None
except Exception:  # pragma: no cover
    _HAS_SPACY = False
needs_spacy = pytest.mark.skipif(not _HAS_SPACY, reason="needs the English model")


# ── Shorter sentences toward the end ─────────────────────────────────────────
# Value = 1 - min(tail mean / head mean, 2) / 2. The tail is the last n / 4
# sentences rounded to the nearest whole number, a half up (changed 2026-12-24:
# it was n - 3 * floor(n / 4), so 13 sentences had an ending of 4 and 15 one of 5).


def _of_lengths(lengths: list[int]) -> str:
    return " ".join("Word" + " word" * (n - 1) + "." for n in lengths)


@pytest.mark.parametrize(
    "lengths,value",
    [
        ([10] * 9 + [10] * 3, 0.5),  # no change: r = 1
        ([10] * 9 + [5] * 3, 0.75),  # half as long: r = 0.5
        ([10] * 9 + [15] * 3, 0.25),  # half as long again: r = 1.5
        ([10] * 9 + [2] * 3, 0.9),  # r = 0.2
        ([10] * 9 + [20] * 3, 0.0),  # twice as long: r = 2
        ([6] * 9 + [30] * 3, 0.0),  # r = 5, held at 2
        ([5] * 3 + [10] * 3 + [15] * 3 + [5] * 3, 0.75),  # head mean 10, not the longest part
        ([12] * 12 + [6] * 4, 0.75),  # 16 sentences: the last 4
        ([8] * 9 + [4, 8, 12], 0.5),  # tail mean 8
        ([10] * 10 + [5] * 3, 0.75),  # 13 sentences: 3.25, the last 3
        ([10] * 9 + [5] * 4, 1 - 5 / 9.5 / 2),  # the same 13: head 95 words in 10
        ([10] * 10 + [5] * 4, 0.75),  # 14 sentences: 3.5, the last 4
        ([10] * 11 + [5] * 4, 0.75),  # 15 sentences: 3.75, the last 4
        ([20] * 15 + [15] * 5, 0.625),  # 20 sentences: r = 0.75
    ],
)
def test_arc_hand_worked(lengths, value):
    with ff.measuring("fs3"):
        got = prosodic._arc_resolution_score(TextDoc(_of_lengths(lengths)))
    assert got == pytest.approx(value)


def test_arc_needs_twelve_sentences():
    # At 8 to 11 sentences the ending is two to five sentences, so one long
    # sentence decides it; the approved floor is 12.
    from original.features.opportunity import OPPORTUNITY_FEATURES

    eleven = _of_lengths([10] * 8 + [2] * 3)
    with ff.measuring("fs3"):
        assert prosodic._arc_resolution_score(TextDoc(eleven)) == 0.5
        spec = OPPORTUNITY_FEATURES["arc_resolution_score"]
        assert spec.floor == 12
        assert opportunity_counts(eleven)["arc_resolution_score"] == 11


# ── Paragraphs that end open ─────────────────────────────────────────────────

OPEN = [
    "Should students really have to wait that long?",
    "He asked me, “Where did everybody go?”",
    "And then we heard the door creak...",
    "And then we heard the door creak . . .",
    "I looked up and saw\u2014",
    "But nobody ever found the dog.",
    "Yet the town did nothing about it.",
    "However, not everyone agrees with this.",
    "However the school board said no.",
    "However the board said no, and the plan was dropped.",
    "Still, I wonder what she meant.",
    "Still, water was hard to find.",
    "Still we did not give up.",
    "Nevertheless, the game went on.",
    "Nonetheless, he was scared.",
    "And yet she kept the letter.",
    "On the other hand, uniforms cost money.",
    "But for me, the hardest part was the noise.",
]
CLOSED = [
    "That is why we need a later start time.",
    "The still water looked like glass.",
    "Still water runs deep.",
    "Still holding the rope, he climbed out.",
    "However hard he tried, he could not lift it.",
    "However you look at it, the plan failed.",
    "However many times we asked, she said no.",
    "Yet another storm hit the town in May.",
    "But for the rain, we would have won.",
    "It was cold, but we had fun.",
    "I do not, however, agree with him.",
    "Butter makes the cookies better.",
    "She said the well-known line.",
    "He asked why the bus was late.",
]


@pytest.mark.parametrize("sentence", OPEN)
def test_ends_open(sentence):
    assert pipeline.paragraph_left_open_v3(sentence) is True


@pytest.mark.parametrize("sentence", CLOSED)
def test_ends_closed(sentence):
    assert pipeline.paragraph_left_open_v3(sentence) is False


_SHUT = "We studied the problem. We found the answer."
_LEFT = "We studied the problem. Who could say what it meant?"


@pytest.mark.parametrize(
    "paragraphs,share",
    [
        ([_SHUT] * 4, 0.0),
        ([_LEFT] * 4, 1.0),  # the old formula read 0 here
        ([_SHUT] * 3 + [_LEFT], 0.25),
        ([_SHUT, _LEFT, _LEFT, _LEFT], 0.75),
        ([_SHUT] * 4 + [_LEFT], 0.2),
        # one-sentence paragraphs are not read
        ([_SHUT, _SHUT, _LEFT, "Why?"], 1 / 3),
        # a question earlier in the paragraph does not leave it open
        ([_SHUT, _SHUT, "Who could say? We found out in May."], 0.0),
    ],
)
def test_share_of_open_paragraphs(paragraphs, share):
    with ff.measuring("fs3"):
        got = pipeline._extract_catastrophe_index(TextDoc("\n\n".join(paragraphs)))
    assert got == pytest.approx(share)


def test_every_added_open_paragraph_raises_the_share():
    with ff.measuring("fs3"):
        values = [
            pipeline._extract_catastrophe_index(
                TextDoc("\n\n".join([_LEFT] * k + [_SHUT] * (5 - k)))
            )
            for k in range(6)
        ]
    assert values == pytest.approx([0, 0.2, 0.4, 0.6, 0.8, 1.0])


# ── Missing a, an, the ───────────────────────────────────────────────────────


def _bare(text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in prosodic.article_noun_sites(doc)[0]]


@needs_spacy
@pytest.mark.parametrize(
    "text,nouns",
    [
        ("I went to store after lunch.", ["store"]),
        ("My mom bought new car.", ["car"]),
        ("She is good student.", ["student"]),
        ("We saw big elephant at the zoo.", ["elephant"]),
        ("Boy ran across the street.", ["Boy"]),
        ("He put the book on shelf.", ["shelf"]),
        ("In story, the girl finds a key.", ["story"]),
        ("My uncle drives truck.", ["truck"]),
        ("I want to be teacher.", ["teacher"]),
        ("The author added paragraph about the war.", ["paragraph"]),
        ("She gave me gift for my birthday.", ["gift"]),
        ("There was storm in the night.", ["storm"]),
        ("It is big problem for the school.", ["problem"]),
        ("Phones play role in the lives of teens.", ["role"]),
    ],
)
def test_article_is_missing(text, nouns):
    assert _bare(text) == nouns


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        # mass and abstract nouns, whatever they are about
        "The theme is nostalgia, and she writes with patience.",
        "Testosterone and estrogen are present in both.",
        "The company has economies of scale.",
        "They rose in open mutiny and remained in exile.",
        "He asked for redress and had cause of complaint.",
        "Cinema and photography changed ethnography.",
        # fixed phrases
        "They stood face to face and then walked side by side.",
        "She went from door to door with the flyer.",
        "He came by car and she sent it by phone.",
        "It takes into account the whole plan.",
        "They work on site and the results are online.",
        # a role or a title
        "He was elected president in May.",
        "As captain, she led the team.",
        "The role of teacher is hard.",
        "Mary, daughter of King James, was the queen.",
        "Technician Robert fixed it.",
        # someone spoken to
        "“Say, uncle, where is the boat?”",
        # part of a hyphenated word or a number label
        "The commander-in-chief met us at the ship-yard.",
        "Read page 4 and problem 7.",
        # sharing the first article, or a pair
        "The teacher and student talked about it.",
        "They were husband and wife.",
        # an article further off, or a noun that modifies another
        "The average hall of fame career is short.",
        "She has good problem solving skills and cow themed items.",
        "There is a lack of trust between doctor and patient.",
        "He was promoted from “town” to “city” on the map.",
        # a verb, not a noun
        "They went to store the boxes.",
        # a determiner further off
        "Her very old, broken bicycle fell over.",
        "Each student and every teacher had this book.",
    ],
)
def test_article_is_not_missing(text):
    assert _bare(text) == []


@needs_spacy
def test_article_rate_rises_with_each_article_taken_out():
    # 12 nouns that need an article, one per sentence.
    nouns = "dog car book girl boat tree table chair cat bike horse shirt".split()
    values = []
    for k in (0, 3, 6, 12):
        text = " ".join(
            f"We saw {'' if i < k else 'the '}{n} near my garden fence."
            for i, n in enumerate(nouns)
        )
        with ff.measuring("fs3"):
            doc = TextDoc(text)
            bare, _ = prosodic.article_noun_sites(doc)
            values.append(prosodic._article_omission_rate(doc))
        assert len(bare) == k
    assert values[0] == 0.0
    assert values == sorted(set(values))


# ── Mirrored words ───────────────────────────────────────────────────────────


def _mirrored(text: str) -> int:
    with ff.measuring("fs3"):
        return len(prosodic.chiasmus_spans(TextDoc(text)))


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "Ask not what your country can do for you; ask what you can do for your country.",
        "Eat to live, do not live to eat.",
        "When the going gets tough, the tough get going.",
        "If you fail to plan, you plan to fail.",
        "Fair is foul, and foul is fair.",
        "Winners never quit and quitters never win, but quit to win and win to quit.",
        "You can take the boy out of the country, but not the country out of the boy.",
        "The rules control the players. The players do not control the rules.",
        "It is not the size of the dog in the fight, it is the size of the fight in the dog.",
        "We do not stop playing because we grow old; we grow old because we stop playing.",
    ],
)
def test_mirrored(text):
    assert _mirrored(text) == 1


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        # the next sentence simply goes on about the same two things
        "The teacher called the student. The student thanked the teacher.",
        "Marty wants to keep Shiloh. Shiloh runs away before Marty gets home.",
        "Whitman wants his students to choose. His students learn from Whitman.",
        "My gender is mine. I share my gender with my mother, and my mother is a woman.",
        # the same order both times
        "The boy loves the dog and the boy feeds the dog.",
        "I came, I saw, I conquered.",
        # one word over and over
        "People love their money and people love people.",
        "A sad day for me, a sad day for him, and a sad day for her.",
        # word classes mirrored, no word repeated
        "They kept cattle and swine. Horses and men walked on.",
        "We went to the store and then we came home.",
        "Good stress can help you. Bad stress can hurt you.",
    ],
)
def test_not_mirrored(text):
    assert _mirrored(text) == 0


# ── Comma splices, and where they fall ───────────────────────────────────────


def _splices(text: str) -> int:
    with ff.measuring("fs3"):
        return len(prosodic.comma_splice_spans(TextDoc(text)))


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "It was cold, I wore my coat.",
        "My dog is old, he sleeps all day.",
        "The test was hard, nobody finished it.",
        "I love pizza, it is my favorite food.",
        "The bell rang, we ran outside.",
        "The phone rang, I answered it.",
        "She was tired, however, she finished the race.",
        "School starts too early, students are tired.",
        "The book was long, I liked it anyway.",
        "We lost the game, the coach was upset.",
        "He opened the box, there was nothing inside.",
        "This is a problem, we need to fix it.",
    ],
)
def test_comma_splice(text):
    assert _splices(text) == 1


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "It was cold, so I wore my coat.",
        "When the bell rang, we ran outside.",
        "If you study, you will pass.",
        "My dog, who is old, sleeps all day.",
        "She was tired; however, she finished the race.",
        "I packed a tent, a map, and a lamp.",
        "I got up, ate breakfast, and ran outside.",
        "“I am tired,” she said.",
        "In the morning, we went to the lake.",
        "Because of the storm, the game was moved.",
        "He is tall, isn't he?",
        "The girl sat down, her hands shaking.",
        "The work done, we went home.",  # = once the work was done
        "The bell rang, we ran, and the door shut.",  # a series of three
    ],
)
def test_not_a_comma_splice(text):
    assert _splices(text) == 0


_S = "It was cold outside, I wore my coat."
_A = "We walked to town."
_B = "The shop was shut."


@needs_spacy
@pytest.mark.parametrize(
    "paragraphs,places,value",
    [
        # all four in the same third
        ([f"{_S} {_A} {_B}"] * 4, ["early"] * 4, 1.0),
        ([f"{_A} {_S} {_B}"] * 4, ["mid"] * 4, 1.0),
        ([f"{_A} {_B} {_S}"] * 4, ["late"] * 4, 1.0),
        # two and two: 1 - 1 / log2(3) = 1 - 0.6309
        (
            [f"{_S} {_A} {_B}"] * 2 + [f"{_A} {_B} {_S}"] * 2,
            ["early"] * 2 + ["late"] * 2,
            0.369070,
        ),
        # two in each third: no preference
        (
            [f"{_S} {_A} {_B}", f"{_A} {_S} {_B}", f"{_A} {_B} {_S}"] * 2,
            ["early", "mid", "late"] * 2,
            0.0,
        ),
        # every sentence a splice: one in each third, twice over
        ([f"{_S} {_S} {_S}"] * 2, ["early", "mid", "late"] * 2, 0.0),
        # a paragraph of six: places 0-1, 2-3, 4-5
        (
            [f"{_S} {_S} {_A} {_B} {_A} {_S}"] * 2,
            ["early", "early", "late"] * 2,
            1 - (2 / 3 * 0.5849625 + 1 / 3 * 1.5849625) / 1.5849625,
        ),
        # paragraphs of two sentences have no middle: not placed
        ([f"{_S} {_A}"] * 5, [], 0.5),
        # three placed splices are too few
        ([f"{_S} {_A} {_B}"] * 3, ["early"] * 3, 0.5),
        # no splices at all
        ([f"{_A} {_B} {_A}"] * 4, [], 0.5),
    ],
)
def test_where_splices_fall(paragraphs, places, value):
    with ff.measuring("fs3"):
        doc = TextDoc("\n\n".join(paragraphs))
        assert prosodic.splice_positions_v3(doc) == places
        got = prosodic._error_topology_consistency(doc)
    assert got == pytest.approx(value, abs=1e-5)
