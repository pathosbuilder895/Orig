"""features/tier6.py under FEATURE_SET=3: four habits that count the right things.

contraction_rate, that_which_ratio, abbreviation_tendency and
sentence_initial_conjunction_rate each counted things that are not the habit
(possessives as contractions, content-clause "that" as a relative, "Col."
Colonel as an abbreviation, the preposition "For" as a conjunction). Under
``fs3`` each counts from a span function the staff evidence page can quote;
with FEATURE_SET unset, 1 or 2 every value is what it was.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import tier6
from original.features.tier1 import TextDoc

with ff.measuring("fs3"):
    HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


@pytest.fixture
def fs3():
    with ff.measuring("fs3"):
        yield


@pytest.fixture
def no_spacy(monkeypatch):
    """The fallback rules, as on a machine without en_core_web_sm."""
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))


def _found(fn, text: str) -> list[str]:
    doc = TextDoc(text)
    return [doc.clean[a:b] for a, b in fn(doc)]


# ── Contractions ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, expected",
    [
        # Possessives are not contractions (the fs3 false positive).
        ("God's people gathered in the church's hall at Paul's word.", []),
        ("Someone else's coat lay on the King's chair.", []),
        # An elided past tense is not a contraction.
        ("The belov'd disciple call'd them.", []),
        # Real contractions, straight or curly apostrophe.
        ("I don't think it's fair that we can't go.", ["don't", "it's", "can't"]),
        ("They’re mad and I’m sad; we’ll see.", ["They’re", "I’m", "we’ll"]),
        ("That's what I'd say, and let's go; I've done it.", ["That's", "I'd", "let's", "I've"]),
        ("'Tis cold, and 'twas colder.", ["'Tis", "'twas"]),
    ],
)
def test_contraction_spans(fs3, text, expected):
    assert _found(tier6.contraction_spans, text) == expected


def test_contraction_rate_counts_the_spans(fs3):
    doc = TextDoc("I don't know whose book it's in. God's word stands.")
    assert tier6.contraction_rate(doc) == pytest.approx(2 / doc.word_count * 100)


def test_contraction_rate_v1_unchanged():
    with ff.measuring("v1"):
        doc = TextDoc("God's people and the church's hall.")
        assert tier6.contraction_rate(doc) > 0  # v1 still counts possessives


# ── Sentence-initial conjunctions ────────────────────────────────────────────

INITIAL = [
    # The preposition "For" (the fs3 false positives).
    ("For the preacher and the pastor, the doctrine is not academic.", 0),
    ("For several days the trains were late.", 0),
    ("For this reason we pray.", 0),
    ("For it to work, we need time.", 0),
    ("For you, the answer is simple.", 0),
    # Degree "So".
    ("So great was the shock that he fell.", 0),
    ("So far as my affairs go, I am well.", 0),
    # Conjunctions still counted.
    ("For he is our peace.", 1),
    ("For if the dead are not raised, nothing follows.", 1),
    ("For it is by grace you have been saved.", 1),
    ("So I overcorrected.", 1),
    ("So, what does this mean?", 1),
    ("And then grace does something astonishing.", 1),
    ("Yet Paul does not summon us.", 1),
    ("Nor does it appear rash.", 1),
    # An opening quotation mark is skipped before reading the word.
    ('"But why?" she asked.', 1),
    ("“And then?” he said.", 1),
    # Not a conjunction at all.
    ("Therefore we pray.", 0),
]


@pytest.mark.parametrize("text, expected", INITIAL)
def test_initial_conjunctions_with_parse(fs3, text, expected):
    doc = TextDoc("We begin here. " + text)
    assert len(tier6.sentence_initial_conjunction_spans(doc)) == expected


@needs_spacy
@pytest.mark.parametrize(
    "text, expected",
    [
        ("For God so loved the world.", 1),
        ("For the wages of sin is death.", 1),
        ("For all have sinned.", 1),
        ("For such a man there was no hesitation.", 0),
        ("So the church must decide.", 1),
        ("So then we pray.", 1),
        ("So much was Mary kicked.", 0),
        ("For the church's doctrine is clear. It is.", 1),
        ("For running is fun. It is.", 0),
        ("For the U.S.", 0),  # the noun phrase runs to the end
    ],
)
def test_initial_conjunctions_need_the_parse(fs3, text, expected):
    doc = TextDoc("We begin here. " + text)
    assert len(tier6.sentence_initial_conjunction_spans(doc)) == expected


def test_tokens_from_an_offset_spacy_did_not_split_at():
    assert tier6._tokens_from({}, [object()], 3, 9) == []


def test_unfound_for_sentence_places_nothing(fs3):
    doc = TextDoc("We begin here. For he is near.")
    doc.sentences = ["We begin here.", "For he is far."]
    assert tier6.sentence_initial_conjunction_spans(doc) is None
    assert tier6.sentence_initial_conjunction_rate(doc) == 0.5


@pytest.mark.parametrize(
    "text, expected",
    [
        ("For God so loved the world.", 0),  # missed rather than guessed
        ("For it is good.", 1),
        ("For there is no distinction.", 1),
        ("For it, nothing.", 0),
        ("For.", 0),
        ("So the church must decide.", 1),
        ("So great was the shock.", 0),
        ("So.", 1),
        ("So Paul went.", 0),
    ],
)
def test_initial_conjunctions_without_spacy(fs3, no_spacy, text, expected):
    doc = TextDoc("We begin here. " + text)
    assert len(tier6.sentence_initial_conjunction_spans(doc)) == expected


def test_initial_conjunction_span_is_the_sentence(fs3):
    doc = TextDoc("We begin here. But we go on.")
    assert _found(tier6.sentence_initial_conjunction_spans, doc.raw) == ["But we go on."]
    assert tier6.sentence_initial_conjunction_rate(doc) == 0.5


def test_unfound_sentence_places_nothing(fs3):
    doc = TextDoc("We begin here. But we go on.")
    doc.sentences = ["We begin here.", "But elsewhere."]
    assert tier6.sentence_initial_conjunction_spans(doc) is None
    assert tier6.sentence_initial_conjunction_rate(doc) == 0.5  # still counted


def test_initial_conjunction_v1_unchanged():
    with ff.measuring("v1"):
        doc = TextDoc("We begin here. For the preacher, this is hard.")
        assert tier6.sentence_initial_conjunction_rate(doc) == 0.5


# ── that / which ─────────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, that, which",
    [
        # Content clauses, "so that" and demonstratives (the fs3 false positives).
        ("Augustine responded that the fall had damaged human nature.", [], []),
        ("I think that the test was hard.", [], []),
        ("He worked so that a child could read it.", [], []),
        ("The home of that glorious band stood empty.", [], []),
        ("It has been my continual prayer that God might use these words.", [], []),
        # Relative clauses still counted.
        ("The church that loses its nerve loses its message.", ["that"], []),
        ("This is the righteousness that God requires.", ["that"], []),
        ("The book which she wrote was long.", [], ["which"]),
        # No choice: pied-piped and non-restrictive "which".
        ("The house in which we lived was small.", [], []),
        ("The house, which we sold, was small.", [], []),
    ],
)
def test_relative_spans(fs3, text, that, which):
    doc = TextDoc(text)
    t, w = tier6._relative_spans(doc)
    assert [doc.clean[a:b] for a, b in t] == that
    assert [doc.clean[a:b] for a, b in w] == which
    assert tier6.that_which_spans(doc) == t
    assert tier6._that_which_counts(doc) == (len(t), len(w))


def test_relative_spans_without_spacy_count_nothing(fs3, no_spacy):
    doc = TextDoc("The church that loses its nerve loses the book which it had.")
    assert tier6._that_which_counts(doc) == (0, 0)
    assert tier6.that_which_ratio(doc) == 0.5


class _Tok:
    """A stand-in spaCy token for the rule's own branches."""

    def __init__(self, i, text, tag="NN", dep="dep", pos="NOUN", sent_start=False):
        self.i, self.text, self.lower_ = i, text, text.lower()
        self.tag_, self.dep_, self.pos_ = tag, dep, pos
        self.is_sent_start = sent_start
        self.idx = 0
        self.ancestors: list = []
        self.head = self
        self.children: list = []


