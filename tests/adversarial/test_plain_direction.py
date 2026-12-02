"""Tests for validation/adversarial/plain_direction.py, the report-only look at
whether the AI-imitation direction scores plain human writing like AI."""

from __future__ import annotations

import json

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM, FEATURE_TIER
from validation.adversarial import modern_direction as md
from validation.adversarial import plain_direction as pd

WORDLEN = "avg_word_length"
FUNC = "function_word_ratio"
NOMI = "nominalization_density"
BURST = "burstiness"
DIRS = (
    "hapax_legomena_rate",
    "type_token_ratio",
    "sentence_length_variance",
    "passive_voice_ratio",
)


def _doc(group, victim, z=None, index=0, score=0.0, action="no_action"):
    zz = np.zeros(FEATURE_DIM)
    active = np.zeros(FEATURE_DIM, dtype=bool)
    for code, value in (z or {}).items():
        i = ALL_FEATURE_CODES.index(code)
        zz[i] = value
        active[i] = True
    return {
        "group": group,
        "victim": victim,
        "index": index,
        "n": 3,
        "words": 400,
        "score": score,
        "action": action,
        "z": zz.tolist(),
        "active": active.tolist(),
    }


def _plain_z(v):
    return {WORDLEN: -v, FUNC: v, NOMI: -v, BURST: -v}


def _writer_docs(w, rng, shift=1.0, human=0.0):
    """Imitation shifted on the DIRS columns, slices and a human piece not."""
    docs = []
    for g, off in (("imitation", shift), ("imitation", shift), ("slice", 0.0), ("slice", 0.0)):
        docs.append(_doc(g, w, {c: off + rng.normal(0, 0.3) for c in DIRS}))
    docs.append(_doc("human", w, {c: human + rng.normal(0, 0.3) for c in DIRS}))
    return docs


def test_primary_columns_drop_tier16_and_cut_artifacts():
    cols = pd.primary_columns()
    codes = [ALL_FEATURE_CODES[i] for i in cols]
    registered = set(md.REGISTERED_MEASURABLE[md.CORPUS])
    assert not any(FEATURE_TIER[c] == 16 for c in codes)
    assert not set(codes) & set(pd.CUT_ARTIFACTS)
    assert set(codes) <= registered
    n16 = sum(FEATURE_TIER[c] == 16 for c in registered)
    assert n16 == 8
    assert len(cols) == len(registered) - 8 - 7


def test_plainness_signs_and_inactive():
    z = {WORDLEN: -1, FUNC: 1, NOMI: -1, BURST: -1}
    d = _doc("human", "w", z)
    assert pd.plainness(d["z"], d["active"]) == pytest.approx(1.0)
    d = _doc("human", "w", {WORDLEN: -2})
    assert pd.plainness(d["z"], d["active"]) == pytest.approx(2.0)
    d = _doc("human", "w", {})
    assert np.isnan(pd.plainness(d["z"], d["active"]))


def test_held_out_scores_never_see_the_writer():
    rng = np.random.default_rng(1)
    docs = []
    for w in "ABCDEF":
        docs += _writer_docs(w, rng)
    cols = [ALL_FEATURE_CODES.index(c) for c in DIRS]
    base = pd.held_out_scores(docs, cols)
    flipped = []
    for d in docs:
        d = dict(d)
        if d["victim"] == "A" and d["group"] in pd.PAIR_GROUPS:
            d["group"] = "slice" if d["group"] == "imitation" else "imitation"
        flipped.append(d)
    after = pd.held_out_scores(flipped, cols)
    mine = [i for i, d in enumerate(docs) if d["victim"] == "A"]
    other = [i for i, d in enumerate(docs) if d["victim"] != "A"]
    assert np.allclose(base[mine], after[mine])
    assert not np.allclose(base[other], after[other])
    imit = [s for s, d in zip(base, docs, strict=True) if d["group"] == "imitation"]
    sl = [s for s, d in zip(base, docs, strict=True) if d["group"] == "slice"]
    assert np.mean(imit) > np.mean(sl)


def _scored(rows):
    """rows: (group, writer, score) -> docs and scores."""
    docs = [_doc(g, w) for g, w, _ in rows]
    return np.array([s for *_, s in rows]), docs


def test_paired_counts_and_ties():
    cond = {"a": "honest", "b": "honest", "c": "honest"}
    scores, docs = _scored(
        [
            ("imitation", "a", 0.9),
            ("human", "a", 0.2),
            ("imitation", "b", 0.8),
            ("human", "b", 0.1),
            ("imitation", "c", 0.5),
            ("human", "c", 0.5),
        ]
    )
    out = pd.paired(scores, docs, cond)["honest"]
    assert (out["k"], out["n"], out["ties"]) == (2, 2, 1)
    assert out["p"] == pytest.approx(md.sign_p(2, 2))
    assert pd.paired(scores, docs, cond)["mccarthy"]["n"] == 0


def _p(k, n, label="honest"):
    return {label: {"k": k, "n": n, "ties": 0, "p": md.sign_p(k, n)}}


