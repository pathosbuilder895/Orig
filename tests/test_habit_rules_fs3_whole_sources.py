"""FEATURE_SET=3 rules for the whole-paper source and distribution habits.

tier16 (citation habits) and tier7 (distribution habits): each fixed false
positive is not counted under fs3, each fixed miss is, the hand-worked value
of every student-style fixture paper is what the engine returns, and v1 / fs2
are byte-identical.

The dev corpus has almost no citations, so the citation habits are checked on
the short fixture papers below (MLA, APA, Chicago notes with Ibid., a block
quotation, scripture references, a story with dialogue). The value each habit
should take was worked out by hand and is written next to each assertion.
The independent reference (validation/habit_accuracy/reference_sources.py) is
run on the same papers where its units match the engine's; where it disagrees
with the hand value the test is an expected failure naming the reference's
fault.
"""

from __future__ import annotations

import math

import pytest

from original.features import feature_flags as ff
from original.features import preprocess as pp
from original.features import tier7, tier16
from original.features.tier1 import TextDoc
from validation.habit_accuracy import reference_sources as ref

needs_spacy = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)

# ── Fixture papers ───────────────────────────────────────────────────────────
MLA = (
    "Sleep and Learning\n"
    "\n"
    "Many students treat sleep as optional. According to Walker, a tired "
    "brain cannot store new facts (45). As Carskadon notes, teenagers are "
    "biologically wired to fall asleep late (112). This pattern makes "
    "early classes hard for them.\n"
    "\n"
    "Walker argues that even one short night lowers test scores (78). "
    "Schools have begun to notice this problem. Some districts moved the "
    "first bell to nine o'clock. Results came quickly in those towns. "
    "Walker found that grades rose within a year (80).\n"
    "\n"
    "Critics disagree. Owens suggests that later bells only shift the "
    "problem, because students stay up later (23). Still, Carskadon "
    "observed that teenagers in later-start schools slept more "
    '("Adolescent Sleep" 15).\n'
    "\n"
    "Works Cited\n"
    "Carskadon, Mary. Adolescent Sleep. Cambridge UP, 2002.\n"
    'Owens, Judith. "Insufficient Sleep." Pediatrics, 2014.\n'
    "Walker, Matthew. Why We Sleep. Scribner, 2017.\n"
)

APA = (
    "Screen Time and Attention\n"
    "\n"
    "Researchers have studied screens for decades. Short videos may train "
    "the brain to expect fast rewards (Lee & Park, 2019). Long reading "
    "sessions become harder as a result (Garcia, 2020, p. 14).\n"
    "\n"
    "Garcia (2020) found that students who read on paper remembered more. "
    "Lee and Park (2019) argue that the medium itself shapes attention. A "
    "later study by Nolan (2021) confirms that pattern for younger "
    "children.\n"
    "\n"
    "Not every study agrees. Some found no effect at all (Brooks, 2018; "
    "Nolan, 2021). Parents should still set limits (Garcia, 2020).\n"
    "\n"
    "References\n"
    "Brooks, A. (2018). Screens and focus. Journal of Youth, 4, 10-22.\n"
    "Garcia, M. (2020). Paper or pixels. Reading Quarterly, 12, 1-30.\n"
    "Lee, J., & Park, S. (2019). Fast rewards. Mind, 3, 5-9.\n"
    "Nolan, R. (2021). Children and screens. Child Studies, 8, 40-51.\n"
)

CHICAGO = (
    "The Printing Press and the Reformation\n"
    "\n"
    "The printing press spread new ideas quickly.1 Luther's pamphlets "
    "reached every town within weeks.2 Printers sold thousands of copies "
    "of a single sermon.3\n"
    "\n"
    "Scholars still debate how much the press mattered. Eisenstein called "
    "it an agent of change.4 Others think the preachers mattered more than "
    "the printers.5\n"
    "\n"
    "The evidence from sales records supports Eisenstein. Printers kept "
    "careful books of what they sold and to whom they sold it, and those "
    "books survive.6\n"
    "\n"
    "Notes\n"
    "1. Elizabeth Eisenstein, The Printing Revolution (Cambridge: "
    "Cambridge University Press, 1983), 145.\n"
    "2. Ibid., 150.\n"
    "3. Andrew Pettegree, Brand Luther (New York: Penguin, 2015), 23.\n"
    "4. Eisenstein, Printing Revolution, 160.\n"
    "5. Ibid., 162.\n"
    "6. Ibid.\n"
)

