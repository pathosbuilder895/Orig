"""
features/tier4.py — Tier 4: Character & Punctuation Fingerprint

Seven features capturing sub-word and punctuation habits that are
deeply unconscious, highly author-specific, and survive vocabulary
substitution — the primary attack vector for both human editors
and AI paraphrasers.

All pure Python + collections.Counter. No NLP dependencies.
"""

import math
import re
from collections import Counter

from . import feature_flags as _ff
from .quotes import typed_quote_spans
from .text_rules import GAP
from .text_sources_v3 import text_reference
from .tier1 import TextDoc

# ── Helpers ──────────────────────────────────────────────────────────────────


def _char_trigrams(text: str) -> Counter:
    """Build a Counter of all character 3-grams in lower-cased text."""
    lower = text.lower()
    trigrams: Counter = Counter()
    for i in range(len(lower) - 2):
        gram = lower[i : i + 3]
        if GAP not in gram:
            trigrams[gram] += 1
    return trigrams


def _shannon_entropy(counter: Counter) -> float:
    """Shannon entropy in bits from a Counter."""
    total = sum(counter.values())
    if total == 0:
        return 0.0
    entropy = 0.0
    for count in counter.values():
        # Counter.values() only ever yields counted occurrences (>= 1), so
        # the False arm is unreachable — count can never be <= 0 here.
        if count > 0:  # pragma: no branch
            p = count / total
            entropy -= p * math.log2(p)
    return entropy


def _count_pattern(text: str, pattern: str) -> int:
    """Count regex pattern matches in text."""
    return len(re.findall(pattern, text))


# ── Tier 4 feature extractors ───────────────────────────────────────────────


def char_trigram_entropy(doc: TextDoc) -> float:
    """
    Shannon entropy of the character 3-gram frequency distribution.

    Captures spelling patterns, morphological habits, and whitespace
    preferences at a sub-word level. High entropy = diverse character
    sequences. Extremely stable across topics.
    """
    if _ff.text_v3():
        return _char_trigram_entropy_v3(doc)
    trigrams = _char_trigrams(doc.clean)
    if not trigrams:
        return 0.0
    return _shannon_entropy(trigrams)


#: Size, in characters, of one equal piece for the fs3 character-trigram
#: entropy (about 250 words). The plug-in entropy of a trigram table rises
#: with the amount of text (rho 0.79 with word count on the dev papers: a
#: 300-word paper read about 0.35 bits "less varied" than a 600-word one by
#: the same writer), so under fs3 it is measured on equal pieces and
#: averaged, the fixed-sample-size device MATTR uses for type-token ratio
#: (Covington & McFall 2010).
CHAR_WINDOW = 1500


def _char_trigram_entropy_v3(doc: TextDoc) -> float:
    """Mean trigram entropy (bits) over consecutive CHAR_WINDOW-character
    pieces of the lower-cased text; a last piece shorter than the window is
    dropped unless it is the only one (a short paper is measured whole)."""
    text = doc.clean
    if len(text) < 3:
        return 0.0
    pieces = [text[i : i + CHAR_WINDOW] for i in range(0, len(text), CHAR_WINDOW)]
    if len(pieces) > 1 and len(pieces[-1]) < CHAR_WINDOW:
        pieces.pop()
    pieces = [p for p in pieces if len(p) >= 3]
    return sum(_shannon_entropy(_char_trigrams(p)) for p in pieces) / len(pieces)


def punctuation_diversity(doc: TextDoc) -> float:
    """
    Shannon entropy of punctuation mark distribution.

    Captures habitual punctuation choices. Some writers never use
    semicolons; others use them constantly.
    """
    if _ff.text_v3():
        return _punctuation_diversity_v3(doc)
    punct_chars = re.findall(r'[.,;:!?\u2014\u2013\u201C\u201D\u2018\u2019()/\-\[\]"\'{}]', doc.raw)
    if not punct_chars:
        return 0.0
    counter = Counter(punct_chars)
    return _shannon_entropy(counter)


def comma_rate(doc: TextDoc) -> float:
    """Commas per 100 words. One of the most author-specific habits in English."""
    if not doc.word_count:
        return 0.0
    commas = len(prose_mark_spans(doc.raw, ",")) if _ff.text_v3() else doc.raw.count(",")
    return commas / doc.word_count * 100


