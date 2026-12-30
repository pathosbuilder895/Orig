"""
features/tier6.py — Tier 6: Idiosyncratic & Error Patterns

Six features capturing the most person-specific category in the
Writeprints taxonomy. Spelling errors, grammatical habits, and
formatting preferences are largely unconscious and extremely
difficult to fake consistently.

All pure Python + regex. No NLP dependencies.
"""

import math
import re
from collections import Counter

from . import feature_flags as _ff
from . import misspelt_v3 as _misspelt
from .once import once_per_paper
from .tier1 import TextDoc, one_slip
from .typed_words import bare_contractions

# ── Abbreviation dictionary (theological domain) ────────────────────────────
# Maps abbreviation → full form.  Used by abbreviation_tendency.

THEOLOGICAL_ABBREVIATIONS = {
    "nt": "new testament",
    "ot": "old testament",
    "lxx": "septuagint",
    "mt": "masoretic text",
    "bfm": "baptist faith and message",
    "cf": "compare",
    "e.g": "for example",
    "i.e": "that is",
    "et al": "and others",
    "ibid": "in the same place",
    "op cit": "in the work cited",
    "viz": "namely",
    "esp": "especially",
    "v": "verse",
    "vv": "verses",
    "ch": "chapter",
    "chs": "chapters",
    "gen": "genesis",
    "exod": "exodus",
    "lev": "leviticus",
    "num": "numbers",
    "deut": "deuteronomy",
    "isa": "isaiah",
    "jer": "jeremiah",
    "ezek": "ezekiel",
    "dan": "daniel",
    "hos": "hosea",
    "matt": "matthew",
    "rom": "romans",
    "cor": "corinthians",
    "gal": "galatians",
    "eph": "ephesians",
    "phil": "philippians",
    "col": "colossians",
    "thess": "thessalonians",
    "tim": "timothy",
    "heb": "hebrews",
    "jas": "james",
    "pet": "peter",
    "rev": "revelation",
}


# ── Citation format patterns ────────────────────────────────────────────────

CITATION_PATTERNS = {
    "apa_parenthetical": re.compile(r"\([A-Z][a-z]+,?\s+\d{4}"),  # (Smith, 2020)
    "apa_narrative": re.compile(r"[A-Z][a-z]+\s+\(\d{4}\)"),  # Smith (2020)
    "turabian_footnote": re.compile(r"\d+\.\s+[A-Z][a-z]+,\s+[A-Z]"),  # 1. Author, T
    "inline_author": re.compile(
        r"(?:as\s+)?[A-Z][a-z]+\s+(?:argues|notes|writes|states|contends|observes|claims|suggests|maintains)"
    ),
    "ibid_style": re.compile(r"\b[Ii]bid\."),
    "scripture_ref": re.compile(r"\b[1-3]?\s*[A-Z][a-z]+\s+\d+:\d+"),
}


# ── Tier 6 feature extractors ───────────────────────────────────────────────


def contraction_rate(doc: TextDoc) -> float:
    """
    Contractions per 100 words.

    Contractions (don't, it's, they're, etc.) are a strong register
    marker. Academic writers who use them do so habitually; those who
    avoid them almost never slip.
    """
    if not doc.word_count:
        return 0.0
    if _ff.text_v3():  # FEATURE_SET=3: real contractions only (see contraction_spans)
        return len(contraction_spans(doc)) / doc.word_count * 100
    # Match tokens containing an apostrophe followed by common contractions
    contraction_pattern = re.compile(r"\b\w+'(?:t|s|re|ve|ll|d|m|nt)\b", re.IGNORECASE)
    count = len(contraction_pattern.findall(doc.raw))
    return count / doc.word_count * 100


def sentence_initial_conjunction_rate(doc: TextDoc) -> float:
    """
    Sentences starting with And/But/So/Or/Yet/For/Nor per total sentences.

    A strong register marker: formal academic writing avoids this;
    casual writers do it constantly.
    """
    if not doc.sentence_count:
        return 0.0
    if _ff.text_v3():  # FEATURE_SET=3: the word used as a conjunction (see below)
        return len(_initial_conjunction_hits(doc)) / doc.sentence_count
    initial_conjunctions = {"and", "but", "so", "or", "yet", "for", "nor"}
    count = 0
    for sent in doc.sentences:
        first_match = re.match(r"\b(\w+)", sent.lstrip())
        if first_match and first_match.group(1).lower() in initial_conjunctions:
            count += 1
    return count / doc.sentence_count


#: that_which_ratio's two patterns (shared with original/evidence.py, which quotes them).
THAT_REL_RE = re.compile(r"\b\w+\s+that\s+(?:is|are|was|were|has|have|had|the|a|an|\w+s\b)")
WHICH_REL_RE = re.compile(r"\b\w+\s+which\s+")


def that_which_ratio(doc: TextDoc) -> float:
    """
    Uses of "that" vs. "which" in relative clause contexts.

    Returns that_count / (that_count + which_count).
    Near 1.0 = strongly prefers "that"; near 0.0 = strongly prefers "which".
    0.5 = balanced. This is a deeply habitual preference.
    """
    that_rel, which_rel = _that_which_counts(doc)
    total = that_rel + which_rel
    if total == 0:
        return 0.5  # neutral when neither is used
    if total < THAT_WHICH_MIN_CLAUSES_V3 and _ff.text_v3():
        return 0.5  # FEATURE_SET=3: too few relative clauses to measure
    return that_rel / total


#: Under FEATURE_SET=3, the fewest relative clauses ("that" + "which") that
#: that_which_ratio is measured on (habit audit 2026-12-10: the audited
#: paper's 100% rested on 4 places); below it the ratio is the 0.5
#: placeholder and features/opportunity.py reports it unmeasured.
THAT_WHICH_MIN_CLAUSES_V3 = 5


def _that_which_counts(doc: TextDoc) -> tuple[int, int]:
    """("that" uses, "which" uses) in relative-clause contexts.

    Shared with features/opportunity.py, which reports their sum as the
    number of chances this text gave the ratio to be measured.
    """
    if _ff.text_v3():  # FEATURE_SET=3: relative clauses only (see that_which_spans)
        that_spans, which_spans = _relative_spans(doc)
        return len(that_spans), len(which_spans)
    # Match relative clause patterns (word + that/which)
    lower = doc.clean.lower()
    that_rel = len(THAT_REL_RE.findall(lower))
    which_rel = len(WHICH_REL_RE.findall(lower))
    return that_rel, which_rel


def _citation_format_counts(doc: TextDoc) -> Counter:
    """{citation format: matches} for each format used. Shared with
    features/nothing_to_measure.py: no citation of any format means
    ``citation_style_consistency`` returns its 0.0 stand-in."""
    format_counts: Counter = Counter()
    for fmt_name, pattern in CITATION_PATTERNS.items():
        matches = len(pattern.findall(doc.raw))
        if matches > 0:
            format_counts[fmt_name] = matches
    return format_counts


def citation_style_consistency(doc: TextDoc, citation_data=None) -> float:
    """
    Entropy of citation format variants used in the text.

    Low entropy = consistent citation habit (single style).
    High entropy = mixed citation formats (or no citations).
    Returns 0.0 when no citations are found (perfectly consistent = no citations).

    Under FEATURE_SET=3: the share of citations in the writer's main format
    (``citation_format_counts``); see the note at that function.
    """
    if _ff.text_v3():
        return citation_style_share(citation_format_counts(doc, citation_data))
    format_counts = _citation_format_counts(doc)

    if len(format_counts) <= 1:
        return 0.0  # single format or none = fully consistent

    # Shannon entropy normalized by log2(num_formats)
    total = sum(format_counts.values())
    entropy = 0.0
    for count in format_counts.values():
        if count > 0:  # pragma: no branch — unreachable: format_counts only
            # ever receives entries where `matches > 0` (see the loop above
            # this function's entry into the len > 1 branch), so every
            # stored value is already positive.
            p = count / total
            entropy -= p * math.log2(p)
    max_entropy = math.log2(len(format_counts))
    return entropy / max_entropy if max_entropy > 0 else 0.0


