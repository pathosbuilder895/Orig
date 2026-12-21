"""Leave quoted words out of the measured prose (the ``quote`` measurement,
``QUOTE_STRIP_ENABLED``; off by default).

Why
---
The citation cleaner (``preprocess._clean_prose``, always on) already leaves
out a double-quoted quotation of more than 40 words and a whole indented
paragraph. Everything shorter stays in: "Paul says "we are more than
conquerors through him that loved us" (Rom 8:37)" is measured as if the
student had written those eleven words. A seminary paper quotes scripture
and sources this way all the time, so another writer's words leak into
sentence length, vocabulary, function words and punctuation.

The rule (``quote_ops``)
------------------------
Applied by ``preprocess._clean_prose`` to the measured body, after indented
block quotes are removed and before the citation markers are. A quotation is
removed when all of these hold:

* it opens and closes with double quotation marks, read the way the
  long-quote rule reads them (``preprocess._DOUBLE_QUOTE_BLOCK``): a curly
  opening mark, or a straight one at the start of the text or after a space,
  an opening bracket or a dash and followed by a non-space; a curly closing
  mark, or a straight one after a non-space and followed by a space,
  punctuation, a closing bracket, a dash or the end;
* it holds no other double quotation mark and no blank line. So a match can
  never run from one short quote's closing mark to the next one's opening
  mark (the 2026-10-24 bug class: the prose between two short quotes is
  never removed), nested or unbalanced marks give no match (the text is
  kept), and a quotation never runs across a paragraph break;
* it holds at least ``MIN_QUOTE_WORDS`` (8) words.

Why 8: below that a quotation mostly works as a phrase inside the student's
own sentence, a term or title ("sola fide"), a scare quote, an echoed phrase
("a light to the nations", 5 words), and the sentence around it is the
student's syntax. From about 8 words a quotation is usually a clause or a
sentence someone else wrote ("I am the way, the truth, and the life", 10
words). The cut-off was chosen before any measurement was run.

A quotation over paragraphs, written the usual way (each paragraph opens
with a mark, only the last one closes), is removed whole when every
paragraph of it starts with an opening mark, holds no other double mark, and
only the last ends with a closing mark (``_paragraph_runs``). Anything less
clear is kept.

Single quotation marks are never read: an apostrophe and a closing single
mark are the same character, so a rule would cut the writer's own words
("the students' work ... the 'law'"). A paper that quotes in single marks
(British style) keeps its quotations in. Neither is dialogue told apart from
a quoted source: under this measurement a story's dialogue is left out too.

What replaces a quotation
-------------------------
Nothing, with two repairs so the student's own sentence keeps its shape:

* when the quotation ends the student's sentence ("Paul writes, "... loved
  us." Then ..."), a full stop stands where it was (also for a quoted
  question or exclamation, which is not the student's), so the sentence
  still ends there and the next one is not joined to it;
* a comma or colon that only introduced the quotation is dropped when
  punctuation follows the gap, so "As Paul writes, "...", which shows X"
  becomes "As Paul writes, which shows X", not "As Paul writes,, which
  shows X".

A citation right after the quotation ("(Rom 8:37)", a note number) is looked
past when deciding what follows, since the cleaner removes it next. A
placeholder word was considered and not used: every word-level habit would
count it (vocabulary, word length, part of speech), and it would be the same
word in every paper.

Not validated on student writing; see ``validation/quote_strip/README.md``.
"""

from __future__ import annotations

import re

#: The version of this rule a stored measurement with the quote bit was made
#: under (``extra_vectors["quote"]``, ``"fs2+quote"``, ... and a teacher's
#: ``choice_vectors`` of those; ``features/rules_stamp.py`` writes and checks
#: the stamp as ``"q<version>"``). Add 1 whenever a change here, or to the
#: quote step of ``features.preprocess``, can change what is measured for
#: some text. Measurements with the quote bit did not exist before this
#: stamp, so there is no unstamped version: one without it is stale.
RULES_VERSION = 1

#: A quotation of at least this many words is left out.
MIN_QUOTE_WORDS = 8

