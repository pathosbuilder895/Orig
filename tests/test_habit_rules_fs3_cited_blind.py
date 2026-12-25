"""FEATURE_SET=3: citations and lists as students write them.

The causes behind the misses on ten papers another marker wrote and marked
(``validation/habit_answer_key/cited_blind``). Every sentence here is a new
one, and every expected value was worked out by hand from the Group C
definitions, with tempting places that must not count beside the true ones.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import tier6, tier16
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc
from validation.habit_answer_key.cited_blind import run

pytestmark = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)

DATE, PAGE, NOTE, VERSE = "author-date", "author-page", "note", "scripture"
LIST = (
    "\n\nWorks Cited\nSmith, Ann. Cold Rivers. Elm Press, 2004.\nLee, Omar. Dry Land. Oak, 2010.\n"
)


def _read(text: str) -> tier16.CitationsV3:
    with ff.measuring("fs3"):
        cd = preprocess(text)[1]
        return tier16.citations_v3(cd.body, cd.full_text)


def _short(text: str) -> list[tuple]:
    return [(c.author, c.named, c.format) for c in _read(text).citations]


# ── The marked papers ────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", sorted(run.KEY))
def test_blind_paper_citations(name):
    got = run.differences(name)
    # "In Marian Teller's novel The Salt Road, ... Isla promises": the older
    # keys call a name with no verb and no bracket a mention, this one a citation.
    mention = ["p1 Teller: Marian Teller's novel The Salt Road", "p1 Teller: Teller"]
    assert len(got["missed"]) == (1 if name.startswith("05") else 0)
    assert all(m in mention for m in got["missed"])
    assert got["added"] == []
    assert got["verbs_added"] == []


# ── Names, brackets, addresses ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, want",
    [
        ("Rivers move (García, 2019). Soil sleeps (Müller & Åberg, 2020, p. 4).",
         [("garcía", False, DATE), ("müller", False, DATE)]),
        ("García (2019) found that rivers move. Åberg (2020) spent a year there.",
         [("garcía", True, DATE), ("åberg", True, DATE)]),
        ("Ice is old (Østergaard 12). It sings (Nguyễn 3).",
         [("østergaard", False, PAGE), ("nguyễn", False, PAGE)]),
        ("Ice is old (de Beauvoir 12).", [("beauvoir", False, PAGE)]),
        ("Ice moves [Smith 88]. She [Smith] wrote [sic] it." + LIST, [("smith", False, PAGE)]),
        ("One website says ice is old (www.icefacts.org/age).", [("icefacts.org", False, PAGE)]),
        # No full stop after the bracket: still two sentences, two citations.
        ("Ice moves (Smith 14) The cold keeps it. Smith says that it sings (15)." + LIST,
         [("smith", False, PAGE), ("smith", True, PAGE)]),
        ("Ice moves (Smith 14) Smith says that it sings (15)." + LIST,
         [("smith", False, PAGE), ("smith", True, PAGE)]),
        # Brackets that cite nothing.
        ("The hall holds a crowd (12 in total). We met later (3 May 1999).", []),
        ("The file (notes.txt) was lost. The score was close (3-2).", []),
        ("We left at noon (12:30). The shop shuts early (8:15).", []),
        ("Isla ran home (Joss saw her) and slept (for 10 hours).", []),
    ],
)  # fmt: skip
def test_brackets(text, want):
    assert _short(text) == want


def test_an_accented_name_is_stripped_from_the_prose_only_under_fs3():
    text = "Rivers move (Åberg, 2019) all year."
    with ff.measuring("fs3"):
        assert "berg" not in preprocess(text)[0]
    with ff.measuring("v1"):
        assert "(Åberg, 2019)" in preprocess(text)[0]


# ── Sources named in the sentence ────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, want",
    [
        ("According to the website Farm Facts Now, hens sleep.", [("now", True, None)]),
        ("The youth group Quiet Streets argues that cars are loud.", [("streets", True, None)]),
        ("A book I read called Sticky Monday says that it leaked.",
         [("sticky monday", True, None)]),
        ("The critic Jane Doe argues that ice is a sign (4).", [("doe", True, PAGE)]),
        ("My uncle Pete said that it leaked. My coach Dana says that ice is slow.", []),
        ("Pete told me that it leaked. Mr. Hale told us that he was late.", []),
        ("Someone like Smith believes that ice moves. Smith's claims about ice are odd." + LIST,
         []),
        ("Smith likes ice. The construction site shows that the town grows." + LIST, []),
        # Verses: a Bible writer whose book the bracket cites, not a speaker.
        ("Luke writes that he had compassion (Luke 10:33). He pays (10:34-35).",
         [("bible", True, VERSE), ("bible", False, VERSE)]),
        ("Jesus said that we should go (Luke 10:37, KJV).", [("bible", False, VERSE)]),
        ("John's gospel says that they do not speak (John 4:9).", [("bible", True, VERSE)]),
        # John was counted until 2026-12-24. The second sentence says he is the
        # writer's friend, so what he says is no source either time.
        ("John says that he is tired. My friend John never says so.", []),
    ],
)  # fmt: skip
def test_named_sources(text, want):
    assert _short(text) == want


def test_pages_of_a_novel_belong_to_its_author_not_to_a_character():
    text = (
        "In Ada Brook's novel The Long Pier, a girl waits for a ship. She counts the gulls (12). "
        '"I am not cold," Wren said. Wren said that the ship was late (30). '
        "Brook shows that waiting is work (44). The critic Paul Ames argues that Wren lies (7)."
    )
    assert _short(text) == [
        ("brook", False, PAGE), ("brook", False, PAGE), ("brook", True, PAGE), ("ames", True, PAGE),
    ]  # fmt: skip


def test_a_listed_title_first_entry_and_a_common_word_in_a_title():
    text = (
        'According to "Late Bells", buses are slow (Moss 3). Today people walk more. '
        "Physics Today says that ice floats.\n\nSources\n"
        '"Late Bells" by Leo Moss, Town News, 2018\nPhysics Today, our magazine\n'
    )
    assert _short(text) == [("moss", True, PAGE), ("today", True, None)]


def test_letters_in_notes_are_the_writers():
    text = (
        "The looms were loud.[1] Her letters show that Reed was tired.[2]\n\nNotes\n"
        "1. Mary Reed to Ann Reed, 3 May 1839, Mill Archive.\n2. Ibid.\n"
    )
    assert _short(text) == [("reed", False, NOTE), ("reed", True, NOTE)]


# ── Reporting verbs ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, verbs",
    [
        ("Smith stayed a year and claimed that ice moves.", ["claim"]),
        ("Smith was careful, and suggested that ice melts.", ["suggest"]),
        ("Smith goes on to argue that ice moves.", ["argue"]),
        ("Smith argues that ice moves and Smith claims that it sings.", ["argue", "claim"]),
        ("One physician has argued that ice heals (Lee 4).", ["argue"]),
        ("One physician has argued that ice heals.", []),
        ("Smith tells readers that ice moves. Smith told a story.", ["tell"]),
        ("We used a website. The site claims that ice moves.", ["claim"]),
        # Not counted until 2026-12-24, when "subject is a source" was settled to
        # take in a pronoun for a source just named (test_habit_rules_fs3_citing_pronouns).
        ("Smith likes ice. She argues that it moves.", ["argue"]),
        # Left out on purpose: a verb with nothing reported.
        ("The writers wanted to break the ice and show the world.", []),
        ("The video showed two ships.", []),
    ],
)
def test_reporting_verbs(text, verbs):
    assert sorted(_read(text + LIST).signal_verbs) == verbs


def test_a_person_quoted_in_a_listed_source_has_a_verb():
    text = 'Gaines wrote, "Any fool can love a dry field" (qtd. in Lee 102).'
    read = _read(text + LIST)
    assert read.signal_verbs == ["write"]
    assert [(c.author, c.named) for c in read.citations] == [("lee", False)]


# ── Ibid. in brackets ────────────────────────────────────────────────────────


def test_ibid_in_brackets_has_the_format_of_the_bracket_it_repeats():
    text = "Ice moves (Smith 45). It cracks (Ibid. 46). Smith adds that it sings (47). Dry (Ibid.)."
    read = _read(text + LIST)
    assert dict(read.formats) == {PAGE: 4}
    # Two of four bracketed citations, the one whose source is named included.
    assert (read.ibid_notes, read.notes) == (2, 4)
    by_date = _read("Ice moves (Smith, 2004). It cracks (Ibid., p. 46)." + LIST)
    assert dict(by_date.formats) == {DATE: 2}


# ── Lists ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, counts",
    [
        ("1. The Pool, 12\n2. The Rink, 14\n3. The Gym, 9\n", (3, 0)),
        ("1. Ann Smith, Cold Rivers, 12\n2. Smith, 14\n3. Lee, 9\n", (0, 0)),  # notes
        ("One, do not hurry. Two, listen to people. Three, be kind.", (0, 3)),
        ("The first problem is space. We measured it. The second problem is money.", (0, 2)),
        ("It is good: first, it is cheap and close, second, it is fun, and third, it is ours.",
         (0, 3)),
        ("Firstly it is cheap. Secondly it is fun.", (0, 2)),
        # Not lists.
        ("One, two, three, go! One day, we left.", (0, 0)),
        ("The first time was fun. The second time was not.", (0, 0)),
        ("The first reason for the war was land.", (0, 0)),
        ("The first reason was land. The second problem was money.", (0, 0)),
        ("She came first, Sam came second, and I came third, which was fine.", (0, 0)),
        ("One reason was money. The other reason was pride.", (0, 0)),
    ],
)  # fmt: skip
def test_lists(text, counts):
    with ff.measuring("fs3"):
        assert tier6.list_item_counts(TextDoc(text)) == counts
