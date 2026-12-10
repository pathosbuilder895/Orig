"""FEATURE_SET=3, eleventh round: comma_splice_rate on unread books.

Judged on unread books (items_fs3_fresh11), the round-10 rules were right on
15 of 19 places both labellers settled. Of the four wrong places, three are
fixed here; the fourth ("He lay in a lower berth, the little pillow wadded
into a lump": an absolute phrase whose "-ed" form looks exactly like a past
tense) is left, because nothing in the words tells it from "the boy walked
into the room".

* "A, B and C" with no comma before "and" is still a series of clauses
  (Chicago Manual of Style 17th ed. 6.19): "He had the men, he had the guns
  and he had the money too". It is read only when the two clauses share their
  verb word, since "split the peninsula, the USSR controlled north and the
  USA controlled south" (both labellers: a splice) has the same shape with
  different verbs.
* A present "-s" verb right after a bare singular noun, in a sentence whose
  left clause is past tense, is a plural noun the parser read as a verb ("the
  cheek bones a little salient" has no verb).

Under FEATURE_SET unset / 1 / 2 none of these rules is read.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import prosodic
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _found(text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in prosodic.comma_splice_spans(doc)]


def _without_round11(monkeypatch):
    monkeypatch.setattr(prosodic, "_series_closed_without_comma", lambda r, h: False)
    monkeypatch.setattr(prosodic, "_noun_read_as_verb", lambda l, r, s: False)


NOT_SPLICES = [
    # reworded from items_fs3_fresh11: a series of three clauses, no serial comma
    "She had the keys, she had the map and she had the car as well.",
    # a plural noun compound the parser reads as subject and verb (Frank
    # Norris, public domain; reworded forms parse differently, so the very
    # sentence pins the parse that leaked)
    "His cheeks were of a brownish red, the cheek bones a little salient.",
]


@needs_spacy
@pytest.mark.parametrize("text", NOT_SPLICES)
def test_reworded_not_counted(text, monkeypatch):
    assert _found(text) == []
    _without_round11(monkeypatch)
    assert len(_found(text)) == 1  # it was counted before this round


SPLICES = [
    "The dog barked, the cat ran.",
    # different verbs: the right clause has two halves, the comma is a splice
    "The two kings chose to divide the land into two parts, the elder ruled north and "
    "the younger ruled south.",
    # a predicate with no subject after "and" is not a third clause
    "He was tired, he went to bed and slept.",
]


@needs_spacy
@pytest.mark.parametrize("text", SPLICES)
def test_true_splices_still_counted(text):
    assert len(_found(text)) == 1


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round11_rules_not_read_outside_fs3(monkeypatch, measurement):
    """v1 and fs2 measure splices without any round-11 rule."""

    def boom(*_a, **_k):
        raise AssertionError("fs3-only rule read")

    for name in ("_series_closed_without_comma", "_noun_read_as_verb"):
        monkeypatch.setattr(prosodic, name, boom)
    with ff.measuring(measurement):
        for text in [*NOT_SPLICES, *SPLICES]:
            prosodic.extract_prosodic(TextDoc(text))
