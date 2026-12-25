"""FEATURE_SET=3: eight habits renamed to what they can honestly measure.

Owner decision 2026-12-08: keep all seven, each counting what it can measure,
under a name that says exactly that. Under FEATURE_SET unset, 1 or 2 every
value, name and evidence output stays as it was.

    theological_register_score   theology words per 100 words (computation unchanged)
    perplexity_proxy             words outside the 3,000 most common (until 2026-12-24 word
                                 rarity against the 200 most common words)
    article_omission_rate        likely missing a, an, the (until 2026-12-24 singular nouns
                                 without a, an or the)
    semantic_field_concentration how often the same main nouns come back (Simpson 1949)
    structural_centrist_penalty  share of sentences that signal an argument step
    argument_sequence_likelihood mix of argument steps compared with past papers
    pronoun_ambiguity_rate       pronouns with more than one possible earlier noun

Owner decision 2026-12-10 adds an eighth:

    source_integration_style     quotes and cites sources (share of sentences)
"""

from __future__ import annotations

import math

import pytest

from original import evidence as ev
from original import explainer
from original.evidence_features import _COMPARISON_TEXT, _MEASURED, display_info, feature_info
from original.explainer import (
    FEATURE_PLAIN_NAMES,
    FEATURE_PLAIN_NAMES_V3,
    REWORDED_HABITS,
    plain_names,
)
from original.features import comparison_v3 as cv3
from original.features import feature_flags as ff
from original.features import opportunity, prosodic, tier3, tier7, tier9
from original.features.pipeline import extract_raw_features
from original.features.tier1 import TextDoc

with ff.measuring("fs3"):
    HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")

RENAMED = (
    "theological_register_score",
    "perplexity_proxy",
    "article_omission_rate",
    "semantic_field_concentration",
    "structural_centrist_penalty",
    "argument_sequence_likelihood",
    "pronoun_ambiguity_rate",
    "source_integration_style",
)

#: Renamed 2026-12-23: the new name is true of the repaired counter only.
RENAMED_WITH_FS3_WORDS = ("repetition_gap_entropy", "paraphrase_density")

#: Renamed 2026-12-24 with their definitions: turned round, counted per 100 words.
RENAMED_2026_12_24 = ("citation_position_pref", "subordination_ratio")


def _fs3(fn, text: str):
    with ff.measuring("fs3"):
        return fn(TextDoc(text))


def _flagged(text: str) -> tuple[list[str], int]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        spans, total = prosodic._pronoun_sites_v3(doc)
        return [doc.clean[a:b] for a, b in spans], total


# ── Names ────────────────────────────────────────────────────────────────────


def test_renamed_set_is_the_eight_and_the_habits_reworded_for_v1():
    # 2026-12-22: 19 live names now say what the v1 counter counts, so each of
    # those habits keeps a name of its own under fs3 as well.
    assert set(FEATURE_PLAIN_NAMES_V3) == (
        set(RENAMED) | set(RENAMED_WITH_FS3_WORDS) | set(RENAMED_2026_12_24) | set(REWORDED_HABITS)
    )


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_names_outside_fs3(measurement):
    with ff.measuring(measurement):
        assert plain_names() is FEATURE_PLAIN_NAMES
        for code in RENAMED:
            old = FEATURE_PLAIN_NAMES[code]
            assert ev.plain_name(code) == old[0].upper() + old[1:]
            assert ev.describe(code) == ev._descriptions()[code]
            if code == "argument_sequence_likelihood":
                assert feature_info()[code]["description"].startswith(_COMPARISON_TEXT[code])
            else:
                description, unit = _MEASURED[code]
                assert feature_info()[code] == {
                    "description": description,
                    "unit": unit,
                    "kind": "measured",
                }


