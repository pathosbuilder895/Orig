"""
LENGTH_MATCHED_SUBMISSION production-wiring test (students_scoring.py).

score() only compares a long paper through its pieces when the route builds
the piece mean and hands it over. If that hand-off is dropped the flag goes
quietly inert with a green suite. These tests drive the real HTTP endpoint
and watch what reaches score().
"""

import logging

import numpy as np
import pytest
from fastapi.testclient import TestClient

import run  # repo-root launcher
from original import principal as pr
from original.features.pipeline import feature_vector
from original.quantum.length_match import LengthMatchedSubmission
from original.quantum.state import BaselineSample, StudentState
from original.repository import get_repository
from original.routers import students_scoring

app = run.load_legacy_demo_app()
client = TestClient(app)

_SID = "lens:scored_student"

_SENTENCES = [
    "The harvest came late this year, and the farmers who had waited grew uneasy.",
    "Rain fell for nine days, which nobody in the valley had expected.",
    "However, the mill kept turning because the river ran high.",
    "Prices rose in town, so the bakers closed early and went home.",
    "Children stayed indoors and read whatever books the school had lent them.",
    "The road that follows the river flooded twice before the week was out.",
    "Nobody could say whether the wheat would be worth cutting at all.",
    "Old men remembered a worse season, although they disagreed about the year.",
]


def _prose(n_words: int, offset: int) -> str:
    words: list[str] = []
    i = offset
    while len(words) < n_words:
        words += _SENTENCES[i % len(_SENTENCES)].split()
        i += 3
    return " ".join(words[:n_words])


_PAST_WORDS = 160
_TEXT = _prose(4 * _PAST_WORDS, 1)  # the new paper: four times the past ones


def _auth(token: str):
    return {"Authorization": f"Bearer {token}"}


