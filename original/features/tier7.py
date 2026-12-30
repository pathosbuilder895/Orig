"""
features/tier7.py — Tier 7: AI Detection Markers

Six features targeting the statistical signatures of LLM-generated text.
Function word distributions, lexical diversity patterns, and positional
variance behave differently in AI text vs. human text — even when the
AI is prompted to "write like" a specific person.

No new dependencies beyond a precomputed word-frequency table.
"""

import json
import math
import os
import re
from collections import Counter

import numpy as np

from ..constants import FUNCTION_WORDS, HEDGE_WORDS
from . import feature_flags as _ff
from . import text_rules as _text_rules
from .once import once_per_paper
from .tier1 import STOP_WORDS_V3, TextDoc, _tokenize
from .word_forms import base_forms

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


#: FEATURE_SET=3: the published list ``perplexity_proxy`` reads (None until
#: loaded; empty when the file is missing, and the habit is then unmeasured).
_COMMON_WORDS: frozenset[str] | None = None


def _common_words() -> frozenset[str]:
    """The about 3,000 most used words of English (``data/common_words_en_v1.json``:
    wordfreq 3.1.1, every word used at least about 32 times per million words)."""
    global _COMMON_WORDS
    if _COMMON_WORDS is None:
        path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "data", "common_words_en_v1.json"
        )
        try:
            with open(path, encoding="utf-8") as f:
                _COMMON_WORDS = frozenset(json.load(f)["words"])
        except (OSError, ValueError, KeyError):
            _COMMON_WORDS = frozenset()
    return _COMMON_WORDS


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
#: Grammar words, which are never key words: ``tier1.STOP_WORDS_V3`` (the list
#: "Use of very common words" reads) and the rest of the closed classes
#: (prepositions, pronouns, conjunctions, forms of be, have and do, quantifiers:
#: Biber et al. 1999, sec. 2.4), spelled out. Until 2026-12-24 "under",
#: "himself", "being", "cannot", "never" and "nothing" were read as key words.
V3_EXTRA_STOP = STOP_WORDS_V3 | frozenset(
    "not all any more most less many much such some very also only even just then here "
    "every each own same other few no still now too well one none both either neither "
    "another upon unto thus therefore hence why "
    "above below beneath beside besides near inside outside throughout via per despite "
    "underneath amid amidst amongst alongside "
    "oneself yourselves someone somebody something anyone anybody anything everyone "
    "everybody everything nobody nothing whoever whomever whatever whichever thee thou "
    "thy thine thyself ye "
    "though whereas whenever wherever whereby wherein lest albeit else "
    "done doing cannot ever".split()
)


#: The short half of a contraction ("it's", "we'll", "they've").
_V3_CLITIC = re.compile(r"(?:n't|'(?:s|re|ve|ll|d|m))$")
_V3_NEGATED = {"won't": "will", "can't": "can", "shan't": "shall", "ain't": "am"}


def _v3_content(word: str, min_len: int) -> bool:
    if "'" in word:
        # "didn't" and "it's" are "did" and "it" with a tail, not topic words.
        base = _V3_NEGATED.get(word) or _V3_CLITIC.sub("", word)
        if base in V3_EXTRA_STOP or word.endswith("n't"):
            return False
    return len(word) >= min_len and word not in V3_EXTRA_STOP


def _v3_key_word(word: str, lemmas: dict[str, str], min_len: int) -> str | None:
    """The dictionary form a content word is counted under, or None for a word
    that is not one. "God's" is "god", as "gods" is. The length asked for is
    that of the dictionary form, so every use of a word counts or none does:
    until 2026-12-24 "sees" counted (four letters) and "see" did not, and the
    gap between two uses ran over the uses in between."""
    if not _v3_content(word, 1):
        return None
    base = _V3_CLITIC.sub("", word)
    form = lemmas.get(base, base)
    return form if len(form) >= min_len else None


