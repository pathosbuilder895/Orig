"""FEATURE_SET=3 paragraph openings, round 4.

Decision 4 of 2026-12-08 (validation/habit_accuracy/labelling_brief.md): a
paragraph that opens with a rhetorical question, an exclamation, an address
(apostrophe) or a prayer does NOT open with its topic sentence (Braddock 1974).
Such a paragraph is still a prose paragraph, so it stays in the measure and
counts as "not topic first" (False), never as an opening sentence the evidence
page quotes. Round 4 also leaves out notes labelled by a letter ("[F]") and
reads a paragraph that opens with "For" of reason as not topic first. Every
paragraph below is worked by hand. The old measurements (FEATURE_SET unset, 1
or 2) must not move.
"""

from __future__ import annotations

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import tier2
from original.features.tier1 import TextDoc


@pytest.fixture
def fs3():
    with ff.measuring("fs3"):
        yield


NOT_TOPIC_FIRST = [
    # a rhetorical question
    "Who can recount all the praises of the saints of old? Their deeds fill many "
    "books. We read them still.",
    "And what did it profit me that a book of Aristotle fell into my hands at twenty? "
    "I read it alone and understood it.",
    # an exclamation (longer than a short "Most holy God!" line)
    "How great and how long is the patience that the Lord shows toward sinners in "
    "every age! He waits for them year after year. He calls them again.",
    # an opening interjection, here without a closing "!"
    "O memorable time, when the monks went up to Lindisfarne and taught the Saxon "
    "youth. That age built schools across the north.",
    "Oh, the depth of the riches both of the wisdom and knowledge of God, how great "
    "they are. No one has searched them out.",
    # an address set off by commas, in a sentence that speaks to the one addressed
    "Yet, Lord, to Thee thanks are due even for the years of my boyhood. Those "
    "years taught me much.",
    "And yet, thou hellish torrent, into thee are cast the sons of men with rich "
    "rewards. A great solemnity is made of it.",
    "Lord, what is man that Thou art mindful of him, or the son of man that Thou "
    "visitest him. Man has deserved nothing.",
    "Dear children, I leave you in an evil world that is full of snares and "
    "temptations. Keep close to God.",
    # an address with a plea (a command, no second-person word)
    "Permit me, Lord, to seek further into this matter. The question is still open.",
    # a lament
    "To these words I should have listened more attentively, but I, poor wretch, "
    "followed the rushing of my own tide. I forsook the law.",
    # "For" of reason, giving the ground of something said before
    "For so doth pride imitate greatness, though it is only a shadow of it. The proud "
    "man copies what he cannot be.",
    "For we know that the law is spiritual and holy in every part. The fault lies in us.",
]


@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize("block", NOT_TOPIC_FIRST)
def test_round4_openings_count_as_not_topic_first(block):
    doc = TextDoc(block)
    assert tier2.paragraph_topic_flags(doc) == [False]
    assert tier2.paragraph_topic_position(doc) == 0.0


@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "block",
    [
        # a preposition "For" before a noun phrase
        "For the Catholic pastor and theologian, the doctrine of justification cannot be "
        "separated from the sacraments. It shapes every part of parish life.",
        "For this reason the court declined to hear the case again. The ruling stood.",
        # a name between commas, but nobody is spoken to
        "In this letter, God, according to Luther, speaks to the church through the Word alone. "
        "The church heard it and was changed.",
        # a command with no one addressed (labelled a topic sentence in the key)
        "Look well unto thyself, and beware that thou judge not the doings of others. "
        "In judging others a man laboureth in vain.",
        # "Thou" as a subject, not an address set off by commas
        "And Thou knowest how far Thou hast already changed me from what I was. I was "
        "healed of the lust of vindicating myself.",
        # a word that begins with O is not an interjection
        "Oxford is the home of the movement and has been for many years. Its leaders write tracts.",
        "Divine grace is sovereign over every human will. It does not wait on the will.",
    ],
)
def test_round4_statements_are_read_as_before(block):
    doc = TextDoc(block)
    assert not tier2._not_a_statement_opening(doc.paragraphs[0][0], doc)
    flags = tier2.paragraph_topic_flags(doc)
    assert flags[0] is not None
    assert flags == [tier2._paragraph_fronted(doc.paragraphs[0])]


@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "block",
    [
        "[F] This solves the third of the difficulties. The rest follows from it.",
        "[K] The paradoxes in this chapter are taken from Plato. See the Gorgias.",
    ],
)
def test_round4_letter_notes_left_out(block):
    doc = TextDoc(block)
    assert tier2.paragraph_topic_flags(doc) == [None]
    assert tier2.paragraph_topic_position(doc) == 0.5


@pytest.mark.usefixtures("fs3")
def test_round4_short_exclamation_line_still_left_out():
    # round 1: a short exclamation is an address line, not a prose paragraph
    assert tier2.paragraph_topic_flags(TextDoc("Most holy God! Hear us.")) == [None]


@pytest.mark.usefixtures("fs3")
def test_round4_share_counts_the_question_paragraph():
    text = (
        "Divine grace is sovereign over every human will. It does not wait on the will.\n\n"
        "Who can recount all the praises of the saints of old? Their deeds fill many "
        "books. We read them still."
    )
    doc = TextDoc(text)
    flags = tier2.paragraph_topic_flags(doc)
    assert flags[1] is False
    counted = [f for f in flags if f is not None]
    assert len(counted) == 2
    assert tier2.paragraph_topic_position(doc) == sum(counted) / 2


@pytest.mark.usefixtures("fs3")
def test_round4_evidence_never_quotes_a_question_opening():
    text = (
        "Divine grace is sovereign. It does not wait on the will. It goes before it.\n\n"
        "Who can recount all the praises of the saints of old? Their deeds fill many "
        "books. We read them still."
    )
    reading = ev.read_paper(text, "paragraph_topic_position")
    quoted = [text[p.start : p.end] for p in (reading.places or ())] if reading else []
    assert not any("Who can recount" in q for q in quoted)
    assert any(q.startswith("Divine grace is sovereign") for q in quoted)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
@pytest.mark.parametrize("block", NOT_TOPIC_FIRST[:4] + ["[F] This solves the third. It is done."])
def test_old_measurements_do_not_move(measurement, block):
    with ff.measuring(measurement):
        doc = TextDoc(block)
        expected = sum(1 for p in doc.paragraphs if tier2._paragraph_fronted(p)) / len(
            doc.paragraphs
        )
        assert tier2.paragraph_topic_position(doc) == expected


@pytest.mark.usefixtures("fs3")
def test_round4_plea_read_without_a_parse(monkeypatch):
    """Without spaCy, a plea is read from a short list of plea verbs."""
    monkeypatch.setattr(tier2, "_sentence_span", lambda sentence, doc: None)
    assert tier2._opens_with_command("Permit me, Lord, to seek further.", None)
    assert not tier2._opens_with_command("In this letter, God, speaks.", None)
    assert not tier2._opens_with_command("1520, God, spoke.", None)