BLOCK = (
    "Lincoln at Gettysburg\n"
    "\n"
    "Lincoln opened with a reference to the nation's founding. In the "
    "closing passage he turned the dead into a charge for the living:\n"
    "\n"
    "    It is rather for us to be here dedicated to the great task "
    "remaining\n"
    "    before us, that from these honored dead we take increased "
    "devotion to\n"
    "    that cause for which they gave the last full measure of devotion, "
    "that\n"
    "    we here highly resolve that these dead shall not have died in "
    "vain.\n"
    "    (Lincoln 2)\n"
    "\n"
    "The sentence piles clause on clause. White argues that this rhythm "
    "made the speech easy to remember (White 104). The speech is short, "
    "but its last sentence is long.\n"
)

STORY = (
    "The Visit\n"
    "\n"
    'Grandma met us at the door. She hugged each of us and said, "Come in, '
    "come in, the kettle is already on the stove and I have made the lemon "
    "cake you liked so much last summer, the one with the thick white "
    "icing that your brother kept stealing from the plate when he thought "
    'I was not looking at him." We laughed and went inside.\n'
    "\n"
    "The kitchen smelled of lemons. It seems to me there is no better "
    "smell in the world. This shows how much she cared. We stayed until "
    "dark, and on the drive home nobody said a word.\n"
)

FALSEPOS = (
    "Old Law\n"
    "\n"
    "The duties were laid according to law, and paid according to their "
    "means. Entered, according to Act of Congress, in the year 1845. "
    "Following a long day, the clerks went home. So long as you show a "
    "determination to pay, the officers will wait.\n"
    "\n"
    "In 1776 the colonies had 20,000 men under arms.12 The numbers grew. "
    "It suggests at first a kind of order. This shows that the clerks were "
    "honest.\n"
)

SEMINARY = (
    "Grace in Romans\n"
    "\n"
    "Paul's argument about grace begins with the problem of sin. All have "
    "sinned and fall short of the glory of God (Rom. 3:23). Augustine "
    "argued that grace comes before every good act. Calvin insisted that "
    "the will is bound until grace frees it.\n"
    "\n"
    "The gift is free (Rom. 6:23). Barth maintained that grace is God's "
    "own act, not a thing given. Augustine wrote that the will is healed, "
    "not destroyed, by grace. Calvin concluded that faith itself is a gift "
    "(Eph. 2:8).\n"
)

LOYAL = (
    "Two Views of Courage\n"
    "\n"
    "Aristotle describes courage as a mean between fear and boldness "
    "(Aristotle 1115a). The coward fears too much (Aristotle 1115b). The "
    "reckless man fears too little (Aristotle 1115b).\n"
    "\n"
    "Aquinas follows him closely (Aquinas 123). Courage, for both, is a "
    "habit formed by practice (Aristotle 1103a). Modern writers rarely use "
    "this frame (Miller 8).\n"
    "\n"
    "Works Cited\n"
    "Aquinas, Thomas. Summa Theologiae.\n"
    "Aristotle. Nicomachean Ethics.\n"
    "Miller, William. The Mystery of Courage. Harvard UP, 2000.\n"
)

BUNCHED = (
    "Why Bees Matter\n"
    "\n"
    "Bees pollinate about a third of the food crops people eat (Klein et "
    "al., 2007). Their numbers have fallen sharply in North America since "
    "the nineties (Potts, 2010). Pesticides explain part of that decline "
    "(Goulson, 2015).\n"
    "\n"
    "Gardeners can help in small ways. Planting flowers that bloom at "
    "different times of year gives bees food from spring until the first "
    "frost arrives.\n"
    "\n"
    "Cities can help too. A roof garden or a strip of wildflowers along a "
    "road can feed a hive that lives far from any farm or field.\n"
)


# ── Helpers ──────────────────────────────────────────────────────────────────


def _cd(text: str, attach: bool = True):
    """Citation data as the pipeline builds it, with the body and the whole
    text attached as preprocess must attach them under FEATURE_SET=3."""
    prose, cd = pp.preprocess(text)
    if attach:
        cd.body = pp._body(text)
        cd.full_text = text
    return prose, cd


def _tier16(text: str, measurement: str = "fs3", attach: bool = True) -> dict[str, float]:
    with ff.measuring(measurement):
        _, cd = _cd(text, attach)
        return tier16.extract_tier16(cd)


