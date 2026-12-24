"""Reference measurements for the "structure" group of whole-paper habits.

Written from each habit's plain teacher-level meaning and a published
definition only, without reading the engine (``original/``), so the engine's
number can be checked against an independent reading of the same habit.

Text handling, shared by every habit (deliberately simple):

* Page markers (U+001F) are removed.
* Everything from a line that is only a back-matter heading ("References",
  "Bibliography", "Works Cited", "Notes", "Endnotes", "Literature Cited",
  "Reference List", optionally followed by ":" or ".") to the end is the
  bibliography / notes and is cut off.
* Paragraphs are blocks separated by a blank line; lines inside a block are
  joined (hard-wrapped text is one paragraph).
* A block that is one short line (at most 12 words) not ending in sentence
  punctuation is a heading or title line and is left out.
* Content words are spaCy tokens tagged NOUN, PROPN, VERB or ADJ that are not
  stop words; they are compared by lemma (lower case).

The habits after the line "Settled definitions" (2026-12-24) use the shared
handling in ``plain_text`` instead, described there.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache

import numpy as np

from .plain_text import base_form, is_content, paper, words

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


# ==========================================================================
# Settled definitions (2026-12-24)
# ==========================================================================


def first_word(sentence: str) -> str | None:
    """The sentence's first word in lower case; "It's" and "God's" open with
    "it" and "God"."""
    w = next((w for w in words(sentence) if w[0].isalpha()), None)
    return re.sub(r"'(?:s|d|ll|re|ve|m)$", "", w.lower()) if w else None


def expected_distinct(counts, draws: int) -> float:
    """Expected number of different kinds among ``draws`` items drawn at random
    without replacement (Hurlbert 1971)."""
    n = sum(counts)
    return sum(1 - math.comb(n - c, draws) / math.comb(n, draws) for c in counts)


def sentence_opener_variety(text: str) -> float | None:
    """Expected number of different first words among 8 sentences drawn without
    replacement, divided by 8. None below 8 sentences."""
    firsts = [w for w in map(first_word, paper(text).sentences) if w]
    if len(firsts) < 8:
        return None
    return expected_distinct(Counter(firsts).values(), 8) / 8


# -- clauses, shared by several habits --------------------------------------

FINITE = {"VBD", "VBP", "VBZ", "MD"}
SUBJECT = {"nsubj", "nsubjpass", "expl", "csubj", "csubjpass"}


def has_subject(verb) -> bool:
    return any(c.dep_ in SUBJECT for c in verb.children)


def is_finite(verb) -> bool:
    return verb.tag_ in FINITE or any(
        c.tag_ in FINITE and c.dep_ in {"aux", "auxpass", "cop"} for c in verb.children
    )


def joins_clauses(conj) -> bool:
    """True when and/or/but/nor/yet opens the sentence or stands between two
    clauses, each with its own subject ("he came and she left"). "He came and
    saw" joins two verbs, not two clauses."""
    if not any(t.is_alpha for t in conj.doc[: conj.i]):
        return True
    later = [c for c in conj.head.children if c.dep_ == "conj" and c.i > conj.i]
    return conj.head.pos_ in {"VERB", "AUX"} and any(has_subject(c) for c in later)


# -- cohesion_device_ratio ---------------------------------------------------

_LINK_WORDS = frozenset(
    """
    however therefore thus hence consequently moreover furthermore besides
    nevertheless nonetheless meanwhile likewise similarly instead otherwise
    accordingly additionally conversely afterwards subsequently
    """.split()
)
# These link only when they open the sentence or the clause ("Then he left").
_LINK_OPENING = frozenset(
    "then so yet still also finally first firstly second secondly third thirdly lastly next "
    "indeed rather again".split()
)
_SUBORDINATORS = frozenset(
    "because since although though whereas while if unless until till after before when "
    "whenever where wherever as lest once whether whilst".split()
)
_LINK_PHRASES = re.compile(
    r"\b(?:in addition|on the other hand|on the one hand|on the contrary|in contrast|"
    r"by contrast|for example|for instance|as a result|in other words|that is to say|in fact|"
    r"in short|in conclusion|in sum|to sum up|at the same time|even so|after all|"
    r"for this reason|in the same way|so that|in order that|as if|as though)\b",
    re.I,
)


