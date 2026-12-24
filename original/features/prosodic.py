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

import logging
import math
import re
from collections import Counter

import numpy as np

from . import feature_flags as _ff
from . import text_rules as _text_rules
from .tier1 import TextDoc, _tokenize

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
    for i in range(len(sents) - 1):
        tags_a = _pos_tags(sents[i])
        tags_b = _pos_tags(sents[i + 1])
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


# ── Passive voice (fs3) ──────────────────────────────────────────────────────
# A passive is a form of "be" (or "get") with a past participle whose subject
# is what the action is done to (Biber et al. 1999; Quirk et al. 1985).
# The word pattern of earlier rules (was + a word in -ed) took
# feelings for passives ("I was really excited") and missed irregular
# participles ("was set up"); under FEATURE_SET=3 the parse decides: a
# passive auxiliary (dep ``auxpass``) on a verb (answer-key papers,
# 2026-12-22). Counted at most once per sentence, as the habit's definition
# says.


#: The helper of a passive is a form of be or get (Quirk et al. 1985, 3.63-3.65);
#: the parse sometimes calls another verb's helper one ("which felt rushed",
#: answer-key papers, 2026-12-23).
_PASSIVE_HELPERS = frozenset(
    {"be", "is", "am", "are", "was", "were", "been", "being", "'s", "\u2019s", "'re", "\u2019re"}
    | {"get", "gets", "got", "gotten", "getting"}
)


def passive_spans(doc: TextDoc) -> list[Span] | None:
    """fs3: one span per passive verb, from its be or get helper to the verb,
    in ``doc.clean``. A sentence may hold several ("may be induced to allow
    these arrears ... to be received"). None without a parse."""
    parsed = _parsed_sentences(doc)
    if parsed is None:
        return None
    out: list[Span] = []
    for _i, _span, toks in parsed:
        seen: set[int] = set()
        for aux in toks:
            if aux.dep_ != "auxpass" or aux.head.pos_ not in {"VERB", "AUX"}:
                continue
            if aux.lower_ not in _PASSIVE_HELPERS or aux.head.i in seen:
                continue
            seen.add(aux.head.i)
            verb = aux.head
            a = min(aux.idx, verb.idx)
            b = max(verb.idx + len(verb.text), aux.idx + len(aux.text))
            out.append((a, b))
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


def _bare_advcl(tok) -> bool:
    """A clause the parse calls adverbial (``advcl``) that nothing makes
    dependent: before the main clause, finite, with its own subject, and no
    subordinator, wh-word or "the more ..." opening. The parse labels "Ten
    minutes later the tent was up, it looked like ..." this way (answer-key
    papers, 2026-12-22); with no word to subordinate it, it is a main clause
    (Quirk et al. 1985 on subordinators), so the comma joins two main
    clauses."""
    if tok.dep_ != "advcl" or tok.head.i == tok.i or tok.i > tok.head.i:
        return False
    if not _is_finite(tok) or _subject(tok) is None or _has_mark(tok):
        return False
    if any(c.tag_ in ("WRB", "WDT", "WP") for c in tok.subtree if c.i < tok.i):
        return False
    first = tok.doc[tok.left_edge.i]
    nxt = tok.doc[first.i + 1] if first.i + 1 < len(tok.doc) else None
    if first.lower_ == "the" and nxt is not None and nxt.tag_ in ("JJR", "RBR"):
        return False  # "The more you read, the more you learn": a correlative
    return not any(c.dep_ in ("aux", "auxpass") and c.i < _subject(tok).i for c in tok.children)


def _is_subordinate(tok) -> bool:
    """A clause opened by a subordinator, or coordinated with one that is
    ("if they will contemplate it ..., and trace it ...")."""
    while True:
        if _has_mark(tok) or (tok.dep_ in _SUBORDINATE_DEPS and not _bare_advcl(tok)):
            return True
        if any(c.tag_ == "WRB" and c.i < tok.i for c in tok.children):
            return True  # "When the debts are done away, ..."
        if tok.dep_ != "conj" or tok.head.i == tok.i:
            return False
        tok = tok.head


def _subtree_ids(tok) -> set[int]:
    return {t.i for t in tok.subtree}


