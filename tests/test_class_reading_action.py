"""CLASS_READING_ACTION: the class reading may move the recommended action.

Off by default (unset, or any value but exactly ``on``): nothing changes and the
response is byte-identical. ``on``: with a real class reading, the rule in
``original/class_reading.py`` raises ``no_action``/``monitor`` to
``schedule_conversation`` or lowers ``schedule_conversation`` to ``monitor``; it never
touches ``escalate`` or a catastrophic-drift escalation, and never a student session.
"""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import pytest

from original import class_reading as cr
from original.routers import students_scoring as ss
from tests.test_classmates import _approve, _canon, _papers, _score

LOW, HIGH = cr.lines_for(cr.MIN_CLASSMATES)
LESS_LIKE, LIKE, BETWEEN = LOW - 1.0, HIGH + 1.0, (LOW + HIGH) / 2


# ── the pure rule ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw,want",
    [
        (None, "off"),
        ("off", "off"),
        ("on", "on"),
        ("ON", "off"),
        (" on", "off"),
        ("1", "off"),
        ("shadow", "off"),
        ("", "off"),
    ],
)
def test_switch_is_on_only_for_exactly_on(monkeypatch, raw, want):
    if raw is None:
        monkeypatch.delenv(cr.ACTION_FLAG, raising=False)
    else:
        monkeypatch.setenv(cr.ACTION_FLAG, raw)
    assert cr.action_mode() == want


def test_placeholder_rule_is_the_verdict():
    assert cr.ACTION_RULE == "verdict" and cr.ACTION_LINE is None and cr.ACTION_K == 0.0


def test_verdict_rule_follows_the_two_lines():
    n, w = cr.MIN_CLASSMATES, cr.LINE_WORDS[0]
    assert cr.action_rule(LESS_LIKE, n, w, 0.0) is True
    assert cr.action_rule(LIKE, n, w, 0.0) is False
    assert cr.action_rule(BETWEEN, n, w, 0.0) is False  # can't tell is not flagged


def test_line_rule(monkeypatch):
    monkeypatch.setattr(cr, "ACTION_RULE", "line")
    assert cr.action_rule(0.0, 8, 500, 0.0) is None  # no line set yet: no opinion
    monkeypatch.setattr(cr, "ACTION_LINE", 1.0)
    monkeypatch.setattr(cr, "ACTION_K", 0.5)
    assert cr.action_rule(1.2, 8, 500, 1.0) is True  # 1.2 - 0.5 < 1.0
    assert cr.action_rule(1.2, 8, 500, 0.0) is False
    assert cr.action_rule(1.0, 8, 500, 0.0) is False  # on the line is not below it


def test_unknown_rule_is_an_error(monkeypatch):
    monkeypatch.setattr(cr, "ACTION_RULE", "nope")
    with pytest.raises(ValueError):
        cr.action_rule(0.0, 8, 500, 0.0)


@pytest.mark.parametrize(
    "action,flagged,catastrophic,want",
    [
        ("no_action", True, False, "schedule_conversation"),
        ("monitor", True, False, "schedule_conversation"),
        ("schedule_conversation", True, False, "schedule_conversation"),
        ("escalate", True, False, "escalate"),
        ("schedule_conversation", False, False, "monitor"),
        ("monitor", False, False, "monitor"),
        ("no_action", False, False, "no_action"),
        ("escalate", False, False, "escalate"),
        ("monitor", None, False, "monitor"),
        ("schedule_conversation", None, False, "schedule_conversation"),
        ("escalate", False, True, "escalate"),
        ("schedule_conversation", False, True, "schedule_conversation"),
        ("monitor", True, True, "monitor"),
    ],
)
def test_move_action(action, flagged, catastrophic, want):
    assert cr.move_action(action, flagged, catastrophic) == want


def _ready(classmates=cr.MIN_CLASSMATES, held=False):
    reading = "cant_tell" if held else "like"
    return {
        "status": "ready",
        "reading": reading,
        "summary": cr.SUMMARIES["held" if held else reading],
        "classmates": classmates,
    }


