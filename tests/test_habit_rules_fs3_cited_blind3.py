"""FEATURE_SET=3: one-book reports, family papers, texts named by what they are.

The causes behind the misses on twelve more papers another marker wrote and
marked (``validation/habit_answer_key/cited_blind3``). Every sentence here is a
new one; every expected value was worked out by hand from the Group C
definitions, with tempting places that must not count beside the true ones.
"""

from __future__ import annotations

import time

import pytest

from original.features import feature_flags as ff
from original.features import tier16
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc
from validation.habit_answer_key.cited_blind.run import differences
from validation.habit_answer_key.cited_blind3 import run as blind3

pytestmark = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)

DATE, PAGE, NOTE = "author-date", "author-page", "note"
MLA = (
    "\n\nWorks Cited\nLee, Omar. Dry Land. Oak, 2010.\n"
    'Smith, Ann. "Cold Water." River Notes, vol. 3, 2004, pp. 12-19.\n'
)


def _read(text: str) -> tier16.CitationsV3:
    with ff.measuring("fs3"):
        cd = preprocess(text)[1]
        return tier16.citations_v3(cd.body, cd.full_text)


def _short(text: str) -> list[tuple]:
    """(source, named in the sentence, format)"""
    return [(c.author, c.named, c.format) for c in _read(text).citations]


#: What is still missed or added, with its reason in the folder's README.
_LEFT = {
    "03_giver_memory_mla": (1, 0),  # a work and its author with no verb: keys disagree
    "11_bean_light_report": (2, 2),  # both found, counted one paragraph later
}


@pytest.mark.parametrize("name", list(blind3.KEYS))
def test_the_marked_papers(name):
    got = differences(name, blind3.HERE, blind3.KEYS)
    assert (len(got["missed"]), len(got["added"])) == _LEFT.get(name, (0, 0))
    assert got["verbs_missed"] == got["verbs_added"] == []


@pytest.mark.parametrize(
    ("text", "want"),
    [
        # A report on one book: pages alone, and "the author", are that book.
        (
            "My book is Dry Land by Omar Lee. A girl finds a well (page 9). The author "
            'writes that water is "like gold" (p. 40).',
            [("lee", False, PAGE), ("lee", False, PAGE)],
        ),
        (
            "The novel I chose was Dry Land by Omar Lee. The well runs dry (p. 71).",
            [("lee", False, PAGE)],
        ),
        # No book named: a page belongs to nothing.
        ("My bike is red. The chain broke in the race (page 9).", []),
        ("My book is due on Monday. I liked the well (page 9).", []),
        # "The author" after a source points back to it and names nobody.
        ("Lee argues that wells dry up. The authors caution that it varies." + MLA,
         [("lee", True, None)]),
        # A text by what it is, with its page.
        ("Ice floats on water (Earth Science textbook, p. 31).",
         [("earth science textbook", False, PAGE)]),
        ("Ice floats on water (our class handout, page 2).", [("handout", False, PAGE)]),
        ("I dropped it (my science textbook). I ran (cup number 3) and won (Book 3).", []),
        # A title alone cites only where the sentence credits a source.
        ('A museum website explains that ice floats ("Ice and Water").',
         [("ice and water", False, PAGE)]),
        ('We danced to her favorite song ("Cold Water Blues").', []),
        # A person who writes on a site is the site.
        ("A nurse on goodsleep.example wrote that naps help.", [("goodsleep.example", True, None)]),
        ("A nurse on the night shift wrote that naps help her.", []),
        # The full stop before an address without a capital ends the sentence.
        ("Naps help (goodsleep.example). longnaps.example says that they do not.",
         [("goodsleep.example", False, PAGE), ("longnaps.example", True, None)]),
    ],
)  # fmt: skip
def test_what_is_cited(text, want):
    assert _short(text) == want


@pytest.mark.parametrize(
    "text",
    [
        "I talked to my grandmother, Rosa Lima. Rosa says that the shop was cold.",
        "My great-uncle Tomas kept bees. Tomas believes that they knew him.",
        "Aunt June says that it rained. June told us that the roof fell in.",
        "We interviewed Mr. Bell. Bell explains that the mill closed in 1970.",
        "Hana told me that she was scared. Hana says that she never went back.",
    ],
)
def test_the_writers_own_people_are_no_source(text):
    found = _read(text)
    assert found.citations == [] and found.signal_verbs == []


def test_a_person_the_paper_cites_is_a_source_all_the_same():
    # The bracket gives the talk as a source, so what she says is cited.
    text = (
        "I talked to my grandmother, Rosa Lima. Rosa says that the shop was cold "
        "(personal interview, 3 May 2024)."
    )
    assert len(_read(text).citations) == 1
    # Somebody else in a paper with an uncle in it is still a source.
    text = "My uncle Tomas kept bees. Harlow argues that bees know faces."
    assert _short(text) == [("harlow", True, None)]


def test_a_page_outside_the_article_belongs_to_the_other_source():
    start = "Lee shows a dry town (8). Smith argues that rivers move (14). "
    # Smith's article runs from page 12 to 19: page 150 is in Lee, 15 in Smith.
    assert [a for a, *_ in _short(start + "The well falls in (150)." + MLA)][-1] == "lee"
    assert [a for a, *_ in _short(start + "The bank falls in (15)." + MLA)][-1] == "smith"


@pytest.mark.parametrize(
    ("text", "verbs"),
    [
        ("Lee (2010) argues that wells fail. I like that they admit it. "
         "He writes that it hurts.",
         ["argue", "write"]),  # "they" is not one man
        ("Lee and Smith (2010) argue that wells fail. I like that they admit this.",
         ["argue", "admit"]),
        ("Lee (2010) says the well is a trap that will keep a person waiting. "
         "In her book, she writes that it is a clock.", ["say", "write"]),
        ("Lee (2010) says that the farmer waited. The farmer sat down. He writes that it is late.",
         ["say"]),
        ("Lee (2010) argues that wells fail. The evidence suggests that he is right.",
         ["argue", "suggest"]),
        ("The evidence suggests that the butler did it.", []),
        ("Lee (2010) reminds us that wells fail. Dana remembers that it rained.", ["remind"]),
        ("My aunt remembers that it rained. Dana reminds us that it is late.", []),
        ("A company called Bright Desk claims that desks help (Bright Desk, 2020). "
         "It also says that they are cheap.", ["claim", "say"]),
        ("A dog called Biscuit barked (Bright Desk, 2020). It says a lot that he ran.", []),
        ("Our own school news page reports that lunch is longer (lakeschool.example).",
         ["report"]),
    ],
)  # fmt: skip
def test_citing_verbs(text, verbs):
    assert sorted(_read(text).signal_verbs) == sorted(verbs)


@pytest.mark.parametrize(
    "unit",
    ["My uncle Aa Aa ", "My book is Aa Aa ", "I talked to Aa ", "great-", "Aa Aa told ",
     "The novel I was ", "(the aa aa textbook, p. 1) ", '("Aa Bb") ', "(book book, p. 1, 1, "],
)  # fmt: skip
def test_no_text_is_slow(unit):
    text = unit * (40_000 // len(unit))
    start = time.perf_counter()
    _read(text)
    assert time.perf_counter() - start < 5  # under 2 s here
