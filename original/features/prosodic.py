"""
features/prosodic.py — Tiers 13–15: Deep Prosodic & Lexical Architecture

Fifteen new features that extend the existing pipeline with genuinely
unbeatable stylometric signals.  No other authorship system measures these.

Tier 13 — Prosodic Depth (items 1, 2, 3, 4, 5, 11)
─────────────────────────────────────────────────────
  clausula_type_consistency  — consistency of sentence-final rhythmic type
  breath_group_regularity    — regularity of pause-marker-delimited spans
  vowel_sonority_ratio       — heavy-vowel density (long vowel clusters)
  arc_resolution_score       — whether narrative tension resolves at the end
  metric_flatness_score      — CV of stress density across paragraphs (low=AI)
  clausula_shape_preference  — dominant closing pattern (dactylic→trochaic→spondaic)

Tier 14 — Error Topology & Syntax (items 6, 8, 9, 10)
───────────────────────────────────────────────────────
  error_topology_consistency — positional consistency of comma-splice errors
  article_omission_rate      — determiner-less NPs per 100 words
  pronoun_ambiguity_rate     — fraction of pronouns with ambiguous antecedents
  comma_splice_rate          — comma splices per 100 sentences

Tier 15 — Lexical Architecture (items 7, 12, 13, 14, 15)
──────────────────────────────────────────────────────────
  semantic_field_concentration — concentration of top nouns into one field
  polysyndeton_ratio           — polysyndetic vs. asyndetic list ratio
  chiasmus_rate                — A-B-B-A POS-reversal patterns per 100 sent.
  latinate_ratio               — Latinate-suffix words / total content words
  nominalization_density       — -tion/-ment/-ness/-ity nominals per 100 words

All features are standalone (no baseline required) and return values
normalised to [0, 1].  NORM_BOUNDS in constants.py are set to (0.0, 1.0).

Graceful degradation: if spaCy is unavailable, features that require
dependency parsing fall back to regex/heuristic approximations.
"""

from __future__ import annotations

import gzip
import logging
import math
import re
import unicodedata
import zlib
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import feature_flags as _ff
from . import misspelt_v3 as _misspelt
from . import splices_v3 as _splices_v3
from . import text_rules as _text_rules
from .once import once_per_paper
from .tier1 import FUNCTION_POS, TextDoc, _tokenize

log = logging.getLogger(__name__)

# ── Lazy spaCy ───────────────────────────────────────────────────────────────

_nlp = None
_spacy_ok: bool | None = None


def _get_nlp():
    global _nlp, _spacy_ok
    if _spacy_ok is None:
        try:
            from .spacy_model import load_view

            _nlp = load_view(disable=("ner",))
            _spacy_ok = True
        except (ImportError, OSError):
            _nlp = None
            _spacy_ok = False
            log.debug("spaCy unavailable — prosodic Tier 14 uses heuristic fallbacks.")
    return _nlp


# ── Syllable/stress helpers (shared with tier8 but kept local) ────────────────

_LONG_VOWEL_RE = re.compile(r"[aeiou]{2,}|[aeio][yw]|[aeiou](?=[^aeiou\s]{0,1}\s)", re.I)
_VOWEL_GROUP_RE = re.compile(r"[aeiou]+", re.I)


def _syllable_groups(word: str) -> list[str]:
    """Return vowel-cluster groups as proxy syllables."""
    return _VOWEL_GROUP_RE.findall(word)


def _word_stress(word: str) -> list[int]:
    """Binary stress sequence for a word (1=stressed, 0=unstressed).

    Heuristic: penultimate stress for polysyllabic words.
    """
    groups = _syllable_groups(word)
    n = max(1, len(groups))
    stress = [0] * n
    if n == 1:
        stress[0] = 1
    # n = max(1, len(groups)) is always >= 1; when the `if` above is False,
    # n is necessarily >= 2, so this elif is always True here — the False
    # arm is unreachable.
    elif n >= 2:  # pragma: no branch
        stress[-2] = 1  # penultimate (most common English pattern)
    return stress


def _sentence_stress_tail(sentence: str, n_syllables: int = 6) -> list[int]:
    """Return last n_syllables stress values for a sentence."""
    words = [w for w in re.findall(r"[a-zA-Z']+", sentence) if re.search(r"[aeiou]", w, re.I)]
    tail: list[int] = []
    for word in reversed(words):
        syl = _word_stress(word)
        tail = list(reversed(syl)) + tail
        if len(tail) >= n_syllables:
            break
    return tail[-n_syllables:] if len(tail) >= n_syllables else tail


def _classify_clausula(stress_tail: list[int]) -> str:
    """Classify the stress tail into a clausula type.

    Classical cursus patterns (last 4-6 syllables):
      planus   — ′ × | ′ × ×   → e.g. [1,0,1,0,0]
      velox    — ′ × × | ′ × × × → e.g. [1,0,0,1,0,0]
      tardus   — ′ × × | ′ × × → e.g. [1,0,0,1,0]
      trochaic — ends ′ ×       → e.g. [...1,0]
      dactylic — ends ′ × ×     → e.g. [...1,0,0]
    """
    if len(stress_tail) < 3:
        return "short"
    tail = stress_tail[-5:]  # use last 5 syllables
    # Match patterns from most specific to least
    if len(tail) >= 5 and tail[-5:] == [1, 0, 0, 1, 0]:
        return "velox"
    if len(tail) >= 5 and tail[-5:] == [1, 0, 1, 0, 0]:
        return "planus"
    if len(tail) >= 4 and tail[-4:] == [1, 0, 0, 1]:
        return "tardus"
    if len(tail) >= 3 and tail[-3:] == [1, 0, 0]:
        return "dactylic"
    if len(tail) >= 2 and tail[-2:] == [1, 0]:
        return "trochaic"
    if len(tail) >= 2 and tail[-2:] == [0, 1]:
        return "iambic"
    return "other"


def _shannon_entropy(counts: Counter) -> float:
    total = sum(counts.values())
    if total == 0:
        return 0.0
    return -sum((c / total) * math.log2(c / total) for c in counts.values() if c > 0)


# ── TIER 13: Prosodic Depth ───────────────────────────────────────────────────


def _clausula_type_consistency(doc: TextDoc) -> float:
    """1 − normalised entropy of sentence-final clausula types.

    A writer who consistently uses the same rhythmic close (e.g. always
    trochaic) scores near 1.0; a chaotic mixture scores near 0.0.
    """
    if _ff.text_v3():  # FEATURE_SET=3: fixed tail, four ending types
        return _clausula_type_consistency_v3(doc)
    if doc.sentence_count < 3:
        return 0.5
    types: Counter = Counter()
    for sent in doc.sentences:
        tail = _sentence_stress_tail(sent, n_syllables=6)
        types[_classify_clausula(tail)] += 1
    h = _shannon_entropy(types)
    max_h = math.log2(len(types)) if len(types) > 1 else 1.0
    return float(np.clip(1.0 - h / max(max_h, 1.0), 0.0, 1.0))


def _breath_group_regularity(doc: TextDoc) -> float:
    """1 / (1 + CV) of token-span lengths between pause markers.

    Pause markers: , ; : — … (en/em dash, ellipsis).
    A writer with highly regular breath groups scores near 1.0.
    """
    if _ff.text_v3():  # FEATURE_SET=3: sentence ends are pauses too
        return _breath_group_regularity_v3(doc)
    pause_re = re.compile(r"[,;:—–…]")
    chunks = pause_re.split(doc.clean)
    # Measure token span length (words only) for each chunk
    lengths = [len(_tokenize(c)) for c in chunks if c.strip()]
    if len(lengths) < 3:
        return 0.5
    arr = np.array(lengths, dtype=float)
    cv = float(arr.std() / arr.mean()) if arr.mean() > 0 else 1.0
    return float(np.clip(1.0 / (1.0 + cv), 0.0, 1.0))


def _vowel_sonority_ratio(doc: TextDoc) -> float:
    """Ratio of heavy (long) vowel clusters to all vowel clusters.

    Long vowel approximations: digraphs (ee, ea, oo, ou, ai, ay, oa, ie,
    ue, ew, oi, oy, au, aw), and vowels before silent-e positions.
    Higher ratio = more sonorous prose style.
    """
    if _ff.text_v3():  # FEATURE_SET=3: long vowel sounds by phonics rules
        return _vowel_sonority_ratio_v3(doc)
    long_re = re.compile(r"ee|ea|oo|ou|ow|ai|ay|oa|ie|ue|ew|oi|oy|au|aw|ui|igh", re.I)
    text_lower = doc.clean.lower()
    long_count = len(long_re.findall(text_lower))
    all_count = len(_VOWEL_GROUP_RE.findall(text_lower))
    if all_count == 0:
        return 0.5
    return float(np.clip(long_count / all_count, 0.0, 1.0))


def _arc_resolution_score(doc: TextDoc) -> float:
    """Measure whether narrative tension (sentence-length) resolves.

    Compute mean sentence length per quarter of text.  Resolution pattern
    (low → high → high → low) scores near 1.0; flat or monotone rising
    scores lower.  Returns the ratio: Q4_mean / max(Q1..Q3_mean).
    """
    if _ff.text_v3():  # FEATURE_SET=3: last quarter against the mean of the rest
        return _arc_resolution_score_v3(doc)
    sents = doc.sentences
    if len(sents) < 8:
        return 0.5
    lengths = [len(_tokenize(s)) for s in sents]
    n = len(lengths)
    q = n // 4
    q1 = float(np.mean(lengths[:q])) if q > 0 else 0.0
    q2 = float(np.mean(lengths[q : 2 * q])) if q > 0 else 0.0
    q3 = float(np.mean(lengths[2 * q : 3 * q])) if q > 0 else 0.0
    q4 = float(np.mean(lengths[3 * q :])) if q > 0 else 0.0
    # Resolution: final quarter calmer (shorter) than middle
    middle_max = max(q1, q2, q3, 1.0)
    resolution_ratio = 1.0 - float(np.clip(q4 / middle_max, 0.0, 1.5)) / 1.5
    return float(np.clip(resolution_ratio, 0.0, 1.0))


def _metric_flatness_score(doc: TextDoc) -> float:
    """Coefficient of variation of stress density per paragraph.

    AI writing tends to produce metrically uniform paragraphs (low CV).
    Returns 1 − min(CV/0.4, 1.0) so that flat prose (AI-like) → 1.0,
    varied prose (human-like) → 0.0.

    This is deliberately counterintuitive: HIGH score = more suspicious.
    """
    if _ff.text_v3():  # FEATURE_SET=3: stress density from the fs3 stress rule
        return _metric_flatness_score_v3(doc)
    if not doc.paragraphs:
        return 0.5
    densities: list[float] = []
    for para_sents in doc.paragraphs:
        para_text = " ".join(para_sents)
        words = [w for w in re.findall(r"[a-zA-Z]+", para_text) if re.search(r"[aeiou]", w, re.I)]
        if not words:
            continue
        stressed = sum(1 for w in words if len(_syllable_groups(w)) >= 2)
        densities.append(stressed / len(words))
    if len(densities) < 2:
        return 0.5
    arr = np.array(densities, dtype=float)
    cv = float(arr.std() / arr.mean()) if arr.mean() > 0 else 0.0
    # Low CV (flat) → high flatness score
    flatness = float(np.clip(1.0 - cv / 0.4, 0.0, 1.0))
    return flatness


def _clausula_shape_preference(doc: TextDoc) -> float:
    """Dominant sentence-ending stress shape as a continuous value.

    Returns the weighted average of shape scores across all sentences:
      dactylic (SWW)  → 0.0  [light close]
      iambic (WS)     → 0.25
      trochaic (SW)   → 0.5  [balanced]
      spondaic (SS)   → 0.75
      planus/velox    → 1.0  [heavy rhetorical close]

    A value near 0 = dactylic style; near 1 = classical rhetorical close.
    """
    shape_scores = {
        "dactylic": 0.0,
        "short": 0.1,
        "iambic": 0.25,
        "trochaic": 0.5,
        "other": 0.5,
        "tardus": 0.65,
        "spondaic": 0.75,
        "velox": 0.9,
        "planus": 1.0,
    }
    if _ff.text_v3():  # FEATURE_SET=3: stressed share of the last four syllables
        return _clausula_shape_preference_v3(doc)
    if doc.sentence_count < 2:
        return 0.5
    scores = []
    for sent in doc.sentences:
        tail = _sentence_stress_tail(sent, n_syllables=6)
        ctype = _classify_clausula(tail)
        scores.append(shape_scores.get(ctype, 0.5))
    return float(np.clip(np.mean(scores), 0.0, 1.0))


# ── TIER 14: Error Topology & Syntax ─────────────────────────────────────────

# Heuristic comma-splice detector:
# A sentence containing `, [lowercase subject word]` where both sides
# contain a verb is a candidate comma splice.
_SUBJECT_WORDS = {
    "i",
    "he",
    "she",
    "it",
    "we",
    "they",
    "you",
    "this",
    "that",
    "these",
    "those",
    "the",
    "a",
    "an",
}
_VERB_RE = re.compile(
    r"\b(is|are|was|were|has|have|had|do|does|did|will|would|could|should|"
    r"may|might|must|can|seem|seems|seemed|appear|appears|appeared|become|"
    r"became|get|gets|got|make|makes|made|go|goes|went|take|takes|took|"
    r"show|shows|showed|provide|provides|provided|suggest|suggests|suggest)\b",
    re.I,
)


def _is_comma_splice(sentence: str) -> bool:
    """Heuristic: detect if a sentence is a comma splice."""
    # Find commas that are followed by a lowercase subject word
    parts = re.split(r",\s+", sentence)
    if len(parts) < 2:
        return False
    # Check if at least one interior comma creates a splice:
    # both sides of the comma have a subject + verb
    for i in range(len(parts) - 1):
        left = parts[i]
        right = parts[i + 1]
        first_word_right = _tokenize(right)[0].lower() if _tokenize(right) else ""
        if first_word_right not in _SUBJECT_WORDS:
            continue
        if _VERB_RE.search(left) and _VERB_RE.search(right):
            return True
    return False


def _splice_positions(doc: TextDoc) -> Counter:
    """Comma splices by where they sit in their paragraph ("early"/"mid"/"late").

    Shared with features/nothing_to_measure.py, which reports their total as
    the number of cases ``_error_topology_consistency`` had to measure.
    """
    positions: Counter = Counter()
    for para in doc.paragraphs:
        n = max(len(para), 1)
        for i, sent in enumerate(para):
            if _is_comma_splice(sent):
                frac = i / n
                if frac < 0.33:
                    positions["early"] += 1
                elif frac < 0.67:
                    positions["mid"] += 1
                else:
                    positions["late"] += 1
    return positions


def _error_topology_consistency(doc: TextDoc) -> float:
    """Positional consistency of comma-splice errors across paragraphs.

    Measures the entropy of splice positions within their paragraphs.
    A writer who always puts splices at paragraph midpoints has LOW entropy
    → high consistency (near 1.0).  Random placement → near 0.0.
    """
    if _ff.text_v3():  # FEATURE_SET=3: the fs3 splice rule, 4 placed splices
        return _error_topology_consistency_v3(doc)
    positions = _splice_positions(doc)
    total = sum(positions.values())
    if total < 2:
        return 0.5  # neutral: not enough splices to judge
    h = _shannon_entropy(positions)
    max_h = math.log2(3)  # 3 bins
    return float(np.clip(1.0 - h / max_h, 0.0, 1.0))


def _article_omission_rate(doc: TextDoc) -> float:
    """Rate of likely article-omission sites per 100 words.

    Heuristic: count occurrences where a preposition (in, on, at, of, to,
    by, with, for, from) is directly followed by an adjective or noun
    (title-cased or in a known pattern) without a DET between them.

    Uses spaCy if available for accurate DET detection; falls back to regex.
    """
    if doc.word_count < 10:
        return 0.0
    if _ff.text_v3():  # FEATURE_SET=3: singular count nouns, whole paper
        return _article_omission_rate_v3(doc)

    nlp = _get_nlp()
    if nlp:
        # Use spaCy dependency parse: count det-less singular common nouns
        # that are governed by a preposition (an article-drop position).
        try:
            spacy_doc = nlp(doc.clean[:4000])  # truncate for speed
            omissions = 0
            prep_governed: set = set()  # token indices that are in prep phrase
            for tok in spacy_doc:
                # Mark tokens whose head is a preposition
                if tok.head.pos_ == "ADP":
                    prep_governed.add(tok.i)
            for tok in spacy_doc:
                # A common singular noun in a prepositional phrase without DET subtree
                if (
                    tok.pos_ == "NOUN"
                    and tok.i in prep_governed
                    and not tok.text.endswith("s")  # rough singular check
                    and not any(c.pos_ == "DET" for c in tok.children)
                ):
                    omissions += 1
            total_words = len(doc.words)
            # Normalise: ceiling at 20 per 100 words (very high ESL rate)
            return float(np.clip(omissions / max(total_words, 1) * 100, 0.0, 20.0)) / 20.0
        except Exception:
            pass

    # Regex fallback: bare singular nouns directly after spatial/temporal prepositions
    # (excluding mass nouns heuristic: words < 5 chars that are very common)
    prep_re = re.compile(
        r"\b(in|on|at|during|within|throughout)\s+"
        r"(?!(?:the|a|an|this|that|these|those|his|her|its|my|our|their|your|his|all|some|any)\b)"
        r"([a-z]{5,})\b"  # only longer words (less likely to be mass nouns)
    )
    matches = len(prep_re.findall(doc.clean.lower()))
    # Normalise: ceiling at 15 per 100 words
    return float(np.clip(matches / max(doc.word_count, 1) * 100, 0.0, 15.0)) / 15.0


def _pronoun_ambiguity_rate(doc: TextDoc) -> float:
    """Fraction of third-person pronouns with potentially ambiguous antecedents.

    FEATURE_SET=3: the share of third-person pronouns with two or more
    possible earlier nouns (``pronoun_ambiguity_spans``); 0.5 with none.

    A pronoun is flagged as ambiguous when the two preceding sentences
    contain ≥ 2 same-gender noun phrases, making the referent unclear.

    Approximation: gender groups are he/him/his, she/her, they/them/their, it/its.
    Counts antecedent nouns (title-cased words or words following 'the'/'a')
    in the window and flags ambiguity if count ≥ 2.
    """
    ambiguous, total_pronouns = _pronoun_ambiguity_counts(doc)
    if total_pronouns == 0:
        return 0.5
    return float(np.clip(ambiguous / total_pronouns, 0.0, 1.0))


def _pronoun_ambiguity_counts(doc: TextDoc) -> tuple[int, int]:
    """(flagged sentences, sentences with a third-person pronoun).

    Shared with features/opportunity.py, which reports the second number as
    the chances this text gave the rate to be measured. Under FEATURE_SET=3:
    (pronouns with two or more possible earlier nouns, third-person pronouns
    read), from ``pronoun_ambiguity_spans``'s own list.
    """
    if _ff.text_v3():
        flagged, total = _pronoun_sites_v3(doc)
        return len(flagged), total
    pronoun_sets = {
        "m": {"he", "him", "his", "himself"},
        "f": {"she", "her", "hers", "herself"},
        "pl": {"they", "them", "their", "theirs", "themselves"},
        "n": {"it", "its", "itself"},
    }
    pronoun_map: dict[str, str] = {}
    for g, words in pronoun_sets.items():
        for w in words:
            pronoun_map[w] = g

    flags = _pronoun_ambiguity_flags(doc, pronoun_map)
    return sum(1 for _, flagged in flags if flagged), len(flags)


def _pronoun_ambiguity_flags(doc: TextDoc, pronoun_map: dict[str, str] | None = None):
    """[(sentence index, flagged)] for each sentence holding a third-person
    pronoun, in order. The rule behind _pronoun_ambiguity_counts; shared with
    original/evidence.py, which quotes the flagged sentences."""
    if _ff.text_v3():  # FEATURE_SET=3: counted per pronoun (pronoun_ambiguity_spans)
        return []
    if pronoun_map is None:
        pronoun_map = {
            w: g
            for g, words in {
                "m": {"he", "him", "his", "himself"},
                "f": {"she", "her", "hers", "herself"},
                "pl": {"they", "them", "their", "theirs", "themselves"},
                "n": {"it", "its", "itself"},
            }.items()
            for w in words
        }
    sents = doc.sentences
    flags: list[tuple[int, bool]] = []
    for i, sent in enumerate(sents):
        tokens = [t.lower() for t in _tokenize(sent)]
        for tok in tokens:
            gender = pronoun_map.get(tok)
            if gender is None:
                continue
            # Check window: previous 2 sentences
            window_text = " ".join(sents[max(0, i - 2) : i])
            # Count nouns (rough proxy: words that follow "the" or "a/an", or are title-cased)
            noun_candidates = len(re.findall(r"\b(?:the|a|an)\s+[A-Za-z]+", window_text))
            noun_candidates += len(re.findall(r"\b[A-Z][a-z]{2,}", window_text))
            # require 4+ candidates for conservative flagging
            flags.append((i, noun_candidates >= 4))
            break  # count once per sentence
    return flags


def _comma_splice_rate(doc: TextDoc) -> float:
    """Comma splices per 100 sentences.

    Returns value normalised to [0, 1] with max = 30 splices per 100
    sentences (very high splice rate, typical of ESL or deliberate rhetorical style).
    """
    if doc.sentence_count == 0:
        return 0.0
    if _ff.text_v3():  # FEATURE_SET=3: the parse-based rule (comma_splice_spans)
        splice_count = len(comma_splice_spans(doc))
    else:
        splice_count = sum(1 for s in doc.sentences if _is_comma_splice(s))
    rate = splice_count / doc.sentence_count * 100  # per 100 sentences
    return float(np.clip(rate / 30.0, 0.0, 1.0))


# ── TIER 15: Lexical Architecture ────────────────────────────────────────────

# Latinate suffix patterns (Greco-Latin origin proxy)
_LATINATE_SUFFIXES = re.compile(
    r"(tion|tions|sion|sions|ment|ments|ence|ences|ance|ances|ity|ities|"
    r"ous|ious|eous|ical|ical|ive|ives|ate|ates|ated|ory|ories|ary|aries|"
    r"ism|isms|ist|ists|ize|izes|ized|ify|ifies|ified|uous)$",
    re.I,
)

# Nominalization patterns
_NOMINALIZATION_RE = re.compile(
    r"\b\w+(tion|tions|sion|sions|ment|ments|ness|nesses|ity|ities|" r"ance|ances|ence|ences)\b",
    re.I,
)

# Polysyndeton: 3+ items joined by repeated conjunctions
_POLY_RE = re.compile(
    r"\b(and|or|but)\b[^.!?]{1,40}\b(and|or|but)\b[^.!?]{1,40}\b(and|or|but)\b", re.I
)
# Asyndeton: 3+ items in a comma list with no final conjunction
_ASYN_RE = re.compile(r"[a-z]+,\s+[a-z]+,\s+[a-z]+(?:,\s+[a-z]+)*(?!\s*(?:and|or|but))", re.I)


def _semantic_field_concentration(doc: TextDoc) -> float:
    """Concentration of top content nouns into a single semantic field.

    Uses spaCy word vectors (cosine similarity) to compute mean pairwise
    similarity among the top-20 most frequent nouns.  High similarity =
    concentrated semantic field = strong personal thematic fingerprint.

    Falls back to: fraction of top-20 nouns sharing a common root/prefix
    (first 4 characters) as a crude lexical cluster proxy.
    """
    if _ff.text_v3():  # FEATURE_SET=3: Simpson's index over noun lemmas (see below)
        return _noun_repetition_v3(doc)
    nlp = _get_nlp()

    # Extract candidate nouns (lowercase alphabetic tokens, 4+ chars,
    # not in function word list)
    from ..constants import FUNCTION_WORDS

    content_words = [
        w.lower() for w in doc.words if len(w) >= 4 and w.lower() not in FUNCTION_WORDS
    ]
    if not content_words:
        return 0.5

    top_nouns = [w for w, _ in Counter(content_words).most_common(25)]
    if len(top_nouns) < 4:
        return 0.5

    if nlp and _spacy_ok:
        try:
            vecs = []
            for noun in top_nouns[:20]:
                tok = nlp.vocab[noun]
                if tok.has_vector:
                    vecs.append(tok.vector / (np.linalg.norm(tok.vector) + 1e-8))
            if len(vecs) < 4:
                raise ValueError("too few vectors")
            # Mean pairwise cosine similarity
            mat = np.stack(vecs)  # (N, 300)
            sim_matrix = mat @ mat.T
            n = len(vecs)
            # Extract upper triangle (excluding diagonal)
            mask = np.triu(np.ones((n, n), dtype=bool), k=1)
            mean_sim = float(np.mean(sim_matrix[mask]))
            return float(np.clip((mean_sim + 1.0) / 2.0, 0.0, 1.0))  # [-1,1] → [0,1]
        except Exception:
            pass

    # Lexical fallback: fraction of top nouns sharing a 4-char prefix cluster
    top20 = top_nouns[:20]
    prefix_counts: Counter = Counter(w[:4] for w in top20)
    dominant = prefix_counts.most_common(1)[0][1] if prefix_counts else 0
    return float(np.clip(dominant / len(top20), 0.0, 1.0))


def _polysyndeton_ratio(doc: TextDoc) -> float:
    """Ratio of polysyndetic patterns to total (poly + asyndetic).

    polysyndeton: 'X and Y and Z' — multiple repeated conjunctions
    asyndeton:    'X, Y, Z'       — bare comma list with no conjunction

    Returns 0 = pure asyndeton, 1 = pure polysyndeton, 0.5 = balanced/none.
    """
    poly_count, asyn_count = _polysyndeton_counts(doc)
    total = poly_count + asyn_count
    if total == 0:
        return 0.5
    return float(np.clip(poly_count / total, 0.0, 1.0))


def _polysyndeton_counts(doc: TextDoc) -> tuple[int, int]:
    """(polysyndetic lists, asyndetic lists). Shared with features/opportunity.py."""
    if _ff.text_v3():  # FEATURE_SET=3: series read from the parse (_series_spans)
        poly, asyn = _series_spans(doc)
        return len(poly), len(asyn)
    return len(_POLY_RE.findall(doc.clean)), len(_ASYN_RE.findall(doc.clean))


def _chiasmus_pairs(doc: TextDoc) -> int:
    """Sentence pairs ``_chiasmus_rate`` compares, 0 where it returns a
    stand-in instead (no spaCy: 0.5; under 4 sentences: 0.0). Read by
    features/nothing_to_measure.py. It reads whether spaCy failed to load and
    never loads it itself: the evidence path must not start a parse."""
    if _spacy_ok is False:
        return 0
    n = len(doc.sentences)
    return n - 1 if n >= 4 else 0


def _chiasmus_rate(doc: TextDoc) -> float:
    """A-B-B-A POS-pattern reversals per 100 sentence pairs.

    Requires spaCy for reliable POS tagging.  Without spaCy, the regex
    proxy assigns most content words to the catch-all "X" tag, causing
    trivial X-X-X / reversed(X-X-X) false-positive matches on nearly
    every adjacent sentence pair.  To avoid flooding the baseline with a
    constant non-neutral value (which would make every subsequent
    submission look anomalous), we return 0.5 (the neutral / no-data
    placeholder) when spaCy is unavailable.

    Rate normalised so 5 chiasms per 100 sentences → 1.0.
    """
    if _ff.text_v3():  # FEATURE_SET=3: repeated words in reverse order (chiasmus_spans)
        return _chiasmus_rate_v3(doc)
    nlp = _get_nlp()
    if not (nlp and _spacy_ok):
        # spaCy unavailable — return neutral to prevent false positives.
        return 0.5

    sents = doc.sentences
    if len(sents) < 4:
        return 0.0

    def _pos_tags(text: str) -> list[str]:
        try:
            return [t.pos_ for t in nlp(text[:200]) if t.is_alpha]
        except Exception:
            return []

    chiasmus_count = 0
    tags_b = _pos_tags(sents[0])
    for i in range(len(sents) - 1):
        tags_a, tags_b = tags_b, _pos_tags(sents[i + 1])  # each sentence read once
        if len(tags_a) < 3 or len(tags_b) < 3:
            continue
        tail_a = tags_a[-3:]
        head_b = tags_b[:3]
        # Require at least 2 non-trivial (non-X) tags in the match to avoid
        # false positives from catch-all categories.
        non_trivial = sum(1 for t in tail_a if t not in ("X", "PUNCT", "SPACE"))
        if non_trivial >= 2 and tail_a == list(reversed(head_b)):
            chiasmus_count += 1

    rate = chiasmus_count / max(len(sents) - 1, 1) * 100
    return float(np.clip(rate / 5.0, 0.0, 1.0))


def _latinate_ratio(doc: TextDoc) -> float:
    """Proportion of content words with Latinate/Greco-Latin suffixes.

    Proxy: words with suffixes characteristic of French/Latin borrowings
    (-tion, -ment, -ence, -ance, -ity, -ous, -ive, -ate, -ory, etc.)
    divided by total content words (non-function, non-stop words).
    """
    from ..constants import FUNCTION_WORDS

    content = [w for w in doc.lower_words if w not in FUNCTION_WORDS and len(w) >= 3]
    if not content:
        return 0.5
    if _ff.text_v3():  # FEATURE_SET=3: a real suffix with a stem (latinate_spans)
        latinate = len(latinate_spans(doc))
    else:
        latinate = sum(1 for w in content if _LATINATE_SUFFIXES.search(w))
    return float(np.clip(latinate / len(content), 0.0, 1.0))


