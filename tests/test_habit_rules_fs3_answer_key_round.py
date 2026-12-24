"""FEATURE_SET=3 habit rules changed in the answer-key round (2026-12-23,
validation/habit_answer_key/): each case is a sentence that round found
counted wrong or missed, and the near cases that must not move."""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2, prosodic, text_rules, tier1, tier3, tier4
from original.features.tier1 import TextDoc


def _spans(fn, text):
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in fn(doc)]


def _first_person(doc):
    return tier3.pronoun_spans(doc, True)


# ── Comma splices ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        # a short time phrase opens the left clause
        "Ten minutes later the tent was up, it looked like a big green bubble.",
        # a clause the parse calls adverbial with nothing subordinating it
        "The tent was up, it looked like a big green bubble.",
    ],
)
def test_splice_after_a_time_phrase_is_counted(text):
    assert len(_spans(prosodic.comma_splice_spans, text)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "When the bell rang, we ran outside.",
        "The more you read, the more you learn.",
        "Had I known, I would have stayed.",
        # labelled no in validation/habit_accuracy/key.jsonl
        "By the fifteenth the season was in full blast, Opera and theatres were putting forth "
        "their new attractions, dinner-engagements were accumulating, and dates for dances "
        "being fixed.",
        "On the particular night I have in mind, we were waiting for the light to go out.",
    ],
)
def test_not_a_splice(text):
    assert _spans(prosodic.comma_splice_spans, text) == []


# ── Passives ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    ["I was really excited.", "My only disappointment was the last chapter, which felt rushed."],
)
def test_not_a_passive(text):
    assert _spans(tier1.passive_spans, text) == []


def test_a_dash_before_the_helper_does_not_hide_a_passive():
    text = "Our boat\u2014the Amanda\u2014was passed by the steamers."
    assert len(_spans(tier1.passive_spans, text)) == 1


# ── Pronouns, words and punctuation ─────────────────────────────────────────


def test_contractions_count_as_their_pronoun():
    assert _spans(_first_person, "I'm sure we've seen it. Let's go.") == [
        "I'm",
        "we've",
        "Let's",
    ]


@pytest.mark.parametrize(
    "text, found",
    [
        ("The show let's me relax.", ["me"]),
        # "book I" here is not "Book I": the writer reads it.
        ("This is the most exciting book I've read.", ["I've"]),
        ("The best book I read was long. The part I liked was short.", ["I", "I"]),
        ("Book I of the poem is long. See chapter I, then Part I.", []),
    ],
)
def test_the_writer_after_book_or_part_is_not_a_numeral(text, found):
    assert _spans(_first_person, text) == found


def test_family_words_are_people():
    text = "That night it rained on our bags. Mom said it was the loudest storm of the summer."
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert prosodic.pronoun_ambiguity_spans(doc) == []


def test_numbers_with_inner_marks_are_one_word():
    assert text_rules.tokenize("at 8:30, 20,000 people, 3.5 percent") == [
        "at",
        "8:30",
        "20,000",
        "people",
        "3.5",
        "percent",
    ]


def test_colon_inside_a_number_is_not_punctuation():
    with ff.measuring("fs3"):
        doc = TextDoc("We met at 8:30 to read John 3:16: then left.")
        assert tier4.semicolon_colon_rate(doc) == pytest.approx(100 / doc.word_count)


def test_so_before_a_comparative_links():
    with ff.measuring("fs3"):
        doc = TextDoc("School starts later, so fewer drivers are tired.")
        assert "so" in [doc.clean[a:b].lower() for a, b in lexicon_v2.transition_spans(doc)]


def test_might_is_not_dropped_by_the_sentence_before():
    text = "I admit that the ending seems impossible. Some readers might say it is slow."
    assert "might" in _spans(tier3.hedge_spans, text)
    assert _spans(tier3.hedge_spans, "It is so that the world may see.") == []


# ── And-chains ──────────────────────────────────────────────────────────────


def test_floating_all_does_not_break_an_and_chain():
    text = "When students sleep enough, attention and memory and mood all improve."
    with ff.measuring("fs3"):
        poly, _ = prosodic._series_spans(TextDoc(text))
    assert len(poly) == 1
