"""FEATURE_SET=3: the seven comparison habits, each counting what its name says.

These habits compare the paper being scored with the student's past papers
(``constants.MUSICAL_COMPARISON_CODES`` + ``COMPARISON_CODES``). They never
enter the score (``features/baseline_scope.py``); teachers see this paper's
value on the evidence page as "not compared". Under FEATURE_SET unset, 1 or 2
nothing here runs and every value is the v1 one (``pipeline.compute_full_features``).

What each one is under fs3 (0-1 values; the two divergences are raw bits that
``NORM_BOUNDS`` then divides by 2.0 and 1.5):

char_trigram_profile_divergence ("drift in letter patterns")
    How differently this paper and the past papers use character 3-grams
    (lower-cased, spaces and punctuation included), beyond what chance alone
    gives a paper of this length: the Jensen-Shannon divergence in bits
    between the two 3-gram distributions, each side weighted by its size,
    minus its expected value when both are samples of one writer's profile,
    (K - 1) / (2 N ln 2) for K 3-grams seen and N counted (Grosse et al.
    2002, "Analysis of symbolic sequences using the Jensen-Shannon
    divergence", Phys. Rev. E 65, 041905; 2 N ln 2 times it is the G test of
    homogeneity, chi-square with K - 1 degrees of freedom). 0 = no more
    different than chance. Character 3-gram profiles for authorship: Keselj,
    Peng, Cercone & Thomas (2003, PACLING) and Stamatatos (2009, JASIST 60(3),
    538-556). Without the chance term a short paper reads as drifting just for
    being short (Spearman -0.78 with its length on the dev papers; -0.33 with
    it). v1 took the paper's top 200 against the SUM of each past paper's top
    200 with add-one smoothing and KL in one direction, so a 3-gram ranked
    201st counted as never used and three copies of this very paper as past
    papers read 0.08 bits apart, not 0.

function_word_profile_divergence ("drift in small everyday words")
    The same chance-corrected divergence over how often each word of
    ``constants.FUNCTION_WORDS`` is used: the function-word profile of
    Mosteller & Wallace (1964) and Burrows (2002, "Delta", LLC 17(3),
    267-287). v1 kept only each paper's top 30, so a word ranked 31st counted
    as never used.

semantic_centroid_proximity ("closeness to usual topics")
    Cosine similarity (0 = no content word in common, 1 = the same mix)
    between this paper's content-word profile and the centroid of the past
    papers' profiles: content words in dictionary form (nouns, verbs,
    adjectives, adverbs; ``tier10.sentence_content_bags``), weight 1 + log(tf),
    each paper scaled to length 1 (vector-space model, Salton, Wong & Yang
    1975, CACM 18(11); sublinear tf, Manning, Raghavan & Schuetze 2008, 6.4.1).
    sentence-transformers is not installed, so this is shared topic
    vocabulary, not meaning. v1 fitted a separate 300-word TF-IDF vocabulary
    to every paper and compared column i of one with column i of another, so
    the columns were different words.

error_kl_divergence ("mix of mistake types")
    1 minus the Jensen-Shannon divergence (bits) between the shares of the
    three mistake types below in this paper and in the past papers: 1 = the
    same mix. No reading (0.5) unless each side has ``MIN_MISTAKES_FOR_MIX``.

stumble_rate_consistency ("mistake rate compared with past papers")
    Whether this paper's mistakes per word are consistent with the past
    papers' rate: the two-sided p-value of the exact conditional test that
    two Poisson rates are equal (Przyborowski & Wilenski 1940, Biometrika 31;
    Krishnamoorthy & Thomson 2004, J. Stat. Plan. Inference 119). 1 = the
    same rate, near 0 = clearly different. 0.5 (no reading) when neither side
    has a single mistake.

punctuation_error_ratio ("doubled punctuation marks")
    The same test on doubled punctuation marks alone.

The three mistake types (fs3), each a real mistake and not a style choice:
    comma_splice        two independent clauses joined by a comma alone
                        (``prosodic.comma_splice_spans``, Quirk et al. 1985)
    doubled_word        a word that is never correct twice in a row typed
                        twice ("the the", "of of"), as the word-repeat rule
                        of the LanguageTool checker (Naber 2003) reports it
    doubled_punctuation two marks where one belongs (",,", ",.", "..", "!!",
                        "?." ...), not an ellipsis, not the period of an
                        abbreviation ("etc.,", "Fred.!"), not inside a number
v1's types were comma splices by a rule that read most commas after an
opening clause as splices, "three adjectives before a noun" (not a mistake),
and any run of two marks, which on the dev papers was almost always an
abbreviation's period ("viz.,", "&c.,", "Mr. B.,") or a number the old
preprocessing broke ("1,,000").

argument_sequence_likelihood ("mix of argument steps compared with past papers")
    How alike this paper's mix of argument steps is to the past papers' mix:
    1 minus the Jensen-Shannon divergence in bits (Lin 1991) between the
    shares of each step the fs3 tagger gives a sentence (``tier9.move_sequence_v3``:
    question, contrast, conclusion, evidence, claim, none) in this paper and
    in the past papers pooled. 1 = the same mix, 0 = no step in common. No
    reading (0.5) unless each side has ``tier9.MIN_MOVE_SENTENCES`` tagged
    sentences. The ORDER of steps is not measured: on the dev papers a
    paper's real order was no more likely under the transition model learned
    from the same author's three past papers than the same steps shuffled
    (mean gain 0.001 nats per step, sd 0.10, 19 of 42 folds above 0; see
    ``validation/habit_accuracy/comparison_check.py``), so a sequence model
    read which steps a paper uses anyway. The mix is that, measured directly.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from ..constants import FUNCTION_WORDS
from .text_rules import ABBREVIATIONS
from .tier1 import TextDoc

Span = tuple[int, int]

#: Fewest function words (this paper) and content words for a reading.
MIN_FUNCTION_WORDS = 30
MIN_CONTENT_WORDS = 25
#: Fewest mistakes on each side before their mix is compared.
MIN_MISTAKES_FOR_MIX = 5

MISTAKE_TYPES = ("comma_splice", "doubled_word", "doubled_punctuation")
NO_READING = 0.5


# ── Mistakes ─────────────────────────────────────────────────────────────────

#: Words that are never correct twice in a row. Left out on purpose because
#: the double is grammatical: "had had", "that that", "is is" ("what it is is
#: clear"), "her her" ("gave her her book"), "you you" ("told you you would"),
#: "in in" ("came in in May").
_NEVER_DOUBLED = frozenset(
    "a an the of to for with from by at into onto upon and or nor but than if "
    "my our your their its this these those are were be been".split()
)
_DOUBLED_WORD = re.compile(r"\b([A-Za-z]+)[ \t]+(\1)\b", re.IGNORECASE)

_MARKS = ".,;:!?"
_MARK_RUN = re.compile(r"[.,;:!?]{2,}")
_ABBREV = frozenset(a.lower() for a in ABBREVIATIONS)
_WORD_BEFORE = re.compile(r"([A-Za-z&]+)$")


def doubled_word_spans(doc: TextDoc) -> list[Span]:
    """Spans in ``doc.clean`` of a never-doubled word typed twice."""
    return [
        (m.start(), m.end())
        for m in _DOUBLED_WORD.finditer(doc.clean)
        if m.group(1).lower() in _NEVER_DOUBLED
    ]


def _is_abbreviation(word: str) -> bool:
    """The word before a period is a short form, so the period is its own."""
    return (
        word.lower() in _ABBREV
        or word[:1].isupper()  # a name or initial: "Fred.", "B.", "Esq."
        or len(word) <= 4  # "viz.", "cent.", "vol.", "&c."
        or "&" in word
    )


def doubled_punctuation_spans(doc: TextDoc) -> list[Span]:
    """Spans in ``doc.clean`` of two or more marks where one belongs."""
    text = doc.clean
    out: list[Span] = []
    for m in _MARK_RUN.finditer(text):
        run, a, b = m.group(), m.start(), m.end()
        if "..." in run:
            continue  # an ellipsis, alone or with a ? or !
        if run in ("?!", "!?"):
            continue  # the accepted emphatic pair
        before = text[a - 1] if a else ""
        after = text[b] if b < len(text) else ""
        if before.isdigit() and after.isdigit():
            continue  # inside a number or a table: "1,,000"
        if run[0] == "." and run != "..":
            w = _WORD_BEFORE.search(text[:a])
            if w is None or _is_abbreviation(w.group(1)):
                continue  # "etc.,", "Fred.!", "_Rev_.,": the period is the short form's
        if run == "..":
            w = _WORD_BEFORE.search(text[:a])
            if w is None or len(w.group(1)) == 1:
                continue  # "1.E..": a section number
        out.append((a, b))
    return out


def move_counts(doc: TextDoc) -> Counter:
    """How many sentences carry each fs3 argument step (``tier9.move_sequence_v3``)."""
    from .tier9 import move_sequence_v3

    return Counter(move_sequence_v3(doc))


def mistake_counts(doc: TextDoc) -> dict[str, int]:
    from .prosodic import comma_splice_spans

    return {
        "comma_splice": len(comma_splice_spans(doc)),
        "doubled_word": len(doubled_word_spans(doc)),
        "doubled_punctuation": len(doubled_punctuation_spans(doc)),
    }


# ── One paper's profile ──────────────────────────────────────────────────────


def char_trigrams(doc: TextDoc) -> Counter:
    from .tier4 import _char_trigrams

    return _char_trigrams(doc.clean)


def function_word_counts(doc: TextDoc) -> Counter:
    return Counter(w for w in doc.lower_words if w in FUNCTION_WORDS)


def content_counts(doc: TextDoc) -> Counter:
    from .tier10 import sentence_content_bags

    if doc.spacy_doc is None:
        return Counter()
    total: Counter = Counter()
    for bag in sentence_content_bags(doc):
        total.update(bag)
    return total


def paper_profile(text: str) -> dict[str, object]:
    """Everything the fs3 comparisons need from one paper (measured body)."""
    from .preprocess import preprocess

    prose, _ = preprocess(text)
    doc = TextDoc(prose)
    return {
        "trigrams": char_trigrams(doc),
        "function_words": function_word_counts(doc),
        "content": content_counts(doc),
        "mistakes": mistake_counts(doc),
        "moves": move_counts(doc),
        "n_words": doc.word_count,
    }


# ── Comparisons ──────────────────────────────────────────────────────────────


def jensen_shannon_bits(p: dict, q: dict) -> float:
    """JSD(P, Q) in bits (Lin 1991) of two count dicts, each normalised to 1.
    0 = the same distribution, 1 = no outcome in common."""
    sp, sq = sum(p.values()), sum(q.values())
    if sp <= 0 or sq <= 0:
        return 0.0
    js = 0.0
    for k in set(p) | set(q):
        a, b = p.get(k, 0) / sp, q.get(k, 0) / sq
        m = (a + b) / 2
        if a > 0:
            js += 0.5 * a * math.log2(a / m)
        if b > 0:
            js += 0.5 * b * math.log2(b / m)
    return min(max(js, 0.0), 1.0)


def _pooled(profiles: list[dict], key: str) -> Counter:
    total: Counter = Counter()
    for prof in profiles:
        total.update(prof[key])
    return total


def excess_divergence_bits(p: dict, q: dict) -> float:
    """Size-weighted JSD (bits) of two count dicts minus its chance value
    (K - 1) / (2 N ln 2) (Grosse et al. 2002), floored at 0."""
    n1, n2 = sum(p.values()), sum(q.values())
    n = n1 + n2
    keys = [k for k in set(p) | set(q) if p.get(k, 0) + q.get(k, 0) > 0]
    if n1 <= 0 or n2 <= 0 or len(keys) < 2:
        return 0.0

    def h(values, total):
        return -sum((v / total) * math.log2(v / total) for v in values if v > 0)

    js = (
        h([p.get(k, 0) + q.get(k, 0) for k in keys], n)
        - (n1 / n) * h(p.values(), n1)
        - (n2 / n) * h(q.values(), n2)
    )
    return max(js - (len(keys) - 1) / (2 * n * math.log(2)), 0.0)


def trigram_divergence(this: dict, past: list[dict]) -> float | None:
    pooled = _pooled(past, "trigrams")
    if not pooled or not this["trigrams"]:
        return None
    return excess_divergence_bits(this["trigrams"], pooled)


def function_word_divergence(this: dict, past: list[dict]) -> float | None:
    pooled = _pooled(past, "function_words")
    if min(sum(this["function_words"].values()), sum(pooled.values())) < MIN_FUNCTION_WORDS:
        return None
    return excess_divergence_bits(this["function_words"], pooled)


def _unit(bag: Counter) -> dict[str, float]:
    w = {k: 1.0 + math.log(c) for k, c in bag.items() if c > 0}
    norm = math.sqrt(sum(v * v for v in w.values()))
    return {k: v / norm for k, v in w.items()} if norm else {}


def topic_proximity(this: dict, past: list[dict]) -> float | None:
    if sum(this["content"].values()) < MIN_CONTENT_WORDS:
        return None
    units = [_unit(p["content"]) for p in past if p["content"]]
    if not units:
        return None
    centroid: dict[str, float] = {}
    for u in units:
        for k, v in u.items():
            centroid[k] = centroid.get(k, 0.0) + v / len(units)
    x = _unit(this["content"])
    dot = sum(v * centroid.get(k, 0.0) for k, v in x.items())
    cnorm = math.sqrt(sum(v * v for v in centroid.values()))
    return min(max(dot / cnorm, 0.0), 1.0) if cnorm else None


def equal_rate_p_value(k1: int, n1: int, k2: int, n2: int) -> float | None:
    """Two-sided exact conditional test that two Poisson rates are equal
    (Przyborowski & Wilenski 1940): given k = k1 + k2 events, k1 is
    Binomial(k, n1 / (n1 + n2)) under equal rates; the p-value sums the
    probabilities of every outcome no more likely than the one seen. None
    when there are no events at all (nothing to compare)."""
    k = k1 + k2
    if k == 0 or n1 <= 0 or n2 <= 0:
        return None
    p = n1 / (n1 + n2)
    probs = [math.comb(k, x) * p**x * (1 - p) ** (k - x) for x in range(k + 1)]
    seen = probs[k1] * (1 + 1e-9)
    return min(1.0, sum(pr for pr in probs if pr <= seen))


def mistake_mix_similarity(this: dict, past: list[dict]) -> float | None:
    mine = this["mistakes"]
    theirs = Counter()
    for prof in past:
        theirs.update(prof["mistakes"])
    if sum(mine.values()) < MIN_MISTAKES_FOR_MIX or sum(theirs.values()) < MIN_MISTAKES_FOR_MIX:
        return None
    return 1.0 - jensen_shannon_bits(dict(mine), dict(theirs))


def mistake_rate_consistency(this: dict, past: list[dict], types=MISTAKE_TYPES) -> float | None:
    k1 = sum(this["mistakes"][t] for t in types)
    k2 = sum(prof["mistakes"][t] for prof in past for t in types)
    return equal_rate_p_value(k1, this["n_words"], k2, sum(p["n_words"] for p in past))


def step_mix_similarity(this: dict, past: list[dict]) -> float | None:
    """1 - JSD (bits) of this paper's argument-step shares and the past
    papers' pooled shares; None under ``tier9.MIN_MOVE_SENTENCES`` a side."""
    from .tier9 import MIN_MOVE_SENTENCES

    mine = this["moves"]
    theirs = _pooled(past, "moves")
    if sum(mine.values()) < MIN_MOVE_SENTENCES or sum(theirs.values()) < MIN_MOVE_SENTENCES:
        return None
    return 1.0 - jensen_shannon_bits(dict(mine), dict(theirs))


def raw_comparisons(this: dict, past: list[dict]) -> dict[str, float | None]:
    """Raw fs3 values (None = no reading) for the seven comparison codes."""
    return {
        "argument_sequence_likelihood": step_mix_similarity(this, past),
        "semantic_centroid_proximity": topic_proximity(this, past),
        "error_kl_divergence": mistake_mix_similarity(this, past),
        "stumble_rate_consistency": mistake_rate_consistency(this, past),
        "punctuation_error_ratio": mistake_rate_consistency(
            this, past, types=("doubled_punctuation",)
        ),
        "char_trigram_profile_divergence": trigram_divergence(this, past),
        "function_word_profile_divergence": function_word_divergence(this, past),
    }


def compare(text: str, baseline_texts: list[str]) -> dict[str, float]:
    """0-1 values of the seven comparison codes under fs3 (0.5 = no reading)."""
    from .pipeline import _normalise

    this = paper_profile(text)
    past = [paper_profile(t) for t in baseline_texts if t]
    if not past:
        return {}
    out = {}
    for code, raw in raw_comparisons(this, past).items():
        out[code] = NO_READING if raw is None else _normalise(raw, code)
    return out