def _nominalization_density(doc: TextDoc) -> float:
    """Nominalization count per 100 words, normalised to [0, 1].

    Nominalizations: nouns derived from verbs/adjectives via -tion/-ment/
    -ness/-ity/-ance/-ence.  Rate per 100 words; max normalised at 15
    per 100 (very heavy nominalization register).
    """
    if doc.word_count == 0:
        return 0.0
    if _ff.text_v3():  # FEATURE_SET=3: nouns with a verb/adjective base (nominalization_spans)
        noms = len(nominalization_spans(doc))
    else:
        noms = len(_NOMINALIZATION_RE.findall(doc.clean))
    rate = noms / doc.word_count * 100  # per 100 words
    return float(np.clip(rate / 15.0, 0.0, 1.0))


# ── Public entry point ────────────────────────────────────────────────────────


def extract_prosodic(doc: TextDoc) -> dict[str, float]:
    """
    Extract all 15 Tier 13–15 prosodic and lexical features.

    Returns a dict of {feature_code: value ∈ [0, 1]}.
    All values are already normalised; NORM_BOUNDS for these codes are (0, 1).
    """
    return {
        # Tier 13 — Prosodic Depth
        "clausula_type_consistency": _clausula_type_consistency(doc),
        "breath_group_regularity": _breath_group_regularity(doc),
        "vowel_sonority_ratio": _vowel_sonority_ratio(doc),
        "arc_resolution_score": _arc_resolution_score(doc),
        "metric_flatness_score": _metric_flatness_score(doc),
        "clausula_shape_preference": _clausula_shape_preference(doc),
        # Tier 14 — Error Topology & Syntax
        "error_topology_consistency": _error_topology_consistency(doc),
        "article_omission_rate": _article_omission_rate(doc),
        "pronoun_ambiguity_rate": _pronoun_ambiguity_rate(doc),
        "comma_splice_rate": _comma_splice_rate(doc),
        # Tier 15 — Lexical Architecture
        "semantic_field_concentration": _semantic_field_concentration(doc),
        "polysyndeton_ratio": _polysyndeton_ratio(doc),
        "chiasmus_rate": _chiasmus_rate(doc),
        "latinate_ratio": _latinate_ratio(doc),
        "nominalization_density": _nominalization_density(doc),
    }


# ── FEATURE_SET=3 rules (fs3 only) ────────────────────────────────────────────
#
# The 2026-12-07 habit-accuracy review (validation/habit_accuracy/) found that
# most places these five habits marked were not the habit: comma splices were
# mostly sentences with an opening "if/when" clause or an aside ("it must be
# acknowledged"), polysyndeton spans ran from one "and" to the next across
# unrelated clauses, nominalizations included nouns with no verb or adjective
# inside them (nation, question, business), Latinate words included short words
# that only end like a suffix (give, lives, Christ), and almost every "unclear
# pronoun" had one obvious referent. The rules below are used only when
# ``feature_flags.text_v3()`` is on (FEATURE_SET=3); otherwise the functions
# above run unchanged. Each ``*_spans`` function returns the (start, end)
# places in ``TextDoc.clean`` that its habit counts, and the extractor counts
# from that same list, so the staff evidence page quotes exactly what was
# counted.
#
# Parsing uses the paper's own shared spaCy parse (``TextDoc.spacy_doc``, the
# one Tier 5 already runs over ``doc.clean``). Without spaCy the parse-based
# rules count nothing rather than guess.

Span = tuple[int, int]


def _located_sentences(doc: TextDoc) -> list[tuple[int, Span]]:
    """(index in ``doc.sentences``, span in ``doc.clean``) of the engine's own
    sentences, in order. A sentence that cannot be found in ``doc.clean`` is
    left out (never guessed)."""
    out: list[tuple[int, Span]] = []
    cursor = 0
    for i, sentence in enumerate(doc.sentences):
        a = doc.clean.find(sentence, cursor)
        if a == -1:
            continue
        out.append((i, (a, a + len(sentence))))
        cursor = a + len(sentence)
    return out


def _engine_sentence_spans(doc: TextDoc) -> list[Span]:
    return [span for _, span in _located_sentences(doc)]


@once_per_paper
def _parsed_sentences(doc: TextDoc):
    """[(sentence index, span, spaCy tokens inside it)] or None without spaCy."""
    sp = doc.spacy_doc
    if sp is None:
        return None
    out = []
    j, toks = 0, list(sp)
    for i, (a, b) in _located_sentences(doc):
        while j < len(toks) and toks[j].idx < a:
            j += 1
        k = j
        while k < len(toks) and toks[k].idx < b:
            k += 1
        out.append((i, (a, b), toks[j:k]))
        j = k
    return out


# ── Comma splices (fs3) ──────────────────────────────────────────────────────
# A comma splice joins two independent clauses with a comma alone, with no
# coordinating conjunction and no subordinator (Quirk et al. 1985, A
# Comprehensive Grammar, App. III.8; The Chicago Manual of Style 17th ed.,
# 6.22; Hacker, A Writer's Reference, G6). So a sentence counts only when the
# parse shows, at one comma: a finite clause with its own subject that ends
# right before the comma, and a second finite clause whose subject starts
# right after it; neither clause opens with a subordinator (if, when,
# although, because, that ...) and no and/but/or joins them. An aside of five
# words or fewer set off by commas ("it must be acknowledged", "it may be") is
# not a clause joined to the sentence and does not count.

_FINITE_TAGS = frozenset({"VBD", "VBZ", "VBP", "MD"})
_SUBJ_DEPS = frozenset({"nsubj", "nsubjpass", "expl"})
_CLAUSE_LINKS = frozenset({"ccomp", "conj", "parataxis"})
_QUOTES = frozenset({'"', "“", "”", "'", "‘", "’", "``", "''"})
_PARENTHETICAL_MAX_WORDS = 5
_RELATIVE_WORDS = frozenset({"that", "which", "who", "whom", "whose"})
_SUBORDINATE_DEPS = frozenset({"advcl", "relcl", "acl", "csubj", "csubjpass", "pcomp", "xcomp"})
_SUBORDINATORS = frozenset(
    {
        "if",
        "when",
        "whenever",
        "while",
        "whilst",
        "although",
        "though",
        "because",
        "since",
        "unless",
        "until",
        "as",
        "whether",
        "however",
        "whatever",
        "whoever",
        "where",
        "wherever",
        "after",
        "before",
        "once",
        "lest",
        "so",
        "than",
        # archaic "-soever" forms open a subordinate clause as their short
        # forms do ("For howsoever I may have contrived ..., my life ...")
        "howsoever",
        "whensoever",
        "wheresoever",
        "whosoever",
        "whatsoever",
        "whichsoever",
    }
)
_CLAUSE_OPENERS = frozenset({";", ":", "\u2014", "\u2013", "--", "(", "["})
_WH_TAGS = frozenset({"WDT", "WP", "WP$", "WRB"})
_REFLEXIVES = frozenset(
    {"myself", "yourself", "himself", "herself", "itself", "ourselves", "yourselves", "themselves"}
)
# Verbs that introduce reported speech or thought without "that".
_REPORTING_VERBS = frozenset(
    {
        "say",
        "says",
        "said",
        "tell",
        "tells",
        "told",
        "think",
        "thinks",
        "thought",
        "suppose",
        "supposed",
        "know",
        "knew",
        "known",
        "believe",
        "believed",
        "hope",
        "hoped",
        "fear",
        "feared",
        "deem",
        "deemed",
        "add",
        "added",
        "reply",
        "replied",
        "answer",
        "answered",
        "observe",
        "observed",
        "confess",
        "admit",
        "grant",
        "granted",
        "repeat",
        "imagine",
        "guess",
        "mean",
        "see",
        "saw",
    }
)


def _is_dash(text: str) -> bool:
    return "--" in text or "\u2014" in text or "\u2013" in text


_MIN_CLAUSE_WORDS = 3


def _is_finite(tok) -> bool:
    if tok.tag_ in _FINITE_TAGS:
        return True
    return any(c.dep_ in ("aux", "auxpass") and c.tag_ in _FINITE_TAGS for c in tok.children)


def _subject(tok):
    for c in tok.children:
        if c.dep_ in _SUBJ_DEPS:
            return c
    return None


def _has_mark(tok) -> bool:
    return any(c.dep_ == "mark" for c in tok.children)


#: Subordinators outside ``_SUBORDINATORS`` that may open an adverbial clause.
_OLD_SUBORDINATORS = frozenset(
    {"ere", "till", "albeit", "provided", "providing", "supposing", "given", "granted"}
    | {"assuming", "considering", "directly", "immediately"}
)


def _may_carry_contact_clause(verb, subj) -> bool:
    """A noun with its own article or determiner right before the clause's
    subject ("The last time he viewed her art, ...", "Every moment they spend
    here, ...", "On the night I have in mind, ...") can take the clause as a
    relative clause without "that", so what stands before the comma may be one
    long adverbial. With nothing saying otherwise (``advcl``) that is assumed;
    where the parser already reads a main clause ("In the morning the lake was
    calm") only a pronoun subject leaves the doubt. "Last night it rained" and
    "After lunch the sky ..." have no such noun."""
    start = subj.left_edge.i
    if start == 0 or start <= verb.left_edge.i:
        return False
    before = verb.doc[start - 1]
    if before.lower_ in ("case", "event"):
        return True  # "In case the point is not clear, ..."
    if before.pos_ != "NOUN" or not any(c.dep_ == "det" for c in before.children):
        return False
    return verb.dep_ == "advcl" or subj.lower_ in _SPLICE_PRONOUNS


def _is_unmarked_clause(tok) -> bool:
    """A finite clause before the main one that the parser calls adverbial
    though nothing makes it so: no subordinator, no wh-word, and its subject
    ahead of its verb ("Ten minutes later the tent was up, it looked ...").
    An English finite adverbial clause is marked by a subordinator or by
    putting the verb first ("Had he known, ...": Quirk et al. 1985
    on the formal marks of subordination, §14.10 ff., §15.36), so an unmarked
    one is a statement of its own."""
    if tok.dep_ != "advcl" or tok.i > tok.head.i or not _is_finite(tok):
        return False
    subj = _subject(tok)
    if subj is None or subj.i > tok.i:
        return False
    if any(c.dep_ in ("aux", "auxpass") and c.i < subj.i for c in tok.children):
        return False
    doc = tok.doc
    if any(
        t.lower_ in _SUBORDINATORS | _OLD_SUBORDINATORS or t.tag_ in _WH_TAGS or t.pos_ == "SCONJ"
        for t in doc[tok.left_edge.i : tok.i]
    ):
        return False
    return not _may_carry_contact_clause(tok, subj)


def _is_subordinate(tok) -> bool:
    """A clause opened by a subordinator, or coordinated with one that is
    ("if they will contemplate it ..., and trace it ...")."""
    while True:
        if _has_mark(tok) or (tok.dep_ in _SUBORDINATE_DEPS and not _is_unmarked_clause(tok)):
            return True
        if any(c.tag_ == "WRB" and c.i < tok.i for c in tok.children):
            return True  # "When the debts are done away, ..."
        if tok.dep_ != "conj" or tok.head.i == tok.i:
            return False
        tok = tok.head


def _subtree_ids(tok) -> set[int]:
    return {t.i for t in tok.subtree}


def _own_complement(verb, comma):
    """The complement clause a verb of saying or thinking already has before
    the comma ("Some people say [the garden costs too much], they want ..."),
    or None. With its object in place, what follows the comma is a further
    statement, whoever makes it, joined by the comma alone."""
    for c in verb.children:
        if c.dep_ == "ccomp" and verb.i < c.i < comma.i and _is_finite(c) and _subject(c):
            return c
    return None


#: The longest quoted title or term that is read past ("Tuck Everlasting").
_MAX_TITLE_TOKENS = 6


def _holds_speech(toks) -> bool:
    """The sentence quotes words said or written by someone. The apostrophe of
    a possessive ("the kids' lunches") is no quotation mark, and a short title
    or term in marks (balanced, no finite verb or punctuation inside) is a
    noun phrase of the writer's own clause."""
    marks = [k for k, t in enumerate(toks) if t.text in _QUOTES and t.tag_ != "POS"]
    if len(marks) % 2:
        return True
    for a, b in zip(marks[::2], marks[1::2], strict=True):
        inside = list(toks)[a + 1 : b]
        if not 0 < len(inside) <= _MAX_TITLE_TOKENS or any(
            t.is_punct or t.tag_ in _FINITE_TAGS for t in inside
        ):
            return True
    return False


def _degree_waits_for_result(words) -> bool:
    """ "So" before an adjective or adverb, whose result clause has lost its
    "that" ("so tired, I fell asleep": Quirk et al. 1985 §15.74): what follows
    the comma is a subordinate clause of result. When the result already
    stands before the comma ("so tired that I fell asleep, ...") the word
    waits for nothing. "Such a" is left alone: both labellers read "They did
    such a great couple, I would have never thought ..." as a splice."""
    words = list(words)
    for k, t in enumerate(words[:-1]):
        nxt = words[k + 1]
        degree = t.lower_ == "so" and nxt.pos_ in ("ADJ", "ADV") and nxt.lower_ != "far"
        if degree and not any(w.lower_ in ("that", "as") for w in words[k + 1 :]):
            return True
    return False


def _splice_at(left, right, comma, lo: int, hi: int) -> bool:
    """True when the clauses headed by ``left`` and ``right`` meet at ``comma``
    and nothing but that comma joins them (token indices within [lo, hi))."""
    doc = comma.doc
    for v in (left, right):
        if not _is_finite(v) or _is_subordinate(v) or _subject(v) is None:
            return False
    if right.head.i == left.i and right.dep_ == "ccomp" and _own_complement(left, comma) is None:
        return False  # a reported thought or speech ("He said, he knew ...")
    if left.head.i == right.i:
        left_all = _subtree_ids(left)
        right_all = _subtree_ids(right) - left_all
    else:  # right.head is left
        right_all = _subtree_ids(right)
        left_all = _subtree_ids(left) - right_all
    left_ids = {i for i in left_all if not doc[i].is_punct}
    right_ids = {i for i in right_all if not doc[i].is_punct}
    if not left_ids or not right_ids:
        return False
    # Two whole clauses side by side: the left one ends at the comma, the
    # right one starts right after it, both inside the sentence.
    if min(left_ids) < lo or max(right_ids) >= hi:
        return False
    if max(left_ids) >= comma.i or min(right_ids) != comma.i + 1:
        return False
    left_subj, subj = _subject(left), _subject(right)
    if subj.left_edge.i != comma.i + 1 or subj.i > right.i:
        return False
    if subj.lower_ in _REFLEXIVES:
        return False  # "..., himself ideally united to ..." (no clause)
    if _is_appositive_with_contact_clause(subj):
        return False  # "..., one Bakhtin thought was antithetical to ..."
    if _restarts_after_comma(doc[comma.i + 1]):
        return False  # "... of her people, This shows how ...": two pieces joined
    if _predicate_joined_by_conjunction(right, subj):
        return False  # "..., many of these deaths occurring after ... and cannot cope"
    if any(t.tag_ in _WH_TAGS or t.lower_ in _RELATIVE_WORDS for t in subj.subtree):
        return False  # a relative clause ("..., that could ...", "..., the whole of which is ...")
    if left_subj.i > left.i or left_subj.pos_ not in ("NOUN", "PROPN", "PRON", "DET", "NUM"):
        return False  # inverted ("Of stone must that heart be made") or a misparse
    if any(c.dep_ in ("aux", "auxpass") and c.i < left_subj.i for c in left.children):
        return False  # "Should you succeed ...", "Will they obey ...?"
    # Before its subject the left clause may hold only an adverb or a phrase
    # like "Under a cruel prince"; a fronted object ("Every moment they spend
    # ..."), an interjection ("Ah, you say") or an opening clause does not
    # make an independent clause.
    allowed = {t.i for t in left_subj.subtree} | {
        t.i
        for c in left.children
        if c.dep_ in ("prep", "advmod", "neg", "npadvmod") and c.i < left_subj.i
        for t in c.subtree
    }
    if any(i < left_subj.i and i not in allowed for i in left_ids):
        return False
    # The left clause is one plain clause: no commas or dashes of its own, no
    # subordinate or relative clause ("when I first went among them", "of
    # whom", "Whichever ..."), and it starts the sentence or follows a
    # semicolon, colon or conjunction.
    for i in left_all:
        t = doc[i]
        if t.text == "," or _is_dash(t.text) or t.dep_ == "mark":
            return False
        if t.pos_ == "SCONJ" or t.tag_ in _WH_TAGS or t.lower_ in _SUBORDINATORS:
            return False
    first = min(left_ids)
    if first > lo and doc[first - 1].text not in _CLAUSE_OPENERS and doc[first - 1].pos_ != "CCONJ":
        return False
    # "Little Thomas was told, ...", "I am free to say, ...": the right
    # clause is what was said, not a second statement.
    if doc[comma.i - 1].lower_ in _REPORTING_VERBS:
        return False
    # "His memory was weak, he knew; ...": a short reporting aside.
    if right.lower_ in _REPORTING_VERBS and right.i - comma.i <= 3:
        return False
    if _is_reporting_aside(right, comma):
        return False  # "That would not have worked, the poet informs us later ..."
    if _opens_with_time_subordinator(left, left_subj):
        return False  # "By the time the police arrived, ...": a subordinate clause
    if _coordinated_after_fronted_adverbial(doc, min(left_ids), comma.i):
        return False  # "... performance and in the future, it will ...": "and" joins them
    if _is_comment_clause(right, comma):
        return False
    if _is_proportional_pair(doc, min(left_ids), comma.i + 1):
        return False
    if _is_postposed_participle(right, subj, left):
        return False
    if _round8_not_two_clauses(left, left_subj, left_all, right, subj, comma, hi):
        return False
    # "Mankind being originally equals ...": an absolute phrase, not a clause.
    if any(doc[i].lower_ in ("being", "having") for i in left_ids if left_subj.i < i < left.i):
        return False
    if _degree_waits_for_result(doc[first : comma.i]):
        return False
    n_left = sum(1 for i in left_ids if doc[i].is_alpha)
    n_right = sum(1 for i in right_ids if doc[i].is_alpha)
    # A short finite predicate with its own personal subject ("we left")
    # can still be independent. Retain the reporting/aside checks above.
    short_statement = (
        n_right == 2
        and subj.tag_ == "PRP"
        and right.tag_ == "VBD"
        and right.i == subj.i + 1
        and right.dep_ == "ROOT"
        and right.lower_ not in _MENTAL_VERBS
    )
    if n_left < _MIN_CLAUSE_WORDS or (n_right < _MIN_CLAUSE_WORDS and not short_statement):
        return False  # "Luncheon concluded, ...", "..., you know."
    for t in doc[min(left.i, right.i) : max(left.i, right.i)]:
        if t.text in (";", ":") or _is_dash(t.text):
            return False  # a stronger mark than the comma joins them
        if t.dep_ in ("cc", "preconj") and t.head.i in (left.i, right.i):
            return False  # and / but / or joins them
    if _holds_speech(doc[lo:hi]):
        return False  # dialogue
    # "..., neither are changes ...", "..., yet he ...": a coordinator joins
    # the clauses, as "nor" or "but" would.
    if doc[comma.i + 1].lower_ in _COORDINATORS:
        return False
    if _only_as_conjunction(doc[comma.i + 1], left_all):
        return False  # "..., only this one was different": "only" means "but"
    if _not_a_word(left_subj) or _not_a_word(subj):
        return False  # "didn"t want ...": a contraction misread as a subject
    if _is_participle_form(left) or _is_participle_form(right):
        return False  # "Bodies strewn carelessly, ...": no finite verb
    if _is_absolute_phrase(left, left_subj, right, subj, hi):
        return False  # "..., anger etched on his visage": an absolute phrase
    if _ends_in_coordinated_series(left, right, hi):
        return False
    # An aside set off by commas ("..., it must be acknowledged, ..."): the
    # words after the comma reach another comma within five words. A cleft
    # ("It is to X, it is to Y, that ...") likewise goes on with ", that".
    n_words = 0
    for t in doc[comma.i + 1 : hi]:
        if t.text == ",":
            if n_words <= _PARENTHETICAL_MAX_WORDS:
                return False
            nxt = doc[t.i + 1] if t.i + 1 < hi else None
            if nxt is not None and nxt.lower_ in _RELATIVE_WORDS:
                return False
            break
        if t.is_alpha:
            n_words += 1
    return True


# A series of three or more clauses or predicates whose last item is joined by
# "and", "or" or "nor" after a comma ("My cart was upset, my oxen were
# entangled, and there was none to help me"; "It cuts him off ..., it hides
# ..., and leaves him ...") is ordinary series punctuation, not a splice
# (Chicago Manual of Style 17th ed. 6.19 and 6.22; Quirk et al. 1985, 13.92).
_COORDINATORS = frozenset({"and", "but", "or", "nor", "neither", "yet", "for", "so"})
_SERIES_CONJUNCTIONS = frozenset({"and", "or", "nor"})


def _ends_in_coordinated_series(left, right, hi: int) -> bool:
    doc = right.doc
    # The parse may chain the clauses of a series one under the next ("A,
    # B, C, and D" as A under B under C), so the closing "and" can hang on a
    # clause above the pair; look at those too.
    heads = [left, right]
    up = right
    while up.dep_ in _CLAUSE_LINKS and up.head.i != up.i and up.head.i > up.i:
        up = up.head
        heads.append(up)
    for head in heads:
        for cc in head.children:
            if cc.dep_ != "cc" or cc.lower_ not in _SERIES_CONJUNCTIONS or cc.i <= right.i:
                continue
            if cc.i >= hi or doc[cc.i - 1].text != ",":
                continue
            # The item this conjunction joins: the next conjunct after it,
            # with no stronger mark between ("..., and to every shilling, in
            # charity; nor perhaps ought it" is not a third clause).
            later = [c for c in head.children if c.dep_ == "conj" and c.i > cc.i]
            for c in later[:1]:
                if not _is_finite(c) or _has_mark(c):
                    continue  # "..., and his mind so unfitted ..., that he is obliged"
                if any(t.text in (";", ":") for t in doc[cc.i : c.i]):
                    continue
                subj = _subject(c)
                if subj is not None:
                    # A third clause of its own ("and there was none"), not a
                    # relative one ("and which will give").
                    if not any(
                        t.tag_ in _WH_TAGS or t.lower_ in _RELATIVE_WORDS for t in subj.subtree
                    ):
                        return True
                elif _subject(left).lower_ == _subject(right).lower_:
                    # A third predicate sharing the subject the first two
                    # repeat ("it cuts ..., it hides ..., and leaves ...").
                    return True
    return _series_closes_later(left, right, heads, hi)


# Round 5 (modern-writer answer key): the closing conjunction of a series of
# clauses is not always where the parse puts it, and the comma before it is
# optional ("The story is highly original, the characters are compelling and
# the mix ... is done very well": Chicago Manual of Style 17th ed. 6.19 calls
# the serial comma optional; Quirk et al. 1985 §13.92 on lists). So a series
# is also read from the words: an "and", "or" or "nor" later in the sentence,
# hanging on one of the series' clauses or on a clause coordinated with the
# right one, that opens a further clause of its own.
def _series_closes_later(left, right, heads, hi: int) -> bool:
    doc = right.doc
    owners = {h.i for h in heads}
    owners |= {c.i for c in right.subtree if c.dep_ == "conj" and c.pos_ in ("VERB", "AUX")}
    # A clause already joined by a comma before the left one ("A, B, C, and
    # D" read at the pair B, C) makes three clauses before the conjunction.
    three = len(heads) >= 3 or any(
        c.dep_ in _CLAUSE_LINKS
        and c.i < left.i
        and _is_finite(c)
        and _subject(c) is not None
        and doc[c.right_edge.i + 1].text == ","
        for c in left.children
        if c.right_edge.i + 1 < len(doc)
    )
    for cc in doc[right.i + 1 : hi]:
        if cc.dep_ != "cc" or cc.lower_ not in _SERIES_CONJUNCTIONS or cc.head.i not in owners:
            continue
        if any(t.text in (";", ":") or _is_dash(t.text) for t in doc[right.i : cc.i]):
            return False  # a stronger mark ends the series before it
        if any(
            t.pos_ == "CCONJ" and t.lower_ not in _SERIES_CONJUNCTIONS for t in doc[right.i : cc.i]
        ):
            return False  # "A, B, C, but D, and E": "but" closed the series
        comma = doc[cc.i - 1].text == ","
        # The stretch after the conjunction up to the next mark, past an
        # opening adverb set off by commas ("or lastly, the family ...").
        k = cc.i + 1
        while k < hi and (doc[k].pos_ == "ADV" or doc[k].text == ","):
            k += 1
        stretch = []
        while k < hi and doc[k].text not in (",", ";", ":", ".", "!", "?"):
            stretch.append(doc[k])
            k += 1
        if comma:
            if (
                stretch
                and stretch[0].pos_ in ("DET", "PRON", "PROPN", "NOUN", "ADJ", "NUM")
                and stretch[0].tag_ not in _WH_TAGS
                and stretch[0].lower_ not in _RELATIVE_WORDS
            ):
                for t in stretch[1:]:
                    if t.tag_ in _WH_TAGS or t.lower_ in _RELATIVE_WORDS:
                        break  # "..., and the regulations ... that seeks": a relative clause
                    if t.tag_ in _FINITE_TAGS:
                        return True  # "..., and strange smells may be observed"
            if three:
                return True  # "A, B, C, and D": a series whatever D's parse
            continue
        # No comma: the item must be a clause with its own subject, and the
        # last two clauses must not be a matched pair set against the first
        # ("decided to split the peninsula, the USSR controlled north and
        # the USA controlled south": the pair restates the first clause, so
        # the comma still joins two statements).
        for s in stretch:
            if s.dep_ in _SUBJ_DEPS and s.head.i > s.i and _is_finite(s.head):
                if s.head.i in {t.i for t in stretch} and s.head.lower_ != right.lower_:
                    return True
                break
    return False


# Comment clauses (Quirk et al. 1985 §15.53-15.54; Biber et al. 1999 §10.2.1
# on comment clauses): a short clause after the main one that comments on it
# ("She had some public instincts, it is true;", "It is excellent, we must
# all allow;") is a parenthesis, not a second statement. Two shapes: a verb
# of saying, knowing or granting with its object left out, or "it" + "be" /
# "seem" + an adjective or participle and nothing more. At the start of a
# sentence ("It is true, I went off secretly") the same words are the left
# clause and are not affected.
_COMMENT_VERBS = _REPORTING_VERBS | frozenset(
    {"allow", "allowed", "own", "owned", "confess", "confessed", "admit", "admitted",
     "grant", "trust", "presume", "presumed", "conceive", "believe", "suspect",
     "understand", "remember", "acknowledge", "acknowledged", "doubt", "assure", "think"}
)  # fmt: skip
_COMMENT_COPULAS = frozenset({"is", "was", "seems", "seemed", "be", "am", "'m", "\u2019m"})
#: "That is it, I am afraid."
_SURE_ADJECTIVES = frozenset({"afraid", "sure", "certain", "glad", "sorry"})
_COMPLEMENT_DEPS = frozenset({"dobj", "ccomp", "xcomp", "attr", "oprd", "dative", "prep", "agent"})


def _is_comment_clause(right, comma) -> bool:
    doc = right.doc
    end = right.i + 1  # the aside runs from the comma to the next mark
    while end < len(doc) and not doc[end].is_punct:
        end += 1
    if end >= len(doc) or doc[end].text in _QUOTES:
        return False
    words = doc[comma.i + 1 : end]
    if sum(1 for t in words if t.is_alpha) > _PARENTHETICAL_MAX_WORDS:
        return False
    if any(t.head.i != right.i and t.i != right.i for t in words):
        return False  # a phrase of its own inside: more than a bare comment
    inside = [c for c in right.children if comma.i < c.i < end]
    if right.lower_ in _COMMENT_VERBS:
        return not any(c.dep_ in _COMPLEMENT_DEPS for c in inside)
    if right.lower_ not in _COMMENT_COPULAS:
        return False
    subj = _subject(right)
    if subj is None or subj.lower_ not in ("it", "i"):
        return False
    comps = [c for c in inside if c.dep_ not in ("nsubj", "neg", "advmod", "aux")]
    # Only an adjective of truth or likelihood comments on what was said; "My
    # dog is old, it is slow" says something more about the dog.
    return (
        len(comps) == 1
        and comps[0].dep_ == "acomp"
        and comps[0].lower_ in (_TRUTH_ADJECTIVES if subj.lower_ == "it" else _SURE_ADJECTIVES)
    )


# Proportional clauses (Quirk et al. 1985 §15.68; Biber et al. 1999
# §10.2.7, correlative comparatives): "The more violence thou dost unto
# thyself, the more thou shalt profit" is one construction whose two halves
# each open with "the" and a comparative, not two clauses spliced together.
def _is_proportional_pair(doc, left_start: int, right_start: int) -> bool:
    def opens(i: int) -> bool:
        return i + 1 < len(doc) and doc[i].lower_ == "the" and doc[i + 1].tag_ in ("JJR", "RBR")

    return opens(left_start) and opens(right_start)


