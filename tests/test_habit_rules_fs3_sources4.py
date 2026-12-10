"""FEATURE_SET=3, fourth round of source rules: source_integration_style keeps
its strict meaning (owner decision 2026-12-08, labelling_brief.md decision 5).

A place counts only where the writer brings in a named or quoted source and
then comments on it in their own words. Research basis: Swales (1990, ch. 7)
and Petric (2007) on what integrating a source means (the writer does
something with it after citing it); Hyland (1999) on reporting verbs whose
subject is the cited author ("he says", "he gives", "he proceeds": the source
is still talking); Hyland (2005) and Halliday & Hasan (1976) on the signs of
the writer's own voice (I, we, our; this, such; surely, mistaken; "his
observations"). v1 and fs2 never reach the new rules.
"""

from __future__ import annotations

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import sources_v3, tier3
from original.features.tier1 import TextDoc


def _places(text: str) -> list[tuple[int, int]]:
    with ff.measuring("fs3"):
        return tier3.source_integration_places_v3(TextDoc(text))


def _citing(text: str) -> list[int]:
    with ff.measuring("fs3"):
        return tier3._citing_sentences_v3(TextDoc(text))


# ── counted: a source, then the writer's own comment ────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        # after the quotation, a semicolon and the writer applying it ("our")
        'Christ says, "And I, if I be lifted up, will draw all men unto Me"; and our '
        "business is just to lift up Christ.",
        # after the quotation, the writer judging it
        'Thus when Mr. Wells says, "All chairs are quite different," he utters not merely '
        "a misstatement, but a contradiction in terms.",
        # no quotation: a named source, then the writer explaining after a semicolon
        "Notice that Marcus Aurelius insists, as such moralists always do, upon small things "
        "done or undone; it is because he has not hate or love enough to make a moral "
        "revolution.",
    ],
)
def test_comment_in_the_citing_sentence_is_a_place(text):
    assert _places(text) == [(0, 0)]


@pytest.mark.parametrize(
    "text",
    [
        # first person
        'Byron says of Jack Bunting, "He knew not what to say, and so he swore." I may say '
        "it of our preposterous use of books, for we know not what to do, and so we read.",
        # "this" pointing back
        'The word religion, Professor Leuba says, "is getting more and more to signify the '
        'sense of sin and its release." Undoubtedly this conception covers an immense number '
        "of cases.",
        # the cited words named as such
        'Michaux says that "the species of large trees are much more numerous in North '
        'America than in Europe." Later botanists more than confirm his observations.',
    ],
)
def test_comment_in_the_next_sentence_is_a_place_covering_both(text):
    assert _places(text) == [(0, 1)]


def test_a_quotation_running_over_sentences_is_one_source():
    text = (
        '"The personal will," says Dr. Starbuck, "must be given up. In many cases relief '
        'refuses to come until the person ceases to resist." This shows how deep the '
        "surrender in conversion really goes."
    )
    assert _citing(text) == [0]
    assert _places(text) == [(0, 2)]


# ── not counted: the source still talking, or no comment ────────────────────


@pytest.mark.parametrize(
    "text",
    [
        # reporting more of what the source says, in the same sentence
        '"The word religion," he says, "is getting more and more to signify the sense of '
        'sin"; and he gives a large number of examples, in which the sin ranges from '
        "drunkenness to pride.",
        'Any "habitual and regulated admiration," says Professor Seeley, "is worthy to be '
        'called a religion"; and accordingly he thinks that our Music and our Science form '
        "the genuine religions of our time.",
        # carrying on the source's "that" clause
        "Bunyan says that it is hard to get down into the valley of humiliation; but that it "
        "is very fruitful and beautiful when once we get there.",
        # the next sentence reports more of the source
        'Paley says that "the will of God is that the established government be obeyed." He '
        "then proceeds to say that every man shall judge of this for himself and for his own "
        "household.",
        # the next sentence is a quotation
        'Peter says, "Above all things have fervent love among yourselves." "God is love," '
        "says the beloved disciple in his letter to the churches.",
        # the next sentence is the writer's own but says nothing about the source
        '"If our understanding comprehends," says Saint Teresa, "it is in a mode which '
        'remains unknown to it." In the condition called raptus by theologians, breathing '
        "and circulation are greatly depressed.",
        # the next sentence only leads in to another quotation
        '"What I would, that do I not; but what I hate, that do I," as Saint Paul says of '
        "the divided self. Let me quote from some typical cases of discordant personality "
        "and their melancholy.",
    ],
)
def test_citing_sentence_without_a_writer_comment_is_not_a_place(text):
    assert _citing(text) == [0]
    assert _places(text) == []


def test_a_quotation_still_open_hides_the_next_sentence():
    text = (
        '"The personal will," says Dr. Starbuck, "must be given up. I think this is so for '
        "every one of us."
    )
    # the second sentence sits inside the unclosed quotation: the source's words
    assert _citing(text) == [0]
    assert _places(text) == []


