"""Tests for LENGTH_MATCHED_SUBMISSION: compare a long paper through its pieces.

The mirror of LENGTH_MATCHED_BASELINE. A paper much longer than the student's
past papers is re-measured in consecutive pieces about the length of a
typical past paper, and the mean of the pieces is compared instead of the
whole paper. Past papers stay whole.

Asserted before anything about whether it helps:

  1. off is byte-identical, whatever the caller passes;
  2. shadow is byte-identical to off except for the added report-only fields;
  3. the shadow preview equals exactly what "on" produces;
  4. the two length corrections never apply to one paper.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM, TIER17_CODES
from original.features.baseline_scope import NOT_COMPUTED_FOR_BASELINES_MASK
from original.quantum.length_match import (
    LENGTH_MATCH_MIN_WORDS,
    LENGTH_MATCH_SUBMISSION_MAX_PIECES,
    LengthMatchedSubmission,
    build_length_matched_state,
    build_length_matched_submission,
)
from original.quantum.scoring import (
    ScoringConfig,
    _parse_length_matched_submission_mode,
    score,
)
from original.quantum.state import BaselineSample, StudentState

_REPORT_FIELDS = {
    "length_match_submission_applied",
    "length_match_submission_mode",
    "length_match_submission_pieces",
    "length_match_submission_deviation_preview",
    "length_match_submission_action_preview",
}
_CENTRE = np.clip(np.random.default_rng(5).normal(0.5, 0.1, FEATURE_DIM), 0.1, 0.9)
_KEYSTROKE = np.array([c in TIER17_CODES for c in ALL_FEATURE_CODES], dtype=bool)


def _text(n_words: int, tag: str = "w") -> str:
    return " ".join(f"{tag}{i}" for i in range(n_words))


def _state(seed=5, words=(1200, 1200, 1200, 1200), student_id="t1:lens") -> StudentState:
    rng = np.random.default_rng(seed)
    state = StudentState(student_id=student_id)
    for i, n in enumerate(words):
        state.add_sample(
            BaselineSample(
                text=_text(n, f"p{i}_"),
                vector=np.clip(_CENTRE + rng.normal(0, 0.02, FEATURE_DIM), 0.0, 1.0),
                provenance="proctored",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    return state


def _vectoriser(seed=11, noise=0.03):
    """Stands in for feature extraction on a piece: close to the student's
    own whole-paper values, deterministic per text."""
    calls = []

    def vectorise(text: str) -> np.ndarray:
        calls.append(text)
        rng = np.random.default_rng(abs(hash(text)) % (2**32) + seed)
        return np.clip(_CENTRE + rng.normal(0, noise, FEATURE_DIM), 0.0, 1.0)

    vectorise.calls = calls
    return vectorise


def _nothing_unmeasured(_text: str) -> np.ndarray:
    return np.zeros(FEATURE_DIM, dtype=bool)


def _whole(seed=99, shift=0.12):
    """The whole long paper: shifted on every habit, as length-dependent
    measurements are when a paper is several times longer."""
    rng = np.random.default_rng(seed)
    return np.clip(_CENTRE + shift + rng.normal(0, 0.03, FEATURE_DIM), 0.0, 1.0)


def _build(state=None, n_words=6000, whole=None, **kw):
    state = state or _state()
    kw.setdefault("unmeasured", _nothing_unmeasured)
    return build_length_matched_submission(
        state,
        _text(n_words, "new_"),
        _whole() if whole is None else whole,
        kw.pop("vectorise", None) or _vectoriser(),
        **kw,
    )


def _fd(sub):
    return {c: float(sub[i]) for i, c in enumerate(ALL_FEATURE_CODES)}


def _score(state, sub, mode="off", matched=None, **kw):
    cfg = kw.pop("config", None) or ScoringConfig(length_matched_submission=mode)
    return score(state, sub, _fd(sub), scoring_config=cfg, length_matched_submission=matched, **kw)


def _strip(result):
    d = dataclasses.asdict(result)
    for f in _REPORT_FIELDS:
        d.pop(f)
    return d


def _same(a, b):
    np.testing.assert_equal(a, b)


# ── Building ─────────────────────────────────────────────────────────────────


def test_pieces_are_the_length_of_the_median_past_paper():
    vectorise = _vectoriser()
    # Median 1,200 (one long, one short paper do not move it).
    matched = _build(_state(words=(900, 1200, 1200, 2400)), vectorise=vectorise)
    assert isinstance(matched, LengthMatchedSubmission)
    assert matched.piece_words == 1200
    assert matched.body_words == 6000
    assert matched.pieces == 5 == len(vectorise.calls)
    assert all(len(p.split()) >= 1200 for p in vectorise.calls)
    assert " ".join(vectorise.calls) == _text(6000, "new_")


@pytest.mark.parametrize("n_words", [1200, 2399])
def test_a_paper_under_twice_the_median_abstains(n_words):
    assert _build(n_words=n_words) is None


def test_twice_the_median_is_enough():
    assert _build(n_words=2400).pieces == 2


def test_a_past_paper_twice_this_ones_length_abstains():
    """That is the length-matched baseline's case; the two never both apply."""
    state = _state(words=(1000, 1000, 1000, 12000))
    assert build_length_matched_state(state, 5000, _vectoriser()) is not None
    assert _build(state, n_words=5000) is None
    assert _build(state, n_words=6000) is None  # 12,000 is exactly twice
    assert _build(state, n_words=7000) is not None