def _points_forward_or_nowhere(t) -> bool:
    """ "It" with nothing behind it ("it is raining", "it is clear that ...")
    and "those who ...", which points ahead."""
    if t.lower_ == "it":
        if t.dep_ == "expl":
            return True
        h = t.head
        if t.dep_ in SUBJECT and h.lower_ in {"rains", "raining", "snowing", "seems", "seemed"}:
            return True
        if t.dep_ in SUBJECT and h.lemma_ == "be":
            clause = any(
                c.i > h.i
                and (
                    c.dep_ in {"ccomp", "csubj"}
                    or (c.dep_ in {"xcomp", "advcl"} and any(g.tag_ == "TO" for g in c.children))
                )
                for c in h.children
            )
            return clause and any(c.dep_ in {"acomp", "attr"} for c in h.children)
        return False
    return t.lower_ in {"those", "that"} and any(
        c.dep_ == "relcl" or c.lower_ == "of" for c in t.children
    )


def _clause_opening(t) -> bool:
    before = [x for x in t.doc[: t.i] if not x.is_space and x.text not in {'"', "'", "("}]
    return not before or before[-1].text in {";", ":", ",", "--"} or before[-1].dep_ == "cc"


def cohesion_device_ratio(text: str) -> float | None:
    """Words that tie the text together, per word; each word counts once.

    * Points back: he, she, it, they and their forms (not "it is clear that",
      not "it rains"); this, that, these, those as pronoun or before a noun (not
      "those who ..."). First and second person point at the speakers, not back.
    * Links: and/or/but/nor between two clauses or opening a sentence; adverbs
      such as "however"; subordinating words such as "because" (not "that",
      which only opens a clause); every word of a phrase such as "for example".
    * Repeats: a content word whose dictionary form occurs in one of the two
      sentences before, across a paragraph break too.
    """
    p = paper(text)
    if not p.n_words:
        return None
    hits = 0
    recent: list[set[str]] = []
    for doc in (d for para in p.docs for d in para):
        spans = [m.span() for m in _LINK_PHRASES.finditer(doc.text)]
        earlier = set().union(*recent[-2:]) if recent else set()
        for t in doc:
            if not t.text[0].isalpha():
                continue
            w = t.lower_
            if w in _PERSONAL_REF:
                hit = not _points_forward_or_nowhere(t)
            elif w in _DEMONSTRATIVE and t.tag_ in {"DT", "PDT"}:
                hit = not _points_forward_or_nowhere(t)
            elif w in {"and", "or", "but", "nor"} and t.pos_ == "CCONJ":
                hit = joins_clauses(t)
            elif w in _LINK_WORDS:
                hit = True
            elif w in _LINK_OPENING and t.pos_ in {"ADV", "CCONJ", "SCONJ", "ADJ"}:
                hit = _clause_opening(t) and t.dep_ in {"advmod", "cc", "mark"}
            elif w in _SUBORDINATORS:
                hit = t.dep_ in {"mark", "advmod"} and (
                    t.head.dep_ in {"advcl", "ccomp", "ROOT"} and is_finite(t.head)
                )
            else:
                hit = False
            hits += bool(
                hit
                or any(a <= t.idx < b for a, b in spans)
                or (is_content(t) and base_form(t) in earlier)
            )
        recent.append({base_form(t) for t in doc if is_content(t)})
    return hits / p.n_words


# -- structural_centrist_penalty ---------------------------------------------

