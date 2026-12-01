"""Block quotes in a .docx, decided from the facts its reader kept
(``MATTER_SPLITTER_ENABLED``; ``features.matter.find_parts``).

The .docx reader does not decide anything: it writes a fact line before each
paragraph in a quotation style or indented past the body
(``features.docx_facts``). The decision is made here, at measurement, so the
splitter's rules version and the backfill cover it.

Verified block quote
    A quotation style (Quote, Intense Quote, Block Text, a name holding
    "quote"); or an extra left indent of at least ``MIN_EXTRA_TENTHS``
    tenths of an inch together with one more sign: a right indent, tighter
    line spacing than the body, a footnote reference, the paragraph before
    ending in a colon, or this one ending in a citation in brackets.
Possible block quote
    An extra left indent of at least ``MIN_EXTRA_TENTHS`` with no other
    sign. Measured as prose and listed for the teacher (when unsure, measure
    it as prose).
Never
    A list item or a heading style, whatever else it carries. A hanging
    entry (a list of sources) gets no fact line at all.

The writer's own indented text (a prayer, a poem, an outline, a letter) is
the failure to avoid. An indent only means something against the body's
usual indent, and the reader measures that on paragraphs of at least
``BODY_WORDS`` words. A paper with no such paragraph at the body's indent
(only short paragraphs, say) has an indent the reader never measured, so
there an indent with another sign is only possible; a quotation style still
counts, since it is a style and not an indent.

Facts are read from the full stored text, never from a measured body: a
part set aside just before a paragraph can take in that paragraph's fact
line (a list of sources ends where the next paragraph's own text starts).
``find`` knows nothing of the other parts; ``matter.find_parts`` drops a
quote that overlaps a part it sets aside (an annotation in a list of
sources, a line of a title page) and lists the rest (``Parts.quotes``; the
possible ones join ``Parts.possible``, kind ``"block_quote"``).

``GUARD`` is the switch for the transition guard that leaves the
block-quote habit out of a comparison mixing papers that can and cannot show
a .docx block quote; only the document-parts harness's ``--no-guard`` arm
sets it False.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .docx_facts import facts_by_paragraph
from .matter import DOCX_TAG, PAGE_MARK, PDF_TAG

__all__ = ["BODY_WORDS", "GUARD", "MIN_EXTRA_TENTHS", "QuoteParts", "find"]

#: An extra left indent below this many tenths of an inch is no quote.
MIN_EXTRA_TENTHS = 4
#: The transition guard's switch (see the module notes).
GUARD = True
#: A paragraph this long sets the body's usual indent, as in the .docx reader
#: (``upload_utils._BODY_WORDS``).
BODY_WORDS = 25

# A paragraph ending in a citation in brackets: "(Romans 8:37-39).",
# "(Mill, On Liberty)", a closing quotation mark after it.
_CITATION_END = re.compile(r"\([^()\n]{1,80}\)[.!?]?[\"”’]?\s*$")


@dataclass(frozen=True)
class QuoteParts:
    """Stored-text ranges of block quotes: the paragraph's whole lines, its
    fact line left out, its last newline in (none before a tag or at the end
    of the text), as ``matter.MatterRange`` takes a part's lines."""

    verified: list[tuple[int, int]]
    possible: list[tuple[int, int]]


def _after_colon(text: str, pos: int) -> bool:
    """The last character before ``pos`` that is not whitespace is a colon.
    Blank lines, fact lines and page marks are all whitespace, so this is the
    end of the previous non-blank paragraph with those ignored."""
    i = pos - 1
    while i >= 0 and text[i].isspace():
        i -= 1
    return i >= 0 and text[i] == ":"


def _body_measured(text: str, indented: set[int]) -> bool:
    """A paragraph of at least ``BODY_WORDS`` words that the reader did not
    find indented past the body (``indented``: the offsets where those
    start). A paragraph is a run of lines that are not blank, a page mark or
    a fact line, as ``docx_facts.facts_by_paragraph`` reads one."""
    pos, start, words = 0, -1, 0
    for line in [*text.split("\n"), ""]:
        if line.strip():
            if start < 0:
                start, words = pos, 0
            words += len(line.split())
        elif start >= 0:
            if words >= BODY_WORDS and start not in indented:
                return True
            start = -1
        pos += len(line) + 1
    return False


def find(text: str) -> QuoteParts:
    """The verified and possible block quotes of ``text`` (see the module
    notes); none when it carries no fact line."""
    if PAGE_MARK not in text:
        return QuoteParts([], [])
    paragraphs = facts_by_paragraph(text)
    if not paragraphs:
        return QuoteParts([], [])
    end = len(text)
    for tag in (DOCX_TAG, PDF_TAG):
        if text.endswith(tag):
            end -= len(tag)
            break
    indented = {a for _, a, _, f in paragraphs if f.extra_left_tenths >= 1}
    measured = _body_measured(text, indented)
    verified: list[tuple[int, int]] = []
    possible: list[tuple[int, int]] = []
    for fact_start, a, b, f in paragraphs:
        if f.list_item or f.heading_style:
            continue
        rng = (a, b + 1 if b < end else b)
        indent = f.extra_left_tenths >= MIN_EXTRA_TENTHS
        sign = (
            f.right_indent
            or f.tight_spacing
            or f.footnote_ref
            or _after_colon(text, fact_start)
            or _CITATION_END.search(text[a:b]) is not None
        )
        if f.quote_style or (indent and sign and measured):
            verified.append(rng)
        elif indent:
            possible.append(rng)
    return QuoteParts(verified, possible)
