"""
features/tier7.py — Tier 7: AI Detection Markers

Six features targeting the statistical signatures of LLM-generated text.
Function word distributions, lexical diversity patterns, and positional
variance behave differently in AI text vs. human text — even when the
AI is prompted to "write like" a specific person.

No new dependencies beyond a precomputed word-frequency table.
"""

import bisect
import json
import math
import os
import re
from collections import Counter

from ..constants import FUNCTION_WORDS, HEDGE_WORDS
from . import feature_flags as _ff
from . import text_rules as _text_rules
from .tier1 import TextDoc, _tokenize

# ── Word frequency table (lazy-loaded) ──────────────────────────────────────

_WORD_FREQS: dict[str, float] = {}
_FREQ_LOADED = False
_FREQ_FLOOR = -15.0  # log2 frequency floor for unknown words


def _load_word_freqs():
    """Load precomputed word frequency table (log2 frequencies)."""
    global _WORD_FREQS, _FREQ_LOADED
    if _FREQ_LOADED:
        return
    freq_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "data", "word_frequencies.json"
    )
    try:
        with open(freq_path) as f:
            raw = json.load(f)
        # Convert raw counts to log2 probabilities
        total = sum(raw.values())
        if total > 0:
            _WORD_FREQS = {w: math.log2(c / total) for w, c in raw.items()}
    except (FileNotFoundError, json.JSONDecodeError):
        pass  # graceful degradation — perplexity_proxy will use fallback
    _FREQ_LOADED = True


# ── FEATURE_SET=3 helpers ────────────────────────────────────────────────────


def _v3_lemma_map(doc: TextDoc) -> dict[str, str]:
    """Lower-cased word -> its dictionary form ("argued" -> "argue"), from the
    rule lemmatizer of the shared spaCy model applied to the parse the TextDoc
    already holds (``doc.spacy_doc``), so no second parse is made. The first
    reading of each spelling wins. Empty when spaCy is unavailable: callers
    then use the word itself."""
    cached = getattr(doc, "_tier7_lemmas", None)
    if cached is not None:
        return cached
    out: dict[str, str] = {}
    parsed = doc.spacy_doc
    if parsed is not None:
        try:
            from .spacy_model import shared_nlp

            lemmatizer = shared_nlp().get_pipe("lemmatizer")
            for tok in parsed:
                if tok.is_alpha and tok.lower_ not in out:
                    forms = lemmatizer.rule_lemmatize(tok)
                    out[tok.lower_] = forms[0].lower() if forms else tok.lower_
        except (ImportError, OSError, KeyError, ValueError):  # pragma: no cover - no lemmatizer
            out = {}
    doc._tier7_lemmas = out
    return out


def _v3_sentence_lengths(doc: TextDoc) -> list[int]:
    """Words per sentence (numbers and punctuation left out), sentences with
    no word dropped, and those a removed quotation cut."""
    lengths = [
        sum(1 for t in _text_rules.tokenize(s) if _text_rules.is_word(t))
        for s in doc.whole_sentences
    ]
    return [n for n in lengths if n]


_V3_WORD = re.compile(r"\b\w+(?:['\u2019]\w+)?\b")
#: Blocks shorter than this are headings or numerals ("IV."), not
#: paragraphs whose vocabulary carries over (FEATURE_SET=3). One-sentence
#: paragraphs are real paragraphs and are kept.
V3_MIN_PARAGRAPH_WORDS = 5
#: Words that carry no topic but are missing from ``constants.FUNCTION_WORDS``
#: (quantifiers, negation, common adverbs). Left out, with the function
#: words, of the content words the FEATURE_SET=3 vocabulary habits compare.
V3_EXTRA_STOP = frozenset(
    "not all any more most less many much such some very also only even just then here "
    "every each own same other few no still now too well one none both either neither "
    "another upon unto thus therefore hence why".split()
)


#: The short half of a contraction ("it's", "we'll", "they've").
_V3_CLITIC = re.compile(r"(?:n't|'(?:s|re|ve|ll|d|m))$")
_V3_NEGATED = {"won't": "will", "can't": "can", "shan't": "shall", "ain't": "am"}


def _v3_content(word: str, min_len: int) -> bool:
    if "'" in word:
        # "didn't" and "it's" are "did" and "it" with a tail, not topic words.
        base = _V3_NEGATED.get(word) or _V3_CLITIC.sub("", word)
        if base in FUNCTION_WORDS or base in V3_EXTRA_STOP or word.endswith("n't"):
            return False
    return len(word) >= min_len and word not in FUNCTION_WORDS and word not in V3_EXTRA_STOP