def semicolon_colon_rate(doc: TextDoc) -> float:
    """Semicolons + colons per 100 words. Rare enough to be highly discriminating."""
    if not doc.word_count:
        return 0.0
    count = (
        len(prose_mark_spans(doc.raw, ";:"))
        if _ff.text_v3()
        else doc.raw.count(";") + doc.raw.count(":")
    )
    return count / doc.word_count * 100


def parenthetical_rate(doc: TextDoc) -> float:
    """Parentheses pairs per 100 words. Strong stylistic marker."""
    if not doc.word_count:
        return 0.0
    if _ff.text_v3():  # FEATURE_SET=3: side remarks only (parenthetical_spans)
        return len(parenthetical_spans(doc)) / doc.word_count * 100
    # Count opening parens as proxy for pairs
    count = doc.raw.count("(")
    return count / doc.word_count * 100


# ── FEATURE_SET=3: parentheses that hold a side remark ───────────────────────
#
# A parenthesis is a side remark (Quirk et al. 1985, A Comprehensive Grammar,
# §15.53 and Appendix III.25, "parenthetical expressions"; Chicago Manual of
# Style 17th ed. §6.95): words the writer sets aside from the sentence. The
# same mark also carries reference apparatus that is not a remark: a page or
# source reference ("(p. 52.)", "(Consultations, March 20, 1771.)"), a Bible
# reference ("(John iv. 16)", "(1 Cor. iii. 14, vi. 19)"), a list letter or
# number ("(c)", "(3)"), a year or sum, a web address, a capitals-only
# publisher line, or an e-text's "(return)" footnote link. Only the opening
# parenthesis of a closed remark is counted; an unclosed "(" is not, since
# what it holds cannot be read (prefer not counting over counting wrong).

_PAREN_MAX_CHARS = 600  # a remark closes within this many characters
_ROMAN = re.compile(r"^[ivxlcdm]+\.$")  # "xiv." as in "(John xiv. 6)"
_URL = re.compile(r"www\.|https?:|://|\.(?:org|com|net|edu|gov)\b", re.IGNORECASE)
_REF_ABBREV = re.compile(
    r"^(?:p|pp|vol|vols|ch|chap|sec|sect|art|fig|ed|edit|no|nos|cf|ibid|id|op|loc|"
    r"ver|v|vv|l|ll|col|cols|bk|pt)\.?$",
    re.IGNORECASE,
)
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
# "Title, <date or number>": a source named, then where or when in it.
_SOURCE_THEN_DATE = re.compile(
    r"^[A-Z][\w.'’ ]{0,40}, (?:\d|" + _MONTH + r" \d|\d+(?:st|nd|rd|th) " + _MONTH + r")"
)
_WORD = re.compile(r"[A-Za-z][A-Za-z'’]*\.?")
# "(see p. 130)", "(cf. ch. 2)": a pointer to a place in a source.
_SEE_REF = re.compile(r"^(?:see|cf\.?|vide)\b.*\d", re.IGNORECASE)
# "(Appendix to the Report, No. 65.)": a title that ends on a page, number or
# chapter. A remark that names a source ("(the act of 1 William and Mary,
# sess. 2, ch. 2)") starts in lower case and stays a remark.
_ENDS_ON_LOCATOR = re.compile(
    r"\b(?:p|pp|page|pages|no|nos|ch|chap|vol|sec|sect|art)\.? ?\d+[a-z]?[.,;]?$",
    re.IGNORECASE,
)


def _is_reference(inner: str) -> bool:
    """True when the parenthesis holds reference apparatus, not a remark."""
    text = inner.strip().strip("_")
    if text.lower() == "return":  # e-text footnote back-link
        return True
    if _URL.search(text) or text_reference(text):  # "(paragraph 3)", "(source 1)"
        return True
    words = [w for w in _WORD.findall(text) if not _ROMAN.match(w)]
    # No word of two or more letters: a list letter, number, year or sum.
    if not any(len(w.rstrip(".")) >= 2 for w in words):
        return True
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= 2 and all(c.isupper() for c in letters):  # "(COSMOPOLITAN MAGAZINE)"
        return True
    if (
        _SOURCE_THEN_DATE.match(text)
        or _SEE_REF.match(text)
        or (text[0].isupper() and _ENDS_ON_LOCATOR.search(text))
    ):
        return True
    has_number = bool(re.search(r"\d", text)) or any(_ROMAN.match(w) for w in _WORD.findall(text))
    if not has_number:
        return False
    # A reference: numbers plus abbreviations ("Cor.", "p.") and at most one
    # full name ("John iv. 16", "Brev. Digest, 224", "Proverbs x. 1").
    names = 0
    for w in _WORD.findall(text):
        if _ROMAN.match(w) or _REF_ABBREV.match(w):
            continue
        if w.endswith(".") and w[0].isupper() and len(w) <= 7:  # "Cor.", "Thess."
            continue
        if w[0].isupper():
            names += 1
            continue
        return False  # a lower-case word: prose, so a remark
    return names <= 1


