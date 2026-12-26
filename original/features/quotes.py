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
from dataclasses import dataclass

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


# ── FEATURE_SET=3: marks typed with a stray or a missing space ───────────────
#
# '" Thousands of surfers were waiting."', 'cowboys."The boat trips were fun"',
# 'with"form shadows"'. ``_INLINE`` reads a straight mark by the space beside it,
# so it passes over these. They are read by turns, inside one line and only
# between the quotations ``_INLINE`` found: a mark that can open, then the next
# that can close. An unpaired mark is left alone, and inches (5'10") never open.
_CLOSES_AFTER = frozenset(" \t\n.,;:!?)]}" + _DASHES)


def _can_open(body: str, i: int) -> bool:
    if body[i] == _RQ:
        return False
    before, after = body[i - 1 : i], body[i + 1 : i + 2]
    if body[i] == _LQ or not before or before in " \t\n([{" + _DASHES:
        return after not in ("", "\n")
    return not before.isdigit() and after not in _CLOSES_AFTER and after != ""


def _can_close(body: str, i: int) -> bool:
    if body[i] == _LQ:
        return False
    before, after = body[i - 1 : i], body[i + 1 : i + 2]
    # A mark with a space before it and a word right after it opens another one.
    return body[i] == _RQ or not (before.isspace() and after and after not in _CLOSES_AFTER)


def typed_quote_spans(body: str) -> list[tuple[int, int]]:
    """``quote_spans`` and the quotations whose marks were typed carelessly."""
    spans = quote_spans(body)
    marks = [i for i, c in enumerate(body) if c in _QUOTE_CHARS]
    taken = iter([*spans, (len(body), len(body))])
    a, b = next(taken)
    found: list[tuple[int, int]] = []
    opened: int | None = None
    for i in marks:
        while i >= b and b < len(body):
            a, b = next(taken)
            opened = None  # no pair reaches across a quotation already read
        if a <= i < b:
            continue
        if opened is not None and "\n" in body[opened:i]:
            opened = None
        if opened is None:
            opened = i if _can_open(body, i) else None
        elif _can_close(body, i):
            # 'occurs."This ...': the mark may as well close a lost quotation, so
            # a long stretch after one is not taken for a source's words.
            glued = body[opened - 1 : opened] in tuple(_TERMINAL)
            said = _words(body[opened + 1 : i])
            if said and not (glued and said > 40):
                found.append((opened, i + 1))
            opened = None
        else:
            opened = i
    return sorted(spans + found)


def has_marks(text: str) -> bool:
    """Cheap check: does the text hold a double quotation mark at all?"""
    return any(c in text for c in _QUOTE_CHARS)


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


# ── FEATURE_SET=3: which quotations are a source's words ─────────────────────
#
# A story's dialogue is the student's own writing, and 'Mom said, "We are out
# of milk."' has the same shape as 'Smith said, "Hope grows slowly."'. So a
# reporting verb alone proves nothing. A quotation of up to 40 words is taken
# out only when the paper itself says where it came from: a citation follows
# the closing mark, or the speaker is a source the paper cites elsewhere
# (``preprocess.cited_names``). Anything else stays, the safe side.

