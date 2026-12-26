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
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field
from difflib import get_close_matches
from functools import lru_cache

from . import carried_sources as _carried
from . import citation_roster as _roster
from . import feature_flags as _ff
from .preprocess import _BACKMATTER_HEADING, CitationData, _indent_blocks
from .quotes import quote_spans, typed_quote_spans
from .rarefaction import expected_different_share
from .sources_v3 import doctrine_word
from .text_rules import (
    _OPENS_A_SENTENCE,
    ABBREVIATIONS,
    LETTER,
    UPPER,
    is_heading_block,
    paragraph_spans,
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
#: note, stress, add, reply, warn as state; assume, suspect as believe. Added
#: 2026-12-24 from a second set of unseen papers, by the same rule: call,
#: recall, recount, complain, rule, caution, hold, predict, recommend, estimate,
#: discuss, define as state; discover as find; and remind as acknowledge (what
#: one is reminded of is taken as true), remember as recall.
_FACTIVE = (
    "show demonstrate prove establish find reveal confirm point acknowledge admit concede "
    "recognize recognise discover remind"
).split()
_ATTRIBUTED = (
    "argue claim maintain contend state say write explain describe observe report conclude "
    "insist assert emphasize emphasise stress highlight note remark comment mention declare "
    "affirm add reply respond warn tell call recall recount complain rule caution hold predict "
    "recommend estimate discuss define remember"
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
    "tell": ("told",),
    "hold": ("held",),
    "admit": ("admitted", "admitting"),
    "recall": ("recalled",),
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
    "podcast handbook manual guide pamphlet brochure letter letters "
    "diary journal entry chapter passage verse".split()
)
#: "Site" is a website only in a paper that speaks of one.
_WEB_TALK = re.compile(r"\bweb\s?(?:site|page)s?\b|\bonline\b|\w\.(?:com|org|net|edu|gov)\b", re.I)
#: People cited for what they know, when a bracket or note says who they are:
#: "One physician has argued ... (Lee, 2017)".
_EXPERT_NOUN = re.compile(
    r"(?:\w{3,}(?:ist|ists|ian|ians)|physicians?|doctors?|experts?|professors?|engineers?|"
    r"lawyers?|analysts?|reporters?|editors?|observers?|labs?|teams?|works?|projects?|"
    r"experiments?|trials?|polls?|analys[ie]s|reviews?|records?|minutes|census|transcripts?|"
    r"interviews?|surveys?|investigations?)$"
)
#: What a court says, in a paper that cites a case.
_COURT_NOUNS = frozenset("court courts justice justices judges majority opinion dissent".split())
#: Works a paper is about: "the novel shows that ..." has the source as subject.
_WORK_NOUNS = frozenset("novel novella memoir autobiography biography poem play story".split())
#: A text already introduced: "the book says" points back to it.
_ONE_TEXT = frozenset("book text article essay paper report".split())
_SITE_NOUNS = frozenset("website webpage site blog page homepage".split())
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
#: The chapter in small Roman numerals, as older books print it: "Rom. v. 3".
_ROMAN_CHAPTER = r"(?-i:[ivxlc]{1,7}\.\s*)"
_SCRIPTURE_PART = re.compile(
    r"(?:[1-3]\s?)?(?:"
    + _BIBLE_BOOKS
    + r")\.?\s+(?:\d+:\d+|"
    + _ROMAN_CHAPTER
    + r"\d{1,3})(?:[-\u2013]\d+)?"
    r"(?:,\s*\d+(?:[-\u2013]\d+)?)*(?:,?\s+[A-Z]{2,5}\b)?"  # "Luke 10:29, KJV"
)
#: Chapter and verse alone, "(10:34-35)", in a paper that cites the Bible. Not
#: a poem's lines, "(l. 119)", "(ll. 81-82)", nor "about", "(c. 500)".
_VERSE_ONLY_PART = re.compile(
    r"(?:\d{1,3}:|(?!(?:ll?|c)\.)"
    + _ROMAN_CHAPTER
    + r")\d{1,3}(?:[-\u2013]\d{1,3})?(?:,\s*\d{1,3})*"
)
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
_PAGE_RANGE = r"\d{1,4}[a-z]?(?:\s?[-\u2013]\s?\d{1,4}[a-z]?)?"
_PAGE_LIST = _PAGE_RANGE + r"(?:(?:,\s*(?:and\s+|&\s*)?|\s+and\s+|\s*&\s*)" + _PAGE_RANGE + r")*"
_LINE_LOCATOR = r"(?:lines?|ll?\.|stanzas?|st\.)"
_LOCATOR = (
    r"(?:pp?\.?|pgs?\.?|pages?|paras?\.?|paragraphs?|par\.|ch\.?|chap\.|chapters?|"
    + _LINE_LOCATOR
    + r")"
)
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
    _LOCATOR + r"\s*" + _PAGE_LIST + r"|\d{1,3}[a-z]?(?:[-\u2013]\d{1,3}[a-z]?)?"
    r"(?:(?:,\s*|\s+and\s+)\d{1,3}(?:[-\u2013]\d{1,3})?)*|[ivxl]{2,7}(?:[-\u2013][ivxl]{1,7})?",
    re.IGNORECASE,
)
#: Lines of a poem: "(lines 12-14)".
_LINES_PART = re.compile(_LINE_LOCATOR + r"\s*" + _PAGE_LIST, re.IGNORECASE)
#: What stands after the name in a bracket, peeled off from the right.
_TAIL_PIECE = re.compile(
    r"[\s,.:]*(?:(?<![\w.])(?P<year>" + _YEAR + r"|n\.\s?d\.?(?:-[a-z])?|in\s+press|forthcoming)"
    r"|(?<![\w.])(?P<act>act\s+(?:\d+|[ivx]+)|scene\s+(?:\d+|[ivx]+)|sc\.\s*\d+|"
    r"\d{1,2}\.\d{1,2}(?:\.\d{1,4}(?:[-\u2013]\d{1,4})?)?)"
    r"|(?<![\w.])(?P<line>" + _LINE_LOCATOR + r"\s*" + _PAGE_LIST + r")"
    r"|(?<![\w.])(?P<loc>(?:(?:vol|no|sec|loc|slide|verse|v"
    r"|table|fig|figure)s?\.?|section|\u00a7+|" + _LOCATOR + r")\s*\d[\d.,\s\-\u2013]{0,20})"
    r"|(?<![\w.])(?P<num>\d{1,4}(?:\s?[-\u2013]\s?\d{1,4})?))[\s.]*$",
    re.IGNORECASE,
)
_NAME_HEAD = re.compile(
    r"(?:(?:"
    + _CAP_WORD
    + r"|["
    + UPPER
    + r"]{2,}|(?:["
    + UPPER
    + r"]\.\s?)+|of|for|the|and|on|in|to|a|"
    r"an|at|with|from|&|et|al\.?|eds?\.|trans\.|de|del|la|van|von|der|den|al|bin|ibn)(?:[,:]?\s+|$)){1,14}$"
)
_TOLD_WRITER = re.compile(
    r"(?P<name>[" + UPPER + r"][^,]{1,60}),\s+(?:personal|email|phone)\s+"
    r"(?:communication|interview|correspondence)\b.*",
    re.IGNORECASE,
)
#: Places before a year or number are where and when, not who.
_PLACES = frozenset(
    "alabama alaska arizona arkansas california colorado connecticut delaware florida hawaii idaho "
    "illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan "
    "minnesota mississippi missouri montana nebraska nevada ohio oklahoma oregon pennsylvania "
    "tennessee texas utah vermont wisconsin wyoming england britain france germany italy spain "
    "russia china japan india canada mexico australia ireland scotland europe africa asia america "
    "london paris rome berlin boston chicago".split()
)
#: The year of a source the sentence names: "Vance (2015)", "(2015, p. 9)".
_YEAR_PART = re.compile(
    r"(?:" + _YEAR + r"|n\.\s?d\.)(?:,\s*" + _LOCATOR + r"?\s*" + _PAGE_LIST + r")?"
)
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
_PAREN_LEAD = re.compile(
    r"^(?:(?:see(?:\s+also)?|cf\.|e\.g\.,?|for\s+example,?|(?:as\s+)?(?:qtd\.?|quoted|cited|"
    r"reported)\s+in),?\s+)+",
    re.I,
)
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
_CODE_BEFORE = re.compile(r"(?:-|\b)[A-Za-z]$")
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
    #: Where in the body each sentence that credits a source starts, those
    #: inside a set-off quotation left out (source_integration_style reads it).
    #: Also a sentence that carries a source on without naming it ("she adds
    #: that", "the chorus states"), which is no citation (``carried_sources``).
    source_starts: tuple[int, ...] = ()
    #: For the evidence page's examples only, never counted. ``sentences[k]`` is
    #: the body range of the sentence a ``Citation`` calls ``k + 1``;
    #: ``credited`` lists the credited sentences as (that number, quotes none of
    #: the source's words); ``other_verb_at`` runs beside ``other_verbs``.
    sentences: tuple[tuple[int, int], ...] = ()
    credited: list[tuple[int, bool]] = field(default_factory=list)
    other_verb_at: list[int] = field(default_factory=list)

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


