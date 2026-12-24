"""
features/tier16.py — Tier 16: Citation Fingerprint

Eight features derived from *how* a student uses citations — arguably the most
unconscious dimension of academic writing.  Students do not think about whether
they always use "argues" vs. rotating verbs, or whether they habitually block-
quote vs. paraphrase.  These habits are deeply stable and extremely hard to
replicate when ghostwriting.

Why this matters
----------------
AI ghostwriters replicate vocabulary range and argument structure (Tiers 1-9)
but have no access to the student's citation personality:
  - They use a small, predictable set of signal verbs (low entropy)
  - They have no "source loyalty" — no go-to authors the student has read
    all semester
  - They default to end-of-sentence citation placement (assertive style)
  - They avoid ibid. (no footnote habit)
  - They rarely block-quote (no feel for the student's quote-density habit)

Features
--------
signal_verb_entropy         Diversity of signal verbs used (bits).
                            AI ≈ 0.5–1.0 bits; humans typically 1.5–3.5 bits.
signal_verb_assertiveness   Mean assertiveness of signal verbs [0, 1].
                            Assertive writers ("demonstrates", "proves") → high.
                            Hedgers ("suggests", "implies") → low.
source_loyalty_index        Repeat-author fraction.  Students who return to the
                            same 3–4 authors score high (0.6+); AI spreads thin.
block_quote_rate            Block-quote words per 1000 prose words.
                            Habitual: some students never block-quote; others do
                            it in every paper.
citation_density_cv         Coefficient of variation of citations per paragraph.
                            High CV = clustered (heavy intro, sparse body).
ibid_usage_rate             ibid. + op. cit. / total citations.
                            Footnote-style students develop strong habits.
citation_position_pref      Mean relative position of citation within sentence.
                            0 = always at start (authority-led),
                            1 = always at end (assertive / post-argument).
paraphrase_density          Paraphrase-attribution phrases per 100 prose words.
                            High = student integrates sources by summary rather
                            than direct quote.

All outputs are in [0, 1] (normalisation via NORM_BOUNDS in constants.py).

The list above is the default measurement. Under FEATURE_SET=3 the same eight
codes read other things, each explained at its function: for example
signal_verb_entropy is the share of different verbs in five drawn at random,
and citation_position_pref is 1 when the source is named in the sentence.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field

from . import feature_flags as _ff
from .preprocess import _BACKMATTER_HEADING, CitationData, _indent_blocks
from .quotes import quote_spans
from .rarefaction import expected_different_share
from .text_rules import (
    _OPENS_A_SENTENCE,
    ABBREVIATIONS,
    LETTER,
    UPPER,
    is_heading_block,
    split_sentences,
)

# ══════════════════════════════════════════════════════════════════════════════
# FEATURE_SET=3: one citation finder for all eight habits
# ══════════════════════════════════════════════════════════════════════════════
#
# Under v1 and FEATURE_SET=2 every value above is byte-for-byte what it was.
# Under FEATURE_SET=3 the habits are read from the paper's body text
# (``CitationData.body``, and ``CitationData.full_text`` for notes and the
# list of sources), which ``preprocess.preprocess`` must attach under
# FEATURE_SET=3. Without them the v1 values are kept.
#
# What counts as one citation (Swales 1990, integral vs non-integral):
#   narrative      a signal phrase naming its source: a reporting verb, any
#                  tense ("Smith argues/argued that", "As Lee notes,",
#                  "Garcia and Lee (2019) found that"), "according to Smith",
#                  "in the words of Smith", "Following Smith,". The subject
#                  must be a name or a source noun (study, author, Scripture),
#                  never "it", "this" or "he" (a pronoun names no source; its
#                  verb still counts as a citing verb when it clearly stands for
#                  one, as in "the site claims": _Antecedents); and when the paper has a list of
#                  sources or notes, the name must be an author there (so a
#                  character, "Candy explains that", is not a source, even
#                  when the character is in the book's title).
#   parenthetical  APA "(Smith, 2019, p. 4)", MLA "(Smith 45)" or
#                  "(Smith, Short Title 45)", "(Smith)" when Smith is in the
#                  list of sources, a title from that list ("Later Bells" 3),
#                  scripture "(John 3:16)", "(Ibid., 45)", and a page alone,
#                  "(45)", closing a clause or following a quotation: MLA drops
#                  the name once the source is clear, so the page belongs to
#                  the source last named. Each ";"-separated part counts.
#   scripture      a verse named in the sentence, "Romans 5:8 says".
#   note number    a footnote number ("text.12", "text¹²", "[12]") that is part
#                  of a numbering running 1, 2, 3 ... through the paper, or a
#                  bracketed number of the paper's notes or list, so
#                  "Psalm 23" or "COVID-19" is never a note.
# A sentence points to the same source once, however many markers it has:
# "Smith argues ... (45)" is one citation, named in the sentence (integral).
# Naming an author with neither a reporting verb nor a marker is a mention.

#: Reporting verbs by dictionary form and how the writer presents the claim:
#: 1.0 factive, as true ("shows", "acknowledges"); 0.5 as the source's own
#: statement ("argues", "says"); 0.0 tentative, as a guess ("suggests").
#: Thompson and Ye (1991) and Hyland (2002); levels as decided on 2026-12-18
#: (definition registry, signal_verb_assertiveness). The verbs those lists do
#: not name follow the nearest one: admit, concede, recognize as acknowledge;
#: note, stress, add, reply, warn as state; assume, suspect as believe.
_FACTIVE = (
    "show demonstrate prove establish find reveal confirm point acknowledge admit concede "
    "recognize recognise"
).split()
_ATTRIBUTED = (
    "argue claim maintain contend state say write explain describe observe report conclude "
    "insist assert emphasize emphasise stress highlight note remark comment mention declare "
    "affirm add reply respond warn tell"
).split()
_TENTATIVE = (
    "suggest propose believe think imply hint speculate hypothesize hypothesise assume suppose "
    "suspect posit doubt"
).split()
REPORTING_VERB_SCALE: dict[str, float] = {
    **dict.fromkeys(_FACTIVE, 1.0),
    **dict.fromkeys(_ATTRIBUTED, 0.5),
    **dict.fromkeys(_TENTATIVE, 0.0),
}
_IRREGULAR = {
    "show": ("showed", "shown"),
    "prove": ("proved", "proven"),
    "find": ("found",),
    "say": ("said",),
    "write": ("wrote", "written", "writing"),
    "think": ("thought",),
    "admit": ("admitted", "admitting"),
    "tell": ("told",),
}


def _verb_forms() -> dict[str, str]:
    """Every written form of the reporting verbs -> dictionary form."""
    out: dict[str, str] = {}
    for lemma in REPORTING_VERB_SCALE:
        if lemma.endswith("y") and lemma[-2] not in "aeiou":  # imply
            forms = [lemma, lemma[:-1] + "ies", lemma[:-1] + "ied", lemma + "ing"]
        elif lemma.endswith("e"):
            forms = [lemma, lemma + "s", lemma + "d", lemma[:-1] + "ing"]
        else:
            es = "es" if lemma.endswith(("s", "sh", "ch")) else "s"
            forms = [lemma, lemma + es, lemma + "ed", lemma + "ing"]
        for form in (*forms, *_IRREGULAR.get(lemma, ())):
            out[form] = lemma
    return out


_VERB_FORMS = _verb_forms()
_FORM_ALTERNATION = "|".join(sorted(_VERB_FORMS, key=len, reverse=True))
#: Every written form of those verbs, for a quick check before parsing.
_REPORTING_FORMS = re.compile(r"\b(?:" + _FORM_ALTERNATION + r")\b", re.IGNORECASE)
_ATTRIBUTION_CUE = re.compile(
    r"\b(?:according\s+to|in\s+the\s+(?:words|view)\s+of)\b|^\s*(?:As|Following)\s+["
    + UPPER
    + r"]|"
    r"\b[Ii]n\s+[" + UPPER + r"][\w'\u2019\-]*['\u2019]s\s+(?:view|words|opinion|account)\b",
    re.IGNORECASE,
)

#: Nouns that name a source when they are the subject of a reporting verb or
#: follow "according to".
SOURCE_NOUNS = frozenset(
    "study studies research report article author authors scholar scholars book bible "
    "scripture scriptures text survey paper historian historians theologian theologians "
    "critic critics writer writers researcher researchers scientist scientists commentator "
    "commentators philosopher philosophers essay journal psalmist apostle gospel epistle".split()
)

#: More of them, common in school papers. Alone they point back ("the site
#: claims", "her letters show"), as "she" does: the verb brings in a source,
#: but no source is named, so the sentence is no citation of its own. With a
#: name ("the website Green Classroom") or introduced as new ("one website
#: says", "our textbook says") they are cited like the nouns above.
_POINTING_NOUNS = frozenset(
    "website websites webpage blog textbook magazine newspaper encyclopedia documentary video "
    "podcast letter letters diary journal entry chapter passage verse".split()
)
#: "Site" is a website only in a paper that speaks of one.
_WEB_TALK = re.compile(r"\bweb\s?(?:site|page)s?\b|\bonline\b|\w\.(?:com|org|net|edu|gov)\b", re.I)
#: People cited for what they know, when a bracket or note says who they are:
#: "One physician has argued ... (Lee, 2017)".
_EXPERT_NOUN = re.compile(
    r"(?:\w{3,}(?:ist|ists|ian|ians)|physicians?|doctors?|experts?|professors?|engineers?|"
    r"lawyers?|analysts?|reporters?|editors?|observers?)$"
)
#: The writer's own circle: "my uncle Pete said" cites nobody.
_OWN_CIRCLE = frozenset({"my", "our"})

_BIBLE_BOOKS = (
    "Genesis|Gen|Exodus|Exod|Ex|Leviticus|Lev|Numbers|Num|Deuteronomy|Deut|Joshua|Josh|"
    "Judges|Judg|Ruth|Samuel|Sam|Kings|Kgs|Chronicles|Chron|Chr|Ezra|Nehemiah|Neh|Esther|"
    "Esth|Job|Psalms|Psalm|Pss|Ps|Proverbs|Prov|Ecclesiastes|Eccl|Song of Songs|Song|Isaiah|"
    "Isa|Jeremiah|Jer|Lamentations|Lam|Ezekiel|Ezek|Daniel|Dan|Hosea|Hos|Joel|Amos|"
    "Obadiah|Obad|Jonah|Micah|Mic|Nahum|Nah|Habakkuk|Hab|Zephaniah|Zeph|Haggai|Hag|"
    "Zechariah|Zech|Malachi|Mal|Matthew|Matt|Mt|Mark|Mk|Luke|Lk|John|Jn|Acts|Romans|Rom|"
    "Corinthians|Cor|Galatians|Gal|Ephesians|Eph|Philippians|Phil|Colossians|Col|"
    "Thessalonians|Thess|Timothy|Tim|Titus|Philemon|Phlm|Hebrews|Heb|James|Jas|Peter|"
    "Pet|Jude|Revelation|Rev"
)
_SCRIPTURE_PART = re.compile(
    r"(?:[1-3]\s?)?(?:" + _BIBLE_BOOKS + r")\.?\s+\d+:\d+(?:[-\u2013]\d+)?"
    r"(?:,\s*\d+(?:[-\u2013]\d+)?)*(?:,?\s+[A-Z]{2,5}\b)?"  # "Luke 10:29, KJV"
)
#: Chapter and verse alone, "(10:34-35)", in a paper that cites the Bible.
_VERSE_ONLY_PART = re.compile(r"\d{1,3}:\d{1,3}(?:[-\u2013]\d{1,3})?(?:,\s*\d{1,3})*")
_CAP_WORD = "[" + UPPER + "][" + LETTER + r"'\u2019\-]+"
_NAME = (
    r"(?:(?:de|del|della|di|da|du|la|le|van|von|der|den|el|al|bin|ibn)\s+)*"
    + _CAP_WORD
    + r"(?:\s+"
    + _CAP_WORD
    + r")?"
)
#: An organisation or a title used as an author: "Department of Farm Education".
_LONG_NAME = _CAP_WORD + r"(?:\s+(?:(?:of|for|the|and|on|in|to|a)\s+)*" + _CAP_WORD + r"){1,7}"
_AUTHORS = (
    r"(?:" + _NAME + r"(?:,\s+" + _NAME + r")*(?:,?\s+(?:and|&)\s+" + _NAME + r"|,?\s+et\s+al\.?)?"
    r"|" + _LONG_NAME + r")"
)
_PAGE_RANGE = r"\d{1,4}[a-z]?(?:[-\u2013]\d{1,4}[a-z]?)?"
_PAGE_LIST = _PAGE_RANGE + r"(?:,\s*" + _PAGE_RANGE + r")*"
_LOCATOR = r"(?:pp?\.|pgs?\.|paras?\.|par\.|ch\.|chapter|lines?|ll?\.)"
_YEAR = r"(?:1[5-9]|20)\d\d[a-z]?"
_APA_PART = re.compile(
    r"(?P<name>" + _AUTHORS + r"),?\s+(?:" + _YEAR + r"|n\.\s?d\.)"
    r"(?:[,:]\s*" + _LOCATOR + r"?\s*" + _PAGE_LIST + r")?"
)
_MLA_PART = re.compile(
    r"(?P<name>" + _AUTHORS + r")(?:,\s*[^,\d][^,]{0,60}?)?,?\s+" + _LOCATOR + r"?\s*" + _PAGE_LIST
)
_TITLE_PART = re.compile(
    r"[\"\u201c](?P<title>[^\"\u201c\u201d]{2,80}?),?[\"\u201d],?(?:\s+"
    + _LOCATOR
    + r"?\s*"
    + _PAGE_LIST
    + r")?"
)
#: A page, line or chapter alone; a four-digit number needs its "p.".
_PAGE_PART = re.compile(
    _LOCATOR + r"\s*" + _PAGE_LIST + r"|\d{1,3}[a-z]?(?:[-\u2013]\d{1,3}[a-z]?)?(?:,\s*\d{1,3})*"
)
#: The year of a source the sentence names: "Vance (2015)", "(2015, p. 9)".
_YEAR_PART = re.compile(_YEAR + r"(?:,\s*" + _LOCATOR + r"?\s*" + _PAGE_LIST + r")?")
#: Act, scene and line of a play: "(3.1.56-60)", "(Hamlet 3.1.56)".
_PLAY_PART = re.compile(
    r"(?:(?P<name>" + _NAME + r"),?\s+)?(?:\d{1,2}\.\d{1,2}|[IVXivx]{1,4}\.[IVXivx]{1,4})"
    r"\.\d{1,4}(?:[-\u2013]\d{1,4})?"
)
_BARE_NAME_PART = re.compile(r"(?P<name>" + _NAME + r")(?:\s+et\s+al\.?)?")
#: A web address, "(www.zoofacts.org/tigers)": MLA's way to cite a page with
#: no author. A file name is not one.
_WEB_PART = re.compile(
    r"(?:https?://)?(?:www\.)?(?P<site>[\w\-]+(?:\.[\w\-]+)*"
    r"\.(?!(?:txt|pdf|docx?|jpe?g|png|gif|mp[34]|csv|xlsx?|pptx?|exe|zip|js|py|html?)\b)[a-z]{2,})"
    r"(?:/\S*)?",
    re.IGNORECASE,
)
_IBID_PART = re.compile(r"(?:ibid|idem|op\.\s*cit|loc\.\s*cit)\b", re.IGNORECASE)
_PAREN_LEAD = re.compile(r"^(?:see(?:\s+also)?|cf\.|e\.g\.,?|qtd\.\s+in|quoted\s+in)\s+", re.I)
#: Capitalised words before a number that are not authors.
_NOT_AUTHORS = frozenset(
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep sept oct nov dec chapter ch figure fig table page "
    "vol volume part section appendix question step room route article act number no "
    "book line lines verse verses footnote note notes item phase level grade class "
    "unit lesson week day year".split()
)
#: What may hold a citation: a round bracket, or a square one that opens with a
#: name and holds a number, "[Hanley 88]" ("[12]" is a note, "[sic]" neither).
_PAREN = re.compile(r"\(([^()]{1,150})\)|\[((?=[" + UPPER + r"][^\[\]]*\d)[^\[\]()]{1,150})\]")
_QUOTE_RUN = re.compile('["\u201c]([^"\u201c\u201d]{1,600})["\u201d]')
_CANDIDATE_MARKER = re.compile(
    r"(?<=[a-zA-Z.,;:!?\"\u2019\u201d)])(?<!\d[.,:;])(\d{1,3})(?=[\s,.;:)]|$)"
    r"|\[(\d{1,3})\]"
    r"|([¹²³⁰⁴-⁹]+)",
    re.MULTILINE,
)
_MARKER_AFTER_YEAR = re.compile(r"(?<=\b\d{4}[.,])\d{1,3}(?=\s|$)")
_SUPERSCRIPT_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_NOTE_LINE = re.compile(
    r"^[ \t]*(?:\[(\d{1,3})\]|(\d{1,3})[.)]?|([¹²³⁰⁴-⁹]+))[ \t]+(\S.*)$",
    re.MULTILINE,
)
_NOTE_SHAPE = re.compile(
    r"\b1[5-9]\d\d\b|\b20[0-4]\d\b|\b(?:pp?|pgs?)\.\s*\d|\b(?:ibid|idem)\b|\bop\.\s*cit|\bloc\.\s*cit|"
    r"\bed\.|\beds\.|\btrans\.|[A-Za-z.)],\s*\d{1,4}(?:[-\u2013]\d{1,4})?\.?\s*$",
    re.IGNORECASE,
)
_SPEECH_BEFORE_QUOTE = re.compile(r"[:]\s*$")
_WORDS = re.compile("[" + LETTER + r"]+(?:['\u2019][" + LETTER + r"]+)*")
#: A paragraph shorter than this is a heading or a one-line label, not a
#: paragraph citations could be spread over (citation_density_cv).
V3_MIN_PARAGRAPH_WORDS = 15
#: Fewest occurrences each FEATURE_SET=3 habit is read from; below them the
#: habit returns its neutral value and needs the opportunity mask.
V3_MIN_SIGNAL_VERBS = 5
V3_MIN_CITATIONS = 3
V3_MIN_NOTES = 3
V3_MIN_DENSITY_PARAGRAPHS = 3


#: What a bracket or note looks like (approved families, 2026-12-18): a page
#: alone counts with author-page (MLA), or with author-date when it has "p."
#: and the paper cites by date (APA); Ibid. counts with the notes.
AUTHOR_DATE = "author-date"
AUTHOR_PAGE = "author-page"
NOTE = "note"
SCRIPTURE = "scripture"


@dataclass
class Citation:
    """One citation event in the body."""

    kind: str  # "narrative", "parenthetical", "scripture", "note", "ibid"
    author: str | None  # lower-cased surname (or "bible"), None if unknown
    verb: str | None  # reporting-verb lemma
    named: bool  # the source is part of the sentence (Swales' integral)
    paragraph: int | None  # index among counted paragraphs, None if not counted
    sentence: int  # sentence number in the body
    format: str | None = None  # family of its bracket or note, None without one
    denied: bool = False  # "did not show"

    @property
    def position(self) -> float:
        """1.0 named in the sentence, 0.0 only in a bracket or note."""
        return 1.0 if self.named else 0.0

    @property
    def strength(self) -> float:
        """Its verb on ``REPORTING_VERB_SCALE``; a denied fact is no fact."""
        return _level(self.verb, self.denied) if self.verb else 0.5


def _level(verb: str, denied: bool) -> float:
    value = REPORTING_VERB_SCALE[verb]
    return min(value, 0.5) if denied else value


@dataclass
class CitationsV3:
    """Everything the eight habits read under FEATURE_SET=3."""

    citations: list[Citation] = field(default_factory=list)
    credited_sentences: int = 0  # sentences that credit a source
    paraphrase_sentences: int = 0  # ... and quote none of its words
    paragraphs_counted: int = 0
    notes: int = 0
    ibid_notes: int = 0
    block_quote_words: int = 0  # the quotations' own citations left out
    #: Words of those citations inside ``preprocess``'s count of block-quote
    #: words (indented blocks), which block_quote_rate leaves out as well.
    block_citation_words: int = 0
    #: {family: brackets, notes and verses}, every marker, also a second one in
    #: a sentence; a signal phrase alone has none (citation_style_consistency).
    formats: Counter = field(default_factory=Counter)
    #: (verb, denied) for reporting verbs that bring in a source without a
    #: citation of their own: "the site claims", "she argues", a second verb in
    #: a sentence.
    other_verbs: list[tuple[str, bool]] = field(default_factory=list)

    @property
    def signal_verbs(self) -> list[str]:
        return [c.verb for c in self.citations if c.verb] + [v for v, _ in self.other_verbs]

    @property
    def verb_levels(self) -> list[float]:
        """The strength of each of ``signal_verbs``."""
        return [c.strength for c in self.citations if c.verb] + [
            _level(verb, denied) for verb, denied in self.other_verbs
        ]

    @property
    def named_authors(self) -> list[str]:
        return [c.author for c in self.citations if c.author]


_NLP: object | None = None


def _nlp():
    """The shared spaCy pipeline without NER (lemmas and dependencies are
    needed), or None when spaCy is unavailable."""
    global _NLP
    if _NLP is None:
        try:
            from .spacy_model import load_view

            _NLP = load_view(disable=("ner",))
        except (ImportError, OSError):  # pragma: no cover - spaCy missing
            _NLP = "unavailable"
    return None if _NLP == "unavailable" else _NLP


def _surname(name: str) -> str:
    name = re.sub(r"['\u2019]s$", "", name.strip())
    return name.split()[-1].lower() if name.split() else name.lower()


def _source_list(full_text: str) -> tuple[set[str], list[tuple[int | None, str]]]:
    """Capitalised words of the list of sources (everything after a
    bibliography or notes heading) and the paper's notes as (number, text).
    A note is a line that starts with a note number and reads like a
    reference (a year, "p.", "ed.", "Ibid."), at most 80 words."""
    names: set[str] = set()
    m = _BACKMATTER_HEADING.search(full_text)
    if m:
        names.update(w.lower() for w in re.findall(r"\b" + _CAP_WORD, full_text[m.end() :]))
    notes: list[tuple[int | None, str]] = []
    for nm in _NOTE_LINE.finditer(full_text):
        rest = nm.group(4)
        if not _NOTE_SHAPE.search(rest) or len(rest.split()) > 80:
            continue
        num = nm.group(1) or nm.group(2) or (nm.group(3) or "").translate(_SUPERSCRIPT_DIGITS)
        notes.append((int(num) if num.isdigit() else None, rest))
        names.update(w.lower() for w in re.findall(r"\b" + _CAP_WORD, rest))
    return names, notes


def _note_authors(notes: list[tuple[int | None, str]]) -> dict[int, str | None]:
    """Note number -> surname of its source (Chicago: "First Last, Title" or
    "Last, Short Title", the first author of two); an Ibid. note takes the
    previous note's source."""
    out: dict[int, str | None] = {}
    prev: str | None = None
    for num, rest in notes:
        rest = _PAREN_LEAD.sub("", rest.strip())
        if _IBID_PART.match(rest):
            author = prev
        else:
            head = re.split(r",|\s+(?:and|&)\s+", rest, maxsplit=1)[0]
            # A letter (Chicago): "Abigail Thorne to Ruth Thorne, 3 May 1839".
            head = re.sub(r"\s+to\s+[" + UPPER + r"].*$", "", head)
            caps = re.findall(_CAP_WORD, head)
            author = caps[-1].lower() if caps and len(head.split()) <= 4 else None
            if author in {"the", "this", "these", "a", "an"}:
                author = None  # "The same idea, ..." explains, it names no source
        if num is not None:
            out[num] = author
        prev = author
    return out


