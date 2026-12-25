"""Three faults an independent review found in counting rules 10 (2026-12-25)."""

from __future__ import annotations

import time

import pytest

from original.features import carried_sources, opportunity, text_rules, tier2, word_forms
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

PROSE = (
    "The study claimed that people change over time, and we know that it\n"
    "matters to all of us. It should matter to us, because we live here now.\n"
    "People often forget this. They should not forget it, because it is so."
)


@pytest.fixture
def fs3(monkeypatch):
    monkeypatch.setenv("FEATURE_SET", "3")


def _doc(text):
    return TextDoc(preprocess(text)[0])


@pytest.mark.parametrize("mark", ["{}. ", "{}) ", "{}.1 ", "{} "])
def test_a_numbered_heading_is_not_part_of_the_paragraph_under_it(fs3, mark):
    text = "\n\n".join(f"{mark.format(i)}Section title\n{PROSE}" for i in range(1, 7))
    assert tier2.paragraph_sentence_counts(_doc(text)) == [4] * 6


def test_paragraph_length_is_not_measured_without_two_paragraphs(fs3):
    listed = _doc("\n\n".join(f"{i}. {PROSE}" for i in range(1, 7)))
    entry = opportunity.OPPORTUNITY_FEATURES["avg_paragraph_length"]
    assert entry.count(listed, None) == 0
    assert entry.floor == 2
    assert entry.count(_doc(f"{PROSE}\n\n{PROSE}"), None) == 2


def test_a_short_list_item_does_not_become_a_heading():
    text = "Shopping list\n1. Eggs and milk\n2. " + PROSE
    pieces = [text[a:b] for a, b in text_rules.paragraph_spans(text)]
    assert "1. Eggs and milk" not in pieces


def test_word_forms_recover_after_the_model_could_not_be_loaded(monkeypatch):
    from original.features import spacy_model

    def broken():
        raise OSError("no model")

    word_forms.word_tables.cache_clear()
    word_forms.base_forms.cache_clear()
    with monkeypatch.context() as m:
        m.setattr(spacy_model, "shared_nlp", broken)
        assert word_forms.base_forms("speaks") == frozenset()
    spacy_model._forget_stand_ins()
    assert word_forms.base_forms("speaks") == frozenset({"speak"})


def test_repeated_describing_words_do_not_slow_the_source_finder():
    start = time.perf_counter()
    carried_sources.makers("short graphic famous " * 8000, False)
    assert time.perf_counter() - start < 2.0