def _tenant(past_words):
    client.post(
        "/tenants",
        json={"tenant_id": "lens", "name": "Long Paper Seminary", "environment": "pilot"},
    )
    state = StudentState(student_id=_SID)
    for i, n in enumerate(past_words):
        text = _prose(n, i)
        state.add_sample(
            BaselineSample(
                text=text,
                vector=np.asarray(feature_vector(text)),
                provenance="instructor_verified",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    get_repository().put(state)
    return pr.mint_principal_token("prof_lens", "professor", "lens")


@pytest.fixture(autouse=True)
def _papers_share_their_text(monkeypatch):
    """The papers here are made from the same sentences. A past paper that is a
    copy of the new one is left out since 2026-12-22 (tested in
    test_teacher_reading_checks.py); these tests are about something else, so
    no paper counts as a copy."""
    monkeypatch.setattr("original.on_file.SAME_PAPER", 1.01)


@pytest.fixture
def lens_tenant():
    return _tenant([_PAST_WORDS] * 4)


@pytest.fixture
def spy(monkeypatch):
    """Record what the route hands to score(), and what comes back."""
    seen = {}
    real = students_scoring.quantum_score

    def _spy(**kwargs):
        seen["kwargs"] = kwargs
        seen["result"] = real(**kwargs)
        return seen["result"]

    monkeypatch.setattr(students_scoring, "quantum_score", _spy)
    return seen


_AUDIT = (
    "length_match_submission_applied",
    "length_match_submission_mode",
    "length_match_submission_pieces",
    "length_match_submission_deviation_preview",
    "length_match_submission_action_preview",
)


def _without_audit(body):
    return {k: v for k, v in body.items() if k not in _AUDIT}


def _post(token, text=_TEXT):
    r = client.post(f"/students/{_SID}/score", json={"text": text}, headers=_auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _lines(caplog):
    return [
        r.getMessage() for r in caplog.records if "length_match_submission mode=" in r.getMessage()
    ]


def test_flag_off_builds_nothing_and_adds_no_key(lens_tenant, spy, monkeypatch, caplog):
    monkeypatch.delenv("LENGTH_MATCHED_SUBMISSION", raising=False)
    with caplog.at_level(logging.INFO, logger=students_scoring.__name__):
        body = _post(lens_tenant)
    assert spy["kwargs"]["length_matched_submission"] is None
    assert spy["result"].length_match_submission_mode is None
    assert not _lines(caplog)
    assert not set(_AUDIT) & set(body)  # absent from the JSON, not null


def test_shadow_hands_the_pieces_to_score_and_logs_it(lens_tenant, spy, monkeypatch, caplog):
    monkeypatch.delenv("LENGTH_MATCHED_SUBMISSION", raising=False)
    off = _post(lens_tenant)
    monkeypatch.setenv("LENGTH_MATCHED_SUBMISSION", "shadow")
    with caplog.at_level(logging.INFO, logger=students_scoring.__name__):
        shadow = _post(lens_tenant)

    handed = spy["kwargs"]["length_matched_submission"]
    assert isinstance(handed, LengthMatchedSubmission)
    assert handed.pieces == 4
    assert handed.piece_words == _PAST_WORDS
    lines = _lines(caplog)
    assert len(lines) == 1
    assert lines[0].startswith(
        f"length_match_submission mode=shadow source=staff pieces=4 piece_words={_PAST_WORDS} "
    )
    assert f" body_words={4 * _PAST_WORDS} " in lines[0]
    assert _SID not in lines[0]  # counts only, never a student id
    assert shadow["length_match_submission_mode"] == "shadow"
    assert shadow["length_match_submission_pieces"] == 4
    assert shadow["length_match_submission_deviation_preview"] is not None
    assert "length_match_submission_applied" not in shadow  # false: left out
    assert _without_audit(shadow) == off


def test_on_changes_the_score_through_the_route(lens_tenant, spy, monkeypatch):
    monkeypatch.setenv("LENGTH_MATCHED_SUBMISSION", "shadow")
    shadow = _post(lens_tenant)
    monkeypatch.setenv("LENGTH_MATCHED_SUBMISSION", "on")
    on = _post(lens_tenant)
    assert spy["result"].length_match_submission_applied is True
    assert on["length_match_submission_applied"] is True
    assert on["authorship"]["deviation_score"] != shadow["authorship"]["deviation_score"]
    assert (
        on["authorship"]["deviation_score"] == shadow["length_match_submission_deviation_preview"]
    )
    assert on["recommendation"]["action"] == shadow["length_match_submission_action_preview"]
    stored = get_repository().get(_SID)
    assert stored.sample_count == 4


def test_a_paper_under_twice_the_past_ones_is_exactly_off(lens_tenant, spy, monkeypatch, caplog):
    short = _prose(_PAST_WORDS + 20, 2)
    monkeypatch.delenv("LENGTH_MATCHED_SUBMISSION", raising=False)
    off = _post(lens_tenant, short)
    monkeypatch.setenv("LENGTH_MATCHED_SUBMISSION", "on")
    with caplog.at_level(logging.INFO, logger=students_scoring.__name__):
        on = _post(lens_tenant, short)
    assert spy["kwargs"]["length_matched_submission"] is None
    assert _lines(caplog)[0].startswith(
        "length_match_submission mode=on source=staff pieces=0 piece_words=0 "
    )
    assert on == off


def test_a_past_paper_twice_this_ones_length_abstains_whatever_the_other_flag(spy, monkeypatch):
    """The length-matched baseline's case: the submission match never applies
    to it, with LENGTH_MATCHED_BASELINE off or on."""
    token = _tenant([_PAST_WORDS] * 3 + [10 * _PAST_WORDS])
    for baseline in ("off", "on"):
        monkeypatch.setenv("LENGTH_MATCHED_BASELINE", baseline)
        monkeypatch.setenv("LENGTH_MATCHED_SUBMISSION", "on")
        _post(token)
        assert spy["kwargs"]["length_matched_submission"] is None
        assert spy["result"].length_match_submission_applied is False


def test_a_failing_build_falls_back_to_flag_off(lens_tenant, spy, monkeypatch, caplog):
    from original.quantum import length_match

    monkeypatch.delenv("LENGTH_MATCHED_SUBMISSION", raising=False)
    off = _post(lens_tenant)

    def _boom(*_a, **_k):
        raise RuntimeError("extractor broke")

    monkeypatch.setattr(length_match, "build_length_matched_submission", _boom)
    monkeypatch.setenv("LENGTH_MATCHED_SUBMISSION", "on")
    with caplog.at_level(logging.ERROR, logger=students_scoring.__name__):
        on = _post(lens_tenant)
    assert spy["kwargs"]["length_matched_submission"] is None
    assert "length-matched submission failed" in caplog.text
    assert on == off


@pytest.mark.parametrize("mode,expect_write", [("off", True), ("shadow", True), ("on", False)])
def test_on_does_not_store_a_piece_mean_fidelity(lens_tenant, spy, monkeypatch, mode, expect_write):
    writes = []
    repo = get_repository()
    monkeypatch.setattr(repo, "put_fidelity_score", lambda **kw: writes.append(kw))
    monkeypatch.setenv("AMPLITUDE_SCORING_ENABLED", "1")
    monkeypatch.setenv("LENGTH_MATCHED_SUBMISSION", mode)
    _post(lens_tenant)
    assert spy["result"].authorship.quantum_fidelity > 0
    assert bool(writes) is expect_write
