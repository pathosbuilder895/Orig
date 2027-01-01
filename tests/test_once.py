"""features/once.py: one reading of a paper, shared, and never a changed answer."""

from __future__ import annotations

import dataclasses
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import pytest

from original.features import feature_flags as ff
from original.features import once, opportunity, prosodic, spacy_model, tier1, tier3
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

TEXT = (
    "However, the river may seem calm. It was, perhaps, the storm that moved it, and "
    "the town waited. Read the first page again. According to Dr. Hale, the bridge fell "
    "in spring, so people crossed by boat.\n\n"
    "Therefore the council met twice. They argued and voted and left. Clearly the plan "
    "that they chose was cheap, but it was also slow, which nobody liked."
)


@pytest.fixture(autouse=True)
def _fresh():
    once.prepared.cache_clear()
    yield
    once.prepared.cache_clear()


def _fresh_doc() -> tuple:
    prose, cited = preprocess(TEXT)
    return TextDoc.for_paper(prose, cited), cited


def test_a_paper_is_prepared_once_and_read_as_before():
    with ff.measuring("fs3"):
        first, second = once.prepared(TEXT), once.prepared(TEXT)
        prose, cited = preprocess(TEXT)
    assert first[2] is second[2]
    assert first[0] == prose
    assert dataclasses.asdict(first[1]) == dataclasses.asdict(cited)
    assert once.prepared.cache_info()[:2] == (1, 1)


def test_each_measurement_gets_its_own_paper():
    with ff.measuring("fs3"):
        repaired = once.prepared(TEXT)[2]
    with ff.measuring("v1"):
        assert once.prepared(TEXT)[2] is not repaired


def test_kept_answers_equal_fresh_ones():
    questions = [
        tier3.hedge_spans,
        tier3.assertion_spans,
        tier3._authority_places,
        tier3._citing_sentences_v3,
        prosodic._series_spans,
        prosodic.rhythm_sentences,
    ]
    with ff.measuring("fs3"):
        shared = once.prepared(TEXT)[2]
        for ask in questions:
            ask(shared)
            assert ask(shared) == ask.__wrapped__(_fresh_doc()[0]), ask.__name__
        doc, cited = _fresh_doc()
        counts = opportunity.opportunity_counts(TEXT)
        assert counts == opportunity.opportunity_counts(TEXT) == opportunity.counts_for(doc, cited)


def test_asked_once_and_the_answer_cannot_be_edited():
    asked = []

    @once.once_per_paper
    def words(doc):
        asked.append(doc)
        return [1, 2], {"a": 1}

    doc = _fresh_doc()[0]
    with ff.measuring("fs3"):
        answer = words(doc)
        answer[0].append(3)
        answer[1]["b"] = 2
        assert words(doc) == ([1, 2], {"a": 1})
        assert len(asked) == 1
    with ff.measuring("fs3+para"):  # another way of counting: asked again
        words(doc)
    assert len(asked) == 2
    with ff.measuring("v1"):  # never kept, and never parsed for the asking
        plain = _fresh_doc()[0]
        words(plain)
        words(plain)
        assert plain._spacy_doc is None
    assert len(asked) == 4


def test_nothing_is_kept_without_the_language_model(monkeypatch):
    asked = []
    ask = once.once_per_paper(lambda doc: asked.append(1) or len(asked))
    monkeypatch.setattr(tier1.TextDoc, "spacy_doc", property(lambda self: None))
    with ff.measuring("fs3"):
        doc = _fresh_doc()[0]
        assert (ask(doc), ask(doc)) == (1, 2)


def test_the_evidence_page_recovers_with_the_language_model(monkeypatch):
    from original import evidence

    with ff.measuring("fs3"):
        with monkeypatch.context() as m:
            m.setattr(tier1.TextDoc, "spacy_doc", property(lambda self: None))
            opportunity.opportunity_counts(TEXT)
            hurt = evidence.engine_view(TEXT).doc
        spacy_model._forget_stand_ins()
        assert evidence.engine_view(TEXT).doc is not hurt


def test_the_first_parse_of_a_shared_paper_stays():
    doc = _fresh_doc()[0]
    with ThreadPoolExecutor(8) as pool:
        parses = list(pool.map(lambda _: doc.spacy_doc, range(8)))
    assert all(p is doc.spacy_doc for p in parses)


def test_a_stand_in_document_is_simply_asked():
    assert once.once_per_paper(lambda doc: doc * 2)(4) == 8


def test_memory_is_bounded_by_papers_and_characters(monkeypatch):
    kept = OrderedDict((str(i), None) for i in range(20))
    once.trim_oldest(kept, len)
    assert list(kept) == [str(i) for i in range(4, 20)]
    monkeypatch.setattr(once, "KEEP_CHARACTERS", 5)
    kept = OrderedDict([("aaaa", 0), ("bbbb", 0), ("cccc", 0)])
    once.trim_oldest(kept, len, at_least=2)
    assert list(kept) == ["bbbb", "cccc"]
    once.trim_oldest(kept, len)
    assert list(kept) == ["cccc"]
    once.trim_oldest(kept, len)  # the newest is kept whatever its length
    assert list(kept) == ["cccc"]
