"""Tests for validation/adversarial/plain_direction.py, the report-only look at
whether the AI-imitation direction scores plain human writing like AI."""

from __future__ import annotations

import json
import warnings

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


# ── Task 2: scoring jobs, past-paper plainness, the CLI ─────────────────────
def test_q2_runs_resolved_at_call_time_and_missing_writers_counted(monkeypatch):
    scores, docs, past = _q2_docs()
    monkeypatch.setattr(pd, "Q2_SHUFFLES", 7)
    del past["w00"]
    out = pd.q2(scores, docs, past, np.random.default_rng(0))
    assert out["runs"] == 7
    assert out["missing_past_index"] == 1
    assert sum(t["writers"] for t in out["thirds"]) == 11
    assert (
        pd.q2(scores, docs, {**past, "w00": 9.0}, np.random.default_rng(0), runs=5)[
            "missing_past_index"
        ]
        == 0
    )


@pytest.fixture(scope="module")
def corpus():
    sel = md.selection()
    return sel, md.load_imitations()


def test_study_pieces_cover_the_58():
    pieces = pd.study_pieces(set(md.load_imitations()))
    assert len(pieces) == 58
    labels = [label for label, _ in pieces.values()]
    assert {k: labels.count(k) for k in set(labels)} == {
        "honest": 19,
        "mccarthy": 15,
        "disguise": 24,
    }


def test_build_jobs_add_two_cells_per_writer_with_the_same_past_papers(corpus):
    from validation.adversarial.imitation_controls import cut_words

    sel, imitations = corpus
    pieces = pd.study_pieces(set(imitations))
    base = md.build_jobs(sel, imitations)
    jobs = pd.build_jobs(sel, imitations, pieces)
    assert len(base) == 174 and len(jobs) == 174 + 116
    assert [g for g, _ in jobs[: len(base)]] == [g for g, _ in base]
    by = {(g, c.profile.victim_id): c for g, c in jobs}
    for w, imitation in imitations.items():
        text = pieces[w][1]
        full, cut = by[("human", w)], by[("human_cut", w)]
        assert full.profile.baselines == list(sel[w]["past_texts"]) == cut.profile.baselines
        assert full.profile.genuine_holdout == [text]
        assert cut.profile.genuine_holdout == [cut_words(text, len(imitation.split()))]
        assert full.profile.impostor_docs == [] == cut.profile.impostor_docs
        assert (full.kind, full.n, full.attack) == ("rj_human", md.N_PAST, "none")
        assert cut.kind == "rj_human_cut"


def test_cut_is_whole_when_piece_is_shorter():
    assert pd.cut_is_whole(" ".join(["a"] * 300), " ".join(["b"] * 400)) is True
    assert pd.cut_is_whole(" ".join(["a"] * 400), " ".join(["b"] * 400)) is True
    assert pd.cut_is_whole(" ".join(["a"] * 401), " ".join(["b"] * 400)) is False
    docs = [_doc("human", "w"), _doc("human_cut", "w"), _doc("human_cut", "x")]
    pieces = {"w": ("honest", " ".join(["a"] * 300)), "x": ("honest", " ".join(["a"] * 500))}
    imits = {"w": " ".join(["b"] * 400), "x": " ".join(["b"] * 400)}
    pd.mark_cut_whole(docs, pieces, imits)
    assert "cut_is_whole" not in docs[0]
    assert docs[1]["cut_is_whole"] is True and docs[2]["cut_is_whole"] is False


def test_reproduce_check_lists_differences():
    a = [_doc("imitation", "w", {WORDLEN: 1.0}, score=0.5), _doc("slice", "w", index=1)]
    stored = json.loads(json.dumps(a))
    new = json.loads(json.dumps(a)) + [_doc("human", "w")]
    assert pd.reproduce_diffs(new, stored) == []
    new[1]["z"][3] += 1e-3
    new[0]["score"] = 0.5 + 1e-12
    assert pd.reproduce_diffs(new, stored) == [("differs", "slice", "w", 1)]
    new[0]["action"] = "escalate"
    assert pd.reproduce_diffs(new, stored) == [
        ("differs", "imitation", "w", 0),
        ("differs", "slice", "w", 1),
    ]


def test_reproduce_check_lists_missing_and_extra_docs():
    stored = [_doc("imitation", "w"), _doc("slice", "w", index=0), _doc("slice", "w", index=1)]
    new = json.loads(json.dumps(stored))
    del new[2]
    assert pd.reproduce_diffs(new, stored) == [("missing_from_rescore", "slice", "w", 1)]
    new.append(_doc("slice", "w", index=5))
    assert pd.reproduce_diffs(new, stored) == [
        ("missing_from_rescore", "slice", "w", 1),
        ("not_in_stored", "slice", "w", 5),
    ]


