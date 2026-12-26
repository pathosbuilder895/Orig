"""
features/tier5.py — Tier 5: POS & Shallow Syntax

Seven features capturing grammatical rhythm independent of vocabulary.
When an editor swaps content words but leaves sentence structure intact,
POS patterns persist.

Requires spaCy with en_core_web_sm model.
"""

from __future__ import annotations

import logging
import math
from collections import Counter

from . import feature_flags as _ff
from .tier1 import TextDoc
from .word_class_v3 import ADJ, ADV, NOUN, VERB, word_classes

log = logging.getLogger(__name__)

# ── Lazy-loaded spaCy model ─────────────────────────────────────────────────

_nlp = None
_spacy_warning_logged = False


def _get_nlp():
    """Load spaCy model on first use (singleton)."""
    global _nlp, _spacy_warning_logged
    if _nlp is None:
        try:
            from .spacy_model import load_view

            _nlp = load_view(disable=("ner", "lemmatizer"))
        except (ImportError, OSError):
            _nlp = "unavailable"
            if not _spacy_warning_logged:
                log.warning(
                    "spaCy model unavailable — Tier 5 POS features will return neutral defaults. "
                    "Run: python -m spacy download en_core_web_sm"
                )
                _spacy_warning_logged = True
    return _nlp


def is_spacy_available() -> bool:
    """Return True if spaCy loaded successfully, False otherwise."""
    return _get_nlp() != "unavailable"


def _shannon_entropy(counter: Counter) -> float:
    """Shannon entropy in bits from a Counter."""
    total = sum(counter.values())
    if total == 0:
        return 0.0
    entropy = 0.0
    for count in counter.values():
        if count > 0:
            p = count / total
            entropy -= p * math.log2(p)
    return entropy


def _get_pos_tags(doc: TextDoc) -> list[str] | None:
    """Return list of POS tags for all tokens, or None if spaCy unavailable."""
    spacy_doc = doc.spacy_doc  # cached on TextDoc — see tier1.TextDoc.spacy_doc
    if spacy_doc is None:
        return None
    return [token.pos_ for token in spacy_doc if not token.is_space]


def _get_dep_depths(doc: TextDoc) -> list[int] | None:
    """Return max dependency tree depth for each sentence."""
    spacy_doc = doc.spacy_doc  # cached on TextDoc — see tier1.TextDoc.spacy_doc
    if spacy_doc is None:
        return None

    depths = []

    for sent in spacy_doc.sents:

        def _depth(token, seen=None):
            if seen is None:
                seen = set()
            if token.i in seen:  # pragma: no cover — unreachable: spaCy dependency
                # trees give every token exactly one head, so a DFS descending via
                # .children can never revisit an already-visited token index; the
                # seen-guard is a defensive no-op under real parses (verified empirically
                # against a wide range of inputs, including empty/symbol-only sentences).
                return 0
            seen.add(token.i)
            children_depths = [
                _depth(child, seen) for child in token.children if child.i not in seen
            ]
            return 1 + max(children_depths) if children_depths else 1

        root = [t for t in sent if t.head == t]
        if root:
            depths.append(_depth(root[0]))
        else:  # pragma: no cover — unreachable: spaCy's sentence boundaries are
            # derived from the same dependency parse, so every sentence span produced
            # by spacy_doc.sents contains exactly one token whose head is itself (the
            # root); confirmed empirically across a wide range of inputs.
            depths.append(1)

    return depths


# ── FEATURE_SET=3 helpers ───────────────────────────────────────────────────
#
# Under fs3 every Tier-5 habit counts WORDS as the writer typed them, not
# spaCy tokens: punctuation, symbols and spaces are not words, and the pieces
# spaCy splits a contraction into ("do" + "n't", "it" + "'s") are one word,
# as TextDoc.words counts them under fs3. With FEATURE_SET unset, 1 or 2
# nothing here runs.


def _is_word(token) -> bool:
    """A spaCy token that is a word as typed: it holds a letter and is not
    the clitic half of a contraction ("n't", "'s", "'ll", "’re" ...)."""
    text = token.text
    if not any(c.isalpha() for c in text):
        return False
    if text[0] in "'\u2019" or text.lower() in ("n't", "n\u2019t"):
        return False
    return True


