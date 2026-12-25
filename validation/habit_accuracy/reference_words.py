"""Reference measurements for the word-level and grammar-pattern habits.

Written from each habit's plain definition (plain name and what it means to a
teacher) plus the standard published definition named in each function, without
reading the engine's code, so the engine can be checked against them
(``whole_paper.py``).

Text handling, the same for every habit (``_body``):

* page markers and other control characters (U+001F and the like) are removed;
* a list of sources or notes is cut off: from the first line that is only a
  heading such as "References", "Bibliography", "Works Cited", "Notes" or
  "Endnotes", provided it starts in the last 40% of the text;
* heading-like lines are dropped: a line of fewer than 10 words that does not
  end in sentence punctuation (titles, section headings, author and date
  lines);
* ``subordination_ratio`` (settled definition, 2026-12-24) uses the shared
  handling in ``plain_text`` instead;
* footnote lines are not detected separately; a footnote written as a full
  sentence is measured as prose.

Words are runs of letters, with an inner apostrophe kept ("don't" is one
word); numbers are not words.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache

# -- text handling ----------------------------------------------------------

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SOURCES_HEADING = re.compile(
    r"^\s*(references|reference list|bibliography|works cited|works consulted|"
    r"literature cited|sources|notes|endnotes|footnotes)\s*:?\s*$",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"[.!?:;\"'”’)\]]\s*$")
_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")


def _body(text: str) -> str:
    """The paper's running prose: no control marks, list of sources or headings."""
    text = _CONTROL.sub("", text)
    lines = text.splitlines()
    total = max(len(text), 1)
    pos = 0
    for i, line in enumerate(lines):
        if pos / total >= 0.6 and _SOURCES_HEADING.match(line):
            lines = lines[:i]
            break
        pos += len(line) + 1
    kept = []
    for line in lines:
        s = line.strip()
        if not s:
            kept.append("")
            continue
        if len(_WORD.findall(s)) < 10 and not _SENTENCE_END.search(s):
            continue  # heading-like line
        kept.append(s)
    return "\n".join(kept).strip()


def _words(text: str) -> list[str]:
    return [w.lower().replace("’", "'") for w in _WORD.findall(_body(text))]


_NLP = None


def _nlp():
    global _NLP
    if _NLP is None:
        import spacy

        _NLP = spacy.load("en_core_web_sm")
    return _NLP


@lru_cache(maxsize=8)
def _doc(text: str):
    body = _body(text)
    return _nlp()(body) if body else None


def _word_tokens(doc) -> list:
    """spaCy tokens that are words by the rule above (start with a letter)."""
    return [t for t in doc if t.text[:1].isalpha()]


def _entropy(counts: Counter) -> float | None:
    """Shannon (1948) entropy, in bits, of a frequency table."""
    n = sum(counts.values())
    if n == 0:
        return None
    return -sum(c / n * math.log2(c / n) for c in counts.values())


# -- vocabulary -------------------------------------------------------------


def avg_word_length(text: str) -> float | None:
    """Mean number of letters per word (apostrophes not counted).

    Source: mean word length in letters, the standard readability/stylometry
    measure (e.g. Mendenhall 1887; Biber 1988 "word length")."""
    words = _words(text)
    if not words:
        return None
    return sum(len(w.replace("'", "")) for w in words) / len(words)


def type_token_ratio(text: str) -> float | None:
    """Different words divided by all words, over the whole paper (0-1).

    Source: type-token ratio (Johnson 1944; Templin 1957), case-folded word
    forms, no lemmatising. Plain TTR falls as a paper grows longer."""
    words = _words(text)
    if not words:
        return None
    return len(set(words)) / len(words)


def hapax_legomena_rate(text: str) -> float | None:
    """Words used exactly once in the paper, as a share of all words (0-1).

    Source: hapax legomena V1 over tokens N (Baayen 2001, the V1/N growth
    rate), case-folded word forms."""
    words = _words(text)
    if not words:
        return None
    counts = Counter(words)
    return sum(1 for c in counts.values() if c == 1) / len(words)


def char_trigram_entropy(text: str) -> float | None:
    """Variety of three-character letter sequences, in bits.

    Shannon (1948) entropy of the distribution of overlapping character
    trigrams over the lower-cased words joined by single spaces (letters,
    apostrophes and word boundaries only; punctuation and digits dropped).
    Source: character n-gram profiles (Keselj et al. 2003) measured with
    Shannon entropy. The plug-in estimate rises with paper length."""
    words = _words(text)
    if not words:
        return None
    s = " " + " ".join(words) + " "
    if len(s) < 3:
        return None
    return _entropy(Counter(s[i : i + 3] for i in range(len(s) - 2)))


