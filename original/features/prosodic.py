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


def _error_topology_consistency(doc: TextDoc) -> float:
    """Positional consistency of comma-splice errors across paragraphs.

    Measures the entropy of splice positions within their paragraphs.
    A writer who always puts splices at paragraph midpoints has LOW entropy
    → high consistency (near 1.0).  Random placement → near 0.0.
    """
    positions: Counter = Counter()  # "early"/"mid"/"late"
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
    the chances this text gave the rate to be measured.
    """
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
    if _ff.text_v3():  # FEATURE_SET=3: not measured (see pronoun_ambiguity_spans)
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


def _is_subordinate(tok) -> bool:
    """A clause opened by a subordinator, or coordinated with one that is
    ("if they will contemplate it ..., and trace it ...")."""
    while True:
        if _has_mark(tok) or tok.dep_ in _SUBORDINATE_DEPS:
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
    for head in (left, right):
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
    return False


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
        if dep.dep_ not in _CLAUSE_LINKS or dep.head.i == dep.i:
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
        if _splice_at(left, right, doc[c], lo, hi):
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
    start = doc[min(owns[0])]
    end = doc[max(owns[-1])]
    if any(t.text in ("(", ")", ";", ":") or _is_dash(t.text) for t in doc[start.i : end.i + 1]):
        return None
    return kind, (start.idx, end.idx + len(end.text))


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


def latinate_spans(doc: TextDoc) -> list[Span]:
    """fs3: spans of the content words with a Latinate suffix, over ``doc.clean``
    (the words ``TextDoc.words`` holds; the share's denominator is unchanged)."""
    from ..constants import FUNCTION_WORDS

    out: list[Span] = []
    for m in _text_rules._TOKEN.finditer(doc.clean):
        word = _text_rules.straight(m.group(0))
        low = word.lower()
        if (
            _text_rules.is_word(word)
            and low not in FUNCTION_WORDS
            and len(low) >= 3
            and _is_latinate_v3(low)
        ):
            out.append(m.span())
    return out


# ── Unclear pronouns (fs3): not measured ────────────────────────────────────
# A pronoun is ambiguous when two earlier nouns could both be its antecedent,
# both agreeing with it in number and gender (Quirk et al. 1985, 6.17 and
# 12.8; Hacker, A Writer's Reference, G3-a: "Tom told Sam that he was late").
# The old rule flagged a sentence whenever the two sentences before it held
# four capitalised words or "the/a + word"; the 2026-12-07 labels found none
# of its places unclear (clear referents, a dummy "it is said", or no
# pronoun at all). A conservative replacement was built and read on the dev
# papers: flag he/him/his or she/her/hers only where a verb before it has
# two people of that gender attached (its subject and an object or a person
# after to/with/by/from/for: the textbook case), with "it", "they",
# reflexives and the reverent He/His left out, and an object "him"/"her"
# never taken for its own clause's subject. It flagged 30 sentences in 619
# dev papers and about 3 of them were unclear to a reader: who a pronoun
# means is settled by meaning ("Louis hated the Cardinal; but his support of
# that minister ..."), by names whose gender a parser cannot see ("Esther
# was courted by Ned Roberts, and he ..."), or by places parsed as people,
# none of which a word-and-parse rule can read. No rule tried came near the
# 90% bar, so under FEATURE_SET=3 this habit is not measured: no sentence is
# judged, the value is the "nothing to measure" 0.5, and the staff page
# shows no places.


def pronoun_ambiguity_spans(doc: TextDoc) -> list[Span]:
    """fs3: the unclear-pronoun habit marks nothing (see above)."""
    return []