#: Hedge clustering: hedges are counted in consecutive windows of this many words.
V3_HEDGE_WINDOW_WORDS = 100
#: Fewest hedges, and fewest windows, the clustering reading is made from.
V3_MIN_HEDGES = 5
V3_MIN_HEDGE_WINDOWS = 3
#: Fewest repeated content words the repetition-spacing reading is made from.
V3_MIN_REPEATED_WORDS = 5
#: Vocabulary introduction and repetition spacing are read on consecutive
#: pieces of this many words and averaged (FEATURE_SET=3): both grow with
#: the amount of text they are read on (r 0.39 and 0.37 with log paper
#: length on 432 papers, 2026-12-10), so a 300-word paper and a 1,200-word
#: one by the same writer read differently by length alone. A last piece
#: shorter than this is dropped.
V3_WINDOW_WORDS = 250
#: With no full piece, a paper of more than this many words is read whole;
#: a shorter one is not read at all.
V3_MIN_WHOLE_WORDS = 100


def _v3_windows(words: list[str]) -> list[list[str]]:
    """Consecutive pieces of ``V3_WINDOW_WORDS`` words (a shorter last piece
    dropped); the whole text when it has no full piece but more than
    ``V3_MIN_WHOLE_WORDS`` words; otherwise none."""
    n = len(words)
    if n >= V3_WINDOW_WORDS:
        return [
            words[i : i + V3_WINDOW_WORDS]
            for i in range(0, n - V3_WINDOW_WORDS + 1, V3_WINDOW_WORDS)
        ]
    if n > V3_MIN_WHOLE_WORDS:
        return [words]
    return []


# ── Helpers ──────────────────────────────────────────────────────────────────


def _gini_coefficient(values: list[float]) -> float:
    """Compute Gini coefficient for a list of non-negative values."""
    if not values or len(values) < 2:
        return 0.0
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    total = sum(sorted_vals)
    if total == 0:
        return 0.0
    cumulative = 0.0
    gini_sum = 0.0
    for i, v in enumerate(sorted_vals):
        cumulative += v
        gini_sum += (2 * (i + 1) - n - 1) * v
    return gini_sum / (n * total)


# ── Tier 7 feature extractors ───────────────────────────────────────────────


def burstiness(doc: TextDoc) -> float:
    """
    Variance-to-mean ratio of sentence lengths (index of dispersion).

    Human writing is bursty (short punchy sentences mixed with long complex ones);
    LLM text tends toward uniform sentence length.
    High = bursty (human-like). Low = uniform (LLM-like).

    FEATURE_SET=3: the coefficient of variation (standard deviation / mean)
    of words per sentence, which does not change when every sentence grows
    by the same factor, so it measures how mixed the lengths are and not how
    long they are (variance / mean rose with the average length). Fewer than
    3 sentences: the neutral 1.0, as before.
    """
    if _ff.text_v3():
        lengths = _v3_sentence_lengths(doc)
        if len(lengths) < 3:
            return 1.0
        mean = sum(lengths) / len(lengths)
        sd = math.sqrt(sum((n - mean) ** 2 for n in lengths) / len(lengths))
        return sd / mean
    if len(doc.sentences) < 3:
        return 1.0  # neutral for very short texts

    lengths = [len(_tokenize(s)) for s in doc.sentences]
    mean = sum(lengths) / len(lengths)
    if mean == 0:
        return 0.0
    variance = sum((l - mean) ** 2 for l in lengths) / len(lengths)
    return variance / mean


def frequency_exposure(doc: TextDoc) -> int:
    _load_word_freqs()
    return doc.word_count if _WORD_FREQS else 0


def perplexity_proxy(doc: TextDoc) -> float:
    """
    Average negative log-frequency of word choices.

    Uses a precomputed word frequency table. Low value = very predictable
    word choices (more LLM-like). High value = surprising word choices
    (more human-like).

    Returns the mean negative log2 probability (higher = more surprising).
    """
    _load_word_freqs()
    if not doc.lower_words:
        return 0.0

    if not _WORD_FREQS:
        if _ff.text_v3():
            return 0.0  # masked by frequency_exposure, never switch methods
        # Fallback: use hapax-based estimate when no frequency table available
        freq = Counter(doc.lower_words)
        total = len(doc.lower_words)
        log_probs = [math.log2(freq[w] / total) for w in doc.lower_words]
        return -sum(log_probs) / len(log_probs)

    log_probs = []
    for w in doc.lower_words:
        log_p = _WORD_FREQS.get(w, _FREQ_FLOOR)
        log_probs.append(log_p)

    return -sum(log_probs) / len(log_probs)