def _sentences_v3(spacy_doc) -> list:
    """spaCy sentences holding at least 3 words. Shorter "sentences" are
    headings, page lines and stray fragments the parser cut off ("Chapter 2",
    "Introduction"), not sentences the writer built."""
    return [s for s in spacy_doc.sents if sum(1 for t in s if _is_word(t)) >= 3]


#: Size of one equal piece for the fs3 grammar-pattern entropies, counted in
#: tag n-grams. A plug-in entropy rises with the amount of text it is
#: measured on (a 300-word paper reads about 1 bit "less varied" in POS
#: trigrams than a 1,200-word one by length alone), so under fs3 it is
#: measured on equal pieces and averaged, as MATTR does for type-token
#: ratio (Covington & McFall 2010).
POS_WINDOW = 200


def _pos_ngram_entropy_v3(doc: TextDoc, n: int) -> float:
    """Mean Shannon entropy (bits) of word-class n-grams over equal pieces.

    Only words carry a tag (punctuation is left out), and an n-gram never
    runs across a sentence end. The n-grams are taken in order and cut into
    consecutive pieces of ``POS_WINDOW``; a last piece shorter than that is
    dropped unless it is the only one (a short paper is measured whole)."""
    spacy_doc = doc.spacy_doc
    if spacy_doc is None:
        return 0.0
    grams: list[tuple] = []
    for sent in spacy_doc.sents:
        tags = [t.pos_ for t in sent if _is_word(t)]
        grams.extend(tuple(tags[i : i + n]) for i in range(len(tags) - n + 1))
    if not grams:
        return 0.0
    pieces = [grams[i : i + POS_WINDOW] for i in range(0, len(grams), POS_WINDOW)]
    if len(pieces) > 1 and len(pieces[-1]) < POS_WINDOW:
        pieces.pop()
    return sum(_shannon_entropy(Counter(p)) for p in pieces) / len(pieces)


#: Old verb forms the small spaCy model reads as nouns or names ("the latter
#: hath been found": 'hath' NOUN in 27 of 61 Paine uses, 'doth' 5 of 5). They
#: are auxiliaries or verbs, never nouns. 'saith' and 'giveth'-type forms are
#: lexical verbs; the rest are auxiliaries, left out of both counts like
#: 'has', 'does', 'is'.
ARCHAIC_AUXILIARIES = frozenset(
    {
        "hath", "hast", "doth", "dost", "art", "wilt", "shalt", "canst",
        "didst", "hadst", "wouldst", "couldst", "shouldst", "mayst", "mightst",
    }
)  # fmt: skip
ARCHAIC_VERBS = frozenset({"saith", "sayeth", "cometh", "giveth", "maketh", "knoweth", "seeth"})


def _beside_thou(t) -> bool:
    """'art' is the old verb only next to 'thou' ("thou art", "art thou");
    elsewhere it is the noun ("the art of rhetoric")."""
    doc = t.doc
    return any(0 <= j < len(doc) and doc[j].lower_ == "thou" for j in (t.i - 1, t.i + 1))


#: Adjectives spaCy tags ADJ that work as quantifiers or determiners
#: ("many people", "such a case", "the same day", "their own"), not as
#: description. Biber et al. (1999, ch. 4.4) class them with the
#: determiners and quantifiers, not with descriptive adjectives.
DETERMINER_LIKE_ADJECTIVES = frozenset(
    {"other", "such", "same", "own", "many", "few", "more", "most", "much", "several"}
)
#: The rest of that class, which only work that way before a noun: Biber et
#: al.'s semi-determiners ("last May", "the former case", "certain people"),
#: ordinals ("a second reason") and compared quantifiers ("fewer cars").
#: "I am certain" and "she came last" are left alone.
SEMI_DETERMINERS = frozenset(
    "last next former latter certain first second third fourth fifth sixth seventh eighth "
    "ninth tenth fewer fewest less least".split()
)

