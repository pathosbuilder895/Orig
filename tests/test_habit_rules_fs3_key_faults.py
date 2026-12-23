"""FEATURE_SET=3 rules added after the answer-key review of 2026-12: clause,
adjective, sentence-opening, argument-step, repetition and citation habits.
Every sentence here is made up for the test."""

import pytest

from original.features import feature_flags as ff
from original.features import tier2, tier5, tier7, tier9, tier16
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

pytestmark = pytest.mark.skipif(not tier5.is_spacy_available(), reason="needs en_core_web_sm")


@pytest.fixture(autouse=True)
def fs3():
    with ff.measuring("fs3"):
        yield


def _parsed(text):
    return TextDoc(text).spacy_doc


def _dependent(text):
    return [t.text for t in _parsed(text) if tier5._is_dependent_clause(t)]


@pytest.mark.parametrize(
    "text, clauses",
    [
        # Two main clauses side by side: none is dependent.
        ("The rain stopped; the game went on.", []),
        ("I know the answer; she does not know it.", []),
        ("The dog barked, so the cat ran.", []),
        ("The bus was late, we missed the bell.", []),
        ("My brother says the lake is cold, he wants a pool.", ["is"]),
        # What is said or thought, in front of its verb, stays dependent.
        ("It rained all day, I think.", ["rained"]),
        ("He was tired, she said.", ["was"]),
        # Real dependent clauses.
        ("Because it rained, the game stopped.", ["rained"]),
        ("I think they want more time.", ["want"]),
        ("The teacher suggested that he leave early.", ["leave"]),
        ("The book that she lent me was long.", ["lent"]),
        # After a preposition.
        ("The answer depends on how the question is asked.", ["asked"]),
        ("They argued over who had won.", ["won"]),
        ("She worried about what he would say.", ["say"]),
        ("He left without saying goodbye.", []),
        # A subject but no tense: not finite (Hunt 1965).
        ("The coach made us run ten laps.", []),
        ("Mom let him stay up late.", []),
        ("We watched the bird build a nest.", []),
        ("She wants him to leave.", []),
        ("I saw him running down the street.", []),
        # A noun misread as a verb is not a clause.
        ("But she knelt down by the bean rows and read every label.", []),
    ],
)
def test_finite_dependent_clauses(text, clauses):
    assert _dependent(text) == clauses


@pytest.mark.parametrize(
    "text, depth",
    [
        ("The rain stopped; the game went on.", 1),
        ("The dog barked, so the cat ran.", 1),
        ("The garden makes us curious.", 1),  # a verbless complement
        ("The coach made us run ten laps.", 2),  # a clause, though not finite
        ("The answer depends on how the question is asked.", 2),
        ("I know that she said that he left.", 3),
    ],
)
def test_clause_depth(text, depth):
    assert tier5.clause_depths_v3(_parsed(text)) == [depth]


@pytest.mark.parametrize(
    "text, words",
    [
        ("Last winter the pond froze.", []),
        ("We moved here the next year.", []),
        ("A second problem is the noise.", []),
        ("Certain people never listen.", []),
        ("Fewer cars came.", []),
        ("I waited a little bit.", []),
        ("The former plan was cheap.", ["cheap"]),
        ("I am certain.", ["certain"]),
        ("The little dog barked.", ["little"]),
        ("The tall green door was open.", ["tall", "green", "open"]),
        ("Many other people own old cars.", ["old"]),
    ],
)
def test_descriptive_adjectives(text, words):
    assert [t.text for t in _parsed(text) if tier5._is_descriptive(t)] == words


@pytest.mark.parametrize(
    "text, kind",
    [
        ("Last winter the pond froze.", "adverb"),
        ("This morning the bus came late.", "adverb"),
        ("Every day we feed the cat.", "adverb"),
        ("One day a dog followed me home.", "adverb"),
        ("This dog followed me home.", "article_noun"),
        ("Every student brought a pencil.", "article_noun"),
        ("The last page was missing.", "article_noun"),
        ("Don't run in the hall!", "verb"),
        ("Do not touch the stove.", "verb"),
        ("Open the window.", "verb"),
        ("Do you like soup?", "question"),
        ("According to my uncle, the road is closed.", "prepositional"),
        ("Regarding the cost, nobody agreed.", "prepositional"),
        ("Running fast, Sam caught the bus.", "verbal"),
        ("Maria opened the door.", "name"),
        ("I don't run in the hall.", "pronoun"),
    ],
)
def test_opening_kinds(text, kind):
    assert tier2.opener_kind(tier2._sentence_spans(TextDoc(text))[0]) == kind


