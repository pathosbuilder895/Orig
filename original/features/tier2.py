"""
features/tier2.py — Tier 2: Discourse Analysis

Thirteen features that fingerprint how a writer organises information
on the page — largely genre-invariant, highly individual.

Approach: pure Python + regex. No dependency parser available in
offline deployment, so thematic progression uses sentence-level
subject-word overlap as a proxy for linear vs. constant-theme chaining.
"""

import math
import re
from collections import Counter

from ..constants import DISCOURSE_MARKERS, FUNCTION_WORDS, STOP_WORDS, TRANSITION_PHRASES
from . import feature_flags as _ff
from .tier1 import TextDoc, _tokenize

# ── Helpers ──────────────────────────────────────────────────────────────────


def _content_words(sentence: str) -> list[str]:
    """Lower-cased non-stop alphabetic tokens in a sentence, deduplicated,
    in order of first appearance.  Order matters to callers that split a
    sentence's content words into a leading and trailing portion (e.g.
    theme/rheme position) — a set would discard that order and, since
    Python's string-hash iteration order varies per process, make such
    splits nondeterministic.
    """
    seen: set[str] = set()
    ordered: list[str] = []
    for w in re.findall(r"\b[a-zA-Z]{3,}\b", sentence):
        lw = w.lower()
        if lw in STOP_WORDS or lw in FUNCTION_WORDS:
            continue
        if lw not in seen:
            seen.add(lw)
            ordered.append(lw)
    return ordered


def _find_discourse_markers(text: str):
    """Return list of (marker, category) found in text (lower-cased)."""
    if _ff.lexicon_v2():
        from .lexicon_v2 import discourse_markers

        return discourse_markers(text)
    lower = text.lower()
    found = []
    for marker, cat in DISCOURSE_MARKERS.items():
        # Use word-boundary matching for single words, plain search for phrases
        if " " in marker:
            if marker in lower:
                found.append((marker, cat))
        else:
            if re.search(r"\b" + re.escape(marker) + r"\b", lower):
                found.append((marker, cat))
    return found


# ── Feature extractors ───────────────────────────────────────────────────────


def _share_parse(doc: TextDoc) -> None:
    """FEATURE_SET=3: hand the paper's own spaCy parse to the linking-word rules
    (``lexicon_v2._link_v3``), which read it by text, so it is not parsed twice."""
    if _ff.text_v3():
        from .lexicon_v2 import remember_parse

        remember_parse(doc.clean, doc.spacy_doc)


def discourse_marker_density(doc: TextDoc) -> float:
    """Total discourse markers per 100 words."""
    if not doc.word_count:
        return 0.0
    _share_parse(doc)
    markers = _find_discourse_markers(doc.clean)
    return len(markers) / doc.word_count * 100


def _marker_category_ratios(doc: TextDoc) -> dict[str, float]:
    """Fraction of all markers belonging to each category."""
    _share_parse(doc)
    markers = _find_discourse_markers(doc.clean)
    if not markers:
        return {"additive": 0.0, "adversative": 0.0, "causal": 0.0, "temporal": 0.0}
    cats = Counter(cat for _, cat in markers)
    total = len(markers)
    return {
        "additive": cats.get("additive", 0) / total,
        "adversative": cats.get("adversative", 0) / total,
        "causal": cats.get("causal", 0) / total,
        "temporal": cats.get("temporal", 0) / total,
    }


def additive_ratio(doc: TextDoc) -> float:
    return _marker_category_ratios(doc)["additive"]


def adversative_ratio(doc: TextDoc) -> float:
    return _marker_category_ratios(doc)["adversative"]


def causal_ratio(doc: TextDoc) -> float:
    return _marker_category_ratios(doc)["causal"]


def temporal_ratio(doc: TextDoc) -> float:
    return _marker_category_ratios(doc)["temporal"]