def list_marker_preference(doc: TextDoc) -> float:
    """
    Categorical encoding of the author's default list/enumeration style.

    Returns a value encoding the dominant list marker:
      0.0 = no lists detected
      0.2 = numbered (1. 2. 3.)
      0.4 = lettered (a. b. c. or a) b) c))
      0.6 = roman (i. ii. iii.)
      0.8 = bullet (- or *)
      1.0 = inline (first, second, third / firstly, secondly)

    Under FEATURE_SET=3: the share of list items written in running text
    ("First, ... Second, ...") rather than as formatted items (1. a) - *);
    see ``list_item_counts``.
    """
    if _ff.text_v3():
        formatted, inline = list_item_counts(doc)
        return inline / (formatted + inline) if formatted + inline else 0.0
    numbered = len(re.findall(r"^\s*\d+[.)]\s", doc.raw, re.MULTILINE))
    lettered = len(re.findall(r"^\s*[a-z][.)]\s", doc.raw, re.MULTILINE))
    roman = len(re.findall(r"^\s*(?:i{1,3}|iv|vi{0,3}|ix|x)[.)]\s", doc.raw, re.MULTILINE))
    bullet = len(re.findall(r"^\s*[-*•]\s", doc.raw, re.MULTILINE))
    inline = len(
        re.findall(
            r"\b(?:first(?:ly)?|second(?:ly)?|third(?:ly)?|fourth(?:ly)?|finally)\b",
            doc.clean.lower(),
        )
    )

    counts = {
        0.2: numbered,
        0.4: lettered,
        0.6: roman,
        0.8: bullet,
        1.0: inline,
    }

    max_count = max(counts.values())
    if max_count == 0:
        return 0.0

    # Return the encoding of the most common style
    for encoding, count in sorted(counts.items()):
        if count == max_count:
            return encoding
    return 0.0  # pragma: no cover — unreachable: max_count is literally
    # max(counts.values()), so some entry in counts.items() always equals
    # it and the loop above always returns before falling through here.


def abbreviation_tendency(doc: TextDoc) -> float:
    """
    Ratio of abbreviated forms used vs. expanded forms available.

    High = author prefers abbreviations (e.g., "NT" over "New Testament").
    Low = author prefers full forms.

    Normalized against the theological abbreviation dictionary.
    """
    abbrev_used, full_used = _abbreviation_counts(doc)
    total = abbrev_used + full_used
    if total == 0:
        return 0.5  # neutral when neither form is detected
    return abbrev_used / total


def _abbreviation_counts(doc: TextDoc) -> tuple[int, int]:
    """(abbreviated forms used, full forms used). Shared with opportunity.py."""
    if _ff.text_v3():  # FEATURE_SET=3: scholarly short forms in use (see below)
        return len(abbreviation_spans(doc)), len(_full_form_spans(doc))
    lower = doc.clean.lower()
    abbrev_used = 0
    full_used = 0

    for abbrev, full_form in THEOLOGICAL_ABBREVIATIONS.items():
        # Check for abbreviation (case-insensitive word boundary)
        abbrev_count = len(re.findall(r"\b" + re.escape(abbrev) + r"\b", lower))
        # Check for full form
        full_count = lower.count(full_form)

        if abbrev_count > 0:
            abbrev_used += abbrev_count
        if full_count > 0:
            full_used += full_count

    return abbrev_used, full_used


# ── FEATURE_SET=3 rules ─────────────────────────────────────────────────────
# Used only when ``feature_flags.text_v3()`` is on; with FEATURE_SET unset, 1
# or 2 the functions above run their old code unchanged. Each rule returns
# (start, end) spans in ``TextDoc.clean`` and the extractor counts those very
# spans, so the staff evidence page (``original/evidence.py``) can quote
# exactly what was counted. Word classes come from the paper's own spaCy parse
# (``TextDoc.spacy_doc``); without spaCy each rule falls back to a narrower
# text rule that prefers missing a place to counting a wrong one.

Span = tuple[int, int]

_APOS = "['’]"

# Contractions (Biber et al. 1999, Longman Grammar §2.4.5 and §3.8.2): "not"
# contraction (n't) and verb contraction ('re 've 'll 'm 'd, and 's for is/has/
# us). A possessive 's is not a contraction, so 's counts only after a word that
# cannot take a possessive here (pronouns, there, here, wh-words, "let"). 'd
# counts only after a pronoun or wh-word, so an elided past tense ("call'd",
# "belov'd") is not counted. Proclitic 'tis / 'twas count.
_S_HOSTS = (
    "it|he|she|that|this|there|here|what|who|where|when|why|how|let|"
    "somebody|someone|nobody|everyone|everybody|something|nothing|everything"
)
_D_HOSTS = "i|you|he|she|it|we|they|who|that|there|what|where|how|why"
_CONTRACTION_RE = re.compile(
    r"\b\w+n" + _APOS + r"t\b"  # don't, can't, won't, isn't
    r"|\b\w+" + _APOS + r"(?:re|ve|ll|m)\b"  # they're, I've, we'll, I'm
    r"|\b(?:" + _D_HOSTS + r")" + _APOS + r"d\b"  # I'd, they'd (not call'd)
    r"|\b(?:" + _S_HOSTS + r")" + _APOS + r"s\b"  # it's, that's, let's (not God's)
    r"|(?<!\w)" + _APOS + r"t(?:is|was|were|will|would)\b",  # 'tis, 'twas
    re.IGNORECASE,
)


#: "The vote should coun't more": a slip for "count", since no n't form can
#: follow a modal verb.
_NOT_A_CONTRACTION = re.compile(
    r"\b(?:should|would|could|will|can|must|might)[ \t]+"
    # "If you can don't text and drive": a real one, the comma is missing
    r"(?!not\b|(?:do|does|did|is|are|was|were|has|have|had|would|could|should|must|might|need|ca|wo|ai)n)"
    r"\w+n['\u2019]t$",
    re.IGNORECASE,
)


def contraction_spans(doc: TextDoc) -> list[Span]:
    """Contractions in ``doc.clean`` (FEATURE_SET=3). Straight or curly
    apostrophe alike, or none ("dont", "thats"); possessives never."""
    typed = {
        m.start(): m.span()
        for m in _CONTRACTION_RE.finditer(doc.clean)
        if not _NOT_A_CONTRACTION.search(doc.clean, max(0, m.start() - 12), m.end())
    }
    for c in bare_contractions(doc.clean):
        typed.setdefault(c.start, (c.start, c.end))
    return sorted(typed.values())


# Sentence-initial conjunctions (Biber et al. 1999 §2.4.7 and §8.4, coordinators;
# Halliday & Hasan 1976 ch. 5, conjunctive relations across sentences). The
# opening word must be used as a conjunction:
# * "For" joins a clause only when a clause follows it: a subject and then a
#   finite verb ("For he is our peace", "For the Lord is good"), or a
#   subordinator ("For if ...", "For as ..."). "For the preacher, ...",
#   "For several days the trains ..." and "For this reason we ..." are
#   prepositions and do not count.
# * "So" does not count as a degree word ("So great was the shock", "So far
#   as ...", "So much ...").
# * Opening quotation marks and brackets are skipped before reading the word.
_INITIAL_CONJ_V3 = frozenset({"and", "but", "so", "or", "yet", "nor", "for"})
_LEAD = re.compile("[\\s\"'“‘(\\[*_]*")
_FIRST_WORD = re.compile(r"[A-Za-z]+")
_SUBORDINATORS = frozenset(
    {"if", "as", "though", "although", "when", "whereas", "since", "while", "because",
     "unless", "whether", "after", "before", "until"}
)  # fmt: skip
_SUBJECT_PRONOUNS = frozenset({"i", "we", "he", "she", "they"})
_FINITE_TAGS = frozenset({"VBD", "VBZ", "VBP", "MD"})
_FINITE_WORDS = frozenset(
    {"is", "are", "was", "were", "am", "has", "have", "had", "do", "does", "did", "will",
     "would", "shall", "should", "can", "could", "may", "might", "must"}
)  # fmt: skip
_DEGREE_AFTER_SO = frozenset(
    {"far", "much", "many", "long", "few", "little", "too", "very", "often", "great",
     "soon", "well"}
)  # fmt: skip
_CLAUSE_AFTER_SO = frozenset(
    {"i", "we", "you", "he", "she", "it", "they", "there", "this", "that", "these", "those",
     "the", "a", "an", "what", "if", "when", "then", "let", "now", "our", "my", "his", "her",
     "their", "your", "its", "in"}
)  # fmt: skip


def _sentence_clean_spans(doc: TextDoc) -> list[Span | None]:
    """Each engine sentence's span in ``doc.clean`` (None if it cannot be
    found), found in order as ``original/evidence.py`` finds them."""
    out: list[Span | None] = []
    cursor = 0
    for sentence in doc.sentences:
        i = doc.clean.find(sentence, cursor)
        if i == -1:
            out.append(None)
            continue
        out.append((i, i + len(sentence)))
        cursor = i + len(sentence)
    return out


def _tokens_from(tokens_by_idx: dict, sp, start: int, end: int) -> list:
    """spaCy tokens of ``doc.clean[start:end]`` (empty without spaCy)."""
    if sp is None:
        return []
    first = tokens_by_idx.get(start)
    if first is None:
        return []
    out = []
    for t in sp[first.i :]:
        if t.idx >= end:
            break
        out.append(t)
    return out


