"""FEATURE_SET=3: sources with names a parser cannot read, and odd brackets.

The causes behind the misses on ten more papers another marker wrote and
marked (``validation/habit_answer_key/cited_blind2``) and on six of our own
(``cited_own_check``). Every sentence here is a new one; every expected value
was worked out by hand from the Group C definitions, with tempting places that
must not count beside the true ones.
"""

from __future__ import annotations

import time

import pytest

from original.features import citation_roster as roster
from original.features import feature_flags as ff
from original.features import tier16
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc
from validation.habit_answer_key.cited_blind.run import differences
from validation.habit_answer_key.cited_blind2 import run as blind2
from validation.habit_answer_key.cited_own_check import run as own

pytestmark = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)

DATE, PAGE, NOTE, VERSE = "author-date", "author-page", "note", "scripture"
MLA = (
    "\n\nWorks Cited\nSmith, Ann. Cold Rivers. Elm Press, 2004.\nLee, Omar. Dry Land. Oak, 2010.\n"
)
APA = (
    "\n\nReferences\n"
    "Centers for Disease Control and Prevention. (2021). Teen sleep. Author.\n"
    "National Sleep Foundation. (2019). How much sleep. Author.\n"
    "Okoro, P., & Diaz, M. (2018). Screens at night. Sleep Notes, 4, 1-9.\n"
    "Warren, T. (2020). Late bells. School Review, 9, 3-20.\n"
)
IEEE = (
    "\n\nReferences\n\n[1] A. Smith, Ice. Oak, 2001.\n[2] B. Jones, Snow. Elm, 2002.\n"
    "[4] C.-D. O'Hara and E. Li, Sleet. Fir, 2003.\n"
)


def _read(text: str) -> tier16.CitationsV3:
    with ff.measuring("fs3"):
        cd = preprocess(text)[1]
        return tier16.citations_v3(cd.body, cd.full_text)


def _short(text: str) -> list[tuple]:
    """(last word of the source, named in the sentence, format)"""
    return [
        ((c.author or "?").split(" v. ")[-1].split()[-1], c.named, c.format)
        for c in _read(text).citations
    ]


# ── The marked papers ────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", sorted(blind2.KEYS))
def test_every_marked_citation_is_found_and_nothing_else(name):
    got = differences(name, blind2.HERE, blind2.KEYS)
    assert got["missed"] == []
    assert got["added"] == []


#: What is still wrong on our own six papers, so that a change shows. The first
#: list is what the key marks and the counter does not.
OWN = {
    "01_bridge_numbered": (0, 0),
    "02_salt_tax_chicago": (1, 1),  # "Dunmore disagrees."; Whitlow quoted in Dunmore
    "03_bakery_interviews": (2, 1),  # an uncle interviewed: found once, without his name
    "04_lighthouse_film": (0, 0),
    "05_debate_plastic_bags": (0, 0),
    "06_two_scriptures": (3, 3),  # found, but credited to "bible", as the older keys do
}


@pytest.mark.parametrize("name", sorted(OWN))
def test_our_own_papers(name):
    got = differences(name, own.HERE, own.KEYS)
    assert (len(got["missed"]), len(got["added"])) == OWN[name]


# ── Who is speaking ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, want",
    [
        # Web addresses and organisations, listed or not.
        ("According to nasa.gov, Mars is cold.", [("nasa.gov", True, None)]),
        ("The website BrainKids claims that yawning spreads.", [("brainkids", True, None)]),
        ("The FDA warns that energy drinks can hurt teens. According to the FDA, one is enough.",
         [("fda", True, None), ("fda", True, None)]),
        ("According to a 2019 report from the World Bank, prices fell.", [("bank", True, None)]),
        ("The National Sleep Foundation (2019) recommends nine hours." + APA,
         [("foundation", True, DATE)]),
        ("Teens need nine hours (Centers for Disease Control and Prevention [CDC], 2021). "
         "The CDC (2021) warns that few get it. Naps help (CDC, 2021)." + APA,
         [("prevention", False, DATE), ("prevention", True, DATE), ("prevention", False, DATE)]),
        # Hyphens and accents in a name.
        ("Rosa Quintão-Hale argues that ice sings (12).", [("quintão-hale", True, PAGE)]),
        # A verb between commas, and a page given in the sentence.
        ('"Ice," Smith writes, "has a memory" (12).' + MLA, [("smith", True, PAGE)]),
        ("On page 14, Smith says that the river is a door." + MLA, [("smith", True, PAGE)]),
        # A work introduced with its author, then the author again.
        ("In his memoir Night Bus, Leo Ortiz writes that the bus smelled of oranges.",
         [("ortiz", True, None)]),
        ("Hatchet by Gary Paulsen is about a boy in the woods. Paulsen describes the smoke (50).",
         [("paulsen", True, None), ("paulsen", True, PAGE)]),
        # Laws and court cases.
        ("In Brown v. Board of Education (1954), the Court held that separate schools are "
         "unequal.", [("board", True, DATE)]),
        ("The Constitution states that Congress shall coin money (U.S. Const. art. I, sec. 8).",
         [("constitution", True, VERSE)]),
        # Plays and poems.
        ("Romeo runs (Act 3, Scene 1). In Shakespeare's play Romeo and Juliet, everyone runs. "
         "He hides (3.3).", [("shakespeare", False, VERSE), ("shakespeare", False, VERSE)]),
    ],
)  # fmt: skip
def test_sources_named_in_odd_ways(text, want):
    assert _short(text) == want