def test_new_names_under_fs3():
    with ff.measuring("fs3"):
        names = plain_names()
        for code in RENAMED:
            new = FEATURE_PLAIN_NAMES_V3[code]
            assert names[code] == new
            assert ev.plain_name(code) == new[0].upper() + new[1:]
            name, description = ev.describe(code)
            assert name == ev.plain_name(code)
            assert description == feature_info()[code]["description"]
            assert description != ev._descriptions()[code][1]
        # Every other habit keeps its name.
        assert {c: n for c, n in names.items() if c not in FEATURE_PLAIN_NAMES_V3} == {
            c: n for c, n in FEATURE_PLAIN_NAMES.items() if c not in FEATURE_PLAIN_NAMES_V3
        }
        assert len(set(names.values())) == len(names)
    assert FEATURE_PLAIN_NAMES_V3["pronoun_ambiguity_rate"] == (
        "pronouns with more than one possible earlier noun"
    )


def test_explainer_reasons_use_the_measurement_names():
    from original.quantum.scoring import FeatureContribution
    from tests.test_explainer_branches import _make_result

    feature = FeatureContribution(
        code="perplexity_proxy",
        name="Perplexity Proxy",
        tier=7,
        contribution=-0.1,
        direction="destructive",
        baseline_value=0.4,
        submission_value=0.9,
        delta=0.5,
    )
    result = _make_result(action="monitor", deviation_score=0.5, destructive=[feature])
    with ff.measuring("v1"):
        v1 = explainer.explain(result)["top_reasons"]
    with ff.measuring("fs3"):
        v3 = explainer.explain(result)["top_reasons"]
    assert any("words outside the 200 most common" in r for r in v1)
    assert any("words outside the 3,000 most common" in r for r in v3)


def test_display_under_fs3_and_v1():
    with ff.measuring("v1"):
        assert display_info("article_omission_rate")["style"] == "compare"
        assert display_info("structural_centrist_penalty")["whole_paper"]
        assert (
            display_info("pronoun_ambiguity_rate")["of"] == "of sentences with he, she, it or they"
        )
        assert display_info("theological_register_score")["unit"] == "theology terms per 100 words"
        assert ev.LOCATABLE["pronoun_ambiguity_rate"].unit == (
            "share of sentences with a third-person pronoun"
        )
    with ff.measuring("fs3"):
        assert display_info("article_omission_rate")["style"] == "percent"
        structural = display_info("structural_centrist_penalty")
        assert structural["style"] == "percent" and "whole_paper" not in structural
        assert ev.whole_text_note("structural_centrist_penalty") == ev.NOT_POINTED_NOTE
        assert display_info("semantic_field_concentration")["style"] == "compare"
        assert display_info("pronoun_ambiguity_rate")["of"] == "of he, she, it and they pronouns"
        assert display_info("theological_register_score")["unit"] == "theology words per 100 words"
        assert ev.LOCATABLE["pronoun_ambiguity_rate"].unit == "share of third-person pronouns"
        assert "possible earlier nouns" in ev.LOCATABLE["pronoun_ambiguity_rate"].what


# ── v1 and FEATURE_SET=2 unchanged ───────────────────────────────────────────

PAPER = (
    "The minister met the king and the bishop. The bishop spoke to the king. Then he left "
    "the hall. It is clear that the plan failed. However, the people prayed in the church, "
    "and they asked God for grace. Therefore the king wrote a letter. For example, the "
    "letter named the bishop. I think the letter was wise. The dogs chased the cats, and "
    "they ran. Mary saw her friend at the market. The friend gave her a gift. She thanked "
    "him. The gift was a book about the king and the church."
)