# A participle placed after its noun ("her faith unfeigned") is an adjective
# on that noun (Quirk et al. 1985 §7.21, postposed adjectives), so "...,
# the testimony of her good conversation and her faith unfeigned." is a noun
# phrase in apposition, not a clause. The parser can read the participle as
# the verb of a clause; it is that misreading when the "verb" has no
# auxiliary, no object, complement or modifier, and stands right after a
# later noun of its own subject phrase instead of after the subject's head.
def _is_postposed_participle(right, subj, left) -> bool:
    if right.tag_ not in ("VBN", "VBD") or not right.lower_.endswith(("ed", "en")):
        return False
    if any(c.dep_ not in ("nsubj", "nsubjpass", "punct") and c.i != left.i for c in right.children):
        return False
    prev = right.doc[right.i - 1]
    if prev.i == subj.i or prev.i not in _subtree_ids(subj):
        return False
    return prev.pos_ in ("NOUN", "PROPN")


# Round 5 (modern-writer answer key, items_fs3_fresh3). Each rule below names
# a shape the labellers read as "not a comma splice" because what follows or
# precedes the comma is not an independent clause.


# An appositive noun phrase carrying a contact relative clause ("Neutrality is
# a stifling concept, one Bakhtin thought was antithetical to ...", "...,
# something Ray demonstrates was a product of ...") renames the noun before
# the comma; it is not a second clause (Quirk et al. 1985 §17.65 on
# apposition, §17.15 on relative clauses with no relative word). The parser
# reads the verb inside the relative clause as the main verb's subject, or
# hangs a subjectful relative clause on the "subject" noun.
def _is_appositive_with_contact_clause(subj) -> bool:
    if subj.pos_ in ("VERB", "AUX"):
        return True  # "one Bakhtin thought was ...": the parse took "thought" as a subject
    for c in subj.children:
        if c.dep_ == "relcl" and c.i > subj.i and _subject(c) is not None:
            if not any(t.tag_ in _WH_TAGS or t.lower_ in _RELATIVE_WORDS for t in c.subtree):
                return True
    return False


# A capitalised function word right after a comma ("of her people, This shows
# how ...") is where two pieces were joined: in the paper a block quotation
# stood on the lines between them and was dropped, so the comma never met
# this sentence. It is not read (same reason as ``_run_together``).
_RESTART_WORDS = frozenset({"This", "That", "These", "Those", "The", "A", "An"})


def _restarts_after_comma(tok) -> bool:
    # Only articles and demonstratives: a capitalised "He" or "His" after a
    # comma is how some writers mark the second clause of a real splice.
    return tok.text in _RESTART_WORDS


# "..., many of these deaths occurring after a member returns home and cannot
# cope ...": the "verb" the parse found after the comma is the second
# predicate of a coordination ("returns home and cannot cope") inside an
# absolute phrase (Quirk et al. 1985 §15.58), so no subject and predicate
# stand after the comma. Read from the word before the verb's own auxiliaries
# or negation: a coordinating conjunction there means the predicate is joined
# to something else.
def _predicate_joined_by_conjunction(right, subj) -> bool:
    first = min([c.i for c in right.children if c.dep_ in ("aux", "auxpass", "neg")] + [right.i])
    if first - 1 <= subj.i:
        return False
    return right.doc[first - 1].pos_ == "CCONJ"


# A reporting clause after the reported words ("That would not have worked,
# the poet informs us later ...") is parenthetical, not a second statement:
# the clause before the comma is what is reported (Quirk et al. 1985 §15.53,
# comment and reporting clauses; Biber et al. 1999 §11.2.1 on reporting
# clauses). Its verb is a verb of saying with nothing reported after it of its
# own: no clause, and as object at most a personal pronoun ("informs us").
_REPORTING_ASIDE_LEMMAS = frozenset(
    {"say", "tell", "inform", "write", "note", "explain", "argue", "claim", "state",
     "insist", "remind", "assure", "report", "recall", "suggest", "contend",
     "maintain", "assert", "declare", "admit", "reply", "observe", "add", "warn",
     "comment", "remark", "mutter", "murmur", "whisper", "mumble"}
)  # fmt: skip
# The shared parse carries no lemmas, so the verb's own forms are listed.
_REPORTING_ASIDE_VERBS = frozenset(
    {w + e for w in _REPORTING_ASIDE_LEMMAS for e in ("", "s")}
    | {(w[:-1] if w.endswith("e") else w) + "ed" for w in _REPORTING_ASIDE_LEMMAS}
    | {"says", "said", "tells", "told", "writes", "wrote", "replies", "replied", "admitted"}
)


def _is_reporting_aside(right, comma) -> bool:
    if right.lower_ not in _REPORTING_ASIDE_VERBS or right.i - comma.i > 4:
        return False
    subj = _subject(right)
    if subj is not None and subj.lower_ in _NEGATORS:
        return False  # "I was lost, nobody told me": no one reported anything
    doc = right.doc
    end = right.i
    while end < len(doc) and doc[end].text not in (";", ":", ".", "!", "?"):
        end += 1
    for c in right.children:
        if c.i < right.i or c.i >= end:
            continue  # what follows a colon is another statement ("informs us ...: Beowulf had")
        if c.dep_ in ("ccomp", "xcomp", "attr"):
            return False
        if c.dep_ in ("dobj", "dative") and c.tag_ != "PRP":
            return False
    return True


# "By the time the police breached his room, ...", "From the moment we meet
# him, ...": a preposition with a time noun followed directly by a clause is
# a complex subordinator (Quirk et al. 1985 §14.12, "the moment (that)",
# "by the time (that)"); the clause is subordinate, not independent.
_TIME_NOUNS = frozenset({"time", "times", "moment", "minute", "second", "instant", "day", "hour"})


def _opens_with_time_subordinator(left, left_subj) -> bool:
    for c in left.children:
        if c.dep_ != "prep" or c.i > left_subj.i:
            continue
        objs = [o for o in c.children if o.dep_ == "pobj" and o.lower_ in _TIME_NOUNS]
        if objs and objs[0].i + 1 == left_subj.left_edge.i:
            return True
    return False


# "Google keeps their clients by providing outstanding performance and in
# the future, it will only get better": the "and" joins the two clauses, and
# the comma only closes the adverbial that opens the second one. So the left
# side is not a clause standing alone before the comma when a coordinating
# conjunction followed by a preposition or adverb leads, with no verb, up to
# the comma (Quirk et al. 1985 §13.5 on clause coordination).
def _coordinated_after_fronted_adverbial(doc, first: int, comma_i: int) -> bool:
    for k in range(comma_i - 1, first, -1):
        t = doc[k]
        if t.pos_ in ("VERB", "AUX") and not _is_speaking_disjunct(doc, k):
            return False
        if t.pos_ == "CCONJ":
            nxt = doc[k + 1]
            # "more or less divine": the conjunction joins two adverbs, not clauses
            return (
                k + 1 < comma_i
                and nxt.pos_ in ("ADP", "ADV")
                and nxt.head.pos_ not in ("ADV", "ADJ")
            )
    return False


# Round 7 (modern fan fiction, items_fs3_fresh7). Each rule asks for
# positive evidence that the words after the comma are a clause of their own.

# "Only" right after the comma, as a conjunction meaning "but" or "except
# that" ("..., only this one was different": Quirk et al. 1985 §13.6 on
# "only" among the conjunct-like words; Merriam-Webster, "only", conjunction
# 1) joins the clauses, as "but" would. After a negated clause ("No wind
# stirred the surface, only the mist dulled the lake") it is the focusing
# adverb of a correction, "not X, only Y", and the clauses stay spliced.
_NEGATORS = frozenset({"no", "not", "n't", "never", "nothing", "none", "nobody", "neither"})


def _only_as_conjunction(tok, left_all) -> bool:
    if tok.lower_ != "only":
        return False
    doc = tok.doc
    return not any(doc[i].dep_ == "neg" or doc[i].lower_ in _NEGATORS for i in left_all)


# A token holding a quotation mark inside a word ("didn"t", "he"d") is a
# contraction typed with the wrong mark; the parser may read it as a name and
# so as a subject. It is not one.
def _not_a_word(tok) -> bool:
    return len(tok.text) > 1 and any(q in tok.text for q in '"\u201c\u201d')


# Tagged as a past tense but spelled as a past participle only ("strewn",
# "shaken", "drawn", "torn"): no English past tense ends in -en or -wn
# except "been", which is never a past tense either. Without an auxiliary
# such a word is not a finite verb, so it heads no clause.
# The parser misreads an archaic auxiliary as the subject ("Thou hast broken
# my bonds": "hast" as a noun), so a clause whose subject is one keeps its
# finite verb.
_ARCHAIC_AUXILIARIES = frozenset(
    {"hast", "hath", "art", "wast", "wert", "shalt", "wilt", "dost", "doth", "didst", "hadst"}
)


#: Participles never a past tense in standard English: "The work done, we left".
_SHORT_PARTICIPLES = frozenset({"done", "gone", "sung", "begun", "rung", "drunk", "torn", "worn"})


def _is_participle_form(verb) -> bool:
    if verb.tag_ != "VBD" or not (
        verb.lower_.endswith(("en", "wn")) or verb.lower_ in _SHORT_PARTICIPLES
    ):
        return False
    if any(c.lower_ in _ARCHAIC_AUXILIARIES for c in verb.children):
        return False
    return not any(c.dep_ in ("aux", "auxpass") for c in verb.children)


# An absolute phrase (Quirk et al. 1985 §15.58; Biber et al. 1999 §10.3.4)
# is a noun phrase with a participle, adjective or phrase after it, attached
# to the clause before the comma and describing its subject, most often a
# part or a feeling of that subject: "He left the room, anger etched on his
# visage", "They spiraled into darkness, their hands still clutched
# together". The parser reads the participle as a past tense, so the phrase
# looks like a clause. It is read as an absolute phrase when every one of
# these holds:
# * its "verb" is a past form (or, after a past-tense clause, a bare
#   present form: "He watched his jaw clench, his hands wring") with no
#   auxiliary and no object, and is not "be", "have" or "do", which are
#   always finite;
# * its subject is a common noun, not a pronoun or a name ("he was", "Peter
#   moaned" are clauses);
# * it holds a possessive that refers back to the subject before the comma
#   ("He ..., his"; "Nina ..., her"; "They ..., their"). A possessive the
#   left clause already uses for someone else ("The blood in her veins
#   sang, her skin erupted") does not refer back to its subject.
# A genuine splice of this shape whose second subject belongs to the first
# speaker ("I gazed towards Charlie and Amy, my heart ached at ...") is lost:
# the words alone cannot tell "my heart ached" from "my heart broken".
_NOT_PARTICIPLES = frozenset(
    {"was", "were", "had", "did", "is", "are", "has", "does", "am", "'s", "'re", "'m", "'ve"}
)
_POSSESSIVE_OF = {
    "i": {"my"}, "we": {"our"}, "you": {"your"}, "he": {"his"}, "she": {"her"},
    "it": {"its"}, "they": {"their"},
}  # fmt: skip
_THIRD_SINGULAR_POSSESSIVES = frozenset({"his", "her", "its"})


def _is_absolute_phrase(left, left_subj, right, subj, hi: int, wide: bool = False) -> bool:
    """``wide``: a possessive after the left verb is the subject's own ("Robert
    argued in his cold way, his blue eyes fixed ..."); only one inside the
    subject ("The blood in her veins") is taken for someone else's."""
    if right.lower_ in _NOT_PARTICIPLES:
        return False
    if right.tag_ in ("VBP", "VBZ"):
        if left.tag_ != "VBD":
            return False
    elif right.tag_ not in ("VBD", "VBN"):
        return False
    doc = right.doc
    # What a dash sets off ("his hands wring - a nervous habit of his -") is a
    # parenthesis, not the verb's object.
    stop = next((t.i for t in doc[subj.i : hi] if _is_dash(t.text) or t.text == "-"), hi)
    if any(
        c.dep_ in ("aux", "auxpass", "dobj", "dative", "ccomp") and subj.i < c.i < stop
        for c in right.children
    ):
        return False  # (the left clause itself may hang on the right verb)
    if subj.pos_ != "NOUN":
        return False
    lower = left_subj.lower_
    if left_subj.pos_ == "PRON":
        wanted = _POSSESSIVE_OF.get(lower)
        if wanted is None:
            return False
    elif left_subj.tag_ in ("NNS", "NNPS"):
        wanted = {"their"}
    else:
        wanted = set(_THIRD_SINGULAR_POSSESSIVES)
        if any(c.dep_ == "conj" for c in left_subj.children):
            wanted = {"their"}  # "Tom and Selina sat ..., their books spread"
    before = doc[left.left_edge.i : subj.left_edge.i]  # the left clause, up to the comma
    used_left = {t.lower_ for t in (left_subj.subtree if wide else before) if t.tag_ == "PRP$"}
    if left_subj.pos_ != "PRON":
        wanted -= used_left
    end = right.right_edge.i + 1
    right_poss = [t for t in doc[subj.left_edge.i : min(end, hi)] if t.tag_ == "PRP$"]
    return bool(right_poss) and right_poss[0].lower_ in wanted


# Round 8 (items_fs3_fresh8: Victorian essays and early modern fiction). Each
# rule asks for positive evidence that the two sides are not two independent
# main clauses joined by the comma alone.

# Verbs of knowing, thinking, deciding and saying that take a clause as their
# object with "that" left out (Quirk et al. 1985 §16.31-16.35 on zero "that"
# clauses; Biber et al. 1999 §9.2.4). The shared parse carries no lemmas, so
# the forms are listed.
_MENTAL_VERBS = _REPORTING_VERBS | frozenset(
    {"decide", "decides", "decided", "feel", "feels", "felt", "realize", "realizes",
     "realized", "realise", "realises", "realised", "conclude", "concludes", "concluded",
     "reckon", "reckons", "reckoned", "fancy", "fancies", "fancied", "judge", "judged",
     "understand", "understands", "understood", "remember", "remembers", "remembered",
     "believes", "hopes", "fears", "wish", "wishes", "wished", "expect", "expects",
     "expected", "suspect", "suspects", "suspected", "gather", "gathered", "notice",
     "noticed", "learn", "learned", "learnt", "reflect", "reflected", "swear", "swore",
     "sworn", "agree", "agreed", "trust", "trusted", "doubt", "doubted", "presume",
     "presumed", "imagined", "guessed", "means", "meant", "sees", "seen", "knows",
     "admits", "admitted", "grants", "confesses", "confessed", "repeats", "repeated",
     "replies", "answers", "observes", "adds", "says", "tells"}
)  # fmt: skip
_VERB_OBJECT_DEPS = _COMPLEMENT_DEPS | frozenset({"acomp", "dobj"})

# Relative adverbs ("whereon", "wherein", "whereby", "whence", "whither")
# open a relative clause on the noun before them (Quirk et al. 1985 §17.12;
# Oxford English Dictionary, "whereon", adv. 2): "a dull sheen of metal,
# whereon sailing craft lay motionless" is one clause and its relative.
_RELATIVE_ADVERBS = frozenset(
    {"whereon", "whereupon", "wherein", "whereby", "whereof", "whereat", "wherefrom",
     "whereto", "whereunto", "wherewith", "whereinto", "whence", "whither"}
)  # fmt: skip

# Prepositions that, left without an object, show the object was moved in
# front of the clause ("The Missouri plan ..., I do not object to") or shared
# with the next clause ("Fools have laughed at, wise men scarcely understand
# them"): Quirk et al. 1985 §9.6 on stranded prepositions. "On", "in", "up"
# and the like are left out: without an object they are most often adverb
# particles ("he came in").
_STRANDABLE_PREPOSITIONS = frozenset(
    {"to", "at", "of", "for", "with", "about", "upon", "from", "into"}
)
_CORRELATIVES = frozenset({"both", "either", "neither"})
_CLAUSE_END = frozenset({".", "!", "?", ";", ":"})


def _has_stranded_preposition(verb) -> bool:
    return any(
        c.dep_ == "prep"
        and c.lower_ in _STRANDABLE_PREPOSITIONS
        and not any(g.dep_ in ("pobj", "pcomp") for g in c.children)
        for c in verb.children
    )


def _round8_not_two_clauses(
    left, left_subj, left_all, right, subj, comma, hi: int, mental: bool = True
) -> bool:
    """``mental=False``: the caller has already asked whether the left verb
    waits for its object (``_left_leads_into_right``)."""
    doc = comma.doc
    # "Rose knew very well, she was not ...", "I think, he is wrong": a verb
    # of knowing or saying with no object of its own before the comma takes
    # the clause after it as its object.
    if (
        mental
        and left.lower_ in _MENTAL_VERBS
        and not any(c.dep_ in _VERB_OBJECT_DEPS and c.i in left_all for c in left.children)
    ):
        return True
    # "..., a very bad old woman Anna said.", "It was true, he decided; ...":
    # a reporting or thinking clause closing the clause before it, its
    # speaker (a name or a pronoun) right before the verb and nothing after
    # it, is a reporting aside (Quirk et al. 1985 §15.53).
    if (
        (right.lower_ in _MENTAL_VERBS or right.lower_ in _REPORTING_ASIDE_VERBS)
        and right.i + 1 < len(doc)
        and doc[right.i + 1].text in _CLAUSE_END
        and doc[right.i - 1].pos_ in ("PROPN", "PRON")
    ):
        return True
    # "..., whereon sailing craft lay ...": a relative clause.
    if doc[comma.i + 1].lower_ in _RELATIVE_ADVERBS:
        return True
    # "... Mr. Harrison [47] asks that question, it reminds us": a note
    # number in brackets read as a subject. It is not one.
    for s in (left_subj, subj):
        if s.tag_ == "CD" and s.i > 0 and doc[s.i - 1].text in ("[", "("):
            return True
    # "..., both lay and learned": the first word of "both X and Y", not a
    # subject (Quirk et al. 1985 §13.33 on correlative coordination).
    if subj.lower_ in _CORRELATIVES and any(
        c.dep_ == "cc" and right.i < c.i < hi for c in right.children
    ):
        return True
    # "The plan recently adopted, I do not object to ...": a preposition left
    # without its object on either side.
    return _has_stranded_preposition(left) or _has_stranded_preposition(right)


# "reasonably-speaking", "generally speaking", "strictly speaking": a fixed
# disjunct (Quirk et al. 1985 §8.127), an adverb and "speaking", not a verb
# of the clause.
def _is_speaking_disjunct(doc, k: int) -> bool:
    if doc[k].lower_ != "speaking":
        return False
    j = k - 1
    while j >= 0 and doc[j].text in ("-", "\u2010"):
        j -= 1
    return j >= 0 and doc[j].pos_ == "ADV"


# Round 9: only unmistakable splices count. Rule by rule the splice reading
# kept fitting each new answer key and missing on the next one (unread
# novels, 2026-12-09: 25 of 33 places right), so the rules above now only
# propose a place, and a place counts only when it has the plainest shape a
# comma splice has (Quirk et al. 1985, App. III.8; Hacker, "A Writer's
# Reference", G6), the approach that made confidence words hold on unread
# papers. Recall is given up for precision. All of these must hold:
#  - the left clause starts the sentence (after at most one adverb or one
#    "and", "but" or "yet"), so no subordinator, preposition or participle
#    opens it, and its verb is not one of saying, knowing or thinking;
#  - each clause opens on its own subject, a personal pronoun, "this" or
#    "these", an existential "there", or a noun phrase headed by a noun or a
#    name with no verb inside it, and that subject is followed at once by a
#    finite verb or a modal (one adverb may stand between: "he surely was");
#  - the left clause is not "it is true", "it is clear" and the like, a
#    comment clause whose "that" was left out (Quirk et al. 1985 §15.54);
#  - the right subject comes right after the comma and starts with a small
#    letter (or is "I" or a name), so the comma is not the end of a sentence
#    whose full stop was lost;
#  - the right clause is not a tag: not a verb of saying or thinking with
#    nothing said in it ("..., he decided"), and not a subject and a bare
#    auxiliary repeating the left one ("..., Mame was");
#  - no dash, semicolon, colon or ellipsis stands between the left clause's
#    start and the right clause's verb.

_SPLICE_PRONOUNS = frozenset({"i", "you", "he", "she", "it", "we", "they", "thou", "ye"})
#: Pronouns standing for a noun phrase ("The one encourages ..., the other
#: creates ..."; "Some call it a crime, others call it human").
_SPLICE_NOMINALS = frozenset(
    {"this", "these", "one", "other", "another", "others", "some", "each", "both", "all",
     "none", "many", "most", "few", "something", "nothing", "everything", "anything",
     "someone", "everyone", "anyone", "nobody", "somebody", "everybody"}
)  # fmt: skip
#: Demonstratives that are a subject only at the very start of the sentence:
#: after a comma "that" is far more often a relative ("..., that could ...").
_SPLICE_LEFT_ONLY = frozenset({"that", "those"})
_SPLICE_OPENERS = frozenset({"and", "but", "yet"})
_TRUTH_ADJECTIVES = frozenset(
    {"true", "evident", "clear", "plain", "obvious", "certain", "possible", "probable",
     "likely", "manifest", "apparent", "undeniable", "unquestionable", "doubtless",
     "sure", "granted", "known", "said", "agreed", "allowed", "admitted"}
)  # fmt: skip
_ELLIPSIS = frozenset({"...", "\u2026", ". . ."})
#: Between a subject and its finite verb: at most two adverbs ("Her brown
#: hair now almost touched ...", "he surely was").
_MAX_ADVERBS_BEFORE_VERB = 2


def _plain_subject(subj, left_side: bool) -> bool:
    """A personal pronoun, a pronoun standing for a noun phrase, an
    existential "there", or a noun phrase headed by a noun, a name or a
    number (or by an adjective after "the": "the serviceable") with no finite
    verb in it."""
    if subj.dep_ == "expl":
        return subj.lower_ == "there"
    low = subj.lower_
    if low in _SPLICE_PRONOUNS:
        return True
    if not (
        low in _SPLICE_NOMINALS
        or (left_side and low in _SPLICE_LEFT_ONLY)
        or subj.pos_ in ("NOUN", "PROPN", "NUM")
        or (subj.pos_ == "ADJ" and any(c.dep_ == "det" for c in subj.children))
    ):
        return False
    return not any(t.tag_ in _FINITE_TAGS or t.text == "," for t in subj.subtree)


def _finite_right_after(subj, verb) -> bool:
    """The token right after the subject (past at most two adverbs) is the
    clause's finite verb or its finite auxiliary or modal."""
    doc = subj.doc
    k = subj.right_edge.i + 1
    n_adverbs = 0
    while (
        k < verb.i
        # an adverb, or a noun of time used as one ("scientists today are ...")
        and (doc[k].pos_ == "ADV" or (doc[k].dep_ == "npadvmod" and doc[k].head.i == verb.i))
        and n_adverbs < _MAX_ADVERBS_BEFORE_VERB
    ):
        k += 1
        n_adverbs += 1
    if k >= len(doc):
        return False
    t = doc[k]
    if t.i == verb.i:
        return verb.tag_ in _FINITE_TAGS
    return t.head.i == verb.i and t.dep_ in ("aux", "auxpass") and t.tag_ in _FINITE_TAGS


def _opens_a_clause(doc, lo: int, start: int) -> bool:
    """The left clause, starting at ``start``, opens the sentence (``lo``) or
    follows a semicolon or colon, after at most a bracket, one adverb or one
    "and", "but" or "yet" (with its comma)."""
    k = start - 1
    while k >= lo and doc[k].text == ",":
        k -= 1
    if k >= lo and (doc[k].lower_ in _SPLICE_OPENERS or doc[k].pos_ == "ADV"):
        k -= 1
    while k >= lo and doc[k].text in ("(", "["):
        k -= 1
    return k < lo or doc[k].text in (";", ":")


#: A fronted phrase longer than this is not the plain adverbial meant below.
_MAX_FRONTED_WORDS = 5


def _clause_start(verb, subj) -> int:
    """Where the clause starts: its subject, or the short adverbial of time or
    place in front of it ("Ten minutes later the tent was up", "Last night it
    rained": Quirk et al. 1985, ch. 8), which leaves the clause
    independent. The adverbial holds no verb, comma, wh-word or subordinator."""
    doc = verb.doc
    start = subj.left_edge.i
    fronted = [
        c
        for c in verb.children
        if c.i < subj.i and c.dep_ in ("advmod", "npadvmod", "prep") and c.right_edge.i < start
    ]
    for c in sorted(fronted, key=lambda t: -t.i):
        phrase = doc[c.left_edge.i : c.right_edge.i + 1]
        if c.right_edge.i != start - 1 or len(phrase) > _MAX_FRONTED_WORDS:
            break
        if any(
            t.pos_ in ("VERB", "AUX", "SCONJ")
            or t.is_punct
            or t.tag_ in _WH_TAGS
            or t.lower_ in _SUBORDINATORS
            for t in phrase
        ):
            break
        start = c.left_edge.i
    return start


def _third_clause_closes_series(right, hi: int) -> bool:
    """A third clause joined to the right one by a comma, followed by ", and"
    / ", or" ("A was ready, B were playing, C were gathering, and D ..."): the
    commas list a series of clauses, whatever the parser makes of D."""
    doc = right.doc
    for c in right.children:
        if c.dep_ != "conj" or c.i < right.i or not _is_finite(c):
            continue
        subj = _subject(c)
        if subj is None or doc[subj.left_edge.i - 1].text != ",":
            continue
        if any(t.text in (";", ":") or _is_dash(t.text) for t in doc[right.i : c.i]):
            continue  # a stronger mark ended the series before it
        if any(
            t.dep_ == "cc"
            and c.i < t.i < hi
            and t.lower_ in _LATER_JOINERS
            and doc[t.i - 1].text == ","
            for t in c.children
        ):
            return True
    return False


def _series_goes_on(left, right, hi: int) -> bool:
    """A later ", and" / ", or" joined to the two clauses' verbs opens one
    more item ("A, B, and the f2 ...", "A, B, and his mind so unfitted ..."):
    the commas list a series of clauses (Quirk et al. 1985 §13.92), even
    when the last item leaves its verb out."""
    doc = right.doc
    for k in range(right.i + 1, hi - 1):
        t = doc[k]
        if t.text in (";", ":") or (t.pos_ == "CCONJ" and t.lower_ not in _SERIES_CONJUNCTIONS):
            return False  # a stronger mark, or "but", closes what came before
        if (
            t.lower_ in _SERIES_CONJUNCTIONS
            and doc[k - 1].text == ","
            and t.head.i in (left.i, right.i)
        ):
            nxt = doc[k + 1]
            if nxt.pos_ in ("DET", "PRON", "PROPN", "NOUN", "NUM") and nxt.tag_ not in _WH_TAGS:
                return nxt.lower_ not in _RELATIVE_WORDS
    return False


def _unmistakable_splice(left, right, comma, lo: int, hi: int) -> bool:
    doc = comma.doc
    left_subj, subj = _subject(left), _subject(right)
    if left_subj is None or subj is None:
        return False
    for v in (left, right):
        if sum(1 for c in v.children if c.dep_ in _SUBJ_DEPS) > 1:
            return False  # two subjects on one verb: the parse is not to be trusted
    if not _opens_a_clause(doc, lo, _clause_start(left, left_subj)):
        return False
    if _may_carry_contact_clause(left, left_subj):
        return False
    if doc[left.left_edge.i].lower_ in _OLD_SUBORDINATORS:
        return False  # "Ere she could hear the news, ..."
    if not (_plain_subject(left_subj, True) and _plain_subject(subj, False)):
        return False
    if not (_finite_right_after(left_subj, left) and _finite_right_after(subj, right)):
        return False
    # A verb of saying, knowing or thinking with no object of its own takes
    # the clause after the comma as what is said ("I knew, he was lying").
    if (left.lower_ in _MENTAL_VERBS or left.lower_ in _REPORTING_ASIDE_VERBS) and not any(
        c.dep_ in _VERB_OBJECT_DEPS for c in left.children
    ):
        return False
    # "It is true, the Imitation could not ...": a comment clause.
    if left.lower_ in _TRUTH_ADJECTIVES or (
        left_subj.lower_ in ("it", "this", "that")
        and any(c.lower_ in _TRUTH_ADJECTIVES for c in left.children if c.i > left.i)
    ):
        return False
    first = doc[comma.i + 1]
    if (
        first.text[:1].isupper()
        and first.lower_ not in _SPLICE_PRONOUNS
        and first.tag_ not in ("PRP$", "NNP", "NNPS")
    ):
        return False  # "..., Whites of lower social standing had to ...": a lost full stop
    # A tag, not a clause: "..., he decided", "..., Mame was".
    if (right.lower_ in _MENTAL_VERBS or right.lower_ in _REPORTING_ASIDE_VERBS) and not any(
        c.dep_ in _VERB_OBJECT_DEPS for c in right.children
    ):
        return False
    if right.pos_ == "AUX" and not any(c.i > right.i and not c.is_punct for c in right.children):
        return False
    for t in doc[left_subj.left_edge.i : right.i + 1]:
        if t.text in (";", ":") or _is_dash(t.text) or t.text in _ELLIPSIS:
            return False
    if not (_finite_by_form(left) and _finite_by_form(right)):
        return False
    if _passive_past_form(right, subj):
        return False
    if _series_goes_on(left, right, hi) or _third_clause_closes_series(right, hi):
        return False
    if (
        left.lower_ == right.lower_ and _series_closed_without_comma(right, hi)
    ) or _noun_read_as_verb(left, right, subj):
        return False
    return not _later_clause_joined(right, hi)