#: Linking adverbs (Biber et al. 1999, sec. 10.2 "linking adverbials"): they
#: join one idea to the next rather than describe how, how much or how often,
#: and the linking-words habit already counts them.
LINKING_ADVERBS = frozenset(
    {
        "however", "therefore", "thus", "hence", "moreover", "furthermore",
        "nevertheless", "nonetheless", "consequently", "accordingly", "also",
        "besides", "otherwise", "meanwhile", "likewise", "similarly",
        "additionally", "instead", "namely", "thereby", "wherefore",
    }
)  # fmt: skip

#: Universal Dependencies clausal relations (de Marneffe et al. 2014): a
#: word attached by one of these heads a clause inside another clause.
#: ``pcomp`` is a clause after a preposition ("on whether it works").
CLAUSE_DEPS = frozenset({"advcl", "ccomp", "csubj", "csubjpass", "acl", "relcl", "xcomp", "pcomp"})
#: The subordinate clauses Hunt (1965) counts: finite dependent clauses
#: (adverbial, noun and relative). xcomp is never finite.
DEPENDENT_CLAUSE_DEPS = CLAUSE_DEPS - {"xcomp"}
_FINITE_TAGS = frozenset({"VBD", "VBP", "VBZ", "MD"})
_SUBJECT_DEPS = frozenset({"nsubj", "nsubjpass", "expl", "csubj", "csubjpass"})


def _has_subject(token) -> bool:
    return any(child.dep_ in _SUBJECT_DEPS for child in token.children)


#: Verbs that take an object and a bare infinitive ("made us run", "let him
#: stay", "saw it fall": Quirk et al. 1985, 16.52): that infinitive has a
#: subject but no tense.
BARE_INFINITIVE_VERBS = frozenset(
    "make makes made making let lets letting have has had having help helps helped helping "
    "see sees saw seen seeing watch watches watched watching hear hears heard hearing "
    "feel feels felt feeling notice notices noticed noticing bid bids bade".split()
)
_NOMINATIVE = frozenset({"i", "he", "she", "we", "they"})
#: Verbs a clause can stand in front of as what is said or thought ("It
#: rained all day, I think"; "He was tired, she said").
_COMMENT_VERBS = frozenset(
    "say says said think thinks thought believe believes believed know knows knew guess "
    "guessed suppose supposed hope hopes hoped feel feels felt wonder wondered ask asks asked "
    "tell tells told reply replied answer answered add added argue argues argued claim claims "
    "claimed note notes noted write writes wrote explain explains explained seem seems seemed "
    "suspect suspected fear feared admit admitted insist insisted cry cried shout shouted "
    "whisper whispered call called repeat repeated remark remarked observe observed".split()
)


def _is_finite_clause(token) -> bool:
    """A clause head that is finite: it has a subject of its own ("which he
    so warmly urged"), or its verb or one of its auxiliaries carries tense or
    a modal ("as can be furnished"). Participles and infinitives are not,
    with no subject ("having finished", "to leave") or with one ("wants him
    TO LEAVE", "saw him RUNNING", "made you DO that")."""
    aux_tags = {c.tag_ for c in token.children if c.dep_ in ("aux", "auxpass")}
    if token.tag_ in _FINITE_TAGS or aux_tags & _FINITE_TAGS:
        return True
    if not _has_subject(token):
        return False
    if "TO" in aux_tags or token.tag_ == "VBG":
        return False
    return not (
        token.tag_ == "VB"
        and token.dep_ == "ccomp"
        and token.head.text.lower() in BARE_INFINITIVE_VERBS
        and not any(
            c.dep_ == "mark" or (c.dep_ in _SUBJECT_DEPS and c.text.lower() in _NOMINATIVE)
            for c in token.children
        )
    )


