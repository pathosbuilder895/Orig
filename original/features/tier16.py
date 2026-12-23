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
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from . import feature_flags as _ff
from .preprocess import _BACKMATTER_HEADING, CitationData, _indent_blocks
from .quotes import quote_spans
from .text_rules import is_heading_block, split_sentences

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
#                  never "it", "this" or "he"; and when the paper has a list of
#                  sources or notes, a name must appear there (so a character
#                  in a novel, "Candy explains that", is not a source).
#   parenthetical  APA "(Smith, 2019, p. 4)", MLA "(Smith 45)" or
#                  "(Smith, Short Title 45)", "(Smith)" when Smith is in the
#                  list of sources, scripture "(John 3:16)", a page alone
#                  "(45)" right after a quotation or in a sentence that names
#                  its source, "(Ibid., 45)". Each ";"-separated part counts.
#   note number    a footnote number ("text.12", "text¹²", "[12]") that is part
#                  of a numbering running 1, 2, 3 ... through the paper, so
#                  "Psalm 23" or "COVID-19" is never a note.
# A page or note number in a sentence that already names its source by a
# signal phrase is the same citation, not a second one.

#: Reporting verbs by dictionary form, with the old assertiveness scale (the
#: v1 table, keyed by lemma so every tense counts). Added forms, placed by
#: Hyland's (2002) categories: "find" with the factive verbs (as "show"),
#: "say"/"describe" neutral (as "write"), "report" neutral (as "observe"),
#: "believe"/"think" and "propose" tentative (as "suggest"). "seems to" is not
#: a reporting verb and is left out.
REPORTING_VERB_SCALE: dict[str, float] = {
    "prove": 1.0,
    "demonstrate": 0.95,
    "establish": 0.90,
    "confirm": 0.88,
    "show": 0.85,
    "find": 0.85,
    "reveal": 0.82,
    "argue": 0.75,
    "contend": 0.72,
    "maintain": 0.70,
    "insist": 0.68,
    "assert": 0.65,
    "claim": 0.62,
    "state": 0.60,
    "explain": 0.58,
    "conclude": 0.55,
    "emphasize": 0.55,
    "emphasise": 0.55,
    "highlight": 0.52,
    "observe": 0.50,
    "report": 0.50,
    "note": 0.45,
    "write": 0.45,
    "say": 0.45,
    "describe": 0.45,
    "remark": 0.42,
    "comment": 0.40,
    "mention": 0.35,
    "point": 0.35,  # only as "point out"
    "acknowledge": 0.30,
    "admit": 0.28,
    "propose": 0.28,
    "suggest": 0.25,
    "believe": 0.25,
    "think": 0.25,
    "imply": 0.20,
    "hint": 0.10,
}

