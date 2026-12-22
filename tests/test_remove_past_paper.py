"""Taking one past paper out of a student's baseline (R5).

A paper by the wrong student could only be undone by erasing the student. The
Remove route takes it out and cleans up everything that hung on it; the two
older removals (an exam approval, a shared paper's approval) share the same
clean-up.
"""

from __future__ import annotations

import pytest

from original import principal
from original.repository import get_repository, reset_repository
from original.routers import baseline_records
from original.upload_utils import text_digest
from tests.alpha.test_past_papers import _ok, _share, _workspace

TEXTS = [
    "My grandmother kept bees behind the old barn, and every spring she let me "
    "carry the smoker while she lifted the frames and counted the brood. " * 6,
    "The city council voted last week to close the library on Sundays, which "
    "surprised nobody who had read the budget, although it angered many of us. " * 6,
    "Augustine tells the story of the pears slowly, because the theft itself is "
    "small and what troubles him is that he wanted nothing from it at all. " * 6,
]


@pytest.fixture(autouse=True)
def _fresh(store_reset, monkeypatch):
    monkeypatch.setenv("INVITE_NO_EXPIRY", "1")
    monkeypatch.delenv("MIN_BASELINE_SAMPLES", raising=False)
    reset_repository()
    principal.invalidate_tenant_cache()
    yield
    reset_repository()
    principal.invalidate_tenant_cache()


def _add(client, sid, headers, text, **extra):
    return client.post(
        f"/students/{sid}/baseline",
        json={"text": text, "provenance": "verified", **extra},
        headers=headers,
    )


def _remove(client, sid, headers, index, text=None, sha=None):
    return client.delete(
        f"/students/{sid}/samples/{index}",
        params={"text_sha256": sha if sha is not None else text_digest(text)},
        headers=headers,
    )


def _samples(client, sid, headers):
    return _ok(client.get(f"/students/{sid}", headers=headers))["samples"]


def test_removing_a_paper_takes_only_that_paper(live_client):
    T, [(sid, S), _] = _workspace(live_client, "rm1@example.test")
    for text in TEXTS:
        _ok(_add(live_client, sid, T, text))
    repo = get_repository()
    assert set(repo.get_rule_d_profiles(sid)) == {text_digest(t) for t in TEXTS}
    listed = _samples(live_client, sid, T)
    assert [s["text_sha256"] for s in listed] == [text_digest(t) for t in TEXTS]

    out = _ok(_remove(live_client, sid, T, 1, sha=listed[1]["text_sha256"]))
    assert (out["removed"], out["sample_count"], out["approved_count"]) == (1, 2, 2)
    assert out["needed"] == 3 and "Earlier readings used this paper" in out["message"]
    state = repo.get(sid)
    assert [s.text for s in state.samples] == [TEXTS[0], TEXTS[2]]
    # Nothing that hung on the paper is left behind.
    assert set(repo.get_rule_d_profiles(sid)) == {text_digest(TEXTS[0]), text_digest(TEXTS[2])}
    expected = [
        k
        for t in (TEXTS[0], TEXTS[2])
        if (k := baseline_records.analyze_tension_arc(t).catastrophe_index) > 0
    ]
    assert state.kappa_log == pytest.approx(expected)
    [row] = repo.list_audit_actions_for_student(sid, ["baseline_sample_remove"])
    assert row["details"]["text_hashes"] == [text_digest(TEXTS[1])]
    assert TEXTS[1][:30] not in str(row)


def test_a_position_that_names_another_paper_is_refused(live_client):
    T, [(sid, S), _] = _workspace(live_client, "rm2@example.test")
    for text in TEXTS[:2]:
        _ok(_add(live_client, sid, T, text))
    for index, text in ((0, TEXTS[1]), (5, TEXTS[1]), (0, TEXTS[2])):
        r = _remove(live_client, sid, T, index, text)
        assert r.status_code == 409 and "nothing was removed" in r.json()["detail"]
    assert _remove(live_client, sid, T, 0, sha="").status_code == 409
    assert len(_samples(live_client, sid, T)) == 2
    tenant = principal.tenant_of(sid)
    assert _remove(live_client, f"{tenant}:nobody", T, 0, TEXTS[0]).status_code == 404


