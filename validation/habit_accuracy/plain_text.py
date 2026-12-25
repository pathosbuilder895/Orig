"""Text handling for the reference measurements of structure, words and sources.

Written from the settled definitions alone, without reading the engine
(``original/``). Shared by ``reference_structure``, ``reference_words`` and
``reference_sources``.

* Curly quotes become straight ones, dashes between words become " -- ",
  emphasis marks (``_word_``, ``*word*``) and control characters go.
* The body ends at a line that is only "Works Cited", "Notes", ... once 40% of
  the words have gone by (or earlier when a numbered note follows directly).
* Paragraphs are separated by blank lines. In a file with no blank line, hard
  wrapped lines are joined, and a paragraph ends where a line closes a
  sentence and stops well short of the margin, or the next line is indented;
  lines that are not hard wrapped are one paragraph each.
* A heading (a short block without closing punctuation, a line in capitals,
  "Chapter IV ...", a ``#`` line), a note at the foot of a page and a
  quotation set off from the text (indented past the body, or ``>`` lines)
  are not prose. A list item is prose; its marker is not.
* A sentence does not end after a title, an initial, a common short form, or
  a chapter number in front of a verse ("John xx. 22"), nor before a bracketed
  citation or a speech tag ("Why?" John asked).
* A word is a run of letters or digits; an inner apostrophe or hyphen keeps
  it one word ("well-known"), as a word processor counts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property, lru_cache

_NLP = None


def nlp():
    global _NLP
    if _NLP is None:
        import spacy

        _NLP = spacy.load("en_core_web_sm")
    return _NLP


@lru_cache(maxsize=20000)
def parse(sentence: str):
    return nlp()(sentence)


WORD = re.compile(r"[^\W_]+(?:['\-][^\W_]+)*")
_SUP = "\u00b9\u00b2\u00b3\u2070-\u2079"

# Everyday grammar words that a tagger calls verb, adjective or adverb.
_GRAMMAR = frozenset(
    """
    be have do not very too so then there here when where why how just also only
    even however therefore thus hence yet still again ever never always such own
    same other another many much few little more most less least several as well
    rather quite almost already perhaps moreover furthermore nevertheless
    nonetheless consequently accordingly indeed instead otherwise else first
    second third next last finally up down out off on in over away back now
    once soon about around together no any some all both each every either
    neither whether whatever whenever wherever will would shall should may might
    can could must ought let get
    """.split()
)


def is_content(token) -> bool:
    """A noun, name, verb, adjective or adverb with a meaning of its own."""
    return (
        token.pos_ in {"NOUN", "PROPN", "VERB", "ADJ", "ADV"}
        and len(token.text) > 1
        and any(c.isalpha() for c in token.text)
        and token.lemma_.lower() not in _GRAMMAR
        and token.lower_ not in _GRAMMAR
    )


def base_form(token) -> str:
    """Dictionary form, lower case. The tagger takes many a capitalised first word
    for a name ("Dogs") and leaves its ending on; such a word is read again
    without its capital."""
    first = not any(t.is_alpha for t in token.doc[: token.i])
    if first and token.pos_ == "PROPN" and token.is_alpha:
        return parse("the " + token.lower_)[1].lemma_.lower()
    return token.lemma_.lower()


def words(s: str) -> list[str]:
    return WORD.findall(s)


def normalise(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u2007]", "", text)
    for a, b in {
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2026": "...",
        "\u00a0": " ", "\u2212": "-",
    }.items():  # fmt: skip
        text = text.replace(a, b)
    text = re.sub(r"(?<=\d)\u2013(?=\d)", "-", text)
    text = re.sub(r"[ ]*(?:[\u2013\u2014]|--+)[ ]*", " -- ", text)
    text = re.sub(r"\[Illustration[^\]]*\]", "", text)
    # A line of asterisks, dashes or a page number is layout.
    text = re.sub(r"^[ \t]*(?:[-*_=. \t]+|\{?\d+\}?)[ \t]*$", "", text, flags=re.M)
    text = text.replace("_", "")
    return re.sub(r"\*+(?=\S)([^*\n]+?)\*+", r"\1", text)


_BACK = re.compile(
    r"^[ \t#]*(?P<h>works (?:cited|consulted)|(?:select )?bibliography|references?|"
    r"reference list|literature cited|sources(?: cited)?|notes|endnotes|footnotes)"
    r"[ \t]*[:.]?[ \t]*$",
    re.I | re.M,
)
_NOTE_START = re.compile(
    rf"^\s*(?:\[(?P<a>\d{{1,3}})\]|(?P<b>\d{{1,3}})[.)]?(?=\s)|(?P<c>[{_SUP}]+)|"
    r"\[Footnote (?P<d>\d+):)\s*(?=\S)"
)


def split_back(text: str) -> tuple[str, list[tuple[str, str]]]:
    """(body, [(heading, section text), ...])."""
    total = len(words(text)) or 1
    marks = list(_BACK.finditer(text))
    for i, m in enumerate(marks):
        numbered = re.match(r"\s*(?:\[?\d{1,3}[\].)]?)\s", text[m.end() :])
        if len(words(text[: m.start()])) >= 0.4 * total or numbered:
            rest = marks[i:]
            ends = [x.start() for x in rest[1:]] + [len(text)]
            return text[: m.start()], [
                (x.group("h").lower(), text[x.end() : e]) for x, e in zip(rest, ends, strict=True)
            ]
    return text, []


ITEM = re.compile(
    r"^\s*(?:(?P<bullet>[-*\u2022\u25aa\u25e6\u2023])|"
    r"\(?(?P<num>\d{1,2})[.)]|\(?(?P<low>[a-h])\)|(?P<cap>[A-H])[.)]|"
    r"\((?P<rom>[ivx]{1,4})\)|(?P<urom>[IVX]{1,4})\.)\s+(?=\S)"
)


@dataclass
class Block:
    kind: str  # prose, quote, heading, note, table
    lines: list[str]
    set_off: bool = False
    quoted_lines: bool = False
    pieces: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(" ".join(re.sub(r"^\s*>+", "", x).split()) for x in self.lines).strip()


def _indent(line: str) -> int:
    line = line.expandtabs(4)
    return len(line) - len(line.lstrip(" "))


def _split_lines(lines: list[str]) -> list[list[str]]:
    """Paragraphs of a text that has no blank line in it."""
    lens = sorted(len(x.rstrip()) for x in lines)
    margin = lens[min(len(lens) - 1, int(0.9 * len(lens)))]
    closed = [bool(re.search(r"[.!?][\"')\]]*\s*$", x)) for x in lines]
    wrapped = margin <= 100 and sum(closed) <= 0.6 * len(lines)
    if not wrapped:
        return [[x] for x in lines]
    out: list[list[str]] = [[]]
    for i, line in enumerate(lines):
        out[-1].append(line)
        if i + 1 == len(lines):
            break
        short = len(line.rstrip()) < 0.75 * margin
        indented = _indent(lines[i + 1]) > _indent(line) + 1
        if closed[i] and (short or indented):
            out.append([])
        elif short and len(out[-1]) == 1 and _heading(out[-1]) and lines[i + 1][:1].isupper():
            out.append([])
    return [p for p in out if p]


def _heading(lines: list[str]) -> bool:
    s = " ".join(" ".join(x.split()) for x in lines)
    if s.startswith("#"):
        return True
    n = len(words(s))
    if n == 0:
        return True
    letters = [c for c in s if c.isalpha()]
    if letters and n <= 40 and all(c.isupper() for c in letters):
        return True
    if n <= 12 and re.match(
        r"(?i)(chapter|section|part|book|article|letter|lecture|no\.)\s+([ivxlc]+|\d+)\b", s
    ):
        return not re.search(r"\b(is|are|was|were|has|have|says|shows)\b", s)
    return n <= 12 and len(lines) <= 3 and not re.search(r"[.!?:;,\"')\]]$|--$", s)


_TAG_VERB = r"(?:said|cried|replied|answered|asked|exclaimed|shouted|whispered|told)"
_TAG = re.compile(
    rf"[,.!?]['\"]\s+(?:(?:he|she|they|I|we|[A-Z][a-z]+)\s+{_TAG_VERB}|"
    rf"{_TAG_VERB}\s+(?:he|she|they|I|we|the|my|[A-Z][a-z]+))\b"
)
#: A bracketed citation, loosely: short, with a number or ibid. in it.
CITE_END = re.compile(
    r"\(\s*[^()]{0,90}?(?:\d|\b[Ii]bid\b|n\.d\.|\b[ivxl]+\b)[^()]{0,40}\)[.,;]?\s*$|\[\d{1,3}\]\s*$"
)


def _speech(block: Block, before: str) -> bool:
    """A character's speech set out on its own is not a quotation from a source."""
    s = block.text
    if CITE_END.search(s):
        return False
    if _TAG.search(s):
        return True
    said = re.search(rf"\b(?P<who>\w+)\s+{_TAG_VERB}\s*[,:]\s*$", before)
    if not said:
        return False
    return said["who"].lower() in {"he", "she", "they", "i", "we"} or s.startswith(('"', "'"))


