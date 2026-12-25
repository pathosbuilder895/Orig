"""Reference measurements for the source-use, repetition and word-choice habits.

Written from the settled definitions (2026-12-24) alone, without reading the
engine's code. Each entry: ``code: {"fn": text -> float | None, "same_units":
bool}``. Text handling is described in ``plain_text``.

What counts as a citation
-------------------------
* A bracketed reference: author and date, author and page, a bare page,
  scripture, a play, ibid. Sources separated by ";" are one citation each.
* A footnote mark: "[3]", a raised number, or a number typed onto the word.
* A verse given in running text ("John 3:16 says").
* A signal phrase naming the source: a named person, work or body (or "the
  author", "Scripture", ...) as subject of a reporting verb that brings in what
  it says, or "according to X", "in X's words". "Some say" names nobody.
* A signal phrase and the page, year or note that goes with it in the same
  sentence are one citation, not two.
* A character talking in a story is not a source: "John said" counts only in a
  paper that shows some other sign of citing.
* The citation after a set-off quotation belongs to the sentence introducing it.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .plain_text import (
    CITE_END,
    WORD,
    base_form,
    is_content,
    paper,
    parse,
    quote_words,
    quoted_spans,
    words,
)

# -- reporting verbs --------------------------------------------------------

# Presented as fact: the writer who uses them grants that it is so.
_FACT = frozenset(
    """
    show demonstrate prove establish confirm reveal find discover point
    acknowledge admit concede recognize recognise note observe notice clarify
    remind
    """.split()
)
_TENTATIVE = frozenset(
    """
    suggest imply propose speculate hypothesize hypothesise believe think assume
    posit doubt suspect suppose feel hint guess conjecture intimate
    presume question
    """.split()
)
_STATED = frozenset(
    """
    say argue claim state write contend maintain assert insist declare affirm
    hold explain describe define report remark comment emphasize emphasise
    stress teach tell add conclude deny reject object reply respond answer
    warn urge announce proclaim testify call put mention express mean quote cite
    discuss defend criticize criticise challenge ask agree disagree treat
    distinguish identify interpret read summarize summarise speak confess
    advise caution counter allege cry exclaim
    """.split()
)
_REPORT = _FACT | _TENTATIVE | _STATED
# These bring a source's view in with a plain object ("defines faith as ...").
_WITH_OBJECT = frozenset(
    """
    describe define emphasize emphasise stress defend criticize criticise reject
    challenge deny affirm distinguish identify interpret summarize summarise
    discuss explain propose acknowledge note assert claim teach
    """.split()
)
_SPEECH = frozenset("say tell ask reply answer cry exclaim respond add remark".split())

# Nouns that stand for a source when "the" (or a name) goes with them.
_WORK = frozenset(
    """
    scripture bible gospel epistle psalm catechism confession creed article study
    report book text passage council encyclical decree letter constitution
    commentary document poem declaration
    """.split()
)
_WRITER = frozenset(
    """
    author writer apostle psalmist evangelist prophet poet historian scholar
    critic theologian philosopher commentator researcher reformer narrator
    """.split()
)
_SPEAKER = frozenset("god jesus christ lord paul peter john scripture bible".split())

# -- bracketed citations ----------------------------------------------------

_BOOKS = """genesis exodus leviticus numbers deuteronomy joshua judges ruth samuel kings
 chronicles ezra nehemiah esther job psalms proverbs ecclesiastes song isaiah jeremiah
 lamentations ezekiel daniel hosea joel amos obadiah jonah micah nahum habakkuk zephaniah
 haggai zechariah malachi matthew mark luke john acts romans corinthians galatians ephesians
 philippians colossians thessalonians timothy titus philemon hebrews james peter jude
 revelation""".split()
_ABBR = {
    "ps": "psalms", "pss": "psalms", "psalm": "psalms", "mt": "matthew", "mk": "mark",
    "lk": "luke", "jn": "john", "jas": "james", "kgs": "kings", "sam": "samuel",
    "phlm": "philemon", "phil": "philippians", "dt": "deuteronomy", "gn": "genesis",
    "proverb": "proverbs", "revelations": "revelation", "judg": "judges", "ex": "exodus",
    "gen": "genesis", "exod": "exodus", "lev": "leviticus", "num": "numbers",
    "deut": "deuteronomy", "josh": "joshua", "chr": "chronicles", "chron": "chronicles",
    "neh": "nehemiah", "esth": "esther", "prov": "proverbs", "eccl": "ecclesiastes",
    "eccles": "ecclesiastes", "isa": "isaiah", "jer": "jeremiah", "lam": "lamentations",
    "ezek": "ezekiel", "dan": "daniel", "hos": "hosea", "obad": "obadiah", "jon": "jonah",
    "mic": "micah", "nah": "nahum", "hab": "habakkuk", "zeph": "zephaniah", "hag": "haggai",
    "zech": "zechariah", "mal": "malachi", "matt": "matthew", "rom": "romans",
    "cor": "corinthians", "gal": "galatians", "eph": "ephesians", "col": "colossians",
    "thess": "thessalonians", "tim": "timothy", "tit": "titus", "heb": "hebrews",
    "pet": "peter", "rev": "revelation",
}  # fmt: skip
_BOOK = "|".join(sorted({*_BOOKS, *_ABBR}, key=len, reverse=True))
_VERSE = re.compile(
    rf"\b(?P<n>(?:[1-3]|I{{1,3}}|First|Second|Third) )?(?P<b>(?i:{_BOOK}))\b\.? "
    r"(?:\d{1,3}: ?\d{1,3}|(?:\d{1,3}|[ivxlc]+)\. ?\d{1,3})(?:-\d{1,3}(?::\d+)?)?(?:, ?\d{1,3}\b)*"
)
_CHAPTER = re.compile(rf"^(?P<n>(?:[1-3]|I{{1,3}}) )?(?P<b>(?i:{_BOOK}))\.? \d{{1,3}}(?:-\d+)?$")
_BARE_VERSE = re.compile(r"^(?:v{1,2}\. ?\d+(?:-\d+)?|\d{1,3}:\d{1,3}(?:-\d+)?)$")
_PLAY = re.compile(
    r"^(?:(?P<t>[A-Z][\w'. ]*?),? )?(?:(?:\d{1,2}|[IVXivx]{1,4})\. ?(?:\d{1,2}|[ivxIVX]{1,4})\. ?"
    r"\d{1,4}(?:-\d+)?|[Aa]ct (?:\d+|[IVXivx]+),? ?(?:[Ss]cene|sc\.) (?:\d+|[IVXivx]+).*)$"
)
_LEAD = re.compile(
    r"^(?:see also|see|cf\.?|qtd\. in|quoted in|cited in|as cited in|e\.g\.,?)\s+", re.I
)
_N = r"[A-Z][A-Za-z\u00c0-\u024f'\-]+"
_AUTHOR = (
    rf"(?P<a>(?:(?:de|van|von|der|la|the) )*{_N}(?:(?:,? (?:and|&) |, | )(?:(?:de|van|von|of) )*"
    rf"(?:{_N}|[A-Z]\.))*(?: et al\.?)?)"
)
_YEAR = r"(?:1[5-9]\d\d|20\d\d)[a-z]?|n\.d\."
_AUTHOR_DATE = re.compile(rf"^{_AUTHOR},? (?P<y>{_YEAR})(?:[,:;/].*)?$")
_AUTHOR_PAGE = re.compile(
    rf"^{_AUTHOR}(?:,? \"[^\"]+\")?,? (?:pp?\. ?)?(?:\d{{1,4}}|[ivxl]+)"
    r"(?:-\d+)?(?:, ?\d+(?:-\d+)?)*$"
)
_YEAR_ONLY = re.compile(rf"^(?P<y>{_YEAR})(?P<loc>[,:] ?(?:pp?\. ?)?\d+(?:-\d+)?)?$")
_PAGE_ONLY = re.compile(r"^(?P<p>pp?\. ?|pages? )?\d{1,4}(?:-\d{1,4})?(?:, ?\d{1,4}(?:-\d+)?)*$")
_IBID = re.compile(r"\b(?:ibid|ibidem|idem|op\. ?cit|loc\. ?cit)\b", re.I)
_NOT_AUTHOR = re.compile(
    r"^(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|Article|Section|Chapter|Figure|Fig|Table|"
    r"Part|Book|Volume|Vol|No|Number|Act|Title|Appendix|Page|Note|In|On|The|Born|Died|London|"
    r"Oxford|Cambridge|Paris|Boston|Philadelphia|Chicago|New York|Edinburgh|Grand Rapids|AD|BC)\b"
)
_NUMBER_WORD = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|\w+ty|"
    r"hundred|thousand|million)\W*$",
    re.I,
)
_PAREN = re.compile(r"\(([^()]{1,120})\)")
_NOTE_MARK = re.compile(
    r"\[(?P<a>\d{1,3})\]|(?P<b>[\u00b9\u00b2\u00b3\u2070-\u2079]+)|"
    r"(?<=[a-z][.,;:!?])(?P<c>\d{1,3})(?=\s|$)|(?<=[a-z][.,;:!?][\"')])(?P<d>\d{1,3})(?=\s|$)|"
    r"(?<=[a-z]{3})(?P<e>\d{1,2})(?=[\s.,;:]|$)"
)

DATE, PAGE, NOTE, VERSE = "author-date", "author-page", "note", "scripture or play"


@dataclass(frozen=True)
class Citation:
    form: str | None  # None for a signal phrase with no marker
    source: str | None  # None when the paper does not say (a bare note mark)
    named: bool  # the source is named in the sentence itself, outside brackets


def _book(m: re.Match) -> str:
    b = m["b"].lower()
    b = _ABBR.get(b, b)
    n = {"i": "1", "ii": "2", "iii": "3", "first": "1", "second": "2", "third": "3"}
    k = (m["n"] or "").strip().lower()
    return f"{n.get(k, k)} {b}".strip()


def _surname(author: str) -> str:
    """The key of a source: the first author's last name."""
    first = re.split(r",| and | & | et al", author.replace("et al.", "et al"))[0]
    return re.sub(r"'s?$", "", first.split()[-1]).lower()


