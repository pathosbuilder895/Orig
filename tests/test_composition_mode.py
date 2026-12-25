"""How a paper was made (original/composition_mode.py): report-only.

The teacher's answer (voice-typed, checker, feedback, AI rewrite, translated)
can add a Can't-tell reason and ``evidence.composition``; it never moves the
score, the action or anything else in the response.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from original import composition_mode as cm
from original import evidence as ev
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM

CORPUS = Path(__file__).resolve().parents[1] / "validation" / "public_authors" / "corpus"


def test_every_listed_habit_is_a_real_habit_and_modes_are_closed():
    known = set(ALL_FEATURE_CODES)
    for mode, spec in cm.MODES.items():
        for code in (*spec["set_by_tool"], *spec["changed"]):
            assert code in known, (mode, code)
        assert len(set(spec["set_by_tool"])) == len(spec["set_by_tool"])
        assert not set(spec["set_by_tool"]) & set(spec["changed"]), mode
    assert cm.CHOICES[0] == "typed" and set(cm.CHOICES[1:]) == set(cm.MODES)
    # The request schema offers exactly these answers.
    from original.schemas import ScoreSubmissionRequest

    allowed = set(ScoreSubmissionRequest.model_fields["how_made"].annotation.__args__)
    assert allowed == {"", *cm.CHOICES}


@pytest.mark.parametrize("mode", [None, "", "typed", "nonsense", "DICTATION"])
def test_typed_or_unknown_adds_nothing(mode):
    assert cm.cant_tell_trigger(mode) is None
    assert cm.evidence_block(mode) is None


@pytest.mark.parametrize("mode", ["dictated", "ai_rewritten", "translated"])
def test_modes_the_research_calls_near_guessing_read_cant_tell(mode):
    trig = cm.cant_tell_trigger(mode)
    assert trig and trig["code"] == "composition" and trig["reason"] and trig["help"]
    # Like with like: past papers made the same way lift the trigger, not the note.
    assert cm.cant_tell_trigger(mode, matches_past=True) is None
    block = cm.evidence_block(mode, matches_past=True)
    assert block["mode"] == mode and block["matches_past"] and "both sides" in block["note"]


@pytest.mark.parametrize("mode", ["grammar_checked", "revised_with_feedback"])
def test_light_help_gets_a_note_not_cant_tell(mode):
    assert cm.cant_tell_trigger(mode) is None
    block = cm.evidence_block(mode)
    assert block["set_by_tool"] and "comma_splice_rate" in block["set_by_tool"]


def test_dictation_lists_the_habits_voice_typing_sets():
    tool = set(cm.MODES["dictated"]["set_by_tool"])
    assert {"dash_rate", "semicolon_colon_rate", "quote_rate", "avg_paragraph_length"} <= tool
    # Sentence length is changed by speaking, not set by the tool.
    assert "mean_sentence_length" not in tool


def test_teacher_words_carry_no_percentage_or_accusation():
    banned = re.compile(r"\bAI detect|cheat|percent|%|misconduct|accura", re.IGNORECASE)
    for spec in cm.MODES.values():
        for t in (spec["reason"], spec["help"], spec["label"]):
            assert not banned.search(t), t
            assert "\u2014" not in t and "\u2015" not in t


def _past(n=3):
    return [[0.4 + 0.2 * k / (n - 1)] * FEATURE_DIM for k in range(n)]


def test_the_reading_lists_it_last_and_keeps_the_band():
    detail = ev.range_detail([0.5] * FEATURE_DIM, _past())
    base = ev.preliminary_score(0.3, "no_action", inconclusive=False, range_info=detail)
    p = ev.preliminary_score(
        0.3,
        "no_action",
        inconclusive=False,
        range_info=detail,
        paper_words=120,
        composition={"mode": "dictated", "matches_past": False},
    )
    assert [c["code"] for c in p["cant_tell"]] == ["short_paper", "composition"]
    assert p["verdict"] == "inconclusive"
    assert p["score"] == base["score"] and p["band"] == base["band"]


def test_route_wiring_is_staff_only(monkeypatch):
    from original.routers import students_scoring as ss

    result = SimpleNamespace(
        baseline_confidence=SimpleNamespace(authenticated_count=3, effective_sample_count=3.0),
        authorship=SimpleNamespace(deviation_score=0.3),
        recommendation=SimpleNamespace(action="no_action"),
        interference=SimpleNamespace(destructive_features=[]),
        feature_vector=dict(zip(ALL_FEATURE_CODES, [0.5] * FEATURE_DIM, strict=True)),
        length_match_applied=False,
    )
    state = SimpleNamespace(
        samples=[
            SimpleNamespace(text=None, auth_weight=1.0, vector=v, genre=None) for v in _past()
        ],
        baseline_mean=[0.5] * FEATURE_DIM,
    )
    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "0")
    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "1")
    how = {"mode": "translated", "matches_past": False}
    teacher = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="professor")))
    response = SimpleNamespace(evidence=None, preliminary=None)
    ss._attach_staff_explainability(
        response, teacher, "A paper.", state, result, approved=3, composition=how
    )
    assert response.preliminary.cant_tell[-1].code == "composition"
    student = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="student")))
    response = SimpleNamespace(evidence=None, preliminary=None)
    ss._attach_staff_explainability(
        response, student, "A paper.", state, result, approved=3, composition=how
    )
    assert response.preliminary is None


# ── through the real route ───────────────────────────────────────────────────


def _papers(author, k, n_words=320, offset=0):
    files = sorted(f for f in (CORPUS / author).glob("*.txt") if not f.name.startswith("_"))
    text = " ".join(f.read_text(encoding="utf-8", errors="replace") for f in files)
    words = text.split()
    return [" ".join(words[400 + offset + i * (n_words + 50) :][:n_words]) for i in range(k)]


def _canon(obj):
    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k != "created_at"}
        if isinstance(o, list):
            return [strip(v) for v in o]
        return o

    return json.dumps(strip(obj), sort_keys=True)


@pytest.fixture
def scored(live_client, store_reset, monkeypatch):
    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.setenv("CLASS_READING", "off")
    for i, t in enumerate(_papers("mill", 3)):
        r = live_client.post(
            "/students/hm_mill/baseline",
            json={"text": t, "provenance": "verified", "assignment": f"Week {i}"},
        )
        assert r.status_code == 200, r.text[:300]
    new = _papers("mill", 1, offset=5000)[0]

    def score(**extra):
        r = live_client.post(
            "/students/hm_mill/score", json={"text": new, "submission_id": "hm1", **extra}
        )
        assert r.status_code == 200, r.text[:300]
        return r.json()

    return live_client, score


def test_route_answer_moves_nothing_but_the_reading_and_the_note(scored):
    client, score = scored
    off = score()
    assert "composition" not in (off["evidence"] or {})
    assert _canon(score(how_made="typed")) == _canon(off)  # typed is byte-identical

    on = score(how_made="dictated")
    assert on["authorship"]["deviation_score"] == off["authorship"]["deviation_score"]
    assert on["recommendation"]["action"] == off["recommendation"]["action"]
    assert on["feature_vector"] == off["feature_vector"]
    assert on["evidence"]["composition"]["mode"] == "dictated"
    assert on["preliminary"]["verdict"] == "inconclusive"
    assert on["preliminary"]["cant_tell"][-1]["code"] == "composition"
    # Removing the two report-only additions gives back the typed response.
    on["evidence"].pop("composition")
    for k in ("verdict", "verdict_words", "verdict_reason", "cant_tell", "far_habits"):
        on["preliminary"].pop(k, None)
        off["preliminary"].pop(k, None)
    assert _canon(on) == _canon(off)

    same = score(how_made="dictated", how_made_matches_past=True)
    assert all(c["code"] != "composition" for c in same["preliminary"]["cant_tell"])


def test_route_refuses_an_unknown_answer(scored):
    client, _ = scored
    r = client.post("/students/hm_mill/score", json={"text": "x " * 100, "how_made": "telepathy"})
    assert r.status_code == 422
