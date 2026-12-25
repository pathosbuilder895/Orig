"""The fs3 bounds table (original/features/norm_v3.py) is used under
FEATURE_SET=3 only: v1 and fs2 read NORM_BOUNDS exactly as before, the
committed JSON names only habits that exist, and every bound is lo < hi."""

from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import numpy as np
import pytest

from original import evidence as ev
from original.constants import BASE_FEATURE_CODES, NORM_BOUNDS, TIER17_CODES, TIER18_CODES
from original.evidence_features import _display_info
from original.features import feature_flags as ff
from original.features import norm_v3, pipeline

ROOT = Path(__file__).resolve().parents[1]
TEXT = (
    "The argument begins with a claim about grace. It is not obvious, and yet it "
    "matters. Paul writes to a church in trouble; he does not soften the point.\n\n"
    "Second, the letter turns to practice. What should the reader do? The answer "
    "is patient, careful and plain, though some will find it hard to accept.\n\n"
    "Finally, the conclusion returns to the opening claim and states it again."
)
#: A code with fs3 bounds whose NORM_BOUNDS is (0, 1), for the display check.
UNIT_CODE = next(c for c in sorted(norm_v3.NORM_BOUNDS_V3) if NORM_BOUNDS[c] == (0.0, 1.0))
ANY_V3 = sorted(norm_v3.NORM_BOUNDS_V3)[0]


# ── The committed table ─────────────────────────────────────────────────────


def test_committed_json_exists_and_loads():
    assert norm_v3.DATA_PATH == ROOT / "original" / "data" / "norm_bounds_fs3.json"
    assert norm_v3.DATA_PATH.exists()
    bounds, provenance = norm_v3.load()
    assert bounds == dict(norm_v3.NORM_BOUNDS_V3)
    assert bounds, "the fs3 table is empty"
    for key in ("corpus", "date", "method", "git_sha", "script", "papers"):
        assert provenance.get(key), key


def test_table_covers_only_known_calibratable_codes():
    assert set(norm_v3.NORM_BOUNDS_V3) <= set(BASE_FEATURE_CODES)
    assert not set(norm_v3.NORM_BOUNDS_V3) & (set(TIER17_CODES) | set(TIER18_CODES))
    assert norm_v3.CALIBRATABLE <= set(BASE_FEATURE_CODES)


def test_every_bound_is_finite_lo_below_hi():
    for code, (lo, hi) in norm_v3.NORM_BOUNDS_V3.items():
        assert math.isfinite(lo) and math.isfinite(hi) and lo < hi, code


def test_raw_json_matches_loaded_table():
    doc = json.loads(norm_v3.DATA_PATH.read_text())
    assert doc["schema"] == 1 and doc["measurement"] == "fs3"
    for code, entry in doc["bounds"].items():
        assert norm_v3.NORM_BOUNDS_V3[code] == (entry["lo"], entry["hi"])


@pytest.mark.parametrize(
    "entry, message",
    [
        ({"not_a_habit": {"lo": 0.0, "hi": 1.0}}, "not a calibratable"),
        ({"typing_speed_cv": {"lo": 0.0, "hi": 1.0}}, "not a calibratable"),
        ({"burstiness": {"lo": 1.0, "hi": 1.0}}, "not lo < hi"),
        ({"burstiness": {"lo": 2.0, "hi": 1.0}}, "not lo < hi"),
        ({"burstiness": {"lo": 0.0, "hi": float("inf")}}, "not lo < hi"),
    ],
)
def test_load_rejects_bad_entries(tmp_path, entry, message):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"schema": 1, "measurement": "fs3", "bounds": entry}))
    with pytest.raises(ValueError, match=message):
        norm_v3.load(path)


def test_load_rejects_wrong_schema(tmp_path):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"schema": 2, "measurement": "fs3", "bounds": {}}))
    with pytest.raises(ValueError, match="schema-1"):
        norm_v3.load(path)


# ── Which bounds are used ───────────────────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2", "matter", "fs2+matter+para"])
def test_not_fs3_reads_norm_bounds_exactly(measurement):
    with ff.measuring(measurement):
        for code in NORM_BOUNDS:
            assert norm_v3.bounds(code) == NORM_BOUNDS[code]
            assert norm_v3.bounds_for(code, ff.text_v3()) == NORM_BOUNDS[code]


