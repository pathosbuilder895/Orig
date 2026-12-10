"""FEATURE_SET=3, fifth round: comma_splice_rate, polysyndeton_ratio and
additive_ratio.

Each case is the shape of a place the modern-writer answer key
(validation/habit_accuracy/, items_fs3_fresh3) marked wrong, reworded into a
short sentence, or a real instance the rules must still count. The
``*_spans`` functions are what the extractor counts from under fs3, so the
staff evidence page quotes exactly those places; under FEATURE_SET unset / 1
/ 2 the old values stand.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2, prosodic
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
pytestmark = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _found(fn, text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in fn(doc)]


def _additive(text: str) -> list[str]:
    with ff.measuring("fs3"):
        return [text[a:b] for a, b in lexicon_v2.marker_spans_v3(text, "additive")]


# ── Comma splices ────────────────────────────────────────────────────────────

NOT_SPLICES = [
    # a series of three or more clauses closed by "and" / "or", serial comma
    # or not (Quirk et al. 1985 §13.92; Chicago 6.19)
    "The story is highly original, the characters are compelling and the mix of humor "
    "and emotion is done very well.",
    "Contaminants do not belong in drinking water, pipes should not be made of wood and "
    "it is up to Congress to act.",
    "A ticking clock can become unbearably loud, the skin may become so sensitive that "
    "it itches, tinnitus may occur, and strange and strong smells may be observed in "
    "the body.",
    "The parent can either remain separated from his family, the family can relocate "
    "and endure hardships, or lastly, the parent can attempt to re-enter the country.",
    "Comic movies fit well in the thriller genre, space films fall directly in the "
    "fantasy category, the hammer movies range from drama to pulp fiction, and Doctor "
    "Strange plummets audiences into surrealism.",
    # an appositive noun phrase with a contact relative clause (Quirk §17.65)
    "Neutrality is a stifling concept, one Bakhtin thought was antithetical to natural language.",
    # an opening clause after "by the time", "from the moment" (Quirk §14.12)
    "From the moment we meet him, he embodies deviant behaviour.",
    "By the time the officer breached his room, the gunman had already shot himself in the head.",
    # a parenthetical reporting clause (Quirk §15.53)
    "That would not have worked, the poet informs us later.",
    # two pieces joined where a block quotation was dropped
    "Mammy Jane explains her opinion of her people, This shows how she has been institutionalized.",
    # "and" joins the clauses; the comma closes a fronted adverbial
    "Google keeps its clients by providing good performance and in the future, it will "
    "only get better.",
    # an absolute phrase whose predicate is coordinated (Quirk §15.58)
    "There also exists a correlation between service and suicide, many of these deaths "
    "occurring after a member returns home and cannot cope.",
]


@pytest.mark.parametrize("text", NOT_SPLICES)
def test_not_a_comma_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


SPLICES = [
    "I didn't drop out, I just flunked out.",
    "My seat belt is stuck, I cannot escape.",
    "Some call it a crime, others call it human.",
    "He did not stop, he did not speak.",
    "The drill sergeants started screaming, recruits started crying.",
    # ("The country was split into two sides, the north controlled one half
    # and the south controlled the other." moved to round 9: the parse puts a
    # finite verb inside the right subject, so the place is not unmistakable)
    # "more or less" is not a conjunction joining clauses; "but" closes no series
    "Things are more or less divine, states of mind are more or less religious, but the "
    "boundaries are misty.",
    # a capitalised pronoun after the comma is still a splice
    "He felt embarrassed, His father was opening up new lines of thought.",
]


@pytest.mark.parametrize("text", SPLICES)
def test_comma_splice_counted(text):
    assert len(_found(prosodic.comma_splice_spans, text)) == 1


# ── Polysyndeton ─────────────────────────────────────────────────────────────

NOT_POLYSYNDETON = [
    # the last "item" starts the next clause
    "Floods are directly related to rainfall and runoff and dams can be overwhelmed by floods.",
    "These individuals unnecessarily clog the criminal justice system and our prisons "
    "and change must occur.",
    # the last "item" is the next verb
    "He takes cases for widows and orphans and gloats about giving money.",
    # the series cuts a fixed term ("exposure and response prevention")
    "They use psychoeducation and exposure and response prevention.",
    # two levels: "loved and respected" share one object, then a modal predicate
    "He loved and respected his friends and family and would do anything for them.",
    # two pairs paired off by their determiners
    "With his dark hair and eyes and a natural confidence and warmth, he is calm.",
    # titles
    "In both Road to Perdition and The Diving Bell and the Butterfly, it is.",
    # "try and" means "try to" (Quirk §13.98)
    "She uses the recorder to try and save lives and prevent disasters.",
]


@pytest.mark.parametrize("text", NOT_POLYSYNDETON)
def test_not_polysyndeton(text):
    assert _found(prosodic.polysyndeton_spans, text) == []


POLYSYNDETON = [
    ("I was tired and angry and afraid.", "tired and angry and afraid"),
    (
        "People in finance and securities and electronics had money.",
        "finance and securities and electronics",
    ),
    ("We saw mountains and roads and dust.", "mountains and roads and dust"),
    (
        "A Christian minister and his church and congregation met.",
        "A Christian minister and his church and congregation",
    ),
    (
        "He took a basin of water and stooped and washed their feet.",
        "He took a basin of water and stooped and washed their feet",
    ),
]


@pytest.mark.parametrize("text,span", POLYSYNDETON)
def test_polysyndeton_counted(text, span):
    assert _found(prosodic.polysyndeton_spans, text) == [span]


# ── Additive links ───────────────────────────────────────────────────────────

NOT_ADDITIVE = [
    # "but also" adding a participle phrase to a list inside a clause
    "God is at work in our lives, saving us, sanctifying us but also sending us.",
    # "also" inside a reported or embedded clause ("too")
    "They do not like those habits and assume they also practice them.",
    "The aim was to determine if these properties were also in force.",
    # manner "similarly" ("in a similar way") inside its clause
    "Most of the other memories are similarly chosen for their poignancy.",
]


@pytest.mark.parametrize("text", NOT_ADDITIVE)
def test_not_an_additive_link(text):
    assert _additive(text) == []


ADDITIVE = [
    ("The tales show us it is also not merely a modern phenomenon.", "also"),
    ("The first point is clear. Similarly, the second point holds.", "Similarly"),
    ("He was tired. He also had a cold.", "also"),
    ("They know the laws; and likewise have a great knowledge of the people.", "likewise"),
]


@pytest.mark.parametrize("text,word", ADDITIVE)
def test_additive_link_counted(text, word):
    assert _additive(text) == [word]


def test_fs2_unchanged_by_fs3_rules():
    """The fs3-only rules never touch the fs2 link list."""
    text = "They do not like those habits and assume they also practice them."
    with ff.measuring("fs2"):
        spans = lexicon_v2.first_marker_spans(text, "additive")
    assert [text[a:b] for a, b in spans] == ["also"]
