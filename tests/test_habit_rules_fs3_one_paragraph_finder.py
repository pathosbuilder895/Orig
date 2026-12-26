"""FEATURE_SET=3: every habit that reads paragraphs reads the same ones
(``text_rules.paragraph_spans``), and forms of a common word are common
(``word_forms``)."""

import time

import pytest

from original import evidence
from original.features import (
    feature_flags,
    opportunity,
    pipeline,
    preprocess,
    prosodic,
    text_rules,
    tier2,
    tier3,
    tier7,
    tier16,
    word_forms,
)
from original.features.tier1 import TextDoc

FIRST = (
    "Technically the show was in the next town, at the old theater, where my wife and I "
    "arrived early and found the best seats in the third row. We waited. Was it worth it?"
)
SECOND = (
    "A few months later my son and I were trying to find a shady spot in the park when I "
    "heard that the theater had closed its doors for good. We were sad. Why had it closed?"
)
THIRD = (
    "The theater opened again last spring under a new owner, who painted the doors green and "
    "kept the old seats in the third row for us. We went back at once. The show was fine."
)
PARAS = [FIRST, SECOND, THIRD]
ONE_RETURN = "\n".join(PARAS)
BLANK_LINES = "\n\n".join(PARAS)
WRAPPED = """\
The history of the American city is the history of its rivers, for the
first towns stood where boats could land, and the first streets ran down
to the water. J.
B. Smith has shown that a town without a landing seldom grew. It is a
simple point, but it explains a great deal of what came after."""


@pytest.fixture(autouse=True)
def _fs3():
    with feature_flags.measuring("fs3"):
        yield


def _paras(text):
    return [text[a:b] for a, b in text_rules.paragraph_spans(text)]


# ── One finder ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("text", [ONE_RETURN, BLANK_LINES])
def test_every_habit_sees_the_same_three_paragraphs(text):
    doc = TextDoc(text)
    assert len(doc.paragraphs) == 3
    assert tier2.paragraph_sentence_counts(doc) == [3, 3, 3]
    assert len(tier2.paragraph_topic_flags(doc)) == 3
    assert len(tier7._v3_paragraph_words(doc)) == 3
    assert tier7.transition_opportunities(doc) == 2
    assert pipeline._catastrophe_index_v3(doc) == pytest.approx(2 / 3)
    assert opportunity._paragraphs_of_two(doc, None) == 3
    assert prosodic._paragraph_of_sentence(doc) == [0, 0, 0, 1, 1, 1, 2, 2, 2]
    assert tier3.conclusion_text(doc) == THIRD
    assert tier16.citations_v3(text).paragraphs_counted == 3


def test_one_return_and_blank_lines_measure_the_same():
    one, blank = pipeline.extract_features(ONE_RETURN), pipeline.extract_features(BLANK_LINES)
    assert one == blank
    with feature_flags.measuring("fs3+para"):
        assert pipeline.extract_features(ONE_RETURN) == one


def test_the_evidence_page_quotes_the_opening_of_each_paragraph():
    view = evidence.engine_view(ONE_RETURN)
    where, spans = evidence._paragraph_openers(view)
    flags = tier2.paragraph_topic_flags(view.doc)
    assert where == "prose"
    assert len(spans) == sum(1 for f in flags if f)
    openers = {p[0] for p in view.doc.paragraphs}
    assert {view.prose.text[a:b] for a, b in spans} <= openers


def test_older_measurements_still_split_at_blank_lines_only():
    for old in ("v1", "fs2"):
        with feature_flags.measuring(old):
            assert len(TextDoc(ONE_RETURN).paragraphs) == 1


# ── Layouts ──────────────────────────────────────────────────────────────────


def test_a_short_paragraph_between_long_ones_is_a_paragraph():
    text = "\n".join([FIRST, "It was over.", SECOND])
    assert _paras(text) == [FIRST, "It was over.", SECOND]


def test_a_title_and_a_heading_typed_with_one_return_are_left_out():
    text = "\n".join(["My Summer", "Jake Miller", FIRST, "What Came Next", SECOND])
    assert text_rules.blocks(text) == [FIRST, SECOND]


def test_a_line_broken_in_the_middle_of_a_sentence_is_one_paragraph():
    a, b = FIRST.split("where my wife")
    text = a.rstrip() + "\nwhere my wife" + b + "\n" + SECOND
    assert len(_paras(text)) == 2
    # The same when the break is a blank line.
    assert len(_paras(text.replace("\n", "\n\n"))) == 2


def test_lines_cut_at_a_fixed_width_are_one_paragraph():
    # "J." ends a line and "B. Smith" opens the next: no list.
    assert _paras(WRAPPED) == [WRAPPED]
    assert _paras("Cited there.\n4. The rest of it") == ["Cited there.\n4. The rest of it"]


