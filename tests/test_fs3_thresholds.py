"""FS3_ACTION_THRESHOLDS: under a FEATURE_SET=3 measurement the action is read
against the fs3 cut points (validation/fs3_thresholds/), v1 and fs2 are
untouched, and the precedence with the length-matched cut points is fixed.
"""

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

import run  # repo-root launcher
from original import measurement as _measurement
from original import principal as pr
from original.features.pipeline import feature_vector
from original.quantum import scoring
from original.quantum.fs3_thresholds import FS3_ACTION_THRESHOLDS, action_thresholds_for
from original.quantum.length_match import LENGTH_MATCHED_ACTION_THRESHOLDS
from original.quantum.scoring import ScoringConfig
from original.quantum.state import BaselineSample, StudentState
from original.repository import get_repository
from original.routers import students_scoring

_TUNED = {"no_action": 0.45, "monitor": 0.65, "escalate": 0.8}
_FS3_IDS = ("fs3", "fs3+matter", "fs3+para", "fs3+matter+para")
_OTHER_IDS = ("v1", "fs2", "matter", "fs2+matter", "para", "matter+para", "fs2+matter+para")


# ── precedence ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("measurement", _OTHER_IDS)
@pytest.mark.parametrize("tuned", [None, _TUNED])
def test_v1_and_fs2_pass_the_tuned_set_through_unchanged(measurement, tuned):
    assert action_thresholds_for(measurement, None, tuned) is tuned


@pytest.mark.parametrize("measurement", _OTHER_IDS)
def test_length_match_alone_keeps_its_own_cut_points(measurement):
    got = action_thresholds_for(measurement, LENGTH_MATCHED_ACTION_THRESHOLDS, _TUNED)
    assert got is LENGTH_MATCHED_ACTION_THRESHOLDS


@pytest.mark.parametrize("measurement", _FS3_IDS)
@pytest.mark.parametrize("tuned", [None, _TUNED])
def test_fs3_reads_its_own_cut_points_ahead_of_a_tuned_set(measurement, tuned):
    assert action_thresholds_for(measurement, None, tuned) is FS3_ACTION_THRESHOLDS


@pytest.mark.parametrize("measurement", _FS3_IDS)
def test_fs3_with_length_match_takes_the_higher_cut_point_at_each_level(measurement):
    got = action_thresholds_for(measurement, LENGTH_MATCHED_ACTION_THRESHOLDS, _TUNED)
    assert got == {
        k: max(FS3_ACTION_THRESHOLDS[k], LENGTH_MATCHED_ACTION_THRESHOLDS[k])
        for k in ("no_action", "monitor", "escalate")
    }
    assert got["no_action"] < got["monitor"] < got["escalate"] <= 1.0


def test_unknown_measurement_is_treated_as_not_fs3():
    assert action_thresholds_for("nonsense", None, None) is None


def test_cut_points_are_the_derived_ones_and_ordered():
    derived = json.loads(
        (
            Path(__file__).resolve().parents[1]
            / "validation"
            / "fs3_thresholds"
            / "derived_cut_points.json"
        ).read_text()
    )
    cuts = derived["cut_points"]
    assert derived["derivation"] == "pass"
    assert FS3_ACTION_THRESHOLDS == {
        "no_action": cuts["monitor"],
        "monitor": cuts["schedule_conversation"],
        "escalate": cuts["escalate"],
    }
    bands = scoring._tuned_action_bands(FS3_ACTION_THRESHOLDS)
    assert bands is not scoring.ACTION_THRESHOLDS  # well formed, not the fallback


def test_measurement_is_never_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("FEATURE_SET", "3")
    assert ScoringConfig.from_env().measurement == "v1"
    assert ScoringConfig().measurement == "v1"


# ── score() reads the action against them ───────────────────────────────────