def _note_markers(body: str, numbers: frozenset[int] = frozenset()) -> list[tuple[int, int, int]]:
    """Footnote numbers in the body as (start, end, number): candidates that
    continue a numbering 1, 2, 3 ... (a skipped number or a restart at 1 is
    allowed). If fewer than two candidates, or under half of them, fit such a
    numbering, none is a note: the digits belong to the prose. ``numbers`` are
    the numbers of the paper's notes and numbered sources: "[3]" with one of
    them is always a marker, and a single note counts when it is one."""
    cands = []
    bracketed = []
    for m in _CANDIDATE_MARKER.finditer(body):
        digits = m.group(1) or m.group(2) or (m.group(3) or "").translate(_SUPERSCRIPT_DIGITS)
        if not body[body.rfind("\n", 0, m.start()) + 1 : m.start()].strip():
            continue  # it opens a line: the note itself, not a mark in the text
        if digits.isdigit():
            found = (m.start(), m.end(), int(digits))
            (bracketed if m.group(2) and int(digits) in numbers else cands).append(found)
    kept = []
    expected = 1
    # "in 1826.1": a note number after a year, read only when it is a known note.
    for m in _MARKER_AFTER_YEAR.finditer(body):
        if int(m.group()) in numbers:
            cands.append((m.start(), m.end(), int(m.group())))
    cands.sort()
    for a, b, n in cands:
        if n == 1 or expected <= n <= expected + 2:
            kept.append((a, b, n))
            expected = n + 1
    known = bool(kept) and all(n in numbers for *_, n in kept)
    if (len(kept) < 2 and not known) or len(kept) < 0.5 * len(cands):
        kept = []
    return sorted(kept + bracketed)