#: Every written form of those verbs, for a quick check before parsing.
_REPORTING_FORMS = re.compile(
    r"\b(?:prove[sdn]?|proving|demonstrat\w*|establish\w*|confirm\w*|show\w*|find\w*|found|"
    r"reveal\w*|argu\w*|contend\w*|maintain\w*|insist\w*|assert\w*|claim\w*|stat(?:e[sd]?|ing)|"
    r"explain\w*|conclud\w*|emphasi[sz]\w*|highlight\w*|observ\w*|report\w*|not(?:e[sd]?|ing)|"
    r"writ(?:e[sn]?|ing|ten)|wrote|say(?:s|ing)?|said|describ\w*|remark\w*|comment\w*|"
    r"mention\w*|points?|pointed|pointing|acknowledg\w*|admit\w*|propos\w*|suggest\w*|"
    r"believ\w*|think\w*|thought|impl(?:y|ies|ied|ying)|hint\w*)\b",
    re.IGNORECASE,
)
_ATTRIBUTION_CUE = re.compile(
    r"\b(?:according\s+to|in\s+the\s+(?:words|view)\s+of)\b|^\s*(?:As|Following)\s+[A-Z]",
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
    r"(?:,\s*\d+(?:[-\u2013]\d+)?)*(?:\s+[A-Z]{2,5})?"
)
_NAME = r"[A-Z][A-Za-z'\u2019\-]+(?:\s+[A-Z][A-Za-z'\u2019\-]+)?"
_AUTHORS = _NAME + r"(?:,?\s+(?:and|&)\s+" + _NAME + r"|\s+et\s+al\.?)?"
_APA_PART = re.compile(
    r"(?P<name>" + _AUTHORS + r"),?\s+(?:\d{4}[a-z]?|n\.\s?d\.)"
    r"(?:,\s*(?:pp?\.|para\.|ch\.)?\s*\d+(?:[-\u2013]\d+)?)?"
)
_MLA_PART = re.compile(
    r"(?P<name>" + _AUTHORS + r")(?:,\s*[^,\d][^,]{0,60}?)?,?\s+(?:pp?\.\s*)?"
    r"\d{1,4}(?:[-\u2013]\d{1,4})?"
)
_PAGE_PART = re.compile(r"(?:pp?\.\s*)?\d{1,4}(?:[-\u2013]\d{1,4})?")
_BARE_NAME_PART = re.compile(r"(?P<name>" + _NAME + r")(?:\s+et\s+al\.?)?")
_IBID_PART = re.compile(r"(?:ibid|op\.\s*cit|loc\.\s*cit)\b", re.IGNORECASE)
_PAREN_LEAD = re.compile(r"^(?:see(?:\s+also)?|cf\.|e\.g\.,?|qtd\.\s+in|quoted\s+in)\s+", re.I)
#: Capitalised words before a number that are not authors.
_NOT_AUTHORS = frozenset(
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep sept oct nov dec chapter ch figure fig table page "
    "vol volume part section appendix question step room route article act number no "
    "book line lines verse verses footnote note notes item phase level grade class "
    "unit lesson week day year".split()
)
_PAREN = re.compile(r"\(([^()]{1,150})\)")
_QUOTE_RUN = re.compile('["\u201c]([^"\u201c\u201d]{1,600})["\u201d]')
_CANDIDATE_MARKER = re.compile(
    r"(?<=[a-zA-Z.,;:!?\"\u2019\u201d)])(?<!\d[.,:;])(\d{1,3})(?=[\s,.;:)]|$)"
    r"|\[(\d{1,3})\]"
    r"|([¹²³⁰⁴-⁹]+)",
    re.MULTILINE,
)
_SUPERSCRIPT_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_END_TAIL = re.compile("[\\s.,;:!?\"'\u201d\u2019)\\]\u2014\u2013-]*")
_NOTE_LINE = re.compile(
    r"^[ \t]*(?:\[(\d{1,3})\]|(\d{1,3})[.)]?|([¹²³⁰⁴-⁹]+))[ \t]+(\S.*)$",
    re.MULTILINE,
)
_NOTE_SHAPE = re.compile(
    r"\b1[5-9]\d\d\b|\b20[0-4]\d\b|\bpp?\.\s*\d|\bibid\b|\bop\.\s*cit|\bloc\.\s*cit|"
    r"\bed\.|\beds\.|\btrans\.|[A-Za-z.)],\s*\d{1,4}(?:[-\u2013]\d{1,4})?\.?\s*$",
    re.IGNORECASE,
)
_SPEECH_BEFORE_QUOTE = re.compile(r"[:]\s*$")
_WORDS = re.compile(r"[A-Za-z]+(?:['\u2019][A-Za-z]+)*")
#: A paragraph shorter than this is a heading or a one-line label, not a
#: paragraph citations could be spread over (citation_density_cv).
V3_MIN_PARAGRAPH_WORDS = 15
#: Fewest occurrences each FEATURE_SET=3 habit is read from; below them the
#: habit returns its neutral value and needs the opportunity mask.
V3_MIN_SIGNAL_VERBS = 5
V3_MIN_CITATIONS = 3
V3_MIN_NOTES = 3
V3_MIN_DENSITY_PARAGRAPHS = 3


@dataclass
class Citation:
    """One citation event in the body."""

    kind: str  # "narrative", "parenthetical", "scripture", "note", "ibid"
    author: str | None  # lower-cased surname (or "bible"), None if unknown
    verb: str | None  # reporting-verb lemma, narrative only
    position: float  # 0 start of sentence, 0.5 middle, 1 end
    paragraph: int | None  # index among counted paragraphs, None if not counted
    sentence: int  # sentence number in the body


