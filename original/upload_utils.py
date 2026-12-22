"""
upload_utils.py: the one text extractor for uploaded papers (PDF, DOCX, TXT).

Canonical home of the extractor; lives at the package root so every caller can
import it without the v1 package chain: the live app's upload routes
(``routers/students.py``, ``routers/students_baseline.py``,
``routers/past_papers.py``), ``canvas/live_import.py``, and the dormant v1 app
through the re-export shim at ``api/v1/upload_utils.py``.

Page markers
------------
The text is exactly what this extractor returned before page markers were
kept, plus a page marker (``features.matter.PAGE_MARK``, U+001F, alone on a
line) where the file breaks a page, in the blank line that stood there:

``.docx``
    Paragraph text as before (python-docx ``Paragraph.text``, blank
    paragraphs dropped, a blank line between paragraphs), with
    ``matter.PAGE_BREAK`` where the file breaks a page: ``w:br w:type="page"``,
    a paragraph set to start on a new page (``w:pageBreakBefore``, direct or
    from its style), a ``w:lastRenderedPageBreak`` before a paragraph's first
    text, and a section break that starts a new page. Headers, footers and
    footnotes stay out, as before.

    The body is read in the order it is written (``_blocks``), and that
    includes text python-docx's own list leaves out: text boxes (each one
    after the paragraph it hangs on), suggested edits nobody has accepted
    (the added words; deleted ones stay out), and form fields and other
    content controls. A paragraph in a table is read when it has at least
    ``_CELL_WORDS`` words: an essay typed into a table is read, a rubric or a
    name grid is not. Hidden text, a table of contents Word built, and a form
    field nobody filled in stay out. A .docx with none of these reads exactly
    as before. What was left out is counted for ``ReadReport``.

    Two more things, both made of the same invisible characters
    (``features.docx_facts``). A fact line, alone on its line just before
    the text of each paragraph that is not body prose, records how that
    paragraph looks: the quotation style, the extra left indent in tenths of
    an inch, a right indent, line spacing tighter than the body's, a
    footnote reference, a list item, a heading style. Those paragraphs are
    each one in a quotation style, each list item, each heading, each one
    indented further than the body (by at least a tenth of an inch), each
    one whose first line hangs or is outdented, and each one set centred or
    right. A hanging or outdented one not in a quotation style, and a
    centred or right one in no quotation style and no list item or heading,
    gets a fact line with every bit off: "not body prose, and no sign of a
    quote". Where two soft line breaks leave a blank line inside a
    paragraph, the fact line is written again before each piece after it,
    so every piece is described. The body's usual indent and spacing are
    read from its long paragraphs that are none of these.
    These are facts only; whether a paragraph is a block quote is decided
    when the paper is measured with the splitter on. And a .docx with text
    ends with ``matter.DOCX_TAG``, so a .docx read with facts can be told
    from one stored before; one whose document defaults cannot be read gets
    no fact lines and no tag (``_paragraph_facts``), exactly the text read
    before facts were kept.
``.pdf``
    The pages as pypdf reads them, joined by ``matter.PDF_PAGE_BREAK`` (two
    marks) where they were joined by a blank line, and ``matter.PDF_TAG``
    (a newline and three marks) at the end, so a one-page PDF is known as a
    PDF too. Nothing else changes:
    running heads, page numbers and footnotes are set aside, and hard-wrapped
    lines reflowed, only when the paper is measured with the splitter on
    (``features.matter``, ``features.pdf_reflow``), so the stored text is the
    same whatever the switch says.
``.txt``
    Decoded by ``_read_txt``: the mark at the start of the file, then UTF-8
    (unchanged, so its duplicate digest is too), then Windows-1252. A file
    that is not text is refused. Pasted text never comes through here.

A page marker, a fact line and the .docx tag are never measured and never
part of a duplicate check: every measurement (``features.preprocess``), the
raw-text experts and every duplicate hash (``text_digest``) drop them first,
so a paper extracted here measures and hashes byte for byte as it did before
they were kept (``tests/test_upload_structure.py``). Readers that keep page
markers (the context resolvers, the tension arc) drop the fact lines and the
tag (``docx_facts.without_facts``). They are whitespace to Python, so word
counts are unchanged too.

All extractors return a plain unicode string or raise ``ValueError`` with a
human-readable reason (``ExtractorUnavailableError``, a subclass, when the
library is not installed), chained to the library's own exception, so callers
can attach either to per-file error reports.
"""

