"""Faults an independent review found in counting rules 11 (2026-12-25)."""

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import tier3, tier16
from original.features.tier1 import TextDoc


def marked(code, text):
    with ff.measuring("fs3"):
        return [text[p.start : p.end] for p in ev.read_paper(text, code).places]


def test_units_do_not_end_a_sentence():
    text = (
        "The shelf was 5 in. wide. We added 2 tsp. salt to 3 gal. of milk. It weighed 4 kg. in "
        "total. He paid $18 per mo. to live there. I read Act V. sc. two today."
    )
    with ff.measuring("fs3"):
        assert len(TextDoc(text).sentences) == 5


@pytest.mark.parametrize("gap", ["", " "])
def test_a_long_quotation_is_a_block_quotation_however_it_was_typed(gap):
    said = " ".join(["the people of this town were glad to see the boats come home"] * 5)
    text = (
        f'The town had one story. It says{gap}"{said}" (Smith 12). I think that is a fine '
        "thing for a town to have."
    )
    with ff.measuring("fs3"):
        assert tier16._block_quote_spans(text)


def test_a_quoted_claim_is_not_the_students_own():
    for gap in ("", " "):
        text = f'He told us with{gap}"I agree with the plan because it works" and left. We ate.'
        assert marked("claim_density", text) == []


def test_no_appeal_inside_someone_elses_words_or_when_denied():
    code = "appeal_to_authority_density"
    assert marked(code, 'She yelled "studies show that dogs are smart" at him. We ate.') == []
    assert marked(code, "No studies show that dogs are smart. We ate lunch.") == []
    assert marked(code, 'My uncle said "the article says that it is hot" and laughed.') == []
    assert marked(code, "Studies show that dogs are smart. We ate lunch.") != []


def test_a_statement_that_starts_like_a_question():
    with ff.measuring("fs3"):
        for said in (
            "What is the most important thing is that you try.",
            "Why is this important is because it helps.",
            "How can I help is what I ask.",
            "Are you ready to go is what he said.",
        ):
            assert not tier3.is_question(said), said
        assert tier3.is_question("How can this be helpful to schools.")
        assert tier3.is_question("What is the most important thing is that you try?")


def test_a_misspelled_sure_word_two_letters_short():
    assert marked("assertion_density", "It is defintly good. We like it.") == ["defintly"]
