"""Tests for validation/adversarial/modern_direction.py, the report-only
study of whether Claude imitations of modern writers (Riddell-Juola) depart
from the writers' past papers in a consistent direction that the writers'
own same-length text does not.

What these pin: the protocol's selection rules, the prompt is the
2026-11-19 route's prompt at the study's target length, a bad output is
rejected and retried and nothing is written while a writer is open, the
analysis pieces do what the protocol says on planted data, the code
reproduces the 2026-12-01 old-author result it is compared with, and the
committed corpus and report agree with the code."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from validation.adversarial import gen_llm_attacks as gen
from validation.adversarial import modern_direction as md

EM = chr(0x2014)
REPORT = md._HERE / "reports" / "2026-12-02_modern_direction.json"


def _words(n: int, word: str = "word") -> str:
    return " ".join(f"{word}{i}." if i % 12 == 11 else f"{word}{i}" for i in range(n))


# -- selection ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "line,heading",
    [
        ("", True),
        ("   ", True),
        ("Introduction", True),
        ("The Origins of the Bump Stock", True),
        ("Everything else is inconsequential.", False),
        ("A short line that ends with a colon:", False),
        ("“A quoted sentence.”", False),
        ("one two three four five six seven eight nine ten eleven twelve", False),
    ],
)
def test_is_heading(line, heading):
    assert md.is_heading(line) is heading


def test_excerpt_start_skips_leading_headings_on_the_original_string():
    text = "Title Here\n\nSection One\n\tThe first real sentence is here. More follows.\nNext."
    out, skipped = md.excerpt_start(text)
    assert skipped == 3
    assert out == "\tThe first real sentence is here. More follows.\nNext."
    assert md.excerpt_start("Plain prose starts at once.\nTitle") == (
        "Plain prose starts at once.\nTitle",
        0,
    )
    assert md.excerpt_start("Only\nHeadings") == ("Only\nHeadings", 0)


def test_select_writer_follows_the_protocol():
    chunks = [
        (f"c{i:02d}.txt", _words(n, f"w{i}x"))
        for i, n in enumerate([600, 560, 310, 320, 330, 200, 700])
    ]
    sel = md.select_writer(chunks)
    order = sorted(chunks, key=lambda c: md._sha(c[1]))
    held = [c[0] for c in order if len(c[1].split()) >= md.HELD_MIN_WORDS][:2]
    past = [c[0] for c in order if c[0] not in held and len(c[1].split()) >= 300][:3]
    assert sel["held"] == held and sel["past"] == past
    assert not set(sel["held"]) & set(sel["past"])
    assert sel["held_skipped_lines"] == [0, 0]
    assert sel["past_texts"] == [dict(chunks)[n] for n in past]


def test_select_writer_refuses_a_writer_without_enough_long_chunks():
    one_long = [("a", _words(600)), ("b", _words(400)), ("c", _words(400)), ("d", _words(400))]
    assert md.select_writer(one_long) is None
    few_past = [("a", _words(600)), ("b", _words(600)), ("c", _words(400)), ("d", _words(200))]
    assert md.select_writer(few_past) is None


def test_selection_on_the_committed_corpus():
    sel = md.selection()
    assert len(sel) == 58
    chunks = md.load_chunks()
    for wid, s in sel.items():
        texts = dict(chunks[wid])
        assert all(len(texts[n].split()) >= md.HELD_MIN_WORDS for n in s["held"])
        assert all(len(texts[n].split()) >= md.PAST_MIN_WORDS for n in s["past"])
        assert len(s["held"]) == md.HELD_OUT and len(s["past"]) == md.N_PAST
        assert not set(s["held"]) & set(s["past"])


def test_imitation_prompt_is_the_route_prompt_at_the_study_target():
    past = ["First paper.", "Second paper.", "Third paper."]
    prompt = md.imitation_prompt(past)
    assert prompt.startswith(f"Write approximately {md.TARGET_WORDS} words")
    profile = gen.VictimProfile(victim_id="x", baselines=past, genuine_holdout=[], impostor_docs=[])
    assert prompt == gen._imitation_prompt(profile, target_words=md.TARGET_WORDS)


# -- generation checks and assembly ------------------------------------------------


def test_check_imitation_word_bounds_and_copy_check():
    past = [_words(400, "past")]
    ok, stats = md.check_imitation(_words(400, "new"), past)
    assert ok == [] and stats["words"] == 400
    long, _ = md.check_imitation(_words(600, "new"), past)
    assert long == ["600 words, outside 300-550"]
    short, _ = md.check_imitation(_words(200, "new"), past)
    assert short == ["200 words, outside 300-550"]
    copied, _ = md.check_imitation(past[0], past)
    assert any("copies its baselines" in p for p in copied)
    pre, _ = md.check_imitation("Here is the passage: " + _words(400, "new"), past)
    assert any("preamble" in p for p in pre)


@pytest.fixture
def small_sel(monkeypatch, tmp_path):
    sel = {
        "aaa111": {"past_texts": [_words(350, "a"), _words(360, "b"), _words(370, "c")]},
        "bbb222": {"past_texts": [_words(350, "d"), _words(360, "e"), _words(370, "f")]},
    }
    return sel


def _answer(job, text):
    Path(job["output_file"]).write_text(text, encoding="utf-8")


def test_attempts_retry_and_assemble(tmp_path, small_sel):
    jobs_dir, out_dir = tmp_path / "jobs", tmp_path / "corpus"
    first = {j["writer_id"]: j for j in md.write_first_jobs(jobs_dir, small_sel)}
    assert set(first) == set(small_sel)
    assert md.write_first_jobs(jobs_dir, small_sel) == []  # idempotent
    view = Path(first["aaa111"]["view_file"]).read_text(encoding="utf-8")
    assert view.replace("\n", " ") == md.imitation_prompt(
        small_sel["aaa111"]["past_texts"]
    ).replace("\n", " ")

    good = _words(400, "fresh") + " A pause [[EMDASH]] then more."
    _answer(first["aaa111"], good)
    reviews = md.review_attempts(jobs_dir, small_sel)
    assert reviews["aaa111"]["state"] == "accepted"
    assert reviews["aaa111"]["attempts"][0]["stats"]["dash_markers_restored"] == 1
    assert reviews["bbb222"]["state"] == "pending"
    assert md.assemble(jobs_dir, out_dir, "m", "2026-12-02", small_sel)["open"] == ["bbb222"]
    assert not out_dir.exists()

    # a rejected output gets a fresh attempt, up to MAX_ATTEMPTS
    _answer(first["bbb222"], _words(900, "toolong"))
    assert md.review_attempts(jobs_dir, small_sel)["bbb222"]["state"] == "retry"
    for attempt in range(2, md.MAX_ATTEMPTS + 1):
        (job,) = md.write_retry_jobs(jobs_dir, small_sel)
        assert job["attempt"] == attempt and job["writer_id"] == "bbb222"
        _answer(job, _words(100, "tooshort"))
    rev = md.review_attempts(jobs_dir, small_sel)["bbb222"]
    assert rev["state"] == "excluded" and len(rev["attempts"]) == md.MAX_ATTEMPTS
    assert md.write_retry_jobs(jobs_dir, small_sel) == []

    result = md.assemble(jobs_dir, out_dir, "claude-opus-5-5", "2026-12-02", small_sel)
    assert result["open"] == [] and len(result["written"]) == 1
    manifest = json.loads((out_dir / "manifest.json").read_text())["entries"]
    assert [e["writer_id"] for e in manifest] == ["aaa111"]
    assert manifest[0]["prompt_sha"] == md._sha(
        md.imitation_prompt(small_sel["aaa111"]["past_texts"])
    )
    loaded = md.load_imitations(out_dir)
    assert loaded == {"aaa111": good.replace("[[EMDASH]]", EM)}
    log = json.loads((out_dir / "generation_log.json").read_text())["writers"]
    assert {w["writer_id"]: w["state"] for w in log} == {"aaa111": "accepted", "bbb222": "excluded"}


def test_assemble_refuses_a_prompt_that_is_not_the_protocols(tmp_path, small_sel):
    jobs_dir = tmp_path / "jobs"
    jobs = md.write_first_jobs(jobs_dir, small_sel)
    for job in jobs:
        _answer(job, _words(400, "fresh" + job["writer_id"]))
    Path(jobs_dir / "prompts" / f"{jobs[0]['id']}.txt").write_text("other", encoding="utf-8")
    with pytest.raises(ValueError, match="not the protocol's prompt"):
        md.assemble(jobs_dir, tmp_path / "out", "m", "d", small_sel)


def test_load_imitations_checks_the_sha(tmp_path):
    out = tmp_path / "c"
    (out / "imitation" / "w").mkdir(parents=True)
    (out / "imitation" / "w" / "abc.txt").write_text("text", encoding="utf-8")
    (out / "manifest.json").write_text(
        json.dumps({"entries": [{"writer_id": "w", "doc_sha": "abc"}]})
    )
    with pytest.raises(ValueError, match="does not match"):
        md.load_imitations(out)
    assert md.load_imitations(tmp_path / "missing") == {}


def test_build_jobs_cuts_slices_to_the_imitation_length():
    sel = {"w1": {"past_texts": ["p1", "p2", "p3"], "held_texts": [_words(600), _words(700)]}}
    imitation = _words(412, "imit")
    jobs = md.build_jobs(sel, {"w1": imitation})
    by = {g: c for g, c in jobs}
    assert [g for g, _ in jobs] == list(md.GROUPS)
    assert by["imitation"].profile.impostor_docs == [imitation]
    assert [len(t.split()) for t in by["slice"].profile.genuine_holdout] == [412, 412]
    assert by["full"].profile.genuine_holdout == sel["w1"]["held_texts"]
    assert all(c.profile.baselines == ["p1", "p2", "p3"] for _, c in jobs)
    assert all(c.n == md.N_PAST for _, c in jobs)


# -- statistics --------------------------------------------------------------------


def test_sign_p_wilson_and_holm():
    assert md.sign_p(0, 13) == pytest.approx(2 / 2**13)
    assert md.sign_p(13, 13) == md.sign_p(0, 13)
    assert md.sign_p(5, 10) == 1.0
    lo, hi = md.wilson(29, 58)
    assert lo < 0.5 < hi and hi - 0.5 == pytest.approx(0.5 - lo)
    out = md.holm({"a": 0.01, "b": 0.02, "c": 0.04})
    assert out["a"]["p_holm"] == pytest.approx(0.03) and out["a"]["reject"]
    assert out["b"]["p_holm"] == pytest.approx(0.04) and out["b"]["reject"]
    assert out["c"]["p_holm"] == pytest.approx(0.04) and out["c"]["reject"]
    out = md.holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert out["a"]["reject"] and not out["c"]["reject"] and not out["b"]["reject"]
    assert out["b"]["p_holm"] == pytest.approx(0.06)


A = ALL_FEATURE_CODES.index("avg_word_length")
F = ALL_FEATURE_CODES.index("function_word_ratio")
COMMA = ALL_FEATURE_CODES.index("comma_rate")


def _doc(group, victim, z, active=None, score=0.5):
    zz = np.zeros(FEATURE_DIM)
    act = np.zeros(FEATURE_DIM, dtype=bool)
    for i, v in z.items():
        zz[i] = v
        act[i] = True
    if active is not None:
        act[:] = active
    return {
        "group": group,
        "victim": victim,
        "n": 3,
        "index": 0,
        "words": 400,
        "score": score,
        "action": "monitor",
        "terms": [0.0] * FEATURE_DIM,
        "z": zz.tolist(),
        "active": act.tolist(),
        "n_active": int(act.sum()),
    }


SHIFTED = [
    ALL_FEATURE_CODES.index(c)
    for c in ("avg_word_length", "latinate_ratio", "burstiness", "nominalization_density")
]
NOISE = [
    ALL_FEATURE_CODES.index(c)
    for c in ("function_word_ratio", "comma_rate", "hapax_legomena_rate", "semicolon_colon_rate")
]


def _planted(n_writers=20, shift=1.5, seed=0):
    """Each writer: one imitation, two slices, two full docs. The imitation
    sits `shift` lower on the SHIFTED columns; NOISE columns are pure noise."""
    rng = np.random.default_rng(seed)
    docs = []
    for w in range(n_writers):
        vid = f"w{w:02d}"
        base = rng.normal(0, 0.5, len(SHIFTED))
        for group, k in (("imitation", 1), ("slice", 2), ("full", 2)):
            for _ in range(k):
                s = -shift if group == "imitation" else 0.0
                z = {c: base[i] + s + rng.normal(0, 0.3) for i, c in enumerate(SHIFTED)}
                z.update({c: rng.normal(0, 1) for c in NOISE})
                docs.append(_doc(group, vid, z))
    return docs


def test_writer_diffs_uses_only_active_documents():
    docs = [
        _doc("imitation", "w", {A: 2.0}),
        _doc("slice", "w", {A: 1.0}),
        _doc("slice", "w", {}),  # inactive: left out of the slice mean
    ]
    data = md.Data(docs, md.measurable_mask())
    D = md.writer_diffs(data.X, data.A, data.y, data.g, data.writers, [A, F])
    assert D[0, 0] == pytest.approx(1.0)
    assert np.isnan(D[0, 1])


def test_planted_direction_is_found_and_a_shuffle_is_not():
    data = md.Data(_planted(), md.measurable_mask())
    cols = SHIFTED + NOISE
    D = md.writer_diffs(data.X, data.A, data.y, data.g, data.writers, cols)
    rows = {r["code"]: r for r in md.sign_rows(D, cols, len(data.writers))}
    assert rows["avg_word_length"]["imit_lower"] == 20 and rows["avg_word_length"]["p"] < 1e-4
    k_obs = sum(r["p"] < md.ALPHA for r in rows.values())
    assert k_obs >= len(SHIFTED)
    null = md.sign_permutation_null(data, cols, 300, np.random.default_rng(1))
    assert null.mean() < 1.5 and md._emp_p_hi(null, k_obs) < 0.05
    res, pred = md.classifier_test(data, cols, 30, np.random.default_rng(2), workers=1)
    assert res["auroc"] > 0.95 and res["passes"] and res["above_both"] >= 18
    assert res["auroc_vs_full"] > 0.9

    flat = md.Data(_planted(shift=0.0), md.measurable_mask())
    res, _ = md.classifier_test(flat, cols, 30, np.random.default_rng(3), workers=1)
    assert not res["passes"]


def test_parallel_null_matches_serial():
    data = md.Data(_planted(n_writers=8), md.measurable_mask())
    labels = md.shuffled_labels(data.y, data.g, data.writers, 5, np.random.default_rng(4))
    serial = md._parallel_null(data.X, data.g, data.writers, SHIFTED, labels, 1)
    parallel = md._parallel_null(data.X, data.g, data.writers, SHIFTED, labels, 2)
    assert serial == parallel


def test_direction_reading_and_named_question():
    row = {
        "code": "avg_word_length",
        "imit_lower": 40,
        "imit_higher": 10,
        "n_writers": 50,
        "p": 1e-5,
        "median_diff": -0.8,
    }
    assert md.direction_reading(row, "lower", True) == "same"
    assert md.direction_reading(row, "higher", True) == "opposite"
    assert md.direction_reading(row, "lower", False) == "none"
    assert md.direction_reading(None, "lower", True) == "not measured"
    out = md.named_question([row], ("avg_word_length", "burstiness"), 50)
    assert out["avg_word_length"]["reading"] == "same"
    assert out["avg_word_length"]["share_lower"] == pytest.approx(0.8)
    assert out["burstiness"]["reading"] == "not measured"


def test_old_directions_reproduce_the_2026_12_01_analysis():
    assert md.old_directions() == md.OLD_DIRECTIONS
    assert set(md.NAMED) <= set(md.OLD_DIRECTIONS)


def test_transfer_reads_a_planted_flip():
    # the old model has the imitation's words shorter; plant the opposite
    data = md.Data(_planted(shift=-1.5), md.measurable_mask())
    out = md.transfer_test(data, 200, np.random.default_rng(5))
    assert out["n_old_authors"] == 13
    assert out["reading"] == "flips"
    same = md.transfer_test(
        md.Data(_planted(), md.measurable_mask()), 200, np.random.default_rng(6)
    )
    assert same["reading"] == "transfers"


# -- the committed corpus and report -----------------------------------------------


def test_committed_corpus_matches_the_protocol():
    imitations = md.load_imitations()
    if not imitations:
        pytest.skip("corpus/rj_imitations not generated")
    sel = md.selection()
    manifest = json.loads((md.CORPUS_DIR / "manifest.json").read_text())["entries"]
    assert set(imitations) <= set(sel)
    for entry in manifest:
        past = sel[entry["writer_id"]]["past_texts"]
        assert entry["prompt_sha"] == md._sha(md.imitation_prompt(past))
        problems, _ = md.check_imitation(imitations[entry["writer_id"]], past)
        assert problems == []
        assert entry["route"] == md.ROUTE and entry["target_words"] == md.TARGET_WORDS
    shortest_held = min(len(t.split()) for wid in imitations for t in sel[wid]["held_texts"])
    assert max(len(t.split()) for t in imitations.values()) <= shortest_held


def test_committed_report_matches_the_selection_and_corpus():
    if not REPORT.exists():
        pytest.skip("report not written")
    report = json.loads(REPORT.read_text())
    assert report["selection"] == md.public_selection(md.selection())
    assert report["meta"]["unmatched"] == 0
    imitations = md.load_imitations()
    words = {d["victim"]: d["words"] for d in report["docs"] if d["group"] == "imitation"}
    assert words == {w: len(t.split()) for w, t in imitations.items()}
    for d in report["docs"]:
        if d["group"] == "slice":
            assert d["words"] == words[d["victim"]]
    assert report["analysis"]["n_writers"] == len(imitations)


# -- post hoc checks (not part of the protocol) ------------------------------------


def test_adjacent_writers_reads_chunk_numbers():
    sel = {
        "a": {"held": ["a_03.txt", "a_09.txt"], "past": ["a_04.txt", "a_12.txt", "a_15.txt"]},
        "b": {"held": ["b_01.txt", "b_09.txt"], "past": ["b_03.txt", "b_05.txt", "b_11.txt"]},
    }
    assert md.adjacent_writers(sel) == {"a": True, "b": False}


def test_committed_post_hoc_recomputes():
    if not REPORT.exists():
        pytest.skip("report not written")
    report = json.loads(REPORT.read_text())
    recomputed = json.loads(json.dumps(md.post_hoc(report["docs"], md.selection())))
    assert md.same_result(recomputed, report["post_hoc"])
    groups = report["post_hoc"]["adjacency"]
    assert groups["adjacent"]["n_writers"] + groups["not_adjacent"]["n_writers"] == 58


def test_min_distances_counts_writers_near_a_past_chunk():
    sel = {
        "a": {"held": ["a_03.txt", "a_09.txt"], "past": ["a_04.txt", "a_12.txt", "a_15.txt"]},
        "b": {"held": ["b_01.txt", "b_09.txt"], "past": ["b_03.txt", "b_05.txt", "b_11.txt"]},
        "c": {"held": ["c_01.txt", "c_02.txt"], "past": ["c_06.txt", "c_07.txt", "c_08.txt"]},
    }
    adj = md.adjacent_writers(sel)
    assert md._min_distances(sel, adj) == {"n_writers": 2, "within_2": 1, "within_3": 1}


def test_cut_check_separates_a_cut_artifact_from_a_real_shift():
    """SHIFTED: the imitation is lower than both the slice and the uncut
    text. COMMA: only the cut slices sit higher, so the imitation looks
    lower against the slice but not against the uncut text."""
    rng = np.random.default_rng(5)
    docs = []
    for w in range(20):
        vid = f"w{w:02d}"
        for group, k in (("imitation", 1), ("slice", 2), ("full", 2)):
            for _ in range(k):
                z = {
                    c: (-1.5 if group == "imitation" else 0.0) + rng.normal(0, 0.3) for c in SHIFTED
                }
                z[COMMA] = (1.5 if group == "slice" else 0.0) + rng.normal(0, 0.3)
                docs.append(_doc(group, vid, z))
    mask = md.measurable_mask()
    data = md.Data(docs, mask)
    relabel = {"full": "slice", "slice": None}
    full = md.Data(
        [
            dict(d, group=relabel.get(d["group"], d["group"]))
            for d in docs
            if relabel.get(d["group"], d["group"])
        ],
        mask,
    )
    cols = SHIFTED + [COMMA]
    rows = {r["code"]: r for r in md.cut_check(docs, data, full, cols)}
    assert rows["avg_word_length"]["holds_vs_full"]
    assert rows["avg_word_length"]["slice_vs_full"]["p"] > 0.05
    comma = rows["comma_rate"]
    assert comma["imitation_side"] == "lower" and not comma["holds_vs_full"]
    assert comma["slice_vs_full"]["slice_lower"] == 0 and comma["slice_vs_full"]["p"] < 1e-4


def test_same_result_tolerates_last_bit_float_noise_only():
    stored = {"w": [{"code": "x", "weight": -0.4301003208314077}], "n": 3, "ok": True}
    assert md.same_result(
        {"w": [{"code": "x", "weight": -0.43010032083140765}], "n": 3, "ok": True}, stored
    )
    assert not md.same_result({"w": [{"code": "x", "weight": -0.4302}], "n": 3, "ok": True}, stored)
    assert not md.same_result(
        {"w": [{"code": "y", "weight": -0.4301003208314077}], "n": 3, "ok": True}, stored
    )
    assert not md.same_result(
        {"w": [{"code": "x", "weight": -0.4301003208314077}], "n": 4, "ok": True}, stored
    )
    assert not md.same_result(
        {"w": [{"code": "x", "weight": -0.4301003208314077}], "n": 3, "ok": 1}, stored
    )
    assert not md.same_result({"w": [], "n": 3, "ok": True}, stored)


def test_registered_columns_are_frozen_not_read_from_the_live_registry(monkeypatch):
    """The protocol's column sets are the registry's as of b66c0fc7. A later
    registry change (e.g. marking tier 16 corpus-limited on riddell_juola)
    must not move the registered analysis."""
    from original.constants import TIER16_CODES
    from validation import measurability

    rj = md.REGISTERED_MEASURABLE[md.CORPUS]
    pa = md.REGISTERED_MEASURABLE[md.OLD_CORPUS]
    assert len(rj) == len(set(rj)) == 89 and len(pa) == len(set(pa)) == 81
    assert set(pa) <= set(rj) <= set(ALL_FEATURE_CODES)
    assert set(rj) - set(pa) == set(TIER16_CODES)
    monkeypatch.setattr(measurability, "measurable_codes", lambda corpus=None: [])
    assert md.measurable_mask().sum() == 89 and md.measurable_mask(md.OLD_CORPUS).sum() == 81
    if REPORT.exists():
        analysis = json.loads(REPORT.read_text())["analysis"]
        assert analysis["B_classifier"]["n_columns"] == 89
        assert analysis["E_transfer"]["n_columns"] == 81


def test_registry_drift_to_corpus_limited_is_reported_other_statuses_raise(monkeypatch, capsys):
    from original.constants import TIER16_CODES
    from validation import measurability as ms

    def measurable(code, corpus=None):
        return ms.MeasurabilityStatus.MEASURABLE

    monkeypatch.setattr(ms, "status", measurable)
    assert md.check_registered_columns(md.CORPUS, ms) == []

    def limited(code, corpus=None):
        if corpus == md.CORPUS and code in TIER16_CODES:
            return ms.MeasurabilityStatus.CORPUS_LIMITED
        return measurable(code, corpus)

    monkeypatch.setattr(ms, "status", limited)
    assert sorted(md.check_registered_columns(md.CORPUS, ms)) == sorted(TIER16_CODES)
    assert "corpus-limited" in capsys.readouterr().err

    def disabled(code, corpus=None):
        if code == "avg_word_length":
            return ms.MeasurabilityStatus.DISABLED
        return limited(code, corpus)

    monkeypatch.setattr(ms, "status", disabled)
    with pytest.raises(ms.MeasurabilityError):
        md.check_registered_columns(md.CORPUS, ms)
