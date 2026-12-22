"""
upload_utils.py: the one text extractor for uploaded papers (PDF, DOCX, TXT).

Canonical home of the extractor; lives at the package root so every caller can
from dataclasses import dataclass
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
    Decoded as UTF-8, unchanged. Pasted text never comes through here.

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


def extract_text_from_bytes(raw: bytes, filename: str) -> str:
    """
    Extract plain text from raw file bytes.

    Args:
        raw:      Raw bytes of the uploaded file.
        filename: Original filename, used to determine the format by extension.

    Returns:
        Extracted plain text string (may be empty for blank PDFs).

    Raises:
        ValueError: If the file type is unsupported or extraction fails.
    """
    name_lower = filename.lower()

    if name_lower.endswith(".txt"):
        return raw.decode("utf-8", errors="replace")

    if name_lower.endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError as err:
            raise ExtractorUnavailableError("pypdf", "pypdf>=4.0,<5.0") from err
        try:
            reader = PdfReader(io.BytesIO(raw))
            pages = [page.extract_text() or "" for page in reader.pages]
        except Exception as exc:
            raise ValueError(f"PDF extraction failed: {exc}") from exc
        text = PDF_PAGE_BREAK.join(pages)
        # A PDF with no text (a scan) stays as empty as before: no tag.
        return text + PDF_TAG if text.strip() else text

    if name_lower.endswith(".docx"):
        try:
            from docx import Document
        except ImportError as err:
            raise ExtractorUnavailableError("python-docx", "python-docx>=1.1,<2.0") from err
        try:
            return _docx_text(Document(io.BytesIO(raw)))
        except Exception as exc:
            raise ValueError(f"DOCX extraction failed: {exc}") from exc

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


# ── .docx ────────────────────────────────────────────────────────────────────

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NO_PAGE = frozenset({"continuous", "nextColumn"})
_OFF = frozenset({"0", "false", "off"})


def _w(tag: str) -> str:
    return f"{{{_W_NS}}}{tag}"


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


def _paragraph_breaks(paragraph) -> tuple[bool, bool]:
    """(page break before the paragraph's text, page break after it)."""
    direct = paragraph.paragraph_format.page_break_before
    before = bool(direct) if direct is not None else _style_breaks_before(paragraph.style)
    after = False
    seen_text = False
    for el in paragraph._p.iter():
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
        "note": any(el.tag == _w("footnoteReference") for el in p._p.iter()),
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
    (``_not_body``; none: indent 0, spacing unknown).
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
        body = [
            f
            for p, f in zip(paragraphs, formats, strict=True)
            if f is not None and not _not_body(f) and len(p.text.split()) >= _BODY_WORDS
        ]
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


def _docx_text(doc) -> str:
    """Paragraph text as before, with ``PAGE_BREAK`` where a page breaks, a
    fact line before each piece of each paragraph that has facts
    (``_with_fact_line``), and ``DOCX_TAG`` at the end (none when there is
    no text)."""
    sections = _section_types(doc.element.body)
    n_section = 0
    parts: list[tuple[str, bool, object]] = []
    pending = False
    for p in doc.paragraphs:
        before, after = _paragraph_breaks(p)
        ppr = p._p.pPr
        if ppr is not None and ppr.find(_w("sectPr")) is not None:
            n_section += 1
            nxt = sections[n_section] if n_section < len(sections) else "continuous"
            after = after or nxt not in _NO_PAGE
        pending = pending or before
        if p.text.strip():
            parts.append((p.text, pending and bool(parts), p))
            pending = False
        pending = pending or after
    if not parts:
        return ""
    facts = _paragraph_facts(doc, [p for _, _, p in parts])
    out = []
    for k, (text, brk, _) in enumerate(parts):
        if k:
            out.append(PAGE_BREAK if brk else "\n\n")
        if facts is not None and facts[k] is not None:
            text = _with_fact_line(text, encode(facts[k]))
        out.append(text)
    return "".join(out) + (DOCX_TAG if facts is not None else "")


@dataclass(frozen=True)
class ReadReport:
    """What the reader got out of one file, for the teacher. Never used by a score."""

    words_read: int
    words_in_file: int | None = None
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "words_read": self.words_read,
            "words_in_file": self.words_in_file,
            "notes": list(self.notes),
        }


def read_report(raw: bytes, filename: str) -> ReadReport:
    """Words read beside words in the file, with a plain sentence for each gap."""
    return ReadReport(words_read=word_count(extract_text_from_bytes(raw, filename)))
