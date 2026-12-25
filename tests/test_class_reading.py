"""The paper set against the class (CLASS_READING).

What these pin:
* on by default for staff (owner decision, 2026-12-24); off reads nothing and adds nothing; shadow only logs;
* the core tells a student's own paper from a classmate's on made-up writers,
  and a shift the whole class shares on an assignment does not count against it;
* the floors say "can't tell yet" (classmates, past papers, words);
* it always reads the standard habit counts, whatever the score uses;
* only approved papers of the same workspace count, and never the paper itself;
* staff only; a failure never fails scoring; the score and action do not move;
* no classmate is named and no percentage is shown.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from original import class_reading as cr
from original import voice
from original.constants import FEATURE_DIM
from tests.test_classmates import _approve, _canon, _papers, _score

DIMS = 400


class World:
    """Made-up writers: each has a fixed style; every paper adds its own noise."""

    def __init__(self, seed=3, n=16):
        self.rng = np.random.default_rng(seed)
        self.style = [self._draw() for _ in range(n)]
        self.topic = self._draw(2.0)

    def _draw(self, scale=1.0):
        return [scale * self.rng.standard_normal(DIMS) for _ in range(2)] + [
            0.1 * scale * self.rng.standard_normal(FEATURE_DIM)
        ]

    def paper(self, w, topic=False, noise=0.8):
        noise_ = self._draw(noise)
        parts = [
            s + e + (t if topic else 0)
            for s, e, t in zip(self.style[w], noise_, self.topic, strict=True)
        ]
        prof = [{i: float(v) for i, v in enumerate(p)} for p in parts[:2]]
        return cr.Paper(cr.pack(prof[0]), cr.pack(prof[1]), np.clip(0.5 + parts[2], 0, 1), topic)


def _read(world, author, topic=False, k=4):
    past = [world.paper(0) for _ in range(k)]
    mates = [[world.paper(w) for _ in range(k)] for w in range(2, 16)]
    if topic:
        for w, m in zip(range(2, 16), mates, strict=True):
            m.append(world.paper(w, topic=True))
    return cr.read(world.paper(author, topic=topic), past, mates)


def _reading(own, classmates=24):
    return cr.Reading({}, {}, classmates, len(own), tuple(own))


def test_an_assignment_that_moved_the_class_is_noticed():
    low, _ = cr.lines_for(24)
    under, over = low - 0.1, low + 0.1
    assert cr.assignment_moved_class(_reading([under] * 3 + [over] * 7)) == (True, 3)
    assert cr.assignment_moved_class(_reading([under] * 2 + [over] * 8)) == (False, 2)
    assert cr.assignment_moved_class(_reading([under] * 4)) == (False, 4)  # too few to say
    assert cr.assignment_moved_class(_reading([])) == (False, 0)


def test_the_class_is_read_against_its_own_past_papers_on_a_shared_assignment():
    steady = _read(World(), 1, topic=True)
    assert len(steady.own_totals) == 14 and not cr.assignment_moved_class(steady)[0]
    assert _read(World(), 1).own_totals == ()


def test_a_less_like_answer_is_held_back_when_the_assignment_moved_the_class(monkeypatch):
    def fake(total, own):
        return lambda *a: cr.Reading(
            {"char": total, "masked": 0.0, "habits": 0.0},
            dict.fromkeys(cr.VIEWS, 0),
            cr.MIN_CLASSMATES,
            len(own),
            tuple(own),
        )

    for total, own, want, words in (
        (-9, [-9] * 6, "cant_tell", "held"),
        (-9, [99] * 6, "less_like", "less_like"),
        (99, [-9] * 6, "like", "like"),
    ):
        monkeypatch.setattr(cr, "read", fake(total, own))
        block, _ = _observe()
        assert (block["reading"], block["summary"]) == (want, cr.SUMMARIES[words])
        assert block["assignment_check"]["classmates"] == 6


def test_flag_is_on_by_default_and_a_typo_is_off(monkeypatch):
    monkeypatch.delenv(cr.FLAG, raising=False)
    assert cr.mode() == "on"
    for raw, want in (
        ("on", "on"),
        (" Shadow ", "shadow"),
        ("1", "off"),
        ("", "off"),
        ("true", "off"),
    ):
        monkeypatch.setenv(cr.FLAG, raw)
        assert cr.mode() == want


@pytest.mark.parametrize("topic", [False, True])
def test_own_paper_reads_closer_than_another_writers(topic):
    own = _read(World(), 0, topic)
    other = _read(World(), 1, topic)
    assert own.classmates == 14
    assert cr.verdict(own.total, 14) == "like"
    assert cr.verdict(other.total, 14) != "like"
    assert set(own.values) == set(cr.VIEWS) == set(own.closer)
    assert all(c == 0 for c in own.closer.values())
    assert sum(other.closer.values()) > 0


def test_inner_products_and_rows_match_the_plain_ones():
    rng = np.random.default_rng(0)
    dense = rng.random((6, 9000)) * (rng.random((6, 9000)) > 0.7)
    profs = [{int(i): float(r[i]) for i in np.flatnonzero(r)} for r in dense]
    gram = cr._sparse_gram([cr.pack(dict(reversed(p.items()))) for p in profs])
    assert np.allclose(gram, dense @ dense.T, atol=1e-2)
    rows = cr._rows_from_gram(gram)
    assert np.allclose(rows @ rows.T, gram, atol=1e-6)
    assert cr._sparse_gram([cr.pack({}), cr.pack({})]).tolist() == [[0, 0], [0, 0]]


def test_lines_follow_the_class_size_and_leave_a_cant_tell_gap():
    for n, low, high in cr.LINES:
        assert cr.lines_for(n) == pytest.approx((low, high))
        got = [cr.verdict(t, n) for t in (low - 0.01, low, high - 0.01, high)]
        assert got == ["less_like", "cant_tell", "cant_tell", "like"]
    low, high = cr.lines_for(16)
    assert 1.90 < low < 2.40 and 3.68 < high < 4.46
    assert cr.lines_for(60) == cr.lines_for(24)


def test_the_lower_line_rises_with_length_and_the_upper_one_stays():
    low, high = cr.lines_for(24)
    for words, up in ((100, 0), (500, 0), (1000, 0.36), (2000, 0.72), (4000, 1.08), (9000, 1.08)):
        assert cr.lines_for(24, words) == pytest.approx((low + up, high))
    assert cr.verdict(low + 0.2, 24) == "cant_tell"
    assert cr.verdict(low + 0.2, 24, 2000) == "less_like"
    for n, _, _ in cr.LINES:  # "can't tell" never closes up
        a, b = cr.lines_for(n, 4000)
        assert b - a > 0.5


def test_the_shorter_side_sets_the_length():
    v = np.full(FEATURE_DIM, 0.5)
    make = lambda i, words: cr.Paper(cr.pack({i: 1.0}), cr.pack({i: 1.0}), v, words=words)  # noqa: E731
    mates = [[make(10 * m + k, 700) for k in range(2)] for m in range(1, 9)]
    past = [make(i, w) for i, w in ((1, 400), (2, 900), (3, 3000))]
    assert cr.read(make(1, 2000), past, mates).words == 900
    assert cr.read(make(1, 600), past, mates).words == 600


def test_a_long_paper_moves_the_class_check_with_the_line():
    low, _ = cr.lines_for(24)
    own = (low + 0.2,) * 6
    assert cr.assignment_moved_class(cr.Reading({}, {}, 24, 6, own)) == (False, 0)
    assert cr.assignment_moved_class(cr.Reading({}, {}, 24, 6, own, 2000)) == (True, 6)


def test_missing_habit_reference_is_an_error_not_a_reading(monkeypatch):
    monkeypatch.setenv("PATTERN_DISTANCE_PATH", "/nonexistent")
    cr._habit_scale.cache_clear()
    try:
        with pytest.raises(RuntimeError):
            cr.habit_row(np.full(FEATURE_DIM, 0.5))
    finally:
        cr._habit_scale.cache_clear()


# ── floors and who counts ────────────────────────────────────────────────────

TEXT = "word " * 320


def _sample(sid, i, assignment="", provenance="verified"):
    rng = np.random.default_rng([i, *sid.encode()])
    return SimpleNamespace(
        text=f"{sid} paper {i} "
        + " ".join(rng.choice(["river", "stone", "the", "of", "light", "and"], 40)),
        vector=rng.random(FEATURE_DIM),
        provenance=provenance,
        auth_weight=1.0,
        assignment=assignment,
        submitted_at="",
    )


def _state(sid, k=3, **kw):
    return SimpleNamespace(student_id=sid, samples=[_sample(sid, i, **kw) for i in range(k)])


class Repo:
    def __init__(self):
        self.rows, self.read = {}, set()

    def get_rule_d_profiles(self, sid):
        self.read.add(sid)
        return dict(self.rows.get(sid, {}))

    def put_rule_d_profile(self, sid, sha, prof):
        self.rows.setdefault(sid, {})[sha] = prof

    def delete_rule_d_profiles(self, sid, keep=()):
        self.rows.pop(sid, None)

    def get(self, sid):
        return None if sid == self.erased else object()

    erased = None


def _observe(
    state=None,
    peers=None,
    text=TEXT,
    assignment="Essay 3",
    measurement="v1",
    repo=None,
    vector=None,
    feature_fn=lambda t: None,
):
    peers = [_state(f"ws:p{i}") for i in range(cr.MIN_CLASSMATES)] if peers is None else peers
    return cr.observe_for(
        repo=repo or Repo(),
        state=state or _state("ws:me"),
        sources=None,
        text=text,
        vector=np.full(FEATURE_DIM, 0.5) if vector is None else vector,
        assignment=assignment,
        measurement=measurement,
        peer_states=peers,
        sources_of=lambda sid, samples: None,
        feature_fn=feature_fn,
    )


def test_ready_block_names_no_one_and_shows_no_percentage():
    block, total = _observe()
    assert block["status"] == "ready" and block["classmates"] == cr.MIN_CLASSMATES
    assert block["reading"] == cr.verdict(total, block["classmates"])
    assert block["summary"] == cr.SUMMARIES[block["reading"]]
    assert block["same_assignment_used"] == 0 and block["assignment_check"] is None
    blob = json.dumps(block)
    assert "ws:" not in blob and "%" not in blob and str(round(total, 3)) not in blob


def test_same_assignment_papers_are_used_from_five_classmates():
    peers = [_state(f"ws:p{i}") for i in range(cr.MIN_CLASSMATES)]
    for p in peers[:4]:
        p.samples.append(_sample(p.student_id, 9, assignment="essay  3"))
    assert _observe(peers=peers)[0]["same_assignment_used"] == 0
    peers[4].samples.append(_sample("ws:p4", 9, assignment="Essay 3"))
    assert _observe(peers=peers)[0]["same_assignment_used"] == 5


def test_two_papers_by_one_classmate_count_that_classmate_once():
    peers = [_state(f"ws:p{i}") for i in range(cr.MIN_CLASSMATES)]
    for p in peers[:3]:
        p.samples += [_sample(p.student_id, i, assignment="Essay 3") for i in (8, 9)]
    assert _observe(peers=peers)[0]["same_assignment_used"] == 0


def test_a_paper_identical_to_a_classmates_shows_that_classmate_as_closer():
    text = _sample("ws:p0", 0).text + " word" * cr.MIN_NEW_WORDS
    peers = [_state(f"ws:p{i}") for i in range(cr.MIN_CLASSMATES)]
    for s in peers[0].samples:
        s.text = text + s.text
    peers[0].samples[0].text = text
    block, _ = _observe(peers=peers, text=text)
    assert next(v for v in block["views"] if v["key"] == "char")["closer"] >= 1


def test_no_row_is_left_for_a_student_erased_meanwhile():
    repo = Repo()
    repo.erased = "ws:p1"
    _observe(repo=repo)
    assert "ws:p1" not in repo.rows and "ws:p2" in repo.rows


def test_floors_say_cannot_tell_yet():
    peers = [_state(f"ws:p{i}") for i in range(cr.MIN_CLASSMATES)]
    for kw, words in (
        (dict(text="word " * (cr.MIN_NEW_WORDS - 1)), "at least 300 words"),
        (dict(state=_state("ws:me", 2)), "they have 2"),
        (dict(peers=peers[1:]), f"found {cr.MIN_CLASSMATES - 1}"),
        (dict(peers=peers[1:] + [_state("other:p0")]), f"found {cr.MIN_CLASSMATES - 1}"),
        (dict(peers=peers[1:] + [_state("ws:me")]), f"found {cr.MIN_CLASSMATES - 1}"),
        (dict(peers=peers[1:] + [_state("ws:p0", provenance="unverified")]), "found"),
        (dict(peers=peers[1:] + [_state("ws:p0", 1)]), "found"),
    ):
        block, total = _observe(**kw)
        assert block["status"] == "inconclusive" and total is None
        assert words in block["reason"], block["reason"]


def test_a_score_on_other_counts_leaves_this_reading_as_it_was():
    """Under FEATURE_SET=3 the students arrive as views holding the repaired counts.
    The lines were checked on the standard counts, so those are what is read."""
    from original.features import feature_flags as ff

    seen = []

    def count(text):
        seen.append(ff.current_measurement())
        return np.full(FEATURE_DIM, 0.5)

    def view(state):
        standard = [s.vector for s in state.samples]
        for s in state.samples:
            s.vector = np.full(FEATURE_DIM, 0.9)
        state._standard_vectors = standard
        return state

    peers = [f"ws:p{i}" for i in range(cr.MIN_CLASSMATES)]
    _, plain = _observe()
    with ff.measuring("fs3"):
        block, other = _observe(
            state=view(_state("ws:me")),
            peers=[view(_state(p)) for p in peers],
            measurement="fs3",
            vector=np.full(FEATURE_DIM, 0.1),
            feature_fn=count,
        )
    assert block["status"] == "ready" and seen == ["v1"]
    assert other == pytest.approx(plain, abs=1e-9)


def test_the_measurement_view_carries_the_standard_vectors():
    from dataclasses import replace

    from original import measurement
    from original.quantum.state import BaselineSample, StudentState

    v1, fs2 = np.full(FEATURE_DIM, 0.2), np.full(FEATURE_DIM, 0.7)
    s = BaselineSample(vector=v1, text="a paper", provenance="verified", auth_weight=1.0)
    view = measurement._view(
        StudentState(student_id="s", samples=[replace(s, extra_vectors={"fs2": fs2})]), "fs2"
    )
    assert view.samples[0].vector is not v1
    assert np.array_equal(view._standard_vectors[0], v1)


def test_the_paper_itself_never_counts_and_the_class_is_capped():
    me = _state("ws:me", 4)
    me.samples[0].text = TEXT
    repo = Repo()
    peers = [_state(f"ws:p{i}") for i in range(cr.MAX_CLASSMATES + 5)]
    block, _ = _observe(state=me, peers=peers, repo=repo)
    assert block["past_papers"] == 3
    assert block["classmates"] == cr.MAX_CLASSMATES
    assert len(repo.read) == cr.MAX_CLASSMATES + 1


def test_only_the_newest_papers_are_used():
    block, _ = _observe(state=_state("ws:me", cr.MAX_PAPERS + 3))
    assert block["past_papers"] == cr.MAX_PAPERS


def test_staff_only_key_is_dropped_from_student_payloads():
    assert cr.EVIDENCE_KEY in voice.STAFF_ONLY_KEYS


# ── the route ────────────────────────────────────────────────────────────────


@pytest.fixture
def klass(live_client, store_reset, monkeypatch):
    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.setattr(cr, "MIN_CLASSMATES", 3)
    _approve(live_client, "cr_alice", _papers("mill", 3))
    for a in ("newman", "emerson", "douglass"):
        _approve(live_client, f"cr_{a}", _papers(a, 2))
    return live_client, _papers("mill", 1, offset=5000)[0]


def test_route_off_shadow_on_and_student(klass, monkeypatch, caplog):
    client, new = klass
    monkeypatch.setenv(cr.FLAG, "off")
    off = _score(client, "cr_alice", new, 1).json()
    assert cr.EVIDENCE_KEY not in off["evidence"]

    monkeypatch.setenv(cr.FLAG, "shadow")
    with caplog.at_level("INFO"):
        shadow = _score(client, "cr_alice", new, 1).json()
    assert _canon(shadow) == _canon(off)
    lines = [m for m in caplog.messages if m.startswith("class_reading ")]
    assert lines and "mode=shadow status=ready classmates=3" in lines[0]
    assert not any("cr_" in m for m in lines)

    monkeypatch.setenv(cr.FLAG, "on")
    on = _score(client, "cr_alice", new, 1).json()
    block = on["evidence"].pop(cr.EVIDENCE_KEY)
    assert block["status"] == "ready" and block["past_papers"] == 3
    assert _canon(on) == _canon(off)  # the score, the action and the rest did not move

    # Shadow still logs when the evidence is switched off; nothing is attached.
    monkeypatch.setenv(cr.FLAG, "shadow")
    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "0")
    caplog.clear()
    with caplog.at_level("INFO"):
        assert _score(client, "cr_alice", new, 1).json()["evidence"] is None
    assert any(m.startswith("class_reading mode=shadow status=ready") for m in caplog.messages)

    r = _score(client, "cr_alice", new, 2, headers={"x-demo-role": "student"})
    if r.status_code == 200:
        assert not (r.json().get("evidence") or {}).get(cr.EVIDENCE_KEY)


def test_route_reads_the_same_under_the_repaired_counts(
    live_client, store_reset, monkeypatch, caplog
):
    """FEATURE_SET=3 changes the score's habit counts, never this reading."""
    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.setenv(cr.FLAG, "on")
    monkeypatch.setenv("UPLOAD_ALSO_MEASURE", "fs3")
    monkeypatch.setattr(cr, "MIN_CLASSMATES", 3)
    _approve(live_client, "cr_alice", _papers("mill", 3))
    for a in ("newman", "emerson", "douglass"):
        _approve(live_client, f"cr_{a}", _papers(a, 2))
    new = _papers("mill", 1, offset=5000)[0]

    def total():
        caplog.clear()
        with caplog.at_level("INFO"):
            body = _score(live_client, "cr_alice", new, 1).json()
        line = next(m for m in caplog.messages if m.startswith("class_reading "))
        assert "status=ready classmates=3" in line
        return body, line.split("total=")[1].split()[0]

    plain, before = total()
    monkeypatch.setenv("FEATURE_SET", "3")
    repaired, after = total()
    assert repaired["measurement"]["used"] == "fs3"
    assert float(after) == pytest.approx(float(before), abs=0.002)
    assert repaired["evidence"][cr.EVIDENCE_KEY] == plain["evidence"][cr.EVIDENCE_KEY]