def parenthetical_spans(doc: TextDoc) -> list[tuple[int, int]]:
    """Under FEATURE_SET=3, the opening parenthesis (over ``doc.clean``) of each
    closed parenthesis that holds a side remark; ``parenthetical_rate`` counts
    these and the evidence page shows these."""
    text = doc.clean
    spans = []
    for mt in re.finditer(r"\(", text):
        i = mt.start()
        depth, j = 0, i
        end = min(len(text), i + _PAREN_MAX_CHARS)
        while j < end:
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= end:
            continue  # never closed
        if not _is_reference(text[i + 1 : j]):
            spans.append((i, i + 1))
    return spans


def dash_rate(doc: TextDoc) -> float:
    """Em-dashes + en-dashes + hyphens-as-dashes per 100 words."""
    if not doc.word_count:
        return 0.0
    if _ff.text_v3():  # FEATURE_SET=3: dashes as the writer typed them (dash_spans)
        return len(dash_spans(doc)) / doc.word_count * 100
    # Em-dash (—), en-dash (–), and double-hyphen (--)
    count = doc.raw.count("\u2014") + doc.raw.count("\u2013") + doc.raw.count("--")
    return count / doc.word_count * 100


# ── FEATURE_SET=3: a dash however it was typed ───────────────────────────────
#
# Habit audit 2026-12-10: a paper typed "questions - they" four times read as
# using no dash. A writer's dash is an em dash, an en dash, two or three
# hyphens ("--", spaced or not) or a single hyphen with a space on each side
# between two words; the word processor's choice of glyph is not the habit.
# A dash mark between two numbers ("1990–1995", "pp. 3–5",
# "10 - 12") is a number range, not a dash, and is not counted; nor is a
# longer run (four or more hyphens, two or more em dashes), which is a rule
# line or the blank for a left-out name ("Mr. ----", "D\u2014\u2014").

_DASH_V3 = re.compile(r"(?<![\u2014-])(?:\u2014|-{2,3}|\u2013|(?<=\w )-(?= \w))(?![\u2014-])")


def dash_spans(doc: TextDoc) -> list[tuple[int, int]]:
    """Under FEATURE_SET=3, the dashes in ``doc.clean`` (the span of the mark
    itself, "--" or "---" as one); ``dash_rate`` counts these and the
    evidence page shows these."""
    text = doc.clean
    spans = []
    for mt in _DASH_V3.finditer(text):
        a, b = mt.span()
        if _nonprose_dash(text, a, b):
            continue
        spans.append((a, b))
    return spans


def quote_rate(doc: TextDoc) -> float:
    """Quotation mark pairs per 100 words. Measures direct-quote integration habit."""
    if not doc.word_count:
        return 0.0
    if _ff.text_v3():
        # Counted before source quotations were removed (preprocess), over the
        # writer's own words. A bare text is counted as it stands.
        n = doc.quotation_count
        return (len(typed_quote_spans(doc.raw)) if n is None else n) / doc.word_count * 100
    # Count opening quotes (straight + smart)
    count = (
        _count_pattern(doc.raw, r'(?<!\w)"(?=\w)')  # straight opening "
        + doc.raw.count("\u201c")  # smart opening "
    )
    return count / doc.word_count * 100


def char_trigram_profile(doc: TextDoc) -> dict[str, int]:
    """
    Return the top-200 character trigram profile for comparison features.

    This is NOT a scalar feature — it's a profile stored alongside the
    feature vector for later divergence computation at scoring time.
    """
    trigrams = _char_trigrams(doc.clean)
    return dict(trigrams.most_common(200))


# ── FEATURE_SET=3: punctuation diversity over the marks a writer chooses ────

