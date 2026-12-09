"""Facts about a .docx paragraph, kept in the stored text as invisible lines.

A .docx file says how each paragraph looks (indented, in a quotation style,
a heading, a list item) in its formatting, not in its words. The upload
keeps a short record of that in the stored text so later steps can read it
without the file, which is not kept. Like the page markers in
``features.matter``, the record is made only of U+001F (UNIT SEPARATOR) and
U+2007 (FIGURE SPACE): whitespace to Python, no word, no line break. Every
reader that drops page markers drops these the same way (they are part of
``matter.LONE_PAGE_MARK``), so text that carries them is measured and hashed
byte for byte as the same text without them.

Which paragraphs carry a fact line is the reader's choice (``upload_utils``):
every paragraph that is not body prose, that is each one in a quotation style,
each list item, each heading, each one indented past the body, each one
whose first line hangs or is outdented, and each one set centred or right. A
hanging or outdented one not in a quotation style, and a centred or right one
in no quotation style and no list item or heading, gets every bit off: an
all-zero fact line means "not body prose, and no sign of a quote", and
nothing else writes one.

A fact line sits alone on its own line just before the paragraph it
describes. A paragraph here ends at a blank line (``facts_by_paragraph``), and
two soft line breaks leave one inside a .docx paragraph, so the reader writes
the paragraph's fact line again before each piece after such a blank line:
every piece is described, and a fact line is never followed by a blank line.
Its shape: four U+001F, then ten characters, each U+001F for 0 or U+2007 for
1. The ten bits, in order: quote style; the extra left indent in tenths of an
inch as four bits (most significant first); right indent; tight spacing;
footnote reference; list item; heading style.

A text read from a .docx also ends with ``DOCX_TAG`` (a newline and five
U+001F), the way a PDF ends with ``matter.PDF_TAG``, so a later step can tell
a text with facts from one stored before facts existed (tag version 1).

Both shapes are defined once, in ``features.matter`` (``FACT_LINE_PATTERN``,
``DOCX_TAG``), which drops them and must not import this module; this module
writes and reads the bits. The splitter (``matter._doc``) skips fact lines
and the tag, so its rules read a .docx exactly as the same text without them.
Readers that keep page markers (the context resolvers, the tension arc) take
their text through ``without_facts``.
"""

from __future__ import annotations

from dataclasses import dataclass

from .matter import DOCX_FACTS, DOCX_TAG, FACT_LINE, FACT_LINE_PATTERN, PAGE_MARK, PDF_TAG

__all__ = [
    "DOCX_TAG",
    "FACT_LINE",
    "FACT_LINE_PATTERN",
    "FACT_PREFIX",
    "N_BITS",
    "ONE",
    "ZERO",
    "ParagraphFacts",
    "decode",
    "encode",
    "fact_spans",
    "facts_by_paragraph",
    "is_docx_read",
    "without_facts",
]

FACT_PREFIX = PAGE_MARK * 4
ZERO = PAGE_MARK
#: U+2007 FIGURE SPACE: whitespace to Python, not a line break, not a word.
ONE = "\u2007"
N_BITS = 10

_LENGTH = len(FACT_PREFIX) + N_BITS


@dataclass(frozen=True)
class ParagraphFacts:
    quote_style: bool
    #: Extra left indent over the body's, in tenths of an inch, 0 to 15.
    extra_left_tenths: int
    right_indent: bool
    tight_spacing: bool
    footnote_ref: bool
    list_item: bool
    heading_style: bool


def encode(f: ParagraphFacts) -> str:
    """The fact line text for ``f`` (without a newline)."""
    if not 0 <= f.extra_left_tenths <= 15:
        raise ValueError("extra_left_tenths must be 0 to 15")
    bits = [f.quote_style]
    bits += [bool(f.extra_left_tenths >> s & 1) for s in (3, 2, 1, 0)]
    bits += [f.right_indent, f.tight_spacing, f.footnote_ref, f.list_item, f.heading_style]
    return FACT_PREFIX + "".join(ONE if b else ZERO for b in bits)


def decode(line: str) -> ParagraphFacts | None:
    """The facts a fact line holds, or None if ``line`` is not exactly one."""
    if len(line) != _LENGTH or not line.startswith(FACT_PREFIX):
        return None
    body = line[len(FACT_PREFIX) :]
    if any(c not in (ZERO, ONE) for c in body):
        return None
    b = [c == ONE for c in body]
    tenths = (b[1] << 3) | (b[2] << 2) | (b[3] << 1) | b[4]
    return ParagraphFacts(b[0], tenths, b[5], b[6], b[7], b[8], b[9])


def is_docx_read(text: str) -> bool:
    """Stored text read from a .docx since fact lines were kept."""
    return text.endswith(DOCX_TAG)


def facts_by_paragraph(text: str) -> list[tuple[int, int, int, ParagraphFacts]]:
    """``(fact_line_start, para_start, para_end, facts)`` for each fact line
    followed by a paragraph, in offsets of the stored text.

    The paragraph is the lines after the fact line, up to but not including
    the next line that is blank, a page mark or a fact line, or the end of the
    text (the PDF or .docx tag left out). ``para_end`` is just past the last
    character of its last line, not counting that line's newline. A fact line
    followed by no paragraph gives nothing."""
    body = text
    for tag in (DOCX_TAG, PDF_TAG):
        if body.endswith(tag):
            body = body[: -len(tag)]
            break
    out: list[tuple[int, int, int, ParagraphFacts]] = []
    pos = 0
    lines: list[tuple[int, str]] = []
    for raw in body.split("\n"):
        lines.append((pos, raw))
        pos += len(raw) + 1
    i = 0
    while i < len(lines):
        start, raw = lines[i]
        facts = decode(raw)
        if facts is None:
            i += 1
            continue
        j = i + 1
        while j < len(lines):
            r = lines[j][1]
            if not r.strip():  # blank, a page mark or a fact line (all whitespace)
                break
            j += 1
        if j > i + 1:
            last_start, last = lines[j - 1]
            out.append((start, lines[i + 1][0], last_start + len(last), facts))
        i = j
    return out


def without_facts(text: str) -> str:
    """``text`` without its fact lines and .docx tag, and nothing else: page
    markers and the PDF tag stay. For readers that take the stored text with
    its page markers (the context resolvers, the tension arc), so a .docx
    read with facts reads exactly as one read before them. Anything that is
    not a string (a missing text) is returned unchanged, so a reader handles
    it exactly as before."""
    if not isinstance(text, str) or PAGE_MARK not in text:
        return text
    return DOCX_FACTS.sub("", text)


def fact_spans(text: str) -> list[tuple[int, int]]:
    """Where ``without_facts`` cuts ``text``: ``(start, end)`` of each fact
    line (with its newline) and of the .docx tag, in order; [] when there
    are none."""
    if not isinstance(text, str) or PAGE_MARK not in text:
        return []
    return [m.span() for m in DOCX_FACTS.finditer(text)]