def _splice_at(left, right, comma, lo: int, hi: int) -> bool:
    """True when the clauses headed by ``left`` and ``right`` meet at ``comma``
    and nothing but that comma joins them (token indices within [lo, hi))."""
    doc = comma.doc
    for v in (left, right):
        if not _is_finite(v) or _is_subordinate(v) or _subject(v) is None:
            return False
    if right.head.i == left.i and right.dep_ == "ccomp":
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
        if c.dep_ in ("prep", "advmod", "neg") and c.i < left_subj.i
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
    n_left = sum(1 for i in left_ids if doc[i].is_alpha)
    n_right = sum(1 for i in right_ids if doc[i].is_alpha)
    if n_left < _MIN_CLAUSE_WORDS or n_right < _MIN_CLAUSE_WORDS:
        return False  # "Luncheon concluded, ...", "..., you know."
    for t in doc[min(left.i, right.i) : max(left.i, right.i)]:
        if t.text in (";", ":") or _is_dash(t.text):
            return False  # a stronger mark than the comma joins them
        if t.dep_ in ("cc", "preconj") and t.head.i in (left.i, right.i):
            return False  # and / but / or joins them
    if any(t.text in _QUOTES for t in doc[lo:hi]):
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
_COMMENT_COPULAS = frozenset({"is", "was", "seems", "seemed", "be"})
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
    if subj is None or subj.lower_ != "it":
        return False
    comps = [c for c in inside if c.dep_ not in ("nsubj", "neg", "advmod", "aux")]
    return len(comps) == 1 and comps[0].dep_ == "acomp"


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


def _is_participle_form(verb) -> bool:
    if verb.tag_ != "VBD" or not verb.lower_.endswith(("en", "wn")):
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


def _is_absolute_phrase(left, left_subj, right, subj, hi: int) -> bool:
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
    before = doc[left.left_edge.i : subj.left_edge.i]  # the left clause, up to the comma
    used_left = {t.lower_ for t in before if t.tag_ == "PRP$"}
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


