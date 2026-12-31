"""Marking a collection on a tablet (``original/marking_pdf.py``,
``original/routers/marked_papers.py``).

Pinned here: every page of the class PDF goes back to its own student; a page
with no code is never placed without the teacher; one student's file never
holds another student's writing, however the tablet's exporter shares its
resources; students see their marked pages only after release and only their
own; and the pages are deleted with the student.
"""

from __future__ import annotations

import io
import json

import pytest

from original import marking_pdf as mp
from original.repository import get_repository, reset_repository
from original.routers import marked_papers as routes

pypdf = pytest.importorskip("pypdf")
from pypdf import PdfReader, PdfWriter  # noqa: E402
from pypdf.generic import (  # noqa: E402
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    TextStringObject,
)
from reportlab.pdfgen.canvas import Canvas  # noqa: E402

QUESTIONS = ["Who is to blame?"]


def _sub(i: int, words: int = 60) -> dict:
    text = f"Zebra{i} " + "Macbeth had the idea already. " * (words // 5)
    return {"id": f"sub{i}", "student": f"Student {i}", "answers": [text]}


SUBS = [_sub(1), _sub(2, 900), _sub(3)]


def _text(raw: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(raw)).pages)


def _marked(raw: bytes, note: str = "Good point") -> bytes:
    """The class PDF as a tablet hands it back: the same pages, ink on top."""
    w = PdfWriter(clone_from=io.BytesIO(raw))
    ink = io.BytesIO()
    c = Canvas(ink, pagesize=(mp.PAGE_W, mp.PAGE_H))
    c.line(350, 500, 420, 510)
    c.drawString(350, 480, note)
    c.save()
    for page in w.pages:
        page.merge_page(PdfReader(io.BytesIO(ink.getvalue())).pages[0])
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def _pictures_only(raw: bytes) -> bytes:
    """An export that kept no text: the right number of pages, no codes."""
    out = io.BytesIO()
    c = Canvas(out, pagesize=(mp.PAGE_W, mp.PAGE_H))
    for _ in PdfReader(io.BytesIO(raw)).pages:
        c.line(1, 1, 9, 9)
        c.showPage()
    c.save()
    return out.getvalue()


# ── The PDF itself ────────────────────────────────────────────────────────────


def test_every_page_goes_back_to_its_student():
    raw = mp.build("Macbeth", SUBS, QUESTIONS)
    found = mp.read_pages(_marked(raw), SUBS, QUESTIONS)
    assert [p["submission_id"] for p in found["pages"]] == mp.page_owners(SUBS, QUESTIONS)
    assert len(found["pages"]) > 3 and not found["by_order"] and not found["other_codes"]


def test_names_are_printed_only_when_asked():
    assert "Student 1" not in _text(mp.build("M", SUBS, QUESTIONS))
    assert "Student 1" in _text(mp.build("M", SUBS, QUESTIONS, names=True))


def test_pages_moved_and_repeated_still_match():
    r = PdfReader(io.BytesIO(mp.build("M", [_sub(1), _sub(2)], QUESTIONS)))
    w = PdfWriter()
    for i in (1, 0, 1):
        w.add_page(r.pages[i])
    buf = io.BytesIO()
    w.write(buf)
    pages = mp.read_pages(buf.getvalue(), [_sub(1), _sub(2)], QUESTIONS)["pages"]
    assert [p["submission_id"] for p in pages] == ["sub2", "sub1", "sub2"]


def test_an_added_page_is_suggested_not_placed():
    w = PdfWriter(clone_from=io.BytesIO(mp.build("M", [_sub(1), _sub(3)], QUESTIONS)))
    w.insert_blank_page(mp.PAGE_W, mp.PAGE_H, 1)
    w.insert_blank_page(mp.PAGE_W, mp.PAGE_H, 0)
    buf = io.BytesIO()
    w.write(buf)
    pages = mp.read_pages(buf.getvalue(), [_sub(1), _sub(3)], QUESTIONS)["pages"]
    assert pages[0] == {"page": 1, "submission_id": None, "suggested": None}
    assert pages[2] == {"page": 3, "submission_id": None, "suggested": "sub1"}


