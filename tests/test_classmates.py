"""Compared with classmates on the same assignment (CLASSMATE_COMPARISON).

What these pin:
* off by default, and off reads nothing and adds nothing;
* the grouping key (trimmed, spaces collapsed, case ignored) and the floors
  (3 classmates, 3 other approved past papers each, 3 for the student) say
  "can't tell yet", never a reading;
* a habit is "whole class" only when more than half of the classmates it was
  compared for moved the same way, and at least 3 were compared;
* only approved papers count, only the same workspace counts, the paper being
  analysed is never its own classmate;
* the place in the class is a rank, never a percentage;
* staff only (never a student session, never in-process); a failure never fails
  scoring; the score and the action are identical with it on or off;
* the key is in voice.STAFF_ONLY_KEYS; no student id in the log line.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from original import classmates as cm
from original import voice
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "validation" / "public_authors" / "corpus"


def _sample(vec, assignment="", text="t", provenance="verified", weight=1.0):
    from original.quantum.state import BaselineSample

    return BaselineSample(
        text=text, vector=np.asarray(vec, dtype=float), provenance=provenance,
        auth_weight=weight, assignment=assignment,
    )


def _past(rng, base, k=3, spread=0.03):
    return [np.clip(base + spread * rng.standard_normal(FEATURE_DIM), 0.01, 0.99) for _ in range(k)]


SHIFT = ALL_FEATURE_CODES.index("mean_sentence_length")
OWN = ALL_FEATURE_CODES.index("comma_rate") if "comma_rate" in ALL_FEATURE_CODES else 3


def _writer(sid, rng, shift=True, own=False, assignment="Essay 3", k=3):
    base = np.clip(0.5 + 0.1 * rng.standard_normal(FEATURE_DIM), 0.1, 0.9)
    past = _past(rng, base, k)
    paper = base.copy()
    if shift:
        paper[SHIFT] += 0.4  # the whole class wrote longer sentences
    if own:
        paper[OWN] -= 0.4
    samples = [_sample(v, "Week %d" % i, text=f"{sid} {i}") for i, v in enumerate(past)]
    samples.append(_sample(paper, assignment, text=f"{sid} paper"))
    return SimpleNamespace(student_id=sid, samples=samples), paper


def _all_sources(sid, samples):
    return ["student_upload" if x.provenance == "unverified" else "staff_or_supervised" for x in samples]


def _run(rng=None, n=4, assignment="Essay 3", **kw):
    rng = rng or np.random.default_rng(7)
    me, paper = _writer("ws:me", rng, own=True)
    me.samples.pop()  # the paper being analysed is not in their own baseline
    peers = [_writer(f"ws:p{i}", rng)[0] for i in range(n)]
    args = dict(
        student_id="ws:me", samples=me.samples, sources=None, text="new text",
        vector=paper, assignment=assignment, peer_states=peers, sources_of=_all_sources,
    )
    args.update(kw)
    return cm.compare_for(**args)


# ── the module ───────────────────────────────────────────────────────────────


def test_flag_is_off_unless_switched_on(monkeypatch):
    monkeypatch.delenv(cm.FLAG, raising=False)
    assert cm.enabled() is False
    for v in ("0", "off", "", "shadow", "no"):
        monkeypatch.setenv(cm.FLAG, v)
        assert cm.enabled() is False
    for v in ("1", "on", "ON", "true", "yes"):
        monkeypatch.setenv(cm.FLAG, v)
        assert cm.enabled() is True


def test_assignment_key_ignores_case_and_spacing():
    assert cm.assignment_key("  Essay   3 ") == cm.assignment_key("essay 3")
    assert cm.assignment_key("Essay 3") != cm.assignment_key("Essay 3b")
    assert cm.assignment_key(None) == ""


def test_whole_class_shift_is_told_apart_from_the_students_own_change():
    out = _run()
    assert out["status"] == "ready" and out["classmates"] == 4
    by = {h["code"]: h for h in out["habits"]}
    shifted, own = by[ALL_FEATURE_CODES[SHIFT]], by[ALL_FEATURE_CODES[OWN]]
    assert shifted["whole_class"] is True and shifted["direction"] == "higher"
    assert shifted["same_way"] == 4 and shifted["compared"] == 4
    assert own["whole_class"] is False and own["direction"] == "lower" and own["same_way"] == 0
    assert out["whole_class_count"] + out["only_this_student_count"] == out["habits_moved"]
    # Furthest first.
    steps = [h for h in out["habits"]]
    assert steps[0]["code"] in (ALL_FEATURE_CODES[SHIFT], ALL_FEATURE_CODES[OWN])


def test_half_the_class_is_not_most_of_it():
    student = cm.Reading(steps=np.array([2.0]), compared=np.array([True]))
    moved = cm.Reading(steps=np.array([2.0]), compared=np.array([True]))
    still = cm.Reading(steps=np.array([0.0]), compared=np.array([True]))
    other_way = cm.Reading(steps=np.array([-2.0]), compared=np.array([True]))
    import original.constants as c

    codes = c.ALL_FEATURE_CODES
    try:
        c.ALL_FEATURE_CODES = codes[:1]
        assert cm.compare(student, [moved, moved, still, still])["habits"][0]["whole_class"] is False
        assert cm.compare(student, [moved, moved, moved, still])["habits"][0]["whole_class"] is True
        assert cm.compare(student, [moved, other_way, other_way])["habits"][0]["whole_class"] is False
        # Fewer than 3 classmates compared on the habit: never whole class.
        gone = cm.Reading(steps=np.array([0.0]), compared=np.array([False]))
        assert cm.compare(student, [moved, moved, gone])["habits"][0]["whole_class"] is False
    finally:
        c.ALL_FEATURE_CODES = codes


def test_place_is_a_rank_never_a_percentage():
    def r(d):
        return cm.Reading(steps=np.array([d]), compared=np.array([True]))

    assert cm.position(r(1.0), [r(0.5), r(2.0), r(3.0)]) == {"place": 2, "of": 4, "words": "2nd closest of 4"}
    assert cm.position(r(0.1), [r(0.5), r(2.0), r(3.0)])["words"] == "the closest of 4"
    assert cm.position(r(9.0), [r(0.5), r(2.0), r(3.0)])["words"] == "the furthest of 4"
    assert cm.position(r(1.0), [r(0.5), r(2.0)]) is None  # below the floor
    assert [cm.ordinal(i) for i in (1, 2, 3, 4, 11, 12, 13, 21, 22, 101)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "101st"]
    blob = json.dumps(_run())
    assert "%" not in blob and "percent" not in blob.lower()


def test_floors_say_cannot_tell_yet():
    out = _run(n=2)
    assert out["status"] == "inconclusive" and "Not enough classmates yet" in out["reason"]
    assert out["classmates"] == 2 and "habits" not in out and "position" not in out
    assert _run(assignment="  ")["reason"].startswith("This analysis has no assignment name")
    # Assignment names match whatever the case and spacing; a different name finds nobody.
    assert _run(assignment="essay   3")["status"] == "ready"
    assert _run(assignment="Essay 4")["classmates_found"] == 0


def test_student_needs_three_past_papers_besides_this_assignment():
    rng = np.random.default_rng(3)
    me, paper = _writer("ws:me", rng, k=3)  # 3 past + one on "Essay 3"
    me.samples.pop(0)  # now 2 other past papers + the same-assignment one
    out = _run(samples=me.samples, vector=paper)
    assert out["status"] == "inconclusive" and "(they have 2)" in out["reason"]


def test_a_classmate_with_a_thin_baseline_is_found_but_not_compared():
    rng = np.random.default_rng(5)
    peers = [_writer(f"ws:p{i}", rng)[0] for i in range(3)]
    thin, _ = _writer("ws:thin", rng, k=2)
    out = _run(peer_states=peers + [thin])
    assert out["classmates_found"] == 4 and out["classmates"] == 3


def test_only_approved_papers_same_workspace_and_never_the_paper_itself():
    rng = np.random.default_rng(11)
    peers = [_writer(f"ws:p{i}", rng)[0] for i in range(3)]
    other_ws = [_writer(f"other:p{i}", rng)[0] for i in range(5)]
    assert _run(peer_states=peers + other_ws)["classmates"] == 3
    # A classmate whose assignment paper is a self-upload no teacher approved.
    upload, _ = _writer("ws:upl", rng)
    upload.samples[-1].provenance = "unverified"
    out = _run(peer_states=peers + [upload])
    assert out["classmates_found"] == 3
    # With a records lookup that says it was approved, it counts.
    approved = lambda sid, s: ["staff_or_supervised"] * (len(s) - 1) + ["shared_paper"]  # noqa: E731
    assert _run(peer_states=peers + [upload], sources_of=approved)["classmates_found"] == 4
    # The same text as the paper being analysed is never a classmate's paper.
    copy, _ = _writer("ws:copy", rng)
    copy.samples[-1].text = "new text"
    assert _run(peer_states=peers + [copy])["classmates_found"] == 3
    # The student is never their own classmate.
    me_again, _ = _writer("ws:me", rng)
    assert _run(peer_states=peers + [me_again])["classmates_found"] == 3


def test_the_latest_paper_on_the_assignment_is_the_one_read():
    rng = np.random.default_rng(13)
    w, paper = _writer("ws:w", rng)
    w.samples.insert(0, _sample(np.full(FEATURE_DIM, 0.95), "Essay 3", text="old copy"))
    got, past = cm._split(w.samples, [True] * len(w.samples), cm.assignment_key("Essay 3"), "")
    assert np.allclose(got.vector, paper) and len(past) == 3


def test_staff_only_key_is_dropped_from_student_payloads():
    assert cm.EVIDENCE_KEY in voice.STAFF_ONLY_KEYS
    blob = {"evidence": {cm.EVIDENCE_KEY: {"status": "ready"}, "kept": 1}}
    assert voice.drop_staff_only(blob) == {"evidence": {"kept": 1}}


def test_no_classmate_is_ever_named():
    out = _run()
    blob = json.dumps(out)
    assert "ws:p" not in blob and "ws:me" not in blob


# ── the route ────────────────────────────────────────────────────────────────


def _words(text, start, n):
    return " ".join(text.split()[start:start + n])


def _papers(author, k, n_words=320, offset=0):
    files = sorted(f for f in (CORPUS / author).glob("*.txt") if not f.name.startswith("_"))
    text = " ".join(f.read_text(encoding="utf-8", errors="replace") for f in files)
    return [_words(text, 400 + offset + i * (n_words + 50), n_words) for i in range(k)]


def _canon(obj):
    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k != "created_at"}
        if isinstance(o, list):
            return [strip(v) for v in o]
        return o

    return json.dumps(strip(obj), sort_keys=True)


def _approve(client, sid, texts, assignment=""):
    for i, t in enumerate(texts):
        r = client.post(f"/students/{sid}/baseline",
                        json={"text": t, "provenance": "verified", "assignment": assignment or f"Week {i}"})
        assert r.status_code == 200, r.text[:300]


def _score(client, sid, text, n, headers=None):
    r = client.post(f"/students/{sid}/score", headers=headers or {},
                    json={"text": text, "submission_id": f"cm{n}", "assignment": "Essay 3"})
    return r


@pytest.fixture
def klass(live_client, store_reset, monkeypatch):
    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.setenv("CLASS_READING", "off")
    _approve(live_client, "cm_alice", _papers("mill", 3))
    for a in ("newman", "emerson", "douglass"):
        _approve(live_client, f"cm_{a}", _papers(a, 3))
        _approve(live_client, f"cm_{a}", _papers(a, 1, offset=5000), assignment="Essay 3")
    return live_client, _papers("mill", 1, offset=5000)[0]


def test_route_off_on_staff_and_student(klass, monkeypatch, caplog):
    client, new = klass
    monkeypatch.delenv(cm.FLAG, raising=False)
    off = _score(client, "cm_alice", new, 1).json()
    assert cm.EVIDENCE_KEY not in off["evidence"]

    monkeypatch.setenv(cm.FLAG, "on")
    with caplog.at_level("INFO"):
        on = _score(client, "cm_alice", new, 1).json()
    block = on["evidence"][cm.EVIDENCE_KEY]
    assert block["status"] == "ready" and block["classmates"] == 3 and block["assignment"] == "Essay 3"
    assert block["position"]["of"] == 4
    # Report-only: the score and the action do not move.
    assert on["authorship"]["deviation_score"] == off["authorship"]["deviation_score"]
    assert on["recommendation"]["action"] == off["recommendation"]["action"]
    on["evidence"].pop(cm.EVIDENCE_KEY)
    assert _canon(on) == _canon(off)  # nothing else in the response moved
    lines = [m for m in caplog.messages if "classmate_comparison" in m]
    assert lines and "status=ready classmates=3" in lines[0]
    assert not any("cm_" in m for m in lines)

    # A student session never gets it (nor any evidence).
    r = _score(client, "cm_alice", new, 2, headers={"x-demo-role": "student"})
    if r.status_code == 200:
        assert not (r.json().get("evidence") or {}).get(cm.EVIDENCE_KEY)


def test_route_without_evidence_adds_nothing(klass, monkeypatch):
    client, new = klass
    monkeypatch.setenv(cm.FLAG, "on")
    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "0")
    assert _score(client, "cm_alice", new, 3).json()["evidence"] is None


def test_a_failure_never_fails_scoring(klass, monkeypatch):
    client, new = klass
    monkeypatch.setenv(cm.FLAG, "on")
    monkeypatch.setattr(cm, "compare_for", lambda **k: 1 / 0)
    r = _score(client, "cm_alice", new, 4)
    assert r.status_code == 200 and cm.EVIDENCE_KEY not in r.json()["evidence"]


def test_attach_is_staff_only_and_in_process_callers_get_nothing(monkeypatch):
    from original.routers import students_scoring as ss

    monkeypatch.setenv(cm.FLAG, "on")
    called = []
    monkeypatch.setattr(cm, "compare_for", lambda **k: called.append(1) or {"status": "x", "classmates": 0})
    req = SimpleNamespace(text="t", assignment="Essay 3")
    state = SimpleNamespace(samples=[])
    result = np.zeros(FEATURE_DIM)
    for request in (None, SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="student")))):
        resp = SimpleNamespace(evidence={})
        ss._attach_classmates(resp, request, req, "s", state, None, result, lambda: [])
        assert resp.evidence == {}
    assert called == []
    resp = SimpleNamespace(evidence=None)  # no evidence: nowhere to attach
    ss._attach_classmates(resp, SimpleNamespace(state=SimpleNamespace(principal=None)), req, "s", state,
                          None, result, lambda: [])
    assert resp.evidence is None and called == []
    resp = SimpleNamespace(evidence={})
    ss._attach_classmates(resp, SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="professor"))),
                          req, "s", state, None, result, lambda: [])
    assert resp.evidence[cm.EVIDENCE_KEY]["status"] == "x" and called == [1]