_VERB = (
    r"(?:say|said|write|wrote|state|argue|read|declare|note|report|observe|explain|claim|ask|"
    r"add|insist|maintain|contend|believe|conclude|suggest|remark|assert|admit|admitted|warn|reply|"
    r"replied|replies|tell|told|think|thought|mention|describe|comment|acknowledge|propose|"
    r"emphasi[sz]e|point(?:s|ed)?\s+out|put(?:s)?\s+it)(?:s|d|ed)?"
)
_ADVERB = r"(?:\w+ly|also|then|has|had|have|once|further|later|again|both|even|often)"
_NAME = r"(?:(?:Dr|Mr|Mrs|Ms|Prof|Rev|St|[A-Z])\.|[A-Z][\w'\u2019-]*)"
_NAMES = _NAME + r"(?:\s+(?:(?:and|&)\s+)?" + _NAME + r"){0,4}(?:\s+et\s+al\.?)?"
_YEAR = r"(?:\s*\([^()\n]{1,40}\))?"
#: A reporting verb that introduces the quotation right after it.
_REPORTING = re.compile(r"\b" + _VERB + r"(?:\s+that)?\s*[:,]?\s*$", re.I)
_NAMED_BEFORE = re.compile(
    r"(?P<names>" + _NAMES + r")" + _YEAR + r"(?:\s+" + _ADVERB + r"){0,2}\s+"
    r"(?i:" + _VERB + r")(?:\s+that)?\s*[:,]?\s*$"
    r"|(?i:according\s+to|in\s+the\s+(?:words|view)\s+of)\s+(?P<names2>" + _NAMES + r"),?\s*$"
)
_NAMED_AFTER = re.compile(
    r"[ \t]*,?\s*(?:(?i:" + _VERB + r")(?:\s+" + _ADVERB + r")?\s+(?P<names>" + _NAMES + r")"
    r"|(?P<names2>"
    + _NAMES
    + r")"
    + _YEAR
    + r"(?:\s+"
    + _ADVERB
    + r"){0,2}\s+(?i:"
    + _VERB
    + r"))\b"
)
#: Any speech tag after a quotation, whoever speaks: '"..." she said'.
_TAG_AFTER = re.compile(r"[ \t]*,?\s*(?:[\w'\u2019.-]+\s+){0,3}?(?P<verb>" + _VERB + r")\b", re.I)
_LEFT = 160  # characters read before a quotation: room for a long name
_BLANK_LINE = re.compile(r"\n[ \t]*\n")
#: A page on its own, "(44)" or "(p. 44)": a citation when it follows a quotation.
_PAGE_REF = re.compile(r"\((?:pp?\.\s*)?\d{1,4}(?:[\u2013-]\d{1,4})?\)")


@dataclass(frozen=True)
class Removal:
    """One quotation the FEATURE_SET=3 cleaner takes out of ``body``."""

    start: int
    end: int
    replacement: str
    #: Where the student's own sentence was cut, or None when the quotation
    #: stood on its own and no sentence of the student's lost words.
    cut: int | None
    #: The reporting verb left behind, for the habit of crediting sources.
    verb: int | None


def _is_named(m: re.Match | None, before: str, names: frozenset[str]) -> bool:
    """Is a speaker matched by ``m`` one of the paper's cited ``names``?"""
    if m is None or _BLANK_LINE.search(m.group()):
        return False
    group = "names" if m.group("names") else "names2"
    said = [w.strip(".").lower() for w in m.group(group).split()]
    # "the King said": a title in a story, not the author King.
    if said[0] == "the" or re.search(r"\bthe\s+$", before[: m.start(group)], re.I):
        return False
    return not names.isdisjoint(said)


def _source_use(
    body: str, a: int, b: int, skippers: tuple[re.Pattern, ...], names: frozenset[str]
) -> bool:
    """Does the paper say this quotation is a source's: a citation right after
    it, or a cited source as its speaker?"""
    right = re.match(r"[ \t]*[,.;:]?[ \t]*", body[b : b + 64])
    if right and any(p.match(body, b + right.end()) for p in (*skippers, _PAGE_REF)):
        return True
    if not names:
        return False
    left = body[max(0, a - _LEFT) : a]
    if _is_named(_NAMED_BEFORE.search(left), left, names):
        return True
    if _new_sentence_after(body, a, b):
        return False
    return _is_named(_NAMED_AFTER.match(body, b), "", names)


def _new_sentence_after(body: str, a: int, b: int) -> bool:
    """'"Hope grows." The text says more.': a full stop before the closing mark
    and a capital after it, so what follows is no tag of this quotation."""
    full_stop = body[a + 1 : b - 1].rstrip().endswith(".")
    return full_stop and not body[b : b + 64].lstrip(" \t,")[:1].islower()


def _tag_after(body: str, a: int, b: int) -> int | None:
    """Offset of the reporting verb of a speech tag right after the quotation."""
    m = _TAG_AFTER.match(body, b)
    if m is None or _BLANK_LINE.search(m.group()) or _new_sentence_after(body, a, b):
        return None
    return m.start("verb")


def _verb_of(body: str, a: int, b: int, after: int | None) -> int | None:
    """The reporting verb of a removed quotation of three words or more (the
    source habit's own minimum), before it or else after it (``after``)."""
    if _words(body[a + 1 : b - 1]) < 3:
        return None
    left = max(0, a - 64)
    m = _REPORTING.search(body[left:a])
    if m and not _BLANK_LINE.search(m.group()):
        return left + m.start()
    return after


