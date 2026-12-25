"""
habit_examples.py: a real passage for every compared habit that has no counted
sentence to quote (staff-only evidence, ADR-013).

``evidence.LOCATABLE`` covers the habits whose counted places are quoted one
by one. The other compared habits are shares, mixes and comparisons: no single
sentence IS the habit, but a passage can still show it. For each of them this
module picks a verbatim passage whose own reading sits close to the paper's
own value, marks the words the counter looked at, and says in one line what is
in it ("4 of these 46 words are adverbs"). The passage is an illustration of
the number, never the reason for it, and never an unusual passage picked to
make a point.

Rules:

* Repaired counting only (``feature_flags.text_v3()``). The marks come from the
  extractors' own helpers, so an example cannot show something the counter does
  not count. Under the older counting ``illustrate`` returns None.
* Fails closed: a paper whose measured text cannot be mapped back to the stored
  text gets no passage.
* A habit read across the whole paper is shown across it: a passage from the
  start, the middle and the end, or the paragraphs or sentences it compares.
* When a paper has none of a habit, ``none`` says so; nothing is quoted in its
  place.
* Read only. Nothing here reaches a score, an action or a stored vector.

A side of an illustration is::

    {"paper": "this paper",
     "passages": [{"lead": str | None, "start": int, "end": int,
                   "clipped_start": bool, "clipped_end": bool,
                   "parts": [{"t": text, "k": 1 | 2, "n": note}, ...]}],
     "reading": str, "none": str}

The ``t`` of a passage's parts, joined, is the stored text from ``start`` to
``end`` as ``evidence._shown`` shows it. ``k`` marks a counted part (2 is the
second kind in ``legend``); ``n`` is a short label after the part, and a part
with an ``n`` and no ``t`` is a label alone.
"""

from __future__ import annotations

import logging
import math
import re
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from . import evidence as _ev
from .features import feature_flags as _ff
from .features import (
    preprocess,
    prosodic,
    sources_v3,
    text_rules,
    tier1,
    tier2,
    tier3,
    tier4,
    tier5,
    tier7,
    tier9,
    tier16,
)
from .features.pipeline import paragraph_left_open_v3

Span = tuple[int, int]

#: Longest passage of whole sentences, in characters of the measured text.
MAX_PASSAGE = 420
#: The same when the start, the middle and the end are each shown.
MAX_PART = 240
#: A paper shorter than this is shown by one passage, not by its parts.
MIN_PART_SENTENCES = 4
#: Longest passage in the stored text (a quotation the counter left out is
#: still shown, so the stored passage can be longer than the measured one).
MAX_STORED = 560
#: The vocabulary habits are read on 100 words at a time, so that is what is shown.
MAX_HUNDRED = 1000
MIN_WORDS = 12


@dataclass(frozen=True)
class Mark:
    """A counted part, in the offsets of the string it was found in. An empty
    range (``a == b``) is a label alone, placed after character ``a``."""

    a: int
    b: int
    kind: int = 1
    note: str | None = None


@dataclass(frozen=True)
class Passage:
    a: int
    b: int
    marks: tuple[Mark, ...] = ()
    lead: str | None = None
    level: str = "clean"  # which mapped string the offsets are in
    limit: int = MAX_STORED
    clipped_start: bool = False  # starts inside a sentence on purpose
    clipped_end: bool = False


@dataclass
class Found:
    passages: list[Passage] = field(default_factory=list)
    reading: str = ""
    none: str = ""


class Paper:
    """One paper as the extractors read it, with every offset mapped back."""

    def __init__(self, text: str, view: _ev.EngineView, sentences: list[Span]):
        self.text = text
        self.view = view
        self.doc = view.doc
        self.clean = view.clean.text
        self.sentences = sentences

    @cached_property
    def words(self) -> list[Span]:
        """Where each of ``doc.words`` stands in ``doc.clean``."""
        return [
            m.span()
            for m in text_rules._TOKEN.finditer(self.clean)
            if text_rules.is_word(m.group(0))
        ]

    @cached_property
    def typed_words(self) -> list:
        """The parser's words, as the word-class habits count them."""
        return [t for t in self.doc.spacy_doc if tier5._is_word(t)]

    @cached_property
    def sentence_spans(self) -> list:
        return tier2._sentence_spans(self.doc)

    @cached_property
    def beats(self) -> list[tuple[int, list[tuple[Span, str, str | None]]]]:
        """(sentence, its words with their places), as ``prosodic.rhythm_sentences``
        reads them; [] when the two do not agree (fail closed)."""
        parsed = prosodic._parsed_sentences(self.doc)
        if parsed is None:  # pragma: no cover - fail closed
            return []
        out = []
        for i, _, tokens in parsed:
            words: list[tuple[Span, str, str | None]] = []
            for t in tokens:
                if t.is_punct or t.is_space or not re.search(r"[A-Za-z]", t.text):
                    continue
                end = t.idx + len(t)
                if words and prosodic._CLITIC.match(t.text) and not t.nbor(-1).whitespace_:
                    (a, _), w, pos = words[-1]
                    words[-1] = ((a, end), w + t.text, pos)
                    continue
                words.append(((t.idx, end), t.text, "ADV" if t.tag_ == "RP" else t.pos_))
            out.append((i, words))
        read = prosodic.rhythm_sentences(self.doc)
        same = len(read) == len(out) and all(
            [(w, pos) for _, w, pos in words] == r for (_, words), r in zip(out, read, strict=True)
        )
        return out if same else []

    @cached_property
    def closings(self) -> list[list[tuple[Span, str, str | None]]]:
        """The sentences whose endings are read (``prosodic.closing_words_v3``)."""
        left = prosodic.closing_words_v3(self.doc)
        out, j = [], 0
        for _, words in self.beats:
            if j < len(left) and [(w, pos) for _, w, pos in words] == left[j]:
                out.append(words)
                j += 1
        return out if j == len(left) else []

    @cached_property
    def citations(self) -> tier16.CitationsV3 | None:
        """The paper's citations, or None when their offsets cannot be mapped."""
        data = preprocess.preprocess(self.text)[1]
        if (
            self.view.body is None or getattr(data, "body", None) != self.view.body.text
        ):  # pragma: no cover - fail closed
            return None
        return tier16._v3(data)


@_ff.text_cache(maxsize=16)
def _paper(text: str) -> Paper | None:
    view = _ev.engine_view(text)
    sentences = _ev._sentence_spans(view) if view is not None else None
    if not sentences or view.doc.spacy_doc is None:
        return None
    return Paper(text, view, sentences)


# ── Small words ──────────────────────────────────────────────────────────────


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