@dataclass
class _Sources:
    """The sources a paper lists or cites."""

    authors: dict[str, str] = field(default_factory=dict)  # name in text -> source
    titles: dict[str, str] = field(default_factory=dict)  # lower-cased title -> source
    numbers: dict[int, str | None] = field(default_factory=dict)  # numbered list
    pairs: set[tuple[str, str]] = field(default_factory=set)  # (first author, co-author)
    words: set[str] = field(default_factory=set)  # every capitalised word of the list
    whole: dict[str, str] = field(default_factory=dict)  # last word -> an organisation's name
    listed: bool = False  # has a list of sources or notes: other names are not sources
    web: bool = False  # the paper speaks of websites: "the site" is one
    works: bool = False  # no list, but the text says which work it is about
    story: bool = False  # ... and it is a novel, play or poem: other names are characters

    @property
    def only(self) -> str | None:
        """The one source of a paper that lists one, or is about one work."""
        found = set(self.authors.values()) | set(self.titles.values())
        return next(iter(found)) if (self.listed or self.works) and len(found) == 1 else None


_ENTRY_NUMBER = re.compile(r"^\W*?(?:\[(\d{1,3})\]|(\d{1,3})[.)])\s+")
_ENTRY_DATE = re.compile(r"^\W*(?:\(?(?:" + _YEAR + r"|n\.\s?d\.)[^)\n]{0,30}\)\W*)?")
_ENTRY_BY = re.compile(
    r"(?P<title>[^.,\n]{3,100}?),?[\"\u201d]?,?\s+by\s+(?P<by>"
    + _CAP_WORD
    + r"(?:\s+"
    + _CAP_WORD
    + r"){0,2})"
)
_TITLE_END = re.compile(r"[.?!,]?[\"\u201d]|[.?!](?=\s|$)|,\s|\s\(")
# Marks around the word on its own line only: \W would run over line ends and
# read a long run of blank lines again from each of them.
_NOTES_HEADING = re.compile(r"^[^\w\n]*(?:end|foot)?notes?[^\w\n]*$", re.IGNORECASE | re.MULTILINE)


def _list_span(text: str) -> tuple[int, int] | None:
    """The paper's list of sources (after its last such heading, up to the
    notes or an appendix), or None. "Sources" alone in the first 40% of the
    text is a section of the paper."""
    from .preprocess import _LIST_OF_SOURCES

    heads = [
        m
        for m in _LIST_OF_SOURCES.finditer(text)
        if m.start() >= 0.4 * len(text) or not re.fullmatch(r"\W*sources?\W*", m.group(0), re.I)
    ]
    if not heads:
        return None
    start = heads[-1].end()
    end = _NOTES_HEADING.search(text, start)
    return start, end.start() if end else len(text)


def _entries(section: str) -> list[str]:
    """The list's entries: blocks between blank lines, else lines, with a
    hanging-indent line joined to its entry."""
    if re.search(r"\S[ \t]*\n[ \t]*\n[ \t]*\S", section):
        return [" ".join(t.split()) for _, t in _line_blocks(section)]
    out: list[str] = []
    for line in section.split("\n"):
        if out and line[:1] in " \t" and line.strip():
            out[-1] += " " + line.strip()
        elif line.strip():
            out.append(line.strip())
    return out


def _add_title(src: _Sources, title: str, key: str) -> None:
    title = " ".join(title.split()).strip(' ,.:;"\u201c\u201d').lower()
    for t in {title, title.split(":")[0].strip()}:
        if len(t) > 3:
            src.titles.setdefault(t, key)


def _listed_sources(
    full_text: str, notes: list[tuple[int | None, str]], authors: dict[int, str | None]
) -> _Sources:
    """Authors and titles of the list of sources and the notes. The author
    comes first in every style: "Smith, John.", "Smith, J., & Lee, K.
    (2019).", "Department of Education.", or the title when there is none."""
    from .preprocess import _CO_AUTHOR, _ENTRY_AUTHORS_END

    src = _Sources()
    span = _list_span(full_text)
    entries = _entries(full_text[span[0] : span[1]]) if span else []
    for entry in entries:
        src.words.update(w.lower() for w in re.findall(r"\b" + _CAP_WORD, entry))
        number = _ENTRY_NUMBER.match(entry)
        body = entry[number.end() :] if number else entry.lstrip("*-\u2022 \t")
        head = _ENTRY_AUTHORS_END.split(body, maxsplit=1)[0]
        name = head.split(",")[0].strip(" .")
        key = None
        # '"Later Bells" by Leo Castillo, ...': the title first, in many school lists.
        by = _ENTRY_BY.match(body)
        if by:
            key = _surname(by.group("by"))
            src.authors.setdefault(key, key)
            _add_title(src, by.group("title"), key)
            continue
        if re.search("[" + UPPER + "]", name) and len(name) > 1:
            key = _surname(name)
            src.authors.setdefault(key, key)
            if " " in name and name[0].isupper():  # "Green Classroom, ...", "Farm Office. ..."
                src.whole[key] = name.lower()
                _add_title(src, name, key)
            if "," in head:
                others = re.findall(
                    r"([" + UPPER + r"][\w'\u2019-]+),\s+(?:[" + UPPER + r"]\.)", head
                )
                for other in (o.lower() for o in [*others, *_CO_AUTHOR.findall(head)]):
                    src.authors.setdefault(other, other)
                    if other != key:
                        src.pairs.add((key, other))
            else:  # an organisation: also known by its capitals
                capitals = "".join(w[0] for w in name.split() if w[0].isupper()).lower()
                if len(capitals) > 1:
                    src.authors.setdefault(capitals, key)
        rest = _ENTRY_DATE.sub("", body[len(head) :])
        title = _TITLE_END.split(rest, maxsplit=1)[0]
        _add_title(src, title, key or title.strip().lower())
        if number:
            src.numbers[int(number.group(1) or number.group(2))] = key
    for author in authors.values():
        if author:
            src.authors.setdefault(author, author)
    for num, rest in notes:
        src.words.update(w.lower() for w in re.findall(r"\b" + _CAP_WORD, rest))
        parts = re.split(r",|\(", rest)
        author = authors.get(num) if num is not None else None
        if author and len(parts) > 1 and len(parts[1].split()) > 1:
            _add_title(src, parts[1], author)
    src.listed = bool(src.authors or src.titles)
    return src


_TITLE_RUN = (
    r"(?:[\"\u201c](?P<quoted>[^\"\u201c\u201d]{2,80}?),?[\"\u201d]"
    r"|(?P<title>" + _CAP_WORD + r"(?:\s+(?:(?:of|for|the|and|on|in|to|a|an|at|from|with)\s+)*"
    + _CAP_WORD
    + r"){0,7}))"
)  # fmt: skip
_STORY_KINDS = "novel|novella|play|short story|story|poem|graphic novel|film|movie"
_WORK_KINDS = _STORY_KINDS + "|book|memoir|autobiography|biography"
_ABOUT_A_WORK = tuple(
    re.compile(p)
    for p in (
        # "Marian Teller's novel The Salt Road"
        r"(?P<by>" + _NAME + r")['\u2019]s\s+(?:[a-z]+\s+){0,2}(?P<kind>" + _WORK_KINDS + r"),?\s+"
        + _TITLE_RUN,
        # "the novel The Salt Road by Marian Teller", "a book I read called ..."
        # (not "the kids play Minecraft")
        r"(?:\b(?:[Tt]he|[Aa]n?|[Tt]his|[Hh]is|[Hh]er|[Tt]heir|[Oo]ur|[Mm]y|[Oo]ne)|['\u2019]s)\s+"
        r"(?:(?!\w+\s+play\b)[\w\-]+\s+){0,2}?(?P<kind>" + _WORK_KINDS + r"),?\s+"
        r"(?:(?:\w+\s+){0,4}?(?:called|titled|entitled|named)\s+)?"
        + _TITLE_RUN + r"(?:,?\s+by\s+(?P<by>" + _NAME + r"))?",
        # "In The Salt Road by Marian Teller, ..."
        r"\b(?:[Ii]n|[Rr]ead)\s+" + _TITLE_RUN + r",?\s+by\s+(?P<by>" + _NAME + r")(?P<kind>)",
    )
)  # fmt: skip


_CRITIC = re.compile(
    r"\b(?:critic|scholar|historian|reviewer|professor|journalist|essayist|biographer|researcher)"
    r"s?,?\s+(?P<name>" + _NAME + r")|\b[Aa]ccording\s+to\s+(?P<to>" + _NAME + r")"
)


def _works_named(src: _Sources, text: str) -> None:
    """The work a paper without a list of sources says it is about, with its
    author when the sentence gives one: the source its pages alone point to.
    In an essay on a novel, a play or a poem that gives bare pages, every
    other name is a character until a bracket, "according to" or a word like
    "critic" says otherwise."""
    for rx in _ABOUT_A_WORK:
        for m in rx.finditer(text):
            title = " ".join((m.group("quoted") or m.group("title")).split()).lower()
            by = m.group("by")
            if title in src.titles or title.split()[0] in _NOT_AUTHORS or "bible" in title:
                continue
            if re.fullmatch(_BIBLE_BOOKS, title, re.IGNORECASE):
                continue
            key = _surname(by) if by else title
            if by:
                src.authors.setdefault(key, key)
            src.titles[title] = key
            src.works = True
            src.story = src.story or bool(re.fullmatch(_STORY_KINDS, m.group("kind")))


def _play_source(src: _Sources, text: str, named: list[str]) -> str:
    """The source every unnamed act.scene.line points to: the play. A critic
    named just before is never it. The play is the one a bracket names, else
    the listed work whose title comes first in the paper."""
    if named:
        return named[0]
    if src.only:
        return src.only
    low = text.lower()
    at = [(low.find(t), key) for t, key in src.titles.items() if t in low]
    return min(at)[1] if at else "the play"


_SMALL_WORDS = frozenset(
    "a an the of and or nor but in on to for at by from with as is are it its not vs per".split()
)


def _headline(quoted: str) -> bool:
    """Quoted words that are a title, not a quotation: two or more words, all
    but the small ones capitalised ("The Road Not Taken", not "So did I")."""
    words = _WORDS.findall(quoted)
    return (
        len(words) >= 2
        and words[0][0].isupper()
        and all(w[0].isupper() for w in words if len(w) > 3 or w.lower() not in _SMALL_WORDS)
    )


def _long_quotes(sentence: str, titles=()) -> list[tuple[int, int]]:
    """Quotations of three or more words that are not titles."""
    return [
        m.span()
        for m in _QUOTE_RUN.finditer(sentence)
        if len(_WORDS.findall(m.group(1))) >= 3
        and not _headline(m.group(1))
        and m.group(1).strip(" ,.?!").lower() not in titles
    ]


def _may_attribute(sentence: str) -> bool:
    """Cheap check before parsing: a reporting-verb form or an attribution cue."""
    return bool(_REPORTING_FORMS.search(sentence) or _ATTRIBUTION_CUE.search(sentence))


#: Nouns a writer uses for the paper in hand: always ("this essay argues"),
#: or only when no source was just cited ("this study found" may point back).
_OWN_PAPER = frozenset({"paper", "essay"})
_OWN_OR_CITED = frozenset({"study", "research", "report", "article", "survey"})


def _writers_own(noun, after_source: bool) -> bool:
    """The noun is the writer's own paper, not a source: "this paper argues",
    "my essay", "the present study" (Hyland 2005 self-mention). "This study"
    right after a cited source is that source."""
    low = noun.lower_
    if low not in _OWN_PAPER | _OWN_OR_CITED:
        return False
    before = {c.lower_ for c in noun.children if c.i < noun.i}
    if before & {"my", "our", "present"}:
        return True
    return "this" in before and (low in _OWN_PAPER or not after_source)


