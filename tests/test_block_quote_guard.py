"""The transition guard for the block-quote habit (features/block_quotes.py,
quantum/scoring.py, routers/students_scoring.py).

With the splitter on, a .docx block quote read by the new reader leaves the
measured prose and counts toward ``block_quote_rate``. Past papers read before
that, pastes from Word and PDFs cannot show such a quote, so they read near 0
on that habit; against them a new .docx with one quote would jump on that one
measurement whoever wrote it. The guard leaves the habit out of any comparison
that mixes papers whose habit includes such quotes with papers that could not
have shown them: ``score(leave_out=...)`` handles it exactly as
``OPPORTUNITY_MASK=on`` handles an unmeasured feature (the past-paper mean
stands in; it leaves the active set), whatever ``OPPORTUNITY_MASK`` says.
"""

from __future__ import annotations

import dataclasses
import logging
from types import SimpleNamespace

import numpy as np
import pytest

from original import voice
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM, TIER17_CODES, TIER18_CODES
from original.features import block_quotes as bq
from original.features import feature_flags as ff
from original.features import part_overrides as po
from original.features.docx_facts import without_facts
from original.quantum.scoring import _TIER_WEIGHT_VECTOR, ScoringConfig, score
from original.quantum.state import BaselineSample, StudentState
from original.repository import get_repository
from original.routers import students_scoring
from tests.test_docx_block_quotes import (
    SECOND,
    _body_only_docx,
    _indented,
    _paras,
    _possible_quotes,
    _quoted,
)
from tests.test_students_router_branches import _login
from tests.different_papers import copies_allowed

_IDX = {code: i for i, code in enumerate(ALL_FEATURE_CODES)}
_BQ = _IDX["block_quote_rate"]
_THAT = _IDX["that_which_ratio"]
_PLACEHOLDER_IDX = [
    i for i, c in enumerate(ALL_FEATURE_CODES) if c in set(TIER17_CODES) | set(TIER18_CODES)
]


@pytest.fixture(autouse=True)
def _copies_allowed():
    """The past papers share paragraphs on purpose; one copy per paper is tested elsewhere."""
    with copies_allowed():
        yield


@pytest.fixture
def splitter(monkeypatch):
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")


def _paste(paras: list[str]) -> str:
    return "\n\n".join(paras)


# ── guard_needed / guard_mask ────────────────────────────────────────────────


def test_guard_needed_cases(splitter, monkeypatch):
    quoted = _quoted()  # a tagged .docx with a counted (Quote-style) block quote
    other = _quoted("quote_style", SECOND)  # another, with another quote
    plain_docx = _body_only_docx()  # a tagged .docx with no quote at all
    paste = _paste(_paras())
    untagged = without_facts(quoted)  # the same .docx stored before facts were kept
    possible_only = _quoted("quote_manual")  # an indent with no other sign
    assert bq.counted_ranges(quoted) and bq.counted_ranges(other)
    assert not bq.counted_ranges(possible_only) and not bq.counted_ranges(untagged)

    # Every paper could show a .docx block quote: the habit is compared.
    assert not bq.guard_needed(quoted, [other, plain_docx])
    assert not bq.guard_needed(quoted, [])
    # A tagged .docx quote beside a paste, or beside a .docx read before facts.
    assert bq.guard_needed(quoted, [other, paste])
    assert bq.guard_needed(quoted, [untagged])
    # The quote may be in a past paper and the paste the new one.
    assert bq.guard_needed(paste, [quoted, paste])
    # No counted quote anywhere: nothing differs from before.
    assert not bq.guard_needed(paste, [plain_docx, untagged, paste])
    assert not bq.guard_needed(possible_only, [paste])

    # The splitter off (in the environment, or in the measurement in force).
    with ff.measuring("v1"):
        assert not bq.guard_needed(quoted, [paste])
    monkeypatch.delenv("MATTER_SPLITTER_ENABLED")
    assert not bq.guard_needed(quoted, [paste])
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    assert bq.guard_needed(quoted, [paste])
    # The harness's --no-guard arm.
    monkeypatch.setattr(bq, "GUARD", False)
    assert not bq.guard_needed(quoted, [paste])