# Each pattern is one mark; the order matters (an ellipsis before a period,
# "--" before a hyphen). What the word processor typed (curly or straight
# quotes, an automatic em dash for "--") is one mark either way.
_ELLIPSIS = r"\.\.\.|\u2026"
_DASH = r"\u2014|--|(?<=\s)[-\u2013](?=\s)|\u2013"
_V3_MARKS = re.compile(
    "|".join(
        [
            # Consume the address before scanning marks. Leave trailing prose punctuation.
            r"(?P<address>(?:https?://|www\.)[^\s<>\"“”]+[\w/#=])",
            rf"(?P<ellipsis>{_ELLIPSIS})",
            r"(?P<footnote>\[\d+\])",  # a footnote number in brackets: not a mark
            r"(?P<in_number>(?<=\d)[.,:\-\u2013/](?=\d))",  # 3:16, 20,000, 1.5, 10-12
            r"(?P<in_word>(?<=[^\W\d_])['\u2019\-](?=[^\W\d_]))",  # don't, well-known
            rf"(?P<dash>{_DASH})",
            r"(?P<period>\.)",
            r"(?P<comma>,)",
            r"(?P<semicolon>;)",
            r"(?P<colon>:)",
            r"(?P<question>\?)",
            r"(?P<exclamation>!)",
            r"(?P<parenthesis>[()])",
            r"(?P<bracket>[\[\]{}])",
            r"(?P<double_quote>[\"\u201C\u201D])",
            r"(?P<single_quote>['\u2018\u2019])",
            r"(?P<slash>/)",
            r"(?P<hyphen>-)",
        ]
    )
)
_NOT_MARKS = frozenset({"footnote", "in_number", "in_word", "address"})
_COMPOUND_START = re.compile(r"\b(?:well|self|non|pre|post|co|re|ex|long|short)$", re.I)


def _nonprose_dash(text: str, a: int, b: int) -> bool:
    before = text[max(0, a - 2) : a].rstrip()[-1:]
    after = text[b : b + 2].lstrip()[:1]
    if before.isdigit() and after.isdigit():
        return True
    return bool(
        text[a:b] == "–"
        and text[b : b + 1].isalpha()
        and _COMPOUND_START.search(text[max(0, a - 12) : a])
    )


def prose_marks(text: str):
    """The same typed events feed punctuation counts, pause groups and evidence."""
    for m in _V3_MARKS.finditer(text):
        if m.lastgroup in _NOT_MARKS:
            continue
        if m.lastgroup == "dash" and _nonprose_dash(text, *m.span()):
            continue
        yield m


def prose_mark_spans(text: str, marks: str) -> list[tuple[int, int]]:
    return [m.span() for m in prose_marks(text) if m.group() in marks]


def punctuation_marks_v3(text: str) -> Counter:
    """How often each punctuation mark is used, by kind: curly and straight
    forms of a quote are one mark, "--", a spaced hyphen and an em dash are
    one dash, three full stops are one ellipsis; an apostrophe or hyphen
    inside a word is spelling, and marks inside a number ("3:16", "20,000")
    or a bracketed footnote number are not punctuation choices."""
    return Counter(m.lastgroup for m in prose_marks(text))


def _punctuation_diversity_v3(doc: TextDoc) -> float:
    """Variety and balance of punctuation marks: Shannon entropy (bits) of
    the marks a writer chooses (punctuation_marks_v3)."""
    counts = punctuation_marks_v3(doc.raw)
    if not counts:
        return 0.0
    return _shannon_entropy(counts)


# ── Public extraction function ───────────────────────────────────────────────


def extract_tier4(doc: TextDoc) -> dict[str, float]:
    return {
        "char_trigram_entropy": char_trigram_entropy(doc),
        "punctuation_diversity": punctuation_diversity(doc),
        "comma_rate": comma_rate(doc),
        "semicolon_colon_rate": semicolon_colon_rate(doc),
        "parenthetical_rate": parenthetical_rate(doc),
        "dash_rate": dash_rate(doc),
        "quote_rate": quote_rate(doc),
    }


def extract_tier4_profiles(doc: TextDoc) -> dict[str, object]:
    """Extract comparison profiles (stored alongside feature_vector)."""
    return {
        "_char_trigram_profile": char_trigram_profile(doc),
    }