#: Biblical writers and speakers: with a verse in the sentence ("Paul says in
#: Romans 5:8") the source is the Bible, once.
_BIBLE_VOICES = frozenset(
    "paul jesus christ moses david solomon peter john james luke matthew mark isaiah jeremiah "
    "ezekiel daniel hosea amos micah god lord".split()
)
#: People in the writer's own life: "Mrs. Lind said that ..." tells what
#: happened and is not a source unless listed; "Mr. Burke says that ..." is.
_EVERYDAY_TITLES = frozenset({"mr", "mrs", "ms", "miss", "mr.", "mrs.", "ms."})
#: Verbs that also have an everyday object: "Smith wrote a book" and "Lee adds
#: salt" report nothing; "Smith writes that ...", "writes about ..." do.
_NEEDS_CLAUSE = frozenset({"write", "add", "say", "think", "believe", "reply", "respond", "tell"})
_VERSE = re.compile(r"\b" + _SCRIPTURE_PART.pattern)
_SIGNAL_AFTER_NAME = re.compile(
    r"(?:\b(?P<first>" + _CAP_WORD + r")\s+(?:and|&)\s+)?\b(?P<name>" + _CAP_WORD + r")"
    r"(?:\s+et\s+al\.?)?"
    r"(?:\s+(?:also|then|rightly|later|further|\w+ly))?\s+(?P<verb>" + _FORM_ALTERNATION + r")\b"
)


#: Texts of the Bible: with a verse or a Bible writer they are the Bible.
_BIBLE_TEXTS = frozenset({"gospel", "epistle", "psalmist", "psalm", "apostle"})
_NAME_AFTER_NOUN = re.compile(
    r",?\s+(?P<called>(?:\w+\s+){0,3}?(?:called|titled|entitled|named),?\s+)?(?:Dr\.?\s+|Prof\.?\s+)?"
    + _TITLE_RUN
)
_NOUN_NAME_VERB = re.compile(
    r"\b(?P<noun>[a-z]{4,})\s+(?:named\s+|called\s+)?(?:Dr\.?\s+|Prof\.?\s+)?"
    r"(?:" + _CAP_WORD + r"\s+){1,4}(?P<verb>" + _FORM_ALTERNATION + r")\b"
)


#: "Someone like Brown believes", "the hope placed on Kai suggests".
_AFTER_PREPOSITION = re.compile(
    r"\b(?:of|by|upon|on|like|for|with|to|about|in|from|at|than)\s+(?:" + _CAP_WORD + r"\s+){0,2}$"
)


def _name_after(sentence: str, end: int) -> str | None:
    """The name or title that follows the noun ending at ``end``: "the critic
    Helen Marsh", "a scientist named Dr. Imani Cole", "a book I read called
    Sticky Tuesday", 'an article called "Later Bells"'."""
    m = _NAME_AFTER_NOUN.match(sentence, end)
    if m and sentence[end] == "," and not (m.group("quoted") or m.group("called")):
        # "our book, The Road, says", not "according to their website, Google is".
        if sentence[m.end() : m.end() + 1] != ",":
            return None
    return " ".join((m.group("quoted") or m.group("title")).split()) if m else None


#: Pronouns that can stand for a source named just before.
_PRONOUN = re.compile(r"\b(?:he|she|they|it)\b", re.IGNORECASE)
#: Nouns for a person or people: as a subject after the source they are what a
#: later "he", "she" or "they" may mean instead.
_PERSON_NOUN = re.compile(
    r"(?:(?:grand|step|god)?(?:father|mother|son|daughter|parent|child|children)|mom|dad|mum|"
    r"(?:police|fire|congress|sales|chair|spokes|fisher|business|crafts|states|work|wo|gentle)?"
    r"m[ae]n|husband|wife|wives|(?:step)?(?:brother|sister)|uncle|aunt|cousin|nephew|niece|baby|babies|kid|"
    r"boy|girl|lady|ladies|friend|neighbou?r|person|people|teacher|student|pupil|classmate|coach|"
    r"principal|owner|boss|worker|farmer|soldier|sailor|officer|captain|general|king|queen|"
    r"prince|princess|president|governor|mayor|senator|minister|priest|pastor|preacher|"
    r"prophet|disciple|lawyer|judge|doctor|nurse|patient|driver|player|singer|painter|poet|"
    r"builder|baker|miller|shopkeeper|keeper|manager|leader|member|visitor|guest|stranger|"
    r"servant|slave|master|speaker|narrator|character|hero|heroine|protagonist|critic|"
    r"opponent|supporter|follower|colleague|foreman|clerk|reader|voter|citizen|villager|"
    r"immigrant|settler|victim|thief|thieves|witness|expert|teen|teenager|adult|volunteer|"
    r"\w{3,}(?:ist|ian))s?$"
)
#: Parts of a book's or paper's name: "The Tidewater Gazette ... It said".
_PERIODICAL = frozenset(
    "gazette times post tribune journal herald courier news magazine review chronicle globe "
    "observer weekly daily quarterly bulletin encyclopedia dictionary".split()
)
#: Named things that are nobody: "Harwick grew. He argues ..." is not Harwick.
_NOT_A_PERSON = frozenset(
    {"GPE", "LOC", "FAC", "DATE", "EVENT", "WORK_OF_ART", "LANGUAGE", "LAW", "NORP"}
)
#: "He found a job", "she established a school": with a bare object in the past
#: these tell what someone did, not what a source reports.
_DEEDS = frozenset({"find", "establish", "show", "prove", "reveal", "maintain"})
_WRITER_NOUNS = frozenset(
    "author scholar historian theologian critic writer researcher scientist commentator "
    "philosopher psalmist apostle".split()
)


_WRITER_BEFORE_NAME = re.compile(
    r"\b(?:" + "|".join(sorted(_WRITER_NOUNS)) + r"),?\s+(?:(?:named|called)\s+)?"
    r"(?:(?:Dr|Prof)\.?\s+)?(?:" + _CAP_WORD + r"\s+){0,2}$"
)


class _Antecedents:
    """Does "he", "she", "they" or "it" before a citing verb stand for a source?

    The citing-verb habits count verbs whose subject is a source, and "Rowan
    describes a test. She argues ..." has one, though it names no source and so
    is no citation. The pronoun must clearly refer to a source named earlier in
    the same paragraph: the nearest one, with no other person as a subject in
    between. "It" goes with a text (the study, the Gazette, a verse) that is
    the subject just before; "they" with one that is plural, or with a single
    author when no other plural stands between."""

    def __init__(self, src: _Sources, sentences: list, bracketed: list[list[str]], names):
        self.src = src
        self.sentences = sentences  # the paragraph's parses up to this one
        self.bracketed = bracketed  # the authors in each one's (Name, year) brackets
        self.names = names  # sources a paper without a list has cited so far

    def __call__(self, pron, extra: frozenset[str] = frozenset()) -> bool:
        low = pron.lower_
        verb = pron.head
        while verb.dep_ == "conj" and verb.head.i < verb.i:
            verb = verb.head
        # "Quill says that he knew", "the claim he makes": it may be anyone.
        if verb.dep_ in {"ccomp", "relcl", "acl", "pcomp", "csubj"} and verb.head.i < verb.i:
            return False
        if any(c.dep_ == "mark" and c.lower_ in {"if", "unless"} for c in verb.children):
            return False
        if low == "it":
            return self._text(pron)
        names = self.names | extra
        for back, parsed in enumerate(reversed(self.sentences)):
            if back:
                cited = self.bracketed[-1 - back]
            else:
                cited = []
            tokens = [t for t in parsed if back or t.i < pron.i]
            found = self._person(low, tokens, names)
            if found is not None:
                return found
            if cited:  # "Homework helps (Pruitt, 2020). He says ..."
                return True
        return False

    def _source_name(self, tok, names) -> bool:
        low = tok.lower_
        if not tok.text[:1].isupper():
            return False
        if low in self.src.whole:
            return False  # an organisation is no "he"
        if low in self.src.authors or low in names:
            return True
        if _WRITER_BEFORE_NAME.search(tok.doc.text[: tok.idx]):
            return True  # "a scientist named Dr. Imani Cole"
        # Paul, when the sentence gives the verse.
        return low in _BIBLE_VOICES and any(t.text == _READ_AS_VERSE for t in tok.doc)

    def _other(self, tok, names) -> bool:
        """The subject of the sentence is one person who is no source."""
        if tok.dep_ != "nsubj" or tok.head.dep_ != "ROOT" or self._source_name(tok, names):
            return False
        if tok.pos_ == "PROPN":
            return tok.ent_type_ not in _NOT_A_PERSON | {"ORG"}
        return (
            tok.tag_ == "NN"
            and tok.lower_ not in _WRITER_NOUNS
            and _PERSON_NOUN.fullmatch(tok.lower_) is not None
        )

    def _person(self, pron: str, tokens: list, names) -> bool | None:
        """The nearest person before the pronoun: a source (True), someone
        else (False), or nobody in this sentence (None)."""
        plural = pron == "they"
        embedded = False  # a plural subject inside "that ...": "They" is more
        # likely the subject of the whole sentence, when that is plural too
        quoted = _long_quotes(tokens[0].doc.text) if tokens else []
        for tok in reversed(tokens):
            if any(a <= tok.idx < b for a, b in quoted) or tok.text == _READ_AS_VERSE:
                continue
            subject = tok.dep_ in {"nsubj", "nsubjpass"} or (
                tok.dep_ == "appos" and tok.head.dep_ in {"nsubj", "nsubjpass"}
            )
            low, lemma = tok.lower_, tok.lemma_.lower()
            if self._source_name(tok, names):
                if not plural:
                    # "The teacher read Smith to us. She said ...": the teacher.
                    return subject or not any(self._other(t, names) for t in tokens)
                pair = tok.dep_ == "conj" or any(c.dep_ == "conj" for c in tok.children)
                et_al = tok.i + 2 < len(tok.doc) and tok.nbor(1).lower_ == "et"
                return bool(pair or et_al or not embedded)
            if tok.pos_ == "PROPN":
                person = tok.ent_type_ not in _NOT_A_PERSON and tok.dep_ != "compound"
                if person and (subject or (self.src.story and tok.ent_type_ == "PERSON")):
                    if not plural or tok.tag_ == "NNPS":
                        return False
                continue
            if tok.pos_ != "NOUN":
                continue
            many = tok.tag_ == "NNS" or lemma == "people"
            writer = {low, lemma} & (_WRITER_NOUNS if not plural else SOURCE_NOUNS)
            if subject and writer and many == plural and not _writers_own(tok, True):
                dets = {c.lower_ for c in tok.children}
                if dets & (_OWN_CIRCLE | {"no"}):
                    return False
                # "A scientist named Imani Cole says ...", not "A writer may starve".
                named = _name_after(tok.doc.text, tok.idx + len(tok.text))
                return bool(
                    named
                    or tok.head.lower_ in _VERB_FORMS
                    or not dets & {"a", "an", "some", "many", "most", "any", "every"}
                )
            if not plural:
                if subject and not many and _PERSON_NOUN.fullmatch(low):
                    return False
            elif many:
                clause = tok.head
                while clause.dep_ == "conj" and clause.head is not clause:
                    clause = clause.head
                if subject and clause.dep_ == "ROOT":
                    return False
                embedded = True
        return False if embedded and any(t.dep_ == "ROOT" for t in tokens) else None

    def _text(self, pron) -> bool:
        """ "It" is the text that was the subject just before."""
        now = [t for t in self.sentences[-1] if t.i < pron.i]
        before = list(self.sentences[-2]) if len(self.sentences) > 1 else []
        for tokens in (now, before):
            for tok in reversed(tokens):
                if tok.dep_ not in {"nsubj", "nsubjpass"} or tok.head.dep_ not in {"ROOT", "conj"}:
                    continue
                low = tok.lower_
                if low == "it" and tokens is before:
                    return len(self.sentences) > 2 and _Antecedents(
                        self.src, self.sentences[:-1], self.bracketed[:-1], self.names
                    )._text(tok)
                if tok.text == _READ_AS_VERSE or low in self.src.whole:
                    return True
                if tok.pos_ == "PROPN":
                    return low in _PERIODICAL or low in {"bible", "scripture"}
                text = {low, tok.lemma_.lower()} & (SOURCE_NOUNS - _WRITER_NOUNS | _POINTING_NOUNS)
                return bool(text) and tok.tag_ == "NN" and not _writers_own(tok, False)
        return False


