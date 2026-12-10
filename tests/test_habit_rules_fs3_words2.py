"""FEATURE_SET=3: that_which_ratio and latinate_ratio count only real examples.

Each place these two habits count is quoted to a teacher, so each must be one.
that_which_ratio counts relative "that" and "which" only (Biber et al. 1999
ch. 8); the parser's "relative clause" also covered demonstrative "that"
("what a difference that makes"), it-clefts ("It is the diagnosis that ...")
and content clauses ("their purpose that, in such cases, men may be held").
latinate_ratio counts common words with a Latinate suffix, not names or words
made from names ("War Department", "Calvinist"). Every case is worked by
hand. With FEATURE_SET unset, 1 or 2 both habits read as before.
"""

from __future__ import annotations

import re

import pytest

from original import evidence as ev
from original.constants import FUNCTION_WORDS
from original.features import feature_flags as ff
from original.features import prosodic, tier6
from original.features.tier1 import TextDoc

with ff.measuring("fs3"):
    HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


@pytest.fixture
def fs3():
    with ff.measuring("fs3"):
        yield


def _rel(text: str) -> tuple[list[str], list[str]]:
    doc = TextDoc(text)
    that, which = tier6._relative_spans(doc)
    return [doc.clean[a:b] for a, b in that], [doc.clean[a:b] for a, b in which]


# ── that / which ─────────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, that, which",
    [
        # Relative clauses: counted.
        ("The church that loses its nerve loses its message.", ["that"], []),
        ("The ties that, ordinarily, bind children to their homes were severed.", ["that"], []),
        ("It was some unique infliction that they alone must bear.", ["that"], []),
        ("It is a book that I love.", ["that"], []),
        ("It is the best which our situation allows.", [], ["which"]),
        ("The topic was not one which she enjoyed discussing.", [], ["which"]),
        # Demonstrative "that" in an exclamation: not counted.
        ("Oh, what a difference that makes!", [], []),
        ("A lot of good that would have done!", [], []),
        # "that which": a demonstrative, and no choice for "which".
        ("There is one influence, that which makes the angels humble.", [], []),
        # It-clefts: not counted.
        ("It is the diagnosis that makes the cure comprehensible.", [], []),
        ("It was at the Jordan that Jesus was anointed by the Spirit.", [], []),
        (
            "It was not for nothing that the Assembly has been at such pains to remove "
            "the stigma from certain offices.",
            [],
            [],
        ),
    ],
)
def test_relative_spans_fs3(fs3, text, that, which):
    assert _rel(text) == (that, which)
    doc = TextDoc(text)
    assert tier6._that_which_counts(doc) == (len(that), len(which))
    assert [doc.clean[a:b] for a, b in tier6.that_which_spans(doc)] == that


class _Tok:
    """A stand-in spaCy token for the content-clause rule."""

    def __init__(self, i, text, dep="dep", tag="NN"):
        self.i, self.text, self.lower_ = i, text, text.lower()
        self.dep_, self.tag_ = dep, tag
        self.children: list = []
        self.head = self


def _clause(that_dep, others):
    verb = _Tok(9, "held", dep="relcl", tag="VBN")
    that = _Tok(1, "that", dep=that_dep, tag="WDT")
    kids = [that] + [_Tok(i, w, dep=d) for i, (w, d) in enumerate(others, start=2)]
    for k in kids:
        k.head = verb
    verb.children = kids
    return that


def test_content_clause_has_no_gap():
    # "their purpose that, in such cases, men may be held": own subject, passive.
    assert tier6._fills_no_gap(_clause("nsubjpass", [("men", "nsubjpass"), ("be", "auxpass")]))
    # "... that it is good": own subject and own complement.
    assert tier6._fills_no_gap(_clause("nsubj", [("it", "nsubj"), ("good", "acomp")]))
    # "not one which she enjoyed": own subject, but the object slot is the gap.
    assert not tier6._fills_no_gap(_clause("nsubj", [("she", "nsubj")]))
    # A reflexive is not a second subject: "a government that must itself depend".
    assert not tier6._fills_no_gap(_clause("nsubj", [("itself", "nsubj"), ("x", "dobj")]))
    # An object relative: "that" fills the object slot.
    assert not tier6._fills_no_gap(_clause("dobj", [("I", "nsubj"), ("x", "acomp")]))


def test_cleft_needs_the_focus_right_before_that():
    be = _Tok(1, "is", dep="ROOT")
    it = _Tok(0, "it", dep="nsubj")
    focus = _Tok(2, "venal", dep="attr")
    it.head = focus.head = be
    be.children = [it, focus]
    assert tier6._is_it_cleft(focus, _Tok(3, "that"))
    assert not tier6._is_it_cleft(focus, _Tok(9, "that"))  # the clause hangs further on
    focus.tag_ = "JJS"  # "It is the best that ..."
    assert not tier6._is_it_cleft(focus, _Tok(3, "that"))