def _series_closed_without_comma(right, hi: int) -> bool:
    """A plain "and" / "or" (no comma before it) right after the right
    clause opens one more clause of a series, "A, B and C" ("He had the men,
    he had the guns and he had the money too"), or its last item with the
    verb left out ("his touch was never surer and his eloquence more
    communicable"). Without the serial comma the commas still list a series
    (Chicago Manual of Style 17th ed. 6.19), which both labellers read as no
    splice (items_fs3_fresh11, two places). The caller asks for it only when
    the two clauses share their verb word (had / had, was / was; the
    pipeline here runs without a lemmatizer): with different
    verbs, "split the peninsula, the USSR controlled north and the USA
    controlled south" is a splice whose right clause has two halves."""
    doc = right.doc
    for k in range(right.i + 1, hi - 1):
        t = doc[k]
        if t.text in (",", ";", ":") or _is_dash(t.text):
            return False  # the right clause ended before any plain "and"
        if t.lower_ not in _LATER_JOINERS or t.pos_ != "CCONJ":
            continue
        stretch = []
        j = k + 1
        while j < hi and doc[j].text not in _STRETCH_ENDS:
            stretch.append(doc[j])
            j += 1
        if not stretch or stretch[0].tag_ not in ("PRP", "PRP$", "DT", "NNP", "NNPS"):
            return False
        ids = {s.i for s in stretch}
        for v in stretch:
            if _finite_by_form(v):
                s = _subject(v)
                if s is not None and s.i in ids and s.lower_ not in _RELATIVE_WORDS:
                    return True
        if (
            stretch[0].tag_ == "PRP$"
            and not any(s.pos_ in ("VERB", "AUX") for s in stretch)
            and any(s.tag_ in ("JJR", "RBR") for s in stretch)
            and any(c.tag_ in ("JJR", "RBR") for c in right.subtree)
        ):
            return True  # a gapped last item, parallel comparatives
        return False
    return False


def _noun_read_as_verb(left, right, subj) -> bool:
    """A present "-s" verb right after a bare singular noun subject, in a
    sentence whose left clause is in the past tense, is a plural noun the
    parser read as a verb ("His cheeks were of a brownish red, the cheek
    bones a little salient": "cheek bones" is one noun phrase with no verb).
    A narrative clause does not switch to the present after a comma."""
    return (
        right.tag_ == "VBZ"
        and right.lower_.endswith("s")
        and subj.tag_ == "NN"
        and subj.i == right.i - 1
        and left.tag_ == "VBD"
        and not any(c.dep_ in ("aux", "auxpass") for c in right.children)
    )


def _finite_by_form(verb) -> bool:
    """The clause's verb, or its auxiliary or modal, is finite by its form
    (morphology VerbForm=Fin, or a modal), never a past participle (VBN)
    standing alone: "..., her heart gripped by pain" has no finite verb."""

    def fin(t) -> bool:
        return t.tag_ == "MD" or (t.tag_ in _FINITE_TAGS and "Fin" in t.morph.get("VerbForm"))

    if fin(verb):
        return True
    if verb.tag_ == "VBN" and not any(c.dep_ in ("aux", "auxpass") for c in verb.children):
        return False
    return any(c.dep_ in ("aux", "auxpass") and fin(c) for c in verb.children)


#: Complements that make a past form an active verb with its own object.
_ACTIVE_COMPLEMENTS = frozenset(
    {"dobj", "dative", "attr", "acomp", "oprd", "ccomp", "xcomp", "aux", "auxpass"}
)


def _passive_past_form(verb, subj) -> bool:
    """A regular "-ed" form, with no auxiliary and no object, followed at once
    by "by" and a noun phrase, after a noun subject with a possessive ("her
    heart gripped by pain"): an absolute phrase, a past participle with its
    agent (Quirk et al. 1985 §3.63, §15.58), whatever tag the parser gave it.
    "-ed" past tense and past participle are one form, so only the passive
    agent tells them apart; without the possessive ("..., the boy walked by
    the river") the "by" is as likely a place and the clause is kept."""
    doc = verb.doc
    if verb.tag_ not in ("VBD", "VBN") or not verb.lower_.endswith("ed"):
        return False
    if subj.pos_ != "NOUN" or not any(c.tag_ == "PRP$" for c in subj.children):
        return False  # "..., the boy walked by the river" is a clause
    # (the left clause itself may hang on the right verb, before its subject)
    if any(c.dep_ in _ACTIVE_COMPLEMENTS and c.i > subj.i for c in verb.children):
        return False
    k = verb.i + 1
    return k + 1 < len(doc) and doc[k].lower_ == "by" and doc[k + 1].pos_ != "PUNCT"


#: Conjunctions that, after a comma, join one more clause to a series of
#: clauses ("A, B, and C"). Not "but": "A, B, but C" contrasts C with what
#: came before, and both labellers read the comma between A and B as a
#: splice there (items_fs3_fresh and fresh7, five places).
_LATER_JOINERS = frozenset({"and", "or"})
_STRETCH_ENDS = frozenset({",", ";", ":", ".", "!", "?"})


def _later_clause_joined(right, hi: int) -> bool:
    """Read from the words, not from where the parse hangs the conjunction:
    later in the sentence (before any semicolon, colon, dash or ", but"), a
    comma and "and" or "or" open

    * one more clause with its own subject and finite verb ("One received
      ..., another was placed ..., two others were appointed ..., and
      several medical men received ..."; "..., and with a snarl he
      bounded ..."), so the commas list a series of clauses (Quirk et al.
      1985 §13.92; Chicago Manual of Style 17th ed. 6.19, 6.22);
    * the last item of such a series with its verb left out ("..., courtiers
      were such under Louis XIV, and ecclesiastics at Rome": Quirk et al.
      §13.92 on gapping), a noun phrase and a phrase after it running to the
      end of the sentence with no verb; or
    * right after the right clause, a predicate with no subject and no
      finite verb ("Men were shaking hands, it did not matter with whom, and
      bubbling over ..."): the right clause is an aside interrupting the
      left one, which goes on after it."""
    doc = right.doc
    first = True
    for k in range(right.i + 1, hi - 1):
        t = doc[k]
        if t.text in (";", ":") or _is_dash(t.text):
            return False
        if t.pos_ == "CCONJ" and t.lower_ not in _LATER_JOINERS and doc[k - 1].text == ",":
            return False  # ", but" closes the series before it ("A, B, C, but D, and E")
        if t.lower_ not in _LATER_JOINERS or doc[k - 1].text != ",":
            continue
        j = k + 1
        while j < hi and (doc[j].text == "," or doc[j].pos_ == "ADV"):
            j += 1
        stretch = []
        while j < hi and doc[j].text not in _STRETCH_ENDS:
            stretch.append(doc[j])
            j += 1
        if not stretch:
            first = False
            continue
        if stretch[0].lower_ in _RELATIVE_WORDS or stretch[0].tag_ in _WH_TAGS:
            first = False
            continue  # "..., and which ...": a relative clause, not one more item
        ids = {s.i for s in stretch}
        for v in stretch:
            if not _finite_by_form(v):
                continue
            s = _subject(v)
            if s is not None and s.i in ids and s.lower_ not in _RELATIVE_WORDS:
                if s.tag_ not in _WH_TAGS and not _has_mark(v):
                    return True
        lead = stretch[0]
        if (
            first
            and lead.tag_ in ("VBG", "VBN")
            and _subject(lead) is None
            and _comma_count(doc, right.i, k) == 1
        ):
            return True  # the left clause goes on after an aside
        if (
            j >= hi - 1
            and not any(s.pos_ in ("VERB", "AUX") for s in stretch)
            and lead.pos_ in ("NOUN", "PROPN", "DET", "ADJ", "NUM")
            and any(s.pos_ == "ADP" for s in stretch)
            and not _in_noun_list(t)
        ):
            return True  # a last clause with its verb left out
        first = False
    return False


def _comma_count(doc, a: int, b: int) -> int:
    return sum(1 for t in doc[a:b] if t.text == ",")


def _in_noun_list(cc) -> bool:
    """The conjunction closes a list of three or more nouns ("pears, plums,
    and figs"), not a series of clauses."""
    head = cc.head
    if head.pos_ not in ("NOUN", "PROPN", "PRON", "NUM"):
        return False
    conj_children = [c for c in head.children if c.dep_ == "conj"]
    return head.dep_ == "conj" or len(conj_children) > 1


# The core test, read from the words on either side of one comma (2026-12-23,
# after school papers showed most real splices refused). The rules above start
# from a link between two verbs in the parse and refuse any left clause that
# holds a subordinate word; a pupil's splice often has a relative clause in its
# subject ("The boy who sat behind me laughed, I ..."), an "as" or "before"
# that marks no clause ("as much", "before lunch"), or an earlier clause joined
# by "but". None of that makes the clause next to the comma dependent. So here:
#  - the right side opens, straight after the comma or after a conjunct
#    ("however", "therefore", "then": Quirk et al. 1985 §8.134 ff.; a
#    conjunct is an adverb and joins nothing, Hacker G6), on its own subject
#    followed by its finite verb;
#  - the left side is a clause with its own subject and finite verb that runs up
#    to the comma, is not subordinate, and starts the sentence, or follows a
#    semicolon or colon, an opening phrase or clause and its comma, or a
#    coordinator joining it to such a clause;
#  - none of the look-alikes named above (a series, a comment or reporting
#    clause, an absolute phrase, "so tired, I ...") fits.
_CONJUNCTS_WITH_COMMA = frozenset({"however"})  # "however he tried" is a subordinate clause
_CONJUNCTS = _CONJUNCTS_WITH_COMMA | frozenset(
    {"therefore", "then", "thus", "hence", "consequently", "accordingly", "moreover",
     "furthermore", "besides", "nevertheless", "nonetheless", "instead", "otherwise",
     "meanwhile", "afterwards", "afterward", "additionally", "also", "similarly",
     "likewise", "finally", "eventually"}
)  # fmt: skip
#: Linking phrases that do a conjunct's work before the second clause.
_CONJUNCT_PHRASES = (
    ("for", "example"), ("for", "instance"), ("in", "fact"), ("in", "addition"),
    ("as", "a", "result"), ("after", "all"), ("of", "course"), ("on", "the", "other", "hand"),
)  # fmt: skip
#: Adverbs of time or likelihood that open a clause as those in -ly do.
_OPENING_ADVERBS = frozenset(
    {"now", "maybe", "perhaps", "sometimes", "today", "soon", "still", "here", "there"}
)
#: After "that", what can only make it a pronoun ("that is why ...").
_AFTER_DEMONSTRATIVE = frozenset({"why", "how", "what", "where", "when", "because"})


def _is_demonstrative_that(tok, comma) -> bool:
    """ "That" right after a comma as the subject of "is" / "was", standing
    for the clause before it ("..., that is three hours"), not a relative
    pronoun: a relative needs a noun to refer to right before the comma, is
    not contracted in print ("that's"), agrees with that noun ("works
    nights, that means ..."), and does not take "why" or "because" as its
    complement. "That is," and "that is to say" explain a word."""
    doc = tok.doc
    if tok.lower_ != "that" or tok.i + 2 >= len(doc):
        return False
    be, nxt = doc[tok.i + 1], doc[tok.i + 2]
    if be.lower_ not in ("is", "was", "'s", "\u2019s", "means", "meant") or nxt.is_punct:
        return False
    if nxt.lower_ == "all" and doc[min(tok.i + 3, len(doc) - 1)].is_punct:
        return False  # "..., that was all."
    if nxt.lower_ == "to" and doc[min(tok.i + 3, len(doc) - 1)].lower_ == "say":
        return False
    if be.lower_ in ("'s", "\u2019s") or nxt.lower_ in _AFTER_DEMONSTRATIVE:
        return True
    noun = doc[comma.i - 1]
    if be.lower_ in ("is", "was", "means") and noun.tag_ in ("NNS", "NNPS"):
        return True
    return noun.pos_ not in ("NOUN", "PROPN", "PRON", "DET")


def _is_bare_form(verb, subj) -> bool:
    """A plain form after a singular noun ("she watched John bring the
    stones") does not agree with it, so it is no finite present tense."""
    return (
        verb.tag_ == "VBP"
        and subj.tag_ in ("NN", "NNP")
        and not any(c.dep_ == "conj" for c in subj.children)
        and not any(c.dep_ in ("aux", "auxpass") for c in verb.children)
    )


def _right_clause_at(comma, hi: int):
    """(verb, subject) of the finite clause opening after ``comma``, or None."""
    doc = comma.doc
    k = comma.i + 1
    for phrase in _CONJUNCT_PHRASES:
        n = len(phrase)
        if k + n < hi and tuple(t.lower_ for t in doc[k : k + n]) == phrase:
            k += n + (doc[k + n].text == ",")
            break
    if (
        k + 1 < hi
        and doc[k].dep_ == "advmod"
        and doc[k].head.i > k + 1
        and doc[k].head.pos_ in ("VERB", "AUX")
        and (doc[k].lower_ in _OPENING_ADVERBS or doc[k].lower_.endswith("ly"))
        and doc[k].lower_ != "only"
    ):
        k += 1  # "..., luckily it still worked"
    if k < hi and doc[k].lower_ in _CONJUNCTS:
        followed = k + 1 < hi and doc[k + 1].text == ","
        if doc[k].lower_ in _CONJUNCTS_WITH_COMMA and not followed:
            return None
        k += 2 if followed else 1
    if k >= hi:
        return None
    if _is_demonstrative_that(doc[k], comma):
        that, verb = doc[k], doc[k + 1]
        if verb.dep_ in ("aux", "auxpass"):
            verb = verb.head
        return (verb, that) if _is_finite(verb) and _subject(verb) == that else None
    if _restarts_after_comma(doc[k]) or doc[k].dep_ == "mark" or doc[k].pos_ == "SCONJ":
        return None
    for subj in doc[k:hi]:
        if subj.is_punct:
            break
        if subj.dep_ not in _SUBJ_DEPS or subj.left_edge.i != k or subj.head.i < subj.i:
            continue
        verb = subj.head
        if (
            verb.i < hi
            and _is_finite(verb)
            and not _has_mark(verb)
            and verb.dep_ not in ("relcl", "acl")
            and _plain_subject(subj, False)
            and _finite_right_after(subj, verb)
            and not _is_bare_form(verb, subj)
            and not any(t.text in ("_", "*") for t in doc[k : verb.i + 1])  # "new _facts_"
            and not any(
                t.tag_ in _WH_TAGS or t.lower_ in _RELATIVE_WORDS | _RELATIVE_ADVERBS
                for t in subj.subtree
            )
        ):
            return verb, subj
    return None


def _left_subject_ok(subj) -> bool:
    """A plain subject, or one whose noun carries a relative clause of its own
    ("A man who was mowing his lawn")."""
    if _plain_subject(subj, True):
        return True
    if subj.pos_ not in ("NOUN", "PROPN") and subj.lower_ not in _SPLICE_NOMINALS:
        return False
    inside = {t.i for c in subj.children if c.dep_ == "relcl" and c.i > subj.i for t in c.subtree}
    return bool(inside) and not any(
        t.i not in inside and (t.tag_ in _FINITE_TAGS or t.tag_ in _WH_TAGS) or t.text == ","
        for t in subj.subtree
    )


def _is_independent_from(verb, lo: int, start: int, depth: int = 0) -> bool:
    """The clause of ``verb``, starting at ``start``, stands on its own: it
    opens the sentence or follows a semicolon or colon (past one adverb or
    coordinator), follows an opening phrase or subordinate clause set off by a
    comma, or is coordinated with a clause that does."""
    doc = verb.doc
    if _is_subordinate(verb):
        return False
    if _opens_a_clause(doc, lo, start):
        # "So that whatsoever there is ...": a wh-word or "that" is no opener.
        return start == lo or not (
            doc[start - 1].tag_ in _WH_TAGS
            or doc[start - 1].lower_ in _RELATIVE_WORDS
            or (doc[start - 1].lower_ in _SUBORDINATORS and doc[start - 1].lower_ != "so")
        )
    prev = doc[start - 1]
    if prev.pos_ == "CCONJ" and prev.lower_ in ("and", "but", "or", "so", "yet"):
        # The parser may hang the clause on the one after the comma instead;
        # the coordinator itself still hangs on the clause before it.
        head = verb.head if verb.dep_ == "conj" and verb.head.i < verb.i else prev.head
        if head.i >= prev.i or depth > 3:
            return False
        subj = _subject(head)
        return (
            subj is not None
            and subj.i < head.i
            and _is_finite(head)
            and _left_subject_ok(subj)
            and _is_independent_from(head, lo, _clause_start(head, subj), depth + 1)
        )
    if prev.text != ",":
        return False
    # An opening phrase or subordinate clause, hanging on this verb and
    # reaching from the start of the sentence to this comma.
    opening = [c for c in verb.children if c.i < start and c.dep_ in ("prep", "advcl", "npadvmod")]
    if len(opening) != 1 or opening[0].right_edge.i != start - 2:
        return False
    if opening[0].dep_ == "advcl" and not _is_subordinate(opening[0]):
        return False
    if opening[0].dep_ != "advcl" and any(t.dep_ == "mark" for t in doc[lo:start]):
        return False  # "If, then, in such a school, nothing is taught, it ..."
    return _opens_a_clause(doc, lo, opening[0].left_edge.i)


def _left_clause_at(comma, lo: int, right):
    """(verb, subject, start) of the independent clause that runs up to
    ``comma``, or None. The clause may hold a relative or subordinate clause
    after its verb or inside its subject."""
    doc = comma.doc
    right_ids = {t.i for t in doc[comma.i :]}
    for subj in reversed(doc[lo : comma.i]):  # the clause nearest the comma
        if subj.dep_ not in _SUBJ_DEPS:
            continue
        verb = subj.head
        if not (subj.i < verb.i < comma.i) or not _is_finite(verb):
            continue
        if not (_left_subject_ok(subj) and _finite_right_after(subj, verb)):
            continue
        start = _clause_start(verb, subj)
        own = _subtree_ids(verb) - right_ids
        if any(t.i not in own for t in doc[start : comma.i] if not t.is_punct):
            continue
        if doc[start].tag_ in _WH_TAGS or not _is_independent_from(verb, lo, start):
            continue
        return verb, subj, start
    return None


#: Verbs that, with "it" as subject and no complement, wait for the clause that
#: "it" stands for ("It would seem, there is ..."; "it was discovered, ...").
_SEEM_VERBS = frozenset({"seem", "seems", "seemed", "appear", "appears", "appeared"})
_FOUND_VERBS = frozenset(
    {"found", "discovered", "shown", "proved", "proven", "stated", "noted", "argued", "claimed",
     "reported", "announced", "determined", "estimated", "assumed", "rumored", "rumoured"}
)  # fmt: skip


def _is_gapped_passive(left, right, subj) -> bool:
    """A second item of a passive clause with its "be" left out ("a point
    must be passed, a corner turned within one"): after a passive left clause,
    "a" + noun + a past form that may be a participle, with no auxiliary and
    no object of its own (Quirk et al. 1985 §13.92 on gapping)."""
    return (
        any(c.dep_ == "auxpass" for c in left.children)
        and right.tag_ in ("VBD", "VBN")
        and any(c.lower_ in ("a", "an") for c in subj.children)
        and not any(c.dep_ in _ACTIVE_COMPLEMENTS and c.i > subj.i for c in right.children)
    )


def _comma_belongs_to_right(left, start: int, right, comma) -> bool:
    """Words before the comma open the clause after it, so the comma closes an
    opening phrase and something else joins the clauses: "..., but, on her
    leaving, Jennie wrote", "... and, pressing them tightly, he bound them",
    "... realized that without help, he could not". Read two ways: a word of
    the stretch hangs on the right clause, or a coordinator in it has no
    second item of its own before the comma."""
    doc = comma.doc
    right_ids = _subtree_ids(right)
    if left.i not in right_ids and any(
        i in right_ids and not doc[i].is_punct for i in range(start, comma.i)
    ):
        return True
    for cc in doc[left.i : comma.i]:
        if cc.pos_ != "CCONJ" or cc.dep_ == "preconj":
            continue
        items = [t for t in doc[cc.i + 1 : comma.i] if t.dep_ == "conj" and t.head.i < cc.i]
        if not items or items[0].pos_ in ("SCONJ", "ADP"):
            return True
        item = items[0]
        if item.tag_ in ("VBG", "VBN") and item.head.tag_ != item.tag_:
            if not any(c.dep_ in ("aux", "auxpass") for c in item.children) and (
                item.head.pos_ in ("VERB", "AUX")
            ):
                return True  # "He came home and, seeing the mess, he ..."
        if doc[cc.i - 1].text == "," and not any(
            t.pos_ in ("VERB", "AUX") for t in doc[cc.i + 1 : comma.i]
        ):
            nouns = {"NOUN", "PROPN", "PRON", "NUM"}
            if not (item.pos_ in nouns and item.head.pos_ in nouns and item.dep_ == "conj"):
                return True  # "I was tired, but today, he ..."
            if any(t.ent_type_ in ("DATE", "TIME") for t in item.subtree):
                return True
    return False


def _left_leads_into_right(left, left_subj, start: int, comma) -> bool:
    """The left clause is not complete without what follows the comma: a verb
    of saying or knowing waiting for its object, a degree word waiting for its
    result ("so tired, I ..."), or a last clause that opens the right one ("I
    laughed and when he came, he ...")."""
    doc = comma.doc
    if (
        doc[start].lower_ == "in"
        and doc[start + 1].lower_ == "that"
        and doc[start + 1].dep_ == "pobj"
    ):
        return True  # "In that the plan is fair, it ...": a complex subordinator
    if doc[start].lower_ == "now" or (start > 0 and doc[start - 1].lower_ == "now"):
        return True  # "Now I am older, I know better": "now (that)"
    if left.lower_ in ("own", "confess", "admit", "grant") and not any(
        c.dep_ in ("dobj", "ccomp") and left.i < c.i < comma.i for c in left.children
    ):
        return True  # "I own to you, I do not understand ..."
    if left_subj.lower_ == "it" and not any(
        c.dep_ in _VERB_OBJECT_DEPS - {"prep"} and left.i < c.i < comma.i for c in left.children
    ):
        if left.lower_ in _SEEM_VERBS | _FOUND_VERBS | _COMMENT_VERBS:
            return True
    if sum(t.text in "([" for t in doc[start : comma.i]) != sum(
        t.text in ")]" for t in doc[start : comma.i]
    ):
        return True  # the comma stands inside a bracket
    negated = any(t.dep_ == "neg" or t.lower_ in _NEGATORS for t in doc[start : left.i])
    verbs = [left] + [c for c in left.subtree if left.i < c.i < comma.i and c.dep_ == "conj"]
    for v in verbs:
        if (v.lower_ in _MENTAL_VERBS or v.lower_ in _REPORTING_ASIDE_VERBS) and not any(
            c.dep_ in _VERB_OBJECT_DEPS and v.i < c.i < comma.i for c in v.children
        ):
            # "Nobody would even notice, lunch is boring": what nobody notices
            # is not asserted after a comma; only a plain statement of
            # knowing or saying leads into its object.
            if not (v.i == left.i and negated and v.tag_ == "VB"):
                return True
        # "I would say to them, I wished ...": the hearer is no object
        if v.lower_ in _REPORTING_ASIDE_VERBS and not any(
            c.dep_ in ("dobj", "ccomp", "xcomp") and v.i < c.i < comma.i for c in v.children
        ):
            return True
    if doc[comma.i - 1].lower_ in _REPORTING_VERBS and not negated:
        return True
    inside = list(doc[start : comma.i])
    if any(
        t.tag_ in ("WDT", "WP") and t.dep_ == "pobj" and t.head.head.pos_ in ("NOUN", "PROPN")
        for t in inside
    ):
        return True  # "a corner from which, ..., they could see": its clause comes later
    if _degree_waits_for_result(inside) or inside[-1].lower_ == "so":
        return True
    if left.lower_ in _BE_FORMS and left.i == comma.i - 1:
        return True  # "The reason is, we need more time": the complement follows
    for a, b in zip(inside, inside[1:], strict=False):
        if a.pos_ == "CCONJ" and (b.tag_ in _WH_TAGS or b.lower_ in _SUBORDINATORS):
            return True
        # "is that, not being ready, we ...", "believe that if he tried, he ...":
        # the "that" clause goes on after the comma
        if a.lower_ == "that" and a.dep_ == "mark":
            if b.text == "," or b.pos_ == "SCONJ" or b.tag_ == "WRB":
                return True
        if a.i == left.i and a.lower_ in _BE_FORMS and b.tag_ == "WRB":
            return True  # "it is when laying aside his pride, he ..."
    if left_subj.lower_ in ("it", "this", "that") and any(
        c.lower_ in _TRUTH_ADJECTIVES for c in left.children if left.i < c.i < comma.i
    ):
        return True
    # Commas of its own are fine in a list of things, not around a clause.
    commas = [t.i for t in inside if t.text == ","]
    return bool(commas) and any(
        t.tag_ in _FINITE_TAGS or t.tag_ in _WH_TAGS or t.dep_ == "mark"
        for t in doc[commas[0] : comma.i]
    )


def _spliced_at_comma(comma, lo: int, hi: int) -> bool:
    """Two independent clauses meet at ``comma`` and only it joins them."""
    doc = comma.doc
    if comma.i == lo or doc[comma.i - 1].text == ",":
        return False  # a doubled comma is a typing slip, counted as one
    if comma.i + 1 < hi and doc[comma.i + 1].lower_ in _COORDINATORS:
        return False  # ", so fewer drivers would ...": a coordinator joins them
    found = _right_clause_at(comma, hi)
    if found is None:
        return False
    right, subj = found
    met = _left_clause_at(comma, lo, right)
    if met is None:
        return False
    left, left_subj, start = met
    if right.dep_ == "advcl" and start > lo and doc[start - 1].text == ",":
        return False  # "If the food is good, the staff kind, the rooms clean, ...": a series
    left_all = set(range(start, comma.i))
    first = doc[comma.i + 1]
    if first.text[:1].isupper() and first.lower_ not in _SPLICE_PRONOUNS:
        if first.tag_ not in ("PRP$", "NNP", "NNPS"):
            return False
    if any(
        t.text in (";", ":") or _is_dash(t.text) or t.text in _ELLIPSIS
        for t in doc[start : right.i + 1]
    ):
        return False
    if sum(1 for i in left_all if not doc[i].is_punct) < _MIN_CLAUSE_WORDS:
        return False
    n_right = 0
    for t in doc[comma.i + 1 : hi]:
        if t.is_punct and t.i > subj.i:
            break
        n_right += not t.is_punct
    if n_right < _MIN_CLAUSE_WORDS:
        return False
    after = next((t for t in doc[right.i : hi] if t.is_punct), None)
    if after is not None and after.text == "," and after.i + 1 < hi:
        nxt = doc[after.i + 1]
        if n_right <= _PARENTHETICAL_MAX_WORDS:
            return False  # an aside ("..., it must be said, ...") or an item of a series
        if nxt.lower_ in _RELATIVE_WORDS:
            return False  # "..., the pencil held in his hand, that moved her": an aside
        if left_subj.lower_ == subj.lower_ == nxt.lower_:
            return False  # "He was ..., he was ..., he was ...": a series of three
    if subj.lower_ == "all" and any(doc[i].text == "," for i in left_all):
        return False  # "Things great, small, new, old, all are ...": "all" sums up a list
    if _left_leads_into_right(left, left_subj, start, comma) or _comma_belongs_to_right(
        left, start, right, comma
    ):
        return False
    if (right.lower_ in _MENTAL_VERBS or right.lower_ in _REPORTING_ASIDE_VERBS) and not any(
        c.dep_ in _VERB_OBJECT_DEPS and c.i > right.i for c in right.children
    ):
        return False
    if right.pos_ == "AUX" and not any(c.i > right.i and not c.is_punct for c in right.children):
        return False
    for v in (left, right):
        if sum(1 for c in v.children if c.dep_ in _SUBJ_DEPS) > 1 or not _finite_by_form(v):
            return False
    return not (
        _may_carry_contact_clause(left, left_subj)
        or doc[start].lower_ in _OLD_SUBORDINATORS
        or _is_appositive_with_contact_clause(subj)
        or _is_proportional_pair(doc, start, comma.i + 1)
        or _is_reporting_aside(right, comma)
        or _is_comment_clause(right, comma)
        or _round8_not_two_clauses(left, left_subj, left_all, right, subj, comma, hi, False)
        or _opens_with_time_subordinator(left, left_subj)
        or _coordinated_after_fronted_adverbial(doc, start, comma.i)
        or _only_as_conjunction(first, left_all)
        or _not_a_word(left_subj)
        or _not_a_word(subj)
        or _is_participle_form(left)
        or _is_participle_form(right)
        or _is_postposed_participle(right, subj, left)
        or _is_absolute_phrase(left, left_subj, right, subj, hi, wide=True)
        or _passive_past_form(right, subj)
        or _is_gapped_passive(left, right, subj)
        or _noun_read_as_verb(left, right, subj)
        or _ends_in_coordinated_series(left, right, hi)
        or _series_goes_on(left, right, hi)
        or _third_clause_closes_series(right, hi)
        or (left.lower_ == right.lower_ and _series_closed_without_comma(right, hi))
        or _later_clause_joined(right, hi)
    )


