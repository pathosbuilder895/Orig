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
import threading
from collections import OrderedDict
from collections.abc import Iterable

from ..constants import ASSERTION_WORDS, DISCOURSE_MARKERS, MODAL_VERBS, TRANSITION_PHRASES
from . import feature_flags as _ff
from . import link_spellings as _spell
from . import misspelt_v3 as _misspelt
from . import text_rules as _text_rules
from .once import KEEP_PAPERS, once_per_paper, trim_oldest
from .typed_words import bare_contractions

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
_I_ALSO = re.compile(
    r"\b(?:i|we)\s+(?:also|still|really|personally|honestly|do|just|would\s+also)\s+$",
    re.IGNORECASE,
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


@once_per_paper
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


_ABOUT_A_TOPIC = frozenset(
    {"story", "stories", "book", "books", "novel", "mystery", "movie", "film", "poem", "song",
     "article", "essay", "paper", "report", "chapter", "play", "show", "tale", "joke",
     "question", "questions", "told", "tell", "talk", "talked", "read", "wrote", "learned"}
)  # fmt: skip
_MEASURES = (
    "minute|hour|day|week|fortnight|month|year|decade|century|mile|yard|foot|inch|pound|ton|"
    "dollar|dozen|hundred|thousand|million|third|quarter|half"
)


@once_per_paper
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
        if _ff.text_v3():
            if _prev_word(text, a) in _ABOUT_A_TOPIC:
                return False  # "a mystery about two cousins": its topic
            if re.match(r"\s+(?:an?|half\s+an?)\s+(?:" + _MEASURES + r")\b", text[b:]):
                return True  # "about a month": a rough amount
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
    if (
        w in {"think", "believe", "feel"}
        and _ff.text_v3()
        and _I_ALSO.search(text[max(0, a - 24) : a])
    ):
        return True  # "I also think that many bakers sing"
    if w in HEDGE_VERBS_V2:
        if w == "doubt":
            return _prev_word(text, a) not in {"no", "without", "beyond"}
        return tag is None or tag[1] in {"VERB", "AUX"}
    return False


# ── Confident statements ─────────────────────────────────────────────────────


def assertion_spans(doc) -> list[Span]:
    return [(a, b) for a, b, _ in _longest_first(doc.clean, ASSERTION_WORDS_V2)]


# ── Modal verbs ──────────────────────────────────────────────────────────────


@once_per_paper
def modal_spans(doc) -> list[Span]:
    """Modal verbs among the paper's words (the old count's ``lower_words``),
    counted only when spaCy tags them as modals; without spaCy, the old count
    less the month "May" and names like "Will" inside a sentence."""
    text = doc.clean
    tags = _tags(doc)
    out = []
    v3 = _ff.text_v3()
    # "wouldnt", "cant", "youll": the apostrophe left out, the modal still there
    joined = {c.start for c in bare_contractions(text) if c.modal} if v3 else frozenset()
    token = _text_rules._TOKEN if v3 else _OLD_TOKEN
    for m in token.finditer(text):
        if m.start() in joined:
            out.append(m.span())
            continue
        word = _text_rules.straight(m.group(0)) if v3 else m.group(0)
        if v3 and word.lower().endswith(("'d", "'ll")) and tags is not None:
            # "we'd be", "they'll see": would and will, joined to the pronoun
            # ("we'd seen" is had, which the tagger does not call a modal)
            mark = m.start() + word.index("'")
            rest = re.match(r"\s+(?:(?:not|never|just|already|always)\s+)?(?=\w)", text[m.end() :])
            verb = tags.get(m.end() + rest.end(), ("", ""))[0] if rest else ""
            had = word.lower().endswith("'d") and verb in {"VBN", "VBD"}
            if tags.get(mark, ("", ""))[0] == "MD" and not had:
                out.append(m.span())
            continue
        if v3 and word.lower().endswith("'ve"):
            word = word[:-3]  # "should've" holds "should"
        is_word = _text_rules.is_word(word) if v3 else word.isalpha()
        if not is_word or word.lower() not in MODAL_VERBS:
            continue
        a, b = m.span()
        if v3 and _surely_modal(text, a, b, word.lower()):
            out.append((a, b))
            continue
        if _prev_word(text, a) in _DETERMINERS:
            continue  # "the can", "her will": nouns, whatever the tagger says
        if tags is not None:
            if tags.get(a, ("", ""))[0] != "MD":
                continue
        elif word[0].isupper() and not _at_sentence_start(text, a):
            continue  # "Will Smith", "in May"
        elif _month_like(text, a, b):
            continue
        if v3 and word.lower() in _NOUN_MODALS and _noun_not_modal(text, b, tags):
            continue
        out.append((a, b))
    return out


#: "of" typed for "have", as it sounds: "might of been", "should of told".
_OF_FOR_HAVE = re.compile(
    r"\s+of\s+(?:been|had|done|gone|made|got|known|seen|taken|said|told|not|[a-z]{3,}ed)\b"
)


def _surely_modal(text: str, a: int, b: int, word: str) -> bool:
    """Places a student's spelling hides from the tagger: "there might of been
    life", "their can be reasons", "we can built things"."""
    prev = _prev_word(text, a)
    if word in {"might", "could", "should", "would", "must"} and _OF_FOR_HAVE.match(text, b):
        return prev not in _DETERMINERS
    if word in {"can", "could", "might", "should", "would"}:
        if prev in {"i", "you", "he", "she", "we", "they"}:
            return text[a - 1 : a] == " " and text[a - 2 : a - 1].isalpha()
        return prev in {"their", "there"} and _next_word(text, b) in {"be", "have"}
    return False


#: Modal words that are also nouns: "the will of the people", "a need",
#: "with all his might", "a must".
_NOUN_MODALS = frozenset({"will", "need", "can", "might", "must"})
#: Tags that cannot follow a modal verb: another modal or a finite verb
#: ("their interest and will should be": two finite verbs in a row).
_NOT_AFTER_MODAL = frozenset({"MD", "VBZ", "VBD", "VBP"})
_FINITE_WORDS = frozenset(
    {"is", "are", "was", "were", "has", "had", "does", "did", "of"}
    | {w for w in MODAL_VERBS if "'" not in w}
)


def _noun_not_modal(text: str, b: int, tags) -> bool:
    """FEATURE_SET=3, audit of 2026-12-10: a noun the tagger read as a modal.
    A modal verb is followed (past any adverbs) by its verb, by "not", by its
    subject ("Can the state ...?"), by "and" or a comma ("can and does"), or
    by nothing ("as far as they can."); a noun may be followed by "of" or by
    the clause's own finite verb ("their interest and will should be")."""
    i = b
    for _ in range(4):
        m = _WORD.match(text, len(text) - len(text[i:].lstrip()))
        if not m:
            return False  # punctuation or the end: an elided verb
        w = m.group(0).lower()
        tag = tags.get(m.start(), ("", ""))[0] if tags is not None else ""
        if tags is not None and tag.startswith("RB") and w not in {"not", "n't"}:
            i = m.end()  # "will probably be", "can only be"
            continue
        if tags is None:
            return w in _FINITE_WORDS
        return tag in _NOT_AFTER_MODAL or w == "of"
    return False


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
    once, in ``DISCOURSE_MARKERS`` order (the old function's shape). Under
    FEATURE_SET=3, one pair for every linking use, in text order (audit of
    2026-12-10: the habits say how often linking words are used)."""
    if _ff.text_v3():
        return [(mk, cat) for mk, cat, _ in marker_uses_v3(text)]
    return [(mk, cat) for mk, cat, _ in _first_markers(text)]


def first_marker_spans(text: str, category: str | None) -> list[Span]:
    """Spans the marker habits count: the first use of each marker, or under
    FEATURE_SET=3 every linking use (``marker_uses_v3``)."""
    found = marker_uses_v3(text) if _ff.text_v3() else _first_markers(text)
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
# up". "as well as" is listed only so that "as well" is never quoted out of it:
# it joins words or phrases, so it never counts (round 2 answer key).
#
# Round 2 (answer key on the places FEATURE_SET=3 marked): a linking word
# counts only where it links clauses or sentences, so time adverbs inside one
# clause ("was afterwards claimed", "at first" mid-clause), adverbs before a
# participle or gerund ("and then offering"), "also" focusing one item, "if
# ..., then" (a condition), "so that" meaning "provided that", "some time
# since" (ago), and, for transitions, "but" joining two predicates of one
# clause are left out. See ``_time_adverb_links`` and ``_also_links``.
#
# Round 3 (answer key misses on the held-out places, read as kinds; tuned on
# the dev split only), same principle: "not X but Y" counts only before a
# finite clause of its own; "while" opening a progressive clause before its
# main clause is time; sentence-opening "Then" before "let", an inverted
# modal or I / we / you in the present is "in that case" (causal); "then
# again" adds a point; "and then" inside one to-infinitive phrase is left
# out; "at first" before a noun ("at first view"); "besides" only opening a
# sentence or after a pause; "also" / "as well" closing a clause after a
# noun, "See also" and "as also"; "in addition" and "in the same way" with
# no pause before them, and "in the same way that"; "for this reason, that
# ..." (the reason follows); "indeed" closing a clause, after a noun or after
# "not"; "but" meaning "only / except / were it not for"; "though" between
# two adjectives; and "to sum up", "to illustrate" as verb phrases. See the
# comments at each rule.
#
# Round 4 (answer key on ten fresh writers, items_fs3_fresh; checked against
# the dev split so no yes-place is lost), same principle: "as well" after
# "be" (advisable) or in "such as well <verb>"; "moreover" closing one noun
# phrase of a list; "likewise" closing its clause (manner); "not only ... but
# also" before no clause of its own; "as ..., even so ..." (a comparison);
# "while" with "be" and only a place or "yet / still" (time); "else but"
# (except); "though" before a verbless noun phrase; "first, then <noun
# phrase>" and "first of all" closing its clause (priority inside a clause);
# "Then" after a condition or requirement, or inverted before a pronoun
# ("Then is He"), is "in that case" (causal); "And then I may ..." adds a
# point. See the comments at each rule.
#
# 2026-12-25 (real school essays): misspelled links are read as the word meant
# (``link_spellings``); "so" and "but" link two clauses with no comma before
# them ("it was late so we left"); "then" links the next step with no "and"
# ("I learn it first then I show him"), never after a condition or a comparison;
# "firstly ... lastly" and "that's why" are listed; and "in conclusion" and its
# like are links of no family, not steps in time.
#
# Word classes come from the paper's own spaCy parse (the shared pipeline Tier
# 5 runs). Without spaCy the rules fall back to word position only and are
# conservative: a use they cannot tell apart is not counted.

CLOSING = "closing"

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
    "too": "additive",
    "still": "adversative",
    # Opening a sentence only (Andrew's decision of 2026-12-22).
    "later": "temporal",
    "plus": "additive",
    # 2026-12-25, common in school essays: steps named with -ly, and "that is
    # why" as it is mostly written.
    "firstly": "temporal",
    "secondly": "temporal",
    "thirdly": "temporal",
    "lastly": "temporal",
    "last": "temporal",  # "Last, ..." and "Last but not least" only
    "that's why": "causal",
    "thats why": "causal",
    "this is why": "causal",
    "which is why": "causal",
    # Closing the paper is not a step in time: a linking phrase of its own kind,
    # in none of the four families.
    "in conclusion": CLOSING,
    "in summary": CLOSING,
    "to summarize": CLOSING,
    # Opening a sentence only, as most school essays close.
    "overall": CLOSING,
    "in that case": "causal",
    "to sum up": "temporal",  # pinned by a hand key (tests/..._links2.py)
}
#: Marker list under FEATURE_SET=3: the old list (same order) plus the additions.
DISCOURSE_MARKERS_V3: dict[str, str] = {**DISCOURSE_MARKERS, **LINK_EXTRA_V3}
#: "In this way, the garden becomes ...": a conjunct of result or summary
#: (Halliday & Hasan 1976, 5.6; Quirk et al. 1985, 8.137), opening a sentence.
#: Transitions only: it belongs to none of the four families.
_MANNER_CONJUNCTS = frozenset({"in this way", "in that way", "in this manner", "this way"})
#: "Clearly, they have been through enough": how sure the writer is (Hyland
#: 2005, boosters), not a link to the sentence before. Counted there only.
_BOOSTERS_NOT_LINKS = frozenset({"clearly", "evidently"})
TRANSITION_PHRASES_V3 = frozenset(
    (TRANSITION_PHRASES | set(LINK_EXTRA_V3) | _MANNER_CONJUNCTS) - _BOOSTERS_NOT_LINKS
)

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
     "nobody", "anyone", "everyone", "no", "else"}
)  # fmt: skip
# "else" (round 4): "nothing else but God's mere will", "but" as a preposition
# meaning "except" after a word of exclusion (Quirk et al. 1985, 9.4).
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
#: A clause opened by comparative "as" earlier in the sentence ("as Thou hast
#: said, even so ..."), at its start or after a comma, semicolon or colon.
_AS_CLAUSE_BEFORE = re.compile(
    r"(?:^|[,;:]\s*)(?:(?:and|but|for)\s+)?(?:just\s+|even\s+)?as\s+"
    r"(?:i|we|you|thou|ye|he|she|it|they|the|this|that|his|her|their|our|my|thy)\b"
)


# A small cache of spaCy parses by text, so the engine and the evidence page
# (which pass only the text) read one parse. Same pipeline as
# ``TextDoc.spacy_doc``, so the tags are identical whichever filled it.
# Requests are scored on several threads at once, so every read and write of
# the cache holds ``_PARSES_LOCK`` (eviction iterates the dict, which another
# thread's write would otherwise change underneath it). spaCy itself runs
# outside the lock: two threads parsing the same text both get an identical
# parse, and the later one is kept.
_PARSES: OrderedDict[str, object] = OrderedDict()
_PARSE_KEEP = KEEP_PAPERS  # 4 are always kept, the rest while they fit once.py's budget
_PARSES_LOCK = threading.Lock()


def remember_parse(text: str, parsed) -> None:
    """Hand this module a parse of ``text`` already made (``TextDoc.spacy_doc``)."""
    if parsed is None:
        return
    with _PARSES_LOCK:
        _PARSES.pop(text, None)
        _PARSES[text] = parsed
        trim_oldest(_PARSES, len, at_least=4)


def _cached_parse(text: str):
    with _PARSES_LOCK:
        return _PARSES.get(text)


def _parse(text: str):
    parsed = _cached_parse(text)
    if parsed is not None:
        return parsed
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


def _but_joins_clauses(tok, own_subject: bool = False) -> bool | None:
    """True when "but" joins two clauses (its second conjunct is a verb), False
    when it joins phrases, None when the parse does not say."""
    if tok.dep_ != "cc":
        return False if tok.dep_ in {"prep", "pobj"} else None
    conj = [c for c in tok.head.children if c.dep_ == "conj" and c.i > tok.i]
    if not conj:
        return None
    second = min(conj, key=lambda c: c.i)
    if not _clause_verb(second) or not own_subject:
        return _clause_verb(second)
    # Transitions (round 2 answer key): a second verb with no subject of its
    # own ("distinguished but never separated", "does not abandon X but
    # situates them") joins two predicates of one clause, not two clauses.
    # The contrast-share key counts those, so only transitions ask this.
    return any(c.dep_ in _SUBJECT_DEPS for c in second.children)


def _clause_prefix(text: str, a: int) -> str:
    """``_sentence_prefix`` cut back to the last colon, semicolon or dash."""
    return re.split(r"[:;\u2014\u2013]", _sentence_prefix(text, a))[-1].lstrip(" \"'(\u201c\u2018")


_SUBJECT_DEPS = frozenset({"nsubj", "nsubjpass", "expl", "csubj", "csubjpass"})
_NP_INNER_DEPS = frozenset({"det", "amod", "compound", "poss", "nummod", "quantmod", "nmod"})
_FINITE_TAGS = frozenset({"VBD", "VBZ", "VBP", "MD", "VB"})
_NONFINITE_TAGS = frozenset({"VBG", "VBN"})
#: Time adverbs that link only at a clause boundary (see the round-2 note below).
_TIME_ADVERBS = frozenset(
    {"at first", "afterwards", "afterward", "subsequently", "finally", "initially",
     "previously", "ultimately", "meanwhile", "in the end"}
)  # fmt: skip
#: "since" after these means "ago" ("some time since", "twenty years since").
_SINCE_AGO = frozenset(
    {"ever", "time", "long", "years", "year", "months", "weeks", "days", "hours", "ages"}
)
_AUX_WORDS = frozenset(
    {"is", "was", "are", "were", "be", "been", "am", "has", "have", "had", "will", "would",
     "can", "could", "may", "might", "shall", "should", "must", "do", "does", "did"}
)  # fmt: skip
_NOMINATIVE = frozenset({"i", "we", "you", "he", "she", "it", "they", "there"})
_PREPOSITIONS = frozenset(
    {"about", "in", "of", "for", "to", "from", "by", "with", "on", "at", "into", "upon",
     "through", "under", "over", "against", "within", "without"}
)  # fmt: skip


def _so_that_provided(text: str, b: int) -> bool:
    """ "so that" followed by a bare "be" with no modal ("so that the lands when
    sold be applied"): the old subjunctive sense "provided that", a condition
    rather than a purpose or result."""
    window = re.split(r"[.;:!?]", text[b : b + 160], maxsplit=1)[0]
    for m in re.finditer(r"\bbe\b", window):
        before = re.findall(r"[A-Za-z']+", window[: m.start()])
        if not before or before[-1].lower() not in {
            "may", "might", "can", "could", "will", "would", "shall", "should", "must", "to",
            "not", "never", "always", "also", "then",
        }:  # fmt: skip
            return True
    return False


#: Before a "so" with no comma: a pro-form ("I think so we ..."), "even so",
#: "why so", "not so", or "just so you know".
_SO_AFTER_NOT = frozenset(
    {"its", "it's", "thats", "that's", "im", "i'm", "youre", "you're", "theyre", "they're",
     "he's", "she's", "hes", "shes", "we're", "isn't", "isnt", "wasn't", "don't", "dont",
     "think", "hope", "believe", "suppose", "guess", "say", "says", "said", "told", "not",
     "even", "ever", "why", "how", "if", "more", "less", "quite", "is", "was", "are", "were",
     "be", "am", "been", "being", "as", "than", "that", "a"}
)  # fmt: skip
#: Words that open a clause right after "so".
_SO_CLAUSE_OPENERS = frozenset(
    {"i", "we", "you", "he", "she", "it", "they", "there", "this", "these", "those", "when",
     "if", "once", "because", "since", "after", "before", "while", "now", "im", "its", "thats",
     "theyre", "youre", "ive", "theres", "dont"}
)  # fmt: skip
_SO_SUBJECTS = frozenset({"i", "we", "he", "she", "they", "im", "ive", "thats", "theyre", "youre",
                          "theres", "i'm", "it's", "that's", "they're", "you're", "there's",
                          "he's", "she's", "we're", "i've", "we've"})  # fmt: skip


def _so_joins_clauses(text: str, a: int, b: int, toks, prv: str) -> bool:
    """ "it was late so we left", "I set an alarm so I can get up": "so" between two
    clauses with no comma, a result or a purpose (Quirk et al. 1985, 15.48-49).
    The word before is no pro-form's and a clause with its own subject and verb
    follows, which a degree word ("so late that") never has."""
    if prv in _SO_AFTER_NOT or not (prv or text[max(0, a - 6) : a].rstrip()[-1:].isdigit()):
        return False
    nxt = _word_after(text, b)
    if prv == "just" and nxt == "you" and re.match(r"\s*you\s+know\b", text[b:], re.I):
        return False
    if re.match(
        r"\s*(?:they|people)\s+(?:say|said)\b|\s*(?:it|he|she)\s+(?:seems|says)\b", text[b:], re.I
    ):
        return False  # "the most important thing so they say": a pro-form
    if nxt in _SO_SUBJECTS:
        return True
    if nxt in {"when", "if", "once", "now"}:
        m = re.match(r"[\s,]*[A-Za-z]+(?:\s+that\b)?", text[b:])
        return _finite_clause_follows(text, b + m.end(), toks)
    return _finite_clause_follows(text, b, toks)


_WHY_NOT_A_LINK = frozenset(
    {"perhaps", "maybe", "probably", "possibly", "if", "on", "of", "about", "think", "say",
     "said", "know", "see", "not"}
)  # fmt: skip
#: Before "then" these make it a time of its own ("by then", "until then") or,
#: with a comparison, a misspelled "than" ("better then he was").
_THEN_AFTER_NOT = frozenset(
    {"by", "until", "till", "since", "back", "even", "just", "than", "from", "every", "now",
     "only", "right", "before", "other", "rather", "more", "less", "better", "worse"}
)  # fmt: skip
_THEN_CONDITION = re.compile(
    r"\b(?:if|unless|when|whenever|whether|since|because|suppose|supposing|until|"
    r"every\s*time|as\s+long\s+as|in\s+case)\b"
    r"|\b(?:more|less|better|worse|rather|other|different|[a-z]{2,}er)\s+(?:[\w'’]+\s+){0,3}$",
    re.IGNORECASE,
)


def _then_next_clause(text: str, a: int, b: int, toks, prv: str) -> bool:
    """ "I learn it myself first then I show my brother", "They unload, then they
    play": "then" between two clauses of a sentence with no "and": the next step.
    Not after a condition or a time clause ("when it rains then we stay": "in that
    case"), nor after a comparison, where a student's "then" is "than"."""
    if prv in _THEN_AFTER_NOT or _prev_char(text, a) not in "," and not prv:
        return False
    if _THEN_CONDITION.search(_clause_prefix(text, a)):
        return False
    nxt = _word_after(text, b)
    if nxt in _CLAUSE_SUBORDINATORS:
        return False
    return _next_char(text, b) != "," and _finite_clause_follows(text, b, toks)


def _then_next_deed(text: str, a: int, b: int, toks) -> bool:
    """ "He then decided to go", "she goes to work, then comes home": "then"
    straight before the finite verb it belongs to, after that verb's subject or
    after a comma. Not in the second half of a condition ("if so, he then ...")."""
    verb, before = _tok_after(text, b, toks), _tok_before(text, a, toks)
    if verb is None or before is None or _next_char(text, b) == ",":
        return False
    if verb.tag_ not in {"VBD", "VBZ", "VBP"} or verb.pos_ != "VERB":
        return False
    if _THEN_CONDITION.search(_clause_prefix(text, a)):
        return False
    if _prev_char(text, a) == ",":
        return verb.dep_ in {"conj", "ROOT", "dep"}
    return before.dep_ in _SUBJECT_DEPS and before.head.i == verb.i


def _tok_after(text: str, b: int, toks):
    """The spaCy token of the first word after ``b``, skipping spaces and commas."""
    if toks is None:
        return None
    m = re.compile(r"[\s,]*").match(text, b)
    return toks.get(m.end()) if m else None


def _tok_before(text: str, a: int, toks):
    """The spaCy token of the word right before ``a``, or None."""
    if toks is None:
        return None
    m = re.search(r"([A-Za-z]+(?:['\u2019][A-Za-z]+)?)\s*$", text[max(0, a - 40) : a])
    return toks.get(max(0, a - 40) + m.start(1)) if m else None


def _word_after(text: str, b: int) -> str:
    m = re.match(r"[\s,]*([A-Za-z]+(?:['\u2019][A-Za-z]+)?)", text[b:])
    return m.group(1).lower().replace("\u2019", "'") if m else ""


def _what_follows(text: str, b: int, toks) -> str:
    """What starts right after ``b`` (commas skipped): "clause" (a subject with
    its own verb), "finite" (a finite or bare verb: a coordinated predicate),
    "nonfinite" (a participle or gerund), or "other". Without a parse only a
    subject pronoun is read as a clause, which is the conservative side."""
    t = _tok_after(text, b, toks)
    if t is None:
        return "clause" if _word_after(text, b) in _NOMINATIVE else "other"
    if t.dep_ in _SUBJECT_DEPS:
        return "clause"
    if t.pos_ in {"VERB", "AUX"}:
        if t.tag_ in _NONFINITE_TAGS:
            return "nonfinite"
        if t.tag_ == "VBD" and t.dep_ == "conj" and t.head.tag_ in _NONFINITE_TAGS:
            return "nonfinite"  # "had been brought ..., and then laid aside"
        return "finite" if t.tag_ in _FINITE_TAGS else "other"
    head = t
    for _ in range(4):
        if head.dep_ not in _NP_INNER_DEPS or head.head is head:
            break
        head = head.head
    if head.dep_ in _SUBJECT_DEPS and head.head.i > t.i:
        return "clause"
    return "other"


_CLAUSE_SUBORDINATORS = frozenset({"that", "because", "when", "if", "since", "though", "although"})


def _to_infinitive(verb) -> bool:
    """The verb heads a to-infinitive ("to pick out")."""
    return any(c.tag_ == "TO" and c.dep_ == "aux" for c in verb.children)


def _finite(verb) -> bool:
    return verb.tag_ in _FINITE_TAGS - {"VB"} or any(
        c.dep_ in {"aux", "auxpass"} and c.tag_ in _FINITE_TAGS - {"VB"} for c in verb.children
    )


def _finite_clause_follows(text: str, b: int, toks) -> bool:
    """A finite clause with its own subject starts right after ``b``: "but he
    did", "but the wind shook it"; not "but the rough wind shaking the tree"
    (a participle clause) nor "but led by ..." (a predicate without a
    subject). Without a parse, only a subject pronoun."""
    word = _word_after(text, b)
    if word in {"neither", "nor"}:
        return True  # "but neither does it regard ...": an inverted clause
    if word in _CLAUSE_SUBORDINATORS:
        # "not that ..., but that the living believer has no warrant",
        # "not only from his authority, but because it displays ...": a
        # subordinate clause with its own subject and verb
        m = re.match(r"[\s,]*[A-Za-z]+", text[b:])
        return _finite_clause_follows(text, b + m.end(), toks)
    t = _tok_after(text, b, toks)
    if t is None:
        return word in _NOMINATIVE
    head = t
    for _ in range(4):
        if head.dep_ in _SUBJECT_DEPS or head.dep_ not in _NP_INNER_DEPS or head.head is head:
            break
        head = head.head
    if head.dep_ in _SUBJECT_DEPS and head.head.i > t.i and _finite(head.head):
        return True
    return _pronoun_and_verb(t)


def _pronoun_and_verb(t) -> bool:
    """A subject pronoun and its verb stand at ``t``, read word by word, for a
    long unpunctuated sentence where the parse hangs them on something else:
    "but when you think about it", "so its alright" (it's)."""
    if t.i + 1 >= len(t.doc):
        return False
    after = t.doc[t.i + 1]
    word = t.lower_
    if word == "its":  # "its" typed for "it's": no thing owned follows
        later = t.doc[t.i + 2] if t.i + 2 < len(t.doc) else None
        thing = later is not None and later.pos_ in {"NOUN", "PROPN", "ADJ"}
        return after.lower_ in {"a", "an", "the", "not", "so", "really", "just", "very", "too"} or (
            after.pos_ in {"ADJ", "ADV", "INTJ"} and not thing
        )
    if word in {"i", "we", "he", "she", "they"}:
        return after.pos_ in {"VERB", "AUX", "ADV"}
    return word in {"you", "it", "there"} and after.tag_ in _FINITE_TAGS - {"VB"}


#: After a sentence-opening "Then", a speaker or hearer as subject in the
#: present tense or with a modal draws a conclusion ("Then you do not expect",
#: "Then we must ..."); a narrative sequence reports a past event ("Then he
#: rose.") or a third person ("Then he says to his master").
_DIALOGUE_SUBJECTS = frozenset({"i", "we", "you"})
_PRESENT_AFTER_SUBJECT = frozenset(
    {"do", "don't", "must", "can", "cannot", "can't", "will", "shall", "may", "should",
     "need", "are", "am", "have", "know", "see", "think", "mean", "say"}
)  # fmt: skip


#: Round 4: present-tense operators that, put before a personal pronoun right
#: after "Then", invert subject and operator ("Then is He but coincident",
#: "Then must we confess"): the consequence of a condition, not a narrative step.
_PRESENT_OPERATORS = frozenset(
    {"is", "are", "am", "can", "must", "may", "do", "does", "has", "have"}
)  # not "will / shall": "Then shall He say unto me" can be "at that time"
_PERSONAL = frozenset({"i", "we", "you", "thou", "ye", "he", "she", "it", "they"})
#: A condition ("if", "unless", "suppose") or a requirement ("must", "are to
#: be") in the sentence before; "as if", "than if" and "even if" are left
#: out (comparisons and a concession, not a condition).
_CONDITION_BEFORE = re.compile(
    r"(?<!\bas )(?<!\beven )(?<!\bthan )\b(?:if|unless|suppose|supposing|provided)\b"
    r"|\b(?:must|ought|(?:is|are) to be)\b",
    re.IGNORECASE,
)


def _previous_sentence(text: str, a: int) -> str:
    """The sentence before the one holding ``a`` (``_sentence_prefix``'s rule)."""
    j = a
    while j > 0 and not (text[j - 1] in ".!?" and (j == len(text) or text[j].isspace())):
        j -= 1
    k = j - 1
    while k > 0 and not (text[k - 1] in ".!?" and text[k].isspace()):
        k -= 1
    return text[max(k, 0) : j]


def _present_clause_after(b: int, text: str, toks) -> bool:
    """The clause right after ``b`` has a present-tense or modal verb and no
    past one, and is not a future with "shall / will" ("Then the humble
    garment shall put on beauty": "at that time"). Needs the parse; without
    it, False (the conservative side)."""
    t = _tok_after(text, b, toks)
    if t is None:
        return False
    verb = t.sent.root
    auxes = [c for c in verb.children if c.dep_ in {"aux", "auxpass"}]
    if any(c.lower_ in {"shall", "will", "'ll"} for c in auxes):
        return False
    tags = {verb.tag_} | {c.tag_ for c in auxes}
    return bool(tags & {"VBP", "VBZ", "MD"}) and "VBD" not in tags


def _inferential_then(text: str, b: int, toks, a: int | None = None) -> bool:
    """A sentence-opening "Then" meaning "in that case" (see ``_link_v3``):
    before a command with "let", before an inverted "would / should / could /
    might" ("Then would my task be light"), or before I / we / you with a
    present-tense or modal verb.

    Round 4 (fresh-writer answer key), same sense, Halliday & Hasan 1976, 5.5
    (conditional "then": "in that case", following a condition): before an
    inverted present operator and a personal pronoun ("Then is He but
    coincident with the laws"), and before a present-tense clause when the
    sentence before states a condition or a requirement ("all public facts
    are to be individualized. Then at once History becomes fluid"). A
    narrative "Then he says to his master" follows no condition, so it stays
    a step in a sequence."""
    nxt = _word_after(text, b)
    if nxt in {"let", "let's"}:
        return True
    if nxt in {"would", "should", "could", "might"} and _next_char(text, b) != ",":
        return True  # "Then would my task be light": the consequence of a condition
    second = re.match(r"[\s,]*[A-Za-z]+\s+([A-Za-z]+)", text[b:])
    if (
        nxt in _PRESENT_OPERATORS
        and _next_char(text, b) != ","
        and second is not None
        and second.group(1).lower() in _PERSONAL
    ):
        return True  # "Then is He but coincident": inverted, a consequence
    if (
        a is not None
        and _CONDITION_BEFORE.search(_previous_sentence(text, a))
        and _present_clause_after(b, text, toks)
    ):
        return True
    if nxt not in _DIALOGUE_SUBJECTS:
        return False
    t = _tok_after(text, b, toks)
    if t is None or t.dep_ not in _SUBJECT_DEPS:
        m = re.match(r"[\s,]*[A-Za-z]+\s+([A-Za-z']+)", text[b:])
        return bool(m) and m.group(1).lower() in _PRESENT_AFTER_SUBJECT
    verb = t.head
    tags = {verb.tag_} | {c.tag_ for c in verb.children if c.dep_ in {"aux", "auxpass"}}
    return bool(tags & {"VBP", "VBZ", "MD"}) and "VBD" not in tags


def _time_adverb_links(text: str, a: int, b: int, toks, prv: str, start: bool) -> bool:
    """A time adverb ("at first", "afterwards", "finally", sequence "then") links
    only at a clause boundary: opening a sentence, after a semicolon, colon or
    dash, after "and" / "but" before a new clause or a finite predicate ("and
    then he sat down", "and then declare it"), or after a comma before a new
    clause. Inside one clause ("was afterwards claimed", "in Babylon at
    first", "two weeks afterwards") or before a participle or gerund ("and
    then offering", "and subsequently refined") it is a time adverbial, not a
    link (Halliday & Hasan 1976, 5.6: temporal conjunction relates two
    successive sentences or clauses)."""
    if start:
        return True
    prev = _prev_char(text, a)
    follows = _what_follows(text, b, toks)
    nxt_tok = _tok_after(text, b, toks)
    if (
        follows == "finite"
        and nxt_tok.tag_ == "VB"
        and nxt_tok.dep_ == "conj"
        and _to_infinitive(nxt_tok.head)
    ):
        # Round 3: "to pick out some field and then ask": the second verb of
        # one to-infinitive phrase, a non-finite clause like a gerund (Quirk
        # et al. 1985, 13.9 on coordinated non-finite predicates).
        follows = "nonfinite"
    lo = max(0, a - 10)
    m = re.search(r"\b(?:and|but)\s*,?\s*$", text[lo:a], re.IGNORECASE)
    if m:
        if re.search(r"\bnow\s+and\s+$", text[max(0, a - 12) : a], re.IGNORECASE):
            return False  # "now and then": occasionally
        if _at_sentence_start(text, lo + m.start()):
            return True  # "And then he sat down."
        return follows in {"clause", "finite"}
    if prev in ";:\u2014\u2013":
        return follows in {"clause", "finite"}
    if prev == ",":
        # Round 3: the clause must be finite ("the princess, afterwards Queen
        # Anne, ...": an appositive noun phrase, not a clause).
        return follows == "clause" and _finite_clause_follows(text, b, toks)
    return False


# Verbs reporting what someone else assumes, believes or says (not factive:
# the writer does not vouch for the clause; Quirk et al. 1985, 16.33).
_OPINION_VERBS = frozenset(
    {w + e for w in ("assume", "believe", "suppose", "imagine", "presume", "claim")
     for e in ("", "s", "d")}
    | {"think", "thinks", "thought", "say", "says", "said", "feel", "feels", "felt",
       "expect", "expects", "expected", "guess", "guesses", "guessed"}
)  # fmt: skip


def _in_embedded_clause(tok) -> bool:
    """``tok`` (an adverb) sits in a clause that is the object of a verb of
    saying, thinking or finding out ("assume they also practice", "determine
    if these were also in force"), not in a clause of the writer's own: a
    clause opened by "if" / "whether", or the complement clause of a verb of
    assuming, believing or saying placed before it, whose subject is not the
    writer ("I" / "we")."""
    verb = tok.head
    if any(c.dep_ == "mark" and c.lower_ in {"if", "whether"} for c in verb.children):
        return True
    if verb.dep_ != "ccomp" or verb.head.i >= verb.i:
        return False  # not a complement clause, or the verb comes after it
    gov = verb.head
    if gov.lower_ not in _OPINION_VERBS:
        return False  # "tales show us it is also not merely ...": the writer's own point
    subj = next((c for c in gov.children if c.dep_ in _SUBJECT_DEPS), None)
    return subj is None or subj.lower_ not in {"i", "we"}


def _also_links(text: str, a: int, b: int, toks, prv: str, nxt: str) -> bool:
    """ "also" adds a clause ("He also had the sense", "is also important").
    Left out where it only focuses one item inside a clause: inside brackets,
    before an adverb ("watch for it also indirectly"), after a noun before a
    relative or a subject ("this thing also that ...", "the difference also it
    made"), in a comparison ("even as I also overcame"), or adding one noun
    phrase to a list ("and also the relations ..."). Biber et al. 1999, 10.2:
    "also" as a focus adverb versus a linking adverbial."""
    if _prev_char(text, a) == "(":
        return False
    if re.search(r"\b(?:even|just)\s+as\s+\w+\s+$", text[max(0, a - 30) : a], re.IGNORECASE):
        return False
    nch = _next_char(text, b)
    if (nxt in {"that", "which", "whom"} and nch != ",") or nxt == "of":
        return False  # "this thing also that ...", "the organs also of the state"
    own = toks.get(a) if toks is not None else None
    if own is not None and own.head.pos_ in {"NOUN", "PROPN"} and own.head.i < own.i:
        return False  # "The organs also of the state": focuses one noun phrase
    t = _tok_after(text, b, toks)
    if (
        (t.tag_.startswith("RB") if t is not None else True)
        and nxt.endswith("ly")
        and prv not in _AUX_WORDS
    ):
        return False  # "watch for it also indirectly"; "is also systematically" counts
    if nxt in _NOMINATIVE and prv and prv not in _NOMINATIVE and _prev_char(text, a).isalpha():
        return False
    if re.search(r"\bas\s+(?:do|does|did|is|was|are|were|has|have)\s+$", text[max(0, a - 12) : a]):
        return False  # "as does also Virginia": a comparison
    if prv == "but" and re.search(
        r"\bnot\s+(?:only|merely|just|simply)\b", _sentence_prefix(text, a)
    ):
        # Round 4: "the house not only where God hath his throne, but also
        # where he doth keep his table": the second half of "not only ... but
        # also" adds a clause only when one with its own subject follows;
        # here it adds a second relative clause inside one noun phrase
        # (Quirk et al. 1985, 13.38 on correlative coordination).
        return _finite_clause_follows(text, b, toks)
    joined = prv in {"and", "but", "or"} or _prev_char(text, a) in "\u2014\u2013"
    if joined and t is not None and t.tag_ == "VBG":
        # Round 5: "saving us, sanctifying us but also sending us": "also"
        # adds one more participle phrase to a list inside a clause, not a
        # clause (Halliday & Hasan 1976, 5.3: additive conjunction relates
        # clauses and sentences; the labelling brief: links inside a phrase
        # do not count).
        return False
    if own is not None and _in_embedded_clause(own):
        # Round 5: "assume they also practice those mannerisms", "to
        # determine if these properties were also in force": "also" inside a
        # reported or embedded clause focuses a word of that clause ("too");
        # the writer is not adding a point of their own (Quirk et al. 1985,
        # 8.116 on additive subjuncts; Biber et al. 1999, 10.2 on "also" as
        # a focus adverb).
        return False
    if joined and t is not None:
        if t.pos_ in {"DET", "NOUN", "PROPN", "ADJ", "NUM", "ADP"} and t.dep_ not in _SUBJECT_DEPS:
            # "and also the relations ...", "and likewise in two others"
            return _what_follows(text, b, toks) == "clause"
    return True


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

    if p == "on the other hand":
        # A literal place ("a ring on the other hand") is not a connective.
        # Permit a clause boundary or a parenthetical contrast.
        return bool(start or pause or (nch == "," and prv in {"but", "and", "yet"}))
    if p == "so":
        if nxt in {"on", "forth"} or prv in {"or", "in", "do", "did", "does", "done"}:
            return False
        if nxt == "that":
            if _so_that_provided(text, b):
                return False  # "so that the lands be applied": provided that
            return prv not in _BE_DO
        if re.match(
            r"\s*(?:am|is|are|was|were|do|does|did|has|have|had|can|could|will|would|should|"
            r"must|may|might)\s+(?:i|we|you|he|she|it|they|the|a|an|my|his|her|our|your|"
            r"their|[A-Z][a-z]+)\b",
            text[b:],
            re.IGNORECASE,
        ) and prv in {"and", "but"}:
            return False  # "he cried, and so did I": "so" stands for the verb
        if nxt == "only" or re.match(r"\s*,\s*and\s+so\b", text[b:], re.IGNORECASE):
            return False  # "So, and so only, ...": manner
        if nxt in _SO_NOT_LINKING:
            return False
        if not _linked_pause(text, a) and not _so_joins_clauses(text, a, b, toks, prv):
            return False  # "it was late so we left" joins two clauses with no comma
        if re.match(r"\s*[A-Za-z]+\s+an?\b", text[b:]):
            return False  # "so prostitute an attempt": degree
        if nch in ".!?;:)" or (nch == "," and not start):
            return False  # "it was so; ...": a pro-form
        if re.match(r"(?:(?:and|but|for) )?(?:just |even )?as\b", _clause_prefix(text, a)):
            return False  # "(and) as ..., so ...": a comparison
        if nxt not in _SO_CLAUSE_OPENERS and re.match(
            r"\s*[A-Za-z]+\s*,?\s+(?:that|as)\b", text[b:], re.IGNORECASE
        ):
            return False  # "so wide, that ...": degree; "So when that happened" links
        if nxt_tok is not None and nch != ",":
            # A comparative cannot follow a degree "so" ("so fewer drivers would
            # mean", "so later start times help"): there "so" is the link.
            if nxt_tok.tag_ in {"JJ", "VBN", "VBG"} and nxt_tok.dep_ not in _SUBJECT_DEPS:
                return False  # but "so preaching may have mattered": its own subject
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
            # "if ..., then ...": the second half of a condition, not a cause
            # (round 2 answer key); a transition all the same.
            return purpose == "transition"
        if re.search(r"\bbut\s*,?\s*$", text[max(0, a - 8) : a], re.IGNORECASE):
            if tok is not None and tok.head.tag_ == "VBD" and tok.head.head.tag_ == "VBD":
                return True  # "Everybody cheered, but then it got awkward": what came next
            return purpose == "transition"  # "but then": concessive, not a sequence
        if re.match(r"\s*,?\s*again\b", text[b:], re.IGNORECASE):
            # "Then, again, if ...": "besides / on the other hand", adding a
            # point rather than a step in time (round 3); a transition.
            return purpose == "transition"
        if (start or _prev_char(text, a) in ";:") and _inferential_then(text, b, toks, a):
            # "Then let the country give us ...", "Then you do not expect ...":
            # "in that case", Halliday & Hasan's conditional "then" (1976,
            # 5.5), a causal link rather than a step in a sequence (round 3).
            return "causal"
        m_and = re.search(r"\band\s+$", text[max(0, a - 8) : a], re.IGNORECASE)
        if (
            m_and
            and _at_sentence_start(text, max(0, a - 8) + m_and.start())
            and _word_after(text, b) in _DIALOGUE_SUBJECTS
            and _inferential_then(text, b, toks)
        ):
            # Round 4: "And then I may be reminded that ...": a speaker adding
            # a further point in the present ("besides"), not a later event
            # (Quirk et al. 1985, ch. 8 on conjuncts: "then" as a reinforcing
            # additive). A transition, not a step in time.
            return purpose == "transition"
        if start or prv == "and" or _prev_char(text, a) in ";:\u2014\u2013":
            # a sequence: "Then he rose.", "and then he sat down"
            return _time_adverb_links(text, a, b, toks, prv, start)
        if _prev_char(text, a) == "," and nch == ",":
            return "causal"  # inferential ", then,": "Grace, then, is ..."
        if _then_next_deed(text, a, b, toks):
            return True
        return _then_next_clause(text, a, b, toks, prv)

    if p in _ORDINAL_LINKS:
        m_then = re.match(r"\s*,?\s*(?:and\s+)?then\b", text[b:], re.IGNORECASE)
        if p == "first" and m_then:
            # "make him righteous first and then declare it": the first of two
            # steps, each a clause or predicate of its own. Round 4: "must go
            # first, then conventional society, then business": ranks noun
            # phrases inside one clause, an adverb of order, not a link
            # (Halliday & Hasan 1976, 5.6 on temporal conjunction between
            # clauses).
            return _what_follows(text, b + m_then.end(), toks) in {"clause", "finite"}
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
        if prv in {"and", "but", "or"} and toks is not None and nch != ",":
            if not _at_sentence_start(text, a - len(prv) - 1) and _what_follows(
                text, b, toks
            ) not in {"clause", "finite"}:
                return False  # "in the midst of humanity, and yet at the head of it"
        return not nxt.endswith("ing")  # "yet trembling": still

    if p == "but":
        if (
            (
                prv in _BUT_EXCEPT_BEFORE
                # "it looks nice and all but when you open it"
                and not (prv == "all" and _finite_clause_follows(text, b, toks))
            )
            or re.search(r"\bno\s+\w+\s+$", text[max(0, a - 30) : a])
        ):
            return False  # "nothing but", "cannot but", "no hand but His"
        if re.search(r"\b(?:not|n't)\s+(?:know|doubt)\s+$", text[max(0, a - 20) : a], re.I):
            return False  # "I do not know but ...": that
        if nxt in _PREPOSITIONS and re.search(
            r"\bnot\s+(?:\w+\s+){0,3}" + nxt + r"\b", _sentence_prefix(text, a)
        ):
            return False  # "not (a claim) about X but about Y": two parallel phrases
        if not start and (nxt in _BUT_ONLY_AFTER or nch.isdigit()):
            return False  # "but 2500 men", "but seldom": only
        # Round 3: "but" as an adverb or preposition, not a conjunction (Quirk
        # et al. 1985, 9.4 and 13.5): "let but his temper be stirred", "we
        # think it but just" (only); "could do very little but bear burdens"
        # (except); "but for the hope of being free" (were it not for).
        if prv == "let" or (
            prv in {"it", "him", "her", "them", "us", "me"}
            and nxt_tok is not None
            and nxt_tok.tag_ in {"JJ", "JJR", "JJS"}
            and _prev_char(text, a).isalpha()
        ):
            return False
        if prv in {"little", "nothing"} and (
            (nxt_tok is not None and nxt_tok.tag_ == "VB") or (nxt_tok is None and nxt != "")
        ):
            return False
        if nxt == "for" and re.match(
            r"\s*for\s+(?:the|this|that|his|her|my|your|our|their|its|a|an)\b",
            text[b:],
            re.IGNORECASE,
        ):
            return False
        if nxt == "that" and re.search(
            r"\b(?:seldom|hardly|scarcely|rarely)\b", _sentence_prefix(text, a)
        ):
            return False  # "It seldom happens ... but that ...": that ... not
        if purpose == "marker" and (
            nxt == "also"
            or re.search(r"\bnot\s+(only|merely|just|simply)\b", _sentence_prefix(text, a))
        ):
            return False  # "not only ... but also": adds
        if start:
            return True
        if _prev_char(text, a) in ";:":
            return True  # "...; but open a new door": a new clause, imperative too
        if re.search(r"\b(?:not|never)\b|n't\b", _clause_prefix(text, a)):
            # Round 3: "not X but Y" corrects X within one clause ("not the
            # April shower ..., but the rough wind shaking the tree", "not
            # governed by rules, but led by a Person"): structural
            # coordination, not cohesion (Halliday & Hasan 1976, 5.2; the
            # labelling brief's decision). It links only when a finite
            # clause with its own subject follows ("did not go, but he did").
            return _finite_clause_follows(text, b, toks)
        if tok is not None:
            joined = _but_joins_clauses(tok, own_subject=purpose == "transition")
            if joined is not True and _finite_clause_follows(text, b, toks):
                # "it looks nice but when you open it ...": a clause with
                # its own subject follows, whatever the parse hung "but" on.
                return True
            if joined is not None:
                return joined
        prev = _prev_char(text, a)
        return prev in ";:\u2014\u2013" or (prev == "," and nxt in _SUBJECT_WORDS)

    if p == "while":
        if prv in _WHILE_NOUN:
            return False
        if not (start or prv in {"and", "but", "that"} or _prev_char(text, a) in ",;:\u2014\u2013"):
            return False  # "held while it was fastened": time (no pause before it)
        if tok is not None:
            if tok.dep_ != "mark":
                return False
            head = tok.head
            if (
                head.tag_ == "VBG"
                and head.head.i > head.i
                and any(
                    c.dep_ == "aux" and c.lower_ in {"was", "were", "is", "are", "am", "be"}
                    for c in head.children
                )
            ):
                # Round 3: "And while she was sitting there, what happened?":
                # a progressive clause placed before its main clause gives the
                # time during which something happens, not a contrast (Quirk
                # et al. 1985, 15.25 on temporal "while"). Placed after it
                # (", while she was cramming her own") it can contrast.
                return False
            kids = {c.dep_ for c in head.children}
            if head.lemma_ == "be" and (
                any(c.dep_ == "advmod" and c.lower_ in {"yet", "still"} for c in head.children)
                or ("prep" in kids and not kids & {"acomp", "attr", "xcomp", "ccomp", "oprd"})
            ):
                # Round 4: "long ago, while we were yet at Carthage, Nebridius
                # used to propound": "be" with only a place or "yet / still"
                # says where or when someone was, the period during which the
                # main clause holds; Quirk et al. 1985, 15.25 on temporal
                # "while" (durative). "while His power is but little
                # manifest" (a quality) can still contrast.
                return False
            if kids & {"nsubj", "nsubjpass", "expl"}:
                return True
            return False  # "while riding along", "while on a visit": during
        if start and re.match(
            r"\s+\w+\s+(?:was|were|is|are|am)\s+\w+ing\b", text[b:], re.IGNORECASE
        ):
            return False  # "While she was sitting there, ...": time (see above)
        return (start or _prev_char(text, a) == ",") and nxt in _CLAUSE_START

    if p == "though":
        if (
            not start
            and _prev_char(text, a).isalpha()
            and prv not in {"and", "but", "that", "even", "or", "yet"}
            and nxt_tok is not None
            and nxt_tok.tag_ in {"JJ", "JJR", "JJS"}
            and nxt_tok.dep_ in {"amod", "conj"}
        ):
            return False  # "the desired though unexpected effect": inside a noun phrase
        if not start and _prev_char(text, a) == "," and toks is not None:
            # Round 4: "a tradition, though a recent one, endeavoring ...": a
            # noun phrase with no verb of its own, set beside the noun before
            # it, qualifies that noun inside one clause; it joins no clauses
            # (Halliday & Hasan 1976, 5.1: conjunction relates clauses).
            after = _tok_after(text, b, toks)
            if (
                after is not None
                and after.pos_ == "DET"
                and after.dep_ in _NP_INNER_DEPS
                and after.head.dep_ not in _SUBJECT_DEPS  # "though the means ... vary"
                and (tok is None or tok.dep_ != "mark")
            ):
                for t in after.doc[after.i :]:
                    if t.pos_ in {"VERB", "AUX"}:
                        break  # "though that is not his real name": a clause
                    if t.is_punct:
                        return False
        return prv != "as"

    if p == "even so" and _AS_CLAUSE_BEFORE.search(_sentence_prefix(text, a)):
        # Round 4: "as Thou hast said and promised, even so let it be unto
        # me": the second half of a comparison "as X, even so Y" ("in the
        # same way"), not a concession; Halliday & Hasan 1976, 5.3 give
        # comparison its own place apart from contrast. Same shape as the
        # "as ..., so ..." rule for "so".
        return False

    if p == "however":
        if (
            not start
            and not pause
            and re.match(
                r"\s+(?:you|we|they|he|she|i)\s+(?:like|want|wish|prefer|choose|please)\w*\b",
                text[b : b + 55],
                re.I,
            )
        ):
            return False  # manner free relative, e.g. "arrange it however you like"
        if nch in {",", ".", ";", ":", "!", "?", ""}:
            return True
        if nxt in _DEGREE_AFTER:
            return False
        if nxt_tok is not None:
            return not (
                nxt_tok.tag_.startswith("JJ")
                or nxt_tok.tag_.startswith("RB")
                or nxt_tok.tag_ in {"VBN", "VBG"}  # "however shattered", "however damning"
            )
        return not nxt.endswith("ly")

    if p == "instead":
        return nxt != "of"

    if p == "thus":
        if (
            prv in _AUX_WORDS | {"being"}
            and nxt_tok is not None
            and (nxt_tok.tag_ == "VBN" or (nxt_tok.tag_.startswith("RB") and nxt.endswith("ly")))
        ):
            return False  # "they had thus gratuitously received": manner
        if pause or prv == "and":
            return True
        if nxt_tok is not None:
            # "honouring God's will thus in everything": manner, not inference
            return nxt_tok.pos_ not in {"ADP", "PUNCT"}
        return nch not in ".!?;:,"

    if p == "because" and nxt == "of":
        return False  # "because of all your sin": a preposition before a noun phrase

    if p == "hence" and prv in _SINCE_AGO:
        return False  # "an hundred years hence": from now

    if (
        p == "because"
        and nxt_tok is not None
        and not start
        and _what_follows(text, b, toks) != "clause"  # "because dirty fur lets water in" links
    ):
        if nxt_tok.pos_ in {"ADJ", "ADV"} and nxt_tok.head.pos_ == "ADJ":
            return False  # "iniquitous because very illogical": joins two adjectives
        if nxt_tok.pos_ == "ADJ" and nxt_tok.dep_ == "amod":
            return False

    if p == "in particular" and not (pause or nch == ","):
        return False  # "The Carmelite tradition in particular has ...": focus, not a link

    if p == "despite":
        m = re.match(r"\s*(?:all\s+)?(this|that|these|those|it)\s*,", text[b:], re.IGNORECASE)
        return bool(m)

    if p == "since":
        if prv in _SINCE_AGO or nxt in {"then", "when"}:
            return False  # "ever since", "some time since" (ago), "long since"
        if tok is not None:
            if tok.dep_ != "mark":
                return False  # "since the patristic period": time
            main = tok.head.head
            if any(c.tag_ == "MD" for c in main.children):
                return True  # "it could have come from the jar, since I rinsed them"
            # "has come ... since they found": a perfect main clause marks time
            return not any(
                c.dep_ == "aux" and c.lower_ in {"has", "have", "had"} for c in main.children
            )
        return nxt in _SUBJECT_WORDS

    if p == "besides":
        # Round 3: "whatever they may know besides, know nothing": after a
        # verb it means "other things", not "in addition". A linking
        # "besides" opens its sentence or follows a pause ("and, besides,").
        return start or (nch == "," and _linked_pause(text, a))

    if p in {"also", "likewise", "as well"} and nch in {".", "!", "?", ";"} and not start:
        # Round 3: "to have postponement also.", "doctor of divinity as
        # well.": closing its clause right after a noun, the word focuses that
        # noun phrase rather than adding a clause (Quirk et al. 1985, 8.116 on
        # additive subjuncts); "and he was tired as well." still adds. Without
        # a parse, left out (the conservative side).
        before = _tok_before(text, a, toks)
        if before is None or before.pos_ in {"NOUN", "PROPN"}:
            return False
        if p == "likewise" and not _after_pause(text, a):
            # Round 4: "seeing He hath made me likewise.", "go and do
            # likewise.": closing its clause with no pause, "likewise" says
            # how ("in the same way"), a manner adjunct inside the clause
            # rather than an additive conjunct (Quirk et al. 1985, ch. 8 on
            # adjuncts vs conjuncts).
            return False

    if (
        p in {"moreover", "furthermore"}
        and not start
        and nch == ","
        and _prev_char(text, a).isalpha()
        and toks is not None
    ):
        # Round 4: "as the firmament of heaven, all angels moreover, and all
        # the spiritual inhabitants": right after a noun that is not a
        # subject, with no pause before it, the word adds one more item to a
        # list of noun phrases, not a clause or sentence (Halliday & Hasan
        # 1976, 5.3: additive conjunction relates clauses). "The higher the
        # structure, moreover, ..." has the pause and still counts.
        before = _tok_before(text, a, toks)
        if (
            before is not None
            and before.pos_ in {"NOUN", "PROPN"}
            and before.dep_ not in _SUBJECT_DEPS
        ):
            return False

    if p == "as well as":
        # Joins words or phrases ("physician as well as judge", "in the
        # country ... as well as in this"): coordination inside a clause, not
        # a link between clauses (Biber et al. 1999, 2.4.7; round 2 answer key).
        return False

    if p == "as well":
        if prv in _AS_WELL_COMPARATIVE or start:
            return False  # "might as well", "As well try ...": no addition
        if prv in {"be", "is", "are", "was", "were", "been", "such"}:
            # Round 4: "it will be as well if Jones does not ...": "as well"
            # as the complement of "be" means "advisable" (an idiom, not an
            # addition); "such as well beseemeth thy authority": "such as" is
            # a relative and "well" a manner adverb of the verb after it
            # (Quirk et al. 1985, ch. 8 on additive subjuncts vs other uses).
            return False
        if nxt == "as":
            return False  # matched whole as "as well as"
        if re.match(r"[^.;:!?]*\bas\b", text[b:]):
            return False  # "as well in nations as in individuals": correlative
        return True

    if p == "also" and prv in {"see", "as"}:
        return False  # "See also ...": a cross-reference; "as also the hands": a phrase

    if p == "in addition" and not (start or _linked_pause(text, a)):
        return False  # "check the laws in addition to the terms": a phrase, no pause

    if p in {"also", "likewise"}:
        return _also_links(text, a, b, toks, prv, nxt)

    if p == "similarly" and not (start or _linked_pause(text, a)):
        # Round 5: "are similarly chosen", "to similarly ask", "who are
        # similarly able": inside its clause, with no pause before it,
        # "similarly" says how ("in a similar way"), a manner adjunct, not
        # the additive conjunct that opens a clause ("Similarly, ...";
        # Halliday & Hasan 1976, 5.3 on comparison; Quirk et al. 1985, ch. 8
        # on adjuncts vs conjuncts).
        return False

    if p in {"in the same way", "similarly"} and nxt in {"that", "as", "to"} and nch != ",":
        # Round 3: "received it in the same way that we receive ours": a
        # comparison inside one clause, not a link between two.
        return False

    if p == "in the same way" and not (start or _linked_pause(text, a)):
        return False  # "treated in the same way.": manner, inside one clause

    if p in {"for this reason", "for that reason"} and re.match(
        r"\s*,?\s*(?:that|namely|viz|because)\b|\s*:", text[b:], re.IGNORECASE
    ):
        # Round 3: "for this reason, that he is joined to the Lord": the reason
        # is given in the same sentence (cataphoric), so the phrase does not
        # link back to what came before (Halliday & Hasan 1976, 5.1).
        return False

    if p == "first of all" and not (start or pause) and nch in {",", ".", ";", ":", "!", "?"}:
        # Round 4: "refer everything to Me first of all, for ...", "Keep
        # always thine eye upon thyself first of all, and ...": closing its
        # clause after the object it ranks, it says what comes first in
        # priority inside that clause, not the first step of a text sequence
        # (Halliday & Hasan 1976, 5.6). "he learns first of all to see God"
        # still opens what it orders.
        return False

    if p in _TIME_ADVERBS:
        if p == "at first" and (
            nxt in {"sight", "glance", "hand", "blush", "view"}
            or (nxt_tok is not None and nxt_tok.pos_ == "NOUN" and nch.isalpha())
        ):
            return False  # "at first view": a phrase of manner, "first" an adjective
        if p in {"in the end"} and nxt == "of":
            return False
        return _time_adverb_links(text, a, b, toks, prv, start)

    if (
        p in {"consequently", "therefore", "thus", "hence", "accordingly"}
        and prv == "and"
        and _what_follows(text, b, toks) == "nonfinite"
    ):
        return False  # "and consequently having little influence": a participle phrase

    if p == "of course" and prv == "matter":
        return False  # "a matter of course": a noun phrase

    if p in {"to sum up", "to summarize", "to illustrate"}:
        # Round 3: "it is easy to sum up the value", "proof to illustrate a
        # position": a verb phrase; the link opens its sentence or clause and
        # is set off ("To sum up, ...").
        return (start or pause) and nch in {",", ":"}

    if p == "to begin":
        return nxt == "with" or (start and nch == ",")

    if p == "accordingly":
        return pause or nch not in ".!?;"

    if p == "that is":
        if text[b:].lstrip().lower().startswith("to say"):
            return True
        if nch not in {",", ":", "\u2014", "\u2013", "-"}:
            return False
        if nch == "," and _prev_char(text, a) in {",", ";"}:
            # Decision of 2026-12-10: "that is" meaning "in other words", set
            # off by commas, links even before a phrase ("accountable to the
            # community, that is, to the strongest party").
            return True
        # "that is, without the fear of God": a gloss on a phrase, not a link
        return _what_follows(text, b + len(text[b:]) - len(text[b:].lstrip()) + 1, toks) == "clause"

    if p in _STANCE_ADVERBS:
        lead = start or (prv in {"more", "most"} and _at_sentence_start(text, a - len(prv) - 1))
        if nch == ",":
            return lead or pause
        return start and nxt in _CLAUSE_START

    if p == "indeed":
        # Round 3: "indeed" adds an emphatic point when it opens a sentence or
        # clause, is set off ("Many, indeed, were deceived"), or follows the
        # verb's auxiliary ("It has indeed happened"). Closing its clause
        # ("great, indeed.") or after a noun ("A pretty business indeed") it
        # intensifies one word, and after "not" ("not indeed concerning ...")
        # it focuses a negated phrase: not links (Halliday & Hasan 1976, 5.3;
        # Quirk et al. 1985, 8.136 on "indeed" as an emphasizer).
        if prv in {"not", "nor", "never"} or nch in {".", "!", "?", ";"}:
            return False
        return start or pause or prv in _AUX_WORDS | {"and", "but", "or", "it"}

    if p in {"firstly", "secondly", "thirdly", "lastly"}:
        return start or _linked_pause(text, a)

    if p == "last":
        # "Last, the picture ...", "Last but not least, ..."; not "Last year"
        return start and (
            nch == "," or re.match(r"\s*,?\s*but\s+not\s+least\b", text[b:], re.I) is not None
        )

    if p in {"that's why", "thats why", "this is why", "which is why"}:
        # "That's why we left.": not "He said that's why.", nor a guess at the
        # reason ("Perhaps this is why he listens")
        return (nch.isalpha() or nch == ",") and prv not in _WHY_NOT_A_LINK

    if p == "later":
        # "Later, we ate.", "Later that day we slept.": what came next. "Later
        # botanists agreed" describes a noun.
        if tok is not None:
            noun = nxt_tok is not None and nxt_tok.tag_ in {"NN", "NNS"}
            return start and tok.dep_ != "amod" and tok.tag_ != "JJ" and not noun
        return start and (nch == "," or nxt in _SUBJECT_WORDS)

    if p in {"overall", "in that case"}:
        # "Overall, phones help.", "In that case we need no help."; not "The
        # overall score", "Overall scores rose", "in that case of water".
        return start and (nch == "," or nxt in _CLAUSE_START)

    if p == "plus":
        return start and (nch == "," or nxt in _SUBJECT_WORDS)  # not "Plus signs ..."

    if p == "too":
        # "The fish lost their homes too.": the additive "too" closes its
        # clause or is set off (Halliday & Hasan 1976, 5.4); "too late" and
        # "too much, too soon" are degree.
        # "there is the garden too because it helps": the clause ends before
        # its reason just as it does before a full stop.
        closes = nch in {".", "!", "?", ";", ","} or nxt in {"because", "but", "and", "so"}
        return not start and closes and prv not in {"not", "far", "all"}

    if p == "still":
        return start and nch == ","  # "Still, I go": Quirk et al. 1985, 8.137

    if p in _MANNER_CONJUNCTS:
        return (start or _prev_char(text, a) in ";:") and (nch == "," or nxt in _CLAUSE_START)

    if p == "after that":
        return (start or pause) and (nch == "," or nxt in _SUBJECT_WORDS)

    if p == "as a consequence":
        return nxt != "of"

    if p == "what is more":
        return (start or pause) and nch == ","

    return True


#: The verbs whose object can stand before "to" typed for "too" ("he likes it
#: to", "we have horses to"). Only these: with any other verb the "to" may stand
#: for a verb left out ("my mom begged me to") or belong to the verb itself.
_TOO_AFTER = frozenset(
    """
    am are be been being is was were build builds building built buy buys buying bought clean
    cleaned eat eats eating ate enjoy enjoys enjoyed enjoying grow grows grew has have having had
    like likes liked love loves loved play plays playing played save saves saving saved see sees
    seeing saw watch watches watching watched wear wears wore win wins won
    """.split()
)
#: After these a person can be asked to do something: "she likes us to".
_WISHES = frozenset("like likes liked love loves loved have has had having".split())
_WOULD = re.compile(
    r"\b(?:i|you|he|she|it|we|they|who|that|there)['\u2019]?d\b|\b(?:id|youd|theyd|wud|woud)\b"
    r"|\b(?:would|should|could|might)(?:n['\u2019]?t|['\u2019]?ve)?\b|['\u2019]d\b",
    re.I,
)
#: Nouns with a "to" of their own ("somebody to pay attention to", "a chance to"),
#: next to all that end like "obligation", "ability", "permission", "commitment".
_NOUN_WITH_TO = frozenset(
    """
    access addition agreement answer approach attempt authority call cause chance chances choice
    claim close courage crime cue damage deal decision desire distance dream drive duty effort
    entrance excuse freedom goal guide guts habit harm heart honor honour idea incentive instinct
    intent invite job joy key kindness license limit link mandate mind minds mistake money motive
    need needs neighbor neighbour nerve offer option oath order orders path plan pleasure power
    pressure privilege promise reaction reason relief reply request resolve response right risk
    road role room route rule shame sin skill skills solution space strength task tendency threat
    ticket time trip turn urge value visit vow way willpower wish work
    """.split()
)
_ABSTRACT = re.compile(r"(?:[st]ion|ment|ity|ness|ance|ence|ency|ancy|ship)s?$")
_OPENS_A_GAP = re.compile(
    r"\b(?:who|whom|whose|which|what|whatever|where|wherever|when|whenever|how|than|as|that"
    r"|places?|someone|somebody|anyone|anybody|everyone|everybody|nobody|one|thing|things|person"
    r"|people|not)\b",
    re.I,
)
_TYPED_TO = re.compile(
    r"\bto(?=[ \t]*(?:[.!?]|\n|$|but\s+(?:[a-z]+ly\s+)?(?:i|he|she|it|we|they|you)\b))", re.I
)
_ECHOES = frozenset({"am", "do", "did", "can", "does", "will"})


def _is_plain_object(last) -> bool:
    """The word before "to" ends the object of a verb that leaves no "to" open
    ("likes it", "had other animals", "built a boat on the lake")."""
    pronoun = last.lower_ in {"it", "them", "him", "her", "us", "me"}
    if not pronoun and not (last.tag_ in {"NN", "NNS"} and last.pos_ == "NOUN"):
        return False
    verb = last
    while verb.pos_ not in {"VERB", "AUX"}:
        if verb.lower_ in {"for", "of"} and pronoun:
            return False  # "high hopes for them to", "nice of him to"
        up = verb.head
        if up.i == last.i + 1:  # "to see the old boats to.": read as "the boats to"
            up = up.head
        if up.i >= verb.i:
            return False
        verb = up
    if verb.lower_ not in _TOO_AFTER or verb.dep_ == "relcl":
        return False
    if pronoun and last.lower_ != "it" and last.head.i == verb.i and verb.lower_ in _WISHES:
        return False
    subject = next((c for c in verb.children if c.dep_ in {"nsubj", "nsubjpass"}), None)
    if subject is None:
        return True
    if verb.pos_ == "AUX" and subject.lower_ in {"it", "that", "this"}:
        return False  # "it was his turn to"
    left = subject.left_edge.i
    # "every city we saw the car to": the noun before is where it went
    return left == 0 or last.doc[left - 1].tag_ not in {"NN", "NNS"}


def _to_for_too(text: str, toks) -> list[Span]:
    """ "He likes it to.", "She sings and he does to.", "Mars is a planet
    to.": "to" at the very end of a clause where nothing before it can own a
    "to", so "too" was meant. Everything doubtful is left out."""
    found: list[Span] = []
    if toks is None:
        return found
    for m in _TYPED_TO.finditer(text):
        a, b = m.span()
        near = text[max(0, a - 200) : a]
        clause = re.split(r"[.!?;,:\n]|\b(?:and|but|so|because)\b", near)[-1]
        words = re.findall(r"[a-z'\u2019]+", clause.lower())
        if len(words) < 2 or not text[a - 1].isspace():
            continue
        last = _tok_before(text, a, toks)
        if last is None or last.lower_ != words[-1]:
            continue
        if last.lower_ in _ECHOES:  # "I am to!", "you can to."
            if words[-2] in _NOMINATIVE and len(words) <= 4 and not _OPENS_A_GAP.search(clause):
                found.append((a, b))
            continue
        if _OPENS_A_GAP.search(clause) or _WOULD.search(clause):
            continue
        if any(not _misspelt.is_known(w) for w in words if w.isalpha()):
            continue  # "you wnat them to": a verb nobody can read
        if any(w in _NOUN_WITH_TO or w.removesuffix("s") in _NOUN_WITH_TO for w in words):
            continue
        if any(_ABSTRACT.search(w) for w in words) or not _is_plain_object(last):
            continue
        found.append((a, b))
    return found


def _occurrences_v3(
    text: str, phrases: Iterable[str], purpose: str
) -> list[tuple[int, int, str, str | None]]:
    """Whole-word matches, longest phrase first. A match that overlaps one
    already seen is skipped, whether or not that one linked, so a word inside
    a longer phrase ("well" in "as well as") is never counted on its own.

    The answer is kept on the parse it was read from, so asking again about
    the same parse (the habits, their counts, their quotes) costs nothing."""
    parsed = _parse(text)
    kept = getattr(parsed, "user_data", None)
    key = ("lexicon_v2.occurrences", text, purpose, tuple(phrases))
    if kept is not None and key in kept:
        return list(kept[key])
    found = _find_occurrences_v3(text, parsed, phrases, purpose)
    if kept is not None:
        kept[key] = found
    return list(found)


def _find_occurrences_v3(
    text: str, parsed, phrases: Iterable[str], purpose: str
) -> list[tuple[int, int, str, str | None]]:
    spelled = _spell.respell(text)
    toks = spelled.tokens(_tokens_at(parsed))
    text = spelled.text  # "becuase" reads as "because"; places go back to the paper's own
    seen = bytearray(len(text))
    taken: list[tuple[int, int, str]] = []
    for phrase in sorted(phrases, key=lambda p: (-len(p), p)):
        places = [m.span() for m in _pattern(phrase).finditer(text)]
        if phrase == "too":
            places = sorted(places + _to_for_too(text, toks))
        for a, b in places:
            if any(seen[a:b]):
                continue
            seen[a:b] = b"\x01" * (b - a)
            linked = _link_v3(text, a, b, phrase, toks, purpose)
            if linked:
                taken.append(
                    (*spelled.back(a, b), phrase, linked if isinstance(linked, str) else None)
                )
    return sorted(taken)


def transition_spans_v3(doc) -> list[Span]:
    """Every transition used as a link (FEATURE_SET=3); spans in ``doc.clean``."""
    remember_parse(doc.clean, doc.spacy_doc)
    found = _occurrences_v3(doc.clean, TRANSITION_PHRASES_V3, "transition")
    return [(a, b) for a, b, _, _ in found]


def marker_uses_v3(text: str) -> list[tuple[str, str, Span]]:
    """Every linking use of a marker (FEATURE_SET=3), in text order, as
    (marker, class, span). The class is the list's, or the one the use is
    read in ("then" as an inference: causal). Since the audit of 2026-12-10
    each use counts, not only the first use of each different marker: the
    linking habits say how often the writer links, and the four family
    shares are uses in a family over all linking uses."""
    return [
        (phrase, cat or DISCOURSE_MARKERS_V3[phrase], (a, b))
        for a, b, phrase, cat in _occurrences_v3(text, DISCOURSE_MARKERS_V3, "marker")
    ]


def marker_spans_v3(text: str, category: str | None = None) -> list[Span]:
    """Spans the marker habits count under FEATURE_SET=3 (every linking use);
    ``first_marker_spans`` returns the same under FEATURE_SET=3."""
    return sorted(span for _, cat, span in marker_uses_v3(text) if category in (None, cat))