def _narratives(
    sentence: str,
    src: _Sources,
    parsed=None,
    after_source: bool = False,
    voices: frozenset[str] = frozenset(),
    bracketed: bool = False,
    quoted_in: bool = False,
    refers: _Antecedents | None = None,
) -> list[tuple[str | None, str | None, bool, bool]]:
    """Signal phrases in one sentence as (author, verb lemma, denied, cites).
    ``cites`` is False for a verb that brings in a source the sentence does
    not name ("the site claims"), or a second verb for a source it did:
    a reporting verb, no citation of its own.
    ``parsed`` is the sentence's spaCy parse when the caller made it already;
    ``after_source`` says the sentence before cited a source; ``voices`` are
    the Bible writers its brackets cite ("Luke writes ... (Luke 10:33)");
    ``bracketed`` says a bracket or note cites a source; ``quoted_in``, that
    the bracket is a "qtd. in"; ``refers`` says what a pronoun stands for."""
    if not _may_attribute(sentence):
        return []
    if parsed is None:
        nlp = _nlp()
        if nlp is None:  # pragma: no cover - spaCy missing
            return []
        parsed = nlp(sentence)
    quoted = _long_quotes(sentence)
    verse = _VERSE.search(sentence) or _READ_AS_VERSE in sentence
    out: list[tuple[str | None, str | None, bool, bool]] = []
    handled: set[int] = set()  # where the verbs read by the parser stand

    def known(name: str) -> str | None:
        """The listed source a full name or title stands for."""
        low = name.lower()
        last = _surname(name)
        return src.titles.get(low) or src.authors.get(last)

    def noun_source(tok) -> tuple[bool, str | None, bool]:
        """(is a source, its author, cites) for a common noun."""
        low = tok.lemma_.lower()
        own = any(c.lower_ in _OWN_CIRCLE for c in tok.children)
        name = _name_after(sentence, tok.idx + len(tok.text))
        is_source = {low, tok.lower_} & SOURCE_NOUNS and not _writers_own(tok, after_source)
        if {low, tok.lower_} & {"bible", "scripture", "scriptures"}:
            return True, "bible", True
        # "Smith's study", "a study by Nolan", "John's gospel"
        owners = [c for c in tok.children if c.dep_ == "poss" and c.pos_ == "PROPN"]
        for prep in (c for c in tok.children if c.dep_ == "prep" and c.lower_ in {"by", "of"}):
            if prep.lower_ == "by" or low in _BIBLE_TEXTS:
                owners += [c for c in prep.children if c.dep_ == "pobj" and c.pos_ == "PROPN"]
        owner = owners[0].text.lower() if owners else None
        if low in _BIBLE_TEXTS and (verse or voices or owner in _BIBLE_VOICES):
            return True, "bible", True
        points = {low, tok.lower_} & _POINTING_NOUNS or (low == "site" and src.web)
        if is_source or points:
            if name and _headline(name) | (" " not in name):
                listed = known(name)
                if listed is None and src.listed:
                    # "On the website Green Classroom, a scientist named Cole
                    # says": the source is the listed one the sentence names.
                    low_sentence = sentence.lower()
                    listed = next((k for t, k in src.titles.items() if t in low_sentence), None)
                return True, listed or _surname(name), True
            if owner in src.authors:
                return True, src.authors[owner], True
            if is_source:
                return True, owner, True
            new = any(c.lower_ in {"a", "an", "one", "another"} for c in tok.children)
            return True, None, new or low == "textbook"
        # "The parent group Connected Kids argues", "reporter Dana Whitfield"
        apposed = any(c.dep_ == "appos" and c.pos_ == "PROPN" for c in tok.children) or (
            tok.dep_ in ("compound", "nmod") and tok.head.pos_ == "PROPN"
        )
        if name and apposed and not own:
            listed = known(name)
            if listed or not (src.listed or src.story):
                return True, listed or _surname(name), True
        if bracketed and not own and _EXPERT_NOUN.match(tok.lower_):
            return True, None, False
        # "The board acknowledged", once "the School Board (2021)" is a source.
        if tok.lower_ in src.whole and any(c.lower_ == "the" for c in tok.children):
            return True, None, False
        return False, None, False

    def source_token(tok) -> tuple[bool, str | None, bool]:
        """Is ``tok`` a source, its author surname if it names one, and
        whether naming it cites it."""
        name = tok.text.lower()
        if tok.text[:1].isupper() and name in src.authors:
            return True, src.authors[name], True
        if name in voices and tok.text[:1].isupper():
            return True, "bible", True
        if tok.pos_ == "PROPN" and name not in SOURCE_NOUNS:
            if verse and name in _BIBLE_VOICES:
                return True, "bible", True
            if name in _NOT_AUTHORS:
                return False, None, False
            if src.listed or src.story:
                return quoted_in, None, False  # Gaines, "qtd. in" a listed source
            if voices and name in _BIBLE_VOICES:
                return False, None, False  # "Jesus said ... (Luke 10:37)": the bracket cites
            if name in {"god", "lord"}:
                return False, None, False  # a speaker, not an author, without a verse
            if tok.head.tag_ == "VBD" and any(c.lower_ in _EVERYDAY_TITLES for c in tok.children):
                return False, None, False
            return True, name, True
        if tok.pos_ in ("NOUN", "PROPN"):
            ok, author, cites = noun_source(tok)
            # the parser may take an unknown name for a noun: "Gaines wrote"
            return (ok, author, cites) if ok else (quoted_in and tok.text[0].isupper(), None, False)
        return False, None, False

    def subject_of(verb):
        """The verb's subject, or that of the verb it is joined to: "Marsh
        disagrees and claims that ...", "Marsh goes on to argue that ..."."""
        head = verb
        while True:
            own = [c for c in head.children if c.dep_ == "nsubj"]
            if own or any(c.dep_ in ("nsubjpass", "csubj") for c in head.children):
                return (own[0] if own else None), head is verb
            joined = head.dep_ == "conj" or (
                head.dep_ in ("xcomp", "advcl") and head.head.lemma_ in {"go", "continue"}
            )
            if not joined or head.head is head:
                return None, False
            if (
                joined
                and head.dep_ == "conj"
                and any(c.lower_ == "to" and c.dep_ == "aux" for c in head.head.children)
            ):
                return None, False  # "time for writers to break the seal and show"
            head = head.head

    for tok in parsed:
        lemma = _VERB_FORMS.get(tok.lower_)
        if any(a <= tok.idx < b for a, b in quoted):
            continue  # the source's own words
        if tok.pos_ == "VERB" and lemma:
            if lemma == "point" and not any(
                c.dep_ == "prt" and c.lower_ == "out" for c in tok.children
            ):
                continue
            if re.search(r"['\u2019]s?\s+$", sentence[: tok.idx]):
                continue  # "Doolittle's claims that ..." is a noun
            if lemma == "write" and any(c.dep_ == "prt" for c in tok.children):
                continue  # "the service writer writes up what is needed"
            denied = any(c.dep_ == "neg" for c in tok.children)
            # "as shown by Walker": the agent is the source.
            for by in (c for c in tok.children if c.dep_ == "agent"):
                for agent in (c for c in by.children if c.dep_ == "pobj"):
                    if agent.text.lower() in src.authors:
                        out.append((src.authors[agent.text.lower()], lemma, denied, True))
            # Active subject only: "Courtesy is said to be ..." names no source.
            subject, its_own = subject_of(tok)
            if subject is None:
                continue
            # "She argues ...": the source named just before, but no citation.
            pronoun = refers is not None and _PRONOUN.fullmatch(subject.text) is not None
            if pronoun:
                named_here = frozenset(a for a, *_ in out if a and a != "bible")
                ok, author, cites = refers(subject, named_here), None, False
            else:
                ok, author, cites = source_token(subject)
            if not ok:
                continue
            cited = pronoun or subject.text.lower() in src.authors
            if not its_own and not (cited or subject.pos_ == "NOUN"):
                continue  # "Tom sat down and said that he was tired"
            raw_after = sentence[tok.idx + len(tok.text) :]
            if lemma == "point":
                raw_after = re.sub(r"^\s*out\b", "", raw_after, flags=re.IGNORECASE)
            after = raw_after.lstrip(" ,:")
            # It reports what the source says: a clause ("argues that ...",
            # also when the parser misses it), a quotation or a colon, "As
            # Smith notes,", or, for a source noun ("a study confirms this
            # pattern") or a listed author ("Smith describes two stages",
            # "writes about sleep"), an object.
            says_that = bool(re.match(r"(?:that|how|whether|why|what)\b", after, re.IGNORECASE))
            takes_clause = (
                says_that
                # "Farrow thinks so": "so" stands for the whole clause
                # (Halliday and Hasan 1976, clausal substitution).
                or (cited and bool(re.match(r"so\b\s*(?:[.,;!?]|too\b|$)", after)))
                or any(c.dep_ == "ccomp" for c in tok.children)
                or raw_after.lstrip(" ,").startswith(":")
            )
            its_clause = any(c.dep_ == "ccomp" and c.pos_ in {"VERB", "AUX"} for c in tok.children)
            if lemma == "tell":
                # "told her mother in a letter that", "tells readers to"; what
                # someone told the writer, or a character another, is no source.
                if re.match(r"\s*(?:me|us)\b", raw_after) or (author and not cited):
                    continue
                takes_clause = any(c.dep_ == "xcomp" for c in tok.children) or bool(
                    re.match(r"(?:\s+[\w'\u2019]+){1,6}?\s+(?:that|how|why|what)\b", raw_after)
                )
            as_clause = any(c.dep_ == "mark" and c.lower_ == "as" for c in tok.children)
            quotes = after[:1] in "\"\u201c'\u2018"
            has_object = (
                lemma not in _NEEDS_CLAUSE and any(c.dep_ == "dobj" for c in tok.children)
            ) or (cited and bool(re.match(r"(?:about|of|on|against)\b", after)))
            if not cited:
                if lemma == "find" and not re.match(r"\s*,?\s*that\b", raw_after):
                    continue  # "found that ..." reports; "found him seated" does not
                if subject.i > tok.i and tok.tag_ == "VBD":
                    continue  # a story's dialogue tag ('"I see," said Archie')
            if pronoun:
                past = tok.tag_ in {"VBD", "VBN"}
                if past and lemma in _DEEDS and not (says_that or quotes or its_clause):
                    continue  # "He found a job", "found it difficult to go on"
            elif not (takes_clause or quotes) and not (cites and (its_own or cited)):
                continue  # "the documentary showed guns", "a writer who sits and writes"
            if not (
                takes_clause
                or as_clause
                or quotes
                or (has_object and (cited or subject.pos_ != "PROPN"))
                or (cited and subject.i > tok.i)  # '"...," argues Smith.'
            ):
                continue
            handled.add(tok.idx)
            out.append((author, lemma, denied, cites))
        elif (
            tok.lower_ == "according"
            and tok.i + 1 < len(parsed)
            and parsed[tok.i + 1].lower_ == "to"
            # Attribution stands apart ("According to Smith, ...", "..., according
            # to Smith"); "administered according to the Gospel" is conformity.
            and (tok.i == 0 or parsed[tok.i - 1].is_punct)
        ):
            for nxt in parsed[tok.i + 2 : tok.i + 6]:
                if nxt.pos_ in ("DET", "ADJ", "NUM") or nxt.tag_ == "PRP$":
                    continue  # "according to the study", "to his own report"
                if nxt.pos_ == "NOUN" and nxt.dep_ == "compound":
                    continue  # "the parent group Connected Kids"
                # the last word of a name ("John Calvin" -> calvin)
                end = nxt
                while end.i + 1 < len(parsed) and parsed[end.i + 1].pos_ == "PROPN":
                    end = parsed[end.i + 1]
                ok, author, cites = source_token(end if nxt.pos_ == "PROPN" else nxt)
                if ok and cites:  # not "according to law", "according to Act of Congress"
                    out.append((author, None, False, True))
                break
    # A listed author straight before a reporting verb is a signal phrase even
    # when the parser reads the verb as a noun ("Rowan claims sleep matters").
    for m in _SIGNAL_AFTER_NAME.finditer(sentence):
        author = src.authors.get((m.group("first") or m.group("name")).lower())
        lemma = _VERB_FORMS[m.group("verb")]
        if (
            author
            and lemma not in _NEEDS_CLAUSE
            and m.start("verb") not in handled
            and not _AFTER_PREPOSITION.search(sentence[: m.start()])
            and not any(a <= m.start("name") < b for a, b in quoted)
            and m.group("verb").endswith(("s", "d", "t")) | (m.group("verb") == "wrote")
            and (lemma != "point" or re.match(r"\s+out\b", sentence[m.end() :]))
            and (m.group("verb") != lemma or m.group("first"))
        ):
            out.append((author, lemma, False, True))
    # "a scientist named Dr. Imani Cole says that": the parser often gives the
    # verb no subject.
    for m in _NOUN_NAME_VERB.finditer(sentence):
        lemma = _VERB_FORMS[m.group("verb")]
        if (
            m.start("verb") in handled
            or m.group("verb") == lemma
            or any(a <= m.start("verb") < b for a, b in quoted)
            or not re.match(r"\s*,?\s*that\b", sentence[m.end() :])
        ):
            continue
        noun = next((t for t in parsed if t.idx == m.start("noun")), None)
        if noun is None or any(c.lower_ in _OWN_CIRCLE for c in noun.children):
            continue
        ok, author, _ = noun_source(noun)
        if ok and author not in {a for a, *_ in out}:
            out.append((author, lemma, False, True))
    for m in re.finditer(
        r"\b[Ii]n\s+the\s+(?:words|view)\s+of\s+(" + _NAME + r")"
        r"|\b[Ii]n\s+(" + _NAME + r")['\u2019]s\s+(?:view|words|opinion|account)\b"
        r"|^\s*Following\s+(" + _NAME + r")\s*,",
        sentence,
    ):
        name = _surname(next(g for g in m.groups() if g))
        if name in src.authors or (not src.listed and name not in _NOT_AUTHORS):
            out.append((src.authors.get(name, name), None, False, True))
    # One citation for each source; its other verbs still count as verbs.
    seen: set[str | None] = set()
    once = []
    for author, lemma, denied, cites in out:
        if cites and author not in seen:
            seen.add(author)
            once.append((author, lemma, denied, True))
        elif lemma:
            once.append((author, lemma, denied, False))
    return once