def _for_joins_clause(words: list[str], toks: list) -> bool:
    """Whether "For" (``words[0]``) opens a clause, so is a conjunction."""
    nxt = words[1] if len(words) > 1 else ""
    if nxt in _SUBORDINATORS or nxt in _SUBJECT_PRONOUNS:
        return True
    if nxt in {"it", "you", "there", "this", "that"} and len(words) > 2:
        if words[2] in _FINITE_WORDS:
            return True
    if len(toks) < 3:
        return False
    # spaCy: "For" + one noun phrase (its subject) + adverbs + a finite verb.
    # A second noun phrase before the verb ("For this reason we pray") means
    # the first was the object of the preposition "For".
    starts = {"DT", "PDT", "PRP$", "CD", "JJ", "JJR", "JJS"}
    heads = {"NN", "NNS", "NNP", "NNPS", "PRP", "EX", "CD"}
    k = 1
    seen_noun = False
    while k < len(toks):
        t = toks[k]
        if not seen_noun and (t.tag_ in starts or t.tag_ in heads or t.tag_ == "HYPH"):
            seen_noun = t.tag_ in heads
            k += 1
        elif seen_noun and t.tag_ in {"NN", "NNS", "NNP", "NNPS", "POS", "HYPH"}:
            k += 1  # compound noun or possessive: "the church's doctrine"
        elif seen_noun and t.lower_ == "of":
            seen_noun = False  # "the wages of sin": a second noun phrase follows
            k += 1
        else:
            break
    if not seen_noun and not (k == 2 and toks[1].tag_ == "DT"):  # "For all have"
        return False
    while k < len(toks) and toks[k].tag_ == "RB":
        k += 1
    return k < len(toks) and toks[k].tag_ in _FINITE_TAGS


def _so_joins_clause(words: list[str], toks: list) -> bool:
    nxt = words[1] if len(words) > 1 else ""
    if nxt in _DEGREE_AFTER_SO:
        return False
    if len(toks) > 1:  # spaCy: a following adjective or adverb is a degree "so"
        t = toks[1]
        if t.is_punct:
            return True
        return not (t.pos_ in {"ADJ", "ADV"} and t.lower_ not in {"then", "now"})
    return nxt == "" or nxt in _CLAUSE_AFTER_SO


def _initial_conjunction_hits(doc: TextDoc) -> list[Span | None]:
    """One entry per sentence that opens with a conjunction used as one: its
    span in ``doc.clean``, or None when the sentence could not be found there."""
    sp = doc.spacy_doc
    by_idx = {t.idx: t for t in sp} if sp is not None else {}
    hits: list[Span | None] = []
    for sentence, span in zip(doc.sentences, _sentence_clean_spans(doc), strict=True):
        lead = _LEAD.match(sentence).end()
        m = _FIRST_WORD.match(sentence, lead)
        if not m or m.group(0).lower() not in _INITIAL_CONJ_V3:
            continue
        word = m.group(0).lower()
        if word in {"for", "so"}:
            rest = sentence[m.start() :]
            words = [w.lower() for w in re.findall(r"[A-Za-z]+|[,;:]", rest[:200])]
            toks = []
            if span is not None:
                a = span[0] + m.start()
                toks = _tokens_from(by_idx, sp, a, span[1])
            joins = _for_joins_clause if word == "for" else _so_joins_clause
            if not joins(words, toks):
                continue
        hits.append(span)
    return hits


def sentence_initial_conjunction_spans(doc: TextDoc) -> list[Span] | None:
    """Spans (in ``doc.clean``) of the sentences counted by
    ``sentence_initial_conjunction_rate`` under FEATURE_SET=3, or None if a
    counted sentence could not be found in the text (then nothing is placed)."""
    hits = _initial_conjunction_hits(doc)
    return None if any(h is None for h in hits) else hits  # type: ignore[return-value]


# that / which (Biber et al. 1999 §8.2-8.3, relative clauses; Quirk et al. 1985
# §17.15): only a relative pronoun opening a restrictive relative clause, the
# one place a writer chooses between "that" and "which". Not counted: "that"
# opening a content clause ("said that the ..."), "so that", demonstrative
# "that"; "which" after a preposition ("in which", where "that" is impossible),
# "which" after a comma or dash (a non-restrictive clause, where "that" is not
# used) and interrogative "which". Needs spaCy (tag WDT, the Penn tag for a
# wh-determiner / relative pronoun); without it nothing is counted, so the
# ratio stays at its neutral 0.5 rather than measuring complement clauses.
_MARKER_DEPS = frozenset({"mark", "det", "advcl", "prep"})
#: Nouns that take a that-clause as their content (Biber et al. 1999 §8.13,
#: noun complement clauses): "the hope that he would come" is not a relative
#: clause. A "that" after one of them counts only as the clause's subject
#: ("the hope that sustains us").
_CONTENT_CLAUSE_NOUNS = frozenset(
    {"fact", "idea", "belief", "hope", "possibility", "assumption", "conclusion", "claim",
     "evidence", "view", "sense", "doubt", "notion", "thought", "feeling", "suggestion",
     "argument", "conviction", "knowledge", "news", "prayer", "wish", "stipulation",
     "condition", "requirement", "promise", "assurance", "certainty", "proof", "sign",
     "report", "rumor", "rumour", "insistence", "principle", "recognition", "realization",
     "realisation", "understanding", "expectation", "fear", "danger", "chance", "likelihood",
     "probability", "supposition", "theory", "impression", "opinion", "statement",
     "confidence", "consciousness", "awareness", "demand", "proposal", "recommendation",
     "assertion", "contention", "presumption", "premise", "teaching", "doctrine", "truth",
     "joy", "faith", "trust", "reminder", "warning", "message", "point", "question",
     "observation", "admission", "concern", "decision", "rule", "law", "provision",
     "hypothesis", "presupposition", "postulate", "inference", "implication",
     "intimation", "foreboding", "persuasion", "presentiment"}
)  # fmt: skip
_NONRESTRICTIVE_BEFORE = re.compile("[,;:(\\u2014\\u2013-]\\s*$")


#: Forms of "be" that open an it-cleft ("It is the diagnosis that ...").
_BE_FORMS = frozenset(
    {"is", "was", "are", "were", "be", "been", "being", "am", "'s", "\u2019s", "tis", "'tis",
     "\u2019tis"}
)  # fmt: skip


#: A focus that reads as an ordinary predicate noun: "It is a book that I
#: love", "It was something that I must not expect again".
_INDEFINITE = frozenset(
    {"a", "an", "some", "any", "something", "anything", "everything", "one", "someone",
     "anyone", "somebody", "anybody"}
)  # fmt: skip
#: Objects and complements; a verb that has one has no object gap left.
_OBJECT_DEPS = frozenset({"dobj", "ccomp", "xcomp", "attr", "acomp", "oprd"})


def _other_subject(t) -> bool:
    """The clause verb above ``t`` has a subject that is not ``t`` (a
    reflexive, "a government that must itself depend", is not a subject)."""
    return any(
        c.i != t.i
        and c.dep_ in {"nsubj", "nsubjpass", "expl"}
        and not c.lower_.endswith(("self", "selves"))
        for c in t.head.children
    )


def _is_it_cleft(focus, t) -> bool:
    """``focus`` (the word the parser hung the clause on) is the focus of an
    it-cleft (Biber et al. 1999 §11.4; Quirk et al. 1985 §18.25): it stands
    directly before "that"/"which" and is the complement of "be" whose
    subject is "it", on its own ("It is the diagnosis that makes ...") or
    inside a phrase ("It was at the Jordan that ...", "It was not for nothing
    that ..."). The "that" then opens the cleft's second part, not a relative
    clause on the noun. An indefinite focus ("It was some unique infliction
    that they must bear", "It was something that I must not expect again")
    or a superlative one ("It is the best expedient which can be devised")
    reads as an ordinary relative clause and is kept."""
    if focus.i != t.i - 1:
        return False
    if (
        focus.lower_ in _INDEFINITE
        or focus.tag_ == "JJS"
        or any(c.lower_ in _INDEFINITE or c.tag_ == "JJS" for c in focus.children)
    ):
        return False
    up = focus.head if focus.dep_ == "pobj" else focus  # the preposition
    if up.dep_ not in {"attr", "prep", "npadvmod", "advmod", "acomp"}:
        return False
    be = up.head
    return be.lower_ in _BE_FORMS and any(
        c.dep_ in {"nsubj", "expl"} and c.lower_ in {"it", "'t", "\u2019t"} for c in be.children
    )