def test_short_past_papers_abstain():
    words = (LENGTH_MATCH_MIN_WORDS - 1,) * 3
    assert _build(_state(words=words), n_words=4000) is None
    assert _build(_state(words=(LENGTH_MATCH_MIN_WORDS,) * 3), n_words=400) is not None


def test_no_contributing_paper_abstains():
    state = _state()
    for s in state.samples:
        s.auth_weight = 0.0
    assert _build(state) is None


@pytest.mark.parametrize("blank", [[0], [1, 3]])
def test_any_missing_past_text_abstains(blank):
    state = _state()
    for i in blank:
        state.samples[i].text = " "
    assert _build(state) is None


def test_unverified_papers_do_not_set_the_reference_length():
    state = _state(words=(300, 300, 1200, 1200, 1200))
    state.samples[0].auth_weight = state.samples[1].auth_weight = 0.0
    assert _build(state).piece_words == 1200


@pytest.mark.parametrize(
    "vectorise,unmeasured",
    [
        (lambda _t: np.zeros(3), _nothing_unmeasured),
        (lambda _t: np.full(FEATURE_DIM, 0.5), lambda _t: np.zeros(3, dtype=bool)),
    ],
)
def test_wrong_shapes_abstain(vectorise, unmeasured):
    assert _build(vectorise=vectorise, unmeasured=unmeasured) is None
    assert _build(whole=np.zeros(4)) is None


@pytest.mark.parametrize("n_pieces", [25, 60])
def test_extraction_is_capped_and_spread_through_the_paper(n_pieces):
    vectorise = _vectoriser()
    matched = _build(_state(words=(300, 300, 300)), n_words=300 * n_pieces, vectorise=vectorise)
    assert matched.pieces == len(vectorise.calls) == LENGTH_MATCH_SUBMISSION_MAX_PIECES
    # The first piece and one from the last part of the paper are both kept.
    assert vectorise.calls[0].startswith("new_0 ")
    last_word = int(vectorise.calls[-1].split()[-1].removeprefix("new_"))
    assert last_word >= 300 * n_pieces * (1 - 3 / LENGTH_MATCH_SUBMISSION_MAX_PIECES)


def test_the_vector_is_the_mean_of_the_pieces():
    vectorise = _vectoriser()
    matched = _build(vectorise=vectorise)
    rows = np.stack([_vectoriser()(t) for t in vectorise.calls])
    expected = np.where(matched.replaced, rows.mean(axis=0), _whole())
    np.testing.assert_allclose(matched.vector, expected)