def _bracketed(inner: str, before: str, after: str) -> list[tuple[str, str | None, str]]:
    """The citations in one pair of brackets: (form, source or None, kind)."""
    out: list[tuple[str, str | None, str]] = []
    for part in inner.split(";"):
        part = _LEAD.sub("", part.strip()).strip().rstrip(".") if part.strip() != "n.d." else "n.d."
        if _IBID.search(part) and len(words(part)) <= 8:
            out.append((NOTE, None, "ibid"))
        elif m := (_VERSE.match(part) or _CHAPTER.match(part)):
            out.append((VERSE, _book(m), "full"))
        elif _BARE_VERSE.match(part):
            out.append((VERSE, None, "bare"))
        elif m := _PLAY.match(part):
            out.append((VERSE, _surname(m["t"]) if m["t"] else None, "full" if m["t"] else "bare"))
        elif (m := _AUTHOR_DATE.match(part)) and not _NOT_AUTHOR.match(part):
            out.append((DATE, _surname(m["a"]), "full"))
        elif (m := _AUTHOR_PAGE.match(part)) and not _NOT_AUTHOR.match(part):
            out.append((PAGE, _surname(m["a"]), "full"))
        elif m := _YEAR_ONLY.match(part):
            # A year alone is a citation after an author, not after an event.
            who = re.search(rf"({_N})(?: et al\.?)?(?:'s)?(?: [a-z]+)?\W*$", before)
            verb = re.match(r",? (?:(?:has|have|also) )?([a-z]+)", after)
            reports = verb and parse(f"He {verb[1]} it.")[1].lemma_.lower() in _REPORT
            by = re.search(rf"(?:\bby|\band|&|\bto) {_N}\W*$|et al\.?\W*$|'s\W*$", before)
            if m["loc"] or out:
                out.append((DATE, _surname(who[1]) if who else None, "year"))
            elif who and (reports or by):
                out.append((DATE, _surname(who[1]), "year"))
        elif m := _PAGE_ONLY.match(part):
            closes = re.match(r"\s*(?:[.,;:!?]|$|--)", after)
            if m["p"] or (before.strip() and closes and not _NUMBER_WORD.search(before)):
                out.append((PAGE, None, "bare"))
    return out


