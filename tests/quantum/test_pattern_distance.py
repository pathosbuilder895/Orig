"""PATTERN_DISTANCE: cosine Delta with steadiness weights, behind a flag."""

from __future__ import annotations

import json

import numpy as np
import pytest

from original.constants import ACTION_THRESHOLDS, ALL_FEATURE_CODES, FEATURE_DIM
from original.quantum import pattern_distance as pd
from original.quantum.scoring import ScoringConfig, _parse_pattern_distance_mode, score
from original.quantum.state import BaselineSample, StudentState


@pytest.mark.parametrize(
    ("raw", "mode"),
    [("on", "on"), ("1", "on"), ("SHADOW", "shadow"), ("off", "off"), ("", "off"), ("yes", "off")],
)
def test_mode_parser(raw, mode):
    assert _parse_pattern_distance_mode(raw) == mode


def _state_and_paper(n_past=3, seed=7):
    rng = np.random.default_rng(seed)
    st = StudentState(student_id="pd:t")
    base = np.full(FEATURE_DIM, 0.5)
    for i in range(n_past):
        st.add_sample(
            BaselineSample(
                text="",
                vector=np.clip(base + rng.normal(0, 0.03, FEATURE_DIM), 0, 1),
                provenance="verified",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    paper = np.clip(base + rng.normal(0, 0.08, FEATURE_DIM), 0, 1)
    return st, paper, dict(zip(ALL_FEATURE_CODES, paper.tolist(), strict=True))


def _run(mode, **kw):
    st, v, fd = _state_and_paper(**kw)
    return score(st, v, fd, n_tokens=500, scoring_config=ScoringConfig(pattern_distance=mode))


def test_committed_reference_loads_and_is_v1_only():
    ref = pd.load_reference()
    assert ref is not None
    assert pd.load_reference("fs3") is None
    c = ref["cut_points"]
    assert 0 < c["monitor"] < c["schedule_conversation"] < c["escalate"] < 2


def test_off_shadow_on():
    off, shadow, on = _run("off"), _run("shadow"), _run("on")
    assert off.pattern_distance is None and off.pattern_distance_mode is None
    assert not off.pattern_distance_applied
    # Shadow is inert, and its previews are what "on" produces.
    assert shadow.authorship.deviation_score == off.authorship.deviation_score
    assert shadow.recommendation.action == off.recommendation.action
    assert shadow.pattern_deviation_preview == on.authorship.deviation_score
    assert shadow.pattern_action_preview == on.recommendation.action
    assert shadow.pattern_distance == on.pattern_distance
    assert on.pattern_distance_applied and not shadow.pattern_distance_applied
    ref = pd.load_reference()
    assert on.authorship.deviation_score == pytest.approx(
        pd.to_deviation_scale(on.pattern_distance, ref)
    )
    assert on.authorship.deviation_score != off.authorship.deviation_score


def test_fewer_than_three_past_papers_abstains_to_off():
    off, on = _run("off", n_past=2), _run("on", n_past=2)
    assert on.authorship.deviation_score == off.authorship.deviation_score
    assert on.pattern_distance is None and on.pattern_distance_mode is None
    assert _run("shadow", n_past=2).pattern_deviation_preview is None


def test_other_measurement_abstains():
    st, v, fd = _state_and_paper()
    off = score(st, v, fd, n_tokens=500, scoring_config=ScoringConfig(measurement="fs3"))
    cfg = ScoringConfig(pattern_distance="on", measurement="fs3")
    on = score(st, v, fd, n_tokens=500, scoring_config=cfg)
    assert on.authorship.deviation_score == off.authorship.deviation_score
    assert not on.pattern_distance_applied


@pytest.mark.parametrize("breakage", ["missing", "cuts", "sd", "codes", "list"])
def test_bad_reference_fails_closed(tmp_path, monkeypatch, breakage):
    ref = json.loads(pd.DATA_PATH.read_text())
    if breakage == "cuts":
        ref["cut_points"]["escalate"] = 0.1
    elif breakage == "sd":
        ref["sd"][3] = 0.0
    elif breakage == "codes":
        ref["codes"] = ref["codes"][:-1]
    elif breakage == "list":
        ref = [ref]
    path = tmp_path / f"{breakage}.json"
    if breakage != "missing":
        path.write_text(json.dumps(ref))
    monkeypatch.setenv("PATTERN_DISTANCE_PATH", str(path))
    assert pd.load_reference() is None
    off, on = _run("off"), _run("on")
    assert on.authorship.deviation_score == off.authorship.deviation_score
    assert on.pattern_distance_mode is None


def test_cut_point_with_text_fails_closed(tmp_path, monkeypatch):
    ref = json.loads(pd.DATA_PATH.read_text())
    ref["cut_points"]["monitor"] = "x"
    path = tmp_path / "text.json"
    path.write_text(json.dumps(ref))
    monkeypatch.setenv("PATTERN_DISTANCE_PATH", str(path))
    assert pd.load_reference() is None


def test_distance_ignores_overall_size_and_reads_the_pattern():
    ref = {"mean": [0.5] * FEATURE_DIM, "sd": [0.1] * FEATURE_DIM}
    w = np.ones(FEATURE_DIM)
    act = np.ones(FEATURE_DIM, dtype=bool)
    past = np.full((3, FEATURE_DIM), 0.5)
    past[:, :10] = 0.55
    near = np.full(FEATURE_DIM, 0.5)
    near[:10] = 0.9  # same pattern, far more extreme
    opposite = np.full(FEATURE_DIM, 0.5)
    opposite[:10] = 0.45
    assert pd.pattern_distance(near, past, w, act, ref) == pytest.approx(0.0, abs=1e-9)
    assert pd.pattern_distance(opposite, past, w, act, ref) == pytest.approx(2.0, abs=1e-9)
    assert pd.pattern_distance(near, past[:2], w, act, ref) is None
    assert pd.pattern_distance(near, past, w, np.zeros(FEATURE_DIM, dtype=bool), ref) is None
    assert pd.cosine_distance(np.zeros(3), np.ones(3)) == 1.0


def test_mapping_puts_the_cut_points_on_the_product_band_edges():
    ref = pd.load_reference()
    c = ref["cut_points"]
    assert pd.to_deviation_scale(0.0, ref) == 0.0
    assert pd.to_deviation_scale(c["monitor"], ref) == pytest.approx(
        ACTION_THRESHOLDS["monitor"][0]
    )
    assert pd.to_deviation_scale(c["schedule_conversation"], ref) == pytest.approx(
        ACTION_THRESHOLDS["schedule_conversation"][0]
    )
    assert pd.to_deviation_scale(c["escalate"], ref) == pytest.approx(
        ACTION_THRESHOLDS["escalate"][0]
    )
    assert pd.to_deviation_scale(2.0, ref) == 1.0


def test_on_ignores_an_admin_tuned_set():
    st, v, fd = _state_and_paper()
    tuned = {"no_action": 0.01, "monitor": 0.02, "escalate": 0.03}
    on = score(
        st,
        v,
        fd,
        n_tokens=500,
        scoring_config=ScoringConfig(pattern_distance="on", tuned_action_thresholds=tuned),
    )
    plain = score(st, v, fd, n_tokens=500, scoring_config=ScoringConfig(pattern_distance="on"))
    assert on.recommendation.action == plain.recommendation.action


def test_on_withholds_typicality_band():
    st, v, fd = _state_and_paper()
    on = score(
        st,
        v,
        fd,
        n_tokens=500,
        scoring_config=ScoringConfig(typicality_scoring_enabled=True, pattern_distance="on"),
    )
    assert on.typicality_band is None


def test_a_failing_distance_never_fails_the_score(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(pd, "pattern_distance", boom)
    off, on = _run("off"), _run("on")
    assert on.authorship.deviation_score == off.authorship.deviation_score
    assert on.pattern_distance is None


def _texts():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "validation" / "public_authors" / "corpus" / "mill"
    words = " ".join(
        p.read_text(encoding="utf-8") for p in sorted(root.glob("on_liberty_part_0*.txt"))
    ).split()
    return [" ".join(words[i * 400 : (i + 1) * 400]) for i in range(4)]


def test_route_shadow_logs_and_keeps_diagnostics_from_students(
    live_client, store_reset, monkeypatch, caplog
):
    monkeypatch.setenv("PATTERN_DISTANCE", "shadow")
    papers = _texts()
    for t in papers[:3]:
        r = live_client.post("/students/demo/baseline", json={"text": t, "provenance": "verified"})
        assert r.status_code == 200, r.text[:300]
    with caplog.at_level("INFO"):
        staff = live_client.post(
            "/students/demo/score", json={"text": papers[3], "submission_id": "p1"}
        )
    assert staff.status_code == 200, staff.text[:300]
    body = staff.json()
    assert body["pattern_distance_mode"] == "shadow"
    assert body["pattern_distance"] is not None
    assert body["pattern_deviation_preview"] is not None
    assert "pattern_distance_applied" not in body
    assert any("pattern_distance mode=shadow" in m for m in caplog.messages)
    stu = live_client.post(
        "/students/demo/score",
        json={"text": papers[3], "submission_id": "p2"},
        headers={"x-demo-role": "student"},
    )
    assert stu.status_code == 200, stu.text[:300]
    sb = stu.json()
    for key in ("pattern_distance", "pattern_deviation_preview", "pattern_action_preview"):
        assert key not in sb


def test_staff_only_keys_cover_the_diagnostics():
    from original.voice import STAFF_ONLY_KEYS, drop_staff_only

    blob = {"pattern_distance": 0.5, "x": {"pattern_deviation_preview": 0.4}, "keep": 1}
    assert {"pattern_distance", "pattern_deviation_preview", "pattern_action_preview"} <= (
        STAFF_ONLY_KEYS
    )
    assert drop_staff_only(blob) == {"x": {}, "keep": 1}
