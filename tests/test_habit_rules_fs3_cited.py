"""FEATURE_SET=3: the source and list habits on writing that cites and lists.

Every expected value here was worked out by hand from the definitions in
``validation/habit_answer_key/cited/README.md``; the nine papers' key was
committed before any counter was run on them.
"""

from __future__ import annotations

import json

import pytest

from original.features import feature_flags as ff
from original.features import tier6, tier16
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc
from validation.habit_answer_key.cited import run

pytestmark = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)


def _read(text: str) -> tier16.CitationsV3:
    with ff.measuring("fs3"):
        cd = preprocess(text)[1]
        return tier16.citations_v3(cd.body, cd.full_text)


def _short(text: str) -> list[tuple]:
    return [(c.author, c.named, c.format) for c in _read(text).citations]


def _tier16(text: str) -> dict[str, float]:
    with ff.measuring("fs3"):
        return tier16.extract_tier16(preprocess(text)[1])


def _lists(text: str) -> tuple[int, int]:
    with ff.measuring("fs3"):
        return tier6.list_item_counts(TextDoc(text))


# ── The marked papers ──────────────────────────────────────────────────────────


HELDOUT = run.HERE / "heldout"
HELDOUT_KEY = json.loads((HELDOUT / "key.json").read_text())


@pytest.mark.parametrize(
    "folder, keys, name",
    [(run.HERE, run.KEY, n) for n in sorted(run.KEY)]
    + [(HELDOUT, HELDOUT_KEY, n) for n in sorted(HELDOUT_KEY)],
)
def test_cited_paper_matches_its_key(folder, keys, name):
    key, got = keys[name], run.measure(name, folder)
    assert got["citations"] == run.expected_citations(name, keys)
    assert got["list_items"] == tuple(key["list_items"])
    assert got["notes"] == (key["notes"], key["ibid"])
    # The key's own count, which leaves out "(Rom. 8:38-39)"; until 2026-12-24
    # the counter took the citation in and up to 2 words more were allowed.
    assert got["block_quote_words"] == key["block_quote_words"]
    for code in run.CODES:
        want = run.expected_value(code, name, keys)
        if want is None:
            assert got["values"][code] is None, code
        else:
            assert got["values"][code] == pytest.approx(want, abs=6e-4), code


def test_verb_variety_worked_out_by_hand_from_the_key():
    # mla_sleep: 5 verbs, one each. apa_homework: 9 verbs, two of them twice
    # ("They thought" counts since 2026-12-24, when it was 8). 5 of 9 is 126 draws;
    # a verb used once is in 70 of them, one used twice in 126 - C(7,5) = 105.
    assert run.expected_value("signal_verb_entropy", "mla_sleep") == 1.0
    homework = run.expected_value("signal_verb_entropy", "apa_homework")
    assert homework == pytest.approx((5 * 70 + 2 * 105) / 126 / 5)


# ── What is a citation ───────────────────────────────────────────────────────

DATE, PAGE, NOTE, VERSE = "author-date", "author-page", "note", "scripture"
LIST = (
    "\n\nWorks Cited\nSmith, Ann. Cold Rivers. Elm Press, 2004.\nLee, Omar. Dry Land. Oak, 2010.\n"
)


@pytest.mark.parametrize(
    "text, want",
    [
        # A page alone belongs to the source last named.
        ("Smith argues that rivers move (4). They carry sand (9)." + LIST,
         [("smith", True, PAGE), ("smith", False, PAGE)]),
        ("Lee lived by a river. The river was dry (9)." + LIST, [("lee", False, PAGE)]),
        # Named without a reporting verb, but its bracket is in the sentence.
        ("Lee spent two years on one farm (12-14)." + LIST, [("lee", True, PAGE)]),
        ("In Cold Rivers the ice wins (40)." + LIST, [("smith", True, PAGE)]),
        # A bracket after the full stop belongs to the sentence before it.
        ("Smith likes ice. Rivers freeze from the top. (Smith 7) Then they stop." + LIST,
         [("smith", False, PAGE)]),
        # Two sources in one bracket are two; one source twice is one.
        ("Rivers freeze (Smith 7; Lee 9)." + LIST, [("smith", False, PAGE), ("lee", False, PAGE)]),
        ("Rivers freeze (Smith 7) and thaw (Smith 8)." + LIST, [("smith", False, PAGE)]),
        # A quotation with a full stop inside is one sentence.
        ('Smith writes, "The ice came. It stayed all year" (31).' + LIST, [("smith", True, PAGE)]),
        ("Smith (2004) spent a year there." + LIST, [("smith", True, DATE)]),
        ("Rivers freeze (Smith, Lee, & Park, 2004, pp. 3-4).", [("smith", False, DATE)]),
        ("Rain fell (National Weather Office, 2019).", [("office", False, DATE)]),
        ("Romans 5:8 says that God loves sinners.", [("bible", True, VERSE)]),
        ("Paul says in Romans 5:8 that God loves sinners.", [("bible", True, VERSE)]),
        # Act, scene and line point to the play, never to the critic just
        # named; with no play in the list they still share one source.
        ("The king is afraid (3.1.56-60)." + LIST, [("the play", False, VERSE)]),
        ("In Dry Land the king hides. Smith notes that he is afraid (7). He runs (3.1.56)." + LIST,
         [("smith", True, PAGE), ("lee", False, VERSE)]),
        ("They had no windows (Smith pg. 12). Pay went up (pg. 77)." + LIST,
         [("smith", False, PAGE), ("smith", False, PAGE)]),
        ("Smith thinks so. Smith thinks hard." + LIST, [("smith", True, None)]),
        ("As shown by Lee, soil dries fast." + LIST, [("lee", True, None)]),
        # Tempting places that are not citations.
        ("Smith wrote a book. We sold twelve (12)." + LIST, []),
        ("Smith wrote a book. The seniors (28) won the game." + LIST, []),
        ("The moon landing (Apollo 11) was in July (1969)." + LIST, []),
        ("Cold Rivers is a good book, and Smith was kind." + LIST, []),
        ("Rivers was tired. Rivers thinks that the ice is alive." + LIST, []),
        ("Mrs. Lind said that Tuesday is open.", []),
        ("This essay argues that rivers matter (see Figure 2)." + LIST, []),
        ("God says that we are his.", []),
    ],
)  # fmt: skip
def test_citations_in_short_texts(text, want):
    assert _short(text) == want