def test_a_student_can_neither_remove_nor_see_the_hash(live_client):
    T, [(sid, S), _] = _workspace(live_client, "rm3@example.test")
    _ok(_add(live_client, sid, T, TEXTS[0]))
    assert _remove(live_client, sid, S, 0, TEXTS[0]).status_code == 403
    assert _samples(live_client, sid, S)[0]["text_sha256"] is None
    assert len(get_repository().get(sid).samples) == 1


def test_every_copy_of_the_text_goes(live_client):
    T, [(sid, S), _] = _workspace(live_client, "rm4@example.test")
    _ok(_add(live_client, sid, T, TEXTS[0]))
    state = get_repository().get(sid)
    state.samples = [*state.samples, *state.samples]
    get_repository().put(state)
    assert _ok(_remove(live_client, sid, T, 1, TEXTS[0]))["removed"] == 2
    assert _samples(live_client, sid, T) == []


def _shared_and_approved(client, T, S, sid, text, title="Bees"):
    _ok(_share(client, S, text=text, title=title), 201)
    rows = _ok(client.get("/bluebook/past-papers", headers=T))["papers"]
    pid = next(p["paper_id"] for p in rows if p["title"] == title)
    _ok(client.post(f"/bluebook/past-papers/{pid}/approve", headers=T))
    return pid


def _approved(client, sid, T):
    return _ok(client.get(f"/students/{sid}/readiness", headers=T))["approved_count"]


def test_a_removed_shared_paper_waits_again_and_no_longer_vouches(live_client):
    T, [(sid, S), _] = _workspace(live_client, "rm5@example.test")
    pid = _shared_and_approved(live_client, T, S, sid, TEXTS[0])
    assert _approved(live_client, sid, T) == 1
    _ok(_remove(live_client, sid, T, 0, TEXTS[0].strip()))
    # The student's own later upload of the text is not teacher-approved.
    _ok(_add(live_client, sid, S, TEXTS[0].strip()))
    assert _approved(live_client, sid, T) == 0
    _ok(_remove(live_client, sid, T, 0, TEXTS[0].strip()))
    assert get_repository().get_past_paper(pid)["status"] == "pending"
    assert (
        _ok(live_client.post(f"/bluebook/past-papers/{pid}/approve", headers=T))["status"]
        == "approved"
    )
    assert _approved(live_client, sid, T) == 1


def test_undoing_a_shared_paper_leaves_no_rule_d_row(live_client):
    T, [(sid, S), _] = _workspace(live_client, "rm6@example.test")
    pid = _shared_and_approved(live_client, T, S, sid, TEXTS[0])
    assert len(get_repository().get_rule_d_profiles(sid)) == 1
    out = _ok(live_client.post(f"/bluebook/past-papers/{pid}/unapprove", headers=T))
    assert out["removed"] == 1
    assert get_repository().get_rule_d_profiles(sid) == {}


def test_a_failed_statistics_clean_up_does_not_undo_the_removal(live_client, monkeypatch, caplog):
    from original.rule_d import service

    T, [(sid, S), _] = _workspace(live_client, "rm7@example.test")
    _ok(_add(live_client, sid, T, TEXTS[0]))

    def boom(*_):
        raise RuntimeError("no statistics")

    monkeypatch.setattr(service, "prune_profiles", boom)
    assert _ok(_remove(live_client, sid, T, 0, TEXTS[0]))["sample_count"] == 0
    [record] = [r for r in caplog.records if "prune failed" in r.getMessage()]
    assert sid not in record.getMessage()


def test_a_paper_added_while_the_removal_was_prepared_keeps_its_place(live_client, monkeypatch):
    """The arc is read before the lock; a paper that arrived since is read then."""
    T, [(sid, S), _] = _workspace(live_client, "rm8@example.test")
    _ok(_add(live_client, sid, T, TEXTS[0]))
    real, done = baseline_records.read_kappas, []

    def then_added(state):
        known = real(state)
        if not done:
            done.append(1)
            _ok(_add(live_client, sid, T, TEXTS[1]))
        return known

    monkeypatch.setattr(baseline_records, "read_kappas", then_added)
    assert _ok(_remove(live_client, sid, T, 0, TEXTS[0]))["sample_count"] == 1
    state = get_repository().get(sid)
    kappa = baseline_records.analyze_tension_arc(TEXTS[1]).catastrophe_index
    assert state.kappa_log == ([kappa] if kappa > 0 else [])


