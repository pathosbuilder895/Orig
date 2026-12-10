"""FEATURE_SET=3 habit fixes from the habit audit of 2026-12-10 (helper a).

The audit (Andrew, 2026-12-10, a pilot paper read against three Mill samples)
read every marked example. Fixed here, under FEATURE_SET=3 only:

1. Dashes: a spaced hyphen between words ("questions - they") and "--" are
   dashes; a dash mark inside a number range ("1990-1995", "pp. 3-5" with an
   en dash) is not. The evidence page marks the same places.
2. Quotes and cites sources: with no citing sentence the habit is not
   measured (placeholder, registered in features/opportunity.py), never a
   count of "in other words" / "this means" under the same name.
3. Commands: the opening verb is read from the spaCy parse, not a fixed list.
4. That vs. which: measured only from five relative clauses.
5. Sentence-length variation is never compared (it repeats "Mix of short and
   long").
6. The linking-family floors count every linking use.

FEATURE_SET unset, 1 and 2 must not move.
"""

from __future__ import annotations

import numpy as np
import pytest

from original import evidence as ev
from original.constants import ALL_FEATURE_CODES
from original.features import feature_flags as ff
from original.features import lexicon_v2 as lx
from original.features import opportunity as op
from original.features import tier3, tier4, tier6
from original.features.preprocess import CitationData
from original.features.tier1 import TextDoc
from original.features.tier2 import _find_discourse_markers

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")

_IDX = {code: i for i, code in enumerate(ALL_FEATURE_CODES)}

# The audited paper's four spaced hyphens.
AUDIT_DASHES = (
    "We should keep asking questions - they keep a rule honest. "
    "Is the answer always no - because a ban is easy? "
    "The town moved - not because it was told, but because it saw. "
    "The burden belongs - on real harms, not on taste."
)


def _clean_marks(text: str) -> list[str]:
    doc = TextDoc(text)
    return [doc.clean[a:b] for a, b in tier4.dash_spans(doc)]


# ── 1. Dashes ────────────────────────────────────────────────────────────────


def test_fs3_spaced_hyphens_between_words_are_dashes():
    with ff.measuring("fs3"):
        assert _clean_marks(AUDIT_DASHES) == ["-", "-", "-", "-"]
        doc = TextDoc(AUDIT_DASHES)
        assert tier4.dash_rate(doc) == pytest.approx(4 / doc.word_count * 100)


@pytest.mark.parametrize(
    ("text", "marks"),
    [
        ("He came--late, and left -- early.", ["--", "--"]),
        ("He came---late.", ["---"]),
        ("A man\u2014sure of it\u2014came.", ["\u2014", "\u2014"]),
        ("Paris \u2013 the city \u2013 slept.", ["\u2013", "\u2013"]),
        # Number ranges are not dashes.
        ("It ran 1990\u20131995 (pp. 3\u20135).", []),
        ("It ran 10 - 12 days, 3--5 times, 1990 \u2013 1995.", []),
        # Rule lines and the blank for a left-out name are not dashes.
        ("Mr. ---- came. Then D\u2014\u2014 left. ----------", []),
        # A hyphen inside a word, or one not spaced on both sides, is spelling.
        ("A well-known man -- no, a self-made one -x.", ["--"]),
    ],
)
def test_fs3_dash_spans(text, marks):
    with ff.measuring("fs3"):
        assert _clean_marks(text) == marks


def test_fs3_dash_rate_empty_text():
    with ff.measuring("fs3"):
        assert tier4.dash_rate(TextDoc("")) == 0.0


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_dash_rate_unchanged_outside_fs3(measurement):
    text = AUDIT_DASHES + " It ran 1990\u20131995--and\u2014more."
    with ff.measuring(measurement):
        doc = TextDoc(text)
        old = (doc.raw.count("\u2014") + doc.raw.count("\u2013") + doc.raw.count("--")) / (
            doc.word_count
        )
        assert tier4.dash_rate(doc) == old * 100


def test_fs3_evidence_marks_the_counted_dashes():
    text = AUDIT_DASHES + " The years 1990\u20131995 were hard."
    with ff.measuring("fs3"):
        reading = ev.read_paper(text, "dash_rate")
        assert reading is not None and reading.places is not None
        assert [text[p.start : p.end] for p in reading.places] == ["-"] * 4
        assert "spaced hyphen" not in ev.LOCATABLE["dash_rate"].what  # plain words
        assert "a hyphen with a space on each side" in ev.LOCATABLE["dash_rate"].what
    with ff.measuring("v1"):
        reading = ev.read_paper(text, "dash_rate")
        assert [text[p.start : p.end] for p in reading.places] == ["\u2013"]
        assert ev.LOCATABLE["dash_rate"].what == "dash (\u2014, \u2013 or --)"


