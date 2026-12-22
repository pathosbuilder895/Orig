"""HABIT_WEIGHTS: per-habit weights from between- vs within-writer spread."""

from __future__ import annotations

import json

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from original.quantum import habit_weights as hw
from original.quantum.scoring import (
    _TIER_WEIGHT_VECTOR,
    ScoringConfig,
    _parse_habit_weights_mode,
    score,
)
from original.quantum.state import BaselineSample, StudentState


def _synthetic(n_writers=12, n_docs=5, seed=0, cohort_shift=0.0):
    """Habit 0 differs between writers; habit 1 is noise; habit 2 differs
    only between two cohorts of writers."""
    rng = np.random.default_rng(seed)
    X, writers, cohorts = [], [], []
    for w in range(n_writers):
        mean = np.full(FEATURE_DIM, 0.5)
        mean[0] = 0.5 + rng.normal(0, 0.1)
        cohort = w % 2
        mean[2] = 0.5 + cohort_shift * cohort
        for _ in range(n_docs):
            v = mean.copy()
            v[0] += rng.normal(0, 0.02)
            v[1] += rng.normal(0, 0.05)
            v[2] += rng.normal(0, 0.02)
            X.append(v)
            writers.append(f"w{w}")
            cohorts.append(f"c{cohort}")
    return np.array(X), np.array(writers), np.array(["general"] * len(X)), np.array(cohorts)


def test_separating_habit_outweighs_noise():
    X, w, g, _ = _synthetic()
    ref = hw.fit_reference(X, w, g)
    r = np.array(ref["between_var"]) / np.maximum(ref["within_var"], 1e-9)
    assert r[0] > 5 and r[1] < 0.5


def test_cohort_pooling_removes_a_difference_between_sources():
    X, w, g, c = _synthetic(cohort_shift=0.3)
    pooled = hw.fit_reference(X, w, g)
    within = hw.fit_reference(X, w, g, c)
    assert pooled["between_var"][2] > 0.01
    assert within["between_var"][2] < 0.001
    assert within["between_var"][0] > 0.001


def test_factor_is_median_one_and_clipped_and_constants_stay_one():
    ref = hw.load_reference()
    assert ref is not None
    f = hw.discrimination_factor(ref)
    assert f.shape == (FEATURE_DIM,)
    assert f.min() >= hw.FACTOR_MIN and f.max() <= hw.FACTOR_MAX
    measured = (np.array(ref["within_var"]) > 1e-6) | (np.array(ref["between_var"]) > 1e-6)
    assert np.median(f[measured]) == pytest.approx(1.0)
    assert np.all(f[~measured] == 1.0)


def test_preserve_sum_of_squares_over_active_only():
    base = _TIER_WEIGHT_VECTOR.copy()
    active = np.ones(FEATURE_DIM, dtype=bool)
    active[:10] = False
    factor = np.linspace(0.5, 2.0, FEATURE_DIM)
    out = hw.preserve_sum_of_squares(base, factor, active)
    assert np.sum(out[active] ** 2) == pytest.approx(np.sum(base[active] ** 2))
    assert np.array_equal(out[~active], base[~active])
    assert hw.preserve_sum_of_squares(base, np.ones(FEATURE_DIM), active) is None


def test_reference_fails_closed(tmp_path, monkeypatch):
    bad = tmp_path / "ref.json"
    ref = json.loads(hw.REFERENCE_PATH.read_text())
    ref["codes"] = ref["codes"][::-1]
    bad.write_text(json.dumps(ref))
    monkeypatch.setenv("HABIT_REFERENCE_PATH", str(bad))
    assert hw.load_reference() is None
    assert hw.habit_weight_factor() is None


@pytest.mark.parametrize(
    "raw,mode", [("on", "on"), ("1", "on"), ("shadow", "shadow"), ("off", "off"), ("yes", "off"), ("", "off")]
)
def test_mode_parser(raw, mode):
    assert _parse_habit_weights_mode(raw) == mode


def _state_and_paper():
    rng = np.random.default_rng(7)
    st = StudentState(student_id="hw:t")
    base = np.full(FEATURE_DIM, 0.5)
    for i in range(3):
        st.add_sample(BaselineSample(text="", vector=np.clip(base + rng.normal(0, 0.03, FEATURE_DIM), 0, 1),
                                     provenance="verified", auth_weight=1.0, assignment=f"a{i}"))
    paper = np.clip(base + rng.normal(0, 0.08, FEATURE_DIM), 0, 1)
    return st, paper, dict(zip(ALL_FEATURE_CODES, paper.tolist()))


