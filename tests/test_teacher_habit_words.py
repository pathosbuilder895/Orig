"""T6: a habit's name and words say what its live counter counts.

``CASES`` holds one example per reworded habit: text in, count out, on the
live (v1) counter. When a counter is repaired its example fails here, which is
the reminder to change the words back.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from original import evidence as ev
from original.evidence_features import feature_info
from original.explainer import (
    FEATURE_DESCRIPTIONS_V3,
    FEATURE_PLAIN_NAMES,
    FEATURE_PLAIN_NAMES_V3,
    REWORDED_HABITS,
    plain_names,
)
from original.features import feature_flags as ff
from original.features.pipeline import extract_raw_features

SUITE = Path(__file__).resolve().parents[1] / "demo" / "original"
FILL = " The town was quiet and the road was long."
OWN = " My reading of that passage differs because grace demands serious moral effort today."
NEW_WORDS = " ".join(
    f"{a}{b}ing" for a in "bcdfghjk" for b in ("at", "in", "on", "up", "er", "ab", "og", "il")
)
SPLIT = "If you have time, you should visit the place. The dog was old. The cat was thin."
OPEN_ENDS = "\n\n".join(["The town was quiet that night. But what did it mean?"] * 5)


def _v(code: str, text: str) -> float:
    with ff.measuring("v1"):
        return extract_raw_features(text)[code]


#: (habit, text, what the live counter returns for it). ``None``: see the text pair below.
CASES = [
    ("passive_voice_ratio", "The dog was walked.", 1.0),
    ("passive_voice_ratio", "The dog was tired.", 1.0),
    ("passive_voice_ratio", "The ball was thrown.", 0.0),
    ("passive_voice_ratio", "A song was sung.", 0.0),
    (
        "sentence_opener_variety",
        "Dogs bark. Running helps. In winter we ski. Nobody came. Sam left. Why go?",
        0.0,
    ),
    ("source_integration_style", "Calvin argues that grace is free." + OWN + FILL, 1.0),
    ("source_integration_style", "Grace is free (Smith 2020)." + OWN + FILL, 0.0),
    ("appeal_to_authority_density", "According to Smith it rained.", 20.0),
    ("appeal_to_authority_density", "We live in the United States now.", 100 / 7),
    ("appeal_to_authority_density", "Smith argued it rained.", 0.0),
    ("appeal_to_authority_density", "Smith claimed it rained.", 0.0),
    ("that_which_ratio", "The dog that is old barked. The car, which was red, stopped.", 1.0),
    ("citation_style_consistency", "It rained (Smith 2020). It hailed (Jones 45)." + FILL, 0.0),
    ("perplexity_proxy", "dog " * 30, 15.0),
    ("perplexity_proxy", "lemur " * 30, 15.0),
    ("vocabulary_introduction_rate", "the dog ran home " * 20, 1.0),
    ("filler_hedge_cluster_rate", "Perhaps it rained. " * 4 + FILL * 10, 0.0),
    ("filler_hedge_cluster_rate", ("Perhaps it rained." + FILL + " ") * 4, 0.0),
    (
        "clausulae_consistency",
        "We saw the cat. They ate the fish. He hit the ball. I like the sun. You met the man.",
        1.0,
    ),
    (
        "clausulae_consistency",
        "We saw the table. They ate the apple. He hit the window. You met the doctor.",
        1.0,
    ),
    ("catastrophe_index", OPEN_ENDS, 0.0),
    ("clausula_type_consistency", "We went home. " * 4, 1.0),
    ("clausula_shape_preference", "He is here at home.", 0.5),
    ("clausula_shape_preference", "She was very happy.", 0.5),
    ("error_topology_consistency", "\n\n".join([SPLIT] * 3), 1.0),
    (
        "article_omission_rate",
        "The dog sat in the house and we all went to the town today.",
        0.0,
    ),
    ("comma_splice_rate", "If you have time, you should visit the place.", 1.0),
    ("comma_splice_rate", "The dog barked, it scared the children.", 0.0),
    ("semantic_field_concentration", "The contract contrast control contain continue. " * 3, 1.0),
    ("ibid_usage_rate", "Grace is free (Smith 2020). It holds, ibid. again." + FILL, 0.5),
    (
        "ibid_usage_rate",
        "Grace is free (Smith 2020).\n\nNotes\n1. Smith, Grace, 45.\n2. Ibid., 46.\n3. Ibid., 47.",
        0.0,
    ),
]


@pytest.mark.parametrize("code,text,count", CASES)
def test_the_words_match_what_the_live_counter_does(code, text, count):
    assert _v(code, text) == pytest.approx(count, abs=1e-6)


def test_three_habits_are_told_by_comparing_two_texts():
    # New words all the time reads LOWER than the same words over and over.
    assert _v("vocabulary_introduction_rate", NEW_WORDS) < 0.6
    # Sentences that share words with only one other sentence, against none sharing any.
    some = "The dog ran home. The dog ran fast. The lemon tree grew tall. Rivers cut deep valleys."
    none = "Alpha beta gamma delta. Zeta theta kappa pi. Rivers cut deep valleys."
    assert _v("semantic_field_dispersion", some) > _v("semantic_field_dispersion", none) == 0.0
    # "in his house" is counted although it is correct English.
    assert _v("article_omission_rate", "The dog sat in his house and we all went to bed today.") > 0


def test_every_reworded_habit_has_an_example():
    told_by_pair = {"semantic_field_dispersion"}
    assert {c for c, _, _ in CASES} | told_by_pair == set(REWORDED_HABITS)
    assert len(REWORDED_HABITS) == 19


def test_the_page_and_the_report_say_the_same_words():
    with ff.measuring("v1"):
        for code in REWORDED_HABITS:
            assert ev._name_and_description(code) == ev._descriptions()[code]
        rows = ev.build_all_features(
            "The dog was walked." + FILL, [("1", FILL * 2), ("2", FILL * 3)]
        )
        for row in rows:
            if row["code"] in REWORDED_HABITS:
                assert row["description"] == ev._descriptions()[row["code"]][1]
            elif row["code"] == "comma_rate":
                assert row["description"] == feature_info()["comma_rate"]["description"]


def test_a_name_that_opens_with_a_quotation_mark_is_capitalised_after_it():
    with ff.measuring("v1"):
        assert ev.plain_name("passive_voice_ratio") == '"Was" or "is" + -ed/-en words'
        assert ev.plain_name("comma_rate") == "Comma usage"


def test_the_repaired_counters_keep_their_own_names_and_words():
    with ff.measuring("fs3"):
        names = plain_names()
        for code in REWORDED_HABITS:
            assert code in FEATURE_PLAIN_NAMES_V3
            assert names[code] != FEATURE_PLAIN_NAMES[code]
            name, words = ev.describe(code)
            assert name == ev.plain_name(code)
            assert words and words != ev._descriptions()[code][1]
        assert len(set(names.values())) == len(names)
        assert (
            ev.describe("passive_voice_ratio")[1] == FEATURE_DESCRIPTIONS_V3["passive_voice_ratio"]
        )
        assert "“was thrown” counts" in ev.describe("passive_voice_ratio")[1]
    assert set(FEATURE_DESCRIPTIONS_V3) <= set(FEATURE_PLAIN_NAMES_V3)


@pytest.mark.parametrize("page", ["writing-state.html", "evidence.html"])
def test_a_line_above_the_habits_says_some_counts_are_rough(page):
    text = (SUITE / page).read_text(encoding="utf-8")
    line = (
        "Some habits are rough counts. Read the sentences beside them before you draw "
        "any conclusion."
    )
    assert line in re.sub(r"\s+", " ", text)


# ── FEATURE_SET=3: the words of the counters repaired on 2026-12-24 ──────────

#: habit -> (its name, words its description must hold). The floors are the
#: counters' own, checked below.
REPAIRED = {
    "vowel_sonority_ratio": ("Share of long vowel sounds", "Higher means"),
    "clausula_shape_preference": ("Light or heavy sentence endings", "Higher means"),
    "clausula_type_consistency": ("Same kind of word at sentence ends", "Higher means"),
    "clausulae_consistency": ("Sentences ending on a beat", "share of sentences"),
    "stress_entropy_unigram": ("Balance of stressed syllables", "Higher means"),
    "stress_entropy_bigram": ("Variety in syllable rhythm", "Higher means"),
    "catastrophe_index": ("Paragraphs that end open", "share of paragraphs"),
    "arc_resolution_score": ("Shorter sentences toward the end", "last quarter"),
    "article_omission_rate": ("Likely missing a, an, the", "0 does not prove"),
    "error_topology_consistency": ("Where comma splices fall", "Higher means"),
    "chiasmus_rate": ("Mirrored sentence patterns (A-B-B-A)", "so rare"),
    "signal_verb_entropy": ("Variety of citing verbs", "Higher means"),
    "signal_verb_assertiveness": ("Strength of citing verbs", "Higher means"),
    "source_loyalty_index": ("Returning to the same authors", "Higher means"),
    "citation_position_pref": ("Naming sources in the sentence", "Higher means"),
    "paraphrase_density": ("Credited ideas not in quotation marks", "do not quote it"),
    "citation_style_consistency": ("Share of citations in one format", "a mix reads lower"),
    "ibid_usage_rate": ("Use of ibid. and op. cit.", "the share"),
    "block_quote_rate": ("Use of block quotes", "is not counted"),
    "citation_density_cv": ("Bunching of citations", "mostly chance"),
    "list_marker_preference": ("List style (numbers, bullets)", "the assignment decides"),
    "burstiness": ("Mix of short and long sentences", "higher when"),
    "perplexity_proxy": ("Words outside the 3,000 most common", "Higher means"),
    "vocabulary_introduction_rate": ("How early new words appear", "Higher means"),
    "repetition_gap_entropy": ("How bunched-up repeated words are", "(higher)"),
    "transition_predictability": ("Word overlap between neighbouring paragraphs", "Higher means"),
    "filler_hedge_cluster_rate": ("Softening words piled together", "two or more"),
    "sentence_opener_variety": ("Variety in sentence starters", "Higher means"),
    "cohesion_device_ratio": ("Words tying the text together", "Higher means"),
    "structural_centrist_penalty": (
        "Share of sentences that signal an argument step",
        "Higher means",
    ),
    "argument_sequence_likelihood": (
        "Mix of argument steps compared with past papers",
        "Higher means",
    ),
    "theological_register_score": ("Theology words per 100 words", "reads higher"),
    "thematic_progression_score": ("Building on the previous sentence", "Higher means"),
    "subordination_ratio": ("Subordinate clauses per 100 words", "Higher means"),
    "conclusion_strategy_score": ("How the conclusion is built", "asks a question"),
    "metric_flatness_score": ("Rhythm evenness across paragraphs", "mostly chance"),
}


@pytest.mark.parametrize("code", sorted(REPAIRED))
def test_the_words_of_a_repaired_habit(code):
    name, holds = REPAIRED[code]
    with ff.measuring("fs3"):
        shown, words = ev.describe(code)
        page_name, page_words = ev._name_and_description(code)
    assert (shown, page_name) == (name, name)
    assert holds in words
    # One text: the page, the list and the feature table never disagree.
    with ff.measuring("fs3"):
        assert words == page_words == feature_info()[code]["description"]
    if code != "argument_sequence_likelihood":  # carries the shared "not compared" note
        assert len(words.split()) <= 60
    for jargon in ("entropy", "spaCy", "Jaccard", "Gini", "extractor", "spelling rule", "κ"):
        assert jargon not in words


@pytest.mark.parametrize(
    "code,said",
    [
        ("clausulae_consistency", "under 8 sentences"),
        ("clausula_type_consistency", "under 8 sentences"),
        ("clausula_shape_preference", "under 8 sentences"),
        ("sentence_opener_variety", "under 8 sentences"),
        ("arc_resolution_score", "under 12 sentences"),
        ("burstiness", "under 5 sentences"),
        ("structural_centrist_penalty", "under 10 sentences"),
        ("filler_hedge_cluster_rate", "under 5 such sentences"),
        ("signal_verb_entropy", "under 5 such verbs"),
        ("signal_verb_assertiveness", "under 5 such verbs"),
        ("source_loyalty_index", "under 3 citations"),
        ("citation_position_pref", "under 3 citations"),
        ("citation_style_consistency", "under 3 citations"),
        ("paraphrase_density", "under 3 such sentences"),
        ("ibid_usage_rate", "under 3."),
        ("catastrophe_index", "under 3 paragraphs"),
        ("article_omission_rate", "under 10 singular nouns"),
        ("thematic_progression_score", "under 5 pairs"),
        ("error_topology_consistency", "Needs 4 of them"),
    ],
)
def test_the_floor_a_teacher_reads_is_the_counters_own(code, said):
    from original.features.opportunity import OPPORTUNITY_FEATURES

    with ff.measuring("fs3"):
        assert said in ev.describe(code)[1]
        assert OPPORTUNITY_FEATURES[code].floor == int(re.search(r"\d+", said).group())


def test_a_share_is_shown_as_a_percent_of_what_it_is_a_share_of():
    from original.evidence_features import display_info

    want = {
        "clausulae_consistency": "of sentences",
        "catastrophe_index": "of paragraphs",
        "citation_position_pref": "of citations",
        "paraphrase_density": "of sentences that credit a source",
        "ibid_usage_rate": "of notes",
        "perplexity_proxy": "of words",
        "article_omission_rate": "of singular nouns",
    }
    with ff.measuring("fs3"):
        for code, of in want.items():
            shown = display_info(code)
            assert (shown["style"], shown["of"]) == ("percent", of), code
            assert feature_info()[code]["unit"], code  # so the page is sent the number
    with ff.measuring("v1"):
        assert display_info("citation_position_pref")["style"] == "compare"
        assert display_info("ibid_usage_rate")["of"] == "of citations"