def _sentence_has_splice(toks) -> bool:
    """True when some comma in the sentence ``toks`` joins two clauses alone.

    A sentence longer than ``_MAX_SPLICE_TOKENS`` tokens is not read: the
    longest sentence holding a splice in the dev corpus has 66 tokens, and
    the check costs time in proportion to links times sentence length, so an
    unpunctuated 2,000-word block would otherwise take seconds.

    Work is linear in the clause links: a candidate is a head and dependent
    joined as ``conj``/``ccomp``/``parataxis``, and the only comma that can
    join them is the one right before the right clause's subject (that is
    what ``_splice_at`` requires), so each link is checked at one comma
    instead of at every comma of the sentence."""
    if not toks or len(toks) > _MAX_SPLICE_TOKENS:
        return False  # empty, or too long to read (not measured, never guessed)
    lo, hi = toks[0].i, toks[-1].i + 1
    doc = toks[0].doc
    if _holds_speech(toks):
        return False  # dialogue (``_splice_at`` refuses every comma here too)
    if _run_together(toks) or _splices_v3.opens_misspelt_subordinate(toks[0]):
        return False
    for dep in toks:
        if dep.head.i == dep.i or not (dep.dep_ in _CLAUSE_LINKS or _is_unmarked_clause(dep)):
            continue
        left, right = sorted((dep, dep.head), key=lambda t: t.i)
        if not (lo <= left.i and right.i < hi):
            continue
        subj = _subject(right)
        if subj is None:
            continue
        c = subj.left_edge.i - 1
        if not (left.i < c < right.i) or doc[c].text != ",":
            continue
        if _splice_at(left, right, doc[c], lo, hi) and _unmistakable_splice(
            left, right, doc[c], lo, hi
        ):
            return True
    if any(t.text == "," and _spliced_at_comma(t, lo, hi) for t in toks):
        return True
    return _short_clause_spliced(toks)


#: Past forms that cannot be a participle, so "The bell rang, ..." is a clause
#: ("The work finished, we left" may be "the work being finished").
_PAST_ONLY = frozenset(
    """
    rang broke fell went came began flew grew sang sank shook spoke stole swam took tore woke
    wore wrote ran rose drove froze gave ate blew chose drew knew saw threw
    """.split()
)


def _short_clause_spliced(toks) -> bool:
    """ "The bell rang, we ran outside.": the small parser reads "bell rang" as
    one compound word, so the first clause has no subject. A verb form that can
    only be a past tense, right after a determiner and a noun it wrongly owns,
    is that noun's verb. Only the plain case is read: that clause opens the
    sentence, its comma is the only one, and a pronoun and its verb follow."""
    commas = [t for t in toks if t.text == ","]
    if len(commas) != 1:
        return False
    k = commas[0].i - toks[0].i
    if k < 3 or k + 2 >= len(toks) or toks[k - 1].lower_ not in _PAST_ONLY:
        return False
    verb, noun = toks[k - 1], toks[k - 2]
    if noun.pos_ != "NOUN" or noun.dep_ != "compound" or noun.head.i != verb.i:
        return False
    if toks[0].tag_ not in ("DT", "PRP$") or any(
        t.tag_ not in ("JJ", "NN") for t in toks[1 : k - 1]
    ):
        return False
    subj = toks[k + 1]
    return subj.lower_ in _SPLICE_PRONOUNS and subj.dep_ in _SUBJ_DEPS and _is_finite(subj.head)


_MAX_SPLICE_TOKENS = 150

# Words that open a sentence, written in capitals inside one right after
# another word ("The President is to be the In most of these particulars"):
# preprocessing removed a long quotation there and joined what was left, so
# the "sentence" is two pieces run together and is not read.
_FUNCTION_POS = frozenset({"ADP", "DET", "PRON", "ADV", "CCONJ", "SCONJ", "AUX", "PART"})


def _run_together(toks) -> int | None:
    """Where in ``toks`` the second piece opens; None for a whole sentence."""
    for k, (prev, t) in enumerate(zip(toks, toks[1:], strict=False), 1):
        if (
            t.text.istitle()
            and t.text != "I"
            and t.pos_ in _FUNCTION_POS
            and prev.is_alpha
            and not prev.text[:1].isupper()
        ):
            return k
    return None


@once_per_paper
def comma_splice_spans(doc: TextDoc) -> list[Span]:
    """fs3: spans (in ``doc.clean``) of the sentences holding a comma splice.

    The word order is read up to a capital inside the sentence: what stands
    before it is one piece, whether text was removed there or the student
    typed the capital ("the car, it is quick when They are late")."""
    parsed = _parsed_sentences(doc)
    if parsed is None:
        return []
    return [
        span
        for _, span, toks in parsed
        if _sentence_has_splice(toks)
        or _splices_v3.spliced_by_word_order(toks[: _run_together(toks)])
    ]


# ── Polysyndeton (fs3) ───────────────────────────────────────────────────────
# Polysyndeton is a series of three or more coordinated items in which a
# conjunction comes before every item after the first ("X and Y and Z");
# asyndeton is such a series with no conjunction at all ("X, Y, Z")
# (Quirk et al. 1985, 13.6, 13.92; Biber et al. 1999, 2.4.7 on coordination).
# A series is read from the parse: an item and its chain of ``conj``
# dependents. "But" does not make a list; a series of numbers ("nine hundred
# and ninety") is one number, not a list. An ordinary list ("X, Y, and Z")
# is neither and is not counted.

_LIST_CONJUNCTIONS = frozenset({"and", "or", "nor"})
_MAX_ITEM_WORDS = 8


def _word_family(tok) -> str:
    if tok.pos_ in ("NOUN", "PROPN", "PRON"):
        return "nominal"
    if tok.pos_ in ("VERB", "AUX"):
        return "verbal"
    if tok.tag_ in ("JJR", "RBR"):
        return "ADJ"  # "louder and messier and lazier": one form, two tags
    return tok.pos_


def _list_item_read_as_apposition(items):
    """The last noun of a bare comma list, which the parser often reads as
    renaming the one before ("sharper minds, calmer moods, happier homes",
    "homes" as an apposition), or None. After two nouns already coordinated by
    a comma, a third of the same number, built the same way (all with an
    article or none), right after the last comma and closing the clause is one
    more item, not a new name for the second (Quirk et al. 1985 on asyndetic
    coordination and apposition)."""
    if len(items) < 2 or any(t.tag_ not in ("NN", "NNS") for t in items):
        return None
    doc = items[-1].doc

    def has_det(t) -> bool:
        return any(c.dep_ in ("det", "poss") for c in t.children)

    for t in items:
        for c in t.children:
            if c.dep_ != "appos" or c.i < items[-1].i:
                continue
            end = c.right_edge.i + 1
            if (
                c.tag_ == items[-1].tag_
                and has_det(c) == has_det(items[-1]) == has_det(items[0])
                and doc[c.left_edge.i - 1].text == ","
                and (end >= len(doc) or doc[end].text in _CLAUSE_END)
            ):
                return c
    return None


def _coordination_groups(toks):
    """Each coordination series in ``toks``: (items in order, cc tokens)."""
    lo, hi = toks[0].i, toks[-1].i + 1
    out = []
    for head in toks:
        if head.dep_ == "conj":
            continue
        items, stack = [head], [head]
        while stack:
            t = stack.pop()
            for c in t.children:
                if c.dep_ == "conj":
                    items.append(c)
                    stack.append(c)
        items.sort(key=lambda t: t.i)
        last = _list_item_read_as_apposition(items)
        if last is not None:
            items.append(last)
        # A misparse can hang a series off a word of another kind ("sold
        # chops and steaks and pork": the verb is not an item of the list).
        if len(items) >= 3 and _word_family(items[0]) != _word_family(items[1]):
            if all(_word_family(t) == _word_family(items[1]) for t in items[2:]):
                items = items[1:]
        if len(items) < 3:
            continue
        if items[0].i < lo or items[-1].i >= hi:
            continue
        ids = {t.i for t in items}
        ccs = [
            c for t in items for c in t.children if c.dep_ in ("cc", "preconj") and c.i not in ids
        ]
        out.append((items, sorted(ccs, key=lambda t: t.i)))
    return out


def _is_floating_quantifier(tok) -> bool:
    """The words "all", "both" or "each" standing between a subject and its
    verb ("attention and memory and mood all improve") belong to the predicate,
    not to the list (Quirk et al. 1985 on all, both, each after the subject)."""
    doc = tok.doc
    if tok.lower_ not in ("all", "both", "each") or tok.i + 1 >= len(doc):
        return False
    return doc[tok.i + 1].pos_ in ("VERB", "AUX", "ADV")


def _own_ids(item, items) -> set[int]:
    """The item's own words: its subtree without the later items hanging off
    it, the conjunctions that join them, and punctuation."""
    ids = {t.i for t in item.subtree}
    for other in items:
        if other.i != item.i and other.i in ids:
            ids -= {t.i for t in other.subtree}
    # "We played cards and burned boards and told stories, and Ben lost": a
    # clause with its own subject after the list belongs to the sentence.
    for later in item.children:
        if (
            later.i > items[-1].i
            and later.dep_ == "conj"
            and later.pos_ in ("VERB", "AUX")
            and _subject(later) is not None
        ):
            ids -= {t.i for t in later.subtree}
            ids -= {c.i for c in item.children if items[-1].i < c.i < later.i and c.dep_ == "cc"}
    doc = item.doc
    joiners = {c.i for c in item.children if c.dep_ in ("cc", "preconj")}
    joiners |= {c.i for c in item.children if c.i > items[-1].i and _is_floating_quantifier(c)}
    return {i for i in ids if not doc[i].is_punct and i not in joiners}


def _series_kind(items, ccs) -> tuple[str, Span] | None:
    """("poly" | "asyndetic", span) or None (an ordinary list, or not a list)."""
    if any(t.pos_ == "NUM" for t in items):
        return None
    # A word in small letters tagged as a name ("happier and nicer and calmer",
    # the last read as a proper noun) is a tagging slip: the other items say
    # what kind of list it is. So is a bare "-er" word read as a noun among
    # comparatives ("colder and wetter and hungrier").
    comparatives = any(t.tag_ == "JJR" for t in items)
    sure = [
        t
        for t in items
        if not (t.tag_ in ("NNP", "NNPS") and t.text.islower())
        and not (comparatives and t.tag_ == "NN" and t.lower_.endswith("er") and not list(t.lefts))
    ]
    if len({_word_family(t) for t in items}) == 1:
        sure = items
    if len(sure) < 2 or len({_word_family(t) for t in sure}) > 1:
        return None
    family = _word_family(sure[0])
    if any(_has_mark(t) for t in items):
        return None  # "... and that the Nabob may be ...": not an item of a list
    if items[0].dep_ == "pobj" and items[0].head.lower_ == "between":
        # "between British subjects and the Nabob and his family": "between"
        # takes a pair, and the second "and" sits inside its second member.
        return None
    doc = items[0].doc
    owns = [_own_ids(t, items) for t in items]
    for own in owns:
        if not own:
            return None
        words = [i for i in own if doc[i].is_alpha]
        if len(words) > _MAX_ITEM_WORDS:
            return None  # long clauses: not a list a reader takes in as one series
        if any(not doc[i].is_punct for i in range(min(own), max(own) + 1) if i not in own):
            return None  # an item broken up by other words: a misparse
    joins = []
    for prev, nxt in zip(owns, owns[1:], strict=False):
        a, b = max(prev), min(nxt)
        if a >= b:
            return None
        gap = doc[a + 1 : b]
        if any(t.text != "," and t.pos_ != "CCONJ" for t in gap):
            return None  # something else stands between two items
        conj = [t for t in gap if t.pos_ == "CCONJ"]
        if len(conj) > 1 or (conj and conj[0].lower_ not in _LIST_CONJUNCTIONS):
            return None  # "but" is not a list conjunction
        if not conj and [t.text for t in gap] != [","]:
            return None
        joins.append((conj[0].lower_ if conj else None, any(t.text == "," for t in gap)))
    if all(word for word, _ in joins):
        kind = "poly"
    elif not any(word for word, _ in joins):
        kind = "asyndetic"
    else:
        return None  # "X, Y, and Z": an ordinary list
    # One series repeats one joint: the same conjunction, with or without a
    # comma every time. "to love and respect his kind, and to fear himself"
    # is a pair inside a pair, not a series of three.
    if len(set(joins)) > 1:
        return None
    if family == "verbal":
        # Every item after the first is built the same way: all with their
        # own subject or none, all with "to" or none, no modal standing alone
        # as an item ("shall and will warrant"). Otherwise the series is a
        # pair inside a pair ("I made up my mind to stand, and meet ...").
        rest = items[1:]
        if len({_subject(t) is None for t in rest}) > 1:
            return None
        if len({any(c.tag_ == "TO" for c in t.children) for t in rest}) > 1:
            return None
        if any(t.tag_ == "MD" for t in items):
            return None
        if kind == "poly" and not _one_verb_form(items):
            return None
    if _name_with_and(items):
        return None  # "a Bait and Tackle and the basketball section": a shop's name
    if not _one_level_series(items, owns, kind, family):
        return None
    start = doc[min(owns[0])]
    end = doc[max(owns[-1])]
    if any(t.text in ("(", ")", ";", ":") or _is_dash(t.text) for t in doc[start.i : end.i + 1]):
        return None
    if _crosses_quotation(doc[start.i : end.i + 1]):
        return None  # "I did-" his voice caught, and ...": speech and narration, not one list
    return kind, (start.idx, end.idx + len(end.text))


# A series lies inside one quotation or wholly outside it: a closing mark
# with no opening one before it in the span ("and I did-" his voice caught,
# and ...") or an opening one never closed means the span runs from speech
# into narration. A quoted item inside the list ("tired and "angry" and
# afraid") opens and closes within it and is fine. The tagger tells an
# opening straight quote (``) from a closing one ('').
_OPENING_QUOTES = frozenset({"\u201c", "\u2018", "``"})
_CLOSING_QUOTES = frozenset({"\u201d", "\u2019", "''"})


def _crosses_quotation(span) -> bool:
    depth = 0
    for t in span:
        if t.text not in _QUOTES:
            continue
        if t.text in _OPENING_QUOTES or t.tag_ == "``":
            depth += 1
        elif t.text in _CLOSING_QUOTES or t.tag_ == "''":
            if depth == 0:
                return True
            depth -= 1
    return depth != 0


# Round 7 (modern fan fiction, items_fs3_fresh7): the items of one series of
# verbs are one kind of predicate (Quirk et al. 1985 §13.6, §13.92). A past
# tense and a bare verb with nothing of its own to license it (no "to", no
# auxiliary or modal) are not: "they had found and sold it a pawn shop and
# get a good chuck of money" is a garbled sentence, and "nothing broke, ...,
# and Sebastian didn"t ask" (the contraction misread, so "ask" stands bare)
# is a chain of clauses, not one list. Not evidence of a mix:
# * a bare verb after present-tense items ("we live and move and have our
#   being");
# * a modal or "do" on the first item, which the later bare verbs share
#   ("didn't sit down and whine and groan");
# * a word whose past tense and bare form are spelled alike, which the
#   tagger may read either way ("struck Viney and kicked her and hurt her";
#   "read", "beat" tagged as past): verbs with an unchanged past form are a
#   closed class (Quirk et al. 1985 §3.16), and a past tag on any other bare
#   verb in WordNet's list is no evidence either. Without the word lists
#   nothing is rejected here.
_UNCHANGED_PAST = frozenset(
    {"bet", "bid", "burst", "cast", "cost", "cut", "fit", "hit", "hurt", "let", "put",
     "quit", "read", "rid", "set", "shed", "shut", "slit", "split", "spread", "thrust",
     "upset", "beat", "broadcast", "forecast"}
)  # fmt: skip
_SHARED_AUXILIARIES = frozenset({"do", "does", "did", "don't", "doesn't", "didn't"})


def _one_verb_form(items) -> bool:
    lists = _base_words()
    if lists is None:
        return True
    first_aux = [c for c in items[0].children if c.dep_ in ("aux", "auxpass")]
    if any(c.tag_ == "MD" or c.lower_ in _SHARED_AUXILIARIES for c in first_aux):
        return True

    def is_past(t) -> bool:
        if t.tag_ == "VBD" and t.lower_ not in lists[0]:
            return True
        return any(c.dep_ in ("aux", "auxpass") and c.tag_ == "VBD" for c in t.children)

    def is_bare(t) -> bool:
        if t.tag_ != "VB" or t.lower_ in _UNCHANGED_PAST:
            return False
        return not any(c.dep_ in ("aux", "auxpass") for c in t.children)

    return not (any(is_past(t) for t in items) and any(is_bare(t) for t in items))


# A name that holds "and" ("a Bait and Tackle", "a Bed and Breakfast") is
# one item, not two: two capitalised words inside the sentence, joined by
# "and", the first carrying "a" or "an" and the second no article. An
# indefinite article before a capitalised word marks a name used as a common
# noun, one shop of that name (Quirk et al. 1985 §5.66). "The" is not enough
# ("the Prophets and Apostles and other teachers", "the South and East and
# West" are lists), and a list of people's names ("Peter and Susan and
# Edmund") has no article at all.
def _name_with_and(items) -> bool:
    doc = items[0].doc

    def capitalised(t) -> bool:
        return t.text[:1].isupper() and t.text != "I" and not t.is_sent_start

    def article(t):
        return next((c for c in t.children if c.dep_ == "det" and c.i < t.i), None)

    for a, b in zip(items, items[1:], strict=False):
        between = doc[a.i + 1 : b.i]
        if len(between) != 1 or between[0].lower_ != "and":
            continue
        art = article(a)
        if (
            capitalised(a)
            and capitalised(b)
            and art is not None
            and art.lower_ in ("a", "an")
            and article(b) is None
        ):
            return True
    return False


# Round 5 (modern-writer answer key, items_fs3_fresh3): polysyndeton is one
# list of three or more items at one level (Quirk et al. 1985 §13.6, §13.92;
# Biber et al. 1999 §2.4.7). "X and Y and Z" read off the parse is not one
# when:
# * the last "item" starts the next clause ("related to rainfall and runoff
#   and dams can be overwhelmed": a finite verb that does not govern the
#   series follows it, while the series hangs on a word before it);
# * the last item is the first word of a longer noun phrase ("psychoeducation
#   and exposure and response prevention": a noun follows it), so the span
#   cuts a fixed term;
# * the last item is really the next verb ("cases for widows and orphans and
#   gloats about giving", "and assists in reducing": a plural-looking word
#   that is an English verb with a preposition after it);
# * only the last verb carries a modal ("he loved and respected his friends
#   and family and would do nearly anything"): the modal predicate is joined
#   to the pair "loved and respected", which shares one object (Quirk et
#   al. 1985 §13.82), so the "and"s stand at two levels;
# * four items whose determiners pair them off ("his dark hair and eyes and
#   a natural confidence and warmth": two pairs, not one list);
# * an item opens with a capitalised article mid-sentence ("Road to Perdition
#   and The Diving Bell and the Butterfly": a title);
# * the first verb is "try" right before "and" ("to try and save
#   lives and prevent disasters"): pseudo-coordination meaning "try to"
#   (Quirk et al. 1985 §13.98), so only two real items remain.
_PSEUDO_COORDINATING = frozenset({"try"})


def _one_level_series(items, owns, kind: str, family: str) -> bool:
    doc = items[0].doc
    end = max(owns[-1])
    after = doc[end + 1] if end + 1 < len(doc) else None
    if after is not None and _is_floating_quantifier(after):
        after = doc[after.i + 1]
    for own in owns:
        first = doc[min(own)]
        if (
            first.text in ("The", "A", "An")
            and not first.is_sent_start
            and first.i > 0
            and doc[first.i - 1].is_alpha
        ):
            return False
    if family == "verbal":
        if (
            kind == "poly"
            and items[0].lower_ in _PSEUDO_COORDINATING
            and doc[items[0].i + 1].lower_ == "and"
        ):
            return False

        def modal(t) -> bool:
            return any(c.tag_ == "MD" for c in t.children)

        if modal(items[-1]) and not any(modal(t) for t in items[:-1]):
            return False  # "loved and respected his friends ... and would do": two levels
        return True
    if family != "nominal" or after is None:
        return True
    if items[0].dep_ != "conj" and after.tag_ in _FINITE_TAGS:
        verb = after.head if after.dep_ in ("aux", "auxpass") else after
        if not any(a.i == verb.i for a in items[0].ancestors):
            # The verb does not govern the series ("People in finance and
            # securities and electronics had ..." still counts).
            return False
    if after.pos_ in ("NOUN", "PROPN") and not after.is_punct:
        return False
    last = items[-1]
    if (
        last.tag_ == "NNS"
        and last.lower_.endswith("s")
        and after.pos_ == "ADP"
        and after.lower_ != "of"
        and not any(c.i < last.i for c in last.children)
    ):
        lists = _base_words()
        if lists is not None and last.lower_[:-1] in lists[0]:
            return False

    def has_det(tok) -> bool:
        return any(c.dep_ in ("det", "poss") for c in tok.children if c.i < tok.i)

    # Four items whose determiners pair them off ("his dark hair and eyes and
    # a natural confidence and warmth") are two pairs. Three items in that
    # shape ("a Christian minister and his church and congregation") are
    # read as one list by the answer key and stay counted.
    # The same shape is caught when the parse hands over only the last three
    # of the four (``_series_spans`` tries the series from its second item).
    return not (
        (len(items) >= 4 or (items[0].dep_ == "conj" and has_det(items[0].head)))
        and has_det(items[-2])
        and not has_det(last)
        and not has_det(items[-3])
    )


# Bare comma lists the parse does not show as coordination (2026-12-23). With no
# conjunction to go by, the parser reads the later items as new names for the
# first ("a book, a blanket, a hat" as three nested appositions), as separate
# phrases of the verb ("past the church, past the store, past the field"), or
# as nothing in particular ("everything: clutch, brake, neutral"). Three
# shapes are lists whatever the links say (Quirk et al. 1985 §13.92 on
# asyndetic series; an apposition changes its determiner, "my uncle, the mayor,
# a kind man", and renames one thing, so it does not repeat one frame three
# times):
#  - three or more common nouns, each with the same article or none, one comma
#    between each, closing the clause;
#  - three or more phrases opening with the same preposition, a comma between;
#  - after a colon, three or more items of one to three words up to the end.
def _article_of(noun) -> str:
    return next((c.lower_ for c in noun.children if c.dep_ in ("det", "poss")), "")


def _bare_noun_list(first, toks) -> tuple[int, int] | None:
    doc = first.doc
    if first.tag_ not in ("NN", "NNS"):
        return None
    head = first.head
    if (
        first.dep_ in ("appos", "conj")
        and head.tag_ in ("NN", "NNS")
        and (doc[first.left_edge.i - 1].text == "," and _article_of(head) == _article_of(first))
    ):
        return None  # not the first of its list
    items = [first]
    while True:
        nxt = next(
            (
                c
                for c in items[-1].children
                if c.dep_ in ("appos", "conj")
                and c.i > items[-1].i
                and c.tag_ in ("NN", "NNS")
                and _article_of(c) == _article_of(first)
                and doc[c.left_edge.i - 1].text == ","
                and doc[c.left_edge.i - 2].i == items[-1].i
            ),
            None,
        )
        if nxt is None:
            break
        items.append(nxt)
    end = items[-1].i + 1
    if len(items) < 3 or any(t.lower_ in _TIME_WORDS for t in items):
        return None
    if end <= toks[-1].i and doc[end].text not in _CLAUSE_END:
        return None
    if any(c.dep_ in ("cc", "preconj") for t in items for c in t.children):
        return None
    return first.left_edge.i, items[-1].i


def _bare_phrase_list(first, toks) -> tuple[int, int] | None:
    doc, hi = first.doc, toks[-1].i + 1
    if first.pos_ != "ADP" or first.dep_ != "prep":
        return None
    starts, k = [first.i], first.i + 1
    end = first.i
    while k < hi:
        t = doc[k]
        if t.text == "," and k + 1 < hi and doc[k + 1].lower_ == first.lower_:
            starts.append(k + 1)
            k += 2
            continue
        if t.is_punct or t.pos_ in ("CCONJ", "VERB", "AUX", "SCONJ") or t.tag_ in _WH_TAGS:
            if t.text == "," and k + 1 < hi and doc[k + 1].pos_ == "CCONJ":
                return None  # "in May, in June, and in July": an ordinary list
            break
        end = k
        k += 1
        if k - starts[-1] > _MAX_ITEM_WORDS:
            break
    if len(starts) < 3 or end <= starts[-1] or (k < hi and doc[k].pos_ == "CCONJ"):
        return None
    return first.i, end


def _bare_colon_list(first, toks) -> tuple[int, int] | None:
    doc, hi = first.doc, toks[-1].i + 1
    if first.i == toks[0].i or doc[first.i - 1].text != ":":
        return None
    n_items, n_words, k = 0, 0, first.i
    while k < hi and doc[k].text not in (".", "!", "?"):
        t = doc[k]
        if t.text == ",":
            if not n_words:
                return None
            n_items, n_words = n_items + 1, 0
        elif t.is_alpha and t.pos_ not in ("CCONJ", "AUX", "PRON") and t.tag_ not in _FINITE_TAGS:
            n_words += 1
            if n_words > 3:
                return None
        else:
            return None
        k += 1
    return (first.i, k - 1) if n_words and n_items >= 2 else None


_CHAIN_WORDS = frozenset({"DT", "PRP$", "JJ", "JJR", "NN", "NNS", "NNP", "NNPS", "RB"})
_CHAIN_ENDS = frozenset({"NN", "NNS", "NNP", "JJ", "JJR", "PRP"})


def _chain_word(tok) -> bool:
    """A word that can stand inside a short list item. A word tagged as a verb
    that no list of verbs knows is a slip ("spooky places")."""
    if tok.tag_ in _CHAIN_WORDS:
        return tok.tag_ != "RB" or tok.lower_ not in ("not", "then", "so")
    lists = _base_words()
    slip = tok.pos_ == "VERB" and tok.tag_ in ("VB", "VBP")
    return slip and lists is not None and tok.lower_ not in lists[0]


def _chain_item(doc, k: int, lo: int, hi: int, step: int) -> tuple[int, int] | None:
    """The item of at most four words that starts (step 1) or ends (step -1) at ``k``."""
    a = k
    while lo <= k < hi and abs(k - a) < 4 and _chain_word(doc[k]):
        k += step
    if k == a and lo <= k < hi and doc[k].tag_ == "PRP":
        k += step
    if k == a:
        return None
    first, last = (a, k - step) if step > 0 else (k - step, a)
    inner = [t.tag_ for t in doc[first : last + 1]]
    if any(
        x.startswith("NN") and not y.startswith("NN")
        for x, y in zip(inner, inner[1:], strict=False)
    ):
        return None  # "sadness something special": two phrases, not one item
    return (first, last) if doc[last].tag_ in _CHAIN_ENDS else None


def _word_chain(cc, toks) -> tuple[int, int] | None:
    """ "black and white and a little messy", "puzzles or food or spooky
    places": the same conjunction between three short items and nothing else,
    from the word that governs the list to the end of the clause. Used only
    where the parse does not show the series."""
    doc, lo, hi = cc.doc, toks[0].i, toks[-1].i + 1
    if cc.lower_ not in ("and", "or") or cc.i <= lo:
        return None
    before = _chain_item(doc, cc.i - 1, lo, hi, -1)
    middle = _chain_item(doc, cc.i + 1, lo, hi, 1)
    if before is None or middle is None or middle[1] + 2 >= hi:
        return None
    if doc[middle[1] + 1].lower_ != cc.lower_:
        return None
    after = _chain_item(doc, middle[1] + 2, lo, hi, 1)
    if after is None or before[0] <= lo:
        return None
    end = after[1] + 1
    if end < hi and doc[end].text == "," and end + 1 < hi:
        end += 1  # "..., but they match": the next clause
        if doc[end].lower_ not in ("but", "so", "because", "which", "who"):
            return None
    elif end < hi and doc[end].text not in _CLAUSE_END:
        return None
    governor = doc[before[0] - 1]
    if governor.pos_ not in ("ADP", "VERB", "AUX") or governor.lower_ == "between":
        return None  # "between" takes a pair, and one member is itself a pair
    if doc[after[1] - 1].tag_.startswith("NN") and after[1] - 1 >= after[0]:
        return None  # "exposure and response prevention": the pair may share its last word
    items = (before, middle, after)
    kinds = {"ADJ" if doc[b].tag_ in ("JJ", "JJR") else "nominal" for _, b in items}
    # One frame three times: "his hair and eyes and a natural warmth" pairs off.
    articles = [doc[a].tag_ in ("DT", "PRP$") for a, _ in items]
    paired = articles[0] and not articles[1] and articles[2]
    described = doc[before[1]].tag_ in ("JJ", "JJR") and doc[before[0] - 1].pos_ == "AUX"
    if paired or (len(kinds) > 1 and not described):
        return None
    return before[0], after[1]


def _bare_lists(toks) -> list[Span]:
    doc = toks[0].doc
    out: list[Span] = []
    done = -1
    for t in toks:
        if t.i <= done:
            continue  # inside the list just read
        for read in (_bare_noun_list, _bare_phrase_list, _bare_colon_list):
            found = read(t, toks)
            if found is not None:
                a, b = found
                done = b
                out.append((doc[a].idx, doc[b].idx + len(doc[b].text)))
                break
    return out


