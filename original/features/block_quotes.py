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

Measuring
---------
With the splitter on, a counted block quote leaves the measured prose the
way an indented paste's quote does: ``body_ops`` rewrites its fact line and
paragraph in the measured body (``preprocess._body``, mirrored by
``evidence.engine_view``) into the shape ``indented`` gives, four spaces
before each line of the paragraph wrapped at 70 characters, which the
citation cleaner removes and counts toward the block-quote habit
(``block_quote_rate``). So a .docx and the same paper pasted with the quote
indented measure exactly alike.

``counted_ranges`` says which quotes count. Candidates: the verified ones,
unless the teacher's choice includes exactly that part (measures it as
prose), and the block quotes the choice sets aside exactly (an exclude equal
to the part and to no other possible part's range). A candidate must lie
wholly in the measured body and hold a space (a one-word quote cannot be set
as a block). Then a quote counts only if the citation cleaner actually
removes its rewritten block: the measured body is built with the rewrites
and the cleaner's own rule (``preprocess._indent_blocks``) is read off it,
dropping any quote whose block it keeps, until every one left is removed.
On a paper whose paragraphs all start with a Tab or spaces (a paragraph
indent typed into the text), the cleaner takes indentation for the paper's
paragraph style and removes nothing, so its block quotes are listed as
possible and measured, as for an indented paste of the same shape; so is a
piece of a quote after a line holding only spaces (the cleaner wants a
truly blank line before a block). ``part_overrides.apply`` leaves the
excludes of counted quotes in the body for the rewrite; any other teacher
range, an exclude of a quote that does not count among them, is plain
removal.

If the rules' own verified quotes would take more than
``MAX_COUNTED_SHARE`` of the words the rules keep, none of them counts:
each is measured as prose and listed as possible, and a warning is logged.
That keeps forged or misread facts (a typed submission can carry the
characters of a fact line and the tag) from setting aside most of a paper.
The cap is the rules' alone: a teacher's exact exclude of a block quote
counts whatever the share (``part_overrides.MAX_EXCLUDED_SHARE`` bounds a
choice) and never returns the rules' quotes to the prose. Text not read
from a .docx with facts (a paste, a PDF, a .txt, a Collections answer) has
nothing counted and measures exactly as before.

The transition guard
--------------------
Past papers read before block quotes were counted, pastes from Word and PDFs
cannot show a .docx block quote, so they read near 0 on the block-quote
habit whatever the student wrote. Against them a new .docx with one counted
quote would jump on that one measurement (about +0.36, enough to reach the
cap on a single measurement's z). ``guard_needed`` says when a comparison
mixes the two: some paper in it, new or past, has a counted quote
(``counted_ranges``) and not every paper in it was read from a .docx with
facts. The scoring route then hands ``guard_mask()`` to
``quantum.scoring.score(leave_out=...)``, which leaves the habit out of that
comparison the way ``OPPORTUNITY_MASK=on`` leaves out a measurement a paper
gave no chance to occur (the past-paper mean stands in for it, and it leaves
the active set). The quote's words stay out of the measured prose either
way. When every paper is a .docx read with facts, or no paper has a counted
quote, the habit is compared as usual.

``GUARD`` is the guard's switch. It is a module setting, never read from the
environment or a request; only the document-parts harness's ``--no-guard``
arm sets it False.
"""

from __future__ import annotations

import logging
import re
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from ..constants import ALL_FEATURE_CODES, FEATURE_DIM
from . import feature_flags as _ff
from . import part_overrides as _po
from .docx_facts import FACT_PREFIX, N_BITS, facts_by_paragraph, is_docx_read
from .matter import DOCX_TAG, FACT_LINE, find_parts, kept_ranges

log = logging.getLogger(__name__)

__all__ = [
    "BODY_WORDS",
    "GUARD",
    "MAX_COUNTED_SHARE",
    "MIN_EXTRA_TENTHS",
    "QuoteParts",
    "body_ops",
    "counted_by_rules",
    "counted_ranges",
    "find",
    "guard_mask",
    "guard_needed",
    "indented",
]

#: An extra left indent below this many tenths of an inch is no quote.
MIN_EXTRA_TENTHS = 4
#: The transition guard's switch (see the module notes).
GUARD = True
#: A paragraph this long sets the body's usual indent, as in the .docx reader
#: (``upload_utils._BODY_WORDS``).
BODY_WORDS = 25
#: The rules' verified block quotes may take at most this share of the words
#: the rules keep (``matter.kept_ranges``, counted before any quote is
#: removed); above it none of them counts. A teacher's exact exclude of a
#: block quote counts whatever the share, so with a choice the counted quotes
#: may go past it.
MAX_COUNTED_SHARE = 0.40
#: The width an indented paste is wrapped at (``textwrap``'s own default).
_WRAP = 70
#: A fact line with its newline.
_FACT_LINE_LEN = len(FACT_PREFIX) + N_BITS + 1

Range = tuple[int, int]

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


# ── Measuring (splitter on) ──────────────────────────────────────────────────


def indented(paragraph: str) -> str:
    """``paragraph`` in the shape of an indented paste: wrapped at 70
    characters (whole words, never broken at a hyphen), each line after four
    spaces. A paragraph that fits on one line is split at the space nearest
    its middle, since the citation cleaner removes an indented block of two
    lines or more; one with no space is returned unchanged (it stays prose)."""
    lines = textwrap.wrap(paragraph, width=_WRAP, break_long_words=False, break_on_hyphens=False)
    if len(lines) == 1:
        line = lines[0]
        spaces = [i for i, c in enumerate(line) if c == " "]
        if not spaces:
            return paragraph
        middle = len(line) / 2
        cut = min(spaces, key=lambda i: abs(i - middle))
        lines = [line[:cut].rstrip(" "), line[cut + 1 :].lstrip(" ")]
    if len(lines) < 2:
        return paragraph
    return "\n".join("    " + line for line in lines)


def _paragraph(text: str, r: Range) -> str:
    """The paragraph of a quote range, its last newline left out."""
    a, b = r
    return text[a : b - 1] if text[b - 1] == "\n" else text[a:b]


def _blocks(paragraph: str) -> bool:
    """Does ``indented`` make a block of ``paragraph``? Not when it has no
    space to split at: then it stays prose and does not count."""
    return indented(paragraph) != paragraph


def _words(text: str, ranges: Sequence[Range]) -> int:
    return sum(len(text[a:b].split()) for a, b in ranges)  # a fact line is whitespace


def _inside(r: Range, segments: Sequence[Range]) -> bool:
    return any(s <= r[0] and r[1] <= e for s, e in segments)


def _segments(
    kept: list[Range], choice: _po.PartOverride | None, counting: Sequence[Range]
) -> list[Range]:
    """The measured body's segments: the rules' ``kept`` ranges under
    ``choice`` (as ``part_overrides.apply`` applies it) when the quotes in
    ``counting`` count, so their excludes stay in the body."""
    if choice is None:
        return kept
    left = tuple(r for r in choice.exclude if r not in counting)
    return _po.combine(kept, _po.PartOverride(left, choice.include))


def _removed(text: str, segments: Sequence[Range], ranges: Sequence[Range]) -> list[Range]:
    """Those of ``ranges`` (each wholly inside ``segments``) whose rewritten
    block the citation cleaner removes from the body built with all of them
    rewritten: its own rule (``preprocess._indent_blocks``) read off that
    body, each block found in order among the blocks it removes."""
    from . import preprocess as _pp  # preprocess imports this module

    ops = _ops(text, segments, ranges)
    body = _pp._measured_body(text, list(segments), ops)
    blocks = [repl for _, _, repl in ops]
    removed: list[Range] = []
    k = 0
    for match in _pp._indent_blocks(body):
        found = next((i for i in range(k, len(blocks)) if blocks[i] == match.group(0)), None)
        if found is not None:
            removed.append(ranges[found])
            k = found + 1
    return removed


def _count(text: str, choice: _po.PartOverride | None, warn: bool = True) -> list[Range]:
    """The block quotes of a .docx ``text`` that count under ``choice`` (see
    the module notes): the rules' verified ones (none over
    ``MAX_COUNTED_SHARE``) not exactly included, and the block quotes
    exactly excluded (none that is another possible part's exact range),
    each wholly in the measured body, with a space ``indented`` can split
    at, and with its rewritten block removed by the citation cleaner."""
    parts = find_parts(text)
    kept = kept_ranges(text)
    verified = [
        (r.start, r.end) for r in parts.quotes if _blocks(_paragraph(text, (r.start, r.end)))
    ]
    quote_words, body_words = _words(text, verified), _words(text, kept)
    if verified and quote_words > MAX_COUNTED_SHARE * body_words:
        if warn:
            log.warning(
                "block_quotes: block quotes would take %d of %d body words (over %.0f%%); "
                "measuring them as prose",
                quote_words,
                body_words,
                MAX_COUNTED_SHARE * 100,
            )
        verified = []
    include = set(choice.include) if choice is not None else set()
    exclude = set(choice.exclude) if choice is not None else set()
    other = {(r.start, r.end) for r in parts.possible if r.kind != "block_quote"}
    quotes = {(r.start, r.end) for r in [*parts.quotes, *parts.possible] if r.kind == "block_quote"}
    chosen = {r for r in quotes & exclude if r not in other and _blocks(_paragraph(text, r))}
    candidates = sorted({r for r in verified if r not in include} | chosen)
    # Drop the quotes whose block the cleaner keeps, then look again: the
    # body changes with each quote dropped (its exclude becomes plain removal).
    while candidates:
        segments = _segments(kept, choice, candidates)
        candidates = [r for r in candidates if _inside(r, segments)]
        removed = _removed(text, segments, candidates)
        if removed == candidates:
            break
        candidates = removed
    return candidates


@_ff.text_cache(maxsize=32)
def _counted(text: str) -> tuple[Range, ...]:
    return tuple(_count(text, _po.for_text(text)))


def counted_ranges(text: str) -> list[Range]:
    """Stored-text ranges (as ``QuoteParts`` gives them) of the block quotes
    that leave the measured prose and count toward the block-quote habit, in
    order. With the splitter on: the verified quotes (``matter.find_parts``)
    the paper's choice does not include, none of them when together they
    would take more than ``MAX_COUNTED_SHARE`` of the words the rules keep,
    plus the possible ones the choice excludes exactly
    (``part_overrides.for_text``); of those, only the ones whose rewritten
    block the citation cleaner removes (so not on a paper whose paragraphs
    all start with a Tab, nor a piece after a line of spaces). See the module
    notes. ``[]`` with the splitter off, and for any text not read from a
    .docx with facts."""
    if not _ff.matter_splitter_enabled() or not is_docx_read(text):
        return []
    return list(_counted(text))


def guard_needed(new_text: str, past_texts: Sequence[str]) -> bool:
    """Does the comparison of ``new_text`` with ``past_texts`` need the
    transition guard (see the module notes)? True when some text in it has
    a counted block quote (``counted_ranges``: each past paper is handed with
    its stored choice, ``part_overrides.text_of``) and not every text in it
    was read from a .docx with facts. False when ``GUARD`` is False or the
    splitter is off (in the environment or in the measurement in force)."""
    if not GUARD or not _ff.matter_splitter_enabled():
        return False
    texts = [new_text, *past_texts]
    if all(is_docx_read(t) for t in texts):
        return False
    return any(counted_ranges(t) for t in texts)


def guard_mask() -> np.ndarray:
    """``score(leave_out=...)``'s mask for the guard: boolean, shape
    ``(FEATURE_DIM,)``, True only at ``block_quote_rate``. A new array each
    call."""
    mask = np.zeros(FEATURE_DIM, dtype=bool)
    mask[ALL_FEATURE_CODES.index("block_quote_rate")] = True
    return mask


def counted_by_rules(text: str) -> list[Range]:
    """The block quotes the rules alone count, as ``counted_ranges`` with no
    choice of parts and whatever the switch: for the parts list, which shows
    what the rules did beside what the teacher chose. Logs nothing."""
    if not is_docx_read(text):
        return []
    return _count(text, None, warn=False)


def body_ops(text: str, segments: Sequence[Range]) -> list[tuple[int, int, str]]:
    """Replacements for ``pdf_reflow.apply_ops`` in body coordinates (the
    ``segments`` of ``text`` joined, as ``preprocess._body`` joins them): for
    each counted range (``counted_ranges``) lying wholly inside one segment,
    its fact line and paragraph (its last newline kept) become
    ``indented(paragraph)``. A fact line outside the segments (cut with a
    part set aside, which can end where the quote's own text starts) is left
    to that cut: only the paragraph is replaced. A quote with nothing but
    whitespace before it in the body (newlines, page marks, fact lines: a
    quote opening the paper after its title page) takes that whitespace too,
    so it starts the body: the cleaner reads an indented block only at the
    start of the text or after a blank line. ``[]`` when nothing counts."""
    counted = counted_ranges(text)
    return _ops(text, segments, counted) if counted else []


def _ops(
    text: str, segments: Sequence[Range], ranges: Sequence[Range]
) -> list[tuple[int, int, str]]:
    """``body_ops`` for the quote ``ranges`` (sorted), in their order: one op
    for each that lies wholly inside one segment."""
    ops: list[tuple[int, int, str]] = []
    offset = 0
    blank = True  # nothing but whitespace in the body so far
    for s, e in segments:
        for a, b in ranges:
            if not (s <= a and b <= e):
                continue
            paragraph = _paragraph(text, (a, b))
            end = a + len(paragraph)
            fact = a - _FACT_LINE_LEN
            start = fact if fact >= s and FACT_LINE.match(text, fact) else a
            first = blank and not text[s:start].strip()
            ops.append((0 if first else offset + start - s, offset + end - s, indented(paragraph)))
        blank = blank and not text[s:e].strip()
        offset += e - s
    return ops