@dataclass
class CitationsV3:
    """Everything the eight habits read under FEATURE_SET=3."""

    citations: list[Citation] = field(default_factory=list)
    paraphrase_sentences: int = 0
    standalone_citations: int = 0
    paragraphs_counted: int = 0
    notes: int = 0
    ibid_notes: int = 0
    block_quote_words: int = 0

    @property
    def signal_verbs(self) -> list[str]:
        return [c.verb for c in self.citations if c.verb]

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
        names.update(
            w.lower() for w in re.findall(r"\b[A-Z][A-Za-z'\u2019\-]+", full_text[m.end() :])
        )
    notes: list[tuple[int | None, str]] = []
    for nm in _NOTE_LINE.finditer(full_text):
        rest = nm.group(4)
        if not _NOTE_SHAPE.search(rest) or len(rest.split()) > 80:
            continue
        num = nm.group(1) or nm.group(2) or (nm.group(3) or "").translate(_SUPERSCRIPT_DIGITS)
        notes.append((int(num) if num.isdigit() else None, rest))
        names.update(w.lower() for w in re.findall(r"\b[A-Z][A-Za-z'\u2019\-]+", rest))
    return names, notes


def _note_authors(notes: list[tuple[int | None, str]]) -> dict[int, str | None]:
    """Note number -> surname of its source (Chicago: "First Last, Title" or
    "Last, Short Title"); an Ibid. note takes the previous note's source."""
    out: dict[int, str | None] = {}
    prev: str | None = None
    for num, rest in notes:
        if _IBID_PART.match(rest.strip()):
            author = prev
        else:
            head = rest.split(",", 1)[0]
            caps = re.findall(r"[A-Z][A-Za-z'\u2019\-]+", head)
            author = caps[-1].lower() if caps and len(head.split()) <= 4 else None
        if num is not None:
            out[num] = author
        prev = author
    return out


def _note_markers(body: str) -> list[tuple[int, int, int]]:
    """Footnote numbers in the body as (start, end, number): candidates that
    continue a numbering 1, 2, 3 ... (a skipped number or a restart at 1 is
    allowed). If fewer than two candidates, or under half of them, fit such a
    numbering, none is a note: the digits belong to the prose."""
    cands = []
    for m in _CANDIDATE_MARKER.finditer(body):
        digits = m.group(1) or m.group(2) or (m.group(3) or "").translate(_SUPERSCRIPT_DIGITS)
        if digits.isdigit():
            cands.append((m.start(), m.end(), int(digits)))
    kept = []
    expected = 1
    for a, b, n in cands:
        if n == 1 or expected <= n <= expected + 2:
            kept.append((a, b, n))
            expected = n + 1
    if len(kept) < 2 or len(kept) < 0.5 * len(cands):
        return []
    return kept


def _position(sentence: str, a: int, b: int) -> float:
    """Where a citation spanning sentence[a:b] sits: 1.0 at the end (only
    punctuation, closing quotes or other citations follow), 0.0 at the start
    (at most five words before it), otherwise 0.5."""
    tail = _PAREN.sub("", sentence[b:])
    tail = _CANDIDATE_MARKER.sub("", tail)
    if _END_TAIL.fullmatch(tail):
        return 1.0
    if len(_WORDS.findall(sentence[:a])) <= 5:
        return 0.0
    return 0.5


def _quotes_source(sentence: str) -> bool:
    """The sentence quotes words: a quotation of three or more words (a
    single quoted word or two is a term or scare quote, not quoting)."""
    return any(len(_WORDS.findall(q)) >= 3 for q in _QUOTE_RUN.findall(sentence))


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


