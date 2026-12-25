"""FEATURE_SET=3: words inside quotation marks are not the writer's own step.

The step tagger (``tier9.move_sequence_v3``) reads each sentence's cues:
question, contrast, conclusion, evidence, claim. A cue in a quoted lyric or a
speaker's line belongs to whoever is quoted. Each expected step was set by
reading the sentence, not by running the code."""

import pytest

from original.features import feature_flags as ff
from original.features import sources_v3
from original.features.tier1 import TextDoc
from original.features.tier9 import _build_move_sequence, move_sequence_v3

needs_spacy = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)


def _steps(text: str) -> list[str]:
    with ff.measuring("fs3"):
        return move_sequence_v3(TextDoc(text))


@needs_spacy
@pytest.mark.parametrize(
    "sentence, step",
    [
        # contrast
        ('The line "never begins it, but once engaged" is loud.', "N"),
        ("The line \u201cnever begins it, but once engaged\u201d is loud.", "N"),
        ("The line \u2018never begins it, but once engaged\u2019 is loud.", "N"),
        ("The line 'never begins it, but once engaged' is loud.", "N"),
        ("The band sings \u201cyou may leave;\non the other hand, stay\u201d all night.", "N"),
        ('The line "never begins it" is loud, but the song is short.', "K"),
        ('But the line "never begins it" is loud.', "K"),
        # conclusion
        ('Her favorite saying was "therefore, we eat" at dinner.', "N"),
        ('Her favorite saying was "all in all, we eat" at dinner.', "N"),
        ('Therefore, the line "we eat" stays.', "R"),
        # evidence
        ('The sign had the words "for example, tigers" on it.', "N"),
        ('For example, the sign had the words "big tigers" on it.', "E"),
        # claim
        ('The shirt had "I think we lost" on it.', "N"),
        ('I think the shirt had "we lost" on it.', "C"),
        ('"You must leave this town," the old sign read.', "N"),
        ('The town must remove the "leave now" sign.', "C"),
        # question: someone else asks it
        ('Her favorite song was "Where Did You Sleep?"', "N"),
        ('Why did the band sing "never begins it"?', "Q"),
        ('My question is, "How do rivers move?"', "Q"),  # the writer's own question
        ('I asked myself, "Why am I here?"', "Q"),
        # the evidence step itself: a quotation with its speaker or its page
        ('Lee writes, "The river is old but the bank is new."', "E"),
        ('"The river is old but the bank is new" (Lee 4).', "E"),
    ],
)
def test_only_the_writers_own_words_signal_a_step(sentence, step):
    assert _steps(sentence) == [step]


@needs_spacy
@pytest.mark.parametrize(
    "sentence",
    [
        "The dogs' bowl was full, but the cats' bowl was empty.",
        "'Tis late, but the students' work goes on.",
        "It's old, but it isn't theirs'.",
        "The '90s were loud, but the bands' songs were good.",
        'The board was 6" wide, but the shelf was 8" wide.',
        'He called it "a loud song, but the band was good.',
        "He called it \u201ca loud song, but the band was good.",
        "He called it 'a loud song, but the bands' music was good.",
        "He called it a loud\u201d song, but the band was good.",
    ],
)
def test_apostrophes_and_a_mark_that_never_closes_hide_nothing(sentence):
    assert _steps(sentence) == ["K"]


@needs_spacy
def test_a_mark_that_never_closes_does_not_swallow_the_paper():
    rest = (
        'The band was good, but the hall was cold.\n\nThey played "a slow song" at the end. '
        "However, nobody left."
    )
    assert _steps('He called it "a loud song.\n\n' + rest) == ["N", "K", "N", "K"]
    assert _steps("He called it \u201ca loud song. " + rest) == ["N", "K", "N", "K"]
    assert _steps("He called it 'a loud song. " + rest) == ["N", "K", "N", "K"]


@needs_spacy
def test_a_quotation_over_two_sentences():
    text = 'Their song goes "We walked all night. But the road was long." It is sad.'
    assert "K" not in _steps(text)


def test_where_quotations_are():
    def quoted(text):
        return [text[a:b] for a, b in sources_v3.quoted_ranges(text)]

    assert quoted('a \u201cb c" d') == ['\u201cb c"']  # one curly, one straight mark
    assert quoted("say 'the dogs' bowl is full,' he said") == ["'the dogs' bowl is full,'"]
    assert quoted("the words 'less' and 'more' here") == ["'less'", "'more'"]
    assert quoted("the dogs' bowl and the cats' bowl") == []
    assert quoted("rock 'n' roll, get 'em, the '90s kids'") == []
    assert quoted("she said \"he told me 'go' twice\" once") == ["\"he told me 'go' twice\""]


def test_the_other_measurements_still_read_every_word():
    text = 'The line "never begins it, however, once engaged" is loud.'
    assert _build_move_sequence(TextDoc(text)) == ["K"]