def _paren_parts(sentence: str, sources: set[str]):
    """Parenthetical citations in one sentence as (start, end, kind, author),
    one per ";"-separated part. ``kind``: "date" (Smith, 2019), "author"
    (Smith 45) or (Smith), "title" ("Later Bells" 3), "scripture", "play",
    "web" (zoofacts.org), "ibid", and "page", "year" and "verse" (10:34),
    which need the source from around them.
    ``sources``: capitalised words of the paper's list, when it has one."""
    out = []
    for m in _PAREN.finditer(sentence):
        for part in (m.group(1) or m.group(2)).split(";"):
            part = _PAREN_LEAD.sub("", part.strip())
            if not part:
                continue
            if _IBID_PART.match(part):
                out.append((m.start(), m.end(), "ibid", None))
            elif _SCRIPTURE_PART.fullmatch(part):
                out.append((m.start(), m.end(), "scripture", "bible"))
            elif _VERSE_ONLY_PART.fullmatch(part):
                out.append((m.start(), m.end(), "verse", None))
            elif web := _WEB_PART.fullmatch(part):
                out.append((m.start(), m.end(), "web", web.group("site").lower()))
            elif play := _PLAY_PART.fullmatch(part):
                name = play.group("name")
                out.append((m.start(), m.end(), "play", _surname(name) if name else None))
            elif (pm := _APA_PART.fullmatch(part) or _MLA_PART.fullmatch(part)) is not None:
                name = pm.group("name")
                first = re.split(r",\s|,?\s+&\s+|\s+et\s+al", name)[0]
                if not re.search(r"\b(?:of|for|the)\b", first):  # not an organisation
                    first = re.split(r"\s+and\s+", first)[0]
                if first.split()[0].lower() in _NOT_AUTHORS:
                    continue
                if re.fullmatch(r"(?:" + _BIBLE_BOOKS + r")\.?", first.split()[0]):
                    out.append((m.start(), m.end(), "scripture", "bible"))
                    continue
                kind = "date" if pm.re is _APA_PART else "author"
                if kind == "author" and sources and _surname(first) not in sources:
                    continue  # "(Apollo 11)" when the paper lists its sources
                out.append((m.start(), m.end(), kind, _surname(first)))
            elif _PAGE_PART.fullmatch(part):
                out.append((m.start(), m.end(), "page", None))
            elif _YEAR_PART.fullmatch(part):
                out.append((m.start(), m.end(), "year", None))
            elif (bm := _BARE_NAME_PART.fullmatch(part)) and _surname(bm.group("name")) in sources:
                out.append((m.start(), m.end(), "author", _surname(bm.group("name"))))
            elif (tm := _TITLE_PART.fullmatch(part)) and sources:
                out.append((m.start(), m.end(), "title", tm.group("title").lower()))
    return out


_CITED_AFTER_STOP = re.compile('[.!?]["\u201d\u2019]?\\s*(\\([^()]{1,150}\\))\\s*$')


def _block_quote_spans(body: str) -> list[tuple[int, int]]:
    """Block quotations: indented paragraphs (as preprocess finds them),
    paragraphs marked with ">", and quotations of more than 40 words that are
    introduced by a colon or followed within 60 characters by a citation. A
    long quotation with neither is dialogue or a quoted speech in a story, not
    a set-off quotation of a source (APA 7 and MLA: 40+ words / four lines,
    set off and cited).

    A paste often keeps a quotation on one line, or loses its indent. Such a
    paragraph is a block quotation when it is introduced by a colon and its
    citation stands after the closing full stop, the place both styles give
    it only in a block quotation; an indented one needs only one of the two."""
    spans = [m.span() for m in _indent_blocks(body)]
    for a, b in quote_spans(body, 41):
        before = body[max(0, a - 3) : a]
        after = body[b : b + 60]
        cited = bool(_PAREN.search(after) and _paren_parts(after, set())) or bool(
            re.match(r"[.,;:!?]?\s*(?:\d{1,3}|[¹²³⁰⁴-⁹]+)(?=\s|$)", after)
        )
        if _SPEECH_BEFORE_QUOTE.search(before) or cited:
            spans.append((a, b))
    blocks = _line_blocks(body)
    long = [t for _, t in blocks if len(t.split()) >= 12]
    # Most long paragraphs indented: that is how this paper starts paragraphs.
    indents = 2 * sum(t.startswith(("    ", "\t")) for t in long) < len(long)
    before = ""
    for a, text in blocks:
        lines = text.split("\n")
        introduced, before = before.rstrip().endswith(":"), text
        if any(x < a + len(text) and a < y for x, y in spans):
            continue
        end = _CITED_AFTER_STOP.search(text)
        cited = bool(end and _paren_parts(end.group(1), set()))
        indented = indents and all(ln.startswith(("    ", "\t")) for ln in lines)
        words = len(text.split())
        if (
            all(ln.lstrip().startswith(">") for ln in lines)
            or (indented and words >= 20 and (introduced or cited))
            or (words >= 40 and introduced and cited)
        ):
            spans.append((a, a + len(text)))
    return spans


#: The bracket a block quotation ends on, before or after its full stop.
_CLOSING_BRACKET = re.compile('\\s\\(([^()]{1,150})\\)[.,;!?"\u201d\u2019\\s]*$')


def _own_citation_start(block: str) -> int:
    """Where the citation that closes a block quotation starts, its length when
    it has none. "(Lincoln 2)" says where the words are from: the source did
    not write it, so it is no word of the quotation."""
    m = _CLOSING_BRACKET.search(block)
    return m.start() if m and _paren_parts(m.group(0), set()) else len(block)


def _line_blocks(text: str) -> list[tuple[int, str]]:
    """Runs of consecutive non-blank lines, as (start offset, text). A linear
    scan: a regex over a long whitespace-only line was quadratic."""
    out: list[tuple[int, str]] = []
    start = None
    end = 0
    pos = 0
    for line in text.split("\n"):
        if line.strip():
            if start is None:
                start = pos
            end = pos + len(line)
        elif start is not None:
            out.append((start, text[start:end]))
            start = None
        pos += len(line) + 1
    if start is not None:
        out.append((start, text[start:end]))
    return out


#: Stands for a verse while a sentence is parsed ("Romans 5:8 says").
_READ_AS_VERSE = "Scripture"
_LEADING_BRACKETS = re.compile(r"(?:\([^()]{1,150}\)[.,;]?\s*)+")
_NUMBER_WORDS = frozenset(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred thousand".split()
)
_STRONG_NOTE = re.compile(
    r"\b(?:ibid|idem)\b|\bop\.\s*cit|\bloc\.\s*cit|\b(?:pp?|pgs?)\.\s*\d|\([^()]*:[^()]*\d{4}\)",
    re.IGNORECASE,
)
_NAMED_YEAR = re.compile(
    r"\b(?P<name>" + _CAP_WORD + r")(?:\s+et\s+al\.?|,?\s+(?:and|&)\s+" + _CAP_WORD + r")?"
    r"(?:['\u2019]s)?\s*\("
    + _YEAR
    + r"[^()]{0,40}\)(?P<after>\s+(?:also\s+|\w+ly\s+)?(?:"
    + _FORM_ALTERNATION
    + r")\b)?"
)


#: Where one sentence ends inside a piece the splitter left whole: a citation
#: with no full stop after it, or a full stop before an accented capital.
_RUN_ON = re.compile(
    r"(?:(?P<bracket>\([^()]{1,150}\)|\[[^\[\]()]{1,150}\])|[.!?][\"\u201d\u2019)]?)(?P<end>)"
    r"\s+(?=(?P<next>[" + UPPER + r"][" + LETTER + r"]*))"
)


_SHORT_FORM_END = re.compile(
    r"\b(?:" + "|".join(ABBREVIATIONS) + "|[" + UPPER + r"])\.$", re.IGNORECASE
)


def _sentence_ranges(text: str, sources: set[str]) -> list[tuple[int, int]]:
    """Sentences of one block as ranges of ``text``. A quotation is never cut
    at a full stop inside it, nor a short bracket ("(Farrow pg. 12)"), and a
    citation typed after the full stop ("It rained. (Smith 4)") stays with the
    sentence it follows. One that ends a sentence with its full stop left out
    ("... square miles (Hanley 14) The average cage") still ends it."""

    def is_open(a: int, b: int) -> bool:
        part = text[a:b]
        if part.count("\u201c") > part.count("\u201d") or part.count('"') % 2 == 1:
            return True
        last = part.rfind("(")
        return last > part.rfind(")") and bool(re.match(r"\([^()\n]{1,60}\)", text[a + last :]))

    pieces = []
    cursor = 0
    for sent in split_sentences(text):
        start = text.find(sent, cursor)
        cursor = start + len(sent)
        for m in _RUN_ON.finditer(text, start, cursor):
            word = m.group("next").lower()
            bracket = m.group("bracket")
            if not bracket and (word[0].isascii() or _SHORT_FORM_END.search(text[: m.start() + 1])):
                continue
            if bracket and not (
                (word in _OPENS_A_SENTENCE or word in sources)
                and any(k not in ("year", "verse") for _, _, k, _ in _paren_parts(bracket, sources))
            ):
                continue
            if m.start() > start and not is_open(start, m.end("end")):
                pieces.append((start, m.end("end")))
                start = m.start("next")
        pieces.append((start, cursor))

    out: list[tuple[int, int]] = []
    i = 0
    while i < len(pieces):
        a, b = pieces[i]
        j = i
        if is_open(a, b):
            for k in range(i + 1, min(i + 8, len(pieces))):
                if not is_open(a, pieces[k][1]):
                    j, b = k, pieces[k][1]
                    break
        lead = _LEADING_BRACKETS.match(text, a, b)
        if out and lead and _paren_parts(lead.group(0), sources):
            out[-1] = (out[-1][0], lead.end())
            a = lead.end()
        if a < b:
            out.append((a, b))
        i = j + 1
    return out


def _is_page_citation(sentence: str, a: int, b: int) -> bool:
    """A page alone, sentence[a:b] = "(45)", points to a source: it follows a
    quotation or closes a clause, and does not repeat a number just spelled
    out ("twelve (12)")."""
    before = sentence[:a].rstrip()
    if before[-1:] in '"\u201d':
        return True
    last = _WORDS.findall(before[-20:])
    if last and last[-1].lower() in _NUMBER_WORDS:
        return False
    return bool(re.match(r"\s*(?:[.,;:!?]|$)", sentence[b:]))


_QUOTED_IN = re.compile(r"\((?:qtd\.|quoted)\s+in\b", re.IGNORECASE)
#: A capitalised word without its possessive ending: "O'Brien's" is O'Brien.
_NAME_IN_TEXT = re.compile(
    "[" + UPPER + "](?:[" + LETTER + r"\-]|['\u2019](?!s\b)(?=[" + LETTER + r"]))+"
)
_SHORT_BOOKS = {"mt": "matthew", "mk": "mark", "lk": "luke", "jn": "john", "jas": "james"}
_OF_MOSES = ("gen", "ex", "lev", "num", "deut")
_PAULS_LETTERS = frozenset(
    "romans rom corinthians cor galatians gal ephesians eph philippians phil colossians col "
    "thessalonians thess timothy tim titus philemon phlm".split()
)