def _cites(text: str):
    with ff.measuring("fs3"):
        return tier16.citations_v3(pp._body(text), text)


def _tier7(text: str, measurement: str = "fs3") -> dict[str, float]:
    with ff.measuring(measurement):
        prose, _ = pp.preprocess(text)
        return tier7.extract_tier7(TextDoc(prose))


# ── Hand-worked values for every fixture paper (FEATURE_SET=3) ───────────────
#
# 2026-12-24: four values changed with the definitions the owner approved on
# 2026-12-18 (definition registry), so their hand values were worked out again:
# verb strength on the published three levels (fact 1, statement 0.5, guess 0)
# instead of an invented table; same source as Simpson's index instead of the
# share of repeats; position as named in the sentence or not instead of
# start, middle and end; paraphrase as a share of the crediting sentences
# instead of a rate per 100 words.
#
# Three more changed the same day, second round: verb variety is the expected
# number of different verbs in 5 drawn at random, / 5, instead of entropy in
# bits; position is turned round (named in the sentence 1, not 0); a block
# quotation is counted without its own citation.
#
# Neutral values mean "nothing to measure" (needs the opportunity mask):
# entropy 0.0 and assertiveness 0.5 below 5 signal verbs, loyalty 0.5 below 3
# named citations, position 0.5 below 3 citations, density CV 0.0 below 3
# citations or 3 paragraphs, paraphrase 0.0 below 3 crediting sentences, ibid
# 0.0 below 3 notes.

