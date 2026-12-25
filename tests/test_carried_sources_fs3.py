"""FEATURE_SET=3: sentences that give a source's words without naming it.

"The stirring chorus states that ..." and "as she mentions, ..." bring in a
source ("quotes and cites sources"): a part of the text discussed, or a person
the paper named as a source earlier. They are no citation of their own, so the
citing habits do not count them. Every sentence was judged by reading it."""

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import tier16
from original.features.preprocess import preprocess
from original.features.tier5 import is_spacy_available

pytestmark = pytest.mark.skipif(not is_spacy_available(), reason="needs en_core_web_sm")

SONG = 'The song "Cold River," performed by Elm Street, is about my town. It is loud and slow. '
ESSAY = "The first stop is Kingston's essay about a lost aunt. The village was angry. "


def _found(text: str) -> list[str]:
    with ff.measuring("fs3"):
        reading = ev.read_paper(text, "source_integration_style")
        return [text[p.start : p.end] for p in reading.places or ()]


def _is_found(before: str, sentence: str) -> bool:
    return any(sentence[-30:] in place for place in _found(before + sentence + " It was cold."))


@pytest.mark.parametrize(
    "before, sentence",
    [
        (SONG, 'The stirring chorus states that "the only way to keep the peace is to fight."'),
        (SONG, "The second verse says that we will overcome any trouble with great force."),
        (SONG, "The lyrics say that the river never gave anything back to the town."),
        (SONG, "The first stanza of the song tells us that the river is older than the town."),
        ("The poem is short. ", "The speaker says that the snow has covered every road he knew."),
        ("The novel is long. ", 'The narrator says, "I was never sure of my own name that year."'),
        ("I read about parks. ", "The article points out that most parks are closed by nine."),
        ("I read about parks. ", "The author argues that every town should have two parks."),
        ("The book is hard. ", "The last chapter explains that salt slows the ice."),
        (
            ESSAY,
            "She would sit at, as she mentions, the \u201coutcast table\u201d at night.",
        ),
        (ESSAY, "She explains that nobody in the house would say the name of the aunt."),
        (ESSAY, "She goes on to say that the village never forgave the family."),
        (
            "Alexander writes about pain in his article on memory. ",
            "He says that a whole people can share one wound.",
        ),
        (
            "Derrida's view of the self is a puzzle. ",
            "He argues that the self is made by the people around it.",
        ),
    ],
)
def test_a_sentence_that_carries_a_source_on_is_found(before, sentence):
    assert _is_found(before, sentence)


@pytest.mark.parametrize(
    "before, sentence",
    [
        # the writer reads the text; the text does not say it
        (SONG, "This passage proves that the singer is a person with an open mind."),
        (SONG, "The chorus shows that the town is tired of the river."),
        (SONG, "The song describes my town and all of its people."),
        ("The novel is long. ", "The novel describes what critics call a slow collapse."),
        # the writer's own paper
        ("Rivers move. ", "This chapter argues that rivers are the reason towns move."),
        ("Rivers move. ", "My essay says that rivers are the reason towns move."),
        # characters, imagined speakers, and people in the writer's life
        ("Tom left the farm in May. ", "He says that the river will never forgive him."),
        ("My aunt called last night. ", "She said that the river was over the road."),
        ("The coach was late. ", "He explained that the bus had broken down in the rain."),
        ("Some people hate rivers. ", "They say that the water smells in the summer."),
        (SONG, "If the chorus says that the river is dead, nobody will sing it."),
        (ESSAY, "My sister read it. She said that the village was cruel."),
        (ESSAY, "So she tells herself that nobody in the village will remember."),
        ("The phone rang twice. ", "The text said that he would be late for dinner again."),
        # a character of the novel, not its maker
        (
            "Ann Smith's novel follows Brown. Brown meets a stranger in the woods. ",
            "He argues that his family could never do any wrong.",
        ),
        (ESSAY, "Some days she thought they were all laughing at her."),
        ("Lee's essay is short. ", "It is not clear whom the author believes in the end."),
    ],
)
def test_a_sentence_that_brings_in_no_source_is_not(before, sentence):
    assert not _is_found(before, sentence)


def test_it_is_no_citation():
    text = ESSAY + "She explains that nobody in the house would say the name."
    with ff.measuring("fs3"):
        cd = preprocess(text)[1]
        found = tier16.citations_v3(cd.body, cd.full_text)
    assert found.citations == [] and found.credited_sentences == 0
    assert len(found.source_starts) == 1
