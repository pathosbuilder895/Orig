"""One paper counts once, however it arrives (R1).

Five versions of one essay used to make a "ready" baseline of five approved
papers. A near copy is now refused at every way in, with the choice left to the
teacher, and copies already stored count once.
"""

from __future__ import annotations

import random

import pytest

from original import approved_papers, principal
from original.near_copies import containment
from original.repository import get_repository, reset_repository
from original.routers import near_copy_gate, students_baseline
from original.upload_utils import text_digest
from tests.alpha.test_past_papers import _ok, _share, _workspace
from tests.test_canvas_import_branches import public_canvas_dns  # noqa: F401

VOCAB = (
    "river garden window teacher morning letter silence bridge winter market harbor candle "
    "question answer father mother village music summer paper number story shadow kitchen "
    "engine station forest stranger promise memory hunger captain island mirror thunder"
).split()


def essay(seed: int, words: int = 240) -> str:
    """Different words in a different order for every seed."""
    rng = random.Random(seed)
    out = []
    while len(out) < words:
        out += [rng.choice(VOCAB) for _ in range(11)]
        out[-11] = out[-11].capitalize()
        out[-1] += "."
    return " ".join(out)


HERO = essay(1)
VERSIONS = [
    HERO.replace(". ", ".  "),
    HERO + " Thank you.",
    HERO.replace("paper", "essay", 2),
    "\n\n".join(HERO.split(". ")),
]
HALF_DRAFT = " ".join(HERO.split()[:110])
# Shares about four runs in ten with HERO: a long shared passage.
PARTLY = " ".join(HERO.split()[:95]) + " " + essay(2, 140)


@pytest.fixture(autouse=True)
def _fresh(store_reset, monkeypatch):
    monkeypatch.setenv("INVITE_NO_EXPIRY", "1")
    monkeypatch.delenv("MIN_BASELINE_SAMPLES", raising=False)
    reset_repository()
    principal.invalidate_tenant_cache()
    yield
    reset_repository()
    principal.invalidate_tenant_cache()


@pytest.fixture
def ws(live_client, request):
    n = sum(map(ord, request.node.name)) * 1000 + len(request.node.name)
    T, [(sid, S), _] = _workspace(live_client, f"near{n}@example.test")
    return live_client, T, sid, S


def _add(client, sid, headers, text, **extra):
    body = {
        "text": text,
        "provenance": "verified",
        "assignment": "My Hero",
        "submitted_at": "2026-10-03",
        **extra,
    }
    return client.post(f"/students/{sid}/baseline", json=body, headers=headers)


def _texts(sid):
    state = get_repository().get(sid)
    return [s.text for s in state.samples] if state else []


def _batch(client, sid, headers, papers, **form):
    return client.post(
        f"/students/{sid}/baseline/upload-batch",
        files=[("files", (n, t.encode(), "text/plain")) for n, t in papers],
        data=form,
        headers=headers,
    )


def test_the_texts_used_here_sit_in_their_bands():
    assert all(containment(HERO, v) >= 0.8 for v in [*VERSIONS, HALF_DRAFT])
    assert 0.3 <= containment(HERO, PARTLY) < 0.5
    assert containment(HERO, essay(3)) < 0.05


def test_five_versions_of_one_paper_are_one_paper(ws):
    client, T, sid, _ = ws
    _ok(_add(client, sid, T, HERO))
    for version in [HERO, *VERSIONS, HALF_DRAFT]:
        r = _add(client, sid, T, version)
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == (
            "This looks like a paper already on file (My Hero, 3 October 2026). It was not "
            "added. Original needs different papers to learn how this student writes."
        )
        near = r.json()["near_copy"]
        assert near["band"] == "same" and near["choices"] == ["keep", "replace"]
        assert near["papers"][0]["text_sha256"] == text_digest(HERO)
    assert _texts(sid) == [HERO]
    # "Add anyway" is not offered for the same paper.
    assert _add(client, sid, T, VERSIONS[0], near_copy="add").status_code == 409


