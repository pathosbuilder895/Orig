"""Tests for validation/adversarial/tier_overlap.py, the report-only look at
which measurements carry G-A2's distance for AI imitations, length-matched
genuine slices and full-length genuine documents."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from validation.adversarial import tier_overlap as to

REPORT = Path(__file__).resolve().parents[2] / (
    "validation/adversarial/reports/2026-11-30_tier_overlap.json"
)

HAPAX = "hapax_legomena_rate"  # tier 1, measurable
COMMA = "comma_rate"  # tier 4, measurable
BLOCKQ = "block_quote_rate"  # tier 16, corpus-limited on public_authors
CATAS = "catastrophe_index"  # structurally blank


def _doc(group, victim="a", n=3, terms=None, z=None, action="monitor", score=0.5, words=600):
    t = np.zeros(FEATURE_DIM)
    zz = np.zeros(FEATURE_DIM)
    active = np.zeros(FEATURE_DIM, dtype=bool)
    for code, value in (terms or {}).items():
        i = ALL_FEATURE_CODES.index(code)
        t[i] = value
        active[i] = True
    for code, value in (z or {}).items():
        i = ALL_FEATURE_CODES.index(code)
        zz[i] = value
        active[i] = True
    return {
        "group": group,
        "victim": victim,
        "n": n,
        "index": 0,
        "words": words,
        "score": score,
        "action": action,
        "terms": t.tolist(),
        "z": zz.tolist(),
        "active": active.tolist(),
        "n_active": int(active.sum()),
    }


def test_match_calls_pairs_in_order_and_skips_unreported_calls():
    calls = [{"dev": 0.9}, {"dev": 0.5}, {"dev": 0.7}]
    assert to.match_calls([0.5, 0.7], calls) == [calls[1], calls[2]]
    # the pairing is exact: a near miss is not a match
    assert to.match_calls([0.50004], calls) == [None]
    # a score with no call does not consume the calls after it
    assert to.match_calls([0.1, 0.7], calls) == [None, calls[2]]
    assert to.match_calls([None, 0.9], calls) == [None, calls[0]]


def test_measurable_mask_leaves_out_tier16_and_catastrophe_index():
    mask = to.measurable_mask()
    assert mask[ALL_FEATURE_CODES.index(HAPAX)]
    assert not mask[ALL_FEATURE_CODES.index(BLOCKQ)]
    assert not mask[ALL_FEATURE_CODES.index(CATAS)]


def test_tier_table_reads_measurable_columns_and_reports_the_rest_apart():
    doc = _doc(
        "imitation",
        terms={HAPAX: 0.3, COMMA: 0.1, BLOCKQ: 0.4, CATAS: 0.2},
        z={HAPAX: 5.0, COMMA: -1.0, BLOCKQ: 2.0, CATAS: 1.0},
    )
    out = to.tier_table([doc], to.measurable_mask())["imitation"]
    assert set(out["tiers"]) == {"1", "4"}
    assert out["tiers"]["1"]["share"] == pytest.approx(0.3)
    assert out["tiers"]["1"]["mean_abs_z"] == pytest.approx(4.0)  # capped
    assert out["tiers"]["4"]["mean_abs_z"] == pytest.approx(1.0)
    assert out["not_measurable_share"] == pytest.approx(0.6)


def test_feature_table_averages_only_where_the_column_is_active():
    docs = [
        _doc("slice", terms={HAPAX: 1.0}, z={HAPAX: 3.0}),
        _doc("slice", terms={COMMA: 1.0}, z={COMMA: -1.0}),
    ]
    out = to.feature_table(docs, to.measurable_mask())["slice"]
    assert out[HAPAX] == {"share": 0.5, "mean_z": 3.0, "beyond_2sd": 1.0}
    assert out[COMMA]["mean_z"] == -1.0
    assert BLOCKQ not in out


def test_same_side_compares_each_imitation_with_its_own_slices():
    docs = [
        _doc("imitation", victim="a", z={HAPAX: 1.0}),
        _doc("slice", victim="a", z={HAPAX: 2.0}),
        _doc("slice", victim="a", z={HAPAX: -0.5}),
        _doc("imitation", victim="b", z={HAPAX: -1.0}),
        _doc("slice", victim="b", z={HAPAX: 1.0}),
        _doc("full", victim="c", z={HAPAX: 1.0}),
    ]
    assert to.same_side(docs, HAPAX) == (1, 2)


def test_rates_counts_actions_at_or_above_each_bar():
    docs = [
        _doc("full", action="no_action", terms={HAPAX: 4.0}),
        _doc("full", action="monitor"),
        _doc("full", action="schedule_conversation"),
        _doc("full", action="escalate"),
    ]
    r = to.rates(docs)["full"]
    assert r["monitor_plus"] == 0.75
    assert r["conversation_plus"] == 0.5
    assert r["n"] == 4


def test_auroc_counts_ties_as_half():
    assert to._auroc([2.0, 3.0], [1.0]) == 1.0
    assert to._auroc([1.0], [1.0]) == 0.5
    assert to._auroc([0.0, 2.0], [1.0]) == 0.5
    assert to._auroc([], [1.0]) is None


@pytest.fixture
def two_sets(monkeypatch):
    """Victim "a" stands for the cross-work set, "b" for the plain one."""
    monkeypatch.setattr(to, "cross_work_victims", lambda: {"a"})


def test_separation_reads_excerpt_above_imitation_per_victim_set(two_sets):
    docs = []
    for v in ("a", "b"):
        docs += [_doc("imitation", victim=v, z={HAPAX: -1.0 - k}) for k in range(10)]
        docs += [_doc("slice", victim=v, z={HAPAX: 1.0 + k}) for k in range(20)]
    (row,) = to.separation(docs, to.measurable_mask())
    assert row["code"] == HAPAX
    assert row["all"] == row["cross_work"] == row["plain"] == 1.0
    assert (row["n_imitation"], row["n_slice"]) == (20, 40)
    # a column active on fewer than min_n imitations is left out
    assert to.separation(docs[:5] + docs[10:30], to.measurable_mask()) == []


def test_set_counts_reports_per_set_documents_and_victims(two_sets):
    docs = [
        _doc("imitation", victim="a", z={HAPAX: 1.0}),
        _doc("imitation", victim="b", z={HAPAX: 1.0}),
        _doc("imitation", victim="b", n=5, z={HAPAX: 1.0}),
        _doc("slice", victim="b", z={HAPAX: 1.0}),
        _doc("imitation", victim="c", z={COMMA: 1.0}),  # HAPAX inactive here
    ]
    assert to.set_counts(docs, HAPAX) == {
        "cross_work": {"imitations": 1, "imitation_victims": 1, "excerpts": 0},
        "plain": {"imitations": 2, "imitation_victims": 1, "excerpts": 1},
    }


def test_separation_counts():
    rows = [
        {"all": 0.9, "cross_work": 0.85, "plain": 0.95},
        {"all": 0.1, "cross_work": 0.15, "plain": 0.5},
        {"all": 0.6, "cross_work": 0.9, "plain": 0.9},
    ]
    assert to._separation_counts(rows) == {
        "columns_tried": 3,
        "pooled_far": 2,
        "both_sets_far": 2,
    }


def test_standouts_need_the_pattern_in_both_victim_sets(two_sets):
    def group(v, imit, sl, full):
        return [
            _doc("imitation", victim=v, z={HAPAX: imit, COMMA: imit}),
            _doc("slice", victim=v, z={HAPAX: sl, COMMA: sl if v == "a" else -sl}),
            _doc("full", victim=v, z={HAPAX: full, COMMA: full}),
        ]

    docs = group("a", 2.0, 1.5, 0.1) + group("b", 1.2, 1.1, -0.2)
    # COMMA's excerpts turn the other way in set "b", so only HAPAX stands out
    assert to.standouts(docs, to.measurable_mask()) == [HAPAX]
    # a full-length mean at or beyond z_full rules a column out
    docs = group("a", 2.0, 1.5, 0.6) + group("b", 1.2, 1.1, -0.2)
    assert to.standouts(docs, to.measurable_mask()) == []


def test_excess_share_splits_the_extra_distance_over_full_length():
    docs = [
        _doc("imitation", terms={HAPAX: 2.0, COMMA: 1.0}),
        _doc("slice", terms={HAPAX: 1.0, COMMA: 2.0}),
        _doc("full", terms={HAPAX: 0.5, COMMA: 0.5}),
    ]
    out = to.excess_share(docs, [HAPAX])
    assert out["imitation"]["share"] == pytest.approx(2 / 3)
    assert out["imitation"]["extra_rms_z2"] == pytest.approx(2.0)
    assert out["imitation"]["share_of_extra"] == pytest.approx(0.75)
    assert out["slice"]["share_of_extra"] == pytest.approx(0.25)


def test_cross_work_victims_are_the_six_manifest_authors():
    assert to.cross_work_victims() == {
        "chesterton",
        "christie",
        "dickens",
        "emerson",
        "mill",
        "thoreau",
    }


def test_write_report_round_trips_with_one_document_per_line(tmp_path):
    report = {"meta": {"git_sha": "x"}, "summary": {"a": 1}, "docs": [{"k": 1}, {"k": 2}]}
    path = tmp_path / "r.json"
    to.write_report(report, path)
    assert json.loads(path.read_text()) == report
    lines = path.read_text().splitlines()
    assert '  {"k": 1},' in lines and '  {"k": 2}' in lines


def test_build_jobs_pairs_every_imitation_with_a_slice_and_a_full_cell():
    jobs = to.build_jobs()
    keys = {g: {(c.profile.victim_id, c.n) for gg, c in jobs if gg == g} for g in to.GROUPS}
    assert len(keys["imitation"]) == 25
    assert keys["slice"] == keys["imitation"] == keys["full"]
    for group, cell in jobs:
        if group == "full":
            assert cell.profile.impostor_docs == []
            assert len(cell.profile.genuine_holdout) == 2


def test_committed_report_recomputes_its_summary():
    report = json.loads(REPORT.read_text())
    assert report["meta"]["unmatched"] == 0
    assert report["meta"]["scoring_code_uncommitted"] == []
    assert report["meta"]["vector_cache"] is None  # scored cold, at git_sha
    assert to.summarize(report["docs"]) == report["summary"]