def test_relative_rule_branches(fs3, monkeypatch):
    noun = _Tok(0, "theory", sent_start=True)
    rel = _Tok(9, "made", tag="VBD", dep="relcl")
    rel.head = noun
    first = _Tok(0, "that", tag="WDT", sent_start=True)  # opens the text
    after_so = _Tok(2, "that", tag="WDT", dep="nsubj")
    so = _Tok(1, "so", tag="RB", pos="ADV")
    content = _Tok(4, "that", tag="WDT", dep="dobj")  # after "theories"
    content.ancestors = [rel]
    content.head = rel
    plural = _Tok(3, "theories")
    rel.head = plural
    gap = _Tok(6, "that", tag="WDT", dep="dobj")
    verb = _Tok(7, "use", tag="VB", dep="relcl", pos="VERB")
    verb.head = _Tok(5, "book")
    other = _Tok(8, "words", dep="dobj")
    verb.children = [gap, other]
    gap.ancestors, gap.head = [verb], verb
    loose = _Tok(9, "that", tag="WDT", dep="nsubj")  # no relative clause above it
    toks = [first, so, after_so, plural, content, verb.head, gap, verb, other, loose]
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: toks))
    doc = TextDoc("x")
    assert tier6._relative_spans(doc) == ([], [])


def test_that_which_v1_unchanged():
    with ff.measuring("v1"):
        doc = TextDoc("I think that the test was hard.")
        assert tier6._that_which_counts(doc) == (1, 0)


