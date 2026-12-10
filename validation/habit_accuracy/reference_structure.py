"""Reference measurements for the "structure" group of whole-paper habits.

Written from each habit's plain teacher-level meaning and a published
definition only, without reading the engine (``original/``), so the engine's
number can be checked against an independent reading of the same habit.

Text handling, shared by every habit (deliberately simple):

* Page markers (U+001F) are removed.
* Everything from a line that is only a back-matter heading ("References",
  "Bibliography", "Works Cited", "Notes", "Endnotes", "Literature Cited",
  "Reference List", optionally followed by ":" or ".") to the end is the
  bibliography / notes and is cut off. It is kept apart for the citation
  habit, which counts footnote-style notes.
* Paragraphs are blocks separated by a blank line; lines inside a block are
  joined (hard-wrapped text is one paragraph).
* A block that is one short line (at most 12 words) not ending in sentence
  punctuation is a heading or title line and is left out.
* Content words are spaCy tokens tagged NOUN, PROPN, VERB or ADJ that are not
  stop words; they are compared by lemma (lower case).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache

import numpy as np

_NLP = None


def _nlp():
    global _NLP
    if _NLP is None:
        import spacy

        _NLP = spacy.load("en_core_web_sm")
        _NLP.max_length = 3_000_000
    return _NLP


# --------------------------------------------------------------------------
# Shared text handling
# --------------------------------------------------------------------------

_BACK_MATTER = re.compile(
    r"^\s*(references|bibliography|works cited|notes|endnotes|literature cited|"
    r"reference list|sources)\s*[:.]?\s*$",
    re.I | re.M,
)
_WORD = re.compile(r"[A-Za-z]+(?:['\u2019][A-Za-z]+)*")
_CONTENT_POS = {"NOUN", "PROPN", "VERB", "ADJ"}


def _split_back_matter(text: str) -> tuple[str, str]:
    """(body, back matter). Back matter starts at the first back-matter heading
    in the second half of the paper (an early "Notes" line is more likely a
    section of the body)."""
    text = text.replace("\x1f", "")
    for m in _BACK_MATTER.finditer(text):
        if m.start() >= len(text) * 0.4:
            return text[: m.start()], text[m.start() :]
    return text, ""


def _is_heading(block: str) -> bool:
    lines = [ln for ln in block.splitlines() if ln.strip()]
    if len(lines) != 1:
        return False
    line = lines[0].strip()
    return len(line.split()) <= 12 and not re.search(r"[.!?:;\"'\u201d\u2019)]$", line)


@lru_cache(maxsize=4)
def _paragraphs(text: str) -> tuple[str, ...]:
    body, _ = _split_back_matter(text)
    out = []
    for block in re.split(r"\n\s*\n", body):
        if not block.strip() or _is_heading(block):
            continue
        out.append(" ".join(ln.strip() for ln in block.splitlines() if ln.strip()))
    return tuple(out)


@lru_cache(maxsize=4)
def _parsed(text: str):
    """One spaCy Doc per paragraph."""
    return tuple(_nlp()(p) for p in _paragraphs(text))


def _sentences(text: str) -> list:
    return [s for doc in _parsed(text) for s in doc.sents if any(t.is_alpha for t in s)]


def _n_words(text: str) -> int:
    return sum(len(_WORD.findall(p)) for p in _paragraphs(text))


def _content(span) -> set[str]:
    return {
        t.lemma_.lower()
        for t in span
        if t.pos_ in _CONTENT_POS and not t.is_stop and t.is_alpha and len(t) > 1
    }


# --------------------------------------------------------------------------
# theological_register_score
# --------------------------------------------------------------------------

# Core terms of Christian systematic theology (glossary headings of e.g.
# Grenz, Guretzki & Nordling, Pocket Dictionary of Theological Terms, 1999).
_THEOLOGY = frozenset(
    """
    justification justify justified sanctification sanctify sanctified
    glorification regeneration regenerate redemption redeem redeemer atonement
    propitiation expiation reconciliation salvation saviour savior soteriology
    covenant grace gospel sin sinful sinner repentance repent faith election
    elect predestination predestine providence sovereignty incarnation
    incarnate trinity trinitarian triune resurrection eschatology eschaton
    eschatological ecclesiology ecclesial christology christological
    pneumatology sacrament sacramental baptism eucharist communion liturgy
    liturgical scripture scriptural canon canonical revelation inspiration
    inerrancy exegesis exegetical hermeneutic hermeneutics hermeneutical
    theology theological doctrine doctrinal creed confession orthodoxy
    heresy heretical apostle apostolic church clergy ministry pastoral
    prophet prophecy prophetic messiah messianic christ jesus god divine
    deity holy spirit lord kingdom heaven hell damnation worship
    prayer sermon preach preaching gospel righteousness righteous
    unrighteousness holiness piety godliness mercy forgiveness pardon sacrifice
    crucifixion crucify gentile israel torah imputation impute
    adoption perseverance apostasy depravity creator
    eternal eternity immortal soul angel demon satan devil
    baptize baptized biblical bible testament epistle gospels
    pentecost pentecostal reformed reformation catholic protestant evangelical
    """.split()
)


def theological_register_score(text: str) -> float | None:
    """Theological vocabulary: words from a fixed list of core theological
    terms (justification, covenant, grace, sacrament, ...) per 100 words of
    body text. Lemmatised, so "sinners" counts as "sinner".
    Source: term list built from standard theological glossary headings
    (Grenz et al. 1999); rate per 100 words."""
    n = _n_words(text)
    if n == 0:
        return None
    hits = sum(
        1 for doc in _parsed(text) for t in doc if t.is_alpha and t.lemma_.lower() in _THEOLOGY
    )
    return 100.0 * hits / n


# --------------------------------------------------------------------------
# conclusion_strategy_score
# --------------------------------------------------------------------------

_IMPLICATION = re.compile(
    r"\b(therefore|thus|hence|consequently|implication|implications|implies|"
    r"means that|must|should|ought|matters|significance|for (?:the )?(?:church|"
    r"ministry|practice|today|us)|in practice|calls? (?:us|for))\b",
    re.I,
)
_FURTHER = re.compile(
    r"\?|\b(further (?:research|study|work|inquiry)|remains? (?:to be|open|unclear|"
    r"unanswered)|open question|future (?:research|study|work)|yet to be|"
    r"invites? (?:further|more)|deserves? (?:further|more)|worth (?:exploring|asking))\b",
    re.I,
)


def conclusion_strategy_score(text: str) -> float | None:
    """How the conclusion is built, on a 0-2 ladder read from the last
    paragraph (or the last 15% of sentences if that is longer): 0 = only
    summarises, +1 if it also draws out implications (therefore, must, for
    the church...), +1 if it also opens further questions (a question mark,
    "further research", "remains to be"...).
    Source: conclusion moves in Bunton 2005 / Swales 1990 (summary,
    implications, recommendations for further research). Cue-word reading of
    "moves" is the most defensible simple version; it is coarse."""
    sents = _sentences(text)
    paras = _paragraphs(text)
    if len(sents) < 3 or not paras:
        return None
    tail_n = max(1, math.ceil(0.15 * len(sents)))
    tail = " ".join(s.text for s in sents[-tail_n:])
    if len(paras[-1]) > len(tail):
        tail = paras[-1]
    return float(bool(_IMPLICATION.search(tail)) + bool(_FURTHER.search(tail)))


# --------------------------------------------------------------------------
# list_marker_preference
# --------------------------------------------------------------------------

_LINE_LIST = re.compile(
    r"^\s*(?:\(?\d{1,2}[.)]|\(?[a-hA-H][.)]|\(?(?:i|ii|iii|iv|v|vi)[.)]|[-*\u2022\u25aa\u25e6])\s+\S",
    re.M,
)
_PROSE_LIST = re.compile(
    r"\b(first(?:ly)?|second(?:ly)?|third(?:ly)?|fourth(?:ly)?|finally|lastly|"
    r"in the first place|in the second place)\s*,",
    re.I,
)


def list_marker_preference(text: str) -> float | None:
    """List style: of all the list markers in the paper, the share that are
    formatted list items (a line starting "1.", "a)", "(ii)", or a bullet),
    as against enumerating in running text ("First, ... Second, ...
    Finally, ..."). 1 = always formatted lists, 0 = always running-text
    enumeration; None when the paper makes no list.
    Source: enumeration as a text-organising device (Biber et al. 1999 on
    enumerative linking adverbials; formatted lists as their layout
    equivalent). The habit is a category (which style); reducing it to one
    share is the most defensible single number, and the reading is unclear."""
    body, _ = _split_back_matter(text)
    formatted = len(_LINE_LIST.findall(body))
    prose = len(_PROSE_LIST.findall(body))
    if formatted + prose == 0:
        return None
    return formatted / (formatted + prose)


# --------------------------------------------------------------------------
# citation_style_consistency
# --------------------------------------------------------------------------

_CITATION_FORMATS = {
    "author_year": re.compile(
        r"\((?:see |cf\. )?[A-Z][A-Za-z'\-]+(?: (?:and|&) [A-Z][A-Za-z'\-]+| et al\.)?,? "
        r"(?:1[5-9]|20)\d\d[a-z]?(?:[,:] ?(?:p{1,2}\. ?)?\d+)?"
    ),
    "page_only": re.compile(r"\((?:p{1,2}\. ?)?\d{1,4}(?:[-\u2013]\d{1,4})?\)"),
    "footnote": re.compile(
        r"(?<=[a-z.,;\"'\u201d\u2019)])(?:\[\d{1,3}\]|[\u00b9\u00b2\u00b3\u2070-\u2079]+|\d{1,3})(?=\s|$)"
    ),
    "signal_phrase": re.compile(
        r"\b[A-Z][a-z]+(?:'s)? (?:argues|writes|notes|observes|claims|contends|suggests|"
        r"maintains|insists|states|remarks|asserts)\b"
    ),
    "ibid": re.compile(r"\b(?:ibid|idem|op\. cit)\b\.?", re.I),
    "scripture": re.compile(
        r"\b(?:[1-3] ?)?(?:Gen|Exod|Lev|Num|Deut|Josh|Judg|Ruth|Sam|Kgs|Kings|Chr|"
        r"Ezra|Neh|Esth|Job|Ps|Psalm|Psalms|Prov|Eccl|Song|Isa|Jer|Lam|Ezek|Dan|Hos|"
        r"Joel|Amos|Obad|Jonah|Mic|Nah|Hab|Zeph|Hag|Zech|Mal|Matt|Mark|Luke|John|"
        r"Acts|Rom|Romans|Cor|Corinthians|Gal|Eph|Phil|Col|Thess|Tim|Titus|Phlm|Heb|"
        r"Jas|James|Pet|Peter|Jude|Rev|Genesis|Exodus|Isaiah|Matthew|Hebrews)\.? "
        r"\d{1,3}:\d{1,3}"
    ),
}


def citation_style_consistency(text: str) -> float | None:
    """Mix of citation formats: each citation in the body is sorted into one
    format (author-year parenthesis, page-only parenthesis, footnote mark,
    "X argues" signal phrase, ibid., scripture reference), and the value is
    the share taken by the most used format. 1 = one format throughout;
    lower = more of a mix. None with fewer than 2 citations.
    Source: citation forms as catalogued in the Chicago Manual of Style
    (notes-bibliography vs author-date) and Swales 1990 (integral vs
    non-integral citation); dominant share is a simple concentration index."""
    body, _ = _split_back_matter(text)
    body = body.replace("\x1f", "")
    counts = Counter({k: len(rx.findall(body)) for k, rx in _CITATION_FORMATS.items()})
    total = sum(counts.values())
    if total < 2:
        return None
    return max(counts.values()) / total


# --------------------------------------------------------------------------
# pronoun_reference_density
# --------------------------------------------------------------------------

_PERSONAL_REF = frozenset(
    "he him his himself she her hers herself it its itself"
    " they them their theirs themselves".split()
)
_DEMONSTRATIVE = frozenset("this these that those".split())


def pronoun_reference_density(text: str) -> float | None:
    """Pronouns like "it" and "this": third-person personal pronouns and
    possessives (he, it, they, their...) plus demonstratives used as
    pronouns or determiners (this, these, that, those; "that" only when
    spaCy tags it DT, not as a conjunction or relative), per 100 words.
    Source: personal and demonstrative reference, Halliday & Hasan 1976 ch. 2."""
    n = _n_words(text)
    if n == 0:
        return None
    hits = 0
    for doc in _parsed(text):
        for t in doc:
            w = t.lower_
            if w in _PERSONAL_REF and t.pos_ in {"PRON", "DET"}:
                hits += 1
            elif w in _DEMONSTRATIVE and t.tag_ == "DT":
                hits += 1
    return 100.0 * hits / n


# --------------------------------------------------------------------------
# sentence_opener_variety
# --------------------------------------------------------------------------


def sentence_opener_variety(text: str) -> float | None:
    """Variety in sentence starters: the Shannon entropy of the sentences'
    first words (lower case), divided by its maximum log2(number of
    sentences), so 1 = every sentence starts with a different word and 0 =
    every sentence starts with the same word. None below 5 sentences.
    Source: Shannon 1948 entropy, normalised (Pielou 1966 evenness)."""
    firsts = []
    for s in _sentences(text):
        w = next((t.lower_ for t in s if t.is_alpha), None)
        if w:
            firsts.append(w)
    if len(firsts) < 5:
        return None
    n = len(firsts)
    h = -sum((c / n) * math.log2(c / n) for c in Counter(firsts).values())
    return h / math.log2(n)


# --------------------------------------------------------------------------
# avg_paragraph_length
# --------------------------------------------------------------------------


def avg_paragraph_length(text: str) -> float | None:
    """Average paragraph length, in sentences: body paragraphs (blank-line
    separated blocks, headings left out) and spaCy's sentence split; mean
    number of sentences per paragraph.
    Source: the paragraph as the unit of composition (Bain 1866; standard
    composition handbooks); sentences per paragraph is the plain unit."""
    counts = [sum(1 for s in doc.sents if any(t.is_alpha for t in s)) for doc in _parsed(text)]
    counts = [c for c in counts if c > 0]
    if not counts:
        return None
    return float(np.mean(counts))


# --------------------------------------------------------------------------
# thematic_progression_score
# --------------------------------------------------------------------------


def _theme_rheme(sent) -> tuple[set[str], set[str]]:
    """Theme = content lemmas before the main verb; rheme = those after it."""
    root = sent.root
    theme = _content(t for t in sent if t.i < root.i)
    rheme = _content(t for t in sent if t.i > root.i)
    return theme, rheme


def thematic_progression_score(text: str) -> float | None:
    """Building on the previous sentence: the share of neighbouring sentence
    pairs (within a paragraph) in which the theme of the second sentence
    (content words before its main verb) repeats a content word from the
    rheme of the first (content words after its main verb), i.e. old
    information picked up from where the last sentence ended. Only lexical
    repetition counts; a bare "This" picking up a whole idea does not.
    Source: simple linear thematic progression, Danes 1974."""
    pairs = hits = 0
    for doc in _parsed(text):
        sents = [s for s in doc.sents if any(t.is_alpha for t in s)]
        for a, b in zip(sents, sents[1:], strict=False):
            _, rheme_a = _theme_rheme(a)
            theme_b, _ = _theme_rheme(b)
            pairs += 1
            hits += bool(rheme_a & theme_b)
    if pairs == 0:
        return None
    return hits / pairs


# --------------------------------------------------------------------------
# lexical_chain_density
# --------------------------------------------------------------------------


def lexical_chain_density(text: str) -> float | None:
    """Word overlap between sentences: for each pair of neighbouring
    sentences, the Jaccard overlap of their content-word lemmas
    (shared / all distinct); the mean over all pairs in the paper.
    Source: lexical cohesion by reiteration, Halliday & Hasan 1976 ch. 6,
    measured as adjacent-sentence repetition (Hoey 1991)."""
    sents = [_content(s) for s in _sentences(text)]
    vals = [len(a & b) / len(a | b) for a, b in zip(sents, sents[1:], strict=False) if a | b]
    if not vals:
        return None
    return float(np.mean(vals))


# --------------------------------------------------------------------------
# cohesion_device_ratio
# --------------------------------------------------------------------------

_CONNECTIVES = frozenset(
    """
    however therefore thus hence consequently moreover furthermore also
    besides nevertheless nonetheless yet but and or so because since although
    though whereas while meanwhile then finally first second third likewise
    similarly instead otherwise accordingly indeed rather still further
    """.split()
)
_CONNECTIVE_PHRASES = re.compile(
    r"\b(in addition|on the other hand|in contrast|for example|for instance|as a result|"
    r"in other words|that is|in fact|in short|in conclusion|in sum|to sum up|"
    r"at the same time|even so|after all|by contrast|of course)\b",
    re.I,
)


def cohesion_device_ratio(text: str) -> float | None:
    """Words tying the text together, per word: reference words
    (third-person pronouns and demonstratives, as in
    pronoun_reference_density), linking words and phrases (however,
    therefore, and, for example...), and content words repeated from the
    previous sentence, divided by the number of words.
    Source: reference, conjunction and lexical cohesion, Halliday & Hasan
    1976 (substitution and ellipsis are not counted)."""
    n = _n_words(text)
    if n == 0:
        return None
    devices = 0
    prev: set[str] = set()
    for s in _sentences(text):
        for t in s:
            w = t.lower_
            if (w in _PERSONAL_REF and t.pos_ in {"PRON", "DET"}) or (
                w in _DEMONSTRATIVE and t.tag_ == "DT"
            ):
                devices += 1
            elif w in _CONNECTIVES and t.pos_ in {"CCONJ", "SCONJ", "ADV"}:
                devices += 1
        devices += len(_CONNECTIVE_PHRASES.findall(s.text))
        cur = _content(s)
        devices += sum(
            1 for t in s if t.pos_ in _CONTENT_POS and not t.is_stop and t.lemma_.lower() in prev
        )
        prev = cur
    return devices / n


# --------------------------------------------------------------------------
# structural_centrist_penalty
# --------------------------------------------------------------------------

_MOVE_CONTRAST = re.compile(
    r"^\W*(however|but|yet|although|though|nevertheless|on the other hand|in contrast|"
    r"by contrast|still|whereas|while)\b",
    re.I,
)
_MOVE_CONCLUDE = re.compile(
    r"^\W*(therefore|thus|hence|so|consequently|accordingly|in conclusion|in sum|"
    r"in short|it follows)\b",
    re.I,
)
_MOVE_EVIDENCE = re.compile(
    r"\b(for example|for instance|such as|according to|e\.g\.|as [A-Z][a-z]+ "
    r"(?:writes|notes|argues|says))\b|[\"\u201c]|\(\w[^)]*\d{4}|\d+:\d+",
)
_MOVES = ("question", "contrast", "conclusion", "evidence", "claim")


def _move(sent: str) -> str:
    s = sent.strip()
    if s.endswith("?"):
        return "question"
    if _MOVE_CONTRAST.search(s):
        return "contrast"
    if _MOVE_CONCLUDE.search(s):
        return "conclusion"
    if _MOVE_EVIDENCE.search(s):
        return "evidence"
    return "claim"


def structural_centrist_penalty(text: str) -> float | None:
    """Repetitive argument steps: each sentence is labelled with one argument
    move (question, contrast, conclusion, evidence, otherwise claim) from
    its opening words and cues; the value is 1 minus the conditional entropy
    of the next move given the current one, divided by its maximum log2(5).
    1 = the next step is always predictable (the same sequence over and
    over); 0 = steps follow each other freely. None below 10 sentences.
    Source: argument moves after Toulmin 1958 / Swales 1990 move analysis,
    predictability as Shannon conditional entropy. The habit's meaning is
    vague (the engine's name does not say what it measures); this is the
    most defensible reading of "the same order repeated"."""
    moves = [_move(s.text) for s in _sentences(text)]
    if len(moves) < 10:
        return None
    bigrams = Counter(zip(moves, moves[1:], strict=False))
    firsts = Counter(m for m, _ in bigrams.elements())
    total = sum(bigrams.values())
    h = 0.0
    for (a, _b), c in bigrams.items():
        h -= (c / total) * math.log2(c / firsts[a])
    return 1.0 - h / math.log2(len(_MOVES))


# --------------------------------------------------------------------------
# semantic_field_dispersion
# --------------------------------------------------------------------------


def semantic_field_dispersion(text: str) -> float | None:
    """Spread of ideas across sentences: each sentence becomes a TF-IDF
    vector of its content-word lemmas (IDF over the paper's own sentences);
    the value is the mean cosine distance (1 - cosine similarity) of the
    sentences from their centroid. High = the writer ranges over many
    topics; low = stays on one. None below 3 sentences with content words.
    Source: vector-space model (Salton, Wong & Yang 1975); dispersion as
    mean distance to centroid."""
    bags = [Counter(_content_list(s)) for s in _sentences(text)]
    bags = [b for b in bags if b]
    if len(bags) < 3:
        return None
    vocab = sorted({w for b in bags for w in b})
    index = {w: i for i, w in enumerate(vocab)}
    df = Counter(w for b in bags for w in b)
    n = len(bags)
    m = np.zeros((n, len(vocab)))
    for r, b in enumerate(bags):
        for w, c in b.items():
            m[r, index[w]] = c * (math.log((1 + n) / (1 + df[w])) + 1)
    m /= np.linalg.norm(m, axis=1, keepdims=True)
    centroid = m.mean(axis=0)
    norm = np.linalg.norm(centroid)
    if norm == 0:
        return None
    return float(np.mean(1.0 - m @ (centroid / norm)))


def _content_list(span) -> list[str]:
    return [
        t.lemma_.lower()
        for t in span
        if t.pos_ in _CONTENT_POS and not t.is_stop and t.is_alpha and len(t) > 1
    ]


REFERENCES: dict = {
    "theological_register_score": {"fn": theological_register_score, "same_units": False},
    "conclusion_strategy_score": {"fn": conclusion_strategy_score, "same_units": False},
    "list_marker_preference": {"fn": list_marker_preference, "same_units": False},
    "citation_style_consistency": {"fn": citation_style_consistency, "same_units": False},
    "pronoun_reference_density": {"fn": pronoun_reference_density, "same_units": False},
    "sentence_opener_variety": {"fn": sentence_opener_variety, "same_units": False},
    "avg_paragraph_length": {"fn": avg_paragraph_length, "same_units": True},
    "thematic_progression_score": {"fn": thematic_progression_score, "same_units": False},
    "lexical_chain_density": {"fn": lexical_chain_density, "same_units": False},
    "cohesion_device_ratio": {"fn": cohesion_device_ratio, "same_units": False},
    "structural_centrist_penalty": {"fn": structural_centrist_penalty, "same_units": False},
    "semantic_field_dispersion": {"fn": semantic_field_dispersion, "same_units": False},
}