_ASKS = re.compile(
    r"\?|\bthe question (?:is|remains|arises|becomes|of whether)\b|"
    r"\b(?:we|one|i|you) (?:may|might|must|could|should) (?:well )?ask\b",
    re.I,
)
_CONTRASTS = re.compile(
    r"\b(?:however(?! (?:much|many|little|great|small|long|hard|often|well|far))|nevertheless|"
    r"nonetheless|whereas|conversely|notwithstanding|on the other hand|on the contrary|"
    r"(?:in|by) contrast|even so|even though|although|despite|in spite of)\b|"
    r"(?<!as )\bthough\b|"
    r"(?:^|[;:]|--)\W*(?:and )?(?:yet|instead|unlike|rather than)\b|, (?:and )?yet (?!to\b)|"
    r"(?:^|[;:]|--)\W*still,",
    re.I,
)
_CONCLUDES = re.compile(
    r"\btherefore\b|\bhence\b|\bconsequently\b|\baccordingly\b|\bas a result\b|"
    r"\bthus\b(?! far)|\bin (?:conclusion|sum|summary|short)\b|\bto (?:sum up|conclude)\b|"
    r"\bit follows\b|\bfor (?:this|that|these) reasons?\b|"
    r"\b(?:we|i|one) (?:may |can |must |should )?conclude\b|\b(?:this|which|that) means that\b|"
    r"(?:^|[;:]|--)\W*(?:and )?so\b(?! (?:that|much|many|long|far|great|little|often|soon)\b)|"
    r", (?:and )?so (?=(?:i|we|you|he|she|it|they|the|this|there)\b)",
    re.I,
)
_SUPPORTS = re.compile(
    r"\bfor (?:example|instance)\b|\be\.g\.|\bsuch as\b|\baccording to\b|"
    r"\b(?:consider|take) (?:the (?:case|example)|how)\b|\bas (?:evidence|proof)\b|"
    r"\b(?:the )?evidence (?:for|of|that|shows|suggests)\b|\ba (?:good |clear )?case in point\b|"
    r"\bis (?:shown|proved|seen|illustrated) (?:by|in)\b|\bto illustrate\b",
    re.I,
)
_POSITION = re.compile(
    r"\bi (?:(?:will|shall|would|do|also|have|want to|firmly|strongly) )*(?:argue|argued|believe|"
    r"think|contend|maintain|hold|submit|claim|suggest|propose|insist|agree|disagree)\b|"
    r"\bi am (?:convinced|persuaded|certain|sure)\b|"
    r"\bwe (?:(?:will|shall|would) )?(?:argue|contend|maintain|submit)\b|"
    r"\b(?:in|to) my (?:own )?(?:view|opinion|judgment|judgement|mind)\b|"
    r"\bmy (?:own )?(?:argument|thesis|claim|view|contention|position|point) (?:is|here)\b|"
    r"\bit seems to me\b|"
    r"\b(?:this|the present) (?:paper|essay|chapter|study) (?:will )?"
    r"(?:argues?|contends?|claims?|maintains?|shows?|proposes?)\b",
    re.I,
)


def _but_contrast(doc) -> bool:
    for t in doc:
        if t.lower_ != "but":
            continue
        before = doc[: t.i].text
        if re.search(r"\bnot (?:only|merely|just|simply|alone)\b", before, re.I):
            continue
        if not any(x.is_alpha for x in doc[: t.i]):
            return True
        if t.dep_ != "cc" or re.search(
            r"\b(?:all|none|nothing|anything|cannot|everyone)\W*$", before
        ):
            continue
        later = [c for c in t.head.children if c.dep_ == "conj" and c.i > t.i]
        if t.head.pos_ in {"VERB", "AUX"} and any(is_finite(c) for c in later):
            return True
    return False


def _while_contrast(doc) -> bool:
    """ "While X is true, Y ..." contrasts; "while I slept" tells the time. A
    while-clause is read as contrast when it has its own subject and stands in
    the present, the perfect or with a modal, and its verb is not "-ing"."""
    for t in doc:
        if t.lower_ in {"while", "whilst"} and t.dep_ in {"mark", "advmod"}:
            v = t.head
            tags = {v.tag_} | {c.tag_ for c in v.children if c.dep_ in {"aux", "auxpass"}}
            if has_subject(v) and tags & {"VBZ", "VBP", "MD"} and v.tag_ != "VBG":
                return True
    return False


