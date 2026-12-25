"""School essays on an article or a story, under FEATURE_SET=3: "the author
claims", "in paragraph 5 it says", "(Source 1)" (features/text_sources_v3.py).
Every sentence here is invented."""

import time

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import opportunity, tier3, tier4
from original.features import text_sources_v3 as ts
from original.features.tier1 import TextDoc
from original.features.tier5 import is_spacy_available

needs_spacy = pytest.mark.skipif(not is_spacy_available(), reason="needs en_core_web_sm")

ON_AN_ARTICLE = "Bees are in trouble and we all need them. The article was easy to read. "
AFTER = " That is why my town should plant more flowers."


def _found(text: str, habit: str) -> list[str]:
    with ff.measuring("fs3"):
        reading = ev.read_paper(text, habit)
        assert reading is not None and reading.places is not None
        return [text[p.start : p.end] for p in reading.places]


def _sentences(text: str) -> list[str]:
    return _found(text, "source_integration_style")


def _phrases(text: str) -> list[str]:
    return _found(text, "appeal_to_authority_density")


@needs_spacy
@pytest.mark.parametrize(
    ("sentence", "phrase"),
    [
        ("The author claims that bees do most of the work.", "The author claims"),
        ("the auther states that bees do most of the work.", "the auther states"),
        ("In paragraph 5 it says that hives are dying.", "In paragraph 5 it says"),
        ("In the pasage it said that hives are dying.", "In the pasage it said"),
        ("The text also explains how a hive is built.", "The text also explains"),
        ("Source 2 states that hives cost very little.", "Source 2 states"),
        ("The author of this article says bees are tired.", "says"),
        ('In the article "The Last Hive" the author talks about cold winters.', "talks"),
        ("The author goes on to say that winters are hard.", "goes on to say"),
        ("Hives are dying fast according to the article.", "according to"),
        ("Acording to source 3, hives are dying fast.", "Acording to"),
        ("As stated in paragraph 4, hives need shade.", "stated in paragraph 4"),
        ("It says in the article that hives need shade.", "It says in the article"),
        ("The author backs up this idea by stating that hives need shade.", "stating"),
        ("NASA said it is only a cloud of dust.", "NASA said"),
        ('"We never saw so many bees" said Marta Olsen.', "said Marta Olsen"),
    ],
)
def test_naming_the_text_as_saying_something_is_found(sentence, phrase):
    text = ON_AN_ARTICLE + sentence + AFTER
    assert any(sentence[:25] in place for place in _sentences(text))
    assert any(phrase in place or place in phrase for place in _phrases(text))


@needs_spacy
@pytest.mark.parametrize(
    "sentence",
    [
        "The author uses many details and strong words.",
        "The author should explain why hives die.",
        "If the article says that hives die, we must act.",
        "My second paragraph says why I like honey.",
        "This essay explains why bees matter.",
        "Hives die for reasons stated in the previous paragraph.",
        "Some people say that bees are pests.",
        'I like the word "buzz" a lot.',
        "The passengers said that the bus was late.",
    ],
)
def test_the_text_only_mentioned_or_the_students_own_is_not(sentence):
    text = ON_AN_ARTICLE + sentence + AFTER
    assert _sentences(text) == []
    assert _phrases(text) == []


@needs_spacy
@pytest.mark.parametrize(
    "sentence", ["Scientists say that bees are tired.", "Studies show that bees sleep."]
)
def test_nobody_in_particular_is_an_appeal_but_no_source(sentence):
    text = ON_AN_ARTICLE + sentence + AFTER
    assert _sentences(text) == []
    assert len(_phrases(text)) == 1


@needs_spacy
@pytest.mark.parametrize(
    "bracket",
    ["(Source 1)", "(source 1)", "(Sourse 1)", "(paragraph 3)", "(Olsen, paragraph 3)", "(Par. 3)"],
)
def test_a_numbered_source_in_brackets_marks_the_sentence_before_it(bracket):
    text = (
        ON_AN_ARTICLE + f"Hives need shade and water in summer. {bracket} In other words they get "
        "hot." + AFTER
    )
    assert [s[:18] for s in _sentences(text)] == ["Hives need shade a"]
    assert _phrases(text) == []