from __future__ import annotations

import hashlib
import io
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass

from .features.docx_facts import ParagraphFacts, encode
from .features.matter import (
    DOCX_TAG,
    FACT_LINE,
    PAGE_BREAK,
    PDF_PAGE_BREAK,
    PDF_TAG,
    without_page_breaks,
)

log = logging.getLogger(__name__)

ACCEPTED = ".txt, .pdf, .docx"


class ExtractorUnavailableError(ValueError):
    """The library that reads this file type is not installed."""

    def __init__(self, package: str, pip_spec: str):
        self.package = package
        super().__init__(f"{package} is not installed; run: pip install {pip_spec}")


class NotPlainTextError(ValueError):
    """A .txt that holds no readable text. Its message is for the teacher."""

    def __init__(self):
        super().__init__(
            "This file is not plain text, so it could not be read. Open it, save it as "
            "a Word file or a PDF, and add it again."
        )


@dataclass(frozen=True)
class ReadReport:
    """What the reader got out of one file, for the teacher. Never used by a score."""

    words_read: int
    #: Words read plus the words found and left out. None when it cannot be
    #: known: a PDF with pages that are pictures.
    words_in_file: int | None = None
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "words_read": self.words_read,
            "words_in_file": self.words_in_file,
            "notes": list(self.notes),
        }


def extract_text_from_bytes(raw: bytes, filename: str) -> str:
    """The text of ``read_upload`` alone."""
    return read_upload(raw, filename)[0]


def read_report(raw: bytes, filename: str) -> ReadReport:
    """The report of ``read_upload`` alone. It parses the whole file: a caller
    that needs the text as well calls ``read_upload`` once instead."""
    return read_upload(raw, filename)[1]


def read_upload(raw: bytes, filename: str) -> tuple[str, ReadReport]:
    """
    Extract plain text from raw file bytes, and report what was not read.
    One pass over the file.

    Args:
        raw:      Raw bytes of the uploaded file.
        filename: Original filename, used to determine the format by extension.

    Returns:
        The plain text (may be empty for blank PDFs) and its ``ReadReport``.

    Raises:
        ValueError: If the file type is unsupported or extraction fails.
    """
    name_lower = filename.lower()

    if name_lower.endswith(".txt"):
        text, notes = _read_txt(raw)
        return text, ReadReport(word_count(text), word_count(text), notes)

    if name_lower.endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError as err:
            raise ExtractorUnavailableError("pypdf", "pypdf>=4.0,<5.0") from err
        try:
            reader = PdfReader(io.BytesIO(raw))
            pages = []
            pictures = []
            for number, page in enumerate(reader.pages, 1):
                pages.append(page.extract_text() or "")
                if word_count(pages[-1]) < _PICTURE_PAGE_WORDS and _has_picture(page):
                    pictures.append(number)
        except Exception as exc:
            raise ValueError(f"PDF extraction failed: {exc}") from exc
        text = PDF_PAGE_BREAK.join(pages)
        # A PDF with no text (a scan) stays as empty as before: no tag.
        words = word_count(text)
        report = (
            ReadReport(words, None, (_picture_note(pictures),))
            if pictures
            else ReadReport(words, words)
        )
        return (text + PDF_TAG if words else text), report

    if name_lower.endswith(".docx"):
        try:
            from docx import Document
        except ImportError as err:
            raise ExtractorUnavailableError("python-docx", "python-docx>=1.1,<2.0") from err
        try:
            doc = Document(io.BytesIO(raw))
            if sum(1 for _ in doc.element.body.iter(_w("p"))) > _MAX_PARAGRAPHS:
                raise ValueError("the file has too many paragraphs or table cells")
            text, left_out = _docx_text(doc)
        except Exception as exc:
            raise ValueError(f"DOCX extraction failed: {exc}") from exc
        words = word_count(text)
        return text, ReadReport(words, words + left_out.total(), _left_out_notes(words, left_out))

    ext = filename.rsplit(".", 1)[-1] if "." in filename else "unknown"
    raise ValueError(f"Unsupported file type '.{ext}'. Accepted formats: {ACCEPTED}")


