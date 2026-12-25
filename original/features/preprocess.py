"""
features/preprocess.py — Text preprocessing for stylometric feature extraction.

Performs two tasks before TextDoc is constructed:

1.  **Back-matter stripping** — removes bibliography, references, appendices,
    and endnote sections that contain non-authorial prose (citation lists,
    raw data, tables).  Leaving these in corrupts sentence-length, noun-verb
    ratio, punctuation rates, and type-token ratio.

2.  **In-body citation cleaning** — strips parenthetical citation markers and
    footnote-reference superscripts from prose sentences so surface features
    are not contaminated.  Signal phrases ("As Calvin argues, ...") are KEPT
    because they ARE the student's word choice and contribute to Tier 16.
    Block quotes (>40 words of direct quoted text) are also stripped because
    they are another author's prose, not the student's.

3.  **Citation data extraction** — before stripping, collects structured data
    about how the student uses citations.  This data is consumed by
    ``extract_tier16()`` in tier16.py to build the citation fingerprint.

Returns
-------
prose : str
    Clean body text for all tier 1–15 feature extractors.
citation_data : CitationData
    Structured citation usage data for Tier 16.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import block_quotes as _block_quotes
from . import feature_flags as _ff
from . import paragraphs as _para
from . import part_overrides as _po
from . import pdf_reflow as _reflow
from . import quotes as _quotes
from . import text_rules as _text_rules
from . import typed_words as _typed_words
from .matter import is_pdf_text, without_page_breaks
from .matter import kept_ranges as _matter_kept_ranges

# ══════════════════════════════════════════════════════════════════════════════
# Back-matter section headings
# ══════════════════════════════════════════════════════════════════════════════

# Regex matches a line that IS ONLY a back-matter heading (case-insensitive).
# Everything from this line to EOF is stripped.
_BACKMATTER_HEADING = re.compile(
    r"^(?:"
    r"bibliography"
    r"|references?"
    r"|works?\s+cited"
    r"|works?\s+referenced"
    r"|selected\s+bibliography"
    r"|annotated\s+bibliography"
    r"|appendix\s*[a-z0-9]*"
    r"|appendices"
    r"|(?:end)?notes?"
    r"|sources?\s+consulted"
    r"|further\s+reading"
    r")\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def _strip_backmatter(text: str) -> str:
    """Remove bibliography, references, appendix, and notes sections."""
    m = _BACKMATTER_HEADING.search(text)
    if m:
        text = text[: m.start()].rstrip()
    return text


def body_segments(text: str) -> list[tuple[int, int]]:
    """Ranges of ``text`` that make up the body, in order.

    Default: one range, everything before the first back-matter heading
    (``_strip_backmatter``), exactly as before. With MATTER_SPLITTER_ENABLED on:
    the text outside ``features.matter.find_matter``'s front and back matter.
    ``evidence.engine_view`` maps quotes through the same ranges. With the
    splitter on, a teacher's own choice carried by this paper's text
    (``features.part_overrides``) wins over the rules when both switches are
    on; any other text gets the rules' ranges untouched."""
    if not _ff.matter_splitter_enabled():
        return [(0, len(_strip_backmatter(text)))]
    return _po.apply(text, _matter_kept_ranges(text))


def reflows(text: str) -> bool:
    """Is ``text`` a PDF upload measured with the splitter on? Then its body is
    reflowed (``features.pdf_reflow``) before it is measured."""
    return _ff.matter_splitter_enabled() and is_pdf_text(text)


def _body(text: str) -> str:
    """The measured body. Stored page markers (``matter.PAGE_MARK``, kept by
    uploads for the splitter) are dropped here, with the switch on or off, so
    an uploaded paper measures exactly as it did before markers were kept; any
    other character, a pasted form feed included, is measured as before. With
    the splitter on, each counted block quote of a .docx first takes the
    shape of an indented paste (``features.block_quotes.body_ops``), so the
    citation cleaner removes it and counts it as it does a pasted one, and a
    PDF upload's body is reflowed into paragraphs. With
    PARAGRAPH_BREAKS_ENABLED on, a Word-style paste's line breaks are then
    read as paragraph breaks (``features.paragraphs``).
    ``evidence.engine_view`` makes the same edits."""
    segments = body_segments(text)
    quote_ops = _block_quotes.body_ops(text, segments) if _ff.matter_splitter_enabled() else []
    return _measured_body(text, segments, quote_ops)


