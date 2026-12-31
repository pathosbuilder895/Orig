"""Comma splices as school students write them, under FEATURE_SET=3
(``features/splices_v3.py``). Every sentence here is invented."""

from __future__ import annotations

import time

import pytest

from original import evidence
from original.features import feature_flags as ff
from original.features import prosodic
from original.features.tier1 import TextDoc


@pytest.fixture(autouse=True)
def _fs3():
    with ff.measuring("fs3"):
        yield


def spliced(text: str) -> bool:
    return bool(prosodic.comma_splice_spans(TextDoc(text)))


@pytest.mark.parametrize(
    "text",
    [
        # the second statement points back to the first
        "Sometimes people get stuck in the snow and that could be bad, that is why we need plows.",
        "The buses were late and cold, that's when everybody started to walk.",
        # a linking word or phrase opens the second statement
        "A dog needs a lot of care, for example you have to walk them every day.",
        "Most people think it is a game and not a sport, well it is a sport.",
        "The town has no pool, therefor people would drive to the lake.",
        # subjects that are no plain noun phrase
        "The lunch line is always too long, some of the students never get to eat.",
        "This is our town, everyone wants to live here.",
        "The rules will not be as strict, homework is supposed to be fun.",
        "Not every student gets a ride, not every student has a bike.",
        # the second statement brings its own condition
        "This would help the town, if parks are free it would give families a place to go.",
        "The plan is a good one, if we wait a year, it will cost more.",
        "They made a huge mistake on the test, what they need is more time.",
        # an opening clause that is already answered
        "If the teacher is sick, the class goes to the gym, the coach makes everyone run.",
        # longer or looser first statements
        "Having a phone in class does not mean that everyone has to use it, it is just there.",
        "Phones can be a problem in and out of school, they keep students from their work.",
        "We don't know who the judges are, it depends on the school.",
        "That is more than half of the class, we should change the date.",
        "The new rules are fair, some reasons are safety, cost and time.",
        "The boys don't fight with each other, they share everything, and are very kind.",
        "These bikes are a bad idea, these bikes are going to make kids and parents think the road "
        "is safe, but it is not, and the cars may not stop.",
        # what "that means" brings is a statement of its own
        "He never came, that means he is sick.",
        "The bus was late again, that means that without a car we have to walk.",
        # a capital typed inside the sentence, after the splice
        "They really like the car, it is a quick way to get home when They are late.",
        # a single -ing word as the subject
        "Driving is fun, however it can be dangerous.",
        "However the bus was late, we got to school on time.",
    ],
)
def test_splices_students_write(text):
    assert spliced(text)


@pytest.mark.parametrize(
    "text",
    [
        "This bridge was not possible in the past, so many people took the boat.",
        "It was the best day of the summer, when the boats were back from the lake you visited.",
        "People are happy with how things look, when it is just a trick.",
        "You will like the club, if you like the games you can play at home.",
        "If someone was sad, but they told nobody, this club could help them.",
        "Though, a phone could work well, it is very expensive.",
        "Altough the captain had a broken arm, he was able to finish the race.",
        "The old mill is a thing of the past, a ruin that almost no one visits.",
        "The teacher argued, and the parents always held, that real change cannot be forced.",
        "My friend had the car, that is red and very fast.",
        "He told me a long story about the farm, that my uncle sold last year.",
        "I like the park, the lake is clean, and the trails are short.",
        "The bus was late, the driver was tired, and the road was icy.",
        "The mistake can be found, I do not doubt it, by those who look for it.",
        "You see many places when you travel (besides helping people, I had fun in Greece).",
        "Because the bus was late, we walked to school.",
        "When the bell rings, the students go outside.",
        "In the end, the team was happy with the score.",
        'The coach smiled, "we are going to win," he said.',
        "The food was cold, he said to me.",
        "We visited many places, some of which were very old.",
        "No matter where you are in the town, you can hear the train.",
        "Phones are bad for sleep, studies show.",
        "They cook for the town, they clean the park, and help the sick.",
        "She came into the room, fear written on her face.",
        "On the last day we have in June, we go to the lake.",
        "However many students study hard, they still fail the test.",
        "However many people come to the party, we will have enough food.",
        "However hard you try, you can lose.",
        "However much it costs, we need it.",
        "There is a word in Spanish, that means friend in English.",
        "We should always do, what he thinks is right.",
        "We must do, what the teacher says is best.",
        "Driving is fun, however hard it is to learn.",
        # a clause that opened before the capital is still waiting after it
        "We are happy when We go to the lake, it is far.",
    ],
)
def test_commas_that_splice_nothing(text):
    assert not spliced(text)


def test_a_string_of_splices_counts_its_sentence_once():
    text = (
        "The lunch line is long, that is a problem, some of the students never eat, "
        "everyone is hungry by noon. We should fix it."
    )
    doc = TextDoc(text)
    spans = prosodic.comma_splice_spans(doc)
    assert [doc.clean[a:b] for a, b in spans] == [text[: text.index(" We should")]]


def test_the_evidence_page_quotes_the_sentence_that_was_counted():
    good = "The lunch line is always too long, some of the students never get to eat."
    text = f"Our school is big. {good} The cooks try hard."
    places = evidence.read_paper(text, "comma_splice_rate").places
    assert [text[p.start : p.end] for p in places] == [good]


@pytest.mark.parametrize(
    "piece",
    ["that is, ", "if you go, ", "well, first, ", "for example, ", "what, ", "(, ", ", and "],
)
def test_broken_text_is_read_fast_and_never_crashes(piece):
    started = time.perf_counter()
    spliced("We like it, " + piece * 90)
    assert time.perf_counter() - started < 10


def test_other_measurements_are_unchanged():
    text = "The lunch line is always too long, some of the students never get to eat."
    with ff.measuring("v1"):
        assert prosodic._comma_splice_rate(TextDoc(text)) == 0.0


def test_a_linking_phrase_at_the_end_of_a_piece_does_not_stop_the_reading():
    """A missing full stop leaves "at least" as the last words before a capital.
    The reading used to look past the end and fail with an IndexError."""
    text = "This might indicate that the school is very well run, at least That is what I think."
    assert not spliced(text)
