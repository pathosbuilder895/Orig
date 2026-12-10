"""BASELINE_INTERVALS: each habit's usual range as a 90% prediction interval.

Report-only and staff-only (``original/evidence.py``). Off (the default), every
payload is exactly what it was before the switch existed; on, the "outside"
flags and counts are read against mean +/- t(0.95, n-1) * s * sqrt(1 + 1/n),
and a thin-baseline block says how firm the comparison is.
"""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from original import evidence as ev
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from original.schemas import PreliminaryScoreOut

PAST_TEXTS = [
    (
        "past paper 1",
        "The town library is a quiet place. I go there every Saturday morning with my sister.",
    ),
    (
        "past paper 2",
        "My grandmother taught me to cook rice. She measured the water with her finger.",
    ),
    (
        "past paper 3",
        "Last summer I worked at a hardware store. The work was hard but the owner was kind.",
    ),
]
NEW_TEXT = (
    "However, the market at night was loud; vendors shouted, and children ran between the stalls."
)
MEASURED = [
    d for d, c in enumerate(ALL_FEATURE_CODES) if ev.feature_info()[c]["kind"] == "measured"
]


def _vectors():
    """Three past vectors spread 0.4 / 0.5 / 0.6 on every habit; the new paper
    sits at 0.85 on the first measured habit (outside min-max AND interval),
    0.7 on the second (outside min-max only) and 0.5 elsewhere."""
    past = [[v] * FEATURE_DIM for v in (0.4, 0.5, 0.6)]
    this = [0.5] * FEATURE_DIM
    this[MEASURED[0]] = 0.85
    this[MEASURED[1]] = 0.7
    return this, past


@pytest.fixture
def off(monkeypatch):
    monkeypatch.delenv("BASELINE_INTERVALS", raising=False)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("BASELINE_INTERVALS", "on")


# ── the switch ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value", ["", "off", "0", "no", "typo"])
def test_switch_is_off_unless_turned_on(monkeypatch, value):
    monkeypatch.setenv("BASELINE_INTERVALS", value)
    assert ev.baseline_intervals_enabled() is False


@pytest.mark.parametrize("value", ["on", "ON", "1", "true", "yes"])
def test_switch_on_values(monkeypatch, value):
    monkeypatch.setenv("BASELINE_INTERVALS", value)
    assert ev.baseline_intervals_enabled() is True


# ── interval math ─────────────────────────────────────────────────────────────


def test_three_papers_known_values():
    # mean 0.5, s = 0.1 (ddof=1) above the floor 0.15/sqrt(3) = 0.0866;
    # half-width = 2.920 * 0.1 * sqrt(4/3) = 0.33717.
    lo, hi = ev.prediction_interval([0.4, 0.5, 0.6])
    half = 2.920 * 0.1 * math.sqrt(4 / 3)
    assert lo == pytest.approx(0.5 - half) and hi == pytest.approx(0.5 + half)
    assert hi - lo == pytest.approx(0.67434, abs=1e-5)


def test_identical_papers_take_the_score_floor():
    lo, hi = ev.prediction_interval([0.5, 0.5, 0.5])
    half = 2.920 * (0.15 / math.sqrt(3)) * math.sqrt(4 / 3)
    assert (lo, hi) == pytest.approx((0.5 - half, 0.5 + half))
    # Floor 0.005 is the hard minimum once 0.15/sqrt(n) falls below it.
    lo, hi = ev.prediction_interval([0.5] * 1000)
    assert hi - lo == pytest.approx(2 * 1.645 * 0.005 * math.sqrt(1 + 1 / 1000))
    # The study's diagnostic override.
    lo, hi = ev.prediction_interval([0.5, 0.5, 0.5], floor=0.005)
    assert hi - lo == pytest.approx(2 * 2.920 * 0.005 * math.sqrt(4 / 3))


def test_ends_are_clipped_to_the_engine_scale():
    lo, hi = ev.prediction_interval([0.02, 0.03, 0.04])
    assert lo == 0.0 and 0.0 < hi < 1.0
    lo, hi = ev.prediction_interval([0.97, 0.98, 0.99])
    assert hi == 1.0 and 0.0 < lo < 1.0