def _not_a_relative_pronoun(sp, t, relcl) -> bool:
    """The parser's "relative clause" is another construction (Biber et al.
    1999 ch. 8 counts only relative pronouns):
      - demonstrative "that" before "which"/"who" ("that which makes the
        angels humble"); and "which" after it, since "that that" is impossible
        there, so the writer had no choice;
      - demonstrative subject of an exclamation, whose verb's object is the
        fronted noun ("what a difference that makes", "A lot of good that
        would have done!"): the noun carries "what"/"how", or it is the
        sentence's root, the sentence ends "!", and "that" is the subject of a
        verb with no object of its own;
      - an it-cleft (``_is_it_cleft``);
      - a content clause: the clause already has its own subject, so "that"
        fills no gap ("their purpose that, in such cases, men may be held";
        ``_fills_no_gap``)."""
    nxt = sp[t.i + 1] if t.i + 1 < len(sp) else None
    if t.lower_ == "that" and nxt is not None and nxt.lower_ in {"which", "who", "whom"}:
        return True
    if t.lower_ == "which" and sp[t.i - 1].lower_ == "that":
        return True
    noun = relcl.head
    if any(c.lower_ in {"what", "how"} for c in noun.children):
        return True
    if (
        noun.dep_ == "ROOT"
        and t.dep_ == "nsubj"
        and not any(c.dep_ in _OBJECT_DEPS for c in t.head.children)
        and noun.sent.text.rstrip(" \"'\u201d\u2019)").endswith("!")
    ):
        return True
    if _is_it_cleft(noun, t) or _closes_it_cleft_focus(t, relcl):
        return True
    if _no_gap_role(t, relcl) or _result_clause(t, relcl):
        return True
    return _fills_no_gap(t)


#: Nouns a relative "that" may follow as a relative adverb, standing for
#: "when", "where", "why" or "how" ("the day that he died", "the way that
#: she spoke"): Biber et al. 1999 §8.7 and Quirk et al. 1985 §17.15 limit
#: this use to nouns of time, place, reason and manner.
_ADVERBIAL_RELATIVE_NOUNS = frozenset(
    {"time", "times", "day", "days", "night", "nights", "morning", "evening", "week",
     "weeks", "month", "months", "year", "years", "hour", "hours", "minute", "minutes",
     "moment", "moments", "instant", "age", "ages", "era", "period", "season", "date",
     "century", "occasion", "while", "place", "places", "spot", "way", "ways", "manner",
     "reason", "reasons", "extent", "degree"}
)  # fmt: skip


def _closes_it_cleft_focus(t, relcl) -> bool:
    """``t`` opens the second part of an it-cleft whose focus is a longer
    phrase than one word ("Is it the glitter of gems that allures the eye?",
    "it is in a great measure the opposition of the other that keeps each",
    "it is only the virtue of those who exercise them that pleases"): Biber
    et al. 1999 §11.4 and Quirk et al. 1985 §18.25, "it" + "be" + focus +
    that-clause. The parser then hangs the clause on the last noun of the
    focus, so ``_is_it_cleft`` (which reads the word before "that") does not
    see the cleft. Here the focus is the complement of "be" whose subject is
    "it", the word before "that" belongs to it, and nothing of the focus
    follows the that-clause. An indefinite or superlative focus, or an
    indefinite noun right before the clause ("It is the difference between
    a gospel that saves and a gospel that enslaves"), reads as an ordinary
    relative clause and is kept, as in ``_is_it_cleft``."""
    focus = relcl.head
    # Up from the noun the clause hangs on, through the focus phrase only
    # ("of"-phrases, coordination, apposition), never through a verb.
    while focus.dep_ in {"pobj", "prep", "conj", "appos"} and focus.head.i != focus.i:
        focus = focus.head
    be = focus.head
    if focus.dep_ not in {"attr", "prep", "npadvmod", "advmod"} or be.i == focus.i:
        return False
    if be.lower_ not in _BE_FORMS or not any(
        c.dep_ in {"nsubj", "expl"} and c.lower_ in {"it", "'t", "\u2019t"} for c in be.children
    ):
        return False
    if focus.dep_ == "prep" and t.dep_ in {"nsubj", "nsubjpass"}:
        # After a phrase focus ("It was from the love of God that ...") the
        # cleft's clause is complete, so "that" as a subject is a relative
        # pronoun on the noun ("the love of God that saw no excellency").
        return False
    span = {x.i for x in focus.subtree}
    clause = {x.i for x in t.head.subtree}
    if focus.i > t.i or (t.i - 1) not in span:
        return False
    if any(i > t.i and i not in clause for i in span):
        return False  # the focus goes on after the clause: a relative inside it
    for word in (focus, relcl.head):
        if word.lower_ in _INDEFINITE or word.tag_ == "JJS":
            return False
        if any(c.lower_ in _INDEFINITE or c.tag_ == "JJS" for c in word.children):
            return False
    return True


def _no_gap_role(t, relcl) -> bool:
    """The parser gave "that" no role a relative pronoun can fill in its
    clause, and the clause has a subject of its own, so "that" is a
    conjunction (Quirk et al. 1985 §17.15: a relative pronoun is subject,
    object, complement or prepositional object of its clause; Biber et al.
    1999 §8.2):
      - "object" of a word that is no preposition ("the word that thou
        mayest appear more learned": purpose "that", in order that);
      - an adverb of its clause after a noun that is not one of time, place,
        reason or manner (``_ADVERBIAL_RELATIVE_NOUNS``), where "that" cannot
        stand for "when"/"where"/"why"/"how" ("what is man that Thou art
        mindful of him"; "the day that he died" is kept)."""
    if t.dep_ == "pobj":
        if t.head.pos_ == "ADP" or t.head.tag_ in {"IN", "RP", "TO"}:
            return False  # a stranded preposition ("this earth that I tread upon")
        if any(
            x.tag_ in {"IN", "RP"} and not any(c.dep_ in {"pobj", "pcomp"} for c in x.children)
            for x in relcl.children
            if x.i > t.i
        ):
            return False  # "the first thing that they were seeking after"
        return any(c.i != t.i and c.dep_ in {"nsubj", "nsubjpass", "expl"} for c in relcl.children)
    if t.dep_ in {"advmod", "npadvmod"}:
        return relcl.head.lower_ not in _ADVERBIAL_RELATIVE_NOUNS
    return False


def _result_clause(t, relcl) -> bool:
    """A result clause after "so ... " or "such ...", not a relative clause
    (Quirk et al. 1985 §15.50; Biber et al. 1999 §10.2.6): "one of so happy a
    character that God and man alike agree in their judgments about him",
    "such a storm that we stayed indoors". The noun carries "so" (on its
    adjective) or "such", the clause has a subject of its own and "that" is
    not it ("so great a cause that moves us" stays a relative clause)."""
    if t.dep_ in {"nsubj", "nsubjpass"}:
        return False
    noun = relcl.head
    marked = any(c.lower_ == "such" for c in noun.children) or any(
        c.dep_ == "amod" and any(g.lower_ == "so" for g in c.children) for c in noun.children
    )
    if not marked:
        return False
    return any(c.i != t.i and c.dep_ in {"nsubj", "nsubjpass", "expl"} for c in relcl.children)


def _fills_no_gap(t) -> bool:
    """A content clause, not a relative one: the clause verb already has its
    own subject and either its own object or complement, or is passive (no
    object slot), so "that"/"which" has no role to fill ("their purpose that,
    in such cases, men may be held"). An object relative whose pronoun the
    parser labelled a subject ("not one which she enjoyed") keeps its object
    gap and is still counted."""
    if t.dep_ in {"dobj", "pobj", "dative"} or not _other_subject(t):
        return False
    verb = t.head
    return any(
        c.i != t.i and (c.dep_ in _OBJECT_DEPS or c.dep_ in {"auxpass", "nsubjpass"})
        for c in verb.children
    )


def _gap_at_the_end(t) -> bool:
    """ "a slide that nobody has time to use": the parser takes "that" for a
    clause marker, but the clause's last verb, an infinitive, has no object,
    so the noun before "that" is its object and "that" is a relative."""
    clause = t.head
    if t.tag_ != "IN" or t.dep_ != "mark" or clause.dep_ != "acl":
        return False
    noun = clause.head
    if (
        noun.i + 1 != t.i
        or noun.pos_ != "NOUN"
        or noun.lower_ in _CONTENT_CLAUSE_NOUNS | _ADVERBIAL_RELATIVE_NOUNS
    ):
        return False
    last = max((x for x in clause.subtree if not x.is_punct), key=lambda x: x.i)
    return (
        last.tag_ == "VB"
        and any(c.tag_ == "TO" for c in last.children)
        and not any(c.dep_ in _OBJECT_DEPS for c in last.children)
    )


