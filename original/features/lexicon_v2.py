"""Reworked word-list habits (``FEATURE_SET=2``; off by default).

Why
---
The first word-list habits (``tier1``/``tier2``/``tier3``/``tier7`` with the
lists in ``constants``) match words with no regard to how they are used:
"May 2026" counted as a hedge and a modal verb, "about grief" and "rather
than" as hedges, "It is clearly wrong" as two confident-statement words, and
"the second chapter", "so long" or "the thing that is wrong" as linking words.
This module counts the same habits with rules a reader would apply. It is used
only when ``features.feature_flags.lexicon_v2()`` is on; otherwise the old
functions run unchanged.

Hedges
------
The list follows Hyland's hedges (Metadiscourse, 2005, appendix), the standard
list for academic writing, with the rules Hyland himself asks for ("every
instance should be studied in its sentential co-text"):

* may / might / could count only as modal verbs (spaCy tag ``MD``), so the
  month "May" never counts; "May I ..." at the start of a sentence asks
  permission and does not count.
* would counts only in "would seem / appear / suggest / ..." (habitual
  "would walk" and requests do not).
* about / around count only before a number ("about forty", "around $40").
* rather does not count in "rather than" or "would rather".
* appear counts only before "to" or "that" (not "appeared on stage");
  tend only before "to".
* think / believe / feel / suspect / guess count only after "I" or "we".
* phrases ("to some extent", "it is possible that", "in my view", ...) match
  whole words, longest first, and a word inside a counted phrase is not
  counted again.

Word classes come from the paper's own spaCy parse (``TextDoc.spacy_doc``,
the shared pipeline Tier 5 already runs), so no other model is loaded. Without
spaCy, a small fallback rule keeps the month out ("May" capitalised inside a
sentence, or next to a number).

Every function returns ``(start, end)`` spans in ``TextDoc.clean``, so the
staff evidence pages can quote exactly what was counted (``evidence.py``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..constants import ASSERTION_WORDS, DISCOURSE_MARKERS, MODAL_VERBS, TRANSITION_PHRASES
from . import feature_flags as _ff
from . import text_rules as _text_rules

_OLD_TOKEN = re.compile(r"\b\w+(?:'\w+)?\b")

Span = tuple[int, int]

# ── Hyland (2005) hedges, as used here ───────────────────────────────────────

HEDGE_PHRASES_V2 = frozenset(
    {
        "to some extent", "to a certain extent", "to a large extent", "to some degree",
        "to a degree", "to a certain degree", "in some ways", "in some sense", "in a sense",
        "in many respects", "in general", "in most cases", "in most instances", "on the whole",
        "in my opinion", "in my view", "in our opinion", "in our view", "in this view",
        "from my perspective", "from our perspective", "from this perspective",
        "to my knowledge", "as far as i know", "as far as i can tell", "more or less",
        "not necessarily", "it is possible that", "it is likely that", "it is unlikely that",
        "it is probable that", "it is conceivable that", "it seems", "it appears",
        "certain amount", "certain extent", "certain level",
    }
)  # fmt: skip
HEDGE_ADVERBS_V2 = frozenset(
    {
        "almost", "apparent", "apparently", "approximately", "arguably", "broadly",
        "conceivably", "doubtful", "essentially", "fairly", "frequently", "generally",
        "largely", "likely", "mainly", "maybe", "mostly", "nearly", "often", "partially",
        "partly", "perhaps", "plausible", "plausibly", "possible", "possibly", "presumably",
        "probable", "probably", "quite", "relatively", "roughly", "seemingly", "sometimes",
        "somewhat", "typical", "typically", "uncertain", "uncertainly", "unclear",
        "unclearly", "unlikely", "usually", "virtually",
    }
)  # fmt: skip
HEDGE_MODALS_V2 = frozenset({"may", "might", "could", "couldn't"})
HEDGE_VERBS_V2 = frozenset(
    {
        "seem", "seems", "seemed", "suggest", "suggests", "suggested", "indicate",
        "indicates", "indicated", "suppose", "supposes", "suspect", "suspects", "assume",
        "assumes", "assumed", "estimate", "estimates", "estimated", "postulate",
        "postulates", "postulated", "doubt",
    }
)  # fmt: skip
_APPEAR = frozenset({"appear", "appears", "appeared"})
_TEND = frozenset({"tend", "tends", "tended"})
_FIRST_PERSON_COGNITION = frozenset(
    {"think", "believe", "feel", "felt", "suspect", "guess", "doubt"}
)
_WOULD_EPISTEMIC = frozenset(
    {"seem", "appear", "suggest", "indicate", "argue", "guess", "think", "imagine", "say", "expect"}
)
_NUMBER_WORDS = frozenset(
    {
        "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "fifteen", "twenty", "thirty", "forty", "fifty", "sixty",
        "seventy", "eighty", "ninety", "hundred", "a", "half", "dozen",
    }
)  # fmt: skip
_MONTH_NEIGHBOURS = re.compile(r"\d")
_DETERMINERS = frozenset({"the", "a", "an", "his", "her", "my", "their", "our", "your", "its"})

# Confident-statement words: the old list with whole-word matching. "must" is
# left out: in student prose it is mostly obligation ("we must act"), and
# Hyland lists it as a booster only in its "must be (possibility)" sense.
ASSERTION_WORDS_V2 = frozenset(ASSERTION_WORDS - {"must"})

# Linking words whose other uses are common: counted only where they link.
_LINK_AT_START = frozenset({"first", "second", "third", "next"})
_LINK_AFTER_PAUSE = frozenset({"so", "then"})
_SO_NOT_LINKING = frozenset({"much", "many", "far", "long", "few", "little", "well", "to"})

_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


# ── Helpers ──────────────────────────────────────────────────────────────────


def _phrase_pattern(phrase: str) -> re.Pattern:
    words = [re.escape(w) for w in phrase.split()]
    return re.compile(r"(?<![\w'])" + r"\s+".join(words) + r"(?![\w'])", re.IGNORECASE)


_PATTERN_CACHE: dict[str, re.Pattern] = {}


def _pattern(phrase: str) -> re.Pattern:
    p = _PATTERN_CACHE.get(phrase)
    if p is None:
        p = _PATTERN_CACHE[phrase] = _phrase_pattern(phrase)
    return p


def _longest_first(
    text: str, phrases: Iterable[str], keep=lambda text, a, b, phrase: True
) -> list[tuple[int, int, str]]:
    """Whole-word, case-insensitive matches, longest phrase first; a match that
    overlaps one already taken is skipped. ``keep`` can veto a match."""
    taken: list[tuple[int, int, str]] = []
    used = bytearray(len(text))
    for phrase in sorted(phrases, key=lambda p: (-len(p), p)):
        for m in _pattern(phrase).finditer(text):
            a, b = m.span()
            if any(used[a:b]) or not keep(text, a, b, phrase):
                continue
            used[a:b] = b"\x01" * (b - a)
            taken.append((a, b, phrase))
    return sorted(taken)


def _at_sentence_start(text: str, i: int) -> bool:
    j = i - 1
    while j >= 0 and (text[j].isspace() or text[j] in "\"'(\u201c\u2018["):
        j -= 1
    if j < 0:
        return True
    if text[j] in ".!?":
        return True
    if text[j] in "\"'\u201d\u2019)" and j > 0 and text[j - 1] in ".!?":
        return True
    return False


def _after_pause(text: str, i: int) -> bool:
    j = i - 1
    while j >= 0 and text[j].isspace():
        j -= 1
    return j < 0 or text[j] in ",;:\u2014\u2013-" or _at_sentence_start(text, i)


def _next_word(text: str, b: int) -> str:
    m = _WORD.match(text, len(text) - len(text[b:].lstrip()))
    return m.group(0).lower() if m else ""


def _prev_word(text: str, a: int) -> str:
    m = re.search(r"([A-Za-z]+(?:'[A-Za-z]+)?)[^A-Za-z]*$", text[max(0, a - 80) : a])
    return m.group(1).lower() if m else ""


def _next_is_number(text: str, b: int) -> bool:
    rest = text[b:].lstrip()
    if rest[:1].isdigit() or (rest and rest[0] in "$\u00a3\u20ac"):
        return True
    m = _WORD.match(rest)
    if not m:
        return False
    word = m.group(0).lower()
    if word == "a":  # "about a dozen", "around a hundred"
        return _next_word(rest, m.end()) in {"dozen", "hundred", "thousand", "third", "quarter"}
    return word in _NUMBER_WORDS


def _tags(doc) -> dict[int, tuple[str, str]] | None:
    """{character offset in doc.clean: (tag, coarse class)} from the paper's
    own spaCy parse, or None without spaCy."""
    sp = doc.spacy_doc
    if sp is None:
        return None
    return {t.idx: (t.tag_, t.pos_) for t in sp}


def _month_like(text: str, a: int, b: int) -> bool:
    """Fallback without spaCy: "May" as the month."""
    if text[a:b] != "May":
        return False
    before, after = text[max(0, a - 4) : a], text[b : b + 4]
    if _MONTH_NEIGHBOURS.search(before) or _MONTH_NEIGHBOURS.search(after):
        return True
    return not _at_sentence_start(text, a)


# ── Hedges ───────────────────────────────────────────────────────────────────


def hedge_spans(doc) -> list[Span]:
    text = doc.clean
    tags = _tags(doc)
    out = [(a, b) for a, b, _ in _longest_first(text, HEDGE_PHRASES_V2)]
    used = bytearray(len(text))
    for a, b in out:
        used[a:b] = b"\x01" * (b - a)
    for m in _WORD.finditer(text):
        a, b = m.span()
        if any(used[a:b]):
            continue
        if _is_hedge(text, a, b, m.group(0), tags):
            out.append((a, b))
    return sorted(out)


def _is_hedge(text: str, a: int, b: int, word: str, tags) -> bool:
    w = word.lower()
    # A word spaCy split differently has no tag at this offset: treat it as untagged.
    tag = tags.get(a, ("", "")) if tags is not None else None
    if w in HEDGE_MODALS_V2:
        if w == "may" and _at_sentence_start(text, a) and _next_word(text, b) in {"i", "we"}:
            return False  # "May I ask ...": permission
        if tag is not None:
            return tag[0] == "MD"
        return not _month_like(text, a, b)
    if w in {"would", "wouldn't"}:
        return _next_word(text, b) in _WOULD_EPISTEMIC
    if w in {"about", "around"}:
        return _next_is_number(text, b)
    if w == "rather":
        return _next_word(text, b) != "than" and _prev_word(text, a) not in {"would", "i'd", "we'd"}
    if w in HEDGE_ADVERBS_V2:
        return tag is None or tag[1] in {"ADV", "ADJ"}
    if w in _APPEAR:
        return _next_word(text, b) in {"to", "that"}
    if w in _TEND:
        return _next_word(text, b) == "to"
    if w in _FIRST_PERSON_COGNITION and _prev_word(text, a) in {"i", "we"}:
        return True
    if w in HEDGE_VERBS_V2:
        if w == "doubt":
            return _prev_word(text, a) not in {"no", "without", "beyond"}
        return tag is None or tag[1] in {"VERB", "AUX"}
    return False


# ── Confident statements ─────────────────────────────────────────────────────


def assertion_spans(doc) -> list[Span]:
    return [(a, b) for a, b, _ in _longest_first(doc.clean, ASSERTION_WORDS_V2)]


# ── Modal verbs ──────────────────────────────────────────────────────────────


def modal_spans(doc) -> list[Span]:
    """Modal verbs among the paper's words (the old count's ``lower_words``),
    counted only when spaCy tags them as modals; without spaCy, the old count
    less the month "May" and names like "Will" inside a sentence."""
    text = doc.clean
    tags = _tags(doc)
    out = []
    v3 = _ff.text_v3()
    token = _text_rules._TOKEN if v3 else _OLD_TOKEN
    for m in token.finditer(text):
        word = _text_rules.straight(m.group(0)) if v3 else m.group(0)
        is_word = _text_rules.is_word(word) if v3 else word.isalpha()
        if not is_word or word.lower() not in MODAL_VERBS:
            continue
        a, b = m.span()
        if _prev_word(text, a) in _DETERMINERS:
            continue  # "the can", "her will": nouns, whatever the tagger says
        if tags is not None:
            if tags.get(a, ("", ""))[0] != "MD":
                continue
        elif word[0].isupper() and not _at_sentence_start(text, a):
            continue  # "Will Smith", "in May"
        elif _month_like(text, a, b):
            continue
        out.append((a, b))
    return out


# ── Linking words ────────────────────────────────────────────────────────────


def _links_here(text: str, a: int, b: int, phrase: str) -> bool:
    p = phrase.lower()
    if p in _LINK_AT_START:
        return _at_sentence_start(text, a)
    if p in _LINK_AFTER_PAUSE:
        if not _after_pause(text, a):
            return False
        return not (p == "so" and _next_word(text, b) in _SO_NOT_LINKING)
    if p == "that is":
        return _after_pause(text, a) or text[b : b + 1] == ","
    return True


def transition_spans(doc) -> list[Span]:
    if _ff.text_v3():
        return transition_spans_v3(doc)
    return [(a, b) for a, b, _ in _longest_first(doc.clean, TRANSITION_PHRASES, _links_here)]


def discourse_markers(text: str) -> list[tuple[str, str]]:
    """(marker, category) for each different marker used as a link at least
    once, in ``DISCOURSE_MARKERS`` order (the old function's shape)."""
    if _ff.text_v3():
        return [(mk, cat) for mk, cat, _ in _first_markers_v3(text)]
    return [(mk, cat) for mk, cat, _ in _first_markers(text)]


def first_marker_spans(text: str, category: str | None) -> list[Span]:
    found = _first_markers_v3(text) if _ff.text_v3() else _first_markers(text)
    return sorted(span for _, cat, span in found if category is None or cat == category)


def _first_markers(text: str) -> list[tuple[str, str, Span]]:
    found = []
    for marker, cat in DISCOURSE_MARKERS.items():
        for m in _pattern(marker).finditer(text):
            if _links_here(text, m.start(), m.end(), marker):
                found.append((marker, cat, m.span()))
                break
    return found


# ── FEATURE_SET=3: linking words counted only where they link ─────────────────
#
# Definition followed: Halliday & Hasan (1976, Cohesion in English, ch. 5),
# conjunction as a cohesive relation between clauses or sentences, in four
# classes (additive, adversative, causal, temporal). A listed word counts only
# where it does that job. Its other uses are left out:
#
# * "so" as a degree word ("so much", "so simple") or a pro-form ("said so",
#   "do so"), and "as ..., so ..." (a comparison); "and so" and "so that" count.
# * ordinals as adjectives or in names ("the first musket", "Second Vatican
#   Council"): "first / second / third / next" count only opening a sentence
#   as an enumerator ("Second, ...", "First we ...").
# * "then" meaning "at that time" ("the union then forming") or "in that case"
#   ("would then owe", "if ..., then ..."); "then, too" adds. Under the
#   temporal class "then" counts only as a sequence link ("and then",
#   "Then he rose."); as a transition an inferential "then" between commas also
#   counts (Halliday & Hasan list it as causal).
# * "yet" meaning "so far / still" ("not yet", "buried Daniel yet"); "while"
#   meaning "during" ("while on a visit", "for a while"); "but" meaning
#   "except / only" ("no hand but His", "cannot but see", "but 2500 men");
#   "besides" meaning "other than" ("something else besides himself");
#   "however" as a degree word ("however well disposed"); "as though" (a
#   comparison); "may / might as well" and "about as well as he did".
# * "but" joining two phrases rather than two clauses ("not regulations but
#   descriptions"): structural coordination, not cohesion (Halliday & Hasan
#   1976, 5.2; Biber et al. 1999, 2.4.7 on phrasal vs clausal coordination).
#   "not only ... but (also)" is additive, so it is not a contrast.
# * prepositions: "instead of", "despite" (except "despite this, ..."),
#   "since" before a noun phrase ("since the patristic period", time).
# * part of a longer phrase: "as well as" and "at first" are matched whole,
#   so "as well" or "first" is never quoted out of them.
#
# A few common connectives missing from the old list are added (in the same
# four classes): "at first", "after that", "afterwards", "meanwhile", "in the
# end", "even so", "on the contrary", "that is why", "because of this", "for
# that reason", "as a consequence", "on top of that", "what is more", "to sum
# up", plus "as well as" (additive coordination; "as well" stays).
#
# Word classes come from the paper's own spaCy parse (the shared pipeline Tier
# 5 runs). Without spaCy the rules fall back to word position only and are
# conservative: a use they cannot tell apart is not counted.

LINK_EXTRA_V3: dict[str, str] = {
    "as well as": "additive",
    "on top of that": "additive",
    "what is more": "additive",
    "even so": "adversative",
    "on the contrary": "adversative",
    "that is why": "causal",
    "because of this": "causal",
    "for that reason": "causal",
    "as a consequence": "causal",
    "at first": "temporal",
    "after that": "temporal",
    "afterwards": "temporal",
    "meanwhile": "temporal",
    "in the end": "temporal",
    "to sum up": "temporal",
}
#: Marker list under FEATURE_SET=3: the old list (same order) plus the additions.
DISCOURSE_MARKERS_V3: dict[str, str] = {**DISCOURSE_MARKERS, **LINK_EXTRA_V3}
TRANSITION_PHRASES_V3 = frozenset(TRANSITION_PHRASES | set(LINK_EXTRA_V3))

_SUBJECT_WORDS = frozenset(
    {"i", "we", "you", "he", "she", "it", "they", "there", "this", "these", "those", "let", "let's"}
)
_CLAUSE_START = _SUBJECT_WORDS | frozenset({"the", "a", "an", "our", "my", "his", "her", "their"})
_BE_DO = frozenset(
    {"is", "was", "are", "were", "be", "been", "being", "not", "just", "only", "if", "do",
     "did", "does", "done"}
)  # fmt: skip
_BUT_EXCEPT_BEFORE = frozenset(
    {"cannot", "can't", "couldn't", "nothing", "none", "all", "anything", "everything",
     "nobody", "anyone", "everyone", "no"}
)  # fmt: skip
_BUT_ONLY_AFTER = frozenset({"few", "little", "seldom", "once", "lately", "recently", "too"})
_AS_WELL_COMPARATIVE = frozenset(
    {"may", "might", "could", "would", "just", "about", "quite", "nearly", "almost", "fully",
     "equally", "not", "so", "very", "pretty", "every", "twice", "full"}
)  # fmt: skip
_WHILE_NOUN = frozenset(
    {"a", "the", "worth", "little", "long", "short", "great", "good", "this", "was", "is", "were"}
)  # "for a while"; "It was while he ...": time
_STANCE_ADVERBS = frozenset(
    {"clearly", "evidently", "notably", "importantly", "significantly", "specifically"}
)
_DEGREE_AFTER = frozenset(
    {"much", "many", "little", "few", "great", "small", "long", "far", "hard", "well", "often"}
)
_ORDINAL_LINKS = frozenset({"first", "second", "third", "next"})


# A small cache of spaCy parses by text, so the engine and the evidence page
# (which pass only the text) read one parse. Same pipeline as
# ``TextDoc.spacy_doc``, so the tags are identical whichever filled it.
_PARSES: dict[str, object] = {}
_PARSE_KEEP = 4


def remember_parse(text: str, parsed) -> None:
    """Hand this module a parse of ``text`` already made (``TextDoc.spacy_doc``)."""
    if parsed is None:
        return
    _PARSES.pop(text, None)
    _PARSES[text] = parsed
    while len(_PARSES) > _PARSE_KEEP:
        _PARSES.pop(next(iter(_PARSES)))


def _parse(text: str):
    if text in _PARSES:
        return _PARSES[text]
    from .tier5 import _get_nlp  # deferred, as in tier1.TextDoc.spacy_doc

    nlp = _get_nlp()
    if nlp == "unavailable":
        return None
    parsed = nlp(text)
    remember_parse(text, parsed)
    return parsed


def _tokens_at(parsed) -> dict | None:
    if parsed is None:
        return None
    return {t.idx: t for t in parsed}


def _next_char(text: str, b: int) -> str:
    rest = text[b:].lstrip()
    return rest[:1]


def _prev_char(text: str, a: int) -> str:
    j = a - 1
    while j >= 0 and text[j].isspace():
        j -= 1
    return text[j] if j >= 0 else ""


def _sentence_prefix(text: str, a: int) -> str:
    """Lower-cased text from the start of the sentence holding ``a`` up to it."""
    j = a
    while j > 0:
        if text[j - 1] in ".!?" and (j == len(text) or text[j].isspace()):
            break
        j -= 1
    return text[j:a].lower().lstrip(" \"'(“‘[")


def _linked_pause(text: str, a: int) -> bool:
    """After a pause, or right after an "and" / "but" that is itself a link."""
    if _after_pause(text, a):
        return True
    m = re.search(r"\b(and|but)\s+$", text[max(0, a - 8) : a], re.IGNORECASE)
    return bool(m)


def _clause_verb(tok) -> bool:
    return tok is not None and tok.pos_ in {"VERB", "AUX"}


def _but_joins_clauses(tok) -> bool | None:
    """True when "but" joins two clauses (its second conjunct is a verb), False
    when it joins phrases, None when the parse does not say."""
    if tok.dep_ != "cc":
        return False if tok.dep_ in {"prep", "pobj"} else None
    conj = [c for c in tok.head.children if c.dep_ == "conj" and c.i > tok.i]
    if not conj:
        return None
    return _clause_verb(min(conj, key=lambda c: c.i))


def _clause_prefix(text: str, a: int) -> str:
    """``_sentence_prefix`` cut back to the last colon, semicolon or dash."""
    return re.split(r"[:;\u2014\u2013]", _sentence_prefix(text, a))[-1].lstrip(" \"'(\u201c\u2018")


def _link_v3(text: str, a: int, b: int, phrase: str, toks, purpose: str) -> bool | str:
    """Does this occurrence of ``phrase`` link two clauses or sentences?
    ``purpose`` is "marker" (the four-class share and marker density) or
    "transition" (transition density). A string answer is yes, in that class
    rather than the list's (only "then" as an inference: causal)."""
    p = phrase.lower()
    nxt = _next_word(text, b)
    nch = _next_char(text, b)
    start = _at_sentence_start(text, a)
    # The word right before, with only spaces between (else "").
    m_prev = re.search(r"([A-Za-z]+(?:['\u2019][A-Za-z]+)?)\s+$", text[max(0, a - 40) : a])
    prv = m_prev.group(1).lower().replace("\u2019", "'") if m_prev and not start else ""
    pause = _after_pause(text, a)
    tok = toks.get(a) if toks is not None else None
    nxt_tok = None
    if toks is not None:
        m = _WORD.match(text, len(text) - len(text[b:].lstrip()))
        nxt_tok = toks.get(m.start()) if m else None

    if p == "so":
        if nxt in {"on", "forth"} or prv in {"or", "in", "do", "did", "does", "done"}:
            return False
        if nxt == "that":
            return prv not in _BE_DO
        if not _linked_pause(text, a) or nxt in _SO_NOT_LINKING:
            return False
        if re.match(r"\s*[A-Za-z]+\s+an?\b", text[b:]):
            return False  # "so prostitute an attempt": degree
        if nch in ".!?;:)" or (nch == "," and not start):
            return False  # "it was so; ...": a pro-form
        if re.match(r"(?:just |even )?as\b", _clause_prefix(text, a)):
            return False  # "as ..., so ...": a comparison
        if nxt_tok is not None and nch != ",":
            if nxt_tok.tag_ in {"JJ", "JJR", "JJS", "VBN"}:
                return False
            if nxt_tok.tag_.startswith("RB") and nxt.endswith("ly"):
                return False
        elif nxt.endswith("ly"):
            return False
        return True

    if p == "then":
        if nxt == "too" or text[b:].lstrip().lower().startswith(", too"):
            return False  # "then, too": adds
        prefix = _sentence_prefix(text, a)
        if re.search(r"\bif\b", prefix) and _prev_char(text, a) in ",\u2014\u2013":
            return "causal"  # "if ..., then ...": a condition (causal-conditional)
        if prv == "but":
            return purpose == "transition"  # "but then": concessive, not a sequence
        if start or prv == "and" or _prev_char(text, a) in ";:\u2014\u2013":
            return True  # a sequence: "Then he rose.", "and then"
        if _prev_char(text, a) == "," and nch == ",":
            return "causal"  # inferential ", then,": "Grace, then, is ..."
        return False

    if p in _ORDINAL_LINKS:
        if p == "first" and re.match(r"\s*,?\s*(?:and\s+)?then\b", text[b:], re.IGNORECASE):
            return True  # "make him righteous first and then declare it"
        if not start:
            return False
        if nch == ",":
            return True
        if nxt[:1].isupper() or not nxt:
            return False
        rest = text[b:].lstrip()
        if rest[:1].isupper():
            return False  # "Second Vatican Council": part of a name
        if tok is not None:
            return tok.dep_ == "advmod" and nxt in _CLAUSE_START
        return nxt in _SUBJECT_WORDS

    if p == "yet":
        if prv in {"not", "as", "nor"} or nch in ".!?;:)":
            return False
        if not (start or pause or prv in {"and", "but", "or"}):
            return False
        if nch == "," and not (start or prv in {"and", "but"}):
            return False
        return not nxt.endswith("ing")  # "yet trembling": still

    if p == "but":
        if prv in _BUT_EXCEPT_BEFORE or re.search(r"\bno\s+\w+\s+$", text[max(0, a - 30) : a]):
            return False  # "nothing but", "cannot but", "no hand but His"
        if not start and (nxt in _BUT_ONLY_AFTER or nch.isdigit()):
            return False  # "but 2500 men", "but seldom": only
        if purpose == "marker" and (
            nxt == "also"
            or re.search(r"\bnot\s+(only|merely|just|simply)\b", _sentence_prefix(text, a))
        ):
            return False  # "not only ... but also": adds
        if start:
            return True
        if tok is not None:
            joined = _but_joins_clauses(tok)
            if joined is not None:
                return joined
        prev = _prev_char(text, a)
        return prev in ";:\u2014\u2013" or (prev == "," and nxt in _SUBJECT_WORDS)

    if p == "while":
        if prv in _WHILE_NOUN:
            return False
        if tok is not None:
            if tok.dep_ != "mark":
                return False
            head = tok.head
            if any(c.dep_ in {"nsubj", "nsubjpass", "expl"} for c in head.children):
                return True
            return False  # "while riding along", "while on a visit": during
        return (start or _prev_char(text, a) == ",") and nxt in _CLAUSE_START

    if p == "though":
        return prv != "as"

    if p == "however":
        if nch in {",", ".", ";", ":", "!", "?", ""}:
            return True
        if nxt in _DEGREE_AFTER:
            return False
        if nxt_tok is not None:
            return not (nxt_tok.tag_.startswith("JJ") or nxt_tok.tag_.startswith("RB"))
        return not nxt.endswith("ly")

    if p == "instead":
        return nxt != "of"

    if p == "thus":
        if pause or prv == "and":
            return True
        if nxt_tok is not None:
            # "honouring God's will thus in everything": manner, not inference
            return nxt_tok.pos_ not in {"ADP", "PUNCT"}
        return nch not in ".!?;:,"

    if p == "despite":
        m = re.match(r"\s*(?:all\s+)?(this|that|these|those|it)\s*,", text[b:], re.IGNORECASE)
        return bool(m)

    if p == "since":
        if prv == "ever" or nxt in {"then", "when"}:
            return False
        if tok is not None:
            if tok.dep_ != "mark":
                return False  # "since the patristic period": time
            main = tok.head.head
            # "has come ... since they found": a perfect main clause marks time
            return not any(
                c.dep_ == "aux" and c.lower_ in {"has", "have", "had"} for c in main.children
            )
        return nxt in _SUBJECT_WORDS

    if p == "besides":
        return start or nch == ","

    if p in {"as well", "as well as"}:
        if prv in _AS_WELL_COMPARATIVE:
            return False
        if p == "as well" and nxt == "as":
            return False  # matched whole as "as well as"
        if p == "as well as" and nxt in {"i", "we", "you", "he", "she", "they"}:
            return False  # "as well as he did": a comparison
        return True

    if p in {"ultimately", "previously"}:
        return pause or nch == ","

    if p == "to begin":
        return nxt == "with" or (start and nch == ",")

    if p == "accordingly":
        return pause or nch not in ".!?;"

    if p == "that is":
        return nch in {",", ":", "\u2014", "\u2013", "-"} or text[b:].lstrip().lower().startswith(
            "to say"
        )

    if p in _STANCE_ADVERBS:
        lead = start or (prv in {"more", "most"} and _at_sentence_start(text, a - len(prv) - 1))
        if nch == ",":
            return lead or pause
        return start and nxt in _CLAUSE_START

    if p == "indeed":
        return pause or nch not in ".!?;,"

    if p == "at first":
        return nxt not in {"sight", "glance", "hand", "blush"}

    if p == "after that":
        return (start or pause) and (nch == "," or nxt in _SUBJECT_WORDS)

    if p in {"in the end", "as a consequence"}:
        return nxt != "of"

    if p == "what is more":
        return (start or pause) and nch == ","

    return True


def _occurrences_v3(
    text: str, phrases: Iterable[str], purpose: str
) -> list[tuple[int, int, str, str | None]]:
    """Whole-word matches, longest phrase first. A match that overlaps one
    already seen is skipped, whether or not that one linked, so a word inside
    a longer phrase ("well" in "as well as") is never counted on its own."""
    toks = _tokens_at(_parse(text))
    seen = bytearray(len(text))
    taken: list[tuple[int, int, str]] = []
    for phrase in sorted(phrases, key=lambda p: (-len(p), p)):
        for m in _pattern(phrase).finditer(text):
            a, b = m.span()
            if any(seen[a:b]):
                continue
            seen[a:b] = b"\x01" * (b - a)
            linked = _link_v3(text, a, b, phrase, toks, purpose)
            if linked:
                taken.append((a, b, phrase, linked if isinstance(linked, str) else None))
    return sorted(taken)


def transition_spans_v3(doc) -> list[Span]:
    """Every transition used as a link (FEATURE_SET=3); spans in ``doc.clean``."""
    remember_parse(doc.clean, doc.spacy_doc)
    found = _occurrences_v3(doc.clean, TRANSITION_PHRASES_V3, "transition")
    return [(a, b) for a, b, _, _ in found]


def _first_markers_v3(text: str) -> list[tuple[str, str, Span]]:
    """First linking use of each marker (FEATURE_SET=3), in list order. A
    marker used in a second class ("then" as an inference) is a second marker."""
    first: dict[tuple[str, str], Span] = {}
    for a, b, phrase, cat in _occurrences_v3(text, DISCOURSE_MARKERS_V3, "marker"):
        first.setdefault((phrase, cat or DISCOURSE_MARKERS_V3[phrase]), (a, b))
    out = []
    for mk, listed in DISCOURSE_MARKERS_V3.items():
        for cat in (listed, *sorted({"additive", "adversative", "causal", "temporal"} - {listed})):
            if (mk, cat) in first:
                out.append((mk, cat, first[(mk, cat)]))
    return out


def marker_spans_v3(text: str, category: str | None = None) -> list[Span]:
    """Spans the marker habits count under FEATURE_SET=3 (first use of each);
    ``first_marker_spans`` returns the same under FEATURE_SET=3."""
    return sorted(span for _, cat, span in _first_markers_v3(text) if category in (None, cat))