def _narratives(
    sentence: str, sources: set[str], parsed=None, after_source: bool = False
) -> list[tuple[int, int, str | None, str | None]]:
    """Signal phrases in one sentence as (start, end, author, verb lemma).
    ``parsed`` is the sentence's spaCy parse when the caller made it already;
    ``after_source`` says the sentence before cited a source."""
    if not _may_attribute(sentence):
        return []
    if parsed is None:
        nlp = _nlp()
        if nlp is None:  # pragma: no cover - spaCy missing
            return []
        parsed = nlp(sentence)
    out: list[tuple[int, int, str | None, str | None]] = []

    def source_token(tok) -> tuple[bool, str | None]:
        """Is ``tok`` a source, and its author surname if it names one."""
        if tok.pos_ == "PROPN":
            name = tok.text.lower()
            if name in _NOT_AUTHORS or (sources and name not in sources):
                return False, None
            return True, name
        if tok.lemma_.lower() in SOURCE_NOUNS and not _writers_own(tok, after_source):
            if tok.lemma_.lower() in {"bible", "scripture", "scriptures"}:
                return True, "bible"
            # "Smith's study", "a study by Nolan"
            owners = [c for c in tok.children if c.dep_ == "poss" and c.pos_ == "PROPN"]
            for prep in (c for c in tok.children if c.dep_ == "prep" and c.lower_ == "by"):
                owners += [c for c in prep.children if c.dep_ == "pobj" and c.pos_ == "PROPN"]
            return True, owners[0].text.lower() if owners else None
        return False, None

    for tok in parsed:
        lemma = tok.lemma_.lower()
        if tok.pos_ == "VERB" and lemma in REPORTING_VERB_SCALE:
            if lemma == "point" and not any(
                c.dep_ == "prt" and c.lower_ == "out" for c in tok.children
            ):
                continue
            # Active subject only: "Courtesy is said to be ..." names no source.
            subjects = [c for c in tok.children if c.dep_ == "nsubj"]
            if not subjects:
                continue
            if lemma == "find" and not re.match(
                r"\s*,?\s*that\b", sentence[tok.idx + len(tok.text) :]
            ):
                continue  # "found that ..." reports; "found Lord Seacliff seated" does not
            if subjects[0].i > tok.i and tok.tag_ == "VBD":
                continue  # a story's dialogue tag ('"I see," said Archie'), not a source
            ok, author = source_token(subjects[0])
            if not ok:
                continue
            raw_after = sentence[tok.idx + len(tok.text) :]
            if lemma == "point":
                raw_after = re.sub(r"^\s*out\b", "", raw_after, flags=re.IGNORECASE)
            after = raw_after.lstrip(" ,:")
            # It reports what the source says: a clause ("argues that ...",
            # also when the parser misses it), a quotation or a colon, "As
            # Smith notes,", or, for a source noun ("a study confirms this
            # pattern"), an object.
            takes_clause = any(c.dep_ == "ccomp" for c in tok.children) or bool(
                re.match(r"(?:that|how|whether|why|what)\b", after, re.IGNORECASE)
                or raw_after.lstrip(" ,").startswith(":")
            )
            as_clause = any(c.dep_ == "mark" and c.lower_ == "as" for c in tok.children)
            quotes = after[:1] in "\"\u201c'\u2018"
            noun_object = subjects[0].pos_ != "PROPN" and any(
                c.dep_ == "dobj" for c in tok.children
            )
            if not (takes_clause or as_clause or quotes or noun_object):
                continue
            first = min(
                [subjects[0].left_edge.idx, tok.idx]
                + [c.idx for c in tok.children if c.dep_ == "mark"]
            )
            out.append((first, tok.idx + len(tok.text), author, lemma))
        elif (
            tok.lower_ == "according"
            and tok.i + 1 < len(parsed)
            and parsed[tok.i + 1].lower_ == "to"
            # Attribution stands apart ("According to Smith, ...", "..., according
            # to Smith"); "administered according to the Gospel" is conformity.
            and (tok.i == 0 or parsed[tok.i - 1].is_punct)
        ):
            for nxt in parsed[tok.i + 2 : tok.i + 5]:
                if nxt.pos_ in ("DET", "ADJ") or nxt.tag_ == "PRP$":
                    continue  # "according to the study", "to his own report"
                ok, author = source_token(nxt)
                if not ok:
                    break  # "according to law", "according to Act of Congress"
                if ok:
                    # the last word of a name ("John Calvin" -> calvin)
                    end = nxt
                    while end.i + 1 < len(parsed) and parsed[end.i + 1].pos_ == "PROPN":
                        end = parsed[end.i + 1]
                    author = end.text.lower() if nxt.pos_ == "PROPN" else author
                    out.append((tok.idx, end.idx + len(end.text), author, None))
                    break
    for m in re.finditer(r"\b[Ii]n\s+the\s+(?:words|view)\s+of\s+(" + _NAME + r")", sentence):
        name = _surname(m.group(1))
        if not sources or name in sources:
            out.append((m.start(), m.end(), name, None))
    m = re.match(r"\s*Following\s+(" + _NAME + r")\s*,", sentence)
    if m:
        name = _surname(m.group(1))
        if name in sources or (not sources and name not in _NOT_AUTHORS):
            out.append((m.start(1) - len("Following "), m.end(1), name, None))
    return out