@needs_spacy
def test_the_words_of_the_article_count_and_a_title_does_not():
    quoted = '"A hive can hold sixty thousand bees in July."'
    assert any(quoted[1:20] in s for s in _sentences(ON_AN_ARTICLE + quoted + AFTER))
    title = 'I read "The Long Winter Of The Last Brown Hive" at home.'
    assert _sentences(ON_AN_ARTICLE + title + AFTER) == []
    assert _sentences("We talked for an hour. " + quoted + AFTER) == []


@needs_spacy
def test_it_also_says_follows_the_text_just_named():
    text = (
        ON_AN_ARTICLE + "The author says hives are dying. It also states that rain helps." + AFTER
    )
    assert "It also states" in _phrases(text)
    text = "My phone is old. It also states that rain helps." + AFTER
    assert _phrases(text) == []


@needs_spacy
def test_a_friend_in_the_students_own_life_is_no_authority():
    text = (
        "Last summer I went to the lake with Maria. We swam until dark. Maria said that the water "
        "was cold. I laughed and we ran home."
    )
    assert _phrases(text) == []


def test_what_is_denied_asked_or_only_pointed_at_is_no_phrase():
    for sentence in (
        "The author never says that hives are safe.",
        "I agree with what the author says.",
        "Does the author say that hives are safe?",
        "If the article says that hives die, we must act.",
        "The author could have said that hives die.",
    ):
        assert ts._noun_phrases(sentence, None) == []


def test_misspelled_words_and_their_neighbours():
    for word in ("auther", "aurthor", "Authors"):
        assert ts.text_noun(word) == "author"
    for word in ("artical", "aritcle", "articles"):
        assert ts.text_noun(word) == "article"
    for word in ("paragragh", "pargraph", "pharagraph"):
        assert ts.text_noun(word) == "paragraph"
    assert ts.text_noun("sourse") == "source"
    for word in ("actor", "artist", "passenger", "photograph", "expert", "passes", "sauce", "a"):
        assert ts.text_noun(word) is None


def test_a_reference_in_brackets_is_no_side_remark():
    for inside in ("Source 1", "source 1", "paragraph 3", "Olsen, Source 1, Par. 2"):
        assert ts.text_reference(inside)
        assert tier4._is_reference(inside)
    for inside in ("12 years", "as paragraph 3 says it is hot", "the article", "Viking 1"):
        assert not ts.text_reference(inside)


@needs_spacy
def test_what_is_counted_is_what_is_shown():
    text = ON_AN_ARTICLE + "The author says hives die (paragraph 2). Studies show that too." + AFTER
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert len(tier3.authority_spans(doc)) == len(_phrases(text)) == 2
        assert len(tier3._source_integration_parts(doc)[0]) == len(_sentences(text)) == 1
        assert opportunity.opportunity_counts(text)["appeal_to_authority_density"] == doc.word_count


@needs_spacy
@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_older_measurements_never_reach_these_rules(monkeypatch, measurement):
    def boom(*a, **k):
        raise AssertionError("text_sources_v3 reached outside FEATURE_SET=3")

    for name in ("phrases", "sentences", "on_a_text"):
        monkeypatch.setattr(ts, name, boom)
    monkeypatch.setattr(tier4, "text_reference", boom)
    with ff.measuring(measurement):
        doc = TextDoc(ON_AN_ARTICLE + "The author says hives die (paragraph 2)." + AFTER)
        tier3.extract_tier3(doc)
        tier4.parenthetical_rate(doc)


def test_hostile_text_stays_quick():
    began = time.perf_counter()
    for piece in (
        "the author ",
        "the article, ",
        'the author of "',
        "(source ",
        "It says ",
        "A the ",
    ):
        text = piece * 4000
        ts._noun_phrases(text, None)
        ts._according(text)
        ts._authorities(text)
        ts._references(text)
        ts._carried_on(text, [(0, len(text))], [(0, 5, "author")], True)
    assert time.perf_counter() - began < 20


@needs_spacy
def test_a_misspelt_verb_beside_a_name_and_an_author_who_reasoned():
    assert _sentences(ON_AN_ARTICLE + 'Dr. Lane obseres that "bees are tired".' + AFTER)
    assert _sentences(ON_AN_ARTICLE + "The authors reasoned it would help the bees." + AFTER)