def test_action_for_needs_a_real_reading():
    assert cr.action_for(cr.inconclusive("few", 5), None, None, "monitor", 0.0, False) is None
    assert cr.action_for(_ready(), None, 500, "monitor", 0.0, False) is None
    up = cr.action_for(_ready(), LESS_LIKE, 500, "monitor", 0.0, False)
    assert up == {
        "rule": "verdict",
        "from": "monitor",
        "to": "schedule_conversation",
        "applied": True,
    }
    still = cr.action_for(_ready(), BETWEEN, 500, "monitor", 0.0, False)
    assert still == {"rule": "verdict", "from": "monitor", "to": "monitor", "applied": False}
    down = cr.action_for(_ready(), BETWEEN, 500, "schedule_conversation", 0.0, False)
    assert down["to"] == "monitor" and down["applied"]  # can't tell lowers it too
    kept = cr.action_for(_ready(), BETWEEN, 500, "escalate", 0.0, False)
    assert kept["to"] == "escalate" and not kept["applied"]
    drift = cr.action_for(_ready(), BETWEEN, 500, "schedule_conversation", 0.0, True)
    assert drift["to"] == "schedule_conversation"
    few = cr.action_for(cr.inconclusive("few", 7), LESS_LIKE, 500, "monitor", 0.0, False)
    assert few is None  # fewer than 8 classmates change nothing
    # Held back because the assignment moved the class: no opinion, nothing moves.
    held = cr.action_for(_ready(held=True), LESS_LIKE, 500, "no_action", 0.0, False)
    assert held["applied"] is False and held["to"] == "no_action"
    # Words missing: the lines' own default length.
    assert cr.action_for(_ready(), LESS_LIKE, None, "no_action", 0.0, False)["applied"]


def test_observe_for_still_returns_the_block_and_total(monkeypatch):
    monkeypatch.setattr(cr, "observe", lambda **k: ({"status": "x"}, 1.5, 400.0))
    assert cr.observe_for(a=1) == ({"status": "x"}, 1.5)


# ── the route ────────────────────────────────────────────────────────────────


@pytest.fixture
def route(live_client, store_reset, monkeypatch):
    """One student with three past papers; the class reading and the score's action
    are forced so the action change can be read exactly."""
    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.delenv(cr.FLAG, raising=False)
    monkeypatch.delenv(cr.ACTION_FLAG, raising=False)
    _approve(live_client, "cra_alice", _papers("mill", 3))
    new = _papers("mill", 1, offset=5000)[0]
    forced = SimpleNamespace(
        action=None,
        catastrophic=False,
        block=_ready(),
        total=LESS_LIKE,
        words=500.0,
        calls=0,
        emails=[],
        fail=False,
    )
    real = ss.quantum_score

    def score(**kw):
        result = real(**kw)
        if forced.action is not None:
            result.recommendation = dataclasses.replace(result.recommendation, action=forced.action)
        result.catastrophic_drift = forced.catastrophic
        return result

    def observe(**kw):
        forced.calls += 1
        if forced.fail:
            raise RuntimeError("boom")
        return dict(forced.block), forced.total, forced.words

    monkeypatch.setattr(ss, "quantum_score", score)
    monkeypatch.setattr(cr, "observe", observe)
    monkeypatch.setattr(
        ss,
        "_send_notification_email",
        lambda student_name, action, score: forced.emails.append(action),
    )

    def call(n=1, **headers):
        r = _score(live_client, "cra_alice", new, n, headers=headers or None)
        assert r.status_code == 200, r.text[:300]
        return r.json()

    return call, forced, monkeypatch


def test_off_is_byte_identical(route):
    call, forced, mp = route
    forced.action = "monitor"
    unset = call()
    for raw in ("off", "ON", "1", "shadow", ""):
        mp.setenv(cr.ACTION_FLAG, raw)
        assert _canon(call()) == _canon(unset), raw
    assert "class_reading_action" not in unset["recommendation"]
    assert unset["recommendation"]["action"] == "monitor"


def test_on_moves_the_action_up(route):
    call, forced, mp = route
    mp.setenv(cr.ACTION_FLAG, "on")
    for before in ("no_action", "monitor"):
        forced.action, forced.emails[:] = before, []
        forced.calls = 0
        body = call()
        assert body["recommendation"]["action"] == "schedule_conversation"
        assert body["recommendation"]["class_reading_action"] == {
            "rule": "verdict",
            "from": before,
            "to": "schedule_conversation",
            "applied": True,
        }
        # Computed once, and the notification sees the final action.
        assert forced.calls == 1
        assert forced.emails == ["schedule_conversation"]
        # The evidence block is the same as ever.
        assert body["evidence"][cr.EVIDENCE_KEY] == forced.block