#: Fewest sentences ``burstiness`` is read from (approved 2026-12-18: a spread
#: of three or four numbers is mostly chance).
V3_MIN_SENTENCES = 5
#: Fewest sentences with a softening word ``filler_hedge_cluster_rate`` is read
#: from.
V3_MIN_HEDGED_SENTENCES = 5
#: Fewest repeated content words the repetition-spacing reading is made from.
V3_MIN_REPEATED_WORDS = 5
#: Vocabulary introduction and repetition spacing are read on every stretch of
#: this many words in a row and averaged (FEATURE_SET=3): both change with the
#: amount of text they are read on, so a 300-word paper and a 1,200-word one by
#: the same writer would read differently by length alone. Every stretch, one
#: starting at each word, is the moving window of Covington and McFall (2010).
#: Back-to-back pieces (until 2026-12-24) left up to 249 closing words unread,
#: and the reading hung on where the cuts fell: with the first 50 words left out
#: the order of 104 papers was nearly unrelated for the vocabulary habit (rank
#: agreement 0.43).
V3_WINDOW_WORDS = 250
#: With no full stretch, a paper of more than this many words is read whole;
#: a shorter one is not read at all.
V3_MIN_WHOLE_WORDS = 100
#: Fewest words ``perplexity_proxy`` is read from: in a shorter paper one
#: uncommon word more or less moves the share by over a point.
V3_MIN_WORD_CHOICES = 100


def _v3_stretches(n: int) -> tuple[int, int]:
    """(how many stretches, words in each) for a paper of ``n`` words: every
    run of ``V3_WINDOW_WORDS`` words; the whole paper when it is shorter but
    has more than ``V3_MIN_WHOLE_WORDS``; otherwise none."""
    if n >= V3_WINDOW_WORDS:
        return n - V3_WINDOW_WORDS + 1, V3_WINDOW_WORDS
    return (1, n) if n > V3_MIN_WHOLE_WORDS else (0, 0)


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
    ``V3_MIN_SENTENCES`` sentences: the neutral 1.0.
    """
    if _ff.text_v3():
        lengths = _v3_sentence_lengths(doc)
        if len(lengths) < V3_MIN_SENTENCES:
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


_V3_OPENING_MARKS = "\"'\u201c\u2018(["


def _v3_opens(sent: str, at: int) -> bool:
    """Does the capital at ``sent[at]`` only open the sentence or a quotation?
    It does at the start, after a colon, and after an opening mark (a straight
    ' only when a space stands before it: the one in "it's" opens nothing)."""
    i = at
    while i and sent[i - 1] in _V3_OPENING_MARKS:
        i -= 1
    if not i:
        return True
    marks = sent[i:at]
    space = sent[i - 1].isspace()
    return (space and (marks[:1] == "'" or sent[i - 2 : i - 1] == ":")) or any(
        c != "'" for c in marks
    )


def _v3_all_capitals(found: list[tuple[str, bool, int]]) -> bool:
    """Is this paper typed in capitals, or In Title Case Throughout? More than
    half of the words inside its sentences are capitalised, small grammar words
    left out (title case leaves those small)."""
    inner = [w for w, opens, _ in found if not opens and w.lower() not in STOP_WORDS_V3]
    return 2 * sum(1 for w in inner if w[0].isupper()) > len(inner)


def _v3_word_choices(doc: TextDoc) -> list[str]:
    """The words ``perplexity_proxy`` reads (``word_choice_places_v3``)."""
    return [w for w, _ in word_choice_places_v3(doc)]


def word_choice_places_v3(doc: TextDoc) -> list[tuple[str, int]]:
    """Each word ``perplexity_proxy`` reads and where it starts in ``doc.clean``: every
    word of the paper's sentences, lower-cased, names left out. A capital inside a
    sentence is a name ("I" is not). A capital that opens a sentence or a quotation is a
    name only when the parse says so or the paper writes that word with a capital inside
    a sentence too, and never when the paper also writes it small. In a paper typed all
    in capitals or in title case a capital says nothing, so every word is read, names
    too."""
    parsed = doc.spacy_doc
    tagged = {t.idx for t in parsed if t.pos_ == "PROPN"} if parsed is not None else set()
    small = {w for w in doc.words if w[0].islower()}
    found: list[tuple[str, bool, int]] = []
    cursor = 0
    for sent in doc.sentences:
        start = doc.clean.find(sent, cursor)
        if start < 0:  # pragma: no cover - a sentence is a slice of clean
            continue
        cursor = start + len(sent)
        for m in _text_rules._TOKEN.finditer(sent):
            if _text_rules.is_word(m.group(0)):
                word = _text_rules.straight(m.group(0))
                opens = word[0].isupper() and _v3_opens(sent, m.start())
                found.append((word, opens, start + m.start()))
    if _v3_all_capitals(found):
        return [(w.lower(), at) for w, _, at in found]
    inner = {w for w, opens, _ in found if not opens and w[0].isupper() and not _V3_I.fullmatch(w)}
    out = []
    for word, opens, at in found:
        if word[0].isupper() and not _V3_I.fullmatch(word):
            if not opens:
                continue
            if (at in tagged or word in inner) and word.lower() not in small:
                continue
        out.append((word.lower(), at))
    return out


#: "I", "I'm", "I've": a capital, but no name.
_V3_I = re.compile(r"I(?:'\w+)?")


#: Grammar words that are not the word their look-alikes come from: "mines" is
#: not a form of "mine", nor "wills" of "will". The few here do have forms.
_V3_NO_FORMS = V3_EXTRA_STOP - {"few", "near", "own", "like", "being", "do", "have"}


def _v3_common(word: str) -> bool:
    """Is the word on the list, or a form of a word that is ("speaks", "woke",
    "forgotten": ``word_forms``)? For "horse's" and "they'd" the question is
    asked of the word the ending hangs on."""
    words = _common_words()
    if word in words:
        return True
    if "'" in word:
        word = _V3_CLITIC.sub("", word)
        if word in words:
            return True
    return any(b in words and b not in _V3_NO_FORMS for b in base_forms(word))


def frequency_exposure(doc: TextDoc) -> int:
    """Words ``perplexity_proxy`` reads (0 when its word list is missing)."""
    if _ff.text_v3():
        return len(_v3_word_choices(doc)) if _common_words() else 0
    _load_word_freqs()
    return doc.word_count if _WORD_FREQS else 0


def perplexity_proxy(doc: TextDoc) -> float:
    """
    Average negative log-frequency of word choices.

    Uses a precomputed word frequency table. Low value = very predictable
    word choices (more LLM-like). High value = surprising word choices
    (more human-like).

    Returns the mean negative log2 probability (higher = more surprising).

    FEATURE_SET=3: the share of words that are not among the about 3,000 most
    used words of English (``_common_words``, a published list), names and
    numbers left out: a lexical frequency profile (Laufer and Nation 1995) with
    the top 3,000 as "high-frequency vocabulary" (Schmitt and Schmitt 2014).
    A form of a listed word counts as the word does (``word_forms``): "speaks" is
    no rarer a choice than "speak".
    The old table holds 200 words with made-up counts and gives every other
    word one fixed score, so "dog" was as rare as "lemur".
    """
    if _ff.text_v3():
        words = _v3_word_choices(doc)
        if len(words) < V3_MIN_WORD_CHOICES or not _common_words():
            return 0.0  # masked by frequency_exposure
        return sum(1 for w in words if not _v3_common(w)) / len(words)
    _load_word_freqs()
    if not doc.lower_words:
        return 0.0

    if not _WORD_FREQS:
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

    FEATURE_SET=3: whether repeats come in bunches or evenly spaced. In every
    stretch of ``V3_WINDOW_WORDS`` words (``_v3_stretches``), each gap between
    two uses of the same content word (dictionary form, four letters or more,
    not a grammar word) is divided by that word's average spacing there (words
    in the stretch / its uses), the normalised recurrence interval of Altmann,
    Pierrehumbert and Motter (2009); the stretch's value is the coefficient of
    variation of all those gaps (Ortuno et al. 2002), and the habit is the
    mean over the stretches. 0 when repeats are evenly spaced, higher when they
    come in bunches. The same words in shuffled order read about 0.75, not 1:
    most words come back only once or twice in 250 words. A stretch with fewer
    than 5 repeated words is left out; with none left: 0.0. (The unbinned
    entropy counted distinct gap sizes, so it mostly grew with length.)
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


