"""WRITING_MIXES: small everyday words and grammar pairs, behind a flag."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from original.constants import ACTION_THRESHOLDS, ALL_FEATURE_CODES, FEATURE_DIM
from original.quantum import writing_mixes as wm
from original.quantum.scoring import ScoringConfig, _parse_writing_mixes_mode, score
from original.quantum.state import BaselineSample, StudentState

FAR = wm.MixDistances(small_words=1.3, grammar_pairs=1.3)
NEAR = wm.MixDistances(small_words=0.1, grammar_pairs=0.1)


@pytest.mark.parametrize(
    ("raw", "mode"),
    [("on", "on"), ("1", "on"), ("SHADOW", "shadow"), ("off", "off"), ("", "off"), ("yes", "off")],
)
def test_mode_parser(raw, mode):
    assert _parse_writing_mixes_mode(raw) == mode


def _run(mode, d=FAR, extra=None, **cfg):
    rng = np.random.default_rng(7)
    st = StudentState(student_id="wm:t")
    base = np.full(FEATURE_DIM, 0.5)
    for i in range(3):
        st.add_sample(
            BaselineSample(
                text="",
                vector=np.clip(base + rng.normal(0, 0.03, FEATURE_DIM), 0, 1),
                provenance="verified",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    v = np.clip(base + rng.normal(0, 0.08, FEATURE_DIM), 0, 1)
    fd = dict(zip(ALL_FEATURE_CODES, v.tolist(), strict=True))
    return score(
        st, v, fd, n_tokens=500, scoring_config=ScoringConfig(writing_mixes=mode, **cfg),
        writing_mixes=d, **(extra or {}),
    )  # fmt: skip


def _same(a, b):
    return (
        a.authorship.deviation_score == b.authorship.deviation_score
        and a.recommendation.action == b.recommendation.action
    )


def test_off_ignores_what_the_caller_passes():
    a, b = _run("off", FAR), _run("off", None)
    assert _same(a, b)
    assert a.writing_mixes_mode is None and a.small_words_distance is None


@pytest.fixture
def all_formulas(tmp_path, monkeypatch):
    """A reference that also has formulas for fs3 and the pattern distance."""
    ref = json.loads(wm.DATA_PATH.read_text())
    ref["bases"] = dict.fromkeys(wm.BASES, ref["bases"]["v1"])
    path = tmp_path / "all.json"
    path.write_text(json.dumps(ref))
    monkeypatch.setenv("WRITING_MIXES_PATH", str(path))


@pytest.mark.parametrize("cfg", [{}, {"measurement": "fs3"}, {"pattern_distance": "on"}])
def test_shadow_changes_nothing_and_previews_exactly_on(cfg, all_formulas):
    off, shadow, on = (_run(m, **cfg) for m in ("off", "shadow", "on"))
    assert _same(off, shadow)
    assert not _same(off, on)
    assert shadow.writing_mixes_deviation_preview == on.authorship.deviation_score
    assert shadow.writing_mixes_action_preview == on.recommendation.action
    assert shadow.small_words_distance == on.small_words_distance == FAR.small_words
    assert on.writing_mixes_applied and not shadow.writing_mixes_applied
    assert on.writing_mixes_deviation_preview is None


def test_on_joins_the_score_and_the_two_distances():
    b = wm.load_reference()["bases"]["v1"]
    base = _run("off").authorship.deviation_score
    on = _run("on").authorship.deviation_score
    assert on == pytest.approx(wm.combine(base, FAR, b))
    assert _run("on", NEAR).authorship.deviation_score < on


@pytest.mark.parametrize(
    ("other", "preview"),
    [
        ("pattern_distance", "pattern_deviation_preview"),
        ("habit_weights", "habit_weights_deviation_preview"),
        ("opportunity_mask", "opportunity_deviation_preview"),
        ("characteristic_weights", "characteristic_deviation_preview"),
    ],
)
def test_another_switchs_preview_is_what_on_would_give_beside_the_mixes(other, preview):
    mask = np.zeros(FEATURE_DIM, dtype=bool)
    mask[ALL_FEATURE_CODES.index("that_which_ratio")] = True
    peers = (np.full(FEATURE_DIM, 0.5), np.linspace(0.02, 0.3, FEATURE_DIM))
    extra = {"unmeasured_mask": mask, "impostor_stats": peers}
    shadow = _run("on", extra=extra, **{other: "shadow"})
    on = _run("on", extra=extra, **{other: "on"})
    assert getattr(shadow, preview) == on.authorship.deviation_score
    assert on.authorship.deviation_score != _run("on").authorship.deviation_score


def test_the_writer_line_compares_scores_without_the_mixes():
    # The past papers' own leave-one-out scores carry no mixes.
    on, off = (_run(m, writer_line="shadow") for m in ("on", "off"))
    assert off.writer_line_z is not None
    assert on.writer_line_z == off.writer_line_z


@pytest.mark.parametrize(
    "cfg", [{"measurement": "matter"}, {"measurement": "fs3"}, {"pattern_distance": "on"}]
)
def test_a_starting_score_without_a_formula_abstains(cfg):
    for mode in ("on", "shadow"):
        r = _run(mode, **cfg)
        assert _same(r, _run("off", **cfg))
        assert r.writing_mixes_mode is None and r.writing_mixes_deviation_preview is None


def test_nothing_measured_abstains():
    assert _same(_run("on", None), _run("off"))


def test_on_uses_the_product_bands_and_withholds_typicality():
    tuned = {"no_action": 0.01, "monitor": 0.02, "escalate": 0.03}
    assert _same(_run("on", tuned_action_thresholds=tuned), _run("on"))
    r = _run("on", typicality_scoring_enabled=True)
    assert r.typicality_band is None


def test_cut_points_land_on_the_band_edges():
    for b in wm.load_reference()["bases"].values():
        one = {**b, "mean": [0.0] * 3, "sd": [1.0] * 3, "coef": [1.0, 0.0, 0.0], "intercept": 0.0}
        for k in ("monitor", "schedule_conversation", "escalate"):
            c = b["cut_points"][k]
            got = wm.combine(float(np.log(c / (1 - c))), NEAR, one)
            assert got == pytest.approx(ACTION_THRESHOLDS[k][0])


# ── the reference file ────────────────────────────────────────────────────────


def test_committed_reference():
    ref = wm.load_reference()
    # Only the starting score that met the study's rules (README.md).
    assert set(ref["bases"]) == {"v1"}
    assert len(ref["small_words"]["items"]) == 62 and len(ref["grammar_pairs"]["items"]) == 60


@pytest.mark.parametrize(
    "breakage",
    ["missing", "list", "no_bases", "base", "coef", "short", "cuts", "cut_order", "cut_text",
     "profile", "items", "sd", "dup", "bool", "unknown_base"],
)  # fmt: skip
def test_bad_reference_fails_closed(tmp_path, monkeypatch, breakage):
    ref = json.loads(wm.DATA_PATH.read_text())
    b = ref["bases"]["v1"]
    if breakage == "list":
        ref = [ref]
    elif breakage == "no_bases":
        del ref["bases"]
    elif breakage == "base":
        ref["bases"]["v1"] = 3
    elif breakage == "coef":
        b["coef"][0] = -0.1
    elif breakage == "short":
        b["mean"] = b["mean"][:2]
    elif breakage == "cuts":
        b["cut_points"] = None
    elif breakage == "cut_order":
        b["cut_points"]["escalate"] = 0.0001
    elif breakage == "cut_text":
        b["cut_points"]["monitor"] = "x"
    elif breakage == "profile":
        ref["small_words"] = None
    elif breakage == "items":
        ref["small_words"]["items"] = []
    elif breakage == "sd":
        ref["grammar_pairs"]["sd"][0] = 0.0
    elif breakage == "dup":
        ref["small_words"]["items"][1] = ref["small_words"]["items"][0]
    elif breakage == "bool":
        b["sd"][0] = True
    elif breakage == "unknown_base":
        ref["bases"]["v9"] = b
    path = tmp_path / "ref.json"
    if breakage != "missing":
        path.write_text(json.dumps(ref))
    monkeypatch.setenv("WRITING_MIXES_PATH", str(path))
    assert wm.load_reference() is None
    assert _same(_run("on"), _run("off"))


# ── measuring papers ──────────────────────────────────────────────────────────


def _texts():
    root = Path(__file__).resolve().parents[2] / "validation" / "public_authors" / "corpus" / "mill"
    words = " ".join(
        p.read_text(encoding="utf-8") for p in sorted(root.glob("on_liberty_part_0*.txt"))
    ).split()
    return [" ".join(words[i * 400 : (i + 1) * 400]) for i in range(4)]


def test_counts_by_hand():
    n, words, m, pairs = wm._counts("The old dog and the cat slept.")
    assert n == 7 and words["the"] == 2 and m == 8
    assert pairs["ADJ>NOUN"] == 1 and pairs["NOUN>CC"] == 1 and pairs["VERB>PUNCT"] == 1
    assert sum(pairs.values()) == 7


def test_distances():
    ref, t = wm.load_reference(), _texts()
    same = wm.mix_distances(t[0], [t[0]] * 3, ref)
    assert same.small_words == pytest.approx(0, abs=1e-9)
    assert same.grammar_pairs == pytest.approx(0, abs=1e-9)
    d = wm.mix_distances(t[3], t[:3], ref)
    assert 0 < d.small_words < 2 and 0 < d.grammar_pairs < 2


def test_distances_abstain():
    ref, t = wm.load_reference(), _texts()
    assert wm.mix_distances(t[3], t[:3], None) is None
    assert wm.mix_distances(t[3], t[:2], ref) is None
    assert wm.mix_distances("Too short.", t[:3], ref) is None
    assert wm.mix_distances(t[3], [t[0], t[1], ""], ref) is None


def test_route_shadow_logs_and_attaches_for_staff(live_client, store_reset, monkeypatch, caplog):
    papers = _texts()
    for t in papers[:3]:
        r = live_client.post("/students/demo/baseline", json={"text": t, "provenance": "verified"})
        assert r.status_code == 200, r.text[:300]
    ask = {"text": papers[3], "submission_id": "p1"}
    off = live_client.post("/students/demo/score", json=ask).json()
    monkeypatch.setenv("WRITING_MIXES", "shadow")
    with caplog.at_level("INFO"):
        body = live_client.post("/students/demo/score", json=ask).json()
    assert body["writing_mixes_mode"] == "shadow" and body["small_words_distance"] > 0
    assert body["authorship"]["deviation_score"] == off["authorship"]["deviation_score"]
    assert "writing_mixes_mode" not in off
    line = next(m for m in caplog.messages if m.startswith("writing_mixes mode=shadow"))
    assert "demo" not in line


def test_a_failure_never_fails_the_score(live_client, store_reset, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(wm, "mix_distances", boom)
    monkeypatch.setenv("WRITING_MIXES", "on")
    papers = _texts()
    for t in papers[:3]:
        live_client.post("/students/demo/baseline", json={"text": t, "provenance": "verified"})
    r = live_client.post("/students/demo/score", json={"text": papers[3], "submission_id": "p"})
    assert r.status_code == 200 and "writing_mixes_mode" not in r.json()


def test_staff_only_keys_cover_the_diagnostics():
    from original.voice import STAFF_ONLY_KEYS

    assert {
        "small_words_distance",
        "grammar_pairs_distance",
        "writing_mixes_deviation_preview",
        "writing_mixes_action_preview",
    } <= STAFF_ONLY_KEYS