def test_a_verb_inside_the_quotation_is_the_sources_own():
    text = 'Lee writes, "Smith claims that the ice will last" (3).' + LIST
    assert [(c.author, c.verb) for c in _read(text).citations] == [("lee", "write")]


def test_a_numbered_list_with_years_is_not_notes():
    text = (
        "Causes of the war:\n1. The Stamp Act of 1765\n2. The Tea Act of 1773\n3. The port bill\n"
    )
    assert _read(text).notes == 0
    assert _lists(text) == (3, 0)


def test_a_single_footnote_and_one_after_a_year():
    text = (
        "The canal opened in 1826.1 Boats came at once and the town grew.\n\n"
        "Notes\n1. Agnes Thorley, Wexcombe Water (Bristol: Quayside, 1988), 14.\n"
    )
    assert _short(text) == [("thorley", False, NOTE)]


# ── Verb strength (Thompson and Ye 1991; Hyland 2002) ────────────────────────


@pytest.mark.parametrize(
    "said, level",
    [
        ("shows that", 1), ("acknowledges that", 1), ("points out that", 1), ("found that", 1),
        ("proves that", 1), ("argues that", 0.5), ("claims that", 0.5), ("says that", 0.5),
        ("does not show that", 0.5), ("suggests that", 0), ("believes that", 0),
        ("implied that", 0),
    ],
)  # fmt: skip
def test_verb_strength(said, level):
    (cite,) = _read(f"Smith {said} rivers move." + LIST).citations
    assert cite.strength == level


def test_strength_and_variety_of_five_verbs():
    text = (
        "Smith shows that ice moves. Lee shows that soil dries. Smith argues that ice sings. "
        "Lee suggests that soil sleeps. Smith believes that ice dreams." + LIST
    )
    got = _tier16(text)
    assert got["signal_verb_assertiveness"] == pytest.approx((1 + 1 + 0.5 + 0 + 0) / 5)
    # Four different verbs among five (entropy in bits until 2026-12-24).
    assert got["signal_verb_entropy"] == pytest.approx(4 / 5)


# ── Shares do not follow length or the number of citations ───────────────────


def test_paraphrase_share_ignores_length():
    text = 'Ice moves (Smith 1). Soil dries (Lee 2). "The ice is very old" (Smith 3).'
    longer = text + " Nobody at school had ever told me that." * 30
    assert _tier16(text + LIST)["paraphrase_density"] == pytest.approx(2 / 3)
    assert _tier16(longer + LIST)["paraphrase_density"] == pytest.approx(2 / 3)


def test_a_quoted_title_is_not_a_quotation():
    text = (
        'In "The Road Not Taken," Smith argues that roads are alike. Ice moves (Smith 1). '
        "Soil dries (Lee 2)." + LIST
    )
    assert _tier16(text)["paraphrase_density"] == 1.0


def test_same_source_does_not_rise_with_the_number_of_citations():
    # Half Smith, half Lee: the chance that two share a source tends to 1/2,
    # where the share of repeats went from 0.5 to 0.9.
    once = "Ice moves (Smith 1). Soil dries (Lee 2). "
    four = _tier16(once * 2 + LIST)["source_loyalty_index"]
    twenty = _tier16(once * 10 + LIST)["source_loyalty_index"]
    assert four == pytest.approx(2 * 2 / (4 * 3))
    assert twenty == pytest.approx(2 * 10 * 9 / (20 * 19))


# ── Ibid. ────────────────────────────────────────────────────────────────────


def test_ibid_in_brackets_is_a_share_of_the_brackets():
    text = "Ice moves (Smith 45). It cracks (Ibid., 46). It sings (Ibid.). Soil dries (Lee 3)."
    read = _read(text + LIST)
    assert (read.ibid_notes, read.notes) == (2, 4)
    assert [c.author for c in read.citations] == ["smith", "smith", "smith", "lee"]


