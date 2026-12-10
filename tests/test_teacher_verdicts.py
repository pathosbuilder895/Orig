"""Teacher verdicts (``original/routers/teacher_verdicts.py``): a teacher's own
"Looks fine" / "Have a conversation" call on one analysis, kept on the server.

Pinned here: the call is stored and read back; it is only kept for an analysis
the server really scored for that student, and the stored reading is the
server's; a change of mind replaces it; students and other workspaces cannot
read or write it; it is deleted with the student and counted in the student's
data inventory; nothing in scoring or in the student's own pages reads it; and
the export script turns rows into calibration labels.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from original.repository import get_repository, reset_repository

ROOT = Path(__file__).resolve().parents[1]
SID = "acme:0123456789abcdef"


@pytest.fixture(autouse=True)
def _fresh(store_reset):
    reset_repository()
    yield
    reset_repository()


@pytest.fixture
def staff(principal_headers):
    return principal_headers("prof-1", "professor", "acme")


def _scored(submission_id: str, sid: str = SID, action: str = "no_action", dev: float = 0.4):
    """The audit row the score route writes for an analysis."""
    get_repository().log_audit(
        action="score",
        student_id=sid,
        details={
            "submission_id": submission_id,
            "deviation_score": dev,
            "recommendation": action,
            "sample_count": 3,
        },
    )


def _put(client, headers, body, sub="ws_1", sid=SID):
    return client.put(f"/students/{sid}/verdicts/{sub}", json=body, headers=headers)


def test_a_call_is_kept_with_the_servers_reading(live_client, staff):
    _scored("ws_1", action="no_action", dev=0.4)
    r = _put(live_client, staff, {"choice": "looks_fine", "shown_action": "no_action"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["choice"] == "looks_fine" and body["outcome"] is None
    assert body["tool_action"] == "no_action"
    assert body["tool_deviation"] == pytest.approx(0.4)
    assert body["baseline_papers"] == 3
    g = live_client.get(f"/students/{SID}/verdicts/ws_1", headers=staff)
    assert g.status_code == 200 and g.json() == body
    row = get_repository().get_teacher_verdict(SID, "ws_1")
    assert row["teacher_id"] == "prof-1" and row["tenant_id"] == "acme"


def test_the_browser_cannot_set_the_tools_reading(live_client, staff):
    _scored("ws_1", action="escalate", dev=0.9)
    body = {"choice": "looks_fine", "tool_action": "no_action", "tool_deviation": 0.1}
    r = _put(live_client, staff, body)
    assert r.status_code == 200
    assert r.json()["tool_action"] == "escalate"
    assert r.json()["tool_deviation"] == pytest.approx(0.9)


def test_a_change_of_mind_replaces_the_call_and_keeps_when_it_was_first_made(live_client, staff):
    _scored("ws_1")
    first = _put(live_client, staff, {"choice": "looks_fine"}).json()
    second = _put(
        live_client, staff, {"choice": "conversation", "outcome": "not_own_work"}
    ).json()
    assert second["choice"] == "conversation" and second["outcome"] == "not_own_work"
    assert second["created_at"] == first["created_at"]
    assert len(get_repository().list_teacher_verdicts("acme")) == 1


def test_an_analysis_the_server_never_scored_is_refused(live_client, staff):
    r = _put(live_client, staff, {"choice": "looks_fine"}, sub="never_scored")
    assert r.status_code == 404
    assert get_repository().list_teacher_verdicts() == []
    # Scored, but for another student: still refused.
    _scored("ws_2", sid="acme:fedcba9876543210")
    assert _put(live_client, staff, {"choice": "looks_fine"}, sub="ws_2").status_code == 404


def test_no_call_yet_is_404(live_client, staff):
    assert live_client.get(f"/students/{SID}/verdicts/ws_1", headers=staff).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"choice": "looks_fine", "outcome": "own_work"},  # an outcome needs a conversation
        {"choice": "maybe"},
        {"choice": "conversation", "outcome": "guilty"},
        {"choice": "looks_fine", "shown_action": "panic"},
        {"choice": "looks_fine", "collections_submission": "<script>"},
    ],
)
def test_a_body_outside_the_choices_is_422(live_client, staff, body):
    _scored("ws_1")
    assert _put(live_client, staff, body).status_code == 422
    assert get_repository().list_teacher_verdicts() == []


def test_no_free_text_is_kept(live_client, staff):
    _scored("ws_1")
    r = _put(live_client, staff, {"choice": "looks_fine", "notes": "Copied from a friend"})
    assert r.status_code == 200
    row = get_repository().get_teacher_verdict(SID, "ws_1")
    assert "Copied" not in repr(row)


def test_a_student_cannot_read_or_write_a_call(live_client, staff, principal_headers):
    _scored("ws_1")
    _put(live_client, staff, {"choice": "conversation"})
    student = principal_headers(SID, "student", "acme")
    assert live_client.get(f"/students/{SID}/verdicts/ws_1", headers=student).status_code == 403
    assert _put(live_client, student, {"choice": "looks_fine"}).status_code == 403
    assert get_repository().get_teacher_verdict(SID, "ws_1")["choice"] == "conversation"


def test_another_workspace_cannot_read_or_write_a_call(live_client, staff, principal_headers):
    _scored("ws_1")
    _put(live_client, staff, {"choice": "conversation"})
    other = principal_headers("prof-2", "professor", "beta")
    assert live_client.get(f"/students/{SID}/verdicts/ws_1", headers=other).status_code == 403
    assert _put(live_client, other, {"choice": "looks_fine"}).status_code == 403


def test_anonymous_on_a_real_deploy_is_refused(live_client, pilot_env):
    _scored("ws_1")
    assert live_client.get(f"/students/{SID}/verdicts/ws_1").status_code in (401, 403)
    assert _put(live_client, {}, {"choice": "looks_fine"}).status_code in (401, 403)


def test_calls_are_deleted_with_the_student_and_counted_in_the_inventory(live_client, staff):
    from original import store
    from original.quantum.state import StudentState

    store.put(StudentState(SID))
    _scored("ws_1")
    _put(live_client, staff, {"choice": "looks_fine"})
    inv = get_repository().student_data_inventory(SID)
    assert inv["data_categories"]["teacher_verdicts"]["count"] == 1
    assert get_repository().delete_student(SID)
    assert get_repository().get_teacher_verdict(SID, "ws_1") is None


def test_a_call_is_audited_without_free_text(live_client, staff):
    _scored("ws_1")
    _put(live_client, staff, {"choice": "conversation", "outcome": "own_work"})
    rows = get_repository().list_audit_actions_for_student(SID, ["teacher_verdict"])
    assert rows and rows[-1]["details"] == {
        "submission_id": "ws_1",
        "choice": "conversation",
        "outcome": "own_work",
    }


def test_nothing_in_scoring_or_the_students_own_pages_reads_the_calls():
    """A verdict is labelled data for later study. It must never move a score,
    a band, the conformal set, or reach a student (the corrections endpoint is
    the one that changes calibration, and it is separate)."""
    # The only files allowed to name the table: its storage, its route, the app
    # that mounts the route, and the shared schemas.
    allowed = {
        "original/store.py",
        "original/repository.py",
        "original/postgres_repository.py",
        "original/db/models/live.py",
        "original/routers/teacher_verdicts.py",
        "original/api.py",
        "original/schemas.py",
    }
    readers = sorted((ROOT / "original").rglob("*.py"))
    assert len(readers) > 50
    for path in readers:
        rel = path.relative_to(ROOT).as_posix()
        if rel in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        assert "teacher_verdict" not in text and "TeacherVerdict" not in text, rel


def test_export_turns_calls_into_labels(live_client, staff, tmp_path):
    from scripts import export_teacher_verdicts as ex

    for sub, body in [
        ("a", {"choice": "looks_fine"}),
        ("b", {"choice": "conversation"}),
        ("c", {"choice": "conversation", "outcome": "own_work"}),
        ("d", {"choice": "conversation", "outcome": "not_own_work"}),
        ("e", {"choice": "conversation", "outcome": "unsure"}),
    ]:
        _scored(sub)
        assert _put(live_client, staff, body, sub=sub).status_code == 200
    out = tmp_path / "v.jsonl"
    assert ex.main(["--out", str(out), "--tenant", "acme"]) == 0
    import json

    rows = {r["submission_id"]: r for r in map(json.loads, out.read_text().splitlines())}
    assert {k: r["label"] for k, r in rows.items()} == {
        "a": "teacher_accepted",
        "b": None,
        "c": "same_writer",
        "d": "different_writer",
        "e": None,
    }
    assert all("teacher_id" not in r for r in rows.values())
    assert ex.main(["--out", str(out), "--tenant", "beta"]) == 0
    assert out.read_text() == ""
    assert ex.main(["--out", str(out), "--with-teacher"]) == 0
    assert all(json.loads(x)["teacher_id"] == "prof-1" for x in out.read_text().splitlines())
