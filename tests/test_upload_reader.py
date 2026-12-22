"""The upload reader reads what the teacher sees in the file, and says what it
did not read (``original.upload_utils.read_upload``).

.docx: text boxes, added suggested edits, form fields and long paragraphs in
tables are read, in document order; deleted, moved-away and hidden text is
not; an ordinary file reads byte for byte as before. .txt: the encodings a
teacher's computer writes. .pdf: pages that are pictures are named.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
from pathlib import Path

import pytest

from original import upload_utils as uu
from original.features.docx_facts import ParagraphFacts, encode, without_facts
from original.features.matter import DOCX_TAG, PAGE_BREAK, PDF_TAG

SAMPLES = Path(__file__).resolve().parents[1] / "validation/diagnostics/document_parts_v2/samples"
NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)
LONG = "This paragraph is long enough to be somebody's own writing, " + "word " * 20 + "end."
N_LONG = len(LONG.split())


def _run(text: str, props: str = "") -> str:
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'


def _p(inner: str) -> str:
    return f"<w:p>{inner}</w:p>"


def _box(*paragraphs: str) -> str:
    """A text box as Word writes it: the same words twice."""
    held = "<w:txbxContent>" + "".join(paragraphs) + "</w:txbxContent>"
    return (
        '<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wps:txbx>'
        f"{held}</wps:txbx></w:drawing></mc:Choice><mc:Fallback><w:pict><v:textbox>{held}"
        "</v:textbox></w:pict></mc:Fallback></mc:AlternateContent></w:r>"
    )


def _table(*cells: str) -> str:
    row = "".join(f"<w:tc>{c}</w:tc>" for c in cells)
    return f"<w:tbl><w:tblPr/><w:tr>{row}</w:tr></w:tbl>"


def _docx(*blocks: str, prepare=None) -> bytes:
    from docx import Document
    from docx.oxml import parse_xml

    doc = Document()
    if prepare is not None:
        prepare(doc)
    last = doc.element.body[-1]
    for block in blocks:
        tag, rest = block.split(">", 1)  # the outer element has no attributes here
        last.addprevious(parse_xml(f"{tag} {NS}>{rest}"))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _read(*blocks: str, prepare=None) -> tuple[str, uu.ReadReport]:
    text, report = uu.read_upload(_docx(*blocks, prepare=prepare), "paper.docx")
    return without_facts(text), report


# ── .docx: what is read ──────────────────────────────────────────────────────


def test_every_kind_of_visible_text_is_read_once_and_in_order():
    text, report = _read(
        _p(_run("BODY.")),
        _p('<w:ins w:id="1" w:author="a">' + _run("INSERTED.") + "</w:ins>"),
        _p('<w:del w:id="2" w:author="a"><w:r><w:delText>DELETED.</w:delText></w:r></w:del>'),
        _p('<w:moveFrom w:id="3" w:author="a">' + _run("MOVEDFROM.") + "</w:moveFrom>"),
        _p('<w:moveTo w:id="4" w:author="a">' + _run("MOVED.") + "</w:moveTo>"),
        _table(_p(_run("TABLE " + LONG)) + _table(_p(_run("NESTED " + LONG)))),
        "<w:sdt><w:sdtPr/><w:sdtContent>" + _p(_run("CONTROL.")) + "</w:sdtContent></w:sdt>",
        _p(_run("ANCHOR.") + _box(_p(_run("BOX ONE.")), _p(_run("BOX TWO.")))),
        _p('<w:fldSimple w:instr="REF x">' + _run("FIELD.") + "</w:fldSimple>"),
        _p(_run("LAST.") + _run("HIDDEN.", "<w:vanish/>")),
    )
    assert text.split("\n\n") == [
        "BODY.", "INSERTED.", "MOVED.", "TABLE " + LONG, "NESTED " + LONG, "CONTROL.",
        "ANCHOR.", "BOX ONE.", "BOX TWO.", "FIELD.", "LAST.",
    ]  # fmt: skip
    assert report.words_read == len(text.split())
    assert report.words_in_file == report.words_read + 1  # the hidden one
    assert report.notes == ()  # one word of 80 is too little to mention


def test_words_added_inside_a_sentence_join_it():
    text, _ = _read(
        _p(
            _run("We ")
            + '<w:ins w:id="1" w:author="a">'
            + _run("all ")
            + "</w:ins>"
            + '<w:del w:id="2" w:author="a"><w:r><w:delText>never </w:delText></w:r></w:del>'
            + _run("left ")
            + "<w:sdt><w:sdtPr/><w:sdtContent>"
            + _run("(Smith 2020)")
            + "</w:sdtContent></w:sdt>"
            + _run(".")
        )
    )
    assert text == "We all left (Smith 2020)."


def test_an_empty_form_fields_prompt_is_not_the_students_text():
    prompt = "<w:sdtPr><w:showingPlcHdr/></w:sdtPr><w:sdtContent>"
    text, report = _read(
        _p(_run("Mine.") + f"<w:sdt>{prompt}{_run(' Click here.')}</w:sdtContent></w:sdt>"),
        f"<w:sdt>{prompt}{_p(_run('Click here.'))}</w:sdtContent></w:sdt>",
    )  # fmt: skip
    assert text == "Mine." and report.words_in_file == 1


def test_a_cell_paragraph_is_read_from_25_words():
    at, under = " ".join(["word"] * 25), " ".join(["short"] * 24)
    text, report = _read(_p(_run("Body.")), _table(_p(_run(at)) + _p(_run(under)), _p("")))
    assert text == "Body.\n\n" + at
    assert (report.words_read, report.words_in_file) == (26, 50)
    assert report.notes == ("Read 26 of about 50 words. 24 are in a table and were not read.",)


def test_short_cells_leave_the_text_and_its_page_breaks_as_before():
    """A rubric changes nothing but the report, a page break inside it included."""
    before, after = _p(_run(LONG)), _p(_run("After."))
    rubric = _table(_p('<w:r><w:br w:type="page"/></w:r>' + _run("Ideas 5 4 3 2 1")))
    plain = uu.extract_text_from_bytes(_docx(before, after), "p.docx")
    assert uu.extract_text_from_bytes(_docx(before, rubric, after), "p.docx") == plain


def test_a_table_of_contents_word_built_is_left_out_and_reported():
    contents = (
        '<w:sdt><w:sdtPr><w:docPartObj><w:docPartGallery w:val="Table of Contents"/>'
        "</w:docPartObj></w:sdtPr><w:sdtContent>"
        + _p(_run("First chapter 1"))
        + "</w:sdtContent></w:sdt>"
    )
    sources = contents.replace("Table of Contents", "Bibliographies")
    text, report = _read(contents, _p(_run("Body text.")), sources)
    assert text == "Body text.\n\nFirst chapter 1"  # a list of sources is read, as a typed one is
    assert report.notes == (
        "Read 5 of about 8 words. 3 are in the table of contents and were not read.",
    )


# ── .docx: hidden text ───────────────────────────────────────────────────────


def _style(doc, name: str, kind: str, inner: str) -> None:
    from docx.oxml import parse_xml

    doc.styles.element.append(
        parse_xml(
            f'<w:style {NS} w:type="{kind}" w:styleId="{name}">'
            f'<w:name w:val="{name}"/>{inner}</w:style>'
        )
    )


def test_text_hidden_by_a_style_is_hidden_and_the_run_can_undo_it():
    def styles(doc):
        _style(doc, "Gone", "character", "<w:rPr><w:vanish/></w:rPr>")
        _style(doc, "Child", "character", '<w:basedOn w:val="Gone"/>')
        _style(doc, "Loop", "character", '<w:basedOn w:val="Loop"/>')
        _style(doc, "GonePara", "paragraph", "<w:rPr><w:vanish/></w:rPr>")

    para = '<w:pPr><w:pStyle w:val="GonePara"/></w:pPr>'
    text, report = _read(
        _p(_run("One.") + _run("secret one", '<w:rStyle w:val="Gone"/>')),
        _p(_run("Two.") + _run("secret two", '<w:rStyle w:val="Child"/>')),
        _p(_run("Three.", '<w:rStyle w:val="Loop"/>')),
        _p(_run("Four.", '<w:rStyle w:val="NoSuchStyle"/>')),
        _p(para + _run("secret three") + _run("Five.", '<w:vanish w:val="0"/>')),
        prepare=styles,
    )
    assert text.split() == ["One.", "Two.", "Three.", "Four.", "Five."]
    assert report.notes == ("Read 5 of about 11 words. 6 are hidden and were not read.",)


def test_a_text_box_hung_on_a_hidden_run_is_hidden():
    box = _box(_p(_run("in the box"))).replace("<w:r>", "<w:r><w:rPr><w:vanish/></w:rPr>", 1)
    text, report = _read(_p(_run("Seen.") + box))
    assert text == "Seen." and report.words_in_file == 4


# ── .docx: page breaks and fact lines ────────────────────────────────────────


def test_page_breaks_stay_where_they_are_around_a_text_box():
    brk = '<w:r><w:br w:type="page"/></w:r>'
    text, _ = _read(
        _p(_run("One.") + _box(_p(_run("Boxed."))) + brk),
        _p(_run("Two.") + _box(_p(brk + _run("Boxed on a new page.")))),
        _p(_run("Three.")),
    )
    assert text == (
        "One.\n\nBoxed." + PAGE_BREAK + "Two." + PAGE_BREAK + "Boxed on a new page.\n\nThree."
    )


def test_tables_do_not_set_the_bodys_usual_indent():
    """The body's own paragraphs keep the fact lines they had; an essay typed
    wholly into a table sets its own usual values."""

    def indented(text: str, left: int) -> str:
        return _p(f'<w:pPr><w:ind w:left="{left}"/></w:pPr>' + _run(text))

    cells = _table(indented(LONG, 720) + indented(LONG, 720))
    fact = encode(ParagraphFacts(False, 5, False, False, False, False, False)) + "\n"
    mixed = uu.extract_text_from_bytes(_docx(_p(_run(LONG)), cells), "p.docx")
    assert mixed == f"{LONG}\n\n{fact}{LONG}\n\n{fact}{LONG}{DOCX_TAG}"
    alone = uu.extract_text_from_bytes(_docx(cells), "p.docx")
    assert alone == f"{LONG}\n\n{LONG}{DOCX_TAG}"


#: SHA-256 of what the reader returned for each committed sample before this
#: change, fact lines, page markers and tags included.
BEFORE = {
    "apa_professional.docx": "0694cf97baebe8d7219e8f6c881b75a515109517cc974948d487edd04ebe03fa",
    "apa_student.docx": "19a886816be95df0168c4658c544e99886a310861cc67f50cf3e0583e2f1b8f5",
    "markdown_apa.docx": "c16ab6d98470ae005e344963fa7b23f441357567d85f46a77d6acb838cfcce01",
    "mla.docx": "785129023d51e38d466a29f2b9d3f9990448e324bfd14721f1eb8ae58b3432d5",
    "turabian.docx": "4d803b631c7e9b7d19610bf3bd2471ed358ad582acdd3d938d6922ee3fd1c182",
    "turabian_appendix.docx": "9d6d05c973b35be79f6136e86b88a2f0cd55992a77516d0abdb9b0701d41f9b6",
    "apa_professional.pdf": "24e6b47cacc0f28466b7be321775fbb55d33aa4526bad4769fcf2251ae83d156",
    "apa_student.pdf": "565685c8adab3c2bc6b964d39aa0557d4b4f91a17c4cc116932d1c19a0418904",
    "markdown_apa.pdf": "e052baf0e27942607cb469151d52f5b6cec48419b73cb32b807487c392421b0d",
    "mla.pdf": "bb220929a7b8b14b19b721c1cb7e67d1b405c31cd5f55113ffb27de6167ba0d7",
    "turabian.pdf": "f14cddde74ddc9a4f89493fcdb22f7510aa4c1411dd3ab308baf351089f8a8f9",
    "turabian_appendix.pdf": "8e7d8af8a4354b751b878cbdabacff85d180f4753800d46c3c89a0896f763b29",
}


@pytest.mark.parametrize("name", sorted(BEFORE))
def test_an_ordinary_file_reads_byte_for_byte_as_before(name):
    text, report = uu.read_upload((SAMPLES / name).read_bytes(), name)
    assert hashlib.sha256(text.encode()).hexdigest() == BEFORE[name]
    assert report.words_read == len(text.split())


# ── .docx: footnotes, and the sentence ───────────────────────────────────────


def _with_part(kind: str, xml: bytes):
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part

    def prepare(doc):
        base = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
        part = Part(PackURI(f"/word/{kind}.xml"), "application/xml", xml, doc.part.package)
        doc.part.relate_to(part, base + kind)
        doc.part.relate_to("https://example.org/footnotes", base + "footnotes", is_external=True)

    return prepare


@pytest.mark.parametrize("kind", ["footnotes", "endnotes"])
def test_words_in_notes_are_counted_and_never_read(kind):
    notes = (
        f"<w:{kind} {NS}><w:{kind[:-1]}>{_p(_run('See Smith, p. 4.'))}</w:{kind[:-1]}></w:{kind}>"
    )
    text, report = _read(_p(_run("Body.")), prepare=_with_part(kind, notes.encode()))
    assert text == "Body."
    assert report.notes == (
        "Read 1 of about 5 words. 4 are in footnotes or endnotes and were not read.",
    )


def test_unreadable_notes_never_fail_an_upload():
    text, report = _read(_p(_run("Body.")), prepare=_with_part("footnotes", b"<broken"))
    assert text == "Body." and report == uu.ReadReport(1, 1)


@pytest.mark.parametrize(
    ("words", "left_out", "says"),
    [
        (2000, {"table": 20}, ()),  # not more than 20 words, and 1%
        (2000, {"table": 21},
         ("Read 2,000 of about 2,021 words. 21 are in a table and were not read.",)),
        (98, {"hidden": 2}, ()),  # exactly 2%
        (48, {"table": 1}, ("Read 48 of about 49 words. 1 is in a table and was not read.",)),
        (420, {"table": 190},
         ("Read 420 of about 610 words. 190 are in a table and were not read.",)),
        (100, {"hidden": 5, "table": 40, "notes": 9},
         ("Read 100 of about 154 words. 40 are in a table, 9 are in footnotes or endnotes and "
          "5 are hidden. These words were not read.",)),
        (0, {}, ()),
    ],
)  # fmt: skip
def test_the_sentence_shows_only_when_enough_is_missing(words, left_out, says):
    from collections import Counter

    assert uu._left_out_notes(words, Counter(left_out)) == says


# ── .txt ─────────────────────────────────────────────────────────────────────

SAID = "\u201cIt\u2019s a caf\u00e9,\u201d she said. We left."
OLD_FORMAT = (
    "This file is in an old text format. Check that its quotation marks and accents look right."
)


@pytest.mark.parametrize(
    ("raw", "text", "notes"),
    [
        (SAID.encode("utf-8"), SAID, ()),
        (SAID.encode("utf-16"), SAID, ()),
        (b"\xfe\xff" + SAID.encode("utf-16-be"), SAID, ()),
        (SAID.encode("cp1252"), SAID, (OLD_FORMAT,)),
        (b"caf\xe9 \x81", "caf\u00e9 \ufffd",
         (OLD_FORMAT, "1 character in this file could not be read.")),
        # A UTF-8 file with broken bytes stays UTF-8, as it was read before.
        (SAID.encode() + b" \xff\xfe", SAID + " \ufffd\ufffd",
         ("2 characters in this file could not be read.",)),
    ],
)  # fmt: skip
def test_txt_encodings(raw, text, notes):
    got, report = uu.read_upload(raw, "essay.txt")
    assert got == text and report.notes == notes
    assert report.words_read == report.words_in_file == len(text.split())


@pytest.mark.parametrize("raw", [SAID.encode("utf-16-le"), "ok\0".encode("utf-16"), b"\x00\x01"])
def test_a_file_that_is_not_text_is_refused_in_plain_words(raw):
    with pytest.raises(uu.NotPlainTextError, match="^This file is not plain text"):
        uu.extract_text_from_bytes(raw, "essay.txt")


@pytest.mark.parametrize("raw", [SAID.encode(), SAID.encode("utf-8-sig"), b"plain\r\nlines"])
def test_a_utf8_file_keeps_the_duplicate_digest_it_had(raw):
    before = hashlib.sha256(raw.decode("utf-8", errors="replace").encode()).hexdigest()
    assert uu.text_digest(uu.extract_text_from_bytes(raw, "essay.txt")) == before


# ── .pdf ─────────────────────────────────────────────────────────────────────


def _pdf(pages: list[tuple[int, bool]]) -> bytes:
    """A PDF with, per page, that many words and a picture or not."""
    from pypdf import PdfWriter
    from pypdf.generic import (
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
        NumberObject,
    )

    def name(s: str) -> NameObject:
        return NameObject("/" + s)

    writer = PdfWriter()
    font = DictionaryObject()
    for key, value in (("Type", "Font"), ("Subtype", "Type1"), ("BaseFont", "Helvetica")):
        font[name(key)] = name(value)
    image = DecodedStreamObject()
    image.set_data(b"\x00")
    for key, value in (("Type", "XObject"), ("Subtype", "Image"), ("ColorSpace", "DeviceGray")):
        image[name(key)] = name(value)
    for key, size in (("Width", 1), ("Height", 1), ("BitsPerComponent", 8)):
        image[name(key)] = NumberObject(size)
    for words, picture in pages:
        page = writer.add_blank_page(width=600, height=800)
        resources = DictionaryObject({name("Font"): DictionaryObject({name("F1"): font})})
        draw = f"BT /F1 12 Tf 50 700 Td ({' '.join(['word'] * words)}) Tj ET"
        if picture:
            resources[name("XObject")] = DictionaryObject({name("Im0"): writer._add_object(image)})
            draw += " q 100 0 0 100 0 0 cm /Im0 Do Q"
        stream = DecodedStreamObject()
        stream.set_data(draw.encode())
        page[name("Resources")] = resources
        page[name("Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_a_pdf_page_that_is_a_picture_is_named():
    text, report = uu.read_upload(_pdf([(9, True), (4, True), (0, False), (5, True)]), "p.pdf")
    assert text.endswith(PDF_TAG)
    assert report == uu.ReadReport(18, None, ("Page 2 looks like a picture and was not read.",))


def test_a_pdf_without_picture_pages_has_nothing_to_report():
    assert uu.read_report(_pdf([(9, False), (0, False)]), "p.pdf") == uu.ReadReport(9, 9)


def test_picture_pages_are_listed_in_runs():
    text, report = uu.read_upload(_pdf([(0, True)] * 3), "scan.pdf")
    assert not text.strip() and PDF_TAG not in text
    assert report.notes == ("Pages 1 to 3 look like pictures and were not read.",)
    assert uu._picture_note([2, 3, 5, 7, 8, 9]) == (
        "Pages 2, 3, 5 and 7 to 9 look like pictures and were not read."
    )


def test_a_page_whose_pictures_cannot_be_counted_is_not_reported():
    class Broken:
        @property
        def images(self):
            raise KeyError("/Resources")

    assert uu._has_picture(Broken()) is False


# ── The routes ───────────────────────────────────────────────────────────────


def _upload(client, name: str, raw: bytes):
    return client.post(
        "/students/up-reader/upload",
        files={"file": (name, io.BytesIO(raw), "application/octet-stream")},
    )


def test_the_upload_route_sends_the_report_and_parses_once(live_client, store_reset, monkeypatch):
    import docx

    opened = []
    real = docx.Document
    raw = _docx(_p(_run("Body.")), _table(_p(_run("Ideas 5 4 3"))))
    monkeypatch.setattr(docx, "Document", lambda f: opened.append(1) or real(f))
    r = _upload(live_client, "paper.docx", raw)
    assert r.status_code == 200, r.text
    assert opened == [1]
    assert r.json()["word_count"] == 1
    assert r.json()["read_report"] == {
        "words_read": 1,
        "words_in_file": 5,
        "notes": ["Read 1 of about 5 words. 4 are in a table and were not read."],
    }


def test_the_upload_route_says_why_a_txt_was_refused(live_client, store_reset):
    r = _upload(live_client, "essay.txt", SAID.encode("utf-16-le"))
    assert r.status_code == 422
    assert r.json()["detail"].startswith("This file is not plain text, so it could not be read.")


def test_the_batch_route_names_the_reason_for_a_refused_txt(live_client, store_reset):
    r = live_client.post(
        "/students/demo:reader_batch/baseline/upload-batch",
        files=[("files", ("essay.txt", io.BytesIO(b"a\0b\0"), "text/plain"))],
        data={"provenance": "verified"},
    )
    (err,) = r.json()["errors"]
    assert "This file is not plain text" in err


def test_canvas_import_reads_a_table_essay_and_skips_a_refused_file(monkeypatch):
    from original.canvas import live_import as li

    files = {
        "https://x.example/1": SAID.encode("utf-16-le") * 40,  # refused: the next one is tried
        "https://x.example/2": _docx(_table(_p(_run(LONG)) * 6)),
    }

    class Reply:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            return None

    class Client:
        async def get(self, url, headers):
            return Reply(files[url])

    monkeypatch.setattr(li, "ensure_public_url", lambda url: None)
    sub = {
        "submission_type": "online_upload",
        "attachments": [
            {"url": "https://x.example/1", "display_name": "a.txt"},
            {"url": "https://x.example/2", "display_name": "b.docx"},
        ],
    }
    text = asyncio.run(li.get_submission_text(sub, "token", Client()))
    assert text is not None and len(text.split()) == 6 * N_LONG