def _bible_voices(sentence: str) -> frozenset[str]:
    """Bible writers the sentence's own brackets cite: "Luke writes that ...
    (Luke 10:33)". Jesus or a character of the story speaking is not one."""
    out = set()
    for m in _PAREN.finditer(sentence):
        for v in _VERSE.finditer(m.group(0)):
            book = re.sub(r"^[1-3]\s?", "", v.group(0)).split()[0].strip(".").lower()
            full = _SHORT_BOOKS.get(book) or next(
                (w for w in _BIBLE_VOICES if len(book) > 2 and w.startswith(book)), None
            )
            if full:
                out.add(full)
            elif book.startswith("ps"):
                out.add("david")
            elif book.startswith(_OF_MOSES):
                out.add("moses")
            elif book in _PAULS_LETTERS:
                out.add("paul")
    return frozenset(out)


def citations_v3(body: str, full_text: str | None = None) -> CitationsV3:
    """Find every citation, note and block quotation in a paper's body."""
    full_text = body if full_text is None else full_text
    res = CitationsV3()

    # ── The paper's notes and list of sources ────────────────────────────────
    span = _list_span(full_text)
    section = _NOTES_HEADING.search(full_text)
    in_body = {n for *_, n in _note_markers(body)}
    # "[1]" in the text and "[1] ..." on a line of its own: a mark and its note.
    in_brackets = {int(n) for n in re.findall(r"(?<=\S)[ \t]?\[(\d{1,3})\]", body)}
    notes: list[tuple[int | None, str]] = []
    note_lines: list[str] = []
    for nm in _NOTE_LINE.finditer(full_text):
        rest = nm.group(4)
        if len(rest.split()) > 80 or (span and span[0] <= nm.start() < span[1]):
            continue
        digits = nm.group(1) or nm.group(2) or (nm.group(3) or "").translate(_SUPERSCRIPT_DIGITS)
        num = int(digits) if digits.isdigit() else None
        # Under a "Notes" heading every numbered line is a note. Elsewhere it
        # must read like one, and so must its number: "1. The Stamp Act of
        # 1765" in a numbered list is not a note.
        if not (section and nm.start() > section.start()) and not (
            nm.group(1) and num in in_brackets
        ):
            if not _NOTE_SHAPE.search(rest):
                continue
            if num not in in_body and not _STRONG_NOTE.search(rest):
                continue
        notes.append((num, rest))
        note_lines.append(nm.group(0))
    note_author = _note_authors(notes)
    src = _listed_sources(full_text, notes, note_author)
    words = src.words if src.listed else set()
    res.notes = len(notes)
    res.ibid_notes = sum(1 for _, rest in notes if _IBID_PART.search(rest))

    numbers = {**src.numbers, **note_author}
    markers = _note_markers(body, frozenset(numbers))
    masked = list(body)
    for a, b, _ in markers:
        masked[a:b] = " " * (b - a)
    masked_body = "".join(masked)
    for line in note_lines:  # page-bottom notes are not sentences
        masked_body = masked_body.replace(line, " " * len(line), 1)
    in_list = _list_span(body)  # a heading the back-matter rule does not know
    if in_list:
        masked_body = masked_body[: in_list[0]]

    indented = {m.span() for m in _indent_blocks(body)}
    spans = _block_quote_spans(body)
    for a, b in spans:
        block = body[a:b].replace(">", " ")
        own = _own_citation_start(block)
        cited = len(block[own:].split())
        res.block_quote_words += len(block.split()) - cited
        if (a, b) in indented:
            res.block_citation_words += cited

    # Names cited in brackets, or with a year when the paper cites by year.
    parts = _paren_parts(masked_body, words)
    by_date = any(kind == "date" for _, _, kind, _ in parts)
    for _, _, kind, author in parts:
        if kind in ("date", "author") and author:
            src.authors.setdefault(author, author)
    by_date = by_date or any(m.group("after") for m in _NAMED_YEAR.finditer(masked_body))
    for m in _NAMED_YEAR.finditer(masked_body):
        name = m.group("name").lower()
        if not src.listed and name not in _NOT_AUTHORS and by_date:
            src.authors.setdefault(name, name)
    by_date = by_date or bool(_NAMED_YEAR.search(masked_body))
    if not src.listed:
        prose = [
            " ".join(t.split()) for _, t in _line_blocks(masked_body) if not is_heading_block(t)
        ]
        for text in prose:
            _works_named(src, text)
        src.story = src.story and any(kind == "page" for _, _, kind, _ in parts)
        if src.story:
            for m in (m for text in prose for m in _CRITIC.finditer(text)):
                name = _surname(m.group("name") or m.group("to"))
                src.authors.setdefault(name, name)
    src.web = bool(_WEB_TALK.search(full_text))
    title_words = {t: k for t, k in src.titles.items() if " " in t}

    def listed_as(author: str, bracket: str) -> str:
        """The listed source a bracket's name or title belongs to."""
        if author in src.authors:
            return src.authors[author]
        # a title without quotation marks: (Finding Ida 45)
        return next((key for t, key in src.titles.items() if t in bracket.lower()), author)

    plays = [(a, b, name) for a, b, kind, name in parts if kind == "play"]
    play = _play_source(
        src, masked_body, [listed_as(name, masked_body[a:b]) for a, b, name in plays if name]
    )

    blocks = [(a, text) for a, text in _line_blocks(masked_body) if not is_heading_block(text)]
    units: list[tuple[int, int, str, str]] = []  # block, start in body, sentence, read as
    for i, (b0, text) in enumerate(blocks):
        for a, b in _sentence_ranges(text, words):
            sent = text[a:b]
            plain = _VERSE.sub(_READ_AS_VERSE, _PAREN.sub(" ", sent))
            units.append((i, b0 + a, sent, re.sub(r"\s+", " ", plain).strip()))
    quoting = [bool(_QUOTED_IN.search(u[2])) for u in units]
    cites_bible = any(kind == "scripture" for _, _, kind, _ in parts) or _VERSE.search(masked_body)
    # Parse every sentence that might attribute in one batch (faster than one by one).
    candidates = {u[3] for u in units if _may_attribute(u[3])}
    # What "she" stands for may be up to the start of the paragraph away.
    first_of: dict[int, int] = {}
    for k, u in enumerate(units):
        first_of.setdefault(u[0], k)
    pronouns = [k for k, u in enumerate(units) if u[3] in candidates and _PRONOUN.search(u[3])]
    for k in pronouns:
        candidates.update(u[3] for u in units[first_of[units[k][0]] : k])
    with_pronoun = set(pronouns)
    candidates = sorted(candidates)
    nlp = _nlp() if candidates else None
    parses = dict(zip(candidates, nlp.pipe(candidates), strict=True)) if nlp is not None else {}

    # ── Paragraphs ───────────────────────────────────────────────────────────
    paragraph_of: list[int | None] = []
    quoted_block: list[bool] = []
    counted = -1
    for b0, text in blocks:
        in_quote = any(a <= b0 < b for a, b in spans)
        quoted_block.append(in_quote)
        if in_quote and counted >= 0:
            paragraph_of.append(counted)  # a set-off quotation belongs to its paragraph
        elif len(_WORDS.findall(text)) >= V3_MIN_PARAGRAPH_WORDS:
            counted += 1
            paragraph_of.append(counted)
        else:
            paragraph_of.append(None)
    res.paragraphs_counted = counted + 1

    last_author = src.only  # the source a page alone points to
    last_family = NOTE  # what an Ibid. in brackets stands for
    starts = [u[1] for u in units]
    marks: dict[int, list[int]] = {}
    for a, _b, n in markers:
        k = bisect_right(starts, a) - 1
        if k >= 0 and a <= starts[k] + len(units[k][2]) + 3:
            marks.setdefault(k, []).append(n)

    for k, (i, a0, sent, plain) in enumerate(units):
        in_quote = quoted_block[i]
        events: list[Citation] = []

        def add(kind, author, verb=None, named=False, fmt=None, denied=False, _at=(i, k, events)):
            block, number, into = _at
            into.append(
                Citation(kind, author, verb, named, paragraph_of[block], number + 1, fmt, denied)
            )

        # Sources the sentence itself names, in order. Not inside a block
        # quotation: those are the source's own words.
        named: list[str] = []
        if not in_quote:
            outside = _PAREN.sub(lambda m: " " * len(m.group(0)), sent)
            for a, b in _long_quotes(sent):  # names inside a quotation are its own
                outside = outside[:a] + " " * (b - a) + outside[b:]
            places = [
                (m.start(), src.authors[m.group(0).lower()])
                for m in _NAME_IN_TEXT.finditer(outside)
                if m.group(0).lower() in src.authors
                # "Today people walk" is not the textbook Life Science Today.
                and not (m.group(0).lower() in src.whole and not outside[: m.start()].strip())
            ]
            # "Abel and Torres (2016)" is one source, known by its first author.
            places = [
                (at, name)
                for q, (at, name) in enumerate(places)
                if not (q and (places[q - 1][1], name) in src.pairs)
            ]
            low = outside.lower()
            # A title keeps its capitals in a sentence, whatever the list does,
            # so "fast rewards" is not the article "Fast rewards".
            places += [
                (low.find(t), key)
                for t, key in title_words.items()
                if t in low and _headline(outside[low.find(t) :][: len(t)])
            ]
            named = [name for _, name in sorted(places)]
            after_source = bool(res.citations) and res.citations[-1].sentence == k
            named_here = any(
                kind not in ("page", "verse") for _, _, kind, _ in _paren_parts(sent, words)
            )
            after = next(
                (q for q in range(k + 1, len(units)) if not quoted_block[units[q][0]]), len(units)
            )
            refers = None
            if k in with_pronoun and plain in parses:
                before = range(first_of[i], k + 1)
                refers = _Antecedents(
                    src,
                    [parses[units[q][3]] for q in before],
                    [
                        [a for _, _, kind, a in _paren_parts(units[q][2], words) if kind == "date"]
                        for q in before
                    ],
                    {c.author for c in res.citations if c.author and c.verb},
                )
            for author, verb, denied, cites in _narratives(
                plain,
                src,
                parses.get(plain),
                after_source,
                voices=_bible_voices(sent),
                bracketed=named_here or k in marks,
                quoted_in=any(quoting[k:after]),
                refers=refers,
            ):
                if cites:
                    add("narrative", author, verb, True, None, denied)
                else:
                    res.other_verbs.append((verb, denied))
            verses = len(_VERSE.findall(outside))
            if verses:
                res.formats[SCRIPTURE] += verses
                bible = next((e for e in events if e.author == "bible"), None)
                if bible:
                    bible.format = SCRIPTURE
                else:
                    add("scripture", "bible", named=True, fmt=SCRIPTURE)

        refs: list[tuple[str, str | None, str]] = []
        for a, b, kind, author in _paren_parts(sent, words):
            fmt = AUTHOR_PAGE
            if kind == "date" or kind == "year":
                fmt = AUTHOR_DATE
            elif kind in ("scripture", "play"):
                fmt = SCRIPTURE
            elif kind == "verse":
                if not cites_bible:
                    continue  # "(10:34)" is a time of day
                fmt, author = SCRIPTURE, "bible"
            elif kind == "ibid":
                # In brackets it stands for the bracket before it, page and all.
                fmt, author = last_family, last_author
            if kind == "title":
                author = src.titles.get(author or "", author)
            elif kind == "play" and author is None:
                author = play
            elif author:
                author = listed_as(author, sent[a + 1 : b - 1])
            if kind == "page":
                known = named or events or last_author or src.authors
                if not _is_page_citation(sent, a, b) or not (
                    known or sent[:a].rstrip()[-1:] in '"\u201d'
                ):
                    continue
                if by_date and re.match(r"\(\s*(?:pp?|pgs?|paras?)\.", sent[a:b]):
                    fmt = AUTHOR_DATE
            if kind in ("page", "year") and author is None:
                near = [name for at, name in sorted(places) if at < a] if not in_quote else []
                if kind == "year" and not near:
                    continue  # "the war (1945)"
                speaking = [e.author for e in events if e.author and e.author != "bible"]
                if near:
                    author = near[-1]
                elif speaking:  # named here, in no list: "Curry argues ... (45)"
                    author = speaking[-1]
                elif not any(e.author is None for e in events):
                    author = last_author
            role = "ibid" if kind == "ibid" else "parenthetical"
            if fmt == SCRIPTURE and kind != "ibid":
                role = "scripture"
            last_family = fmt
            refs.append((role, author, fmt))
        for n in marks.get(k, ()):
            author = numbers.get(n)
            refs.append(("note", author, NOTE))

        res.formats.update(fmt for *_, fmt in refs)
        for role, author, fmt in refs:
            same = next((e for e in events if author and e.author == author), None)
            free = [e for e in events if e.format is None]
            unnamed = next((e for e in free if e.author is None), None)
            if same:
                same.format = same.format or fmt
            elif unnamed:  # "Researchers have shown ... (Kwan, 2016)"
                unnamed.format, unnamed.author = fmt, author
                unnamed.named = author in named or (author is None and role != "note")
            elif free and (author is None or role == "note"):
                free[-1].format = fmt
            else:
                add(role, author, named=author is not None and author in named, fmt=fmt)

        for name in [*named, *(e.author for e in events)]:
            if name and name != "bible":
                last_author = name
        if not events:
            continue
        res.citations.extend(events)
        # A bracket on a line of its own is metadata, unless it closes the
        # quotation set off just above it.
        alone = not _WORDS.search(_PAREN.sub("", sent))
        if alone and not in_quote and not (i and quoted_block[i - 1]):
            continue
        res.credited_sentences += 1
        overlaps = any(a < a0 + len(sent) and a0 < b for a, b in spans)
        if not (alone or in_quote or overlaps or _long_quotes(sent, src.titles)):
            res.paraphrase_sentences += 1
    # An Ibid. in brackets or alone in the text stands among the paper's own
    # brackets, so those are the citations it is a share of.
    ibid_events = sum(1 for c in res.citations if c.kind == "ibid")
    if ibid_events:
        res.ibid_notes += ibid_events
        res.notes += sum(
            1 for c in res.citations if c.kind == "ibid" or c.format in (AUTHOR_DATE, AUTHOR_PAGE)
        )
    return res