def _object_that(t) -> bool:
    """ "a clue in it that the cousins missed": the parser sees the relative
    clause but calls "that" its marker. The clause has a subject and no
    object, and the noun is not one that takes a content clause ("the idea
    that ...")."""
    clause = t.head
    if t.dep_ != "mark" or clause.dep_ != "relcl" or clause.tag_ not in {"VBD", "VBZ", "VBP"}:
        return False
    if clause.head.lower_ in _CONTENT_CLAUSE_NOUNS | _ADVERBIAL_RELATIVE_NOUNS:
        return False
    after = [c for c in clause.children if c.i > clause.i and not c.is_punct]
    return _other_subject(t) and not after


def _that_when(t) -> bool:
    """ "the only day that many families can go": "that" stands for "on
    which" (Quirk et al. 1985, 17.18), and the parser calls it an adverb. The
    noun must be a time, place or way, right before it, in a relative clause."""
    return (
        t.i > 0
        and t.dep_ in {"advmod", "npadvmod"}
        and t.head.dep_ == "relcl"
        and t.head.head.i == t.i - 1
        and t.head.head.lower_ in _ADVERBIAL_RELATIVE_NOUNS
        and _other_subject(t)
    )


#: "something that you are good at": nothing else but a relative clause can
#: follow these, whatever is broken inside it. ("Someone" is left out: "tell
#: someone that it is late".)
_ONLY_RELATIVE_AFTER = frozenset({"something", "anything", "everything", "nothing"})
#: Verbs that take no object, so a clause ending in one has no gap for "that".
_NO_OBJECT_VERBS = frozenset(
    """
    appear appeared appears arrive arrived arrives come comes came die died dies exist existed
    exists go goes happen happened happens lie lies matter matters occur occurred occurs work
    worked works
    """.split()
)


#: Verbs with a person told and then the thing told.
_TELLING_VERBS = frozenset(
    """
    tell tells told telling show shows showed shown showing teach teaches taught teaching
    remind reminds reminded reminding inform informs informed informing convince convinces
    convinced convincing warn warns warned warning persuade persuaded assure assures assured
    notify notifies notified let lets promise promises promised promising guarantee guarantees
    guaranteed text texted bet
    """.split()
)


def _forms(noun: str) -> set[str]:
    return {noun, noun.removesuffix("s"), noun.removesuffix("ies") + "y"}


def _that_on_broken_parse(t, sp) -> bool:
    """A relative "that" the tagger took for a conjunction, or whose clause the
    writer's own slips broke. Each case needs the noun it describes straight
    before it and a subject of its own after it:

    - the parse gives "that" the place of the clause's object ("a trait that
      they choose", "the area that they are in") though it calls it a
      conjunction, and the noun takes no content clause;
    - the clause ends in its verb, with no object ("a side that the driver can
      not see");
    - "a goal that we can't reach it": the object said twice, once by "that";
    - after "reason", "way", "time" and the like ("another reason that you
      should join": Quirk et al. 1985, 17.18), and after "something"."""
    if t.i == 0 or t.i + 1 >= len(sp) or t.is_sent_start:
        return False
    noun, clause = sp[t.i - 1], t.head
    if t.dep_ in {"det", "expl"} or clause.i <= t.i or clause.pos_ not in {"VERB", "AUX"}:
        return False
    subject = next(
        (c for c in clause.children if c.dep_ in {"nsubj", "nsubjpass", "expl"} and c.i != t.i),
        None,
    )
    if subject is None or not t.i < subject.i < clause.i:
        return False
    if noun.head.lower_ in _TELLING_VERBS and noun.i > noun.head.i:
        return False  # "tell the readers that you can switch": what they are told
    if noun.lower_ in _ONLY_RELATIVE_AFTER:
        return t.i < 2 or sp[t.i - 2].lower_ != "for"  # not "it was not for nothing that"
    if noun.tag_ not in {"NN", "NNS"} or _forms(noun.lower_) & _CONTENT_CLAUSE_NOUNS:
        return False
    if any(c.lower_ in {"so", "such"} for c in noun.children):
        return False  # "in such a way that ...": a result
    if clause.dep_ in {"relcl", "acl"} and clause.head.i == noun.i:
        if noun.lower_ in _ADVERBIAL_RELATIVE_NOUNS:
            return True
    after = [c for c in clause.children if c.i > clause.i and not c.is_punct]
    objects = [c for c in after if c.dep_ in _OBJECT_DEPS]
    if t.dep_ in {"dobj", "pobj"} and t.tag_ == "IN":
        return not objects
    if clause.dep_ != "relcl" or clause.head.i != noun.i:
        return False
    if t.tag_ == "WDT" and [c.lower_ for c in objects] in (["it"], ["them"]):
        return True
    return (
        t.dep_ == "mark"
        and not after
        and clause.pos_ == "VERB"
        and clause.lower_ not in _NO_OBJECT_VERBS
        and any(c.dep_ in {"aux", "auxpass"} for c in clause.children)
        and not any(c.dep_ in {"auxpass", "nsubjpass"} for c in clause.children)
    )


#: "that is why", "that's how": "that" points back, whatever noun stands before.
_POINTS_BACK = frozenset("why how because when where what who if the all".split())
#: "something happened that was funny": the noun is the subject of these.
_HAPPENED = frozenset("happen happens happened occur occurs occured occurred come came".split())
#: "the evidence that they came up with": the preposition a relative leaves behind.
_LEFT_BEHIND = frozenset("about at by for from in into of on to upon with".split())
#: "the idea that we should move on": the little word belongs to the verb.
_VERB_ON = frozenset(
    """
    carry carries carried carrying come comes came coming fit fits get gets got getting give gives
    gave go goes went going gone hold holds held keep keeps kept live lives lived move moves moved
    moving pass passes passed passing
    """.split()
)


def _names_a_thing(tok) -> bool:
    """A noun, or "something" and the like, misspelled or not."""
    if tok.tag_ in {"NN", "NNS"}:
        return True
    word = tok.lower_
    return word in _ONLY_RELATIVE_AFTER or (
        not _misspelt.is_known(word) and any(one_slip(word, w) for w in _ONLY_RELATIVE_AFTER)
    )


def _result_or_cleft(t, sp) -> bool:
    """ "one of so happy a crew that all agree", "so caught up in work that we
    forget", "such a storm that we stayed", "it was not for nothing that he
    left": not "so many things that I like", where "so" only counts them."""
    if sp[t.i - 1].lower_ == "nothing" and t.i > 1 and sp[t.i - 2].lower_ == "for":
        return True
    first = t.i
    while first > max(0, t.i - 7) and not sp[first].is_sent_start:
        first -= 1
    return any(
        sp[k].lower_ == "such"
        or (
            sp[k].lower_ == "so"
            and sp[k + 1].tag_[:2] in {"JJ", "RB", "VB"}
            and sp[k + 1].lower_ not in {"many", "much", "few", "little"}
        )
        for k in range(first, t.i)
    )


#: "if you use your phone that will cause problems": what the clause opens with.
_OPENS_CONDITION = frozenset("if when whenever once".split())


def _that_is_the_fact(clause, noun) -> bool:
    """ "I told my mom that would be fun", "if you use your phone that will cause
    problems": "that" is a pronoun for what was told or for the whole clause
    before, though a noun happens to stand in front of it."""
    verb = noun.head
    if verb.pos_ not in {"VERB", "AUX"} or verb.i > noun.i or noun.tag_ not in {"NN", "NNS"}:
        return False
    if verb.lower_ in _TELLING_VERBS:
        # "it shows a design that could work": there the noun is what is shown
        return verb.lower_[:4] != "show" or any(c.dep_ == "poss" for c in noun.children)
    if clause.dep_ != "ccomp" or noun.lower_ in _ONLY_RELATIVE_AFTER:
        return False
    return any(c.lower_ in _OPENS_CONDITION and c.i < verb.i for c in verb.children)