# -- signal phrases ---------------------------------------------------------

_STEMS = sorted({v[:-1] if v.endswith("e") else v for v in _REPORT}, key=len, reverse=True)
_REPORT_FORM = re.compile(
    r"\b(?:" + "|".join(_STEMS)
    + r")\w*\b|\b(?:s[ae]id|says|wrote|written|taught|thought|found|held|knew|felt|told|saw|shown"
    r"|denie[sd]|implie[sd]|replie[sd]|testifie[sd]|identifie[sd]|clarifie[sd]|crie[sd]|meant"
    r"|spoke|spoken)\b",
    re.I,
)  # fmt: skip
_BY_NAME = re.compile(
    rf"\b(?:[Aa]ccording to|[Ii]n the (?:words|view|opinion|phrase|judgment) of) "
    rf"(?P<who>(?:the |St\. |Dr\. |Mr\. |Mrs\. |Professor )*"
    rf"(?:{_N}(?: (?:of )?{_N}|(?: [A-Z]\.)+ {_N})*|[a-z]+))"
    rf"|\b[Ii]n (?P<poss>{_N}(?: {_N})*)'s? (?:own )?"
    r"(?:words|view|opinion|account|phrase|terms|reading)\b"
)


@dataclass(frozen=True)
class Signal:
    source: str | None  # None: "he" or "the author", the source last named
    named: bool
    verb: str | None
    value: float | None


def _noun_source(t) -> tuple[bool, str | None, bool]:
    """(is this subject a source, its key, is it named)."""
    low = t.lemma_.lower()
    if t.pos_ == "PRON":
        if t.lower_ in {"who", "which", "that"} and t.head.dep_ == "relcl":
            # "Pelagius, who argued ..."
            return _noun_source(t.head.head)
        return t.lower_ in {"he", "she", "they"}, None, False
    if t.lower_ in {"ye", "thou", "i"}:
        return False, None, False
    dets = {c.lower_ for c in t.children if c.dep_ in {"det", "poss"}}
    if dets & {"this", "my", "our", "some", "many", "a", "an", "no", "any", "every", "most"}:
        return False, None, False
    if low in _WORK and t.pos_ != "PRON":
        name = next((c for c in t.children if c.pos_ == "PROPN"), None)
        ok = "the" in dets or t.text[0].isupper() or name is not None
        of = [g for c in t.children if c.lower_ == "of" for g in c.children if g.pos_ == "PROPN"]
        if of:
            return ok, of[0].lower_, True
        key = {"bible": "scripture"}.get(low, low)
        return ok, name.lower_ if name is not None else key, True
    if low in _WRITER:
        name = next(
            (c for c in t.children if c.pos_ == "PROPN" and c.dep_ in {"appos", "compound"}), None
        )
        if name is not None:
            return True, name.lower_, True
        return "the" in dets, None, False
    if t.pos_ == "PROPN" or (t.text[0].isupper() and t.i > 0 and t.pos_ == "NOUN"):
        return True, re.sub(r"'s$", "", t.lower_), True
    return False, None, False


def _brings_in(v, sentence: str) -> bool:
    """The verb brings in what the source says or thinks, not just an act."""
    lemma = v.lemma_.lower()
    if lemma == "point" and not any(c.lower_ in {"out", "to"} for c in v.children):
        return False
    if any(c.dep_ == "ccomp" for c in v.children):
        return True
    if v.dep_ == "parataxis" or any(c.lower_ == "as" for c in v.children):
        return True
    if any(b - a > 1 for a, b in quoted_spans(sentence)):
        return True
    if lemma in {"speak", "write", "think"} and any(
        c.lower_ in {"of", "about"} for c in v.children
    ):
        return True
    if lemma in {"put"}:
        return any(c.lower_ == "it" for c in v.children)
    return lemma in _WITH_OBJECT and any(c.dep_ == "dobj" for c in v.children)