#: Several numbered sources in one bracket, or one with its page.
_MARKED_TOGETHER = re.compile(
    r"(?<=\S)\s?\[(?:(?P<many>\d{1,3}(?:\s?,\s?\d{1,3}){1,6})"
    r"|(?P<one>\d{1,3}),\s?(?:pp?|pgs?|ch|sec|fig)\.[^\[\]\n]{1,20})\]"
)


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
        if m.group(1) and _CODE_BEFORE.search(body, max(0, m.start() - 12), m.start()):
            continue  # "SGR-A1", "B2"
        if digits.isdigit():
            found = (m.start(), m.end(), int(digits))
            (bracketed if m.group(2) and int(digits) in numbers else cands).append(found)
    for m in _MARKED_TOGETHER.finditer(body):  # "[1, 4]", "[2, p. 14]"
        many = [int(n) for n in re.findall(r"\d+", m.group("many") or m.group("one"))]
        if all(n in numbers for n in many):
            bracketed += [(m.start(), m.end(), n) for n in many]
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
    whole_names: dict[str, str] = field(default_factory=dict)  # that name in full -> source
    about: set[str] = field(default_factory=set)  # titles the text calls a novel, a poem ...
    poem: str | None = None  # the poem the paper is about: its numbers are lines
    fiction: bool = False  # it is about a novel, a play or a poem, listed or not
    memoir: str | None = None  # ... or the life its author tells: "she" may be the author
    court: bool = False  # the paper cites a court case
    roster: _roster.Roster | None = None
    listed: bool = False  # has a list of sources or notes: other names are not sources
    web: bool = False  # the paper speaks of websites: "the site" is one
    works: bool = False  # no list, but the text says which work it is about
    story: bool = False  # ... and it is a novel, play or poem: other names are characters
    #: source -> the pages its listed entries run over ("pp. 12-19"); a source with
    #: an entry that gives none has no limits and is not here
    pages: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    kin: frozenset[str] = frozenset()  # the writer's own people, in a paper that cites nobody

    def has_page(self, source: str | None, page: int | None) -> bool:
        """Page 150 is not in an article that runs from page 12 to 19."""
        spans = self.pages.get(source or "")
        return page is None or not spans or any(a <= page <= b for a, b in spans)

    def add_organisation(self, name: str) -> str:
        """An organisation goes by the last word of its name, or by all of it
        when another one has that word already (two "... Institute"s)."""
        name = " ".join(name.split())
        low = name.lower()
        if low in self.whole_names:
            return self.whole_names[low]
        last = low.split()[-1]
        key = last if last not in self.authors else low
        self.whole_names[low] = key
        self.whole.setdefault(last, low)
        self.authors.setdefault(last, key)
        return key

    @property
    def only(self) -> str | None:
        """The one source of a paper that lists one, or is about one work."""
        found = set(self.authors.values()) | set(self.titles.values())
        return next(iter(found)) if (self.listed or self.works) and len(found) == 1 else None


_ENTRY_NUMBER = re.compile(r"^\W*?(?:\[(\d{1,3})\]|(\d{1,3})[.)])\s+")
_ENTRY_DATE = re.compile(r"^\W*(?:\(?(?:" + _YEAR + r"|n\.\s?d\.)[^)\n]{0,30}\)\W*)?")
_ENTRY_BY = re.compile(
    r"(?P<title>[^.,\n]{3,100}?),?[\"\u201d]?,?\s+by\s+(?P<by>(?:["
    + UPPER
    + r"]\.?\s+){0,2}"
    + _CAP_WORD
    + r"(?:\s+"
    + _CAP_WORD
    + r"){0,2})"
)
#: The pages an article or chapter runs over, at the end of its entry.
_ENTRY_PAGES = re.compile(r"(?<![\d\-\u2013])(\d{1,4})\s?[-\u2013]\s?(\d{1,4})\.?\s*$")
_TITLE_END = re.compile(r"[.?!,]?[\"\u201d]|[.?!](?=\s|$)|,\s|\s\(")
# Marks around the word on its own line only: \W would run over line ends and
# read a long run of blank lines again from each of them.
_NOTES_HEADING = re.compile(r"^[^\w\n]*(?:end|foot)?notes?[^\w\n]*$", re.IGNORECASE | re.MULTILINE)


#: A heading spelled wrong, "sorces" or "Refrences", in the paper's second half.
_SHORT_LINE = re.compile(
    r"^[ \t]*(?P<words>[A-Za-z]{5,14}(?:[ \t]+[A-Za-z]{4,10})?)[ \t]*:?[ \t]*$", re.M
)
_LIST_HEADINGS = ("sources", "references", "bibliography", "works cited", "work cited", "citations")


def _list_span(text: str) -> tuple[int, int] | None:
    """The paper's list of sources (after its last such heading, up to the
    notes or an appendix), or None. "Sources" alone in the first 40% of the
    text is a section of the paper."""
    from .preprocess import _LIST_OF_SOURCES

    heads = [
        m
        for m in _LIST_OF_SOURCES.finditer(text)
        if m.start() >= 0.4 * len(text) or not re.fullmatch(r"\W*sources?\W*", m.group(0), re.I)
    ] or [
        m
        for m in _SHORT_LINE.finditer(text, len(text) // 2)
        if get_close_matches(" ".join(m.group("words").lower().split()), _LIST_HEADINGS, 1, 0.8)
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


_INITIALS_FIRST = re.compile(
    r"^(?:[" + UPPER + r"]\.[\s\-]?){1,3}(?P<name>[" + UPPER + r"][" + LETTER + r"'\u2019\-]+)"
)
_CO_INITIALS = re.compile(
    r"\b(?:and|&)\s+(?:[" + UPPER + r"]\.[\s\-]?){1,3}([" + UPPER + r"][" + LETTER + r"'\u2019\-]+)"
)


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
    without_pages: set[str] = set()
    for entry in entries:
        src.words.update(w.lower() for w in re.findall(r"\b" + _CAP_WORD, entry))
        number = _ENTRY_NUMBER.match(entry)
        body = entry[number.end() :] if number else entry.lstrip("*-\u2022 \t")
        first = _INITIALS_FIRST.match(body)
        if first:  # "T. Okonjo and M. Reyes, ...": numbered lists put the initials first
            family = first.group("name").lower()
            for other in _CO_INITIALS.findall(body[: first.end() + 60].split(",")[0]):
                src.authors.setdefault(other.lower(), other.lower())
                src.pairs.add((family, other.lower()))
            body = first.group("name") + ", " + body[first.end() :].lstrip(" ,")
        head = _ENTRY_AUTHORS_END.split(body, maxsplit=1)[0]
        name = head.split(",")[0].strip(" .")
        key = None
        found = _roster.cases(" " + body[:200])
        if found and found[0][0] <= 1:  # "Tinker v. Des Moines, 393 U.S. 503"
            src.titles.setdefault(found[0][2], found[0][2])
            continue
        site = _roster.WEB_IN_TEXT.match(body)
        if site:
            key = site.group("site").lower()
            src.whole_names[key] = key
            src.authors.setdefault(key, key)
            src.authors.setdefault(key.split(".")[0], key)
            continue
        # '"Later Bells" by Leo Castillo, ...': the title first, in many school lists.
        by = _ENTRY_BY.match(body)
        if by:
            key = _surname(by.group("by"))
            src.authors.setdefault(key, key)
            _add_title(src, by.group("title"), key)
            continue
        if re.search("[" + UPPER + "]", name) and len(name) > 1:
            if "," not in head and _roster.is_organisation(name):
                key = src.add_organisation(name)
            else:
                key = _surname(name)
                src.authors.setdefault(key, key)
            if " " in name and name[0].isupper():  # "Green Classroom, ...", "Farm Office. ..."
                src.whole.setdefault(_surname(name), name.lower())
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
                capitals = _roster.initials(name)
                if len(capitals) > 1:
                    src.authors.setdefault(capitals, key)
        rest = _ENTRY_DATE.sub("", body[len(head) :])
        title = _TITLE_END.split(rest, maxsplit=1)[0]
        _add_title(src, title, key or title.strip().lower())
        if number:
            src.numbers[int(number.group(1) or number.group(2))] = key
        if key:
            run = _ENTRY_PAGES.search(entry)
            first, last = (run.group(1), run.group(2)) if run else ("0", "0")
            last = first[: max(0, len(first) - len(last))] + last  # "301-18" is 301-318
            if 0 < int(first) < int(last):
                src.pages.setdefault(key, []).append((int(first), int(last)))
            else:
                without_pages.add(key)
    for key in without_pages:
        src.pages.pop(key, None)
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
_STORY_KINDS = "novel|novella|play|short story|story|poem|sonnet|ballad|graphic novel|film|movie"
_LIFE_KINDS = "memoir|autobiography|graphic memoir|diary"
_WORK_KINDS = _STORY_KINDS + "|" + _LIFE_KINDS + "|book|biography"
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
        # "Nine Blocks is a graphic memoir by Ana Ruiz about ..."
        _TITLE_RUN + r"\s+(?:is|was)\s+(?:an?|the)\s+(?:[a-z\-]+\s+){0,3}?(?P<kind>" + _WORK_KINDS
        + r")\s+(?:written\s+)?by\s+(?P<by>" + _NAME + r")",
        # "My book is Cold Rivers by Ann Smith.", "The novel I chose was ..."
        r"\b(?P<kind>" + _WORK_KINDS + r")\s+(?:(?:that|which)\s+)?(?:(?:I|we)\s+(?:\w+\s+){1,3}?)?"
        r"(?:is|was)\s+(?:called\s+|titled\s+)?" + _TITLE_RUN + r",?\s+by\s+(?P<by>" + _NAME + r")",
        # "Hatchet by Gary Paulsen is about a boy ..."
        _TITLE_RUN + r",?\s+by\s+(?P<by>" + _NAME + r"),?\s+(?:is|tells|follows)(?P<kind>)\s",
    )
)  # fmt: skip
#: "In her memoir The Quiet Kitchen, Ana Ruiz writes ...": whose memoir it is.
_AUTHOR_AFTER = re.compile(
    r"[\"\u201d]?,?[\"\u201d]?\s+(?:(?:the\s+)?(?:[a-z]+\s+){0,2})?(?P<by>"
    + _NAME
    + r")\s+(?:\w+ly\s+)?(?:"
    + _FORM_ALTERNATION
    + r")\b"
)
#: What a work is about, or how it goes, said of the work itself: the sentence
#: reports the source, as "X says" does. "The Glass Orchard has one blind
#: character" only mentions it.
_TELLS_CONTENT = re.compile(
    r"[\"\u201d]?,?[\"\u201d]?(?:\s+by\s+" + _NAME + r"\s*,?)?\s+(?:"
    r"(?:is|was)\s+(?:\w+\s+){0,2}about\b|(?:is|was)\s+an?\s+[^.;!?]{0,80}?\b(?:by|about)\b|"
    r"(?:tells|follows|describes|explores|traces|deals|focuses|covers|(?:starts|begins|opens|ends)\s+with)\b)"
)