def _measured_body(
    text: str, segments: list[tuple[int, int]], quote_ops: list[tuple[int, int, str]]
) -> str:
    """``_body`` from its ``segments`` and block-quote edits (``quote_ops``,
    body offsets). ``features.block_quotes`` builds a body here with the
    edits it is weighing, to see which blocks the citation cleaner removes."""
    body = "".join(text[a:b] for a, b in segments)
    if quote_ops:
        body = _reflow.apply_ops(body, quote_ops)
    if reflows(text):
        body = _reflow.apply_ops(body, _reflow.reflow_ops(body))
    body = without_page_breaks(body)
    if _ff.paragraph_breaks_enabled():
        body = _reflow.apply_ops(body, _para.paragraph_ops(body))
    if _ff.text_v3():  # stray control characters and the like, one for one
        body = _typed_words.straighten(body)
    return body


# ══════════════════════════════════════════════════════════════════════════════
# In-body citation patterns
# ══════════════════════════════════════════════════════════════════════════════

# Parenthetical author-year citations: (Smith, 2020) / (Smith & Jones, 2020, p. 45)
_PAREN_CITATION = re.compile(
    r"\("
    r"(?:[A-ZÁÉÍÓÚ][a-záéíóú\-]{1,25}"
    r"(?:\s+(?:and|&|et\s+al\.?)\s+[A-ZÁÉÍÓÚ][a-záéíóú\-]{1,25})*"
    r",?\s+)"
    r"\d{4}"
    # Page locator: "p. 44" / "pp. 44–48" (APA) or the bare ", 44" / ", 44–48"
    # of Chicago/SBL author-date — the dominant style in seminary writing.
    # The p./pp. prefix must be optional or "(Smith 2019, 44)" never matches.
    r"(?:,\s*(?:pp?\.\s*)?\d+(?:[–\-]\d+)?)?"
    r"\)",
    re.UNICODE,
)

# FEATURE_SET=3: the same bracket with any accented capital or letter in the
# name: "(Müller, 2019)", "(Åberg & García, 2020)".
_CAP_WORD_V3 = "[" + _text_rules.UPPER + "][" + _text_rules.LETTER + r"\-]{1,25}"
_PAREN_CITATION_V3 = re.compile(
    r"\(" + _CAP_WORD_V3 + r"(?:\s+(?:and|&|et\s+al\.?)\s+" + _CAP_WORD_V3 + r")*,?\s+\d{4}"
    r"(?:,\s*(?:pp?\.\s*)?\d+(?:[\u2013\-]\d+)?)?\)"
)

# SBL / Turabian inline short-title footnote marker: superscript integers
# attached to end of word/punctuation.
_FOOTNOTE_SUPERSCRIPT = re.compile(
    r"(?<=[a-zA-Z.,;:!?\"\u2019\u201d])\^?\d{1,3}(?=[\s,.]|$)",
    re.MULTILINE,
)


def _footnote_re() -> re.Pattern:
    """The footnote-number rule in force: under FEATURE_SET=3 the corrected
    one that never cuts "3:16" or "20,000" (features/text_rules.py)."""
    return _text_rules.FOOTNOTE_SUPERSCRIPT if _ff.text_v3() else _FOOTNOTE_SUPERSCRIPT


# Scripture references used as inline citations: (Gen 1:1; John 3:16)
_SCRIPTURE_PAREN = re.compile(
    r"\((?:[1-3]\s*)?[A-Z][a-z]+\.?\s+\d+(?::\d+)?(?:[–\-]\d+)?(?:;\s*(?:[1-3]\s*)?[A-Z][a-z]+\.?\s+\d+(?::\d+)?)*\)",
)

