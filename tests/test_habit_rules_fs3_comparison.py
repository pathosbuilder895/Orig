"""FEATURE_SET=3 rules for the seven comparison habits (features/comparison_v3.py).

Each comparison habit compares the paper with the student's past papers and
never enters the score. Under fs3 each counts what its teacher-facing name
says; each case below is a false reading of the v1 code, worked on a small
text, or a real reading the fs3 rule must keep. Under FEATURE_SET unset / 1 /
2 every value is the v1 one and the fs3 module is never called.
"""

from __future__ import annotations

import math

import pytest

from original.features import comparison_v3 as cv3
from original.features import feature_flags as ff
from original.features import pipeline
from original.features.baseline_scope import NOT_COMPUTED_FOR_BASELINES
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")

FARM = (
    "The farmer walked to the barn in the morning. He fed the cows and the horses. "
    "The barn was cold, and the animals were hungry. After the chores he went home to eat. "
    "His wife had cooked eggs and bread for the family. The children were still asleep "
    "upstairs. "
) * 3
PHYSICS = (
    "Quantum mechanics describes particles with wave functions. The equations predict "
    "probabilities. Physicists measure spin and momentum in laboratories. Experiments "
    "confirm the theory with precision. "
) * 3


def _fs3(text: str, past: list[str]) -> dict[str, float]:
    with ff.measuring("fs3"):
        return pipeline.compute_full_features(text, past)


def _v1_direct(text: str, past: list[str]) -> dict[str, float]:
    """The v1 comparison path exactly as it was, called piece by piece."""
    sub = pipeline.extract_profiles(text)
    base = pipeline.build_aggregate_baseline_profiles(past)
    out = pipeline.normalise_comparison_features(pipeline.compute_comparison_features(sub, base))
    out.update(pipeline.compute_tier9_comparison(sub, base))
    out.update(pipeline.compute_tier10_comparison(sub, base))
    out.update(pipeline.compute_tier11_comparison(sub, base))
    return out


# ── v1 unchanged ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("feature_set", [None, "1", "2"])
def test_v1_values_unchanged_and_fs3_never_runs(monkeypatch, feature_set):
    if feature_set is None:
        monkeypatch.delenv("FEATURE_SET", raising=False)
    else:
        monkeypatch.setenv("FEATURE_SET", feature_set)

    def boom(*a, **k):
        raise AssertionError("comparison_v3 ran outside FEATURE_SET=3")

    monkeypatch.setattr(cv3, "compare", boom)
    monkeypatch.setattr(cv3, "paper_profile", boom)
    got = pipeline.compute_full_features(PHYSICS, [FARM, FARM])
    want = _v1_direct(PHYSICS, [FARM, FARM])
    for code in NOT_COMPUTED_FOR_BASELINES:
        assert got[code] == want[code], code


# ── Letter patterns and small words: JSD over whole profiles ────────────────


def test_jsd_textbook_values():
    assert cv3.jensen_shannon_bits({"a": 1}, {"a": 5}) == 0.0
    assert cv3.jensen_shannon_bits({"a": 1}, {"b": 1}) == 1.0
    # P = (1/2, 1/2), Q = (1, 0): M = (3/4, 1/4); JSD = 1/2 KL(P||M) + 1/2 KL(Q||M)
    want = 0.5 * (0.5 * math.log2(0.5 / 0.75) + 0.5 * math.log2(0.5 / 0.25)) + 0.5 * math.log2(
        1 / 0.75
    )
    assert cv3.jensen_shannon_bits({"a": 1, "b": 1}, {"a": 2}) == pytest.approx(want)


def test_chance_corrected_divergence():
    # Size-weighted JSD minus (K - 1) / (2 N ln 2) (Grosse et al. 2002).
    assert cv3.excess_divergence_bits({"a": 1}, {"b": 1}) == pytest.approx(
        1 - 1 / (4 * math.log(2))
    )
    # Equals (G - dof) / (2 N ln 2) from the textbook G test.
    from scipy.stats import chi2_contingency

    p, q = {"a": 7, "b": 2, "c": 1}, {"a": 20, "b": 25, "c": 5}
    g, _, dof, _ = chi2_contingency(
        [[7, 2, 1], [20, 25, 5]], correction=False, lambda_="log-likelihood"
    )
    assert cv3.excess_divergence_bits(p, q) == pytest.approx((g - dof) / (2 * 60 * math.log(2)))
    # A small sample that differs by chance alone reads 0, not drift.
    assert cv3.excess_divergence_bits({"a": 3, "b": 1}, {"a": 60, "b": 40}) == 0.0