def test_q1_readings():
    assert pd.q1_readings(_p(15, 15))["honest"]["reading"] == "tells AI from this writing"
    assert (
        pd.q1_readings(_p(0, 15))["honest"]["reading"]
        == "reads this writing as more AI-like than the AI"
    )
    assert pd.q1_readings(_p(8, 15))["honest"]["reading"] == "cannot tell them apart"
    assert pd.q1_readings(_p(10, 15))["honest"]["reading"] == "uninformative"
    out = pd.q1_readings(_p(8, 15))["honest"]
    assert out["share"] == pytest.approx(8 / 15)
    assert out["ci"][1] < 0.80


def test_q0_uninformative_when_not_plainer():
    cond = {f"w{i}": "mccarthy" for i in range(8)}
    docs = [_doc("human", w, _plain_z(-1.0)) for w in cond]
    q0 = pd.q0_check(docs, cond)
    assert q0["plainer"] is False and q0["n"] == 8
    out = pd.q1_readings(_p(15, 15, "mccarthy"), q0)
    assert out["mccarthy"]["reading"] == "uninformative: the pieces were not plainer"
    plain = pd.q0_check([_doc("human", w, _plain_z(1.0)) for w in cond], cond)
    assert plain["plainer"] is True
    assert pd.q1_readings(_p(15, 15, "mccarthy"), plain)["mccarthy"]["reading"].startswith("tells")


def test_catch_rates_threshold():
    rows = [("imitation", f"w{i}", (i + 1) / 10) for i in range(10)]
    rows += [("human", "h1", 0.95), ("human", "h2", 0.05), ("slice", "w0", 0.0)]
    scores, docs = _scored(rows)
    cond = {"h1": "honest", "h2": "honest"}
    out = pd.catch_rates(scores, docs, cond)
    assert out["threshold"] == pytest.approx(np.percentile([(i + 1) / 10 for i in range(10)], 20))
    g = out["groups"]
    assert g["human:honest"]["k"] == 1 and g["human:honest"]["n"] == 2
    assert g["imitation"]["k"] == 8 and g["slice"]["k"] == 0
    assert g["imitation"]["ci"][0] < 0.8 < g["imitation"]["ci"][1]


def _q2_docs():
    docs, scores, past = [], [], {}
    for t in range(3):
        for j in range(4):
            w = f"w{t}{j}"
            past[w] = 10.0 - 3 * t - 0.1 * j  # third 0 is plainest
            for g in ("imitation", "imitation", "slice", "slice"):
                docs.append(_doc(g, w, _plain_z(1.0 if g == "imitation" else 0.0)))
                good = (g == "imitation") == (t != 2)  # least plain third reversed
                scores.append((0.8 if good else 0.2) + 0.01 * len(scores) % 0.05)
    return np.array(scores), docs, past


def test_q2_thirds_and_readings():
    scores, docs, past = _q2_docs()
    out = pd.q2(scores, docs, past, np.random.default_rng(0), runs=300)
    first, mid, last = out["thirds"]
    assert [x["writers"] for x in out["thirds"]] == [4, 4, 4]
    assert first["auroc"] == pytest.approx(1.0)
    assert out["plainest_reading"] == "still separated"
    assert last["auroc"] == pytest.approx(0.0)
    assert last["reading"] == "not separated"
    assert first["imitation_s4_mean"] == pytest.approx(1.0)


def test_q2_third_sizes_for_58():
    past = {f"w{i:02d}": float(i % 5) for i in range(58)}
    t = pd._thirds(past, set(past))
    assert [len(x) for x in t] == [19, 20, 19]
    assert past[t[0][0]] == 4.0 and t[0][0] < t[0][1]


def test_docs_without_z_are_excluded_and_counted(monkeypatch):
    rng = np.random.default_rng(2)
    docs, cond = [], {}
    for w in "ABCDEF":
        docs += _writer_docs(w, rng)
        cond[w] = "honest"
    bad = _doc("human", "A")
    bad["z"] = bad["active"] = None
    docs.append(bad)
    monkeypatch.setattr(pd, "primary_columns", lambda: [ALL_FEATURE_CODES.index(c) for c in DIRS])
    monkeypatch.setattr(pd, "old_model_scores", lambda d: np.zeros(len(d)))
    monkeypatch.setattr(pd, "Q2_SHUFFLES", 20)
    monkeypatch.setattr(
        md, "measurable_mask", lambda corpus=md.CORPUS: np.isin(ALL_FEATURE_CODES, DIRS)
    )
    past = {w: float(i) for i, w in enumerate("ABCDEF")}
    out = pd.analyze(docs, past, cond)
    assert out["excluded"] == {"human:honest": 1}
    assert out["q1"]["honest"]["n"] == 6
    assert set(out) >= {
        "columns",
        "q0",
        "q1",
        "q1_descriptive",
        "catch_rates",
        "q2",
        "live_actions",
        "excluded",
    }
    json.dumps(out)