def _that_as_subject(t, sp) -> bool:
    """ "It stopped the split that tore the town apart": "that" is the subject of
    the verb straight after it and describes the noun straight before it, but the
    parse hangs its clause on an earlier verb ("the split" and all). Also
    "something happened that was funny", where one verb stands between."""
    if t.i == 0 or t.i + 1 >= len(sp) or t.is_sent_start:
        return False
    clause, noun, verb = t.head, sp[t.i - 1], sp[t.i + 1]
    if (
        t.dep_ not in {"nsubj", "nsubjpass"}
        or clause.i <= t.i
        or clause.pos_
        not in {
            "VERB",
            "AUX",
        }
    ):
        return False
    if verb.i != clause.i and verb.head.i != clause.i:
        return False
    if noun.tag_ in {"VBD", "VBZ", "VBP", "VBN"} and noun.lower_ in _HAPPENED:
        things = [c for c in noun.children if c.dep_ == "nsubj" and c.i < noun.i]
        return t.tag_ == "WDT" and any(
            _names_a_thing(c) and c.lower_ not in {"what", "it"} for c in things
        )
    if not _names_a_thing(noun) or noun.lower_ in {"self", "selves"}:
        return False
    if _forms(noun.lower_) & _CONTENT_CLAUSE_NOUNS:
        return False  # "a high chance that could be a hill": that it could
    if clause.dep_ == "relcl" and clause.head.i == noun.i:
        return t.tag_ == "IN" and verb.pos_ in {"VERB", "AUX"}  # "problems that blocking us"
    if t.tag_ != "WDT" or clause.dep_ not in {"acl", "ccomp"} or clause.head.i > t.i:
        return False
    if noun.tag_ == "NN" and (verb.tag_ == "VBP" or verb.lower_ in {"'s", "\u2019s"}):
        return False  # "at the point that need ...": they need; "my home that's a dream"
    if t.i > 1 and sp[t.i - 2].tag_ == "PRP":
        return False  # "i thing that will be slow": I think
    if _that_is_the_fact(clause, noun):
        return False
    return verb.tag_ in {"VBD", "VBZ", "VBP", "MD"} and not any(
        w.lower_ in _POINTS_BACK for w in sp[t.i + 2 : t.i + 3]
    )


def _that_as_object(t, sp) -> bool:
    """ "goals that we would like to reach", "somthing that you like": the parse
    makes "that" the object of a verb after it, but calls it a conjunction or
    hangs the clause on an earlier verb."""
    if t.i == 0 or t.is_sent_start or t.dep_ != "dobj" or t.head.i <= t.i:
        return False
    noun, clause = sp[t.i - 1], t.head
    if not _names_a_thing(noun) or _forms(noun.lower_) & _CONTENT_CLAUSE_NOUNS:
        return False
    if _result_or_cleft(t, sp):
        return False
    if noun.head.lower_ in _TELLING_VERBS and noun.i > noun.head.i:
        return False
    if any(c.i > clause.i and c.dep_ in _OBJECT_DEPS for c in clause.children):
        return False
    while clause.dep_ == "xcomp" and clause.head.i > t.i:
        clause = clause.head
    return any(c.dep_ in {"nsubj", "nsubjpass"} and t.i < c.i < clause.i for c in clause.children)


def _that_left_a_preposition(t, sp) -> bool:
    """ "the evidence that they came up with": the clause closes on a preposition
    whose object is "that", so it describes the noun even after a noun that can
    take a content clause."""
    if t.i == 0 or t.is_sent_start or t.dep_ in {"det", "nsubj", "nsubjpass"}:
        return False
    noun, clause = sp[t.i - 1], t.head
    if t.dep_ == "pobj":
        while clause.i > t.i and clause.pos_ not in {"VERB", "AUX"} and clause.head.i != clause.i:
            clause = clause.head
    if not _names_a_thing(noun) or clause.i <= t.i or clause.dep_ not in {"acl", "relcl"}:
        return False
    if clause.head.i != noun.i or _result_or_cleft(t, sp):
        return False
    if not any(c.dep_ in {"nsubj", "nsubjpass"} and t.i < c.i < clause.i for c in clause.children):
        return False
    last = next((x for x in sp[clause.i + 1 :] if x.is_punct or x.is_space), None)
    left = sp[(last.i if last is not None else len(sp)) - 1]
    if left.lower_ not in _LEFT_BEHIND or left.tag_ not in {"IN", "TO"}:
        return False
    if left.lower_ in {"on", "in", "by"} and left.head.lower_ in _VERB_ON:
        return False
    if any(c.dep_ in {"pobj", "pcomp"} and c.i > left.i for c in left.children):
        return False
    return left.i - clause.i <= 4


@once_per_paper
def _relative_spans(doc: TextDoc) -> tuple[list[Span], list[Span]]:
    sp = doc.spacy_doc
    if sp is None:
        return [], []
    text = doc.clean
    that_spans: list[Span] = []
    which_spans: list[Span] = []
    for t in sp:
        low = t.lower_
        if low not in {"that", "which"} or t.tag_ != "WDT":
            if low == "that" and (
                _gap_at_the_end(t)
                or _that_when(t)
                or _object_that(t)
                or _that_on_broken_parse(t, sp)
                or _that_as_subject(t, sp)
                or _that_as_object(t, sp)
                or _that_left_a_preposition(t, sp)
            ):
                that_spans.append((t.idx, t.idx + len(t.text)))
            continue
        if t.i == 0 or t.is_sent_start:
            continue
        prev = sp[t.i - 1]
        if low == "that" and t.head.tag_ == "JJ" and t.head.i == t.i + 1:
            continue  # "to hide something that big"
        if low == "that" and t.i + 2 < len(sp) and sp[t.i + 1].lower_ == "is":
            if sp[t.i + 2].lower_ in {"why", "how", "because"}:
                continue  # "The roads were icy that is why ..."
        if low == "that" and (
            _that_on_broken_parse(t, sp)
            or _that_as_subject(t, sp)
            or _that_as_object(t, sp)
            or _that_left_a_preposition(t, sp)
        ):
            that_spans.append((t.idx, t.idx + len(t.text)))
            continue
        if prev.tag_ in {"IN", "TO"} or prev.pos_ == "ADP":
            continue  # "in which", "of that"
        if prev.lower_ in {"so", "such", "now", "except", "provided", "given"}:
            continue  # "so that", conjunctions
        # The clause must be a relative clause on a noun (its verb is a relcl)
        # in which "that"/"which" fills a gap: a subject or object role, never
        # the clause marker a content clause has.
        relcl = next((a for a in t.ancestors if a.dep_ == "relcl"), None)
        if relcl is None or t.dep_ in _MARKER_DEPS:
            continue
        if t.dep_ not in {"nsubj", "nsubjpass"}:
            noun = relcl.head.lower_  # tier5's pipeline has no lemmatizer
            singular = {noun, noun.removesuffix("s"), noun.removesuffix("ies") + "y"}
            if singular & _CONTENT_CLAUSE_NOUNS:
                continue  # "the prayer that God might use ...": a content clause
            if any(c.i != t.i and c.dep_ in {"dobj", "ccomp"} for c in t.head.children):
                continue  # no gap left for "that" to fill (a cleft or content clause)
        if _not_a_relative_pronoun(sp, t, relcl):
            continue
        if low == "which":
            if _NONRESTRICTIVE_BEFORE.search(text[max(0, t.idx - 3) : t.idx]):
                continue
            which_spans.append((t.idx, t.idx + len(t.text)))
        else:
            that_spans.append((t.idx, t.idx + len(t.text)))
    return that_spans, which_spans


def that_which_spans(doc: TextDoc) -> list[Span]:
    """Relative "that" spans in ``doc.clean`` (FEATURE_SET=3), the places
    ``that_which_ratio`` counts against relative "which"."""
    return _relative_spans(doc)[0]