def word_count(text: str) -> int:
    """Return word count for text."""
    return len(text.split())


def strip_upload(text: str) -> str:
    """``text.strip()`` that keeps what an upload marks at its ends: a PDF's
    tag (``matter.PDF_TAG``) or a .docx's tag (``matter.DOCX_TAG``), and a
    .docx's fact line before its first paragraph (``features.docx_facts``).
    They are whitespace to Python, so a plain strip would drop them: the
    paper would no longer be known as a PDF or a .docx, and its first
    paragraph would lose its facts. A fact line with no paragraph right
    after it is not kept (it would describe the next one)."""
    out = text.strip()
    if not out:
        return out
    if text.endswith(PDF_TAG):
        out += PDF_TAG
    elif text.endswith(DOCX_TAG):
        out += DOCX_TAG
    head = text.lstrip(" \t\r\n")
    lead = FACT_LINE.match(head)
    if lead is not None and head[lead.end() :].split("\n", 1)[0].strip():
        out = lead.group() + out
    return out


def text_digest(text: str) -> str:
    """SHA-256 of a paper's text for duplicate checks, page markers dropped,
    so a file uploaded before markers were kept and the same file uploaded
    after hash alike."""
    return hashlib.sha256(without_page_breaks(text).encode()).hexdigest()


# ── .txt ─────────────────────────────────────────────────────────────────────


def _read_txt(raw: bytes) -> tuple[str, tuple[str, ...]]:
    """A .txt file's text, and what to tell the teacher about it.

    UTF-16 is known by the mark at its start (the mark is dropped). Anything
    else is UTF-8 when it is valid UTF-8, exactly as before, a UTF-8 mark at
    its start included, so a file already on file keeps its duplicate digest.
    The rest is Windows-1252, Word's and Notepad's old plain text, unless most
    of its marks and accents are good UTF-8: that is a UTF-8 file with a few
    broken bytes, read as before. A NUL is in no text file (UTF-16 without its
    mark, a picture renamed .txt), so such a file is refused."""
    guessed = False
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
            broken = text.count("\ufffd")
            guessed = sum(c > "\x7f" for c in text) < 2 * broken
            if guessed:
                text = raw.decode("cp1252", errors="replace")
    if "\0" in text:
        raise NotPlainTextError
    notes = []
    if guessed:
        notes.append(
            "This file is in an old text format. Check that its quotation marks and "
            "accents look right."
        )
    if bad := text.count("\ufffd"):
        notes.append(
            f"{bad:,} {'character' if bad == 1 else 'characters'} in this file could not be read."
        )
    return text, tuple(notes)


# ── .pdf ─────────────────────────────────────────────────────────────────────

_PICTURE_PAGE_WORDS = 5  # a page with a picture and fewer words than this was not read


def _has_picture(page) -> bool:
    """Whether a PDF page holds a picture (counted, never decoded)."""
    try:
        return len(page.images) > 0
    except Exception as exc:
        log.warning("pdf pictures: a page is unreadable (%s)", type(exc).__name__)
        return False


def _picture_note(pages: list[int]) -> str:
    """Which pages were not read, as in: Pages 2, 5 and 7 to 9 look like
    pictures and were not read."""
    if len(pages) == 1:
        return f"Page {pages[0]} looks like a picture and was not read."
    runs: list[list[int]] = []
    for n in pages:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    names = []
    for run in runs:
        names += [f"{run[0]} to {run[-1]}"] if len(run) > 2 else [str(n) for n in run]
    return f"Pages {_listed(names)} look like pictures and were not read."