def _state_and_submission():
    rng = np.random.default_rng(3)
    state = StudentState(student_id="fs3t:unit")
    for i in range(4):
        state.add_sample(
            BaselineSample(
                text=f"paper {i}",
                vector=np.clip(0.5 + rng.normal(0, 0.05, 109), 0, 1),
                provenance="verified",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    sub = np.clip(0.5 + rng.normal(0, 0.12, 109), 0, 1)
    return state, sub


@pytest.fixture(autouse=True)
def _papers_share_their_text(monkeypatch):
    """The papers here are made from the same sentences. A past paper that is a
    copy of the new one is left out since 2026-12-22 (tested in
    test_teacher_reading_checks.py); these tests are about something else, so
    no paper counts as a copy."""
    monkeypatch.setattr("original.on_file.SAME_PAPER", 1.01)


@pytest.fixture
def recommend_spy(monkeypatch):
    seen = []
    real = scoring._recommend

    def _spy(*args, **kwargs):
        seen.append(kwargs.get("tuned_action_thresholds"))
        return real(*args, **kwargs)

    monkeypatch.setattr(scoring, "_recommend", _spy)
    return seen


def _score(measurement, tuned=None):
    state, sub = _state_and_submission()
    return scoring.score(
        state=state,
        submission_vector=sub,
        feature_dict={},
        n_tokens=400,
        scoring_config=ScoringConfig(measurement=measurement, tuned_action_thresholds=tuned),
    )


@pytest.mark.parametrize("measurement", _FS3_IDS)
def test_score_reads_fs3_against_the_fs3_cut_points(recommend_spy, measurement):
    res = _score(measurement, tuned=_TUNED)
    assert recommend_spy[-1] is FS3_ACTION_THRESHOLDS
    d = res.authorship.deviation_score
    want = "no_action"
    for act, (lo, hi) in scoring._tuned_action_bands(FS3_ACTION_THRESHOLDS).items():
        if lo <= d < hi:
            want = act
    assert res.recommendation.action == want


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_scores_are_byte_identical_to_the_default(recommend_spy, measurement):
    for tuned in (None, _TUNED):
        got = _score(measurement, tuned=tuned)
        assert recommend_spy[-1] is tuned
        state, sub = _state_and_submission()
        ref = scoring.score(
            state=state,
            submission_vector=sub,
            feature_dict={},
            n_tokens=400,
            scoring_config=ScoringConfig(tuned_action_thresholds=tuned),
        )
        assert got.recommendation == ref.recommendation
        assert got.authorship == ref.authorship


def test_score_under_fs3_with_an_applied_length_match_uses_the_higher_set(recommend_spy):
    from tests.quantum import test_length_match as lm

    state = lm._state()
    sub = lm._submission()
    for measurement in ("fs3", "v1"):
        res = lm._score(
            state,
            sub,
            matched=lm._matched(state),
            config=ScoringConfig(length_matched_baseline="on", measurement=measurement),
        )
        assert res.length_match_applied
        if measurement == "fs3":
            assert recommend_spy[-1] == {
                k: max(FS3_ACTION_THRESHOLDS[k], LENGTH_MATCHED_ACTION_THRESHOLDS[k])
                for k in FS3_ACTION_THRESHOLDS
            }
        else:
            assert recommend_spy[-1] is LENGTH_MATCHED_ACTION_THRESHOLDS


def test_a_deviation_between_the_sets_changes_band_only_under_fs3():
    """0.65 is worth a conversation under ACTION_THRESHOLDS and monitor under
    the fs3 cut points."""
    d = 0.65
    product = scoring._tuned_action_bands(None)
    fs3 = scoring._tuned_action_bands(action_thresholds_for("fs3", None, None))
    pick = lambda bands: next(a for a, (lo, hi) in bands.items() if lo <= d < hi)  # noqa: E731
    assert pick(product) == "schedule_conversation"
    assert pick(fs3) == "monitor"


# ── the route hands over the measurement it used ────────────────────────────

app = run.load_legacy_demo_app()
client = TestClient(app)
_SID = "fs3t:scored_student"
_SENTENCES = [
    "The harvest came late this year, and the farmers who had waited grew uneasy.",
    "Rain fell for nine days, which nobody in the valley had expected.",
    "However, the mill kept turning because the river ran high.",
    "Prices rose in town, so the bakers closed early and went home.",
    "Children stayed indoors and read whatever books the school had lent them.",
]


def _prose(n_words: int, offset: int) -> str:
    words: list[str] = []
    i = offset
    while len(words) < n_words:
        words += _SENTENCES[i % len(_SENTENCES)].split()
        i += 2
    return " ".join(words[:n_words])


@pytest.fixture
def fs3t_tenant():
    client.post(
        "/tenants",
        json={"tenant_id": "fs3t", "name": "Fs3 Seminary", "environment": "pilot"},
    )
    state = StudentState(student_id=_SID)
    for i in range(4):
        text = _prose(200, i)
        state.add_sample(
            BaselineSample(
                text=text,
                vector=np.asarray(feature_vector(text)),
                provenance="instructor_verified",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    get_repository().put(state)
    return pr.mint_principal_token("prof_fs3t", "professor", "fs3t")


@pytest.fixture
def spy(monkeypatch):
    seen = {}
    real = students_scoring.quantum_score

    def _spy(**kwargs):
        seen["kwargs"] = kwargs
        seen["result"] = real(**kwargs)
        return seen["result"]

    monkeypatch.setattr(students_scoring, "quantum_score", _spy)
    return seen


def _post(token):
    r = client.post(
        f"/students/{_SID}/score",
        json={"text": _prose(200, 7)},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_route_passes_v1_by_default(fs3t_tenant, spy, recommend_spy, monkeypatch):
    monkeypatch.delenv("FEATURE_SET", raising=False)
    _post(fs3t_tenant)
    assert spy["kwargs"]["scoring_config"].measurement == "v1"
    assert recommend_spy[-1] is spy["kwargs"]["scoring_config"].tuned_action_thresholds


def test_route_passes_the_used_fs3_measurement(fs3t_tenant, spy, recommend_spy, monkeypatch):
    real = _measurement.plan_for

    def _fs3_plan(state):
        n = len(state.samples)
        return _measurement.MeasurementPlan("fs3", "fs3", real(state).state, n, n)

    monkeypatch.setattr(students_scoring._measurement, "plan_for", _fs3_plan)
    body = _post(fs3t_tenant)
    assert spy["kwargs"]["scoring_config"].measurement == "fs3"
    # The base action is read against the fs3 cut points; later steps (the
    # LLR gate under the demo's impostor null model, and the like) apply on
    # top of it exactly as they do for v1.
    assert recommend_spy[-1] is FS3_ACTION_THRESHOLDS
    assert body["recommendation"]["action"] == spy["result"].recommendation.action


def test_route_falls_back_to_v1_when_a_past_paper_lacks_fs3(fs3t_tenant, spy, monkeypatch):
    monkeypatch.setenv("FEATURE_SET", "3")
    _post(fs3t_tenant)
    assert spy["kwargs"]["scoring_config"].measurement == "v1"