@pytest.mark.parametrize("measurement", ["fs3", "fs3+matter+para"])
def test_fs3_reads_v3_where_present(measurement):
    with ff.measuring(measurement):
        for code in NORM_BOUNDS:
            # 2026-12-24: a share by definition without an entry is read on 0 to 1.
            old = (0.0, 1.0) if code in norm_v3.SHARES_BY_DEFINITION else NORM_BOUNDS[code]
            old = norm_v3.SET_BY_HAND.get(code, old)
            want = norm_v3.NORM_BOUNDS_V3.get(code, old)
            assert norm_v3.bounds(code) == want
            assert norm_v3.bounds_for(code, True) == want


def test_normalise_uses_v3_bounds_only_under_fs3():
    lo, hi = norm_v3.NORM_BOUNDS_V3[ANY_V3]
    mid = (lo + hi) / 2
    with ff.measuring("fs3"):
        assert pipeline._normalise(mid, ANY_V3) == pytest.approx(0.5)
    old_lo, old_hi = NORM_BOUNDS[ANY_V3]
    with ff.measuring("v1"):
        want = float(np.clip((mid - old_lo) / (old_hi - old_lo), 0.0, 1.0))
        assert pipeline._normalise(mid, ANY_V3) == want


def test_extract_features_ignores_table_outside_fs3(monkeypatch):
    before = {}
    for measurement in ("v1", "fs2"):
        with ff.measuring(measurement):
            before[measurement] = pipeline.extract_features(TEXT)
    absurd = {code: (-1e6, -1e5) for code in norm_v3.CALIBRATABLE}
    monkeypatch.setattr(norm_v3, "NORM_BOUNDS_V3", absurd)
    for measurement in ("v1", "fs2"):
        with ff.measuring(measurement):
            assert pipeline.extract_features(TEXT) == before[measurement], measurement
    with ff.measuring("fs3"):  # the same table does move fs3
        assert set(pipeline.extract_features(TEXT).values()) >= {1.0}


def test_extract_features_follows_table_under_fs3(monkeypatch):
    with ff.measuring("fs3"):
        raw = pipeline.extract_raw_features(TEXT)
    code = "char_trigram_entropy"
    monkeypatch.setattr(norm_v3, "NORM_BOUNDS_V3", {code: (raw[code] - 1.0, raw[code] + 1.0)})
    with ff.measuring("fs3"):
        assert pipeline.extract_features(TEXT)[code] == pytest.approx(0.5)


def test_unnormalise_reads_back_through_the_bounds_in_force():
    lo, hi = norm_v3.NORM_BOUNDS_V3[ANY_V3]
    with ff.measuring("fs3"):
        assert ev._unnormalise(0.25, ANY_V3) == pytest.approx(lo + 0.25 * (hi - lo))
    old_lo, old_hi = NORM_BOUNDS[ANY_V3]
    with ff.measuring("v1"):
        assert ev._unnormalise(0.25, ANY_V3) == old_lo + 0.25 * (old_hi - old_lo)


def test_unnormalise_round_trips_normalise_under_fs3():
    lo, hi = norm_v3.NORM_BOUNDS_V3[ANY_V3]
    raw = lo + 0.3 * (hi - lo)
    with ff.measuring("fs3"):
        assert ev._unnormalise(pipeline._normalise(raw, ANY_V3), ANY_V3) == pytest.approx(raw)


def test_display_engine_is_raw_follows_the_bounds():
    assert _display_info(UNIT_CODE, False)["engine_is_raw"] is True
    assert _display_info(UNIT_CODE, True)["engine_is_raw"] is False
    untouched = next(
        c
        for c in BASE_FEATURE_CODES
        if NORM_BOUNDS[c] == (0.0, 1.0) and c not in norm_v3.NORM_BOUNDS_V3
    )
    assert _display_info(untouched, True)["engine_is_raw"] is True


# ── The calibration script's method ─────────────────────────────────────────