def test_a_capitalised_noun_before_a_common_noun_is_not_a_name():
    doc = _parsed("School buses stop here.")
    doc[0].pos_, doc[0].dep_ = "PROPN", "compound"  # as the parser reads it after a title
    assert tier2.opener_kind(doc[:]) == "article_noun"


@pytest.mark.parametrize(
    "text, step",
    [
        ("But ten minutes of rest helps.", "K"),
        ("But three friends stayed.", "K"),
        ("There are but three ways home.", "N"),
        ("According to my uncle, the road is closed.", "E"),
        ("For example, the bus was late twice.", "E"),
        ("Studies show a drop in noise.", "E"),
        ("The bus, for instance, was late.", "E"),
        ("This essay argues that recess helps.", "C"),
        ("Our paper claims the opposite.", "C"),
        ("This paper is blue.", "N"),
        ("My sister argues with me.", "N"),
        ("We ate at 5 and left.", "N"),
        ("The psalm at Ruth 1:16 is short.", "E"),
        ("The bus left at noon 12:30 sharp.", "N"),
        ("Lee wrote that \ufffc (12).", "E"),
    ],
)
def test_argument_steps(text, step):
    assert tier9.tag_move_v3(_parsed(text)[:]) == step


@pytest.mark.parametrize(
    "word, counts",
    [
        ("didn't", False), ("it's", False), ("won't", False), ("they've", False),
        ("we'll", False), ("isn't", False), ("that's", False), ("can't", False),
        ("teacher's", True), ("o'clock", True), ("garden", True), ("student's", True),
    ],
)  # fmt: skip
def test_contractions_are_not_topic_words(word, counts):
    assert tier7._v3_content(word, 4) is counts


def test_a_removed_quotation_does_not_end_a_repetition_piece():
    words = [f"filler{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(160)]
    for k, w in enumerate(["river", "stone", "cloud", "bread", "horse", "plant"]):
        words[k] = words[60 + 4 * k] = words[130 + k] = w
    whole = TextDoc(" ".join(words) + ".")
    cut = TextDoc(" ".join(words[:80]) + " \ufffc " + " ".join(words[80:]) + ".")
    assert tier7.repetition_opportunities(cut) == 6  # was 0: two runs under 100 words
    assert tier7.repetition_gap_entropy(cut) == pytest.approx(tier7.repetition_gap_entropy(whole))


def _citations(text):
    cd = preprocess(text)[1]
    return tier16.citations_v3(cd.body, cd.full_text).citations


@pytest.mark.parametrize(
    "text, n",
    [
        ("This paper argues that recess should be longer.", 0),
        ("This essay claims that recess helps.", 0),
        ("My essay shows that the plan is weak.", 0),
        ("Our study found that students were tired.", 0),
        ("The present study shows that noise matters.", 0),
        ("This report explains why the bridge fell.", 0),
        ("A recent study found that students were tired.", 1),
        ("The author argues that recess should be longer.", 1),
        ("Whitman argues that recess should be longer.", 1),
        ("One report explains why the bridge fell.", 1),
        # "This study" right after a source is that source; "this paper" is not.
        ("Noise rose in 40 schools (Lopez, 2018). This study found that students were tired.", 2),
        ("Noise rose in 40 schools (Lopez, 2018). This paper argues that noise matters.", 1),
        (
            "Noise rose in 40 schools (Lopez, 2018). The halls were loud. "
            "This study found that students were tired.",
            1,
        ),
    ],
)
def test_the_writers_own_paper_is_not_a_source(text, n):
    assert len(_citations(text)) == n