def test_replacing_takes_out_exactly_the_papers_that_were_named(ws):
    client, T, sid, _ = ws
    _ok(_add(client, sid, T, essay(3), assignment="Other"))
    _ok(_add(client, sid, T, HERO))
    stale = {"near_copy": "replace", "replace_text_sha256": [text_digest("something else")]}
    assert _add(client, sid, T, VERSIONS[1], **stale).status_code == 409
    named = {"near_copy": "replace", "replace_text_sha256": [text_digest(HERO)]}
    out = _ok(_add(client, sid, T, VERSIONS[1], **named))
    assert out["replaced"] == 1 and out["sample_index"] == 1
    assert _texts(sid) == [essay(3), VERSIONS[1]]
    repo = get_repository()
    [row] = repo.list_audit_actions_for_student(sid, ["baseline_sample_remove"])
    assert row["details"]["text_hashes"] == [text_digest(HERO)]
    assert text_digest(HERO) not in repo.get_rule_d_profiles(sid)


def test_a_shared_passage_asks_the_teacher(ws):
    client, T, sid, _ = ws
    _ok(_add(client, sid, T, HERO, assignment="", submitted_at="last spring"))
    r = _add(client, sid, T, PARTLY)
    assert r.status_code == 409 and r.json()["near_copy"]["band"] == "ask"
    assert r.json()["near_copy"]["choices"] == ["keep", "add"]
    assert "matches a paper already on file (Untitled paper)" in r.json()["detail"]
    _ok(_add(client, sid, T, PARTLY, near_copy="add"))
    assert _texts(sid) == [HERO, PARTLY]


def test_a_student_gets_a_plain_answer_and_no_choice(ws):
    client, T, sid, S = ws
    _ok(_add(client, sid, T, HERO))
    for text, extra in (
        (VERSIONS[1], {"near_copy": "replace", "replace_text_sha256": [text_digest(HERO)]}),
        (PARTLY, {"near_copy": "add"}),
    ):
        r = _add(client, sid, S, text, **extra)
        assert r.status_code == 409 and r.json() == {"detail": near_copy_gate.FOR_STUDENT}
    out = _ok(_batch(client, sid, S, [("mine.txt", VERSIONS[1])]))
    assert out["near_copies"] == [{"filename": "mine.txt", "message": near_copy_gate.FOR_STUDENT}]
    assert _texts(sid) == [HERO]


def test_a_batch_keeps_one_of_each_paper_and_lists_the_copies(ws):
    client, T, sid, _ = ws
    out = _ok(
        _batch(
            client,
            sid,
            T,
            [("hero.txt", HERO), ("hero-pdf.txt", VERSIONS[1]), ("other.txt", essay(3))],
        )
    )
    assert out["imported"] == 2 and _texts(sid) == [HERO, essay(3)]
    [near] = out["near_copies"]
    assert near["filename"] == "hero-pdf.txt" and near["band"] == "same"
    assert near["papers"][0]["title"] == "hero"
    # Again, now that it is on file: left out before it is measured.
    again = _ok(_batch(client, sid, T, [("hero-pdf.txt", VERSIONS[1])]))
    assert again["imported"] == 0 and len(again["near_copies"]) == 1
    choice = {"near_copy": "replace", "replace_text_sha256": [near["papers"][0]["text_sha256"]]}
    two = _batch(client, sid, T, [("a.txt", VERSIONS[1]), ("b.txt", PARTLY)], **choice)
    assert two.status_code == 422 and "one file at a time" in two.json()["detail"]
    assert _ok(_batch(client, sid, T, [("a.txt", VERSIONS[1])], **choice))["imported"] == 1
    assert _texts(sid) == [essay(3), VERSIONS[1]]