def test_a_past_paper_carries_its_stored_choice(monkeypatch, splitter):
    """A teacher's exact exclude of a possible block quote counts it, so a
    past paper read with its stored choice (part_overrides.text_of) can need
    the guard where its plain text does not."""
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "1")
    text = _quoted("quote_manual")
    (part,) = _possible_quotes(text)
    choice = po.validate(text, [list(part)], None)
    sample = SimpleNamespace(text=text, part_overrides=po.to_stored(choice, text))
    paste = _paste(_paras())
    assert not bq.guard_needed(paste, [text])
    assert bq.guard_needed(paste, [po.text_of(sample)])


def test_guard_mask_marks_only_the_block_quote_habit():
    m = bq.guard_mask()
    assert m.shape == (FEATURE_DIM,) and m.dtype == bool
    assert np.flatnonzero(m).tolist() == [_BQ]
    m[0] = True  # a fresh array each call
    assert np.flatnonzero(bq.guard_mask()).tolist() == [_BQ]


# ── score(leave_out=...) ─────────────────────────────────────────────────────


def _state(seed=3, n=6, bq_values=(0.0, 0.0, 0.1, 0.0, 0.05, 0.0)) -> StudentState:
    """Past papers close together that rarely show a block quote."""
    rng = np.random.default_rng(seed)
    centre = np.clip(rng.normal(0.5, 0.1, FEATURE_DIM), 0.1, 0.9)
    state = StudentState(student_id="t1:guard")
    for i in range(n):
        v = np.clip(centre + rng.normal(0.0, 0.03, FEATURE_DIM), 0.0, 1.0)
        v[_PLACEHOLDER_IDX] = 0.5  # disabled groups, as in the default pilot config
        v[_BQ] = bq_values[i]
        state.add_sample(
            BaselineSample(
                text=f"past {i}",
                vector=v,
                provenance="proctored",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    return state


def _submission(state, seed=99):
    """Close to the student everywhere except one .docx block quote."""
    rng = np.random.default_rng(seed)
    sub = np.clip(state.baseline_mean + rng.normal(0.0, 0.03, FEATURE_DIM), 0.0, 1.0)
    sub[_BQ] = 0.36
    return sub


def _fd(sub):
    return {c: float(sub[i]) for i, c in enumerate(ALL_FEATURE_CODES)}


def _score(state, sub, config=None, **kw):
    return score(state, sub, _fd(sub), scoring_config=config or ScoringConfig(), **kw)


def _mask(*idx):
    m = np.zeros(FEATURE_DIM, dtype=bool)
    m[list(idx)] = True
    return m


def _impostor_stats():
    rng = np.random.default_rng(5)
    mu = np.clip(rng.normal(0.5, 0.05, size=FEATURE_DIM), 0.0, 1.0)
    sigma = np.abs(rng.normal(0.08, 0.03, size=FEATURE_DIM)) + 0.01
    return mu, sigma


def _adaptive_weights():
    rng = np.random.default_rng(8)
    return _TIER_WEIGHT_VECTOR * rng.uniform(0.6, 1.4, size=FEATURE_DIM)


def _asdict_without(result, *fields):
    d = dataclasses.asdict(result)
    for f in fields:
        d.pop(f)
    return d


def _same(a, b):
    np.testing.assert_equal(a, b)


_FIDELITIES = [0.5, 0.6, 0.7, 0.8, 0.9]

_CONFIGS = [
    ({}, {}),
    ({"typicality_scoring_enabled": True}, {}),
    ({"amplitude_scoring_enabled": True, "authentic_fidelities": _FIDELITIES}, {}),
    ({"characteristic_weights": "on"}, {"impostor_stats": "pool"}),
    ({"characteristic_weights": "shadow"}, {"impostor_stats": "pool"}),
    ({"null_model": "impostor"}, {"impostor_stats": "pool"}),
    ({"length_adaptive_weights": True}, {"n_tokens": 350}),
    ({}, {"adaptive_weights": "adaptive"}),
    ({"identity_axis_enabled": True}, {}),
    ({"topic_variance_inflation": "shadow"}, {"manifest": {"topic": {"baseline_distance": 0.45}}}),
]


def _kw(kwargs):
    kw = dict(kwargs)
    if kw.get("impostor_stats") == "pool":
        kw["impostor_stats"] = _impostor_stats()
    if kw.get("adaptive_weights") == "adaptive":
        kw["adaptive_weights"] = _adaptive_weights()
    return kw


@pytest.mark.parametrize("extra,kwargs", _CONFIGS)
def test_leave_out_equals_the_opportunity_on_path(extra, kwargs):
    state = _state()
    sub = _submission(state)
    kw = _kw(kwargs)
    m = bq.guard_mask()
    guarded = _score(state, sub, ScoringConfig(**extra), leave_out=m, **kw)
    on = _score(state, sub, ScoringConfig(opportunity_mask="on", **extra), unmeasured_mask=m, **kw)
    assert guarded.quote_guard_applied is True
    assert guarded.opportunity_mask_applied is False and guarded.opportunity_mode is None
    assert guarded.unmeasured_features == ["block_quote_rate"]
    assert guarded.authorship.deviation_score == on.authorship.deviation_score
    assert guarded.recommendation == on.recommendation
    audit = ("opportunity_mask_applied", "opportunity_mode", "quote_guard_applied")
    _same(_asdict_without(guarded, *audit), _asdict_without(on, *audit))
    # Witness: the guard moves this score (the quote would have counted).
    plain = _score(state, sub, ScoringConfig(**extra), **kw)
    assert plain.quote_guard_applied is False
    assert plain.authorship.deviation_score != guarded.authorship.deviation_score


def test_leave_out_withholds_the_typicality_band_and_the_conformal_pvalue():
    """The reference sets behind both were built over the full feature set."""
    state = _state()
    sub = _submission(state)
    cfg = ScoringConfig(
        typicality_scoring_enabled=True,
        amplitude_scoring_enabled=True,
        authentic_fidelities=_FIDELITIES,
    )
    plain = _score(state, sub, cfg)
    assert plain.typicality_band is not None
    assert plain.authorship.fidelity_conformal_pvalue is not None
    guarded = _score(state, sub, cfg, leave_out=bq.guard_mask())
    assert guarded.typicality_band is None
    assert guarded.authorship.fidelity_conformal_pvalue is None


def test_leave_out_keeps_the_habit_out_of_the_listed_differences():
    state = _state()
    sub = _submission(state)
    codes = lambda r: {  # noqa: E731
        f.code
        for f in [*r.interference.constructive_features, *r.interference.destructive_features]
    }
    assert "block_quote_rate" in codes(_score(state, sub))
    assert "block_quote_rate" not in codes(_score(state, sub, leave_out=bq.guard_mask()))


@pytest.mark.parametrize("mode", ["off", "shadow", "on"])
def test_leave_out_none_is_byte_identical(mode):
    """No guard, or one that marks nothing this score compares, is the path
    with no guard at all, field for field, whatever OPPORTUNITY_MASK says."""
    state = _state()
    sub = _submission(state)
    cfg = ScoringConfig(opportunity_mask=mode)
    base = dataclasses.asdict(_score(state, sub, cfg, unmeasured_mask=_mask(_THAT)))
    assert base["quote_guard_applied"] is False
    _same(
        dataclasses.asdict(_score(state, sub, cfg, unmeasured_mask=_mask(_THAT), leave_out=None)),
        base,
    )
    for nothing in (np.zeros(FEATURE_DIM, dtype=bool), np.ones(5, dtype=bool)):
        _same(
            dataclasses.asdict(
                _score(state, sub, cfg, unmeasured_mask=_mask(_THAT), leave_out=nothing)
            ),
            base,
        )

    # A student whose past papers never show a block quote: the habit is not
    # compared at all (zero baseline), so the guard has nothing to leave out.
    never = _state(bq_values=(0.0,) * 6)
    sub = _submission(never)
    _same(
        dataclasses.asdict(_score(never, sub, cfg, leave_out=bq.guard_mask())),
        dataclasses.asdict(_score(never, sub, cfg)),
    )

    # A habit the selected weights mute: leaving it out would only shrink the
    # count, so the guard leaves it where it is.
    weights = _adaptive_weights()
    weights[_BQ] = 0.0
    _same(
        dataclasses.asdict(
            _score(state, sub, cfg, adaptive_weights=weights, leave_out=bq.guard_mask())
        ),
        dataclasses.asdict(_score(state, sub, cfg, adaptive_weights=weights)),
    )


def test_with_the_opportunity_mask_on_the_union_is_left_out():
    state = _state()
    sub = _submission(state)
    on = ScoringConfig(opportunity_mask="on")
    both = _score(state, sub, on, unmeasured_mask=_mask(_THAT), leave_out=bq.guard_mask())
    union = _score(state, sub, on, unmeasured_mask=_mask(_THAT, _BQ))
    assert both.opportunity_mask_applied is True and both.quote_guard_applied is True
    assert both.unmeasured_features == [
        c for c in ALL_FEATURE_CODES if c in ("that_which_ratio", "block_quote_rate")
    ]
    _same(
        _asdict_without(both, "quote_guard_applied"), _asdict_without(union, "quote_guard_applied")
    )


@pytest.mark.parametrize(
    "extra,kwargs",
    [
        ({}, {}),
        ({"characteristic_weights": "on"}, {"impostor_stats": "pool"}),
        (
            {"characteristic_weights": "on", "length_adaptive_weights": True},
            {"impostor_stats": "pool", "adaptive_weights": "adaptive", "n_tokens": 350},
        ),
        ({"identity_axis_enabled": True}, {}),
    ],
)
def test_with_the_opportunity_mask_in_shadow(extra, kwargs):
    """The guard is not a mode: under OPPORTUNITY_MASK=shadow the live score
    leaves out the guard's habit only, and the preview leaves out both,
    because that is what "on" would compare."""
    state = _state()
    sub = _submission(state)
    kw = _kw(kwargs)
    m = bq.guard_mask()
    shadow = _score(
        state,
        sub,
        ScoringConfig(opportunity_mask="shadow", **extra),
        unmeasured_mask=_mask(_THAT),
        leave_out=m,
        **kw,
    )
    guard_only = _score(state, sub, ScoringConfig(**extra), leave_out=m, **kw)
    on_both = _score(
        state,
        sub,
        ScoringConfig(opportunity_mask="on", **extra),
        unmeasured_mask=_mask(_THAT),
        leave_out=m,
        **kw,
    )
    assert shadow.quote_guard_applied is True and shadow.opportunity_mask_applied is False
    assert shadow.opportunity_mode == "shadow"
    assert shadow.unmeasured_features == on_both.unmeasured_features
    assert set(shadow.unmeasured_features) == {"that_which_ratio", "block_quote_rate"}
    report = ("opportunity_mode", "unmeasured_features", "opportunity_deviation_preview")
    _same(_asdict_without(shadow, *report), _asdict_without(guard_only, *report))
    assert shadow.opportunity_deviation_preview == pytest.approx(
        on_both.authorship.deviation_score, rel=1e-12, abs=1e-15
    )
    assert on_both.authorship.deviation_score != guard_only.authorship.deviation_score


# ── The route ────────────────────────────────────────────────────────────────

#: Pasted past papers: two with no block quote, one with an indented one (so
#: the habit is one the student is compared on).
PAST = [
    _paste(_paras()[3:6]),
    _paste(_paras()[4:8]),
    _paste(_paras()[3:5] + [_indented(SECOND)] + _paras()[5:7]),
]


@pytest.fixture
def route_env(monkeypatch, splitter):
    for name in (
        "FEATURE_SET",
        "PARAGRAPH_BREAKS_ENABLED",
        "PAPER_PROFILE_ENABLED",
        "OPPORTUNITY_MASK",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _papers_share_their_text(monkeypatch):
    """The papers here are made from the same sentences. A past paper that is a
    copy of the new one is left out since 2026-12-22 (tested in
    test_teacher_reading_checks.py); these tests are about something else, so
    no paper counts as a copy."""
    monkeypatch.setattr("original.on_file.SAME_PAPER", 1.01)


@pytest.fixture
def spy(monkeypatch):
    """Record what the route hands to score(), and what comes back, per call."""
    calls = []
    real = students_scoring.quantum_score

    def _spy(**kwargs):
        result = real(**kwargs)
        calls.append((kwargs, result))
        return result

    monkeypatch.setattr(students_scoring, "quantum_score", _spy)
    return calls


def _student(client, monkeypatch, name: str) -> tuple[str, str]:
    """A student (and a session for them) whose past papers are pastes, each
    stored with its splitter measurement so the score uses it."""
    token, sid, _ = _login(client, f"Guard Academy {name}", f"{name}@guard.edu")
    monkeypatch.setenv("UPLOAD_ALSO_MEASURE", "matter")
    for i, text in enumerate(PAST):
        r = client.post(
            f"/students/{sid}/baseline",
            json={"text": text, "provenance": "verified", "assignment": f"p{i}"},
        )
        assert r.status_code == 200, r.text[:300]
    monkeypatch.delenv("UPLOAD_ALSO_MEASURE")
    return token, sid


def _staff_score(client, sid, text):
    r = client.post(f"/students/{sid}/score", json={"text": text, "submission_id": "s1"})
    assert r.status_code == 200, r.text[:300]
    return r.json()


def test_route_applies_the_guard_and_hides_it_from_students(
    live_client, store_reset, route_env, spy, monkeypatch
):
    token, sid = _student(live_client, monkeypatch, "applies")
    new = _quoted()  # a tagged .docx with a Quote-style block quote

    body = _staff_score(live_client, sid, new)
    assert body["measurement"]["used"] == "matter"
    assert body["quote_guard_applied"] is True
    assert "block_quote_rate" in body["unmeasured_features"]
    kwargs, result = spy[-1]
    assert np.array_equal(kwargs["leave_out"], bq.guard_mask())
    assert result.quote_guard_applied is True

    # The student's own practice check runs the same guard and never sees it.
    r = live_client.post(
        "/me/work", headers={"Authorization": f"Bearer {token}"}, json={"text": new, "title": "t"}
    )
    assert r.status_code == 200, r.text[:300]
    assert spy[-1][1].quote_guard_applied is True
    assert "quote_guard_applied" not in r.text
    assert "quote_guard_applied" in voice.STAFF_ONLY_KEYS
    assert voice.drop_staff_only({"a": 1, "quote_guard_applied": True}) == {"a": 1}

    # Witness: without the guard the same comparison reads the quote as a
    # change of habit.
    monkeypatch.setattr(bq, "GUARD", False)
    unguarded = _staff_score(live_client, sid, new)
    assert "quote_guard_applied" not in unguarded
    assert spy[-1][0]["leave_out"] is None
    assert unguarded["authorship"]["deviation_score"] != body["authorship"]["deviation_score"]


def test_no_guard_without_a_docx_quote(live_client, store_reset, route_env, spy, monkeypatch):
    _, sid = _student(live_client, monkeypatch, "none")
    body = _staff_score(live_client, sid, _body_only_docx())  # a .docx, no quote
    assert body["measurement"]["used"] == "matter"
    assert "quote_guard_applied" not in body
    assert spy[-1][0]["leave_out"] is None


def test_no_guard_with_the_splitter_off(live_client, store_reset, route_env, spy, monkeypatch):
    _, sid = _student(live_client, monkeypatch, "off")
    monkeypatch.delenv("MATTER_SPLITTER_ENABLED")
    body = _staff_score(live_client, sid, _quoted())
    assert "measurement" not in body and "quote_guard_applied" not in body
    assert spy[-1][0]["leave_out"] is None


def test_a_failing_guard_scores_without_it(
    live_client, store_reset, route_env, spy, monkeypatch, caplog
):
    """Nothing in the guard may take the scoring endpoint down."""
    _, sid = _student(live_client, monkeypatch, "fails")

    def _boom(new_text, past_texts):
        raise RuntimeError("guard broke")

    monkeypatch.setattr(bq, "guard_needed", _boom)
    with caplog.at_level(logging.ERROR, logger=students_scoring.__name__):
        body = _staff_score(live_client, sid, _quoted())
    assert "block-quote guard failed" in caplog.text
    assert "quote_guard_applied" not in body
    assert spy[-1][0]["leave_out"] is None


@pytest.mark.parametrize("guard", [True, False])
def test_a_guarded_score_does_not_store_its_fidelity(
    live_client, store_reset, route_env, spy, monkeypatch, guard
):
    """A fidelity encoded over fewer features must not enter the student's
    calibration set: the rows outlive the comparison."""
    _, sid = _student(live_client, monkeypatch, f"fid{guard}")
    writes = []
    monkeypatch.setattr(get_repository(), "put_fidelity_score", lambda **kw: writes.append(kw))
    monkeypatch.setenv("AMPLITUDE_SCORING_ENABLED", "1")
    monkeypatch.setattr(bq, "GUARD", guard)
    _staff_score(live_client, sid, _quoted())
    result = spy[-1][1]
    assert result.authorship.quantum_fidelity > 0
    assert result.quote_guard_applied is guard
    assert bool(writes) is not guard


# ── Audit lines: the opportunity mask's count is its own ─────────────────────


def _lines(caplog, prefix):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(prefix)]


@pytest.mark.parametrize("mode", ["shadow", "on"])
@pytest.mark.parametrize(
    "case,opp_marks,guard,n_unmeasured,listed",
    [
        ("guardonly", (), True, 0, ("block_quote_rate",)),
        ("opponly", ("that_which_ratio",), False, 1, ("that_which_ratio",)),
        ("both", ("that_which_ratio",), True, 1, ("that_which_ratio", "block_quote_rate")),
    ],
)
def test_the_guard_has_its_own_audit_line(
    live_client,
    store_reset,
    route_env,
    spy,
    monkeypatch,
    caplog,
    mode,
    case,
    opp_marks,
    guard,
    n_unmeasured,
    listed,
):
    """The opportunity_mask line counts the opportunity mask's own features
    only (a shadow soak reads it), and a guard that applied logs its own
    line; unmeasured_features lists every feature left out."""
    from original.features import opportunity

    _, sid = _student(live_client, monkeypatch, f"{case}{mode}")
    monkeypatch.setenv("OPPORTUNITY_MASK", mode)
    marks = _mask(*(_IDX[c] for c in opp_marks))
    monkeypatch.setattr(opportunity, "unmeasured_mask", lambda _text: marks)
    monkeypatch.setattr(bq, "GUARD", guard)
    with caplog.at_level(logging.INFO, logger=students_scoring.__name__):
        _staff_score(live_client, sid, _quoted())

    result = spy[-1][1]
    assert result.quote_guard_applied is guard
    assert result.unmeasured_features == [c for c in ALL_FEATURE_CODES if c in listed]
    assert result.opportunity_mask_applied is (mode == "on" and n_unmeasured > 0)
    (opp,) = _lines(caplog, "opportunity_mask ")
    assert opp.startswith(f"opportunity_mask mode={mode} n_unmeasured={n_unmeasured} ")
    assert opp.endswith("deviation_preview=None") is (mode == "on" or n_unmeasured == 0)
    guard_lines = _lines(caplog, "block_quote_guard ")
    assert len(guard_lines) == int(guard)
    for line in guard_lines:
        assert line.startswith("block_quote_guard applied=1 measurement=matter source=staff ")
        assert sid not in line and "Who shall separate" not in line


def test_the_opportunity_count_is_zero_for_a_mask_of_the_wrong_shape():
    """``score()`` abstains on a route mask of the wrong shape, so the audit
    count is 0 for it, never an IndexError (a guarded feature can still be
    listed in ``unmeasured_features``)."""
    result = SimpleNamespace(unmeasured_features=["block_quote_rate", "that_which_ratio"])
    count = students_scoring._opportunity_count
    full = np.zeros(FEATURE_DIM, dtype=bool)
    full[ALL_FEATURE_CODES.index("that_which_ratio")] = True
    assert count(result, full) == 1
    assert count(result, None) == 0
    for wrong in (full[:3], np.zeros((2, FEATURE_DIM), dtype=bool), np.ones(FEATURE_DIM + 1, bool)):
        assert count(result, wrong) == 0
