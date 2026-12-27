"""A student's short papers read as one (READ_TOGETHER, original/class_reading.py).

What these pin:
* off by default: the score response is unchanged and the route says it is off;
* on: one paper under 500 words never answers "less like" by itself, it leans, and
  carries the offer; a longer paper's block is untouched;
* the route reads the papers as one text against the same past papers and class, cuts
  each paper's list of sources, stores nothing, and is staff only;
* too short, too long, almost the same, already on file or too many papers are refused;
* no classmate is named and no percentage is shown.
"""

from __future__ import annotations

import json

import pytest

from original import class_reading as cr
from original.rule_d.core import word_count
from tests.test_class_reading import _observe, _state
from tests.test_classmates import _approve, _canon, _papers, _score

SHORT, LONG = "word " * 320, "word " * 520


def test_only_exactly_on_and_only_beside_the_class_reading(monkeypatch):
    monkeypatch.setenv(cr.FLAG, "on")
    monkeypatch.delenv(cr.TOGETHER_FLAG, raising=False)
    assert not cr.together_on()
    for raw, want in (("on", True), ("1", False), ("ON", False), ("shadow", False)):
        monkeypatch.setenv(cr.TOGETHER_FLAG, raw)
        assert cr.together_on() is want
    monkeypatch.setenv(cr.TOGETHER_FLAG, "on")
    monkeypatch.setenv(cr.FLAG, "shadow")
    assert not cr.together_on()


@pytest.mark.parametrize("reading", ["like", "cant_tell", "less_like"])
def test_one_short_paper_never_reads_less_like_by_itself(reading):
    block = {"status": "ready", "reading": reading, "summary": cr.SUMMARIES[reading]}
    block["classmates"] = 9
    out = cr.with_short_rule(block, SHORT)
    assert out["together"]["words"] == 320 and out["together"]["max_papers"] == 3
    if reading == "less_like":
        assert (out["reading"], out["leans"]) == ("cant_tell", "less_like")
        assert out["summary"] == cr.SHORT_SUMMARY
    else:
        assert out["reading"] == reading and "leans" not in out
    assert "together" not in block  # the caller's block is not changed
    assert cr.with_short_rule(block, LONG) is block


def test_the_offer_shows_only_where_more_writing_can_help():
    waiting = cr.inconclusive("The paper needs at least 300 words.", cr.MIN_CLASSMATES)
    assert "together" in cr.with_short_rule(waiting, "word " * 250)
    # Long enough, but the class or the past papers are missing: more papers do not help.
    assert "together" not in cr.with_short_rule(cr.inconclusive("No class."), SHORT)
    assert "together" not in cr.with_short_rule(cr.inconclusive("No class.", 1), "word " * 250)
    # Too short for the route itself.
    assert "together" not in cr.with_short_rule(waiting, "word " * 150)
    # The assignment moved the whole class: a joined reading could not hold that back.
    held = {"status": "ready", "reading": "cant_tell", "summary": "S", "classmates": 9}
    assert "together" in cr.with_short_rule(held, SHORT)
    held["assignment_check"] = {"moved_class": True}
    assert "together" not in cr.with_short_rule(held, SHORT)


def test_a_short_paper_hears_first_what_else_is_missing(monkeypatch):
    text = "alpha " * 250
    monkeypatch.setenv(cr.FLAG, "on")
    monkeypatch.setenv(cr.TOGETHER_FLAG, "off")
    assert "300 words" in _observe(text=text, state=_state("ws:me", 1))[0]["reason"]
    monkeypatch.setenv(cr.TOGETHER_FLAG, "on")
    assert "past papers" in _observe(text=text, state=_state("ws:me", 1))[0]["reason"]
    block, _ = _observe(text=text)
    assert "300 words" in block["reason"] and "together" in cr.with_short_rule(block, text)


def test_papers_are_read_as_one_text(monkeypatch):
    seen = {}
    real = cr.read

    def spy(new, past, mates):
        seen["words"] = new.words
        return real(new, past, mates)

    monkeypatch.setattr(cr, "read", spy)
    kwargs, observe_for = {}, cr.observe_for

    def catch(**kw):
        kwargs.update(kw)
        with monkeypatch.context() as m:
            m.setattr(cr, "observe_for", observe_for)
            return _observe(text=kw["text"])

    monkeypatch.setattr(cr, "observe_for", catch)
    block, total = cr.observe_together(["alpha " * 210, "beta " * 220], state=_state("ws:me"))
    assert seen["words"] == 430 and block["words"] == 430 and block["papers"] == 2
    assert kwargs["assignment"] == "" and total is not None
    assert block["summary"] == cr.TOGETHER_SUMMARIES[block["reading"]]