def test_t_table_and_too_few_papers():
    assert ev.t_95(1) == 6.314 and ev.t_95(2) == 2.920 and ev.t_95(30) == 1.697
    assert ev.t_95(31) == ev.t_95(500) == 1.645
    with pytest.raises(ValueError):
        ev.t_95(0)
    assert ev.prediction_interval([0.5]) is None and ev.prediction_interval([]) is None
    # The table is decreasing, as t is.
    values = [ev.T_95[k] for k in sorted(ev.T_95)]
    assert values == sorted(values, reverse=True) and values[-1] > ev.T_95_LARGE


# ── counts ────────────────────────────────────────────────────────────────────


def test_counts_off_are_min_max(off):
    this, past = _vectors()
    assert ev.range_counts(this, past) == (2, len(MEASURED))


def test_counts_on_follow_the_interval(on):
    this, past = _vectors()
    assert ev.range_counts(this, past) == (1, len(MEASURED))
    # One past paper: no interval, the lowest to highest stays.
    assert ev.range_counts(this, past[:1])[0] == len(MEASURED)
    assert ev.range_counts(this, []) == (None, None)


def test_full_list_and_counts_agree_on(on):
    this, past = _vectors()
    full = ev.build_all_features(
        NEW_TEXT, PAST_TEXTS, submission_vector=this, baseline_vectors=past
    )
    compared = [e for e in full if e["kind"] in ("located", "whole_text")]
    assert (
        sum(e["engine_scale"]["outside_past_range"] for e in compared),
        len(compared),
    ) == ev.range_counts(this, past)
    first = next(e for e in full if e["code"] == ALL_FEATURE_CODES[MEASURED[0]])
    assert first["engine_scale"]["past_range"] == [0.4, 0.6]  # min-max kept as is
    assert first["engine_scale"]["usual_range"] == [
        round(0.5 - 0.33717, 4),
        round(0.5 + 0.33717, 4),
    ]
    assert all(
        e["engine_scale"]["usual_range"] is None for e in full if e["kind"] == "not_compared"
    )
    for e in full:
        plain = e.get("plain")
        if isinstance(plain, dict) and "past_range" in plain:
            assert plain["usual_range_rule"] in ("interval", "min_max")
            if plain["usual_range_rule"] == "min_max":
                assert plain["usual_range"] == plain["past_range"]


def test_plain_range_is_the_engine_interval_read_back(monkeypatch):
    from original.features import norm_v3

    monkeypatch.setattr(norm_v3, "bounds_for", lambda code, v3: (0.0, 20.0))
    plain = {
        "this_paper": 4.0,
        "past_papers": [
            {"paper": "a", "value": 8.0},
            {"paper": "b", "value": 10.0},
            {"paper": "c", "value": 12.0},
        ],
        "past_range": [8.0, 12.0],
    }
    ev._add_plain_usual_range(plain, "comma_rate", 0.2, [0.4, 0.5, 0.6], 0.1628, 1.0)
    assert plain["usual_range_rule"] == "interval"
    assert plain["usual_range"] == [round(0.1628 * 20, 4), 20.0]  # a clipped end shows the bound
    # Plain values counted some other way than the engine's: min-max, said so.
    other = {**plain, "this_paper": 99.0}
    ev._add_plain_usual_range(other, "comma_rate", 0.2, [0.4, 0.5, 0.6], 0.1628, 0.8)
    assert other["usual_range_rule"] == "min_max" and other["usual_range"] == [8.0, 12.0]
    # Nothing checkable (every engine value at an end): min-max.
    ends = dict(plain)
    ev._add_plain_usual_range(ends, "comma_rate", 0.0, [1.0, 1.0, 1.0], 0.5, 1.0)
    assert ends["usual_range_rule"] == "min_max"


# ── thin-baseline block ───────────────────────────────────────────────────────


def test_thin_block():
    three = ev.thin_baseline_block(3, 90)
    assert three == {
        "papers": 3,
        "thin": True,
        "expected_outside_by_chance": 9,
        "note": "Only 3 past papers. With this few, a writer's usual range is uncertain, so up to "
        "about 9 habits can fall outside it even when the student wrote the paper. "
        "Add 2 more approved papers for a firmer comparison.",
    }
    assert "Add 1 more approved paper for" in ev.thin_baseline_block(4, 90)["note"]
    five = ev.thin_baseline_block(5, 90)
    assert five["thin"] is False and five["note"].startswith("Based on 5 past papers.")
    assert ev.thin_baseline_block(2, None)["expected_outside_by_chance"] == 0
    for block in (three, five):
        assert "\u2014" not in block["note"] and "\u2015" not in block["note"]