def _round8_not_two_clauses(left, left_subj, left_all, right, subj, comma, hi: int) -> bool:
    doc = comma.doc
    # "Rose knew very well, she was not ...", "I think, he is wrong": a verb
    # of knowing or saying with no object of its own before the comma takes
    # the clause after it as its object.
    if left.lower_ in _MENTAL_VERBS and not any(
        c.dep_ in _VERB_OBJECT_DEPS and c.i in left_all for c in left.children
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
    while k < verb.i and doc[k].pos_ == "ADV" and n_adverbs < _MAX_ADVERBS_BEFORE_VERB:
        k += 1
        n_adverbs += 1
    if k >= len(doc):
        return False
    t = doc[k]
    if t.i == verb.i:
        return verb.tag_ in _FINITE_TAGS
    return t.head.i == verb.i and t.dep_ in ("aux", "auxpass") and t.tag_ in _FINITE_TAGS


#: Most words a fronted time or place phrase of the left clause may have.
_FRONTED_PHRASE_MAX = 4


def _fronted_phrase(doc, lo: int, start: int, verb) -> bool:
    """doc[lo:start] is one short phrase of the left verb's own, a time
    ("Ten minutes later the tent was up", "Last night it rained"): at most
    four words, no verb and no preposition, all inside the verb's adverb or
    bare noun-phrase dependents (answer-key papers, 2026-12-22)."""
    span = [t for t in doc[lo:start] if not t.is_punct]
    if not span or len(span) > _FRONTED_PHRASE_MAX or any(t.text == "," for t in doc[lo:start]):
        return False
    if any(t.pos_ in ("VERB", "AUX") for t in span):
        return False
    # An adverb or a bare noun phrase of time ("Ten minutes later", "Last
    # night"), never a phrase opened by a preposition: "Under a cruel prince
    # they have ..." stays out by the round-9 decision to count only the
    # unmistakable shape (tests/test_habit_rules_fs3_round9.py).
    own = {
        t.i
        for c in verb.children
        if c.dep_ in ("advmod", "npadvmod") and c.i < start
        for t in c.subtree
    }
    if not all(t.i in own for t in span):
        return False
    # "On the particular night I have in mind, we were waiting": a phrase
    # ending in a noun, then a clause whose verb lacks what it needs, is a
    # noun with a clause describing it (a contact relative), not a fronted
    # phrase and a main clause (labelled no, habit_accuracy key).
    if span[-1].pos_ in ("NOUN", "PROPN") and not _clause_complete(verb):
        return False
    # "By the fifteenth the season was in full blast, Opera and theatres were
    # ..., and dates for dances being fixed": a list of clauses closed by
    # ", and" or ", or" (Quirk et al. 1985 13.92), not a splice.
    sent = verb.sent
    return not any(
        t.lower_ in _SERIES_CONJUNCTIONS
        and doc[t.i - 1].text == ","
        and any(  # it joins a clause, not a phrase ("..., or (in the case ...) of its absence")
            c.dep_ == "conj" and c.i > t.i and c.pos_ in ("VERB", "AUX") for c in t.head.children
        )
        for t in sent
        if t.i > verb.i
    )


def _clause_complete(verb) -> bool:
    """The verb has what a main clause needs after it: be, a passive, a
    verb with no object to miss ("it rained" has nothing after the verb at
    all), or an object or complement."""
    if _lemma(verb) == "be" or any(c.dep_ == "auxpass" for c in verb.children):
        return True
    after = [c for c in verb.children if c.i > verb.i and not c.is_punct]
    if not after:
        return True
    return any(
        c.dep_ in ("dobj", "attr", "acomp", "oprd", "ccomp", "xcomp", "dative") for c in after
    )


def _opens_a_clause(doc, lo: int, start: int, verb=None) -> bool:
    """The left clause, starting at ``start``, opens the sentence (``lo``) or
    follows a semicolon or colon, after at most a bracket, one adverb or one
    "and", "but" or "yet" (with its comma), or, with ``verb``, one short time
    phrase of that verb's (``_fronted_phrase``)."""
    if verb is not None and start > lo and _fronted_phrase(doc, lo, start, verb):
        return True
    k = start - 1
    while k >= lo and doc[k].text == ",":
        k -= 1
    if k >= lo and (doc[k].lower_ in _SPLICE_OPENERS or doc[k].pos_ == "ADV"):
        k -= 1
    while k >= lo and doc[k].text in ("(", "["):
        k -= 1
    return k < lo or doc[k].text in (";", ":")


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
    if not _opens_a_clause(doc, lo, left_subj.left_edge.i, left):
        return False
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
    if _series_goes_on(left, right, hi):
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
    if any(t.text in _QUOTES for t in toks):
        return False  # dialogue (``_splice_at`` refuses every comma here too)
    if _run_together(toks):
        return False
    for dep in toks:
        if (dep.dep_ not in _CLAUSE_LINKS and not _bare_advcl(dep)) or dep.head.i == dep.i:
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
    return False


_MAX_SPLICE_TOKENS = 150

# Words that open a sentence, written in capitals inside one right after
# another word ("The President is to be the In most of these particulars"):
# preprocessing removed a long quotation there and joined what was left, so
# the "sentence" is two pieces run together and is not read.
_FUNCTION_POS = frozenset({"ADP", "DET", "PRON", "ADV", "CCONJ", "SCONJ", "AUX", "PART"})


def _run_together(toks) -> bool:
    for prev, t in zip(toks, toks[1:], strict=False):
        if (
            t.text.istitle()
            and t.text != "I"
            and t.pos_ in _FUNCTION_POS
            and prev.is_alpha
            and not prev.text[:1].isupper()
        ):
            return True
    return False


def comma_splice_spans(doc: TextDoc) -> list[Span]:
    """fs3: spans (in ``doc.clean``) of the sentences holding a comma splice."""
    parsed = _parsed_sentences(doc)
    if parsed is None:
        return []
    return [span for _, span, toks in parsed if _sentence_has_splice(toks)]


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
    return tok.pos_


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


def _own_ids(item, items) -> set[int]:
    """The item's own words: its subtree without the later items hanging off
    it, the conjunctions that join them, and punctuation."""
    ids = {t.i for t in item.subtree}
    for other in items:
        if other.i != item.i and other.i in ids:
            ids -= {t.i for t in other.subtree}
    doc = item.doc
    joiners = {c.i for c in item.children if c.dep_ in ("cc", "preconj")}
    if item.i != items[-1].i:
        # A word after the last item cannot belong to an earlier one: a
        # floating "all" or "both" the parse hangs on the first item
        # ("attention and memory and mood all improve", answer-key papers,
        # 2026-12-22) made that item look broken up by the others.
        last = max(t.i for t in items)
        ids = {i for i in ids if i < last}
    return {i for i in ids if not doc[i].is_punct and i not in joiners}


def _series_kind(items, ccs) -> tuple[str, Span] | None:
    """("poly" | "asyndetic", span) or None (an ordinary list, or not a list)."""
    if any(t.pos_ == "NUM" for t in items):
        return None
    family = _word_family(items[0])
    if any(_word_family(t) != family for t in items):
        return None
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
            if found is None:
                continue
            kind, span = found
            (poly if kind == "poly" else asyn).append(span)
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
        "university",  # not "universe" + -ity (answer-key papers, 2026-12-22)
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
    }
)
_PRONOUN_SUBJECTS = frozenset({"i", "we", "you", "they", "he", "she", "it", "who"})
_MODALS = frozenset(
    {"to", "will", "would", "shall", "should", "can", "could", "may", "might", "must"}
    | {"did", "do", "does"}
)

_word_lists: tuple[frozenset[str], frozenset[str]] | bool | None = None  # False: unavailable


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
            out += [t + "be"]  # description -> describe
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
    {"christ", "antichrist", "arrive", "strive", "thrive", "forgive", "prism", "chrism"}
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
        out += [low[:-1], low[:-2]]
    return out