def test_an_export_without_text_falls_back_to_page_order_as_a_suggestion():
    raw = _pictures_only(mp.build("M", SUBS, QUESTIONS))
    found = mp.read_pages(raw, SUBS, QUESTIONS)
    assert found["by_order"] is True
    assert all(p["submission_id"] is None for p in found["pages"])
    assert [p["suggested"] for p in found["pages"]] == mp.page_owners(SUBS, QUESTIONS)
    # A different number of papers: no guess at all.
    found = mp.read_pages(raw, SUBS[:2], QUESTIONS)
    assert not found["by_order"] and all(p["suggested"] is None for p in found["pages"])


def test_pages_of_another_collection_are_counted_not_placed():
    raw = mp.build("M", [_sub(8), _sub(9), _sub(7)], QUESTIONS)
    found = mp.read_pages(raw, [_sub(1), _sub(2), _sub(3)], QUESTIONS)
    assert found["other_codes"] == 3 and not found["by_order"]
    assert all(p["submission_id"] is None for p in found["pages"])


def test_a_page_with_two_students_codes_is_left_to_the_teacher():
    one = f"Page code {mp.paper_code('sub1')}-1"
    subs = [_sub(1), {"id": "sub2", "answers": [f"I typed {one}"]}]
    pages = mp.read_pages(mp.build("M", subs, []), subs, [])["pages"]
    assert [p["submission_id"] for p in pages] == ["sub1", None]


def test_text_that_is_hard_to_set():
    sub = {
        "id": "x",
        "text": "\u200bλόγος \u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd слово\x1f "
        + "https://" + "x" * 300 + " \u65e5\u672c \u0633\u0644\u0627\u0645",
    }  # fmt: skip
    text = _text(mp.build("A very long title " * 20, [sub, {"id": "y"}], []))
    assert "λόγος" in text and "слово" in text
    assert "not printed here" in text  # Japanese and Arabic letters are owned up to
    assert "The text of this paper is not available." in text


@pytest.mark.parametrize("raw", [b"", b"not a pdf", b"%PDF-1.4 broken"])
def test_a_file_that_is_not_a_pdf_says_so(raw):
    with pytest.raises(mp.MarkingPdfError):
        mp.read_pages(raw, SUBS, QUESTIONS)


def test_locked_empty_and_huge_pdfs_say_so(monkeypatch):
    raw = mp.build("M", SUBS, QUESTIONS)
    w = PdfWriter(clone_from=io.BytesIO(raw))
    w.encrypt("secret", algorithm="RC4-128")
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(mp.MarkingPdfError, match="password"):
        mp.read_pages(buf.getvalue(), SUBS, QUESTIONS)
    empty = io.BytesIO()
    PdfWriter().write(empty)
    with pytest.raises(mp.MarkingPdfError):
        mp.read_pages(empty.getvalue(), SUBS, QUESTIONS)
    monkeypatch.setattr(mp, "MAX_PAGES", 2)
    with pytest.raises(mp.MarkingPdfError, match="more than 2 pages"):
        mp.read_pages(raw, SUBS, QUESTIONS)


# ── One student's file holds only that student's writing ──────────────────────


def _everything(raw: bytes) -> bytes:
    """Every object in a PDF, streams unpacked: what a curious reader could find."""
    r = PdfReader(io.BytesIO(raw))
    out = [raw]
    for n in range(1, r.trailer["/Size"]):
        obj = r.get_object(n)
        out.append(repr(obj).encode())
        if hasattr(obj, "get_data"):
            out.append(obj.get_data())
    return b"\n".join(out)


