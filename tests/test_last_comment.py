"""The teacher's last comment beside the student's next paper
(GET /bluebook/submissions/{id}/earlier)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from original import last_comment
from original.repository import get_repository
from tests.test_bluebook_self_serve import (  # noqa: F401  (fixtures re-used)
    _auth,
    _course,
    _exam,
    _isolate,
    _seal,
    _signup,
    _student,
)

START = datetime(2027, 1, 12, 9, tzinfo=UTC)


@pytest.fixture
def class_(live_client):
    t = _signup(live_client)
    course = _course(live_client, t["token"])
    return live_client, t, course, _student(live_client, t["token"], course)


def _paper(class_, title):
    client, t, course, s = class_
    exam = _exam(client, t["token"], course_id=course, title=title)
    return exam["id"], _seal(client, s["token"], exam["id"], s["student_id"], text=title)["id"]


def _comment(class_, sub, feedback, mark=""):
    client, t, *_ = class_
    r = client.patch(
        f"/bluebook/submissions/{sub}/feedback",
        json={"mark": mark, "feedback": feedback},
        headers=_auth(t["token"]),
    )
    assert r.status_code == 200, r.text


def _earlier(class_, sub, headers=None):
    client, t, *_ = class_
    return client.get(f"/bluebook/submissions/{sub}/earlier", headers=headers or _auth(t["token"]))


def test_the_newest_earlier_comment_comes_with_the_years_other_papers(class_):
    client, t, *_ = class_
    _, first = _paper(class_, "Summer")
    exam, second = _paper(class_, "Scrooge")
    _comment(class_, first, "A real voice here.", "B")
    _comment(class_, second, "Quote after each claim.")
    client.post(f"/bluebook/exams/{exam}/release", headers=_auth(t["token"]))
    _, uncommented = _paper(class_, "Journal")
    _, new = _paper(class_, "Macbeth")

    body = _earlier(class_, new).json()

    last = body["last_comment"]
    assert (last["id"], last["exam"], last["feedback"]) == (
        second,
        "Scrooge",
        "Quote after each claim.",
    )
    # No sitting was registered here, so only the hand-in time is known.
    assert (last["yours"], last["seen"]) == (True, "before_hand_in")
    assert [p["id"] for p in body["papers"]] == [uncommented, first]
    assert set(body["papers"][0]) == {"id", "exam", "created_at", "mark", "feedback", "yours"}
    # A comment is never carried backwards, and a first paper has nothing before it.
    assert _earlier(class_, first).json() == {"last_comment": None, "goal": None, "papers": []}


def test_a_comment_not_released_says_so(class_):
    _, first = _paper(class_, "Summer")
    _comment(class_, first, "Tell me more about the boat.")
    _, new = _paper(class_, "Macbeth")
    assert _earlier(class_, new).json()["last_comment"]["seen"] == "hidden"


def test_only_staff_of_the_same_workspace_may_read_it(class_):
    client, _, _, s = class_
    _, sub = _paper(class_, "Summer")
    other = _signup(client, email="other@school.edu")
    assert _earlier(class_, sub, _auth(other["token"])).status_code == 404
    assert _earlier(class_, "nope").status_code == 404
    assert _earlier(class_, sub, _auth(s["token"])).status_code in (401, 403)


def test_a_paper_without_a_student_has_no_history(class_):
    client, t, *_ = class_
    sub = _seal(client, t["token"], None, "", candidate="Guest", text="Mine")["id"]
    assert _earlier(class_, sub).json() == {"last_comment": None, "goal": None, "papers": []}


def test_the_same_student_id_in_another_workspace_is_never_shown():
    def sub(i, tenant, day):
        return {
            "id": i,
            "tenant_id": tenant,
            "student_id": "ada",
            "created_at": f"2027-01-{day:02d}T09:00:00+00:00",
        }

    new = sub("new", "a", 9)
    rows = [new, sub("mine", "a", 2), sub("theirs", "b", 3), sub("later", "a", 10)]
    assert [s["id"] for s in last_comment.earlier_papers(new, rows)] == ["mine"]


@pytest.mark.parametrize(
    ("released", "saved", "expected"),
    [
        (None, "2027-01-01T09:00:00+00:00", "hidden"),
        ("2027-01-13T09:00:00+00:00", "2027-01-01T09:00:00+00:00", "after"),
        ("2027-01-02T09:00:00+00:00", "2027-01-13T09:00:00+00:00", "saved_since"),
        ("2027-01-02T09:00:00+00:00", "2027-01-01T09:00:00+00:00", "in_time"),
    ],
)
def test_what_the_record_says_about_the_student_seeing_it(released, saved, expected):
    exam = {"results_released_at": released}
    assert last_comment.seen({"graded_at": saved}, exam, START, START) == expected


@pytest.mark.parametrize(("month", "year"), [(7, 2026), (8, 2027)])
def test_the_school_year_starts_in_august(month, year):
    start = last_comment.school_year_start(datetime(2027, month, 15, 10, 5, 3, 9, tzinfo=UTC))
    assert start == datetime(year, 8, 1, tzinfo=UTC)


def test_released_after_the_sitting_began_is_judged_from_the_start_not_the_hand_in(class_):
    client, t, course, s = class_
    old_exam, first = _paper(class_, "Summer")
    _comment(class_, first, "Tell me more.")
    exam = _exam(client, t["token"], course_id=course, title="Macbeth")
    get_repository().get_or_create_bluebook_session(
        exam["id"], s["student_id"], s["tenant_id"], 3600
    )
    client.post(f"/bluebook/exams/{old_exam}/release", headers=_auth(t["token"]))
    new = _seal(client, s["token"], exam["id"], s["student_id"], text="Macbeth")["id"]
    assert _earlier(class_, new).json()["last_comment"]["seen"] == "after"