def _paren_parts(sentence: str, sources: set[str]):
    """Parenthetical citations in one sentence as (start, end, kind, author),
    one per ";"-separated part; kind "page" is a page alone."""
    out = []
    for m in _PAREN.finditer(sentence):
        for part in m.group(1).split(";"):
            part = _PAREN_LEAD.sub("", part.strip())
            if not part:
                continue
            if _IBID_PART.match(part):
                out.append((m.start(), m.end(), "ibid", None))
            elif _SCRIPTURE_PART.fullmatch(part):
                out.append((m.start(), m.end(), "scripture", "bible"))
            elif (pm := _APA_PART.fullmatch(part) or _MLA_PART.fullmatch(part)) is not None:
                name = pm.group("name")
                first = re.split(r",?\s+(?:and|&)\s+|\s+et\s+al", name)[0]
                if first.split()[0].lower() in _NOT_AUTHORS:
                    continue
                if re.fullmatch(r"(?:" + _BIBLE_BOOKS + r")\.?", first.split()[0]):
                    out.append((m.start(), m.end(), "scripture", "bible"))
                else:
                    out.append((m.start(), m.end(), "parenthetical", _surname(first)))
            elif _PAGE_PART.fullmatch(part):
                out.append((m.start(), m.end(), "page", None))
            elif (bm := _BARE_NAME_PART.fullmatch(part)) and _surname(bm.group("name")) in sources:
                out.append((m.start(), m.end(), "parenthetical", _surname(bm.group("name"))))
    return out


def _block_quote_spans(body: str) -> list[tuple[int, int]]:
    """Block quotations: indented paragraphs (as preprocess finds them), and
    quotations of more than 40 words that are introduced by a colon or
    followed within 60 characters by a citation. A long quotation with
    neither is dialogue or a quoted speech in a story, not a set-off
    quotation of a source (APA 7 and MLA: 40+ words / four lines, set off
    and cited)."""
    spans = [m.span() for m in _indent_blocks(body)]
    for a, b in quote_spans(body, 41):
        before = body[max(0, a - 3) : a]
        after = body[b : b + 60]
        cited = bool(_PAREN.search(after) and _paren_parts(after, set())) or bool(
            re.match(r"[.,;:!?]?\s*(?:\d{1,3}|[¹²³⁰⁴-⁹]+)(?=\s|$)", after)
        )
        if _SPEECH_BEFORE_QUOTE.search(before) or cited:
            spans.append((a, b))
    return spans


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