@once_per_paper
def _repetition_words(doc: TextDoc) -> tuple[int, list[tuple[int, str]]]:
    """How many words the paper has, and the place and dictionary form of each
    content word of four letters or more. A removed quotation does not end a
    stretch: its words are left out and the writer's words run on, so distances
    are counted in the words the writer wrote."""
    lemmas = _v3_lemma_map(doc)
    # "_slowly_", plain-text italics, is the word "slowly".
    text = doc.clean.replace(_text_rules.GAP, " ").replace("_", " ")
    words = [_text_rules.straight(t).lower() for t in _tokenize(text) if _text_rules.is_word(t)]
    keys = ((i, _v3_key_word(w, lemmas, 4)) for i, w in enumerate(words))
    return len(words), [(i, key) for i, key in keys if key is not None]


@once_per_paper
def _repeated_in_stretches(doc: TextDoc) -> list[tuple[int, list[list[int]]]]:
    """For each stretch: its length, and the places of each content word used
    at least twice in it."""
    n, content = _repetition_words(doc)
    count, size = _v3_stretches(n)
    out = []
    first = last = 0
    for start in range(count):
        while first < len(content) and content[first][0] < start:
            first += 1
        while last < len(content) and content[last][0] < start + size:
            last += 1
        places: dict[str, list[int]] = {}
        for i, w in content[first:last]:
            places.setdefault(w, []).append(i)
        out.append((size, [p for p in places.values() if len(p) >= 2]))
    return out


