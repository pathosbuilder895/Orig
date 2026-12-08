"""FEATURE_SET=3, seventh round of stance rules (features/stance_v3.py).

"must be" now counts as a confidence word only in the forms of a conclusion
(Coates 1983; Palmer 2001): an it/there/this/that subject, a noun phrase
that identifies the subject, a progressive, or an adjective with a degree
word, a frame of reasoning or a reason after it. A goal after the "must"
and a passive make it a requirement. Booster adverbs after "almost", after a
frequency word or grading a pair of adjectives, "is clear whether" and
"that is evident throughout" are no longer counted. v1 and fs2 never reach
the new rules.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2, tier3
from original.features.tier1 import TextDoc


def _marked(spans_fn, text: str, measurement: str = "fs3") -> list[str]:
    with ff.measuring(measurement):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in spans_fn(doc)]


@pytest.mark.parametrize(
    "text, word",
    [
        # "must" of a requirement or of events
        ("The former must be familiar with systems if they are to assist the latter.", "must"),
        ("A data journalist must be conscious of this if they want to portray the truth.", "must"),
        ("Both sides share the assumption that allegory must be unequivocal.", "must"),
        ("Taylor offers three conclusions that must occur.", "must"),
        ("The crew gets sick, and the plane must now be emergency landed.", "must"),
        ("The man must be so much, that he must make all circumstances indifferent.", "must"),
        # adverbs that grade a word
        ("You have almost certainly seen one.", "certainly"),
        ("The author was almost certainly James.", "certainly"),
        ("This is a property sometimes clearly present in touch.", "clearly"),
        ("Next is the sense of touch for clearly pleasant or unpleasant stimuli.", "clearly"),
        # "clear" and "evident" that assert nothing
        ("They are aligned so that it is clear whether students meet them.", "is clear"),
        ("It leads to the trauma that is evident throughout the sections.", "is evident"),
    ],
)
def test_fs3_seventh_round_not_counted(text, word):
    assert word not in _marked(tier3.assertion_spans, text)


@pytest.mark.parametrize(
    "text, word",
    [
        ("It must be history, too, which provides an alternative.", "must"),
        ("Then, there must be sin somewhere causing it.", "must"),
        ("This must be the highest good of all.", "must"),
        ("He takes it on faith that Kuzmich must be the prolific author he claims to be.", "must"),
        ("Snow tells Katniss her district must be very proud.", "must"),
        ("Connie must be the ecological other because she has no choice.", "must"),
        ("Assuming that the deity must be non-existent is a theology.", "must"),
        (
            "'Tis clear that all the good must be happy for the very reason that they are good.",
            "must",
        ),
        ("He must have known the answer already.", "must"),
        ("For momentous it must be, if there be a God.", "must"),
        ("The circumstances, it is evident, must be few.", "must"),
        ("Most certainly the judges were wrong.", "certainly"),
        ("This document is clearly biased.", "clearly"),
        ("Rather than condemning these clearly negative behaviors, they praise them.", "clearly"),
        ("It is clear why they are critical issues.", "is clear"),
        ("His desire is evident throughout the novel.", "is evident"),
    ],
)
def test_fs3_seventh_round_still_counted(text, word):
    assert word in _marked(tier3.assertion_spans, text)


def test_fs3_seventh_round_reaches_epistemic_ratio():
    with ff.measuring("fs3"):
        doc = TextDoc("You have almost certainly seen one. It is clear whether it works.")
        # No confidence word is left; "almost" still counts as a softening
        # word, so the ratio reads fully hedged.
        assert tier3.assertion_spans(doc) == []
        assert tier3.epistemic_certainty_ratio(doc) == 0.0


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_unchanged(measurement):
    text = (
        "The former must be familiar with systems if they are to assist the latter. "
        "You have almost certainly seen one. It is clear whether it works."
    )
    with ff.measuring(measurement):
        doc = TextDoc(text)
        got = tier3.assertion_spans(doc)
        assert got == lexicon_v2.assertion_spans(doc)