HAND = {
    # MLA. Signal phrases: According to Walker / As Carskadon notes / Walker
    # argues / Walker found / Owens suggests / Carskadon observed; each page
    # "(45)" is the same citation as its signal phrase. 6 citations, all at
    # the start of their sentence, 2 per paragraph.
    "MLA": {
        "signal_verb_entropy": 1.0,  # note argue find suggest observe: 5 different in 5
        "signal_verb_assertiveness": (0.5 + 0.5 + 1 + 0 + 0.5) / 5,
        "source_loyalty_index": (3 * 2 + 2 * 1) / (6 * 5),  # walker x3, carskadon x2, owens
        "block_quote_rate": 0.0,
        "citation_density_cv": 0.0,  # 2, 2, 2
        "ibid_usage_rate": 0.0,  # no notes: neutral
        "citation_position_pref": 1.0,
        "paraphrase_density": 6 / 6,  # 6 crediting sentences, no quotation
    },
    # APA. (Lee & Park, 2019) end; (Garcia, 2020, p. 14) end; Garcia (2020)
    # found / Lee and Park (2019) argue / a study by Nolan (2021) confirms,
    # start; (Brooks, 2018; Nolan, 2021) two citations, end; (Garcia, 2020) end.
    "APA": {
        "signal_verb_entropy": 0.0,  # 3 signal verbs: under 5, neutral
        "signal_verb_assertiveness": 0.5,
        "source_loyalty_index": (3 * 2 + 2 + 2) / (8 * 7),  # garcia x3, lee x2, nolan x2, brooks
        "block_quote_rate": 0.0,
        "citation_density_cv": math.sqrt(((2 - 8 / 3) ** 2 + 2 * (3 - 8 / 3) ** 2) / 3) / (8 / 3),
        "ibid_usage_rate": 0.0,
        "citation_position_pref": 3 / 8,  # three named, five in brackets only
        "paraphrase_density": 7 / 7,
    },
    # Chicago notes 1-6: Eisenstein; Ibid.; Pettegree; Eisenstein (short
    # form); Ibid.; Ibid. Every note number follows the full stop.
    "CHICAGO": {
        "signal_verb_entropy": 0.0,
        "signal_verb_assertiveness": 0.5,
        "source_loyalty_index": 5 * 4 / (6 * 5),  # eisenstein x5, pettegree
        "block_quote_rate": 0.0,
        "citation_density_cv": math.sqrt(((3 - 2) ** 2 + 0 + (1 - 2) ** 2) / 3) / 2,  # 3, 2, 1
        "ibid_usage_rate": 3 / 6,
        "citation_position_pref": 1 / 6,  # "Eisenstein called it ...4" names its source
        "paraphrase_density": 6 / 6,
    },
    # An indented 4-line quotation of 52 words (its "(Lincoln 2)" left out),
    # introduced by a colon; then "White argues that ... (White 104)".
    "BLOCK": {
        "signal_verb_entropy": 0.0,
        "signal_verb_assertiveness": 0.5,
        "source_loyalty_index": 0.5,  # 2 named citations: neutral
        "block_quote_rate": 52 / (53 + 52) * 1000,
        "citation_density_cv": 0.0,  # 2 citations: neutral
        "ibid_usage_rate": 0.0,
        "citation_position_pref": 0.5,  # 2 citations: neutral
        "paraphrase_density": 0.0,  # 2 crediting sentences: neutral
    },
    # A story: one long line of dialogue, no sources. Nothing is a citation
    # and the dialogue is not a block quotation.
    "STORY": {
        "signal_verb_entropy": 0.0,
        "signal_verb_assertiveness": 0.5,
        "source_loyalty_index": 0.5,
        "block_quote_rate": 0.0,
        "citation_density_cv": 0.0,
        "ibid_usage_rate": 0.0,
        "citation_position_pref": 0.5,
        "paraphrase_density": 0.0,
    },
    # Every v1 false positive in one paper: nothing is a citation.
    "FALSEPOS": {
        "signal_verb_entropy": 0.0,
        "signal_verb_assertiveness": 0.5,
        "source_loyalty_index": 0.5,
        "block_quote_rate": 0.0,
        "citation_density_cv": 0.0,
        "ibid_usage_rate": 0.0,
        "citation_position_pref": 0.5,
        "paraphrase_density": 0.0,
    },
    # Seminary: three scripture references (end) and five past-tense signal
    # phrases (start): argued, insisted, maintained, wrote, concluded.
    "SEMINARY": {
        "signal_verb_entropy": 1.0,  # 5 different in 5
        "signal_verb_assertiveness": 0.5,  # five statements of the source's own
        "source_loyalty_index": (3 * 2 + 2 + 2)
        / (8 * 7),  # bible x3, augustine x2, calvin x2, barth
        "block_quote_rate": 0.0,
        "citation_density_cv": 0.0,  # 2 paragraphs: neutral
        "ibid_usage_rate": 0.0,
        "citation_position_pref": 5 / 8,
        "paraphrase_density": 7 / 7,
    },
    # MLA, one author returned to: Aristotle x4, Aquinas, Miller. Two sentences
    # name the source of their bracket (Aristotle describes, Aquinas follows).
    "LOYAL": {
        "signal_verb_entropy": 0.0,
        "signal_verb_assertiveness": 0.5,
        "source_loyalty_index": 4 * 3 / (6 * 5),
        "block_quote_rate": 0.0,
        "citation_density_cv": 0.0,  # 2 paragraphs: neutral
        "ibid_usage_rate": 0.0,
        "citation_position_pref": 2 / 6,
        "paraphrase_density": 6 / 6,
    },
    # All three citations in the first of three paragraphs.
    "BUNCHED": {
        "signal_verb_entropy": 0.0,
        "signal_verb_assertiveness": 0.5,
        "source_loyalty_index": 0.0,  # three different authors
        "block_quote_rate": 0.0,
        "citation_density_cv": math.sqrt(2),  # 3, 0, 0
        "ibid_usage_rate": 0.0,
        "citation_position_pref": 0.0,
        "paraphrase_density": 3 / 3,
    },
}
FIXTURES = {name: globals()[name] for name in HAND}


@needs_spacy
@pytest.mark.parametrize("name", sorted(HAND))
def test_fs3_fixture_values_match_hand_count(name):
    got = _tier16(FIXTURES[name])
    for code, want in HAND[name].items():
        assert got[code] == pytest.approx(want, abs=1e-9), (name, code, got[code], want)


@needs_spacy
@pytest.mark.parametrize("name", sorted(HAND))
def test_fs3_values_inside_norm_bounds_or_documented(name):
    from original.constants import NORM_BOUNDS

    got = _tier16(FIXTURES[name])
    for code, value in got.items():
        lo, hi = NORM_BOUNDS[code]
        if code in ("block_quote_rate", "ibid_usage_rate"):
            # Known: a heavy quoter passes 200 per 1000 words and an
            # Ibid.-heavy paper passes 0.4; they clip at the top of their
            # bounds (reported, bounds not changed).
            assert value >= lo
        else:
            assert lo <= value <= hi, (name, code, value)


# ── The reference on the same papers (same units only) ───────────────────────