def test_erasing_the_student_leaves_no_row_when_the_paper_was_on_file():
    from original.on_file import KeepProfiles

    repo = Repo()
    repo.rows["ws:me"] = {"x": {}}
    kept = KeepProfiles(repo, "ws:me")
    kept.delete_rule_d_profiles("ws:me", keep=set())
    assert "ws:me" in repo.rows
    kept.delete_rule_d_profiles("ws:me")
    assert "ws:me" not in repo.rows


def test_a_failure_never_fails_scoring(klass, monkeypatch):
    client, new = klass
    monkeypatch.setenv(cr.FLAG, "on")
    monkeypatch.setattr(cr, "observe_for", lambda **k: 1 / 0)
    r = _score(client, "cr_alice", new, 4)
    assert r.status_code == 200 and cr.EVIDENCE_KEY not in r.json()["evidence"]


def test_attach_is_for_staff_http_callers_only(monkeypatch):
    from original.routers import students_scoring as ss

    monkeypatch.setenv(cr.FLAG, "on")
    monkeypatch.setattr(cr, "observe_for", lambda **k: pytest.fail("must not run"))
    req = SimpleNamespace(text="t", assignment="")
    state = SimpleNamespace(samples=[], student_id="s")
    student = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="student")))
    for request, evidence in ((None, {}), (student, {}), (SimpleNamespace(), None)):
        resp = SimpleNamespace(evidence=evidence)
        ss._attach_class_reading(resp, request, req, state, None, None, [], lambda: [])
        assert resp.evidence == evidence


