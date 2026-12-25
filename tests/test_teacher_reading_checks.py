"""T7, T8 and R6: when Original cannot tell, and a paper that is already on file."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from original import evidence as ev
from original import on_file, voice
from original.approved_papers import near_copy_groups
from original.missing_marks import FEW_CAPITALS, FEW_END_MARKS, missing_marks
from original.routers import students_scoring as ss

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "demo" / "original"
WRITERS = ROOT / "validation" / "adversarial" / "corpus" / "riddell_juola" / "baselines"
SID = "reading_checks"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _papers(writer: str = "00b941", n: int = 4) -> list[str]:
    files = sorted((WRITERS / writer).glob("*.txt"))
    texts = [f.read_text(encoding="utf-8") for f in files]
    return [t for t in texts if len(t.split()) >= 400][:n]


def _change(text: str, pattern: str, every: int, change) -> str:
    """``change`` applied to one match of ``pattern`` in ``every``."""
    count = iter(range(10**6))
    return re.sub(pattern, lambda m: m.group() if next(count) % every else change(m), text)


def _no_capitals(text: str, every: int = 1) -> str:
    return _change(text, r"[.!?][\"')]*\s+(?!I\b)[A-Z]", every, lambda m: m.group().lower())


def _no_end_marks(text: str, every: int = 1) -> str:
    return _change(text, r"[.!?](?=\s)", every, lambda m: "")


# ── Missing capitals and end marks ───────────────────────────────────────────


def test_a_paper_without_sentence_capitals_or_end_marks_is_told_apart():
    text = _papers()[3]
    assert missing_marks(text) == []
    assert missing_marks(_no_capitals(text)) == [FEW_CAPITALS]
    assert FEW_END_MARKS in missing_marks(_no_end_marks(text))
    # A quarter of them missing is a usual hurried paper: nothing fires.
    assert missing_marks(_no_capitals(text, every=4)) == []
    assert missing_marks(_no_end_marks(text, every=4)) == []


def test_short_forms_initials_dots_and_speech_are_not_missing_capitals():
    text = (
        "Bring fruit, e.g. the apples. Dr. adams and J. k. rowling met at 5 p.m. in town. "
        "We waited... and waited. \"Why?\" he asked. 'Go!' she said. It rained. We left. "
        "They read pp. 4 to 6, i.e. the end. She slept. He ran."
    )
    assert missing_marks(text) == []


def test_a_title_in_mid_sentence_is_not_a_missing_end_mark():
    text = "We read The Lord of the Rings and then The Hobbit. " * 6
    assert missing_marks(text) == []
    run_on = "we went home The dog ran out Then we ate and slept We woke up late. " * 3
    assert FEW_END_MARKS in missing_marks(run_on)
    assert missing_marks("") == []
    assert missing_marks("word " * 80) == [FEW_END_MARKS]


def test_each_check_gives_its_own_reason_after_the_length_ones():
    out = ev.cant_tell_triggers(
        thin_baseline=False,
        floor=3,
        paper_words=100,
        near_copies={"sentence": "Two of them.", "different": 1},
        missing_marks=[FEW_CAPITALS, FEW_END_MARKS],
        past_marks=True,
    )
    assert [t["code"] for t in out] == [
        "near_copy",
        "short_paper",
        "few_capitals",
        "few_end_marks",
        "past_marks",
    ]
    assert out[0]["reason"] == (
        "Two of them. That leaves 1 different paper, and Original needs at least 3."
    )
    assert "do not start with a capital letter" in out[2]["reason"]
    assert "no period, question mark or exclamation point" in out[3]["reason"]
    assert out[2]["help"] == out[3]["help"] == ev.MISSING_MARKS_HELP
    enough = {"sentence": "Two of them.", "different": 3}
    assert ev.cant_tell_triggers(thin_baseline=False, floor=3, near_copies=enough) == []


# ── The score route ──────────────────────────────────────────────────────────


@pytest.fixture
def client(live_client, store_reset, monkeypatch):
    monkeypatch.setenv("MIN_BASELINE_SAMPLES", "3")
    monkeypatch.setenv("RULE_D_OBSERVATION", "off")
    monkeypatch.setenv("CLASS_READING", "off")
    return live_client


def _add(client, texts, sid=SID):
    for i, text in enumerate(texts):
        r = client.post(
            f"/students/{sid}/baseline",
            json={
                "text": text,
                "provenance": "verified",
                "assignment": f"Essay {i + 1}",
                "submitted_at": f"2026-0{i + 1}-01",
            },
        )
        assert r.status_code == 200, r.text[:300]


def _score(client, text, sid=SID, route="score", status=200):
    r = client.post(f"/students/{sid}/{route}", json={"text": text})
    assert r.status_code == status, r.text[:300]
    return r.json()


def _codes(body) -> list[str]:
    return [c["code"] for c in body["preliminary"]["cant_tell"]]


def test_a_paper_without_capitals_reads_cant_tell_and_keeps_its_number(client, monkeypatch):
    texts = _papers()
    _add(client, texts[:3])
    text = _no_capitals(texts[3])
    body = _score(client, text)
    assert "few_capitals" in _codes(body)
    assert body["preliminary"]["verdict"] == "inconclusive"
    assert "notices" not in body["preliminary"] and "already_on_file" not in body
    # Display only: without the check the distance and the action are the same.
    monkeypatch.setattr(ss, "_reading_checks", lambda *a: 1 / 0)
    plain = _score(client, text)
    assert "few_capitals" not in _codes(plain)
    assert plain["authorship"]["deviation_score"] == body["authorship"]["deviation_score"]
    assert plain["recommendation"]["action"] == body["recommendation"]["action"]


def test_past_papers_without_end_marks_make_the_reading_cant_tell(client):
    texts = _papers()
    _add(client, [_no_end_marks(texts[0]), *texts[1:3]])
    assert "past_marks" in _codes(_score(client, texts[3]))


def test_copies_stored_before_the_check_count_once_and_the_teacher_is_told(client, store_reset):
    texts = _papers()
    _add(client, texts[:3])
    state = store_reset.get(SID)
    second = state.samples[1]
    longer = second.text + " One more line at the end."
    copy = type(second)(**{**vars(second), "text": longer})
    state.samples = [*state.samples, copy]
    store_reset.put(state)
    body = _score(client, texts[3])
    assert "near_copy" not in _codes(body)
    [notice] = body["preliminary"]["notices"]
    assert notice["code"] == "near_copy"
    assert notice["text"] == (
        "Two of the past papers are almost the same, so they count as one. "
        "That leaves 3 different papers."
    )


# ── A paper already on file ──────────────────────────────────────────────────


def test_a_paper_on_file_is_compared_with_the_others_only(client, store_reset):
    texts = _papers()
    _add(client, texts)
    _add(client, texts[:3], sid="never_had_it")
    before = [(s.text, s.assignment) for s in store_reset.get(SID).samples]

    body = _score(client, texts[3])
    other = _score(client, texts[3], sid="never_had_it")

    assert body["already_on_file"] == [
        {"title": "Essay 4", "submitted_at": "2026-04-01", "share": 1.0}
    ]
    assert body["preliminary"]["notices"][0] == {
        "code": "already_on_file",
        "text": on_file.ON_FILE_NOTE,
    }
    assert "already_on_file" not in other
    for key in ("authorship", "interference", "recommendation", "feature_vector"):
        assert body[key] == other[key], key
    assert body["baseline_vector"] == other["baseline_vector"]
    assert len(body["evidence"]["baseline_papers"]) == 3
    assert body["baseline_integrity"]["n_baselines"] == 3
    assert [(s.text, s.assignment) for s in store_reset.get(SID).samples] == before


def test_too_few_other_papers_gives_words_and_no_number(client):
    texts = _papers()
    _add(client, texts[:3])
    for route in ("score", "score/blend"):
        detail = _score(client, texts[0], route=route, status=422)["detail"]
        assert detail["code"] == "already_on_file"
        assert detail["have"] == 2 and detail["required"] == 3
        assert "It can't compare: only 2 other papers." in detail["message"]


def test_the_section_view_leaves_the_copy_out_too(client):
    texts = _papers()
    _add(client, texts)
    _add(client, texts[:3], sid="never_had_it")
    mine = _score(client, texts[3], route="score/blend")
    other = _score(client, texts[3], sid="never_had_it", route="score/blend")
    assert mine.pop("already_on_file")[0]["title"] == "Essay 4"
    assert mine == other


def test_rule_d_rows_are_unchanged_when_a_paper_on_file_is_scored(client, monkeypatch):
    from original.rule_d import service

    monkeypatch.setenv("RULE_D_OBSERVATION", "on")
    texts = _papers()
    _add(client, texts)
    peers = [d.name for d in sorted(WRITERS.iterdir()) if d.name != "00b941"]
    peers = [p for p in peers if len(_papers(p, 3)) == 3][:3]
    for peer in peers:
        _add(client, _papers(peer, 3), sid=f"peer_{peer}")
    repo = ss._repo()
    service.sync_profiles(repo, repo.get(SID), ss.feature_vector)
    rows = repo.get_rule_d_profiles(SID)
    assert len(rows) == 4
    assert _score(client, texts[3])["rule_d"]["status"] == "observed"
    assert set(repo.get_rule_d_profiles(SID)) == set(rows)


def test_only_this_students_rows_are_kept():
    calls = []
    repo = SimpleNamespace(
        delete_rule_d_profiles=lambda sid, keep: calls.append(sid) or 1, other="kept"
    )
    kept = on_file.KeepProfiles(repo, "me")
    assert kept.delete_rule_d_profiles("me", keep=set()) == 0
    assert kept.delete_rule_d_profiles("peer", keep=set()) == 1
    assert calls == ["peer"] and kept.other == "kept"


def test_the_reduced_student_is_never_saved(client, store_reset):
    from original.store import _serialize

    texts = _papers()
    _add(client, texts)
    state = store_reset.get(SID)
    others = on_file.leave_out_copies(state, None, texts[0])
    assert len(others.state.samples) == 3 and others.sources is None
    with pytest.raises(ValueError, match="refusing to store"):
        _serialize(others.state)
    untouched = on_file.leave_out_copies(state, ["a"] * 4, "A quite different short text.")
    assert untouched.state is state and untouched.copies == []


def test_the_repaired_measurement_is_planned_on_the_papers_that_are_left(client, monkeypatch):
    # The copy on file carries no fs3 measurement; the others do.
    texts = _papers()
    monkeypatch.setenv("UPLOAD_ALSO_MEASURE", "fs3")
    _add(client, texts[:3])
    monkeypatch.delenv("UPLOAD_ALSO_MEASURE")
    _add(client, texts[3:])
    monkeypatch.setenv("FEATURE_SET", "3")
    assert _score(client, texts[3])["measurement"]["used"] == "fs3"


def test_the_words_for_how_few_papers_are_left():
    assert "It can't compare: no other papers. It needs" in on_file.too_few_others(0, 3)
    assert "only 1 other paper. It needs at least 3." in on_file.too_few_others(1, 3)


def test_which_past_papers_are_copies_of_each_other():
    a, b, c = _papers(n=3)
    samples = [SimpleNamespace(text=t) for t in (a, b, a + " More.", c, b, "", a)]
    groups = near_copy_groups(samples)
    assert groups == [[0, 2, 6], [1, 4]]
    assert on_file.copies_sentence(groups).startswith("Some of the past papers")
    assert on_file.copies_sentence(groups[:1]).startswith("Three of the past papers")


# ── A lone "Notes" line that cuts the paper ──────────────────────────────────


def test_a_lone_heading_line_that_cut_the_paper_is_said(client, monkeypatch):
    texts = _papers()
    _add(client, texts[:3])
    half = texts[3].split(". ")
    cut = ". ".join(half[: len(half) // 2]) + ".\nNotes\n" + ". ".join(half[len(half) // 2 :])
    notices = _score(client, cut)["preliminary"]["notices"]
    assert [n["code"] for n in notices] == ["cut_off"]
    assert "stopped reading at the line “Notes”" in notices[0]["text"]
    assert ev.cut_off_note(texts[3]) is None
    assert ev.cut_off_note(texts[3] + "\nReferences\nSmith, J. A Book.") is None
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    assert ev.cut_off_note(cut) is None


# ── Who may ask, and when Original is paused ─────────────────────────────────


@pytest.mark.parametrize("route", ["score", "score/blend"])
def test_a_student_session_is_refused(client, route):
    from fastapi import HTTPException

    from original.schemas import BlendDetectionRequest, ScoreSubmissionRequest

    texts = _papers()
    _add(client, texts[:3])
    request = SimpleNamespace(
        state=SimpleNamespace(principal=SimpleNamespace(role="student", user_id=SID))
    )
    call, body = {
        "score": (ss.score_submission, ScoreSubmissionRequest(text=texts[3])),
        "score/blend": (ss.score_blend, BlendDetectionRequest(text=texts[3])),
    }[route]
    with pytest.raises(HTTPException) as err:
        call(SID, body, request=request)
    assert err.value.status_code == 403
    assert err.value.detail == "Only staff can compare a paper with past writing."


def test_nothing_is_scored_while_the_language_model_is_missing(client, monkeypatch):
    from original.routers import language_guard

    texts = _papers()
    _add(client, texts[:3])
    monkeypatch.setattr(language_guard, "language_model_ready", lambda: False)
    for route in ("score", "score/blend"):
        assert _score(client, texts[3], route=route, status=503)["detail"] == language_guard.PAUSED


def test_the_field_never_reaches_a_student():
    assert "already_on_file" in voice.STAFF_ONLY_KEYS


# ── The page ─────────────────────────────────────────────────────────────────


@needs_node
def test_the_page_shows_each_notice_escaped():
    script = """
      const EV=require(process.argv[1]);
      const n=[{code:'cut_off',text:'the line “<b>Notes</b>”'},{code:'x',text:''},null];
      process.stdout.write(EV.noticesHtml({notices:n})+'|'+EV.noticesHtml({notices:[]})+'|'+
        EV.noticesHtml(null)+'|'+EV.clean(process.argv[2],'BLOCKED')+EV.clean(process.argv[3],'BLOCKED'));
    """
    said = [on_file.ON_FILE_NOTE, on_file.too_few_others(2, 3)]
    out = subprocess.run(
        ["node", "-e", script, str(SUITE / "js" / "evidence-view.js"), *said],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout
    assert out == (
        '<div class="notices" id="notices"><p data-code="cut_off">'
        "the line “&#60;b&#62;Notes&#60;/b&#62;”</p></div>||||".replace("||||", "|||")
        + "".join(said)
    )


def test_both_pages_show_notices_and_files_go_through_the_server():
    state = (SUITE / "writing-state.html").read_text(encoding="utf-8")
    assert state.count("EV.noticesHtml(S.result.preliminary)") == 2
    evidence = (SUITE / "evidence.html").read_text(encoding="utf-8")
    assert "EV.noticesHtml(d.result.preliminary)" in evidence
    assert "readAsText" not in state and "FileReader" not in state
    assert "showReadReport(rr)" in state and "report.notes" in state
    assert "EV.clean(d.detail.message,'')" in state