def _is_parallel_main(token) -> bool:
    """A main clause the parser hung on the next or previous one as if it
    were its object. English subordinates an object clause to a verb that
    takes one; two clauses side by side, each with its own subject and no
    "that" or question word, are coordinate or run together (Quirk et al.
    1985, ch. 13): "it stopped; it started", "he grew them, so he wanted
    them", "it was late, we left". Kept as an object: what is said or thought
    in front of its verb ("he was tired, she said")."""
    if token.dep_ != "ccomp" or not _has_subject(token):
        return False
    if any(c.dep_ == "mark" for c in token.children):
        return False
    head = token.head
    if token.i < head.i:
        if not any(c.dep_ in _SUBJECT_DEPS and c.i > token.i for c in head.children):
            return False
        between = [c for c in head.children if token.i < c.i < head.i]
        marks = {c.text for c in between if c.dep_ == "punct"}
        if marks & {";", ":"}:
            return True
        if "," not in marks:
            return False
        linked = any(c.text.lower() in ("so", "yet") for c in between)
        return linked or head.text.lower() not in _COMMENT_VERBS
    # "Some people say it costs too much, they want more": one object already.
    if not any(c.dep_ == "ccomp" and head.i < c.i < token.i for c in head.children):
        return False
    first = min(t.i for t in token.subtree)
    return token.doc[first].text in (",", ";") or token.doc[first - 1].text in (",", ";")


def _opens_clause(token) -> bool:
    """A word that heads a clause inside another one. Not a verbless
    complement ("makes us CURIOUS"), not a main clause hung on its neighbour
    (``_is_parallel_main``), and not a tensed "object clause" with no subject
    at all, which English does not have: that is a noun misread as a verb
    ("knelt by the bean ROWS")."""
    if token.dep_ not in CLAUSE_DEPS or token.pos_ not in ("VERB", "AUX"):
        return False
    if (
        token.dep_ == "ccomp"
        and token.i > token.head.i
        and token.tag_ in _FINITE_TAGS
        and not _has_subject(token)
    ):
        return False
    return not _is_parallel_main(token)


def _is_dependent_clause(token) -> bool:
    """A finite dependent clause, or a second one joined to it by a
    conjunction ("because she left and because he stayed" is two). A clause
    modifying a noun (acl) or a joined one must have its own subject: without
    one it is a participle the small model tagged as a past tense ("the law
    PASSED in 1850", "found in Article I and DEVELOPED in the Apology")."""
    dep = token.dep_
    if token.pos_ not in ("VERB", "AUX"):
        return False  # a verbless small clause ("makes people GUILTY")
    if dep in ("acl", "conj"):
        if not _has_subject(token):
            return False
        if dep == "acl":
            return True
        head = token.head
        while head.dep_ == "conj" and head.head.i != head.i:
            head = head.head
        return head.dep_ in DEPENDENT_CLAUSE_DEPS and _opens_clause(head)
    return dep in DEPENDENT_CLAUSE_DEPS and _opens_clause(token) and _is_finite_clause(token)


# ── Tier 5 feature extractors ───────────────────────────────────────────────


def pos_bigram_entropy(doc: TextDoc) -> float:
    """Shannon entropy of POS tag bigram distribution."""
    if _ff.text_v3():  # FEATURE_SET=3: words only, inside sentences, equal pieces
        return _pos_ngram_entropy_v3(doc, 2)
    tags = _get_pos_tags(doc)
    if not tags or len(tags) < 2:
        return 0.0
    bigrams = Counter()
    for i in range(len(tags) - 1):
        bigrams[(tags[i], tags[i + 1])] += 1
    return _shannon_entropy(bigrams)


def pos_trigram_entropy(doc: TextDoc) -> float:
    """Shannon entropy of POS tag trigram distribution."""
    if _ff.text_v3():  # FEATURE_SET=3: words only, inside sentences, equal pieces
        return _pos_ngram_entropy_v3(doc, 3)
    tags = _get_pos_tags(doc)
    if not tags or len(tags) < 3:
        return 0.0
    trigrams = Counter()
    for i in range(len(tags) - 2):
        trigrams[(tags[i], tags[i + 1], tags[i + 2])] += 1
    return _shannon_entropy(trigrams)