_REFERENCE_FAULTS = {
    ("MLA", "signal_verb_entropy"): "reference drops the verb of 'As Carskadon notes'",
    (
        "MLA",
        "source_loyalty_index",
    ): "reference takes the title in '(\"Adolescent Sleep\" 15)' as an author",
    ("APA", "source_loyalty_index"): (
        "reference misses 'Lee and Park (2019) argue', counts '(2019)' as a citation and "
        "reads '(Brooks, 2018; Nolan, 2021)' as one"
    ),
    (
        "LOYAL",
        "source_loyalty_index",
    ): "reference counts 'Aristotle describes ... (Aristotle 1115a)' twice",
    (
        "SEMINARY",
        "source_loyalty_index",
    ): "reference splits '(Rom. 3:23)' at 'Rom.' and loses scripture",
    ("APA", "signal_verb_entropy"): "reference reads 2 verbs, the engine needs 5 to read entropy",
    ("CHICAGO", "source_loyalty_index"): "reference has no author for a note number",
    ("BLOCK", "source_loyalty_index"): "reference counts 'White argues ... (White 104)' twice",
}


@pytest.mark.parametrize(
    "name,code",
    [
        (n, c)
        for n in sorted(HAND)
        for c in ("signal_verb_entropy", "source_loyalty_index", "ibid_usage_rate")
    ],
)
def test_reference_on_fixture_papers(name, code):
    """The reference's reading where it returns one in the engine's units.
    None (its abstention) counts as agreeing with a neutral hand value."""
    got = ref.REFERENCES[code]["fn"](FIXTURES[name])
    want = HAND[name][code]
    if code == "signal_verb_entropy":
        # The reference still reads entropy in bits, the engine's unit until
        # 2026-12-24: 5 different verbs in 5 are log2(5) there and 1.0 here.
        want = {0.0: 0.0, 1.0: math.log2(5)}[want]
    neutral = {"signal_verb_entropy": 0.0, "source_loyalty_index": 0.5, "ibid_usage_rate": 0.0}
    agrees = want == neutral[code] if got is None else got == pytest.approx(want, abs=1e-9)
    if (name, code) in _REFERENCE_FAULTS:
        # A documented fault of the reference (not of the engine): it still
        # disagrees with the hand count, for the reason given.
        assert not agrees, _REFERENCE_FAULTS[(name, code)]
        return
    assert agrees, (got, want)


# ── False positives fixed (v1 counted them) ──────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "sentence",
    [
        "It seems to me there is no maxim for a noble life.",
        "It suggests at first a radiance of some kind.",
        "This shows that the two men need each other.",
        "It asserts that the moral corruption is complete.",
        "The duties were laid according to law, and paid according to their means.",
        "Entered, according to Act of Congress, in the year 1845.",
        "Following a long day, we slept.",
        "According to the rules, we lost.",
        "So long as you show a determination to pay, the officers will wait.",
        "“I see,” said Archie, beginning to get the run of the plot.",
        "Courtesy is said to be love in little things.",
        "Archie found Lord Seacliff seated on his bed.",
        "The sacraments are administered according to the Gospel.",
    ],
)
def test_fs3_not_a_citation(sentence):
    assert _cites(sentence + "\n").citations == []


@needs_spacy
def test_fs3_character_in_novel_is_not_a_source_when_works_cited_lists_the_author():
    text = (
        "Candy explains that he is afraid of being left alone. Steinbeck argues that "
        "loneliness shapes every man on the ranch (Steinbeck 51).\n\n"
        "Works Cited\nSteinbeck, John. Of Mice and Men. Penguin, 1993.\n"
    )
    found = _cites(text).citations
    assert [(c.author, c.verb) for c in found] == [("steinbeck", "argue")]


def test_fs3_numbers_are_not_note_numbers():
    text = (
        "In 1776 the colonies had 20,000 men under arms.12 Read John 3:16 and Psalm 23 "
        "again. The vote was 52-48.\n"
    )
    # "John 3:16" names a verse, so it is a Bible citation (approved families,
    # 2026-12-18; tier6 always counted it); no number is a note.
    assert [c.kind for c in _cites(text).citations] == ["scripture"]


def test_fs3_note_numbers_need_a_running_sequence():
    assert tier16._note_markers("He left.7 Then she came.") == []
    assert [n for *_, n in tier16._note_markers("One.1 Two.2 Three.3")] == [1, 2, 3]