# Block quotes: 40+ words in "…" / “…” or indented 4 spaces / tab.
#
# The quote detector matches a quotation of 200+ characters (~40+ words) from
# a real OPENING mark to its real CLOSING mark:
#
# * Straight quotes are ambiguous, so their role is read from context: an
#   opening " sits at the start of the text or after whitespace / an opening
#   bracket / a dash and is followed by a non-space character; a closing "
#   follows a non-space character and is followed by whitespace, punctuation,
#   a closing bracket, a dash or the end of the text.
# * Curly quotes say which side they are on: “ opens, ” closes.
# * The quoted body may not contain any double-quote character (" “ ”). So a
#   match can never run from one short quote's closing mark to the next short
#   quote's opening mark, and nested or unbalanced double quotes produce no
#   match at all: the text is kept (fail safe), never dropped.
#
# The earlier pattern, '"[^"]{200,}"', also matched from a CLOSING quote to the
# next OPENING quote, so any paper with two short quotations more than 200
# characters apart lost all the prose between them (2026-10-24 finding,
# docs/STATUS.md). The body class is still a single negated class with no
# nested quantifier, so a text with an unmatched quote cannot backtrack
# catastrophically.
_QUOTE_CHARS = '"\u201c\u201d'
_DOUBLE_QUOTE_BLOCK = re.compile(
    # straight quotes: opener in opening position, closer in closing position
    r'(?<![^\s(\[{\u2014\u2013-])"(?=[^\s' + _QUOTE_CHARS + r"])"
    r"[^" + _QUOTE_CHARS + r"]{200,}"
    r'(?<=\S)"(?=[\s.,;:!?)\]}\u2014\u2013-]|$)'
    # curly quotes: “ … ” with no double-quote character inside
    r"|\u201c[^" + _QUOTE_CHARS + r"]{200,}\u201d",
)
# Indented block quote: a WHOLE paragraph (blank line or start of text before
# it, blank line or end of text after it) of two or more lines that all begin
# with 4 spaces or a tab. The earlier pattern, '(?m)^(?:    |\t).+(?:\n...)*',
# also took the first line of every paragraph written with a first-line indent
# (hard-wrapped text) and every one-line paragraph that starts with a tab
# (a typed paragraph indent), dropping the writer's own prose. A single
# indented line, or an indented first line followed by unindented lines, is a
# paragraph indent and is kept. See _indent_is_paragraph_style for the case
# where every paragraph is indented.
_INDENT_BLOCK = re.compile(
    r"(?:\A|(?<=\n\n))"
    r"(?:    |\t)[^\S\n]*\S[^\n]*"
    r"(?:\n(?:    |\t)[^\S\n]*\S[^\n]*)+"
    r"(?=\n[ \t]*\n|[ \t\n]*\Z)",
)
_PARAGRAPH_SPLIT = re.compile(r"\n[ \t]*\n")


def _indent_is_paragraph_style(body: str) -> bool:
    """True when every paragraph is indented: then indentation is how the
    writer lays out paragraphs, not a marker of quoted text, so nothing is
    stripped as an indented block quote (fail safe: keep the text)."""
    paragraphs = [p for p in _PARAGRAPH_SPLIT.split(body) if p.strip()]
    return bool(paragraphs) and all(p.lstrip("\n").startswith(("    ", "\t")) for p in paragraphs)


def _indent_blocks(body: str) -> list[re.Match]:
    """Indented block quotes in *body* (empty when indentation is paragraph style)."""
    if _indent_is_paragraph_style(body):
        return []
    return list(_INDENT_BLOCK.finditer(body))


# Ibid. / op. cit. / loc. cit.
_IBID_RE = re.compile(r"\bibid(?:\.|,)?\b|\bop\.\s*cit\.\b|\bloc\.\s*cit\.\b", re.IGNORECASE)


# ══════════════════════════════════════════════════════════════════════════════
# Signal verb taxonomy
# ══════════════════════════════════════════════════════════════════════════════