def test_standardised_index_signs_and_mean():
    raw = {
        "a": {WORDLEN: 1.0, FUNC: 0.0, NOMI: 1.0, BURST: 1.0},
        "b": {WORDLEN: 0.0, FUNC: 1.0, NOMI: 0.0, BURST: 0.0},
    }
    out = pd.standardised_index(raw)
    assert out["b"] == pytest.approx(1.0) and out["a"] == pytest.approx(-1.0)


def test_main_run_and_check_round_trip(tmp_path, monkeypatch):
    rng = np.random.default_rng(3)
    docs, cond, past = [], {}, {}
    for i, w in enumerate("ABCDEF"):
        docs += _writer_docs(w, rng)
        cond[w] = "honest"
        past[w] = float(i)
    monkeypatch.setattr(pd, "primary_columns", lambda: [ALL_FEATURE_CODES.index(c) for c in DIRS])
    monkeypatch.setattr(pd, "old_model_scores", lambda d: np.zeros(len(d)))
    monkeypatch.setattr(pd, "Q2_SHUFFLES", 20)
    monkeypatch.setattr(
        md, "measurable_mask", lambda corpus=md.CORPUS: np.isin(ALL_FEATURE_CODES, DIRS)
    )
    seen = {}

    def fake_collect(workers):
        seen["workers"] = workers
        return {
            "meta": {"git_sha": "x"},
            "selection": {w: {"n_words": 1} for w in cond},
            "condition_of": cond,
            "past_index": past,
            "docs": docs,
        }

    monkeypatch.setattr(pd, "collect", fake_collect)
    out = tmp_path / "r.json"
    assert pd.main(["run", "--out", str(out)]) == 0
    assert seen["workers"] == 8
    assert pd.main(["check", "--report", str(out)]) == 0
    stored = json.loads(out.read_text())
    assert set(stored) == {"meta", "selection", "condition_of", "past_index", "docs", "analysis"}
    stored["analysis"]["q0"]["n"] = 99
    out.write_text(json.dumps(stored))
    assert pd.main(["check", "--report", str(out)]) == 1


COMMITTED = (
    pd.Path(__file__).resolve().parents[2]
    / "validation/adversarial/reports/2026-12-02_plain_direction.json"
)


def test_committed_report_recomputes():
    stored = json.loads(COMMITTED.read_text())
    assert stored["meta"]["scoring_code_uncommitted"] == []
    again = pd.analyze(stored["docs"], stored["past_index"], stored["condition_of"])
    assert md.same_result(stored["analysis"], json.loads(json.dumps(again)))


def test_committed_report_reproduces_pr389_docs():
    """Every PR #389 doc in the committed report equals PR #389's stored
    report, and none is missing or extra."""
    stored = json.loads(COMMITTED.read_text())
    modern = json.loads(pd.STORED_MODERN.read_text())
    assert pd.reproduce_diffs(stored["docs"], modern["docs"]) == []


def _assert_healthy(sc, m, X, what):
    assert np.isfinite(m.coef_).all() and np.isfinite(m.intercept_).all(), what
    assert (np.asarray(m.n_iter_) < m.max_iter).all(), what
    p = m.predict_proba(sc.transform(X))[:, 1]
    assert np.isfinite(p).all() and ((p >= 0) & (p <= 1)).all(), what


def test_fits_are_finite_on_the_committed_report():
    """Every fit behind a quoted number is a real optimum, not a numeric
    accident. The fits raise thousands of "divide by zero / overflow /
    invalid value encountered in matmul" RuntimeWarnings on macOS: numpy's
    matmul on Apple Accelerate sets those flags even for ones(170, 74) @
    ones(74), with an exact result. This holds the fits themselves: finite
    weights, converged (no ConvergenceWarning, n_iter_ below max_iter), and
    finite probabilities in [0, 1] on the held-out docs and the training
    rows. M2's fits are held too because the note quotes them."""
    from sklearn.exceptions import ConvergenceWarning

    stored = json.loads(COMMITTED.read_text())
    docs = [d for d in stored["docs"] if pd.has_z(d)]
    train = [i for i, d in enumerate(docs) if d["group"] in pd.PAIR_GROUPS]
    all_cols = list(np.where(md.measurable_mask())[0])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for name, cols in (("M1", pd.primary_columns()), ("M2", all_cols)):
            writers = []
            for w, sc, m, mine in pd.held_out_fits(docs, cols):
                writers.append(w)
                others = [i for i in train if docs[i]["victim"] != w]
                _assert_healthy(sc, m, pd._matrix(docs, mine)[:, cols], (name, w))
                _assert_healthy(sc, m, pd._matrix(docs, others)[:, cols], (name, w, "train"))
            assert len(writers) == len(set(stored["condition_of"])) == 58, name
        sc, m, cols = pd.old_model_fit()
        _assert_healthy(sc, m, pd._matrix(docs, range(len(docs)))[:, cols], "M3")
        old = md.old_data()
        _assert_healthy(sc, m, old.X[:, cols], ("M3", "train"))
    assert not [c for c in caught if issubclass(c.category, ConvergenceWarning)]