@pytest.mark.parametrize("feature_set", [None, "1", "2"])
def test_that_which_unchanged_without_fs3(monkeypatch, feature_set):
    if feature_set is None:
        monkeypatch.delenv("FEATURE_SET", raising=False)
    else:
        monkeypatch.setenv("FEATURE_SET", feature_set)
    for text in [
        "Oh, what a difference that makes!",
        "It is the diagnosis that makes the cure comprehensible.",
        "There is one influence, that which makes the angels humble.",
    ]:
        doc = TextDoc(text)
        lower = doc.clean.lower()
        expected = (len(tier6.THAT_REL_RE.findall(lower)), len(tier6.WHICH_REL_RE.findall(lower)))
        assert tier6._that_which_counts(doc) == expected


# ── Latinate words ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, words",
    [
        # Part of a name: not counted.
        ("He wrote to the War Department about the situation.", ["situation"]),
        ("The Emancipation Proclamation was read aloud.", []),
        # Made from a name with -ist / -ism: not counted.
        ("He was a Calvinist preacher of great conviction.", ["conviction"]),
        ("Calvinists and Methodists argued about Protestantism here.", ["Calvinists"]),
        # A capitalised common noun on its own still counts.
        (
            "So the Constitution would have been defective without it.",
            ["Constitution", "defective"],
        ),
        ("As many as chose attended the session of this Parliament.", ["session", "Parliament"]),
        # A name-making suffix on a Latinate stem is still the Latinate word.
        ("The rise of Abolitionism was swift.", ["Abolitionism"]),
        # Capitals that open a sentence, a line or a quotation are not names.
        (
            "Education matters. In Parliament the motion failed.",
            ["Education", "Parliament", "motion"],
        ),
        ('He said, "Salvation is near."', ["Salvation"]),
        ("The heads met.\nDepartment Heads met again.", ["Department"]),
        # Inflected Latinate words count (labelling brief).
        ("They related and codified the rules.", ["related", "codified"]),
    ],
)
def test_latinate_spans_fs3(fs3, text, words):
    doc = TextDoc(text)
    assert [doc.clean[a:b] for a, b in prosodic.latinate_spans(doc)] == words
    content = [w for w in doc.lower_words if w not in FUNCTION_WORDS and len(w) >= 3]
    assert prosodic._latinate_ratio(doc) == len(words) / len(content)


@pytest.mark.parametrize("feature_set", [None, "1", "2"])
def test_latinate_unchanged_without_fs3(monkeypatch, feature_set):
    if feature_set is None:
        monkeypatch.delenv("FEATURE_SET", raising=False)
    else:
        monkeypatch.setenv("FEATURE_SET", feature_set)
    doc = TextDoc("He wrote to the War Department. He was a Calvinist of great conviction.")
    content = [w for w in doc.lower_words if w not in FUNCTION_WORDS and len(w) >= 3]
    latinate = sum(1 for w in content if prosodic._LATINATE_SUFFIXES.search(w))
    assert latinate == 3  # department, calvinist, conviction
    assert prosodic._latinate_ratio(doc) == latinate / len(content)


# ── The quoted places are the counted places ─────────────────────────────────


@needs_spacy
def test_evidence_quotes_exactly_the_counted_places(fs3):
    text = (
        "The church that loses its nerve loses its message. It is the diagnosis that "
        "makes the cure comprehensible. Oh, what a difference that makes! He wrote to "
        "the War Department, a Calvinist office, about the situation and the Constitution."
    )
    doc = TextDoc(text)
    for code, spans in [
        ("that_which_ratio", tier6.that_which_spans(doc)),
        ("latinate_ratio", prosodic.latinate_spans(doc)),
    ]:
        reading = ev.read_paper(text, code)
        quoted = [text[p.start : p.end] for p in reading.places]
        assert quoted == [doc.clean[a:b] for a, b in spans]
    assert [doc.clean[a:b] for a, b in tier6.that_which_spans(doc)] == ["that"]
    assert re.findall(r"\w+", " ".join(text[p.start : p.end] for p in reading.places)) == [
        "difference",
        "situation",
        "Constitution",
    ]


def test_that_before_which_is_a_demonstrative():
    # The parse of a longer sentence can hang "that which ..." on a relative
    # clause ("one of still wider influence, that which makes the angels ...").
    sp = [_Tok(0, "influence"), _Tok(1, "that", tag="WDT"), _Tok(2, "which", tag="WDT")]
    relcl = _Tok(3, "makes", dep="relcl")
    relcl.head = sp[0]
    assert tier6._not_a_relative_pronoun(sp, sp[1], relcl)
    assert tier6._not_a_relative_pronoun(sp, sp[2], relcl)