# Maps each signal verb (lowercase) to its assertiveness score [0, 1].
# 0 = maximally hedging/neutral ("hints", "seems")
# 1 = maximally assertive/demonstrative ("proves", "demonstrates")
SIGNAL_VERB_ASSERTIVENESS: dict[str, float] = {
    # Assertive (0.8 – 1.0)
    "proves": 1.0,
    "demonstrates": 0.95,
    "establishes": 0.90,
    "confirms": 0.88,
    "shows": 0.85,
    "reveals": 0.82,
    "makes clear": 0.80,
    # Moderate (0.5 – 0.79)
    "argues": 0.75,
    "contends": 0.72,
    "maintains": 0.70,
    "insists": 0.68,
    "asserts": 0.65,
    "claims": 0.62,
    "states": 0.60,
    "explains": 0.58,
    "concludes": 0.55,
    "emphasizes": 0.55,
    "emphasises": 0.55,
    "highlights": 0.52,
    "observes": 0.50,
    # Hedging / neutral (0.0 – 0.49)
    "notes": 0.45,
    "writes": 0.45,
    "remarks": 0.42,
    "comments": 0.40,
    "mentions": 0.35,
    "points out": 0.35,
    "acknowledges": 0.30,
    "admits": 0.28,
    "suggests": 0.25,
    "implies": 0.20,
    "hints": 0.10,
    "seems to": 0.08,
}

# Regex to capture "Author <verb>" signal phrases (the verb comes after the name).
# We capture just the verb part.
_SIGNAL_PHRASE_RE = re.compile(
    r"\b[A-Z][a-zé\-]+\s+(?:and\s+[A-Z][a-zé\-]+\s+)?"
    r"("
    + "|".join(re.escape(v) for v in sorted(SIGNAL_VERB_ASSERTIVENESS, key=len, reverse=True))
    + r")\b",
)

# Paraphrase markers: attribution without a quote following
_PARAPHRASE_MARKERS = re.compile(
    r"\b(?:according\s+to|in\s+(?:the\s+view|words?)\s+of|following\s+[A-Z]|"
    r"as\s+[A-Z][a-z]+\s+(?:has\s+)?(?:noted?|observed?|argued?|written?|shown?|put\s+it))"
    r"\b",
    re.IGNORECASE,
)


# ══════════════════════════════════════════════════════════════════════════════
# CitationData — structured output for Tier 16
# ══════════════════════════════════════════════════════════════════════════════


@dataclass
class CitationData:
    """
    Structured citation usage extracted before prose stripping.

    All counts are raw; normalisation happens in tier16.py.
    """

    # Signal verbs: {verb: count}
    signal_verb_counts: Counter = field(default_factory=Counter)
    # Assertiveness scores of all signal verbs found (list for mean/distribution)
    signal_verb_assertiveness_scores: list[float] = field(default_factory=list)

    # Author names extracted from parenthetical citations
    cited_authors: list[str] = field(default_factory=list)

    # Total parenthetical + scripture citation count
    paren_citation_count: int = 0
    # Footnote marker count (superscripts)
    footnote_marker_count: int = 0
    # ibid / op. cit. count
    ibid_count: int = 0

    # Block quote word count (direct quote > 40 words)
    block_quote_word_count: int = 0
    # Non-block direct quote count (short in-line quotes)
    short_quote_count: int = 0

    # Per-paragraph citation counts (for CV calculation)
    citations_per_paragraph: list[int] = field(default_factory=list)

    # Citation position encoding: list of values in {0:"end", 0.5:"mid", 1:"start"}
    citation_positions: list[float] = field(default_factory=list)

    # Paraphrase marker count
    paraphrase_marker_count: int = 0

    # Total prose word count (for rate normalisation)
    prose_word_count: int = 0
    # FEATURE_SET=3 only. Offsets into TextDoc.clean, never text from the
    # quoted source: reporting verbs whose quotation was removed, and the
    # places where a removed quotation cut the student's own sentence.
    quoted_frames: tuple[int, ...] = ()
    quote_cuts: tuple[int, ...] = ()
    # Double-quoted quotations the student wrote, counted before any is
    # removed (``quotation_spans``). None: not counted, not FEATURE_SET=3.
    quotation_count: int | None = None
    # Where a citation in brackets ("(Rivera, 2019)") was taken out of the prose.
    citation_cuts: tuple[int, ...] = ()
    # A place in each sentence tier16's citation rules read as crediting a source.
    source_marks: tuple[int, ...] = ()


# ══════════════════════════════════════════════════════════════════════════════
# Public API
# ══════════════════════════════════════════════════════════════════════════════