_CRITIC = re.compile(
    r"\b(?:critic|scholar|historian|reviewer|professor|journalist|essayist|biographer|researcher)"
    r"s?,?\s+(?P<name>" + _NAME + r")|\b[Aa]ccording\s+to\s+(?P<to>" + _NAME + r")"
)
#: "In an online article, reporter Kwame Asante says ...": introduced as one who
#: writes or knows, so his later "Asante writes" is cited too.
_INTRODUCED = re.compile(
    r"\b(?:critic|scholar|historian|reviewer|journalist|essayist|biographer|researcher|reporter|"
    r"scientist|author|economist|psychologist|biologist|philosopher|theologian|columnist)"
    r"s?,?\s+(?:named\s+)?(?:(?:Dr|Prof)\.?\s+)?(?P<name>"
    + _NAME
    + r")\s+(?:\w+ly\s+)?(?:"
    + _FORM_ALTERNATION
    + r")\b"
)


#: Students call a novel a book; these words say which kind it is.
_STORY_TALK = re.compile(
    r"\b(?:novel|main\s+characters?|characters?|narrator|protagonist|antagonist|the\s+plot|fiction)\b"
    r"|\babout\s+(?:an?|the|two|three|four|some)\s+(?:[\w\-]+\s+){0,3}?(?:boys?|girls?|m[ae]n|wom[ae]n|"
    r"kids?|child|children|teenagers?|famil(?:y|ies)|brothers?|sisters?|friends?|orphans?|dog|horse)\b"
)


_RELATIVE = (
    r"(?:(?:great|step|half)[\s\-])*(?:grand)?(?:mother|father|parent|son|daughter|ma|pa|mom|dad|mum)|"
    r"(?:(?:great|step|half)[\s\-])*(?:grandma|grandpa|granny|nana|abuela|abuelo|brother|sister|"
    r"uncle|aunt|auntie|cousin|nephew|niece|husband|wife)"
)
#: The writer's own people: "my great-uncle Rui", "Aunt Paula", "I talked to Mrs.
#: Tran", "Luis told me". Naming them tells what happened; it cites nobody, unless
#: the paper gives the talk as a source, in a bracket or a list.
_OWN_PEOPLE = re.compile(
    r"\b(?:(?:[Mm]y|[Oo]ur)\s+(?:\w+\s+)?(?:" + _RELATIVE + r"|friend|neighbou?r|teacher|coach|"
    r"boss)(?:'s\s+\w+)?,?\s+(?:(?:named|called)\s+)?"
    r"|(?:Aunt|Auntie|Uncle|Grandma|Grandpa|Granny|Cousin|Nana)\s+"
    r"|\b(?:I|we|We)\s+(?:\w+\s+)?(?:talked\s+(?:to|with)|spoke\s+(?:to|with)|interviewed|asked|visited)"
    r"\s+(?:(?:Mr|Mrs|Ms|Dr)\.?\s+)?)(?P<name>" + _CAP_WORD + r"(?:\s+" + _CAP_WORD + r"){0,2})"
    r"|\b(?P<teller>" + _CAP_WORD + r"(?:\s+" + _CAP_WORD + r")?)\s+(?:\w+\s+)?"
    r"(?:told|tells)\s+(?:me|us)\b"
)
#: Brackets that say a paper cites: with one of them it is no story of the family.
_CITING_BRACKETS = frozenset({"date", "author", "web", "title", "talk", "law", "play", "ibid"})


def _works_named(src: _Sources, text: str) -> None:
    """The work the text says it is about, with its author when the sentence
    gives one: in a paper without a list of sources, the source its pages alone
    point to. In an essay on a novel, a play or a poem that gives bare pages,
    every other name is a character until a bracket, "according to" or a word
    like "critic" says otherwise. A list settles the source; then only the kind
    of the work is taken from the text."""
    for rx in _ABOUT_A_WORK:
        for m in rx.finditer(text):
            title = " ".join((m.group("quoted") or m.group("title")).split()).lower()
            by = m.group("by")
            kind = m.group("kind") or ""
            if title.split()[0] in _NOT_AUTHORS or "bible" in title:
                continue
            if re.fullmatch(_BIBLE_BOOKS, title, re.IGNORECASE):
                continue
            key = src.titles.get(title)
            if key is None:
                if src.listed:
                    continue
                if not by and (after := _AUTHOR_AFTER.match(text, m.end())):
                    by = after.group("by")
                key = _surname(by) if by else title
                if by:
                    src.authors.setdefault(key, key)
                src.titles[title] = key
                src.works = True
            src.about.add(title)
            src.fiction = (
                src.fiction
                or bool(re.fullmatch(_STORY_KINDS, kind))
                or bool(kind in ("book", "") and _STORY_TALK.search(text))
            )
            if kind in ("poem", "sonnet", "ballad"):
                src.poem = src.poem or key
            elif re.fullmatch(_LIFE_KINDS, kind):
                src.memoir = src.memoir or key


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
#: ... but a source can say a thing: "Kaplan says the same thing".
_SAYS_IT = frozenset({"say", "think", "believe"})
_FINDS = frozenset({"show", "find", "report", "reveal", "confirm", "demonstrate"})
#: "writes on page 4 that", "explains in the caption, "I was ten ..."".
_THEN_THAT = re.compile(
    r"(?:(?:on\s+page\s+\d+|in\s+\d{4}|in\s+(?:[\w'\u2019]+\s+){0,3}?(?:book|article|chapter|essay|"
    r"report|study|paper|introduction|preface|interview|speech|letter|review)(?:\s+\d+)?),?\s+)?"
    r"(?:that|how|whether|why|what)\b",
    re.IGNORECASE,
)
_THEN_QUOTES = re.compile(
    r"\s+(?:in|on|at|of|about|to)\s+(?:[\w'\u2019]+\s+){0,6}[\w'\u2019]+,\s*[\"\u201c]"
)
_FROM_WHOM = re.compile(r"\s+(?:from|by|in|of)\s+(\w+)")
_NO_REPORT = frozenset({"anything", "nothing", "something", "much", "little"})
#: Verbs with an everyday life of their own, held to a stricter pattern: a
#: that-clause, a quotation, or a listed source with the right object.
_WITH_OBJECT = frozenset(
    {"call", "hold", "rule", "discuss", "caution", "discover", "recall", "define"}
)
_ONLY_THAT = frozenset({"hold", "rule", "caution", "discover"})
#: What anyone does in a story or a memory: only a source known from the list, a
#: note or a bracket reports with these ("Adler remembered that ...[3]").
_OF_A_KNOWN_SOURCE = frozenset({"remember", "remind"})
_SMALL_CLAUSE = frozenset({"oprd", "ccomp", "xcomp", "dobj"})
_OF_FROM = frozenset({"of", "from", "for", "by"})
_ON_A_SITE = frozenset({"on", "at", "from"})
#: "In the book it says ...": "it" is the book.
_IN_THE_BOOK = re.compile(
    r"\b(?:[Ii]n|[Oo]n)\s+(?:the|this|that|my|our|one|her|his|their)\s+(?:\w+\s+)?"
    r"(?:book|article|textbook|website|site|study|report|essay|magazine|video|paper|chapter|"
    r"documentary|introduction|afterword|preface|foreword),?\s+$"
)
_VERSE = re.compile(r"\b" + _SCRIPTURE_PART.pattern)
_SIGNAL_AFTER_NAME = re.compile(
    r"(?:\b(?P<first>" + _CAP_WORD + r")\s+(?:and|&)\s+)?\b(?P<name>" + _CAP_WORD + r")"
    r"(?:\s+et\s+al\.?)?(?P<aside>,\s[^,.;:()\"\u201c\u201d]{2,80},)?"
    r"(?:\s+(?:also|then|even|still|rightly|later|further|\w+ly))?\s+(?P<verb>"
    + _FORM_ALTERNATION
    + r")\b"
)