# ── 2. Quotes and cites sources ──────────────────────────────────────────────

NO_SOURCES = (
    "The rule is simple. In other words, a law must answer for itself before "
    "it binds anyone. This means the burden sits with the state. Therefore the "
    "town may keep its games until someone shows a real harm."
)


def test_fs3_no_citing_sentence_is_the_placeholder_not_summary_phrases():
    with ff.measuring("fs3"):
        doc = TextDoc(NO_SOURCES)
        assert tier3.source_integration_opportunities(doc) == 0
        assert tier3.source_integration_style(doc) == tier3.SOURCE_INTEGRATION_PLACEHOLDER_V3
        counts = op.opportunity_counts(NO_SOURCES)
        assert counts["source_integration_style"] == 0
        assert "source_integration_style" in op.below_floor(counts)
        assert op.unmeasured_mask(NO_SOURCES)[_IDX["source_integration_style"]]


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_summary_phrase_score_unchanged_outside_fs3(measurement):
    with ff.measuring(measurement):
        doc = TextDoc(NO_SOURCES)
        # Three summary phrases over four sentences, times 3, capped at 1.
        assert tier3.source_integration_style(doc) == 1.0
        assert "source_integration_style" not in op.OPPORTUNITY_FEATURES


@needs_spacy
def test_fs3_a_citing_sentence_is_counted():
    text = (
        'Nietzsche builds this image when he states "people sacrificed the strongest '
        'instincts they had." Here he equates morality with sacrifice.'
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        n = tier3.source_integration_opportunities(doc)
        assert n >= 1
        assert op.opportunity_counts(text)["source_integration_style"] == n
        assert "source_integration_style" not in op.below_floor(op.opportunity_counts(text))


# ── 3. Commands ──────────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "sentence",
    [
        # The audit's misses and its one hit.
        "Start from liberty, and make the rule prove itself.",
        "Start from control, and liberty will have to beg.",
        "Take a simple case.",
        # The brief's cases.
        "Look at the town.",
        "Do not ban the game.",
        "Don't ban the game.",
        "Don’t ban the game.",
        "Never ban the game.",
        "Please read the notes.",
        # Capitalised first word the tagger reads as a noun, read again.
        "Follow law, and forms of law, as far as convenient.",
        # Set all in capitals.
        "LET US DEAL WITH CAUSES.",
        "READ THE BOOK.",  # read as a past tense in capitals, a command in lower case
        "Let us build; if we want them not, we can sell.",
    ],
)
def test_fs3_commands_counted(sentence):
    with ff.measuring("fs3"):
        assert tier3._is_imperative(sentence)


@needs_spacy
@pytest.mark.parametrize(
    "sentence",
    [
        "Read more books is what he said.",  # a clause subject, not a command
        "Love is patient.",  # a noun subject
        "Be it so.",  # the verb has a subject
        "Swinburne himself might not relish the comparison.",  # a name and its verb
        "Baudelaire, like Flaubert, grasped the torch.",  # a name, not read in lower case
        "Read the book?",  # a question
        "Read the book",  # no closing mark: a heading or list line
        "1. Read the book.",  # a list line
        "“Read the book.”",  # opens with a quotation mark
        "Let me see you try it.”",  # the close of a character's speech
        "Let me begin by naming some processes.",
        "Let Britain wave her pretensions, and we should be at peace.",
        "Let the noble teachers but dissent, it is no matter.",
        "See Jowett, vol. iii., p. 448.",
        "Cf. Miss Collet in Labour and Life of the People, vol. i.",
        "NOTE.--Complaint is made that this has been practiced.",
        "Please.",
        "The town kept its games.",
        "THE TOWN KEPT ITS GAMES.",
    ],
)
def test_fs3_not_commands(sentence):
    with ff.measuring("fs3"):
        assert not tier3._is_imperative(sentence)


def test_fs3_commands_need_spacy(monkeypatch):
    """Without spaCy no sentence is read as a command (prefer not counting)."""
    from original.features import tier5

    tier3._opening_verb.cache_clear()
    monkeypatch.setattr(tier5, "_get_nlp", lambda: "unavailable")
    try:
        with ff.measuring("fs3"):
            assert tier3._opening_verb("Take a simple case.") == (False, "")
            assert not tier3._is_imperative("Take a simple case.")
    finally:
        tier3._opening_verb.cache_clear()