def _listed(items: list[str]) -> str:
    """One, two and three."""
    return " and ".join(filter(None, [", ".join(items[:-1]), items[-1]]))


# ── .docx ────────────────────────────────────────────────────────────────────

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_NO_PAGE = frozenset({"continuous", "nextColumn"})
_OFF = frozenset({"0", "false", "off"})


def _w(tag: str) -> str:
    return f"{{{_W_NS}}}{tag}"


#: The parts of a run that are text (python-docx's ``CT_R.text`` reads these).
_RUN_TEXT = frozenset(map(_w, ("t", "tab", "br", "cr", "noBreakHyphen", "ptab")))
#: Never the paper's text: deleted and moved-away words, properties, and the
#: reading aid printed above a word (``w:rt``).
_NOT_TEXT = frozenset(map(_w, ("del", "moveFrom", "pPr", "rPr", "sdtPr", "rt")))
_CELL_WORDS = 25  # a paragraph in a table is read from this many words
#: More than any paper holds. A small file can pack hundreds of thousands of
#: table cells, and reading them kept the server busy for 11 seconds.
_MAX_PARAGRAPHS = 20_000
#: Where words that were not read are, in the order a note names them.
_PLACES = {
    "table": "in a table",
    "contents": "in the table of contents",
    "notes": "in footnotes or endnotes",
    "hidden": "hidden",
}


def _children(el):
    """``el``'s child elements that can hold the paper's text. Where a file
    keeps two versions of one thing (``mc:AlternateContent``, every text
    box), only the first is given: the second is the same words again. A form
    field nobody has filled in holds only its own prompt, and is left out."""
    for child in el:
        if child.tag in _NOT_TEXT:
            continue
        if child.tag == f"{{{_MC_NS}}}AlternateContent":
            yield from child[:1]
        elif child.tag != _w("sdt") or child.find(f"{_w('sdtPr')}/{_w('showingPlcHdr')}") is None:
            yield child


def _blocks(el, place: str):
    """(paragraph element, place) for each paragraph under ``el``, in the
    order written. ``place`` becomes "table" in a table and "contents" in a
    table of contents Word built. Text boxes are read with the paragraph they
    hang on (``_Paragraph.boxes``)."""
    for child in _children(el):
        if child.tag == _w("p"):
            yield child, place
        elif child.tag == _w("tbl"):
            yield from _blocks(child, "table")
        else:
            part = child.find(f"{_w('sdtPr')}/{_w('docPartObj')}/{_w('docPartGallery')}")
            built = part is not None and part.get(_w("val")) == "Table of Contents"
            yield from _blocks(child, "contents" if built else place)


class _HiddenRuns:
    """Whether Word hides a run: said on the run, or in its character style,
    or in its paragraph's style (each with its base styles)."""

    def __init__(self, styles):
        self._styles = {st.get(_w("styleId")): st for st in styles.iter(_w("style"))}
        self._known: dict[str | None, bool | None] = {None: None}

    @staticmethod
    def _said(el) -> bool | None:
        mark = el.find(f"{_w('rPr')}/{_w('vanish')}")
        return None if mark is None else mark.get(_w("val")) not in _OFF

    def _in_style(self, name: str | None) -> bool | None:
        if name not in self._known:
            self._known[name] = None  # so a loop of base styles ends here
            style = self._styles.get(name)
            if style is not None:
                said, base = self._said(style), style.find(_w("basedOn"))
                if said is None and base is not None:
                    said = self._in_style(base.get(_w("val")))
                self._known[name] = said
        return self._known[name]

    def __call__(self, run, paragraph_style: str | None) -> bool:
        said = self._said(run)
        if said is None:
            said = self._in_style(run.style)
        if said is None:
            said = self._in_style(paragraph_style)
        return bool(said)