#: Texts of the Bible: with a verse or a Bible writer they are the Bible.
_BIBLE_TEXTS = frozenset({"gospel", "epistle", "psalmist", "psalm", "apostle"})
_SAYS_SO = re.compile(r"\s*(?:that|how|why|what|whether)\b|\s*[,:]?\s*[\"\u201c]", re.IGNORECASE)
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


_BY_TITLE = re.compile(
    r"\b[Aa]ccording\s+to\s+(?:(?:the|an?)\s+(?:\w+\s+){1,2}(?:called\s+|titled\s+)?)?"
    r"[\"\u201c](?P<title>[^\"\u201c\u201d]{2,80})[\"\u201d]"
)
_WHO_IS = re.compile(
    r"\b(?P<name>"
    + _CAP_WORD
    + r"),\s(?:an?|the|who|author)\s(?P<aside>[^,.;:()\"\u201c\u201d]{3,90}),\s"
    r"(?:\w+ly\s)?(?P<verb>" + _FORM_ALTERNATION + r")\b"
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


def _on_a_site(tok, sites: set[str]) -> str | None:
    """The web address a person writes on: "a teacher on schooltalk.example"."""
    for prep in tok.children:
        if prep.dep_ == "prep" and prep.lower_ in _ON_A_SITE:
            for site in prep.children:
                if site.dep_ == "pobj" and site.lower_ in sites:
                    return site.lower_
    return None


_ITS_IN_A_ROW = 50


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
            # ... but "I like that they admit this" is the writer about the source.
            mine = any(c.dep_ == "nsubj" and c.lower_ in {"i", "we"} for c in verb.head.children)
            if verb.dep_ != "ccomp" or not mine:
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
            if back == 1 and (same := self._goes_on(low, parsed)) is not None:
                # "She describes ... her mother. She writes": still the same person.
                return _Antecedents(self.src, self.sentences[:-1], self.bracketed[:-1], self.names)(
                    same
                )
            found = self._person(low, tokens, names)
            if found is not None:
                return found
            if cited:  # "Homework helps (Pruitt, 2020). He says ..."
                return True
        # In an essay on a memoir with nobody else about, "she" tells it.
        return low in {"he", "she"} and self.src.memoir is not None

    @staticmethod
    def _goes_on(pron: str, parsed):
        """The same pronoun, when it is the subject of the sentence before and
        nobody else is a subject there."""
        subjects = [t for t in parsed if t.dep_ in {"nsubj", "nsubjpass"}]
        first = next((t for t in subjects if t.head.dep_ == "ROOT"), None)
        if first is None or first.lower_ != pron:
            return None
        return None if any(t.pos_ == "PROPN" for t in subjects) else first

    def _source_name(self, tok, names) -> bool:
        low = tok.lower_
        if not tok.text[:1].isupper():
            return False
        if low in self.src.whole or (self.src.roster and low in self.src.roster.of_text):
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
            if plural and subject and self.src.roster and low in self.src.roster.of_text:
                return True  # "The Riders Association keeps count. They say ..."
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
            if plural and self.src.court:
                writer = writer or {low} & _COURT_NOUNS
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
                if low == "person" and any(c.lower_ in {"a", "any"} for c in tok.children):
                    continue  # "enough to keep a person pulling": nobody in particular
                if subject and not many and _PERSON_NOUN.fullmatch(low):
                    return bool(self.src.roster and _on_a_site(tok, self.src.roster.sites))
            elif many:
                clause = tok.head
                while clause.dep_ == "conj" and clause.head is not clause:
                    clause = clause.head
                if subject and clause.dep_ == "ROOT":
                    return False
                embedded = True
        return False if embedded and any(t.dep_ == "ROOT" for t in tokens) else None

    def _text(self, pron, back: int = 0) -> bool:
        """ "It" is the text that was the subject just before. ``back``: how many
        sentences opening with "it" were followed already; past
        ``_ITS_IN_A_ROW`` nothing is claimed, so no text can exhaust the stack."""
        if back > _ITS_IN_A_ROW:
            return False
        now = [t for t in self.sentences[-1] if t.i < pron.i]
        before = list(self.sentences[-2]) if len(self.sentences) > 1 else []
        for tokens in (now, before):
            for tok in reversed(tokens):
                if tok.dep_ not in {"nsubj", "nsubjpass"}:
                    continue
                low = tok.lower_
                if (
                    self.src.roster
                    and ({low} | {c.lower_ for c in tok.children if c.dep_ == "appos"})
                    & self.src.roster.of_text
                ):
                    return True
                # "A company called Bright Desk claims ... It also says"
                called = _name_after(tok.doc.text, tok.idx + len(tok.text))
                if (
                    called
                    and not _PERSON_NOUN.fullmatch(low)
                    and tok.pos_ == "NOUN"
                    and (
                        _surname(called) in self.src.authors
                        or (self.src.roster and _surname(called) in self.src.roster.of_text)
                    )
                ):
                    return True
                if tok.head.dep_ not in {"ROOT", "conj"}:
                    continue
                if low in {"none", "this", "that", "nobody", "everyone"}:
                    continue  # "... so none of that is allowed. It also says"
                if low == "it" and tokens is before:
                    return len(self.sentences) > 2 and _Antecedents(
                        self.src, self.sentences[:-1], self.bracketed[:-1], self.names
                    )._text(tok, back + 1)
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
    cited_before: bool = False,
) -> list[tuple[str | None, str | None, bool, bool]]:
    """Signal phrases in one sentence as (author, verb lemma, denied, cites).
    ``cites`` is False for a verb that brings in a source the sentence does
    not name ("the site claims"), or a second verb for a source it did:
    a reporting verb, no citation of its own.
    ``parsed`` is the sentence's spaCy parse when the caller made it already;
    ``after_source`` says the sentence before cited a source; ``voices`` are
    the Bible writers its brackets cite ("Luke writes ... (Luke 10:33)");
    ``bracketed`` says a bracket or note cites a source; ``quoted_in``, that
    the bracket is a "qtd. in"; ``refers`` says what a pronoun stands for;
    ``cited_before``, that the paper has cited something already."""
    if not _may_attribute(sentence):
        return []
    if parsed is None:
        nlp = _nlp()
        if nlp is None:  # pragma: no cover - spaCy missing
            return []
        parsed = nlp(sentence)
    quoted = _long_quotes(sentence)
    verse = _VERSE.search(sentence) or _READ_AS_VERSE in sentence
    loose = src.roster.loose if src.roster else {}
    sites = src.roster.sites if src.roster else set()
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
        dets = {c.lower_ for c in tok.children}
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
        # "an article in the Lakeview Ledger", "a report from the World Bank"
        of = _FROM_WHOM.match(sentence, tok.idx + len(tok.text))
        if (
            of
            and of.group(1)[0].isupper()
            and (of.group(1).lower() in loose or of.group(1).lower() in src.authors)
        ):
            owners += [t for t in parsed if t.idx == of.start(1)]
        if is_source:  # "The author of Cold Rivers, Ann Smith, says"
            owners += [c for c in tok.children if c.dep_ == "appos" and c.lower_ in src.authors]
        owner = owners[0].text.lower() if owners else None
        if low in _BIBLE_TEXTS and (verse or voices or owner in _BIBLE_VOICES):
            return True, "bible", True
        points = (
            {low, tok.lower_} & _POINTING_NOUNS
            or (low == "site" and src.web)
            or (low in _WORK_NOUNS and src.about and dets & {"the", "this"})
            or (low in {"line", "stanza"} and src.poem)
        )
        if _PERSON_NOUN.fullmatch(low) and (site := _on_a_site(tok, sites)):
            return True, site, True  # "A nurse on healthylives.example wrote that ..."
        if low in _SITE_NOUNS:
            # "the website of the Soil Club", "the compost page, RotRight.org"
            for prep in (c for c in tok.children if c.dep_ == "prep" and c.lower_ in _OF_FROM):
                owners += [c for c in prep.children if c.dep_ == "pobj" and c.pos_ == "PROPN"]
            owners += [c for c in tok.children if c.dep_ == "appos" and c.lower_ in src.authors]
            owners += [c for c in tok.children if c.dep_ == "appos" and c.lower_ in loose]
            if dets & {"its", "their"}:  # "The Parks Office gives grants, and its website says"
                owners += [
                    t
                    for t in parsed[: tok.i]
                    if t.lower_ in loose or t.lower_ in src.roster.of_text
                ][-1:]
            if owners:
                name = owners[0].text.lower()
                return True, src.authors.get(name, name), True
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
            if is_source and owner is None and {low, tok.lower_} & _WRITER_NOUNS:
                spoken = sentence.lower()  # "The author of Cold Rivers says"
                owner = next((k for t, k in src.titles.items() if " " in t and t in spoken), None)
            if is_source:
                # "The book says", once the paper has cited one: that book.
                back = (
                    owner is None and cited_before and low in _ONE_TEXT and dets & {"the", "this"}
                )
                # "The authors caution that ...": whom it means was named before.
                back = back or (
                    owner is None
                    and cited_before
                    and bool({low, tok.lower_} & _WRITER_NOUNS)
                    and dets & {"the", "these", "both"}
                )
                return True, owner, not back
            new = any(c.lower_ in {"a", "an", "one", "another"} for c in tok.children)
            back = cited_before and dets & {"the", "our", "my", "this"}
            return True, owner, bool(owner) or new or (low == "textbook" and not back)
        if low == "evidence" and (cited_before or src.listed) and not own:
            return True, None, False  # "The evidence suggests that ...": all the sources
        if src.court and low in _COURT_NOUNS:
            return True, None, False  # "The justices ruled ... (Tinker v. Des Moines, 1969)"
        # "The parent group Connected Kids argues", "reporter Dana Whitfield"
        apposed = any(c.dep_ == "appos" and c.pos_ == "PROPN" for c in tok.children) or (
            tok.dep_ in ("compound", "nmod") and tok.head.pos_ == "PROPN"
        )
        if name and apposed and not own:
            listed = known(name)
            if listed or not (src.listed or src.story):
                return True, listed or _surname(name), True
        if owner and _EXPERT_NOUN.match(tok.lower_) and (owner in loose or owner in src.authors):
            return True, src.authors.get(owner, owner), True  # "a poll by the Pew Center"
        if bracketed and not own and _EXPERT_NOUN.match(tok.lower_):
            return True, None, False
        if bracketed and low in _SITE_NOUNS:  # "our own news page reports ... (lakenews.org)"
            return True, None, False
        # "The board acknowledged", once "the School Board (2021)" is a source.
        if tok.lower_ in src.whole and any(c.lower_ == "the" for c in tok.children):
            return True, None, False
        return False, None, False

    said_by = False  # reading the name after "according to"

    def source_token(tok) -> tuple[bool, str | None, bool]:
        """Is ``tok`` a source, its author surname if it names one, and
        whether naming it cites it."""
        name = tok.text.lower()
        if tok.text[:1].isupper() and name in src.authors:
            return True, src.authors[name], True
        if name in src.kin and tok.text[:1].isupper():
            return False, None, False  # "Celeste says that is not true": the writer's aunt
        if name in voices and tok.text[:1].isupper():
            return True, "bible", True
        if name in {"et", "al", "al.", "."}:  # "Shapiro et al. noted"
            et = next((t for t in reversed(parsed[: tok.i + 1]) if t.lower_ == "et"), None)
            return (
                source_token(parsed[et.i - 1]) if et is not None and et.i else (False, None, False)
            )
        if (tok.tag_ == "NNPS" and name not in loose and not said_by) or name == "states":
            return False, None, False  # "Westerners believe", "Baptists have held"
        if src.court and (loose.get(name, name).split()[-1] in _COURT_NOUNS):
            return True, None, False
        if name in loose:  # an organisation or a web address no list has
            if name in sites:
                return True, name, True
            if src.story or (src.listed and tok.head.tag_ == "VBD"):
                return False, None, False  # what it did, not what it says
            return True, name, True
        if tok.pos_ == "PROPN" and name not in SOURCE_NOUNS:
            if verse and name in _BIBLE_VOICES:
                return True, "bible", True
            if name in _NOT_AUTHORS:
                return False, None, False
            if src.listed and said_by and not src.fiction:
                return True, name, True  # "According to Dr. Hale, ...", left off the list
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
            for by in (c for c in tok.children if c.dep_ == "agent" and lemma != "call"):
                for agent in (c for c in by.children if c.dep_ == "pobj"):
                    if agent.text.lower() in src.authors:
                        out.append((src.authors[agent.text.lower()], lemma, denied, True))
            # Active subject only: "Courtesy is said to be ..." names no source.
            subject, its_own = subject_of(tok)
            if subject is None:
                continue
            # "She argues ...": the source named just before, but no citation.
            pronoun = refers is not None and _PRONOUN.fullmatch(subject.text) is not None
            in_it = (
                pronoun and subject.lower_ == "it" and _IN_THE_BOOK.search(sentence[: subject.idx])
            )
            if pronoun:
                named_here = frozenset(a for a, *_ in out if a and a != "bible")
                ok, author, cites = bool(in_it) or refers(subject, named_here), None, False
            else:
                ok, author, cites = source_token(subject)
            if not ok:
                continue
            cited = pronoun or subject.text.lower() in src.authors
            if not its_own and not (cited or subject.pos_ == "NOUN"):
                continue  # "Tom sat down and said that he was tired"
            if lemma in _OF_A_KNOWN_SOURCE and not (cited or author in src.authors):
                continue
            raw_after = sentence[tok.idx + len(tok.text) :]
            if lemma == "point":
                raw_after = re.sub(r"^\s*out\b", "", raw_after, flags=re.IGNORECASE)
            after = raw_after.lstrip(" ,:")
            # It reports what the source says: a clause ("argues that ...",
            # also when the parser misses it), a quotation or a colon, "As
            # Smith notes,", or, for a source noun ("a study confirms this
            # pattern") or a listed author ("Smith describes two stages",
            # "writes about sleep"), an object.
            says_that = bool(_THEN_THAT.match(after))
            takes_clause = (
                says_that
                # "Farrow thinks so": "so" stands for the whole clause
                # (Halliday and Hasan 1976, clausal substitution).
                or (cited and bool(re.match(r"so\b\s*(?:[.,;!?]|too\b|$)", after)))
                or any(c.dep_ == "ccomp" for c in tok.children)
                or raw_after.lstrip(" ,").startswith(":")
            )
            if (
                lemma == "call"
                and tok.tag_ == "VBN"
                and not any(c.dep_ in {"aux", "auxpass"} for c in tok.children)
            ):
                continue  # "an article called Crash"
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
            if lemma == "define" and tok.tag_ != "VBZ":
                continue
            quotes = after[:1] in "\"\u201c'\u2018" or bool(_THEN_QUOTES.match(raw_after))
            if raw_after[:1] == "," and (cited or tok.tag_ == "VBZ"):
                # "A year later, Asante writes, the same man came back."
                takes_clause = takes_clause or sentence[: subject.idx].rstrip().endswith(",")
            has_object = (
                (lemma not in _NEEDS_CLAUSE or (cited and lemma in _SAYS_IT))
                and any(c.dep_ == "dobj" and c.lower_ not in _NO_REPORT for c in tok.children)
            ) or (cited and bool(re.match(r"(?:about|of|on|against|for)\b", after)))
            subject_is_text = False
            if lemma in _WITH_OBJECT and not says_that and not quotes:
                # "Keane calls this a trap" names it; "Smith calls Lee", "holds
                # a cup" and "the club discusses money" report nothing.
                named_so = any(c.dep_ in _SMALL_CLAUSE for c in tok.children)
                if lemma == "define":  # "Merriam-Webster defines courage as ..."
                    if " as " not in after[:120]:
                        continue
                    has_object, subject_is_text = True, True
                elif not cited or (lemma == "call" and not named_so) or lemma in _ONLY_THAT:
                    continue
            if not cited:
                if tok.tag_ == "VBG" and not any(c.dep_ == "aux" for c in tok.children):
                    continue  # "It comes from Lucy explaining how they live"
                if lemma == "discover" and subject.pos_ == "PROPN" and tok.tag_ == "VBZ":
                    continue  # a character finds something out
                if lemma == "find" and not re.match(r"\s*,?\s*that\b", raw_after):
                    continue  # "found that ..." reports; "found him seated" does not
                if subject.i > tok.i and tok.tag_ == "VBD":
                    continue  # a story's dialogue tag ('"I see," said Archie')
            if pronoun:
                past = tok.tag_ in {"VBD", "VBN"}
                if past and lemma in _DEEDS and not (says_that or quotes or its_clause):
                    continue  # "He found a job", "found it difficult to go on"
            # "One small project showed the same pattern (Brandt, 2014)."
            one_bracketed = bracketed and not cites and lemma in _FINDS and tok.dep_ == "ROOT"
            if pronoun:
                pass
            elif one_bracketed and has_object:
                pass
            elif not (takes_clause or quotes) and not (
                # "The author stresses the cost" reports, named before or not.
                (cites or subject.lemma_.lower() in _WRITER_NOUNS) and (its_own or cited)
            ):
                continue  # "the documentary showed guns", "a writer who sits and writes"
            if not (
                takes_clause
                or as_clause
                or quotes
                or (has_object and (cited or subject_is_text or subject.pos_ != "PROPN"))
                or (one_bracketed and has_object)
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
                said_by = True
                ok, author, cites = source_token(end if nxt.pos_ == "PROPN" else nxt)
                said_by = False
                if ok and cites:  # not "according to law", "according to Act of Congress"
                    out.append((author, None, False, True))
                break
    # A listed author straight before a reporting verb is a signal phrase even
    # when the parser reads the verb as a noun ("Rowan claims sleep matters").
    for m in _SIGNAL_AFTER_NAME.finditer(sentence):
        name = (m.group("first") or m.group("name")).lower()
        author = src.authors.get(name) or (name if name in sites else None)
        lemma = _VERB_FORMS[m.group("verb")]
        then = sentence[m.end() :]
        if (
            author
            and (
                lemma not in _NEEDS_CLAUSE
                or _SAYS_SO.match(then)
                or (lemma in _SAYS_IT and re.match(r"\s+\w+,?\s+\w", then))
            )
            and (lemma not in _WITH_OBJECT or _SAYS_SO.match(then))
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
    for m in _BY_TITLE.finditer(sentence):  # 'According to "Why We Yawn," fish yawn.'
        title = " ".join(m.group("title").split()).strip(",").lower()
        out.append((src.titles.get(title, title), None, False, True))
    # "Dana Ito, a sleep doctor at Elm Hospital, says that ...": the aside says
    # why she is cited, whatever the list holds.
    for m in _WHO_IS.finditer(sentence):
        lemma = _VERB_FORMS[m.group("verb")]
        if (
            m.group("verb") != lemma
            and not re.search(r"\bm(?:y|ine)\b|\bour\b", m.group("aside"))
            and any(_EXPERT_NOUN.match(w) or w in _WRITER_NOUNS for w in m.group("aside").split())
            and _SAYS_SO.match(sentence[m.end() :])
            and not any(a <= m.start() < b for a, b in quoted)
            and not src.story
        ):
            name = m.group("name").lower()
            author = src.authors.get(name, name)
            out = [e for e in out if e[:2] != (None, lemma)]
            if author not in {a for a, *_ in out}:
                out.append((author, lemma, False, True))
    if src.roster:
        out = [(src.roster.source_of(a), *rest) for a, *rest in out]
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
    "law" (U.S. Const. amend. IV), "web" (zoofacts.org), "ibid", and "page",
    "line", "scene" (1.2), "year" and "verse" (10:34), which need the source from
    around them.
    ``sources``: capitalised words of the paper's list, when it has one."""
    return [part[:4] for part in _bracket_parts(sentence, sources)]


_QURAN = "qur'an"
_QURAN_PART = re.compile(
    r"(?:the\s+)?(?:(?:Holy\s+)?(?:Qur['\u2019]?an|Koran)|Q\.?|S[u\u016b]rah?(?:\s+[\w'\u2019\-]+)?),?"
    r"\s+\d{1,3}:\d{1,3}(?:[-\u2013]\d{1,3})?",
    re.IGNORECASE,
)
#: "(personal interview, 9 Mar. 2024)": the sentence says with whom, or nobody does.
_TALK_PART = re.compile(
    r"(?:personal|phone|telephone|email|in-person)\s+"
    r"(?:interview|communication|conversation|correspondence)\b.*",
    re.IGNORECASE,
)
#: A place in a film, "(00:31:05-00:31:58)". In any other paper it is a time.
_TIME_PART = re.compile(r"\d{1,2}:\d\d:\d\d(?:\s?[-\u2013]\s?\d{1,2}:\d\d:\d\d)?")
_A_FILM = re.compile(r"\b(?:[Dd]irected by|[Dd]ir\.|films?|movies?|documentary|episodes?)\b")


def _bracket_parts(sentence: str, sources: set[str], roster: _roster.Roster | None = None):
    """``_paren_parts`` with the name as written, or None, as a fifth item."""
    out = []
    for m in _PAREN.finditer(sentence):
        for part in (m.group(1) or m.group(2)).split(";"):
            part = _PAREN_LEAD.sub("", part.strip())
            found = _read_part(part, sources, roster) if part else None
            if found:
                out.append((m.start(), m.end(), *found))
    return out


def _read_part(part: str, sources: set[str], roster) -> tuple[str, str | None, str | None] | None:
    """(kind, author, name as written) of one part of a bracket: a shape both
    styles share is read whole; anything else is taken apart from the right,
    year, page, line or section first, and what is left must be a name."""
    if _IBID_PART.match(part):
        return "ibid", None, None
    if _SCRIPTURE_PART.fullmatch(part):
        return "scripture", "bible", None
    if _QURAN_PART.fullmatch(part):
        return "scripture", _QURAN, None
    if _TALK_PART.fullmatch(part):
        return "talk", None, None
    if _TIME_PART.fullmatch(part):
        return "time", None, None
    if _VERSE_ONLY_PART.fullmatch(part):
        return "verse", None, None
    if web := _WEB_PART.fullmatch(part):
        return "web", web.group("site").lower(), web.group("site")
    if play := _PLAY_PART.fullmatch(part):
        name = play.group("name")
        return "play", _surname(name) if name else None, name
    if _roster.LAW.fullmatch(part):
        const = re.search(r"\bConst", part)
        return "law", _roster.CONSTITUTION if const else _law_key(part), None
    if told := _TOLD_WRITER.fullmatch(part):
        return "date", _surname(told.group("name")), None
    case = _roster.cases(" " + part)
    if case and case[0][0] <= 1:
        dated = re.search(r"\b" + _YEAR + r"\b", part)
        return ("date" if dated else "author"), case[0][2], part[: case[0][1] - 1]
    part = re.sub(r"\s*\[[" + UPPER + r"]{2,10}\]", "", part)  # "World Bank [WB], 2020"
    if (pm := _APA_PART.fullmatch(part) or _MLA_PART.fullmatch(part)) is not None:
        name = pm.group("name")
        first = re.split(r",\s|,?\s+&\s+|\s+et\s+al", name)[0]
        whole = first
        if not re.search(r"\b(?:of|for|the)\b", first):  # not an organisation
            first = re.split(r"\s+and\s+", first)[0]
        if first.split()[0].lower() in _NOT_AUTHORS:
            return None
        if re.fullmatch(r"(?:" + _BIBLE_BOOKS + r")\.?", first.split()[0]):
            return "scripture", "bible", None
        kind = "date" if pm.re is _APA_PART else "author"
        surname = _surname(first)
        if surname not in sources and first.lower() in _PLACES:
            return None  # "(Ohio, 1918)"
        if kind == "author" and sources and surname not in sources:
            return None  # "(Apollo 11)" when the paper lists its sources
        return kind, surname, whole
    if _LINES_PART.fullmatch(part):
        return "line", None, None
    if _PAGE_PART.fullmatch(part):
        low = re.match(r"(\d+)\s?[-\u2013]\s?(\d+)", part)
        if low and len(low.group(1)) == len(low.group(2)) and int(low.group(1)) > int(low.group(2)):
            return None  # "(3-2)" is a score
        return "page", None, None
    if _YEAR_PART.fullmatch(part):
        return "year", None, None
    if (bm := _BARE_NAME_PART.fullmatch(part)) and _surname(bm.group("name")) in sources:
        return "author", _surname(bm.group("name")), bm.group("name")
    if roster is not None and (key := roster.key_of(part)):
        return "author", key, part
    if book := _TEXT_AND_PAGE.fullmatch(part):  # "(Life Science textbook, p. 112)"
        return "author", " ".join(book.group("text").lower().split()), None
    if (tm := _TITLE_PART.fullmatch(part)) and sources:
        return "title", tm.group("title").lower(), None
    return _take_apart(part, sources, roster)


#: A text with no author, by what it is, and a page: "(our textbook, page 9)".
_TEXT_AND_PAGE = re.compile(
    r"(?:(?:the|our|my|class)\s+)*(?P<text>(?:[\w'\u2019\-]+\s+){0,5}?(?:textbook|workbook|handbook|"
    r"handout|packet|encyclopedia|dictionary|atlas|pamphlet|brochure|manual|magazine|article|book)),?"
    r"\s+" + _LOCATOR + r"\s*" + _PAGE_LIST,
    re.IGNORECASE,
)


def _law_key(part: str) -> str:
    """ "20 U.S.C. \u00a7 1232g" and another section of title 20 are one law book."""
    code = re.search(r"\b(?:[" + UPPER + r"]\.\s?){2,}", part)
    return re.sub(r"\s", "", code.group(0)).lower() if code else "the law"


def _take_apart(part: str, sources: set[str], roster):
    kinds: set[str] = set()
    head = part
    for _ in range(5):
        tail = _TAIL_PIECE.search(head)
        if tail is None:
            break
        kinds.add(tail.lastgroup or "num")
        head = head[: tail.start()]
    head = head.strip(" ,.:")
    if not kinds:
        return None
    if not head:
        if "act" in kinds:
            return ("play" if re.match("[Aa]ct", part) else "scene"), None, None
        if "line" in kinds and "loc" not in kinds:
            return "line", None, None
        return ("page", None, None) if kinds <= {"loc", "num"} and "loc" in kinds else None
    quoted = re.match('["\u201c]([^"\u201c\u201d]{2,80}?),?["\u201d]$', head)
    if quoted:
        return ("title", quoted.group(1).lower(), None) if sources or "year" in kinds else None
    if roster is not None and (key := roster.key_of(head)):
        return ("date" if "year" in kinds else "author"), key, head
    # "Kaplan, 'Wired'" and "Harper Lee, To Kill a Mockingbird": the name first.
    first = re.split(r",\s|\s+(?:&|and)\s+|\s+et\s+al|\s+[\"\u201c]", head, maxsplit=1)[0].strip()
    first = first if not _roster.is_organisation(head) else head
    if not _NAME_HEAD.fullmatch(first) or not first[0].isupper():
        return None
    words = first.lower().split()
    if words[0].strip(".") in _NOT_AUTHORS or first.lower() in _PLACES or len(first) < 2:
        return None
    if re.fullmatch(r"(?:" + _BIBLE_BOOKS + r")\.?", first.split()[0]):
        return None
    surname = _surname(first.rstrip("."))
    if surname not in sources and not kinds & {"year", "loc", "act", "line"}:
        return None  # a bare number needs a name the list has
    if sources and surname not in sources and "year" not in kinds:
        return None
    if "act" in kinds and "year" not in kinds:
        return "play", surname, first
    return ("date" if "year" in kinds else "author"), surname, first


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
    # The same reading of marks as the cleaner's (quotes.removals), so a long
    # quotation that leaves the prose is always looked at here.
    long_quotes = (
        [(a, b) for a, b in typed_quote_spans(body) if len(body[a:b].split()) > 40]
        if _ff.text_v3()
        else quote_spans(body, 41)
    )
    for a, b in long_quotes:
        before = body[max(0, a - 3) : a]
        after = body[b : b + 60]
        cited = bool(_PAREN.search(after) and _paren_parts(after, set())) or bool(
            re.match(r"[.,;:!?]?\s*(?:\d{1,3}|[¹²³⁰⁴-⁹]+)(?=\s|$)", after)
        )
        if _SPEECH_BEFORE_QUOTE.search(before) or cited:
            spans.append((a, b))
    blocks = _paragraphs(body)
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


def _paragraphs(text: str) -> list[tuple[int, str]]:
    """The paper's paragraphs as (start offset, text): the split every habit
    shares, headings among them."""
    return [(a, text[a:b]) for a, b in paragraph_spans(text)]


def _line_blocks(text: str) -> list[tuple[int, str]]:
    """Runs of consecutive non-blank lines, as (start offset, text), for the
    entries of a list of sources, which are not paragraphs. A linear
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
    r"\s+(?=(?P<next>["
    + UPPER
    + r"]["
    + LETTER
    + r"]*|[a-z][\w\-]*\.(?:com|org|net|edu|gov|example)\b))"
)


_SHORT_FORM_END = re.compile(
    r"\b(?:" + "|".join(ABBREVIATIONS) + "|[" + UPPER + r"])\.$", re.IGNORECASE
)


def _sentence_ranges(
    text: str, sources: set[str], whole: list[tuple[int, int]] | None = None
) -> list[tuple[int, int]]:
    """Sentences of one block as ranges of ``text``. A quotation is never cut
    at a full stop inside it, nor a short bracket ("(Farrow pg. 12)"), and a
    citation typed after the full stop ("It rained. (Smith 4)") stays with the
    sentence it follows. One that ends a sentence with its full stop left out
    ("... square miles (Hanley 14) The average cage") still ends it. ``whole``
    are names with a full stop inside ("Tinker v. Des Moines"), never cut."""

    def is_open(a: int, b: int) -> bool:
        # the last name that starts before ``b`` (overlapping ones are joined)
        at = bisect_left(starts, b) - 1
        if at >= 0 and b < whole[at][1]:
            return True
        part = text[a:b]
        if part.count("\u201c") > part.count("\u201d") or part.count('"') % 2 == 1:
            return True
        last = part.rfind("(")
        return last > part.rfind(")") and bool(re.match(r"\([^()\n]{1,60}\)", text[a + last :]))

    joined: list[tuple[int, int]] = []
    for x, y in sorted(whole or []):
        if joined and x < joined[-1][1]:
            joined[-1] = (joined[-1][0], max(y, joined[-1][1]))
        else:
            joined.append((x, y))
    whole = joined
    starts = [x for x, _ in whole]
    pieces = []
    cursor = 0
    for sent in split_sentences(text):
        start = text.find(sent, cursor)
        cursor = start + len(sent)
        for m in _RUN_ON.finditer(text, start, cursor):
            word = m.group("next").lower()
            bracket = m.group("bracket")
            if (
                not bracket
                and (
                    (word[0].isascii() and "." not in word)  # "... the same. zoofacts.org says"
                    or _SHORT_FORM_END.search(text[max(0, m.start() - 30) : m.start() + 1])
                )
            ):
                continue
            if bracket and not (
                (word in _OPENS_A_SENTENCE or word in sources or "." in word)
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
    if _AFTER_FULL_NAME.search(before[-60:]) and re.match(r"\s*[,;]", sentence[b:]):
        return False
    last = _WORDS.findall(before[-20:])
    if last and last[-1].lower() in _NUMBER_WORDS:
        return False
    return bool(re.match(r"\s*(?:[.,;:!?]|$)", sentence[b:]))


#: A person's age or number after the full name, in the middle of a sentence:
#: "Frank Worsley (42), who ...". A page would close the clause.
_AFTER_FULL_NAME = re.compile(_CAP_WORD + r"\s+" + _CAP_WORD + r"$")
#: The page given in the sentence itself: "On page 62 there is a picture".
_PAGE_IN_TEXT = re.compile(
    r"\b[Oo]n\s+(?:page|pages|pg\.|pp?\.)\s*\d{1,4}(?:\s?[-\u2013]\s?\d{1,4})?\b"
    r"(?!\s+of\s+(?:my|our|this|the\s+(?:notebook|handout|packet|report|agenda)))"
)
_QUOTED_IN = re.compile(r"\((?:as\s+)?(?:qtd\.?|quoted|cited)\s+in\b", re.IGNORECASE)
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


#: A long web address is real; anything else this long is not a name or a bracket.
_ENDLESS = re.compile(r"(?<!\S)(?:\S{300,}|(?!\S{0,20}(?:://|www\.))\S{100,})")


def _blot(m: re.Match) -> str:
    return "x" * len(m.group(0))


_IMAGINED = re.compile(r"\W*(?:if|unless|suppose|imagine)\b", re.IGNORECASE)


def _blank(m: re.Match) -> str:
    return " " * len(m.group(0))


@lru_cache(maxsize=16)
def citations_v3(body: str, full_text: str | None = None) -> CitationsV3:
    """Find every citation, note and block quotation in a paper's body.

    Kept for the papers read last: one reading of a paper asks for it several
    times. Read only; nothing changes the result."""
    full_text = body if full_text is None else full_text
    # Such a run holds no citation, and the patterns are slow on it.
    body = _ENDLESS.sub(_blot, body)
    full_text = _ENDLESS.sub(_blot, full_text)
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

    # ── The roster: brackets, "Name (year)", works and organisations ─────────
    parts = _bracket_parts(masked_body, words)
    by_date = any(kind == "date" for _, _, kind, *_ in parts)
    for _, _, kind, author, written in parts:
        if kind == "web" and not src.listed:
            src.whole_names.setdefault(author, author)
            src.authors.setdefault(author, author)
            src.authors.setdefault(author.split(".")[0], author)
        elif kind in ("date", "author") and author and " v. " not in author:
            if author not in src.authors and written and _roster.is_organisation(written):
                src.add_organisation(written)
            else:
                src.authors.setdefault(author, author)
    by_date = by_date or any(m.group("after") for m in _NAMED_YEAR.finditer(masked_body))
    for m in _NAMED_YEAR.finditer(masked_body):
        name = m.group("name").lower()
        if not src.listed and name not in _NOT_AUTHORS and by_date:
            src.authors.setdefault(name, name)
    by_date = by_date or bool(_NAMED_YEAR.search(masked_body))
    prose = [" ".join(t.split()) for _, t in _paragraphs(masked_body) if not is_heading_block(t)]
    for text in prose:
        _works_named(src, text)
    if not src.listed:
        in_a_work = {"page", "line", "play", "scene"}
        src.story = src.fiction and any(kind in in_a_work for _, _, kind, *_ in parts)
        if src.story:
            for m in (m for text in prose for m in _CRITIC.finditer(text)):
                name = _surname(m.group("name") or m.group("to"))
                src.authors.setdefault(name, name)
        for m in (m for text in prose for m in _INTRODUCED.finditer(text)):
            src.authors.setdefault(_surname(m.group("name")), _surname(m.group("name")))
        if not any(kind in _CITING_BRACKETS for _, _, kind, *_ in parts):
            src.kin = frozenset(
                word.lower()
                for text in prose
                for m in _OWN_PEOPLE.finditer(text)
                for word in (m.group("name") or m.group("teller")).split()
            ) - set(src.authors)
    roster = src.roster = _roster.Roster(masked_body, src)
    src.court = bool(roster.cases)
    plays = {k for _, _, k, *_ in parts if k in ("play", "scene")} == {"play"} or bool(
        re.search(r"\b(?:[Aa]ct|[Ss]cene)\s+(?:\d|[IVX]+\b)", masked_body)
    )
    src.web = bool(_WEB_TALK.search(full_text))
    title_words = {t: k for t, k in src.titles.items() if " " in t}

    def listed_as(author: str, part: str, written: str | None = None) -> str:
        """The listed source a bracket's name or title belongs to."""
        if written and (key := roster.key_of(written)):
            return key
        if author in src.authors:
            return src.authors[author]
        # a title without quotation marks: (Finding Ida 45)
        return next((key for t, key in src.titles.items() if t in part.lower()), author)

    in_plays = [(a, b, name) for a, b, kind, name, _ in parts if kind == "play"]
    play = _play_source(
        src, masked_body, [listed_as(name, masked_body[a:b]) for a, b, name in in_plays if name]
    )

    blocks = [(a, text) for a, text in _paragraphs(masked_body) if not is_heading_block(text)]
    units: list[tuple[int, int, str, str]] = []  # block, start in body, sentence, read as
    for i, (b0, text) in enumerate(blocks):
        whole = [(x - b0, y - b0) for x, y in roster.protected if b0 <= x < b0 + len(text)]
        for a, b in _sentence_ranges(text, words, whole):
            sent = text[a:b]
            plain = _VERSE.sub(_READ_AS_VERSE, _PAREN.sub(" ", sent))
            plain = roster.read_as(plain)
            units.append((i, b0 + a, sent, re.sub(r"\s+", " ", plain).strip()))
    quoting = [bool(_QUOTED_IN.search(u[2])) for u in units]
    cites_bible = any(kind == "scripture" for _, _, kind, *_ in parts) or _VERSE.search(masked_body)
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

    # Who a later "she says" may mean: the maker of a work the paper names, and,
    # unless it is on a novel or a play whose people talk, anyone it has cited.
    on_fiction = (src.fiction and not src.poem) or bool(_STORY_TALK.search(masked_body))
    makers = _carried.makers(masked_body, on_fiction)
    on_a_poem = _carried.talks_of_a_poem(masked_body)

    last_author = src.only  # the source a page alone points to
    cited: list[str] = []  # every source named or cited so far, in order
    holy_book = "bible"  # the book a bare "(2:155)" belongs to
    film: str | None = None  # the film the time stamps are places in
    a_film = bool(_A_FILM.search(full_text))
    last_family = NOTE  # what an Ibid. in brackets stands for
    starts = [u[1] for u in units]
    res.sentences = tuple((a0, a0 + len(sent)) for _, a0, sent, _ in units)
    marks: dict[int, list[int]] = {}
    for a, _b, n in markers:
        k = bisect_right(starts, a) - 1
        if k >= 0 and a <= starts[k] + len(units[k][2]) + 3:
            marks.setdefault(k, []).append(n)

    for k, (i, a0, sent, plain) in enumerate(units):
        in_quote = quoted_block[i]
        events: list[Citation] = []
        told_about = 0  # "Nine Blocks is a memoir by ...": none of its words or views

        def add(kind, author, verb=None, named=False, fmt=None, denied=False, _at=(i, k, events)):
            block, number, into = _at
            into.append(
                Citation(kind, author, verb, named, paragraph_of[block], number + 1, fmt, denied)
            )

        # Sources the sentence itself names, in order. Not inside a block
        # quotation: those are the source's own words.
        named: list[str] = []
        refers = None
        if not in_quote:
            outside = _PAREN.sub(lambda m: " " * len(m.group(0)), sent)
            for a, b in _long_quotes(sent):  # names inside a quotation are its own
                outside = outside[:a] + " " * (b - a) + outside[b:]
            longer, outside = roster.named(outside)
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
            if src.authors.get(_roster.CONSTITUTION) or "Const" in sent:
                longer += [
                    (m.start(), _roster.CONSTITUTION) for m in _roster.LAW_NAME.finditer(outside)
                ]
            places += longer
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
            speaks = False  # "She writes ... (24)": the source just named
            for author, verb, denied, cites in _narratives(
                plain,
                src,
                parses.get(plain),
                after_source,
                voices=_bible_voices(sent),
                bracketed=named_here or k in marks,
                quoted_in=any(quoting[k:after]),
                refers=refers,
                cited_before=bool(res.citations),
            ):
                if not cites and author is None:  # "In Roe v. Wade, the Court held that ..."
                    author = next((name for name in named if " v. " in name), None)
                    cites = author is not None
                if cites:
                    add("narrative", author, verb, True, None, denied)
                else:
                    res.other_verbs.append((verb, denied))
                    res.other_verb_at.append(k + 1)
                    speaks = speaks or author is None
            for t in src.about:
                key = src.titles.get(t)
                if key and key not in {e.author for e in events}:
                    at = low.find(t)
                    if (
                        at >= 0
                        and outside[at].isupper()
                        and _TELLS_CONTENT.match(sent, at + len(t))
                    ):
                        add("narrative", key, None, True)
                        told_about += 1
            verses = len(_VERSE.findall(outside))
            if verses:
                res.formats[SCRIPTURE] += verses
                bible = next((e for e in events if e.author == "bible"), None)
                if bible:
                    bible.format = SCRIPTURE
                else:
                    add("scripture", "bible", named=True, fmt=SCRIPTURE)

        refs: list[tuple[str, str | None, str]] = []
        found = _bracket_parts(sent, words, roster)
        if not in_quote and (known_page := _PAGE_IN_TEXT.search(outside)):
            found.append((*known_page.span(), "on page", None, None))
        if not words and any(e.author is None for e in events):
            # "A website explains that ... ("Light and Seedlings")": no list, but
            # the sentence credits a source it does not name, and this is its title.
            found += [
                (m.start(), m.end(), "title", title.group("title").lower(), None)
                for m in _PAREN.finditer(sent)
                if (title := _TITLE_PART.fullmatch((m.group(1) or "").strip()))
                and _headline(title.group("title"))
            ]
        for a, b, kind, author, written in found:
            if kind == "scripture" and author:
                holy_book = author
            fmt = AUTHOR_PAGE
            if kind == "date" or kind == "year":
                fmt = AUTHOR_DATE
            elif kind in ("scripture", "play", "line", "law"):
                fmt = SCRIPTURE
            elif kind == "scene":
                if not plays:
                    continue  # "(2.5)" is a measurement
                kind, fmt = "play", SCRIPTURE
            elif kind == "verse":
                if not cites_bible:
                    continue  # "(10:34)" is a time of day
                fmt, author = SCRIPTURE, holy_book
            elif kind == "time":
                if not a_film:
                    continue
                kind, author = "on page", film
            elif kind == "talk":
                fmt = AUTHOR_DATE
                author = next((e.author for e in reversed(events) if e.author), None)
            elif kind == "ibid":
                # In brackets it stands for the bracket before it, page and all.
                fmt, author = last_family, last_author
            if kind == "title":
                author = src.titles.get(author or "", author)
            elif kind == "play" and author is None:
                author = play
            elif author and kind != "law":
                author = listed_as(author, sent[a + 1 : b - 1], written)
            if kind in ("page", "line", "on page"):
                known = named or events or last_author or src.authors
                if kind != "on page" and not _is_page_citation(sent, a, b):
                    continue
                if not (known or (kind == "page" and sent[:a].rstrip()[-1:] in '"\u201d')):
                    continue
                if by_date and re.match(r"\(\s*(?:pp?|pgs?|paras?)\.", sent[a:b]):
                    fmt = AUTHOR_DATE
            if kind in ("page", "year", "line", "on page") and author is None:
                near = [
                    name
                    for at, name in (sorted(places) if not in_quote else [])
                    if at < a and name != _roster.CONSTITUTION
                ]
                if kind == "year" and not near:
                    continue  # "the war (1945)"
                speaking = [e.author for e in events if e.author and e.author != "bible"]
                if kind == "line" and src.poem:
                    author = src.poem
                elif speaking and kind != "year":  # "Curry argues that Lee is wrong (45)"
                    author = speaking[-1]
                elif near:
                    author = near[-1]
                elif src.poem and not speaks:  # numbers in an essay on a poem are its lines
                    author = src.poem
                elif not any(e.author is None for e in events):
                    author = last_author
                    at_page = re.search(r"\d+", sent[a:b]) if kind == "page" else None
                    page = int(at_page.group()) if at_page else None
                    if not src.has_page(author, page):
                        # Page 150 is not in the article cited last, pages 12 to
                        # 19: it is in the source before that one that can have it.
                        author = next((c for c in reversed(cited) if src.has_page(c, page)), author)
            if author and author == src.poem and kind in ("page", "author"):
                fmt = SCRIPTURE
            if a_film and _TIME_PART.fullmatch(sent[a + 1 : b - 1]):
                film = author
            role = "ibid" if kind == "ibid" else "parenthetical"
            if kind in ("scripture", "verse", "play"):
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

        carried = False
        if not in_quote and plain in parses:

            def stands_for(pron, refers=refers, events=events) -> bool:
                if refers is None:
                    return False
                here = {e.author for e in events if e.author and e.verb}
                if on_fiction:
                    only = _Antecedents(src, refers.sentences, refers.bracketed, frozenset())
                    return only(pron, makers)
                return refers(pron, makers | here)

            carried = _carried.carries_a_source(
                parses[plain], plain, _VERB_FORMS, stands_for, on_a_poem, bool(res.citations)
            )

        for name in [*named, *(e.author for e in events)]:
            if name and name != "bible":
                last_author = name
                cited.append(name)
        if not events:
            if carried and (first := _WORDS.search(_QUOTE_RUN.sub(_blank, sent))):
                res.source_starts += (a0 + first.start(),)
            continue
        res.citations.extend(events)
        # A bracket on a line of its own is metadata, unless it closes the
        # quotation set off just above it.
        alone = not _WORDS.search(_PAREN.sub("", sent))
        if alone and not in_quote and not (i and quoted_block[i - 1]):
            continue
        res.credited_sentences += 1
        # "The evidence suggests", "critics believe" name no one.
        # "If Cinderella says" and "According to Christianity" cite no one either.
        named_source = bool(refs) or (
            sum(e.author is not None and not doctrine_word(e.author.title()) for e in events)
            > told_about
            and not _IMAGINED.match(sent)
        )
        # The first word that is the student's own: a sentence that is only a
        # quotation and its page may leave the measured prose altogether.
        own = _WORDS.search(_QUOTE_RUN.sub(_blank, _PAREN.sub(_blank, sent)))
        if own and (named_source or carried) and not in_quote:
            res.source_starts += (a0 + own.start(),)
        overlaps = any(a < a0 + len(sent) and a0 < b for a, b in spans)
        own_words = not (alone or in_quote or overlaps or _long_quotes(sent, src.titles))
        res.credited.append((k + 1, own_words))
        if own_words:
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