def _is_latinate_v3(low: str) -> bool:
    for form in _uninflected(low):
        m = _LATINATE_V3.search(form)
        if m is None:
            continue
        if form in _NOT_LATINATE:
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
        if (
            _capitalised(word)
            and not _opens_sentence(text, m.start())
            and _name_or_from_name(text, tokens, k, FUNCTION_WORDS)
        ):
            continue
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
#   he/him/his              a singular person noun (``_PERSON_NOUNS``) or name
#                           that is not known to be female (``_FEMALE_NOUNS``)
#   she/her/hers            the same, not known to be male (``_MALE_NOUNS``)
# A name is a proper noun, except one after in/at/from/to/into (a place). A
# noun counts once however often it is repeated (two mentions of "the king"
# are one candidate), and a noun inside a compound counts as its head ("ice
# cream" is one noun, "Ned Roberts" one name). Left out as not referring to an
# earlier noun: reflexives, a dummy "it" ("it is clear that ...", "it seems
# to ...") and the reverent capitalised He/His/Him inside a sentence. It is a
# count of possible antecedents, not a judgment that a reader would be
# confused. Without spaCy nothing is counted (the "nothing to measure" 0.5).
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
    dad daddy papa grandpa grandson stepfather stepbrother stepson boyfriend
    """.split()
)
_FEMALE_NOUNS = frozenset(
    """
    woman girl queen mother sister daughter wife lady princess aunt niece madam
    nun empress duchess countess grandmother bride widow mistress maid maiden
    actress heroine
    mom mommy mum mummy mama grandma granny granddaughter stepmother stepsister
    stepdaughter girlfriend
    """.split()
)
# The words a school-age writer uses for family and school (mom, grandpa,
# classmate, coach) were added on 2026-12-23: without them "Mom said it was
# the loudest storm" read Mom as a thing "it" could point back to
# (answer-key papers).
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
        kid toddler classmate teammate roommate coach principal nurse player
        sibling grandparent babysitter
        """.split()
    )
    | _MALE_NOUNS
    | _FEMALE_NOUNS
)
_PLACE_PREPOSITIONS = frozenset({"in", "at", "from", "to", "into"})
_BE_FORMS = frozenset({"is", "was", "be", "been", "being", "'s", "\u2019s"})
_DUMMY_IT_HEADS = frozenset({"be", "seem", "appear", "follow", "happen", "remain", "matter"})
_MIN_AMBIGUOUS_NOUNS = 2


def _noun_kind(tok) -> tuple[str, str] | None:
    """(number "sg" | "pl", noun lemma) of a noun that can stand as an
    antecedent, else None. A compound part is its head's, so it is skipped."""
    if tok.pos_ not in ("NOUN", "PROPN") or not tok.is_alpha or tok.dep_ == "compound":
        return None
    if tok.tag_ in ("NNS", "NNPS"):
        return "pl", tok.lower_
    if tok.tag_ in ("NN", "NNP"):
        return "sg", tok.lower_
    return None


def _is_name(tok) -> bool:
    """A proper noun that may be a person (not a place after in/at/from ...)."""
    if tok.pos_ != "PROPN":
        return False
    return not (tok.dep_ == "pobj" and tok.head.lower_ in _PLACE_PREPOSITIONS)


def _agrees(tok, number: str, low: str, kind: str) -> bool:
    if kind == "pl":
        return number == "pl"
    if number != "sg":
        return False
    if kind == "n":
        return tok.pos_ == "NOUN" and low not in _PERSON_NOUNS
    person = low in _PERSON_NOUNS or _is_name(tok)
    if kind == "m":
        return person and low not in _FEMALE_NOUNS
    return person and low not in _MALE_NOUNS


def _is_dummy_it(tok) -> bool:
    """A dummy "it" with nothing to point back to: "it is clear that", "it seems to"."""
    if tok.dep_ == "expl":
        return True
    if tok.dep_ not in ("nsubj", "nsubjpass"):
        return False
    head = tok.head
    if head.pos_ not in ("AUX", "VERB"):
        return False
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
                if nk is not None and _agrees(cand, nk[0], nk[1], kind):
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
# The 2026-12-07 whole-paper review found the shared syllable and stress rule
# (vowel groups as syllables, stress on the second-to-last, every one-syllable
# word stressed) wrong on 54% of 65 common words, so every rhythm habit built on
# it measured word length rather than stress. No pronouncing dictionary ships,
# so the fs3 rules below are still spelling rules, written from the textbook
# accounts: syllables from vowel groups with the usual silent-e, -ed and -es
# repairs (y a vowel after a consonant); stress from the word's suffix class
# (Fudge 1984, English Word-Stress; Chomsky & Halle 1968), two-syllable verbs
# with a Latinate prefix on the second syllable and other two-syllable words on
# the first; and every function word unstressed, since function words are not
# stressed in running speech (Selkirk 1984, Phonology and Syntax, 7.2). They
# are used only when ``feature_flags.text_v3()`` is on.

_V3_VOWELS = "aeiouy"

