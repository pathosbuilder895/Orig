"""The made-up examples (demo/original/js/habit-guide.js): one for every habit.

A habit that a paper does not use, that is not compared or that is switched off
still gets an example on the teacher pages, written for it and labelled made-up.
Pinned here: every measurement has one, what is marked is what the counter
counts (for the habits whose examples hold whole sentences), and every habit
left out of the comparison has words that say what it is.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from original import evidence as ev
from original.constants import ALL_FEATURE_CODES
from original.evidence_features import feature_info
from original.features import feature_flags as ff
from original.features.opportunity import SET_ASIDE_V3
from original.features.pipeline import extract_raw_features

GUIDE = Path(__file__).resolve().parents[1] / "demo/original/js/habit-guide.js"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")


@pytest.fixture(scope="module")
def guide():
    out = subprocess.run(
        [node, "-e", f"const g=require({json.dumps(str(GUIDE))});"
         "console.log(JSON.stringify({s:g.SAMPLES,a:g.ABOUT,"
         "h:g.sampleHTML('comma_rate'),n:g.sampleHTML('nope'),x:g.aboutOf('toString')}))"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return json.loads(out.stdout)


def test_every_measurement_has_a_made_up_example(guide):
    assert set(guide["s"]) == set(ALL_FEATURE_CODES)
    assert all(len(v) >= 2 and v[0] and v[1] and v[0] != v[1] for v in guide["s"].values())


def test_it_is_labelled_made_up_and_an_unknown_habit_gets_nothing(guide):
    assert "Made-up example" in guide["h"] and "<mark>" in guide["h"]
    assert guide["n"] == "" and guide["x"] == ""


def test_every_habit_left_out_of_the_comparison_says_what_it_is(guide):
    off = {c for c, i in feature_info().items() if i.get("kind") == "off"}
    with ff.measuring("fs3"):
        off |= {f["code"] for f in ev.build_all_features("We went home.", []) if f["kind"] == "off"}
    assert set(guide["a"]) == set(SET_ASIDE_V3) | off


def test_no_dash_and_no_leftover_marks(guide):
    for v in [*guide["s"].values(), *([w] for w in guide["a"].values())]:
        words = " ".join(v)
        assert "\u2014" not in words
        assert words.count("[[") == words.count("]]")


#: Habits counted per word or per sentence, whose higher example must count higher.
HIGHER = [
    "comma_rate", "adjective_rate", "adverb_rate", "contraction_rate", "passive_voice_ratio",
    "question_rate", "avg_word_length", "mean_sentence_length", "semicolon_colon_rate",
]  # fmt: skip


@pytest.mark.parametrize("code", [c for c in HIGHER if c in ALL_FEATURE_CODES])
def test_the_higher_example_counts_higher(guide, code):
    high, low = (re.sub(r"\[\[|\]\]", "", t) for t in guide["s"][code][:2])
    with ff.measuring("fs3"):
        a, b = (extract_raw_features(t)[code] for t in (high, low))
    assert a > b