# Abbreviations (FEATURE_SET=3). The habit is the short form of a scholarly or
# theological term: Latin reference words (cf., viz., e.g., i.e.), citation
# words before a number (ch. 3, v. 16, vv. 3-5), NT / OT / LXX / MT / BFM, and
# Bible book names cited with a chapter (Rom. 5:1, 1 Cor 13) as the SBL
# Handbook of Style (2nd ed. 2014, §8.3) abbreviates them. A title ("Col.
# Lloyd", "Rev. Smith"), a Roman numeral heading ("V."), a pet's name ("Tim")
# or an ordinary word ("col", "pet") is not one. Full forms are counted as
# whole words and only where the short form could stand in their place.
_BOOKS = {
    "Gen": "genesis", "Exod": "exodus", "Lev": "leviticus", "Num": "numbers",
    "Deut": "deuteronomy", "Josh": "joshua", "Judg": "judges", "Sam": "samuel",
    "Kgs": "kings", "Chr": "chronicles", "Neh": "nehemiah", "Esth": "esther",
    "Ps": "psalm", "Pss": "psalms", "Prov": "proverbs", "Eccl": "ecclesiastes",
    "Isa": "isaiah", "Jer": "jeremiah", "Lam": "lamentations", "Ezek": "ezekiel",
    "Dan": "daniel", "Hos": "hosea", "Obad": "obadiah", "Mic": "micah",
    "Hab": "habakkuk", "Zeph": "zephaniah", "Hag": "haggai", "Zech": "zechariah",
    "Mal": "malachi", "Matt": "matthew", "Mt": "matthew", "Mk": "mark", "Lk": "luke",
    "Jn": "john", "Rom": "romans", "Cor": "corinthians", "Gal": "galatians",
    "Eph": "ephesians", "Phil": "philippians", "Col": "colossians",
    "Thess": "thessalonians", "Tim": "timothy", "Tit": "titus", "Phlm": "philemon",
    "Heb": "hebrews", "Jas": "james", "Pet": "peter", "Rev": "revelation",
}  # fmt: skip
#: Full book names that are also given names or ordinary words: counted only
#: with chapter and verse ("James 2:14"), never with a bare number.
_NAME_LIKE_BOOKS = frozenset(
    {"numbers", "judges", "kings", "samuel", "esther", "daniel", "hosea", "micah",
     "matthew", "mark", "luke", "john", "titus", "timothy", "james", "peter"}
)  # fmt: skip
_CHAPTER_NO = r"\s+(?:\d+(?:[:.]\d+)?|[ivxlc]+\.\s*\d)"  # 5, 5:1, i. 12
_CHAPTER_VERSE = r"\s+\d+[:.]\d+"
_SHORT_RES = (
    # Latin reference words ("viz" and "cf" are no English word, so the
    # period may be missing; "e.g." and "i.e." need their periods).
    re.compile(r"(?<![\w.])(cf|viz)\b", re.IGNORECASE),
    re.compile(r"(?<![\w.])(e\.g|i\.e)(?=\.)", re.IGNORECASE),
    # Citation words before a number (or a lower-case Roman numeral after ch.).
    re.compile(r"(?<![\w.])([Cc]hs?)\.(?=\s*(?:\d|[ivxlc]+\b))"),
    re.compile(r"(?<![\w.])(vv?)\.(?=\s*\d)"),
    # Testament and text abbreviations, capitals only.
    # ("N.T. Wright" and "NT Wright" are a scholar's initials, not the term.)
    re.compile(r"(?<![\w.])(NT|OT|LXX|MT|BFM)(?![\w.])(?!\s+Wright\b)"),
    re.compile(r"(?<![\w.])(N\.T|O\.T)(?=\.)(?!\.\s*[A-Z][a-z])"),
    # Bible books: "Rom. 5", or without a period only with chapter:verse.
    re.compile(
        r"(?<![\w.])(" + "|".join(sorted(_BOOKS, key=len, reverse=True)) + r")"
        r"(?=\." + _CHAPTER_NO + r"|" + _CHAPTER_VERSE + r")"
    ),
)
_FULL_RES = (
    re.compile(r"\b(new testament|old testament|septuagint|masoretic text)\b", re.IGNORECASE),
    re.compile(r"\b(baptist faith and message)\b", re.IGNORECASE),
    re.compile(r"\b(for example|namely)\b", re.IGNORECASE),
    re.compile(r"(?<=,\s)(that is)(?=,)", re.IGNORECASE),  # ", that is," = i.e.
    re.compile(r"(?:^|(?<=[.;(]\s)|(?<=\())(compare)\b", re.IGNORECASE),  # imperative = cf.
    # (not a "CHAPTER XII." heading: the short form is a citation word)
    re.compile(r"\b([Cc]hapters?)(?=\s+(?:\d|[ivxlc]+\b))"),
    re.compile(r"\b(verses?)(?=\s+\d)", re.IGNORECASE),
    re.compile(
        r"\b("
        + "|".join(sorted(set(_BOOKS.values()) - _NAME_LIKE_BOOKS, key=len, reverse=True))
        + r")(?="
        + _CHAPTER_NO
        + r")",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(" + "|".join(sorted(_NAME_LIKE_BOOKS, key=len, reverse=True)) + r")"
        r"(?=" + _CHAPTER_VERSE + r")",
        re.IGNORECASE,
    ),
)


def abbreviation_spans(doc: TextDoc) -> list[Span]:
    """Short forms counted by ``abbreviation_tendency`` under FEATURE_SET=3,
    as spans in ``doc.clean`` (the letters, without the closing period)."""
    return sorted({m.span(1) for r in _SHORT_RES for m in r.finditer(doc.clean)})


def _full_form_spans(doc: TextDoc) -> list[Span]:
    return sorted({m.span(1) for r in _FULL_RES for m in r.finditer(doc.clean)})


# ── FEATURE_SET=3: list style and citation formats ───────────────────────────
#
# list_marker_preference. Two ways to make a list (Biber et al. 1999, 8.3.1 on
# enumerative linking adverbials; a formatted list is their layout
# equivalent):
# * formatted items: at least two lines of one style that start with a
#   number ("1." "2)"), a letter ("a." "b)"), a roman numeral ("i." "ii)")
#   or a bullet (a dash of any length, "*", a bullet sign, a tick, or the
#   "o" that Word's round bullet turns into when it is pasted). Numbers,
#   letters and numerals must follow one another, so a wrapped line that
#   happens to begin "12. " is not an item, nor is a footnote;
# * running-text enumeration: an ordinal that opens a sentence or a clause
#   (after ";" or ":") and is followed by a comma or a dash ("First, ..."
#   "Secondly, ..." "Finally, ..." "In the first place, ..."), counted only
#   when the paper uses at least two different ones, one of them a count
#   ("first", "second", "to begin with"), so a story's "Next, ... Finally,"
#   is not a list. "Next," "last," and "to begin with," are on Biber et al.'s
#   list of enumerating adverbials too. So "the first time",
#   "at first", "the second Monday" and "I finally finished" are not lists.
# The value is the share of list items written in running text: 1 = always
# "First, ... Second, ...", 0 = always formatted items. A paper with no list
# has nothing to measure and keeps the old 0.0 (opportunity mask: count =
# formatted + inline items, ``list_item_counts``).
_LIST_STYLES = {
    "numbered": re.compile(r"^[ \t]*\(?(\d{1,2})[.)][ \t]+\S", re.MULTILINE),
    "lettered": re.compile(r"^[ \t]*\(?([a-hA-H])[.)][ \t]+\S", re.MULTILINE),
    "roman": re.compile(r"^[ \t]*\(?(i|ii|iii|iv|v|vi|vii|viii|ix|x)[.)][ \t]+\S",
                        re.MULTILINE | re.IGNORECASE),
    "bullet": re.compile(
        "^[ \\t]*(?:[*\u2022\u25aa\u25e6\u2023\u00b7\u25cf\u25cb\u25a0\u25a1\u2043\u2219"
        "\u27a2\u2713\u2714\uf0b7\uf0a7\u2010-\u2015-]|o(?=[ \\t]))[ \\t]+\\S", re.MULTILINE),
}  # fmt: skip
_ROMAN = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
#: Fewest list items a preference is read from.
MIN_LIST_ITEMS = 2
#: A numbered line that is a footnote: Ibid., a publisher and year in
#: brackets, or a name and title closing on a page number.
_NOTE_ITEM = re.compile(
    r"\bibid\b|\bop\.\s*cit|\([^()\n]*:[^()\n]*\d{4}\)|^[^\n]*[A-Z][^\n]*,\s*\d{1,4}"
    r"(?:[-\u2013]\d{1,4})?\.?[ \t]*$",
    re.IGNORECASE,
)
#: One comma before the closing number, "The Pool, 12": a short note only in a
#: paper whose other notes are full ones; else a list of things with a number.
_ONE_COMMA_ITEM = re.compile(
    r"^(?!\s*(?i:ibid|idem))[^,\n]*,\s*\d{1,4}(?:[-\u2013]\d{1,4})?\.?[ \t]*$"
)


def _in_sequence(style: str, found: list[re.Match]) -> list[re.Match]:
    """The items whose marker follows on from the one before it, or is
    followed on by the next ("1." "2.", "a)" "b)"); every bullet."""
    if style == "bullet":
        return found
    at = [
        _ROMAN.index(m.group(1).lower()) if style == "roman"
        else int(m.group(1)) if style == "numbered"
        else ord(m.group(1).lower())
        for m in found
    ]  # fmt: skip
    return [
        m
        for k, m in enumerate(found)
        if (k and at[k] == at[k - 1] + 1) or (k + 1 < len(at) and at[k + 1] == at[k] + 1)
    ]