@pytest.fixture
def klass(live_client, store_reset, monkeypatch):
    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.setenv(cr.FLAG, "on")
    monkeypatch.setenv(cr.TOGETHER_FLAG, "on")
    monkeypatch.setattr(cr, "MIN_CLASSMATES", 3)
    _approve(live_client, "rt_alice", _papers("mill", 3))
    for a in ("newman", "emerson", "douglass"):
        _approve(live_client, f"rt_{a}", _papers(a, 2))
    return live_client


def _words(text, n):
    return " ".join(text.split()[:n])


def _new(k=3):
    return [_words(_papers("mill", 1, offset=5000 + 900 * i)[0], 330) for i in range(k)]


def _post(client, texts, sid="rt_alice", **kw):
    return client.post(f"/students/{sid}/read-together", json={"texts": texts}, **kw)


def test_score_is_unchanged_when_off_and_only_the_class_block_moves_when_on(klass, monkeypatch):
    new = _new(1)[0]
    monkeypatch.setenv(cr.TOGETHER_FLAG, "off")
    off = _score(klass, "rt_alice", new, 1).json()
    assert "together" not in off["evidence"][cr.EVIDENCE_KEY]
    assert _post(klass, _new(2)).status_code == 409
    monkeypatch.setenv(cr.TOGETHER_FLAG, "on")
    on = _score(klass, "rt_alice", new, 1).json()
    assert on["evidence"].pop(cr.EVIDENCE_KEY)["together"]["words"] == word_count(new)
    off["evidence"].pop(cr.EVIDENCE_KEY)
    assert _canon(on) == _canon(off)


def test_route_reads_and_stores_nothing(klass, caplog):
    from original.routers._shared import _repo

    new = _new(3)
    before = len(_repo().get("rt_alice").samples)
    with caplog.at_level("INFO"):
        r = _post(klass, new)
    block = r.json()
    assert r.status_code == 200 and block["status"] == "ready"
    assert block["papers"] == 3 and block["past_papers"] == 3
    assert block["words"] == sum(map(word_count, new))
    assert block["reading"] in cr.TOGETHER_SUMMARIES and block["classmates"] == 3
    assert "rt_" not in json.dumps(block) and "%" not in json.dumps(block)
    assert len(_repo().get("rt_alice").samples) == before
    lines = [m for m in caplog.messages if m.startswith("read_together ")]
    assert lines and "papers=3" in lines[0] and "rt_" not in lines[0]


def test_a_paper_already_on_file_is_refused_in_any_place(klass):
    on_file, new = _papers("mill", 3)[2], _new(1)[0]
    for texts, which in (([new, on_file], 2), ([on_file, new], 1)):
        r = _post(klass, texts)
        assert r.status_code == 422
        assert f"Paper {which} is already one of this student" in r.json()["detail"]


def test_a_list_of_sources_never_hides_the_papers_after_it(klass, monkeypatch):
    from original.routers import students_scoring as route

    seen, real = [], route.feature_vector
    monkeypatch.setattr(route, "feature_vector", lambda t: seen.append(t) or real(t))
    new = _new(3)
    plain = _post(klass, new).json()
    listed = _post(klass, [t + "\n\nWorks Cited\n\nSmith, A. A Book. 1999." for t in new]).json()
    assert listed == plain and listed["words"] == sum(map(word_count, new))
    assert seen and all("Works Cited" not in t for t in seen)
    r = _post(klass, [new[0], "Notes\n\n" + new[1]])
    assert r.status_code == 422 and "Paper 2 has 0 words" in r.json()["detail"]


def test_refusals_say_why(klass):
    one, two = _new(2)
    r = _post(klass, [one, _words(two, 50)])
    assert r.status_code == 422 and "Paper 2 has 50 words" in r.json()["detail"]
    r = _post(klass, [one, one + " The end."])
    assert r.status_code == 422 and "almost the same" in r.json()["detail"]
    for long in ("word " * 2001, "w" * 300 + " " + "wordword " * 2500):
        r = _post(klass, [one, long])
        assert r.status_code == 422 and "Paper 2 is too long" in r.json()["detail"]
    assert _post(klass, [one]).status_code == 422
    assert _post(klass, _new(4)).status_code == 422
    assert _post(klass, [one, two], sid="rt_nobody").status_code == 404


def test_students_cannot_ask(klass):
    assert _post(klass, _new(2), headers={"x-demo-role": "student"}).status_code in (401, 403)
