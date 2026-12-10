"""The three-way reading on the teacher's Writing State page (consistent,
inconclusive, different), original/evidence.py ``reading_verdict``.

Regression for the pilot case of 2026-12-10: another student's paper scored
against one student's 3-paper baseline read 40 on the 0 to 100 distance
scale (just under the 0.40 monitor cut point, so the engine's lowest band)
with 46 of 90 habits outside the range of his past papers, and the page said
"Reads like their own writing". It must not.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from original import evidence as ev
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM

MEASURED = [c for c in ALL_FEATURE_CODES if ev.feature_info()[c]["kind"] == "measured"]
COL = {c: i for i, c in enumerate(ALL_FEATURE_CODES)}


def _past(n=3):
    """n past papers: every measured habit spans 0.40..0.60, others flat 0.5."""
    rows = []
    for k in range(n):
        row = [0.5] * FEATURE_DIM
        for c in MEASURED:
            row[COL[c]] = 0.40 + 0.20 * k / max(n - 1, 1)
        rows.append(row)
    return rows


def _paper(n_outside, n_far=0):
    """A paper with ``n_outside`` measured habits just outside 0.40..0.60 (0.61),
    the first ``n_far`` of them well outside (0.85, more than one range width)."""
    row = [0.5] * FEATURE_DIM
    for i, c in enumerate(MEASURED[:n_outside]):
        row[COL[c]] = 0.85 if i < n_far else 0.61
    return row


def _pilot_case():
    """The pilot shape: 3 past papers, 46 of the compared habits outside."""
    return ev.range_detail(_paper(46, n_far=6), _past(3))


def test_the_pilot_case_does_not_read_like_their_own():
    detail = _pilot_case()
    assert detail["outside"] == 46 and detail["n_past"] == 3
    # 0.395: shown as 40 on the 0 to 100 scale, the engine's lowest band.
    p = ev.preliminary_score(
        0.395,
        "no_action",
        inconclusive=False,
        habits_outside=detail["outside"],
        habits_compared=detail["compared"],
        range_info=detail,
    )
    assert round(p["score"] * 100) == 40
    assert p["verdict"] != "consistent"
    assert p["verdict"] == "inconclusive"
    assert "like their own" not in p["verdict_words"].lower()
    assert p["verdict_words"] != ev.BAND_WORDS["no_action"]
    assert "46 of" in p["verdict_reason"] and "3 past papers" in p["verdict_reason"]
    # Just over the cut point (the monitor band) it is inconclusive too.
    assert (
        ev.preliminary_score(0.405, "monitor", inconclusive=False, range_info=detail)["verdict"]
        == "inconclusive"
    )


def test_the_pilot_case_through_the_score_route_wiring(monkeypatch):
    """The same numbers through _attach_staff_explainability, the route's own code."""
    from original.routers import students_scoring as ss

    past = _past(3)
    result = SimpleNamespace(
        baseline_confidence=SimpleNamespace(authenticated_count=3, effective_sample_count=3.0),
        authorship=SimpleNamespace(deviation_score=0.395),
        recommendation=SimpleNamespace(action="no_action"),
        interference=SimpleNamespace(destructive_features=[]),
        feature_vector=dict(zip(ALL_FEATURE_CODES, _paper(46, n_far=6), strict=True)),
    )
    state = SimpleNamespace(
        samples=[SimpleNamespace(text=None, auth_weight=1.0, vector=v) for v in past],
        baseline_mean=[0.5] * FEATURE_DIM,
    )
    response = SimpleNamespace(evidence=None, preliminary=None)
    teacher = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="professor")))
    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "0")
    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "1")
    ss._attach_staff_explainability(response, teacher, "A new paper.", state, result, approved=3)
    pre = response.preliminary
    assert pre.habits_outside == 46
    assert pre.verdict == "inconclusive"
    assert "like their own" not in pre.verdict_words.lower()


@pytest.mark.parametrize("n_past,bar", [(3, 0.45), (5, 0.30), (9, 0.18)])
def test_consistent_needs_no_more_habits_outside_than_their_own_papers_show(n_past, bar):
    """A paper the writer wrote lands outside the range of n past papers on
    about 2/(n+1) of habits by chance; consistent allows 90% of that."""
    assert ev.chance_outside_share(n_past) * ev.CONSISTENT_SHARE_OF_CHANCE == pytest.approx(bar)
    past = _past(n_past)
    compared = len(MEASURED)
    allowed = int(bar * compared + 1e-9)
    ok = ev.range_detail(_paper(allowed), past)
    over = ev.range_detail(_paper(allowed + 1), past)
    assert (
        ev.reading_verdict("no_action", ok, thin_baseline=False, deviation=0.3)[0] == "consistent"
    )
    assert (
        ev.reading_verdict("no_action", over, thin_baseline=False, deviation=0.3)[0]
        == "inconclusive"
    )
    assert (
        f"about {allowed} or fewer"
        in ev.reading_verdict("no_action", ok, thin_baseline=False, deviation=0.3)[1]
    )