def thematic_progression_score(doc: TextDoc) -> float:
    """
    Proxy for linear vs. constant-theme progression.

    For each adjacent sentence pair (A, B):
    - 'linear'  if B's subject area (first third of B's content words)
                overlaps with A's rheme (last third of A's content words)
    - 'constant' if B's subject area overlaps with A's subject area (first third)

    score = linear_count / max(1, pair_count)
    Higher = more linear (new information chaining).
    """
    sents = doc.sentences
    if len(sents) < 2:
        return 0.5  # indeterminate

    linear_count = 0
    constant_count = 0
    pairs = 0

    for i in range(1, len(sents)):
        cw_prev = _content_words(sents[i - 1])
        cw_curr = _content_words(sents[i])
        if not cw_prev or not cw_curr:
            continue

        n_prev = max(1, len(cw_prev))
        n_curr = max(1, len(cw_curr))

        # Rheme = last half of previous sentence's content words
        rheme_prev = set(cw_prev[n_prev // 2 :])
        # Theme = first half of previous sentence's content words
        theme_prev = set(cw_prev[: max(1, n_prev // 2)])
        # Theme of current sentence
        theme_curr = set(cw_curr[: max(1, n_curr // 2)])

        if theme_curr & rheme_prev:
            linear_count += 1
        if theme_curr & theme_prev:
            constant_count += 1
        pairs += 1

    if pairs == 0:
        return 0.5
    return linear_count / pairs


def pronoun_reference_density(doc: TextDoc) -> float:
    """Anaphoric pronouns (he/she/it/they/this/that/these/those) per sentence."""
    if not doc.sentence_count:
        return 0.0
    anaphoric = {
        "he",
        "him",
        "his",
        "she",
        "her",
        "hers",
        "it",
        "its",
        "they",
        "them",
        "their",
        "this",
        "that",
        "these",
        "those",
        "such",
        "the former",
        "the latter",
    }
    count = sum(1 for w in doc.lower_words if w in anaphoric)
    return count / doc.sentence_count


def lexical_chain_density(doc: TextDoc) -> float:
    """
    Mean Jaccard similarity of content-word sets in adjacent sentences.
    High = student reuses vocabulary across sentence boundaries (cohesion).
    """
    sents = doc.sentences
    if len(sents) < 2:
        return 0.0

    scores = []
    for i in range(1, len(sents)):
        a = set(_content_words(sents[i - 1]))
        b = set(_content_words(sents[i]))
        if not a or not b:
            continue
        intersection = len(a & b)
        union = len(a | b)
        if union > 0:  # pragma: no branch — unreachable: a and b are both
            # non-empty sets here (the `not a or not b` check above already
            # `continue`d otherwise), and the union of two non-empty sets
            # always has cardinality >= 1.
            scores.append(intersection / union)

    return sum(scores) / len(scores) if scores else 0.0


def paragraph_topic_position(doc: TextDoc) -> float:
    """
    Fraction of paragraphs where the first sentence has the highest
    lexical density (content words / total words) — a proxy for
    fronted topic sentences.
    """
    paras = doc.paragraphs
    if not paras:  # pragma: no cover — unreachable: TextDoc.paragraphs is
        # built by _split_paragraphs (tier1.py), which always falls back to
        # `[[text]]` when no paragraph survives splitting — it can never
        # return an empty list, even for empty/whitespace-only text.
        return 0.5

    if _ff.text_v3():
        flags = paragraph_topic_flags(doc)
        return paragraph_topic_share(sum(1 for f in flags if f), doc)
    fronted = sum(1 for para in paras if _paragraph_fronted(para))
    return fronted / len(paras)


# ── FEATURE_SET=3: which blocks are paragraphs ───────────────────────────────
#
# A topic sentence states the point the rest of its paragraph develops
# (Braddock 1974, "The frequency and placement of topic sentences in
# expository prose"). Only a paragraph of prose can have one, so blocks that
# are not prose paragraphs are left out of both counts: a salutation ("To the
# People of the State of New York:"), a signature or numeral ("PUBLIUS.",
# "II."), a line in capitals ("BE YE HOLY, FOR I AM HOLY."), a footnote ("[2]
# Idem, page 181."), a short exclamation ("Most holy God!") and a paragraph
# that opens with dialogue (a quotation, or "She said: \"..."), which is a
# turn in a story rather than a paragraph with a point, and a block that
# starts mid-sentence (lower case). Headings are already
# left out by ``text_rules.paragraphs_of``. Which sentence carries the point
# is read as before (``_paragraph_fronted``).

_FOOTNOTE_OPEN = re.compile(r"^\s*(?:\[\d+\]|\(\d+\)|\d+[.)]?\s)")
_QUOTE_OPEN = "\"'\u201c\u2018"
_SPEECH_OPEN = re.compile(
    r"\b(?:said|says|replied|asked|cried|answered|exclaimed)\b[^\"\u201c.!?]{0,30}?"
    r"(?:[,:]\s*|\s)[\"\u201c\u2018]",
    re.I,
)
#: A first sentence this short and in capitals, or ending in ":" or "!", is a
#: label or an address rather than prose (text_rules.HEADING_MAX_WORDS).
HEADING_LIKE_WORDS = 12
#: A one-sentence block shorter than this is a signature or numeral.
MIN_PROSE_WORDS = 4


# Round 2 (answer key on fs3 places). Three more kinds of block are left out:
# * a one-sentence block shorter than ``MIN_SINGLE_SENTENCE_WORDS`` words: a
#   line of a story ("He said he wouldn't like to do that."), a heading the
#   splitter kept ("Humility in the Teaching of Jesus."), an accounts line
#   ("To the growing interest ..., five lacs."). A one-sentence paragraph has
#   no rest to develop, so only a full-length one is read as a paragraph.
# * a narrative paragraph: its first sentence reports what a named person, or
#   "he" / "she", did, in the past tense ("Archie found Lord Seacliff seated
#   on his bed."). A narrative clause reports an event in a sequence (Labov &
#   Waletzky 1967) rather than stating a point for the paragraph to develop.
# * licence boilerplate added by a text archive ("Project Gutenberg"), and a
#   prayer addressed to God ("O my Father!"), which has no topic sentence.
MIN_SINGLE_SENTENCE_WORDS = 15
_NARRATIVE_PRONOUNS = frozenset({"he", "she"})
_VOCATIVE = re.compile(r"\bO\s+(?:my\s+|our\s+)?(?:God|Lord|Father|Jesus|Christ)\b")
_ARCHIVE_BOILERPLATE = re.compile(r"\bProject\s+Gutenberg\b", re.I)
_PAST_FALLBACK = re.compile(
    r"^(?:He|She|(?:Mr\.|Mrs\.|Miss|Lord|Lady)?\s*[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+"
    r"(?:\w+ly\s+)?(?:was|were|had|did|said|found|went|came|saw|took|felt)\b"
)


def _narrative_opening(sentence: str, doc: TextDoc | None, alone: bool = False) -> bool:
    """The sentence reports a past event in a story (see the note above). With
    spaCy: the main verb (or its auxiliary) is in the past tense and its
    subject is a person's name, he / she, a person's possession ("Archie's
    voice"), or a character brought in with "a" ("A young man enlisted"); a
    paragraph that is one past-tense sentence (``alone``) is a line of a story
    whatever its subject, unless the writer speaks of their own work ("My last
    paper assigned ..."). Without spaCy, a
    short pattern for a name or he / she before a past-tense verb."""
    parsed = None
    if doc is not None:
        norm = " ".join(sentence.split())
        i = doc.clean.find(norm)
        spacy_doc = doc.spacy_doc if i != -1 else None
        if spacy_doc is not None:
            parsed = spacy_doc.char_span(i, i + len(norm), alignment_mode="expand")
    if parsed is None:
        return bool(_PAST_FALLBACK.match(sentence.strip()))
    root = parsed.root
    if root.pos_ not in {"VERB", "AUX"}:
        return False
    aux = [c.tag_ for c in root.children if c.dep_ in {"aux", "auxpass"}]
    tags = {root.tag_, *aux}
    if root.tag_ == "VBN" and not aux:
        tags.add("VBD")  # a finite past verb the tagger read as a participle
    if "VBD" not in tags:
        return False
    subj = [c for c in root.children if c.dep_ in {"nsubj", "nsubjpass"}]
    first_person = {"i", "we", "my", "our"}
    if subj and (
        subj[0].lower_ in first_person or any(c.lower_ in first_person for c in subj[0].children)
    ):
        return False  # "My last paper assigned ...": the writer looking back, not a story
    if alone:
        return True
    if not subj:
        return False
    s = subj[0]
    if s.pos_ == "PROPN" and s.ent_type_ in {"PERSON", ""}:
        return True
    if s.lower_ in _NARRATIVE_PRONOUNS:
        return True
    return any(
        (c.dep_ == "det" and c.lower_ in {"a", "an"})  # "A young man enlisted"
        or (c.dep_ == "poss" and c.pos_ == "PROPN" and c.ent_type_ in {"PERSON", ""})
        for c in s.children
    )  # or "Archie's voice had trailed off"


def _not_a_prose_paragraph(para: list[str], doc: TextDoc | None = None) -> bool:
    """A block that is not a paragraph of prose (see the notes above)."""
    first = para[0].strip()
    words = first.split()
    if _FOOTNOTE_OPEN.match(first) or first[:1] in _QUOTE_OPEN or _SPEECH_OPEN.search(first):
        return True
    if first[:1].islower():
        return True  # starts mid-sentence: what came before was cut off as a heading
    if len(words) <= HEADING_LIKE_WORDS and first[-1:] in {":", "!"}:
        return True  # "To the People of the State of New York:", "Most holy God!"
    letters = [c for c in first if c.isalpha()]
    if letters and all(c.isupper() for c in letters):
        return True  # "BE YE HOLY, FOR I AM HOLY.", "PUBLIUS.", "II."
    if len(para) == 1 and len(words) < MIN_PROSE_WORDS:
        return True
    if len(para) == 1 and len(words) < MIN_SINGLE_SENTENCE_WORDS:
        return True
    if any(_ARCHIVE_BOILERPLATE.search(s) for s in para):
        return True
    if _VOCATIVE.search(first):
        return True  # "And hear my prayer, O my Father!": a prayer, addressed
    return _narrative_opening(first, doc, alone=len(para) == 1)


def paragraph_topic_flags(doc: TextDoc) -> list[bool | None]:
    """FEATURE_SET=3, one entry per ``doc.paragraphs``: True when the paragraph
    opens with its topic sentence, False when not, None when it is left out
    (``_not_a_prose_paragraph``). original/evidence.py quotes the True ones."""
    return [
        None if _not_a_prose_paragraph(para, doc) else _paragraph_fronted(para)
        for para in doc.paragraphs
    ]


def paragraph_topic_share(n: int, doc: TextDoc) -> float:
    """paragraph_topic_position from its count of opening sentences: over every
    paragraph, or under FEATURE_SET=3 over the paragraphs counted; 0.5 when
    there are none."""
    if _ff.text_v3():
        total = sum(1 for f in paragraph_topic_flags(doc) if f is not None)
    else:
        total = len(doc.paragraphs)
    return n / total if total else 0.5


def _paragraph_fronted(para: list[str]) -> bool:
    """paragraph_topic_position's rule for one paragraph: its first sentence has
    the highest share of content words (a one-sentence paragraph counts).
    Shared with original/evidence.py, which quotes those first sentences."""
    if len(para) < 2:
        return True  # single-sentence paragraph trivially fronted
    densities = []
    for sent in para:
        toks = _tokenize(sent)
        if not toks:
            densities.append(0.0)
            continue
        cw = [t for t in toks if t.lower() not in STOP_WORDS and t.isalpha()]
        densities.append(len(cw) / len(toks))
    return bool(densities) and densities[0] == max(densities)


def avg_paragraph_length(doc: TextDoc) -> float:
    """Mean sentences per paragraph."""
    paras = doc.paragraphs
    if not paras:  # pragma: no cover — unreachable: same guarantee as
        # paragraph_topic_position above — _split_paragraphs never returns [].
        return float(doc.sentence_count)
    return sum(len(p) for p in paras) / len(paras)


def sentence_opener_variety(doc: TextDoc) -> float:
    """
    Shannon entropy over the distribution of sentence-opening word classes.
    We approximate word class by pattern:
      - pronoun opener (I, We, He, She, They, It, This, That, These, Those)
      - conjunction opener (Although, While, Despite, Since, When, After, …)
      - adverbial opener (However, Furthermore, Therefore, Moreover, …)
      - nominal opener (The, A, An + noun)
      - verb opener (gerund or verb-first)
      - other

    Normalised by log2(6) so 1.0 = perfectly uniform distribution.
    """
    PRONOUN_OPENERS = {"i", "we", "he", "she", "they", "it", "this", "that", "these", "those"}
    CONJUNCTION_OPENERS = {
        "although",
        "while",
        "despite",
        "since",
        "when",
        "after",
        "before",
        "because",
        "if",
        "unless",
        "until",
        "though",
        "whereas",
    }
    ADVERBIAL_OPENERS = {
        "however",
        "furthermore",
        "therefore",
        "moreover",
        "consequently",
        "thus",
        "hence",
        "additionally",
        "nevertheless",
        "nonetheless",
        "first",
        "second",
        "third",
        "finally",
        "next",
        "then",
        "initially",
        "subsequently",
        "ultimately",
        "accordingly",
        "indeed",
        "clearly",
    }

    classes = []
    for sent in doc.sentences:
        first = re.match(r"\b(\w+)", sent)
        if not first:
            classes.append("other")
            continue
        w = first.group(1).lower()
        if w in PRONOUN_OPENERS:
            classes.append("pronoun")
        elif w in CONJUNCTION_OPENERS:
            classes.append("conjunction")
        elif w in ADVERBIAL_OPENERS:
            classes.append("adverbial")
        elif w in {"the", "a", "an"}:
            classes.append("nominal")
        elif sent.strip()[:1].islower():
            classes.append("continuation")
        else:
            classes.append("other")

    if not classes:
        return 0.0

    counts = Counter(classes)
    n = len(classes)
    entropy = -sum((c / n) * math.log2(c / n) for c in counts.values() if c > 0)
    max_entropy = math.log2(6)  # 6 categories
    return min(entropy / max_entropy, 1.0)


def cohesion_device_ratio(doc: TextDoc) -> float:
    """
    (pronoun_tokens + discourse_marker_tokens + repeated_content_noun_tokens)
    / total word tokens.
    """
    if not doc.word_count:
        return 0.0

    # Pronouns
    all_pronouns = {
        "i",
        "me",
        "my",
        "mine",
        "myself",
        "we",
        "us",
        "our",
        "ours",
        "ourselves",
        "he",
        "him",
        "his",
        "she",
        "her",
        "hers",
        "they",
        "them",
        "their",
        "it",
        "its",
        "this",
        "that",
        "these",
        "those",
        "such",
        "one",
    }
    pron_count = sum(1 for w in doc.lower_words if w in all_pronouns)

    # Discourse markers (token count)
    dm_count = len(_find_discourse_markers(doc.clean))

    # Repeated content nouns: words ≥4 chars, non-stop, appearing ≥2 times
    freq = Counter(doc.lower_words)
    repeated = sum(v for w, v in freq.items() if len(w) >= 4 and w not in STOP_WORDS and v >= 2)

    total_cohesive = pron_count + dm_count + repeated
    return min(total_cohesive / doc.word_count, 1.0)


def transition_density(doc: TextDoc) -> float:
    """Transition phrases per 100 words."""
    if not doc.word_count:
        return 0.0
    if _ff.lexicon_v2():
        from .lexicon_v2 import transition_spans

        return len(transition_spans(doc)) / doc.word_count * 100
    lower = doc.clean.lower()
    count = 0
    for phrase in TRANSITION_PHRASES:
        if " " in phrase:
            count += lower.count(phrase)
        else:
            count += len(re.findall(r"\b" + re.escape(phrase) + r"\b", lower))
    return count / doc.word_count * 100


# ── Cache marker ratios to avoid re-computing ────────────────────────────────

_CACHED_RATIOS: dict[int, dict[str, float]] = {}


def extract_tier2(doc: TextDoc) -> dict[str, float]:
    ratios = _marker_category_ratios(doc)
    return {
        "discourse_marker_density": discourse_marker_density(doc),
        "additive_ratio": ratios["additive"],
        "adversative_ratio": ratios["adversative"],
        "causal_ratio": ratios["causal"],
        "temporal_ratio": ratios["temporal"],
        "thematic_progression_score": thematic_progression_score(doc),
        "pronoun_reference_density": pronoun_reference_density(doc),
        "lexical_chain_density": lexical_chain_density(doc),
        "paragraph_topic_position": paragraph_topic_position(doc),
        "avg_paragraph_length": avg_paragraph_length(doc),
        "sentence_opener_variety": sentence_opener_variety(doc),
        "cohesion_device_ratio": cohesion_device_ratio(doc),
        "transition_density": transition_density(doc),
    }
