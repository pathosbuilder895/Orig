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


@pytest.mark.parametrize("before", [PLAIN, ON_AN_ARTICLE])
@pytest.mark.parametrize(
    "sentence",
    [
        # denied, doubted or supposed
        'Nobody but Olsen claims "the roof is cool".',
        'I doubt that Olsen states "phones are great".',
        'It would be a lie if Olsen stated "phones are great".',
        'It is not true that Olsen states "phones are great".',
        # people of the writer's own life, introduced as such somewhere
        'One day my friend Jake lost his phone. "I can\'t live without it," says Jake.',
        'My best friend is Emma. "You will do fine," says Emma.',
        'My brother is called Marcus. Marcus stated "I will not go".',
        'Marcus, my brother, is loud. Marcus stated "I will not go".',
        '"You will do fine," says Jake. Jake is one of my friends.',
        'A girl in my class named Emma is loud. Emma stated "I will not go".',
        'I have a friend named Jake Moss. Jake Moss states "I need it".',
        # words written on a wall or spoken to somebody
        'Emma wrote "I love you" on the wall.',
        'Romeo states "I love her" to the friar.',
    ],
)
def test_denied_claims_and_the_writers_own_people_count_for_neither_habit(before, sentence):
    assert _both(before + sentence + AFTER) == ([], [])


@pytest.mark.parametrize(
    "sentence",
    [
        "When you see it, it says a lot about you.",
        "His face is sad. It says there is trouble.",
        "The sign on the door is old. It says that dogs are not allowed.",
        "I saw a sign on the door. It says that dogs are not allowed.",
        'My shirt is old. It says "be kind to bees".',
        "The author is right. My brother is wrong. He says that phones are fine.",
        "According to other authors in my class it would help.",
        "According to some authors in our school it would help.",
    ],
)
def test_it_and_he_mean_what_was_named_last(sentence):
    assert _both(ON_AN_ARTICLE + sentence + AFTER) == ([], [])


def test_he_is_the_nearer_person_though_the_author_spoke_before():
    text = "The author states that bees matter. My brother is wrong. He says that phones are fine."
    phrases, sentences = _both(ON_AN_ARTICLE + text + AFTER)
    assert len(phrases) == 1 and sentences == ["The author states that bees matter."]


@pytest.mark.parametrize(
    ("sentence", "phrase"),
    [
        ("The article is about a sign. It says that dogs are not allowed.", "It says"),
        ("In paragraph 5 the hive is empty. It says that bees left.", "It says"),
        ("The author is right about my brother. He says that phones are fine.", "He says"),
        ("According to other authors it would help.", "According to"),
        ('In "Bees Without Homes," the hive is empty and it says that bees left.', "it says"),
        ("The hive is empty. It says it in the text that bees left.", "It says"),
        ('"It looks like a hill if you squint", says Olsen.', "says Olsen"),
        ('My friend and I read it. Olsen states "the hives are empty".', "Olsen states"),
    ],
)
def test_the_text_and_its_author_still_count_beside_other_nouns(sentence, phrase):
    phrases, _ = _both(ON_AN_ARTICLE + sentence + AFTER)
    assert phrases == [phrase]


def test_wrote_alone_makes_a_lone_name_no_authority():
    text = PLAIN + 'Emma wrote "the roof is cool in June".' + AFTER
    assert _found(text, "appeal_to_authority_density") == []


@pytest.mark.parametrize(
    "text",
    [
        " ".join(
            f'Q{chr(97 + i % 26)}{chr(97 + i // 26)}x states "it is cool". ' for i in range(300)
        ),
        'My friend is Emma. "You will do fine," says Emma. ' * 150,
        "The article is long. The sign is old. It says that bees left. " * 150,
        '" ' * 3000 + 'Olsen states "it is cool".',
        "my friend " * 4000 + "Emma",
        "Olsen, " * 4000 + "is my friend",
    ],
    ids=["names", "friends", "signs", "marks", "kin", "commas"],
)
def test_the_whole_reading_stays_quick_on_hostile_text(text):
    start = time.perf_counter()
    _both(text)
    assert time.perf_counter() - start < 20


def test_a_thousand_sentences_on_it_do_not_exhaust_the_stack():
    text = 'It says "the roof is cool". ' * 1200
    assert _found(text, "source_integration_style") == []


@pytest.mark.parametrize("before", [PLAIN, ON_AN_ARTICLE])
def test_a_teacher_by_name_is_somebody_who_knows(before):
    told = "My teacher Mrs. Alvarez says that kids listen better after they run around."
    authority, source = _both(before + told + AFTER)
    assert authority and source


@pytest.mark.parametrize(
    "sentence",
    [
        'Martin Luther King said "I have a dream" to the crowd.',
        'President Lincoln said "we must end the war" to Congress.',
        'Lincoln said "we must end the war" to the nation.',
        'Dr. Olsen said "sleep helps the brain" in her notes.',
    ],
)
def test_words_said_to_the_public_are_cited(sentence):
    authority, source = _both(ON_AN_ARTICLE + sentence + AFTER)
    assert authority and source