def test_evidence_markers_on_and_off(monkeypatch):
    this, past = _vectors()

    def build():
        return ev.build_evidence(
            [],
            NEW_TEXT,
            PAST_TEXTS,
            all_features=True,
            submission_vector=this,
            baseline_vectors=past,
        )

    monkeypatch.delenv("BASELINE_INTERVALS", raising=False)
    plain_off = build()
    assert "range_rule" not in plain_off and "thin_baseline" not in plain_off
    assert all(
        "usual_range" not in e["engine_scale"] and "usual_range" not in (e.get("plain") or {})
        for e in plain_off["all_features"]
    )
    monkeypatch.setenv("BASELINE_INTERVALS", "off")
    assert json.dumps(build(), sort_keys=True) == json.dumps(plain_off, sort_keys=True)
    monkeypatch.setenv("BASELINE_INTERVALS", "on")
    with_on = build()
    assert with_on["range_rule"] == "interval"
    compared = sum(1 for e in with_on["all_features"] if e["kind"] in ("located", "whole_text"))
    assert with_on["thin_baseline"] == ev.thin_baseline_block(3, compared)


# ── preliminary block and the route ──────────────────────────────────────────


def test_preliminary_schema_leaves_new_keys_out_when_absent():
    base = ev.preliminary_score(
        0.4, "monitor", inconclusive=False, habits_outside=3, habits_compared=90
    )
    dumped = PreliminaryScoreOut(**base).model_dump(mode="json")
    assert "range_rule" not in dumped and "thin_baseline" not in dumped
    full = PreliminaryScoreOut(
        **base, range_rule="interval", thin_baseline=ev.thin_baseline_block(3, 90)
    ).model_dump(mode="json")
    assert full["range_rule"] == "interval" and full["thin_baseline"]["thin"] is True


def _attach(monkeypatch, value):
    from original.routers import students_scoring as ss

    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "1")
    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "1")
    if value is None:
        monkeypatch.delenv("BASELINE_INTERVALS", raising=False)
    else:
        monkeypatch.setenv("BASELINE_INTERVALS", value)
    this, past = _vectors()
    result = SimpleNamespace(
        baseline_confidence=SimpleNamespace(authenticated_count=3, effective_sample_count=3.0),
        authorship=SimpleNamespace(deviation_score=0.4),
        recommendation=SimpleNamespace(action="monitor"),
        interference=SimpleNamespace(destructive_features=[]),
        feature_vector=this,
    )
    state = SimpleNamespace(
        samples=[
            SimpleNamespace(text=t, auth_weight=1.0, vector=v)
            for (_, t), v in zip(PAST_TEXTS, past, strict=True)
        ],
        baseline_mean=[0.5] * FEATURE_DIM,
    )
    response = SimpleNamespace(evidence=None, preliminary=None)
    teacher = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="professor")))
    ss._attach_staff_explainability(response, teacher, NEW_TEXT, state, result, approved=3)
    return response


def test_route_off_is_unchanged(monkeypatch):
    unset = _attach(monkeypatch, None)
    explicit = _attach(monkeypatch, "off")
    assert unset.preliminary.model_dump_json() == explicit.preliminary.model_dump_json()
    dumped = unset.preliminary.model_dump(mode="json")
    assert "range_rule" not in dumped and "thin_baseline" not in dumped
    assert (dumped["habits_outside"], dumped["habits_compared"]) == (2, len(MEASURED))
    assert json.dumps(unset.evidence, sort_keys=True) == json.dumps(
        explicit.evidence, sort_keys=True
    )
    assert "range_rule" not in unset.evidence


def test_route_on_carries_interval_counts_and_thin_block(monkeypatch):
    response = _attach(monkeypatch, "on")
    pre = response.preliminary.model_dump(mode="json")
    assert pre["range_rule"] == "interval"
    assert (pre["habits_outside"], pre["habits_compared"]) == (1, len(MEASURED))
    assert pre["thin_baseline"] == ev.thin_baseline_block(3, len(MEASURED))
    assert pre["score"] == 0.4  # never changes the reading
    assert response.evidence["range_rule"] == "interval"
    assert response.evidence["thin_baseline"]["papers"] == 3