#: Values of the untouched v1 code paths for PAPER (identical under fs2),
#: taken before this change.
V1_PAPER = {
    "theological_register_score": 0.0,
    "perplexity_proxy": 9.41957155998834,
    "semantic_field_concentration": 0.05,
    "structural_centrist_penalty": 0.5833333333333333,
    "pronoun_ambiguity_rate": 0.7142857142857143,
}
V1_SPACY_PAPER = {"article_omission_rate": 0.10752688172043012}
V1_STEP_LIKELIHOOD = 0.8708409572559864  # argument_sequence_likelihood, PAPER vs [PAPER]


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_values_unchanged_outside_fs3(measurement):
    with ff.measuring(measurement):
        raw = extract_raw_features(PAPER)
    for code, value in V1_PAPER.items():
        assert raw[code] == value, code
    if HAS_SPACY:
        for code, value in V1_SPACY_PAPER.items():
            assert raw[code] == value, code


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_registry_unchanged_outside_fs3(measurement):
    with ff.measuring(measurement):
        assert "semantic_field_concentration" not in opportunity.OPPORTUNITY_FEATURES
        assert "structural_centrist_penalty" not in opportunity.OPPORTUNITY_FEATURES
        doc = TextDoc(PAPER)
        flags = prosodic._pronoun_ambiguity_flags(doc)
        assert prosodic._pronoun_ambiguity_counts(doc) == (sum(f for _, f in flags), len(flags))


def test_argument_steps_comparison_unchanged_outside_fs3():
    from original.features import pipeline

    for measurement in ("v1", "fs2"):
        with ff.measuring(measurement):
            got = pipeline.compute_full_features(PAPER, [PAPER])["argument_sequence_likelihood"]
        assert got == V1_STEP_LIKELIHOOD  # the v1 Markov likelihood, not the fs3 mix


# ── 1. Theology words per 100 words (computation unchanged) ─────────────────


def test_theology_words_per_100_words():
    text = "The gospel speaks of grace. " + "The farmer walked to the barn every day. " * 4
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier3.theological_register_score(doc) == pytest.approx(2 / doc.word_count / 0.15)


# ── 2. Words outside the most common ─────────────────────────────────────────


def test_uncommon_words_are_a_share_and_v1_keeps_its_table():
    """Since 2026-12-24 fs3 reads a published list of about 3,000 words and
    reports a share (approved 2026-12-18). The bundled 200-word table, with
    made-up counts and one fixed score for every other word, is v1's alone."""
    tier7._load_word_freqs()
    assert len(tier7._WORD_FREQS) == 200
    with ff.measuring("fs3"):
        doc = TextDoc("The the zygote.")
        assert doc.lower_words == ["the", "the", "zygote"]
        # read from 100 words up (2026-12-24): one word in three of 120
        long = TextDoc("The the zygote. " * 40)
        assert tier7.perplexity_proxy(long) == pytest.approx(1 / 3)
    with ff.measuring("v1"):
        expected = (-2 * tier7._WORD_FREQS["the"] + 15.0) / 3
        assert tier7.perplexity_proxy(TextDoc("The the zygote.")) == pytest.approx(expected)


# ── 3. Singular nouns without a, an or the ───────────────────────────────────

ARTICLES = (
    "I have dog. The cat has a toy. My friend has a book. She has car. A boy has a pen. "
    "He has hat. The girl has a bag. The man has a hat. The woman has a cup. The baby "
    "has a ball."
)


@needs_spacy
def test_singular_nouns_without_an_article():
    with ff.measuring("fs3"):
        doc = TextDoc(ARTICLES)
        bare, eligible = prosodic.article_noun_sites(doc)
        assert [doc.clean[a:b] for a, b in bare] == ["dog", "car", "hat"]
        # 17 singular nouns head a phrase, "man" among them. (Until 2026-12-24
        # "man" was left out as a mass noun; the approved unit is every
        # singular common noun heading a phrase, so it is read, and "man"
        # without an article is simply never marked.)
        assert eligible == 17
        assert prosodic._article_omission_rate(doc) == pytest.approx(3 / 17)


# ── 4. How often the same main nouns come back ───────────────────────────────