def argument_cues(doc) -> set[str]:
    """Which argument steps a parsed sentence signals openly."""
    from .reference_sources import credits_source

    s = doc.text
    out = set()
    if _ASKS.search(s):
        out.add("question")
    if _CONTRASTS.search(s) or _but_contrast(doc) or _while_contrast(doc):
        out.add("contrast")
    if _CONCLUDES.search(s):
        out.add("conclusion")
    if _SUPPORTS.search(s) or credits_source(s):
        out.add("evidence")
    if _POSITION.search(s):
        out.add("position")
    return out


def structural_centrist_penalty(text: str) -> float | None:
    """Share of sentences with an open cue for a question, a contrast, a
    conclusion, evidence or an example, or the writer's own position.

    A "but" counts at the start or before a clause or verb phrase of its own
    ("he tried but failed"), not in "not only ... but" or "everyone but Sam".
    "While" counts only as contrast (see ``_while_contrast``). Naming or citing
    a source counts as evidence; "because" gives a reason, not evidence, and
    does not count. "We believe" is a shared creed, not a stated position."""
    docs = [d for para in paper(text).docs for d in para]
    if not docs:
        return None
    return sum(bool(argument_cues(d)) for d in docs) / len(docs)


# -- thematic_progression_score ----------------------------------------------

_TIME_NOUNS = frozenset(
    "time day morning evening night week month year moment hour afternoon summer winter".split()
)


def _opening_and_end(doc) -> tuple[list, list]:
    """Tokens before the main verb group, and tokens after the main verb. A
    sentence that opens with its verb has no opening."""
    root = next(t for t in doc if t.dep_ == "ROOT")
    start = min(
        [root.i] + [c.i for c in root.children if c.dep_ in {"aux", "auxpass"} and c.i < root.i]
    )
    return list(doc[:start]), list(doc[root.i + 1 :])