def _repetition_cv(size: int, repeated: list[list[int]]) -> float | None:
    """Coefficient of variation of the normalised gaps in one stretch, or None
    with fewer than ``V3_MIN_REPEATED_WORDS`` repeated content words."""
    if len(repeated) < V3_MIN_REPEATED_WORDS:
        return None
    gaps = [
        (b - a) * len(places) / size
        for places in repeated
        for a, b in zip(places, places[1:], strict=False)
    ]
    mean = sum(gaps) / len(gaps)
    return math.sqrt(sum((g - mean) ** 2 for g in gaps) / len(gaps)) / mean


def _repetition_spacing_v3(doc: TextDoc) -> float:
    values = [v for s in _repeated_in_stretches(doc) if (v := _repetition_cv(*s)) is not None]
    if not values:
        return 0.0
    return sum(values) / len(values)


def repetition_opportunities(doc: TextDoc) -> int:
    """Content words used at least twice: what ``repetition_gap_entropy``
    reads under FEATURE_SET=3 (it needs ``V3_MIN_REPEATED_WORDS``). Under
    FEATURE_SET=3 that is per stretch (``_v3_stretches``), so the count is the
    largest over them (0 when there is none): it reaches the minimum exactly
    when some stretch is read."""
    if _ff.text_v3():
        return max((len(repeated) for _, repeated in _repeated_in_stretches(doc)), default=0)
    seen = Counter(key for _, key in _repetition_words(doc)[1])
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
    a heading no longer splits two paragraphs into two unrelated pairs. Nor do
    a table or a quotation set off from the text (``_v3_prose_blocks``).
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


#: "two", "first": numerals carry no topic (approved definition, 2026-12-18).
_V3_NUMERALS = frozenset(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred thousand million billion first second third fourth fifth sixth seventh eighth ninth "
    "tenth".split()
)
_V3_QUOTED_BLOCK = re.compile('\\s*["\u201c].*["\u201d]\\s*', re.DOTALL)


def _v3_prose_blocks(text: str) -> list[str]:
    """The writer's paragraphs (``text_rules.paragraph_spans``, the split every
    habit shares). This habit compares each with the next, so it leaves out what
    would come between two of them. Left out besides headings
    (``text_rules.is_heading_block``): a short line all in capitals that ends in
    a full stop or a question mark ("BE YE HOLY, FOR I AM HOLY."), a table, and
    a quotation set off from the text. A block that opens in lower case where
    the one before broke off goes on with it: a heading or a quotation set in
    the middle of a sentence does not make two paragraphs."""
    found = [text[a:b] for a, b in _text_rules.paragraph_spans(text)]
    mixed = any(c.islower() for c in text)
    # preprocess leaves one space of an indent. Where most paragraphs open
    # with one, it marks a paragraph, not a quotation.
    indents = 2 * sum(b[0].isspace() for b in found) > len(found)
    out: list[list[str]] = []
    for block in found:
        if _text_rules.is_heading_block(block) or block.count("|") >= 2:
            continue
        if mixed and block.isupper() and len(block.split()) <= _text_rules.HEADING_MAX_WORDS:
            continue
        set_off = all(line[:1].isspace() for line in block.splitlines() if line.strip())
        if set_off and not indents and _V3_QUOTED_BLOCK.fullmatch(block):
            continue
        if out and _text_rules.goes_on(out[-1][-1], block):
            out[-1].append(block)
        else:
            out.append([block])
    return ["\n".join(pieces) for pieces in out]


def _v3_paragraph_words(doc: TextDoc) -> list[list[str]]:
    out = []
    for block in _v3_prose_blocks(doc.raw):
        text = block.replace(_text_rules.GAP, " ").replace("_", " ")
        words = [
            _text_rules.straight(t).lower()
            for t in _text_rules.tokenize(text)
            if _text_rules.is_word(t)
        ]
        if len(words) >= V3_MIN_PARAGRAPH_WORDS:
            out.append(words)
    return out