def test_the_parts_routes_refuse_a_position_that_moved(live_client):
    T, [(sid, S), _] = _workspace(live_client, "rm9@example.test")
    for text in TEXTS[:2]:
        _ok(_add(live_client, sid, T, text))
    url, other = f"/students/{sid}/samples/0/parts", {"text_sha256": text_digest(TEXTS[1])}
    for r in (
        live_client.get(url, params=other, headers=T),
        live_client.put(url, params=other, json={}, headers=T),
        live_client.delete(url, params=other, headers=T),
    ):
        assert r.status_code == 409 and "Reload the page" in r.json()["detail"]
    same = {"text_sha256": text_digest(TEXTS[0])}
    assert live_client.get(url, params=same, headers=T).status_code == 200


OUTLIER = "eggs milk bread soap rice beans salt tea jam oil " * 40


@pytest.mark.parametrize("mode", ["advisory", "hold"])
def test_the_drift_reading_reaches_every_way_in(live_client, monkeypatch, mode):
    """With DRIFT_GATE=advisory the paper is added and the reading comes back
    with it; with hold it stays out as before (R5b)."""
    from original.quantum.state import DriftResult, StudentState

    monkeypatch.setenv("DRIFT_GATE", mode)
    T, [(sid, S), _] = _workspace(live_client, f"rmd-{mode}@example.test")
    _ok(_add(live_client, sid, T, TEXTS[0]))
    odd = DriftResult(
        drift_detected=True,
        drift_magnitude=0.4,
        recommendation="flag_for_review",
        consecutive_drift_count=1,
        anchor_tier_deviations={},
    )
    monkeypatch.setattr(StudentState, "check_drift", lambda self, sample: odd)
    r = live_client.post(
        f"/students/{sid}/baseline/upload-batch",
        files=[("files", ("list.txt", OUTLIER.encode(), "text/plain"))],
        headers=T,
    )
    out = _ok(r)
    _ok(_share(live_client, S, text=TEXTS[1], title="Council"), 201)
    [row] = _ok(live_client.get("/bluebook/past-papers", headers=T))["papers"]
    shared = _ok(live_client.post(f"/bluebook/past-papers/{row['paper_id']}/approve", headers=T))
    if mode == "advisory":
        assert [n["filename"] for n in out["drift_notes"]] == ["list.txt"]
        assert out["drift_notes"][0]["drift"]["recommendation"] == "flag_for_review"
        [added] = out["added"]
        assert added["starts"] == "eggs milk bread soap rice beans salt tea"
        assert (added["words"], added["sample_index"]) == (400, 1)
        assert added["text_sha256"] == _samples(live_client, sid, T)[1]["text_sha256"]
        assert out["drift_holds"] == [] and shared["drift"]["recommendation"] == "flag_for_review"
    else:
        assert out["drift_notes"] == [] == out["added"] and len(out["drift_holds"]) == 1
        assert shared == {"paper_id": row["paper_id"], "status": "held"}


def test_an_exam_added_or_undone_meanwhile_is_told_as_it_is(live_client, monkeypatch):
    """Approving says when the paper looks unlike the others; undoing an exam
    someone else has just undone removes nothing and says so."""
    from original.quantum.state import DriftResult, StudentState
    from original.routers import bluebook_baselines
    from tests.test_collections_options import _auth, _exam, _prof, _seal, _student

    monkeypatch.setenv("DRIFT_GATE", "advisory")
    prof, course = _prof(live_client)
    student = _student(live_client, prof, course)
    exam = _exam(live_client, prof, course).json()
    sealed = _seal(live_client, student, exam["id"], text=TEXTS[0])
    url, staff = f"/bluebook/submissions/{sealed['id']}/baseline", _auth(prof["token"])
    odd = DriftResult(
        drift_detected=True,
        drift_magnitude=0.4,
        recommendation="flag_for_review",
        consecutive_drift_count=1,
        anchor_tier_deviations={},
    )
    monkeypatch.setattr(StudentState, "check_drift", lambda self, sample: odd)
    added = _ok(live_client.post(url, headers=staff))
    assert added["status"] == "added" and added["drift"]["recommendation"] == "flag_for_review"

    sid, real = student["student_id"], bluebook_baselines.take_out

    def someone_else_first(student_id, pick, **audit):
        real(student_id, lambda current: [0], action="baseline_sample_remove", actor="other")
        return real(student_id, pick, **audit)

    monkeypatch.setattr(bluebook_baselines, "take_out", someone_else_first)
    assert _ok(live_client.delete(url, headers=staff))["status"] == "not_in_baseline"
    assert get_repository().get(sid).sample_count == 0