def preprocess(text: str) -> tuple[str, CitationData]:
    """
    Prepare text for stylometric feature extraction.

    Steps
    -----
    1. Strip back-matter sections (bibliography, appendices, notes).
    2. Extract citation fingerprint data *before* stripping in-body citations.
    3. Strip parenthetical citations, footnote markers, and block quotes from
       the prose body so they do not contaminate surface feature extractors.
    4. Return clean prose + CitationData.

    Parameters
    ----------
    text : str
        Raw submission or baseline text (may include bibliography etc.)

    Returns
    -------
    prose : str
        Clean body prose for TextDoc / feature extractors.
    citation_data : CitationData
        Structured citation usage data for Tier 16.
    """
    # ── 1. Strip back-matter (and, if switched on, front matter) ──────────────
    body = _body(text)

    # ── 2. Extract citation fingerprint data ──────────────────────────────────
    citation_data = _extract_citation_data(body)

    # ── 3. Strip citations and block quotes from prose ────────────────────────
    if _ff.text_v3():
        citation_data.quotation_count = len(quotation_spans(body))
        # tier16's citation rules read the body (before in-text citations are
        # stripped) and the whole text (notes, list of sources).
        citation_data.body = body
        citation_data.full_text = text
    prose = _clean_prose(body, citation_data, cited_names(body, text) if _ff.text_v3() else None)

    citation_data.prose_word_count = len(
        (prose.replace(_text_rules.GAP, " ") if _ff.text_v3() else prose).split()
    )
    return prose, citation_data


# ══════════════════════════════════════════════════════════════════════════════
# Internal helpers
# ══════════════════════════════════════════════════════════════════════════════


def _extract_citation_data(body: str) -> CitationData:
    """Extract all citation fingerprint data from the body text."""
    cd = CitationData()

    # ── Signal verbs ──────────────────────────────────────────────────────────
    for m in _SIGNAL_PHRASE_RE.finditer(body):
        verb = m.group(1).lower()
        cd.signal_verb_counts[verb] += 1
        score = SIGNAL_VERB_ASSERTIVENESS.get(verb, 0.5)
        cd.signal_verb_assertiveness_scores.append(score)

    # ── Parenthetical citations ───────────────────────────────────────────────
    paren_matches = list(_PAREN_CITATION.finditer(body))
    scripture_matches = list(_SCRIPTURE_PAREN.finditer(body))
    cd.paren_citation_count = len(paren_matches) + len(scripture_matches)

    # Extract author names (first token in each match)
    for m in paren_matches:
        # First word inside the parenthesis = first author surname
        inner = m.group(0)[1:-1].strip()
        surname = re.match(r"[A-Z][a-záéíóú\-]+", inner)
        if surname:
            cd.cited_authors.append(surname.group(0))

    # ── Footnote markers ──────────────────────────────────────────────────────
    cd.footnote_marker_count = len(_footnote_re().findall(body))

    # ── Ibid ──────────────────────────────────────────────────────────────────
    cd.ibid_count = len(_IBID_RE.findall(body))

    # ── Block quotes ──────────────────────────────────────────────────────────
    for m in _DOUBLE_QUOTE_BLOCK.finditer(body):
        wc = len(m.group(0).split())
        if wc > 40:
            cd.block_quote_word_count += wc
        else:
            cd.short_quote_count += 1
    for m in _indent_blocks(body):
        cd.block_quote_word_count += len(m.group(0).split())

    # ── Per-paragraph citation density ────────────────────────────────────────
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    all_citation_re = re.compile(
        _PAREN_CITATION.pattern
        + r"|"
        + _SCRIPTURE_PAREN.pattern
        + r"|"
        + _footnote_re().pattern
        + r"|"
        + _IBID_RE.pattern,
        re.IGNORECASE | re.UNICODE,
    )
    for para in paragraphs:
        count = len(all_citation_re.findall(para))
        cd.citations_per_paragraph.append(count)

    # ── Citation position within sentence ────────────────────────────────────
    # Rough sentence split; for each citation, determine whether it appears
    # near the start, middle, or end of the sentence it falls in.
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z\"\'])", body)
    for sent in sentences:
        # Find all citation positions in this sentence
        sent_len = len(sent)
        if sent_len < 10:
            continue
        for cit_re in (_PAREN_CITATION, _SCRIPTURE_PAREN, _footnote_re()):
            for m in cit_re.finditer(sent):
                rel_pos = m.start() / sent_len  # 0=start, 1=end
                # Remap: 0=start (authority-led), 1=end (assertive)
                cd.citation_positions.append(rel_pos)

    # ── Paraphrase markers ────────────────────────────────────────────────────
    cd.paraphrase_marker_count = len(_PARAPHRASE_MARKERS.findall(body))

    return cd


