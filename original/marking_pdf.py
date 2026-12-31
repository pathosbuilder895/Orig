"""marking_pdf.py: a collection's papers as one PDF to mark by hand on a tablet,
and the marked PDF sorted back to its students.

Out (``build``)
    Every sealed paper of one collection, one after another, on pages shaped
    like a reMarkable's screen (3:4), with a wide margin and room for a
    comment at the end. The foot of every page carries a page code. Names are
    printed only when the teacher asks for them.

Back (``read_pages``, ``split``)
    The tablet exports the same pages with the pen marks drawn on them. Each
    page's code says whose paper it is. Handwriting is never read. A page with
    no code (a page the teacher added, or an export that lost its text) is
    never placed by itself: it comes back with a suggestion for the teacher.

The page code is a digest of the submission's random id, so it says nothing to
anyone holding the PDF, needs nothing stored, and still matches when papers
arrive after the PDF was made.

``split`` writes one student's pages to a file of their own. Exporters often
let all pages share one list of fonts and drawings, so copying a page whole
could carry another student's writing along, unseen. Each page is therefore
cut down to what it draws itself, and links, scripts, attachments and
anything else interactive are dropped (``_only_its_own``).
"""

from __future__ import annotations

import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_FONTS = Path(__file__).parent / "data" / "fonts"

# Points. 3:4, the shape of a reMarkable's screen, about its real size.
PAGE_W, PAGE_H = 468.0, 624.0
LEFT, TOP, BOTTOM = 34.0, 34.0, 44.0
NOTE_MARGIN = 122.0  # left empty on the right for the teacher's pen
TEXT_W = PAGE_W - LEFT - NOTE_MARGIN
SIZE, LEADING = 10.0, 16.0
COMMENT_SPACE = 120.0  # left empty after the last line of a paper

MAX_PAGES = 600  # in one uploaded PDF


class MarkingPdfError(ValueError):
    """The uploaded file cannot be used. The message is for the teacher."""


# ── Page codes ────────────────────────────────────────────────────────────────

# No 0/O, 1/I/L or U: a code may be read by eye.
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
_CODE = re.compile(
    rf"Page\s*code\s*([{_ALPHABET}]{{5}})\s*-\s*([{_ALPHABET}]{{5}})\s*-\s*(\d{{1,3}})"
)


def paper_code(submission_id: str) -> str:
    n = int.from_bytes(hashlib.sha256(f"marking-page:{submission_id}".encode()).digest()[:8])
    out = []
    for _ in range(10):
        n, r = divmod(n, len(_ALPHABET))
        out.append(_ALPHABET[r])
    return "".join(out[:5]) + "-" + "".join(out[5:])


# ── Writing the PDF ───────────────────────────────────────────────────────────


@lru_cache(maxsize=1)
def _fonts() -> dict:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    out = {}
    for name in ("DejaVuSerif", "DejaVuSerif-Italic", "DejaVuSans"):
        font = TTFont(name, str(_FONTS / f"{name}.ttf"))
        pdfmetrics.registerFont(font)
        out[name] = font
    return out


# Letters that need joining or stacking the writer below does not do. Printing
# them unjoined would misspell the student's words, so they are left out and
# the page says so.
_UNSHAPED = re.compile(
    "[\u0600-\u07bf\u0860-\u08ff\u0900-\u109f\u1780-\u17ff\ufb50-\ufdff\ufe70-\ufeff]"
)
_MISSING = "\u25a1"


def _face(ch: str, preferred: str) -> str | None:
    if _UNSHAPED.match(ch):
        return None
    for name in (preferred, "DejaVuSerif", "DejaVuSans"):
        if ord(ch) in _fonts()[name].face.charToGlyph:
            return name
    return None


def _rtl(word: str) -> bool:
    return any(unicodedata.bidirectional(c) == "R" for c in word)


def _visual(word: str) -> str:
    """A right-to-left word in the order it is drawn. Hebrew vowel points are
    left off: placing them needs a text shaper, and misplaced ones read wrong."""
    return "".join(c for c in reversed(word) if not unicodedata.combining(c))


@dataclass
class _Line:
    words: list[str]
    face: str
    gap_after: float = 0.0


