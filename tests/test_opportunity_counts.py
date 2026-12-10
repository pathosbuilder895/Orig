"""Opportunity counts: how many chances a text gave a measurement to occur.

A share such as ``that_which_ratio`` is "that" uses over ("that" + "which")
uses. When a text has neither, the extractor returns a placeholder (0.5 or
0.0) that is not a measurement. ``original/features/opportunity.py`` reports
the denominator for each such measurement so the scorer can tell "balanced"
from "nothing to measure".
"""

from __future__ import annotations

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from original.features.baseline_scope import NOT_COMPUTED_FOR_BASELINES
from original.features.opportunity import (
    OPPORTUNITY_FEATURES,
    opportunity_counts,
    unmeasured_mask,
)
from original.features.pipeline import _normalise, extract_features

_IDX = {code: i for i, code in enumerate(ALL_FEATURE_CODES)}

NO_RELATIVES = (
    "The harvest came late. Rain fell for nine days. Farmers waited in barns. "
    "Wheat rotted in fields. Prices rose in town. Bakers closed early."
)
WITH_WHICH = (
    "The harvest which came late ruined the farmers. The barn which stood "
    "on the hill burned. Rain fell for nine days."
)


def test_registry_codes_are_real_and_compared():
    for code in OPPORTUNITY_FEATURES:
        assert code in _IDX
        assert code not in NOT_COMPUTED_FOR_BASELINES


def test_counts_cover_every_registered_feature():
    counts = opportunity_counts(WITH_WHICH)
    assert set(counts) == set(OPPORTUNITY_FEATURES)
    assert all(isinstance(v, int) and v >= 0 for v in counts.values())


def test_zero_opportunities_is_unmeasured():
    counts = opportunity_counts(NO_RELATIVES)
    assert counts["that_which_ratio"] == 0
    mask = unmeasured_mask(NO_RELATIVES)
    assert mask.shape == (FEATURE_DIM,)
    assert mask.dtype == bool
    assert mask[_IDX["that_which_ratio"]]


def test_present_opportunities_are_measured():
    counts = opportunity_counts(WITH_WHICH)
    assert counts["that_which_ratio"] == 2
    assert not unmeasured_mask(WITH_WHICH)[_IDX["that_which_ratio"]]


def test_min_count_raises_the_bar():
    assert not unmeasured_mask(WITH_WHICH, min_count=2)[_IDX["that_which_ratio"]]
    assert unmeasured_mask(WITH_WHICH, min_count=3)[_IDX["that_which_ratio"]]


def test_min_count_below_one_is_rejected():
    with pytest.raises(ValueError):
        unmeasured_mask(WITH_WHICH, min_count=0)


def test_unregistered_features_are_never_marked():
    mask = unmeasured_mask("")
    registered = np.zeros(FEATURE_DIM, dtype=bool)
    for code in OPPORTUNITY_FEATURES:
        registered[_IDX[code]] = True
    assert not mask[~registered].any()
    # An empty text gives no measurement any chance to occur.
    assert mask[registered].all()


def test_source_loyalty_keeps_its_own_three_citation_floor():
    # The extractor itself calls fewer than three citations "insufficient
    # data", so one or two citations are still not a measurement.
    text = (
        "Grace is free, as Calvin argues (Calvin 1559). The point stands. "
        "Barth disagrees on the ground of it (Barth 1932). So the matter rests."
    )
    counts = opportunity_counts(text)
    assert counts["source_loyalty_index"] < 3
    assert unmeasured_mask(text)[_IDX["source_loyalty_index"]]


@pytest.mark.parametrize("text", [NO_RELATIVES, WITH_WHICH, ""])
def test_zero_count_coincides_with_the_extractor_placeholder(text):
    """The count and the extractor must agree about 'nothing to measure'."""
    feats = extract_features(text)
    counts = opportunity_counts(text)
    for code, spec in OPPORTUNITY_FEATURES.items():
        if counts[code] == 0:
            assert feats[code] == pytest.approx(_normalise(spec.placeholder, code)), code


def test_marker_ratios_share_one_count():
    counts = opportunity_counts("However, the plan failed. Therefore we left, and then slept.")
    shared = {
        counts[c] for c in ("additive_ratio", "adversative_ratio", "causal_ratio", "temporal_ratio")
    }
    assert len(shared) == 1
    assert shared.pop() >= 2


def test_epistemic_counts_follow_the_word_list_version(monkeypatch):
    """The mask must count what the extractor divides by under FEATURE_SET=2
    too: the shared helper dispatches, not a v1-only copy."""
    from original.features import lexicon_v2 as v2
    from original.features.tier1 import TextDoc
    from original.features.tier3 import _epistemic_counts, epistemic_certainty_ratio

    text = "It may rain in May 2026. It is clearly wrong, and perhaps it will clear."
    monkeypatch.setenv("FEATURE_SET", "2")
    doc = TextDoc(text)
    hedges, asserts = _epistemic_counts(doc)
    assert (hedges, asserts) == (len(v2.hedge_spans(doc)), len(v2.assertion_spans(doc)))
    total = hedges + asserts
    assert epistemic_certainty_ratio(doc) == (asserts / total if total else 0.5)


_V3_TEXTS = [
    "",
    "One word.",
    "I think so. It is fine.",
    "According to Jones, the war ended. Jones argues it was costly (Jones 44). Lee notes "
    "otherwise (Lee 3). Jones adds more (Jones 50).\n\nAs Smith argues, it matters (Smith 4).",
    "Title Line\n\nThe first paragraph has a few sentences. It goes on. It ends here.\n\n"
    "But the second one is left open? It may be. Perhaps it is.\n\n"
    "A third paragraph closes the matter. It is done.",
]


@pytest.mark.parametrize("text", _V3_TEXTS)
def test_fs3_below_floor_coincides_with_the_extractor_placeholder(text, monkeypatch):
    """Under FEATURE_SET=3, every registered habit whose count is below its
    floor returns exactly the registered placeholder from its extractor, and
    ``extract_raw_features`` then holds the midpoint of its bounds instead."""
    from original.features import norm_v3, pipeline
    from original.features.opportunity import SET_ASIDE_V3

    monkeypatch.setenv("FEATURE_SET", "3")
    counts = opportunity_counts(text)
    raw, unmeasured = pipeline.extract_raw_and_unmeasured(text)
    below = {c for c, s in OPPORTUNITY_FEATURES.items() if counts[c] < s.floor}
    assert unmeasured == below | SET_ASIDE_V3
    for code in unmeasured:
        lo, hi = norm_v3.bounds(code)
        assert raw[code] == (lo + hi) / 2, code
    # The extractors' own values, before the midpoint is put in their place.
    monkeypatch.setattr(pipeline, "_below_floor", lambda _counts: frozenset())
    own = pipeline.extract_raw_features(text)
    for code, spec in OPPORTUNITY_FEATURES.items():
        if counts[code] < spec.floor:
            assert own[code] == pytest.approx(spec.placeholder, abs=1e-12), code


def test_fs3_registers_the_whole_paper_habits(monkeypatch):
    monkeypatch.setenv("FEATURE_SET", "3")
    assert {"citation_density_cv", "catastrophe_index", "sentence_opener_variety"} <= set(
        OPPORTUNITY_FEATURES
    )
    monkeypatch.delenv("FEATURE_SET")
    assert "catastrophe_index" not in set(OPPORTUNITY_FEATURES)