def repetition_gap_entropy(doc: TextDoc) -> float:
    """
    Entropy of gap distances between repeated content words.

    For repeated content words, measure the distances (in words) between
    successive occurrences, then compute the entropy of those gaps.

    Humans repeat words in clustered, topic-driven bursts (lower entropy).
    LLMs space repetitions more uniformly (higher entropy).

    FEATURE_SET=3: whether repeats come in bunches or evenly spaced, measured
    directly and independently of paper length. The paper is read in pieces
    of ``V3_WINDOW_WORDS`` words (``_v3_windows``) and the pieces' values are
    averaged; within a piece, each gap between two uses of
    the same content word (dictionary form, four letters or more, not a
    function word) is divided by that word's average spacing over the paper
    (words in the piece / its uses), the normalised recurrence interval of
    Altmann, Pierrehumbert and Motter (2009); the value is the coefficient of
    variation of all those normalised gaps (Ortuno et al. 2002): about 1 when
    repeats fall at random, above 1 when they come in bunches, below 1 when
    they are evenly spaced. A piece with fewer than 5 repeated words is left
    out; with no piece left: 0.0, as before. (The unbinned entropy counted
    distinct gap sizes, so it mostly grew with length; measured over the
    whole paper the coefficient of variation still did, since longer papers
    hold longer gaps between topics.)
    """
    if _ff.text_v3():
        return _repetition_spacing_v3(doc)
    if not doc.lower_words or len(doc.lower_words) < 20:
        return 0.0

    # Build position lists for repeated content words
    positions: dict[str, list[int]] = {}
    for i, w in enumerate(doc.lower_words):
        if len(w) >= 4 and w not in FUNCTION_WORDS:
            positions.setdefault(w, []).append(i)

    # Compute gaps for words that appear 2+ times
    all_gaps: list[int] = []
    for _word, pos_list in positions.items():
        if len(pos_list) >= 2:
            for i in range(1, len(pos_list)):
                all_gaps.append(pos_list[i] - pos_list[i - 1])

    if not all_gaps:
        return 0.0

    # Bin gaps and compute entropy
    gap_counter = Counter(all_gaps)
    total = len(all_gaps)
    entropy = 0.0
    for count in gap_counter.values():
        # Counter.values() only ever yields counted occurrences (>= 1), so
        # the False arm is unreachable — count can never be <= 0 here.
        if count > 0:  # pragma: no branch
            p = count / total
            entropy -= p * math.log2(p)
    return entropy


def _repetition_positions(words: list[str], lemmas: dict[str, str]) -> dict[str, list[int]]:
    """Positions of each content word (by dictionary form) in ``words``."""
    positions: dict[str, list[int]] = {}
    for i, w in enumerate(words):
        if _v3_content(w, 4):
            positions.setdefault(lemmas.get(w, w), []).append(i)
    return positions


def _repetition_cv(words: list[str], lemmas: dict[str, str]) -> float | None:
    """Coefficient of variation of the normalised gaps in one piece, or None
    with fewer than ``V3_MIN_REPEATED_WORDS`` repeated content words."""
    n = len(words)
    gaps: list[float] = []
    repeated = 0
    for pos_list in _repetition_positions(words, lemmas).values():
        if len(pos_list) >= 2:
            repeated += 1
            scale = len(pos_list) / n
            gaps.extend((b - a) * scale for a, b in zip(pos_list, pos_list[1:], strict=False))
    if repeated < V3_MIN_REPEATED_WORDS:
        return None
    mean = sum(gaps) / len(gaps)
    sd = math.sqrt(sum((g - mean) ** 2 for g in gaps) / len(gaps))
    return sd / mean