def _run(mode):
    st, v, fd = _state_and_paper()
    return score(st, v, fd, n_tokens=800, scoring_config=ScoringConfig(habit_weights=mode))


def test_off_shadow_on():
    off, shadow, on = _run("off"), _run("shadow"), _run("on")
    assert off.habit_weights_mode is None and off.habit_reference is None
    assert shadow.authorship.deviation_score == off.authorship.deviation_score
    assert shadow.recommendation.action == off.recommendation.action
    assert shadow.habit_weights_deviation_preview == on.authorship.deviation_score
    assert shadow.habit_weights_action_preview == on.recommendation.action
    assert on.habit_weights_applied and not shadow.habit_weights_applied
    assert on.authorship.deviation_score != off.authorship.deviation_score
    counts = on.habit_reference["nearest_counts"]
    assert sum(counts.values()) == on.habit_reference["habits_compared"] == 20
    assert set(counts) == {"student", "general", "theology", "ai"}


def test_missing_reference_is_exactly_off(tmp_path, monkeypatch):
    monkeypatch.setenv("HABIT_REFERENCE_PATH", str(tmp_path / "missing.json"))
    off, on = _run("off"), _run("on")
    assert on.authorship.deviation_score == off.authorship.deviation_score
    assert on.habit_weights_mode is None and on.habit_reference is None


def _texts():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "validation" / "public_authors" / "corpus" / "mill"
    words = " ".join(p.read_text(encoding="utf-8") for p in sorted(root.glob("on_liberty_part_0*.txt"))).split()
    return [" ".join(words[i * 400:(i + 1) * 400]) for i in range(4)]


def test_route_shadow_logs_and_keeps_reference_from_students(live_client, store_reset, monkeypatch, caplog):
    monkeypatch.setenv("HABIT_WEIGHTS", "shadow")
    papers = _texts()
    for t in papers[:3]:
        r = live_client.post("/students/demo/baseline", json={"text": t, "provenance": "verified"})
        assert r.status_code == 200, r.text[:300]
    with caplog.at_level("INFO"):
        staff = live_client.post("/students/demo/score", json={"text": papers[3], "submission_id": "h1"})
    assert staff.status_code == 200, staff.text[:300]
    body = staff.json()
    assert body["habit_weights_mode"] == "shadow"
    assert body["habit_weights_deviation_preview"] is not None
    assert body["habit_reference"]["habits_compared"] == 20
    assert any("habit_weights mode=shadow" in m for m in caplog.messages)
    stu = live_client.post("/students/demo/score", json={"text": papers[3], "submission_id": "h2"},
                           headers={"x-demo-role": "student"})
    # Since 2026-12-22 a student session gets no comparison at all.
    assert stu.status_code == 403 and set(stu.json()) == {"detail"}


@pytest.mark.parametrize("breakage", ["negative", "text", "list", "group"])
def test_bad_reference_fails_closed(tmp_path, monkeypatch, breakage):
    ref = json.loads(hw.REFERENCE_PATH.read_text())
    if breakage == "negative":
        ref["within_var"][5] = -1.0
    elif breakage == "text":
        ref["between_var"][5] = "x"
    elif breakage == "list":
        ref = [ref]
    else:
        ref["groups"]["ai"]["mean"] = ref["groups"]["ai"]["mean"][:3]
    bad = tmp_path / f"{breakage}.json"
    bad.write_text(json.dumps(ref))
    monkeypatch.setenv("HABIT_REFERENCE_PATH", str(bad))
    assert hw.habit_weight_factor() is None
    off, on = _run("off"), _run("shadow")
    assert on.habit_weights_mode is None and on.authorship.deviation_score == off.authorship.deviation_score


def test_other_measurement_abstains():
    assert hw.habit_weight_factor("fs2") is None
    assert hw.habit_weight_factor("fs2+matter") is None
    assert hw.habit_weight_factor("v1") is not None