def test_same_text_as_three_past_papers_reads_no_drift():
    # v1: add-one smoothing over the SUM of three top-200 lists made a paper
    # read as drifting from three copies of itself.
    with ff.measuring("v1"):
        v1 = pipeline.compute_full_features(FARM, [FARM, FARM, FARM])
    assert v1["char_trigram_profile_divergence"] > 0
    assert v1["function_word_profile_divergence"] > 0
    fs3 = _fs3(FARM, [FARM, FARM, FARM])
    assert fs3["char_trigram_profile_divergence"] == 0.0
    assert fs3["function_word_profile_divergence"] == 0.0


def test_other_writer_drifts():
    fs3 = _fs3(PHYSICS, [FARM, FARM, FARM])
    assert fs3["char_trigram_profile_divergence"] > 0.1


def test_function_word_beyond_top_30_still_counts():
    # v1 kept each paper's 30 most frequent function words, so a word used
    # less often than those 30 counted as never used. fs3 counts every one.
    with ff.measuring("fs3"):
        doc = TextDoc(FARM + " Nevertheless we stayed although it rained until noon.")
        counts = cv3.function_word_counts(doc)
    assert counts["although"] == 1 and counts["until"] == 1 and counts["the"] > 10


def test_short_paper_has_no_function_word_reading():
    fs3 = _fs3("The cat sat.", [FARM, FARM, FARM])
    assert fs3["function_word_profile_divergence"] == cv3.NO_READING


# ── Usual topics ─────────────────────────────────────────────────────────────


@needs_spacy
def test_topic_closeness_reads_the_right_way_round(monkeypatch):
    # The pilot has no sentence-transformers, so v1 reads word lists there. The
    # test asks for that reading: whether it got it used to depend on which
    # test had run before it on a machine that does have the library.
    from original.features import tier10

    monkeypatch.setattr(tier10, "_st_model", None)
    monkeypatch.setattr(tier10, "_st_failed", True)
    # v1 compared column i of one paper's own 300-word TF-IDF vocabulary with
    # column i of another's: the identical paper read 0.30, a paper on
    # quantum physics 0.5.
    with ff.measuring("v1"):
        same = pipeline.compute_full_features(FARM, [FARM])["semantic_centroid_proximity"]
        other = pipeline.compute_full_features(PHYSICS, [FARM])["semantic_centroid_proximity"]
    assert same < other
    assert _fs3(FARM, [FARM])["semantic_centroid_proximity"] == pytest.approx(1.0)
    assert _fs3(PHYSICS, [FARM])["semantic_centroid_proximity"] == pytest.approx(0.0)


# ── Mistakes ─────────────────────────────────────────────────────────────────

NOT_MISTAKES = "When he arrived, we left. We saw a big old red barn, e.g., the one by the road."


@needs_spacy
def test_v1_counted_correct_writing_as_mistakes():
    from original.features.tier11 import _extract_error_profile

    with ff.measuring("v1"):
        v1 = _extract_error_profile(TextDoc(NOT_MISTAKES))
    assert v1["comma_splice"] > 0 and v1["adj_chain"] > 0 and v1["punct_error"] > 0
    with ff.measuring("fs3"):
        assert cv3.mistake_counts(TextDoc(NOT_MISTAKES)) == {
            "comma_splice": 0,
            "doubled_word": 0,
            "doubled_punctuation": 0,
        }


@needs_spacy
def test_real_mistakes_are_counted():
    text = "It was cold outside, I wore my coat. I saw the the dog,, then I left."
    with ff.measuring("fs3"):
        assert cv3.mistake_counts(TextDoc(text)) == {
            "comma_splice": 1,
            "doubled_word": 1,
            "doubled_punctuation": 1,
        }


@pytest.mark.parametrize(
    "text",
    [
        "He had had enough.",
        "She said that that was fine.",
        "What it is is clear.",
        "He gave her her book.",
        "I told you you would win.",
    ],
)
def test_grammatical_doubles_are_not_mistakes(text):
    with ff.measuring("fs3"):
        assert cv3.doubled_word_spans(TextDoc(text)) == []


@pytest.mark.parametrize(
    "text",
    [
        "We waited... and waited.",
        "Pagodas, rupees, &c., were paid.",
        "Fred., bring that roller here.",
        "About fifteen per cent., and more.",
        "Hurra, Fred.! run.",
        "It cost 1,,000 pounds.",
        "Paragraph 1.E.. applies.",
        "Really?! he said.",
    ],
)
def test_not_doubled_punctuation(text):
    with ff.measuring("fs3"):
        assert cv3.doubled_punctuation_spans(TextDoc(text)) == []


@pytest.mark.parametrize(
    "text",
    [
        "The Directors declare,; and then left.",
        "To the creditors,? Did they pay?",
        "Is it worth it?, he asked.",
        "Stop!! Now.",
        "It ended there..",
        "She left,, quietly.",
    ],
)
def test_doubled_punctuation(text):
    with ff.measuring("fs3"):
        assert len(cv3.doubled_punctuation_spans(TextDoc(text))) == 1