def _repetition_windows(doc: TextDoc) -> list[list[str]]:
    """Pieces of the writer's own words. A removed quotation does not end a
    piece: its words are left out and the writer's words run on, so distances
    are counted in the words the writer wrote. (Ending the piece there threw
    away every stretch of 100 words or fewer between two quotations, and all
    of a paper that quotes often.)"""
    text = doc.clean.replace(_text_rules.GAP, " ")
    return _v3_windows(
        [_text_rules.straight(t).lower() for t in _tokenize(text) if _text_rules.is_word(t)]
    )


def _repetition_spacing_v3(doc: TextDoc) -> float:
    lemmas = _v3_lemma_map(doc)
    values = [
        v for v in (_repetition_cv(w, lemmas) for w in _repetition_windows(doc)) if v is not None
    ]
    if not values:
        return 0.0
    return sum(values) / len(values)


def repetition_opportunities(doc: TextDoc) -> int:
    """Content words used at least twice: what ``repetition_gap_entropy``
    reads under FEATURE_SET=3 (it needs ``V3_MIN_REPEATED_WORDS``). Under
    FEATURE_SET=3 that is per piece (``_v3_windows``), so the count is the
    largest over the pieces (0 when there is no piece): it reaches the
    minimum exactly when some piece is read."""
    lemmas = _v3_lemma_map(doc)
    if _ff.text_v3():
        return max(
            (
                sum(1 for p in _repetition_positions(w, lemmas).values() if len(p) >= 2)
                for w in _repetition_windows(doc)
            ),
            default=0,
        )
    seen = Counter(lemmas.get(w, w) for w in doc.lower_words if _v3_content(w, 4))
    return sum(1 for c in seen.values() if c >= 2)


def function_word_profile(doc: TextDoc) -> dict[str, int]:
    """
    Return the top-30 function word frequency profile for comparison.

    This is NOT a scalar feature — it's a profile stored alongside
    the feature vector for divergence computation at scoring time.
    """
    fw_counts = Counter()
    for w in doc.lower_words:
        if w in FUNCTION_WORDS:
            fw_counts[w] += 1
    return dict(fw_counts.most_common(30))


def transition_predictability(doc: TextDoc) -> float:
    """
    How predictable paragraph-to-paragraph topic shifts are.

    Measured by mean cosine similarity of adjacent paragraph bag-of-words vectors.
    LLMs produce more uniform transitions (higher similarity).
    Humans are more variable (lower similarity).

    FEATURE_SET=3: words are put in dictionary form first ("argued" and
    "argues" are one word), and blocks under ``V3_MIN_PARAGRAPH_WORDS`` words
    (headings, numerals such as "IV.") are not paragraphs, so
    a heading no longer splits two paragraphs into two unrelated pairs.
    Lexical cohesion by reiteration (Halliday and Hasan 1976) between
    neighbouring paragraphs. Fewer than two paragraphs: the neutral 0.5.
    """
    if _ff.text_v3():
        return _transition_v3(doc)
    paras = doc.paragraphs
    if len(paras) < 2:
        return 0.5  # neutral for single-paragraph texts

    # Build bag-of-words vectors per paragraph (content words only)
    def _bow(sentences: list[str]) -> Counter:
        words = Counter()
        for sent in sentences:
            for w in _tokenize(sent):
                w_lower = w.lower()
                if len(w_lower) >= 3 and w_lower not in FUNCTION_WORDS:
                    words[w_lower] += 1
        return words

    bows = [_bow(p) for p in paras]

    similarities = []
    for i in range(1, len(bows)):
        a, b = bows[i - 1], bows[i]
        if not a or not b:
            continue
        # Cosine similarity
        shared_keys = set(a.keys()) & set(b.keys())
        dot = sum(a[k] * b[k] for k in shared_keys)
        norm_a = math.sqrt(sum(v * v for v in a.values()))
        norm_b = math.sqrt(sum(v * v for v in b.values()))
        # a and b are non-empty Counters (guaranteed by the `continue` above),
        # so each holds at least one positive count and its norm is always
        # > 0 — the False arm is unreachable.
        if norm_a > 0 and norm_b > 0:  # pragma: no branch
            similarities.append(dot / (norm_a * norm_b))

    if not similarities:
        return 0.5
    return sum(similarities) / len(similarities)


def _v3_paragraph_words(doc: TextDoc) -> list[list[str]]:
    out = []
    for para in doc.paragraphs:
        words = [
            _text_rules.straight(t).lower()
            for sent in para
            for t in _text_rules.tokenize(sent)
            if _text_rules.is_word(t)
        ]
        if len(words) >= V3_MIN_PARAGRAPH_WORDS:
            out.append(words)
    return out