def test_committed_fs3_reference_loads_and_differs_from_v1(monkeypatch):
    # Read under the counting rules it was built on: under later rules the
    # loader refuses it (tests/test_reference_rules_match.py).
    from original.features import text_rules

    built = json.loads(hw.REFERENCE_PATHS["fs3"].read_text())["provenance"]["rules_version"]
    monkeypatch.setattr(text_rules, "RULES_VERSION", built)
    ref = hw.load_reference("fs3")
    assert ref is not None and ref["measurement"] == "fs3"
    assert hw.REFERENCE_PATHS["fs3"].name == "habit_reference_fs3_v1.json"
    f3 = hw.habit_weight_factor("fs3+matter+para+quote")
    assert f3 is not None and np.array_equal(f3, hw.habit_weight_factor("fs3"))
    assert not np.array_equal(f3, hw.habit_weight_factor("v1"))
    assert f3.min() >= hw.FACTOR_MIN and f3.max() <= hw.FACTOR_MAX


def _impostor_stats():
    return np.full(FEATURE_DIM, 0.5), np.full(FEATURE_DIM, 0.12)


def test_other_shadow_previews_equal_their_on_under_habit_on():
    st, v, fd = _state_and_paper()
    pool = _impostor_stats()
    sh = score(st, v, fd, n_tokens=800, impostor_stats=pool,
               scoring_config=ScoringConfig(habit_weights="on", characteristic_weights="shadow"))
    on = score(st, v, fd, n_tokens=800, impostor_stats=pool,
               scoring_config=ScoringConfig(habit_weights="on", characteristic_weights="on"))
    assert sh.characteristic_deviation_preview == pytest.approx(on.authorship.deviation_score, abs=1e-12)
    mask = np.zeros(FEATURE_DIM, dtype=bool)
    mask[[ALL_FEATURE_CODES.index("that_which_ratio"), ALL_FEATURE_CODES.index("comma_rate")]] = True
    sh = score(st, v, fd, n_tokens=800, unmeasured_mask=mask,
               scoring_config=ScoringConfig(habit_weights="on", opportunity_mask="shadow"))
    on = score(st, v, fd, n_tokens=800, unmeasured_mask=mask,
               scoring_config=ScoringConfig(habit_weights="on", opportunity_mask="on"))
    assert sh.opportunity_deviation_preview == pytest.approx(on.authorship.deviation_score, abs=1e-12)
    assert on.habit_weights_applied


def test_habit_on_withholds_typicality_band():
    st, v, fd = _state_and_paper()
    off = score(st, v, fd, n_tokens=800, scoring_config=ScoringConfig(typicality_scoring_enabled=True))
    on = score(st, v, fd, n_tokens=800,
               scoring_config=ScoringConfig(typicality_scoring_enabled=True, habit_weights="on"))
    assert on.typicality_band is None
    assert off.typicality_n >= 0


def test_genre_distinctness_and_edges():
    ref = hw.load_reference()
    mean = np.array(ref["groups"]["theology"]["mean"])
    assert np.allclose(hw.genre_distinctness_factor(mean, ref, "theology")[0:5], 1.0)
    far = mean.copy()
    far[0] += 1.0
    f = hw.genre_distinctness_factor(far, ref, "theology")
    assert f[0] == hw.FACTOR_MAX
    assert np.all(hw.genre_distinctness_factor(mean, ref, "missing") == 1.0)
    assert np.all(hw._median_clip(np.zeros(FEATURE_DIM), np.zeros(FEATURE_DIM, bool)) == 1.0)
    assert np.all(hw._median_clip(np.zeros(FEATURE_DIM), np.ones(FEATURE_DIM, bool)) == 1.0)
    zero = np.zeros(FEATURE_DIM)
    assert hw.preserve_sum_of_squares(zero, np.full(FEATURE_DIM, 2.0), np.ones(FEATURE_DIM, bool)) is None
    assert hw.preserve_sum_of_squares(zero, np.full(FEATURE_DIM, 2.0), np.zeros(FEATURE_DIM, bool)) is None