def test_a_copy_that_arrives_while_the_paper_is_measured_is_caught(ws, monkeypatch):
    client, T, sid, _ = ws
    real, done = students_baseline.feature_vector, []

    def measuring(text, **kw):
        if not done:
            done.append(1)
            _ok(_add(client, sid, T, VERSIONS[1]))
        return real(text, **kw)

    monkeypatch.setattr(students_baseline, "feature_vector", measuring)
    assert _add(client, sid, T, HERO).status_code == 409
    assert _texts(sid) == [VERSIONS[1]]


def _pending(client, T, title):
    rows = _ok(client.get("/bluebook/past-papers", headers=T))["papers"]
    return next(p["paper_id"] for p in rows if p["title"] == title)


def test_a_shared_near_copy_waits_until_the_teacher_decides(ws):
    client, T, sid, S = ws
    _ok(_share(client, S, text=VERSIONS[1], title="Shared"), 201)
    _ok(_share(client, S, text=PARTLY, title="Partly"), 201)
    _ok(_add(client, sid, T, HERO))
    url = f"/bluebook/past-papers/{_pending(client, T, 'Shared')}/approve"
    r = client.post(url, headers=T)
    assert r.status_code == 409 and r.json()["near_copy"]["band"] == "same"
    assert get_repository().get_past_paper(url.split("/")[3])["status"] == "pending"
    params = {"near_copy": "replace", "replace_text_sha256": [text_digest(HERO)]}
    assert _ok(client.post(url, params=params, headers=T))["status"] == "approved"
    url = f"/bluebook/past-papers/{_pending(client, T, 'Partly')}/approve"
    assert client.post(url, headers=T).json()["near_copy"]["band"] == "ask"
    assert _ok(client.post(url, params={"near_copy": "add"}, headers=T))["status"] == "approved"
    assert len(_texts(sid)) == 2


def test_a_student_cannot_share_the_same_paper_twice(ws):
    client, T, sid, S = ws
    _ok(_share(client, S, text=HERO, title="Hero"), 201)
    r = _share(client, S, text=VERSIONS[1], title="Hero again")
    assert r.status_code == 409 and "Please share a different paper" in r.json()["detail"]
    # Partly alike goes to the teacher, who is asked at approval.
    _ok(_share(client, S, text=PARTLY, title="Partly"), 201)
    # A declined paper may be sent again, corrected.
    pid = _pending(client, T, "Hero")
    _ok(client.post(f"/bluebook/past-papers/{pid}/decline", headers=T))
    _ok(_share(client, S, text=VERSIONS[1], title="Hero fixed"), 201)
    _ok(_add(client, sid, T, essay(3)))
    assert _share(client, S, text=essay(3) + " Thanks.", title="x").status_code == 409


def test_copies_already_on_file_count_once(ws):
    """Stored before the check existed: listed for the teacher, one counted."""
    client, T, sid, S = ws
    _ok(_add(client, sid, T, HERO))
    _ok(_add(client, sid, T, essay(3)))
    repo = get_repository()
    state = repo.get(sid)
    first = state.samples[0]
    copies = [type(first)(**{**vars(first), "text": v}) for v in VERSIONS[:2]]
    state.samples = [*state.samples, *copies]
    repo.put(state)

    listed = _ok(client.get(f"/students/{sid}", headers=T))
    assert listed["near_copy_groups"] == [[0, 2, 3]]
    assert {s["source"] for s in listed["samples"]} == {"staff_or_supervised"}
    assert _ok(client.get(f"/students/{sid}", headers=S))["near_copy_groups"] == []
    ready = _ok(client.get(f"/students/{sid}/readiness", headers=T))
    assert ready["approved_count"] == 2 and ready["verdict"] != "ready"
    r = client.post(f"/students/{sid}/score", json={"text": essay(9)}, headers=T)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "insufficient_baseline"
    samples = repo.get(sid).samples
    assert approved_papers.gate_sources(sid, samples) == [
        "staff_or_supervised",
        "staff_or_supervised",
        "near_copy",
        "near_copy",
    ]


