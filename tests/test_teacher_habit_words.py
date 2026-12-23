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