def _denied(v) -> bool:
    if any(c.dep_ == "neg" or c.lower_ in {"never", "hardly", "scarcely"} for c in v.children):
        return True
    return v.dep_ == "xcomp" and v.head.lemma_.lower() in {"fail", "refuse", "neglect"}


def verb_value(lemma: str, denied: bool) -> float:
    if lemma in _FACT:
        return 0.5 if denied else 1.0
    return 0.0 if lemma in _TENTATIVE else 0.5


@lru_cache(maxsize=20000)
def signals(sentence: str, cites_elsewhere: bool = True) -> tuple[Signal, ...]:
    out: list[Signal] = []
    for m in _BY_NAME.finditer(sentence):
        who = m["who"] or m["poss"]
        last = who.split()[-1]
        if last[0].isupper():
            out.append(Signal(last.lower(), True, None, None))
        elif last.rstrip("s") in _WORK:
            out.append(Signal(last, True, None, None))
        elif who.startswith("the ") and last in _WRITER:
            out.append(Signal(None, False, None, None))
    if not _REPORT_FORM.search(sentence):
        return tuple(out)
    for v in parse(sentence):
        lemma = v.lemma_.lower()
        if lemma not in _REPORT or v.pos_ != "VERB":
            continue
        if v.tag_ == "VBD" and lemma in _SPEECH and not cites_elsewhere:
            continue
        who = [c for c in v.children if c.dep_ == "nsubj"]
        h = v
        # "Calvin argues ... and concludes ..."; "Calvin fails to show ..."
        while not who and h.dep_ in {"conj", "xcomp"} and h.head.pos_ == "VERB":
            h = h.head
            who = [c for c in h.children if c.dep_ == "nsubj"]
        if not who and v.tag_ == "VBN":
            by = [c for c in v.children if c.dep_ == "agent"]
            who = [g for c in by for g in c.children if g.dep_ == "pobj"]
        if not who or not _brings_in(v, sentence):
            continue
        ok, key, named = _noun_source(who[0])
        if ok:
            out.append(Signal(key, named, lemma, verb_value(lemma, _denied(v))))
    return tuple(out)


# -- the citations of a paper -----------------------------------------------


@dataclass
class CitedSentence:
    text: str
    citations: list[Citation]
    verbs: list[tuple[str, float]]
    quoted: bool


def _markers(s: str) -> list[tuple[int, str, str | None, str]]:
    out = []
    spans = []
    for m in _PAREN.finditer(s):
        got = _bracketed(m[1].strip(), s[: m.start()], s[m.end() :])
        if got:
            spans.append(m.span())
        out.extend((m.start(), *g) for g in got)
    for m in _VERSE.finditer(s):
        if not any(a <= m.start() < b for a, b in spans):
            out.append((m.start(), VERSE, _book(m), "running"))
    for m in _NOTE_MARK.finditer(s):
        if not any(a <= m.start() < b for a, b in spans):
            digits = re.sub(r"\D", "", m[0].translate(_RAISED))
            out.append((m.start(), NOTE, digits, "mark"))
    return sorted(out, key=lambda x: x[0])


_RAISED = str.maketrans(
    "\u00b9\u00b2\u00b3\u2070\u2074\u2075\u2076\u2077\u2078\u2079", "1230456789"
)


def _source_paragraphs(text: str) -> list[list[tuple[str, bool]]]:
    """Prose paragraphs as (sentence, holds a quotation of 3+ words), with the
    citation of a set-off quotation moved to the sentence that introduces it."""
    from .plain_text import split_sentences

    paras: list[list[tuple[str, bool]]] = []
    for b in paper(text).blocks:
        if b.kind == "prose":
            rows = []
            for piece in b.pieces:
                spans = quoted_spans(piece)
                pos = 0
                for s in split_sentences(piece):
                    at = piece.find(s, pos)
                    pos = at + len(s)
                    inside = [
                        piece[max(a, at) : min(e, pos)] for a, e in spans if a < pos and e > at
                    ]
                    rows.append((s, any(len(words(x)) >= 3 for x in inside)))
            if rows:
                paras.append(rows)
        elif b.kind == "quote" and paras:
            m = CITE_END.search(b.text)
            s, _ = paras[-1][-1]
            tail = " " + m.group().strip() if m else ""
            paras[-1][-1] = (s + tail, True)
    return paras


def _note_sources(text: str) -> dict[str, str]:
    """Note number -> its author, from the notes of the paper."""
    out: dict[str, str] = {}
    last = None
    for number, body in notes(text):
        if _IBID.search(body[:40]):
            src = last
        else:
            head = re.split(r"[,:(\"]", re.sub(r"^(?:See|Cf\.|see)\s+", "", body))[0]
            names = re.findall(_N, head)
            src = names[-1].lower() if names and len(words(head)) <= 6 else None
        if number and src and number not in out:
            out[number] = src
        last = src or last
    return out