@once_per_paper
def _series_spans(doc: TextDoc) -> tuple[list[Span], list[Span]]:
    parsed = _parsed_sentences(doc)
    if parsed is None:
        return [], []
    poly: list[Span] = []
    asyn: list[Span] = []
    for _i, _span, toks in parsed:
        if not toks:
            continue
        for items, ccs in _coordination_groups(toks):
            # The parse chains each item to the one before it, so a clause
            # joined to the front of a list ("..., and happiness and peace and
            # rest will come") is dropped and the rest read as the series.
            found = None
            for k in range(len(items) - 2):
                found = _series_kind(items[k:], ccs)
                if found is not None:
                    break
            if (
                found is None
                and len(items) > 3
                and _word_family(items[-1]) == "verbal"
                and _subject(items[-1]) is not None
                and all(_subject(t) is None for t in items[1:-1])
            ):
                # "We played cards and burned boards and told stories, and
                # Ben lost ...": the last clause has its own subject, so it
                # is a new clause of the sentence, not an item.
                found = _series_kind(items[:-1], ccs)
            if found is None:
                continue
            kind, span = found
            (poly if kind == "poly" else asyn).append(span)
        for cc in toks:
            chain = _word_chain(cc, toks) if cc.tag_ == "CC" else None
            if chain is not None:
                last = cc.doc[chain[1]]
                a, b = cc.doc[chain[0]].idx, last.idx + len(last.text)
                if not any(a < y and x < b for x, y in poly + asyn):
                    poly.append((a, b))
        for a, b in _bare_lists(toks):
            if not any(a < y and x < b for x, y in poly + asyn):
                asyn.append((a, b))
    return sorted(poly), sorted(asyn)


def polysyndeton_spans(doc: TextDoc) -> list[Span]:
    """fs3: spans of polysyndetic series, first item to last item."""
    return _series_spans(doc)[0]


# ── Nominalizations and Latinate words (fs3) ─────────────────────────────────
# A nominalization is a noun formed from a verb or an adjective (decide ->
# decision, kind -> kindness, able -> ability: Biber et al. 1999, 4.4.1 on
# derived nouns; Halliday 1985 on grammatical metaphor). The ending alone does
# not make one: "nation", "element", "tradition", "condition" and "city" end
# the same way but have no English verb or adjective inside them. So a word
# with one of the six endings counts only when, with the ending taken off
# (and the spelling repaired as dictionaries do: decision -> decide,
# revolution -> revolve, humility -> humble), what is left is an English verb
# or adjective in WordNet's word lists, which the spaCy English model carries
# (``lemma_index``). Words in headings and words typed in capitals are not
# prose and are not counted; a word used as a verb ("to question", "we
# mention") is not a noun. Without the word lists nothing is counted.

_NOMINAL_SUFFIX = re.compile(r"(tions?|sions?|ments?|ness(?:es)?|ity|ities|ances?|ences?)$", re.I)
# Words whose spelling yields an unrelated English base: "question" is not
# "quest" + -ion, "business" is not "busy" + -ness, "tradition" is not
# "trade" + -ition.
_NOT_NOMINALIZATIONS = frozenset(
    {
        "question",
        "business",
        "tradition",
        "passion",
        "position",
        "station",
        "ration",
        "nation",
        "mention",
        "function",
        "sentence",
        "finance",
        "fence",
        "witness",
        "harness",
        "wilderness",
        "mission",
        "session",
        "pension",
        "mansion",
        "million",
        "community",
        "city",
        "unity",
        "sentiment",
        "monument",
        "instrument",
        "document",
        "element",
        "moment",
        "testament",
        "sacrament",
        "regiment",
        "ornament",
        "parliament",
        "commission",
        "tension",
        "dimension",
        "occasion",
        "science",
        "conscience",
        "countenance",
        "substance",
        "balance",
        "romance",
        "province",
        "france",
        "chance",
        "instance",
        "portion",
        "faction",
        "hence",
        "whence",
        "thence",
        "fiction",
        # found by listing every pair of noun and base on the dev papers:
        # borrowed whole, the English "base" is another word (charity / char,
        # comment / come, penance / pen, caution / cave, diction / dice)
        "charity",
        "comment",
        "perchance",
        "penance",
        "caution",
        "diction",
        "polity",
        "version",
        "pittance",
        "partition",
        "coalition",
        "fission",
        "traction",
        "probity",
        "quantity",
        "vicinity",
        "annuity",
    }
)
_PRONOUN_SUBJECTS = frozenset({"i", "we", "you", "they", "he", "she", "it", "who"})
_MODALS = frozenset(
    {"to", "will", "would", "shall", "should", "can", "could", "may", "might", "must"}
    | {"did", "do", "does"}
)

_word_lists: tuple[frozenset[str], frozenset[str]] | bool | None = None  # False: unavailable
_noun_list: frozenset[str] | None = None


def _base_words() -> tuple[frozenset[str], frozenset[str]] | None:
    """(verbs, adjectives) from the spaCy English model's WordNet lists, or
    None without the model."""
    global _word_lists
    if _word_lists is None:
        try:
            from .spacy_model import shared_nlp

            table = shared_nlp().get_pipe("lemmatizer").lookups.get_table("lemma_index")
            _word_lists = (frozenset(table["verb"]), frozenset(table["adj"]))
        except (ImportError, KeyError, ValueError):
            # spaCy, the lemmatizer or its word table is not there: a definite
            # answer for this process, so remember it and count nothing.
            _word_lists = False
        except OSError:
            # spacy.load raises OSError both for a model that is not installed
            # (definite) and for a failed read (transient); only the first is
            # remembered.
            import importlib.util

            from .spacy_model import MODEL_NAME

            if importlib.util.find_spec(MODEL_NAME) is None:
                _word_lists = False
            return None
        except Exception:  # anything else may pass: count nothing now, retry next time
            log.warning("nominalization word lists unavailable this call", exc_info=True)
            return None
    return _word_lists or None


def _noun_words() -> frozenset[str]:
    """The nouns of the same WordNet lists; empty without the model."""
    global _noun_list
    if _noun_list is None:
        if _base_words() is None:
            return frozenset()
        from .spacy_model import shared_nlp

        table = shared_nlp().get_pipe("lemmatizer").lookups.get_table("lemma_index")
        _noun_list = frozenset(table["noun"])
    return _noun_list


def _singular(word: str) -> str:
    if word.endswith("ities"):
        return word[:-3] + "y"
    if word.endswith("nesses"):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ness"):
        return word[:-1]
    return word


def _nominal_bases(word: str) -> list[str]:
    """Candidate verb/adjective bases of a noun ending in a nominal suffix,
    with the usual spelling repairs."""
    w = word
    out: list[str] = []
    if w.endswith("ness"):
        s = w[:-4]
        out += [s, s[:-1] + "y" if s.endswith("i") else s]
    elif w.endswith("ment"):
        s = w[:-4]
        out += [s, s + "e"]
    elif w.endswith("ity"):
        s = w[:-3]
        out += [s, s + "e", s + "al", s + "ous"]
        if s.endswith("il"):
            out += [s[:-2] + "le", s[:-2] + "ble"]  # humility -> humble
        if len(s) > 2 and s[-1] == s[-2]:
            out += [s[:-1]]  # tranquillity -> tranquil
        if s.endswith("bil"):
            out += [s[:-3] + "ble"]
        if s.endswith("os"):
            out += [s[:-2] + "ous"]  # curiosity -> curious
    elif w.endswith(("ance", "ence")):
        s = w[:-4]
        vowel = w[-4]
        out += [s, s + "e", s + vowel + "nt", s + "ate", s + "y"]
        if len(s) > 2 and s[-1] == s[-2]:
            out += [s[:-1]]  # occurrence -> occur
        if s.endswith("i"):
            out += [s[:-1] + "y"]
    elif w.endswith("ion"):
        s = w[:-3]  # "attent", "decis", "revolut", "submiss", "creat"
        out += [s, s + "e"]
        if w.endswith("ation"):
            t = w[:-5]
            out += [t, t + "e", t + "ate", t + "y"]
            if t.endswith("ic"):
                out += [t[:-2] + "y"]  # justification -> justify
            if t.endswith("f"):
                out += [t + "y"]  # satisfaction -> satisfy
            if t.endswith("i"):
                out += [t[:-1] + "e"]  # reconciliation -> reconcile
            if t.endswith("an"):
                out += [t[:-2] + "ain"]  # explanation -> explain
        if w.endswith("ition"):
            t = w[:-5]
            out += [t, t + "e"]
        if w.endswith("ution"):
            t = w[:-5]
            out += [t + "ute", t + "ve"]  # revolution -> revolve
        if w.endswith("ssion"):
            t = w[:-5]
            out += [t + "t", t + "de", t + "ed", t + "ss"]  # submission -> submit
        elif w.endswith("sion"):
            t = w[:-4]
            out += [t + "de", t + "d", t + "se", t + "t"]  # decision -> decide
        if w.endswith("ption"):
            t = w[:-5]
            out += [t + "be", t + "b"]  # description -> describe, absorption -> absorb
            if t.endswith("ce"):
                out += [t + "ive"]  # reception -> receive
            if t.endswith("m"):
                out += [t + "e"]  # assumption -> assume
        if w.endswith("ntion"):
            out += [w[:-4] + "e"]  # convention -> convene
        if w.endswith("ntion"):
            out += [w[:-5] + "nd"]  # attention -> attend
        if w.endswith("ction"):
            out += [w[:-4] + "e"]  # production -> produce
    return [b for b in out if len(b) >= 3 and b != w]


def _is_nominalization(word: str, lists) -> bool:
    offered = _misspelt.meant(word.lower())
    if offered:  # "goverment", "oppertunity", "differnce": the word meant decides
        return all(o not in _CONCRETE_NOUNS and _built_from_base(o, lists) for o in offered)
    return _built_from_base(word, lists)


def _built_from_base(word: str, lists) -> bool:
    w = _singular(word.lower())
    m = _NOMINAL_SUFFIX.search(w)
    if w in _NOT_NOMINALIZATIONS or m is None or m.start() < 3:
        return False  # "lance", "fence": no stem in front of the ending
    verbs, adjs = lists
    return any(b in verbs or b in adjs for b in _nominal_bases(w))


# Nouns with a nominal suffix that name a thing, place or group rather than
# an action or quality (a "department" of government, the "congregation"):
# the derivation is historical, not a process or state made into a noun
# (Biber et al. 1999, 4.4.1; Halliday 1985 on grammatical metaphor).
_CONCRETE_NOUNS = frozenset(
    {
        "department",
        "departments",
        "apartment",
        "apartments",
        "compartment",
        "compartments",
        "garment",
        "garments",
        "pavement",
        "pavements",
        "congregation",
        "congregations",
        # An institution or body of people is a thing in the world, not the
        # quality or action its spelling suggests: a "university" is not the
        # quality of being universal, a "fraternity" not that of being
        # fraternal. So are places and objects.
        "university",
        "universities",
        "municipality",
        "municipalities",
        "principality",
        "principalities",
        "sorority",
        "sororities",
        "corporation",
        "corporations",
        "fraternity",
        "fraternities",
        "plantation",
        "plantations",
        "basement",
        "basements",
        "parchment",
        "parchments",
        "vestment",
        "vestments",
    }
)
# Little words inside a name or title ("the Doctrine of Justification").
_NAME_JOINERS = frozenset({"of", "the", "on", "and", "for", "in", "to", "a", "an"})
# Capitalised pronouns of reverence ("in His Presence") are not part of a name.
_SENTENCE_OPENERS = frozenset(
    {"the", "a", "an", "this", "that", "these", "those", "his", "her", "our", "their", "its"}
    | {"my", "your", "but", "and", "for", "of", "to", "by", "with", "as", "at", "in", "on"}
    | {"no", "every", "each", "all", "such", "some", "any", "true", "real", "it", "there"}
)
_REVERENT_PRONOUNS = frozenset({"He", "His", "Him", "Himself", "Thou", "Thy", "Thee", "I"})


def _is_title_word(m) -> bool:
    w = m.group(0)
    return w[:1].isupper() and w.istitle() and w not in _REVERENT_PRONOUNS


def _in_name(matches, k: int) -> bool:
    """True when the capitalised word ``matches[k]`` belongs to a name or a
    title, shown by a capitalised neighbour ("Augsburg Confession", "the
    Joint Declaration on the Doctrine of Justification")."""
    if not _is_title_word(matches[k]):
        return False
    for step in (-1, 1):
        j = k + step
        while 0 <= j < len(matches) and matches[j].group(0) in _NAME_JOINERS:
            j += step
        if 0 <= j < len(matches) and _is_title_word(matches[j]):
            if j == 0 and matches[j].group(0).lower() in _SENTENCE_OPENERS:
                continue  # "The Revolution ...": capitalised only to open the sentence
            return True
    return False


def nominalization_spans(doc: TextDoc) -> list[Span]:
    """fs3: spans of nominalizations in the prose sentences of ``doc.clean``."""
    lists = _base_words()
    if lists is None:
        return []
    text = doc.clean
    out: list[Span] = []
    for a, b in _engine_sentence_spans(doc):  # prose sentences: headings left out
        prev = ""
        matches = list(_text_rules._TOKEN.finditer(text, a, b))
        for k, m in enumerate(matches):
            word = _text_rules.straight(m.group(0))
            low = word.lower()
            counted = (
                _text_rules.is_word(word)
                and not (len(word) > 1 and word.isupper())
                and low not in _CONCRETE_NOUNS
                and not _in_name(matches, k)
                and _is_nominalization(word, lists)
                # used as a verb: "to question", "we mention", "they experience"
                and not (
                    _singular(low) in lists[0]
                    and low == _singular(low)
                    and prev in _PRONOUN_SUBJECTS | _MODALS
                )
            )
            if counted:
                out.append(m.span())
            prev = low
    return out


# Latinate words. The habit counts words carrying a suffix English took from
# Latin or French (-tion, -ment, -ity, -ous, -ive, -ate, -ory, -ize, ...;
# Biber et al. 1999, 4.4.1 and 7.4.1 on derivational suffixes; Quirk et al.
# 1985, App. I.31-37). A suffix needs a stem in front of it: "give", "lives",
# "state", "list", "city" only end in the same letters, so at least three
# letters must stand before the suffix (two before -tion/-sion: "nation",
# "motion"). Inflected forms count with their suffix ("related", "codified").
# "-ist" after s or x is the Latin verb root -sist/-xist (resist, insist,
# exist), not the suffix -ist, and "-ive" after "e" is the verb ending of
# receive, perceive, not the suffix -ive.

_LATINATE_V3 = re.compile(
    r"(tion|sion|ment|ence|ance|ity|ous|ical|ive|ate|ory|ary|ism|ist|ize|ify)$"
)
_NOT_LATINATE = frozenset(
    {
        "christ",
        "antichrist",
        "arrive",
        "strive",
        "survive",
        "revive",
        "thrive",
        "forgive",
        "prism",
        "chrism",
    }  # fmt: skip
)


def _uninflected(low: str) -> list[str]:
    """The word and the forms it may be an inflection of: "realities" ->
    "reality", "codified" -> "codify", "related" -> "relate"."""
    out = [low]
    if low.endswith(("ies", "ied")):
        out.append(low[:-3] + "y")
    if low.endswith("es"):
        out.append(low[:-2])
    if low.endswith("s"):
        out.append(low[:-1])
    if low.endswith("ed"):
        # "treated" is treat + -ed, not "treate" + -d: the form with "e" is
        # left out when only the one without it is a verb.
        lists = _base_words()
        if lists is None or low[:-2] not in lists[0] or low[:-1] in lists[0]:
            out.append(low[:-1])
        out.append(low[:-2])
    if low.endswith("ing") and len(low) > 7:
        # "participating" is participate as "participated" is; "commenting" is
        # comment. "evening" and "living" have no such verb with a suffix.
        lists = _base_words()
        if lists is None or low[:-3] not in lists[0]:
            out.append(low[:-3] + "e")
        out.append(low[:-3])
    if low.endswith("ly") and len(low) > 6:
        out.append(low[:-2])  # "technically" is technical, "consciously" conscious
    return out


# The last part of a compound or a prefixed verb is a word of its own, not a
# suffix: class-mate, check-list, flood-gate, six-pence, bee-hive, up-date,
# out-live, under-size, en-list (Quirk et al. 1985, App. I on compounding
# and prefixation). The front must be an English noun of four letters
# or more, or one of the native prefixes. "duel-list" is duellist, so a front
# ending in "l" does not make "-list" a word; "auto-mate" is automate.
_WORD_NOT_SUFFIX = re.compile(r"(mate|list|plate|gate|pence|hive)$")
_PREFIXED_WORD = re.compile(
    r"(?:out|over|under|up|un|re|en|in|mis|down|back|ante|post|cap)"
    r"(?:mate|date|list|live|size|rate)$"
)


def _is_compound(form: str) -> bool:
    if _PREFIXED_WORD.fullmatch(form):
        return True
    m = _WORD_NOT_SUFFIX.search(form)
    if m is None:
        return False
    front = form[: m.start()]
    if m.group(1) == "list" and (front.endswith("l") or form[:-3] in _adjectives()):
        return False  # duellist; ideal-ist, personal-ist
    if front in ("six", "ten", "two", "bee"):
        return True
    return len(front) >= 4 and front not in ("auto", "inti") and front in _noun_words()


def _adjectives() -> frozenset[str]:
    lists = _base_words()
    return lists[1] if lists else frozenset()


def _is_latinate_v3(low: str) -> bool:
    if _latinate_by_ending(low):
        return True
    # "differnce", "experiance": misspelled, with the ending on the word meant.
    if low.endswith(("er", "ers", "or", "ors")):
        return False  # "manufactors", "sanctifier": built with another ending
    offered = _misspelt.meant(low)
    return bool(offered) and all(
        _latinate_by_ending(o) and o not in _NAMES_WITH_ENDING for o in offered
    )


def _latinate_by_ending(low: str) -> bool:
    for form in _uninflected(low):
        m = _LATINATE_V3.search(form)
        if m is None:
            continue
        if form in _NOT_LATINATE or _is_compound(form):
            return False
        suffix, stem = m.group(1), form[: m.start()]
        if suffix == "ist" and stem.endswith(("s", "x")):
            return False  # resist, insist, exist, coexist
        if suffix == "ive" and stem.endswith("e"):
            return False  # receive, perceive
        return len(stem) >= (2 if suffix in ("tion", "sion") else 3)
    return False


# Names are not vocabulary. An etymology is a property of a common word; a
# proper noun or a word made from one is the name of a person, place, body or
# movement, whatever its ending (Quirk et al. 1985, 5.60-5.66 on proper nouns
# and proper adjectives). So two kinds of capitalised word inside a sentence
# are not counted: a word standing next to another capitalised content word,
# which makes it part of a name ("War Department", "Supreme Court", "Holy
# Communion"), and a word made from a name with -ist or -ism ("Calvinist",
# "Baptist", "Darwinism"; not "Abolitionism", whose stem is itself a Latinate
# word). A capitalised common noun on its own ("the
# Constitution", "this Parliament") is still the common word and counts.
# Capitals that open a sentence, line or quotation carry no information and
# are read as lower case; a word in all capitals (emphasis, a heading) is
# judged by its letters alone.
# Months and common given and place names that end like a suffixed word. A
# month is a name (Quirk et al. 1985, 5.60 ff.), wherever it stands.
_NAMES_WITH_ENDING = frozenset(
    """
    january february
    florence clarence laurence lawrence terrence terence constance gregory mallory
    hillary hilary zachary felicity verity ignace horace
    hungary calvary tuscany euphrates pilate socrates hippocrates isocrates
    """.split()
)
_OPENERS = " \t\"'\u201c\u2018([_*"
_NAME_SUFFIXES = ("ist", "ism")


def _capitalised(word: str) -> bool:
    return word[:1].isupper() and not word.isupper()


def _opens_sentence(text: str, start: int) -> bool:
    before = text[max(0, start - 40) : start]
    tail = before.rstrip(_OPENERS)
    return (
        tail == "" or tail.endswith((".", "!", "?", ":", ";", "\n")) or "\n" in before[len(tail) :]
    )


def _name_or_from_name(text: str, tokens: list, k: int, function_words) -> bool:
    """Token ``k`` (a capitalised word inside a sentence) is part of a name or
    made from one."""
    word = _text_rules.straight(tokens[k].group(0))
    low = word.lower()
    for form in _uninflected(low):
        if form.endswith(_NAME_SUFFIXES) and not _is_latinate_v3(form[:-3]):
            return True  # Calvin-ist, Protestant-ism; not Abolition-ism
    for j in (k - 1, k + 1):
        if not 0 <= j < len(tokens):
            continue
        a, b = sorted((tokens[j].span(), tokens[k].span()))
        if text[a[1] : b[0]] not in {" ", "-"}:
            continue  # only words directly beside it
        other = _text_rules.straight(tokens[j].group(0))
        if (
            _text_rules.is_word(other)
            and _capitalised(other)
            and other.lower() not in function_words
            and not (j < k and _opens_sentence(text, tokens[j].start()))
        ):
            return True
    return False


def latinate_spans(doc: TextDoc) -> list[Span]:
    """fs3: spans of the content words with a Latinate suffix, over ``doc.clean``
    (the words ``TextDoc.words`` holds; the share's denominator is unchanged).
    Names and words made from names are left out (see above)."""
    from ..constants import FUNCTION_WORDS

    text = doc.clean
    tokens = list(_text_rules._TOKEN.finditer(text))
    names = {t.idx for t in doc.spacy_doc or () if t.tag_ == "NNP"}
    out: list[Span] = []
    for k, m in enumerate(tokens):
        word = _text_rules.straight(m.group(0))
        low = word.lower()
        if not (
            _text_rules.is_word(word)
            and low not in FUNCTION_WORDS
            and len(low) >= 3
            and _is_latinate_v3(low)
        ):
            continue
        if word[:1].isupper() and low.removesuffix("'s") in _NAMES_WITH_ENDING:
            continue
        if (
            _capitalised(word)
            and not _opens_sentence(text, m.start())
            and _name_or_from_name(text, tokens, k, FUNCTION_WORDS)
        ):
            continue
        if _capitalised(word) and m.start() in names and low not in _noun_words():
            continue  # "Lindqvist and Barr found": a surname opening the sentence
        out.append(m.span())
    return out


# ── Pronouns with more than one possible earlier noun (fs3) ─────────────────
# Whether a reader finds a pronoun unclear is settled by meaning, which no
# word-and-parse rule reads (the 2026-12-07 review tried several and none came
# near the 90% bar). So under FEATURE_SET=3 the habit counts something it can
# read exactly, the textbook precondition of ambiguity (Quirk et al. 1985,
# 6.17 and 12.8; Hacker, A Writer's Reference, G3-a: "Tom told Sam that he
# was late"): of the third-person pronouns (he, him, his, she, her, hers, it,
# its, they, them, their, theirs), the share for which two or more different
# nouns that agree with it appear earlier in the same sentence or anywhere in
# the sentence before. Agreement:
#   they/them/their/theirs  a plural noun (tag NNS or NNPS)
#   it/its                  a singular common noun that is not a person noun
#   he/him/his              a singular person noun (``_PERSON_NOUNS``), a noun
#                           for an animal or imagined being (``_BEING_NOUNS``,
#                           which agree with "it" too) or a name that is not
#                           known to be female (``_FEMALE_NOUNS``)
#   she/her/hers            the same, not known to be male (``_MALE_NOUNS``)
# A name is a proper noun, except one after in/at/from/to/into (a place). A
# noun counts once however often it is repeated (two mentions of "the king"
# are one candidate), and a noun inside a compound counts as its head ("ice
# cream" is one noun, "Ned Roberts" one name). Left out as not referring to an
# earlier noun: reflexives, a dummy "it" ("it is clear that ...", "it seems
# to ...", "it was time", "it was raining") and the reverent capitalised
# He/His/Him inside a sentence. It is a count of possible antecedents, not a
# judgment that a reader would be confused. Without spaCy nothing is counted
# (the "nothing to measure" 0.5).
_PRONOUN_AGREEMENT = {
    "he": "m", "him": "m", "his": "m",
    "she": "f", "her": "f", "hers": "f",
    "it": "n", "its": "n",
    "they": "pl", "them": "pl", "their": "pl", "theirs": "pl",
}  # fmt: skip
_MALE_NOUNS = frozenset(
    """
    man boy king father brother son husband lord prince uncle nephew gentleman
    sir monk emperor duke earl baron grandfather bridegroom groom widower
    patriarch fellow lad master mister
    dad daddy papa grandpa grandad granddad guy boyfriend grandson godfather
    stepfather stepdad stepbrother stepson businessman policeman fireman
    fisherman salesman chairman cowboy waiter actor wizard bachelor
    """.split()
)
_FEMALE_NOUNS = frozenset(
    """
    woman girl queen mother sister daughter wife lady princess aunt niece madam
    nun empress duchess countess grandmother bride widow mistress maid maiden
    actress heroine
    mom mommy mum mama grandma granny girlfriend granddaughter godmother
    stepmother stepmom stepsister stepdaughter businesswoman policewoman
    waitress witch hostess
    """.split()
)
_PERSON_NOUNS = (
    frozenset(
        """
        person child baby infant adult friend enemy neighbour neighbor stranger
        student pupil teacher professor scholar author writer reader poet
        speaker listener audience narrator character hero villain leader ruler
        president governor senator minister pastor priest bishop preacher
        apostle prophet disciple saint sinner believer servant slave owner
        slaveholder soldier officer general captain colonel sailor farmer
        worker labourer laborer merchant doctor lawyer judge witness citizen
        member partner parent spouse cousin relative ancestor descendant
        individual human youth stranger guest host visitor traveller traveler
        companion colleague opponent rival critic historian theologian
        philosopher scientist artist author editor publisher clerk secretary
        chief commander statesman politician candidate voter official
        kid toddler teen teenager grownup classmate roommate teammate coach
        principal counselor tutor librarian nurse dentist surgeon patient
        engineer pilot driver passenger rider player runner swimmer dancer
        singer musician painter designer inventor explorer hunter hiker
        baker cook chef maker creator founder builder boss manager employee
        employer customer shopper buyer seller babysitter caretaker janitor
        guard detective thief robber criminal murderer killer victim prisoner
        attorney juror mayor grandparent grandchild sibling twin orphan
        survivor immigrant settler warrior knight peasant lover
        """.split()
    )
    | _MALE_NOUNS
    | _FEMALE_NOUNS
)
# Animals and imagined beings take he, she or it alike (Quirk et al. 1985
# §5.104 ff. on gender: "higher animals", and creatures treated as persons), so
# they agree with all three.
_BEING_NOUNS = frozenset(
    """
    creature monster fiend beast animal pet ghost spirit demon devil angel god
    giant dragon ogre troll goblin elf dwarf fairy vampire werewolf zombie
    alien robot dog puppy hound cat kitten horse pony foal donkey mule cow bull
    calf pig goat sheep lamb wolf fox bear lion tiger leopard elephant monkey
    ape gorilla rabbit hare squirrel mouse rat hamster deer moose whale dolphin
    shark seal otter turtle tortoise snake lizard frog toad bird parrot owl
    eagle hawk crow raven duck goose hen rooster chicken
    """.split()
)
#: Words for a point in time, which "it" + "be" states of no thing.
_TIME_WORDS = frozenset(
    """
    time noon midnight dawn dusk morning afternoon evening night day daytime
    nighttime spring summer autumn fall winter weekend january february march
    april may june july august september october november december monday
    tuesday wednesday thursday friday saturday sunday christmas halloween
    thanksgiving easter o'clock
    """.split()
)
_WEATHER_VERBS = frozenset(
    {"raining", "rained", "rains", "rain", "snowing", "snowed", "snows", "snow", "hailing",
     "hailed", "drizzling", "drizzled", "thundering", "thundered", "sleeting"}
)  # fmt: skip
_PLACE_PREPOSITIONS = frozenset({"in", "at", "from", "to", "into"})
_BE_FORMS = frozenset({"is", "was", "be", "been", "being", "'s", "\u2019s"})
_DUMMY_IT_HEADS = frozenset({"be", "seem", "appear", "follow", "happen", "remain", "matter"})
_MIN_AMBIGUOUS_NOUNS = 2


def _noun_kind(tok) -> tuple[str, str] | None:
    """(number "sg" | "pl", noun lemma) of a noun that can stand as an
    antecedent, else None. A compound part is its head's, so it is skipped."""
    if tok.pos_ not in ("NOUN", "PROPN") or not tok.is_alpha or tok.dep_ == "compound":
        return None
    if tok.lower_ in ("one", "ones"):
        return None  # "the right one" stands for a noun; it names nothing itself
    if tok.tag_ in ("NNS", "NNPS"):
        return "pl", tok.lower_
    if tok.tag_ in ("NN", "NNP"):
        return "sg", tok.lower_
    return None


def _is_name(tok) -> bool:
    """A proper noun that may be a person (not a month or day, nor a place
    after in/at/from ...)."""
    if tok.pos_ != "PROPN" or tok.lower_ in _TIME_WORDS:
        return False  # "it was July"
    if any(c.lower_ in ("the", "a", "an") and c.dep_ == "det" for c in tok.children):
        return False  # "the Reformation", "the Church": a person's name takes no article
    return not (tok.dep_ == "pobj" and tok.head.lower_ in _PLACE_PREPOSITIONS)


def _names_in(parsed) -> frozenset[str]:
    """Capitalised words the parser reads as a name inside some sentence of the
    paper. At the start of a sentence it can take the same name for a common
    noun ("Victor's first failure ...")."""
    return frozenset(
        t.text
        for _i, _span, toks in parsed or []
        for t in toks[1:]
        if t.tag_ == "NNP" and t.is_title and t.ent_type_ in ("PERSON", "") and len(t.text) > 1
    )