def noun_verb_ratio(doc: TextDoc) -> float:
    """NOUN / VERB count — captures nominal vs. verbal writing style."""
    if _ff.text_v3():
        return _noun_verb_ratio_v3(doc)
    tags = _get_pos_tags(doc)
    if not tags:
        return 1.0  # neutral default
    nouns = sum(1 for t in tags if t in ("NOUN", "PROPN"))
    verbs = sum(1 for t in tags if t in ("VERB", "AUX"))
    if verbs == 0:
        return 3.0  # cap for heavily nominal text
    return min(nouns / verbs, 5.0)


def adjective_rate(doc: TextDoc) -> float:
    """ADJ tags per 100 words — measures descriptive density."""
    if _ff.text_v3():
        return _adjective_rate_v3(doc)
    tags = _get_pos_tags(doc)
    if not tags:
        return 0.0
    adj_count = sum(1 for t in tags if t == "ADJ")
    return adj_count / len(tags) * 100


def adverb_rate(doc: TextDoc) -> float:
    """ADV tags per 100 words — measures qualification tendency."""
    if _ff.text_v3():
        return _adverb_rate_v3(doc)
    tags = _get_pos_tags(doc)
    if not tags:
        return 0.0
    adv_count = sum(1 for t in tags if t == "ADV")
    return adv_count / len(tags) * 100


def subordination_ratio(doc: TextDoc) -> float:
    """
    Subordinating conjunctions (SCONJ) per sentence.
    Measures syntactic complexity.
    """
    if _ff.text_v3():
        return _subordination_ratio_v3(doc)
    tags = _get_pos_tags(doc)
    if not tags or not doc.sentence_count:
        return 0.0
    sconj_count = sum(1 for t in tags if t == "SCONJ")
    return sconj_count / doc.sentence_count


def clause_depth_mean(doc: TextDoc) -> float:
    """
    Average max depth of dependency parse tree per sentence.
    Captures syntactic embedding habits.
    """
    if _ff.text_v3():
        return _clause_depth_mean_v3(doc)
    depths = _get_dep_depths(doc)
    if not depths:
        return 3.0  # neutral fallback
    return sum(depths) / len(depths)


# ── FEATURE_SET=3 rules ─────────────────────────────────────────────────────


def _noun_verb_ratio_v3(doc: TextDoc) -> float:
    """Common nouns per lexical verb (Biber 1988, Dimension 1 nominal vs
    verbal style; Wells 1960). Auxiliaries (is, was, have, will, do) are not
    verbs here, so a passive or progressive ("was being considered") does not
    add three verbs; proper names are not counted as nouns, since a paper
    about Paul and Augustine is not thereby nominal in style."""
    if doc.spacy_doc is None:
        return 1.0  # legacy direct-call default, masked in comparisons
    nouns, verbs = noun_verb_counts_v3(doc)
    return min(nouns / verbs, 5.0) if verbs else 3.0


def noun_verb_counts_v3(doc: TextDoc) -> tuple[int, int]:
    spacy_doc = doc.spacy_doc
    if spacy_doc is None:
        return 0, 0
    classes = [_noun_or_verb(t) for t in spacy_doc]
    return classes.count(NOUN), classes.count(VERB)


def _noun_or_verb(t) -> str | None:
    """NOUN for a common noun, VERB for a lexical verb, None for the rest."""
    low = t.text.lower()
    if low in ARCHAIC_AUXILIARIES and (low != "art" or _beside_thou(t)):
        return None
    if low in ARCHAIC_VERBS:
        return VERB
    cls = word_classes(t.doc)[t.i]
    return cls if cls in (NOUN, VERB) else None


def _words_and(doc: TextDoc, keep) -> float | None:
    """100 x (words for which ``keep(token)``) / words, or None (no parse or
    no words)."""
    spacy_doc = doc.spacy_doc
    if spacy_doc is None:
        return None
    words = [t for t in spacy_doc if _is_word(t)]
    if not words:
        return None
    return sum(1 for t in words if keep(t)) / len(words) * 100


def _is_descriptive(t) -> bool:
    low = t.text.lower()
    if word_classes(t.doc)[t.i] != ADJ or low in DETERMINER_LIKE_ADJECTIVES:
        return False
    if t.dep_ != "amod":
        return True
    return low not in SEMI_DETERMINERS and not (low == "little" and t.head.text.lower() == "bit")