def test_fit_reference_groups_one_ai_paper_and_one_theology_writer():
    X, w, g, _ = _synthetic(n_writers=4, n_docs=3)
    g = g.astype(object)
    g[:3] = "theology"
    w = np.concatenate([w, ["ai"]])
    g = np.concatenate([g, ["ai"]])
    X = np.vstack([X, np.full(FEATURE_DIM, 0.5)])
    ref = hw.fit_reference(X, w, g)
    assert ref["groups"]["ai"]["spread"] is None
    assert ref["groups"]["theology"]["n_writers"] == 1
    assert ref["groups"]["theology"]["spread"] == [0.0] * FEATURE_DIM


def test_reading_and_factor_survive_failures(monkeypatch):
    st, v, fd = _state_and_paper()
    monkeypatch.setattr(hw, "discrimination_factor", lambda ref: np.full(FEATURE_DIM, np.nan))
    assert hw.habit_weight_factor() is None
    assert hw.reference_reading(v, st.baseline_mean, st.baseline_std, st.active_feature_mask) is None

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(hw, "load_reference", boom)
    assert hw.habit_weight_factor() is None


def test_score_survives_a_failing_reading(monkeypatch):
    import original.quantum.scoring as sc

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(sc, "reference_reading", boom)
    r = _run("on")
    assert r.habit_weights_applied and r.habit_reference is None


def test_more_malformed_references_and_lonely_cohort(tmp_path, monkeypatch):
    base = json.loads(hw.REFERENCE_PATH.read_text())
    for name, mutate in {
        "groups": lambda r: r.__setitem__("groups", []),
        "spread": lambda r: r["groups"]["general"].__setitem__("spread", [-1.0] * FEATURE_DIM),
    }.items():
        ref = json.loads(json.dumps(base))
        mutate(ref)
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(ref))
        monkeypatch.setenv("HABIT_REFERENCE_PATH", str(p))
        assert hw.load_reference() is None
        assert hw.reference_reading(np.zeros(FEATURE_DIM), np.zeros(FEATURE_DIM), np.ones(FEATURE_DIM),
                                    np.ones(FEATURE_DIM, bool)) is None
    X, w, g, c = _synthetic(n_writers=5)
    c = c.astype(object)
    c[w == "w4"] = "alone"
    ref = hw.fit_reference(X, w, g, c)
    assert ref["between_var"][0] > 0


# ── Reference per measurement family (v1, fs3) ──────────────────────────────


@pytest.mark.parametrize(
    "measurement,family",
    [
        ("v1", "v1"),
        ("matter", "v1"),
        ("quote", "v1"),
        ("matter+para+quote", "v1"),
        ("fs3", "fs3"),
        ("fs3+matter+para", "fs3"),
        ("fs3+matter+para+quote", "fs3"),
        ("fs2", None),
        ("fs2+matter+quote", None),
        ("nonsense", None),
    ],
)
def test_reference_family(measurement, family):
    assert hw.reference_family(measurement) == family


def _relabelled(tmp_path, family):
    ref = json.loads(hw.REFERENCE_PATH.read_text())
    ref["measurement"] = family
    p = tmp_path / f"{family}.json"
    p.write_text(json.dumps(ref))
    return p


def test_override_is_used_only_for_its_own_family(tmp_path, monkeypatch):
    monkeypatch.setenv("HABIT_REFERENCE_PATH", str(_relabelled(tmp_path, "fs3")))
    assert hw.load_reference("v1") is None
    assert hw.habit_weight_factor("v1") is None
    assert hw.load_reference("fs3+matter+para+quote") is not None
    assert hw.habit_weight_factor("fs3") is not None
    assert hw.habit_weight_factor("fs2") is None


def test_missing_family_file_abstains(tmp_path, monkeypatch):
    monkeypatch.setitem(hw.REFERENCE_PATHS, "fs3", tmp_path / "missing.json")
    assert hw.load_reference("fs3") is None
    assert hw.habit_weight_factor("fs3") is None
    assert hw.habit_weight_factor("v1") is not None


def test_v1_factor_and_reading_are_unchanged_by_the_family_lookup():
    ref = json.loads(hw.REFERENCE_PATH.read_text())
    assert np.array_equal(hw.habit_weight_factor("v1"), hw.discrimination_factor(ref))
    st, v, _ = _state_and_paper()
    rd = hw.reference_reading(v, st.baseline_mean, st.baseline_std, st.active_feature_mask)
    assert rd["reference"] == "habit_reference_v1"