@lru_cache(maxsize=8)
def cited_paragraphs(text: str) -> tuple[tuple[CitedSentence, ...], ...]:
    paras = _source_paragraphs(text)
    flat = [s for p in paras for s, _ in p]
    cites = (
        any(_markers(s) for s in flat)
        or bool(notes(text))
        or any(_reports_in_present(s) for s in flat)
    )
    by_note = _note_sources(text)
    last: str | None = None
    out = []
    for p in paras:
        row = []
        writer_known = False  # "he argues" needs a source named in this paragraph
        for s, quoted in p:
            sig = signals(s, cites)
            outside = {w.lower() for w in WORD.findall(re.sub(r"'s\b", "", _PAREN.sub(" ", s)))}
            named = list(dict.fromkeys(x.source for x in sig if x.named))
            used: set[str | None] = set()
            found: list[Citation] = []
            marks = _markers(s)
            # The verse is the source when Paul, God or Scripture is quoted by it.
            verse = any(f == VERSE for _, f, _, _ in marks)
            for _, form, src, kind in marks:
                if kind == "running" and any(c.form == VERSE and c.source == src for c in found):
                    continue
                if kind == "mark":
                    src = named[0] if named else by_note.get(src or "")
                elif src is None and kind != "ibid":
                    src = named[0] if named else last
                elif kind == "ibid":
                    src = last
                in_text = kind == "running" or (
                    src is not None and (src in outside or src.split()[-1] in outside)
                )
                if form == VERSE and any(n in _SPEAKER for n in named):
                    in_text = True
                found.append(Citation(form, src, bool(in_text)))
                used.add(src)
                last = src or last
            for n in named:
                if n in used or (verse and n in _SPEAKER):
                    continue
                found.append(Citation(None, n, True))
                last = n
            by_author = any(f in {DATE, PAGE} and x for _, f, x, _ in marks)
            writer_known = writer_known or bool(named) or by_author
            verbs = [(x.verb, x.value) for x in sig if x.verb and (x.named or writer_known)]
            row.append(CitedSentence(s, found, verbs, quoted))
        out.append(tuple(row))
    return tuple(out)


def _reports_in_present(s: str) -> bool:
    """ "Calvin argues": how an essay, not a story, brings a source in."""
    present = (
        {t.lemma_.lower() for t in parse(s) if t.tag_ == "VBZ"} if _REPORT_FORM.search(s) else set()
    )
    return any(x.named and x.verb in present for x in signals(s))


def all_citations(text: str) -> list[Citation]:
    return [c for p in cited_paragraphs(text) for s in p for c in s.citations]


def credits_source(sentence: str) -> bool:
    """One sentence on its own: does it cite or name a source?"""
    return bool(_markers(sentence)) or any(x.named for x in signals(sentence, False))


# -- habits of citing -------------------------------------------------------


def _expected_distinct(counts, draws: int) -> float:
    from .reference_structure import expected_distinct

    return expected_distinct(counts, draws)


def _citing_verbs(text: str) -> list[tuple[str, float]]:
    return [v for p in cited_paragraphs(text) for s in p for v in s.verbs]


def signal_verb_entropy(text: str) -> float | None:
    """Expected number of different reporting verbs (dictionary form, a source
    as subject) among 5 drawn without replacement, divided by 5. "He" or "the
    author" is a subject once the paragraph has named a source. None below 5 verbs."""
    verbs = [v for v, _ in _citing_verbs(text)]
    if len(verbs) < 5:
        return None
    return _expected_distinct(Counter(verbs).values(), 5) / 5


def signal_verb_assertiveness(text: str) -> float | None:
    """Mean over reporting verbs: 1 presented as fact (show, find, prove, point
    out, acknowledge; also note and observe, which grant what they report),
    0.5 stated (say, argue, claim), 0 tentative (suggest, believe, think). A
    denied fact verb ("does not show", "fails to prove") is 0.5; denial leaves
    the others as they are. None below 5 verbs."""
    vals = [x for _, x in _citing_verbs(text)]
    return sum(vals) / len(vals) if len(vals) >= 5 else None


def source_loyalty_index(text: str) -> float | None:
    """Chance that two citations drawn without replacement share a source
    (Simpson 1949). A source is the first author's last name or the book of
    scripture; ibid. and a bare page repeat the source before them; a note mark
    takes the author its note or sentence names, else it is left out. None
    below 3 citations with a known source."""
    known = Counter(c.source for c in all_citations(text) if c.source)
    n = sum(known.values())
    if n < 3:
        return None
    return sum(c * (c - 1) for c in known.values()) / (n * (n - 1))


def citation_position_pref(text: str) -> float | None:
    """Share of citations whose source is named in the sentence itself, outside
    the brackets (Swales 1990, integral citation). "He argues" does not name. A
    note mark whose source nobody names counts as not named. None below 3."""
    cites = all_citations(text)
    return sum(c.named for c in cites) / len(cites) if len(cites) >= 3 else None


def paraphrase_density(text: str) -> float | None:
    """Of the sentences that credit a source (any citation, a note mark
    included), the share without a quotation of 3 or more words. A sentence
    that introduces a set-off quotation holds that quotation. None below 3."""
    rows = [s for p in cited_paragraphs(text) for s in p if s.citations]
    return sum(not s.quoted for s in rows) / len(rows) if len(rows) >= 3 else None