# Stop words: spaCy's published English stop list (the plain "very common
# words" reading: a, is, at, also, very ...).
def stop_word_ratio(text: str) -> float | None:
    """Share of words that are on a standard English stop list (0-1).

    Source: spaCy's English STOP_WORDS list (326 words, which includes the
    teacher's examples a, is, at, also, very). The exact share depends on
    which published list is used, so only rank order is compared."""
    from spacy.lang.en.stop_words import STOP_WORDS

    words = _words(text)
    if not words:
        return None
    return sum(1 for w in words if w in STOP_WORDS) / len(words)


# -- word classes (spaCy universal POS tags) --------------------------------

_FUNCTION_POS = {"DET", "ADP", "PRON", "CCONJ", "SCONJ", "AUX", "PART"}


def function_word_ratio(text: str) -> float | None:
    """Share of words that are grammar words, by word class (0-1).

    Source: function words as the closed grammatical classes (Biber et al.
    1999, ch. 2.4): determiners, prepositions, pronouns, conjunctions,
    auxiliary verbs and particles ("to", "not"), read from the word-class
    tagger rather than a fixed list."""
    doc = _doc(text)
    toks = _word_tokens(doc) if doc is not None else []
    if not toks:
        return None
    return sum(1 for t in toks if t.pos_ in _FUNCTION_POS) / len(toks)


def _pos_rate(text: str, pos: str) -> float | None:
    doc = _doc(text)
    toks = _word_tokens(doc) if doc is not None else []
    if not toks:
        return None
    return 100.0 * sum(1 for t in toks if t.pos_ == pos) / len(toks)


def adverb_rate(text: str) -> float | None:
    """Adverbs per 100 words.

    Source: adverb as a lexical word class (Biber et al. 1999, ch. 7), tagged
    ADV by spaCy's universal POS tagger (includes "very", "often", "not" is
    PART and so excluded)."""
    return _pos_rate(text, "ADV")


def adjective_rate(text: str) -> float | None:
    """Adjectives per 100 words.

    Source: adjective as a lexical word class (Biber et al. 1999, ch. 7),
    tagged ADJ by spaCy's universal POS tagger, attributive and predicative."""
    return _pos_rate(text, "ADJ")


def noun_verb_ratio(text: str) -> float | None:
    """Common nouns per lexical verb.

    Source: nominal versus verbal style (Biber 1988, Dimension 1; Wells 1960
    noun-verb ratio). Counts NOUN against VERB tags; proper names and
    auxiliary verbs (is, have, will) are left out, since the habit is about
    "the implementation of the decision" against "we decided"."""
    doc = _doc(text)
    if doc is None:
        return None
    counts = Counter(t.pos_ for t in doc)
    if counts["VERB"] == 0:
        return None
    return counts["NOUN"] / counts["VERB"]


def _pos_ngram_entropy(text: str, n: int) -> float | None:
    """Shannon entropy (bits) of word-class n-grams inside sentences.

    Punctuation and spaces are skipped, so a sequence runs from one word to
    the next within a sentence."""
    doc = _doc(text)
    if doc is None:
        return None
    grams: Counter = Counter()
    for sent in doc.sents:
        tags = [t.pos_ for t in sent if t.pos_ not in {"PUNCT", "SPACE", "X", "SYM"}]
        grams.update(tuple(tags[i : i + n]) for i in range(len(tags) - n + 1))
    return _entropy(grams) if grams else None


def pos_bigram_entropy(text: str) -> float | None:
    """Variety of two-word grammar patterns, in bits.

    Source: Shannon (1948) entropy over universal POS-tag bigrams (POS n-gram
    stylometry, e.g. Baayen, van Halteren & Tweedie 1996). The plug-in
    estimate rises with paper length."""
    return _pos_ngram_entropy(text, 2)


def pos_trigram_entropy(text: str) -> float | None:
    """Variety of three-word grammar patterns, in bits.

    Same as pos_bigram_entropy over POS-tag trigrams."""
    return _pos_ngram_entropy(text, 3)


# -- clauses ----------------------------------------------------------------

# Dependency relations that open a clause inside another clause (ClearNLP /
# spaCy English labels): adverbial, complement, subject and relative clauses.
_CLAUSE_DEPS = {"advcl", "ccomp", "csubj", "csubjpass", "relcl", "acl", "xcomp"}


def _sentences(doc):
    """Sentences with at least 3 words (drops stray fragments)."""
    return [s for s in doc.sents if len(_word_tokens(s)) >= 3]