def test_the_whole_value_stays_where_pieces_have_no_value():
    """Comparison measurements (past papers have no value) and keystroke
    habits (not measured from text) keep the whole paper's value."""
    matched = _build()
    keep = NOT_COMPUTED_FOR_BASELINES_MASK | _KEYSTROKE
    assert not matched.replaced[keep].any()
    assert matched.replaced[~keep].all()
    _same(matched.vector[keep], _whole()[keep])


def test_a_placeholder_from_a_piece_with_nothing_to_measure_is_not_averaged_in():
    i, j = 3, 7  # i: one piece has nothing to measure; j: none has
    seen = []

    def unmeasured(text):
        seen.append(text)
        mask = np.zeros(FEATURE_DIM, dtype=bool)
        mask[j] = True
        if len(seen) == 1:
            mask[i] = True
        return mask

    calls = []

    def vec(text):
        calls.append(text)
        v = np.full(FEATURE_DIM, 0.3)
        if len(calls) == 1:
            v[i] = 0.5  # the extractor's placeholder in the piece that had nothing
        return v

    matched = _build(vectorise=vec, unmeasured=unmeasured)
    assert matched.vector[i] == pytest.approx(0.3)
    assert matched.replaced[i]
    assert not matched.replaced[j]
    assert matched.vector[j] == _whole()[j]


def test_the_state_is_not_modified():
    state = _state()
    before = (state.baseline_mean.copy(), state.baseline_std.copy(), len(state.samples))
    _build(state)
    _same(before, (state.baseline_mean, state.baseline_std, len(state.samples)))


def test_back_matter_is_not_cut_into_pieces():
    references = "\n".join(f"Author{i}, A. Title of work {i}. Press, 19{i:02d}." for i in range(60))
    vectorise = _vectoriser()
    matched = build_length_matched_submission(
        _state(),
        f"{_text(3600, 'new_')}\n\nBibliography\n{references}\n",
        _whole(),
        vectorise,
        unmeasured=_nothing_unmeasured,
    )
    assert matched.body_words == 3600
    assert matched.pieces == 3
    assert not any("Press" in p for p in vectorise.calls)


def test_the_default_opportunity_count_is_used(monkeypatch):
    from original.features import opportunity

    calls = []
    monkeypatch.setattr(
        opportunity,
        "unmeasured_mask",
        lambda t: calls.append(t) or np.zeros(FEATURE_DIM, dtype=bool),
    )
    matched = build_length_matched_submission(
        _state(), _text(3600, "new_"), _whole(), _vectoriser()
    )
    assert matched.pieces == len(calls) == 3


# ── 1. off is byte-identical ─────────────────────────────────────────────────


def test_off_ignores_the_submission_entirely():
    state = _state()
    sub = _whole()
    _same(
        dataclasses.asdict(_score(state, sub)),
        dataclasses.asdict(_score(state, sub, matched=_build(state))),
    )


def test_default_config_is_off():
    assert ScoringConfig().length_matched_submission == "off"
    r = _score(_state(), _whole())
    assert r.length_match_submission_applied is False
    assert r.length_match_submission_mode is None
    assert r.length_match_submission_pieces is None
    assert r.length_match_submission_deviation_preview is None
    assert r.length_match_submission_action_preview is None


@pytest.mark.parametrize(
    "raw,expected",
    [("0", "off"), ("", "off"), ("1", "on"), ("on", "on"), ("Shadow", "shadow"), ("yes", "off")],
)
def test_mode_parsing_fails_closed(raw, expected):
    assert _parse_length_matched_submission_mode(raw) == expected


def test_from_env_reads_the_flag(monkeypatch):
    monkeypatch.setenv("LENGTH_MATCHED_SUBMISSION", "shadow")
    assert ScoringConfig.from_env().length_matched_submission == "shadow"
    monkeypatch.delenv("LENGTH_MATCHED_SUBMISSION")
    assert ScoringConfig.from_env().length_matched_submission == "off"