def _removal(body: str, a: int, b: int, skippers: tuple[re.Pattern, ...]) -> Removal:
    """How the quotation body[a:b] leaves the prose."""
    skippers = (*skippers, _PAGE_REF)
    line_start, prev = a, a
    while line_start and body[line_start - 1] in " \t":
        line_start -= 1
    while prev and body[prev - 1].isspace():
        prev -= 1
    lead = body[prev - 1] if prev else ""
    new_paragraph = not prev or _BLANK_LINE.search(body[prev:a]) is not None
    complete = lead in ("", *_TERMINAL, *_QUOTE_CHARS)  # nothing before is left hanging
    after = _skip_after(body, b, skippers)
    end = after + (body[after : after + 1] in tuple(_PUNCT))
    while end < len(body) and body[end] in " \t":
        end += 1

    # The quotation and its citation fill their own lines: the lines go, and
    # with them one line break when they sat inside a paragraph, so that no
    # blank line (a paragraph break) appears where they were.
    if (not line_start or body[line_start - 1] == "\n") and body[end : end + 1] in ("", "\n"):
        hanging = lead in tuple(_INTRO) or not (new_paragraph or complete)
        inside = not new_paragraph and end < len(body)
        return Removal(
            a, end + inside, "", prev - 1 if hanging else None, _verb_of(body, a, b, None)
        )

    tag = _tag_after(body, a, b)
    verb = _verb_of(body, a, b, tag)
    quoted_end = body[a + 1 : b - 1].rstrip()[-1:] in tuple(_TERMINAL)
    nxt = body[after : after + 1]
    new_sentence = nxt.isupper() or nxt in ("", "\n", *_QUOTE_CHARS)
    stopped = body[after : after + 1] in tuple(_TERMINAL)
    following = body[end : end + 1]
    if (
        (new_paragraph or complete)
        and tag is None
        and (
            (quoted_end and new_sentence)
            or (stopped and (following.isupper() or following in ("", "\n", *_QUOTE_CHARS)))
        )
    ):
        # A sentence of its own: nothing of the student's is left behind.
        return Removal(a, end if stopped else after, "", None, verb)
    keep = "." if quoted_end and new_sentence and tag is None else ""
    start = a
    # A comma or colon that only introduced the quotation goes when
    # punctuation follows the gap.
    if lead in tuple(_INTRO) and (keep or nxt in tuple(_PUNCT)) and "\n" not in body[prev:a]:
        start = prev - 1
    # The cut belongs to the sentence whose words it touches: the one it opened,
    # else the one before it.
    cut = a if new_paragraph or complete else min(start, prev)
    return Removal(start, b, keep or " ", cut, verb)


def removals(
    body: str,
    skippers: tuple[re.Pattern, ...] = (),
    *,
    names: frozenset[str] = frozenset(),
    strip: bool = False,
) -> list[Removal]:
    """The quotations FEATURE_SET=3 leaves out, in order: over 40 words (as
    ever), a source's words (``_source_use``), and with QUOTE_STRIP_ENABLED
    (``strip``) every one of ``MIN_QUOTE_WORDS`` words or more."""
    out = []
    for a, b in typed_quote_spans(body):
        n = _words(body[a:b])
        if not (
            n > 40 or (strip and n >= MIN_QUOTE_WORDS) or _source_use(body, a, b, skippers, names)
        ):
            continue
        out.append(_removal(body, a, b, skippers))
    return out


def quote_ops(
    body: str, skippers: tuple[re.Pattern, ...] = (), *, fs3: bool = False, strip: bool = True
) -> list[tuple[int, int, str]]:
    """Edits (start, end, replacement) that leave each quotation of at least
    ``MIN_QUOTE_WORDS`` words out of ``body``, in order and not overlapping
    (the shape of ``pdf_reflow.reflow_ops``). ``skippers``: the citation
    patterns the cleaner removes after this step, looked past when reading
    what follows a quotation. ``fs3``: the edits of ``removals`` instead."""
    if fs3:
        return [(r.start, r.end, r.replacement) for r in removals(body, skippers, strip=strip)]
    ops: list[tuple[int, int, str]] = []
    for a, b, over_paragraphs in _spans(body):
        if _words(body[a:b]) < MIN_QUOTE_WORDS:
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