def _script():
    path = ROOT / "scripts" / "calibrate_fs3_bounds.py"
    spec = importlib.util.spec_from_file_location("calibrate_fs3_bounds", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_script_bounds_are_p05_p95_with_five_percent_margin():
    cal = _script()
    assert cal.proposed_bounds(0.4, 0.8) == (0.38, 0.84)
    assert cal.proposed_bounds(0.0, 2.0) == (0.0, 2.1)
    assert cal.proposed_bounds(-1.0, 1.0) == (-1.05, 1.05)


def test_script_flags_match_calibrate_bounds():
    cal = _script()
    assert cal.misfit_flags(0.1, 0.9, 0.0, 1.0) == []
    assert "HI_TOO_TIGHT" in cal.misfit_flags(0.1, 3.0, 0.0, 2.5)
    assert "HI_TOO_LOOSE" in cal.misfit_flags(0.0, 0.3, 0.0, 1.0)
    assert "LO_TOO_TIGHT" in cal.misfit_flags(1.0, 3.0, 2.0, 8.0)
    assert "SPREAD_TOO_NARROW" in cal.misfit_flags(8.7, 9.2, 6.0, 12.0)


def test_script_clipped_share():
    cal = _script()
    values = np.array([0.0, 0.5, 1.0, 2.0])
    assert cal.clipped_share(values, 0.1, 1.5) == 0.5


# ── Nothing to measure: the bounds midpoint under fs3 only ─────────────────

#: Too short for most registered habits: no citations, no hedges, one paragraph.
SHORT = "I think so. It is fine."


def test_fs3_unmeasured_habits_read_the_middle_of_the_scale():
    from original.features.opportunity import (
        OPPORTUNITY_FEATURES,
        SET_ASIDE_V3,
        opportunity_counts,
    )

    with ff.measuring("fs3"):
        counts = opportunity_counts(SHORT)
        raw, unmeasured = pipeline.extract_raw_and_unmeasured(SHORT)
        feats = pipeline.extract_features(SHORT)
        want = {c for c, s in OPPORTUNITY_FEATURES.items() if counts[c] < max(1, s.floor)}
        want |= SET_ASIDE_V3  # never compared under fs3, whatever the paper
        assert unmeasured == want
        # The two the calibration found reading off the middle before.
        assert {"transition_predictability", "filler_hedge_cluster_rate"} <= unmeasured
        for code in unmeasured:
            lo, hi = norm_v3.bounds(code)
            assert raw[code] == (lo + hi) / 2, code
            assert feats[code] == pytest.approx(0.5, abs=1e-12), code
        assert pipeline.extract_raw_features(SHORT) == raw


def test_fs3_measured_habits_are_not_touched(monkeypatch):
    """A habit with enough opportunities keeps the extractor's own value."""
    with ff.measuring("fs3"):
        raw, unmeasured = pipeline.extract_raw_and_unmeasured(TEXT)
        monkeypatch.setattr(pipeline, "_below_floor", lambda _counts: frozenset())
        own = pipeline.extract_raw_features(TEXT)
    assert unmeasured
    for code in own:
        if code not in unmeasured:
            assert raw[code] == own[code], code


@pytest.mark.parametrize("measurement", ["v1", "fs2", "fs2+matter+para"])
def test_not_fs3_never_reads_opportunities(monkeypatch, measurement):
    """v1 and fs2 keep the extractors' placeholders: the opportunity counts
    are never even computed there, so their vectors are unchanged."""

    def boom(*_a, **_k):
        raise AssertionError("opportunity counts read outside fs3")

    with ff.measuring(measurement):
        before = pipeline.extract_features(SHORT)
        monkeypatch.setattr(pipeline, "_counts_for", boom)
        monkeypatch.setattr(pipeline, "_below_floor", boom)
        raw, unmeasured = pipeline.extract_raw_and_unmeasured(SHORT)
        assert unmeasured == frozenset()
        assert pipeline.extract_features(SHORT) == before
        # transition_predictability's 0.5 "nothing to compare" placeholder,
        # through NORM_BOUNDS as before.
        assert raw["transition_predictability"] == 0.5


def test_evidence_says_nothing_to_measure_under_fs3_only():
    code = "ibid_usage_rate"  # whole-text, plain unit, no citations in SHORT
    past = [("past paper 1", TEXT), ("past paper 2", SHORT)]
    for fast in (False, True):
        ev._light_raw.cache_clear()
        ev._paper_values.cache_clear()
        with ff.measuring("fs3"):
            kw = {}
            if fast:
                vec = [pipeline.extract_features(t) for t in (SHORT, TEXT, SHORT)]
                kw = {"submission_vector": vec[0], "baseline_vectors": vec[1:]}
            entry = {e["code"]: e for e in ev.build_all_features(SHORT, past, **kw)}[code]
        assert entry["kind"] == "whole_text", fast
        assert entry["plain_note"] == ev.NOTHING_TO_MEASURE_NOTE, fast
        assert "plain" not in entry, fast
        assert entry["engine_scale"]["this_paper"] == pytest.approx(0.5), fast
    ev._light_raw.cache_clear()
    ev._paper_values.cache_clear()
    with ff.measuring("v1"):
        entry = {e["code"]: e for e in ev.build_all_features(SHORT, past)}[code]
    assert entry.get("plain_note") != ev.NOTHING_TO_MEASURE_NOTE
    assert "plain" in entry


# ── Anything keyed or stamped on an fs3 vector follows the bounds ──────────


def test_bounds_digest_follows_lo_and_hi_only(monkeypatch):
    digest = norm_v3.bounds_digest()
    assert len(digest) == 64
    same = {c: (float(lo), float(hi)) for c, (lo, hi) in norm_v3.NORM_BOUNDS_V3.items()}
    monkeypatch.setattr(norm_v3, "NORM_BOUNDS_V3", same)
    assert norm_v3.bounds_digest() == digest
    lo, hi = same[ANY_V3]
    monkeypatch.setattr(norm_v3, "NORM_BOUNDS_V3", {**same, ANY_V3: (lo, hi * 2 + 1)})
    assert norm_v3.bounds_digest() != digest


def test_vector_cache_key_holds_the_bounds_under_fs3_only(monkeypatch):
    from validation import vector_cache

    keys = {}
    for measurement in ("v1", "fs2", "fs3"):
        with ff.measuring(measurement):
            keys[measurement] = vector_cache.vector_cache_key("a", "tfidf")
    lo, hi = norm_v3.NORM_BOUNDS_V3[ANY_V3]
    monkeypatch.setattr(
        norm_v3, "NORM_BOUNDS_V3", {**norm_v3.NORM_BOUNDS_V3, ANY_V3: (lo, hi * 2 + 1)}
    )
    for measurement in ("v1", "fs2"):
        with ff.measuring(measurement):
            assert vector_cache.vector_cache_key("a", "tfidf") == keys[measurement]
    with ff.measuring("fs3"):
        assert vector_cache.vector_cache_key("a", "tfidf") != keys["fs3"]


# ── The minimum-papers rule ────────────────────────────────────────────────


def test_script_needs_100_measured_papers():
    cal = _script()
    assert cal.MIN_PAPERS == 100


def test_committed_table_rests_on_enough_papers():
    doc = json.loads(norm_v3.DATA_PATH.read_text())
    for code, entry in doc["bounds"].items():
        assert entry["n"] >= _script().MIN_PAPERS, code
    assert "citation_style_consistency" not in doc["bounds"]


# ── Shares by definition ───────────────────────────────────────────────────


def test_a_share_without_an_entry_is_read_on_0_to_1(monkeypatch):
    monkeypatch.setattr(norm_v3, "NORM_BOUNDS_V3", {"ibid_usage_rate": (0.0, 0.5)})
    with ff.measuring("fs3"):
        for code in norm_v3.SHARES_BY_DEFINITION - {"ibid_usage_rate"}:
            assert norm_v3.bounds(code) == norm_v3.bounds_for(code, True) == (0.0, 1.0), code
            assert pipeline._normalise(0.25, code) == 0.25, code
        assert norm_v3.bounds("ibid_usage_rate") == (0.0, 0.5)  # a calibrated entry wins
    with ff.measuring("v1"):
        for code in norm_v3.SHARES_BY_DEFINITION:
            assert norm_v3.bounds(code) == NORM_BOUNDS[code], code


def test_the_shares_are_the_nine_agreed_ones():
    assert norm_v3.SHARES_BY_DEFINITION == {
        "paraphrase_density", "ibid_usage_rate", "source_loyalty_index",
        "citation_style_consistency", "citation_position_pref", "signal_verb_assertiveness",
        "signal_verb_entropy", "catastrophe_index", "clausulae_consistency",
    }  # fmt: skip
    assert norm_v3.SHARES_BY_DEFINITION <= norm_v3.CALIBRATABLE


def test_the_digest_follows_the_shares(monkeypatch):
    # A stored fs3 vector read on NORM_BOUNDS is stale once 0 to 1 is in force.
    digest = norm_v3.bounds_digest()
    monkeypatch.setattr(norm_v3, "SHARES_BY_DEFINITION", frozenset())
    assert norm_v3.bounds_digest() != digest


def test_quotes_and_cites_is_scaled_from_school_papers(monkeypatch):
    # The corpus hardly cites, so its percentiles read any citing school paper as 1.0.
    code = "source_integration_style"
    assert norm_v3.SET_BY_HAND == {code: (0.0, 0.5)}
    assert code not in norm_v3.NORM_BOUNDS_V3 and code not in norm_v3.SHARES_BY_DEFINITION
    with ff.measuring("fs3"):
        assert norm_v3.bounds(code) == norm_v3.bounds_for(code, True) == (0.0, 0.5)
        assert pipeline._normalise(0.25, code) == 0.5
    with ff.measuring("v1"):
        assert norm_v3.bounds(code) == NORM_BOUNDS[code]
    digest = norm_v3.bounds_digest()
    monkeypatch.setattr(norm_v3, "SET_BY_HAND", {})
    assert norm_v3.bounds_digest() != digest


def _share_rows(cal, monkeypatch, values, unmeasured_after):
    code = "paraphrase_density"
    monkeypatch.setattr(cal, "CODES", [code])
    v1 = [{"raw": {code: 0.02 * i}, "unmeasured": []} for i in range(len(values))]
    v3 = [
        {"raw": {code: float(x)}, "unmeasured": [code] if i >= unmeasured_after else []}
        for i, x in enumerate(values)
    ]
    rows = cal.analyse(v1, v3)
    monkeypatch.setenv("_FS3_SOURCE_DIGEST", "x")
    assert code in cal.report(rows, len(v3))
    return rows[0], cal.table_json(rows, len(v3), "2026-12-24")["bounds"]


def test_analyse_leaves_a_share_few_papers_measure_on_0_to_1(monkeypatch):
    # 30 of 200 papers credit a source three times or more: too few.
    cal = _script()
    row, table = _share_rows(cal, monkeypatch, [0.1] * 200, 30)
    assert row["decision"] == "too_few_papers" and row["n"] == 30
    assert row["old"] == [0.0, 1.0]  # not NORM_BOUNDS, a rate per 100 words
    assert table == {}


def test_analyse_leaves_a_share_that_is_nearly_always_0_on_0_to_1(monkeypatch):
    cal = _script()
    row, table = _share_rows(cal, monkeypatch, [0.0] * 190 + [0.5] * 10, 200)
    assert row["decision"] == "too_few_nonzero"
    assert row["new"] == [0.0, 1.0] and table == {}


def test_analyse_calibrates_a_share_enough_papers_measure(monkeypatch):
    cal = _script()
    row, table = _share_rows(cal, monkeypatch, np.linspace(0.0, 0.2, 200), 200)
    assert row["decision"] == "fs3_bounds"
    assert table["paraphrase_density"]["hi"] == pytest.approx(0.19 * 1.05, abs=1e-4)


# ── The zero-heavy rule ────────────────────────────────────────────────────


def _zero_heavy_values(n_zero: int, nonzero: list[float]) -> np.ndarray:
    return np.array([0.0] * n_zero + nonzero)


def test_zero_heavy_takes_p95_over_the_nonzero_papers():
    """appeal_to_authority_density's shape: 588 zeros, 31 non-zero papers,
    so P95 of all papers lands between 0 and the smallest non-zero value."""
    cal = _script()
    nonzero = [0.033 + 0.01 * i for i in range(31)]
    values = _zero_heavy_values(588, nonzero)
    assert 0 < np.percentile(values, 95) < min(nonzero)
    rule, p_hi = cal.zero_heavy_upper(values)
    assert rule == "zero_heavy"
    assert p_hi == pytest.approx(np.percentile(nonzero, 95))
    lo, hi = cal.proposed_bounds(0.0, p_hi)
    assert lo == 0.0 and hi > max(nonzero) * 0.9
    # One appeal no longer reads at the top of the scale.
    assert cal._norm(min(nonzero), lo, hi) < 0.2


def test_zero_heavy_when_under_ten_percent_are_nonzero():
    """P95 already reaches the non-zero values, but they are under 10% of
    the papers, so P95 sits among the lowest of them."""
    cal = _script()
    nonzero = [0.01 * (i + 1) for i in range(40)]
    values = _zero_heavy_values(560, nonzero)
    assert np.percentile(values, 95) >= min(nonzero)
    rule, p_hi = cal.zero_heavy_upper(values)
    assert rule == "zero_heavy"
    assert p_hi == pytest.approx(np.percentile(nonzero, 95))


def test_zero_heavy_needs_20_nonzero_papers():
    cal = _script()
    assert cal.MIN_NONZERO == 20
    assert cal.zero_heavy_upper(_zero_heavy_values(600, [0.05] * 19)) == (
        "too_few_nonzero",
        None,
    )
    assert cal.zero_heavy_upper(_zero_heavy_values(600, [0.05] * 20))[0] == "zero_heavy"


@pytest.mark.parametrize(
    "values",
    [
        np.linspace(0.0, 1.0, 200),  # spread out, a single 0
        np.array([0.0] * 50 + [0.1 + 0.01 * i for i in range(150)]),  # 25% zeros
        np.array([0.0] * 200),  # all zero: degenerate, left to that rule
        np.linspace(-1.0, 1.0, 200),  # negative habits are not covered
        np.array([], dtype=float),
    ],
)
def test_zero_heavy_leaves_other_habits_alone(values):
    assert _script().zero_heavy_upper(values) == (None, None)


def _rows_for(cal, monkeypatch, v1_vals, v3_vals):
    """analyse() over one habit, with the old bounds (0, 5) of
    appeal_to_authority_density."""
    code = "appeal_to_authority_density"
    monkeypatch.setattr(cal, "CODES", [code])
    v1 = [{"raw": {code: float(x)}, "unmeasured": []} for x in v1_vals]
    v3 = [{"raw": {code: float(x)}, "unmeasured": []} for x in v3_vals]
    (row,) = cal.analyse(v1, v3)
    return row


def test_analyse_reports_and_applies_zero_heavy(monkeypatch):
    cal = _script()
    nonzero = [0.033 + 0.01 * i for i in range(31)]
    v3 = _zero_heavy_values(588, nonzero)
    v1 = np.linspace(0.0, 3.0, len(v3))  # v1 counted something else
    row = _rows_for(cal, monkeypatch, v1, v3)
    assert row["zero_rule"] == "zero_heavy"
    assert row["n_nonzero"] == 31 and row["min_nonzero"] == pytest.approx(0.033)
    assert row["p95"] == pytest.approx(np.percentile(nonzero, 95))
    assert row["decision"] == "fs3_bounds"
    assert row["new"][1] > max(nonzero) * 0.9
    text = cal.report([row], len(v3))
    assert "Zero-heavy habits" in text
    assert "appeal_to_authority_density: 31 of 619 papers non-zero" in text
    monkeypatch.setenv("_FS3_SOURCE_DIGEST", "x")
    entry = cal.table_json([row], len(v3), "2026-12-10")["bounds"][row["code"]]
    assert entry["p95_over"] == "nonzero" and entry["n_nonzero"] == 31


def test_analyse_keeps_norm_bounds_with_too_few_nonzero(monkeypatch):
    cal = _script()
    v3 = _zero_heavy_values(600, [0.05 + 0.01 * i for i in range(10)])
    v1 = np.linspace(0.0, 3.0, len(v3))
    row = _rows_for(cal, monkeypatch, v1, v3)
    assert row["decision"] == "too_few_nonzero"
    assert row["new"] == list(NORM_BOUNDS["appeal_to_authority_density"])
    assert "too few non-zero papers" in cal.report([row], len(v3))


def test_committed_table_has_no_zero_heavy_hi_below_the_nonzero_values():
    """No committed hi sits in the zeros: each zero-heavy entry was taken
    over its non-zero papers."""
    doc = json.loads(norm_v3.DATA_PATH.read_text())
    # 2026-12-10: 588 of 619 dev papers read 0, the smallest non-zero ~0.033;
    # hi was 0.0034 before the rule.
    entry = doc["bounds"]["appeal_to_authority_density"]
    assert entry["p95_over"] == "nonzero" and entry["hi"] > 0.033
    for code, entry in doc["bounds"].items():
        if entry.get("p95_over") == "nonzero":
            assert entry["n_nonzero"] >= _script().MIN_NONZERO, code
