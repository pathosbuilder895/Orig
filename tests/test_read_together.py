"""A student's short papers read as one (READ_TOGETHER, original/class_reading.py).

What these pin:
* off by default: the score response is unchanged and the route says it is off;
* on: one paper under 500 words never answers "less like" by itself, it leans, and
  carries the offer; a longer paper's block is untouched;
* the route reads the papers as one text against the same past papers and class, keeps
  every new paper out of the past papers, stores nothing, and is staff only;
* too short, almost the same, or too many papers are refused in plain words;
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
    waiting = cr.inconclusive("The paper needs at least 300 words.")
    assert "together" in cr.with_short_rule(waiting, "word " * 250)
    # Long enough, but the class or the past papers are missing: more papers do not help.
    assert "together" not in cr.with_short_rule(cr.inconclusive("No class."), SHORT)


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


def test_a_new_paper_already_on_file_is_not_its_own_past_paper(klass):
    on_file = _papers("mill", 3)[2]
    block = _post(klass, [_new(1)[0], on_file]).json()
    assert block["status"] == "inconclusive" and "they have 2" in block["reason"]


def test_refusals_say_why(klass):
    one, two = _new(2)
    r = _post(klass, [one, _words(two, 50)])
    assert r.status_code == 422 and "Paper 2 has 50 words" in r.json()["detail"]
    r = _post(klass, [one, one + " The end."])
    assert r.status_code == 422 and "almost the same" in r.json()["detail"]
    assert _post(klass, [one]).status_code == 422
    assert _post(klass, _new(4)).status_code == 422
    assert _post(klass, [one, two], sid="rt_nobody").status_code == 404


def test_students_cannot_ask(klass):
    assert _post(klass, _new(2), headers={"x-demo-role": "student"}).status_code in (401, 403)