def quotation_spans(body: str) -> list[tuple[int, int]]:
    """FEATURE_SET=3: every double-quoted quotation in the measured body, as
    [start, end), before any is removed. The habit counts these and the
    evidence page shows these. Marks inside an indented block quote are the
    source's own, so they are not read."""
    if not _quotes.has_marks(body):
        return []
    for m in _indent_blocks(body):
        a, b = m.span()
        body = body[:a] + re.sub(r"\S", " ", body[a:b]) + body[b:]
    return _quotes.typed_quote_spans(body)


_NAME_V3 = "[" + _text_rules.UPPER + r"][\w'\u2019-]+"
# "Smith (2020)", "Smith and Jones (2020)": a source cited by name.
_NAME_THEN_YEAR = re.compile(
    r"\b(" + _NAME_V3 + r")(?:\s+et\s+al\.?|\s+(?:and|&)\s+(" + _NAME_V3 + r"))?"
    r"\s*\((?:1[5-9]|20)\d\d[a-z]?(?:,[^()\n]*)?\)"
)
# Read under FEATURE_SET=3 only (here and in tier16). The marks around the heading
# stay on its line: \W would run over line ends, read a long run of blank lines
# again from each of them, and take the "[" of a "[1] Smith" below the heading.
_LIST_OF_SOURCES = re.compile(
    r"^[^\w\n]*(?:works?\s+(?:cited|referenced|consulted)|references?(?:\s+list)?|"
    r"(?:selected\s+|annotated\s+)?bibliography|literature\s+cited|"
    r"sources?(?:\s+(?:cited|consulted|used))?)[^\w\n]*$",
    re.IGNORECASE | re.MULTILINE,
)
# An entry opens with the surname: "Smith, John." or "Smith, J., & Jones, K."
_ENTRY = re.compile(
    r"^[^\w\n]*(?:\d{1,3}[.)\]]*\s+)?(" + _NAME_V3 + r"),\s+([" + _text_rules.UPPER + r"][^\n]*)",
    re.M,
)
_ENTRY_AUTHORS_END = re.compile(r"[\"\u201c(]|\.\s+[A-Z][a-z]|\d")
_CO_AUTHOR = re.compile(
    r"(?:\band|&)\s+(?:[" + _text_rules.UPPER + r"][\w.]*\s+)*(" + _NAME_V3 + r")"
)


def cited_names(body: str, full_text: str) -> frozenset[str]:
    """FEATURE_SET=3: lower-cased surnames of the sources this paper cites, in
    brackets, by name and year, in its list of sources or in its notes. A
    speaker is a source only when the paper cites that name, so a character
    in a story never is."""
    if not _quotes.has_marks(body):
        return frozenset()
    from . import tier16  # deferred: tier16 imports this module

    names = {author for _, _, kind, author in tier16._paren_parts(body, set()) if author}
    for m in _NAME_THEN_YEAR.finditer(body):
        names.update(n.lower() for n in m.groups() if n)
    heading = _LIST_OF_SOURCES.search(full_text)
    for m in _ENTRY.finditer(full_text, heading.end()) if heading else ():
        names.add(m.group(1).lower())
        authors = _ENTRY_AUTHORS_END.split(m.group(2), maxsplit=1)[0]
        names.update(n.lower() for n in _CO_AUTHOR.findall(authors))
    _, notes = tier16._source_list(full_text)
    names.update(n for n in tier16._note_authors(notes).values() if n)
    return frozenset(names - tier16._NOT_AUTHORS - {"bible"})