def _v3(cd: CitationData) -> CitationsV3 | None:
    """The FEATURE_SET=3 reading of this paper, made once and kept on ``cd``,
    or None when the body text was not attached (then the v1 values stand)."""
    if not _ff.text_v3():
        return None
    cached = getattr(cd, "_citations_v3", None)
    if cached is not None:
        return cached
    body = getattr(cd, "body", None)
    if body is None:
        return None
    result = citations_v3(body, getattr(cd, "full_text", None))
    cd._citations_v3 = result
    return result


def citation_opportunities(cd: CitationData) -> dict[str, int]:
    """How many chances each habit had under FEATURE_SET=3, for the
    opportunity mask (``features/opportunity.py`` owns the wiring). A habit
    whose count is below its floor returned its neutral value:

    signal_verb_entropy, signal_verb_assertiveness   signal verbs (floor 5)
    source_loyalty_index                             named citations (floor 3)
    citation_position_pref                           citations (floor 3)
    citation_density_cv                              citations (floor 3) and
                                                     counted paragraphs (floor 3)
    paraphrase_density                               crediting sentences (floor 3)
    ibid_usage_rate                                  notes (floor 3)
    block_quote_rate                                 none: 0 block-quote words is a reading
    """
    v3 = _v3(cd)
    if v3 is None:
        return {}
    n = len(v3.citations)
    return {
        "signal_verb_entropy": len(v3.signal_verbs),
        "signal_verb_assertiveness": len(v3.signal_verbs),
        "source_loyalty_index": len(v3.named_authors),
        "citation_position_pref": n,
        "citation_density_cv": (
            sum(1 for c in v3.citations if c.paragraph is not None)
            if v3.paragraphs_counted >= V3_MIN_DENSITY_PARAGRAPHS
            else 0
        ),
        "paraphrase_density": v3.credited_sentences,
        "ibid_usage_rate": v3.notes,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Feature extractors
# ══════════════════════════════════════════════════════════════════════════════


def signal_verb_entropy(cd: CitationData) -> float:
    """
    Shannon entropy (bits) of the signal verb distribution.

    No signal verbs → 0.0 (neutral — treated as missing data).
    One verb used exclusively → 0.0 bits.
    Eight verbs used equally → 3.0 bits.
    """
    v3 = _v3(cd)
    if v3 is not None:
        # FEATURE_SET=3: the expected number of different verbs among
        # V3_MIN_SIGNAL_VERBS (5) of the verbs that introduce a source, drawn
        # at random, as a share of 5 (``rarefaction``, the way
        # sentence_opener_variety reads openings; dictionary forms, Hyland 2002
        # reporting verbs). 1.0: five different ones; 0.2: always the same.
        # Entropy, used until 2026-12-24, rose with the number of citations
        # alone. Fewer verbs leave the neutral 0.0.
        verbs = v3.signal_verbs
        if len(verbs) < V3_MIN_SIGNAL_VERBS:
            return 0.0
        return expected_different_share(verbs, V3_MIN_SIGNAL_VERBS)
    counts = cd.signal_verb_counts
    total = sum(counts.values())
    if total == 0:
        return 0.0
    entropy = 0.0
    for count in counts.values():
        p = count / total
        # counts.values() only ever holds counted occurrences (>= 1), so
        # p can never be <= 0 here — the False arm is unreachable.
        if p > 0:  # pragma: no branch
            entropy -= p * math.log2(p)
    return entropy


def signal_verb_assertiveness(cd: CitationData) -> float:
    """
    Mean assertiveness score of all signal verb occurrences.

    Returns 0.5 when no signal verbs are found (neutral).
    """
    v3 = _v3(cd)
    if v3 is not None:
        # FEATURE_SET=3: the mean level of the verbs that introduce a source:
        # 1 presented as fact, 0.5 as the source's own statement, 0 as a guess
        # (``REPORTING_VERB_SCALE``); fewer than V3_MIN_SIGNAL_VERBS leaves 0.5.
        levels = v3.verb_levels
        if len(levels) < V3_MIN_SIGNAL_VERBS:
            return 0.5
        return sum(levels) / len(levels)
    scores = cd.signal_verb_assertiveness_scores
    if not scores:
        return 0.5
    return sum(scores) / len(scores)


def source_loyalty_index(cd: CitationData) -> float:
    """
    Fraction of citation events that cite a repeat author.

    E.g.: [Calvin, Calvin, Barth, Calvin, Wright, Barth]
    → 4 repeat events out of 6 total = loyalty 0.667

    Returns 0.5 when fewer than 3 citations (insufficient data).
    """
    v3 = _v3(cd)
    if v3 is not None:
        # FEATURE_SET=3: Simpson's (1949) index over every citation whose
        # source is known (any style, signal phrases, notes): the chance that
        # two of them point to the same source. The share of repeats, used
        # before, rises with the number of citations alone.
        authors = v3.named_authors
        n = len(authors)
        if n < V3_MIN_CITATIONS:
            return 0.5
        return sum(c * (c - 1) for c in Counter(authors).values()) / (n * (n - 1))
    authors = cd.cited_authors
    if len(authors) < 3:
        return 0.5
    counts = Counter(authors)
    # "Repeat" means cited more than once
    repeat_events = sum(c - 1 for c in counts.values() if c > 1)
    return repeat_events / len(authors)


def block_quote_rate(cd: CitationData) -> float:
    """
    Block-quote words per 1000 prose words.

    Returns 0.0 when prose is empty.
    """
    v3 = _v3(cd)
    if v3 is not None:
        # FEATURE_SET=3: only set-off quotations of a source (indented, or
        # 40+ words introduced by a colon or followed by a citation), not
        # dialogue; per 1000 words of the whole body (the writer's prose plus
        # the quotations), so it can never pass 1000. A quotation's own
        # citation is in neither count, as no citation is.
        total = cd.prose_word_count + cd.block_quote_word_count - v3.block_citation_words
        if total < 1:
            return 0.0
        return min(v3.block_quote_words, total) / total * 1000
    if cd.prose_word_count < 1:
        return 0.0
    return (cd.block_quote_word_count / cd.prose_word_count) * 1000


def citation_density_cv(cd: CitationData) -> float:
    """
    Coefficient of variation (std / mean) of citations-per-paragraph.

    High CV → citation-heavy intro/conclusion with dry body (common pattern).
    Low CV → uniform citation distribution throughout.
    Returns 0.0 when fewer than 2 paragraphs or no citations at all.
    """
    v3 = _v3(cd)
    if v3 is not None:
        # FEATURE_SET=3: real citations only (note numbers must run 1, 2, 3,
        # so "20,000" or "Psalm 23" is not one), over paragraphs of at least
        # V3_MIN_PARAGRAPH_WORDS words (headings and title lines are not
        # paragraphs). Fewer than V3_MIN_CITATIONS citations or
        # V3_MIN_DENSITY_PARAGRAPHS paragraphs leaves the neutral 0.0.
        per = [0] * v3.paragraphs_counted
        for c in v3.citations:
            if c.paragraph is not None:
                per[c.paragraph] += 1
        if len(per) < V3_MIN_DENSITY_PARAGRAPHS or sum(per) < V3_MIN_CITATIONS:
            return 0.0
        mean = sum(per) / len(per)
        return math.sqrt(sum((c - mean) ** 2 for c in per) / len(per)) / mean
    counts = cd.citations_per_paragraph
    if len(counts) < 2:
        return 0.0
    n = len(counts)
    mean = sum(counts) / n
    if mean < 1e-9:
        return 0.0  # no citations at all
    variance = sum((c - mean) ** 2 for c in counts) / n
    std = variance**0.5
    return std / mean


def ibid_usage_rate(cd: CitationData) -> float:
    """
    ibid. / op. cit. count relative to total citation count.

    Total citations = parenthetical + footnote markers.
    Returns 0.0 when no citations found.
    """
    v3 = _v3(cd)
    if v3 is not None:
        # FEATURE_SET=3: share of the paper's notes that use Ibid. / op. cit.
        # / loc. cit. (Chicago Manual of Style 14.34), read from the notes
        # themselves (endnotes and page-bottom notes, which the body no longer
        # holds) plus any "(Ibid., 45)" in the body. Fewer than V3_MIN_NOTES
        # notes leaves the neutral 0.0.
        if v3.notes < V3_MIN_NOTES:
            return 0.0
        return v3.ibid_notes / v3.notes
    total = cd.paren_citation_count + cd.footnote_marker_count
    if total == 0:
        return 0.0
    return min(cd.ibid_count / total, 1.0)


def citation_position_pref(cd: CitationData) -> float:
    """
    Mean relative position of citation markers within their sentence.

    0.0 = always at sentence start (authority-led: "Calvin argues that...")
    1.0 = always at sentence end (assertive: "...in the text (Calvin 2020).")
    0.5 = midpoint or mixed (returned when no position data).
    """
    v3 = _v3(cd)
    if v3 is not None:
        # FEATURE_SET=3: Swales' (1990) integral / non-integral split: 1 for a
        # source named in the sentence ("Smith argues ... (45)"), 0 for one
        # found only in the bracket or note that closes it ("... (Smith 45).");
        # the mean, so the share of citations whose source is named in the
        # sentence (approved 2026-12-24; it was the other way round before).
        # Fewer than V3_MIN_CITATIONS citations leaves the neutral 0.5.
        if len(v3.citations) < V3_MIN_CITATIONS:
            return 0.5
        return sum(c.position for c in v3.citations) / len(v3.citations)
    positions = cd.citation_positions
    if not positions:
        return 0.5
    return sum(positions) / len(positions)


def paraphrase_density(cd: CitationData) -> float:
    """
    Paraphrase-attribution markers per 100 prose words.

    High = student integrates sources via summary ("According to Calvin, ...")
    Low = student prefers direct quotation or implicit citation.
    Returns 0.0 when prose is empty.
    """
    v3 = _v3(cd)
    if v3 is not None:
        # FEATURE_SET=3: of the sentences that credit a source (signal phrase,
        # bracket or note), the share that quote none of its words (no
        # quotation of three or more words, not a block quotation). A share,
        # not a rate per 100 words: the rate mixed in how often the paper
        # cites and, with one citation in it, only restated its length.
        # Fewer than V3_MIN_CITATIONS crediting sentences leaves the 0.0.
        if v3.credited_sentences < V3_MIN_CITATIONS:
            return 0.0
        return v3.paraphrase_sentences / v3.credited_sentences
    if cd.prose_word_count < 1:
        return 0.0
    return (cd.paraphrase_marker_count / cd.prose_word_count) * 100


# ══════════════════════════════════════════════════════════════════════════════
# Public extractor
# ══════════════════════════════════════════════════════════════════════════════


def extract_tier16(cd: CitationData) -> dict[str, float]:
    """
    Compute all 8 Tier 16 citation fingerprint features from a CitationData.

    Returns raw values in their natural units; normalisation to [0, 1] is
    applied by pipeline.py via NORM_BOUNDS.
    """
    return {
        "signal_verb_entropy": signal_verb_entropy(cd),
        "signal_verb_assertiveness": signal_verb_assertiveness(cd),
        "source_loyalty_index": source_loyalty_index(cd),
        "block_quote_rate": block_quote_rate(cd),
        "citation_density_cv": citation_density_cv(cd),
        "ibid_usage_rate": ibid_usage_rate(cd),
        "citation_position_pref": citation_position_pref(cd),
        "paraphrase_density": paraphrase_density(cd),
    }
