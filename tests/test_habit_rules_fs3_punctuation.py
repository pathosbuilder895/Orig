"""FEATURE_SET=3 rule for parenthetical_rate in features/tier4.py.

Only a parenthesis that holds a side remark counts. Each case below is a place
the 2026-12-07 answer key (validation/habit_accuracy/) marked wrong, or a real
side remark the rule must still count. Under FEATURE_SET unset / 1 / 2 the
value is the old one (every opening parenthesis); ``parenthetical_spans`` is
what the extractor counts from under fs3, so the staff evidence page can quote
exactly those places.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import tier4
from original.features.tier1 import TextDoc


def _inner(text: str) -> list[str]:
    """What each counted parenthesis holds."""
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        out = []
        for a, _ in tier4.parenthetical_spans(doc):
            assert doc.clean[a] == "("
            out.append(doc.clean[a + 1 : doc.clean.index(")", a)])
        return out


REMARKS = [
    "He was free (nominally free) at last.",
    "I put it plainly (I put his thoughts in my own language) to the court.",
    "The thrist (sic) for revenge was plain.",
    "This Declaration of Right (the act of the 1st of William and Mary, sess. 2, ch. 2) "
    "is the corner-stone.",
    "The word is also used elsewhere (also used in 2 Cor. vii. 1 and 1 Thess. iii. 13) "
    "in the same sense.",
    "Her name (Caroline was her name) was spoken softly.",
    "The fever came to Massachusetts (Massachusetts out of the question) at last.",
]

NOT_REMARKS = [
    # Page and source references.
    "“She was obliged to walk twelve miles” (p. 54.) and return.",
    "We are alarmed (Consultations, March 20, 1771; and for further lights, "
    "Consultations, 12th June, 1771.) at this debt.",
    "The law is clear (Brev. Digest, 224) on this point.",
    "See the minutes (Appendix to 2d Report of Mr. Dundas's committee, No. 65.) for this.",
    "It was printed before (see our Page 130) in full.",
    # Bible references.
    "To believe for Him (John iv. 14, vii. 37) is life.",
    "As indwelling (1 Cor. iii. 14, vi. 19) in us.",
    "And he was there forty days (Ex. xxxiv. 28) with the Lord.",
    "A wise son maketh a glad father (Proverbs x. 1) as we know.",
    # List letters and numbers, years and sums.
    "You do or cause (a) distribution, (b) alteration, and (c) any Defect you cause.",
    "In that year (1836) he left.",
    "The debt (360,000 l.) was paid.",
    # A web address, a capitals-only publisher line, an e-text back-link.
    "Posted on the official website (www.gutenberg.org), you must provide a copy.",
    "COPYRIGHT, 1920, BY INTERNATIONAL MAGAZINE COMPANY (COSMOPOLITAN MAGAZINE) PRINTED.",
    "1 (return) [ Letter, Introduction to the Life.",
    # Never closed: what it holds cannot be read.
    "An opening ( that never closes in this paper at all.",
]


@pytest.mark.parametrize("text", REMARKS)
def test_side_remark_is_counted(text):
    assert len(_inner(text)) == 1


@pytest.mark.parametrize("text", NOT_REMARKS)
def test_reference_or_label_is_not_counted(text):
    assert _inner(text) == []


def test_nested_parenthesis_counts_the_remark_once_per_opening():
    assert _inner("He came (the man (whom we knew) and his son) home.") == [
        "the man (whom we knew",
        "whom we knew",
    ]


def test_value_is_counted_from_the_spans():
    text = " ".join(REMARKS[:3] + NOT_REMARKS[:3])
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        n = len(tier4.parenthetical_spans(doc))
        assert n == 3
        assert tier4.parenthetical_rate(doc) == n / doc.word_count * 100


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_other_measurements_count_every_opening_parenthesis(measurement):
    text = " ".join(REMARKS[:3] + NOT_REMARKS[:3])
    with ff.measuring(measurement):
        doc = TextDoc(text)
        assert tier4.parenthetical_rate(doc) == text.count("(") / doc.word_count * 100


def test_empty_paper_is_zero():
    with ff.measuring("fs3"):
        assert tier4.parenthetical_rate(TextDoc("")) == 0.0