@needs_spacy
def test_noun_repetition_is_simpsons_index():
    # 10 uses of "dog", 5 of "cat", 5 of "bird", 5 of "fish": N = 25.
    text = (
        "The dog saw the cat. The dog chased the bird. The dog watched the fish. "
        "The dog ran. The dog slept. "
    ) * 5
    with ff.measuring("fs3"):
        counts = prosodic.noun_lemma_counts(TextDoc(text))
    assert counts == {"dog": 25, "cat": 5, "bird": 5, "fish": 5}
    n = 40
    expected = (25 * 24 + 3 * 5 * 4) / (n * (n - 1))
    assert _fs3(prosodic._semantic_field_concentration, text) == pytest.approx(expected)


@needs_spacy
def test_noun_repetition_reads_plurals_as_one_noun_and_abstains_when_short():
    text = "The dog barked. The dogs barked. " * 10
    assert _fs3(prosodic._semantic_field_concentration, text) == pytest.approx(1.0)
    assert _fs3(prosodic._semantic_field_concentration, "The dog barked at the cat.") == 0.5
    with ff.measuring("fs3"):
        spec = opportunity.OPPORTUNITY_FEATURES["semantic_field_concentration"]
        assert spec.placeholder == 0.5 and spec.floor == prosodic.MIN_SIMPSON_NOUNS


# ── 5. Share of sentences that signal an argument step ───────────────────────


@needs_spacy
def test_share_of_sentences_with_an_argument_step():
    text = " ".join(
        [
            "The plan was set.",
            "The day was long.",
            "However, the rain came.",
            "Therefore we left.",
            "The car was red.",
        ]
        * 2
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier9.move_sequence_v3(doc) == ["N", "N", "K", "R", "N"] * 2
        assert tier9.extract_tier9_standalone(doc)["structural_centrist_penalty"] == 0.4
        assert tier9.move_opportunities(doc) == 10
        spec = opportunity.OPPORTUNITY_FEATURES["structural_centrist_penalty"]
        assert spec.placeholder == 0.5 and spec.floor == tier9.MIN_MOVE_SENTENCES


# ── 6. Mix of argument steps compared with past papers ───────────────────────


def test_step_mix_is_one_minus_jensen_shannon():
    this = {"moves": cv3.Counter({"N": 5, "K": 5})}
    past = [{"moves": cv3.Counter({"N": 6})}, {"moves": cv3.Counter({"N": 4})}]
    # P = (1/2, 1/2), Q = (1, 0), M = (3/4, 1/4).
    js = 0.5 * (0.5 * math.log2(0.5 / 0.75) + 0.5 * math.log2(0.5 / 0.25)) + 0.5 * math.log2(
        1 / 0.75
    )
    assert cv3.step_mix_similarity(this, past) == pytest.approx(1 - js)
    assert cv3.step_mix_similarity(this, [{"moves": cv3.Counter({"K": 5, "N": 5})}]) == 1.0
    assert cv3.step_mix_similarity(this, [{"moves": cv3.Counter({"Q": 10})}]) == 0.0
    # Fewer than MIN_MOVE_SENTENCES on a side: no reading.
    assert cv3.step_mix_similarity({"moves": cv3.Counter({"N": 3})}, past) is None
    assert cv3.step_mix_similarity(this, [{"moves": cv3.Counter({"N": 3})}]) is None


@needs_spacy
def test_step_mix_in_the_full_comparison():
    from original.features import pipeline

    argued = " ".join(["However, the rain came.", "Therefore we left."] * 6)
    plain = " ".join(["The plan was set.", "The day was long."] * 6)
    with ff.measuring("fs3"):
        same = pipeline.compute_full_features(argued, [argued])["argument_sequence_likelihood"]
        apart = pipeline.compute_full_features(argued, [plain])["argument_sequence_likelihood"]
    assert same == 1.0
    assert apart == 0.0


# ── 7. Pronouns with more than one possible earlier noun ─────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, flagged, total",
    [
        # Two people before "he": the textbook case.
        ("The minister met the king. Then he left.", ["he"], 1),
        # Names count as people; "garden" is not a person.
        ("John met Paul in the garden. He smiled.", ["He"], 1),
        # The queen is the only noun "she" agrees with (a king is male).
        ("The king met the queen. She smiled.", [], 1),
        # Only one person before "he"; cows are plural.
        ("The farmer fed the cows. He went home.", [], 1),
        # Two plural nouns before "they".
        ("The dogs chased the cats. They ran away.", ["They"], 1),
        # Two singular things before "it".
        ("The plan had a flaw. It failed.", ["It"], 1),
        # A dummy "it" refers to nothing: not read at all.
        ("The plan had a flaw and a cost. It is clear that the plan failed.", [], 0),
        # The reverent capitalised Him is left out.
        ("God loved the prophet and the king. The people praised Him.", [], 0),
        # A name after "in" is a place, not a person.
        ("Lincoln spoke in Springfield. He was tired.", [], 1),
        # Repeating one noun is one candidate; the sentence two back is not read.
        ("The king ruled. The bishop prayed. The king ruled again. He slept.", [], 1),
    ],
)
def test_pronoun_candidates(text, flagged, total):
    assert _flagged(text) == (flagged, total)