@pytest.mark.parametrize("mode", ["shadow", "on"])
@pytest.mark.parametrize("bad", ["none", "plain", "other_student", "bad_shape"])
def test_no_usable_submission_is_exactly_off(mode, bad):
    state = _state()
    sub = _whole()
    good = _build(state)
    handed = {
        "none": None,
        "plain": good.vector,  # a vector, not a LengthMatchedSubmission
        "other_student": _build(_state(student_id="t1:someone_else")),
        "bad_shape": dataclasses.replace(good, vector=np.zeros(5)),
    }[bad]
    _same(
        dataclasses.asdict(_score(state, sub)),
        dataclasses.asdict(_score(state, sub, mode, handed)),
    )


# ── 2. shadow is inert ───────────────────────────────────────────────────────


def test_shadow_changes_nothing_but_the_report_fields():
    state = _state()
    sub = _whole()
    off = _score(state, sub)
    shadow = _score(state, sub, "shadow", _build(state))
    _same(_strip(off), _strip(shadow))
    assert shadow.length_match_submission_applied is False
    assert shadow.length_match_submission_mode == "shadow"
    assert shadow.length_match_submission_pieces == 5
    assert shadow.length_match_submission_deviation_preview is not None
    assert shadow.length_match_submission_action_preview is not None


def test_shadow_keeps_the_typicality_band_and_the_conformal_pvalue():
    state = _state(words=(1200,) * 6)
    sub = _whole()
    cfg = ScoringConfig(
        typicality_scoring_enabled=True,
        amplitude_scoring_enabled=True,
        authentic_fidelities=[0.5, 0.6, 0.7, 0.8, 0.9],
    )
    off = _score(state, sub, config=cfg)
    shadow = _score(
        state,
        sub,
        matched=_build(state),
        config=dataclasses.replace(cfg, length_matched_submission="shadow"),
    )
    assert off.typicality_band is not None
    assert shadow.typicality_band == off.typicality_band
    assert off.authorship.fidelity_conformal_pvalue is not None
    assert shadow.authorship.fidelity_conformal_pvalue == off.authorship.fidelity_conformal_pvalue


def test_a_failing_shadow_preview_never_fails_the_request(caplog):
    state = _state()
    sub = _whole()
    # A vector of the right shape that cannot be read as numbers: "on" raises.
    broken = dataclasses.replace(_build(state), vector=np.array(["x"] * FEATURE_DIM, dtype=object))
    off = _score(state, sub)
    shadow = _score(state, sub, "shadow", broken)
    assert shadow.length_match_submission_deviation_preview is None
    assert shadow.length_match_submission_action_preview is None
    assert "length-match shadow preview failed" in caplog.text
    _same(_strip(off), _strip(shadow))


# ── 3. on ────────────────────────────────────────────────────────────────────


def test_on_scores_a_long_paper_as_closer_to_the_student():
    """The fixture is the fault in miniature: the whole long paper is shifted
    on every habit by its length; pieces the past papers' length are not."""
    state = _state()
    sub = _whole()
    off = _score(state, sub)
    on = _score(state, sub, "on", _build(state))
    assert on.length_match_submission_applied is True
    assert on.length_match_submission_mode == "on"
    assert on.authorship.deviation_score < off.authorship.deviation_score


def test_on_reports_the_values_it_compared():
    state = _state()
    matched = _build(state)
    on = _score(state, _whole(), "on", matched)
    for i, code in enumerate(ALL_FEATURE_CODES):
        if matched.replaced[i]:
            assert on.feature_vector[code] == pytest.approx(matched.vector[i])
    listed = {f.code: f for f in on.interference.destructive_features}
    for code, f in listed.items():
        i = ALL_FEATURE_CODES.index(code)
        if matched.replaced[i]:
            assert f.submission_value == pytest.approx(matched.vector[i])


def test_on_keeps_the_product_cut_points_and_the_paper_counts():
    state = _state()
    on = _score(state, _whole(), "on", _build(state))
    assert on.length_match_applied is False
    assert on.baseline_confidence.sample_count == 4