@needs_spacy
def test_fs3_imperative_density_counts_the_audit_commands():
    text = (
        "Start from liberty, and make the rule prove itself. Take a simple case. "
        "The town has a game. Start from control, and liberty will have to beg."
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier3.imperative_density(doc) == pytest.approx(3 / doc.word_count * 100)
        reading = ev.read_paper(text, "imperative_density")
        assert reading is not None and len(reading.places) == 3


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_command_list_unchanged_outside_fs3(measurement):
    with ff.measuring(measurement):
        assert tier3._is_imperative("Take a simple case.")
        assert not tier3._is_imperative("Start from liberty, and make the rule prove itself.")
        assert not tier3._is_imperative("Look at the town.")


# ── 4. That vs. which ────────────────────────────────────────────────────────

FOUR_RELATIVES = (
    "It is a drug that harms. It is a law that binds. "
    "It is a town that plays. It is a game which pleases."
)
FIVE_RELATIVES = FOUR_RELATIVES + " It is a rule that stands."


@needs_spacy
def test_fs3_that_which_needs_five_relative_clauses():
    with ff.measuring("fs3"):
        doc = TextDoc(FOUR_RELATIVES)
        assert sum(tier6._that_which_counts(doc)) == 4
        assert tier6.that_which_ratio(doc) == 0.5
        assert op.OPPORTUNITY_FEATURES["that_which_ratio"].floor == 5
        assert "that_which_ratio" in op.below_floor(op.opportunity_counts(FOUR_RELATIVES))
        reading = ev.read_paper(FOUR_RELATIVES, "that_which_ratio")
        assert reading.value == 0.5 and reading.places is not None

        doc = TextDoc(FIVE_RELATIVES)
        assert tier6._that_which_counts(doc) == (4, 1)
        assert tier6.that_which_ratio(doc) == pytest.approx(0.8)
        assert "that_which_ratio" not in op.below_floor(op.opportunity_counts(FIVE_RELATIVES))
        assert ev.read_paper(FIVE_RELATIVES, "that_which_ratio").value == pytest.approx(0.8)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_that_which_floor_unchanged_outside_fs3(measurement):
    with ff.measuring(measurement):
        assert op.OPPORTUNITY_FEATURES["that_which_ratio"].floor == 1
        doc = TextDoc("It is a drug that harms.")
        that, which = tier6._that_which_counts(doc)
        assert that + which >= 1
        assert tier6.that_which_ratio(doc) == that / (that + which)
        assert ev._that_share(that, doc) == that / (that + which)


# ── 5. Sentence-length variation set aside ───────────────────────────────────


def test_fs3_sentence_length_variance_is_never_compared():
    text = "A short one. " + "This sentence is quite a lot longer than the first one was. " * 5
    with ff.measuring("fs3"):
        counts = op.opportunity_counts(text)
        assert "sentence_length_variance" in op.below_floor(counts)
        assert op.mask_from_counts(counts)[_IDX["sentence_length_variance"]]
        assert "sentence_length_variance" not in op.OPPORTUNITY_FEATURES
    assert "sentence_length_variance" in ALL_FEATURE_CODES


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_sentence_length_variance_compared_outside_fs3(measurement):
    text = "A short one. " + "This sentence is quite a lot longer than the first one was. " * 5
    with ff.measuring(measurement):
        counts = op.opportunity_counts(text)
        assert "sentence_length_variance" not in op.below_floor(counts)
        assert not op.mask_from_counts(counts)[_IDX["sentence_length_variance"]]


# ── 6. Linking-family floors count every use ─────────────────────────────────

REPEATED_LINKS = (
    "However, the town kept its games. However, the council objected. "
    "However, nobody was hurt, and therefore the games went on."
)


@needs_spacy
def test_fs3_family_floor_counts_every_linking_use():
    with ff.measuring("fs3"):
        doc = TextDoc(REPEATED_LINKS)
        n = op._marker_count(doc, CitationData())
        assert n == len(lx.marker_uses_v3(doc.clean))
        assert sum(1 for mk, _, _ in lx.marker_uses_v3(doc.clean) if mk == "however") == 3
        assert op.opportunity_counts(REPEATED_LINKS)["additive_ratio"] == n


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_family_floor_unchanged_outside_fs3(measurement):
    with ff.measuring(measurement):
        doc = TextDoc(REPEATED_LINKS)
        assert op._marker_count(doc, CitationData()) == len(_find_discourse_markers(doc.clean))


# ── v1 and fs2: the whole mask is unchanged ──────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_registry_and_mask_outside_fs3_are_the_base_set(measurement):
    text = NO_SOURCES + " " + AUDIT_DASHES
    with ff.measuring(measurement):
        assert set(op.OPPORTUNITY_FEATURES) == set(op._BASE_FEATURES)
        counts = op.opportunity_counts(text)
        mask = op.mask_from_counts(counts)
        want = np.zeros_like(mask)
        for code, spec in op._BASE_FEATURES.items():
            want[_IDX[code]] = counts[code] < max(1, spec.floor)
        assert (mask == want).all()
        assert op.below_floor(counts) == {c for c in op._BASE_FEATURES if want[_IDX[c]]}