@needs_spacy
def test_pronoun_share_and_its_opportunity_count():
    text = "The minister met the king. Then he left. The farmer fed the cows. He went home."
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert prosodic._pronoun_ambiguity_counts(doc) == (1, 2)
        assert prosodic._pronoun_ambiguity_rate(doc) == 0.5
        assert prosodic._pronoun_ambiguity_rate(TextDoc("The cat sat on the mat.")) == 0.5
        assert opportunity.opportunity_counts(text)["pronoun_ambiguity_rate"] == 2
        assert (
            opportunity.opportunity_counts("The cat sat on the mat.")["pronoun_ambiguity_rate"] == 0
        )


@needs_spacy
def test_evidence_quotes_exactly_the_counted_pronouns():
    with ff.measuring("fs3"):
        doc = TextDoc(PAPER)
        counted, total = prosodic._pronoun_ambiguity_counts(doc)
        assert counted >= 2 and total > counted
        reading = ev.read_paper(PAPER, "pronoun_ambiguity_rate")
        assert reading.places is not None  # the count rebuilt the value: not failed closed
        assert len(reading.places) == counted
        assert reading.value == prosodic._pronoun_ambiguity_rate(doc) == counted / total
        marked = [PAPER[p.start : p.end] for p in reading.places]
        assert all(m.lower() in prosodic._PRONOUN_AGREEMENT for m in marked)
        assert marked == [doc.clean[a:b] for a, b in prosodic.pronoun_ambiguity_spans(doc)]


@needs_spacy
def test_fs3_values_inside_their_bounds():
    """On the scale of the bounds in force under fs3 (features/norm_v3.py: the
    fs3 table where a habit has an entry, NORM_BOUNDS otherwise).

    The fs3 table's bounds are the calibration corpus's P05/P95 with a 5%
    margin, so a real paper can sit past either end and is clipped there:
    this 93-word paper has no article omissions (0.0, under lo = P05) and,
    with few nouns, a high noun concentration (above hi). What must hold is
    the scale: every value within one bound width of its bounds, which a
    units slip (a share read as a rate per 100 words) would break."""
    from original.features import norm_v3

    with ff.measuring("fs3"):
        raw = extract_raw_features(PAPER)
        for code in (
            "article_omission_rate",
            "semantic_field_concentration",
            "structural_centrist_penalty",
            "pronoun_ambiguity_rate",
        ):
            lo, hi = norm_v3.bounds(code)
            width = hi - lo
            assert lo - width <= raw[code] <= hi + width, code


# ── Habit audit 2026-12-10: same name, new fs3 words ─────────────────────────

