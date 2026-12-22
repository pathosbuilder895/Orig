"""When the language model is missing no route measures or stores a paper, and
Collections still seals an exam. After an add, the teacher is told what was read
of each file."""

from __future__ import annotations

import pytest

from original.features import spacy_model
from original.repository import get_repository, reset_repository
from original.routers import students_baseline
from original.routers.language_guard import PAUSED
from original.upload_utils import ReadReport
from tests import test_canvas_import_branches as canvas
from tests.alpha.test_past_papers import _ids, _ok, _share, _workspace
from tests.different_papers import paper
from tests.test_canvas_import_branches import public_canvas_dns  # noqa: F401
from tests.test_collections_options import _auth, _exam, _prof, _seal, _student


@pytest.fixture(autouse=True)
def _fresh(store_reset, monkeypatch):
    from original import principal

    monkeypatch.setenv("INVITE_NO_EXPIRY", "1")
    reset_repository()
    principal.invalidate_tenant_cache()
    yield
    reset_repository()


@pytest.fixture
def no_model(monkeypatch):
    def stop():
        monkeypatch.setattr(spacy_model, "language_model_ready", lambda: False)
        monkeypatch.setattr("original.routers.language_guard.language_model_ready", lambda: False)

    return stop


def _paused(response):
    assert response.status_code == 503, response.text
    assert response.json()["detail"] == PAUSED


@pytest.mark.usefixtures("public_canvas_dns")
def test_no_paper_is_added_while_the_model_is_missing(live_client, monkeypatch, no_model):
    no_model()
    sid = "paused-new"
    _paused(live_client.post(f"/students/{sid}/baseline", json={"text": paper(0)}))
    files = [("files", ("a.txt", paper(0).encode(), "text/plain"))]
    _paused(live_client.post(f"/students/{sid}/baseline/upload-batch", files=files))
    canvas._stub_canvas(monkeypatch, submissions=[{"id": "1"}], texts={"1": paper(0)})
    body = {
        **canvas.CONFIG,
        "canvas_course_id": "c1",
        "canvas_user_id": "u1",
        "submission_ids": ["1"],
    }
    _paused(
        live_client.post(canvas.IMPORT.format(sid=sid), json=body, headers=canvas.STAFF_HEADERS)
    )
    assert get_repository().get(sid) is None


def test_a_shared_paper_keeps_waiting_while_the_model_is_missing(live_client, no_model):
    T, [(sid, S), _] = _workspace(live_client, "paused@example.test")
    _ok(_share(live_client, S, text=paper(0), title="Mine"), 201)
    pid = _ids(live_client, T)["Mine"]
    no_model()
    _paused(live_client.post(f"/bluebook/past-papers/{pid}/approve", headers=T))
    [row] = _ok(live_client.get("/bluebook/past-papers", headers=T))["papers"]
    assert row["status"] == "pending"
    state = get_repository().get(sid)
    assert state is None or state.sample_count == 0


def test_an_exam_is_sealed_while_the_model_is_missing_and_approved_later(live_client, monkeypatch):
    prof, course = _prof(live_client)
    student = _student(live_client, prof, course)
    exam = _exam(live_client, prof, course).json()
    staff = _auth(prof["token"])
    with monkeypatch.context() as missing:
        missing.setattr("original.routers.language_guard.language_model_ready", lambda: False)
        sealed = _seal(live_client, student, exam["id"], text=paper(1))
        assert get_repository().get_bluebook_submission(sealed["id"]) is not None
        one = f"/bluebook/submissions/{sealed['id']}/baseline"
        _paused(live_client.post(one, headers=staff))
        _paused(live_client.post(f"/bluebook/exams/{exam['id']}/baseline", headers=staff))
        state = get_repository().get(student["student_id"])
        assert state is None or state.sample_count == 0
    assert _ok(live_client.post(one, headers=staff))["status"] == "added"


def test_a_choice_of_parts_is_not_stored_while_the_model_is_missing(
    live_client, monkeypatch, no_model
):
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "1")
    sid = "paused-parts"
    text = "\n\n".join(paper(i, 60) for i in range(6))
    _ok(live_client.post(f"/students/{sid}/baseline", json={"text": text}))
    no_model()
    end = text.index("\n\n")
    choice = {"exclude_ranges": [[0, end]], "include_ranges": []}
    _paused(live_client.put(f"/students/{sid}/samples/0/parts", json=choice))
    assert get_repository().get(sid).samples[0].part_overrides is None


def test_the_reply_says_what_was_read(live_client, monkeypatch):
    sid = "read-report"
    one = _ok(live_client.post(f"/students/{sid}/baseline", json={"text": paper(0)}))
    assert one["read_report"] == {"words_read": 400, "words_in_file": None, "notes": []}

    asked = []

    def report(raw, name):
        asked.append(name)
        if b"To the" in raw[:400]:
            raise RuntimeError("the report failed")
        return ReadReport(words_read=390, words_in_file=400, notes=("A table was read.",))

    monkeypatch.setattr(students_baseline, "read_report", report)
    files = [
        ("files", (f"Name of a student {i}.txt", text.encode(), "text/plain"))
        for i, text in enumerate([paper(1), "To the class. " + paper(2)])
    ]
    out = _ok(live_client.post(f"/students/{sid}/baseline/upload-batch", files=files))
    assert out["imported"] == 2, "a report that fails never keeps a paper out"
    first, second = (a["read_report"] for a in out["added"])
    assert first == {"words_read": 390, "words_in_file": 400, "notes": ["A table was read."]}
    assert second == {"words_read": 403, "words_in_file": None, "notes": []}
    assert asked == ["upload.txt", "upload.txt"]