def test_groups_join_through_a_middle_version_and_are_remembered_by_hash(monkeypatch):
    from types import SimpleNamespace

    a, b = essay(5, 200), essay(6, 200)
    papers = [SimpleNamespace(text=t) for t in (a, b, "", f"{a} {b}", essay(7, 200))]
    monkeypatch.setattr(approved_papers, "_GROUPS", {})
    monkeypatch.setattr(approved_papers, "_MAX_GROUPS", 1)
    assert approved_papers.near_copy_groups(papers) == [[0, 1, 3]]
    assert approved_papers.near_copy_groups(papers[:1]) == []
    assert approved_papers.near_copy_groups(papers[:2]) == []
    [key] = approved_papers._GROUPS
    assert all(len(h) == 64 for h in key)


def test_an_exam_that_is_almost_a_paper_on_file_is_not_added_until_the_teacher_says(live_client):
    from tests.test_bluebook_baselines import _auth, _seal, _student
    from tests.test_bluebook_baselines import _workspace as exam_workspace

    prof, course, exam = exam_workspace(live_client, "near-exam@example.test")
    T = _auth(prof["token"])
    one = _student(live_client, prof, course, "near-one@example.test")
    two = _student(live_client, prof, course, "near-two@example.test")
    sub = _seal(live_client, one, exam["id"], answers=[VERSIONS[1]])
    _seal(live_client, two, exam["id"], answers=[PARTLY])
    for stu in (one, two):
        _ok(_add(live_client, stu["student_id"], T, HERO))
    bulk = _ok(live_client.post(f"/bluebook/exams/{exam['id']}/baseline", headers=T))
    assert bulk["near_copy"] == 2 and bulk["added"] == 0 and bulk["errors"] == 0
    assert {r["near_copy"]["band"] for r in bulk["results"]} == {"same", "ask"}

    url = f"/bluebook/submissions/{sub}/baseline"
    row = _ok(live_client.post(url, headers=T))
    assert row["status"] == "near_copy" and "already on file" in row["detail"]
    params = {"near_copy": "replace", "replace_text_sha256": [text_digest(HERO)]}
    assert _ok(live_client.post(url, params=params, headers=T))["status"] == "added"
    assert _texts(one["student_id"]) == [VERSIONS[1]]


def _canvas(client, monkeypatch, sid, texts, meanwhile=None, **body):
    from original.routers import imports
    from tests import test_canvas_import_branches as canvas

    canvas._stub_canvas(
        monkeypatch,
        submissions=[{"id": k, "submission_type": "online_text_entry"} for k in texts],
        texts=texts,
    )
    if meanwhile:
        real = imports._measure_default
        monkeypatch.setattr(imports, "_measure_default", lambda t: (meanwhile(), real(t))[1])
    return client.post(
        canvas.IMPORT.format(sid=sid),
        json={
            **canvas.CONFIG,
            "canvas_course_id": "c1",
            "canvas_user_id": "u1",
            "submission_ids": list(texts),
            **body,
        },
        headers=canvas.STAFF_HEADERS,
    )