class _Paragraph:
    """One paragraph as it is read: python-docx's paragraph for its
    formatting, and its own words. ``text`` is python-docx's
    ``Paragraph.text`` plus the words in added suggested edits, form fields
    and other wrappers, less hidden ones (``hidden_words``)."""

    def __init__(self, paragraph, place: str, hidden: _HiddenRuns):
        self._p = paragraph._p
        self._paragraph = paragraph
        self.place = place
        self.boxes: list = []  # its text boxes
        shown: list = []
        out_of_sight: list = []
        self._collect(self._p, False, shown, out_of_sight, hidden)
        self.text = self._text(shown)
        self.hidden_words = word_count(self._text(out_of_sight))
        self.has_note = any(el.tag == _w("footnoteReference") for el in shown)
        #: (page break before the text, page break after it), from its runs.
        self.run_breaks = _run_breaks(shown)

    @property
    def style(self):
        return self._paragraph.style

    @property
    def paragraph_format(self):
        return self._paragraph.paragraph_format

    def _collect(self, el, is_hidden: bool, shown: list, out: list, hidden) -> None:
        """Every element under ``el``, in order: to ``shown``, or to ``out``
        from a hidden run down."""
        for child in _children(el):
            if child.tag == _w("txbxContent") and not is_hidden:
                self.boxes.append(child)
                continue
            gone = is_hidden or (child.tag == _w("r") and hidden(child, self._p.style))
            (out if gone else shown).append(child)
            self._collect(child, gone, shown, out, hidden)

    @staticmethod
    def _text(elements: list) -> str:
        run = _w("r")
        return "".join(
            str(el) for el in elements if el.tag in _RUN_TEXT and el.getparent().tag == run
        )


def _style_chain(style):
    """The style and its base styles, at most 20 (a base-style loop cannot
    hang us)."""
    seen = 0
    while style is not None and seen < 20:
        yield style
        style, seen = style.base_style, seen + 1


def _style_breaks_before(style) -> bool:
    for st in _style_chain(style):
        value = st.paragraph_format.page_break_before
        if value is not None:
            return bool(value)
    return False


def _run_breaks(elements: list) -> tuple[bool, bool]:
    """(page break before the first words in ``elements``, page break after)."""
    before = after = seen_text = False
    for el in elements:
        if el.tag == _w("t"):
            seen_text = seen_text or bool((el.text or "").strip())
        elif el.tag == _w("br") and el.get(_w("type")) == "page":
            if seen_text:
                after = True
            else:
                before = True
        elif el.tag == _w("lastRenderedPageBreak") and not seen_text:
            before = True
    return before, after


def _paragraph_breaks(paragraph: _Paragraph) -> tuple[bool, bool]:
    """(page break before the paragraph's text, page break after it)."""
    direct = paragraph.paragraph_format.page_break_before
    styled = bool(direct) if direct is not None else _style_breaks_before(paragraph.style)
    before, after = paragraph.run_breaks
    return styled or before, after


def _section_types(body) -> list[str]:
    """Each section's start type, in document order (the body's last)."""
    out = []
    for sect in body.iter(_w("sectPr")):
        kind = sect.find(_w("type"))
        out.append(kind.get(_w("val")) if kind is not None else "nextPage")
    return out


# Paragraph facts (``features.docx_facts``). Lengths are in twips (1/1440 inch).
_TENTH = 144  # a tenth of an inch
_BODY_WORDS = 25  # a paragraph at least this long sets the body's usual values
_MEASURE = re.compile(r"\s*(-?\d+(?:\.\d+)?)(mm|cm|in|pt|pc|pi)?\s*")
_PER_UNIT = {"mm": 1440 / 25.4, "cm": 1440 / 2.54, "in": 1440, "pt": 20, "pc": 240, "pi": 240}
#: ``w:jc`` values that set a paragraph centred or right (``end`` is the newer
#: name for ``right``): a title, an epigraph, a date line, never body prose.
_ALIGNED = frozenset({"center", "right", "end"})