def test_a_numbered_list_of_sources_is_not_notes():
    text = (
        "Ice moves.[1] Soil dries.[2]\n\nReferences\n"
        "[1] Smith, A. Ice, 2004, p. 3.\n[2] Lee, O. Soil.\n"
    )
    read = _read(text)
    assert read.notes == 0
    assert [c.author for c in read.citations] == ["smith", "lee"]


# ── Block quotations ─────────────────────────────────────────────────────────

QUOTE = (
    "It is for us the living rather to be dedicated here to the unfinished work which they who "
    "fought here have thus far so nobly advanced and it is rather for us to be here dedicated to "
    "the great task remaining before us that they gave."
)  # 46 words
OWN = "The speech is short, and every word in it was picked with care by a tired man."


@pytest.mark.parametrize(
    "text, words",
    [
        (f"{OWN}\n\nLincoln ends:\n\n    {QUOTE}\n\n{OWN}\n", 46),  # one long line, indented
        (f"{OWN}\n\nLincoln ends:\n\n> {QUOTE}\n\n{OWN}\n", 46),
        # The indent is lost in a paste; the colon and "stop, then bracket" are
        # not. The citation is not counted (it was until 2026-12-24: 48).
        (f"{OWN}\n\nLincoln ends:\n\n{QUOTE} (Smith 2)\n\n{OWN}\n", 46),
        (f"{OWN}\n\nLincoln ends:\n\n{QUOTE}\n\n{OWN}\n", 0),  # nothing marks it as quoted
        # Every paragraph starts with a tab: that is layout, not quotation.
        (f"Title\n\n\t{OWN * 2}\n\n\t{QUOTE} (Smith 2)\n\n\t{OWN * 2}\n", 0),
        (f'{OWN}\n\n"{QUOTE}"\n\n{OWN}\n', 0),  # a speech in a story
    ],
)
def test_block_quotation_words(text, words):
    assert _read(text).block_quote_words == words


# ── Lists ────────────────────────────────────────────────────────────────────

SHORT_DASH, ROUND, SQUARE = "\u2013", "\u25cf", "\u25a0"


@pytest.mark.parametrize(
    "text, counts",
    [
        ("Bring:\no a rag\no a brush\no a bucket\n", (3, 0)),
        ("Bring:\no\ta rag\no\ta brush\n", (2, 0)),
        (f"Bring:\n{SHORT_DASH} a rag\n{SHORT_DASH} a brush\n", (2, 0)),
        (f"Bring:\n{ROUND} a rag\n{ROUND} a brush\n", (2, 0)),
        (f"Bring:\n{SQUARE} a rag\n{SQUARE} a brush\n", (2, 0)),
        ("Bring:\n(1) a rag\n(2) a brush\n", (2, 0)),
        ("Bring:\nA. a rag\nB. a brush\n", (2, 0)),
        ("To begin with, it is cheap. Next, it is fun. Last, it is ours.", (0, 3)),
        ("First of all, it is cheap. Lastly, it is fun.", (0, 2)),
        # Not lists.
        ("O say can you see\nor not\n", (0, 0)),
        (f"{SHORT_DASH} Abraham Lincoln\n", (0, 0)),
        ("He read chapter\n12. Then he slept until\n40. That was his age.\n", (0, 0)),
        ("Next, we drove to the lake. Finally, we swam.", (0, 0)),  # a story in order
        ("The first time we met was the second Monday. At last, he spoke.", (0, 0)),
        ("1. Ann Smith, Ice (London: Elm, 2004), 4.\n2. Ibid., 9.\n", (0, 0)),  # footnotes
    ],
)
def test_list_items(text, counts):
    assert _lists(text) == counts


# ── v1 is untouched ──────────────────────────────────────────────────────────


def test_v1_reads_none_of_this():
    text = (run.HERE / "mla_sleep.txt").read_text()
    with ff.measuring("v1"):
        prose, cd = preprocess(text)
        got = tier16.extract_tier16(cd)
        assert tier16.citation_opportunities(cd) == {}
        assert tier6.list_marker_preference(TextDoc("o a rag\no a brush\n")) == 0.0
    # v1: no "Name (word) verb" but five "Rowan argues"-type phrases, 0 brackets with a year.
    assert got["source_loyalty_index"] == 0.5
    assert got["paraphrase_density"] == pytest.approx(
        cd.paraphrase_marker_count / cd.prose_word_count * 100
    )


def test_idem_is_ibid_and_an_explaining_note_names_no_source():
    text = (
        "Rain fell for a week.[1] The river rose fast.[2] The mill was lost.[3]\n\nNotes\n"
        "[1] Ann Smith, Cold Rivers (Elm Press, 2004), 12.\n"
        "[2] Idem, page 181.\n"
        "[3] The same idea, in other words, is held by many."
    )
    found = _read(text)
    assert (found.notes, found.ibid_notes) == (3, 1)
    assert [c.author for c in found.citations] == ["smith", "smith", None]
