""" "Overall, ...", "In that case ..." and "indisputably" in student essays (fs3)."""

import pytest

from original import evidence
from original.features import feature_flags as ff


def _marked(code, text):
    with ff.measuring("fs3"):
        read = evidence.read_paper(text, code)
    return [text[p.start : p.end].lower() for p in (read.places or ())]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Phones help us learn. Overall, phones are good for schools.", ["overall"]),
        ("Phones help us learn. Overall the plan is good.", ["overall"]),
        ("The overall score was high.", []),
        ("Overall scores rose last year.", []),
        ("She can tell how you feel. In that case we need no help.", ["in that case"]),
        ("He kept the rock in that case of glass.", []),
    ],
)
def test_words_that_open_a_closing_sentence(text, expected):
    assert _marked("transition_density", text) == expected


def test_overall_belongs_to_no_family_of_links():
    text = "Phones help us learn. Overall, phones are good for schools."
    for code in ("additive_ratio", "adversative_ratio", "causal_ratio", "temporal_ratio"):
        assert _marked(code, text) == []


def test_indisputably_says_how_sure_the_writer_is():
    assert _marked("assertion_density", "It is indisputably wrong to vote this way.") == [
        "indisputably"
    ]