def test_approving_a_paper_prepares_its_profile_only_when_something_reads_it(
    live_client, store_reset, monkeypatch
):
    from original import store

    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.setenv(cr.FLAG, "off")
    _approve(live_client, "cr_off", _papers("mill", 1))
    assert store.get_rule_d_profiles("cr_off") == {}
    monkeypatch.setenv(cr.FLAG, "shadow")
    _approve(live_client, "cr_on", _papers("mill", 1))
    assert len(store.get_rule_d_profiles("cr_on")) == 1


def test_a_score_on_the_repaired_counts_reads_the_whole_class_the_same_way(klass, monkeypatch):
    """FEATURE_SET=3 with only this student re-counted: rule D and the class reading keep
    their v1 counts and every classmate, and the stored rows are not rewritten."""
    from original import measurement
    from original.features import feature_flags as ff
    from original.features.pipeline import feature_vector
    from original.repository import get_repository
    from original.rule_d.core import MIN_PEER_PAPERS, MIN_PEER_STUDENTS

    client, new = klass
    assert MIN_PEER_STUDENTS <= 3 and MIN_PEER_PAPERS <= 6
    monkeypatch.setenv("RULE_D_OBSERVATION", "on")
    before = _score(client, "cr_alice", new, 1).json()
    repo = get_repository()
    ids = ("cr_alice", "cr_newman")
    rows = {i: repo.get_rule_d_profiles(i) for i in ids}

    def recount(state):
        for s in state.samples:
            with ff.measuring("fs3"):
                s.extra_vectors = {"fs3": feature_vector(s.text)}
            s.extra_vector_rules = measurement.rules_stamps(s.extra_vectors)
            s.extra_unmeasured = {"fs3": measurement.unmeasured_of(s.text, "fs3")}

    repo.update_state("cr_alice", recount)
    monkeypatch.setenv("FEATURE_SET", "3")
    after = _score(client, "cr_alice", new, 1).json()
    assert after["measurement"]["used"] == "fs3"
    assert after["evidence"][cr.EVIDENCE_KEY] == before["evidence"][cr.EVIDENCE_KEY]
    assert after["evidence"][cr.EVIDENCE_KEY]["classmates"] == 3
    assert after["rule_d"]["status"] == "observed"
    assert after["rule_d"] == before["rule_d"]
    assert {i: repo.get_rule_d_profiles(i) for i in ids} == rows