def _transition_bags(doc: TextDoc) -> list[Counter]:
    lemmas = _v3_lemma_map(doc)
    return [
        Counter(
            key
            for w in words
            if w not in _V3_NUMERALS and (key := _v3_key_word(w, lemmas, 3)) is not None
        )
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

    FEATURE_SET=3: the same curve, read on every stretch of
    ``V3_WINDOW_WORDS`` words (``_v3_stretches``) and averaged. Over the whole
    paper the curve flattened as papers grew: a long paper keeps bringing in
    new words long after a short one has ended. 0.55 when every word is new,
    1.0 when all the different words come in the first tenth. No stretch (100
    words or fewer): 0.5, as for a too-short text before.
    """
    if _ff.text_v3():
        return _introduction_v3(doc.lower_words)
    words = doc.lower_words
    if len(words) < 20:
        return 0.5  # insufficient text
    return _introduction_auc(words)


def _introduction_v3(words: list[str]) -> float:
    """The average of ``introduction_tenths_v3`` (0.5 when there is none)."""
    tenths = introduction_tenths_v3(words)
    return 0.5 if tenths is None else sum(tenths) / 10


def introduction_tenths_v3(words: list[str]) -> list[float] | None:
    """At the end of each tenth of a stretch, the share of the stretch's
    different words already used, averaged over the stretches; None when the
    paper is too short for one. The evidence page shows these ten numbers."""
    count, size = _v3_stretches(len(words))
    if not count:
        return None
    # Where each word was last used before (-1: never). A word is new in the
    # stretch that starts at s when that place is before s.
    seen: dict[str, int] = {}
    before = np.empty(len(words), dtype=np.int64)
    for i, w in enumerate(words):
        before[i] = seen.get(w, -1)
        seen[w] = i
    tenth = np.arange(size) * 10 // size
    total = np.zeros(10)
    for s in range(count):
        new = before[s : s + size] < s
        total += np.bincount(tenth[new], minlength=10).cumsum() / int(new.sum())
    return (total / count).tolist()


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

    FEATURE_SET=3: softening words piled together: of the sentences that hold
    a softening word, the share that hold two or more ("it may perhaps seem"),
    the strings of hedges of Martin-Martin (2008). The words are the ones "Use
    of hedging words" counts under FEATURE_SET=3 (``tier3.hedge_spans``), so
    the two habits never disagree about what a hedge is; a phrase of several
    words is one. Fewer than ``V3_MIN_HEDGED_SENTENCES`` such sentences: 0.0,
    nothing to measure. (Until 2026-12-24 this compared counts in 100-word
    pieces, which no reader could mark by hand.)
    """
    if _ff.text_v3():
        per_sentence = _hedges_per_sentence(doc)
        if len(per_sentence) < V3_MIN_HEDGED_SENTENCES:
            return 0.0
        return sum(1 for n in per_sentence if n >= 2) / len(per_sentence)
    hedge_positions = _hedge_positions(doc)
    if len(hedge_positions) < 3:
        return 0.0  # too few hedges to measure clustering

    # Compute gaps between consecutive hedge positions
    hedge_positions.sort()
    gaps = [hedge_positions[i] - hedge_positions[i - 1] for i in range(1, len(hedge_positions))]

    return _gini_coefficient(gaps)


def _hedges_per_sentence(doc: TextDoc) -> list[int]:
    """How many softening words each sentence that has one holds. Overlapping
    finds are one softening phrase."""
    from .tier3 import hedge_spans

    spans: list[tuple[int, int]] = []
    for a, b in sorted(hedge_spans(doc)):
        if spans and a < spans[-1][1]:
            spans[-1] = (spans[-1][0], max(b, spans[-1][1]))
        else:
            spans.append((a, b))
    counts = []
    cursor = 0
    for sent in doc.sentences:
        start = doc.clean.find(sent, cursor)
        if start < 0:  # pragma: no cover - a sentence is a slice of clean
            continue
        cursor = start + len(sent)
        counts.append(sum(1 for a, _ in spans if start <= a < cursor))
    return [n for n in counts if n]


def hedge_opportunities(doc: TextDoc) -> int:
    """Sentences with a softening word, which ``filler_hedge_cluster_rate``
    divides by under FEATURE_SET=3 (it needs ``V3_MIN_HEDGED_SENTENCES``).
    Elsewhere the hedges of ``lexicon_v2``, as before."""
    if _ff.text_v3():
        return len(_hedges_per_sentence(doc))
    from .tier3 import hedge_spans

    if len(_V3_WORD.findall(doc.clean)) < 300:
        return 0
    return len(hedge_spans(doc))


def burstiness_opportunities(doc: TextDoc) -> int:
    """Sentences ``burstiness`` reads under FEATURE_SET=3 (it needs
    ``V3_MIN_SENTENCES``)."""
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