def _transition_bags(doc: TextDoc) -> list[Counter]:
    lemmas = _v3_lemma_map(doc)
    return [
        Counter(lemmas.get(w, w) for w in words if _v3_content(w, 3))
        for words in _v3_paragraph_words(doc)
    ]


def _transition_v3(doc: TextDoc) -> float:
    bows = _transition_bags(doc)
    similarities = []
    for a, b in zip(bows, bows[1:], strict=False):
        if not a or not b:
            continue
        dot = sum(a[k] * b[k] for k in a.keys() & b.keys())
        norm = math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values()))
        similarities.append(dot / norm)
    if not similarities:
        return 0.5
    return sum(similarities) / len(similarities)


def transition_opportunities(doc: TextDoc) -> int:
    """Neighbouring paragraph pairs ``transition_predictability`` compares
    under FEATURE_SET=3, both with content words (0 means it returned its
    neutral 0.5)."""
    bows = _transition_bags(doc)
    return sum(1 for a, b in zip(bows, bows[1:], strict=False) if a and b)


def vocabulary_introduction_rate(doc: TextDoc) -> float:
    """
    Rate at which new unique words appear through the text.

    Divide text into 10 equal segments. Compute cumulative unique word count
    at each boundary. The AUC (normalized) measures how front-loaded vocabulary
    introduction is.

    Humans front-load vocabulary (higher AUC); LLMs introduce new words more
    uniformly through the text (lower AUC).

    FEATURE_SET=3: the same curve, read on each piece of ``V3_WINDOW_WORDS``
    words (``_v3_windows``) and averaged. Over the whole paper the curve
    flattened as papers grew (r 0.39 with log length): a long paper keeps
    bringing in new words long after a short one has ended. No piece (100
    words or fewer): 0.5, as for a too-short text before.
    """
    if _ff.text_v3():
        windows = _v3_windows(doc.lower_words)
        if not windows:
            return 0.5
        return sum(_introduction_auc(w) for w in windows) / len(windows)
    words = doc.lower_words
    if len(words) < 20:
        return 0.5  # insufficient text
    return _introduction_auc(words)