def _agrees(tok, number: str, low: str, kind: str, names: frozenset[str] = frozenset()) -> bool:
    if kind == "pl":
        return number == "pl"
    if number != "sg":
        return False
    name = tok.is_sent_start and tok.pos_ == "NOUN" and tok.text in names
    if kind == "n":
        return tok.pos_ == "NOUN" and low not in _PERSON_NOUNS and not name
    person = low in _PERSON_NOUNS or low in _BEING_NOUNS or name or _is_name(tok)
    if kind == "m":
        return person and low not in _FEMALE_NOUNS
    return person and low not in _MALE_NOUNS


def _states_a_time(tok, be) -> bool:
    """ "It was time", "it was almost noon", "it is Monday", "it was ten
    o'clock": the "it" of time (Quirk et al. 1985 §10.26, prop it). A noun
    phrase with "a", "the" or a possessive names a thing ("it was a good day",
    "it was the best time") and may point back."""
    for c in be.children:
        if c.i > be.i and c.dep_ in ("attr", "acomp", "npadvmod", "advmod"):
            if c.lower_ in _TIME_WORDS and not any(
                g.dep_ in ("det", "poss") or g.lower_ in ("a", "the") for g in c.children
            ):
                return True
    return False


def _is_dummy_it(tok) -> bool:
    """A dummy "it" with nothing to point back to: "it is clear that", "it seems to"."""
    if tok.dep_ == "expl":
        return True
    if tok.dep_ not in ("nsubj", "nsubjpass"):
        return False
    head = tok.head
    if head.pos_ not in ("AUX", "VERB"):
        return False
    if head.lower_ in _WEATHER_VERBS or (
        head.lower_ in _BE_FORMS
        and any(c.lower_ in _WEATHER_VERBS for c in (head.head, *head.children))
    ):
        return True  # "it was raining"
    if head.lower_ in _BE_FORMS and _states_a_time(tok, head):
        return True
    if head.lower_ not in _BE_FORMS and _lemma(head) not in _DUMMY_IT_HEADS:
        return False
    return any(
        c.i > tok.i and c.dep_ in ("ccomp", "xcomp", "csubj")
        for c in list(head.children) + [g for c in head.children for g in c.children]
    )


def _pronoun_sites_v3(doc: TextDoc) -> tuple[list[Span], int]:
    """fs3: (spans in ``doc.clean`` of pronouns with two or more possible
    earlier nouns, how many third-person pronouns were read). Cached on the
    TextDoc, which the rate, its opportunity count and the evidence page share."""
    cached = getattr(doc, "_pronoun_sites_v3", None)
    if cached is not None:
        return cached
    parsed = _parsed_sentences(doc)
    flagged: list[Span] = []
    total = 0
    previous: list = []
    names = _names_in(parsed)
    for _i, _span, toks in parsed or []:
        for k, tok in enumerate(toks):
            kind = _PRONOUN_AGREEMENT.get(tok.lower_)
            if kind is None or tok.pos_ != "PRON":
                continue
            if kind == "m" and tok.text[:1] == "H" and not tok.is_sent_start and k > 0:
                continue  # reverent He/His/Him
            if kind == "n" and tok.lower_ == "it" and _is_dummy_it(tok):
                continue
            total += 1
            nouns = set()
            for cand in previous + toks[:k]:
                nk = _noun_kind(cand)
                if nk is not None and _agrees(cand, nk[0], nk[1], kind, names):
                    nouns.add(nk[1])
            if len(nouns) >= _MIN_AMBIGUOUS_NOUNS:
                flagged.append((tok.idx, tok.idx + len(tok.text)))
        previous = list(toks)
    result = (flagged, total)
    doc._pronoun_sites_v3 = result
    return result


def pronoun_ambiguity_spans(doc: TextDoc) -> list[Span]:
    """fs3: the pronouns with two or more possible earlier nouns (see above).
    The extractor counts from this same list."""
    return list(_pronoun_sites_v3(doc)[0])


# ── Rhythm habits (fs3) ──────────────────────────────────────────────────────
# Under fs3 the sound of a word (its syllables, its main stress, its long
# vowels) comes from the CMU Pronouncing Dictionary 0.7b (owner decision
# 2026-12-18; ``data/generate_pronunciations.py``). Until 2026-12-24 it came from
# spelling rules, which got the long vowels of 8% of the words in the
# development papers wrong, the stress of 4% and the syllables of 1%. Those rules
# are kept for the 1 to 2% of words the dictionary does not list: syllables
# from vowel groups with the usual silent-e, -ed and -es repairs (y a vowel after
# a consonant); stress from the word's suffix class (Fudge 1984, English
# Word-Stress; Chomsky & Halle 1968), two-syllable verbs with a Latinate prefix on
# the second syllable and other two-syllable words on the first. Small
# grammatical words are unstressed whatever the dictionary says, since they are
# not stressed in running speech (Selkirk 1984, Phonology and Syntax, 7.2). Used
# only when ``feature_flags.text_v3()`` is on.

_PRONUNCIATIONS = Path(__file__).resolve().parent.parent / "data" / "pronunciations_v1.txt.gz"

# Words stressed on the first syllable as a noun and on the last as a verb (a
# REC-ord, to re-CORD). Only where the dictionary lists both.
_NOUN_VERB_PAIRS = frozenset(
    """
    abstract combat combine compound compress concert conduct conflict conscript
    console consort content contest contract contrast converse convert convict
    decrease defect desert digest discard discharge discount escort essay
    excerpt exploit export extract ferment import impact imprint incense incline
    increase insert insult intern object perfect permit pervert present produce
    progress project protest rebel recall record refund refuse reject rewrite
    segment subject survey suspect torment transfer transplant transport upset
    """.split()
)
# The adjective goes with the noun for these (PRES-ent, PER-fect) ...
_FIRST_STRESSED_ADJECTIVES = frozenset({"abstract", "perfect", "present"})
# ... and which listed pronunciation goes with which word class for these.
_BY_CLASS = {("live", "VERB"): 1, ("lives", "NOUN"): 1}


_DICTIONARY_LINES = re.compile(rb"(?:[a-z'._-]+ [0-3]+(?:,[0-3]+)*\n)+")


@lru_cache(maxsize=1)
def _pronunciation_lines() -> bytes:
    """The dictionary, kept as one sorted block of bytes (about 2 MB) and
    searched in place: as a dict it would take ten times that. Empty, with one
    warning in the log, when the file is missing or damaged."""
    try:
        raw = gzip.decompress(_PRONUNCIATIONS.read_bytes())
        lines = raw[raw.rindex(b"\n;;;") + 1 :].split(b"\n", 1)[1]
        if not _DICTIONARY_LINES.fullmatch(lines):
            raise ValueError("not a list of words and their sounds")
        return lines
    except (OSError, EOFError, ValueError, IndexError, zlib.error) as exc:
        log.warning(
            "The pronunciation file %s could not be read (%s): the habits of sound "
            "and rhythm count as not measured.",
            _PRONUNCIATIONS.name,
            exc,
        )
        return b""


def sounds_available() -> bool:
    """Can the sound of words be looked up? When not, ``rhythm_sentences`` hands
    on no words, so every habit of sound has nothing to measure: reading a whole
    paper by the spelling rules would be a different measurement."""
    return bool(_pronunciation_lines())


def pronunciations(word: str) -> tuple[str, ...]:
    """The dictionary's codes for a word of ASCII letters, or () when it holds
    no such word."""
    return _listed(word)