def test_fs3_score_uses_the_fs3_reference(tmp_path, monkeypatch):
    from original.features import feature_flags as ff

    monkeypatch.setenv("HABIT_REFERENCE_PATH", str(_relabelled(tmp_path, "fs3")))
    st, v, fd = _state_and_paper()
    with ff.measuring("fs3"):
        off = score(st, v, fd, n_tokens=800, scoring_config=ScoringConfig(measurement="fs3"))
        on = score(st, v, fd, n_tokens=800,
                   scoring_config=ScoringConfig(measurement="fs3", habit_weights="on"))
        fs2 = score(st, v, fd, n_tokens=800,
                    scoring_config=ScoringConfig(measurement="fs2", habit_weights="on"))
    assert off.habit_weights_mode is None and off.habit_reference is None
    assert on.habit_weights_applied and on.habit_weights_mode == "on"
    assert on.authorship.deviation_score != off.authorship.deviation_score
    assert on.habit_reference["reference"] == "habit_reference_fs3_v1"
    assert not fs2.habit_weights_applied and fs2.habit_reference is None
    # The v1 score under the same override (an fs3 file) abstains to exactly off.
    v1_off, v1_on = _run("off"), _run("on")
    assert v1_on.authorship.deviation_score == v1_off.authorship.deviation_score
    assert v1_on.habit_weights_mode is None


def test_masked_fit_leaves_placeholders_out():
    X, w, g, c = _synthetic(seed=3)
    M = np.zeros_like(X, dtype=bool)
    plain = hw.fit_reference(X, w, g, c, M)
    # With nothing masked the masked fit agrees with the plain one.
    ref = hw.fit_reference(X, w, g, c)
    assert np.allclose(plain["within_var"], ref["within_var"])
    assert np.allclose(plain["between_var"], ref["between_var"])
    assert np.allclose(plain["groups"]["general"]["mean"], ref["groups"]["general"]["mean"])
    # A placeholder on habit 0 in some papers, far from the real values,
    # would blow up the within spread if counted; masked, it is ignored.
    Xp = X.copy()
    Mp = M.copy()
    Xp[::3, 0] = 0.0
    Mp[::3, 0] = True
    masked = hw.fit_reference(Xp, w, g, c, Mp)
    unmasked = hw.fit_reference(Xp, w, g, c)
    assert masked["within_var"][0] < 0.01 < unmasked["within_var"][0]
    assert masked["between_var"][0] > 0.001


def test_masked_fit_edges():
    X, w, g, c = _synthetic(n_writers=4, n_docs=3)
    M = np.zeros_like(X, dtype=bool)
    M[:, 5] = True  # nobody measured habit 5
    M[w != "w0", 6] = True  # one writer measured habit 6
    g = g.astype(object)
    g[w == "w0"] = "theology"
    w = np.concatenate([w, ["ai", "ai"]])
    g = np.concatenate([g, ["ai", "ai"]])
    c = np.concatenate([c, ["ai", "ai"]])
    X = np.vstack([X, np.full((2, FEATURE_DIM), 0.4)])
    M = np.vstack([M, np.zeros((2, FEATURE_DIM), bool)])
    M[-1, 7] = M[-2, 7] = True
    ref = hw.fit_reference(X, w, g, c, M)
    assert ref["within_var"][5] == 0.0 and ref["between_var"][5] == 0.0
    assert ref["between_var"][6] == 0.0
    assert ref["groups"]["general"]["mean"][5] == 0.5
    assert ref["groups"]["ai"]["mean"][7] == 0.5
    assert ref["groups"]["theology"]["spread"] == [0.0] * FEATURE_DIM
    assert hw._valid(ref | {"measurement": "fs3"})
    one_ai = hw.fit_reference(X[:-1], w[:-1], g[:-1], None, M[:-1])
    assert one_ai["groups"]["ai"]["spread"] is None


def test_masked_fit_lonely_cohort_and_one_measuring_writer():
    X, w, g, c = _synthetic(n_writers=5)
    c = c.astype(object)
    c[w == "w4"] = "alone"
    M = np.zeros_like(X, dtype=bool)
    assert hw.fit_reference(X, w, g, c, M)["between_var"][0] > 0
    M[w != "w0", :] = True  # only one writer measured anything
    ref = hw.fit_reference(X, w, g, None, M)
    assert ref["between_var"] == [0.0] * FEATURE_DIM