def notes(text: str) -> list[tuple[str | None, str]]:
    """The paper's notes: (number, text), from its notes section and from the
    foot of its pages."""
    from .plain_text import _NOTE_START

    p = paper(text)
    out: list[tuple[str | None, str]] = []

    def number(m: re.Match) -> str:
        return (m["a"] or m["b"] or m["d"] or m["c"].translate(_RAISED)).strip()

    for b in p.blocks:
        if b.kind == "note":
            for line in b.lines:
                m = _NOTE_START.match(line)
                if m:
                    out.append((number(m), line[m.end() :].strip()))
                elif out:
                    out[-1] = (out[-1][0], out[-1][1] + " " + line.strip())
    for head, body in p.back:
        if head not in {"notes", "endnotes", "footnotes"}:
            continue
        fresh = True
        for line in body.split("\n"):
            m = _NOTE_START.match(line)
            if not line.strip():
                fresh = True
            elif m:
                out.append((number(m), line[m.end() :].strip()))
                fresh = False
            elif fresh:
                out.append((None, line.strip()))
                fresh = False
            else:
                out[-1] = (out[-1][0], out[-1][1] + " " + line.strip())
    return out


def ibid_usage_rate(text: str) -> float | None:
    """Share of notes that are ibid., idem, op. cit. or loc. cit. (Chicago Manual
    14.34). When such a word stands in a bracketed citation, the paper uses it
    there and its bracketed citations are the notes; if its notes use it too,
    both are counted together. A paper with no notes but bracketed citations and
    no ibid. reads 0; a bracketed verse or scene is not one of them, since nobody
    writes ibid. for it. None below 3, and for a paper with footnote
    marks but no note text, which cannot be read."""
    ns = [bool(_IBID.search(body)) for _, body in notes(text)]
    brackets = [
        kind == "ibid"
        for p in _source_paragraphs(text)
        for s, _ in p
        for _, form, _, kind in _markers(s)
        if kind not in {"mark", "running"} and form != VERSE
    ]
    if any(brackets):
        units = brackets + (ns if any(ns) else [])
    else:
        units = ns if len(ns) >= 3 or not brackets else brackets
    return sum(units) / len(units) if len(units) >= 3 else None


def citation_density_cv(text: str) -> float | None:
    """Standard deviation (over all paragraphs, not a sample estimate) of the
    number of citations per paragraph, divided by its mean. Counts, not counts
    per word. None below 2 paragraphs or without a citation."""
    n = [sum(len(s.citations) for s in p) for p in cited_paragraphs(text)]
    if len(n) < 2 or not sum(n):
        return None
    return float(np.std(n) / np.mean(n))


def block_quote_rate(text: str) -> float | None:
    """Words in quotations set off from the text, per 1,000 words of the paper
    (headings and notes left out, set-off quotations included).

    Set off: every line indented 3 or more spaces past the body, or ">" lines,
    or a paragraph after a colon that ends with its own citation. It must reach
    the size a style guide asks: 40 words (APA) or 4 lines (MLA). The citation
    after it, a list and a table are not counted, nor a character's speech."""
    blocks = paper(text).blocks
    total = sum(
        quote_words(b.text) if b.kind == "quote" else len(words(b.text))
        for b in blocks
        if b.kind in {"prose", "quote"}
    )
    if not total:
        return None
    quoted = 0
    run: list = []
    for b in [*blocks, None]:
        if b is not None and b.kind == "quote":
            run.append(b)
            continue
        # Neighbouring set-off paragraphs are one quotation.
        n = sum(quote_words(x.text) for x in run)
        if n >= 40 or sum(len(x.lines) for x in run) >= 4:
            quoted += n
        run = []
    return 1000.0 * quoted / total


# -- softening words --------------------------------------------------------

_ALWAYS_SOFT = frozenset(
    """
    perhaps maybe possibly probably presumably apparently seemingly arguably
    supposedly conceivably plausibly somewhat unlikely probable
    """.split()
)
_SOFT_PHRASE = re.compile(
    r"\b(?:to some (?:extent|degree)|in a sense|more or less|in general|as a rule|"
    r"in (?:most|many|some) (?:cases|respects|ways)|on the whole|for the most part|"
    r"(?:in|to) my (?:own )?(?:view|opinion|mind)|sort of|"
    r"kind of(?= (?:a )?[a-z]+(?:ed|ing|y)\b))\b",
    re.I,
)
# Loosen a quantity: only before a number, "all", "every" and the like.
_ROUGH = frozenset(
    "about around almost nearly roughly approximately some virtually practically".split()
)
_QUANTITY = frozenset(
    """
    all every everyone everything everybody always never no none nothing half third
    quarter entirely wholly certainly impossible inevitable universal
    completely any identical dozen hundred thousand
    """.split()
)
_LIMITS = frozenset(
    "generally often usually sometimes frequently typically mostly largely mainly commonly "
    "normally partly".split()
)
_DEGREE = frozenset("fairly rather relatively quite comparatively".split())


def _may_softens(t, doc) -> bool:
    """ "May" and "might" of possibility; not a concession ("though they may
    ...", "may be hard, but ..."), a wish ("may it never fail"), a purpose ("so
    that we may") or a permission ("may I")."""
    if t.text == "May" and t.i:
        return False
    v = t.head
    subj = [c for c in v.children if c.dep_ in {"nsubj", "nsubjpass", "expl"}]
    if subj and subj[0].i > t.i:
        return False
    opener = {c.lower_ for c in v.children if c.dep_ in {"mark", "advmod"} and c.i < t.i}
    if opener & {"though", "although", "while", "however", "whatever"}:
        return False
    before = doc[: t.i].text.lower()
    if re.search(
        r"\b(?:so|in order) that\b[^,;]*$|\b(?:however|whatever|whoever|whichever)\b[^,;]*$", before
    ):
        return False
    if re.search(r"\b(?:pray|grant|hope|wish) that\b[^,;]*$", before):
        return False
    return not re.search(r"^[^.;]*[,;] (?:but|yet)\b", doc[t.i + 1 :].text)


