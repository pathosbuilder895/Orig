"""One goal from a teacher's comment, met again on the next paper
(original/next_time.py and its routes)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from original import next_time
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

GOAL = "Put a line from the text after each claim."


class Class:
    def __init__(self, client):
        self.client = client
        self.t = _auth(_signup(client)["token"])
        self.token = self.t["Authorization"].split()[1]
        self.course = _course(client, self.token)
        self.s = _student(client, self.token, self.course)
        self.me = _auth(self.s["token"])

    def exam(self, title, course=None):
        return _exam(self.client, self.token, course_id=course or self.course, title=title)["id"]

    def paper(self, title, text="One. Two. Three.", course=None):
        exam = self.exam(title, course)
        return exam, self.seal(exam, text)

    def seal(self, exam, text="One. Two. Three."):
        return _seal(self.client, self.s["token"], exam, self.s["student_id"], text=text)["id"]

    def mark(self, sub, **body):
        return self.client.patch(
            f"/bluebook/submissions/{sub}/feedback",
            json={"mark": "B", "feedback": "Good.", **body},
            headers=self.t,
        )

    def release(self, exam):
        r = self.client.post(f"/bluebook/exams/{exam}/release", headers=self.t)
        assert r.status_code == 200

    def before(self, exam):
        r = self.client.get(f"/bluebook/me/exams/{exam}", headers=self.me)
        assert r.status_code == 200, r.text
        return r.json()["goal"]

    def mine(self, sub):
        return self.client.get(f"/bluebook/me/submissions/{sub}", headers=self.me).json()

    def tap(self, sub, start=5, end=9, part=0, headers=None):
        return self.client.put(
            f"/bluebook/me/submissions/{sub}/tried",
            json={"part": part, "start": start, "end": end},
            headers=headers or self.me,
        )

    def answer(self, sub, answer, headers=None):
        return self.client.put(
            f"/bluebook/submissions/{sub}/goal-answer",
            json={"answer": answer},
            headers=headers or self.t,
        )

    def teacher_sees(self, sub):
        return self.client.get(f"/bluebook/submissions/{sub}/earlier", headers=self.t).json()[
            "goal"
        ]


@pytest.fixture
def c(live_client):
    return Class(live_client)


@pytest.fixture
def asked(c):
    """A released paper that carries the goal."""
    exam, sub = c.paper("Scrooge")
    assert c.mark(sub, next_goal=f"  {GOAL} ").json()["next_goal"]["text"] == GOAL
    c.release(exam)
    return c, sub


def test_the_goal_waits_for_release_then_meets_the_student_before_the_next_paper(c):
    exam, sub = c.paper("Scrooge")
    c.mark(sub, next_goal=GOAL)
    nxt = c.exam("Macbeth")
    assert c.before(nxt) is None
    assert GOAL not in str(c.mine(sub))
    c.release(exam)
    assert c.before(nxt) == {"text": GOAL, "exam": "Scrooge"}
    assert c.mine(sub)["next_goal"] == GOAL
    start = c.client.post(f"/bluebook/me/exams/{nxt}/start", headers=c.me).json()
    assert start["exam"]["goal"] == {"text": GOAL, "exam": "Scrooge"}


def test_the_whole_loop(asked):
    c, source = asked
    sealed = "One. Two. Three."
    _, new = c.paper("Macbeth", sealed)
    assert c.mine(new)["goal"] == {
        "text": GOAL,
        "exam": "Scrooge",
        "tried": None,
        "answer": None,
        "open": True,
    }
    assert c.tap(new).json()["goal"]["tried"] == {"part": 0, "start": 5, "end": 9}
    seen = c.teacher_sees(new)
    assert (seen["text"], seen["from"], seen["tried"]["start"], seen["answer"]) == (
        GOAL,
        source,
        5,
        None,
    )
    assert c.answer(new, "partly").json()["goal"]["answer"] == "partly"
    # Answered: the student can no longer change it, and sees it once released.
    assert c.tap(new).status_code == 409
    mine = c.mine(new)["goal"]
    assert (mine["answer"], mine["open"]) == (None, False)
    rec = get_repository().get_bluebook_submission(new)
    c.release(rec["exam_id"])
    assert c.mine(new)["goal"]["answer"] == "partly"
    assert rec["text"] == sealed
    # An answered goal is finished: the next paper starts clean.
    assert c.before(c.exam("Journal")) is None
    goals = c.client.get("/bluebook/me/submissions", headers=c.me).json()["goals"]
    assert [(g["text"], g["exam"], g["answer"]) for g in goals] == [(GOAL, "Scrooge", "partly")]


def test_skipping_and_taking_it_back(asked):
    c, _ = asked
    _, new = c.paper("Macbeth")
    c.tap(new)
    assert c.tap(new, None, None).json()["goal"]["tried"] is None
    assert c.teacher_sees(new)["tried"] is None
    # Not answered either: the goal is still open for the paper after.
    assert c.before(c.exam("Journal"))["text"] == GOAL


def test_an_answer_can_be_taken_back(asked):
    c, _ = asked
    _, new = c.paper("Macbeth")
    c.answer(new, "yes")
    assert c.answer(new, "").json()["goal"]["answer"] is None
    assert c.tap(new).status_code == 200


def test_changing_the_goal_later_does_not_rewrite_what_was_answered(asked):
    c, source = asked
    _, new = c.paper("Macbeth")
    c.tap(new)
    c.mark(source, next_goal="Something else entirely.")
    assert c.teacher_sees(new)["text"] == GOAL
    c.answer(new, "yes")
    assert c.teacher_sees(new)["text"] == GOAL


def test_marking_again_keeps_the_goal_and_an_empty_one_clears_it(asked):
    c, source = asked
    nxt = c.exam("Macbeth")
    at = get_repository().get_bluebook_submission(source)["next_goal"]["at"]
    c.mark(source)
    c.mark(source, next_goal=GOAL)
    assert get_repository().get_bluebook_submission(source)["next_goal"]["at"] == at
    assert c.before(nxt)
    assert c.mark(source, next_goal=" ").json()["next_goal"] is None
    assert c.before(nxt) is None
    assert c.mark(source, next_goal="x" * 201).status_code == 422


@pytest.mark.parametrize(
    "bad", [(9, 5, 0), (0, 99, 0), (4, 5, 0), (0, 3, 1), (-1, 3, 0), (None, 3, 0)]
)
def test_only_a_real_stretch_of_the_paper_can_be_chosen(asked, bad):
    c, _ = asked
    _, new = c.paper("Macbeth")
    assert c.tap(new, *bad).status_code == 422


def test_positions_count_the_way_the_browser_counts(asked):
    c, _ = asked
    _, new = c.paper("Macbeth", "😀 Hi.")
    assert c.tap(new, 0, 6).status_code == 200


def test_without_a_goal_there_is_nothing_to_tap_or_answer(c):
    _, sub = c.paper("Scrooge")
    assert c.mine(sub)["goal"] is None and c.teacher_sees(sub) is None
    assert c.tap(sub).status_code == 409
    assert c.answer(sub, "yes").status_code == 409


def test_nobody_else_gets_in(asked):
    c, _ = asked
    _, new = c.paper("Macbeth")
    other = Class.__new__(Class)
    other.client = c.client
    other.token = _signup(c.client, email="other@school.edu")["token"]
    outsider = _auth(other.token)
    classmate = _auth(_student(c.client, c.token, c.course, email="bo@school.edu")["token"])
    assert c.answer(new, "yes", outsider).status_code == 404
    assert c.answer("nope", "yes").status_code == 404
    assert c.answer(new, "maybe").status_code == 422
    assert c.answer(new, "yes", c.me).status_code in (401, 403)
    assert c.tap(new, headers=classmate).status_code == 404
    assert c.tap("nope").status_code == 404
    assert c.tap(new, headers={"Authorization": "Bearer nope"}).status_code in (401, 403)
    nxt = c.exam("Journal")
    r = c.client.get(f"/bluebook/me/exams/{nxt}", headers=classmate)
    assert r.json()["goal"] is None


def test_a_goal_stays_in_its_own_class(asked):
    c, _ = asked
    r = c.client.post(
        "/bluebook/courses", json={"name": "History", "code": "HIS 1"}, headers=c.t
    ).json()
    get_repository().put_enrollment(r["id"], c.s["student_id"], c.s["tenant_id"])
    assert c.before(c.exam("The Great War", r["id"])) is None


# ── The rule on its own ──────────────────────────────────────────────────────

NOW = datetime(2027, 1, 20, 9, tzinfo=UTC)


def _sub(i, days_ago, goal=None, answered=None):
    at = (NOW - timedelta(days=days_ago)).isoformat()
    return {
        "id": i,
        "tenant_id": "a",
        "student_id": "ada",
        "exam_id": f"exam-{i}",
        "exam": i,
        "created_at": at,
        "next_goal": {"text": goal, "at": at} if goal else None,
        "goal_tried": None,
        "goal_answer": {"answer": "yes", "text": "x", "from": answered} if answered else None,
    }


def _carried(rows, released=None):
    exams = {
        f"exam-{r['id']}": {"results_released_at": (released or {}).get(r["id"], r["created_at"])}
        for r in rows
    }
    g = next_time.carried(_sub("new", 0), rows, exams.get, NOW)
    return g and g["text"]


def test_the_newest_open_goal_is_the_one():
    a, b = _sub("a", 9, "first"), _sub("b", 5, "second")
    assert _carried([a, b]) == "second"
    # Not yet released: the student still has the one before it.
    assert _carried([a, b], {"b": None}) == "first"
    assert _carried([a, b], {"b": (NOW + timedelta(hours=1)).isoformat()}) == "first"
    # The newest one finished: an older one does not come back.
    assert _carried([a, b, _sub("c", 2, answered="b")]) is None
    # Last school year's goals rest.
    assert _carried([_sub("old", 200, "old")]) is None


def test_a_goal_written_after_the_paper_began_is_not_held_against_it():
    late = _sub("a", 9, "late")
    late["next_goal"]["at"] = (NOW + timedelta(minutes=1)).isoformat()
    assert _carried([late]) is None