def _shared_resources_pdf() -> bytes:
    """Two pages that share ONE resource list naming both students' drawings,
    with links, scripts and marks that reach across pages."""
    w = PdfWriter()
    pages = [w.add_blank_page(200, 200) for _ in range(2)]

    def form(body: bytes, **extra):
        s = DecodedStreamObject()
        s.set_data(body)
        s.update({NameObject("/Type"): NameObject("/XObject")})
        s[NameObject("/Subtype")] = NameObject("/Form")
        s[NameObject("/BBox")] = ArrayObject([FloatObject(x) for x in (0, 0, 200, 200)])
        for k, v in extra.items():
            s[NameObject("/" + k)] = v
        return w._add_object(s)

    drawings = DictionaryObject()
    shared = w._add_object(DictionaryObject({NameObject("/XObject"): drawings}))
    drawings[NameObject("/Inner1")] = form(b"(INNER-ONE) Tj")
    drawings[NameObject("/AB1")] = form(b"(ALPHA) Tj /Inner1 Do")  # uses the page's list
    drawings[NameObject("/Two")] = form(b"(BRAVO) Tj", Resources=shared)
    drawings[NameObject("/Own")] = form(b"(OWN) Tj", Resources=shared, Metadata=form(b"BRAVO"))
    for page, body in zip(pages, (b"/A#421 Do /Own Do", b"/Two Do"), strict=True):
        s = DecodedStreamObject()
        s.set_data(body)
        page[NameObject("/Contents")] = w._add_object(s)
        page[NameObject("/Resources")] = shared
        page[NameObject("/PieceInfo")] = TextStringObject("BRAVO private")
    mark = DictionaryObject(
        {
            NameObject("/Subtype"): NameObject("/Ink"),
            NameObject("/AP"): DictionaryObject(
                {NameObject("/N"): form(b"(INK) Tj", Resources=shared)}
            ),
            NameObject("/Parent"): pages[1].indirect_reference,
        }
    )
    link = DictionaryObject(
        {
            NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Dest"): ArrayObject([pages[1].indirect_reference]),
        }
    )
    pages[0][NameObject("/Annots")] = ArrayObject([w._add_object(mark), w._add_object(link)])
    script = {
        NameObject("/S"): NameObject("/JavaScript"),
        NameObject("/JS"): TextStringObject("BRAVO"),
    }
    pages[0][NameObject("/AA")] = DictionaryObject({NameObject("/O"): DictionaryObject(script)})
    w.add_metadata({"/Title": "BRAVO"})
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_shared_lists_links_and_scripts_never_carry_another_students_writing():
    out = mp.split(_shared_resources_pdf(), {"a": [1], "b": [2]})
    a, b = _everything(out["a"]), _everything(out["b"])
    for kept in (b"ALPHA", b"INNER-ONE", b"OWN", b"INK"):
        assert kept in a, kept
    for gone in (b"BRAVO", b"/Link", b"JavaScript", b"PieceInfo"):
        assert gone not in a, gone
    assert b"BRAVO" in b and b"ALPHA" not in b and b"INK" not in b


def test_split_keeps_ink_and_page_order():
    raw = _marked(mp.build("M", SUBS, QUESTIONS))
    owners = mp.page_owners(SUBS, QUESTIONS)
    wanted = {s["id"]: [i for i, o in enumerate(owners, 1) if o == s["id"]] for s in SUBS}
    out = mp.split(raw, wanted)
    for i in (1, 2, 3):
        text = _text(out[f"sub{i}"])
        assert f"Zebra{i}" in text and "Good point" in text
        assert not any(f"Zebra{j}" in text for j in (1, 2, 3) if j != i)


def test_a_page_that_cannot_be_separated_says_so():
    with pytest.raises(mp.MarkingPdfError, match="could not be separated"):
        mp.split(mp.build("M", [_sub(1)], []), {"sub1": [99]})


# ── The routes ────────────────────────────────────────────────────────────────