def picks_up(before, after) -> bool:
    opening, _ = _opening_and_end(after)
    _, end = _opening_and_end(before)
    end = end or list(before)[len(before) // 2 :]
    last = {base_form(t) for t in end if is_content(t)}
    if any(is_content(t) and base_form(t) in last for t in opening):
        return True
    for t in opening:
        w = t.lower_
        if w in {"this", "these"} and t.tag_ in {"DT", "PDT"}:
            if not (t.dep_ == "det" and t.head.lemma_.lower() in _TIME_NOUNS):
                return True
        if w == "such" and (t.dep_ in SUBJECT or t.head.pos_ in {"NOUN", "PROPN"}):
            if t.i + 1 < len(after) and after[t.i + 1].lower_ != "as":
                return True
        if w == "it" and t.dep_ in SUBJECT and not _points_forward_or_nowhere(t):
            if any(n.tag_ in {"NN", "NNP"} and n.ent_type_ != "PERSON" for n in end):
                return True
    return False


def thematic_progression_score(text: str) -> float | None:
    """Share of neighbouring sentence pairs, inside a paragraph, where the
    opening of the second (what stands before its main verb) picks up the end
    of the first (what follows its main verb): a content word repeated in any
    form of the same dictionary word, "this/these/such" alone or with a noun
    (not "this morning"), or "it" as subject when the end holds a singular noun
    that is not a person. A pair across a paragraph break is not counted."""
    pairs = [(a, b) for para in paper(text).docs for a, b in zip(para, para[1:], strict=False)]
    if not pairs:
        return None
    return sum(picks_up(a, b) for a, b in pairs) / len(pairs)


# -- conclusion_strategy_score -----------------------------------------------

_SUMS_UP = re.compile(
    r"\b(?:in (?:conclusion|sum|summary|short|brief|closing)|to (?:sum up|conclude|summarize|"
    r"summarise|recapitulate)|all in all|on the whole|taken together|"
    r"as (?:we|i) have (?:seen|shown|argued|said)|"
    r"(?:we|i) have (?:seen|shown|argued|considered|examined|traced)|"
    r"(?:this|the present) (?:paper|essay|study|chapter) has|"
    r"as (?:has been )?(?:shown|argued) above)\b|"
    r"(?:^|[.!?] )(?:overall|ultimately|in the end),",
    re.I,
)
_DRAWS = re.compile(
    r"\b(?:therefore|hence|consequently|accordingly|as a result|it follows|"
    r"for (?:this|these) reasons?|(?:this|which|that) means|implications?|implies)\b|"
    r"\bthus\b(?! far)|"
    r"(?:^|[.!?;:] )(?:and )?so,? (?=(?:i|we|you|he|she|it|they|the|this|let)\b)|"
    r"\b(?:we|you|christians|believers|churches|pastors|readers|the church) "
    r"(?:must|should|ought|need to)\b|\blet us\b",
    re.I,
)
_OPENS = re.compile(
    r"\?|\b(?:remains? (?:to be|open|unclear|unanswered|unsettled)|open question|"
    r"further (?:research|study|work|inquiry|questions?)|future (?:research|study|work|studies)|"
    r"yet to be (?:seen|answered|shown|settled)|question (?:remains|is whether|for another))\b",
    re.I,
)


def conclusion_strategy_score(text: str) -> float | None:
    """Of three closing moves, the share the last prose paragraph makes: sums
    up, draws a consequence (what follows, or what "we must" do), opens a
    question. 0, 1/3, 2/3 or 1. The definition does not say how the three become
    one number; counting them keeps it one direction. None below two
    paragraphs, since a single paragraph is not a conclusion."""
    paras = paper(text).paragraphs
    if len(paras) < 2:
        return None
    last = " ".join(paras[-1])
    return sum(bool(r.search(last)) for r in (_SUMS_UP, _DRAWS, _OPENS)) / 3


# -- theological_register_score ----------------------------------------------

# Words that belong to Christian theology wherever they stand (glossary
# headings, e.g. Grenz, Guretzki & Nordling 1999), by dictionary form.
_THEOLOGY = frozenset(
    """
    god godhead christ jesus messiah messianic gospel sanctification sanctify
    glorification atonement atone propitiation expiation salvation soteriology
    soteriological sin sinful sinner sinfulness repentance repent predestination
    predestine predestinate foreordain incarnation incarnate trinity trinitarian
    triune resurrection eschatology eschaton eschatological ecclesiology
    ecclesiological ecclesial christology christological pneumatology sacrament
    sacramental baptism baptismal baptize baptise eucharist eucharistic liturgy
    liturgical scripture scriptural exegesis exegetical hermeneutic hermeneutics
    hermeneutical theology theological theologian creed creedal heresy heretical
    apostle apostolic apostolicity prophet prophetic righteousness holiness
    godliness ungodly godly crucifixion crucify imputation impute apostasy
    biblical bible epistle pentecost pentecostal evangelical protestant catholic
    calvinist arminian lutheran augustinian pelagian semi-pelagian monergism
    synergism justifier unregenerate regenerate regeneration redeemer saviour
    savior sovereign-grace deity divinity christian christianity christendom
    discipleship sermon preach preacher church prayer pray worship holy divine
    heaven hell satan devil angel blasphemy benediction doxology sanctity
    sabbath pastor pastoral parish bishop clergy congregation monotheism
    """.split()
)
# Words with an everyday sense too ("justify the expense", "the election of a
# senator"). They count only next to a plain theological word: in the same
# sentence or the one before or after.
_TWO_SENSES = frozenset(
    """
    grace faith faithful justification justify redemption redeem reconciliation
    reconcile covenant election elect providence sovereignty canon canonical
    revelation inspiration inerrancy confession confess orthodoxy orthodox
    doctrine doctrinal ministry minister prophecy lord spirit kingdom damnation
    mercy forgiveness forgive pardon sacrifice righteous unrighteous adoption
    perseverance depravity creator creation eternal eternity immortal soul demon
    testament reformed reformation communion piety pious conversion convert
    believer glory glorify bless blessing disciple gentile fall cross law flesh
    salvific father son saint calling
    """.split()
)
# Of these, too common even beside theology: they need a capital.
_NEEDS_CAPITAL = frozenset("father son spirit lord fall cross creator word".split())
_HUMAN_VERB = frozenset(
    """
    say ask tell reply answer go walk run come smile laugh cry nod sit stand look
    drive call write live work marry buy open close leave arrive wake
    """.split()
)


def _is_person(t) -> bool:
    """Grace, Christian, Faith, Bishop ... used as somebody's name: next to
    another plain name, or a capitalised subject doing what only a person does."""
    if t.text[0].islower() or t.lower_ not in {"grace", "christian", "faith", "bishop", "pope"}:
        return False
    doc = t.doc
    nxt = doc[t.i + 1] if t.i + 1 < len(doc) else None
    prev = doc[t.i - 1] if t.i else None
    if nxt is not None and nxt.pos_ == "PROPN" and nxt.lemma_.lower() not in _THEOLOGY:
        return t.lower_ != "bishop"
    if prev is not None and prev.text in {"Mr.", "Mrs.", "Miss", "Dr.", "Ms."}:
        return True
    return (
        t.dep_ in SUBJECT
        and t.head.lemma_.lower() in _HUMAN_VERB
        and (prev is None or prev.pos_ != "DET")
    )


def _theology_hits(doc) -> tuple[int, int]:
    plain = double = 0
    for t in doc:
        forms = {base_form(t), t.lower_}
        if _is_person(t):
            continue
        if forms & _THEOLOGY:
            plain += 1
        elif forms & _TWO_SENSES:
            if forms & _NEEDS_CAPITAL and (t.text[0].islower() or t.i == 0):
                continue
            around = doc[max(0, t.i - 2) : t.i + 2].text
            if re.search(r"\b(?:[Gg]ood faith|[Mm]y [Ll]ord|House of Lords|Lord [A-Z])", around):
                continue
            double += 1
    return plain, double


def theological_register_score(text: str) -> float | None:
    """Words from a fixed list of Christian theology terms per 100 words.

    Plain terms ("sacrament", "God") always count. Terms with an everyday sense
    ("justify", "election", "grace") count only when a plain term stands in the
    same sentence or a neighbouring one; "Father", "Spirit" and "Lord" also need
    a capital. A person called Grace or Christian is not counted."""
    p = paper(text)
    if not p.n_words:
        return None
    found = [_theology_hits(d) for para in p.docs for d in para]
    hits = 0
    for i, (plain, double) in enumerate(found):
        near = any(x for x, _ in found[max(0, i - 1) : i + 2])
        hits += plain + (double if near else 0)
    return 100.0 * hits / p.n_words


# -- list_marker_preference --------------------------------------------------

_ORDER = {
    "first": 1, "firstly": 1, "second": 2, "secondly": 2, "third": 3, "thirdly": 3,
    "fourth": 4, "fourthly": 4, "fifth": 5, "fifthly": 5, "sixth": 6, "sixthly": 6,
    "finally": 99, "lastly": 99, "last": 99,
}  # fmt: skip
_ORDINAL = re.compile(
    r"(?:^|(?<=[;:.,] )|(?<=-- )|(?<=\band )|(?<=\bbut ))(?:in the )?"
    r"(?P<w>first|second|third|fourth|fifth|sixth|last|finally)(?P<ly>ly)?"
    r"(?: place)?(?P<end>,|(?= (?:we|i|he|she|it|they|you|there|the|this|let)\b))",
    re.I,
)
_RUN_IN = re.compile(r"(?<![\w)])\((\d{1,2}|[a-h]|i{1,3}|iv|v)\)(?=\s*[A-Za-z])")
_NUMERAL = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5}


