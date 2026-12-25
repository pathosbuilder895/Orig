"""Loosely named sources in school essays under FEATURE_SET=3: a surname with
its quotation, "it says" after a misspelt paragraph, "some authors". Every
sentence here is invented."""

import time

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import text_sources_v3 as ts
from original.features.tier5 import is_spacy_available

pytestmark = pytest.mark.skipif(not is_spacy_available(), reason="needs en_core_web_sm")

PLAIN = "Gardens on roofs keep a city cool in summer. Many towns now pay for them. "
ON_AN_ARTICLE = "Bees are in trouble and we all need them. The article was easy to read. "
AFTER = " That is why my town should plant more flowers."


def _found(text: str, habit: str) -> list[str]:
    with ff.measuring("fs3"):
        reading = ev.read_paper(text, habit)
        assert reading is not None and reading.places is not None
        return [text[p.start : p.end] for p in reading.places]


def _both(text: str) -> tuple[list[str], list[str]]:
    return _found(text, "appeal_to_authority_density"), _found(text, "source_integration_style")


@pytest.mark.parametrize(
    ("before", "sentence", "phrase"),
    [
        (PLAIN, 'Olsen states "The roof was ten degrees cooler by June".', "Olsen states"),
        (PLAIN, 'Olsen states"Green roofs" are the new thing in the north.', "Olsen states"),
        (PLAIN, 'Marta Olsen also says, "the roof was cooler".', "says"),
        (
            PLAIN,
            'Olsen states in paragraph 9, that "over half of the roofs are dry".',
            "Olsen states",
        ),
        (PLAIN, '"It reminds me most of a small meadow in the hills," says Olsen.', "says Olsen"),
        (
            ON_AN_ARTICLE,
            'I looked at paragragh ten again. It says "the hives are empty by May".',
            "It says",
        ),
        (ON_AN_ARTICLE, "In soure two there is more. It says that hives cost little.", "It says"),
        (ON_AN_ARTICLE, "I did some reading and it said that hives cost little.", "it said"),
        (ON_AN_ARTICLE, "The passage is short. It says there are few hives left.", "It says"),
        (
            ON_AN_ARTICLE,
            'The author gives many facts about hives. He says "the hives are empty by May".',
            "He says",
        ),
        (PLAIN, "According to some authors it would save a lot of water.", "According to"),
    ],
)
def test_a_loosely_named_source_is_found_by_both_habits(before, sentence, phrase):
    phrases, sentences = _both(before + sentence + AFTER)
    assert phrases == [phrase]
    assert len(sentences) == 1


def test_a_long_quotation_after_the_name_is_seen_though_it_leaves_the_prose():
    long = " ".join(["the roof stays green and cool all through the dry season"] * 5)
    phrases, sentences = _both(PLAIN + f'Olsen states "{long}."' + AFTER)
    assert phrases == ["Olsen states"] and len(sentences) == 1


@pytest.mark.parametrize(
    "sentence",
    [
        # friends and family
        'My mom says "clean your room before you go".',
        'Mom says "clean your room before you go".',
        'My friend Jake said "that roof is way too high".',
        # nobody by name, denied, or the student's own words
        'Everyone says "that roof is way too high".',
        "No studies show that a roof can do this.",
        "Olsen never states that a roof can do this.",
        "Some people say it would save a lot of water.",
        "My phone buzzed and it said that the bus was late.",
        "According to some people it would save a lot of water.",
    ],
)
def test_people_in_the_students_life_and_denied_claims_are_no_source(sentence):
    assert _both(PLAIN + sentence + AFTER) == ([], [])


def test_a_friend_by_first_name_is_no_authority():
    text = PLAIN + 'Jake said "that roof is way too high".' + AFTER
    assert _found(text, "appeal_to_authority_density") == []


def test_a_place_before_the_verb_is_not_the_speaker():
    text = PLAIN + 'Some people in Bogota state "it is a good way to rest".' + AFTER
    assert _found(text, "appeal_to_authority_density") == []


def test_a_name_inside_someone_elses_words_leans_on_nothing():
    text = PLAIN + 'My sister yelled "Olsen states that roofs are cool" at me.' + AFTER
    assert _found(text, "appeal_to_authority_density") == []


def test_a_character_of_a_story_is_no_source():
    text = (
        "Nell and Tom walked to the barn. Tom opened the door and Nell held the lamp. "
        'Tom said "there is nobody here". Nell ran back to the house.'
    )
    assert _both(text) == ([], [])


def test_a_title_set_in_marks_before_its_noun_is_no_quotation():
    text = ON_AN_ARTICLE + 'I liked the "why are the bees all leaving us" article best.' + AFTER
    assert _found(text, "source_integration_style") == []


def test_marks_that_pair_the_wrong_way_round_hide_nothing():
    text = '" paragraph ten says so.  "Under'
    assert ts._between_quotations(text, 0, text.index('"U') + 1)
    text = '" It was cold, " says'
    assert not ts._between_quotations(text, 0, text.index(" says"))


@pytest.mark.parametrize("measurement", ["v1", "fs2", "matter"])
def test_other_measurements_never_reach_these_rules(monkeypatch, measurement):
    def boom(*a, **k):
        raise AssertionError("reached")

    monkeypatch.setattr(ts, "_named_beside_a_quotation", boom)
    monkeypatch.setattr(ts, "_carried_on", boom)
    with ff.measuring(measurement):
        ev.read_paper(PLAIN + 'Olsen states "the roof is cool".', "appeal_to_authority_density")


def test_hostile_text_stays_quick():
    def names(n):
        letters = "abcdefghij"
        return [
            "Q" + "".join(letters[int(d)] for d in str(i)) + "x" for i in range(10**4, 10**4 + n)
        ]

    for text in (
        "Olsen " * 20000,
        '" ' * 20000,
        "it also " * 20000,
        " ".join(f"{n} {n} once" for n in names(8000)),
        'x" ' + "\n" * 40000 + "says Olsen",
    ):
        start = time.perf_counter()
        for rx in (ts._NAME_THEN_QUOTE, ts._QUOTE_THEN_NAME, ts._NAME_THEN_VERB, ts._SURNAME):
            list(rx.finditer(text))
        ts._mentions(text)
        assert time.perf_counter() - start < 3


def test_a_thousand_sentences_on_it_do_not_exhaust_the_stack():
    text = 'It says "the roof is cool". ' * 1200
    assert _found(text, "source_integration_style") == []