def quote_words(s: str) -> int:
    """Words of a set-off quotation without the citation or credit after it."""
    s = CITE_END.sub("", s)
    s = re.sub(r"\s--\s*[A-Z][^.!?]{0,80}\.?\s*$", "", s)
    return len(words(s))


class Paper:
    def __init__(self, raw: str):
        self.raw = normalise(raw)
        self.body, self.back = split_back(self.raw)

    @cached_property
    def blocks(self) -> list[Block]:
        chunks = [
            [x for x in c.split("\n") if x.strip()] for c in re.split(r"\n[ \t]*\n", self.body)
        ]
        chunks = [c for c in chunks if c]
        if (
            len(chunks) == 1
            and len(chunks[0]) > 1
            and not all(re.match(r"\s*>", x) for x in chunks[0])
        ):
            chunks = _split_lines(chunks[0])
        flat: list[list[str]] = []
        for c in chunks:
            # Lines that are each a paragraph long are paragraphs of their own.
            if len(c) > 1 and sorted(len(words(x)) for x in c)[len(c) // 2] >= 25:
                flat.extend([x] for x in c)
            else:
                flat.append(c)
        weight: dict[int, int] = {}
        for c in flat:
            d = min(map(_indent, c))
            weight[d] = weight.get(d, 0) + sum(len(words(x)) for x in c)
        margin = max(weight, key=lambda d: (weight[d], -d)) if weight else 0
        out: list[Block] = []
        for c in flat:
            b = Block("prose", c)
            b.quoted_lines = all(re.match(r"\s*>", x) for x in c)
            b.set_off = b.quoted_lines or min(map(_indent, c)) >= margin + 3
            first = _NOTE_START.match(c[0])
            before = next((p.text for p in reversed(out) if p.kind == "prose"), "")
            listed = bool(ITEM.match(c[0]))
            if first and (first["a"] or first["c"] or first["d"]):
                b.kind = "note"
            elif first and re.search(r"\b(?:ibid|op\. ?cit|loc\. ?cit)\b", b.text, re.I):
                b.kind = "note"
            elif sum("|" in x for x in c) >= 2:
                b.kind = "table"
            elif not b.quoted_lines and not listed and _heading(c):
                b.kind = "heading"
            elif b.set_off and not listed and not _speech(b, before) and not _table(b.text):
                b.kind = "quote"
            elif not listed and self._after_colon(b, before):
                b.kind = "quote"
            out.append(b)
        for b in out:
            if b.kind == "prose":
                b.pieces = _pieces(b.lines)
        return out

    @staticmethod
    def _after_colon(b: Block, before: str) -> bool:
        """Not indented, but introduced by a colon, long, and cited at its end."""
        long = quote_words(b.text) >= 40 or len(b.lines) >= 4
        return before.endswith(":") and long and bool(CITE_END.search(b.text))

    @cached_property
    def paragraphs(self) -> list[list[str]]:
        """Prose paragraphs, each a list of sentences."""
        out = []
        for b in self.blocks:
            if b.kind == "prose":
                s = [x for p in b.pieces for x in split_sentences(p)]
                if s:
                    out.append(s)
        return out

    @cached_property
    def sentences(self) -> list[str]:
        return [s for p in self.paragraphs for s in p]

    @cached_property
    def docs(self) -> list[list]:
        """The paragraphs with each sentence parsed."""
        return [[parse(s) for s in p] for p in self.paragraphs]

    @cached_property
    def n_words(self) -> int:
        return sum(len(words(s)) for s in self.sentences)


def _table(s: str) -> bool:
    w = words(s)
    return sum(x[0].isdigit() for x in w) > 0.25 * len(w)


def _pieces(lines: list[str]) -> list[str]:
    """Running text of a paragraph; each item of a set-out list is its own piece."""
    pieces: list[str] = []
    marked = sum(bool(ITEM.match(x)) for x in lines)
    for i, line in enumerate(lines):
        m = ITEM.match(line)
        if m and (
            i == 0 or (marked >= 2 and re.search(r"(?:[.;:,!?]|\band|\bor)\s*$", lines[i - 1]))
        ):
            pieces.append(line[m.end() :].strip())
        elif pieces:
            pieces[-1] += " " + line.strip()
        else:
            pieces.append(line.strip())
    return [" ".join(p.split()) for p in pieces if p.strip()]


@lru_cache(maxsize=8)
def paper(text: str) -> Paper:
    return Paper(text)


# -- sentences --------------------------------------------------------------

# Followed by a name: never the end of a sentence.
_TITLES = frozenset(
    """
    mr mrs ms messrs dr st sts col gen lt capt sgt maj rev hon prof pres gov sen rep
    vs viz cf eg ie al eds trans mt ft
    """.split()
)
# Followed by a number: "vol. 3", "Rom. 8", "Jan. 4".
_BEFORE_NUMBER = _TITLES | frozenset(
    """
    ed vol vols no nos p pp ch chap chaps sec fig bk art par v vv ff fol l ll c ca
    jan feb mar apr jun jul aug sept sep oct nov dec
    exod ex lev num deut josh judg sam kgs chr neh esth ps pss prov eccl isa
    jer lam ezek dan hos obad mic nah hab zeph hag zech mal matt mk lk jn rom cor
    gal eph phil thess tim tit phlm heb jas pet ibid cit
    """.split()
)
_BREAK = re.compile(
    rf"(?P<stop>[.!?]+)(?P<close>[\"')\]]*)(?P<note>\[\d{{1,3}}\]|[{_SUP}]+|\d{{1,3}})?"
    r"\s+(?=(?P<next>[\"'(\[]*[A-Z0-9]))"
)


def _no_break(s: str, m: re.Match) -> bool:
    after = s[m.end() :]
    before = s[: m.start()]
    if m["note"] and m["note"].isdigit() and not re.search(r"[A-Za-z]$", before):
        return True  # 3.16, not a note
    # A citation in brackets belongs to the sentence it follows.
    cite = re.match(r"\([^()]{1,90}\)", after)
    enumerator = '"' not in m["close"] and re.match(r"\(\d{1,2}\)\s+[A-Z]", after)
    if cite and re.search(r"\d|[Ii]bid", cite.group()) and not enumerator:
        return True
    if cite and re.match(r"\(\d{1,3}\)\s*[.]", after):
        return True
    if m["close"] and re.match(
        rf"(?:[A-Z]\w+|I)\s+(?:{_TAG_VERB}|says|asks|replies|answers|writes)\b", after
    ):
        return True
    if m["stop"] != "." or '"' in m["close"]:
        return False
    word = re.search(r"([A-Za-z](?:[A-Za-z.]*[A-Za-z])?)$", before)
    if not word:
        # "3. 16" style numbers: a digit before the stop and a digit after it.
        return bool(re.search(r"\d$", before) and after[:1].isdigit())
    w = word.group(1)
    low = w.lower()
    if after[:1].isdigit():
        return low in _BEFORE_NUMBER or bool(re.fullmatch(r"[ivxlc]+", low))
    if len(w) == 1 and w.isupper():
        if w == "I":  # "So am I." ends; "J. I. Packer" does not
            return not re.search(r"\b[a-z]+,?\s+I$", before)
        return True
    if re.fullmatch(r"(?:[A-Za-z]\.)+[A-Za-z]", w):
        nxt = re.match(r"[\"']?([A-Z][a-z]*)", after)
        starters = {"The", "He", "She", "It", "They", "In", "This", "But", "And", "We", "A", "I"}
        return low in {"e.g", "i.e"} or not (nxt and nxt.group(1) in starters)
    return low in _TITLES


def split_sentences(s: str) -> list[str]:
    out, start = [], 0
    for m in _BREAK.finditer(s):
        if _no_break(s, m):
            continue
        cut = m.end()
        out.append(s[start:cut].strip())
        start = cut
    out.append(s[start:].strip())
    # A bracketed citation left alone goes back to the sentence before.
    joined: list[str] = []
    for x in out:
        if joined and re.fullmatch(r"\([^()]*\)\.?", x):
            joined[-1] += " " + x
        elif words(x):
            joined.append(x)
    return joined


def quoted_spans(s: str) -> list[tuple[int, int]]:
    """Character spans inside double marks, or single marks around a phrase."""
    spans, open_at = [], None
    for m in re.finditer('"', s):
        if open_at is None:
            open_at = m.end()
        else:
            spans.append((open_at, m.start()))
            open_at = None
    if open_at is not None:
        spans.append((open_at, len(s)))
    for m in re.finditer(r"(?<![\w\"])'(?=\w)([^'\"]*(?:\w'\w[^'\"]*)*)'(?!\w)", s):
        if not any(a <= m.start() < b for a, b in spans):
            spans.append((m.start(1), m.end(1)))
    return sorted(spans)