def test_consistent_needs_the_lowest_band():
    detail = ev.range_detail(_paper(5), _past(3))
    for action in ("monitor", "schedule_conversation", "escalate"):
        assert ev.reading_verdict(action, detail, thin_baseline=False)[0] != "consistent"


def _far_in_groups(n_groups, per_group):
    """``per_group`` habits far outside in each of ``n_groups`` different tiers."""
    by_tier = {}
    for c in MEASURED:
        by_tier.setdefault(ev.FEATURE_TIER[c], []).append(c)
    tiers = [t for t, cs in sorted(by_tier.items()) if len(cs) >= per_group][:n_groups]
    assert len(tiers) == n_groups
    row = [0.5] * FEATURE_DIM
    for t in tiers:
        for c in by_tier[t][:per_group]:
            row[COL[c]] = 0.85
    return row


def test_different_needs_a_high_band_and_several_habits_far_outside_together():
    past = _past(3)
    spread = ev.range_detail(_far_in_groups(3, 2), past)  # 6 far, 3 groups
    assert spread["far_weight"] == 6 and spread["far_tiers"] == 3
    assert (
        ev.reading_verdict("schedule_conversation", spread, thin_baseline=False)[0] == "different"
    )
    assert ev.reading_verdict("escalate", spread, thin_baseline=False)[0] == "different"
    # The same habits in the middle band are not enough on their own.
    assert ev.reading_verdict("monitor", spread, thin_baseline=False)[0] == "inconclusive"
    # Too few habits far outside: a high band driven by a handful.
    few = ev.range_detail(_far_in_groups(2, 2), past)
    assert ev.reading_verdict("escalate", few, thin_baseline=False)[0] == "inconclusive"
    # Many far habits from one group only: one family cannot make the call.
    one = ev.range_detail(_far_in_groups(1, 6), past)
    assert one["far_tiers"] == 1
    assert ev.reading_verdict("escalate", one, thin_baseline=False)[0] == "inconclusive"


def test_habit_weights_plug_in():
    """Weighting lands elsewhere; a weight map changes only far_weight."""
    past = _past(3)
    row = _far_in_groups(3, 2)
    plain = ev.range_detail(row, past)
    heavy = ev.range_detail(row, past, habit_weights={c: 0.5 for c in plain["far"]})
    assert heavy["far"] == plain["far"] and heavy["far_weight"] == 3.0
    assert ev.reading_verdict("escalate", heavy, thin_baseline=False)[0] == "inconclusive"


def test_a_thin_baseline_or_no_comparison_is_inconclusive():
    detail = _pilot_case()
    assert ev.reading_verdict("no_action", detail, thin_baseline=True) == (
        "inconclusive",
        ev.INCONCLUSIVE_WORDS,
    )
    assert ev.reading_verdict("no_action", None, thin_baseline=False)[0] == "inconclusive"
    p = ev.preliminary_score(0.2, "no_action", inconclusive=True, range_info=detail)
    assert (
        p["verdict"] == "inconclusive"
        and p["verdict_words"] == ev.INCONCLUSIVE_WORDS
        and p["far_habits"] == []
    )


def test_reading_words_carry_no_percentage_or_accusation():
    banned = re.compile(
        r"\bAI\b|detect|cheat|authorship verification|accura|percent|%|authentic|misconduct",
        re.IGNORECASE,
    )
    past = _past(3)
    rows = [_paper(5), _paper(46, 6), _far_in_groups(3, 2), _far_in_groups(1, 6)]
    for row in rows:
        detail = ev.range_detail(row, past)
        for action in ev.BAND_WORDS:
            verdict, reason = ev.reading_verdict(action, detail, thin_baseline=False)
            assert not banned.search(reason), reason
            assert not banned.search(ev.VERDICT_WORDS[verdict])


def test_range_detail_agrees_with_range_counts():
    past, row = _past(3), _paper(46, 6)
    detail = ev.range_detail(row, past)
    assert (detail["outside"], detail["compared"]) == ev.range_counts(row, past)
    assert ev.range_detail(row, []) is None


def test_a_step_down_from_another_check_never_earns_consistent():
    """Under NULL_MODEL=impostor the LLR gate can move the action down a step,
    so a 0.52 distance can arrive as no_action. Consistent needs the distance
    itself below the first cut point (0.40), and a distance at all."""
    ok = ev.range_detail(_paper(10), _past(3))
    assert (
        ev.reading_verdict("no_action", ok, thin_baseline=False, deviation=0.52)[0]
        == "inconclusive"
    )
    assert ev.reading_verdict("no_action", ok, thin_baseline=False)[0] == "inconclusive"
    assert (
        ev.reading_verdict("no_action", ok, thin_baseline=False, deviation=0.399)[0] == "consistent"
    )
    assert (
        ev.preliminary_score(0.52, "no_action", inconclusive=False, range_info=ok)["verdict"]
        == "inconclusive"
    )