@lru_cache(maxsize=4096)
def _listed(word: str) -> tuple[str, ...]:
    """The dictionary's codes for exactly this spelling, or ()."""
    lines, key = _pronunciation_lines(), word.encode("ascii")
    lo, hi = 0, len(lines)
    while lo < hi:
        start = lines.rfind(b"\n", 0, (lo + hi) // 2) + 1
        end = lines.index(b"\n", start)
        name, codes = lines[start:end].split(b" ")
        if name == key:
            return tuple(codes.decode("ascii").split(","))
        if name < key:
            lo = end + 1
        else:
            hi = start
    return ()


#: Longer runs of letters are no word anyone says (a key held down, a pasted
#: code); the rules below take endings off one at a time and need an end.
_LONGEST_WORD = 60


def _letters(word: str) -> str:
    """Lower case, accents dropped, straight apostrophes, letters only, and no
    more than ``_LONGEST_WORD`` of them."""
    w = unicodedata.normalize("NFKD", _text_rules.straight(word).lower())
    return re.sub(r"[^a-z']", "", w).strip("'")[:_LONGEST_WORD]


@lru_cache(maxsize=8192)
def _dictionary_sounds(word: str, pos: str | None = None) -> str | None:
    """One digit per vowel sound of ``word`` (+1 main stress, +2 long vowel), or
    None when the dictionary does not list it. The first listed pronunciation,
    unless the word class decides (``_NOUN_VERB_PAIRS``, ``_BY_CLASS``)."""
    w = _letters(word)
    codes = _listed(w)
    if not codes and w.endswith("'s"):  # Maya's: Maya, with one more after a hiss
        extra = "0" if re.search(r"(s|x|z|ch|sh|ce|ge|se|ze)$", w[:-2]) else ""
        base = _dictionary_sounds(w[:-2], "NOUN")
        return None if base is None else base + extra
    if not codes:
        return None
    if (w, pos) in _BY_CLASS:
        return codes[_BY_CLASS[w, pos]]
    if pos in ("NOUN", "PROPN", "VERB", "ADJ"):
        stem = next((b for b in (w, re.sub(r"(s|ed|d|ing)$", "", w)) if b in _NOUN_VERB_PAIRS), "")
        if stem:
            first = pos in ("NOUN", "PROPN") or stem in _FIRST_STRESSED_ADJECTIVES and pos == "ADJ"
            same = [c for c in codes if len(c) == len(codes[0])]
            return (min if first else max)(same, key=_main_stress)
    return codes[0]


def _main_stress(code: str) -> int:
    """Index of the main stress; the first syllable when none is marked."""
    return next((i for i, c in enumerate(code) if int(c) & 1), 0)


_V3_VOWELS = "aeiouy"

_ED_SILENT = re.compile(r"[^aeioutd]ed$")
_ES_SILENT = re.compile(r"(?:[^aeiouscxzhgl]|(?<=[aeiou])l)es$")
# Vowel pairs usually said as two syllables (vi-a, cre-a, flu-id ...), unless
# after c/s/t/x/g/n/l, where -ia/-io/-iu are one (so-cial, na-tion, re-gion,
# u-nion).
_HIATUS = re.compile(
    r"(?<![cstxgqnl])i[aou]|eo(?!p)|(?<![qg])u[ai](?![a-z]*e$)|(?<![qg])ue(?=n|t|l)|uo"
    r"|(?<![cstxg])ie(?=n[ct]|ty)"
)
# Endings after a silent e that keep it silent (like-ly, use-ful, safe-ty).
_AFTER_SILENT_E = ("ly", "ful", "fully", "ment", "ments", "ness", "less", "ty", "some")


def _syllables_v3(word: str) -> int:
    """Spoken syllables in one word (fs3): the dictionary's, or by spelling when
    it does not list the word. 0 for no letters."""
    w = _letters(word).replace("'", "")
    if not w:
        return 0
    listed = _dictionary_sounds(word)
    if listed is not None:
        return len(listed)
    for suf in _AFTER_SILENT_E:
        stem = w[: -len(suf)]
        if w.endswith(suf) and len(stem) > 2 and stem[-1] == "e" and stem[-2] not in _V3_VOWELS:
            return _syllables_v3(stem) + (2 if suf == "fully" else 1)
    # "y" before a vowel is a consonant (yes, beyond, saying, employed).
    letters = re.sub(r"y(?=[aeiou])", "j", w)
    groups = re.findall(r"[aeiouy]+", letters)
    n = len(groups) + len(_HIATUS.findall(letters))
    if n == 0:
        return 1  # "hmm", "nth", "Mr" - one beat
    # Silent final e (make, have, there), but not -le after a consonant
    # (ta-ble) and not a word's only vowel (the, be).
    if w.endswith("e") and len(w) > 2 and w[-2] not in _V3_VOWELS and n > 1:
        if not (w.endswith("le") and w[-3] not in _V3_VOWELS):
            n -= 1
    elif _ED_SILENT.search(letters) and n > 1:
        n -= 1  # walked, called, used, employed
    elif _ES_SILENT.search(letters) and n > 1:
        n -= 1  # makes, times, lives
    if re.search(r"[^aeiou](ism|isms|thm|thms)$", w):
        n += 1  # bap-tis-m, rhy-thm
    if re.search(r"[^aeiou]les?$", w) and n == 1 and len(w) > 3:
        n += 1  # a-ble
    if re.search(r"[^aeiou]ire[sd]?$", w):
        n += 1  # fi-re, re-qui-re (one vowel letter, two beats)
    return max(n, 1)


# Small grammatical words: articles and other determiners, prepositions,
# conjunctions, pronouns, auxiliaries, "not" and "so" (owner decision
# 2026-12-18). Never stressed in running speech (Selkirk 1984). With a parse the
# word class decides (the classes of "small everyday words",
# ``tier1.FUNCTION_POS``), because most of the words listed here are also
# ordinary nouns, verbs or adverbs: "in the past", "a human being", "we went
# outside", "I live here". The list is for text without a parse.
_FUNCTION_WORDS_V3 = frozenset(
    """
    a an the this that these those some any each every either neither no nor
    all both few many much more most such what which whose whatever whichever
    i me my mine myself we us our ours ourselves you your yours yourself
    yourselves he him his himself she her hers herself it its itself they them
    their theirs themselves one ones who whom whoever someone something
    anything nothing everything anyone everyone nobody somebody anybody
    everybody
    of in on at by to for from with into onto upon about above across after
    against along among amongst around as before behind below beneath beside
    besides between beyond but despite down during except inside near off
    out outside over past per since than through throughout till toward
    towards under underneath unlike until up via within without
    and or yet so if then because although though while whereas unless whether
    when where how why whenever wherever however therefore thus hence
    be am is are was were been being have has had having do does did doing
    will would shall should can could may might must ought
    not n't 's 'd 'll 're 've 'm there
    """.split()
)
_FUNCTION_CLASSES = FUNCTION_POS
# Tagged as adverbs, but small grammatical words all the same.
_FUNCTION_ADVERBS = frozenset("so not n't as than when whenever where wherever why how".split())


def _is_function_word(word: str, pos: str | None) -> bool:
    low = _text_rules.straight(word).lower()
    if pos is None:
        head = re.sub(r"(n't|'(s|d|ll|re|ve|m))$", "", low)
        return low in _FUNCTION_WORDS_V3 or head in _FUNCTION_WORDS_V3
    return pos in _FUNCTION_CLASSES or (pos == "ADV" and low in _FUNCTION_ADVERBS)


# Suffix classes (Fudge 1984, ch. 3; Chomsky & Halle 1968, 3.1), as
# (endings, stressed syllable counted from the end: 1 = last).
_AUTO_STRESSED = ("ee", "eer", "ese", "ette", "esque", "ique", "oon", "oo")
_PRE_STRESSED_1 = (
    "tion",
    "sion",
    "cian",
    "tial",
    "cial",
    "tious",
    "cious",
    "geous",
    "ic",
    "ics",
    "ient",
    "ience",
)
_PRE_STRESSED_2 = (
    "ity",
    "ities",
    "ical",
    "ically",
    "logy",
    "logies",
    "graphy",
    "nomy",
    "sophy",
    "pathy",
    "cracy",
    "metry",
    "ify",
    "ified",
    "itude",
    "ular",
    "ulous",
    "ian",
    "ia",
    "ial",
    "ious",
    "eous",
    "itive",
    "ional",
    "ionally",
    "ual",
    "ually",
    "uous",
)
# Endings that add syllables without moving the stem's stress.
_NEUTRAL_SUFFIXES = (
    "fulness",
    "lessness",
    "nesses",
    "ingly",
    "edly",
    "ments",
    "ment",
    "ness",
    "less",
    "fully",
    "ful",
    "ship",
    "ships",
    "hood",
    "ing",
    "ings",
    "ly",
    "er",
    "ers",
    "ed",
    "es",
    "s",
)
# Two-syllable words whose first syllable is a weak prefix: stressed on the
# second whatever their word class (be-LIEVE, de-CIDE, re-MAIN, a-BOUT).
_WEAK_PREFIX = re.compile(
    r"^(be|de|re|pre)(?=[bcdfgjklmnpqrstvwz])"
    r"|^a(?=[bcdfgjklmnpqrstvwz][aeiou]|cc|ff|gg|ll|nn|pp|rr|ss|tt)"
)
# Latinate prefixes: a two-syllable VERB with one is stressed on the second
# (con-FIRM, ex-PLAIN, ob-TAIN), a noun or adjective on the first.
_STRONG_PREFIX = re.compile(
    r"^(con|com|dis|ex|in|im|ob|per|pro|sub|sur|trans|ad|ac|ap|as|at|af|al|op|sup|sus|suc|en|em)"
)


def _strip_neutral(w: str) -> tuple[str, str]:
    for suf in _NEUTRAL_SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 3 and re.search("[aeiouy]", w[: -len(suf)]):
            return w[: -len(suf)], suf
    return w, ""


def _heavy_penult(w: str) -> bool | None:
    """Whether the second-to-last spoken syllable is heavy (a vowel pair, or a
    vowel followed by two consonants): the English (Latin) stress rule puts
    the stress there when it is, else one syllable earlier (Chomsky & Halle
    1968, 3.1). None when the spelling cannot say."""
    letters = re.sub(r"y(?=[aeiou])", "j", w)
    groups = list(re.finditer(r"[aeiouy]+", letters))
    if _HIATUS.search(letters):
        return None
    # Drop a silent final e / -es / -ed vowel group.
    if (
        len(groups) >= 2
        and groups[-1].end() >= len(letters) - 1
        and letters[groups[-1].start()] == "e"
    ):
        if letters.endswith(("e", "es", "ed")) and len(groups[-1].group()) == 1:
            if not (letters.endswith(("le", "les", "led")) and letters[-3:-2] not in _V3_VOWELS):
                groups = groups[:-1]
    if len(groups) < 3:
        return None
    pen, nxt = groups[-2], groups[-1]
    if len(pen.group()) >= 2:
        return True
    between = letters[pen.end() : nxt.start()]
    between = re.sub(r"(ch|sh|th|ph|gh|ck|qu|[bcdfgkpt][lr])$", "C", between)
    return len(between) >= 2


def _heavy_final(w: str) -> bool:
    """A two-syllable word's last syllable is heavy: a vowel pair, a silent-e
    long vowel, or a vowel closed by two consonants."""
    m = re.search(
        r"([aeiouy]+)([^aeiouy]*)$", re.sub(r"(e|es|ed)$", "", w) if w.endswith(("ed", "es")) else w
    )
    if m is None:
        return False
    if len(m.group(1)) >= 2 or (w.endswith("e") and len(m.group(2)) == 0):
        return True
    return len(re.sub(r"(ch|sh|th|ck|gh)", "C", m.group(2))) >= 2


def _lexical_stress_v3(word: str, pos: str | None = None) -> list[int]:
    """One main stress per content word (fs3): the dictionary's, or by suffix
    class, syllable weight and word class when it does not list the word.
    ``pos`` is the spaCy coarse tag when there is a parse."""
    listed = _dictionary_sounds(word, pos)
    if listed is not None:
        main = _main_stress(listed)
        return [int(i == main) for i in range(len(listed))]
    w = _letters(word).replace("'", "")
    n = _syllables_v3(w)
    if n <= 1:
        return [1] * n
    for endings, k in ((_AUTO_STRESSED, 1), (_PRE_STRESSED_1, 2), (_PRE_STRESSED_2, 3)):
        if w.endswith(endings):
            return [1 if i == max(n - k, 0) else 0 for i in range(n)]
    stem, suf = _strip_neutral(w)
    if suf:
        m = _syllables_v3(stem)
        if 1 <= m <= n:
            inner = _lexical_stress_v3(stem, pos if suf in ("s", "es", "ed", "ing") else "NOUN")
            return (inner + [0] * n)[:n]
    if n == 2:
        if pos == "PROPN":
            back = 2
        elif _WEAK_PREFIX.match(w):
            back = 1
        elif _STRONG_PREFIX.match(w) and (pos in ("VERB", "AUX") or _heavy_final(w)):
            back = 1  # con-CERN, sup-PORT, ef-FECT (but COM-mon, PROB-lem)
        else:
            back = 2
    elif re.search(r"[^aeiou]y$", w):
        back = 3  # -y is outside the stress domain: LIB-er-ty, so-CI-e-ty
    elif re.search(r"(ary|ery|ory)$", w) and n >= 4:
        back = 4  # NEC-es-sar-y, MIL-i-tar-y
    else:
        heavy = _heavy_penult(w)
        back = 2 if heavy else 3
    pos_i = max(n - back, 0)
    return [1 if i == pos_i else 0 for i in range(n)]


def _word_stress_v3(word: str, pos: str | None = None) -> list[int]:
    """0/1 per syllable as the word sounds in a sentence: function words have
    no stress, content words one primary stress (fs3)."""
    n = _syllables_v3(word)
    if n == 0:
        return []
    if _is_function_word(word, pos):
        return [0] * n
    return _lexical_stress_v3(word, pos)


_CLITIC = re.compile(r"(n['’]t|['’](s|d|ll|re|ve|m))$", re.I)


@once_per_paper
def rhythm_sentences(doc: TextDoc) -> list[list[tuple[str, str | None]]]:
    """fs3: each of the engine's sentences as (word, spaCy coarse tag) pairs,
    words only. The tag is None without spaCy (no word-class rules then).

    The parser cuts "didn't" and "sister's" in two; here they are one word again,
    with the first part's class, or "n't" and "'s" would each add a syllable.
    The "up" of "gave up" is an adverb particle, which is stressed where the
    preposition is not (Quirk et al. 1985, 16.2 to 16.6), so it is handed on as
    an adverb. No words at all without the dictionary (``sounds_available``)."""
    if not sounds_available():
        return [[] for _ in doc.sentences]
    parsed = _parsed_sentences(doc)
    if parsed is not None and len(parsed) == len(doc.sentences):
        out = []
        for _, _, toks in parsed:
            words = []
            for t in toks:
                if t.is_punct or t.is_space or not re.search(r"[A-Za-z]", t.text):
                    continue
                if words and _CLITIC.match(t.text) and t.i and not t.nbor(-1).whitespace_:
                    words[-1] = (words[-1][0] + t.text, words[-1][1])
                    continue
                words.append((t.text, "ADV" if t.tag_ == "RP" else t.pos_))
            out.append(words)
        return out
    return [[(w, None) for w in _tokenize(s) if re.search(r"[A-Za-z]", w)] for s in doc.sentences]


def sentence_stress_v3(words: list[tuple[str, str | None]]) -> list[int]:
    """fs3: the 0/1 stress of every syllable of one sentence, in order."""
    out: list[int] = []
    for w, pos in words:
        out.extend(_word_stress_v3(w, pos))
    return out


def sentence_syllables_v3(words: list[tuple[str, str | None]]) -> int:
    return sum(_syllables_v3(w) for w, _ in words)


def _paragraph_of_sentence(doc: TextDoc) -> list[int] | None:
    """Paragraph index of each of ``doc.sentences``, or None when the two
    splits do not line up."""
    out: list[int] = []
    for p, para in enumerate(doc.paragraphs):
        out.extend([p] * len(para))
    return out if len(out) == len(doc.sentences) else None


# Sentence endings (fs3). A sentence's close is read from its last word: a
# function word ends it unstressed; otherwise the ending type is where that
# word's stress falls counted from its end (stressed last syllable, next to
# last, or earlier): the masculine / feminine / dactylic endings of English
# prosody (Fussell 1979, Poetic Meter and Poetic Form, ch. 7). The Latin cursus
# names (planus, velox, tardus) are not used: they classify accent patterns over
# the last two words of Latin prose, which a spelling rule cannot reproduce.
_ENDING_TYPES = ("function", "final", "penult", "earlier")
#: Fewer sentence endings than this and none of the three habits read from them
#: is reported: with three sentences there are only three possible values.
MIN_ENDINGS = 8


def closing_words_v3(doc: TextDoc) -> list[list[tuple[str, str | None]]]:
    """fs3: ``rhythm_sentences`` without the sentences that have no word, or
    whose own ending was a quotation that has been removed ('Smith argues.' left
    of 'Smith argues, "Hope grows slowly."' does not end on "argues")."""
    sents = rhythm_sentences(doc)
    lost: set[int] = set()
    for i, (a, b) in _located_sentences(doc) if doc.quote_cuts else ():
        end = max((m.end() for m in re.finditer(r"\w", doc.clean[a:b])), default=0) + a
        if any(end <= cut <= b for cut in doc.quote_cuts):
            lost.add(i)
    return [s for i, s in enumerate(sents) if s and i not in lost]


def sentence_ending_type_v3(words: list[tuple[str, str | None]]) -> str | None:
    if not words:
        return None
    w, pos = words[-1]
    stress = _word_stress_v3(w, pos)
    if not stress:
        return None
    if 1 not in stress:
        return "function"
    back = len(stress) - stress.index(1)
    return ("final", "penult")[back - 1] if back <= 2 else "earlier"


def _clausula_type_consistency_v3(doc: TextDoc) -> float:
    """fs3: how much sentences end the same way, 1 minus the entropy of the
    four ending types over the FIXED log2(4) (so two types half and half is
    0.5, not 0 as when divided by the number of types that happened to occur).
    0.5 under MIN_ENDINGS sentences."""
    types = Counter(t for s in closing_words_v3(doc) if (t := sentence_ending_type_v3(s)))
    if sum(types.values()) < MIN_ENDINGS:
        return 0.5
    return float(np.clip(1.0 - _shannon_entropy(types) / math.log2(len(_ENDING_TYPES)), 0.0, 1.0))


_CLOSE_SYLLABLES = 4


def _clausula_shape_preference_v3(doc: TextDoc) -> float:
    """fs3: how heavy sentence endings are: the share of stressed syllables
    among each sentence's last four syllables, averaged over sentences (the
    classical contrast of heavy and light cadences, Cicero, Orator 212-218,
    read as stress density). 0.5 under MIN_ENDINGS sentences of four syllables."""
    shares = []
    for s in closing_words_v3(doc):
        st = sentence_stress_v3(s)
        if len(st) >= _CLOSE_SYLLABLES:
            shares.append(sum(st[-_CLOSE_SYLLABLES:]) / _CLOSE_SYLLABLES)
    if len(shares) < MIN_ENDINGS:
        return 0.5
    return float(np.clip(np.mean(shares), 0.0, 1.0))


_FLATNESS_MIN_WORDS = 40
_FLATNESS_MIN_PARAGRAPHS = 3
_FLATNESS_CV_SCALE = 0.4


def _metric_flatness_score_v3(doc: TextDoc) -> float:
    """fs3: how alike paragraphs are in rhythm, the rhythm of a paragraph being
    its share of stressed syllables (stress density, as the habit's own
    description says). Paragraphs under 40 words are joined to the next so a
    one-line paragraph is not read as a rhythm of its own. 1 minus the
    coefficient of variation of the densities ÷ 0.4. 0.5 under 3 such
    paragraphs."""
    densities = paragraph_stress_densities(doc)
    if len(densities) < _FLATNESS_MIN_PARAGRAPHS:
        return 0.5
    arr = np.array(densities, dtype=float)
    cv = float(arr.std() / arr.mean()) if arr.mean() > 0 else 0.0
    return float(np.clip(1.0 - cv / _FLATNESS_CV_SCALE, 0.0, 1.0))


def paragraph_stress_densities(doc: TextDoc) -> list[float]:
    para_of = _paragraph_of_sentence(doc)
    sents = rhythm_sentences(doc)
    if para_of is None:
        return []
    groups: list[list[int]] = []
    words = 0
    current: list[int] = []
    last_p = None
    for p, s in zip(para_of, sents, strict=True):
        if last_p is not None and p != last_p and words >= _FLATNESS_MIN_WORDS:
            groups.append(current)
            current, words = [], 0
        current.extend(sentence_stress_v3(s))
        words += len(s)
        last_p = p
    if current:
        if words >= _FLATNESS_MIN_WORDS or not groups:
            groups.append(current)
        else:
            groups[-1].extend(current)
    return [sum(g) / len(g) for g in groups if g]


# Long vowel sounds (fs3). A long vowel is one of the tense vowels and
# diphthongs of "fleece, face, price, goat, goose, mouth, choice" (the
# phonics "long" vowels plus /aʊ/ and /ɔɪ/; Wells 1982, Accents of English,
# lexical sets), in the dictionary's symbols IY EY AY OW UW AW OY. AA and AO are
# left out because their length varies by accent (owner decision 2026-12-18). For
# a word the dictionary does not list they are read from spelling by the
# phonics rules (Moats 2010, Speech to Print, ch. 4): a vowel team that spells a
# long vowel, a silent-e pattern, an open syllable at the end of a word, final -y
# after a consonant, and i/o before -nd, -ld, -st. The denominator is every spoken
# vowel (the fs3 syllable count), so both counts are in the same unit.
_LONG_TEAM_RE = re.compile(
    r"igh|eigh|ai(?!r)|ay|ee(?!r)|ea(?!d|lth|th|ther|sur|ven|vy|ant|r)|oa(?!r)|oe(?!s$)|ow|ue(?=$|s$|d$|ly)"
    r"|ew|ui(?=t)|oi|oy|ey|ei(?!r)|eu|ie(?![nr]d|r)|oo(?![kd]|t$|r)|^h?our|ou(?!ld|gh|r|ch|ntr|bl|ng|s$)"
)


def long_vowels_v3(word: str, pos: str | None = None) -> tuple[int, int]:
    """fs3: (long vowel sounds, all vowel sounds) in one word: the dictionary's,
    or by spelling when it does not list the word."""
    listed = _dictionary_sounds(word, pos)
    if listed is not None:
        return sum(int(c) >= 2 for c in listed), len(listed)
    w = _letters(word).replace("'", "")
    n = _syllables_v3(w)
    if n == 0:
        return 0, 0
    letters = re.sub(r"y(?=[aeiou])", "j", w)
    k = len(_LONG_TEAM_RE.findall(letters))
    # Silent e after one consonant: make, time, hope, use, these; also inside
    # a word before a suffix (lately, statement, hopeful).
    # Before r only i and e stay long (fire, here; not more, care, sure).
    k += len(
        re.findall(
            r"(?:[aeiou](?:[^aeiouyr]|th|ch|sh|ng)|[ie]r)e(?=$|ly|ment|ful|less|ness|s$|d$)",
            letters,
        )
    )
    # -ation, -otion, -ution: na-tion, mo-tion, so-lu-tion.
    k += len(re.findall(r"[aou]tions?$|[aou]tional", letters))
    # Open vowel ending the word: go, she, hero (not "the", "a").
    if re.search(r"[^aeiouy][oiu]$", letters) and n >= 1:
        k += 1
    if re.search(r"^[^aeiouy]+e$", letters):
        k += 1  # he, she, we, me
    # Final -y after a consonant: my (/aɪ/ in one syllable), happy (/i/).
    if re.search(r"[^aeiou]y$", letters):
        k += 1
    # i/o before -nd, -ld, -st, -lt in one syllable: find, child, old, most.
    if (
        n == 1
        and re.search(r"(i(nd|ld)|o(ld|st|lt|ll))s?$", letters)
        and not letters.endswith(("ost", "oll"))
    ):
        k += 1
    if n == 1 and re.search(r"^(m|p|h)ost", letters):
        k += 1  # most, post, host
    return min(k, n), n


def _vowel_sonority_ratio_v3(doc: TextDoc) -> float:
    """fs3: share of vowel sounds that are long (see above). 0.5 with no
    words."""
    long_n = all_n = 0
    for s in rhythm_sentences(doc):
        for w, pos in s:
            k, n = long_vowels_v3(w, pos)
            long_n += k
            all_n += n
    if all_n == 0:
        return 0.5
    return float(np.clip(long_n / all_n, 0.0, 1.0))


# Breath groups (fs3). A breath group is the stretch of words between two
# pauses, read here from punctuation (Chafe 1994, Discourse, Consciousness, and
# Time, ch. 5, intonation units approximated by punctuation): every sentence end
# is a pause, and so is each comma, semicolon, colon, dash (em or en dash, "--" or a
# spaced hyphen), ellipsis or bracket inside a sentence. A comma inside a number
# (1,000) is not a pause.
_PAUSE_KINDS = frozenset(
    {"comma", "colon", "semicolon", "dash", "ellipsis", "parenthesis", "bracket"}
)
_BREATH_MIN_GROUPS = 5


def breath_groups_v3(doc: TextDoc) -> list[int]:
    """fs3: words in each pause-to-pause stretch, in order."""
    out = []
    from .text_rules import GAP
    from .tier4 import prose_marks

    for sent in doc.whole_sentences:
        if GAP in sent:
            continue  # no invented pause or group across an exclusion
        start = 0
        spans = [m.span() for m in prose_marks(sent) if m.lastgroup in _PAUSE_KINDS]
        for a, b in [*spans, (len(sent), len(sent))]:
            piece = sent[start:a]
            start = b
            n = sum(1 for t in _tokenize(piece) if re.search(r"[A-Za-z]", t))
            if n:
                out.append(n)
    return out


def _breath_group_regularity_v3(doc: TextDoc) -> float:
    """fs3: 1 / (1 + coefficient of variation) of the breath groups' word
    counts. 0.5 under 5 groups."""
    lengths = breath_groups_v3(doc)
    if len(lengths) < _BREATH_MIN_GROUPS:
        return 0.5
    arr = np.array(lengths, dtype=float)
    cv = float(arr.std() / arr.mean())
    return float(np.clip(1.0 / (1.0 + cv), 0.0, 1.0))


_ARC_MIN_SENTENCES = 12


def last_quarter_size(n: int) -> int:
    """fs3: how many of ``n`` sentences are the last quarter: n / 4 rounded to
    the nearest whole number, a half up (12 and 13 give 3, 14 to 17 give 4, 18
    gives 5). Rounding down and handing the last quarter the remainder made 5 of
    15 sentences the ending, a third of the paper."""
    return (n + 2) // 4


def sentence_words_v3(sentence: str) -> int:
    """fs3: the words of one sentence, numbers left out."""
    return sum(1 for t in _tokenize(sentence) if re.search(r"[A-Za-z]", t))


def _arc_resolution_score_v3(doc: TextDoc) -> float:
    """fs3: whether sentences get shorter at the end: r = the last quarter's
    mean words per sentence (``last_quarter_size``) ÷ the MEAN of all the
    sentences before it (v1 divided by the longest quarter, so one long middle
    made any ending look short), and the value is 1 − clip(r, 0, 2) / 2: 0.5
    when the ending is as long as the rest, above 0.5 when it is shorter (0.75
    at half as long), 0 at twice as long. (With the mean, v1's cap at 1.5× put
    12% of dev papers on 0.) 0.5 under
    ``_ARC_MIN_SENTENCES`` (12, the approved floor of 2026-12-18: at 8 the
    ending was two sentences, so one long sentence decided it)."""
    sents = doc.whole_sentences
    if len(sents) < _ARC_MIN_SENTENCES:
        return 0.5
    lengths = [sentence_words_v3(s) for s in sents]
    q = last_quarter_size(len(lengths))
    head = float(np.mean(lengths[:-q]))
    tail = float(np.mean(lengths[-q:]))
    ratio = tail / max(head, 1.0)
    return float(np.clip(1.0 - float(np.clip(ratio, 0.0, 2.0)) / 2.0, 0.0, 1.0))


# Mirrored words (fs3). A chiasmus of words (antimetabole) is "the repetition of
# a pair of words in reverse order" (Dubremetz & Nivre 2018, "Rhetorical Figure
# Detection: Chiasmus, Epanaphora, Epiphora", Frontiers in Digital Humanities
# 5:10): A ... B ... B ... A, "Ask not what your country can do for you; ask what
# you can do for your country". The bare pattern is nearly always an accident
# (they estimate 0 to 1% of criss-crosses are the figure), because a next
# sentence that goes on about the same two things repeats them in any order.
# So two more things are asked, both from that paper's evidence:
#   * the halves echo each other: at least half of the linking words of the
#     shorter half come back in the other one ("eat TO live ... live TO eat",
#     "country CAN DO FOR you ... you CAN DO FOR ... country"). Articles,
#     possessives, "of" and "and" are not links;
#   * the halves are short (at most ``_CHIASMUS_HALF`` words from A to B) and
#     of about one length, and A and B are each said exactly twice.
# Inside one sentence, without a link word, a figure still counts when both
# halves are at most ``_CHIASMUS_TIGHT`` words and both words are nouns
# ("money be his master, or he be master of money").
# It is very rare: 1 real one in about 150,000 words of Churchill (same paper),
# so most papers read a true 0. v1 compared only word-class tags, never words.
_CHIASMUS_HALF = 7
_CHIASMUS_TIGHT = 3
_CHIASMUS_UNEVEN = 3
_CHIASMUS_SPAN = 24
_CHIASMUS_POS = frozenset({"NOUN", "PROPN", "VERB", "ADJ", "ADV"})
#: Function words a figure is often built on ("all for one and one for all").
_CHIASMUS_WORDS = {
    "you": "you", "i": "i", "me": "i", "we": "we", "us": "we", "they": "they",
    "them": "they", "all": "all", "one": "one",
    "first": "first", "last": "last", "none": "none", "many": "many", "few": "few",
}  # fmt: skip
_NOT_A_LINK = frozenset(
    "a an the this that these those his her its my your our their of and or but nor so then "
    "in on at very".split()
)


def _lemma(tok) -> str:
    try:
        from .spacy_model import shared_nlp

        lemmas = shared_nlp().get_pipe("lemmatizer").rule_lemmatize(tok)
        return (lemmas[0] if lemmas else tok.lower_).lower()
    except Exception:  # no lemmatizer: the word itself
        return tok.lower_


#: (dictionary form, can be repeated, is a function word, is a noun)
_MirrorWord = tuple[str, bool, bool, bool]


def _chiasmus_words(toks) -> list[_MirrorWord]:
    """Each word as ``_has_chiasmus`` reads it. A noun in -ing goes with its
    verb ("the going ... get going")."""
    out = []
    for t in toks:
        if not t.is_alpha:
            continue
        low = t.lower_
        if low in _CHIASMUS_WORDS:
            out.append((_CHIASMUS_WORDS[low], True, True, False))
        else:
            key = t.pos_ in _CHIASMUS_POS and not t.is_stop and len(low) >= 3
            key = key and t.dep_ not in ("compound", "nmod")  # "fighting crime, crime rate"
            lemma = _lemma(t)
            if low.endswith("ing") and lemma == low:
                lemma = next((_lemma(u) for u in toks if u.lower_ == low and u.pos_ == "VERB"), low)
            out.append((lemma, key, False, t.pos_ in ("NOUN", "PROPN")))
    return out


def _has_chiasmus(words: list[_MirrorWord], boundary: int | None = None) -> bool:
    """A ... B ... B ... A with echoing halves. ``boundary`` is where a second
    sentence starts: the figure must then use both sentences."""
    n = len(words)
    for a in range(n):
        la, key_a, fun_a, _ = words[a]
        if not key_a or (boundary is not None and a >= boundary):
            continue
        for d in range(a + 3, min(n, a + _CHIASMUS_SPAN + 1)):
            if words[d][0] != la or not words[d][1]:
                continue
            if boundary is not None and d < boundary:
                continue
            for b in range(a + 1, min(d - 1, a + _CHIASMUS_HALF + 1)):
                lb, key_b, fun_b, _ = words[b]
                if not key_b or lb == la or (fun_a and fun_b and {la, lb} != {"all", "one"}):
                    continue
                for c in range(max(b + 1, d - _CHIASMUS_HALF), d):
                    if words[c][0] != lb or not words[c][1]:
                        continue
                    if boundary is not None and not b < boundary <= c:
                        continue
                    said = [w[0] for w in words[a : d + 1]]
                    if said.count(la) != 2 or said.count(lb) != 2:
                        continue  # a word the passage keeps saying, not a mirror
                    one = {w[0] for w in words[a + 1 : b]} - _NOT_A_LINK
                    two = {w[0] for w in words[c + 1 : d]} - _NOT_A_LINK
                    if one and two and 2 * len(one & two) >= min(len(one), len(two)):
                        if abs((b - a) - (d - c)) <= _CHIASMUS_UNEVEN:
                            return True
                    tight = max(b - a, d - c) <= _CHIASMUS_TIGHT
                    nouns = all(words[k][3] for k in (a, b, c, d))
                    if boundary is None and tight and nouns:
                        return True
    return False


def chiasmus_spans(doc: TextDoc) -> list[Span]:
    """fs3: spans (in ``doc.clean``) of each sentence that opens a chiasmus,
    alone or with the sentence after it."""
    parsed = _parsed_sentences(doc)
    if parsed is None:
        return []
    out: list[Span] = []
    for j, (_, (a, b), toks) in enumerate(parsed):
        words = _chiasmus_words(toks)
        if _has_chiasmus(words):
            out.append((a, b))
        elif j + 1 < len(parsed):
            _, (_, b2), toks2 = parsed[j + 1]
            if _has_chiasmus(words + _chiasmus_words(toks2), boundary=len(words)):
                out.append((a, b2))
    return out


def _chiasmus_rate_v3(doc: TextDoc) -> float:
    """fs3: chiasmi per 100 sentences, ÷ 5 and capped at 1 (v1's scale).
    0.0 under 4 sentences, as v1."""
    if doc.sentence_count < 4:
        return 0.0
    rate = len(chiasmus_spans(doc)) / doc.sentence_count * 100
    return float(np.clip(rate / 5.0, 0.0, 1.0))


# Where comma splices fall (fs3). Positions come from the fs3 comma-splice rule
# (``comma_splice_spans``), not the v1 word-pattern detector that mostly marked
# correct sentences. A splice's place is the third of its paragraph it sits in
# (by sentence); a paragraph of one or two sentences has no beginning, middle
# and end, so a splice there is not placed. Fewer than 4 placed splices is too
# few to call a habit: 0.5, as v1's neutral value.
_SPLICE_MIN_PLACED = 4


def splice_positions_v3(doc: TextDoc) -> list[str]:
    para_of = _paragraph_of_sentence(doc)
    if para_of is None:
        return []
    sizes = Counter(para_of)
    first: dict[int, int] = {}
    for i, p in enumerate(para_of):
        first.setdefault(p, i)
    starts = {span[0] for span in comma_splice_spans(doc)}
    out = []
    for i, (a, _b) in _located_sentences(doc):
        if a not in starts:
            continue
        p = para_of[i]
        n = sizes[p]
        if n < 3:
            continue
        frac = (i - first[p]) / n
        out.append("early" if frac < 1 / 3 else "mid" if frac < 2 / 3 else "late")
    return out


def _error_topology_consistency_v3(doc: TextDoc) -> float:
    positions = Counter(splice_positions_v3(doc))
    if sum(positions.values()) < _SPLICE_MIN_PLACED:
        return 0.5
    return float(np.clip(1.0 - _shannon_entropy(positions) / math.log2(3), 0.0, 1.0))


# Missing articles (fs3). English needs a determiner before a singular count
# noun ("I went to the store", not "I went to store"): Quirk et al. 1985, A
# Comprehensive Grammar, 5.2 and 5.39-5.52; Biber et al. 1999, 4.4. Mass nouns
# need none ("with patience"), and most English nouns can be mass, so a list of
# the exceptions never ends: read that way, 8% of nouns in published prose were
# marked and almost none of them was a mistake. A noun is therefore marked only
# when it is plainly a count noun (``_COUNT_NOUNS``: people by what they do,
# animals, things, buildings, vehicles, pieces of writing) and stands with no
# determiner, possessive, number or quantifier. The rate is marked nouns over
# all the paper's singular common nouns standing as a subject, object,
# complement or after a preposition (the approved unit, 2026-12-18, question
# 46), so it misses some omissions rather than accuse correct writing. The list was
# drawn up by meaning; a noun with an ordinary bare use is left out on purpose
# (school, bed, home, work, man, family, film, metaphor, president ...).
# v1 looked at the first 4,000 characters only but divided by the whole
# paper's word count, so a longer paper read lower for the same writing.
_COUNT_NOUNS = frozenset(
    """
    teacher student pupil classmate doctor nurse dentist lawyer farmer driver pilot sailor
    soldier firefighter policeman policewoman detective scientist inventor engineer artist
    painter musician singer dancer actor actress writer author poet novelist narrator reader
    editor reporter journalist librarian worker employee employer manager boss customer client
    owner neighbor neighbour stranger visitor guest friend enemy hero villain thief robber
    burglar criminal killer murderer prisoner victim hunter baker butcher waiter waitress
    carpenter plumber mechanic shopkeeper businessman businesswoman politician citizen voter
    immigrant refugee tourist traveler traveller athlete player runner teammate boy girl kid
    baby toddler teenager woman lady guy sister brother cousin nephew niece grandson
    granddaughter grandfather grandmother husband wife daughter son twin parent boyfriend
    girlfriend bully giant monster ghost witch wizard pirate robot alien vampire

    dog puppy cat kitten horse pony cow pig goat lion tiger bear wolf fox elephant monkey
    giraffe zebra rabbit squirrel mouse rat hamster snake lizard frog turtle bird eagle owl
    parrot penguin bee butterfly spider ant insect shark whale dolphin dinosaur dragon animal
    creature pet

    book textbook notebook novel poem essay story chapter paragraph sentence letter diary
    journal magazine newspaper article report poster photograph picture painting drawing map
    movie song website app cartoon password username

    car truck van taxi bicycle bike motorcycle plane airplane airport helicopter rocket tractor
    wagon canoe boat submarine train bus

    house apartment cabin cottage castle palace tower building skyscraper barn shed garage store
    supermarket restaurant hotel library museum gym stadium factory bank bakery farm garden yard
    park playground city village island river lake pond beach desert mountain hill valley forest
    jungle cave volcano street road highway bridge tunnel fence gate door window roof floor
    ceiling hallway kitchen bathroom bedroom basement attic closet

    chair table desk couch sofa shelf cabinet drawer lamp mirror clock phone telephone cellphone
    smartphone computer laptop tablet keyboard printer camera microphone machine engine battery
    tool hammer knife fork spoon plate bowl cup bottle bucket basket box bag backpack suitcase
    wallet purse pencil pen crayon eraser ruler marker calculator umbrella hat cap shirt sweater
    jacket coat dress skirt shoe boot sock glove belt necklace bracelet toy doll puzzle balloon
    kite ball bat helmet trophy medal ticket tent flashlight candle ladder gun sword arrow
    cannon flag drum guitar piano violin trumpet tree flower branch leaf banana sandwich cookie
    cupcake hamburger star planet

    nose finger thumb knee elbow paw

    idea mistake contest project assignment test quiz exam party wedding trip journey adventure
    team club group crowd gift prize job hobby nightmare goal decision solution
    disadvantage interview earthquake hurricane tornado storm

    committee agency department corporation community nation
    kingdom empire republic colony tribe region continent decade era career
    candidate leader member minister priest pastor bishop prophet apostle disciple angel temple
    altar tomb sermon parable miracle congregation scholar critic philosopher theologian
    approach concept element factor aspect statement term topic category device image object
    instrument phrase pattern trend version hypothesis symbol myth product step individual
    poll survey researcher percentage graph chart

    problem difference task role relationship theme quote quotation
    stanza speaker assumption viewpoint world environment internet sky majority
    minority variety lot couple bunch pair piece bit type series month week minute mother
    father

    lantern lighthouse ditch hole pool puddle nest shell feather wheel pocket button pillow
    blanket towel broom bench stool stair sidewalk path trail pole stick jar pot pan tub lid mug
    carton envelope stamp postcard needle nail screw shovel rake hose ax tripod telescope
    microscope magnet monk nun knight prince princess emperor shepherd servant slave babysitter
    janitor coach principal grandparent stepmother stepfather roommate surgeon neurosurgeon
    veterinarian chef gardener cashier clerk judge juror senator governor spy outlaw cowboy
    astronaut memoir biography petition brochure flyer checklist recipe schedule budget deadline
    slide swing seesaw fountain statue monument cemetery graveyard windmill warehouse mansion
    hut bulldozer ambulance scooter skateboard sled whistle bell gorilla kangaroo camel crab
    lobster octopus worm caterpillar mosquito beetle crow pigeon sun
    """.split()
)
#: Places the parser reads as a verb after "to" ("I went to store").
_PLACES_READ_AS_VERBS = frozenset({"store", "park", "beach"})
_GOING_VERBS = frozenset(
    "go goes went gone going come came walk walked walking drive drove run ran ride rode".split()
)
#: Nouns a preposition may take bare in a fixed phrase ("by train", "in question").
_PHRASE_PREPOSITIONS = frozenset({"by", "via", "per", "as", "without", "than", "like", "versus"})
_COUNT_PHRASES = frozenset(
    tuple(phrase.split())
    for phrase in """
    in store, on phone, on farm, in relationship
    """.split(",")
)
_COUNT_IDIOMS = frozenset(
    {("play", "ball"), ("jump", "rope"), ("gain", "ground"), ("change", "train"), ("set", "table")}
)
#: "the role of teacher", "a kind of dog", "the word dog".
_KIND_NOUNS = frozenset(
    """
    kind sort type manner form lack sense role title rank post office position job name word
    level style status duty number amount species breed
    """.split()
)
_ARTICLE_DEPS = frozenset({"det", "poss", "nummod", "predet", "nmod:poss", "quantmod"})
_ARTICLE_TAGS = frozenset({"PRP$", "WP$", "CD", "DT", "PDT", "WDT", "POS"})
#: Words that stand where an article would ("such a", "last week", "more").
_LIKE_ARTICLES = frozenset(
    """
    such what many quite rather more most less much enough little some any next last another
    each every either neither no both several few
    """.split()
)
_COUNT_NOUN_DEPS = frozenset({"nsubj", "nsubjpass", "dobj", "pobj", "attr", "conj", "dative"})
_PHRASE_INSIDE_TAGS = frozenset({"JJ", "JJR", "JJS", "RB", "RBR", "RBS", "VBN", "VBG", "HYPH"})


def _has_determiner(tok) -> bool:
    """A determiner on the noun itself, or at the start of its phrase when the
    parser hung it on another word of the phrase ("her very old, broken bike")."""
    if any(
        c.dep_ in _ARTICLE_DEPS or c.tag_ in _ARTICLE_TAGS or c.lower_ in _LIKE_ARTICLES
        for c in tok.children
        if c.i < tok.i
    ):
        return True
    i = tok.i - 1
    while i >= tok.sent.start:
        t = tok.doc[i]
        if t.tag_ in _ARTICLE_TAGS or t.lower_ in _LIKE_ARTICLES:
            return True
        inside = t.tag_ in _PHRASE_INSIDE_TAGS or t.text in {",", '"', "\u201c", "\u2018", "'"}
        if not inside and t.dep_ not in ("compound", "nmod", "amod"):
            return False
        i -= 1
    return False


#: Family words that serve as a name when they open a sentence ("Mother said").
_NAMES_AT_START = frozenset({"mother", "father"})


def _repeated_pair(t) -> bool:
    """ "door to door", "city after city": the same noun either side of a word."""
    doc = t.doc
    return any(
        0 <= j < len(doc)
        and doc[j].lower_ == t.lower_
        and (doc[(t.i + j) // 2].pos_ == "ADP" or doc[(t.i + j) // 2].lower_ == "to")
        for j in (t.i - 2, t.i + 2)
    )


def _bare_use(t) -> bool:
    """Bare on purpose: a fixed phrase, a role or title, a label or a pair
    (Quirk et al. 1985, 5.39-5.52 on the zero article)."""
    doc, head = t.doc, t.head
    prev = doc[t.i - 1] if t.i > t.sent.start else None
    nxt = doc[t.i + 1] if t.i + 1 < len(doc) else None
    if "-" in (prev.text if prev is not None else "", nxt.text if nxt is not None else ""):
        return True  # part of a hyphenated word
    if nxt is not None and (nxt.tag_ in ("CD", "NNP", "NNPS", "POS") or nxt.like_num):
        return True  # "problem 7", "technician Robert", "at week's end"
    if any(c.tag_ in ("NNP", "NNPS", "CD") and c.dep_ in ("appos", "nummod") for c in t.children):
        return True
    if _repeated_pair(t):
        return True
    if prev is not None and prev.pos_ in ("NOUN", "PROPN") and t.i - 2 > t.sent.start:
        if prev.dep_ == "pobj" or prev.nbor(-1).lower_ == "of":
            return True  # "the average hall of fame career": its article is further off
    if (
        nxt is not None
        and nxt.tag_ in ("NN", "NNS", "JJ", "VBN", "VBG")
        and nxt.lower_ not in _LIKE_ARTICLES  # "bought car last week"
    ):
        after = doc[t.i + 2] if t.i + 2 < len(doc) else None
        if nxt.tag_ in ("NN", "NNS") or (after is not None and after.tag_ in ("NN", "NNS")):
            return True  # "problem solving skills", "cow themed items": it modifies a noun
    if t.is_sent_start and t.lower_ in _NAMES_AT_START:
        return True
    if prev is not None and nxt is not None and prev.is_quote and nxt.is_quote:
        return True  # the word itself: promoted from “town” to “city”
    if any(c.dep_ == "conj" and c.tag_ == "NN" and not _has_determiner(c) for c in t.children):
        return True  # "husband and wife", "with pencil and paper"
    if t.dep_ == "pobj":
        prep = head.lower_
        if prep == "between" or prep in _PHRASE_PREPOSITIONS or (prep, t.lower_) in _COUNT_PHRASES:
            return True
        return prep == "of" and head.head.lower_ in _KIND_NOUNS
    if t.dep_ == "dobj" and (_lemma(head), t.lower_) in _COUNT_IDIOMS:
        return True
    if t.dep_ == "conj":
        # "the cat and dog" share one article; "husband and wife" need none.
        first = head
        while first.dep_ == "conj":
            first = first.head
        return first.pos_ in ("NOUN", "PROPN")
    # Someone spoken to: "Say, uncle, where ...", "Right you are, old friend."
    i = t.i - 1
    while i >= t.sent.start and doc[i].tag_ == "JJ":
        i -= 1
    before = doc[i].text if i >= t.sent.start else ","
    after = nxt.text if nxt is not None else "."
    return (
        t.dep_ not in ("dobj", "pobj")
        and before in {",", "\u201c", '"', "\u2018"}
        and after in {",", "!", "?", ".", "\u201d"}
    )


def _misread_count_noun(t) -> bool:
    """A bare count noun the small parser takes for another word class, just
    because its article is missing: "Boy ran home" (an interjection) and "I
    went to store" (a verb)."""
    nxt = t.doc[t.i + 1] if t.i + 1 < len(t.doc) else None
    if t.is_sent_start:
        return t.tag_ == "UH" and nxt is not None and nxt.tag_ in ("VBD", "VBZ", "MD")
    return (
        t.tag_ == "VB"
        and t.lower_ in _PLACES_READ_AS_VERBS
        and t.i > 1
        and t.nbor(-1).lower_ == "to"
        and t.nbor(-2).lower_ in _GOING_VERBS
        and not any(c.dep_ in ("dobj", "ccomp", "xcomp") for c in t.children)
    )


def article_noun_sites(doc: TextDoc) -> tuple[list[Span], int]:
    """fs3: (spans in ``doc.clean`` of singular count nouns standing without
    any determiner, how many singular common nouns head a phrase)."""
    sp = doc.spacy_doc
    if sp is None:
        return [], 0
    bare: list[Span] = []
    eligible = 0
    for t in sp:
        count_noun = t.lower_ in _COUNT_NOUNS
        if count_noun and _misread_count_noun(t):
            eligible += 1
            bare.append((t.idx, t.idx + len(t.text)))
            continue
        if t.tag_ != "NN" or not t.is_alpha or t.dep_ not in _COUNT_NOUN_DEPS:
            continue
        if t.text[:1].isupper() and not t.is_sent_start:
            continue  # a name or a title
        eligible += 1
        if count_noun and not _has_determiner(t) and not _bare_use(t):
            bare.append((t.idx, t.idx + len(t.text)))
    return bare, eligible


_ARTICLE_MIN_NOUNS = 10


def _article_omission_rate_v3(doc: TextDoc) -> float:
    """fs3: of the paper's singular common nouns, the share that plainly need
    a, an or the and have no determiner. 0.0 (v1's value for a text too short
    to read) under 10 such nouns, about 100 words of prose."""
    bare, eligible = article_noun_sites(doc)
    if eligible < _ARTICLE_MIN_NOUNS:
        return 0.0
    return float(np.clip(len(bare) / eligible, 0.0, 1.0))


# How often the same main nouns come back (fs3). How *related* the main nouns
# are needs a model of word meaning (word vectors or a thesaurus such as
# WordNet) to tell that ship, wave and sailor belong to one field. The
# installed en_core_web_sm has no word vectors (``nlp.vocab.vectors.shape ==
# (0, 0)``), so v1 always fell to its fallback, the share of the 20 most
# frequent words sharing their first four letters, which took 2-3 values on
# almost every paper and is not a measure of meaning. Under FEATURE_SET=3 the
# habit measures instead what a parse can read exactly: Simpson's index of
# concentration (Simpson 1949, "Measurement of diversity", Nature 163, 688)
# over the paper's common nouns in dictionary form,
#     D = sum n_i (n_i - 1) / (N (N - 1)),
# the chance that two different noun uses picked at random are the same noun
# (n_i uses of noun i, N noun uses in all). It is an unbiased estimate, so it
# does not drift with paper length the way a top-20 share does. 1 = one noun
# throughout, near 0 = a new noun every time. 0.5 (nothing to measure) under
# ``MIN_SIMPSON_NOUNS`` noun uses or without spaCy.
MIN_SIMPSON_NOUNS = 20


def noun_lemma_counts(doc: TextDoc) -> Counter:
    """fs3: dictionary-form counts of the paper's common nouns (spaCy NOUN)."""
    sp = doc.spacy_doc
    if sp is None:
        return Counter()
    return Counter(_lemma(t) for t in sp if t.pos_ == "NOUN" and t.is_alpha)


def _noun_repetition_v3(doc: TextDoc) -> float:
    counts = noun_lemma_counts(doc)
    n = sum(counts.values())
    if n < MIN_SIMPSON_NOUNS:
        return 0.5
    return float(sum(c * (c - 1) for c in counts.values()) / (n * (n - 1)))
