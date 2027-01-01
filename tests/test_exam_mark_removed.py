"""A sealed exam carries no mark from Original (approved 2026-12-22).

The mark came from a number our own rules keep off the screen, was worked out in
the student's browser, and was trusted by the server. Sealing now asks Original
nothing, the server ignores a mark a student sends, and exams sealed before the
change are left as they are in the database (the screens show them as submitted:
demo/bluebook/unit/exam-mark.test.mjs).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from original import principal
from original.repository import get_repository, reset_repository
from tests.alpha.test_past_papers import _ok, _workspace

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
BLUEBOOK = DEMO / "bluebook"
SOURCES = sorted(BLUEBOOK.glob("*.jsx"))
SHIPPED = [*SOURCES, BLUEBOOK / "bluebook.bundle.js"]


@pytest.fixture(autouse=True)
def _fresh(store_reset, monkeypatch):
    monkeypatch.setenv("INVITE_NO_EXPIRY", "1")
    reset_repository()
    principal.invalidate_tenant_cache()
    yield
    reset_repository()
    principal.invalidate_tenant_cache()


def _mark_of(submission_id):
    row = get_repository().get_bluebook_submission(submission_id)
    return row["status"], row["aiScore"], row["stylometric"]


@pytest.mark.parametrize(
    "sent",
    [
        {"status": "FLAGGED", "ai_score": 12, "stylometric": 40},
        {"status": "SUBMITTED", "ai_score": 99},  # a mark the student would like to have
        {"status": "INCONCLUSIVE"},
        {},
    ],
    ids=["flagged", "flattering", "inconclusive", "nothing"],
)
def test_a_student_cannot_choose_the_mark_on_their_own_exam(live_client, sent):
    _, [(sid, S), _] = _workspace(live_client, "mark1@example.test")
    # The workspace holds Original, so only the caller's role decides this.
    assert "original" in principal.tenant_products(principal.tenant_of(sid))
    body = {"student_id": sid, "candidate": "A", "text": "hello", "word_count": 1, **sent}
    out = _ok(live_client.post("/bluebook/submissions", json=body, headers=S), 201)
    assert out["status"] == "SUBMITTED"
    assert _mark_of(out["id"]) == ("SUBMITTED", None, None)
    assert get_repository().get_bluebook_submission(out["id"])["text"] == "hello"


def test_an_exam_marked_before_the_change_is_left_in_the_database(live_client):
    T, [(sid, S), _] = _workspace(live_client, "mark2@example.test")
    old = {
        "student_id": sid,
        "candidate": "A",
        "text": "old exam",
        "word_count": 2,
        "status": "FLAGGED",
        "ai_score": 41,
        "submission_uuid": "seal-old-1",
    }
    first = _ok(live_client.post("/bluebook/submissions", json=old, headers=T), 201)
    # The student's page retries the same seal: the first copy is confirmed, not rewritten.
    again = _ok(live_client.post("/bluebook/submissions", json=old, headers=S), 201)
    assert again["id"] == first["id"] and again["duplicate"] is True
    assert _mark_of(first["id"]) == ("FLAGGED", 41, None)


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.name)
def test_no_collections_file_reads_the_authorship_number_or_asks_for_a_score(path):
    text = path.read_text(encoding="utf-8")
    assert "authorship_probability" not in text
    assert "/score" not in text
    assert "worth a look" not in text.lower()


def test_the_seal_stores_submitted_and_no_reading():
    exam = (BLUEBOOK / "Exam.jsx").read_text(encoding="utf-8")
    assert "ai_score:    null," in exam and "status:      'SUBMITTED'," in exam
    assert "FLAGGED" not in exam and "INCONCLUSIVE" not in exam


def test_teachers_and_students_read_the_agreed_words():
    text = "\n".join(p.read_text(encoding="utf-8") for p in SOURCES)
    for said in (
        "Lets you compare each booklet with the student's past writing after it is sealed. "
        "Booklets under 300 words will read Can't tell.",
        "After you submit, your teacher may compare this writing with your past work. "
        "The result is a reason to talk, never proof of anything.",
        "An older version of Original may have marked this booklet. We no longer use that mark.",
        "Choose Compare with past writing for a new reading.",
    ):
        assert text.count(said) == 1, said


def test_the_unlinked_dashboard_does_not_print_the_number_either():
    for name in (
        "Submissions.jsx",
        "Interference.jsx",
        "submissions-entry.bundle.js",
        "interference-entry.bundle.js",
    ):
        text = (DEMO / "app" / name).read_text(encoding="utf-8")
        assert "authorship_probability" not in text, name
    assert "withoutBornNumber(rec.rationale)" in (DEMO / "app" / "Submissions.jsx").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize(
    ("conditions", "offered"),
    [({"aiDetect": True}, True), ({"aiDetect": False}, False), ({}, False)],
    ids=["on", "off", "never-set"],
)
def test_only_an_exam_with_the_writing_check_on_is_offered_for_comparison(
    live_client, monkeypatch, conditions, offered
):
    """The student briefing mentions a comparison only when the switch was on."""
    T, [(sid, S), _] = _workspace(live_client, "mark9@example.test")
    exam = {"title": "Essay", "duration": 25, "status": "ACTIVE", "questions": ["Say something."]}
    exam_id = _ok(
        live_client.post("/bluebook/exams", json={**exam, "conditions": conditions}, headers=T), 201
    )["id"]
    ids = [
        _ok(live_client.post("/bluebook/submissions", json={**body, **row}, headers=T), 201)["id"]
        for body in [{"student_id": sid, "candidate": "A", "text": "hello", "word_count": 1}]
        for row in ({"exam_id": exam_id}, {})
    ]

    def shown():
        rows = _ok(live_client.get("/bluebook/submissions", headers=T))["submissions"]
        listed = {r["id"]: r["can_compare"] for r in rows}
        one = [
            _ok(live_client.get(f"/bluebook/submissions/{i}", headers=T))["can_compare"] for i in ids
        ]
        assert [listed[i] for i in ids] == one
        return one

    assert shown() == [offered, False]  # the second sitting belongs to no exam
    monkeypatch.setattr("original.bluebook_rules.COMPARE_NEEDS_SWITCH", False)
    assert shown() == [True, True]
