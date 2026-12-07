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
from .tier1 import TextDoc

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
    return that_rel / total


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


def citation_style_consistency(doc: TextDoc) -> float:
    """
    Entropy of citation format variants used in the text.

    Low entropy = consistent citation habit (single style).
    High entropy = mixed citation formats (or no citations).
    Returns 0.0 when no citations are found (perfectly consistent = no citations).
    """
    format_counts = Counter()
    for fmt_name, pattern in CITATION_PATTERNS.items():
        matches = len(pattern.findall(doc.raw))
        if matches > 0:
            format_counts[fmt_name] = matches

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
    """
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


def contraction_spans(doc: TextDoc) -> list[Span]:
    """Contractions in ``doc.clean`` (FEATURE_SET=3). Straight or curly
    apostrophe alike; possessives never."""
    return [m.span() for m in _CONTRACTION_RE.finditer(doc.clean)]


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
     "observation", "admission", "concern", "decision", "rule", "law", "provision"}
)  # fmt: skip
_NONRESTRICTIVE_BEFORE = re.compile("[,;:(\\u2014\\u2013-]\\s*$")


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
            continue
        if t.i == 0 or t.is_sent_start:
            continue
        prev = sp[t.i - 1]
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


# ── Public extraction function ───────────────────────────────────────────────


def extract_tier6(doc: TextDoc) -> dict[str, float]:
    return {
        "contraction_rate": contraction_rate(doc),
        "sentence_initial_conjunction_rate": sentence_initial_conjunction_rate(doc),
        "that_which_ratio": that_which_ratio(doc),
        "citation_style_consistency": citation_style_consistency(doc),
        "list_marker_preference": list_marker_preference(doc),
        "abbreviation_tendency": abbreviation_tendency(doc),
    }