# Frequent words the spelling rule gets wrong (syllable count).
_SYLLABLE_EXCEPTIONS = {
    "everything": 3,
    "everyone": 3,
    "everybody": 4,
    "business": 2,
    "evening": 2,
    "different": 3,
    "interest": 2,
    "interesting": 3,
    "family": 3,
    "people": 2,
    "idea": 3,
    "ideas": 3,
    "area": 3,
    "areas": 3,
    "real": 1,
    "really": 2,
    "create": 2,
    "created": 3,
    "creates": 2,
    "creation": 3,
    "creature": 2,
    "creatures": 2,
    "theory": 3,
    "being": 2,
    "beings": 2,
    "doing": 2,
    "going": 2,
    "quiet": 2,
    "science": 2,
    "society": 4,
    "variety": 4,
    "anxiety": 4,
    "piety": 3,
    "diet": 2,
    "poem": 2,
    "poet": 2,
    "poetry": 3,
    "poems": 2,
    "hour": 2,
    "hours": 2,
    "our": 2,
    "ours": 2,
    "several": 2,
    "interests": 2,
    "eye": 1,
    "eyes": 1,
    "parliament": 3,
    "sovereign": 2,
    "naked": 2,
    "wicked": 2,
    "sacred": 2,
    "beloved": 3,
    "prayer": 1,
    "prayers": 1,
    "rhythm": 2,
    "rhythms": 2,
    "chocolate": 2,
    "camera": 3,
    "general": 3,
    "naturally": 4,
    "usually": 4,
    "actually": 4,
    "lion": 2,
    "violence": 3,
    "violent": 3,
    "whole": 1,
    "whose": 1,
    "somewhere": 2,
    "someone": 2,
    "something": 2,
    "sometimes": 2,
    "themselves": 2,
    "therefore": 2,
    "wherever": 3,
    "whatever": 3,
    "however": 3,
    "forever": 3,
    "jesus": 2,
    "israel": 3,
    "europe": 2,
    "fiery": 3,
    "spirit": 2,
    "spirits": 2,
    "spiritual": 4,
    "heaven": 2,
    "heavenly": 3,
    "even": 2,
    "given": 2,
    "seven": 2,
    "eleven": 3,
    "naive": 2,
    "cooperate": 4,
    "cooperation": 5,
    "coordinate": 4,
    "preeminent": 4,
    "reality": 4,
    "realize": 3,
    "realized": 3,
    "theology": 4,
    "theological": 5,
    "theologian": 4,
    "theologians": 4,
}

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
    """Spoken syllables in one word, by spelling (fs3). 0 for no letters."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if w in _SYLLABLE_EXCEPTIONS:
        return _SYLLABLE_EXCEPTIONS[w]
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


# Closed-class words: never stressed in running speech (Selkirk 1984), so all
# their syllables count as unstressed.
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
    not n't 's 'd 'll 're 've 'm there here also too very just only even
    """.split()
)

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
# Frequent words the rules above get wrong: index of the stressed syllable.
_STRESS_EXCEPTIONS: dict[str, int] = {
    **dict.fromkeys(
        """
        able after any army answer even ever every enter empty engine envy early
        easy evil equal other office open only order over often always also
        almost anger angel agent apple absence access region record rescue
        relative reference devil decent desert deity present presence precious
        premise preface recent rather better beauty beautiful decade eminent
        emphasis empire energy enemy entry england english necessary military
        temporary ordinary legislative legislature criticism character actual
        actually usually consequence excellent confidence evidence influence
        instrument president providence interest interesting subject object
        progress process context concept contract conflict content conduct
        instance instant district distance index sometimes something someone
        anything nothing everything
        """.split(),
        0,
    ),
    **dict.fromkeys(
        """
        indeed enough instead perhaps already together idea extent distinct
        advice direct united unite until unless himself herself itself myself
        yourself themselves however whatever important importance existence
        appearance internal external establish established consider considered
        remember deliver discover confederacy mankind
        """.split(),
        1,
    ),
    **dict.fromkeys(
        """
        understand understood understanding afternoon ourselves independent
        individual fundamental constitution constitutions
        """.split(),
        2,
    ),
    **dict.fromkeys(
        """
        consideration considerations
        """.split(),
        3,
    ),
}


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
    """One primary stress per content word, by suffix class, syllable weight
    and word class (fs3). ``pos`` is the spaCy coarse tag when there is a
    parse."""
    w = re.sub(r"[^a-z]", "", word.lower())
    n = _syllables_v3(w)
    if n <= 1:
        return [1] * n
    if w in _STRESS_EXCEPTIONS:
        back = n - min(_STRESS_EXCEPTIONS[w], n - 1)
        return [1 if i == n - back else 0 for i in range(n)]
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
    low = word.lower().replace("’", "'")
    if low in _FUNCTION_WORDS_V3 or pos in ("DET", "ADP", "PRON", "AUX", "CCONJ", "SCONJ", "PART"):
        return [0] * n
    return _lexical_stress_v3(low, pos)