def _introduction_auc(words: list[str]) -> float:
    """Normalised area under the cumulative new-word curve over 10 equal
    segments of ``words`` (at least 10 words)."""
    n_segments = 10
    segment_size = max(1, len(words) // n_segments)

    seen = set()
    cumulative_unique = []
    for seg_idx in range(n_segments):
        start = seg_idx * segment_size
        end = min(start + segment_size, len(words)) if seg_idx < n_segments - 1 else len(words)
        for w in words[start:end]:
            seen.add(w)
        cumulative_unique.append(len(seen))

    # Normalize: total unique = cumulative_unique[-1]
    total_unique = cumulative_unique[-1]
    if total_unique == 0:  # pragma: no cover: unreachable, both callers
        # pass at least 20 words, every segment slice is then non-empty, and
        # `seen` accumulates from every slice, so it can never end up empty.
        return 0.5

    # AUC of the normalized cumulative curve
    # Perfect front-loading: first segment has all unique words → AUC = 1.0
    # Uniform introduction: linear curve → AUC ≈ 0.55
    normalized = [c / total_unique for c in cumulative_unique]
    auc = sum(normalized) / n_segments
    return auc


def _hedge_positions(doc: TextDoc) -> list[float]:
    """Where each hedge sits, as a fraction of the text ([] under 20 words).

    Shared with features/nothing_to_measure.py: fewer than three positions
    means ``filler_hedge_cluster_rate`` returns its 0.0 stand-in.
    """
    if not doc.lower_words or len(doc.lower_words) < 20:
        return []
    total_words = len(doc.lower_words)
    hedge_positions: list[float] = []
    if _ff.lexicon_v2():
        from .lexicon_v2 import hedge_spans

        # Character position, so phrases ("to some extent") count too.
        length = max(len(doc.clean), 1)
        hedge_positions = [a / length for a, _ in hedge_spans(doc)]
    else:
        for i, w in enumerate(doc.lower_words):
            if w in HEDGE_WORDS:
                hedge_positions.append(i / total_words)
    return hedge_positions


def filler_hedge_cluster_rate(doc: TextDoc) -> float:
    """
    Whether hedging language clusters in specific locations (human) or
    distributes uniformly (LLM).

    Measured as Gini coefficient of hedge word positions (as fraction of
    document length).

    High Gini = clustered hedging (human-like).
    Low Gini = uniform hedging (LLM-like).

    FEATURE_SET=3: the paper is cut into windows of
    ``V3_HEDGE_WINDOW_WORDS`` words and the hedges are counted in each. The
    hedges are the ones "Use of hedging words" counts under FEATURE_SET=3
    (``tier3.hedge_spans``), so the two habits never disagree about what a
    hedge is. The index of
    dispersion D = variance / mean of those counts is 1 when hedges fall at
    random, above 1 when they bunch in some windows and below 1 when they are
    spread evenly (Fisher's index of dispersion). Reported as D / (1 + D), so
    the value stays in 0-1: 0.5 random, above 0.5 bunched, below 0.5 even.
    With fewer than ``V3_MIN_HEDGES`` hedges or ``V3_MIN_HEDGE_WINDOWS``
    windows there is nothing to measure: 0.0, as before. (A Gini of 2-5 gaps
    sat near 0.5 for random placement and could not tell the cases apart.)
    """
    if _ff.text_v3():
        return _hedge_dispersion_v3(doc)
    hedge_positions = _hedge_positions(doc)
    if len(hedge_positions) < 3:
        return 0.0  # too few hedges to measure clustering

    # Compute gaps between consecutive hedge positions
    hedge_positions.sort()
    gaps = [hedge_positions[i] - hedge_positions[i - 1] for i in range(1, len(hedge_positions))]

    return _gini_coefficient(gaps)


def _hedge_window_counts(doc: TextDoc) -> list[int] | None:
    """Hedges per window of ``V3_HEDGE_WINDOW_WORDS`` words (the last window
    takes the remainder), or None when there is too little to measure."""
    from .tier3 import hedge_spans

    starts = [m.start() for m in _V3_WORD.finditer(doc.clean)]
    n_windows = len(starts) // V3_HEDGE_WINDOW_WORDS
    spans = hedge_spans(doc)
    if n_windows < V3_MIN_HEDGE_WINDOWS or len(spans) < V3_MIN_HEDGES:
        return None
    counts = [0] * n_windows
    for a, _ in spans:
        word_index = max(0, bisect.bisect_right(starts, a) - 1)
        counts[min(word_index // V3_HEDGE_WINDOW_WORDS, n_windows - 1)] += 1
    return counts


def _hedge_dispersion_v3(doc: TextDoc) -> float:
    counts = _hedge_window_counts(doc)
    if counts is None:
        return 0.0
    mean = sum(counts) / len(counts)
    dispersion = sum((c - mean) ** 2 for c in counts) / len(counts) / mean
    return dispersion / (1.0 + dispersion)


def hedge_opportunities(doc: TextDoc) -> int:
    """Hedges ``filler_hedge_cluster_rate`` reads under FEATURE_SET=3 (it
    needs ``V3_MIN_HEDGES`` and at least ``V3_MIN_HEDGE_WINDOWS`` windows;
    0 is returned when the paper is shorter than that). The hedges are
    ``tier3.hedge_spans``, which is the FEATURE_SET=2 finder unless
    FEATURE_SET=3 is on."""
    from .tier3 import hedge_spans

    if len(_V3_WORD.findall(doc.clean)) // V3_HEDGE_WINDOW_WORDS < V3_MIN_HEDGE_WINDOWS:
        return 0
    return len(hedge_spans(doc))


def burstiness_opportunities(doc: TextDoc) -> int:
    """Sentences ``burstiness`` reads under FEATURE_SET=3 (it needs 3)."""
    return len(_v3_sentence_lengths(doc))


# ── Public extraction function ───────────────────────────────────────────────


def extract_tier7(doc: TextDoc) -> dict[str, float]:
    return {
        "burstiness": burstiness(doc),
        "perplexity_proxy": perplexity_proxy(doc),
        "repetition_gap_entropy": repetition_gap_entropy(doc),
        "transition_predictability": transition_predictability(doc),
        "vocabulary_introduction_rate": vocabulary_introduction_rate(doc),
        "filler_hedge_cluster_rate": filler_hedge_cluster_rate(doc),
    }


def extract_tier7_profiles(doc: TextDoc) -> dict[str, object]:
    """Extract comparison profiles (stored alongside feature_vector)."""
    return {
        "_function_word_profile": function_word_profile(doc),
    }