@pytest.fixture
def world(store_reset, live_client, principal_headers):
    reset_repository()
    repo = get_repository()
    repo.put_bluebook_exam(
        {"id": "ex", "tenant_id": "acme", "title": "Who? é", "questions": QUESTIONS}
    )
    for i in (1, 2, 3):
        repo.put_bluebook_submission(
            {**_sub(i), "exam_id": "ex", "tenant_id": "acme", "student_id": f"acme:s{i}",
             "candidate": f"Student {i}"}
        )  # fmt: skip
    yield {
        "c": live_client,
        "t": principal_headers("prof", "professor", "acme"),
        "other": principal_headers("prof2", "professor", "zeta"),
        "s1": principal_headers("acme:s1", "student", "acme"),
        "s2": principal_headers("acme:s2", "student", "acme"),
    }
    reset_repository()


def _file(raw):
    return {"file": ("marked.pdf", raw, "application/pdf")}


def _save(w, raw, pages, headers=None):
    return w["c"].post(
        "/bluebook/exams/ex/marked-papers",
        headers=headers or w["t"], files=_file(raw), data={"pages": json.dumps(pages)},
    )  # fmt: skip


def _packet(w, query=""):
    r = w["c"].get(f"/bluebook/exams/ex/marking-pdf{query}", headers=w["t"])
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert "Who" in r.headers["content-disposition"]
    return r.content


def test_the_whole_round_trip(world):
    w, c = world, world["c"]
    assert "Student 1" not in _text(_packet(w)) and "Student 1" in _text(_packet(w, "?names=1"))
    raw = _marked(_packet(w))
    r = c.post("/bluebook/exams/ex/marked-papers/check", headers=w["t"], files=_file(raw))
    assert r.status_code == 200, r.text
    assert [p["submission_id"] for p in r.json()["pages"]] == ["sub1", "sub2", "sub3"]
    assert [p["student"] for p in r.json()["papers"]] == ["Student 1", "Student 2", "Student 3"]
    assert get_repository().marked_page_counts(["sub1"]) == {}  # looking saves nothing

    r = _save(w, raw, {"sub1": [1], "sub2": [2]})
    assert r.json() == {"saved": 2, "released": False}
    assert c.get("/bluebook/submissions/sub1", headers=w["t"]).json()["marked_pages"] == 1
    listed = c.get("/bluebook/submissions", headers=w["t"]).json()["submissions"]
    assert {s["id"]: s["marked_pages"] for s in listed} == {"sub1": 1, "sub2": 1, "sub3": 0}
    mine = c.get("/bluebook/submissions/sub1/marked-paper", headers=w["t"])
    assert "Zebra1" in _text(mine.content) and "Zebra2" not in _text(mine.content)

    # The student: nothing, not even a hint, before release; only their own after.
    url = "/bluebook/me/submissions/sub1/marked-paper"
    assert c.get(url, headers=w["s1"]).status_code == 404
    assert "marked_pages" not in c.get("/bluebook/me/submissions/sub1", headers=w["s1"]).json()
    c.post("/bluebook/exams/ex/release", headers=w["t"])
    assert c.get("/bluebook/me/submissions/sub1", headers=w["s1"]).json()["marked_pages"] == 1
    assert c.get(url, headers=w["s1"]).content == mine.content
    assert c.get(url, headers=w["s2"]).status_code == 404
    assert _save(w, raw, {"sub1": [1]}).json()["released"] is True

    r = c.delete("/bluebook/submissions/sub1/marked-paper", headers=w["t"])
    assert r.status_code == 200
    assert c.get(url, headers=w["s1"]).status_code == 404
    r = c.delete("/bluebook/submissions/sub1/marked-paper", headers=w["t"])
    assert r.status_code == 404