def rhythm_sentences(doc: TextDoc) -> list[list[tuple[str, str | None]]]:
    """fs3: each of the engine's sentences as (word, spaCy coarse tag) pairs,
    words only. The tag is None without spaCy (no word-class rules then)."""
    parsed = _parsed_sentences(doc)
    if parsed is not None and len(parsed) == len(doc.sentences):
        out = []
        for _, _, toks in parsed:
            words = []
            for t in toks:
                if t.is_punct or t.is_space or not re.search(r"[A-Za-z]", t.text):
                    continue
                words.append((t.text, t.pos_))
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
    0.5 under 3 sentences."""
    types = Counter(t for s in rhythm_sentences(doc) if (t := sentence_ending_type_v3(s)))
    if sum(types.values()) < 3:
        return 0.5
    return float(np.clip(1.0 - _shannon_entropy(types) / math.log2(len(_ENDING_TYPES)), 0.0, 1.0))


_CLOSE_SYLLABLES = 4


def _clausula_shape_preference_v3(doc: TextDoc) -> float:
    """fs3: how heavy sentence endings are: the share of stressed syllables
    among each sentence's last four syllables, averaged over sentences (the
    classical contrast of heavy and light cadences, Cicero, Orator 212-218,
    read as stress density). 0.5 under 2 sentences of four syllables."""
    shares = []
    for s in rhythm_sentences(doc):
        st = sentence_stress_v3(s)
        if len(st) >= _CLOSE_SYLLABLES:
            shares.append(sum(st[-_CLOSE_SYLLABLES:]) / _CLOSE_SYLLABLES)
    if len(shares) < 2:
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
    para_of = _paragraph_of_sentence(doc)
    sents = rhythm_sentences(doc)
    if para_of is None:
        return 0.5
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
    densities = [sum(g) / len(g) for g in groups if g]
    if len(densities) < _FLATNESS_MIN_PARAGRAPHS:
        return 0.5
    arr = np.array(densities, dtype=float)
    cv = float(arr.std() / arr.mean()) if arr.mean() > 0 else 0.0
    return float(np.clip(1.0 - cv / _FLATNESS_CV_SCALE, 0.0, 1.0))


# Long vowel sounds (fs3). A long vowel is one of the tense vowels and
# diphthongs of "fleece, face, price, goat, goose, mouth, choice" (the
# phonics "long" vowels plus /aʊ/ and /ɔɪ/; Wells 1982, Accents of English,
# lexical sets). Without a pronouncing dictionary they are read from spelling
# by the phonics rules (Moats 2010, Speech to Print, ch. 4): a vowel team that
# spells a long vowel, a silent-e pattern, an open syllable at the end of a word
# or before a single consonant when stressed, final -y after a consonant, and
# i/o before -nd, -ld, -st. The denominator is every spoken vowel (the fs3
# syllable count), so both counts are in the same unit.
_LONG_TEAM_RE = re.compile(
    r"igh|eigh|ai(?!r)|ay|ee(?!r)|ea(?!d|lth|th|ther|sur|ven|vy|ant|r)|oa(?!r)|oe(?!s$)|ow|ue(?=$|s$|d$|ly)"
    r"|ew|ui(?=t)|oi|oy|ey|ei(?!r)|eu|ie(?![nr]d|r)|oo(?![kd]|t$|r)|^h?our|ou(?!ld|gh|r|ch|ntr|bl|ng|s$)"
)
_LONG_WORDS = frozenset(
    "i a eye be he me we she the go no so to do who you my by why buy fly try "
    "though through although".split()
)
_SHORT_WORDS = frozenset(
    "the a of was what to do two once one done gone come some none love above dove "
    "have give live are were there where been said says again against "
    "does great break steak friend people women busy minute".split()
)


def long_vowels_v3(word: str) -> tuple[int, int]:
    """fs3: (long vowel sounds, all vowel sounds) in one word, by spelling."""
    w = re.sub(r"[^a-z]", "", word.lower())
    n = _syllables_v3(w)
    if n == 0:
        return 0, 0
    if w in _SHORT_WORDS:
        k = 1 if w in ("great", "break", "steak", "people", "two", "do", "to") else 0
        return min(k, n), n
    if w in _LONG_WORDS:
        return (0 if w in ("the", "a") else 1), n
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
        for w, _ in s:
            k, n = long_vowels_v3(w)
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
_PAUSE_V3 = re.compile(r"(?<!\d),|,(?!\d)|[;:\u2014\u2013\u2026()\[\]]|--|\s-\s|\.{3}")
_BREATH_MIN_GROUPS = 5


def breath_groups_v3(doc: TextDoc) -> list[int]:
    """fs3: words in each pause-to-pause stretch, in order."""
    out = []
    for sent in doc.sentences:
        for piece in _PAUSE_V3.split(sent):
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


def _arc_resolution_score_v3(doc: TextDoc) -> float:
    """fs3: whether sentences get shorter at the end: r = the last quarter's
    mean words per sentence ÷ the MEAN of the first three quarters (v1 divided
    by the longest quarter, so one long middle made any ending look short),
    and the value is 1 − clip(r, 0, 2) / 2: 0.5 when the ending is as long as
    the rest, above 0.5 when it is shorter (0.75 at half as long), 0 at twice
    as long. (With the mean, v1's cap at 1.5× put 12% of dev papers on 0.) 0.5 under 8
    sentences."""
    sents = doc.sentences
    if len(sents) < 8:
        return 0.5
    lengths = [sum(1 for t in _tokenize(s) if re.search(r"[A-Za-z]", t)) for s in sents]
    q = len(lengths) // 4
    head = float(np.mean(lengths[: 3 * q]))
    tail = float(np.mean(lengths[3 * q :]))
    ratio = tail / max(head, 1.0)
    return float(np.clip(1.0 - float(np.clip(ratio, 0.0, 2.0)) / 2.0, 0.0, 1.0))


# Chiasmus (fs3). Chiasmus is two words repeated in reverse order, A … B … B …
# A ("Ask not what your country can do for you; ask what you can do for your
# country"; "We eat to live. We do not live to eat."): Dubremetz & Nivre 2015,
# "Rhetorical Figure Detection: the Case of Chiasmus", whose candidates are
# exactly such lemma repetitions within a short window. The window here is a
# sentence and the sentence after it, at most ``_CHIASMUS_SPAN`` words from the
# first A to the second (the proposed ~15); A and B are different content-word
# lemmas (noun, verb, adjective, adverb; not stop words), and B occurs exactly
# twice between the two A's. Pronouns are not used as B: on the dev papers
# they made most hits plain repetition ("slaves … he … he … slaves"), so the
# pronoun form ("your country … you; you … your country") is missed. Even so
# about half of what this counts on the dev papers is repetition rather than a
# deliberate figure (Dubremetz & Nivre likewise found raw candidates mostly
# false and rank them). v1 compared only word-class tags across a sentence
# boundary, never words, and found 0 on 96% of papers.
_CHIASMUS_SPAN = 15
_CHIASMUS_POS = frozenset({"NOUN", "PROPN", "VERB", "ADJ", "ADV"})


def _lemma(tok) -> str:
    try:
        from .spacy_model import shared_nlp

        lemmas = shared_nlp().get_pipe("lemmatizer").rule_lemmatize(tok)
        return (lemmas[0] if lemmas else tok.lower_).lower()
    except Exception:  # no lemmatizer: the word itself
        return tok.lower_


def _chiasmus_items(toks) -> list[tuple[int, str]]:
    """(word position, lemma) of the words a chiasmus can repeat."""
    out = []
    k = 0
    for t in toks:
        if not t.is_alpha:
            continue
        k += 1
        if t.pos_ in _CHIASMUS_POS and not t.is_stop and len(t.lower_) >= 3:
            out.append((k, _lemma(t)))
    return out


def _has_chiasmus(items: list[tuple[int, str]]) -> bool:
    """A … B … B … A: for each A, its NEXT repetition closes the figure, and
    some other word must occur twice in between."""
    for a in range(len(items)):
        pa, la = items[a]
        for d in range(a + 1, len(items)):
            pd, ld = items[d]
            if pd - pa > _CHIASMUS_SPAN:
                break
            if ld != la:
                continue
            inner = [lem for _, lem in items[a + 1 : d]]
            counts = Counter(inner)
            if any(c == 2 for c in counts.values()):
                return True  # a B said exactly twice (not "grace, grace, grace")
            break  # only the next A closes the figure
    return False


def chiasmus_spans(doc: TextDoc) -> list[Span]:
    """fs3: spans (in ``doc.clean``) of each sentence that opens a chiasmus,
    alone or with the sentence after it."""
    parsed = _parsed_sentences(doc)
    if parsed is None:
        return []
    out: list[Span] = []
    for j, (_, (a, b), toks) in enumerate(parsed):
        items = _chiasmus_items(toks)
        if _has_chiasmus(items):
            out.append((a, b))
            continue
        if j + 1 < len(parsed):
            _, (_, b2), toks2 = parsed[j + 1]
            n1 = sum(1 for t in toks if t.is_alpha)
            items2 = [(k + n1, lem) for k, lem in _chiasmus_items(toks2)]
            both = items + items2
            if _has_chiasmus(both) and not _has_chiasmus(items2):
                # The figure must use both sentences: an A from the first.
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
# Comprehensive Grammar, 5.52; Biber et al. 1999, 4.4. So the rate is, of the
# paper's singular count nouns (tag NN) heading a noun phrase in any position
# (subject, object, after a preposition), the share with no determiner,
# possessive, number or quantifier. Left out because they are correct bare:
# plural, proper and mass nouns (``_MASS_NOUNS`` and abstract nouns by
# suffix, ``_ABSTRACT_SUFFIXES``), a noun modifying another noun ("ice cream"), the second
# of two joined nouns when the first has one ("the cat and dog"), fixed phrases
# ("at night", "in fact", "by car", ``_BARE_PHRASES``), "day by day" pairs,
# role nouns after "as" ("as president") and nouns after "kind/sort/type of".
# v1 looked at the first 4,000 characters only but divided by the whole
# paper's word count, so a longer paper read lower for the same writing.
_MASS_NOUNS = frozenset(
    """
    information advice knowledge research evidence work money time water air
    food education health society history nature life love music art science
    language english literature culture power freedom liberty justice truth
    faith grace god christ man mankind humanity religion philosophy theology
    government politics law equipment furniture news homework progress
    experience understanding behavior behaviour communication access attention
    importance development support data trade commerce peace war property
    labor labour slavery commerce wealth poverty heaven hell sin death birth
    salvation redemption righteousness worship prayer scripture creation
    nature reason virtue vice glory honor honour shame fear joy hope charity
    mercy wisdom courage strength weakness authority safety security
    independence violence order nature conduct revenue taxation commerce
    advice traffic weather fun luck stuff help harm damage protection
    ground land room space light darkness fire blood flesh bread wine
    gold silver iron paper wood stone grass rain snow ice sand dust smoke cream
    school church college home bed night day morning evening noon dinner
    breakfast lunch supper town class office court sea prison hospital
    conclusion contrast addition fact general particular course order case
    sight hand foot purpose part turn mind heart person name place view
    principle practice theory doctrine opinion respect regard consequence
    interest benefit advantage influence character spirit
    """.split()
)
_BARE_PHRASES = frozenset(
    tuple(phrase.split())
    for phrase in """
    at night, in bed, by car, by bus, by train, by hand, in conclusion, in fact, on
    time, at home, in order, of course, in general, at school, to school, at church,
    to church, at work, to work, in turn, in place, in part, in effect, in question,
    at length, by way, in case, in front, on purpose, in common, in mind, at heart,
    in person, by name, on foot, at war, at sea, at hand, on account, in particular,
    in short, in return, on behalf, in view, in charge, on board, at stake, in
    touch, for example, for instance, in addition, in contrast, in comparison, by
    contrast, at first, in response, with respect, in regard
    """.split(",")
)
# Nouns derived with these suffixes are abstract and used without an article
# as often as with one ("for cruelty and intemperance", "with prudence").
_ABSTRACT_SUFFIXES = tuple(
    "ness ism ship hood ing ity ety ence ance tion sion ment ure dom cy th ude age ery ry ice "
    "lty".split()
)
_ARTICLE_DEPS = frozenset({"det", "poss", "nummod", "predet", "nmod:poss"})
_ARTICLE_TAGS = frozenset({"PRP$", "WP$", "CD", "DT", "PDT", "WDT"})
_PRE_ARTICLE = frozenset({"such", "what", "many", "quite", "rather"})
_KIND_NOUNS = frozenset({"kind", "sort", "type", "manner", "form", "lack", "sense"})


def _has_determiner(tok) -> bool:
    return any(c.dep_ in _ARTICLE_DEPS or c.tag_ in _ARTICLE_TAGS for c in tok.children)


def article_noun_sites(doc: TextDoc) -> tuple[list[Span], int]:
    """fs3: (spans in ``doc.clean`` of bare singular count nouns, how many
    singular count nouns could have carried an article)."""
    sp = doc.spacy_doc
    if sp is None:
        return [], 0
    bare: list[Span] = []
    eligible = 0
    for t in sp:
        if t.tag_ != "NN" or not t.is_alpha or t.dep_ in ("compound", "npadvmod", "nmod", "ROOT"):
            continue  # (a noun as the root is a heading or a misparsed verb)
        low = t.lower_
        if low in _MASS_NOUNS or low.endswith(_ABSTRACT_SUFFIXES):
            continue
        if t.i > 0 and t.text[:1].isupper() and not t.is_sent_start:
            continue  # a capitalised name the tagger read as a noun
        head = t.head
        if t.dep_ == "pobj" and (head.lower_, low) in _BARE_PHRASES:
            continue
        if t.dep_ == "pobj" and head.lower_ == "as":
            continue  # "as president"
        if t.dep_ == "pobj" and head.head.lower_ in _KIND_NOUNS:
            continue  # "a kind of person"
        if t.dep_ == "pobj" and head.head.lower_ == low:
            continue  # "day by day", "step by step"
        eligible += 1
        if _has_determiner(t):
            continue
        if t.dep_ == "conj" and (_has_determiner(t.head) or t.head.tag_ in ("NNS", "NNPS")):
            continue  # "the cat and dog", "screens and stress"
        if any(c.lower_ in _PRE_ARTICLE and c.i < t.i for c in t.subtree):
            continue  # "such a man" (det on "such"), "many a time"
        bare.append((t.idx, t.idx + len(t.text)))
    return bare, eligible


_ARTICLE_MIN_NOUNS = 10


def _article_omission_rate_v3(doc: TextDoc) -> float:
    """fs3: share of singular count nouns with no article or other
    determiner, over the whole paper. 0.0 (v1's value for a text too short
    to read) under 10 such nouns, about 200 words of prose."""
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