def test_fs3_dialogue_is_not_a_block_quotation():
    with ff.measuring("fs3"):
        assert tier16.citations_v3(pp._body(STORY), STORY).block_quote_words == 0
    assert _tier16(STORY, "v1")["block_quote_rate"] > 800  # v1 counted it


def test_fs3_table_rows_are_not_notes():
    text = "Population by year.\n\n90 |    | 29,886\n80 |    | 23,638\n70 |    | 17,785\n"
    assert tier16._source_list(text)[1] == []


# ── Misses fixed (v1 did not count them) ─────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "sentence,author,verb",
    [
        ("In the words of Lincoln, a house divided cannot stand.", "lincoln", None),
        ("As Smith argues, sleep matters.", "smith", "argue"),
        ("Following Calvin, I argue that grace comes first.", "calvin", None),
        ("Smith (2019) found that sleep matters.", "smith", "find"),
        ("Augustine argued that grace comes before every good act.", "augustine", "argue"),
        ("Garcia and Lee argue that screens shape attention.", "garcia", "argue"),
        ("Paul says that we have peace with God.", "paul", "say"),
        ("A later study by Nolan confirms this pattern.", "nolan", "confirm"),
        ("Critics have argued that such an account is too narrow.", None, "argue"),
    ],
)
def test_fs3_signal_phrase_counted(sentence, author, verb):
    found = _cites(sentence + "\n").citations
    assert [(c.kind, c.author, c.verb) for c in found] == [("narrative", author, verb)]


def test_fs3_ibid_read_from_notes_section():
    # v1 never saw the notes (they are cut before measuring): always 0.0.
    assert _tier16(CHICAGO, "v1")["ibid_usage_rate"] == 0.0
    assert _tier16(CHICAGO)["ibid_usage_rate"] == pytest.approx(0.5)


def test_fs3_bracketed_citations_read_zero():
    """v1 measured characters, so '... (Smith, 2010).' read about 0.8, never 1.
    BUNCHED has every source in brackets only (LOYAL names two of its own): 0
    since 2026-12-24, when the habit became the share named in the sentence."""
    assert _tier16(BUNCHED)["citation_position_pref"] == 0.0
    assert _tier16(BUNCHED, "v1")["citation_position_pref"] < 0.95


# ── Fallbacks and opportunity counts ─────────────────────────────────────────


def test_preprocess_attaches_the_body_only_under_fs3():
    """preprocess hands tier16 the body and whole text under FEATURE_SET=3
    only; under v1 the citation data carries no text, as before."""
    from original.features.preprocess import preprocess

    with ff.measuring("fs3"):
        _, cd = preprocess(MLA)
        assert cd.full_text == MLA and cd.body
    with ff.measuring("v1"):
        _, cd = preprocess(MLA)
        assert not hasattr(cd, "body") and not hasattr(cd, "full_text")


@needs_spacy
def test_fs3_opportunity_counts():
    with ff.measuring("fs3"):
        _, cd = _cd(MLA)
        assert tier16.citation_opportunities(cd) == {
            "signal_verb_entropy": 5,
            "signal_verb_assertiveness": 5,
            "source_loyalty_index": 6,
            "citation_position_pref": 6,
            "citation_density_cv": 6,
            "paraphrase_density": 6,
            "ibid_usage_rate": 0,
        }
        _, cd = _cd(STORY)
        assert set(tier16.citation_opportunities(cd).values()) == {0}
    with ff.measuring("v1"):
        _, cd = _cd(MLA)
        assert tier16.citation_opportunities(cd) == {}


# ── v1 and fs2 unchanged ─────────────────────────────────────────────────────