class _Setter:
    """Breaks text into lines and draws them, choosing a font per letter."""

    def __init__(self):
        self.missing = False

    def runs(self, text: str, face: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for ch in text:
            name = _face(ch, face)
            if name is None:
                self.missing = True
                ch, name = _MISSING, "DejaVuSans"
            if out and out[-1][0] == name:
                out[-1] = (name, out[-1][1] + ch)
            else:
                out.append((name, ch))
        return out

    def width(self, text: str, face: str) -> float:
        return sum(_fonts()[f].stringWidth(t, SIZE) for f, t in self.runs(text, face))

    def _pieces(self, word: str, face: str) -> list[str]:
        """A word, cut where it is wider than the column (a long web address)."""
        if self.width(word, face) <= TEXT_W:
            return [word]
        out, cur = [], ""
        for ch in word:
            if cur and self.width(cur + ch, face) > TEXT_W:
                out.append(cur)
                cur = ""
            cur += ch
        return [*out, cur]

    def lines(self, text: str, face: str, gap: float) -> list[_Line]:
        space = self.width(" ", face)
        out: list[_Line] = []
        for para in _paragraphs(text):
            cur: list[str] = []
            used = 0.0
            for word in (p for w in para.split() for p in self._pieces(w, face)):
                w = self.width(word, face)
                if cur and used + space + w > TEXT_W:
                    out.append(_Line(cur, face))
                    cur, used = [], 0.0
                used += (space if cur else 0.0) + w
                cur.append(word)
            if cur:
                out.append(_Line(cur, face))
            if out:
                out[-1].gap_after = gap
        return out

    def draw(self, canvas, line: _Line, x: float, y: float) -> None:
        words = list(line.words)
        i = 0
        while i < len(words):  # a run of right-to-left words reads right to left
            j = i
            while j < len(words) and _rtl(words[j]):
                j += 1
            if j > i:
                words[i:j] = [_visual(w) for w in reversed(words[i:j])]
            i = max(j, i + 1)
        for face, text in self.runs(" ".join(words), line.face):
            canvas.setFont(face, SIZE)
            canvas.drawString(x, y, text)
            x += _fonts()[face].stringWidth(text, SIZE)


# Anything the page cannot print and nobody typed: page and formatting marks.
_CONTROL = re.compile(
    "[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u00ad\u200b-\u200f\u2060\ufeff]"
)


def _paragraphs(text: str) -> list[str]:
    clean = _CONTROL.sub("", (text or "").replace("\r\n", "\n").replace("\r", "\n"))
    return [p for p in unicodedata.normalize("NFC", clean).split("\n") if p.strip()]


def _paper_lines(sub: dict, questions: list[str], setter: _Setter) -> list[_Line]:
    answers = sub.get("answers") or []
    if not answers:
        text = sub.get("text") or "The text of this paper is not available."
        return setter.lines(text, "DejaVuSerif", LEADING * 0.6)
    out: list[_Line] = []
    for i, answer in enumerate(answers):
        label = f"Question {i + 1}"
        if i < len(questions) and questions[i]:
            label += f": {questions[i]}"
        out += setter.lines(label, "DejaVuSerif-Italic", LEADING * 0.5)
        out += setter.lines(answer or "No answer.", "DejaVuSerif", LEADING * 0.6)
    return out


def _pages(lines: list[_Line]) -> list[list[tuple[_Line, float]]]:
    """Lines placed on pages, with room for a comment after the last one."""
    top = PAGE_H - TOP - 26
    pages: list[list[tuple[_Line, float]]] = [[]]
    y = top
    for line in lines:
        if y < BOTTOM + LEADING:
            pages.append([])
            y = top
        pages[-1].append((line, y))
        y -= LEADING + line.gap_after
    if y - COMMENT_SPACE < BOTTOM:
        pages.append([])
    return pages


def build(title: str, subs: list[dict], questions: list[str], names: bool = False) -> bytes:
    """One PDF of every paper in ``subs``, in the order given."""
    from reportlab.pdfgen.canvas import Canvas

    _fonts()
    buf = io.BytesIO()
    canvas = Canvas(buf, pagesize=(PAGE_W, PAGE_H), pageCompression=1)
    canvas.setTitle(title)
    canvas.setAuthor("Collections")
    for number, sub in enumerate(subs, 1):
        setter = _Setter()
        pages = _pages(_paper_lines(sub, questions, setter))
        code = paper_code(sub["id"])
        for i, placed in enumerate(pages, 1):
            head = f"Paper {number} of {len(subs)}"
            if len(pages) > 1:
                head += f", page {i} of {len(pages)}"
            if names and sub.get("student"):
                head += f"  \u00b7  {str(sub['student'])[:60]}"
            canvas.setFillGray(0.35)
            _small(canvas, setter, LEFT, PAGE_H - TOP, title, head)
            canvas.setFillGray(0)
            for line, y in placed:
                setter.draw(canvas, line, LEFT, y)
            if not placed:
                canvas.setFillGray(0.35)
                canvas.setFont("DejaVuSerif-Italic", 8)
                canvas.drawString(LEFT, PAGE_H - TOP - 26, "Room for your comments")
            canvas.setFillGray(0.35)
            canvas.setFont("DejaVuSans", 7.5)
            canvas.drawString(LEFT, 22, f"Page code {code}-{i}")
            if setter.missing:
                canvas.drawRightString(
                    PAGE_W - 20, 22, f"{_MISSING} = a letter not printed here; see Collections"
                )
            canvas.showPage()
    canvas.save()
    return buf.getvalue()


def _small(canvas, setter: _Setter, x: float, y: float, title: str, head: str) -> None:
    """The heading: the collection's title, cut to fit, then which paper it is."""
    face, size = "DejaVuSans", 7.5
    font = _fonts()[face]
    room = PAGE_W - x - 20 - font.stringWidth(head, size) - 14
    title = " ".join(title.split())
    if font.stringWidth(title, size) > room:
        while title and font.stringWidth(title + "\u2026", size) > room:
            title = title[:-1]
        title += "\u2026"
    canvas.setFont(face, size)
    canvas.drawString(x, y, title)
    canvas.drawRightString(PAGE_W - 20, y, head)


def page_owners(subs: list[dict], questions: list[str]) -> list[str]:
    """The submission each page of ``build``'s PDF belongs to, in page order."""
    out: list[str] = []
    for sub in subs:
        out += [sub["id"]] * len(_pages(_paper_lines(sub, questions, _Setter())))
    return out


# ── Reading the marked PDF ────────────────────────────────────────────────────


def _open(raw: bytes):
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise MarkingPdfError("This PDF is locked with a password. Export it without one.")
        count = len(reader.pages)
    except MarkingPdfError:
        raise
    except Exception as exc:
        raise MarkingPdfError(
            "This file could not be read as a PDF. "
            "Export it from the tablet as a PDF and try again."
        ) from exc
    if not count:
        raise MarkingPdfError("This PDF has no pages.")
    if count > MAX_PAGES:
        raise MarkingPdfError(
            f"This PDF has more than {MAX_PAGES} pages. Send it in smaller parts."
        )
    return reader


def read_pages(raw: bytes, subs: list[dict], questions: list[str]) -> dict:
    """Whose page each page is.

    ``pages`` holds one entry per page: ``submission_id`` when its code names
    a paper of this collection, otherwise None with ``suggested``: the paper of
    the page before it, or, when no page at all has a readable code and the
    page count is the same as the PDF that went out, the paper that stood
    there. ``other_codes`` counts pages whose code belongs somewhere else.
    """
    by_code = {paper_code(s["id"]): s["id"] for s in subs}
    owners: list[str | None] = []
    other = 0
    reader = _open(raw)
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:  # a page pypdf cannot read is a page with no code
            text = ""
        codes = {f"{m[1]}-{m[2]}" for m in _CODE.finditer(text)}
        known = {by_code[c] for c in codes if c in by_code}
        owners.append(known.pop() if len(known) == 1 else None)
        other += bool(codes) and not (codes & by_code.keys())

    in_order: list[str] = []
    if not other and not any(owners):
        in_order = page_owners(subs, questions)
        if len(in_order) != len(owners):
            in_order = []
    pages = []
    last: str | None = None
    for i, owner in enumerate(owners):
        last = owner or last
        entry = {"page": i + 1, "submission_id": owner}
        if owner is None:
            entry["suggested"] = in_order[i] if in_order else last
        pages.append(entry)
    return {"pages": pages, "by_order": bool(in_order), "other_codes": other}


# ── One student's pages ───────────────────────────────────────────────────────

_NAME = re.compile(rb"/([^\s/<>\[\](){}%]*)")
_PAGE_KEYS = {
    "/Type", "/MediaBox", "/CropBox", "/Rotate", "/Resources", "/Contents", "/Annots",
    "/Group", "/UserUnit",
}  # fmt: skip
# Pen marks some tablets keep as annotations. Everything else is dropped: a
# link or a form field can point at another page, and so at another student.
_MARKS = {
    "/Ink", "/Highlight", "/Underline", "/StrikeOut", "/Squiggly", "/FreeText",
    "/Line", "/Square", "/Circle", "/Polygon", "/PolyLine", "/Stamp",
}  # fmt: skip
_MARK_KEYS = {
    "/Type", "/Subtype", "/Rect", "/AP", "/AS", "/F", "/C", "/CA", "/BS", "/Border",
    "/InkList", "/QuadPoints", "/L", "/Vertices", "/IC", "/DA", "/BM",
}  # fmt: skip


def _names_drawn(data: bytes) -> set[str]:
    """Every name a content stream mentions, which includes every font and
    drawing it uses."""
    return {
        "/" + re.sub(rb"#([0-9A-Fa-f]{2})", lambda h: bytes([int(h[1], 16)]), m).decode("latin-1")
        for m in _NAME.findall(data)
    }


def _trim(resources, names: set[str], seen: set[int]):
    """``resources`` cut down to ``names``, and each drawing it keeps cut down
    to its own in turn. Drawings with no list of their own use this one."""
    from pypdf.generic import DictionaryObject, NameObject, StreamObject

    src = resources.get_object()
    drawings = src.get("/XObject")
    drawings = drawings.get_object() if drawings is not None else {}
    todo, names = list(names), set(names)
    while todo:
        name = todo.pop()
        ref = drawings.get(name)
        form = ref.get_object() if ref is not None else None
        if form is None or form.get("/Subtype") != "/Form" or "/Resources" in form:
            continue
        fresh = _names_drawn(form.get_data()) - names
        names |= fresh
        todo += fresh

    out = DictionaryObject()
    for kind, table in src.items():
        table = table.get_object()
        if not isinstance(table, DictionaryObject):
            out[NameObject(kind)] = table  # /ProcSet
            continue
        kept = DictionaryObject()
        for name, ref in table.items():
            if name in names:
                kept[NameObject(name)] = table.raw_get(name)
                obj = ref.get_object()
                if isinstance(obj, StreamObject):
                    _trim_stream(obj, seen)
        out[NameObject(kind)] = kept
    return out


def _trim_stream(stream, seen: set[int]) -> None:
    """A drawing (or pattern) that carries its own list of resources."""
    from pypdf.generic import NameObject

    if id(stream) in seen:
        return
    seen.add(id(stream))
    for key in ("/Metadata", "/PieceInfo", "/OPI", "/Ref", "/StructParent", "/StructParents"):
        if key in stream:
            del stream[key]
    if "/Resources" in stream:
        stream[NameObject("/Resources")] = _trim(
            stream["/Resources"], _names_drawn(stream.get_data()), seen
        )


def _streams_in(obj) -> list:
    """The appearance streams under an annotation's /AP."""
    from pypdf.generic import DictionaryObject, StreamObject

    obj = obj.get_object()
    if isinstance(obj, StreamObject):
        return [obj]
    if isinstance(obj, DictionaryObject):
        return [s for v in obj.values() for s in _streams_in(v)]
    return []


def _only_its_own(page, seen: set[int]) -> None:
    """Cut a page down to what it draws itself, in place."""
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject

    for key in [k for k in page if k not in _PAGE_KEYS and k != "/Parent"]:
        del page[key]
    contents = page.get_contents()
    names = _names_drawn(contents.get_data()) if contents is not None else set()
    if "/Resources" in page:
        page[NameObject("/Resources")] = _trim(page["/Resources"], names, seen)
    marks = ArrayObject()
    annots = page["/Annots"].get_object() if "/Annots" in page else []
    for ref in annots:
        annot = ref.get_object()
        if annot.get("/Subtype") not in _MARKS:
            continue
        kept = DictionaryObject({NameObject(k): annot.raw_get(k) for k in annot if k in _MARK_KEYS})
        for stream in _streams_in(annot["/AP"]) if "/AP" in annot else []:
            _trim_stream(stream, seen)
        marks.append(kept)
    if "/Annots" in page:
        del page["/Annots"]
    if marks:
        page[NameObject("/Annots")] = marks


def split(raw: bytes, wanted: dict[str, list[int]]) -> dict[str, bytes]:
    """{submission id: PDF of its own pages}. Page numbers start at 1."""
    from pypdf import PdfWriter

    reader = _open(raw)
    seen: set[int] = set()
    out: dict[str, bytes] = {}
    try:
        for sid, numbers in wanted.items():
            writer = PdfWriter()
            for n in numbers:
                page = reader.pages[n - 1]
                _only_its_own(page, seen)
                writer.add_page(page)
            writer.metadata = None
            buf = io.BytesIO()
            writer.write(buf)
            out[sid] = buf.getvalue()
    except Exception as exc:
        raise MarkingPdfError(
            "The pages of this PDF could not be separated. Export it from the tablet again."
        ) from exc
    return out