def soft_words(doc) -> int:
    """Number of softening words (a phrase is one) in a parsed sentence, by the
    decisions of 2026-12-08 in ``labelling_brief.md``."""
    s = doc.text
    n = len(_SOFT_PHRASE.findall(s))
    question = s.rstrip("\"') ").endswith("?")
    for t in doc:
        w, nxt = t.lower_, doc[t.i + 1] if t.i + 1 < len(doc) else None
        v = t.head
        if w in _ALWAYS_SOFT:
            n += 1
        elif w == "likely":
            n += 1
        elif w in {"may", "might"} and t.tag_ == "MD":
            n += _may_softens(t, doc)
        elif w == "could" and t.tag_ == "MD":
            # Possibility ("this could be", "it could mean"), not past ability.
            denied = any(c.dep_ == "neg" for c in v.children)
            n += not denied and v.lemma_.lower() in {
                "be",
                "have",
                "mean",
                "suggest",
                "lead",
                "imply",
            }
        elif w == "would" and t.tag_ == "MD":
            n += v.lemma_.lower() in {"argue", "say", "suggest"} and any(
                c.lower_ in {"i", "one"} for c in v.children
            )
        elif t.lemma_.lower() == "seem" and t.pos_ in {"VERB", "AUX"}:
            n += 1
        elif t.lemma_.lower() == "appear" and t.pos_ == "VERB":
            n += any(c.dep_ in {"xcomp", "acomp", "oprd", "ccomp"} for c in t.children)
        elif t.lemma_.lower() in {"suggest", "indicate"} and t.pos_ == "VERB":
            n += any(c.dep_ in {"ccomp", "dobj"} for c in t.children) and t.tag_ != "VB"
        elif t.lemma_.lower() == "tend" and t.pos_ == "VERB":
            n += any(c.dep_ == "xcomp" for c in t.children)
        elif t.lemma_.lower() in {"suppose", "guess", "suspect", "assume", "think"}:
            n += t.tag_ == "VBP" and any(c.lower_ == "i" for c in t.children)
        elif w == "possible" and t.pos_ == "ADJ":
            n += any(c.lower_ == "it" for c in v.children) and "as possible" not in s
        elif w in _ROUGH and nxt is not None:
            num = (
                nxt.pos_ == "NUM"
                or nxt.lower_ in _QUANTITY
                or (nxt.lower_ == "a" and t.i + 2 < len(doc) and doc[t.i + 2].lower_ in _QUANTITY)
            )
            n += bool(num) and not (w == "some" and nxt.pos_ != "NUM")
        elif w in _LIMITS and t.pos_ == "ADV":
            # Limits a general claim: a finite verb in the present or perfect.
            tags = {v.tag_} | {c.tag_ for c in v.children if c.dep_ in {"aux", "auxpass"}}
            order = v.tag_ == "VB" and not tags & {"MD", "VBZ", "VBP"}
            n += bool(tags & {"VBZ", "VBP"}) and not question and not order
        elif w in _DEGREE and nxt is not None:
            n += nxt.pos_ in {"ADJ", "ADV"} and nxt.lower_ != "than" and t.dep_ == "advmod"
    return n


def filler_hedge_cluster_rate(text: str) -> float | None:
    """Of the sentences with a softening word, the share with two or more. None
    below 5 such sentences. "Could" softens only where it means possibility
    ("this could be"); "it might perhaps" holds two."""
    counts = [n for para in paper(text).docs for d in para if (n := soft_words(d))]
    return sum(n >= 2 for n in counts) / len(counts) if len(counts) >= 5 else None


# -- repetition and vocabulary ----------------------------------------------

STRETCH = 250


def _plain(w: str) -> str:
    return re.sub(r"'s?$", "", w.lower())


def _stream(text: str) -> list[str]:
    """Every word with a letter in it, in order, lower case."""
    return [w.lower() for s in paper(text).sentences for w in words(s) if re.search(r"[^\W\d_]", w)]


def _content_stream(text: str) -> list[str | None]:
    """The words of the paper in order; None in place of a word that is not a
    content word of 4 or more letters."""
    out: list[str | None] = []
    for para in paper(text).docs:
        for doc in para:
            content = {i for t in doc if is_content(t) for i in range(t.idx, t.idx + len(t.text))}
            for m in WORD.finditer(doc.text):
                w = _plain(m.group())
                if not re.search(r"[^\W\d_]", w):
                    continue
                long = sum(c.isalpha() for c in w) >= 4
                out.append(w if long and any(i in content for i in range(*m.span())) else None)
    return out


def _stretches(n: int) -> list[tuple[int, int]]:
    if n < STRETCH:
        return [(0, n)]
    return [(i, i + STRETCH) for i in range(n - STRETCH + 1)]


def stretch_gap_spread(seq: list[str | None]) -> float | None:
    """SD / mean of one stretch's scaled gaps; None below 5 repeated words."""
    at: dict[str, list[int]] = {}
    for i, w in enumerate(seq):
        if w is not None:
            at.setdefault(w, []).append(i)
    repeated = [p for p in at.values() if len(p) >= 2]
    if len(repeated) < 5:
        return None
    gaps = [(b - a) * len(p) / len(seq) for p in repeated for a, b in zip(p, p[1:], strict=False)]
    mean = sum(gaps) / len(gaps)
    return math.sqrt(sum((g - mean) ** 2 for g in gaps) / len(gaps)) / mean


