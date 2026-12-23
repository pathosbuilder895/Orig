"""
features/tier9.py — Cognitive Sequencing (Argument Topology).

Tracks the sequence of rhetorical moves (Q=Question, C=Claim, E=Evidence,
K=Concession, R=Resolution, N=Neutral) and computes:

  1. structural_centrist_penalty (standalone): bigram-diversity of the move
     sequence vs. a low-diversity AI-canonical Q→C→E pattern. Low diversity
     = high penalty (AI-like).

  2. argument_sequence_likelihood (comparison): mean log-likelihood of the
     submission's move sequence under the Markov transition matrix M learned
     from the student's baseline texts.

     L = (1/T) Σₜ log P(mₜ | mₜ₋₁)

     Mapped to [0,1]: score = clip(1 + L/3, 0, 1)
       (L ∈ (−∞, 0]; L≈0 → score≈1.0; L=−3 → score=0.0)

Note: uses plain-string sentence list from TextDoc (doc.sentences); no spaCy
required for this tier.
"""

import math
import re

import numpy as np

from ..constants import DISCOURSE_MARKERS
from . import feature_flags as _ff
from .text_rules import GAP
from .tier1 import TextDoc

# ── Rhetorical move labels ────────────────────────────────────────────────────

_MOVE_LABELS = ["Q", "C", "E", "K", "R", "N"]
_MOVE_IDX = {m: i for i, m in enumerate(_MOVE_LABELS)}

# Evidence cue phrases
_EVIDENCE_CUES = {
    "according to",
    "studies show",
    "research shows",
    "data suggests",
    "the text states",
    "as cited",
    "for example",
    "for instance",
    "as shown",
    "evidence shows",
    "the passage",
    "scripture states",
    "as written",
    "as recorded",
    "ibid",
    "et al",
    "cf.",
}

# Resolution cue words (causal + temporal conclusion markers)
_RESOLUTION_CUES = {
    "therefore",
    "thus",
    "hence",
    "consequently",
    "in conclusion",
    "to summarize",
    "finally",
    "in summary",
    "it follows",
    "accordingly",
    "as a result",
    "for this reason",
}

# Claim cue phrases
_CLAIM_CUES = {
    "i argue",
    "i contend",
    "one can conclude",
    "this shows",
    "this demonstrates",
    "this means",
    "this implies",
    "this proves",
    "the argument is",
    "it is argued",
}


def _tag_move(sentence: str) -> str:
    """
    Classify a sentence string into one of six rhetorical move types using
    keyword heuristics.  Priority: Q > K > R > E > C > N.
    """
    text_lower = sentence.lower().strip()
    stripped = sentence.strip()

    # Q — Question: ends with '?'
    if stripped.endswith("?"):
        return "Q"

    # K — Concession: adversative discourse marker
    for marker, kind in DISCOURSE_MARKERS.items():
        if kind == "adversative" and marker in text_lower:
            return "K"

    # R — Resolution: causal/conclusion markers
    for cue in _RESOLUTION_CUES:
        if cue in text_lower:
            return "R"

    # E — Evidence: citation/example cues
    for cue in _EVIDENCE_CUES:
        if cue in text_lower:
            return "E"

    # C — Claim: explicit claim language
    for cue in _CLAIM_CUES:
        if cue in text_lower:
            return "C"

    # N — Neutral (background, elaboration)
    return "N"


def _build_move_sequence(doc: TextDoc) -> list[str]:
    """Return the rhetorical move label for each sentence in the document."""
    return [_tag_move(s) for s in doc.sentences]


# ── Standalone feature ────────────────────────────────────────────────────────


def extract_tier9_standalone(doc: TextDoc) -> dict[str, float]:
    """
    structural_centrist_penalty: how much the submission's move sequence
    resembles the repetitive, low-diversity AI pattern (Q→C→E cycles).

    Metric: 1 − (unique_bigrams / total_bigrams)
      Low diversity (few unique transitions) → high penalty → score near 1.0
      High diversity (many unique transitions) → low penalty → score near 0.0
    """
    if _ff.text_v3():
        return {"structural_centrist_penalty": _structural_repetition_v3(doc)}
    moves = _build_move_sequence(doc)
    if len(moves) < 3:
        return {"structural_centrist_penalty": 0.5}

    bigrams = list(zip(moves, moves[1:], strict=False))
    unique_ratio = len(set(bigrams)) / max(len(bigrams), 1)
    # Low unique_ratio (repetitive Q→C→E) → high centrist_penalty
    centrist_penalty = float(np.clip(1.0 - unique_ratio, 0.0, 1.0))
    return {"structural_centrist_penalty": centrist_penalty}