# Built with chr() to keep the source ASCII: curly double marks and dashes.
_LQ, _RQ = chr(0x201C), chr(0x201D)
_DASHES = chr(0x2014) + chr(0x2013) + "-"
_QUOTE_CHARS = '"' + _LQ + _RQ
_NO_QUOTE = "[^" + _QUOTE_CHARS + "]"
# One quotation inside a paragraph: the long-quote rule's delimiters
# (preprocess._DOUBLE_QUOTE_BLOCK) with no length floor, and no blank line
# inside (a newline followed by optional spaces and another newline).
_INLINE = re.compile(
    r"(?<![^\s(\[{" + _DASHES + r"])\"(?=[^\s" + _QUOTE_CHARS + r"])"
    r"(?:(?!\n[ \t]*\n)" + _NO_QUOTE + r")+?"
    r"(?<=\S)\"(?=[\s.,;:!?)\]}" + _DASHES + r"]|$)"
    r"|" + _LQ + r"(?:(?!\n[ \t]*\n)" + _NO_QUOTE + r")+?" + _RQ,
)
_PARAGRAPH = re.compile(r"[^\n]+(?:\n(?![ \t]*\n)[^\n]*)*")
_OPENS = re.compile(r"[ \t]*(?:" + _LQ + r"|\"(?=\S))")
# The last paragraph of a run: a closing mark, then at most a citation and
# punctuation.
_LAST_CLOSES = re.compile(r"(?:" + _RQ + r"|(?<=\S)\")(?:[ \t]*\([^()\n]*\))?[.,;:]?[ \t]*$")
_TERMINAL = ".?!"
_PUNCT = ".,;:!?"
_INTRO = ",:"


def _words(s: str) -> int:
    return len(s.split())


def _paragraph_runs(body: str) -> list[tuple[int, int]]:
    """Quotations written over two or more paragraphs, as [start, end): each
    paragraph but the last opens with a mark and holds no other double mark;
    the last opens and closes (a citation may follow the closing mark) and
    holds no other. Anything else is not a run."""
    paras = [
        (m.start(), m.end()) for m in _PARAGRAPH.finditer(body) if body[m.start() : m.end()].strip()
    ]
    runs: list[tuple[int, int]] = []
    i = 0
    while i < len(paras):
        j = i
        while j < len(paras) and _marks(body, paras[j]) == 1 and _OPENS.match(body, paras[j][0]):
            j += 1
        if j > i and j < len(paras) and _is_last(body, paras[j]):
            a, b = paras[i]
            lead = len(body[a:b]) - len(body[a:b].lstrip(" \t"))
            runs.append((a + lead, paras[j][1]))
            i = j + 1
        else:
            i = max(j, i + 1)
    return runs


def _marks(body: str, para: tuple[int, int]) -> int:
    text = body[para[0] : para[1]]
    return sum(text.count(c) for c in _QUOTE_CHARS)


def _is_last(body: str, para: tuple[int, int]) -> bool:
    text = body[para[0] : para[1]]
    return (
        _marks(body, para) == 2
        and _OPENS.match(text) is not None
        and _LAST_CLOSES.search(text) is not None
    )


def _spans(body: str) -> list[tuple[int, int, bool]]:
    """Every double-quoted quotation in ``body``: (start, end, over
    paragraphs), in order and not overlapping. Quotations over paragraphs
    first, then the one-paragraph quotations outside them."""
    runs = _paragraph_runs(body)
    spans = [(a, b, True) for a, b in runs]
    for m in _INLINE.finditer(body):
        if not any(a <= m.start() < b for a, b in runs):
            spans.append((m.start(), m.end(), False))
    return sorted(spans)


def quote_spans(body: str, min_words: int = 1) -> list[tuple[int, int]]:
    """Each double-quoted quotation in ``body`` of at least ``min_words``
    words, as [start, end) with its marks, in order and not overlapping."""
    return [(a, b) for a, b, _ in _spans(body) if _words(body[a:b]) >= min_words]


def _skip_after(body: str, pos: int, skippers: tuple[re.Pattern, ...]) -> int:
    """Past spaces and any citation the cleaner removes after this step."""
    while True:
        start = pos
        while pos < len(body) and body[pos] in " \t":
            pos += 1
        for pat in skippers:
            m = pat.match(body, pos)
            if m and m.end() > pos:
                pos = m.end()
                break
        if pos == start:
            return pos