# Values from the modules before this change (git HEAD), v1.
_V1_MLA = {
    "burstiness": 1.2293510324483774,
    "perplexity_proxy": 12.09464635394493,
    "repetition_gap_entropy": 3.459431618637298,
    "transition_predictability": 0.09063887035549656,
    "vocabulary_introduction_rate": 0.5738095238095238,
    "filler_hedge_cluster_rate": 0.0,
    "signal_verb_entropy": 1.584962500721156,
    "signal_verb_assertiveness": 0.48333333333333334,
    "source_loyalty_index": 0.5,
    "block_quote_rate": 0.0,
    "citation_density_cv": 0.0,
    "ibid_usage_rate": 0.0,
    "citation_position_pref": 0.5,
    "paraphrase_density": 0.8928571428571428,
}
_V1_CHICAGO = {
    "burstiness": 1.3525641025641026,
    "repetition_gap_entropy": 3.121928094887362,
    "transition_predictability": 0.16586967606067524,
    "citation_density_cv": 0.7453559924999299,
    "citation_position_pref": 0.596541860201654,
}


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_byte_identical(measurement):
    got = {**_tier7(MLA, measurement), **_tier16(MLA, measurement)}
    if measurement == "v1":
        assert got == _V1_MLA
    got = {**_tier7(CHICAGO, measurement), **_tier16(CHICAGO, measurement)}
    for code, want in _V1_CHICAGO.items():
        assert got[code] == want


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
@pytest.mark.parametrize("name", sorted(HAND))
def test_v1_and_fs2_ignore_attached_body(measurement, name):
    text = FIXTURES[name]
    assert _tier16(text, measurement, attach=True) == _tier16(text, measurement, attach=False)


# ── tier7 under FEATURE_SET=3 ────────────────────────────────────────────────

_WORDS = (
    "river stone garden window letter market winter summer forest silver harbor "
    "candle meadow thunder pocket ladder button kettle saddle bridge orchard lantern "
    "pillow basket feather mirror blanket cabinet hammer engine valley canyon"
).split()


def _sentences(lengths: list[int]) -> str:
    out = []
    for i, n in enumerate(lengths):
        words = [_WORDS[(i + j) % len(_WORDS)] for j in range(n)]
        out.append(" ".join(words).capitalize() + ".")
    return " ".join(out)


def test_fs3_burstiness_is_scale_free():
    """Coefficient of variation: doubling every sentence leaves it unchanged
    (variance / mean doubled)."""
    # Five sentences: no reading under five since 2026-12-24 (approved rule).
    short, long = _sentences([4, 8, 12, 8, 8]), _sentences([8, 16, 24, 16, 16])
    cv = math.sqrt(32 / 5) / 8  # mean 8, squared gaps 16 + 0 + 16 + 0 + 0
    with ff.measuring("fs3"):
        assert tier7.burstiness(TextDoc(short)) == pytest.approx(cv)
        assert tier7.burstiness(TextDoc(long)) == pytest.approx(cv)
    with ff.measuring("v1"):
        assert tier7.burstiness(TextDoc(long)) == pytest.approx(
            2 * tier7.burstiness(TextDoc(short))
        )


def test_fs3_burstiness_neutral_under_three_sentences():
    with ff.measuring("fs3"):
        doc = TextDoc(_sentences([4, 8]))
        assert tier7.burstiness(doc) == 1.0
        assert tier7.burstiness_opportunities(doc) == 2