def test_on_moves_the_action_down(route):
    call, forced, mp = route
    mp.setenv(cr.ACTION_FLAG, "on")
    forced.action, forced.total = "schedule_conversation", LIKE
    body = call()
    assert body["recommendation"]["action"] == "monitor"
    assert body["recommendation"]["class_reading_action"]["applied"] is True
    assert forced.emails == []


def test_on_never_touches_escalate_or_catastrophic_drift(route):
    call, forced, mp = route
    mp.setenv(cr.ACTION_FLAG, "on")
    forced.action, forced.total = "escalate", LIKE
    body = call()
    assert body["recommendation"]["action"] == "escalate"
    assert body["recommendation"]["class_reading_action"] == {
        "rule": "verdict",
        "from": "escalate",
        "to": "escalate",
        "applied": False,
    }
    forced.action, forced.catastrophic = "schedule_conversation", True
    assert call()["recommendation"]["action"] == "schedule_conversation"


def test_on_without_enough_classmates_changes_nothing(route):
    call, forced, mp = route
    forced.action = "monitor"
    off = call()
    mp.setenv(cr.ACTION_FLAG, "on")
    forced.block, forced.total, forced.words = cr.inconclusive("few", 5), None, None
    body = call()
    assert body["recommendation"] == off["recommendation"]
    assert "class_reading_action" not in body["recommendation"]


def test_on_runs_without_evidence_and_does_nothing_with_class_reading_off(route):
    call, forced, mp = route
    forced.action = "monitor"
    mp.setenv(cr.ACTION_FLAG, "on")
    mp.setenv("EVIDENCE_PASSAGES_ENABLED", "0")
    body = call()
    assert body["evidence"] is None
    assert body["recommendation"]["action"] == "schedule_conversation"

    mp.setenv(cr.FLAG, "off")
    forced.calls = 0
    body = call()
    assert forced.calls == 0 and body["recommendation"]["action"] == "monitor"
    assert "class_reading_action" not in body["recommendation"]


def test_on_with_class_reading_shadow_moves_the_action_and_attaches_no_block(route):
    call, forced, mp = route
    forced.action = "monitor"
    mp.setenv(cr.ACTION_FLAG, "on")
    mp.setenv(cr.FLAG, "shadow")
    body = call()
    assert body["recommendation"]["action"] == "schedule_conversation"
    assert cr.EVIDENCE_KEY not in (body["evidence"] or {})


def test_a_failed_reading_under_on_changes_nothing(route):
    call, forced, mp = route
    forced.action, forced.fail = "monitor", True
    mp.setenv(cr.ACTION_FLAG, "on")
    body = call()
    assert body["recommendation"]["action"] == "monitor"
    assert "class_reading_action" not in body["recommendation"]
    assert cr.EVIDENCE_KEY not in body["evidence"]


def test_student_sessions_and_in_process_callers_never_get_it(monkeypatch):
    monkeypatch.setenv(cr.ACTION_FLAG, "on")
    monkeypatch.setattr(cr, "observe", lambda **k: pytest.fail("must not run"))
    result = SimpleNamespace(
        recommendation=SimpleNamespace(action="monitor"),
        catastrophic_drift=False,
        authorship=SimpleNamespace(deviation_score=0.0),
    )
    req = SimpleNamespace(text="t", assignment="")
    student = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="student")))
    for request in (None, student):
        got = ss._class_reading_action(
            result, request, req, lambda: pytest.fail("no view"), None, None, [], lambda: []
        )
        assert got is None and result.recommendation.action == "monitor"


def test_record_is_json(route):
    call, forced, mp = route
    mp.setenv(cr.ACTION_FLAG, "on")
    forced.action = "no_action"
    json.dumps(call()["recommendation"]["class_reading_action"])


def test_rule_name_is_checked_at_import():
    assert cr.check_rule("verdict") == "verdict" and cr.check_rule("line") == "line"
    with pytest.raises(ValueError):
        cr.check_rule("nope")