def _separated(text: str, start: int, end: int, blank: str) -> str:
    """A removed inline span must not turn its neighbors into a phrase:
    ``GAP`` stands between them where they would, else ``blank``."""
    while start > 0 and text[start - 1] in " \t":
        start -= 1
    while end < len(text) and text[end] in " \t":
        end += 1
    # What follows a removed opening quotation is not the end of the sentence
    # before it: 'It rained. "..." argues Smith.'
    if start and text[start - 1] in ".!?" and text[end : end + 1].islower():
        return " " + _text_rules.GAP + " "
    if (
        start
        and end < len(text)
        and text[start - 1] not in "\n.,;:!?"
        and text[end] not in "\n.,;:!?"
    ):
        return " " + _text_rules.GAP + " "
    return blank


def prose_edits_v3(
    body: str,
    names: frozenset[str] = frozenset(),
    frames: list[int] | None = None,
    cuts: list[int] | None = None,
    cites: list[int] | None = None,
):
    """Yield successive edit batches shared by extraction and located evidence.

    ``names``: the paper's ``cited_names``. ``frames``, ``cuts`` and ``cites`` receive
    the offsets described on ``CitationData``, in the text a batch edits.
    Offsets in each batch refer to the result of the preceding one. Keep
    citations in CitationData, which is built before these edits.
    """
    if not _indent_is_paragraph_style(body):
        ops = [(m.start(), m.end(), " ") for m in _INDENT_BLOCK.finditer(body)]
        if ops:
            if cuts is not None:  # "Smith writes:" and the block it introduced
                befores = (body[:a].rstrip() for a, _, _ in ops)
                cuts += [len(s) - 1 for s in befores if s.endswith((":", ","))]
            yield ops
            body = _reflow.apply_ops(body, ops)
    skippers = (_PAREN_CITATION_V3, _SCRIPTURE_PAREN, _footnote_re())
    removed = _quotes.removals(body, skippers, names=names, strip=_ff.quote_strip_enabled())
    if removed:
        ops = [
            (
                r.start,
                r.end,
                _separated(body, r.start, r.end, " ") if r.replacement == " " else r.replacement,
            )
            for r in removed
        ]
        if frames is not None:
            frames += sorted({r.verb for r in removed if r.verb is not None})
        if cuts is not None:
            cuts += [r.cut for r in removed if r.cut is not None]
            cuts.sort()
        yield ops
        body = _reflow.apply_ops(body, ops)
    for pat in skippers:
        ops = [
            (a, b, _separated(body, a, b, "")) for a, b in (m.span() for m in pat.finditer(body))
        ]
        if ops:
            if cites is not None and pat is not skippers[2]:
                cites += [a for a, _, _ in ops]
                cites.sort()
            yield ops
            body = _reflow.apply_ops(body, ops)


def _shift_frames(frames: list[int], edits) -> list[int]:
    """Map sorted offsets through one batch of edits, dropping removed verbs."""
    result = []
    pending = iter(frames)
    pos = next(pending, None)
    delta = 0
    for start, end, replacement in edits:
        while pos is not None and pos < end:
            if pos < start:
                result.append(pos + delta)
            pos = next(pending, None)
        if pos is None:
            return result
        delta += len(replacement) - (end - start)
    if pos is not None:
        result.append(pos + delta)
    result.extend(p + delta for p in pending)
    return result


def _shift_cuts(cuts: list[int], edits) -> list[int]:
    """Map sorted boundary offsets through one batch of edits. A cut inside or
    at the edge of an edit stays there: the place outlives the text."""
    result = []
    pending = iter(cuts)
    pos = next(pending, None)
    delta = 0
    for start, end, replacement in edits:
        while pos is not None and pos <= end:
            inside = min(pos - start, len(replacement)) if pos > start else pos - start
            result.append(start + delta + inside)
            pos = next(pending, None)
        if pos is None:
            return result
        delta += len(replacement) - (end - start)
    result.append(pos + delta)
    result.extend(p + delta for p in pending)
    return result