def _filler(n: int, start: int = 0) -> list[str]:
    """n distinct made-up words, each used once (never a repeat)."""
    letters = "bcdfghjklmnpqrstvwxz"
    out = []
    i = start
    while len(out) < n:
        a, b, c = letters[i % 20], letters[(i // 20) % 20], letters[(i // 400) % 20]
        out.append(f"{a}o{b}a{c}u")
        i += 1
    return out


def _place(n: int, uses: dict[str, list[int]]) -> str:
    words = _filler(n)
    for word, positions in uses.items():
        for p in positions:
            words[p] = word
    return " ".join(words) + "."


_REPEATED = ["river", "stone", "garden", "window", "letter"]


def test_fs3_repetition_spacing_bunched_vs_even():
    # One 250-word window (spacing is read over fixed 250-word pieces since the
    # habit audit of 2026-12-10), so every repeat sits in the same piece.
    n = 250
    even = _place(n, {w: [10 + k + 50 * j for j in range(5)] for k, w in enumerate(_REPEATED)})
    bunched = _place(
        n, {w: [10 + 20 * k + j for j in range(4)] + [240 + k] for k, w in enumerate(_REPEATED)}
    )
    with ff.measuring("fs3"):
        v_even = tier7.repetition_gap_entropy(TextDoc(even))
        v_bunched = tier7.repetition_gap_entropy(TextDoc(bunched))
    assert v_even == pytest.approx(0.0, abs=1e-9)  # every gap the same
    assert v_bunched > 1.0  # gaps of 1 and one long gap: bunched


def test_fs3_repetition_spacing_neutral_below_five_repeated_words():
    text = _place(300, {w: [10 + k, 200 + k] for k, w in enumerate(_REPEATED[:4])})
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier7.repetition_gap_entropy(doc) == 0.0
        assert tier7.repetition_opportunities(doc) == 4


def test_fs3_repetition_spacing_does_not_grow_with_length():
    """A pattern that comes round every 250 words reads the same over 500
    words and over 2,000. (Until 2026-12-24 this stretched the gaps instead,
    which only read the same because each paper was cut into back-to-back
    pieces that happened to hold the same few gaps; every stretch of 250 words
    is read now. The v1 unbinned entropy counted distinct gap sizes, which
    grow with length in real prose: rho 0.92 with word count.)"""

    def paper(rounds: int) -> str:
        gaps = (0, 3, 6, 90)
        return _place(
            250 * rounds,
            {w: [250 * r + 12 * k + g for r in range(rounds) for g in gaps]
             for k, w in enumerate(_REPEATED)},
        )  # fmt: skip

    with ff.measuring("fs3"):
        assert tier7.repetition_gap_entropy(TextDoc(paper(2))) == pytest.approx(
            tier7.repetition_gap_entropy(TextDoc(paper(8))), rel=0.01
        )


@needs_spacy
def test_fs3_transition_reads_word_forms_as_one_word():
    text = (
        "The early scholars argued about the council for many long years in the old town.\n\n"
        "One historian argues today that nobody understood the meeting at all back then.\n"
    )
    with ff.measuring("fs3"):
        assert tier7.transition_predictability(TextDoc(text)) > 0.0
    with ff.measuring("v1"):
        assert tier7.transition_predictability(TextDoc(text)) == 0.0


def test_fs3_transition_skips_heading_blocks():
    para_a = "Grace comes before every good act and frees the will to love what is good."
    para_b = "The will that grace frees can love the good and choose it gladly every day."
    with_heading = f"{para_a}\n\nIV.\n\n{para_b}\n"
    without = f"{para_a}\n\n{para_b}\n"
    with ff.measuring("fs3"):
        assert tier7.transition_predictability(TextDoc(with_heading)) == pytest.approx(
            tier7.transition_predictability(TextDoc(without))
        )
        assert tier7.transition_opportunities(TextDoc(with_heading)) == 1


def test_fs3_transition_neutral_for_one_paragraph():
    with ff.measuring("fs3"):
        doc = TextDoc(_sentences([8, 9, 10]))
        assert tier7.transition_predictability(doc) == 0.5
        assert tier7.transition_opportunities(doc) == 0


_PLAIN = "The farmer walked to the market and sold his corn."  # 10 words
_HEDGED = "Perhaps the farmer walked to the market and sold corn."  # 10 words, 1 hedge


def _hedge_paper(hedged_sentences: set[int], n_sentences: int = 50) -> str:
    return " ".join(_HEDGED if i in hedged_sentences else _PLAIN for i in range(n_sentences))


@needs_spacy
def test_fs3_hedges_piled_in_one_sentence():
    """The habit is softening words piled into one sentence (approved
    2026-12-18). Until 2026-12-24 it compared counts in 100-word pieces, so six
    softened sentences in a row read as piled up though no sentence held two."""
    bunched = _hedge_paper({0, 1, 2, 3, 4, 5})
    spread = _hedge_paper({0, 10, 20, 30, 40, 45})
    piled = bunched + " Perhaps the farmer might sell corn. It may perhaps rain."
    with ff.measuring("fs3"):
        assert tier7.filler_hedge_cluster_rate(TextDoc(bunched)) == 0.0
        assert tier7.filler_hedge_cluster_rate(TextDoc(spread)) == 0.0
        assert tier7.filler_hedge_cluster_rate(TextDoc(piled)) == pytest.approx(2 / 8)


@needs_spacy
def test_fs3_hedges_neutral_below_five():
    text = _hedge_paper({0, 10, 20, 30})
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier7.filler_hedge_cluster_rate(doc) == 0.0
        assert tier7.hedge_opportunities(doc) == 4


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_tier7_unchanged_outside_fs3(measurement):
    """Every fs3-only helper is unreachable outside FEATURE_SET=3: the v1/fs2
    reading of each habit does not depend on them."""
    text = _hedge_paper({0, 1, 2, 3, 4, 5})
    with ff.measuring(measurement):
        doc = TextDoc(text)
        before = tier7.extract_tier7(doc)
        doc2 = TextDoc(text)
        doc2._tier7_lemmas = {"farmer": "zzz"}  # would change fs3 readings
        assert tier7.extract_tier7(doc2) == before