def _twips(value: str | None) -> int | None:
    """A twips measure (``"720"``) or a universal one (``"1.27cm"``); None
    when absent or unreadable (then the next level decides)."""
    m = _MEASURE.fullmatch(value) if value is not None else None
    if m is None:
        return None
    twips = float(m.group(1)) * (_PER_UNIT[m.group(2)] if m.group(2) else 1)
    return round(twips) if math.isfinite(twips) else None  # "1" * 400 is unreadable


def _attr(ppr, child: str, *names: str) -> str | None:
    el = ppr.find(_w(child)) if ppr is not None else None
    if el is None:
        return None
    return next((el.get(_w(n)) for n in names if el.get(_w(n)) is not None), None)


def _chars(value: str | None) -> int | None:
    """A length in hundredths of a character (``w:hangingChars``,
    ``w:firstLineChars``); None when absent, unreadable or 0 (then the twips
    value decides, as it does in Word)."""
    try:
        n = int(value) if value is not None else 0
    except ValueError:
        return None
    return n or None


def _first_line(ppr) -> int | None:
    """The first-line indent (negative: a hanging first line), or None. Only
    its sign is read (``_facts_of``): a value in characters wins over the
    twips one, and a hanging indent wins over a first-line one."""
    hanging = _chars(_attr(ppr, "ind", "hangingChars"))
    if hanging is None:
        hanging = _twips(_attr(ppr, "ind", "hanging"))
    if hanging is not None:
        return -hanging
    first = _chars(_attr(ppr, "ind", "firstLineChars"))
    return first if first is not None else _twips(_attr(ppr, "ind", "firstLine"))


def _spacing(ppr) -> tuple[str, int] | None:
    line = _twips(_attr(ppr, "spacing", "line"))
    if line is None:
        return None
    rule = _attr(ppr, "spacing", "lineRule") or "auto"
    return ("auto" if rule == "auto" else "fixed", line)


def _num_id(ppr) -> str | None:
    num = ppr.find(_w("numPr")) if ppr is not None else None
    el = num.find(_w("numId")) if num is not None else None
    return el.get(_w("val")) if el is not None else None


def _resolve(levels: list, read):
    """The first value ``read`` finds: direct formatting, then the style
    chain, then the document defaults."""
    return next((v for v in map(read, levels) if v is not None), None)


def _paragraph_format(p, defaults) -> dict:
    """The paragraph's effective formatting and style facts."""
    chain = list(_style_chain(p.style))
    levels = [p._p.pPr, *(st.element.pPr for st in chain), defaults]
    names = [(st.name or "").lower() for st in chain]
    num_id = _resolve(levels, _num_id)
    return {
        "left": _resolve(levels, lambda x: _twips(_attr(x, "ind", "left", "start"))) or 0,
        "right": _resolve(levels, lambda x: _twips(_attr(x, "ind", "right", "end"))) or 0,
        "first": _resolve(levels, _first_line) or 0,
        "spacing": _resolve(levels, _spacing) or ("auto", 240),  # Word's default: single
        "aligned": _resolve(levels, lambda x: _attr(x, "jc", "val")) in _ALIGNED,
        "quote": any("quote" in n or n == "block text" for n in names),
        "heading": any(n.startswith("heading") or n in ("title", "subtitle") for n in names),
        "list": num_id not in (None, "0"),  # numId 0 takes a paragraph out of a list
        "note": p.has_note,
    }


def _usual(values: list):
    """The most common value (the first seen of equals), or None."""
    return Counter(values).most_common(1)[0][0] if values else None


#: The fact line of a paragraph not in a quotation style whose first line
#: hangs or is outdented (an entry in a list of sources), or that is set
#: centred or right and is no list item or heading (a title, an epigraph):
#: every bit off. It means "not body prose, and no sign of a quote", and is
#: never written for any other reason.
_NOT_BODY = ParagraphFacts(False, 0, False, False, False, False, False)


def _not_body(f: dict) -> bool:
    """A paragraph that never sets the body's usual values: a list item, a
    heading, one in a quotation style, one whose first line hangs or is
    outdented (negative), or one set centred or right."""
    return f["list"] or f["heading"] or f["quote"] or f["first"] < 0 or f["aligned"]


