"""Tests for validation/adversarial/direction.py, the report-only look at which
way AI imitations and the authors' own same-length excerpts move from the
authors' past papers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from validation.adversarial import direction as dr
from validation.adversarial import tier_overlap as to

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / dr.SOURCE
REPORT = ROOT / "validation/adversarial/reports/2026-12-01_direction.json"

HAPAX = "hapax_legomena_rate"  # tier 1, measurable
COMMA = "comma_rate"  # tier 4, measurable
WORDLEN = "avg_word_length"  # tier 1, measurable


def _doc(group, victim, n=3, z=None, index=0):
    zz = np.zeros(FEATURE_DIM)
    active = np.zeros(FEATURE_DIM, dtype=bool)
    for code, value in (z or {}).items():
        i = ALL_FEATURE_CODES.index(code)
        zz[i] = value
        active[i] = True
    return {
        "group": group,
        "victim": victim,
        "n": n,
        "index": index,
        "z": zz.tolist(),
        "active": active.tolist(),
    }


def _data(docs, cross=()):
    return dr.Data(docs, to.measurable_mask(), set(cross))


def test_sign_p_is_the_exact_two_sided_sign_test():
    assert dr.sign_p(0, 13) == pytest.approx(2 / 2**13)
    assert dr.sign_p(13, 13) == dr.sign_p(0, 13)
    assert dr.sign_p(1, 8) == pytest.approx(2 * 9 / 256)
    assert dr.sign_p(6, 13) == 1.0


def test_holm_steps_down_and_stays_monotone():
    assert dr.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert dr.holm([0.5, 0.6]) == pytest.approx([1.0, 1.0])


def test_empirical_p_counts_ties_and_smooths():
    assert dr.empirical_p(5, [1, 5, 7]) == pytest.approx(3 / 4)
    assert dr.empirical_p(9, [1, 5, 7]) == pytest.approx(1 / 4)


def test_shuffle_roles_keeps_one_label_per_text_at_every_n():
    docs = []
    for v in ("a", "b"):
        for n in (3, 5, 10):
            docs.append(_doc("imitation", v, n=n))
            docs += [_doc("slice", v, n=n, index=i) for i in (0, 1)]
    data = _data(docs)
    rng = np.random.default_rng(0)
    seen = set()
    for _ in range(40):
        y = dr.shuffle_roles(data, rng)
        for v in ("a", "b"):
            for n in (3, 5, 10):
                assert y[data.cell == f"{v}|{n}"].sum() == 1  # one imitation per cell
        for role in set(data.role.tolist()):
            assert len(set(y[data.role == role].tolist())) == 1  # same label at every N
        seen.add(tuple(y[data.author == "a"][:3]))
    assert len(seen) == 3  # every role of author a was the imitation once


def test_direction_rows_drop_ties_and_thin_columns():
    docs = []
    for k in range(8):
        v = f"v{k}"
        docs.append(_doc("imitation", v, z={HAPAX: -1.0, COMMA: 0.5, WORDLEN: 1.0}))
        excerpt = {HAPAX: 1.0, COMMA: 0.5}
        if k:  # v0's excerpts never have WORDLEN active
            excerpt[WORDLEN] = 0.0
        docs.append(_doc("slice", v, z=excerpt))
        docs.append(_doc("slice", v, n=5, z={HAPAX: 2.0, COMMA: 0.5}))
    docs.append(_doc("full", "v0", z={HAPAX: 0.2}))
    (row,) = dr.direction_rows(_data(docs, cross={"v0", "v1"}))
    # COMMA is tied in every author; WORDLEN only reaches 7 authors
    assert row["code"] == HAPAX and row["tier"] == 1
    assert (row["n_authors"], row["imitation_lower"]) == (8, 8)
    assert row["p"] == pytest.approx(2 / 256, abs=1e-6)
    assert row["median_diff"] == pytest.approx(-2.5)
    assert row["mean_z"] == {"imitation": -1.0, "slice": 1.5, "full": 0.2}
    assert row["cross_work"]["n_authors"] == 2
    assert row["plain"]["imitation_lower"] == 6


def test_consistent_null_counts_the_same_way_as_the_rows():
    rng = np.random.default_rng(1)
    docs = []
    for k in range(8):
        for n in (3, 5):
            docs.append(_doc("imitation", f"v{k}", n=n, z={HAPAX: -1.0 + rng.normal(0, 0.1)}))
            for i in (0, 1):
                z = {HAPAX: 1.0 + rng.normal(0, 0.1)}
                docs.append(_doc("slice", f"v{k}", n=n, z=z, index=i))
    data = _data(docs)
    out = dr.consistent_null(data, 30, np.random.default_rng(2))
    assert (out["observed"], out["columns_tried"]) == (1, 1)
    assert out["n_null"] == 30 and 0 < out["p"] <= 1
    assert out["null_max"] <= 1


def test_signals_join_columns_that_move_together():
    rng = np.random.default_rng(3)
    docs = []
    for _ in range(20):
        a = rng.uniform(-1, 1)  # inside the +-4 cap, so the relation stays exact
        docs.append(_doc("slice", "v", z={HAPAX: a, WORDLEN: 2 * a + 0.01, COMMA: rng.normal()}))
    groups = dr.signals(_data(docs), [HAPAX, WORDLEN, COMMA])
    assert groups == [sorted([HAPAX, WORDLEN]), [COMMA]]
    assert dr.correlation(_data(docs), HAPAX, WORDLEN) == pytest.approx(1.0, abs=1e-3)


def test_within_group_r_removes_the_label_shift():
    rng = np.random.default_rng(6)
    docs = []
    for k in range(20):
        shift = 2.0 if k % 2 else -2.0  # both columns move with the label only
        group = "imitation" if k % 2 else "slice"
        z = {HAPAX: shift + rng.normal(0, 0.3), WORDLEN: shift + rng.normal(0, 0.3)}
        docs.append(_doc(group, "v", z=z, index=k))
    data = _data(docs)
    assert dr.correlation(data, HAPAX, WORDLEN, within=False) > 0.9
    assert abs(dr.correlation(data, HAPAX, WORDLEN)) < 0.7
    assert dr.signals(data, [HAPAX, WORDLEN]) == [[WORDLEN], [HAPAX]]


def test_correlation_refuses_a_column_this_corpus_cannot_measure():
    from validation.measurability import MeasurabilityError

    data = _data([_doc("slice", "v")])
    with pytest.raises(MeasurabilityError):
        dr.correlation(data, "catastrophe_index", HAPAX)


def _separable(n_authors=8):
    rng = np.random.default_rng(4)
    docs = []
    for k in range(n_authors):
        v = f"v{k}"
        docs.append(_doc("imitation", v, z={HAPAX: -2 + rng.normal(0, 0.2), COMMA: rng.normal()}))
        for i in range(2):
            z = {HAPAX: 2 + rng.normal(0, 0.2), COMMA: rng.normal()}
            docs.append(_doc("slice", v, z=z, index=i))
        docs.append(_doc("full", v, z={HAPAX: 1.5, COMMA: 0.0}))
    return docs


def test_loao_learns_a_shared_direction_and_scores_full_documents():
    data = _data(_separable(), cross={"v0", "v1", "v2"})
    cols = np.array([ALL_FEATURE_CODES.index(HAPAX), ALL_FEATURE_CODES.index(COMMA)])
    out = dr.classify(data, cols, 3, np.random.default_rng(5))
    assert out["auroc"] == out["auroc_cross_work"] == out["auroc_plain"] == 1.0
    assert out["auroc_vs_full_length"] == 1.0
    assert out["authors_above_every_excerpt"] == out["authors"] == 8
    assert out["per_imitation"] == {
        "imitations": 8,
        "above_own_cell_excerpts": 8,
        "above_every_author_excerpt": 8,
        "authors_with_every_imitation_above": 8,
    }
    assert out["n_shuffle"] == 3 and 0 < out["p"] <= 1
    assert "null_95th" not in dr.classify(data, cols, 0, None)


def test_analyse_reports_tiers_n3_and_ablations():
    mask = np.isin(ALL_FEATURE_CODES, [HAPAX, COMMA, WORDLEN, "dash_rate"])
    out = dr.analyse(_separable(), mask, {"v0"}, 3, 2, 2)
    assert set(out["tiers"]) == set(out["n3_only"]["tiers"]) == {"1", "4"}
    for tier in out["tiers"].values():
        assert tier["p_holm"] >= tier["p"]
    codes = out["consistent"]["codes"]
    assert HAPAX in codes
    assert out["ablations"]["without_consistent"]["dropped"] == sorted(codes)
    assert out["ablations"]["without_excerpt_side"]["columns"] == 3  # dash_rate dropped


def test_analyse_refuses_a_mask_with_unmeasurable_columns():
    from validation.measurability import MeasurabilityError

    mask = np.isin(ALL_FEATURE_CODES, [HAPAX, "catastrophe_index"])
    with pytest.raises(MeasurabilityError):
        dr.analyse(_separable(), mask, set(), 1, 1, 1)


def test_tier_columns_keep_tiers_with_two_or_more_measurable_columns():
    tiers = dr.tier_columns(to.measurable_mask())
    assert 1 in tiers and 9 not in tiers
    assert all(len(cols) >= 2 for cols in tiers.values())


def test_main_runs_and_checks_its_own_output(tmp_path, monkeypatch):
    monkeypatch.setattr(dr, "N_COUNT_NULL", 5)
    monkeypatch.setattr(dr, "N_SHUFFLE_ALL", 2)
    monkeypatch.setattr(dr, "N_SHUFFLE_TIER", 1)
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"docs": _separable()}))
    mask = np.isin(ALL_FEATURE_CODES, [HAPAX, COMMA, WORDLEN])
    monkeypatch.setattr(to, "measurable_mask", lambda: mask)
    monkeypatch.setattr(to, "cross_work_victims", lambda: {"v0"})
    out = tmp_path / "out.json"
    assert dr.main(["run", "--source", str(source), "--out", str(out)]) == 0
    assert dr.main(["check", "--report", str(out)]) == 0
    stored = json.loads(out.read_text())
    stored["classifier"]["auroc"] = 0.1
    out.write_text(json.dumps(stored))
    assert dr.main(["check", "--report", str(out)]) == 1
    source.write_text(json.dumps({"docs": _separable(9)}))
    assert dr.main(["check", "--report", str(out)]) == 1


def test_committed_report_recomputes_from_the_tier_overlap_report():
    report = json.loads(REPORT.read_text())
    meta = report["meta"]
    assert meta["source"] == str(dr.SOURCE)
    assert meta["source_sha256"] == hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    docs = json.loads(SOURCE.read_text())["docs"]
    data = dr.Data(docs, to.measurable_mask(), to.cross_work_victims())
    assert dr.direction_rows(data) == report["direction"]
    codes = [r["code"] for r in report["direction"] if r["p"] < dr.ALPHA]
    assert report["consistent"]["codes"] == codes
    assert dr.signals(data, codes) == report["consistent"]["signals"]
    # the held-out fit itself (no shuffles) reproduces
    observed = dr.classify(data, np.where(data.mask)[0], 0, None)
    stored = report["classifier"]
    assert observed["auroc"] == pytest.approx(stored["auroc"], abs=5e-3)
    assert observed["authors_above_every_excerpt"] == stored["authors_above_every_excerpt"]
    assert observed["per_imitation"] == stored["per_imitation"]
    for name, row in dr.ablations(data, codes).items():
        assert row["auroc"] == pytest.approx(report["ablations"][name]["auroc"], abs=5e-3)