def test_on_withholds_the_typicality_band_and_the_conformal_pvalue():
    state = _state(words=(1200,) * 6)
    cfg = ScoringConfig(
        typicality_scoring_enabled=True,
        amplitude_scoring_enabled=True,
        authentic_fidelities=[0.5, 0.6, 0.7, 0.8, 0.9],
        length_matched_submission="on",
    )
    sub = _whole()
    plain = _score(state, sub, config=cfg)
    assert plain.typicality_band is not None
    assert plain.authorship.fidelity_conformal_pvalue is not None
    on = _score(state, sub, matched=_build(state), config=cfg)
    assert on.typicality_band is None
    assert on.authorship.fidelity_conformal_pvalue is None


@pytest.mark.parametrize("baseline_mode", ["shadow", "on"])
@pytest.mark.parametrize("mode", ["shadow", "on"])
def test_a_length_matched_baseline_takes_the_paper(baseline_mode, mode):
    """Handed both, score() reads only the baseline correction, so the
    submission one is exactly as if absent."""
    state = _state(words=(1000, 1000, 1000, 12000))
    lm_state = build_length_matched_state(state, 3000, _vectoriser())
    sub_match = _build(_state(words=(1000, 1000, 1000, 1000), student_id=state.student_id))
    sub = _whole()
    cfg = ScoringConfig(length_matched_baseline=baseline_mode, length_matched_submission=mode)
    both = score(
        state,
        sub,
        _fd(sub),
        scoring_config=cfg,
        length_matched_state=lm_state,
        length_matched_submission=sub_match,
    )
    baseline_only = score(state, sub, _fd(sub), scoring_config=cfg, length_matched_state=lm_state)
    _same(dataclasses.asdict(both), dataclasses.asdict(baseline_only))
    assert both.length_match_submission_mode is None


# ── 4. shadow preview equals on ──────────────────────────────────────────────


def _impostor_stats(seed=21):
    rng = np.random.default_rng(seed)
    return (
        np.clip(rng.normal(0.5, 0.05, FEATURE_DIM), 0.0, 1.0),
        np.clip(rng.normal(0.12, 0.03, FEATURE_DIM), 0.02, None),
    )


@pytest.mark.parametrize(
    "extra,kwargs",
    [
        ({}, {}),
        ({"length_adaptive_weights": True}, {"n_tokens": 6000}),
        ({"characteristic_weights": "on"}, {"impostor_stats": "pool"}),
        ({"null_model": "impostor"}, {"impostor_stats": "pool"}),
        ({"identity_axis_enabled": True}, {}),
        ({"opportunity_mask": "on"}, {"unmeasured_mask": "mask"}),
        ({"opportunity_mask": "shadow"}, {"unmeasured_mask": "mask"}),
        ({}, {"leave_out": "guard"}),
        ({"length_matched_baseline": "shadow"}, {}),
        ({"amplitude_scoring_enabled": True, "typicality_scoring_enabled": True}, {}),
        ({"measurement": "fs3"}, {"unmeasured_mask": "mask", "opportunity": "on"}),
    ],
)
def test_shadow_preview_equals_on(extra, kwargs):
    state = _state()
    matched = _build(state)
    sub = _whole()
    kw = dict(kwargs)
    extra = dict(extra)
    if kw.pop("opportunity", None):
        extra["opportunity_mask"] = "on"
    if kw.get("impostor_stats") == "pool":
        kw["impostor_stats"] = _impostor_stats()
    active = np.flatnonzero(state.active_feature_mask)
    if kw.get("unmeasured_mask") == "mask":
        mask = np.zeros(FEATURE_DIM, dtype=bool)
        mask[active[:3]] = True
        kw["unmeasured_mask"] = mask
    if kw.get("leave_out") == "guard":
        leave_out = np.zeros(FEATURE_DIM, dtype=bool)
        leave_out[active[3]] = True
        kw["leave_out"] = leave_out
    shadow = _score(
        state,
        sub,
        matched=matched,
        config=ScoringConfig(length_matched_submission="shadow", **extra),
        **kw,
    )
    on = _score(
        state,
        sub,
        matched=matched,
        config=ScoringConfig(length_matched_submission="on", **extra),
        **kw,
    )
    assert shadow.length_match_submission_deviation_preview == on.authorship.deviation_score
    assert shadow.length_match_submission_action_preview == on.recommendation.action
    assert on.authorship.deviation_score != shadow.authorship.deviation_score