def test_an_indent_opens_a_paragraph_in_lines_of_a_fixed_width():
    text = WRAPPED + "\n    " + WRAPPED
    assert len(_paras(text)) == 2
    # Lower case after the indent goes on with the sentence.
    assert len(_paras("He asked, “Is it done?”\n  and she said that it was.")) == 1


def test_a_title_above_wrapped_lines_is_a_heading():
    assert text_rules.blocks("CHAPTER ONE\n" + WRAPPED) == [WRAPPED]
    # A slice of a sentence is no title.
    cut = "It was then the\n" + WRAPPED
    assert text_rules.blocks(cut) == [cut]


def test_the_lines_of_a_poem_stay_together():
    poem = (
        "The river runs beneath the hill,\n"
        "  And never stops to say\n"
        "The names of those who loved it still.\n"
        "  They went another way;\n"
        "The water keeps no count of them"
    )
    assert _paras(poem) == [poem]
    assert _paras("\n".join([FIRST, poem, SECOND])) == [FIRST, poem, SECOND]
    # Two lines of verse, set apart.
    assert _paras("“Can crowd it into an hour,\n\nOr stretch an hour to years.”") == [
        "“Can crowd it into an hour,\n\nOr stretch an hour to years.”"
    ]


def test_a_list_is_one_piece_and_long_items_are_their_own():
    items = "1. Do this.\n2. Do that.\n3. Rest."
    assert _paras(f"The steps:\n{items}\nThen we stop.") == ["The steps:", items, "Then we stop."]
    assert _paras(f"{FIRST}\n{items}\n{SECOND}") == [FIRST, items, SECOND]
    assert _paras(f"Notes\n{items}") == ["Notes", items]
    numbered = [f"{i}. {p}" for i, p in enumerate(PARAS, 1)]
    assert _paras("\n".join(numbered)) == numbered
    wrapped = [f"{i}. {WRAPPED}" for i in (1, 2)]
    assert _paras("\n".join(wrapped)) == wrapped
    # A list is no paragraph for the length habit.
    assert tier2.paragraph_sentence_counts(TextDoc(f"{FIRST}\n\n{items}\n\n{SECOND}")) == [3, 3]


def test_a_quotation_set_off_is_shared_and_then_left_out_of_the_comparison():
    a, b = FIRST.split("where my wife")
    # However short the lead-in, the quotation is not joined to it.
    text = f"{a.rstrip()}\n\n “Hope grows slowly here.”\n\nwhere my wife{b}\n\n{SECOND}"
    assert len(_paras(text)) == 4
    assert len(tier7._v3_prose_blocks(text)) == 2


def test_the_finder_is_linear_in_the_length_of_the_text():
    line = "word " * 13
    start = time.perf_counter()
    text_rules.paragraph_spans((line + "\n\n") * 20000)
    text_rules.paragraph_spans((line + "\n") * 20000)
    assert time.perf_counter() - start < 10


# ── Forms of a common word ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "word",
    "speaks woke forgotten ate wives heroes believes studied stopped happier truest boxes "
    "visited hoping learnt sooner fewest owns liking king's".split(),
)
def test_a_form_of_a_common_word_is_common(word):
    assert tier7._v3_common(word)


@pytest.mark.parametrize(
    "word",
    # a longer word built from a common one, look-alikes, and misspellings
    "accurately greatness wrought canned mines wills spokes broker felled stranger singed caped "
    "brethren tryed useing solemn lemur".split(),
)
def test_another_word_is_not(word):
    assert not tier7._v3_common(word)


def test_base_forms():
    assert word_forms.base_forms("singed") == {"singe"}
    assert word_forms.base_forms("singing") == {"sing"}
    assert "believe" in word_forms.base_forms("believes")
    assert word_forms.base_forms("wolves") == {"wolf"}
    assert word_forms.base_forms("ageing") == {"age"}
    assert word_forms.base_forms("glass") == frozenset()


def test_without_the_lemmatizer_only_the_list_counts(monkeypatch):
    word_forms.base_forms.cache_clear()
    monkeypatch.setattr(word_forms, "word_tables", lambda: None)
    try:
        assert not tier7._v3_common("speaks")
        assert tier7._v3_common("speak")
    finally:
        word_forms.base_forms.cache_clear()


def test_the_share_and_its_count_read_the_same_words():
    text = "She speaks and he woke because they had forgotten the lemur. " * 12
    doc = TextDoc(preprocess.preprocess(text)[0])
    n = tier7.frequency_exposure(doc)
    assert n == 11 * 12
    assert tier7.perplexity_proxy(doc) == pytest.approx(1 / 11)