def _source_sentences(citation_data: CitationData | None) -> list[int]:
    """FEATURE_SET=3: where in the body each sentence starts that tier16's
    citation rules read as crediting a source. They see the brackets, notes and
    list of sources that the prose no longer has."""
    if citation_data is None or getattr(citation_data, "body", None) is None:
        return []
    from .text_sources_v3 import text_reference_marks
    from .tier16 import _v3  # tier16 imports this module

    found = _v3(citation_data)
    if found is None:
        return []
    if not found.formats:
        # No bracket, note or verse anywhere, and people talking: a short
        # story, where "Owen said" is a character speaking.
        from .sources_v3 import _MIN_DIALOGUE_TAGS, dialogue_speakers

        if dialogue_speakers(citation_data.body)[0] >= _MIN_DIALOGUE_TAGS:
            return []
    return sorted({*found.source_starts, *text_reference_marks(citation_data.body)})


def _clean_prose(
    body: str,
    citation_data: CitationData | None = None,
    names: frozenset[str] | None = None,
) -> str:
    """
    Remove citation markers and block quotes from body prose.

    Keeps signal phrases intact. Strips:
    - Parenthetical citations
    - Scripture parenthetical references
    - Footnote superscript markers
    - Block quotes (indented or > 40 words in quotes)
    - With QUOTE_STRIP_ENABLED on, every double-quoted quotation of 8 words
      or more (``features.quotes``)
    """
    if _ff.text_v3():
        prose = body
        frames: list[int] = []
        cuts: list[int] = []
        cites: list[int] = []
        marks = _source_sentences(citation_data)

        def track(edits) -> None:
            if frames:
                frames[:] = _shift_frames(frames, edits)
            if cuts:
                cuts[:] = _shift_cuts(cuts, edits)
            if cites:
                cites[:] = _shift_cuts(cites, edits)
            if marks:
                marks[:] = _shift_cuts(marks, edits)

        for edits in prose_edits_v3(body, names or frozenset(), frames, cuts, cites):
            track(edits)
            prose = _reflow.apply_ops(prose, edits)
        # Track only these places through the same whitespace edits as the
        # prose and TextDoc.clean. Never insert markers in the text.
        for pattern, repl in ((r" {2,}", " "), (r"(?<!\s)\s+(?=[.,;:!?])", "")):
            track([(m.start(), m.end(), repl) for m in re.finditer(pattern, prose)])
            prose = re.sub(pattern, repl, prose)
        if (frames or cuts or cites or marks) and citation_data is not None:
            lead = len(prose) - len(prose.lstrip())
            track(
                [(m.start(), m.end(), " ") for m in re.finditer(r"\s+", prose) if m.start() >= lead]
            )
            citation_data.quoted_frames = tuple(p - lead for p in frames)
            citation_data.quote_cuts = tuple(
                min(max(0, p - lead), len(prose.strip())) for p in cuts
            )
            citation_data.citation_cuts = tuple(
                min(max(0, p - lead), len(prose.strip())) for p in cites
            )
            citation_data.source_marks = tuple(
                min(max(0, p - lead), len(prose.strip())) for p in marks
            )
        return prose.strip()

    # Remove block quotes (indented) first so we don't process their content
    prose = body if _indent_is_paragraph_style(body) else _INDENT_BLOCK.sub(" ", body)

    # Remove long quoted blocks
    def _maybe_strip_quote(m: re.Match) -> str:
        wc = len(m.group(0).split())
        return " " if wc > 40 else m.group(0)

    prose = _DOUBLE_QUOTE_BLOCK.sub(_maybe_strip_quote, prose)

    # The shorter quotations come AFTER the long-quote rule, never before: it
    # removes their marks, and with them gone that rule could pair an
    # unclosed opening mark with a stray closing one (an inch mark, a typo)
    # and delete the student's own prose between them. Run first, the long
    # rule sees exactly the marks it sees under v1.
    if _ff.quote_strip_enabled():
        skippers = (_PAREN_CITATION, _SCRIPTURE_PAREN, _footnote_re())
        prose = _reflow.apply_ops(prose, _quotes.quote_ops(prose, skippers))

    # Strip parenthetical citations and scripture refs
    prose = _PAREN_CITATION.sub("", prose)
    prose = _SCRIPTURE_PAREN.sub("", prose)

    # Strip footnote superscript markers
    prose = _footnote_re().sub("", prose)

    # Collapse multiple spaces / clean up punctuation gaps
    prose = re.sub(r" {2,}", " ", prose)
    prose = re.sub(r"\s+([.,;:!?])", r"\1", prose)
    prose = prose.strip()

    return prose
