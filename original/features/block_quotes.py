"""Block quotes in a .docx, decided from the facts its reader kept
(``MATTER_SPLITTER_ENABLED``; ``features.matter.find_parts``).

The .docx reader does not decide anything: it writes a fact line before
each paragraph that is not body prose (``features.docx_facts``,
``upload_utils``). Those are each paragraph in a quotation style, each list
item, each heading, each paragraph indented past the body, each one whose
first line hangs or is outdented, and each one set centred or right. A
hanging or outdented paragraph not in a quotation style (an entry in a list
of sources), and a centred or right one in no quotation style and no list
item or heading (a title, an epigraph), gets a fact line with every bit off,
which means "not body prose, and no sign of a quote" and is never written
for any other reason. Two soft line breaks leave a blank line inside one
paragraph, which ends a paragraph here; the reader writes the fact line
again before each piece after one, so a piece is decided on the facts of
its paragraph and its own words. The decision is made here, at
measurement, so the splitter's rules version and the backfill cover it.

Fact lines count only in a text that ends with the .docx tag
(``docx_facts.is_docx_read``): a text read from a .docx since fact lines were
kept. Any other text (typed, pasted, a PDF, a .docx stored before facts) has
no block quotes and no possible ones, even if it carries the characters of a
fact line, so a submission cannot claim one.

Verified block quote
    A quotation style (Quote, Intense Quote, Block Text, a name holding
    "quote"); or an extra left indent of at least ``MIN_EXTRA_TENTHS``
    tenths of an inch together with one more sign: a right indent, tighter
    line spacing than the body, a footnote reference, or the paragraph
    ending in a citation in brackets.
Possible block quote
    An extra left indent of at least ``MIN_EXTRA_TENTHS`` with no other
    sign. Measured as prose and listed for the teacher (when unsure, measure
    it as prose). A colon ending the paragraph before is not a sign: a
    writer introduces her own points ("My points are these:") or a letter
    ("Dear Professor Hale:") that way too.
Never
    A list item or a heading style, whatever else it carries, and a
    paragraph with the all-zero fact line (no quotation style and no extra
    indent, so it is neither verified nor possible). The reader records a
    quotation style whatever the first-line indent, so a hanging paragraph
    in a quotation style is verified like any other paragraph in that style.

Each paragraph is decided on its own facts. A quotation set in by hand over
several paragraphs is verified paragraph by paragraph: a paragraph of it
without a sign of its own (say, every paragraph but the last, which carries
the citation) is only possible, so it is measured and listed for the
teacher.

The writer's own indented text (a prayer, a poem, an outline, a letter) is
the failure to avoid. An indent only means something against the body's
usual indent, and the reader measures that on paragraphs of at least
``BODY_WORDS`` words that are not list items, headings, in a quotation
style, hanging, or set centred or right. Each piece of every paragraph that
is one of those carries a fact line, so only a long piece with no fact line
at all is taken as that body here, and none of its words may lie in a part
``matter.find_parts`` sets aside (a title page typed flush left as one
paragraph is not the body). A paper with none (only short paragraphs, or
short ones beside a long quote, long list items, a long heading, long
hanging entries or a long centred epigraph) has no measured body indent, so
there an indent with another sign is only possible; a quotation style still
counts, since it is a style and not an indent.

Known limit: a list of sources set flush left, without hanging indents, is
formatted exactly like prose. When the splitter does not set it aside, a
long entry there carries no fact line and is taken as the body.

Facts are read from the full stored text, never from a measured body: a
part set aside just before a paragraph can take in that paragraph's fact
line (a list of sources ends where the next paragraph's own text starts).
``find`` knows of the other parts only the ranges it is handed, and uses
them only to keep their lines out of the body; ``matter.find_parts`` hands
it the parts it sets aside, drops a quote that overlaps one (an annotation
in a list of sources, a line of a title page) and lists the rest
(``Parts.quotes``; the possible ones join ``Parts.possible``, kind
``"block_quote"``).

``GUARD`` is the switch for the transition guard that leaves the
block-quote habit out of a comparison mixing papers that can and cannot show
a .docx block quote; only the document-parts harness's ``--no-guard`` arm
sets it False.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .docx_facts import facts_by_paragraph, is_docx_read
from .matter import DOCX_TAG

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


def _body_measured(
    text: str, with_facts: set[int], set_aside: Sequence[tuple[int, int]] = ()
) -> bool:
    """A paragraph of at least ``BODY_WORDS`` words that carries no fact line
    (``with_facts``: the offsets where those that do start), counting no
    word on a line that overlaps a ``set_aside`` range. A paragraph is a run
    of lines that are not blank, a page mark or a fact line, as
    ``docx_facts.facts_by_paragraph`` reads one."""
    pos, start, words = 0, -1, 0
    for line in [*text.split("\n"), ""]:
        if line.strip():
            if start < 0:
                start, words = pos, 0
            end = pos + len(line)
            if not any(a < end and pos < b for a, b in set_aside):
                words += len(line.split())
        elif start >= 0:
            if words >= BODY_WORDS and start not in with_facts:
                return True
            start = -1
        pos += len(line) + 1
    return False


def find(text: str, set_aside: Sequence[tuple[int, int]] = ()) -> QuoteParts:
    """The verified and possible block quotes of ``text`` (see the module
    notes); none unless it was read from a .docx with facts. ``set_aside``:
    stored-text ranges of the parts ``matter.find_parts`` sets aside, whose
    lines never count as the body."""
    if not is_docx_read(text):
        return QuoteParts([], [])
    paragraphs = facts_by_paragraph(text)
    if not paragraphs:
        return QuoteParts([], [])
    end = len(text) - len(DOCX_TAG)
    measured = _body_measured(text, {a for _, a, _, _ in paragraphs}, set_aside)
    verified: list[tuple[int, int]] = []
    possible: list[tuple[int, int]] = []
    for _, a, b, f in paragraphs:
        if f.list_item or f.heading_style:
            continue
        rng = (a, b + 1 if b < end else b)
        indent = f.extra_left_tenths >= MIN_EXTRA_TENTHS
        sign = (
            f.right_indent
            or f.tight_spacing
            or f.footnote_ref
            or _CITATION_END.search(text[a:b]) is not None
        )
        if f.quote_style or (indent and sign and measured):
            verified.append(rng)
        elif indent:
            possible.append(rng)
    return QuoteParts(verified, possible)