_ORDINALS = (
    "first", "first of all", "firstly", "second", "secondly", "third", "thirdly", "fourth",
    "fourthly", "fifth", "fifthly", "finally", "lastly", "last", "last of all", "next",
    "to begin with", "to start with", "in the first place",
    "in the second place", "in the third place", "in the last place",
)  # fmt: skip
_ORDINAL_RE = re.compile(
    "(?:^|(?<=[.!?;:])[\"'\u201d\u2019)]?\\s+)[\"'\u201c\u2018(]?("
    + "|".join(o.replace(" ", r"\s+") for o in sorted(_ORDINALS, key=len, reverse=True))
    + ")\\s*(?:,|\u2014|--|\u2013)"
    # "Secondly phones make us lonelier": the -ly form needs no comma.
    "|(?:^|(?<=[.!?;:])[\"'\u201d\u2019)]?\\s+)(firstly|secondly|thirdly|fourthly|fifthly|lastly)\\b",
    re.IGNORECASE,
)
#: "first, it is cheap, second, it is close, and third, it is fun": inside a
#: sentence the later ordinals follow a comma.
_LATER_ORDINAL_RE = re.compile(
    r"(?<=[,;])\s+(?:and\s+)?((?:second|third|fourth|fifth|final|last)(?:ly)?)\s*,", re.IGNORECASE
)
#: "One, don't build in a hurry. Two, listen.": numbers that open sentences,
#: a list when they run one, two, ...
_CARDINALS = ("one", "two", "three", "four", "five", "six", "seven")
_CARDINAL_RE = re.compile(
    "(?:^|(?<=[.!?;:])[\"'\u201d\u2019)]?\\s+)(" + "|".join(_CARDINALS) + r")\s*[,:]", re.IGNORECASE
)
#: "The first problem is space. ... The second problem is that ...": two or more
#: points of one kind, numbered. (Not "the first time", "the second Monday".)
_NUMBERED_POINT_RE = re.compile(
    "(?:^|(?<=[.!?;:])[\"'\u201d\u2019)]?\\s+)((?:the|my|our)\\s+(first|second|third|fourth|fifth|"
    "final|last)\\s+(?:[a-z]+\\s+)?(reason|problem|point|step|way|cause|benefit|advantage|"
    "disadvantage|argument|example|effect|difference|similarity|solution|rule|thing|issue|factor|"
    "lesson|change))\\s+(?:is|was|are|were|that|why|to|for|of|people|we|i|you)\\b",
    re.IGNORECASE,
)
_ORDINAL_RANK = {
    "first": 1, "first of all": 1, "firstly": 1, "in the first place": 1,
    "second": 2, "secondly": 2, "in the second place": 2,
    "third": 3, "thirdly": 3, "in the third place": 3,
    "fourth": 4, "fourthly": 4, "fifth": 5, "fifthly": 5, "finally": 9, "lastly": 9,
    "in the last place": 9, "last": 9, "last of all": 9, "next": 8, "to begin with": 1,
    "to start with": 1,
}  # fmt: skip


def inline_list_spans(doc: TextDoc) -> list[tuple[int, int]]:
    """Running-text enumerators in ``doc.clean`` (see the note above): the
    ordinal word or phrase, when the paper uses two different ranks, and the
    points numbered "One, ... Two, ..." or "The first reason ... The second
    reason"."""
    text = doc.clean
    found = []
    for m in _ORDINAL_RE.finditer(text):
        k = 1 if m.group(1) else 2
        found.append((m.span(k), _ORDINAL_RANK[" ".join(m.group(k).lower().split())]))
    if found:
        opened = min(a for (a, _), _ in found)
        found += [
            (m.span(1), _ORDINAL_RANK.get(m.group(1).lower(), 9))
            for m in _LATER_ORDINAL_RE.finditer(text, opened)
            if len(re.findall(r"\w+", text[opened : m.start()])) > 3
        ]
    ranks = {rank for _, rank in found}
    spans = [span for span, _ in found] if len(ranks) > 1 and min(ranks) <= 5 else []
    # The other two ways to number points in running text.
    cardinals = [
        (m.span(1), _CARDINALS.index(m.group(1).lower())) for m in _CARDINAL_RE.finditer(text)
    ]
    if [n for _, n in cardinals] == list(range(len(cardinals))) and len(cardinals) > 1:
        spans += [span for span, _ in cardinals]
    points: dict[str, list] = {}
    for m in _NUMBERED_POINT_RE.finditer(text):
        points.setdefault(m.group(3).lower(), []).append((m.span(1), m.group(2).lower()))
    for same in points.values():
        ranks = {rank for _, rank in same}
        if len(ranks) > 1 and ranks & {"first", "second"}:
            spans += [span for span, _ in same]
    return sorted(spans)


#: Where a formatted item's first sentence ends inside its line: a full stop,
#: question or exclamation mark (and any closing quote or bracket) before a
#: space or the line's end.
_ITEM_SENTENCE_END = re.compile("[.!?][\"'\u201d\u2019)\\]]*(?=[ \t]|$)", re.MULTILINE)


def formatted_item_spans(doc: TextDoc) -> list[tuple[int, int]]:
    """Formatted list items in ``doc.raw``, in order: each from its marker
    ("1." "b)" "ii." a bullet) to the end of the item's first sentence, or of
    its line when the item has no sentence end. A style counts only with two
    or more items of that style. The lettered and roman patterns cannot match
    the same line ("i", "v" and "x" are not among the letters a-h), so each
    item is counted once."""
    spans: list[tuple[int, int]] = []
    for style, rx in _LIST_STYLES.items():
        found = [
            m
            for m in rx.finditer(doc.raw)
            if not re.match(
                r"(?:introduction|conclusion|references|bibliography|abstract|appendix|"
                r"methods|results|discussion|chapter\s+\w+)[ \t]*(?:\n|$)",
                doc.raw[m.end() - 1 : m.end() + 80],
                re.I,
            )
        ]
        if style == "numbered":
            ends = [doc.raw.find("\n", m.end()) for m in found]
            lines = [
                doc.raw[m.end() - 1 : e if e != -1 else None]
                for m, e in zip(found, ends, strict=True)
            ]
            notes = [bool(_NOTE_ITEM.search(ln)) for ln in lines]
            weak = [bool(_ONE_COMMA_ITEM.match(ln)) for ln in lines]
            full = any(n and not w for n, w in zip(notes, weak, strict=True))
            found = [
                m for m, n, w in zip(found, notes, weak, strict=True) if not n or (w and not full)
            ]
        found = _in_sequence(style, found)
        if len(found) < 2:
            continue
        for m in found:
            start = m.start() + len(m.group(0)) - len(m.group(0).lstrip(" \t"))
            line_end = doc.raw.find("\n", m.end())
            line_end = len(doc.raw) if line_end == -1 else line_end
            stop = _ITEM_SENTENCE_END.search(doc.raw, m.end() - 1, line_end)
            spans.append((start, stop.end() if stop else line_end))
    return sorted(spans)


def list_item_counts(doc: TextDoc) -> tuple[int, int]:
    """(formatted list items, running-text enumerators): the items of
    ``formatted_item_spans`` and ``inline_list_spans``, which the evidence
    page shows, so the count and the examples cannot disagree."""
    return len(formatted_item_spans(doc)), len(inline_list_spans(doc))


# citation_style_consistency. A citation format is one way of marking a source
# (Chicago Manual of Style 17th ed., notes-bibliography vs author-date; MLA's
# author-page), read from the one citation finder in ``tier16``:
# * author-date: "(Smith, 2019)", "Smith (2019)", and "(p. 44)" in a paper
#   that cites by date;
# * author-page: "(Smith 45)", or a page alone, "(45)", once Smith is named;
# * note: "word.12", "word.[1]", "Ibid.";
# * scripture (and plays by act, scene and line): "John 3:16", "(Rom. 5:8)".
# A signal phrase ("Calvin argues") is not a format: every style uses one, so
# counting it made each paper that also names its sources read as a mix. The
# value is the share of markers in the most used format: 1 = one format
# throughout, lower = a mix. Under ``MIN_CITATIONS`` markers there is nothing
# to measure and the old 0.0 is kept (opportunity mask: count = markers, floor
# ``MIN_CITATIONS``). Without ``citation_data`` (the caller did not pass
# ``preprocess``'s data) only what is left in the prose can be seen.
MIN_CITATIONS = 3


def citation_format_counts(doc: TextDoc, citation_data=None) -> dict[str, int]:
    """{format: markers in that format} (see the note above)."""
    from . import tier16

    found = tier16._v3(citation_data) if citation_data is not None else None
    return dict((found or tier16.citations_v3(doc.raw)).formats)


def citation_style_share(counts: dict[str, int]) -> float:
    """Share of markers in the most used format; 0.0 under MIN_CITATIONS."""
    total = sum(counts.values())
    if total < MIN_CITATIONS:
        return 0.0
    return max(counts.values()) / total


# ── Public extraction function ───────────────────────────────────────────────


def extract_tier6(doc: TextDoc, citation_data=None) -> dict[str, float]:
    """``citation_data`` (``preprocess``'s, taken before in-text citations are
    stripped) is read only under FEATURE_SET=3, by citation_style_consistency."""
    return {
        "contraction_rate": contraction_rate(doc),
        "sentence_initial_conjunction_rate": sentence_initial_conjunction_rate(doc),
        "that_which_ratio": that_which_ratio(doc),
        "citation_style_consistency": citation_style_consistency(doc, citation_data),
        "list_marker_preference": list_marker_preference(doc),
        "abbreviation_tendency": abbreviation_tendency(doc),
    }