RECOUNTED = (
    "imperative_density",
    "dash_rate",
    "discourse_marker_density",
    "additive_ratio",
    "adversative_ratio",
    "causal_ratio",
    "temporal_ratio",
    "subordination_ratio",
    "vocabulary_introduction_rate",
    "repetition_gap_entropy",
    "sentence_length_variance",
    "burstiness",
)


@pytest.mark.parametrize("code", RECOUNTED)
def test_recounted_habits_keep_their_name_and_get_fs3_words(code):
    with ff.measuring("v1"):
        v1_name, v1_text = ev.describe(code)
        assert (v1_name, v1_text) == ev._descriptions()[code]
    with ff.measuring("fs3"):
        name, text = ev.describe(code)
        # Reworded for v1 on 2026-12-22, or renamed under fs3 later,
        # so its fs3 name is a different one.
        renamed = REWORDED_HABITS | set(RENAMED_WITH_FS3_WORDS) | set(RENAMED_2026_12_24)
        assert (name == v1_name) is (code not in renamed)
        assert text == feature_info()[code]["description"] != v1_text


def test_the_2026_12_23_names_are_true_of_the_counters_that_carry_them():
    """Each new name against its counter, so an untrue one fails here."""
    # Three times each: since 2026-12-24 the habit is a share of the crediting
    # sentences and is not read from fewer than three of them.
    quoted = 'According to Smith, "the rain fell for nine days." We went home after that. ' * 3
    unquoted = "According to Smith the rain fell for nine days. We went home after that. " * 3
    with ff.measuring("fs3"):
        assert ev.plain_name("paraphrase_density") == "Credited ideas not in quotation marks"
        assert ev.plain_name("repetition_gap_entropy") == "How bunched-up repeated words are"
        assert extract_raw_features(unquoted)["paraphrase_density"] == 1
        assert extract_raw_features(quoted)["paraphrase_density"] == 0
        # A share since 2026-12-24, not a rate per 100 words.
        assert display_info("paraphrase_density")["of"] == "of sentences that credit a source"
    with ff.measuring("v1"):
        # The live counter counts both, so it does not get that name.
        assert extract_raw_features(quoted)["paraphrase_density"] > 0
        assert ev.plain_name("paraphrase_density") == "Paraphrases credited to sources"
        # The live list counter needs three joining words, as its card now says.
        chain = "We saw cats and dogs and birds{} there."
        assert extract_raw_features(chain.format(""))["polysyndeton_ratio"] == 0.5
        assert extract_raw_features(chain.format(" and fish"))["polysyndeton_ratio"] == 1.0
        assert "three times or more" in ev.describe("polysyndeton_ratio")[1]
        # A comma list needs a comma after every item to be seen at all.
        assert extract_raw_features("We had milk, eggs, and tea there.")["polysyndeton_ratio"] == 0
        assert extract_raw_features("We had milk, eggs and tea there.")["polysyndeton_ratio"] == 0.5
        assert "a comma after every item" in ev.describe("polysyndeton_ratio")[1]


def test_fs3_words_describe_the_audit_rules():
    with ff.measuring("fs3"):
        assert ev.plain_name("source_integration_style") == "Quotes and cites sources"
        assert "0 when nothing is quoted or cited" in ev.describe("source_integration_style")[1]
        assert "number ranges" in ev.describe("dash_rate")[1]
        assert "no subject" in ev.describe("imperative_density")[1]
        assert "every use counted" in ev.describe("causal_ratio")[1]
        assert display_info("subordination_ratio")["unit"] == "subordinate clauses per 100 words"
        assert ev.LOCATABLE["temporal_ratio"].what.endswith("every use)")
        assert "Mix of short and long" in ev.describe("sentence_length_variance")[1]
    with ff.measuring("v1"):
        # 2026-12-22: the live counter does not count quotations or bracket
        # references, so its name says what it does count.
        assert ev.plain_name("source_integration_style") == "Own sentence after a source"
        assert ev.LOCATABLE["temporal_ratio"].what.endswith("first use of each)")