def _and(items: Sequence[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _counts(counter: Iterable[tuple[str, int]]) -> str:
    return _and([f"{name} ({n})" for name, n in counter])


def _of_these(hits: int, words: int, are: str, is_: str | None = None) -> str:
    verb = is_ or are if hits == 1 else are
    return f"{hits or 'None'} of these {words} words {verb}."


# ── Choosing a passage ───────────────────────────────────────────────────────


def _awkward(p: Paper, marks: Iterable[Mark]) -> int:
    """1 when a mark covers half of a hyphened word ("well-known"): counted,
    but a poor thing to show when another passage reads as close."""
    return int(any(p.clean[m.a - 1 : m.a] == "-" or p.clean[m.b : m.b + 1] == "-" for m in marks))


def _between(starts: Sequence[int], a: int, b: int) -> int:
    return bisect_left(starts, b) - bisect_left(starts, a)


def _windows(
    p: Paper, most: int = 3, longest: int = MAX_PASSAGE, among: Sequence[Span] | None = None
) -> list[Span]:
    """Every run of one to ``most`` neighbouring sentences short enough to show,
    runs over set-aside text (a heading, a removed quotation) only when there
    are no others."""
    sentences = p.sentences if among is None else among
    plain, crossing = [], []
    for i, (a, _) in enumerate(sentences):
        for _, b in sentences[i : i + most]:
            if b - a > longest:
                break
            s0, s1 = p.view.clean.span(a, b)
            if s1 - s0 > MAX_STORED:
                break
            (crossing if _ev._crosses_set_aside(p.view, s0, s1) else plain).append((a, b))
    return plain or crossing


def _thirds(
    p: Paper, items: Sequence, at: Callable[[Any], int]
) -> list[tuple[str | None, Sequence]]:
    """``items`` (sentences, pairs of them) by the third of the paper they
    start in, a third with none left out; all together in a short paper."""
    n = len(p.sentences)
    if n < 3 * MIN_PART_SENTENCES:
        return [(None, items)] if items else []
    one, two = p.sentences[round(n / 3)][0], p.sentences[round(2 * n / 3)][0]
    parts = [
        ("From the start", [x for x in items if at(x) < one]),
        ("From the middle", [x for x in items if one <= at(x) < two]),
        ("From the end", [x for x in items if at(x) >= two]),
    ]
    return [(lead, part) for lead, part in parts if part]


def _typical(
    p: Paper, off_by: Callable[[int, int], float | None]
) -> list[tuple[str | None, int, int]]:
    """From each part of the paper, the passage whose own reading is closest to
    the whole paper's (the first of equals). ``off_by`` is None for a passage
    that does not show the habit; a part with none is left out."""
    out = []
    parts = _thirds(p, p.sentences, lambda s: s[0])
    for lead, among in parts:
        for most, longest in ((2, MAX_PART), (3, MAX_PASSAGE))[len(parts) == 1 :]:
            scored = [
                (round(d, 6), a, b)
                for a, b in _windows(p, most, longest, among)
                if (d := off_by(a, b)) is not None
            ]
            if scored:
                _, a, b = min(scored)
                out.append((lead, a, b))
                break
    return out


def _one_of_each(
    p: Paper, items: Sequence, at: Callable[[Any], int], off_by: Callable[[Any], float]
) -> list[tuple[str | None, Any]]:
    """The item closest to the paper's own value in each part of the paper."""
    out = []
    for lead, part in _thirds(p, items, at):
        k = min(range(len(part)), key=lambda j: (round(off_by(part[j]), 6), j))
        out.append((lead, part[k]))
    return out


def _spread(items: Sequence, size: int) -> list:
    """``size`` items evenly from the first to the last."""
    n = len(items)
    if n <= size:
        return list(items)
    return [items[round(i * (n - 1) / (size - 1))] for i in range(size)]


def _share(
    p: Paper,
    marks: Sequence[Mark],
    base: Sequence[int],
    are: str,
    none: str,
    is_: str | None = None,
    poor: Callable[[int, int], int] = lambda a, b: 0,
) -> Found:
    """A habit that is so many counted words out of all words: passages with
    about the paper's own share of them."""
    if not marks or not base:
        return Found(none=none)
    whole = len(marks) / len(base)
    starts = [m.a for m in marks]

    def off_by(a: int, b: int) -> float | None:
        hits, words = _between(starts, a, b), _between(base, a, b)
        if not hits or words < MIN_WORDS:
            return None
        return abs(hits / words - whole) + _awkward(p, _inside(marks, a, b)) + poor(a, b)

    at = _typical(p, off_by)
    if not at:  # every one sits in a very short or a very long sentence
        m = marks[0]
        at = [(None, a, b) for a, b in p.sentences if a <= m.a < b] or [(None, m.a, m.b)]
    passages = [_clip(p, Passage(a, b, _inside(marks, a, b), lead)) for lead, a, b in at]
    hits = sum(len(x.marks) for x in passages)
    return Found(passages, _of_these(hits, _shown_words(base, passages), are, is_))


def _shown_words(base: Sequence[int], passages: Sequence[Passage]) -> int:
    return sum(_between(base, x.a, x.b) for x in passages)


def _inside(marks: Iterable[Mark], a: int, b: int) -> tuple[Mark, ...]:
    return tuple(m for m in marks if a <= m.a and m.b <= b)


def _clip(p: Paper, x: Passage) -> Passage:
    """``x`` cut at spaces around its first mark when it is too long to show."""
    if x.b - x.a <= MAX_STORED:
        return x
    text = p.clean if x.level == "clean" else p.view.body.text
    m = x.marks[0] if x.marks else Mark(x.a, x.a + 1)
    a, b, c0, c1 = _ev._window(text, (x.a, x.b), m.a, m.b)
    return Passage(
        a, b, _inside(x.marks, a, b), x.lead, x.level, x.limit,
        x.clipped_start or c0, x.clipped_end or c1,
    )  # fmt: skip


# ── Counted words ────────────────────────────────────────────────────────────


def _token_marks(tokens: Iterable, kind: int = 1) -> list[Mark]:
    return [Mark(t.idx, t.idx + len(t), kind) for t in tokens]


def _word_class(keep: Callable[[Any], bool], are: str, none: str, is_: str | None = None):
    def find(p: Paper) -> Found:
        words = p.typed_words
        marks = _token_marks(t for t in words if keep(t))
        return _share(p, marks, [t.idx for t in words], are, none, is_)

    return find


def _stop_words(p: Paper) -> Found:
    marks = []
    for a, b in p.words:
        w = text_rules.straight(p.clean[a:b]).lower()
        if w in tier1.STOP_WORDS_V3 or tier1._contraction_head(w) in tier1.STOP_WORDS_V3:
            marks.append(Mark(a, b))
    return _share(
        p, marks, [a for a, _ in p.words],
        "are very common words", "This paper has no very common words.", "is a very common word",
    )  # fmt: skip


def _uncommon_words(p: Paper) -> Found:
    places = tier7.word_choice_places_v3(p.doc)
    if not tier7._common_words():  # pragma: no cover - fail closed
        return Found()
    marks = [Mark(at, at + len(w)) for w, at in places if not tier7._v3_common(w)]
    return _share(
        p, marks, [at for _, at in places],
        "are outside the 3,000 most common (names and numbers left out)",
        "Every word in this paper is among the 3,000 most common.",
        "is outside the 3,000 most common (names and numbers left out)",
    )  # fmt: skip


def _pointing_words(p: Paper) -> Found:
    marks = _token_marks(tier2.reference_tokens(p.doc))
    marks += [Mark(*m.span()) for m in tier2._FORMER_LATTER.finditer(p.clean)]
    return _share(
        p, sorted(marks, key=lambda m: m.a), [a for a, _ in p.words],
        "point back to someone or something", "This paper has no pointing words.",
        "points back to someone or something",
    )  # fmt: skip


def _theology(p: Paper) -> Found:
    marks = [Mark(a, b) for a, b in sorted(tier3.theology_spans(p.doc))]
    return _share(
        p, marks, [a for a, _ in p.words],
        "are theology words", "This paper uses none of the theology words on the list.",
        "is a theology word",
    )  # fmt: skip


def _ties(p: Paper) -> Found:
    marks = [Mark(a, b) for a, b in sorted(tier2.cohesion_ties_v3(p.doc))]
    found = _share(p, marks, [a for a, _ in p.words], "", "Nothing here ties back.")
    if found.passages:
        words = _shown_words([a for a, _ in p.words], found.passages)
        ties = sum(len(x.marks) for x in found.passages)
        found.reading = f"{_n(ties, 'word')} of these {words} tie the text together."
    return found


def _nouns_and_verbs(p: Paper) -> Found:
    marks = []
    for t in p.doc.spacy_doc:  # tier5.noun_verb_counts_v3, token by token
        low = t.text.lower()
        if low in tier5.ARCHAIC_AUXILIARIES and (low != "art" or tier5._beside_thou(t)):
            continue
        if low in tier5.ARCHAIC_VERBS or t.pos_ == "VERB":
            marks.append(Mark(t.idx, t.idx + len(t), 2))
        elif t.pos_ == "NOUN":
            marks.append(Mark(t.idx, t.idx + len(t), 1))
    nouns = [m.a for m in marks if m.kind == 1]
    verbs = [m.a for m in marks if m.kind == 2]
    if not nouns or not verbs:
        return Found(none="This paper has too few nouns or verbs to show.")
    whole = len(nouns) / len(verbs)

    def off_by(a: int, b: int) -> float | None:
        n, v = _between(nouns, a, b), _between(verbs, a, b)
        if not n or not v or n + v < 5:
            return None
        return abs(n / v - whole) + 9 * _awkward(p, _inside(marks, a, b))

    passages = [
        _clip(p, Passage(a, b, _inside(marks, a, b), lead)) for lead, a, b in _typical(p, off_by)
    ]
    shown = [m.kind for x in passages for m in x.marks]
    if not shown:
        return Found()
    return Found(
        passages, f"{_n(shown.count(1), 'noun')} and {_n(shown.count(2), 'verb')} in these words."
    )


LONG_WORD = 7


def _word_length(p: Paper) -> Found:
    text = tier1._ABBREVIATION_FRAGMENT.sub(lambda m: " " * len(m.group()), p.clean)
    sized = [
        (*m.span(), sum(c.isalpha() for c in m.group())) for m in tier1._LENGTH_WORD.finditer(text)
    ]
    if not sized:
        return Found(none="This paper has no words to measure.")
    whole = sum(n for *_, n in sized) / len(sized)

    def inside(a: int, b: int) -> list[int]:
        return [n for x, y, n in sized if a <= x and y <= b]

    def off_by(a: int, b: int) -> float | None:
        ns = inside(a, b)
        return abs(sum(ns) / len(ns) - whole) if len(ns) >= MIN_WORDS else None

    marks = [Mark(x, y) for x, y, n in sized if n >= LONG_WORD]
    passages = [
        _clip(p, Passage(a, b, _inside(marks, a, b), lead)) for lead, a, b in _typical(p, off_by)
    ]
    ns = [n for x in passages for n in inside(x.a, x.b)]
    if not ns:
        return Found()
    return Found(passages, f"These {len(ns)} words average {sum(ns) / len(ns):.1f} letters.")


# ── Vocabulary, read on 100 words at a time ──────────────────────────────────


def _hundred_words(p: Paper, once: bool) -> Found:
    words = [text_rules.straight(p.clean[a:b]).lower() for a, b in p.words]
    if words != p.doc.lower_words or not words:  # pragma: no cover - fail closed
        return Found()
    size = min(tier1.MATTR_WINDOW, len(words))

    def reading(i: int) -> int:
        c = Counter(words[i : i + size])
        return sum(v == 1 for v in c.values()) if once else len(c)

    whole = tier1._moving_average(words, tier1.MATTR_WINDOW, hapax=once) * size
    opens = {a for a, _ in p.sentences}
    runs = []
    for i in range(len(words) - size + 1):
        a, b = p.words[i][0], p.words[i + size - 1][1]
        s0, s1 = p.view.clean.span(a, b)
        if (i == 0 or a in opens) and s1 - s0 <= MAX_HUNDRED:
            runs.append((round(abs(reading(i) - whole), 6), i, a, b))
    if not runs:  # pragma: no cover - fail closed
        return Found()
    _, i, a, b = min(runs)
    c = Counter(words[i : i + size])
    seen: set[str] = set()
    marks = []
    for k in range(i, i + size):
        w = words[k]
        if (c[w] == 1) if once else (w in seen):
            marks.append(Mark(*p.words[k]))
        seen.add(w)
    x = Passage(a, b, tuple(marks), limit=MAX_HUNDRED, clipped_end=b not in _sentence_ends(p, a, b))
    n = reading(i)
    said = (
        f"{n} of these {size} words are used only once here."
        if once
        else f"{n} of these {size} words are different; the {size - n} marked ones are repeats."
    )
    return Found([x], said)


def _sentence_ends(p: Paper, a: int, b: int) -> set[int]:
    """The ends of sentences in ``a`` to ``b``, before their closing marks too."""
    out = set()
    for x, y in p.sentences:
        if a < y and x < b:
            out |= {y, x + len(p.clean[x:y].rstrip(" .!?\"'\u201d\u2019)"))}
    return out


def _new_words(p: Paper) -> Found:
    words = [text_rules.straight(p.clean[a:b]).lower() for a, b in p.words]
    if words != p.doc.lower_words or len(words) <= tier7.V3_MIN_WHOLE_WORDS:
        return Found(none="This paper is too short to show this (100 words or fewer).")
    first: dict[str, int] = {}
    for i, w in enumerate(words):
        first.setdefault(w, i)
    marks = [Mark(*p.words[i]) for i in sorted(first.values())]
    base = [a for a, _ in p.words]
    passages, said = [], []
    for lead, among in _thirds(p, p.sentences, lambda s: s[0]):
        windows = _windows(p, 2, MAX_PART, among) or list(among)
        fits = [w for w in windows if _between(base, *w) >= MIN_WORDS] or windows
        # the paper's very first sentence, then the middle of each later part
        a, b = fits[0] if lead == "From the start" else fits[len(fits) // 2]
        x = _clip(p, Passage(a, b, _inside(marks, a, b), lead))
        passages.append(x)
        said.append(f"{len(x.marks)} of {_between(base, x.a, x.b)}")
    return Found(passages, f"New words in each passage: {_and(said)}.")


# ── Repeated words ───────────────────────────────────────────────────────────


def _repeated_word(p: Paper) -> Found:
    n, content = tier7._repetition_words(p.doc)
    text = p.clean.replace(text_rules.GAP, " ").replace("_", " ")
    spots = [m.span() for m in text_rules._TOKEN.finditer(text) if text_rules.is_word(m.group(0))]
    if len(spots) != n:  # pragma: no cover - fail closed
        return Found()
    uses: dict[str, list[int]] = {}
    for i, key in content:
        uses.setdefault(key, []).append(i)
    most = max(uses.items(), key=lambda kv: (len(kv[1]), -kv[1][0]), default=(None, []))
    word, at = most
    if len(at) < 2:
        return Found(none="This paper repeats no key word.")
    gaps = [b - a - 1 for a, b in zip(at, at[1:], strict=False)]
    middle = sorted(gaps)[len(gaps) // 2]
    k = min(range(len(gaps)), key=lambda j: (abs(gaps[j] - middle), j))
    marks = [Mark(*spots[i]) for i in at]
    one, two = (
        next((s for s in p.sentences if s[0] <= spots[i][0] < s[1]), spots[i])
        for i in at[k : k + 2]
    )
    passages = [Passage(one[0], two[1])] if two[1] - one[0] <= MAX_PASSAGE else []
    if not passages:
        lead = f"{_n(gaps[k], 'word')} later"
        passages = [Passage(*one), Passage(*two, lead=lead)]
    passages = [_clip(p, Passage(x.a, x.b, _inside(marks, x.a, x.b), x.lead)) for x in passages]
    shown = [str(g) for g in gaps[:10]]
    typed = Counter(p.clean[slice(*spots[i])] for i in at)
    said = f"\u201c{typed.most_common(1)[0][0]}\u201d is used {len(at)} times. "
    said += "Words between the uses: "
    said += ", ".join(shown) + (" and so on." if len(gaps) > 10 else ".")
    if len(gaps) > 1:
        said += f" The closest two have {min(gaps)} between them, the furthest {max(gaps)}."
    return Found(passages, said)


def _main_nouns(p: Paper) -> Found:
    tokens = [t for t in p.doc.spacy_doc if t.pos_ == "NOUN" and t.is_alpha]
    counts = Counter(prosodic._lemma(t) for t in tokens)
    top = [(w, n) for w, n in counts.most_common(3) if n > 1]
    if not top:
        return Found(none="This paper never uses the same noun twice.")
    names = {w for w, _ in top}
    marks = _token_marks(t for t in tokens if prosodic._lemma(t) in names)
    found = _share(p, marks, [a for a, _ in p.words], "", "")
    found.reading = (
        f"Its most used nouns: {_counts(top)}, out of {_n(sum(counts.values()), 'noun')}."
    )
    return found


# ── Letters, marks and grammar patterns ──────────────────────────────────────


def _letter_runs(p: Paper) -> Found:
    lower = p.clean.lower()
    runs = tier4._char_trigrams(p.clean)
    top = Counter({g: n for g, n in runs.items() if g.isalpha()}).most_common(3)
    if len(lower) != len(p.clean) or not top:  # pragma: no cover - fail closed
        return Found()
    marks = []
    for m in re.finditer("|".join(re.escape(g) for g, _ in top), lower):
        marks.append(Mark(*m.span()))
    found = _share(p, marks, [a for a, _ in p.words], "", "")
    named = _counts([("\u201c" + g + "\u201d", n) for g, n in top])
    found.reading = (
        f"The runs inside words it uses most: {named}. It uses {len(runs):,} different runs in all."
    )
    return found


_MARK_NAMES = {
    "ellipsis": "three dots", "dash": "dash", "period": "full stop", "comma": "comma",
    "semicolon": "semicolon", "colon": "colon", "question": "question mark",
    "exclamation": "exclamation mark", "parenthesis": "round bracket",
    "bracket": "square bracket", "double_quote": "quotation mark",
    "single_quote": "single quotation mark", "slash": "slash", "hyphen": "hyphen",
}  # fmt: skip


def _punctuation(p: Paper) -> Found:
    counts = tier4.punctuation_marks_v3(p.doc.raw)
    if not counts:
        return Found(none="This paper has no punctuation marks.")
    places = [(m.span(), m.lastgroup) for m in tier4.prose_marks(p.clean)]
    whole = tier4._shannon_entropy(counts)

    def off_by(a: int, b: int) -> float | None:
        here = Counter(kind for (x, y), kind in places if a <= x and y <= b)
        return abs(tier4._shannon_entropy(here) - whole) if sum(here.values()) >= 2 else None

    marks = [Mark(*s) for s, _ in places]
    passages = [
        _clip(p, Passage(a, b, _inside(marks, a, b), lead)) for lead, a, b in _typical(p, off_by)
    ]
    return Found(
        passages,
        f"In the whole paper: {_counts((_MARK_NAMES[k], n) for k, n in counts.most_common())}.",
    )


_CLASS_NAMES = {
    "DET": "a word like a, the or every", "NOUN": "noun", "PROPN": "name", "VERB": "verb",
    "AUX": "helper verb", "ADJ": "adjective", "ADV": "adverb", "PRON": "pronoun",
    "ADP": "a word like of, in or to", "CCONJ": "and, but or or", "SCONJ": "word like because",
    "PART": "to or not", "NUM": "number", "INTJ": "exclamation",
}  # fmt: skip


def _grammar_pattern(size: int):
    def find(p: Paper) -> Found:
        grams: Counter = Counter()
        spots: dict[tuple, list[Mark]] = {}
        for sentence in p.doc.spacy_doc.sents:
            words = [t for t in sentence if tier5._is_word(t)]
            for i in range(len(words) - size + 1):
                run = words[i : i + size]
                gram = tuple(t.pos_ for t in run)
                grams[gram] += 1
                mark = Mark(run[0].idx, run[-1].idx + len(run[-1]))
                if not spots.get(gram) or spots[gram][-1].b <= mark.a:
                    spots.setdefault(gram, []).append(mark)
        if not grams:
            return Found(none="This paper is too short to show a grammar pattern.")
        gram, n = min(grams.items(), key=lambda kv: (-kv[1], kv[0]))
        found = _share(p, spots[gram], [a for a, _ in p.words], "", "")
        name = " + ".join(_CLASS_NAMES.get(tag, "other word") for tag in gram)
        found.reading = (
            f"The pattern it uses most: {name}, {_n(n, 'time')}. "
            f"It uses {len(grams):,} different patterns in {sum(grams.values()):,} places."
        )
        return found

    return find


# ── Clauses ──────────────────────────────────────────────────────────────────


def _clause_mark(t, note: str | None = None) -> Mark:
    """A clause from its first word to its verb ("because she left"), begun
    after any other clause that stands before the verb."""
    first = t
    for child in reversed(list(t.lefts)):
        if tier5._opens_clause(child):
            break
        words = [x for x in child.subtree if tier5._is_word(x)]
        first = min([first, *words], key=lambda x: x.i)
    b = t.idx + len(t)
    negative = re.match(r"n['\u2019]t\b", t.doc.text[b:], re.IGNORECASE)  # "isn't" stays whole
    return Mark(first.idx, b + (negative.end() if negative else 0), 1, note)


#: Words that plainly open a clause. A clause opened by one of these reads as a
#: clause to anyone; the others are counted, and shown only when there is no such one.
_CLAUSE_WORDS = frozenset(
    "that who whom whose which what when where why how because although though if unless "
    "until while since before after as whether whatever whenever wherever whoever".split()
)


def _plain_clause(p: Paper, m: Mark) -> bool:
    return p.clean[m.a : m.b].split()[0].lower() in _CLAUSE_WORDS


def _small_clauses(p: Paper) -> Found:
    sentences = tier5._sentences_v3(p.doc.spacy_doc)
    words = [t.idx for s in sentences for t in s if tier5._is_word(t)]
    marks = [_clause_mark(t) for s in sentences for t in s if tier5._is_dependent_clause(t)]

    def poor(a: int, b: int) -> int:
        return sum(not _plain_clause(p, m) for m in _inside(marks, a, b))

    found = _share(
        p, sorted(marks, key=lambda m: m.a), words, "", "This paper has no smaller clauses.",
        poor=poor,
    )  # fmt: skip
    if found.passages:
        n = sum(len(x.marks) for x in found.passages)
        shown = _shown_words(words, found.passages)
        found.reading = f"{_n(n, 'smaller clause')} in these {shown} words."
    return found


def _clause_levels(p: Paper) -> Found:
    parsed = p.doc.spacy_doc
    sentences = tier5._sentences_v3(parsed)
    depths = tier5.clause_depths_v3(parsed)
    if not depths:
        return Found(none="This paper is too short to show this.")
    whole = sum(depths) / len(depths)
    every = list(zip(sentences, depths, strict=True))
    fits = [(s, d) for s, d in every if s.end_char - s.start_char <= MAX_PASSAGE] or every

    def levels(sentence) -> list[Mark]:
        path: list = []
        for tok in sentence:
            up, t = [], tok
            while t.head.i != t.i:
                if tier5._opens_clause(t):
                    up.append(t)
                t = t.head
            if len(up) > len(path):
                path = up
        return [_clause_mark(t, f"level {k}") for k, t in enumerate(reversed(path), start=2)]

    def off_by(f) -> float:
        return abs(f[1] - whole) + sum(not _plain_clause(p, m) for m in levels(f[0])) / 10

    passages, shown = [], []
    for lead, (s, depth) in _one_of_each(p, fits, lambda f: f[0].start_char, off_by):
        b = len(p.clean[: s.end_char].rstrip())
        passages.append(_clip(p, Passage(s.start_char, b, tuple(levels(s)), lead)))
        shown.append(str(depth))
    deep = "level deep" if shown == ["1"] else "levels deep"
    return Found(passages, f"Going {_and(shown)} {deep}. A plain sentence is 1.")


# ── Sentences side by side ───────────────────────────────────────────────────


def _cv(lengths: Sequence[int]) -> float:
    mean = sum(lengths) / len(lengths)
    return math.sqrt(sum((n - mean) ** 2 for n in lengths) / len(lengths)) / mean


def _labelled(p: Paper, a: int, b: int, note: str, **kw) -> Passage:
    """One sentence with a label after it, its end cut off when it is long."""
    limit = 200
    end = b
    if b - a > limit:
        k = p.clean.rfind(" ", a, a + limit)
        end = k if k > a else a + limit
    return Passage(a, end, (Mark(end, end, 1, note),), clipped_end=end < b, **kw)


def _short_and_long(p: Paper) -> Found:
    base = [x for x, _ in p.words]
    sized = [
        (a, b, n)
        for (a, b), ok in zip(p.sentences, p.doc.whole, strict=True)
        if ok and (n := _between(base, a, b))
    ]
    if len(sized) < 3:
        return Found(none="This paper has too few sentences to show this.")
    order = sorted(range(len(sized)), key=lambda i: (sized[i][2], i))
    picks = [("Its shortest", order[0]), ("In between", order[len(order) // 2])]
    picks.append(("Its longest", order[-1]))
    lengths = [n for *_, n in sized]
    listed = ", ".join(str(n) for n in lengths[:15]) + (" and so on" if len(sized) > 15 else "")
    return Found(
        [_labelled(p, *sized[i][:2], _n(lengths[i], "word"), lead=lead) for lead, i in picks],
        f"Words in each sentence, in order: {listed}. From {min(lengths)} to {max(lengths)}.",
    )


def _paper_ending(p: Paper) -> Found:
    sized = [
        (a, b, prosodic.sentence_words_v3(p.clean[a:b]))
        for (a, b), ok in zip(p.sentences, p.doc.whole, strict=True)
        if ok
    ]
    q = prosodic.last_quarter_size(len(sized))
    if not q or len(sized) == q:
        return Found(none="This paper has too few sentences to show this.")

    def mean(part: Sequence[tuple[int, int, int]]) -> float:
        return sum(n for *_, n in part) / len(part)

    def nearest(part: Sequence[tuple[int, int, int]]) -> tuple[int, int, int]:
        return min(part, key=lambda s: (abs(s[2] - mean(part)), s[0]))

    early, late = sized[:-q], sized[-q:]
    shown = [("Before the last quarter", nearest(early)), ("In the last quarter", nearest(late))]
    if late[-1] != shown[1][1]:
        shown.append(("Its last sentence", late[-1]))
    return Found(
        [_labelled(p, a, b, _n(n, "word"), lead=lead) for lead, (a, b, n) in shown],
        f"Its last quarter averages {mean(late):.1f} words a sentence. "
        f"The rest averages {mean(early):.1f}.",
    )


def _paragraphs(p: Paper) -> list[tuple[int, int, int]]:
    """(start, end of its first sentence, sentences) of every paragraph the
    counter reads; [] when one cannot be placed (fail closed)."""
    paragraphs = [
        found
        for block in text_rules.blocks(p.doc.raw)
        for para in tier2._split_block(block)
        if (found := [s for s in text_rules.split_sentences(para) if re.search(r"[A-Za-z]", s)])
    ]
    if [len(x) for x in paragraphs] != tier2.paragraph_sentence_counts(
        p.doc
    ):  # pragma: no cover - fail closed
        return []
    out, cursor = [], 0
    for para in paragraphs:
        first = " ".join(para[0].split())
        at = p.clean.find(first, cursor)
        if at < 0:  # pragma: no cover - fail closed
            return []
        cursor = at + len(first)
        out.append((at, cursor, len(para)))
    return out


def _openings(p: Paper) -> Found:
    firsts = []
    for a, b in p.sentences:
        m = tier2._FIRST_WORD.search(p.clean, a, b)
        if m and text_rules.GAP not in p.clean[a : m.start()]:
            firsts.append((a, b, Mark(*m.span()), m.group(0).lower().replace("\u2019", "'")))
    if [w for *_, w in firsts] != tier2.first_words(p.doc):  # pragma: no cover - fail closed
        return Found()
    if len(firsts) < tier2.MIN_OPENER_SENTENCES:
        least = tier2.MIN_OPENER_SENTENCES
        return Found(none=f"This paper has too few sentences to show this (under {least}).")
    opens = [a for a, *_ in _paragraphs(p)]
    groups = [
        (f"Paragraph {k}", [f for f in firsts if a <= f[0] < b])
        for k, (a, b) in enumerate(zip(opens, [*opens[1:], len(p.clean)], strict=False), 1)
    ]
    groups = [(lead, group) for lead, group in groups if group]
    if len(groups) < 3:
        groups = _thirds(p, firsts, lambda f: f[0])
    passages = []
    for lead, group in _spread(groups, 3):  # the first, a middle and the last paragraph
        for a, b, mark, _ in group[: 3 if len(groups) > 1 else 8]:
            ends = [y for x, y in p.words if a <= x and y <= b][:7]
            end = max([mark.b, *ends[-1:]])
            passages.append(Passage(a, end, (mark,), lead, clipped_end=True))
            lead = None
    counts = Counter(w for *_, w in firsts)
    most = [(f"\u201c{'I' if w == 'i' else w}\u201d", n) for w, n in counts.most_common(3) if n > 1]
    said = f"In the whole paper: {len(counts)} different first words in {len(firsts)} sentences."
    return Found(passages, said + (f" Used most: {_counts(most)}." if most else ""))


_ENDING_NAMES = {
    "function": "a small word", "final": "strong beat last",
    "penult": "strong beat next to last", "earlier": "strong beat earlier",
}  # fmt: skip


def _tail(p: Paper, words: list[tuple[Span, str, str | None]], marks: Sequence[Mark]) -> Passage:
    """The end of a sentence: its last eight words, with the marks in them."""
    kept = words[-8:]
    a, b = kept[0][0][0], kept[-1][0][1]
    end = next((y for x, y in p.sentences if x <= a < y), b)
    return Passage(a, end, tuple(marks), clipped_start=len(words) > 8)


def _sentence_beats(p: Paper) -> Found:
    ends = []
    for words in p.closings:
        span, w, pos = words[-1]
        stress = prosodic.sentence_stress_v3([(w, pos)])
        if stress:
            ends.append((words, span, stress[-1]))
    if len(ends) < 2:
        return Found(none="This paper has too few sentences to show this.")
    return Found(
        [
            _tail(p, words, [Mark(*span, 1 if s else 2, "strong" if s else "weak")])
            for words, span, s in _spread(ends, 5)
        ],
        f"In the whole paper, {sum(s for *_, s in ends)} of {len(ends)} sentences end on a "
        "strong beat.",
    )


def _ending_kinds(p: Paper) -> Found:
    ends = [
        (words, kind)
        for words in p.closings
        if (kind := prosodic.sentence_ending_type_v3([(w, pos) for _, w, pos in words]))
    ]
    if len(ends) < 2:
        return Found(none="This paper has too few sentences to show this.")
    counts = Counter(k for _, k in ends).most_common()
    return Found(
        [
            _tail(p, words, [Mark(*words[-1][0], 1, _ENDING_NAMES[kind])])
            for words, kind in _spread(ends, 5)
        ],
        f"In the whole paper: {_counts((_ENDING_NAMES[k], n) for k, n in counts)}.",
    )


def _ending_weight(p: Paper) -> Found:
    size = prosodic._CLOSE_SYLLABLES
    ends = []
    for words in p.closings:
        stress = [prosodic.sentence_stress_v3([(w, pos)]) for _, w, pos in words]
        beats = [s for one in stress for s in one][-size:]
        if len(beats) < size:
            continue
        marks, left = [], size
        for (span, *_), one in zip(reversed(words), reversed(stress), strict=True):
            if left > 0 and one:
                marks.append(Mark(*span))
            left -= len(one)
        ends.append((words, marks, beats))
    if not ends:
        return Found(none="This paper has too few sentences to show this.")
    shown = _spread(ends, 3)
    passages = []
    for words, marks, beats in shown:
        x = _tail(p, words, marks)
        said = " ".join("STRONG" if s else "weak" for s in beats)
        passages.append(
            Passage(x.a, x.b, (*x.marks, Mark(x.b, x.b, 1, said)), clipped_start=x.clipped_start)
        )
    n = [str(sum(b)) for *_, b in shown]
    mean = sum(sum(b) for *_, b in ends) / len(ends)
    return Found(
        passages,
        f"Strong beats in these last four: {_and(n)}. The paper averages {mean:.1f}.",
    )


# ── Sound ────────────────────────────────────────────────────────────────────


Beats = list[tuple[Span, str, str | None]]


def _beat_passages(
    p: Paper, off_by: Callable[[Beats], float]
) -> list[tuple[str | None, Beats, Span]]:
    fits = [
        (words, p.sentences[i])
        for i, words in p.beats
        if len(words) >= 8 and p.sentences[i][1] - p.sentences[i][0] <= MAX_PASSAGE
    ]
    if not fits:
        return []
    return [
        (lead, *f) for lead, f in _one_of_each(p, fits, lambda f: f[1][0], lambda f: off_by(f[0]))
    ]


_NO_SOUND = "This paper has no sentence of a length that shows this."


def _long_vowels(p: Paper) -> Found:
    def counts(words: list) -> tuple[int, int]:
        both = [prosodic.long_vowels_v3(w, pos) for _, w, pos in words]
        return sum(k for k, _ in both), sum(n for _, n in both)

    whole = prosodic._vowel_sonority_ratio_v3(p.doc)
    shown = _beat_passages(p, lambda ws: abs((c := counts(ws))[0] / max(c[1], 1) - whole))
    if not shown:
        return Found(none=_NO_SOUND)
    passages, k, n = [], 0, 0
    for lead, words, at in shown:
        marks = [Mark(*span) for span, w, pos in words if prosodic.long_vowels_v3(w, pos)[0]]
        passages.append(Passage(*at, tuple(marks), lead))
        k, n = k + counts(words)[0], n + counts(words)[1]
    return Found(passages, f"{k} of the {n} vowel sounds in these passages are long.")


_STEPS = {
    (0, 1): "weak to strong", (1, 0): "strong to weak",
    (0, 0): "weak to weak", (1, 1): "strong to strong",
}  # fmt: skip


def _beat_mix(steps: bool):
    def find(p: Paper) -> Found:
        def stress(words: list) -> list[int]:
            return prosodic.sentence_stress_v3([(w, pos) for _, w, pos in words])

        every = [s for _, words in p.beats for s in stress(words)]
        if not every:  # pragma: no cover - fail closed
            return Found()
        whole = sum(every) / len(every)
        shown = _beat_passages(p, lambda ws: abs(sum(s := stress(ws)) / max(len(s), 1) - whole))
        if not shown:
            return Found(none=_NO_SOUND)
        passages, pairs, strong, beats = [], Counter(), 0, 0
        for lead, words, at in shown:
            marks = [
                Mark(*span)
                for span, w, pos in words
                if 1 in prosodic.sentence_stress_v3([(w, pos)])
            ]
            passages.append(Passage(*at, tuple(marks), lead))
            s = stress(words)
            strong, beats = strong + sum(s), beats + len(s)
            pairs.update(zip(s, s[1:], strict=False))
        said = (
            f"{_n(strong, 'strong beat')} and {beats - strong} weak ones here: "
            f"{round(100 * strong / max(beats, 1))}% strong."
        )
        if steps:
            said = "From one beat to the next here: "
            said += f"{_counts((_STEPS[x], n) for x, n in pairs.most_common())}."
        return Found(passages, said)

    return find


def _pauses(p: Paper) -> Found:
    found = []  # (sentence, [(pause mark, words before it)], words in each stretch)
    for (a, b), ok in zip(p.sentences, p.doc.whole, strict=True):
        sentence = p.clean[a:b]
        if not ok or text_rules.GAP in sentence:
            continue
        spans = [
            m.span() for m in tier4.prose_marks(sentence) if m.lastgroup in prosodic._PAUSE_KINDS
        ]
        marks, sizes, start = [], [], 0
        for x, y in [*spans, (len(sentence), len(sentence))]:
            n = prosodic.sentence_words_v3(sentence[start:x])
            start = y
            if n:
                sizes.append(n)
            if x == y and sentence[-1:] in ".?!":  # the stop that ends the sentence
                x -= 1
            marks.append(Mark(a + x, a + y, 1, str(n) if n else None))
        found.append((a, b, marks, sizes))
    if [n for *_, sizes in found for n in sizes] != prosodic.breath_groups_v3(
        p.doc
    ) or not found:  # pragma: no cover - fail closed
        return Found()
    every = [n for *_, sizes in found for n in sizes]
    whole = _cv(every)
    fits = [f for f in found if len(f[3]) >= 2 and f[1] - f[0] <= MAX_PASSAGE]
    if not fits:
        a, b, n = next((a, b, sizes[0]) for a, b, _, sizes in found if sizes)
        return Found(
            [_labelled(p, a, b, _n(n, "word"))],
            "No pause inside its sentences, so each sentence is one stretch.",
        )
    passages, sizes = [], []
    for lead, (a, b, marks, ns) in _one_of_each(
        p, fits, lambda f: f[0], lambda f: abs(_cv(f[3]) - whole)
    ):
        passages.append(Passage(a, b, tuple(m for m in marks if m.a < m.b or m.note), lead))
        sizes += ns
    return Found(
        passages,
        f"Words in each stretch here: {', '.join(str(n) for n in sizes)}. "
        f"In the whole paper they run from {min(every)} to {max(every)}.",
    )


# ── Sentence to sentence, paragraph to paragraph ─────────────────────────────


def _picks_up(p: Paper) -> Found:
    pairs = tier2.thematic_pairs(p.doc)
    if not pairs:
        return Found(none="This paper has no two sentences side by side in a paragraph.")

    def forms(t) -> set[str]:
        return tier2._word_forms(tier2._content_lemmas([t]) | tier2._joined_words([t]))

    def marks_of(a, b) -> list[Mark]:
        theme, rheme = tier2._theme_tokens(b), tier2._rheme_tokens(a)
        ended = {f for t in rheme for f in forms(t)}
        again = [t for t in theme if forms(t) & ended]
        if again:
            shared = {f for t in again for f in forms(t)}
            again = [t for t in rheme if forms(t) & shared] + again
        else:
            back = {*tier2._DEMONSTRATIVES, "such", "it"}
            again = [t for t in theme if t.lower_ in back][:1]
        return sorted(_token_marks(again), key=lambda m: m.a)

    hits = [(a, b) for a, b in pairs if tier2._picks_up(a, b)]
    if not hits:
        return Found(none="No sentence in this paper starts from what the one before ended with.")
    fits = [(a, b) for a, b in hits if b.end_char - a.start_char <= MAX_PASSAGE] or hits
    passages = []
    # a pair with the shared words in it before one that only points back
    for lead, (a, b) in _one_of_each(
        p, fits, lambda f: f[0].start_char, lambda f: -len(marks_of(*f))
    ):
        passages.append(_clip(p, Passage(a.start_char, b.end_char, tuple(marks_of(a, b)), lead)))
    said = f"This happens in {len(hits)} of {_n(len(pairs), 'pair')} of neighbouring sentences."
    return Found(passages, said)


def _shared_words(p: Paper) -> Found:
    spans = p.sentence_spans
    sets = [tier2._content_lemmas(s) if s is not None else set() for s in spans]
    pairs = []
    for i, (x, y) in enumerate(zip(sets, sets[1:], strict=False)):
        if x and y:
            pairs.append((len(x & y) / len(x | y), i))
    shared = [(v, i) for v, i in pairs if v]
    if not shared:
        return Found(none="No two neighbouring sentences in this paper share a key word.")
    whole = sum(v for v, _ in pairs) / len(pairs)
    fits = [
        (v, i) for v, i in shared if spans[i + 1].end_char - spans[i].start_char <= MAX_PASSAGE
    ] or shared
    passages, said = [], []
    for lead, (_, i) in _one_of_each(
        p, fits, lambda f: spans[f[1]].start_char, lambda f: abs(f[0] - whole)
    ):
        both = sets[i] & sets[i + 1]
        marks = _token_marks(
            t for s in spans[i : i + 2] for t in s if tier2._content_lemmas([t]) & both
        )
        at = spans[i].start_char, spans[i + 1].end_char
        passages.append(_clip(p, Passage(*at, tuple(marks), lead)))
        said.append(f"{len(both)} of {len(sets[i] | sets[i + 1])}")
    return Found(passages, f"Key words that are in both sentences of the pair: {_and(said)}.")


def _paragraph_words(p: Paper) -> Found:
    blocks = [
        b
        for b in tier7._v3_prose_blocks(p.doc.raw)
        if sum(
            text_rules.is_word(t)
            for t in text_rules.tokenize(b.replace(text_rules.GAP, " ").replace("_", " "))
        )
        >= tier7.V3_MIN_PARAGRAPH_WORDS
    ]
    bags = tier7._transition_bags(p.doc)
    if len(blocks) != len(bags):  # pragma: no cover - fail closed
        return Found()
    if len(blocks) < 2:
        return Found(none="This habit needs a blank line between paragraphs, and found none here.")

    def alike(a: Counter, b: Counter) -> float:
        dot = sum(a[k] * b[k] for k in a.keys() & b.keys())
        size = math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values()))
        return dot / size if size else 0.0

    pairs = [(alike(a, b), i) for i, (a, b) in enumerate(zip(bags, bags[1:], strict=False))]
    shared = [(v, i) for v, i in pairs if v]
    if not shared:
        return Found(none="No two neighbouring paragraphs in this paper share a key word.")
    whole = tier7._transition_v3(p.doc)
    _, i = min(shared, key=lambda s: (round(abs(s[0] - whole), 6), s[1]))
    both = bags[i].keys() & bags[i + 1].keys()
    lemmas = tier7._v3_lemma_map(p.doc)
    passages = []
    cursor = 0
    for number, block in ((i + 1, blocks[i]), (i + 2, blocks[i + 1])):
        text = " ".join(block.split())
        at = p.clean.find(text, cursor)
        if at < 0:  # pragma: no cover - fail closed
            return Found()
        cursor = at + len(text)
        marks = [
            Mark(a, b)
            for a, b in p.words
            if at <= a < cursor
            and tier7._v3_key_word(text_rules.straight(p.clean[a:b]).lower(), lemmas, 3) in both
        ]
        inside = [s for s in p.sentences if at <= s[0] < cursor]
        if not marks or not inside:  # pragma: no cover - fail closed
            return Found()
        s = max(inside, key=lambda s: (len(_inside(marks, *s)), -s[0]))
        passages.append(
            _clip(p, Passage(*s, marks=_inside(marks, *s), lead=f"From paragraph {number}"))
        )
    words = sorted(both, key=lambda w: (-(bags[i][w] + bags[i + 1][w]), w))
    listed = ", ".join(words[:6]) + (" and others" if len(words) > 6 else "")
    are = "key word is" if len(words) == 1 else "key words are"
    return Found(passages, f"{len(words)} {are} in both paragraphs: {listed}.")


def _paragraph_size(p: Paper) -> Found:
    paragraphs = _paragraphs(p)
    if not paragraphs:  # pragma: no cover - fail closed
        return Found()
    counts = [n for *_, n in paragraphs]
    passages = []
    for k, (a, b, n) in _spread(list(enumerate(paragraphs, 1)), 6):
        words = [y for x, y in p.words if a <= x and y <= b][:12]
        end = words[-1] if words else b
        mark = Mark(end, end, 1, _n(n, "sentence"))
        passages.append(Passage(a, end, (mark,), f"Paragraph {k}", clipped_end=True))
    whole = sum(counts) / len(counts)
    said = f"{_n(len(counts), 'paragraph')}, {whole:.1f} sentences each on average."
    return Found(passages, said)


def _open_ends(p: Paper) -> Found:
    last, cursor = [], 0
    paragraphs = [x for x in p.doc.paragraphs if len(x) >= 2]
    for para in paragraphs:
        s = " ".join(para[-1].split())
        at = p.clean.find(s, cursor)
        if at < 0:  # pragma: no cover - fail closed
            return Found()
        cursor = at + len(s)
        last.append((at, cursor, paragraph_left_open_v3(para[-1])))
    if not last:
        return Found(none="This paper has no paragraph of two or more sentences.")
    left = [(a, b) for a, b, is_open in last if is_open]
    closed = [(a, b) for a, b, is_open in last if not is_open]
    passages = [_clip(p, Passage(a, b, lead="Ends open")) for a, b in _spread(left, 2)]
    passages += [_clip(p, Passage(a, b, lead="Ends closed")) for a, b in closed[:1]]
    said = (
        f"{len(left) or 'None'} of its {len(last)} paragraphs {'end' if left[1:] else 'ends'} open."
    )
    if len(last) == 1:
        said = f"Read as one paragraph, it ends {'open' if left else 'closed'}."
    return Found(passages, said)


_STEP_NAMES = {
    "Q": "question", "K": "contrast", "R": "conclusion", "E": "evidence", "C": "claim",
}  # fmt: skip


def _argument_steps(p: Paper) -> Found:
    story = sources_v3.reads_as_a_story(p.doc)
    steps = [
        (s.start_char, s.end_char, tier9.tag_move_v3(s, story))
        for s in p.sentence_spans
        if s is not None and len(s)
    ]
    counts = Counter(k for *_, k in steps if k != "N")
    if not counts:
        return Found(none="No sentence in this paper signals a step in an argument.")
    passages = []
    for kind in counts:  # in the order the paper first uses them
        a, b, _ = next(s for s in steps if s[2] == kind)
        passages.append(_labelled(p, a, b, _STEP_NAMES[kind]))
    n = sum(counts.values())
    listed = _counts((_STEP_NAMES[k], c) for k, c in counts.most_common())
    verb = "signals" if n == 1 else "signal"
    return Found(
        passages,
        f"{n} of its {len(steps)} sentences {verb} a step, going by the words used: {listed}.",
    )


# ── Sources ──────────────────────────────────────────────────────────────────

_NO_CITATIONS = "Original found no citation in this paper."


def _brackets(p: Paper, k: int, author: str | None = None) -> list[Mark]:
    """The citation brackets and note numbers of body sentence ``k`` (from 1)."""
    body = p.view.body.text
    a, b = p.citations.sentences[k - 1]
    out = []
    for m in tier16._PAREN.finditer(body, a, b):
        inner = m.group(0)
        if tier16._paren_parts(inner, set()) or (author and author in inner.lower()):
            out.append(Mark(*m.span(), 2))
    for x, y, _ in tier16._note_markers(body):
        if a <= x <= b + 3:
            out.append(Mark(x, y, 2))
    return sorted(out, key=lambda m: m.a)


def _cited(p: Paper, k: int, marks: Iterable[Mark], lead: str | None = None) -> Passage:
    a, b = p.citations.sentences[k - 1]
    marks = sorted(marks, key=lambda m: m.a)
    b = max([b, *(m.b for m in marks)])
    return _clip(p, Passage(a, b, tuple(marks), lead, "body"))


def _verb_mark(p: Paper, k: int, verb: str, note: str | None = None) -> Mark | None:
    a, b = p.citations.sentences[k - 1]
    for m in tier16._REPORTING_FORMS.finditer(p.view.body.text, a, b):
        if tier16._VERB_FORMS.get(m.group(0).lower()) == verb:
            return Mark(*m.span(), 1, note)
    return None


def _name_mark(p: Paper, k: int, author: str | None) -> Mark | None:
    if not author:
        return None
    a, b = p.citations.sentences[k - 1]
    brackets = _brackets(p, k)
    for m in re.finditer(rf"\b{re.escape(author)}\b", p.view.body.text[a:b], re.IGNORECASE):
        x, y = a + m.start(), a + m.end()
        if not any(q.a <= x < q.b for q in brackets):
            return Mark(x, y, 1)
    return None


def _verb_uses(p: Paper) -> list[tuple[int, str, float]]:
    """(sentence, verb, strength) of every citing verb the counter read."""
    read = p.citations
    uses = [(c.sentence, c.verb, c.strength) for c in read.citations if c.verb]
    uses += [
        (k, verb, tier16._level(verb, denied))
        for k, (verb, denied) in zip(read.other_verb_at, read.other_verbs, strict=True)
    ]
    return sorted(uses)


def _strength_name(level: float) -> str:
    return "a fact" if level > 0.66 else "a guess" if level < 0.34 else "a view"


def _citing_verbs(strength: bool):
    def find(p: Paper) -> Found:
        uses = _verb_uses(p)
        if not uses:
            return Found(
                none="Original found no source brought in with a verb such as argues or shows."
            )
        passages, seen = [], set()
        for k, verb, level in uses:
            note = _strength_name(level) if strength else None
            mark = _verb_mark(p, k, verb, note)
            if mark is None or (note or verb) in seen or len(passages) == 2:
                continue
            seen.add(note or verb)
            passages.append(_cited(p, k, [mark]))
        names = [_strength_name(level) if strength else verb for _, verb, level in uses]
        lead = "How its citing verbs sound" if strength else "Citing verbs in the whole paper"
        return Found(passages, f"{lead}: {_counts(Counter(names).most_common(8))}.")

    return find


_FORMAT_NAMES = {
    tier16.AUTHOR_DATE: "author and year", tier16.AUTHOR_PAGE: "author and page",
    tier16.NOTE: "note number", tier16.SCRIPTURE: "Bible, play or poem reference",
}  # fmt: skip


def _citation_formats(p: Paper) -> Found:
    formats = p.citations.formats
    if not formats:
        return Found(none="This paper has no citations in brackets or notes.")
    passages, seen = [], set()
    for c in p.citations.citations:
        marks = _brackets(p, c.sentence, c.author) if c.format else []
        if marks and c.format not in seen and len(passages) < 2:
            seen.add(c.format)
            passages.append(
                _cited(p, c.sentence, [Mark(m.a, m.b) for m in marks], _FORMAT_NAMES[c.format])
            )
    named = _counts((_FORMAT_NAMES[f], n) for f, n in formats.most_common())
    return Found(passages, f"Formats in the whole paper: {named}.")


def _same_source(p: Paper) -> Found:
    named = [c for c in p.citations.citations if c.author]
    if not named:
        return Found(none="No formal citation in this paper names an author.")
    author, n = Counter(c.author for c in named).most_common(1)[0]
    passages, seen = [], set()
    for c in named:
        if c.author == author and c.sentence not in seen and len(passages) < 2:
            mark = _name_mark(p, c.sentence, author)
            marks = [mark] if mark else [
                Mark(m.a, m.b) for m in _brackets(p, c.sentence, author)
            ]  # fmt: skip
            if marks:
                seen.add(c.sentence)
                passages.append(_cited(p, c.sentence, marks))
    return Found(
        passages,
        f"It cites {_n(len({c.author for c in named}), 'author')} in all. The one it uses most is "
        f"cited {_n(n, 'time')}.",
    )


def _set_off_quotes(p: Paper) -> Found:
    body = p.view.body.text
    spans = sorted(tier16._block_quote_spans(body))
    if not p.citations.block_quote_words or not spans:
        return Found(none="This paper has no quotation set apart from its text.")
    a, b = spans[0]
    a += len(body[a:b]) - len(body[a:b].lstrip())
    b = a + len(body[a:b].rstrip())
    return Found(
        [_clip(p, Passage(a, b, level="body"))],
        f"{_n(p.citations.block_quote_words, 'word')} in "
        f"{_n(len(spans), 'set-off quotation')} in the whole paper.",
    )


def _ibid(p: Paper) -> Found:
    read = p.citations
    if not read.notes:
        return Found(none="This paper has no notes.")
    if not read.ibid_notes:
        return Found(none=f"None of its {_n(read.notes, 'note')} says ibid. or op. cit.")
    passages = []
    for m in tier16._IBID_PART.finditer(p.text):
        a = p.text.rfind("\n", 0, m.start()) + 1
        b = p.text.find("\n", m.end())
        b = len(p.text) if b < 0 else b
        a, b, c0, c1 = _ev._window(p.text, (a, b), *m.span())
        end = m.end() + (p.text[m.end() : m.end() + 1] == ".")
        passages.append(
            Passage(a, max(b, end), (Mark(m.start(), end),), None, "stored", MAX_STORED, c0, c1)
        )
    return Found(passages[:2], f"{read.ibid_notes} of its {_n(read.notes, 'note')} say this.")


def _named_in_sentence(p: Paper) -> Found:
    cites = p.citations.citations
    if not cites:
        return Found(none=_NO_CITATIONS)
    passages = []
    for named, lead in ((True, "Named in the sentence"), (False, "Only in the bracket or note")):
        for c in cites:
            if c.named != named:
                continue
            mark = _name_mark(p, c.sentence, c.author) if named else None
            if named and mark is None and c.verb:
                mark = _verb_mark(p, c.sentence, c.verb)
            marks = [mark] if mark else [] if named else _brackets(p, c.sentence, c.author)
            if marks:
                passages.append(_cited(p, c.sentence, marks, lead))
                break
    n = sum(c.named for c in cites)
    said = f"{n} of its {len(cites)} citations {'names' if n == 1 else 'name'} the source this way."
    if len(cites) == 1:
        said = f"Its only citation {'names' if n else 'does not name'} the source this way."
    return Found(passages, said)


def _own_words(p: Paper) -> Found:
    credited = p.citations.credited
    if not credited:
        return Found(none="Original found no sentence in this paper that credits a source.")

    def credit(k: int) -> list[Mark]:
        authors = [c.author for c in p.citations.citations if c.sentence == k]
        return [m for x in authors if (m := _name_mark(p, k, x))] + _brackets(p, k)

    passages = []
    for own, lead in (
        (True, "Credited, in the writer's own words"),
        (False, "Credited and quoted"),
    ):
        these = [(k, credit(k)) for k, x in credited if x == own]
        if these:
            k, marks = next((x for x in these if x[1]), these[0])
            passages.append(_cited(p, k, marks, lead))
    n = sum(own for _, own in credited)
    said = f"{n} of its {len(credited)} sentences that credit a source "
    said += f"{'does' if n == 1 else 'do'} so without quoting it at length."
    if len(credited) == 1:
        said = f"Its only sentence that credits a source {'does not quote' if n else 'quotes'} it."
    return Found(passages, said)


_verbs_used, _verbs_strength = _citing_verbs(False), _citing_verbs(True)
#: The examples that read the paper's citations.
_SOURCED = (
    _verbs_used, _verbs_strength, _citation_formats, _same_source, _set_off_quotes, _ibid,
    _named_in_sentence, _own_words,
)  # fmt: skip


# ── The table ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Example:
    what: str  # what to look for in the passage, in plain words
    find: Callable[[Paper], Found]
    legend: tuple[str, ...] = ()

    @property
    def sourced(self) -> bool:
        return self.find in _SOURCED


EXAMPLES: dict[str, Example] = {
    "type_token_ratio": Example(
        "100 words in a row. Marked: words already used earlier in the passage.",
        lambda p: _hundred_words(p, once=False),
    ),
    "hapax_legomena_rate": Example(
        "100 words in a row. Marked: words that appear only once in the passage.",
        lambda p: _hundred_words(p, once=True),
    ),
    "function_word_ratio": Example(
        "Marked: small words that hold a sentence together, such as the, of, and, is.",
        _word_class(
            lambda t: t.pos_ in tier1.FUNCTION_POS,
            "are small everyday words", "This paper has none.", "is a small everyday word",
        ),
    ),
    "stop_word_ratio": Example(
        "Marked: very common small words, such as a, is, at, not, every.", _stop_words
    ),
    "avg_word_length": Example(f"Marked: words of {LONG_WORD} letters or more.", _word_length),
    "thematic_progression_score": Example(
        "Two sentences in a row. Marked: what the second one picks up from the "
        "first.", _picks_up
    ),
    "pronoun_reference_density": Example(
        "Marked: words that point back, such as he, it, their, this, those.", _pointing_words
    ),
    "lexical_chain_density": Example(
        "Two sentences in a row. Marked: key words they share.", _shared_words
    ),
    "avg_paragraph_length": Example(
        "How its paragraphs start, each with its number of sentences.", _paragraph_size
    ),
    "sentence_opener_variety": Example(
        "How sentences begin in the first, a middle and the last paragraph. Marked: the "
        "first word.", _openings
    ),
    "cohesion_device_ratio": Example(
        "Marked: words that point back, link ideas or repeat a key word from just before.", _ties
    ),
    "theological_register_score": Example(
        "Marked: words from a list of Christian theology words.", _theology
    ),
    "char_trigram_entropy": Example(
        "Marked: the three-letter runs this paper uses most.", _letter_runs
    ),
    "punctuation_diversity": Example(
        "Marked: each punctuation mark. Marks inside a word, as in well-known, are left "
        "out.", _punctuation
    ),
    "pos_bigram_entropy": Example(
        "Marked: the two-word grammar pattern this paper uses most.", _grammar_pattern(2)
    ),
    "pos_trigram_entropy": Example(
        "Marked: the three-word grammar pattern this paper uses most.", _grammar_pattern(3)
    ),
    "noun_verb_ratio": Example(
        "Marked: nouns (names of things) and verbs (actions).", _nouns_and_verbs,
        ("noun", "verb"),
    ),
    "adjective_rate": Example(
        "Marked: adjectives, words that describe a thing.",
        _word_class(
            tier5._is_descriptive, "are adjectives", "This paper has no adjectives.",
            "is an adjective",
        ),
    ),
    "adverb_rate": Example(
        "Marked: adverbs, words that say how, when, where or how much.",
        _word_class(
            tier5._is_plain_adverb, "are adverbs", "This paper has no adverbs.", "is an adverb"
        ),
    ),
    "subordination_ratio": Example(
        "Marked: the start of each smaller clause, up to its verb.", _small_clauses
    ),
    "clause_depth_mean": Example(
        "Marked: the deepest chain of clauses, one inside another, each with its "
        "level.", _clause_levels
    ),
    "citation_style_consistency": Example(
        "Marked: the citation, under the name of its format.", _citation_formats
    ),
    "burstiness": Example(
        "Its shortest, a middle and its longest sentence, each with its number of "
        "words.", _short_and_long
    ),
    "perplexity_proxy": Example(
        "Marked: words outside the 3,000 most common in English. Forms such as woke or speaks "
        "count as their own words.", _uncommon_words
    ),
    "repetition_gap_entropy": Example(
        "Marked: the key word this paper repeats most, where one use follows "
        "another.", _repeated_word
    ),
    "transition_predictability": Example(
        "A sentence from each of two neighbouring paragraphs. Marked: key words that are in "
        "both paragraphs.",
        _paragraph_words,
    ),
    "vocabulary_introduction_rate": Example(
        "Marked: words the paper had not used before this point.", _new_words
    ),
    "stress_entropy_unigram": Example(
        "Marked: words with a strong beat in them.", _beat_mix(False)
    ),
    "stress_entropy_bigram": Example("Marked: words with a strong beat in them.", _beat_mix(True)),
    "clausulae_consistency": Example(
        "How sentences end from the start of the paper to its end. The last beat is strong "
        "or weak.", _sentence_beats,
        ("strong beat", "weak beat"),
    ),
    "structural_centrist_penalty": Example(
        "One sentence for each kind of step the paper signals, by words such as but, so or "
        "because.", _argument_steps
    ),
    "catastrophe_index": Example(
        "How its paragraphs end.", _open_ends
    ),
    "clausula_type_consistency": Example(
        "How sentences end from the start of the paper to its end. Marked: the last word and "
        "its kind.", _ending_kinds
    ),
    "breath_group_regularity": Example(
        "Marked: each pause, with the number of words since the last one.", _pauses
    ),
    "vowel_sonority_ratio": Example(
        "Marked: words with a long vowel sound, as in see, day, home, out or happy.", _long_vowels
    ),
    "arc_resolution_score": Example(
        "A typical sentence before the last quarter, one in it and the last one, each with its "
        "number of words.", _paper_ending
    ),
    "clausula_shape_preference": Example(
        "How sentences end. Marked: the words that hold the last four beats "
        "(syllables).", _ending_weight
    ),
    "semantic_field_concentration": Example(
        "Marked: the nouns this paper uses most.", _main_nouns
    ),
    "signal_verb_entropy": Example(
        "Marked: the verb that brings in the source.", _verbs_used
    ),
    "signal_verb_assertiveness": Example(
        "Marked: the verb that brings in the source, and whether it makes the words sound like a "
        "fact, a view or a guess.",
        _verbs_strength,
    ),
    "source_loyalty_index": Example(
        "Marked: the author this paper cites most, in up to two places.", _same_source
    ),
    "block_quote_rate": Example(
        "A long quotation set apart from the writer's own text.", _set_off_quotes
    ),
    "ibid_usage_rate": Example("Marked: ibid. or op. cit. in a note.", _ibid),
    "citation_position_pref": Example(
        "Marked: where the reader learns who the source is.", _named_in_sentence,
        ("named in the sentence", "bracket or note"),
    ),
    "paraphrase_density": Example(
        "Marked: the source being credited.", _own_words, ("source's name", "bracket or note")
    ),
}  # fmt: skip


# ── What the pages get ───────────────────────────────────────────────────────


def _stored(p: Paper, x: Passage) -> dict[str, Any]:
    """``x`` with its offsets in the stored text, cut into parts at its marks."""
    if x.level == "stored":

        def span(a: int, b: int) -> Span:
            return a, b
    else:
        span = (p.view.clean if x.level == "clean" else p.view.body).span
    start, end = span(x.a, x.b)
    parts: list[dict[str, Any]] = []
    at = start

    def plain(to: int) -> None:
        nonlocal at
        if to > at:
            parts.append({"t": _ev._shown(p.text, at, to)})
            at = to

    for m in sorted(x.marks, key=lambda m: (m.a, m.b)):
        if m.a == m.b:
            plain(min(max(span(m.a - 1, m.a)[1], at), end))
            parts.append({"n": m.note})
            continue
        a, b = span(m.a, m.b)
        a, b = max(a, at), min(b, end)
        if a >= b:  # pragma: no cover - marks of one habit do not overlap today
            continue  # inside a part already marked
        if a == at and parts and parts[-1].get("k") == m.kind and "n" not in parts[-1]:
            parts[-1]["t"] += _ev._shown(p.text, a, b)  # "can" and "not" of "cannot"
        else:
            plain(a)
            parts.append({"t": _ev._shown(p.text, a, b), "k": m.kind})
        if m.note:
            parts[-1]["n"] = m.note
        at = b
    plain(end)
    out: dict[str, Any] = {
        "start": start,
        "end": end,
        "clipped_start": x.clipped_start,
        "clipped_end": x.clipped_end,
        "parts": parts,
    }
    if x.lead:
        out["lead"] = x.lead
    return out


def example_side(code: str, text: str, label: str) -> dict[str, Any] | None:
    """One paper's example of ``code``, or None when there is none to give."""
    spec = EXAMPLES.get(code)
    if spec is None or not _ff.text_v3():
        return None
    try:
        p = _paper(text)
        if p is None:
            return None
        if spec.sourced and p.citations is None:
            return None  # fail closed: its sources could not be placed in the text
        found = spec.find(p)
        out: dict[str, Any] = {"paper": label, "passages": [_stored(p, x) for x in found.passages]}
    except Exception:  # an example is never worth the page it sits on
        logging.getLogger(__name__).exception("no example for %s", code)
        return None
    if found.reading:
        out["reading"] = found.reading
    if found.none:
        out["none"] = found.none
    return out if out["passages"] or found.none else None


def _closest_paper(values: Sequence[float | None]) -> int | None:
    """The past paper closest to the past papers' own average, the newest of
    equals: the one that shows the student's usual, not their extreme."""
    known = [(v, i) for i, v in enumerate(values) if v is not None]
    if not known:
        return None
    mean = sum(v for v, _ in known) / len(known)
    return min(known, key=lambda x: (round(abs(x[0] - mean), 6), -x[1]))[1]


TOO_FEW = "Too few to measure this habit."


def illustrate(
    code: str,
    submission: str,
    baselines: Sequence[tuple[str, str]],
    past_values: Sequence[float | None],
    too_few: bool = False,
) -> dict[str, Any] | None:
    """The example of ``code`` for a staff evidence page: this paper beside the
    most typical of its past papers. None when the habit has counted sentences
    of its own (``evidence.LOCATABLE``) or neither paper gives an example.
    ``too_few``: this paper has too few cases for the habit to be measured,
    which its example then says."""
    this = example_side(code, submission, "this paper")
    k = _closest_paper(past_values)
    past = example_side(code, baselines[k][1], baselines[k][0]) if k is not None else None
    if this is None and past is None:
        return None
    if too_few and this is not None and this["passages"]:
        this["reading"] = " ".join(filter(None, (this.get("reading"), TOO_FEW)))
    spec = EXAMPLES[code]
    out: dict[str, Any] = {"what": spec.what, "this_paper": this, "past_paper": past}
    if spec.legend:
        out["legend"] = list(spec.legend)
    return out
