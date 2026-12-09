"""FEATURE_SET=3, seventh round: comma_splice_rate and polysyndeton_ratio.

Each case is the shape of a place the modern fan fiction answer key
(validation/habit_accuracy/, items_fs3_fresh7) marked wrong, reworded into a
short sentence, or a real instance the rules must still count. The rules ask
for positive evidence: after the comma of a splice, a clause with its own
subject and finite verb, not an absolute phrase ("anger etched on his
visage") or a clause joined by "only" meaning "but"; in a polysyndetic series,
one list of one verb form inside one quotation, not a name holding "and".
Under FEATURE_SET unset / 1 / 2 none of these rules is read.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import prosodic
from original.features.spacy_model import shared_nlp
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
pytestmark = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _found(fn, text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in fn(doc)]


# ── Comma splices ────────────────────────────────────────────────────────────

NOT_SPLICES = [
    # an absolute phrase: a noun, a participle, and a possessive that refers
    # back to the subject before the comma (Quirk et al. 1985 §15.58)
    "He left the room, anger etched on his visage.",
    "Gabriel looked at Selene, disbelief etched on his face.",
    "They walked into the night, their hands clutched together.",
    "Nina pushed against the door, her entire body bent toward it.",
    "Alia sat on the floor beside the fire, her black wings huddled up to her.",
    # a bare verb after a past-tense clause; the dashes set off a parenthesis
    "He watched his jaw clench, his hands wring - a nervous habit of his - as the truth set in.",
    # a participle-only form heads no clause
    "Bodies strewn carelessly, some of them huddled together for warmth.",
    # "only" as a conjunction meaning "but"
    "Fox pulled his lover into another kiss, only this one was different.",
    # a contraction typed with a quotation mark is not a subject
    'John didn"t want to be there, didn"t want to see the knife.',
]


@pytest.mark.parametrize("text", NOT_SPLICES)
def test_not_a_comma_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


SPLICES = [
    # "only" after a negated clause is the focusing adverb of "not X, only Y"
    "No wind stirred the surface, only the mist dulled the lake.",
    # no possessive referring back: a clause, not an absolute phrase
    "The Warrior drew his sword, blue fire gathered at the tip.",
    "The program's screams filled the room, his agony doubled.",
    # a name or a pronoun as subject is a clause
    "Susan and Edmund pulled Peter to his feet, Peter moaned in protest.",
    "Akira smiled happily, this place was like a second home.",
    # an archaic auxiliary misread as the subject keeps the clause finite
    "Thou hast broken my bonds in sunder, I will offer unto Thee the sacrifice.",
]


@pytest.mark.parametrize("text", SPLICES)
def test_comma_splice_counted(text):
    assert len(_found(prosodic.comma_splice_spans, text)) == 1


def test_reporting_clause_after_a_thought_is_an_aside():
    doc = shared_nlp()("He is quite obsessed with his wife, I commented in my head.")
    comma = next(t for t in doc if t.text == ",")
    right = next(t for t in doc if t.text == "commented")
    assert prosodic._is_reporting_aside(right, comma)


# ── Polysyndeton ─────────────────────────────────────────────────────────────

NOT_POLYSYNDETON = [
    # a shop's name holding "and" ("a Bait and Tackle") is one item
    "But it is next to a Bait and Tackle and the basketball section of a store.",
    # a chain of clauses mixing commas and "and"; the bare "ask" is no past tense
    "His hand was still firm on his arm, and nothing broke, nothing fractured, and "
    'Sebastian didn"t ask any questions.',
    # a garbled sentence: past tenses and a bare verb are not one series
    "Raymond took the jewelry they had found and sold it a pawn shop and get a good "
    "chuck of money.",
]


@pytest.mark.parametrize("text", NOT_POLYSYNDETON)
def test_not_polysyndeton(text):
    assert _found(prosodic.polysyndeton_spans, text) == []


POLYSYNDETON = [
    ("I saw Peter and Susan and Edmund at the gate.", "Peter and Susan and Edmund"),
    (
        "She leapt to her feet and grabbed the man and shook him back and forth.",
        "She leapt to her feet and grabbed the man and shook him back and forth",
    ),
    ("In Him we live and move and have our being.", "In Him we live and move and have our being"),
    (
        "You struck Viney and kicked her and hurt her.",
        "You struck Viney and kicked her and hurt her",
    ),
    (
        "There was music and people and laughter, food and drink and more people.",
        "food and drink and more people",
    ),
]


@pytest.mark.parametrize("text,span", POLYSYNDETON)
def test_polysyndeton_counted(text, span):
    assert span in _found(prosodic.polysyndeton_spans, text)


def test_series_may_not_cross_a_quotation_mark():
    doc = shared_nlp()('"I did-" his voice caught. "Go and run" and hide.')
    # from inside the speech past its closing mark into narration
    assert prosodic._crosses_quotation(doc[1:7])
    # from inside a quotation past its closing mark
    assert prosodic._crosses_quotation(doc[9:15])
    # a whole quotation inside the span opens and closes there
    assert not prosodic._crosses_quotation(doc[8:13])


# ── fs3 only ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round7_rules_not_read_outside_fs3(monkeypatch, measurement):
    """v1 and fs2 count splices and series without any of these rules."""

    def boom(*_a, **_k):
        raise AssertionError("fs3-only rule read")

    for name in (
        "_is_absolute_phrase",
        "_is_participle_form",
        "_not_a_word",
        "_only_as_conjunction",
        "_one_verb_form",
        "_name_with_and",
        "_crosses_quotation",
    ):
        monkeypatch.setattr(prosodic, name, boom)
    text = (
        "He left the room, anger etched on his visage. I was tired and angry and afraid. "
        "We saw roads, dust, rain."
    )
    with ff.measuring(measurement):
        doc = TextDoc(text)
        prosodic._comma_splice_rate(doc)
        prosodic._polysyndeton_ratio(doc)