def citations_v3(body: str, full_text: str | None = None) -> CitationsV3:
    """Find every citation, note and block quotation in a paper's body."""
    full_text = body if full_text is None else full_text
    sources, notes = _source_list(full_text)
    note_author = _note_authors(notes)
    res = CitationsV3()
    res.notes = len(notes)
    res.ibid_notes = sum(1 for _, rest in notes if _IBID_PART.search(rest))

    markers = _note_markers(body)
    masked = list(body)
    for a, b, _ in markers:
        masked[a:b] = " " * (b - a)
    masked_body = "".join(masked)

    quote_spans = _block_quote_spans(body)
    res.block_quote_words = sum(len(body[a:b].split()) for a, b in quote_spans)

    blocks = [(a, text) for a, text in _line_blocks(masked_body) if not is_heading_block(text)]
    # Parse every sentence that might attribute in one batch (faster than one by one).
    candidates = sorted(
        {s for _, text in blocks for s in split_sentences(text) if _may_attribute(s)}
    )
    nlp = _nlp() if candidates else None
    parses = dict(zip(candidates, nlp.pipe(candidates), strict=True)) if nlp is not None else {}

    last_author: str | None = None
    sentence_no = 0
    counted = -1
    for b0, text in blocks:
        in_quote = any(a <= b0 < b for a, b in quote_spans)
        if in_quote and counted >= 0:
            paragraph: int | None = counted  # an indented quotation belongs to its paragraph
        elif len(_WORDS.findall(text)) >= V3_MIN_PARAGRAPH_WORDS:
            counted += 1
            paragraph = counted
        else:
            paragraph = None
        cursor = 0
        for sent in split_sentences(text):
            s0 = text.find(sent, cursor)
            cursor = s0 + len(sent)
            a0 = b0 + s0
            sentence_no += 1
            quoting = _quotes_source(sent) or any(
                a < a0 + len(sent) and a0 < b for a, b in quote_spans
            )
            events: list[Citation] = []
            after_source = bool(res.citations) and res.citations[-1].sentence == sentence_no - 1
            narr = _narratives(sent, sources, parses.get(sent), after_source)
            for a, b, author, verb in narr:
                events.append(
                    Citation(
                        "narrative", author, verb, _position(sent, a, b), paragraph, sentence_no
                    )
                )
            narr_authors = {n[2] for n in narr if n[2]}
            for a, b, kind, author in _paren_parts(sent, sources):
                if kind == "page":
                    if narr:
                        continue  # the page of the source the sentence names
                    if not re.search("[\"\u201d']\\s*$", sent[:a]):
                        continue  # a bare number that does not follow a quotation
                    author = last_author
                    kind = "parenthetical"
                elif kind == "ibid":
                    author = last_author
                elif author in narr_authors:
                    continue  # same source as the signal phrase
                events.append(
                    Citation(kind, author, None, _position(sent, a, b), paragraph, sentence_no)
                )
            for a, _b, n in markers:
                if a0 <= a < a0 + len(sent) + 1:
                    if narr:
                        continue
                    rel = a - a0
                    events.append(
                        Citation(
                            "note",
                            note_author.get(n),
                            None,
                            _position(sent, rel, rel),
                            paragraph,
                            sentence_no,
                        )
                    )
            for e in events:
                if e.author:
                    last_author = e.author
            res.citations.extend(events)
            # A citation on a line of its own is metadata, not a restatement.
            # Keep the citation event for the sources panel.
            if events and not _WORDS.search(re.sub(r"\([^()]*\)", "", sent)):
                res.standalone_citations += len(events)
            elif events and not quoting:
                res.paraphrase_sentences += 1
    res.paragraphs_counted = counted + 1
    for c in res.citations:
        if c.kind == "ibid":
            res.ibid_notes += 1
            res.notes += 1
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
    paraphrase_density                               citations (floor 1)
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
        "paraphrase_density": n - v3.standalone_citations,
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
        # FEATURE_SET=3: entropy over the dictionary forms of the verbs that
        # introduce a source (Hyland 2002 reporting verbs), read only from
        # V3_MIN_SIGNAL_VERBS on; fewer leaves the neutral 0.0.
        verbs = v3.signal_verbs
        if len(verbs) < V3_MIN_SIGNAL_VERBS:
            return 0.0
        counts = Counter(verbs).values()
        return -sum(c / len(verbs) * math.log2(c / len(verbs)) for c in counts) + 0.0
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
        # FEATURE_SET=3: the same scale, by dictionary form, over the verbs
        # that introduce a source; fewer than V3_MIN_SIGNAL_VERBS leaves 0.5.
        verbs = v3.signal_verbs
        if len(verbs) < V3_MIN_SIGNAL_VERBS:
            return 0.5
        return sum(REPORTING_VERB_SCALE[v] for v in verbs) / len(verbs)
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
        # FEATURE_SET=3: every citation that names its source (APA, MLA,
        # scripture, signal phrases, notes), not only author-year ones.
        authors = v3.named_authors
        if len(authors) < V3_MIN_CITATIONS:
            return 0.5
        return (len(authors) - len(set(authors))) / len(authors)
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
        # the quotations), so it can never pass 1000.
        total = cd.prose_word_count + cd.block_quote_word_count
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
        # FEATURE_SET=3: each citation is at the start of its sentence (0: a
        # signal phrase or citation within the first five words), at the end
        # (1: only punctuation follows, as "... (Smith 45)." or a note number
        # after the full stop) or in the middle (0.5); the mean. Fewer than
        # V3_MIN_CITATIONS citations leaves the neutral 0.5.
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
        # FEATURE_SET=3: sentences that credit a source (signal phrase,
        # parenthetical citation or note) and quote none of its words (no
        # quotation of three or more words, not inside a block quotation):
        # the source's idea in the writer's words (MLA Handbook on
        # paraphrase; Swales 1990). Per 100 prose words; a paper with no
        # citation at all leaves the neutral 0.0.
        if cd.prose_word_count < 1 or not v3.citations:
            return 0.0
        return v3.paraphrase_sentences / cd.prose_word_count * 100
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