def clause_depth_mean(text: str) -> float | None:
    """Mean, over sentences, of the deepest clause nesting in the sentence.

    A main clause alone is depth 1; each clause inside a clause adds 1
    ("I know [that she said [that he thought ...]]" is 3). Read from the
    dependency parse: the number of clause-opening relations (adverbial,
    complement, subject, relative and infinitival clauses) on the path from a
    word up to the sentence root. Source: embedding depth of subordinate
    clauses (Hunt 1965 subordination; Yngve 1960 depth), operationalised on
    dependency trees. The exact scale depends on the parser's labels, so only
    rank order is compared."""
    doc = _doc(text)
    if doc is None:
        return None
    depths = []
    for sent in _sentences(doc):
        deepest = 0
        for tok in sent:
            d, t = 0, tok
            while t.head.i != t.i:
                if t.dep_ in _CLAUSE_DEPS:
                    d += 1
                t = t.head
            deepest = max(deepest, d)
        depths.append(1 + deepest)
    return sum(depths) / len(depths) if depths else None


_CLAUSE = {"advcl", "ccomp", "csubj", "csubjpass", "relcl", "acl", "pcomp"}
_OPENS_CLAUSE = {"WDT", "WP", "WP$", "WRB"}


def _opened(verb) -> bool:
    """A subordinating word opens the clause (that, because, who, when ...)."""
    return any(
        c.dep_ == "mark"
        or c.tag_ in _OPENS_CLAUSE
        or any(g.tag_ in _OPENS_CLAUSE for g in c.children)
        for c in verb.children
        if c.i < verb.i
    )


def is_dependent_clause(verb) -> bool:
    """A finite clause with its own subject that hangs on another clause.

    Not dependent: quoted or reported speech standing on its own ('"I will
    go," he said'), and the sentence around a parenthesis ("This is, I think,
    true"); both reach the parser as the object of the saying verb.
    """
    from .reference_structure import has_subject, is_finite

    if not (is_finite(verb) and has_subject(verb)):
        return False
    if verb.dep_ == "conj":
        # "when he came and she left" holds two dependent clauses.
        head = verb.head
        return _opened(verb) or (head.dep_ in _CLAUSE and is_dependent_clause(head))
    if verb.dep_ not in _CLAUSE:
        return False
    if verb.dep_ == "ccomp" and not _opened(verb):
        if verb.i < verb.head.i:
            return False
        between = verb.doc[verb.head.i + 1 : verb.left_edge.i + 1]
        return not any(t.text in {'"', ":", ";", "--", ","} for t in between)
    return True


def subordination_ratio(text: str) -> float | None:
    """Finite dependent clauses per 100 words: that-clauses (with "that" said or
    dropped), wh-clauses, relative clauses (with or without the relative word)
    and adverbial clauses. "To leave" and "having left" are not finite.

    Read from the dependency parse. A second clause joined by "and" under the
    same subordinating word counts when it has its own subject; a sentence that
    is only "Because he left." has no clause to depend on and does not count."""
    from .plain_text import paper

    p = paper(text)
    if not p.n_words:
        return None
    n = sum(is_dependent_clause(t) for para in p.docs for d in para for t in d)
    return 100.0 * n / p.n_words


# -- punctuation ------------------------------------------------------------

# Each mark a writer chooses, with curly and straight forms of a quote or
# apostrophe counted as one mark. A hyphen inside a word ("well-known") is
# spelling, not punctuation, so it is left out; a dash between words counts
# whether typed as an em dash, an en dash or "--".
_PUNCT_PATTERNS = [
    ("period", r"\.(?!\.\.)"),
    ("ellipsis", r"\.\.\.|…"),
    ("comma", r","),
    ("semicolon", r";"),
    ("colon", r":"),
    ("question", r"\?"),
    ("exclamation", r"!"),
    ("dash", r"\u2014|\u2013|--|(?<=\s)-(?=\s)"),
    ("parenthesis", r"[()]"),
    ("bracket", r"[\[\]]"),
    ("double_quote", r"[\"“”]"),
    ("single_quote", r"(?<![A-Za-z])['‘’]|['‘’](?![A-Za-z])"),
    ("slash", r"(?<=[A-Za-z])/(?=[A-Za-z])"),
]
_PUNCT = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in _PUNCT_PATTERNS))


def punctuation_diversity(text: str) -> float | None:
    """How many different punctuation marks are used, and how evenly, in bits.

    Shannon (1948) entropy of the distribution over 13 marks (period, ellipsis,
    comma, semicolon, colon, question mark, exclamation mark, dash,
    parentheses, brackets, double quotes, single quotes, slash). Entropy is
    the standard single number for "how many kinds and how evenly": a paper
    of only commas and periods scores about 1 bit, one that also uses
    semicolons, dashes and parentheses scores higher. Apostrophes inside words
    and hyphens inside words are spelling and are not counted."""
    body = _body(text)
    counts = Counter(m.lastgroup for m in _PUNCT.finditer(body))
    return _entropy(counts) if counts else None