# ── Abbreviations ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, expected",
    [
        # Titles, names, Roman numerals and ordinary words (the fs3 false positives).
        ("We met Col. Lloyd and Rev. Smith at the gate.", []),
        ("My pet hamster is named Tim. Dan and Phil came over.", []),
        ("V. A NEW CHAPTER", []),
        ("N.T. Wright and NT Wright wrote on Paul.", []),
        # Scholarly short forms still counted.
        ("Compare the law, viz. the Torah, cf. the prophets.", ["viz", "cf"]),
        ("He said so, viz: that he would come.", ["viz"]),
        ("Some, e.g. Paul, and others, i.e. Peter.", ["e.g", "i.e"]),
        ("See ch. 3 and v. 16 and vv. 3-5 and Ch. iv.", ["ch", "v", "vv", "Ch"]),
        ("The NT and the OT and the LXX and the N.T. as well.", ["NT", "OT", "LXX", "N.T"]),
        ("Read Rom. 5:1 and 1 Cor 13:4 and 2 Cor. i. 12.", ["Rom", "Cor", "Cor"]),
        ("Read Rom 5 again.", []),  # no period: needs chapter and verse
    ],
)
def test_abbreviation_spans(fs3, text, expected):
    assert _found(tier6.abbreviation_spans, text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("The universe is diverse; we counted the numbers.", []),
        ("The book that is on my desk.", []),
        ("CHAPTER XII. THE END", []),
        ("Peter 3 times and James came.", []),
        (
            "The New Testament, that is, the canon. Namely this. Compare Romans 5 "
            "and James 2:14 and chapter 3 and verses 4.",
            [
                "New Testament",
                "that is",
                "Namely",
                "Compare",
                "Romans",
                "James",
                "chapter",
                "verses",
            ],
        ),
    ],
)
def test_full_form_spans(fs3, text, expected):
    assert _found(tier6._full_form_spans, text) == expected


def test_abbreviation_tendency_fs3(fs3):
    doc = TextDoc("Col. Lloyd read Rom. 5:1 and the New Testament.")
    assert tier6._abbreviation_counts(doc) == (1, 1)
    assert tier6.abbreviation_tendency(doc) == 0.5


def test_abbreviation_v1_unchanged():
    with ff.measuring("v1"):
        doc = TextDoc("My pet hamster is named Tim.")
        assert tier6._abbreviation_counts(doc) == (2, 0)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_fs3_rules_never_run_below_fs3(monkeypatch, measurement):
    def boom(doc):
        raise AssertionError("fs3 rule ran")

    for name in (
        "contraction_spans",
        "_initial_conjunction_hits",
        "_relative_spans",
        "abbreviation_spans",
        "_full_form_spans",
    ):
        monkeypatch.setattr(tier6, name, boom)
    with ff.measuring(measurement):
        tier6.extract_tier6(
            TextDoc("For the record, God's NT is here. I don't know which that is.")
        )