@pytest.mark.parametrize(
    "text",
    [
        # a name dropped in passing, with no quotation
        "We went home after the meeting. Don't reason about it, as Dante says, but give a "
        "glance and pass beyond this whole matter!",
        # the source's words as a whole, not one claim brought in
        "All that Shakspeare says of the king, yonder slip of a boy that reads in the corner "
        "feels to be true of himself.",
        # a dialogue: the listener reminded of what they said
        "Thou didst maintain, also, that God rules the universe by the governance of "
        "goodness, and that evil has no existence in nature. And all this I hold to be "
        "wholly true.",
        # vague unnamed critics
        "Critics of the Reformed account argue that it makes prayer too cognitive. I think "
        "this criticism misses the point of the doctrine entirely.",
    ],
)
def test_no_named_or_quoted_source_is_not_a_citing_sentence(text):
    assert _citing(text) == []
    assert _places(text) == []


# ── the value and the quoted places ─────────────────────────────────────────


def test_value_is_the_share_of_sentences_that_quote_or_cite():
    """Owner decision 2026-12-10: "quotes and cites sources" is the share of
    sentences that quote or name a source, whatever follows them."""
    text = (
        'Christ says, "And I, if I be lifted up, will draw all men unto Me"; and our '
        "business is just to lift up Christ. "
        "Bunyan says that it is hard to get down into the valley of humiliation; but that it "
        "is very fruitful and beautiful when once we get there. "
        "We walked home slowly after the long sermon was over."
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        citing, commented = tier3._source_integration_parts(doc)
        assert (citing, commented) == ([0, 1], [0])
        assert tier3.source_integration_style(doc) == pytest.approx(2 / 3)
        reading = ev.read_paper(text, "source_integration_style")
        assert [text[p.start : p.end].split()[0] for p in reading.places] == ["Christ", "Bunyan"]


def test_evidence_count_matches_the_citing_sentences():
    text = (
        'Byron says of Jack Bunting, "He knew not what to say, and so he swore." I may say '
        "it of our preposterous use of books, for we know not what to do, and so we read. "
        'Paley says that "the will of God is that the established government be obeyed." He '
        "then proceeds to say that every man shall judge of this for himself and for his own "
        "household."
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        citing, _ = tier3._source_integration_parts(doc)
        reading = ev.read_paper(text, "source_integration_style")
        assert len(citing) == len(reading.places) == 2


def test_no_source_reads_zero_with_no_places():
    text = "We walked home slowly. The rain had stopped by then. Nobody said a word to us."
    with ff.measuring("fs3"):
        assert tier3.source_integration_style(TextDoc(text)) == 0.0
        assert not ev.read_paper(text, "source_integration_style").places


# ── quotation_spans ──────────────────────────────────────────────────────────


def test_quotation_spans_closed_open_and_apostrophes():
    text = 'He said "one two" and “three”; Crusoe\'s ship'
    spans, still_open = sources_v3.quotation_spans(text)
    assert [text[a:b] for a, b in spans] == ['"one two"', "“three”"]
    assert not still_open
    spans, still_open = sources_v3.quotation_spans('Lotze says, "To be is to')
    assert still_open and spans == [(12, 24)]
    spans, _ = sources_v3.quotation_spans("He called it 'the way of holiness' then.")
    assert spans == [(13, 34)]


# ── v1 and fs2 never reach the new rules ────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_never_reach_the_new_rules(monkeypatch, measurement):
    def boom(*a, **k):
        raise AssertionError("fs3 source integration rule reached outside FEATURE_SET=3")

    monkeypatch.setattr(sources_v3, "quotation_spans", boom)
    monkeypatch.setattr(tier3, "source_integration_places_v3", boom)
    monkeypatch.setattr(tier3, "_citing_sentences_v3", boom)
    text = (
        'Christ says, "And I, if I be lifted up, will draw all men unto Me"; and our '
        "business is just to lift up Christ. The writer then explains carefully what this "
        "sentence really means for faith."
    )
    with ff.measuring(measurement):
        doc = TextDoc(text)
        tier3._source_integration_parts(doc)
        tier3.source_integration_style(doc)


@pytest.mark.parametrize(
    "text",
    [
        # the verb first: "Adds the apostle"
        'Paul says, "The law is holy, and the commandment holy, and just, and good." Adds '
        "the apostle, that every one of us shall give account of himself to God.",
        # the source named again as subject
        'Paley says that "the will of God is that the established government be obeyed." '
        "Paley then gives a long list of such cases from English history.",
        # the source noun as subject
        'The Catechism defines prayer as "the raising of one\'s mind and heart to God." The '
        "Catechism then adds that this raising is itself a gift of grace.",
    ],
)
def test_next_sentence_with_the_source_as_subject_is_not_a_comment(text):
    assert _citing(text) == [0]
    assert _places(text) == []


def test_a_quotation_that_never_closes_stops_running_on():
    inside = " ".join(f"Sentence number {n} of the long quotation goes on." for n in range(12))
    text = f'Lotze says, "To be is to be in relations. {inside} I think this is quite right.'
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier3._citing_sentences_v3(doc) == [0]
        assert tier3.source_integration_places_v3(doc) == []


def test_story_with_dialogue_quotes_no_source():
    """A story told with dialogue: its quoted speakers are characters, so
    "quotes and cites sources" finds no place there (items_fs3_quotes)."""
    from tests.test_habit_rules_fs3_round9 import STORY_DIALOGUE, STORY_SAYS

    for text in (STORY_DIALOGUE, STORY_SAYS):
        with ff.measuring("fs3"):
            doc = TextDoc(text)
            assert sources_v3.reads_as_a_story(doc)
            assert tier3.source_integration_style(doc) == 0.0
            assert not ev.read_paper(text, "source_integration_style").places