_REPORTING = re.compile(
    r"\b(?:says?|said|writes?|wrote|states?|stated|argues?|argued|reads?|"
    r"declares?|declared|notes?|noted|reports?|reported|observes?|observed|"
    r"explains?|explained|claims?|claimed|asks?|asked|adds?|added)\s*[:,]?\s*$",
    re.I,
)


def reporting_offset(body: str, start: int, end: int) -> int | None:
    """Find the author's reporting verb for a removed inline quotation.

    Match the source habit's three-word minimum. The edit may include the
    introductory comma or colon, so count only words inside the marks.
    """
    left = max(0, start - 64)
    match = _REPORTING.search(body[left:start])
    if not match or "\n" in match.group():
        return None
    inner = body[start:end].lstrip(",: \t")
    if not inner or inner[0] not in _QUOTE_CHARS or _words(inner[1:-1]) < 3:
        return None
    return left + match.start()


def _own_line(body: str, a: int, b: int) -> bool:
    # Inspect just the adjacent whitespace even on very long single-line pastes.
    while a and body[a - 1] in " \t":
        a -= 1
    while b < len(body) and body[b] in " \t":
        b += 1
    return (not a or body[a - 1] == "\n") and (b == len(body) or body[b] == "\n")


def _source_use(body: str, a: int, b: int, skippers: tuple[re.Pattern, ...]) -> bool:
    """Attribution, attached citation, or a complete set-off quoted sentence."""
    if _REPORTING.search(body[max(0, a - 64) : a]):
        return True
    right = re.match(r"[ \t]*[,.;:]?[ \t]*", body[b : b + 64])
    if right and any(p.match(body, b + right.end()) for p in skippers):
        return True
    # A quotation on its own line must be a sentence, not just a quoted
    # term, title or emphasis in the writer's sentence.
    return body[a + 1 : b - 1].rstrip().endswith((".", "?", "!")) and _own_line(body, a, b)


def quote_ops(
    body: str, skippers: tuple[re.Pattern, ...] = (), *, fs3: bool = False, strip: bool = True
) -> list[tuple[int, int, str]]:
    """Under FS3 also remove shorter attributed or set-off quotations.
    Edits (start, end, replacement) that leave each quotation of at least
    ``MIN_QUOTE_WORDS`` words out of ``body``, in order and not overlapping
    (the shape of ``pdf_reflow.reflow_ops``). ``skippers``: the citation
    patterns the cleaner removes after this step, looked past when reading
    what follows a quotation."""
    ops: list[tuple[int, int, str]] = []
    for a, b, over_paragraphs in _spans(body):
        n = _words(body[a:b])
        if not (strip and n >= MIN_QUOTE_WORDS):
            if not fs3 or not (n > 40 or _source_use(body, a, b, skippers)):
                continue
        if fs3 and _own_line(body, a, b):
            ops.append((a, b, ""))
            continue
        if over_paragraphs:  # whole paragraphs, as an indented block is removed
            ops.append((a, b, " "))
            continue
        inner = body[a + 1 : b - 1].rstrip()
        after = _skip_after(body, b, skippers)
        nxt = body[after] if after < len(body) else ""
        # The quotation ended the student's sentence: the sentence still
        # ends there, with a full stop (a quoted question is not the
        # student's question).
        ends = inner[-1:] in tuple(_TERMINAL) and (
            nxt == "" or nxt.isupper() or nxt in "\n" + _QUOTE_CHARS
        )
        keep = "." if ends else ""
        start = a
        k = a
        while k > 0 and body[k - 1] in " \t":
            k -= 1
        # A comma or colon that only introduced the quotation goes when
        # punctuation follows the gap.
        # (A quotation ends with its closing mark, so that comma is never
        # inside the quotation before.)
        if k > 0 and body[k - 1] in _INTRO and (keep or nxt in tuple(_PUNCT)):
            start = k - 1
        ops.append((start, b, keep or " "))
    return ops


def quoted_share(prose: str) -> tuple[int, int]:
    """(words inside double-quoted quotations, words) of measured ``prose``,
    quotations of any length, read with the same delimiters. Report-only."""
    total = _words(prose)
    quoted = sum(_words(prose[a:b]) for a, b in quote_spans(prose))
    return quoted, total