def repetition_gap_entropy(text: str) -> float | None:
    """In each 250-word stretch, for content words of 4 or more letters used
    twice or more, each gap between neighbouring uses divided by that word's
    average spacing (stretch length / uses); SD / mean of all of them together;
    averaged over every stretch with at least 5 repeated words (Altmann,
    Pierrehumbert & Motter 2009). About 1 at random, more when bunched.

    A word is its written form without a possessive "'s", not its dictionary
    form. A paper of 101 to 249 words is one stretch, as for
    ``vocabulary_introduction_rate``; None at 100 or fewer."""
    seq = _content_stream(text)
    if len(seq) <= 100:
        return None
    vals = [v for a, b in _stretches(len(seq)) if (v := stretch_gap_spread(seq[a:b])) is not None]
    return sum(vals) / len(vals) if vals else None


def vocabulary_introduction_rate(text: str) -> float | None:
    """In each 250-word stretch, at each tenth, the share of the stretch's
    different words that have been used by then; mean of the ten (the last is
    always 1); averaged over every start point. High = the vocabulary arrives
    early. 101 to 249 words: the whole paper, tenths rounded to the nearest
    word. None at 100 or fewer (Youmans 1991). Words as written, lower case."""
    toks = _stream(text)
    if len(toks) <= 100:
        return None
    vals = []
    for a, b in _stretches(len(toks)):
        seen: set[str] = set()
        first = []
        for i in range(a, b):
            if toks[i] not in seen:
                seen.add(toks[i])
                first.append(i - a)
        n = b - a
        cuts = [math.floor(k * n / 10 + 0.5) for k in range(1, 11)]
        vals.append(sum(sum(f < c for f in first) for c in cuts) / (10 * len(first)))
    return sum(vals) / len(vals)


def burstiness(text: str) -> float | None:
    """Standard deviation of words per sentence (over the paper's own sentences,
    not a sample estimate) divided by the mean. None below 5 sentences."""
    n = [len(words(s)) for s in paper(text).sentences]
    return float(np.std(n) / np.mean(n)) if len(n) >= 5 else None


_COMMON_FILE = Path(__file__).resolve().parents[2] / "original/data/common_words_en_v1.json"


@lru_cache(maxsize=1)
def _common() -> frozenset[str]:
    return frozenset(w.lower() for w in json.loads(_COMMON_FILE.read_text())["words"])


def is_common(word: str) -> bool:
    w = word.lower()
    if w in _common():
        return True
    base = {"won't": "will", "can't": "can", "shan't": "shall", "ain't": "be"}.get(w)
    base = base or re.sub(r"(?:n't|'(?:s|d|ll|re|ve|m)?)$", "", w)
    return base in _common()


def perplexity_proxy(text: str) -> float | None:
    """Share of letter-only words outside the committed common-word list.

    Left out: numbers, lower-case roman numerals ("xvi"), and names, read as
    any word with a capital inside a sentence (not the first word, not the
    first after an opening quotation mark or a colon, not "I"). The first word
    of a sentence is always counted. The parts of a hyphenated word are judged
    one by one. A word with 's, 'd, 'll, n't ... is common if its base is."""
    seen = rare = 0
    for s in paper(text).sentences:
        for m in re.finditer(r"(?<![\w])[^\W\d_]+(?:'[^\W\d_]+)*(?!\w)", s):
            w, before = m.group(), s[: m.start()]
            opens = not re.search(r"\w", before) or re.search(r"[\"':(]\s*$", before)
            if w[0].isupper() and not opens and not re.fullmatch(r"I(?:'\w+)?", w):
                continue
            if (
                len(w) > 1
                and re.fullmatch(r"(?:x{0,3})(?:ix|iv|v?i{0,3})", w)
                and w not in _common()
            ):
                continue
            seen += 1
            rare += not is_common(w)
    return rare / seen if seen else None


def transition_predictability(text: str) -> float | None:
    """Mean cosine similarity of the counts of content words (dictionary forms)
    of neighbouring paragraphs. None below 3 paragraphs that hold a content
    word."""
    bags = [
        Counter(base_form(t) for d in para for t in d if is_content(t)) for para in paper(text).docs
    ]
    bags = [b for b in bags if b]
    if len(bags) < 3:
        return None

    def cos(a: Counter, b: Counter) -> float:
        dot = sum(n * b[w] for w, n in a.items())
        return dot / math.sqrt(sum(n * n for n in a.values()) * sum(n * n for n in b.values()))

    vals = [cos(a, b) for a, b in zip(bags, bags[1:], strict=False)]
    return sum(vals) / len(vals)


_HABITS = (
    paraphrase_density,
    signal_verb_entropy,
    citation_position_pref,
    citation_density_cv,
    signal_verb_assertiveness,
    source_loyalty_index,
    block_quote_rate,
    ibid_usage_rate,
    filler_hedge_cluster_rate,
    repetition_gap_entropy,
    burstiness,
    perplexity_proxy,
    transition_predictability,
    vocabulary_introduction_rate,
)
# The settled definitions fix the unit of each of these.
REFERENCES: dict = {fn.__name__: {"fn": fn, "same_units": True} for fn in _HABITS}