def _marker_rank(m: re.Match) -> tuple[str, int]:
    if m["bullet"]:
        return "bullet", 0
    if m["num"]:
        return "num", int(m["num"])
    if m["low"]:
        return "letter", ord(m["low"]) - 96
    if m["cap"]:
        return "capital", ord(m["cap"]) - 64
    r = (m["rom"] or m["urom"]).lower()
    value = {"i": 1, "v": 5, "x": 10}
    n = sum(
        -value[c] if any(value[d] > value[c] for d in r[k + 1 : k + 2]) else value[c]
        for k, c in enumerate(r)
    )
    return ("roman" if m["rom"] else "ROMAN"), n


def _runs(ranks: list[int]) -> int:
    """Items that belong to a run of two or more in order (1, 2, ...; "finally"
    closes any run)."""
    total = 0
    run = 0
    prev = 0
    for r in [*ranks, 1]:
        if run and (r == prev + 1 or (r == 99 and prev != 99)):
            run += 1
        else:
            total += run if run >= 2 else 0
            run = 1 if r == 1 else 0
        prev = r
    return total


def _list_items(text: str) -> tuple[int, int]:
    """(set out with a marker, written inside sentences)."""
    from .plain_text import ITEM

    p = paper(text)
    laid: dict[str, list[int]] = {}
    bullets = 0
    for b in p.blocks:
        if b.kind in {"note", "quote"}:
            continue
        for line in b.lines:
            m = ITEM.match(line)
            if m:
                kind, rank = _marker_rank(m)
                if kind == "bullet":
                    bullets += 1
                else:
                    laid.setdefault(kind, []).append(rank)
    set_out = (bullets if bullets >= 2 else 0) + sum(_runs(r) for r in laid.values())
    ordinals = [_ORDER[m["w"].lower()] for s in p.sentences for m in _ORDINAL.finditer(s)]
    run_in: list[int] = []
    for s in p.sentences:
        for m in _RUN_IN.finditer(s):
            v = m.group(1)
            run_in.append(int(v) if v.isdigit() else _NUMERAL.get(v) or ord(v) - 96)
    return set_out, _runs(ordinals) + _runs(run_in)