@pytest.mark.usefixtures("public_canvas_dns")
def test_canvas_leaves_out_near_copies_and_takes_the_teachers_answer(live_client, monkeypatch):
    monkeypatch.setenv("DRIFT_GATE", "advisory")  # only near copies are asked about here
    sid = "near-canvas"
    out = _ok(_canvas(live_client, monkeypatch, sid, {"1": HERO, "2": essay(3)}))
    assert out["imported"] == 2 and out["near_copies"] == []
    texts = {"3": VERSIONS[1]}
    out = _ok(_canvas(live_client, monkeypatch, sid, texts))
    [near] = out["near_copies"]
    assert near["canvas_submission_id"] == "3" and near["band"] == "same" and out["imported"] == 0
    choice = {"near_copy": "replace", "replace_text_sha256": [text_digest(HERO)]}
    assert _ok(_canvas(live_client, monkeypatch, sid, texts, **choice))["imported"] == 1
    assert _texts(sid) == [essay(3), VERSIONS[1]]
    assert _canvas(live_client, monkeypatch, sid, texts, near_copy="maybe").status_code == 422
    two = {"4": essay(8), "5": essay(9)}
    assert _canvas(live_client, monkeypatch, sid, two, near_copy="add").status_code == 422
    # One that arrives while Canvas is read is caught at the save.
    done = []

    def arrives():
        if not done:
            done.append(1)
            _ok(live_client.post(f"/students/{sid}/baseline", json={"text": essay(8) + " Thanks."}))

    out = _ok(_canvas(live_client, monkeypatch, sid, {"4": essay(8)}, meanwhile=arrives))
    assert out["imported"] == 0 and len(out["near_copies"]) == 1, out


# ── One worksheet, different answers (2026-12-22 review) ─────────────────────

QUESTIONS = essay(900, 110)


def _worksheet(week: int) -> str:
    """The same printed questions under answers that share nothing."""
    return QUESTIONS + " " + essay(910 + week, 77)


def test_different_answers_on_one_worksheet_can_be_added_and_all_count(ws):
    client, T, sid, _S = ws
    _ok(_add(client, sid, T, _worksheet(0)))
    for week in (1, 2):
        asked = _add(client, sid, T, _worksheet(week))
        assert asked.status_code == 409
        near = asked.json()["near_copy"]
        assert near["band"] == "ask" and near["choices"] == ["keep", "add"]
        assert "same worksheet are different papers" in asked.json()["detail"]
        _ok(_add(client, sid, T, _worksheet(week), near_copy="add"))
    assert _ok(client.get(f"/students/{sid}", headers=T))["near_copy_groups"] == []
    assert _ok(client.get(f"/students/{sid}/readiness", headers=T))["approved_count"] == 3
    body = _ok(client.post(f"/students/{sid}/score", json={"text": _worksheet(3)}, headers=T))
    assert not body.get("already_on_file")


def test_a_supervised_paper_says_so_before_it_is_replaced(ws):
    client, T, sid, _S = ws
    _ok(_add(client, sid, T, HERO))
    repo = get_repository()
    state = repo.get(sid)
    state.samples[0].provenance = "proctored"
    repo.put(state)
    refused = _add(client, sid, T, VERSIONS[1])
    assert "written under supervision" in refused.json()["detail"]
    assert refused.json()["near_copy"]["papers"][0]["supervised"] is True


def test_removing_a_paper_kept_without_text_leaves_the_others(ws):
    client, T, sid, _S = ws
    _ok(_add(client, sid, T, HERO))
    repo = get_repository()
    state = repo.get(sid)
    first = state.samples[0]
    state.samples = [first, *(type(first)(**{**vars(first), "text": ""}) for _ in range(3))]
    repo.put(state)
    gone = client.delete(
        f"/students/{sid}/samples/2", params={"text_sha256": text_digest("")}, headers=T
    )
    assert _ok(gone)["removed"] == 1 and repo.get(sid).sample_count == 3


def test_a_copy_that_stood_for_its_set_hands_its_place_on(ws):
    """The new paper is part of the first paper on file; the second is a copy
    of the first alone. With the first left out, the second counts."""
    client, T, sid, _S = ws
    a, b = essay(5, 200), essay(6, 200)
    _ok(_add(client, sid, T, f"{a} {b}"))
    repo = get_repository()
    state = repo.get(sid)
    first = state.samples[0]
    others = [type(first)(**{**vars(first), "text": x}) for x in (b, essay(7), essay(8))]
    state.samples = [first, *others]
    repo.put(state)
    r = client.post(f"/students/{sid}/score", json={"text": a}, headers=T)
    assert r.status_code == 200, r.text