# ── FEATURE_SET=3: argument steps, by whole words ────────────────────────────
#
# structural_centrist_penalty under FEATURE_SET=3 reads how predictable the
# writer's sequence of argument steps is. Each sentence is one step (Toulmin
# 1958; Swales 1990 move analysis), by cues matched as whole words and, for
# words with an everyday sense, by their role in the sentence (spaCy):
#   Q question   the sentence ends with "?"
#   K contrast   but / yet / however / although / though / whereas /
#                nevertheless / nonetheless / instead / on the other hand ...
#                joining clauses. Not "contribute", "butterfly", "enthusiastic",
#                "a while" (a noun), "but three" (= only), "as though",
#                "however great"
#   R conclusion therefore / thus / hence / consequently / accordingly at the
#                start of a sentence or after , ; : (not "be thus engaged"),
#                in conclusion / to sum up / as a result / for this reason ...
#   E evidence   for example / for instance / according to / such as / a
#                quotation / a scripture reference / "it is written" ...
#   C claim      I think / I believe / in my opinion / I argue / this paper argues /
#                the main point /
#                this is why / this shows / it is clear that / the main verb
#                carries should, must or ought
#   N none of these
# (first that applies, in that order). The value is the share of sentences
# that signal an argument step: tagged anything but N. An earlier fs3 rule
# read how predictable the order of steps was (1 minus the conditional
# entropy of the next step), but with about 70% of sentences carrying no cue
# that number mostly restated how many sentences did, and the order itself
# was no more predictable than the same steps shuffled
# (validation/habit_accuracy/comparison_check.py). The share is what the
# tagger reads exactly, and it does not rise with paper length. No reading
# (0.5) under ``MIN_MOVE_SENTENCES`` sentences or without spaCy.
MIN_MOVE_SENTENCES = 10
_CONTRAST_WORDS = frozenset(
    {"but", "yet", "however", "although", "though", "whereas", "nevertheless",
     "nonetheless", "instead", "while", "whilst", "notwithstanding"}
)  # fmt: skip
_CONTRAST_PHRASES = re.compile(
    r"\b(?:on the other hand|in contrast|by contrast|on the contrary|even so|"
    r"at the same time|despite this|in spite of this)\b",
    re.IGNORECASE,
)
_CONCLUDE_WORDS = frozenset({"therefore", "thus", "hence", "consequently", "accordingly"})
_CONCLUDE_PHRASES = re.compile(
    r"\b(?:in conclusion|to conclude|to sum up|to summ?ari[sz]e|in summary|in sum|in short|"
    r"as a result|for this reason|it follows that|all in all)\b",
    re.IGNORECASE,
)
_EVIDENCE = re.compile(
    r"\b(?i:for example|for instance|according to|such as|e\.g\.|studies show|research shows|"
    r"data (?:suggest|show)s?|evidence (?:suggests|shows)|it is written|as (?:it is )?written|"
    r"as recorded|the text states|scripture (?:states|says)|ibid|et al)\b"
    r"|\b(?:[1-3]\s?)?[A-Z][a-z]+\.?\s+\d+:\d+"
    r"|[\"“][^\"“”]{12,}[\"”]"
    r"|" + GAP,  # where a long quotation was taken out before measuring
)
_CLAIM = re.compile(
    r"\b(?:i (?:think|believe|argue|contend|maintain|would argue|am convinced)|"
    r"(?:this|my|our) (?:paper|essay) (?:will )?(?:argues?|contends?|maintains?|claims?)|"
    r"in my (?:opinion|view)|the main point|my point|this is why|that is why|"
    r"this (?:shows|demonstrates|proves|means|implies)|it is (?:clear|evident|obvious) that)\b",
    re.IGNORECASE,
)
_DEONTIC = frozenset({"should", "must", "ought"})


def _contrast_token(t) -> bool:
    w = t.lower_
    if w not in _CONTRAST_WORDS or t.pos_ not in {"CCONJ", "SCONJ", "ADV"}:
        return False
    if t.dep_ not in {"cc", "mark", "advmod", "preconj"}:
        return False
    nxt = t.nbor(1) if t.i + 1 < len(t.doc) else None
    prv = t.nbor(-1) if t.i > 0 else None
    if (
        w == "but"
        and prv is not None  # "But ten minutes helps" opens on a contrast
        and t.i != t.sent.start
        and nxt is not None
        and (nxt.pos_ == "NUM" or nxt.lower_ in {"one", "few", "little"})
    ):
        return False  # "but three ways": only
    if w == "though" and prv is not None and prv.lower_ == "as":
        return False  # "as though": manner
    if w == "however" and nxt is not None and nxt.pos_ in {"ADJ", "ADV"}:
        return False  # "however great": degree
    return True