def test_equal_rate_test():
    # Same rate on both sides: nothing unusual.
    assert cv3.equal_rate_p_value(1, 100, 3, 300) == pytest.approx(1.0)
    # Ten mistakes in 100 words against none in 900: clearly different.
    assert cv3.equal_rate_p_value(10, 100, 0, 900) < 1e-6
    # No mistake on either side: nothing to compare.
    assert cv3.equal_rate_p_value(0, 100, 0, 300) is None
    # Exact binomial: k=2, p=1/2, seen 2 -> P(2)+P(0) = 0.5
    assert cv3.equal_rate_p_value(2, 100, 0, 100) == pytest.approx(0.5)


def _profile(mistakes, n_words=1000):
    return {"mistakes": Counter(mistakes), "n_words": n_words}


from collections import Counter  # noqa: E402


def test_one_mistake_is_not_a_different_rate():
    # v1: 1 - |s - b| / (b + 0.01) read 0 ("completely different rate") for
    # one mistake in 1,000 words against a mistake-free past paper, and 0.09
    # the other way round. One mistake in either of two equal-length papers
    # is unremarkable.
    one = _profile({"comma_splice": 1, "doubled_word": 0, "doubled_punctuation": 0})
    none = _profile({"comma_splice": 0, "doubled_word": 0, "doubled_punctuation": 0})
    a = cv3.mistake_rate_consistency(one, [none])
    b = cv3.mistake_rate_consistency(none, [one])
    assert a == pytest.approx(1.0) and b == pytest.approx(1.0)
    with ff.measuring("v1"):
        from original.features.tier11 import compute_tier11_comparison

        def v1(s, b):
            return compute_tier11_comparison(
                {"_error_profile": {"comma_splice": s}}, {"_error_profiles": [{"comma_splice": b}]}
            )["stumble_rate_consistency"]

        assert v1(0.1, 0.0) == 0.0 and v1(0.0, 0.1) < 0.1
    assert cv3.mistake_rate_consistency(none, [none, none]) is None


def test_mistake_mix_needs_mistakes():
    # v1 read "same mix" (1.0) for two papers with no mistakes at all.
    with ff.measuring("v1"):
        v1 = pipeline.compute_full_features(PHYSICS, [FARM, FARM])
    assert v1["error_kl_divergence"] == 1.0
    few = _profile({"comma_splice": 2, "doubled_word": 0, "doubled_punctuation": 0})
    many = _profile({"comma_splice": 6, "doubled_word": 0, "doubled_punctuation": 0})
    other = _profile({"comma_splice": 0, "doubled_word": 6, "doubled_punctuation": 0})
    assert cv3.mistake_mix_similarity(few, [many]) is None
    assert cv3.mistake_mix_similarity(many, [many]) == 1.0
    assert cv3.mistake_mix_similarity(many, [other]) == 0.0


# ── Mix of argument steps (fs3) ──────────────────────────────────────────────


def test_argument_steps_are_compared_by_their_mix_under_fs3():
    # The order of fs3 steps is no more likely than the same steps shuffled
    # (validation/habit_accuracy/comparison_check.py), so fs3 compares the mix:
    # the same paper as its own past papers is the same mix.
    assert _fs3(FARM, [FARM, FARM, FARM])["argument_sequence_likelihood"] == 1.0
    # v1 read FARM and PHYSICS (all "neutral" sentences) as equally "usual".
    with ff.measuring("v1"):
        a = pipeline.compute_full_features(FARM, [FARM])["argument_sequence_likelihood"]
        b = pipeline.compute_full_features(PHYSICS, [FARM])["argument_sequence_likelihood"]
    assert a == b


def test_all_values_inside_unit_range():
    for v in _fs3(PHYSICS, [FARM, FARM, FARM]).values():
        assert 0.0 <= v <= 1.0


def test_no_past_papers_leaves_placeholders():
    out = _fs3(FARM, [])
    for code in NOT_COMPUTED_FOR_BASELINES:
        assert out[code] == 0.5


# ── Edges: nothing to read ───────────────────────────────────────────────────


def test_period_and_comma_after_a_full_word_is_doubled():
    with ff.measuring("fs3"):
        assert len(cv3.doubled_punctuation_spans(TextDoc("We sold the house., then left."))) == 1


def test_edges_without_data(monkeypatch):
    assert cv3.jensen_shannon_bits({}, {"a": 1}) == 0.0
    assert cv3.excess_divergence_bits({"a": 2}, {"a": 5}) == 0.0  # one outcome only
    empty = {"trigrams": Counter(), "function_words": Counter(), "content": Counter()}
    full = {"trigrams": Counter("abc"), "function_words": Counter(), "content": Counter("x" * 30)}
    assert cv3.trigram_divergence(empty, [full]) is None
    assert cv3.topic_proximity(full, [empty]) is None
    assert cv3.compare(FARM, ["", ""]) == {}
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    with ff.measuring("fs3"):
        assert cv3.content_counts(TextDoc(FARM)) == Counter()
