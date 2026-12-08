"""FEATURE_SET=3, third round: that_which_ratio and comma_splice_rate.

Each case is the shape of a place the fresh-writer answer key
(validation/habit_accuracy/) marked wrong after round 2, or a real instance
the new rules must still count. The ``*_spans`` functions are what the
extractor counts from under fs3, so the staff evidence page quotes exactly
those places; under FEATURE_SET unset / 1 / 2 the old values stand.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import prosodic, tier6
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
pytestmark = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _found(fn, text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in fn(doc)]


# ── that / which: relative "that" only ───────────────────────────────────────

NOT_RELATIVE = [
    # it-clefts whose focus is a phrase, not one word (Biber et al. 1999 §11.4)
    "Or is it the glitter of gems that allures the eye?",
    "Each of these modes of thinking derives its utility from the deficiencies of the "
    "other; but it is in a great measure the opposition of the other that keeps each "
    "within the limits of reason and sanity.",
    "And if, as happens but rarely, these prerogatives are conferred on virtuous men, it "
    "is only the virtue of those who exercise them that pleases.",
    "But it is not the minds of heretics that are deteriorated most.",
    # a content clause after a noun that takes one (Biber et al. 1999 §8.13)
    "Modern psychology assumes as a convenient hypothesis that the dependence of mental "
    "states upon bodily conditions must be thorough-going and complete.",
    # purpose "that" (in order that)
    "Never read thou the word that thou mayest appear more learned or wise; but study "
    "for the mortification of thy sins.",
    "This Being gave all human faculties that they might be cultivated and unfolded.",
    # result clauses after "so ..." and "such ..." (Quirk et al. 1985 §15.50)
    "Grant, however, there be somewhere found one of so happy a character that God and "
    "man alike agree in their judgments about him.",
    "It was such a storm that we stayed indoors.",
    # "that" with no gap to fill after a noun not of time, place, reason or manner
    "Lord, what is man that Thou art mindful of him?",
]


@pytest.mark.parametrize("text", NOT_RELATIVE)
def test_not_a_relative_that(text):
    assert _found(tier6.that_which_spans, text) == []


RELATIVE = [
    # stranded prepositions: "that" is their object
    ("Whence is this heaven which I see, and this earth that I tread upon?", 1),
    (
        "Men were not all astray in the first thing that they were seeking after, though "
        "they erred in many things.",
        1,
    ),
    ("Those things that we are not much dependent upon, it is easy to neglect.", 1),
    # relative adverb "that" after a noun of time (Biber et al. 1999 §8.7)
    ("I remember the day that he died.", 1),
    # "it" + "be" without a cleft: indefinite nouns, a relative inside the
    # focus, a clause on a noun after a phrase focus, an adjective complement
    ("It is the difference between a gospel that saves and a gospel that enslaves.", 2),
    ("It was some unique infliction that they alone must bear.", 1),
    ("It was from the love of God that saw no excellency in us to attract it.", 1),
    (
        "It may well be sufficient to induce us to resolve to cleave to those that forsake "
        "their sins and idols.",
        1,
    ),
    (
        "It is prayer which is the link between the King and the Church--the human link "
        "that has its divine strength in the power of the Holy Ghost.",
        1,
    ),
]


@pytest.mark.parametrize(("text", "n"), RELATIVE)
def test_relative_that_is_counted(text, n):
    assert _found(tier6.that_which_spans, text) == ["that"] * n


def test_that_which_value_is_counted_from_the_spans():
    text = " ".join(t for t, _ in RELATIVE) + " " + " ".join(NOT_RELATIVE)
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        that_n, which_n = tier6._that_which_counts(doc)
        assert that_n == len(tier6.that_which_spans(doc))
        assert tier6.that_which_ratio(doc) == pytest.approx(that_n / (that_n + which_n))


# ── Comma splices ────────────────────────────────────────────────────────────

NOT_SPLICES = [
    # comment clauses after the main clause (Quirk et al. 1985 §15.54)
    "She had some public instincts, it is true; she hated the Lutherans.",
    "It is excellent, we must all allow; yet this government never furthered any enterprise.",
    # proportional "the more ..., the more ..." (Quirk et al. 1985 §15.68)
    "The more violence thou dost unto thyself, the more thou shalt profit.",
    # a noun phrase in apposition ending in a postposed participle
    "Of this we were assured on good grounds, the testimony of her good conversation "
    "and her faith unfeigned.",
    # a series of clauses closed by ", and" (CMOS 6.22; Quirk et al. 1985 §13.92)
    "Their impulses are consistent with one another, their will follows without trouble "
    "the guidance of their intellect, their passions are not excessive, and their lives "
    "are little haunted by regrets.",
]

SPLICES = [
    "Jealousy is a devil, it is a horrid monster.",
    "They cannot will, they can hardly wish.",
    "It is true, I went off secretly; but that was more your fault than mine.",
    "The dog barked, the cat ran.",
    "Piety is the mask, the inner force is tribal instinct.",
    "There is yet time, the hour is not past.",
    "You may rejoice, I must mourn.",
]


@pytest.mark.parametrize("text", NOT_SPLICES)
def test_not_a_comma_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


@pytest.mark.parametrize("text", SPLICES)
def test_comma_splice_is_still_counted(text):
    assert _found(prosodic.comma_splice_spans, text) == [text]


def test_comma_splice_value_is_counted_from_the_spans():
    text = " ".join(SPLICES + NOT_SPLICES)
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        n = len(prosodic.comma_splice_spans(doc))
        assert n == len(SPLICES)
        assert prosodic._comma_splice_rate(doc) == pytest.approx(
            min(n / doc.sentence_count * 100 / 30.0, 1.0)
        )


# ── Old measurements unchanged ───────────────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_rules_unchanged_outside_fs3(measurement):
    text = " ".join(NOT_RELATIVE + [t for t, _ in RELATIVE] + NOT_SPLICES + SPLICES)
    with ff.measuring(measurement):
        doc = TextDoc(text)
        lower = doc.clean.lower()
        that_n = len(tier6.THAT_REL_RE.findall(lower))
        which_n = len(tier6.WHICH_REL_RE.findall(lower))
        assert tier6._that_which_counts(doc) == (that_n, which_n)
        splices = sum(1 for s in doc.sentences if prosodic._is_comma_splice(s))
        assert prosodic._comma_splice_rate(doc) == pytest.approx(
            min(splices / doc.sentence_count * 100 / 30.0, 1.0)
        )