def _facts_of(f: dict, usual_left: int, usual_spacing) -> ParagraphFacts | None:
    """The facts for one paragraph's format ``f``, or None for body prose: a
    paragraph not in a quotation style, not a list item, not a heading, with
    no negative first line, not set centred or right and not indented past
    the body (by at least a tenth of an inch). So every paragraph that is not
    body prose carries a fact line (``features.block_quotes`` reads them).
    ``_NOT_BODY`` goes to one not in a quotation
    style that hangs or is outdented, and to one set centred or right that is
    in no quotation style and no list item or heading (those keep their own
    facts)."""
    if not f["quote"] and f["first"] < 0:
        return _NOT_BODY
    styled = f["quote"] or f["list"] or f["heading"]
    if f["aligned"] and not styled:
        return _NOT_BODY
    tenths = min(15, max(0, (f["left"] - usual_left) // _TENTH))
    if not styled and tenths < 1:
        return None
    tight = (
        usual_spacing is not None
        and f["spacing"][0] == usual_spacing[0]
        and f["spacing"][1] < usual_spacing[1]
    )
    return ParagraphFacts(
        quote_style=f["quote"],
        extra_left_tenths=tenths,
        right_indent=f["right"] > 0,
        tight_spacing=tight,
        footnote_ref=f["note"],
        list_item=f["list"],
        heading_style=f["heading"],
    )


def _paragraph_facts(doc, paragraphs: list) -> list[ParagraphFacts | None] | None:
    """Facts for each kept paragraph (None: no fact line), or None when the
    document's own values cannot be read (then no paragraph gets facts and
    the text carries no tag: exactly what the reader returned before facts).
    The body's usual left indent and line spacing are the most common among
    paragraphs of at least ``_BODY_WORDS`` words that are not list items,
    headings, in a quotation style, hanging, or set centred or right
    (``_not_body``; none: indent 0, spacing unknown). Paragraphs in tables
    and text boxes have a layout of their own, so they set the usual values
    only when no other paragraph does (an essay typed into a table).
    Reading facts never fails an upload: a paragraph whose formatting cannot
    be read gets no facts and its text as before."""
    try:
        defaults = doc.styles.element.find(f"{_w('docDefaults')}/{_w('pPrDefault')}/{_w('pPr')}")
    except Exception as exc:
        log.warning("docx facts: document defaults unreadable (%s); no facts", type(exc).__name__)
        return None
    formats: list[dict | None] = []
    for p in paragraphs:
        try:
            formats.append(_paragraph_format(p, defaults))
        except Exception as exc:
            log.warning(
                "docx facts: a paragraph's formatting is unreadable (%s)", type(exc).__name__
            )
            formats.append(None)
    try:
        prose = [
            (p.place, f)
            for p, f in zip(paragraphs, formats, strict=True)
            if f is not None and not _not_body(f) and word_count(p.text) >= _BODY_WORDS
        ]
        body = [f for place, f in prose if place == "body"] or [f for _, f in prose]
        usual_left = _usual([f["left"] for f in body]) or 0
        usual_spacing = _usual([f["spacing"] for f in body])
    except Exception as exc:
        log.warning("docx facts: usual values unreadable (%s); no facts", type(exc).__name__)
        return None
    out: list[ParagraphFacts | None] = []
    for f in formats:
        try:
            out.append(None if f is None else _facts_of(f, usual_left, usual_spacing))
        except Exception as exc:
            log.warning("docx facts: a paragraph's facts are unreadable (%s)", type(exc).__name__)
            out.append(None)
    return out


def _with_fact_line(text: str, fact: str) -> str:
    """A paragraph's ``text`` with its ``fact`` line before each piece of it.

    A soft line break (``w:br``) is a newline in python-docx's paragraph text,
    so two of them leave a blank line inside one paragraph, and a reader of
    the stored text (``docx_facts.facts_by_paragraph``) ends a paragraph at a
    blank line. A piece is a run of lines a blank one (whitespace only) ends;
    each gets the fact line, after any blank lines that lead the text, so no
    piece of a quote, list item or heading reads as body prose and no fact
    line stands before a blank line. The fact lines are dropped at any line
    start (``docx_facts.without_facts``), which leaves ``text`` exactly."""
    out: list[str] = []
    after_blank = True
    for line in text.split("\n"):
        if after_blank and line.strip():
            out.append(fact)
        out.append(line)
        after_blank = not line.strip()
    return "\n".join(out)


def _docx_text(doc) -> tuple[str, Counter]:
    """The text, with ``PAGE_BREAK`` where a page breaks, a fact line before
    each piece of each paragraph that has facts (``_with_fact_line``), and
    ``DOCX_TAG`` at the end (none when there is no text). And the number of
    words not read, by place (``_PLACES``)."""
    from docx.text.paragraph import Paragraph

    sections = _section_types(doc.element.body)
    n_section = 0
    parts: list[tuple[str, bool, object]] = []
    left_out: Counter = Counter()
    pending = False
    hidden = _HiddenRuns(doc.styles.element)

    def read(el, place: str) -> None:
        nonlocal n_section, pending
        p = _Paragraph(Paragraph(el, doc), place, hidden)
        left_out["hidden"] += p.hidden_words
        words = word_count(p.text)
        kept = place != "contents" and (place != "table" or words >= _CELL_WORDS)
        # A page break in text that is not read is not marked either.
        before, after = _paragraph_breaks(p) if kept else (False, False)
        ppr = el.pPr
        if ppr is not None and ppr.find(_w("sectPr")) is not None:
            n_section += 1
            nxt = sections[n_section] if n_section < len(sections) else "continuous"
            after = after or nxt not in _NO_PAGE
        pending = pending or before
        if not kept:
            left_out[place] += words
        elif words:
            parts.append((p.text, pending and bool(parts), p))
            pending = False
        for box in p.boxes:
            for inner, where in _blocks(box, "box"):
                read(inner, where)
        pending = pending or after

    for el, place in _blocks(doc.element.body, "body"):
        read(el, place)
    left_out["notes"] += _note_words(doc, hidden)
    if not parts:
        return "", left_out
    facts = _paragraph_facts(doc, [p for _, _, p in parts])
    out = []
    for k, (text, brk, _) in enumerate(parts):
        if k:
            out.append(PAGE_BREAK if brk else "\n\n")
        if facts is not None and facts[k] is not None:
            text = _with_fact_line(text, encode(facts[k]))
        out.append(text)
    return "".join(out) + (DOCX_TAG if facts is not None else ""), left_out


def _note_words(doc, hidden: _HiddenRuns) -> int:
    """Words in the footnotes and endnotes, which are never read. Counting
    them never fails an upload."""
    from docx.oxml import parse_xml
    from docx.text.paragraph import Paragraph

    words = 0
    for rel in doc.part.rels.values():
        if rel.is_external or not rel.reltype.endswith(("/footnotes", "/endnotes")):
            continue
        try:
            for el, _ in _blocks(parse_xml(rel.target_part.blob), "notes"):
                words += word_count(_Paragraph(Paragraph(el, doc), "notes", hidden).text)
        except Exception as exc:
            log.warning("docx notes: unreadable, not counted (%s)", type(exc).__name__)
    return words


def _left_out_notes(words: int, left_out: Counter) -> tuple[str, ...]:
    """The sentence for the words that were not read, when there are enough
    to matter: more than 20, or more than 2% of the file."""
    missing = left_out.total()
    if missing <= 20 and missing * 50 <= words + missing:
        return ()
    found = [(left_out[place], where) for place, where in _PLACES.items() if left_out[place]]
    says = _listed([f"{n:,} {'is' if n == 1 else 'are'} {where}" for n, where in found])
    end = " and were not read." if len(found) == 1 else ". These words were not read."
    if missing == 1:
        end = " and was not read."
    return (f"Read {words:,} of about {words + missing:,} words. {says}{end}",)