REFERENCES = {
    "punctuation_diversity": {"fn": punctuation_diversity, "same_units": False},
    "adverb_rate": {"fn": adverb_rate, "same_units": True},
    "adjective_rate": {"fn": adjective_rate, "same_units": True},
    "noun_verb_ratio": {"fn": noun_verb_ratio, "same_units": False},
    "pos_bigram_entropy": {"fn": pos_bigram_entropy, "same_units": False},
    "pos_trigram_entropy": {"fn": pos_trigram_entropy, "same_units": False},
    "avg_word_length": {"fn": avg_word_length, "same_units": True},
    "type_token_ratio": {"fn": type_token_ratio, "same_units": True},
    "hapax_legomena_rate": {"fn": hapax_legomena_rate, "same_units": True},
    "clause_depth_mean": {"fn": clause_depth_mean, "same_units": False},
    "subordination_ratio": {"fn": subordination_ratio, "same_units": True},
    "stop_word_ratio": {"fn": stop_word_ratio, "same_units": False},
    "function_word_ratio": {"fn": function_word_ratio, "same_units": False},
    "char_trigram_entropy": {"fn": char_trigram_entropy, "same_units": False},
}


# ── Length-robust forms (added 2026-12-07 by the coordinating session) ──────
# The plain forms above mostly measure how long the paper is (rho with word
# count -0.75 for type-token ratio, +0.84 for character trigrams on the dev
# papers): a long paper repeats more words whoever wrote it. The fixing brief
# allowed switching a habit's reference to a published length-robust form when
# the engine switched to it. These are written from the published definitions,
# not from the engine's code.


def _window_mean(words: list[str], share, width: int = 100) -> float:
    if len(words) <= width:
        return share(words)
    vals = [share(words[i : i + width]) for i in range(len(words) - width + 1)]
    return sum(vals) / len(vals)


def type_token_ratio_mattr(text: str) -> float | None:
    """Moving-average type-token ratio over every 100-word stretch
    (Covington & McFall 2010, MATTR)."""
    w = _words(_body(text))
    return _window_mean(w, lambda x: len(set(x)) / len(x)) if w else None


def hapax_rate_windowed(text: str) -> float | None:
    """Share of words used once, averaged over every 100-word stretch (the
    MATTR moving window applied to Baayen's V1/N)."""
    w = _words(_body(text))
    if not w:
        return None
    return _window_mean(w, lambda x: sum(1 for c in Counter(x).values() if c == 1) / len(x))


def char_trigram_entropy_pieces(text: str, size: int = 1500) -> float | None:
    """Character-trigram entropy over equal 1,500-character pieces, averaged
    (fixed-size samples, as entropy estimates grow with sample size)."""
    w = _words(_body(text))
    if not w:
        return None
    s = " " + " ".join(w) + " "
    pieces = [s[i : i + size] for i in range(0, len(s), size)]
    if len(pieces) > 1 and len(pieces[-1]) < size:
        pieces = pieces[:-1]
    vals = [_entropy(Counter(p[i : i + 3] for i in range(len(p) - 2))) or 0.0 for p in pieces]
    return sum(vals) / len(vals)


def _pos_ngram_entropy_pieces(text: str, n: int, size: int = 200) -> float | None:
    """Universal POS n-gram entropy over equal pieces of 200 n-grams, averaged."""
    doc = _doc(_body(text))
    grams = []
    for s in doc.sents:
        tags = [t.pos_ for t in s if t.pos_ not in {"PUNCT", "SPACE", "X", "SYM"}]
        grams.extend(tuple(tags[i : i + n]) for i in range(len(tags) - n + 1))
    if not grams:
        return None
    pieces = [grams[i : i + size] for i in range(0, len(grams), size)]
    if len(pieces) > 1 and len(pieces[-1]) < size:
        pieces = pieces[:-1]
    return sum(_entropy(Counter(p)) or 0.0 for p in pieces) / len(pieces)


REFERENCES.update(
    {
        "type_token_ratio": {"fn": type_token_ratio_mattr, "same_units": True},
        "hapax_legomena_rate": {"fn": hapax_rate_windowed, "same_units": True},
        "char_trigram_entropy": {"fn": char_trigram_entropy_pieces, "same_units": False},
        "pos_bigram_entropy": {
            "fn": lambda t: _pos_ngram_entropy_pieces(t, 2),
            "same_units": False,
        },
        "pos_trigram_entropy": {
            "fn": lambda t: _pos_ngram_entropy_pieces(t, 3),
            "same_units": False,
        },
    }
)
