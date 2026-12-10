"""Whole-paper word and grammar habits under FEATURE_SET=3 (tier1, tier4, tier5).

A 2026-12-07 review found that several of these numbers counted something
other than their name: clause depth was the longest chain of word links (a
list of fruit nested deeper than three nested "that" clauses), subordination
counted "upon" and "than" and missed relative clauses, adjective and adverb
rates divided by tokens including punctuation, and the vocabulary and entropy
measures mostly restated paper length. Under ``fs3`` each counts what its
name says; with FEATURE_SET unset, 1 or 2 every value is what it was.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from original.features import feature_flags as ff
from original.features import tier1, tier4, tier5
from original.features.tier1 import TextDoc

with ff.measuring("fs3"):
    HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


@pytest.fixture
def fs3():
    with ff.measuring("fs3"):
        yield


def _v(fn, text: str, measurement: str = "fs3") -> float:
    with ff.measuring(measurement):
        return fn(TextDoc(text))


NESTED = "I know that she said that he thought that it rained."
FRUIT = "We bought apples, oranges, pears, grapes, plums, and lemons."
TWO_CLAUSES = "When I got home, I ate dinner because I was hungry."


# ── Clause depth ─────────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, depth",
    [
        (NESTED, 4.0),  # miss fixed: three clauses inside the main one
        (FRUIT, 1.0),  # false positive fixed: a list is not nesting (v1: 7)
        (TWO_CLAUSES, 2.0),  # miss fixed: v1 read 3, as for "The dog ran."
        ("The very big old brown dog ran.", 1.0),  # stacked adjectives
    ],
)
def test_clause_depth_counts_clauses(text, depth):
    assert _v(tier5.clause_depth_mean, text) == depth


@needs_spacy
def test_clause_depth_skips_heading_fragments():
    text = "Introduction. " + NESTED
    assert _v(tier5.clause_depth_mean, text) == 4.0


@needs_spacy
def test_clause_depth_v1_unchanged():
    # v1 is the longest chain of word links: the fruit list is deep.
    assert _v(tier5.clause_depth_mean, FRUIT, "v1") > _v(tier5.clause_depth_mean, NESTED, "v1")


def test_clause_depth_without_spacy_is_the_neutral_value(fs3, monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    assert tier5.clause_depth_mean(TextDoc(NESTED)) == 3.0


# ── Subordination ────────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, clauses",
    [
        (NESTED, 3),
        (TWO_CLAUSES, 2),
        ("The dog that barked woke me up.", 1),  # relative clause (v1 missed)
        ("He rejected the argument which he had so warmly urged.", 1),
        # false positives fixed: prepositions and comparisons are not clauses
        ("Our fathers brought forth upon this continent a new nation.", 0),
        ("He was more reserved than his brother in every way.", 0),
        ("Despite the cost, they built the new hall.", 0),
        # non-finite phrases are not dependent clauses (Hunt 1965)
        ("Having finished the work, he left the house.", 0),
        # a participle the small model tags as a past tense, joined by "and"
        ("The rule, found in Article One and developed in the Apology, stands.", 0),
        # a second dependent clause joined by "and that" counts
        ("He says that sin is real and that it makes people guilty.", 2),
    ],
)
def test_subordination_counts_finite_dependent_clauses(text, clauses):
    # Clauses per 100 words (habit audit 2026-12-10), words counted as typed.
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        words = sum(1 for s in tier5._sentences_v3(doc.spacy_doc) for t in s if tier5._is_word(t))
    assert _v(tier5.subordination_ratio, text) == pytest.approx(clauses / words * 100)


@needs_spacy
def test_subordination_is_per_100_words_of_parsed_sentences():
    # One relative clause in 13 words: per 100 words, not per sentence.
    text = "The dog that barked woke me up. We went home. I slept well."
    assert _v(tier5.subordination_ratio, text) == pytest.approx(100 / 13)


@needs_spacy
def test_subordination_v1_unchanged():
    # v1 counts SCONJ tags, so the relative clause is missed.
    assert _v(tier5.subordination_ratio, "The dog that barked woke me up.", "v1") == 0.0


# ── Noun-verb ratio ──────────────────────────────────────────────────────────


@needs_spacy
def test_noun_verb_ratio_leaves_out_auxiliaries():
    # "was being considered": one verb, not three.
    text = "The proposal was being considered by the committee."
    assert _v(tier5.noun_verb_ratio, text) == 2.0  # proposal, committee / considered
    assert _v(tier5.noun_verb_ratio, text, "v1") == pytest.approx(2 / 3)


@needs_spacy
def test_noun_verb_ratio_leaves_out_names_and_old_auxiliaries():
    text = (
        "Whereas the former was attended with much inconvenience,"
        " the latter hath been found useful."
    )
    # inconvenience / (attended, found); 'hath' is never a noun
    assert _v(tier5.noun_verb_ratio, text) == pytest.approx(0.5)
    assert _v(tier5.noun_verb_ratio, "Paul wrote to Timothy and Titus about it.") == 0.0


@needs_spacy
def test_noun_verb_ratio_counts_archaic_lexical_verbs():
    assert _v(tier5.noun_verb_ratio, "The prophet saith these words.") == 2.0


def test_noun_verb_ratio_defaults(fs3, monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    assert tier5.noun_verb_ratio(TextDoc("Anything at all.")) == 1.0


@needs_spacy
def test_noun_verb_ratio_without_verbs():
    assert _v(tier5.noun_verb_ratio, "The cat, the dog, the bird.") == 3.0


# ── Adjective and adverb rates ───────────────────────────────────────────────


@needs_spacy
def test_rates_are_per_100_words_not_tokens():
    plain = "The big dog ran very quickly home."
    commas = "The big dog ran, very quickly, home."
    # punctuation no longer lowers the rate
    assert _v(tier5.adjective_rate, plain) == _v(tier5.adjective_rate, commas)
    assert _v(tier5.adverb_rate, plain) == _v(tier5.adverb_rate, commas)
    assert _v(tier5.adjective_rate, plain) == pytest.approx(100 / 7)
    assert _v(tier5.adjective_rate, commas, "v1") < _v(tier5.adjective_rate, plain, "v1")


@needs_spacy
def test_contraction_is_one_word_in_rates():
    a = _v(tier5.adjective_rate, "I didn't see the big dog.")
    b = _v(tier5.adjective_rate, "I did not see the big dog.")
    assert a == pytest.approx(100 / 6) and b == pytest.approx(100 / 7)


@needs_spacy
def test_adjective_rate_leaves_out_quantifiers():
    assert _v(tier5.adjective_rate, "Many other people had the same own idea.") == 0.0


@needs_spacy
def test_adverb_rate_leaves_out_linking_and_question_adverbs():
    assert _v(tier5.adverb_rate, "However, we therefore asked where he went.") == 0.0
    assert _v(tier5.adverb_rate, "She often sang very softly.") == pytest.approx(300 / 5)


def test_rates_without_spacy(fs3, monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    assert tier5.adjective_rate(TextDoc("A big dog.")) == 0.0
    assert tier5.adverb_rate(TextDoc("A big dog.")) == 0.0


@needs_spacy
def test_rates_with_no_words():
    assert _v(tier5.adjective_rate, "...") == 0.0


# ── Grammar-pattern entropies ────────────────────────────────────────────────


def _long_text(sentences: int) -> str:
    base = [
        "The old man walked slowly to the river.",
        "She said that he would come back soon.",
        "Because it rained, we stayed inside and read books.",
        "Did they know what had happened at the farm?",
        "A small boy and his sister ran across the wide field.",
    ]
    return " ".join(base[i % len(base)] for i in range(sentences))


CORPUS_PAPER = Path(__file__).resolve().parents[1] / "validation" / "corpus" / "douglass_002.txt"
needs_corpus = pytest.mark.skipif(not CORPUS_PAPER.exists(), reason="corpus not present")


def _first_words(text: str, n: int) -> str:
    return " ".join(text.split()[:n])


def _length_shift(fn, measurement: str) -> float:
    """fn(whole 1,200-word paper) minus fn(its first 300 words)."""
    text = CORPUS_PAPER.read_text()
    return _v(fn, text, measurement) - _v(fn, _first_words(text, 300), measurement)


@needs_corpus
@pytest.mark.parametrize(
    "fn",
    [
        tier1.type_token_ratio,
        tier1.hapax_legomena_rate,
        tier4.char_trigram_entropy,
        pytest.param(tier5.pos_bigram_entropy, marks=needs_spacy),
        pytest.param(tier5.pos_trigram_entropy, marks=needs_spacy),
    ],
)
def test_vocabulary_and_entropies_do_not_track_length(fn):
    # Plain values move a lot between 300 and 1,200 words of one paper; the
    # fs3 equal-piece / moving-window values move a small fraction of that.
    v1 = _length_shift(fn, "v1")
    v3 = _length_shift(fn, "fs3")
    assert abs(v3) < abs(v1) / 3


@needs_spacy
def test_pos_entropies_ignore_punctuation():
    a = "The dog ran home and the cat slept."
    b = "The dog ran home, and the cat slept."
    assert _v(tier5.pos_bigram_entropy, a) == _v(tier5.pos_bigram_entropy, b)
    assert _v(tier5.pos_bigram_entropy, a, "v1") != _v(tier5.pos_bigram_entropy, b, "v1")


@needs_spacy
def test_pos_entropy_short_and_empty():
    assert _v(tier5.pos_trigram_entropy, "...") == 0.0
    assert _v(tier5.pos_bigram_entropy, "Dogs bark.") == 0.0  # one bigram


def test_pos_entropy_without_spacy(fs3, monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    assert tier5.pos_bigram_entropy(TextDoc("The dog ran.")) == 0.0


# ── Vocabulary: MATTR and moving-window hapax ────────────────────────────────


def test_mattr_does_not_fall_with_length(fs3):
    text = _long_text(30)
    one, four = TextDoc(text), TextDoc(" ".join([text] * 4))
    assert tier1.type_token_ratio(four) == pytest.approx(tier1.type_token_ratio(one), abs=0.01)
    assert tier1.hapax_legomena_rate(four) == pytest.approx(
        tier1.hapax_legomena_rate(one), abs=0.01
    )
    with ff.measuring("v1"):
        assert tier1.type_token_ratio(TextDoc(" ".join([text] * 4))) < tier1.type_token_ratio(
            TextDoc(text)
        )


@pytest.mark.parametrize("hapax", [False, True])
def test_moving_average_matches_a_plain_recount(hapax):
    words = ("a b c a d e b f g a h i j c k " * 9).split()

    def share(w):
        counts = {x: w.count(x) for x in w}
        return (sum(1 for c in counts.values() if c == 1) if hapax else len(counts)) / len(w)

    window = 20
    plain = sum(share(words[i : i + window]) for i in range(len(words) - window + 1))
    plain /= len(words) - window + 1
    assert tier1._moving_average(words, window, hapax) == pytest.approx(plain)
    assert tier1._moving_average(words[:5], window, hapax) == share(words[:5])


def test_short_paper_is_one_window(fs3):
    doc = TextDoc("The cat saw the dog.")
    assert tier1.type_token_ratio(doc) == pytest.approx(4 / 5)
    assert tier1.hapax_legomena_rate(doc) == pytest.approx(3 / 5)


def test_vocabulary_empty(fs3):
    assert tier1.type_token_ratio(TextDoc("")) == 0.0
    assert tier1.hapax_legomena_rate(TextDoc("")) == 0.0


# ── Average word length ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, expected",
    [
        # apostrophes are not letters; either apostrophe gives the same value
        ("I don't know.", (1 + 4 + 4) / 3),
        ("I don’t know.", (1 + 4 + 4) / 3),
        # a hyphenated compound is one word
        ("A well-known man.", (1 + 9 + 3) / 3),
        # abbreviation pieces, numbers and "21st" are not words
        ("Some fruit, e.g. apples, on pp. 10 of the 21st book.", (4 + 5 + 6 + 2 + 2 + 3 + 4) / 7),
        # markdown italics: the word inside counts
        ("It was _being_ there.", (2 + 3 + 5 + 5) / 4),
    ],
)
def test_avg_word_length_counts_letters(fs3, text, expected):
    assert tier1.avg_word_length(TextDoc(text)) == pytest.approx(expected)


def test_avg_word_length_no_words(fs3):
    assert tier1.avg_word_length(TextDoc("")) == 0.0
    assert tier1.avg_word_length(TextDoc("12 34")) == 0.0
    assert tier1.avg_word_length(TextDoc("e.g. pp.")) == 0.0  # only abbreviation pieces


def test_avg_word_length_v1_unchanged():
    # v1 drops "don't" (straight) and keeps "well", "known" as two words.
    assert _v(tier1.avg_word_length, "I don't know a well-known man.", "v1") == pytest.approx(
        (1 + 4 + 1 + 4 + 5 + 3) / 6
    )


# ── Stop words and function words ────────────────────────────────────────────


def test_stop_words_fixed_list(fs3):
    # "need" and "following" are content words here; "upon", "every",
    # "himself" are grammar words; a contraction counts by its first word.
    doc = TextDoc("Students need the following upon every day himself. I don't.")
    counted = [w for w in doc.lower_words if w in tier1.STOP_WORDS_V3]
    assert "need" not in counted and "following" not in counted
    assert {"upon", "every", "himself", "the", "i"} <= set(counted)
    assert tier1.stop_word_ratio(doc) == pytest.approx(6 / 10)


@pytest.mark.parametrize(
    "word, head", [("didn't", "did"), ("can't", "can"), ("won't", "will"), ("it's", "it")]
)
def test_contraction_head(word, head):
    assert tier1._contraction_head(word) == head


def test_stop_words_v1_unchanged():
    # v1 drops straight contractions and counts "need".
    doc_text = "Students need rest. I don't."
    with ff.measuring("v1"):
        doc = TextDoc(doc_text)
        assert doc.lower_words == ["students", "need", "rest", "i"]
        assert tier1.stop_word_ratio(doc) == pytest.approx(2 / 4)


@needs_spacy
def test_function_words_by_word_class():
    text = "Students need time to rest upon every bench."
    # to (PART), upon, every (DET); "need" here is a main verb
    assert _v(tier1.function_word_ratio, text) == pytest.approx(3 / 8)
    # v1's list counts "need" and "to" but not "upon" or "every"
    assert _v(tier1.function_word_ratio, text, "v1") == pytest.approx(2 / 8)


def test_function_words_without_spacy_keep_the_list(fs3, monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    doc = TextDoc("The dog and the cat.")
    assert tier1.function_word_ratio(doc) == pytest.approx(3 / 5)


@needs_spacy
def test_function_words_with_no_word_tokens(fs3):
    # every word was a number: the list path answers
    doc = TextDoc("12 34")
    assert tier1.function_word_ratio(doc) == 0.0


# ── Punctuation diversity ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "a, b",
    [
        # keyboard and word processor: same marks
        (
            'He said "stop" -- and left... then',
            "He said \u201cstop\u201d \u2014 and left\u2026 then",
        ),
        ("It's Max's ball.", "Its Maxs ball."),  # apostrophes in words are spelling
        ("The first-grade, self-made man.", "The first grade, self made man."),
        ("See John 3:16, page 20,000.", "See John 316, page 20000."),
        ("As shown [12], it holds.", "As shown, it holds."),
        ("Pages 10\u201312 and 1-3.", "Pages 1012 and 13."),
    ],
)
def test_punctuation_diversity_counts_chosen_marks(fs3, a, b):
    assert tier4.punctuation_diversity(TextDoc(a)) == tier4.punctuation_diversity(TextDoc(b))


def test_punctuation_marks_by_kind():
    counts = tier4.punctuation_marks_v3("Wait - what? (No!) A/B; x: 'hi' [sic] {x} end.")
    assert counts == {
        "dash": 1,
        "question": 1,
        "parenthesis": 2,
        "exclamation": 1,
        "slash": 1,
        "semicolon": 1,
        "colon": 1,
        "single_quote": 2,
        "bracket": 4,
        "period": 1,
    }
    assert tier4.punctuation_marks_v3("a -b") == {"hyphen": 1}


def test_punctuation_diversity_none(fs3):
    assert tier4.punctuation_diversity(TextDoc("no marks here")) == 0.0


def test_punctuation_diversity_v1_unchanged():
    assert _v(tier4.punctuation_diversity, "It's Max's ball.", "v1") > 0.9  # apostrophes counted


# ── Character trigram entropy ────────────────────────────────────────────────


def test_char_trigram_entropy_is_a_mean_over_pieces(fs3):
    text = "abcdefghij " * 300  # 3,300 characters: two full pieces and a short one
    doc = TextDoc(text)
    first = tier4._shannon_entropy(tier4._char_trigrams(doc.clean[:1500]))
    second = tier4._shannon_entropy(tier4._char_trigrams(doc.clean[1500:3000]))
    assert tier4.char_trigram_entropy(doc) == pytest.approx((first + second) / 2)


def test_char_trigram_entropy_short_text(fs3):
    assert tier4.char_trigram_entropy(TextDoc("ab")) == 0.0
    assert tier4.char_trigram_entropy(TextDoc("abcd")) == pytest.approx(1.0)


# ── v1 and fs2 never run the fs3 rules ───────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_fs3_rules_never_run_below_fs3(monkeypatch, measurement):
    def boom(*args, **kwargs):
        raise AssertionError("fs3 rule ran")

    for mod, names in (
        (tier1, ("_moving_average", "_function_word_ratio_v3", "_stop_word_ratio_v3",
                 "_avg_word_length_v3")),
        (tier4, ("_char_trigram_entropy_v3", "_punctuation_diversity_v3")),
        (tier5, ("_pos_ngram_entropy_v3", "_noun_verb_ratio_v3", "_adjective_rate_v3",
                 "_adverb_rate_v3", "_subordination_ratio_v3", "_clause_depth_mean_v3")),
    ):  # fmt: skip
        for name in names:
            monkeypatch.setattr(mod, name, boom)
    with ff.measuring(measurement):
        doc = TextDoc("When I got home, I don't think it's well-known -- e.g. pp. 3:16.")
        tier1.extract_tier1(doc)
        tier4.extract_tier4(doc)
        tier5.extract_tier5(doc)


# ── Nothing to measure ───────────────────────────────────────────────────────


@needs_spacy
def test_fragments_only_give_the_neutral_values(fs3):
    doc = TextDoc("Introduction. Part two.")  # no sentence of 3 words
    assert tier5.clause_depth_mean(doc) == 3.0
    assert tier5.subordination_ratio(doc) == 0.0


def test_subordination_without_spacy(fs3, monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    assert tier5.subordination_ratio(TextDoc(NESTED)) == 0.0


@needs_spacy
def test_function_words_when_the_parse_has_no_words(fs3, monkeypatch):
    # The word list and the parse disagree (no parsed word): the list answers.
    punct_only = TextDoc("...").spacy_doc
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: punct_only))
    assert tier1.function_word_ratio(TextDoc("The dog.")) == pytest.approx(1 / 2)


@needs_spacy
def test_clitic_pieces_are_not_words(fs3):
    doc = TextDoc("They're sure it isn't John's.")
    words = [t.text for t in doc.spacy_doc if tier5._is_word(t)]
    assert words == ["They", "sure", "it", "is", "John"]


class _Tok:
    """A stand-in parse token for the clause rules."""

    def __init__(self, i, dep, pos="VERB", tag="VBD", head=None, children=()):
        self.i, self.dep_, self.pos_, self.tag_ = i, dep, pos, tag
        self.head = head if head is not None else self
        self.children = list(children)


def test_dependent_clause_rule_branches():
    subj = _Tok(9, "nsubj", pos="PRON", tag="PRP")
    root = _Tok(0, "ROOT")
    # a noun-modifying clause with its own subject ("the claim he made")
    assert tier5._is_dependent_clause(_Tok(1, "acl", head=root, children=[subj]))
    # a third clause in a chain "that A, that B and that C" walks up to A
    first = _Tok(2, "ccomp", head=root, children=[subj])
    second = _Tok(3, "conj", head=first, children=[subj])
    third = _Tok(4, "conj", head=second, children=[subj])
    assert tier5._is_dependent_clause(third)
    # a joined main clause is not dependent
    assert not tier5._is_dependent_clause(_Tok(5, "conj", head=root, children=[subj]))
    # a finite auxiliary makes a subjectless clause finite ("as can be shown")
    aux = _Tok(6, "aux", pos="AUX", tag="MD")
    assert tier5._is_dependent_clause(_Tok(7, "advcl", tag="VBN", head=root, children=[aux]))
    assert not tier5._is_dependent_clause(_Tok(8, "advcl", tag="VBG", head=root))