@pytest.mark.parametrize(
    "text",
    [
        "Rosa argues with her mother all day. She says that she hates the color.",
        "My essay argues that sports help. This paper will show that they cost little.",
        "The sign says no dogs. The recipe calls for eggs (2). The map shows a lake.",
        "Team 12 (the Owls) won in 2019. Player Kim Lee (14) scored twice.",
        "Harriet Tubman (1822-1913) led people north. She told them to keep walking.",
        "My mom says that we should recycle. My coach Ray told us that we would lose.",
        "The Boston Tea Party happened in 1773 (see the map). Many people think it was fun.",
        "Westerners believe that time is money. Christians believe that love is patient.",
        "We walked down Main Street to the Oak County Library and it was closed.",
        "We measured each plant (n = 12) with a ruler (30 cm). It grew 4.2 cm (SD = 0.8).",
        "The United States assume a national character in this plan.",
        "I called my aunt. She called the police. The team held a meeting.",
    ],
)
def test_people_and_things_that_are_no_source(text):
    assert _short(text) == []


# ── Brackets ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bracket, want",
    [
        ("(Smith 12)", ("smith", False, PAGE)),
        ("(Smith p 40)", ("smith", False, PAGE)),
        ("(Smith, Cold Rivers 12)", ("smith", False, PAGE)),
        ('(Smith, "Ice" 12)', ("smith", False, PAGE)),
        ("(Smith, 2004, sec. 4.2)", ("smith", False, DATE)),
        ("(Smith et al., 2004)", ("smith", False, DATE)),
        ("(Lee and Smith 9-11)", ("lee", False, PAGE)),
        ("(qtd. in Lee 14)", ("lee", False, PAGE)),
        ("(R. Boone, personal communication, May 3, 2021)", ("boone", False, DATE)),
        ("(personal interview, 9 Mar. 2024)", ("?", False, DATE)),
        ("(Qur'an 2:153)", ("qur'an", False, VERSE)),
        ("(1 Cor. 13:4)", ("bible", False, VERSE)),
    ],
)
def test_bracket_shapes(bracket, want):
    assert _short(f"The ice was old and thick {bracket}." + MLA) == [want]


@pytest.mark.parametrize(
    "bracket",
    ["(3-2)", "(10 degrees)", "(May 3)", "(Apollo 11)", "(n = 12)", "(1:02:33)", "(10:34)",
     "(see the map)", "(12 feet deep)", "(two years into the war)", "(2.5)", "(Ohio, 1918)"],
)  # fmt: skip
def test_brackets_that_cite_nothing(bracket):
    assert _short(f"The ice was old and thick {bracket}." + MLA) == []


def test_two_books_with_verses():
    text = "Patience helps (Qur'an 2:153). It is praised later (2:155-157). So is love (Ruth 1:16)."
    assert [a for a, *_ in _short(text)] == ["qur'an", "qur'an", "bible"]


def test_time_stamps_cite_a_film_only_in_a_paper_about_one():
    film = (
        "The horn starts at night (01:12:40).\n\n"
        "Works Cited\nLow Tide. Directed by Ines Valcourt, Oak Pictures, 2019.\n"
    )
    assert [f for *_, f in _short(film)] == [PAGE]
    assert _short("She ran it in a good time (01:12:40)." + MLA) == []


@pytest.mark.parametrize(
    "text, want",
    [
        ("Ice is cold [1, 4] and snow is soft [2, pp. 3-4].", ["smith", "o'hara", "jones"]),
        ("O'Hara and Li [4] argue that sleet stings.", ["o'hara"]),
        ("The set was [1, 2, 3, 5] in order.", []),  # there is no source 3 or 5
        ("The variables SGR-A1 and SGR-A2 were set.", []),
    ],
)
def test_numbered_sources(text, want):
    assert [c.author for c in _read(text + IEEE).citations] == want


# ── The roster ───────────────────────────────────────────────────────────────


def test_court_cases_are_found_with_both_parties():
    found = roster.cases("We read Tinker v. Des Moines and then Roe vs. Wade in class.")
    # the source is known by the first word of each party's name
    assert [key for *_, key in found] == ["tinker v. des", "roe v. wade"]


def test_a_full_stop_inside_a_name_ends_no_sentence():
    got = _read("In Tinker v. Des Moines, the Court ruled that armbands are speech. It was 1969.")
    assert [c.sentence for c in got.citations] == [1]


# ── Text made to be slow, and the older measurements ─────────────────────────


@pytest.mark.parametrize(
    "unit",
    ["Aa v. ", "Aa-", "A-", "Aa'", "\n", "U.S. Const. ", "a.b", "(Aa 1", "Aa, ", "of the ",
     "Aa-" * 30 + " ", "the novel Aa ", "Aa by Aa "],
)  # fmt: skip
def test_no_text_is_slow(unit):
    _read("Smith argues that ice is old (12).")  # the parser is loaded
    text = (unit * (40_000 // len(unit) + 1))[:40_000]
    start = time.perf_counter()
    _read(text)
    assert time.perf_counter() - start < 5  # under 1 s here; one took minutes


def test_the_older_measurements_do_not_use_the_new_finder(monkeypatch):
    def never(*_):
        raise AssertionError("only FEATURE_SET=3 may read citations this way")

    monkeypatch.setattr(tier16, "citations_v3", never)
    for measurement in ("v1", "fs2"):
        with ff.measuring(measurement):
            text = "According to nasa.gov, Mars is cold (World Bank [WB], 2020)."
            tier16.extract_tier16(preprocess(text)[1])
