"""Two changes to one student at the same moment, through the API (R7).

A paper added while another one is being measured used to be lost, and a student
erased meanwhile used to come back.
"""

from __future__ import annotations

import sqlite3

import pytest

from original.repository import get_repository
from original.routers import _shared, students_baseline

PAPERS = [
    "My grandmother kept bees behind the old barn, and every spring she let me "
    "carry the smoker while she lifted the frames and counted the brood. ",
    "The city council voted last week to close the library on Sundays, which "
    "surprised nobody who had read the budget, although it angered many of us. ",
    "Augustine tells the story of the pears slowly, because the theft itself is "
    "small and what troubles him is that he wanted nothing from it at all. ",
]
TEXTS = [p * 6 for p in PAPERS]


def _add(client, sid, text, **extra):
    return client.post(
        f"/students/{sid}/baseline", json={"text": text, "provenance": "verified", **extra}
    )


def _meanwhile(monkeypatch, act, module=students_baseline):
    """Run ``act`` once, at the end of the next measuring."""
    real, done = module.feature_vector, []

    def measuring(text, **kw):
        vec = real(text, **kw)
        if not done:
            done.append(1)
            act()
        return vec

    monkeypatch.setattr(module, "feature_vector", measuring)


def _texts(sid):
    return [s.text for s in get_repository().get(sid).samples]


def test_two_adds_at_the_same_moment_both_stay(live_client, store_reset, monkeypatch):
    sid = "race-two"
    _meanwhile(monkeypatch, lambda: _add(live_client, sid, TEXTS[1]))
    r = _add(live_client, sid, TEXTS[0])
    assert r.status_code == 200, r.text
    assert _texts(sid) == [TEXTS[1], TEXTS[0]]
    assert r.json()["sample_index"] == 1


def test_the_same_paper_sent_twice_at_once_is_kept_once(live_client, store_reset, monkeypatch):
    sid = "race-same"
    again = {"submission_uuid": "u-1"}
    _meanwhile(monkeypatch, lambda: _add(live_client, sid, TEXTS[0], **again))
    r = _add(live_client, sid, TEXTS[0], **again)
    assert r.status_code == 200 and r.json()["skipped"] is True
    assert _texts(sid) == [TEXTS[0]]


def test_a_student_erased_while_a_paper_is_measured_stays_erased(
    live_client, store_reset, monkeypatch
):
    sid = "race-erased"
    assert _add(live_client, sid, TEXTS[0]).status_code == 200
    _meanwhile(monkeypatch, lambda: get_repository().delete_student(sid))
    r = _add(live_client, sid, TEXTS[1])
    assert r.status_code == 404 and r.json()["detail"] == _shared.STUDENT_REMOVED
    assert get_repository().get(sid) is None
    assert get_repository().get_rule_d_profiles(sid) == {}


def test_rule_d_rows_do_not_outlive_a_student_erased_during_the_sync(
    live_client, store_reset, monkeypatch
):
    from original.rule_d import service

    sid = "race-rule-d"
    assert _add(live_client, sid, TEXTS[0]).status_code == 200
    real = service.sync_profiles

    def then_erased(repo, state, extract):
        real(repo, state, extract)
        repo.delete_student(sid)
        real(repo, state, extract)  # rows written just after the erasure

    monkeypatch.setattr(service, "sync_profiles", then_erased)
    students_baseline._sync_rule_d(sid)
    assert get_repository().get_rule_d_profiles(sid) == {}
    students_baseline._sync_rule_d(sid)  # nobody to sync: nothing happens
    assert get_repository().get(sid) is None


def test_a_batch_skips_a_file_that_arrived_meanwhile(live_client, store_reset, monkeypatch):
    sid = "race-batch"
    _meanwhile(monkeypatch, lambda: _add(live_client, sid, TEXTS[1]))
    r = live_client.post(
        f"/students/{sid}/baseline/upload-batch",
        files=[("files", (f"p{i}.txt", t.encode(), "text/plain")) for i, t in enumerate(TEXTS)],
    )
    assert r.status_code == 200, r.text
    assert len(_texts(sid)) == 3 and r.json()["imported"] == 2


def test_a_database_failure_is_503_and_other_errors_pass_through(store_reset, monkeypatch):
    from fastapi import HTTPException

    class Broken:
        def __init__(self, exc):
            self.exc = exc

        def update_state(self, *_):
            raise self.exc

    sa = pytest.importorskip("sqlalchemy.exc")
    for exc in (sqlite3.OperationalError("full"), sa.OperationalError("s", {}, Exception("gone"))):
        monkeypatch.setattr(_shared, "_repo", lambda exc=exc: Broken(exc))
        with pytest.raises(HTTPException) as failed:
            _shared._persist_or_503("t:a", lambda state: None)
        assert failed.value.status_code == 503
    monkeypatch.setattr(_shared, "_repo", lambda: Broken(ZeroDivisionError()))
    with pytest.raises(ZeroDivisionError):
        _shared._persist_or_503("t:a", lambda state: None)