def _is_adverb(t) -> bool:
    return (
        word_classes(t.doc)[t.i] == ADV
        and t.tag_ != "WRB"
        and t.text.lower() not in LINKING_ADVERBS
    )


def _adjective_rate_v3(doc: TextDoc) -> float:
    """Descriptive adjectives per 100 words (not per 100 tokens: commas and
    full stops were 8-12% of the tokens, so a writer who used more commas
    read as less descriptive). Adjectives that work as determiners or
    quantifiers are left out, and so is "a little bit"."""
    rate = _words_and(doc, _is_descriptive)
    return 0.0 if rate is None else rate


def _adverb_rate_v3(doc: TextDoc) -> float:
    """Adverbs of manner, degree, time, place and frequency ("quickly",
    "very", "often", "here") per 100 words. Linking adverbs ("however",
    "therefore") and question/relative adverbs ("when", "where", "how", "why",
    tag WRB, which open a clause) are left out."""
    rate = _words_and(doc, _is_adverb)
    return 0.0 if rate is None else rate


def _subordination_ratio_v3(doc: TextDoc) -> float:
    """Finite dependent clauses per 100 words (Hunt 1965): adverbial
    ("because she left"), noun ("that he thought") and relative ("which he
    urged", "the dog that barked") clauses, read from the dependency parse
    rather than from subordinating-conjunction tags (which counted "upon",
    "than", "despite" and missed every relative clause). Both counts come
    from the parser's own sentences of 3 words or more, so a heading neither
    adds words nor clauses.

    Per 100 words, not per sentence: a long sentence has room for more
    clauses, so clauses per sentence mostly restated sentence length (r 0.73
    with mean sentence length on 432 papers, 2026-12-10), a habit the
    sentence-length measures already count."""
    spacy_doc = doc.spacy_doc
    if spacy_doc is None:
        return 0.0
    sents = _sentences_v3(spacy_doc)
    if not sents:
        return 0.0
    words = sum(1 for s in sents for t in s if _is_word(t))
    clauses = sum(1 for s in sents for t in s if _is_dependent_clause(t))
    return clauses / words * 100


def clause_depths_v3(spacy_doc) -> list[int]:
    """Deepest clause nesting in each sentence: 1 for a main clause alone,
    plus one for each clause opened inside a clause on the way from a word up
    to the root ("I know [that she said [that he thought [that it
    rained]]]" is 4; a list of fruit is 1, however long)."""
    depths = []
    for sent in _sentences_v3(spacy_doc):
        deepest = 0
        for tok in sent:
            d, t = 0, tok
            while t.head.i != t.i:
                if _opens_clause(t):
                    d += 1
                t = t.head
            deepest = max(deepest, d)
        depths.append(1 + deepest)
    return depths


def _clause_depth_mean_v3(doc: TextDoc) -> float:
    """Mean over sentences of the deepest clause nesting (embedding depth of
    clauses, Hunt 1965 and Yngve 1960, on UD clausal relations, de Marneffe et
    al. 2014). The old number was the longest chain of word-to-word links,
    which a long list or a stack of adjectives drove up."""
    spacy_doc = doc.spacy_doc
    if spacy_doc is None:
        return 3.0  # neutral fallback, as before
    depths = clause_depths_v3(spacy_doc)
    if not depths:
        return 3.0
    return sum(depths) / len(depths)


# ── Public extraction function ───────────────────────────────────────────────


def extract_tier5(doc: TextDoc) -> dict[str, float]:
    return {
        "pos_bigram_entropy": pos_bigram_entropy(doc),
        "pos_trigram_entropy": pos_trigram_entropy(doc),
        "noun_verb_ratio": noun_verb_ratio(doc),
        "adjective_rate": adjective_rate(doc),
        "adverb_rate": adverb_rate(doc),
        "subordination_ratio": subordination_ratio(doc),
        "clause_depth_mean": clause_depth_mean(doc),
    }