def list_marker_preference(text: str) -> float | None:
    """Of all list items, the share written inside sentences rather than set
    out on lines of their own with a number, letter or bullet.

    Inside sentences: "First, ... Second, ... Finally, ..." opening a sentence or
    clause, and run-in "(1) ... (2) ...". Items count only in a run of two or
    more in order, so "First, a word of thanks" alone or one "1." is not a list.
    "The first reason ... the second reason" is ordinary description and is
    not counted. None below 2 items."""
    set_out, inside = _list_items(text)
    if set_out + inside < 2:
        return None
    return inside / (set_out + inside)


# -- citation_style_consistency ----------------------------------------------


def citation_style_consistency(text: str) -> float | None:
    """Share of citation markers in the most used of four formats: author and
    date; author and page (a bare page too); note (footnote marks, ibid.);
    scripture or play (chapter and verse, act and scene).

    A signal phrase is not a format, but the year or page after it is, and a
    verse given in running text ("John 3:16 says") is a marker like the same
    verse in brackets. None below 3 markers."""
    from .reference_sources import all_citations

    counts = Counter(c.form for c in all_citations(text) if c.form)
    n = sum(counts.values())
    return max(counts.values()) / n if n >= 3 else None


REFERENCES: dict = {
    "theological_register_score": {"fn": theological_register_score, "same_units": False},
    "conclusion_strategy_score": {"fn": conclusion_strategy_score, "same_units": False},
    "list_marker_preference": {"fn": list_marker_preference, "same_units": False},
    "citation_style_consistency": {"fn": citation_style_consistency, "same_units": False},
    "pronoun_reference_density": {"fn": pronoun_reference_density, "same_units": False},
    "sentence_opener_variety": {"fn": sentence_opener_variety, "same_units": True},
    "avg_paragraph_length": {"fn": avg_paragraph_length, "same_units": True},
    "thematic_progression_score": {"fn": thematic_progression_score, "same_units": False},
    "lexical_chain_density": {"fn": lexical_chain_density, "same_units": False},
    "cohesion_device_ratio": {"fn": cohesion_device_ratio, "same_units": False},
    "structural_centrist_penalty": {"fn": structural_centrist_penalty, "same_units": False},
    "semantic_field_dispersion": {"fn": semantic_field_dispersion, "same_units": False},
}
