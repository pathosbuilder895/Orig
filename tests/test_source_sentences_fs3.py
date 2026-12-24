"""Sentences that quote or cite a source, under FEATURE_SET=3.

Every citation the citing habits find (brackets, note numbers, verses, named
speakers) marks its sentence. How this was measured:
docs/research/2026-12-24-quotes-and-cites-sources.md."""

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features.tier5 import is_spacy_available

needs_spacy = pytest.mark.skipif(not is_spacy_available(), reason="needs en_core_web_sm")

CITED = " Marsh argues that the plan failed (Marsh 12)."


def _found(text: str) -> list[str]:
    with ff.measuring("fs3"):
        reading = ev.read_paper(text, "source_integration_style")
        return [text[p.start : p.end] for p in reading.places or ()]


@needs_spacy
@pytest.mark.parametrize(
    "sentence",
    [
        "A second team saw the same pattern in city schools (Moreno, Patel, & Singh, 2018).",
        "The students were not lazy, only short of sleep (Beck 52).",
        "Mills opened along the water within five years.[3]",
        "He cursed the day of his birth (Job iii. 1-3).",
        "Tribulation worketh patience, he tells the church (Rom. v. 3, 4).",
        "Romans 8:18 admits that the present sufferings are real.",
        'At the meeting, Councilman Rick Dombrowski told residents that the branch "costs us '
        'far too much money."',
        'Jesus ends the parable by saying, "Go and do likewise."',
        "I also found a website called Wild Explorers and it said you should stay in one place.",
        "The San Diego Zoo website says this is common in salamanders.",
        "Our textbook says that chlorophyll takes in mostly red light.",
        "I read a page on the Khan Academy site explained that the membrane pulls away.",
        "James is even more direct when he writes that faith without works is dead.",
    ],
)
def test_a_sentence_that_brings_in_a_source_is_found(sentence):
    text = (
        "The garden was wide and quiet that year. " + sentence + CITED + "\n\n[3] Marsh, Mills, 4."
    )
    assert any(sentence[:30] in place for place in _found(text))


@needs_spacy
def test_a_name_with_its_year_is_a_source_in_a_paper_that_cites_by_year():
    text = (
        "Gardens cost money. Okafor (2017) offers a careful budget for a small garden. "
        "Most schools have none (Marsh, 2012)."
    )
    assert any(place.startswith("Okafor") for place in _found(text))


@needs_spacy
@pytest.mark.parametrize(
    "sentence",
    [
        "The garden was wide and quiet that year.",
        "Taken together, the evidence suggests that phones cost students some sleep.",
        "Critics believe that the ending is too neat.",
        "The Quiet Kitchen is a memoir by Ada Lowe about eleven hard years.",
        'My mom said "you had better be home by nine o\'clock tonight."',
    ],
)
def test_a_sentence_that_names_no_source_is_not(sentence):
    text = "Schools change slowly. " + sentence + CITED
    assert not any(sentence[:30] in place for place in _found(text))


@needs_spacy
def test_a_quotation_that_leaves_the_prose_does_not_mark_the_next_sentence():
    text = (
        'Nick sees that something is gone. "His count of enchanted objects had diminished by '
        'one" (Fitzgerald 93). This is a sad line in a happy scene. Daisy stands right there.'
    )
    assert not any("sad line" in place for place in _found(text))


@needs_spacy
def test_the_note_itself_is_not_a_sentence_of_the_paper():
    text = (
        "Mills opened within five years.[1] Rents rose.[2]\n\n"
        "[1] Peter Lansing, Verdicts, 44. [2] Ibid."
    )
    assert not any(place.startswith("[") for place in _found(text))


@needs_spacy
def test_characters_talking_are_not_sources():
    story = (
        '"It is not coming tonight," said Tessa. Owen leaned out and looked down the road. '
        '"The schedule says eleven forty," Owen said. "You always say that," said Tessa. '
        '"Then call your mother again," Owen said. "I have two percent left," said Tessa. '
        '"Call her really fast then," Owen said. Tessa laughed and sat down beside him.'
    )
    assert _found(story) == []
    report = (
        "The Lantern Keeper by Marcus Hale is about a girl named Maya. Maya hides a lantern in "
        'the attic. "The lantern knows it all," Maya said. Hale writes that the lantern '
        '"burned like an angry little sun" at night.'
    )
    assert [p[:4] for p in _found(report)] == ["Hale"]


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_other_measurements_never_see_the_marks(measurement):
    from original.features.preprocess import preprocess

    with ff.measuring(measurement):
        _, cd = preprocess("The garden was wide." + CITED)
    assert cd.source_marks == ()


def test_poem_lines_and_about_dates_are_not_verses():
    from original.features.tier16 import citations_v3

    poem = (
        "Coleridge writes that the sea is still. The sailors blame him for the bird "
        "(Coleridge ll. 81-82). The word water comes back many times (l. 119). "
        "The moon is kind to him in the end (l. 263)."
    )
    dates = "Paul writes to Rome (Rom. v. 3). The colony was small (c. 500). It ran long (c. 40)."
    with ff.measuring("fs3"):
        assert len(citations_v3(poem).source_starts) == 4  # and "Coleridge writes"
        assert len(citations_v3(dates).source_starts) == 1


def test_a_long_unbroken_run_of_letters_is_not_slow():
    import time

    from original.features.tier3 import _NAMED_PLACE_SAYS

    for text in ("ACGT" * 10_000, "book-" * 8_000, "Book " * 8_000):
        start = time.perf_counter()
        _NAMED_PLACE_SAYS.search(text)
        assert time.perf_counter() - start < 1.0
