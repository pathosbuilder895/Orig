"""FEATURE_SET=3, sixth round of stance rules (features/stance_v3.py).

Misses the answer key found on modern writing: "could" of a hypothesis or
of the past, "may or may not", concessive "may seem", "doubt" of other
people, frequency words in instructions and progressive reports, negated,
narrative and ironic boosters, and "must" of conduct. Each rule has a
sentence that is no longer counted and one that still is. v1 and fs2 never
reach the new rules.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2, tier3
from original.features.tier1 import TextDoc


def _marked(spans_fn, text: str, measurement: str = "fs3") -> list[str]:
    with ff.measuring(measurement):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in spans_fn(doc)]


# ── Hedges ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, word",
    [
        ("If the premise is true, then one could say that faith alone saves.", "could"),
        ("The essay suggests how things could be easier.", "could"),
        ("I decided that I would search the site for documentation that could help.", "could"),
        ("The media that doubt his ability are loud.", "doubt"),
        ("Typically, you should aim for thirty minutes of exercise.", "Typically"),
        ("Students are frequently being disciplined without cause.", "frequently"),
        ("I say things less directly and often in the background of the story.", "often"),
        ("While they may seem a hazard, they are anything but.", "seem"),
    ],
)
def test_fs3_sixth_round_hedges_not_counted(text, word):
    assert word not in _marked(tier3.hedge_spans, text)


@pytest.mark.parametrize(
    "text, word",
    [
        ("One could say that faith alone saves.", "could"),
        ("Such documentation could help our teams.", "could"),
        ("I doubt that this plan will work.", "doubt"),
        ("These programs are typically used for first-time offenders.", "typically"),
        ("Students are frequently disciplined without cause.", "frequently"),
        ("Writers say things less directly and often in the background of the story.", "often"),
        ("They may seem a hazard to most readers.", "seem"),
    ],
)
def test_fs3_sixth_round_hedges_still_counted(text, word):
    assert word in _marked(tier3.hedge_spans, text)


def test_fs3_may_or_may_not_counted_once_on_second_modal():
    text = "It may or may not rain tomorrow."
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        spans = tier3.hedge_spans(doc)
    assert [doc.clean[a:b] for a, b in spans] == ["may"]
    assert spans[0][0] == text.index("may", text.index("may") + 1)


# ── Boosters ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, word",
    [
        ("They write letter shapes without necessarily knowing what they mean.", "necessarily"),
        ("Low fat foods aren’t necessarily good for you.", "necessarily"),
        ("Their famous contemporaries they inevitably met in the capitals.", "inevitably"),
        ("They are almost inevitably interviewed by a black reporter.", "inevitably"),
        ("Obviously, if you cannot see it, it cannot exist, right?", "Obviously"),
        ("The worker must be aware of the risks.", "must"),
        ("The church must also be intentional about giving.", "must"),
    ],
)
def test_fs3_sixth_round_boosters_not_counted(text, word):
    assert word not in _marked(tier3.assertion_spans, text)


@pytest.mark.parametrize(
    "text, word",
    [
        ("This is necessarily true.", "necessarily"),
        ("The plan will inevitably fail.", "inevitably"),
        ("He will almost inevitably be full of pride.", "inevitably"),
        ("Obviously this option would be more profitable.", "Obviously"),
        ("There must have been a real original at some point.", "must"),
    ],
)
def test_fs3_sixth_round_boosters_still_counted(text, word):
    assert word in _marked(tier3.assertion_spans, text)


# ── Earlier measurements are untouched ───────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "The media that doubt his ability are loud.",
        "It may or may not rain tomorrow.",
        "Typically, you should aim for thirty minutes of exercise.",
        "They write letter shapes without necessarily knowing what they mean.",
        "The worker must be aware of the risks.",
    ],
)
@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_unchanged(text, measurement):
    with ff.measuring(measurement):
        doc = TextDoc(text)
        assert tier3.hedge_spans(doc) == lexicon_v2.hedge_spans(doc)
        assert tier3.assertion_spans(doc) == lexicon_v2.assertion_spans(doc)
