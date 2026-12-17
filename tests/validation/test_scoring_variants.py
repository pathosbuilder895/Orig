"""validation/scoring_variants: the study's helpers and its committed report."""

from __future__ import annotations

import json

import numpy as np
import pytest

from validation.scoring_variants import run as R  # noqa: N812


def test_cut_for_rate_flags_at_most_the_rate():
    own = [float(x) for x in range(100)]
    cut = R.cut_for_rate(own, 0.05)
    assert sum(d >= cut for d in own) == 5
    assert sum(d >= R.cut_for_rate(own, 0.0) for d in own) == 0
    assert R.cut_for_rate([1.0, 2.0], 1.0) == 1.0


def test_band_and_ternary_and_cosine():
    cuts = {"monitor": 0.2, "schedule_conversation": 1.0, "escalate": 1.3}
    assert [R.band(d, cuts) for d in (0.1, 0.5, 1.1, 1.5)] == [
        "no_action",
        "monitor",
        "schedule_conversation",
        "escalate",
    ]
    assert R.ternary(np.array([-2.0, -0.5, 0.0, 0.5, 1.0]), 1.0).tolist() == [-1, 0, 0, 0, 1]
    a = np.array([1.0, 2.0, 0.0])
    assert R.cosine_distance(a, 5 * a) == pytest.approx(0.0)
    assert R.cosine_distance(a, -a) == pytest.approx(2.0)
    assert R.cosine_distance(a, np.zeros(3)) == 1.0


def test_auc_and_wilson():
    assert R.auc([0.1, 0.2], [0.3, 0.4]) == 1.0
    assert R.auc([0.3], [0.3]) == 0.5
    assert R.auc([], [1.0]) is None
    lo, hi = R.wilson(0, 94)
    assert lo == 0.0 and 0.03 < hi < 0.05
    assert R.wilson(0, 0) == [0.0, 1.0]


def test_dev_from_rms_matches_the_engine_calibration():
    assert R.dev_from_rms(0.0, 1.0) == 0.0
    assert R.dev_from_rms(2.35, 1.0) == pytest.approx(np.tanh(1.0))
    assert R.dev_from_rms(100.0, 1.15) == 1.0


def test_noisy_mask_grows_with_the_cut():
    sizes = [int(R.noisy_mask(c).sum()) for c in R.D_RATIO_CUTS]
    assert sizes == sorted(sizes) and sizes[0] > 0


def test_holdout_refuses_without_a_committed_preregistration(tmp_path):
    assert not R._committed_unchanged(R.HERE / "no_such_file.json")


def test_bootstrap_is_deterministic_and_zero_against_itself():
    rng = np.random.default_rng(0)
    rs = []
    for w in range(6):
        for kind, mu in (("own", 0.3), ("other", 0.6)):
            for _ in range(3):
                d = float(rng.normal(mu, 0.1))
                rs.append({"writer": f"w{w}", "kind": kind, "d": {"A": d, "X": d}})
    cuts = {a: {"schedule_conversation": 0.5} for a in ("A", "X")}
    b1 = R.bootstrap(rs, ["A", "X"], cuts)
    assert b1 == R.bootstrap(rs, ["A", "X"], cuts)
    assert b1["X"]["auc_gain"] == [0.0, 0.0]


def test_committed_report_is_consistent_with_its_rule():
    der = json.loads(R.DERIVATION.read_text(encoding="utf-8"))
    rep = json.loads(R.REPORT.read_text(encoding="utf-8"))
    assert rep["student_writing"] is False and der["student_writing"] is False
    assert rep["chosen"] == der["chosen"]
    # The hold-out run reproduced today's recorded G9P run exactly.
    fid = rep["fidelity"]["today_vs_recorded_g9p"]
    assert fid["same_action"] == fid["n"] == 210
    for arm, v in rep["verdicts"].items():
        res = {
            "same": rep["cells"]["same"][arm],
            "short": rep["cells"]["short"][arm],
            "_base_short_auc": rep["cells"]["short"]["A"]["auc"]["other_vs_own"],
        }
        assert R.verdict(arm, res) == v
    # The wired reference carries arm F's derivation cut points.
    ref = json.loads((R.ROOT / "original/data/pattern_distance_v1.json").read_text())
    assert der["chosen"]["F"] == "F_E+B"
    assert ref["cut_points"] == der["cut_points"]["F"]["g9_bar"]
    assert ref["mean"] == der["population_reference"]["mean"]
    assert ref["sd"] == der["population_reference"]["sd"]