def test_a_failure_while_deciding_leaves_the_action_alone(route, caplog):
    call, forced, mp = route
    forced.action = "monitor"
    mp.setenv(cr.ACTION_FLAG, "on")
    mp.setattr(cr, "action_for", lambda *a, **k: 1 / 0)
    with caplog.at_level("WARNING"):
        body = call()
    assert body["recommendation"]["action"] == "monitor"
    assert "class_reading_action" not in body["recommendation"]
    assert body["evidence"][cr.EVIDENCE_KEY] == forced.block
    line = next(m for m in caplog.messages if m.startswith("class reading action failed"))
    assert "ZeroDivisionError" in line


# ── a real reading, no faked class ──────────────────────────────────────────

_COMMON = (
    "the of and to a in that it is was for on with as be at by this had not but from "
    "they his her she he we you all were when there can an which their said if do will "
    "each about how up out them then many some so these would other into has more two "
    "like him see time could no make than first been its who now people my made over "
    "did down only way find use may water long little very after words called just "
    "where most know get through back much before go good new write our used me man "
    "too any day same right look think also around another came come work three word "
    "must because does part even place well such here take why things help put years "
    "different away again off went old number great tell men say small every found "
    "still between name should home big give air line set own under read last never "
    "us left end along while might next sound below saw something thought both few "
    "those always looked show large often together asked house world going want school"
).split()


def _writer_papers(seed: int, k: int, words: int = 360) -> list[str]:
    """Made-up prose: each writer has their own favourite words, sentence length and
    punctuation, drawn from a fixed seed so the test is the same every run."""
    import random

    rng = random.Random(seed)
    favourites = rng.sample(_COMMON, 25)
    length = rng.randint(8, 22)
    comma = rng.random() * 0.25
    papers = []
    for _ in range(k):
        out, sentence = [], []
        while len(out) < words:
            pool = favourites if rng.random() < 0.45 else _COMMON
            sentence.append(rng.choice(pool))
            if rng.random() < comma:
                sentence[-1] += ","
            if len(sentence) >= max(3, int(rng.gauss(length, 3))):
                sentence[0] = sentence[0].capitalize()
                sentence[-1] = sentence[-1].rstrip(",") + rng.choice([".", ".", ".", "?", ";"])
                out += sentence
                sentence = []
        papers.append(" ".join(out).rstrip(";") + ".")
    return papers


def test_on_with_a_real_class_reading(live_client, store_reset, monkeypatch):
    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.delenv(cr.FLAG, raising=False)
    monkeypatch.delenv(cr.ACTION_FLAG, raising=False)
    mine = _writer_papers(1, 4)
    _approve(live_client, "crr_me", mine[:3])
    for i in range(cr.MIN_CLASSMATES):
        _approve(live_client, f"crr_mate{i}", _writer_papers(100 + i, 2))

    def score(n):
        r = _score(live_client, "crr_me", mine[3], n)
        assert r.status_code == 200, r.text[:300]
        return r.json()

    off = score(1)
    block = off["evidence"][cr.EVIDENCE_KEY]
    assert block["status"] == "ready" and block["classmates"] == cr.MIN_CLASSMATES
    assert "class_reading_action" not in off["recommendation"]

    monkeypatch.setenv(cr.ACTION_FLAG, "on")
    on = score(2)
    assert on["evidence"][cr.EVIDENCE_KEY] == block
    flagged = {"less_like": True, "like": False}.get(block["reading"])
    before = off["recommendation"]["action"]
    after = cr.move_action(before, flagged, False)
    assert on["recommendation"]["class_reading_action"] == {
        "rule": "verdict",
        "from": before,
        "to": after,
        "applied": after != before,
    }
    assert on["recommendation"]["action"] == after


def test_a_held_reading_stays_held_with_the_switch_wording():
    block = {**_ready(held=True), "summary": cr.SUMMARIES["held"] + cr.NOT_A_CLEARANCE}
    out = cr.action_for(block, LESS_LIKE, 500, "monitor", 0.0, False)
    assert out["to"] == "monitor" and not out["applied"]


def test_the_cant_tell_summary_is_unchanged_with_the_switch_off():
    assert cr.SUMMARIES["cant_tell"] == (
        "Set against the class, this paper sits in between, so Original can’t tell."
    )
