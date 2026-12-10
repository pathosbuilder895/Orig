"""Reference implementations for the "rhythm" group of whole-paper habits.

Written from each habit's plain name and teacher meaning only, without the
engine's code. Each entry: ``code: {"fn": text -> float | None,
"same_units": bool}``.

Shared choices (simple, documented, the same for every habit here):

* Cleaning: control characters (page markers) are dropped; everything from a
  line that is only "References", "Bibliography", "Works Cited", "Notes" or
  "Endnotes" to the end is cut; short lines (under 10 words) that do not end
  in sentence punctuation are taken as headings or title-block lines and cut.
* Paragraphs: blocks separated by a blank line; if there is only one such
  block, each non-empty line is a paragraph.
* Syllables: vowel-group count with the usual silent-e and "-le" fixes
  (no pronouncing dictionary is installed, so all sound habits below are
  spelling-based approximations).
* Stress: one primary stress per word from textbook rules. A one-syllable
  word is stressed when it is a content word (noun, verb, adjective, adverb,
  number) and unstressed when it is a function word (Selkirk 1984 on
  function-word reduction); longer words take stress from their suffix
  (e.g. -tion, -ic on the syllable before it; -ity, -ical two before the end;
  -ee, -eer, -ese on the last), otherwise two-syllable verbs on the second,
  other two-syllable words on the first, and longer words on the
  antepenult (Chomsky & Halle 1968, English Latinate stress rule).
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
# Cleaning and splitting
# --------------------------------------------------------------------------

_BIB = re.compile(
    r"^\s*(references|bibliography|works cited|notes|endnotes)\s*:?\s*$",
    re.I | re.M,
)
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f]")


def _clean(text: str) -> str:
    text = _CTRL.sub("", text)
    m = _BIB.search(text)
    if m and m.start() > len(text) * 0.4:
        text = text[: m.start()]
    keep = []
    for line in text.split("\n"):
        s = line.strip()
        if s and len(s.split()) < 10 and not re.search(r"[.!?:\"'”)]$", s):
            continue
        keep.append(line)
    return "\n".join(keep).strip()


def _paragraphs(clean: str) -> list[str]:
    blocks = [b.strip() for b in re.split(r"\n\s*\n", clean) if b.strip()]
    if len(blocks) < 2:
        blocks = [ln.strip() for ln in clean.split("\n") if ln.strip()]
    return [" ".join(b.split()) for b in blocks]


@lru_cache(maxsize=8)
def _parsed(text: str):
    """Paragraphs of the cleaned text, each parsed by spaCy."""
    return [_nlp()(p) for p in _paragraphs(_clean(text))]


def _sentences(text: str):
    """(paragraph index, spaCy sentence) for each sentence with a word."""
    out = []
    for i, doc in enumerate(_parsed(text)):
        for s in doc.sents:
            if any(t.is_alpha for t in s):
                out.append((i, s))
    return out


# --------------------------------------------------------------------------
# Syllables and stress
# --------------------------------------------------------------------------

_VOWELS = re.compile(r"[aeiouy]+")


def _syllables(word: str) -> int:
    w = word.lower()
    w = re.sub(r"[^a-z]", "", w)
    if not w:
        return 0
    n = len(_VOWELS.findall(w))
    if w.endswith("e") and not w.endswith(("le", "ee", "ye")) and n > 1:
        n -= 1
    if w.endswith("le") and len(w) > 2 and w[-3] not in "aeiouy" and n == 1:
        n += 1
    return max(n, 1)


_CONTENT = {"NOUN", "PROPN", "VERB", "ADJ", "ADV", "NUM", "INTJ"}
# (suffix, stressed syllable counted back from the end: 1 = last)
_SUFFIX_STRESS = [
    (("ee", "eer", "ese", "ique", "ette", "oon", "esque"), 1),
    (("tion", "sion", "cian", "ic", "ial", "ious", "eous", "ian", "ient"), 2),
    (("ity", "ical", "ify", "graphy", "logy", "ometer", "ety", "ative"), 3),
]


def _stress(token) -> list[int]:
    """0/1 per syllable of one word: 1 = the stressed syllable."""
    n = _syllables(token.text)
    if n == 0:
        return []
    if n == 1:
        return [1 if token.pos_ in _CONTENT and not token.is_stop else 0]
    w = token.text.lower()
    back = None
    for suffixes, k in _SUFFIX_STRESS:
        if w.endswith(suffixes):
            back = k
            break
    if back is None:
        if n == 2:
            back = 1 if token.pos_ == "VERB" else 2
        else:
            back = 3
    pos = max(n - back, 0)
    return [1 if i == pos else 0 for i in range(n)]


def _sentence_stress(sent) -> list[int]:
    out: list[int] = []
    for t in sent:
        if t.is_alpha:
            out.extend(_stress(t))
    return out


def _entropy(counts: Counter) -> float:
    total = sum(counts.values())
    return -sum(c / total * math.log2(c / total) for c in counts.values() if c)


def _cv(values) -> float | None:
    a = np.asarray(values, float)
    if len(a) < 2 or a.mean() == 0:
        return None
    return float(a.std() / a.mean())


# --------------------------------------------------------------------------
# Habits
# --------------------------------------------------------------------------


def metric_flatness_score(text: str) -> float | None:
    """Rhythm evenness across paragraphs: how alike the paragraphs' rhythm is.

    Rhythm of a paragraph = its mean syllables per sentence. Evenness =
    1 / (1 + coefficient of variation of that mean across paragraphs), so 1 is
    perfectly even. Needs 2 paragraphs with a sentence. Vague habit: this is
    the most defensible single reading (rhythm as sentence length in
    syllables, Crystal 2003 on prose rhythm).
    """
    per: dict[int, list[int]] = {}
    for i, s in _sentences(text):
        per.setdefault(i, []).append(sum(_syllables(t.text) for t in s if t.is_alpha))
    means = [np.mean(v) for v in per.values()]
    cv = _cv(means)
    return None if cv is None else 1.0 / (1.0 + cv)


_PAUSE = re.compile(r"[,;:\u2014\u2013.!?]|\s-{1,2}\s|--")


def breath_group_regularity(text: str) -> float | None:
    """Even spacing between pauses: how alike the stretches of words between
    pause marks (comma, semicolon, colon, dash, sentence end) are.

    Value = 1 / (1 + coefficient of variation of words per stretch); 1 is
    perfectly even. Breath group as the stretch between punctuated pauses
    (Chafe 1994 intonation units, approximated by punctuation).
    """
    clean = " ".join(_paragraphs(_clean(text)))
    lens = [len(re.findall(r"[A-Za-z']+", seg)) for seg in _PAUSE.split(clean)]
    lens = [n for n in lens if n > 0]
    if len(lens) < 5:
        return None
    cv = _cv(lens)
    return None if cv is None else 1.0 / (1.0 + cv)


def arc_resolution_score(text: str) -> float | None:
    """Shorter sentences toward the end: how much shorter (in words) the last
    fifth of the paper's sentences are than the rest.

    Value = (mean words per sentence in the first four fifths - same in the
    last fifth) / the first; positive means the paper's sentences shorten at
    the end. Needs 10 sentences.
    """
    lens = [sum(1 for t in s if t.is_alpha) for _, s in _sentences(text)]
    if len(lens) < 10:
        return None
    cut = len(lens) - max(len(lens) // 5, 1)
    head, tail = np.mean(lens[:cut]), np.mean(lens[cut:])
    return float((head - tail) / head) if head else None


def _endings(text: str, k: int) -> list[tuple[int, ...]]:
    out = []
    for _, s in _sentences(text):
        st = _sentence_stress(s)
        if len(st) >= k:
            out.append(tuple(st[-k:]))
    return out


def clausula_type_consistency(text: str) -> float | None:
    """Same rhythm at sentence ends: share of sentences whose last four
    syllables have the writer's most common stressed/unstressed pattern.

    Clausula = the rhythmic cadence closing a sentence (Cicero, Orator;
    cursus in medieval prose, Clark 1910), here the stress pattern of the
    final four syllables. Needs 5 sentences.
    """
    ends = _endings(text, 4)
    if len(ends) < 5:
        return None
    return Counter(ends).most_common(1)[0][1] / len(ends)


def clausula_shape_preference(text: str) -> float | None:
    """Light or heavy sentence endings: mean share of stressed syllables among
    each sentence's last four syllables (higher = heavier endings).

    Vague habit: "heavy" is read as stress-dense, after the classical contrast
    of long-syllable (heavy) and short-syllable (light) cadences (Cicero,
    Orator 212-218). Needs 5 sentences.
    """
    ends = _endings(text, 4)
    if len(ends) < 5:
        return None
    return float(np.mean([sum(e) / 4 for e in ends]))


def clausulae_consistency(text: str) -> float | None:
    """Steady final-syllable stress: share of sentences ending the writer's
    usual way, on a stressed or on an unstressed final syllable (masculine
    vs feminine ending, standard prosody terms). Needs 5 sentences."""
    ends = _endings(text, 1)
    if len(ends) < 5:
        return None
    return Counter(ends).most_common(1)[0][1] / len(ends)


def stress_entropy_unigram(text: str) -> float | None:
    """Balance of stressed syllables: Shannon (1948) entropy, in bits, of the
    stressed/unstressed split over all syllables (1.0 = half and half)."""
    c: Counter = Counter()
    for _, s in _sentences(text):
        c.update(_sentence_stress(s))
    if sum(c.values()) < 20:
        return None
    return _entropy(c)


def stress_entropy_bigram(text: str) -> float | None:
    """Variety in syllable rhythm: Shannon (1948) entropy, in bits, of the
    four syllable-to-syllable transitions (stressed or unstressed followed by
    stressed or unstressed), within sentences. Maximum 2.0."""
    c: Counter = Counter()
    for _, s in _sentences(text):
        st = _sentence_stress(s)
        c.update(zip(st, st[1:], strict=False))
    if sum(c.values()) < 20:
        return None
    return _entropy(c)


def breath_group_variance(text: str) -> float | None:
    """Variation in syllables per sentence: coefficient of variation (standard
    deviation / mean) of each sentence's syllable count, so a mix of long and
    short sentences scores high whatever the average length. Needs 3
    sentences."""
    lens = [sum(_syllables(t.text) for t in s if t.is_alpha) for _, s in _sentences(text)]
    return _cv(lens) if len(lens) >= 3 else None


# Long vowel spellings (phonics convention: vowel teams and diphthongs that
# spell a long vowel, Moats 2010 "Speech to Print").
_LONG_TEAMS = re.compile(r"(ai|ay|ee|ea|ei|ey|ie|igh|oa|oe|ow|oo|ue|ew|ui|oi|oy|ou|au|aw)")
_MAGIC_E = re.compile(r"[aeiou][^aeiouy]e$")


def vowel_sonority_ratio(text: str) -> float | None:
    """Share of long vowel sounds: of all vowel sounds (spelling-based vowel
    groups), the share spelled as a long vowel: a vowel team or diphthong
    (ee, ai, oa, ow, igh, ...), a silent-e pattern (make, hope), or a lone
    open vowel ending a one-syllable word (go, he, my). Spelling-based
    approximation; no pronouncing dictionary is available."""
    total = long_ = 0
    for _, s in _sentences(text):
        for t in s:
            if not t.is_alpha:
                continue
            w = t.text.lower()
            groups = _VOWELS.findall(w)
            n = _syllables(w)
            total += n
            k = sum(1 for g in groups if _LONG_TEAMS.search(g))
            if _MAGIC_E.search(w):
                k += 1
            if n == 1 and re.fullmatch(r"[^aeiouy]+[aeiouy]", w):
                k += 1
            long_ += min(k, n)
    return long_ / total if total >= 50 else None


# Nouns usually used without an article (common uncountables).
_MASS = set(
    "information advice knowledge research evidence work money time water "
    "education health society history nature life love music art science "
    "language english literature culture power freedom justice truth faith "
    "grace god christ man mankind humanity religion philosophy theology "
    "government politics law equipment furniture news homework progress "
    "experience understanding behaviour behavior communication access "
    "attention importance development support data".split()
)
_DETS = {"det", "poss", "nummod", "nmod:poss"}


def article_omission_rate(text: str) -> float | None:
    """Likely missing a, an, the: share of singular common nouns heading a
    noun phrase with no article, determiner, possessive, number or
    quantifier, where English normally needs one ("I went to store").

    Rule from the count-noun requirement (Quirk et al. 1985 sec. 5.52;
    Biber et al. 1999): a singular count noun needs a determiner. Excluded,
    because they are fine bare: plural, proper and mass nouns (a short list
    plus -ness/-ism/-ship/-hood), nouns modifying another noun, nouns in
    lists after a determined first item cannot be told apart and are kept.
    Needs 20 eligible nouns.
    """
    eligible = bare = 0
    for _, s in _sentences(text):
        for t in s:
            if t.tag_ != "NN" or t.dep_ in {"compound", "npadvmod"}:
                continue
            lem = t.lemma_.lower()
            if lem in _MASS or lem.endswith(("ness", "ism", "ship", "hood")):
                continue
            eligible += 1
            has_det = any(c.dep_ in _DETS or c.tag_ in {"PRP$", "WP$", "CD"} for c in t.children)
            if not has_det and t.dep_ == "conj":
                has_det = any(c.dep_ in _DETS for c in t.head.children)
            if not has_det:
                bare += 1
    return bare / eligible if eligible >= 20 else None


def semantic_field_concentration(text: str) -> float | None:
    """How related the main nouns are: Simpson's (1949) concentration index
    over noun lemmas, sum n(n-1) / N(N-1): the chance two noun occurrences
    drawn at random are the same noun.

    Approximation: no word-meaning model is available, so relatedness is
    read as lexical repetition (Halliday & Hasan 1976 reiteration), not as
    meaning similarity (ship/wave/sailor count as different). Needs 20 nouns.
    """
    c = Counter(
        t.lemma_.lower() for _, s in _sentences(text) for t in s if t.pos_ == "NOUN" and t.is_alpha
    )
    n = sum(c.values())
    if n < 20:
        return None
    return sum(k * (k - 1) for k in c.values()) / (n * (n - 1))


_SUBJ = {"nsubj", "nsubjpass", "expl"}
_SAY = {"say", "write", "argue", "note", "claim", "think", "ask", "reply", "add"}


def _is_comma_splice(sent) -> bool:
    """Two independent clauses joined by a comma alone (Quirk et al. 1985
    sec. 1.47 on comma splices): two finite clauses, each with its own
    subject, with only a comma between them, no conjunction or subordinator.
    Either clause may be the parser's main clause; "..., he said" and
    sentences with quotation marks are left out."""
    root = sent.root
    doc = sent.doc
    if not any(c.dep_ in _SUBJ for c in root.children):
        return False
    if any(t.text in {'"', "\u201c", "\u201d"} for t in sent):
        return False
    for v in root.children:
        if v.dep_ not in {"conj", "parataxis", "ccomp"}:
            continue
        if not any(c.dep_ in _SUBJ for c in v.children):
            continue
        if any(c.dep_ in {"cc", "mark"} for c in v.children):
            continue
        if v.i > root.i:
            left = v.left_edge
            if any(c.dep_ == "cc" and root.i < c.i < v.i for c in root.children):
                continue
            if left.i > 0 and doc[left.i - 1].text == "," and left.tag_ not in {"WDT", "WP", "WRB"}:
                return True
        else:
            right = v.right_edge
            nxt = doc[right.i + 1] if right.i + 1 < len(doc) else None
            if nxt is not None and nxt.text == "," and root.lemma_.lower() not in _SAY:
                if not any(c.dep_ == "mark" for c in root.children):
                    return True
    return False


def error_topology_consistency(text: str) -> float | None:
    """Where comma splices fall: share of the writer's comma splices that sit
    in the same third (beginning, middle or end) of their paragraph, by
    sentence position. Needs 2 comma splices; 1/3 is no preference."""
    per: dict[int, list] = {}
    for i, s in _sentences(text):
        per.setdefault(i, []).append(s)
    where = []
    for sents in per.values():
        for j, s in enumerate(sents):
            if _is_comma_splice(s):
                where.append(min(int(3 * j / len(sents)), 2))
    if len(where) < 2:
        return None
    return Counter(where).most_common(1)[0][1] / len(where)


_PERSONAL = {"i", "you", "he", "she", "we", "they", "me", "him", "her", "us", "them"}


def chiasmus_rate(text: str) -> float | None:
    """Mirrored sentence patterns (A-B-B-A): chiasmi per 100 sentences.

    A sentence counts when, within a 30-token span, two different words
    recur in inverted order: A .. B .. B .. A (lemma repetition, after
    Dubremetz & Nivre 2015's chiasmus candidates). Words are content-word
    lemmas (nouns, verbs, adjectives, adverbs, not stop words) plus personal
    pronouns, so "your country .. you ; you .. your country" counts.
    Needs 10 sentences.
    """
    sents = _sentences(text)
    if len(sents) < 10:
        return None
    hits = 0
    for _, s in sents:
        seq = []
        for t in s:
            lem = t.lemma_.lower()
            if t.pos_ == "PRON" and t.text.lower() in _PERSONAL:
                seq.append((t.i, t.text.lower()))
            elif t.pos_ in {"NOUN", "PROPN", "VERB", "ADJ", "ADV"} and not t.is_stop:
                seq.append((t.i, lem))
        found = False
        for a in range(len(seq)):
            for d in range(len(seq) - 1, a + 2, -1):
                if seq[d][0] - seq[a][0] > 30 or seq[d][1] != seq[a][1]:
                    continue
                mid = [w for _, w in seq[a + 1 : d] if w != seq[a][1]]
                for b in range(len(mid)):
                    if mid[b] in mid[b + 1 :]:
                        found = True
                        break
                if found:
                    break
            if found:
                break
        hits += found
    return 100.0 * hits / len(sents)


_CONTRAST = re.compile(r"\b(but|however|yet|although|though|whereas|nevertheless|still)\b", re.I)


def catastrophe_index(text: str) -> float | None:
    """Loose ends across paragraphs: how mixed the paper is between
    paragraphs that end open and paragraphs that end resolved.

    A paragraph ends open when its last sentence is a question, ends in an
    ellipsis or dash, or turns on a contrast word (but, however, yet,
    although, ...) (Labov 1972: a narrative's complicating action vs
    resolution, applied to paragraph closes). With p the share of open
    paragraphs, value = 4 p (1 - p): 0 when all paragraphs end alike, 1 when
    half are left open. Vague habit; this is the most defensible reading of
    "some leave tension unresolved while others resolve it". Needs 3
    paragraphs.
    """
    last: dict[int, str] = {}
    for i, s in _sentences(text):
        last[i] = s.text.strip()
    if len(last) < 3:
        return None
    open_ = sum(
        1
        for s in last.values()
        if s.endswith(("?", "...", "\u2026", "\u2014", "-")) or _CONTRAST.search(s)
    )
    p = open_ / len(last)
    return 4 * p * (1 - p)


REFERENCES: dict = {
    "metric_flatness_score": {"fn": metric_flatness_score, "same_units": False},
    "breath_group_regularity": {"fn": breath_group_regularity, "same_units": False},
    "arc_resolution_score": {"fn": arc_resolution_score, "same_units": False},
    "clausula_type_consistency": {"fn": clausula_type_consistency, "same_units": False},
    "vowel_sonority_ratio": {"fn": vowel_sonority_ratio, "same_units": False},
    "clausula_shape_preference": {"fn": clausula_shape_preference, "same_units": False},
    "article_omission_rate": {"fn": article_omission_rate, "same_units": False},
    "semantic_field_concentration": {"fn": semantic_field_concentration, "same_units": False},
    "error_topology_consistency": {"fn": error_topology_consistency, "same_units": False},
    "chiasmus_rate": {"fn": chiasmus_rate, "same_units": False},
    "breath_group_variance": {"fn": breath_group_variance, "same_units": False},
    "clausulae_consistency": {"fn": clausulae_consistency, "same_units": False},
    "stress_entropy_unigram": {"fn": stress_entropy_unigram, "same_units": False},
    "stress_entropy_bigram": {"fn": stress_entropy_bigram, "same_units": False},
    "catastrophe_index": {"fn": catastrophe_index, "same_units": False},
}