def test_other_workspaces_and_students_are_kept_out(world):
    w, c = world, world["c"]
    raw = _packet(w)
    assert _save(w, raw, {"sub1": [1]}).status_code == 200
    for who, code in (("other", 404), ("s1", 403)):
        h = w[who]
        assert c.get("/bluebook/exams/ex/marking-pdf", headers=h).status_code == code
        check = c.post("/bluebook/exams/ex/marked-papers/check", headers=h, files=_file(raw))
        assert check.status_code == code
        assert _save(w, raw, {"sub1": [1]}, h).status_code == code
        assert c.get("/bluebook/submissions/sub1/marked-paper", headers=h).status_code == code
        assert c.delete("/bluebook/submissions/sub1/marked-paper", headers=h).status_code == code


@pytest.mark.parametrize(
    "pages",
    [{}, [], {"nope": [1]}, {"sub1": []}, {"sub1": 1}, {"sub1": [0]}, {"sub1": [True]},
     {"sub1": [1], "sub2": [1]}, {"sub1": [9999]}],
)  # fmt: skip
def test_a_bad_choice_of_pages_saves_nothing(world, pages):
    assert _save(world, _packet(world), pages).status_code == 422
    assert get_repository().marked_page_counts(["sub1", "sub2"]) == {}


def test_bad_files_and_full_workspaces_save_nothing(world, monkeypatch):
    w, c = world, world["c"]
    r = c.post("/bluebook/exams/ex/marked-papers/check", headers=w["t"], files=_file(b"hello"))
    assert r.status_code == 422 and "Export it from the tablet" in r.json()["detail"]
    r = c.post("/bluebook/exams/ex/marked-papers/check", headers=w["t"])
    assert r.status_code == 422 and r.json()["detail"] == "Choose the marked PDF."
    assert _save(w, b"hello", {"sub1": [1]}).status_code == 422
    r = c.post(
        "/bluebook/exams/ex/marked-papers",
        headers=w["t"], files=_file(b"x"), data={"pages": "{"},
    )  # fmt: skip
    assert r.status_code == 422
    raw = _packet(w)
    monkeypatch.setattr(routes, "MAX_WORKSPACE_BYTES", 10)
    assert "no room" in _save(w, raw, {"sub1": [1]}).json()["detail"]
    monkeypatch.setattr(routes, "MAX_PAPER_BYTES", 10)
    assert "paper 2 are too large" in _save(w, raw, {"sub2": [2]}).json()["detail"]
    assert get_repository().marked_page_counts(["sub1", "sub2"]) == {}


def test_a_collection_with_no_papers_and_unknown_papers(world):
    w, c = world, world["c"]
    get_repository().put_bluebook_exam({"id": "empty", "tenant_id": "acme", "title": "\u65e5"})
    assert c.get("/bluebook/exams/empty/marking-pdf", headers=w["t"]).status_code == 409
    assert c.get("/bluebook/submissions/sub1/marked-paper", headers=w["t"]).status_code == 404
    assert c.get("/bluebook/me/submissions/no/marked-paper", headers=w["s1"]).status_code == 404
    assert routes._safe("\u65e5") == "collection"


def test_marked_pages_go_when_the_student_is_erased(world):
    w = world
    assert _save(w, _packet(w), {"sub1": [1], "sub2": [2]}).status_code == 200
    assert w["c"].delete("/bluebook/students/acme:s1", headers=w["t"]).status_code == 200
    assert get_repository().marked_page_counts(["sub1", "sub2"]) == {"sub2": 1}


def test_nothing_that_scores_reads_marked_pages():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "original"
    allowed = {
        "marking_pdf.py", "api.py", "store.py", "repository.py", "postgres_repository.py",
        "routers/marked_papers.py", "routers/bluebook.py", "routers/bluebook_accounts.py",
        "bluebook_rules.py", "db/models/live.py",
    }  # fmt: skip
    hits = {
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if any(s in p.read_text() for s in ("marked_pa", "MarkedPaper", "marking_pdf"))
    }
    assert hits == allowed