def _conclude_token(t, sent) -> bool:
    if t.lower_ not in _CONCLUDE_WORDS:
        return False
    if t.i == sent.start:
        return True
    prv = t.nbor(-1)
    return prv.text in {",", ";", ":"} or (prv.i == sent.start and prv.is_punct)


def tag_move_v3(sent) -> str:
    """One sentence span's argument step (see the note above)."""
    text = sent.text.strip()
    if text.rstrip("\"'”’)").endswith("?"):
        return "Q"
    if _CONTRAST_PHRASES.search(text) or any(_contrast_token(t) for t in sent):
        return "K"
    if _CONCLUDE_PHRASES.search(text) or any(_conclude_token(t, sent) for t in sent):
        return "R"
    if _EVIDENCE.search(text):
        return "E"
    root = sent.root
    if _CLAIM.search(text) or any(c.dep_ == "aux" and c.lower_ in _DEONTIC for c in root.children):
        return "C"
    return "N"


def move_sequence_v3(doc: TextDoc) -> list[str]:
    """The step of each sentence (FEATURE_SET=3); [] without spaCy."""
    from .tier2 import _sentence_spans

    if doc.spacy_doc is None:
        return []
    return [tag_move_v3(s) for s in _sentence_spans(doc) if s is not None and len(s)]


def move_opportunities(doc: TextDoc) -> int:
    """fs3: sentences the step tagger read (``features/opportunity.py``)."""
    return len(move_sequence_v3(doc))


def _structural_repetition_v3(doc: TextDoc) -> float:
    """fs3: share of sentences that signal an argument step (see above)."""
    moves = move_sequence_v3(doc)
    if len(moves) < MIN_MOVE_SENTENCES:
        return 0.5
    return sum(1 for m in moves if m != "N") / len(moves)


# ── Profile extraction (for comparison at scoring time) ──────────────────────


def extract_tier9_profile(doc: TextDoc) -> dict[str, object]:
    """Extract the raw move sequence to store as a baseline profile."""
    return {"_argument_sequence_profile": _build_move_sequence(doc)}


# ── Comparison feature ────────────────────────────────────────────────────────


def compute_tier9_comparison(
    sub_profile: dict[str, object],
    baseline_profiles: dict[str, object],
) -> dict[str, float]:
    """
    argument_sequence_likelihood: mean log-likelihood of the submission's
    move sequence under the Markov transition matrix learned from baseline.

    M[i][j] = P(move_j | move_i) — estimated from baseline bigram counts
               with Laplace (add-0.1) smoothing.

    L = (1/T) Σₜ log P(mₜ | mₜ₋₁)   — mean log-prob (∈ (−∞, 0])
    score = clip(1 + L / 3, 0, 1)     — 0→1 scaling (L=0 → 1.0; L=−3 → 0.0)
    """
    # Build transition matrix from all baseline move sequences
    M = np.full((6, 6), 0.1, dtype=np.float64)  # Laplace smoothing
    for seq in baseline_profiles.get("_argument_sequence_profiles", []):
        for a, b in zip(seq, seq[1:], strict=False):
            M[_MOVE_IDX.get(a, 5)][_MOVE_IDX.get(b, 5)] += 1.0
    # Row-normalise → probability distribution
    row_sums = M.sum(axis=1, keepdims=True)
    M = M / row_sums

    sub_seq = sub_profile.get("_argument_sequence_profile", [])
    if len(sub_seq) < 2:
        return {"argument_sequence_likelihood": 0.5}

    # Mean log-probability of the submission's transition sequence
    log_probs = [
        math.log(float(M[_MOVE_IDX.get(a, 5)][_MOVE_IDX.get(b, 5)]) + 1e-9)
        for a, b in zip(sub_seq, sub_seq[1:], strict=False)
    ]
    mean_ll = float(np.mean(log_probs))  # ∈ (−∞, 0]

    # Map to [0,1]: score ≈ 1.0 when L≈0 (highly likely), ≈ 0 when L≤−3
    score = float(np.clip(1.0 + mean_ll / 3.0, 0.0, 1.0))
    return {"argument_sequence_likelihood": score}
