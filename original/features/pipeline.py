"""
features/pipeline.py — Feature extraction orchestrator.

Runs all twelve tiers and normalises raw values to [0, 1] using
the per-feature bounds in constants.NORM_BOUNDS (under FEATURE_SET=3, the
fs3 bounds of features/norm_v3.py where a habit has one).

Returns a FeatureVector: an ordered dict of normalised values
keyed by the exact feature codes used in the frontend.

Comparison features (COMPARISON_CODES + MUSICAL_COMPARISON_CODES) are NOT
computed here — they require baseline profiles and are computed at scoring
time.  Default value 0.5 (neutral) is inserted as a placeholder.

Tier 12 (catastrophe_index) is computed via a thin wrapper over
tension_arc.analyze_tension_arc(), imported lazily to keep it optional
during unit tests that don't have the full dependency stack.
"""

from __future__ import annotations

import math
import re

import numpy as np

from ..constants import (
    ALL_FEATURE_CODES,
    BASE_FEATURE_CODES,
    DISABLED_FEATURE_GROUPS,
    NORM_BOUNDS,  # noqa: F401  (the dict norm_v3.bounds reads; tests patch it here)
    TIER17_CODES,
    TIER18_CODES,
)
from . import feature_flags as _ff
from .baseline_scope import NOT_COMPUTED_FOR_BASELINES
from .norm_v3 import bounds as _bounds
from .once import prepared
from .opportunity import below_floor as _below_floor
from .opportunity import counts_for as _counts_for
from .preprocess import preprocess  # backmatter strip + citation data
from .prosodic import extract_prosodic  # Tiers 13–15
from .tier1 import TextDoc, extract_tier1
from .tier2 import extract_tier2
from .tier3 import extract_tier3
from .tier4 import extract_tier4, extract_tier4_profiles
from .tier5 import _get_nlp, extract_tier5
from .tier6 import extract_tier6
from .tier7 import extract_tier7, extract_tier7_profiles
from .tier8 import extract_tier8
from .tier9 import compute_tier9_comparison, extract_tier9_profile, extract_tier9_standalone
from .tier10 import compute_tier10_comparison, extract_tier10_profile, extract_tier10_standalone
from .tier11 import compute_tier11_comparison, extract_tier11_profile
from .tier16 import extract_tier16  # Tier 16 — Citation Fingerprint
from .tier17 import extract_tier17  # Tier 17 — Behavioral Biometrics
from .uniformity import extract_uniformity  # Tier 18 — Uniformity


def _normalise(raw: float, code: str) -> float:
    lo, hi = _bounds(code)
    if hi <= lo:
        return 0.0
    return float(np.clip((raw - lo) / (hi - lo), 0.0, 1.0))


# ── Tier 12: Catastrophe Index wrapper ───────────────────────────────────────


def _extract_catastrophe_index(doc: TextDoc) -> float:
    """
    Compute κ = σ(ρ) · (1 − μ(ρ)) from the Tension Arc module and map to [0,1].

    κ is computed by analyze_tension_arc() which already handles short texts
    gracefully (returns κ=0.0 with arc_flag="insufficient_length").

    Normalisation: κ is bounded in [0, 0.5] for typical prose (σ ≤ 0.5,
    1−μ ≤ 1).  We scale by dividing by 0.3 (empirical 90th-percentile value
    for human writing) and clip to [0,1].

    Falls back to 0.5 (neutral) on any import or computation error so that
    tier8–11 remain testable without the full sentence-transformer stack.

    Under FEATURE_SET=3 the per-paragraph resolution comes from how each
    paragraph ends (``_catastrophe_index_v3``), because the tension-arc
    detector found no unresolved tension in 99% of papers.
    """
    if _ff.text_v3():
        return _catastrophe_index_v3(doc)
    try:
        from ..tension_arc import analyze_tension_arc

        result = analyze_tension_arc(doc.text, baseline_kappa=None)
        kappa = result.catastrophe_index
        return float(np.clip(kappa / 0.3, 0.0, 1.0))
    except Exception:
        return 0.5


# The 2026-12-07 review: the tension-arc analysis's syntactic term is ~0 by
# construction (a subordinate clause's head is always in its own sentence), its
# cohesion term needs sentence-transformers (absent in the pilot), and what is
# left only clears the peak bar in a paragraph's first sentences, where it is
# always "resolved", so κ was 0 on 99% of papers. The fs3 reading takes the
# habit's plain meaning, loose ends across paragraphs, from how each paragraph
# ENDS: a paragraph is left open when its last sentence is a question, trails
# off (ends in an ellipsis or a dash), or turns on a contrast (opens with But,
# Yet, However, Still, Nevertheless, Nonetheless, On the other hand) and so
# raises a point the paragraph does not answer (Labov 1972, Language in the
# Inner City, ch. 9: complicating action against resolution). The value is the
# plain share of paragraphs left open (approved 2026-12-18, question 30). Until
# 2026-12-24 it kept the tension-arc formula, spread x (1 - mean), which read 0
# when every paragraph was open, the same as when none was. Needs 3 paragraphs
# of 2 or more sentences.
_OPEN_END = re.compile(r"(\?|\.\s?\.\s?\.|\u2026|\u2014|\u2013|--|\s-)[\"'\u201d\u2019)\]]*\s*$")
_CONTRAST_OPENER = re.compile(
    r"^[\"'\u201c\u2018(\[]*"
    r"(but|yet|however|still|nevertheless|nonetheless|and yet|on the other hand)\b",
    re.I,
)
# The same words doing another job.
_SUBJECT_START = (
    r"(?:i|you|he|she|it|we|they|this|that|these|those|there|the|a|an|my|your|his|her|its|our"
    r"|their|nobody|everyone|many|most|some)\b"
)
_NOT_A_CONTRAST = re.compile(
    r"^[\"'\u201c\u2018(\[]*(?:"
    # "Still water runs deep", "Still holding the rope": no comma and no subject
    rf"still\s+(?!{_SUBJECT_START})"
    # "However hard he tried"
    rf"|however\s+(?!{_SUBJECT_START})"
    r"|however\s+many\b"
    # "However you look at it, the plan failed": a clause, a comma, then the
    # main clause. (After "and", "but", "so" ... it is a contrast after all.)
    rf"|however\s+[^,]+,\s+(?!and\b|but\b|so\b|or\b|which\b|who\b|because\b)"
    r"|yet\s+(?:another|more|again)\b"
    r")",
    re.I,
)
_CATASTROPHE_MIN_PARAGRAPHS = 3
# Nouns that "still" describes when it opens a sentence ("Still waters run
# deep"): things that can lie without moving. The parser reads "Still people
# argue" the same way it reads that, so the noun has to decide.
_LIES_STILL = re.compile(
    r"(?:water|air|lake|pond|pool|sea|wind|night|evening|morning|day|image|picture|photo"
    r"|photograph|frame|shot|life|body)s?",
    re.I,
)
# "But for now", "But for years", "But for example": no thing is taken away.
_BUT_FOR_TIME_OR_REASON = re.compile(
    r"but\s+for\s+(?:now|once|today|tonight|then|(?:(?:a|an|the|this|that|these|those|one|some"
    r"|many|most|several|two|three)\s+)?(?:long\s+|short\s+)?(?:time|times|moment|while|minutes?"
    r"|hours?|days?|weeks?|months?|years?|decades|centuries|part|example|instance|reasons?"
    r"|purposes?|sake))\b",
    re.I,
)
_WOULD_HAVE = re.compile(
    r"(?:\b(?:would|could|might|should)(?:n['\u2019]t|\s+not)?|['\u2019]d)(?:\s+\w+)?\s+have\b",
    re.I,
)


def _however_or_still_contrasts(words) -> bool:
    """``words`` is the parse of a sentence that opens with "however" or
    "still". It is a contrast when the word goes with the sentence's own verb
    ("However scientists disagree"). It is not when it opens a phrase that the
    main clause follows ("However hard he tried, ...", "Still holding the rope,
    he ...") or describes a thing ("Still waters run deep")."""
    first, after = words[0], words[1]
    if after.is_punct:
        return True
    main = first.sent.root
    comma = next((t.i for t in words if t.text == ","), None)
    phrase_first = comma is not None and comma < main.i
    if first.lower_ == "still":
        if _LIES_STILL.fullmatch(after.text) or first.head == after and after.pos_ == "NOUN":
            return False
        # "Still in his coat, he sat down."
        return not (phrase_first and (first.head != main or after.dep_ == "prep"))
    if after.dep_ in {"mark", "prep"} or after.tag_ == "WRB":
        return True  # "However if it rains, we stay": the "if" opens the phrase
    if first.head == after and after.pos_ in {"ADJ", "ADV"}:
        return False  # "However hard he tried he could not lift it."
    if after.lower_ in {"many", "much"}:  # "However many times we asked, she said no."
        return not (phrase_first and any(t.pos_ in {"VERB", "AUX"} for t in words[:comma]))
    return not (phrase_first and first.head != main)


def paragraph_left_open_v3(last_sentence: str) -> bool:
    s = last_sentence.strip()
    if _OPEN_END.search(s):
        return True
    opener = _CONTRAST_OPENER.search(s)
    if opener is None:
        return False
    s = s[opener.start(1) :]
    if re.match(r"but\s+for\b", s, re.I):
        # "But for the rain, we would have won": without the rain.
        return bool(_BUT_FOR_TIME_OR_REASON.match(s)) or not _WOULD_HAVE.search(s)
    if opener.group(1).lower() in {"however", "still"}:
        nlp = _get_nlp()
        if nlp != "unavailable":
            words = nlp(" ".join(s.split()))
            return len(words) < 2 or _however_or_still_contrasts(words)
    return not _NOT_A_CONTRAST.search(s)  # by the wording alone, without a parse


def _catastrophe_index_v3(doc: TextDoc) -> float:
    paras = [p for p in doc.paragraphs if len(p) >= 2]
    if len(paras) < _CATASTROPHE_MIN_PARAGRAPHS:
        return 0.5
    return sum(paragraph_left_open_v3(p[-1]) for p in paras) / len(paras)


# ── Feature extraction ────────────────────────────────────────────────────────


def extract_raw_features(
    text: str,
    keystroke_data: dict | None = None,
) -> dict[str, float]:
    """
    Every base feature's raw value, before ``NORM_BOUNDS``.

    ``extract_features`` is exactly ``_normalise`` over this dict plus the
    comparison placeholders, so the two can never drift apart. The staff
    evidence pages (ADR-013) use the raw values to show plain units.

    Not every value is a measurement. A habit that is switched off (Tier 17
    without keystroke data, Tier 18 while disabled) holds the midpoint of its
    bounds, which reads 0.5 on the 0-1 scale. Under ``FEATURE_SET=3`` so does
    every habit registered in ``opportunity.OPPORTUNITY_FEATURES`` whose paper
    gave it fewer opportunities than its floor ("nothing to measure"), instead
    of the extractor's own placeholder: that placeholder mapped through the
    fs3 bounds could read anywhere on the scale (0.5 for
    ``transition_predictability`` read 1.0; 0.0 for
    ``filler_hedge_cluster_rate`` read 0). ``extract_raw_and_unmeasured``
    also says which habits those are; under v1 and FEATURE_SET=2 nothing
    changes and that set is always empty.
    """
    return extract_raw_and_unmeasured(text, keystroke_data)[0]


def extract_raw_and_unmeasured(
    text: str,
    keystroke_data: dict | None = None,
) -> tuple[dict[str, float], frozenset[str]]:
    """``(extract_raw_features(text), unmeasured)``: ``unmeasured`` names the
    habits set to their bounds midpoint because the paper gave them nothing to
    measure (under ``FEATURE_SET=3`` only; empty otherwise). The opportunity
    counts are read from the same ``preprocess`` output and ``TextDoc`` as the
    extraction, so the text is not prepared or parsed twice."""
    # ── Preprocessing: strip back-matter + clean citations from prose ─────────
    # and build the TextDoc from the clean prose, not the raw text (shared with
    # the opportunity counts and the evidence page: features/once.py)
    _, citation_data, doc = prepared(text)

    raw: dict[str, float] = {}
    raw.update(extract_tier1(doc))
    raw.update(extract_tier2(doc))
    raw.update(extract_tier3(doc))
    raw.update(extract_tier4(doc))
    raw.update(extract_tier5(doc))
    raw.update(extract_tier6(doc, citation_data))
    raw.update(extract_tier7(doc))
    raw.update(extract_tier8(doc))  # Tier 8 — Prosodic Rhythm
    raw.update(extract_tier9_standalone(doc))  # Tier 9 standalone
    raw.update(extract_tier10_standalone(doc))  # Tier 10 standalone
    raw["catastrophe_index"] = _extract_catastrophe_index(doc)  # Tier 12
    raw.update(extract_prosodic(doc))  # Tiers 13–15 (15 features)
    raw.update(extract_tier16(citation_data))  # Tier 16 — Citation Fingerprint

    # FEATURE_SET=3: a registered habit with nothing to measure gets the
    # midpoint of its bounds (0.5 after normalisation), as Tier 17/18 below do
    # when off, never the extractor's placeholder (features/opportunity.py).
    unmeasured: frozenset[str] = frozenset()
    if _ff.text_v3():
        unmeasured = _below_floor(_counts_for(doc, citation_data))
        for code in unmeasured:
            lo, hi = _bounds(code)
            raw[code] = (lo + hi) / 2

    # Tier 18 — Uniformity (second-moment generation-artifact signal)
    # Disabled by default pending gates G2b/G6 (design spec §8). When
    # disabled, features are set to the NORM_BOUNDS midpoint (0.5 after
    # normalisation) so they do not influence the density matrix.
    if "uniformity" not in DISABLED_FEATURE_GROUPS:
        raw.update(extract_uniformity(doc))
    else:
        for code in TIER18_CODES:
            lo, hi = _bounds(code)
            raw[code] = (lo + hi) / 2  # midpoint → 0.5 after normalisation

    # Tier 17 — Behavioral Biometrics (keystroke data from Bbook)
    # Only computed when: (a) keystroke_data is provided AND
    #                     (b) "behavioral" is not in DISABLED_FEATURE_GROUPS.
    # When disabled or absent, features are set to 0.5 (neutral placeholder).
    # The active_feature_mask in state.py will automatically exclude them from
    # the density matrix so they contribute zero noise to the deviation score.
    if keystroke_data and "behavioral" not in DISABLED_FEATURE_GROUPS:
        raw.update(extract_tier17(keystroke_data))
    else:
        for code in TIER17_CODES:
            lo, hi = _bounds(code)
            raw[code] = (lo + hi) / 2  # midpoint → 0.5 after normalisation

    return raw, unmeasured


def extract_features(
    text: str,
    keystroke_data: dict | None = None,
) -> dict[str, float]:
    """
    Extract and normalise all base features from raw text.

    Returns a dict {feature_code: normalised_value ∈ [0,1]}.
    Comparison features (COMPARISON_CODES + MUSICAL_COMPARISON_CODES) are set
    to 0.5 (neutral placeholder) and computed at scoring time.

    Args:
        text:           Raw submission text.
        keystroke_data: Optional Bbook stylemetry JSON (keystrokes, pauses,
                        revisions, deletionRate, wordCount, …).  When provided,
                        Tier 17 behavioral biometric features are computed from
                        this data.  When absent, all Tier 17 features default to
                        0.5 (neutral) so they do not influence the density matrix.

    Preprocessing steps (before feature extraction):
    - Strip bibliography, appendix, and notes sections
    - Extract citation fingerprint data (for Tier 16)
    - Strip parenthetical citations, footnote markers, and block quotes from prose
    """
    raw = extract_raw_features(text, keystroke_data)

    # Normalise base features (Tiers 8–12 standalone already output [0,1];
    # _normalise() is a no-op clip for bounds=(0.0, 1.0))
    result = {code: _normalise(raw[code], code) for code in BASE_FEATURE_CODES}

    # All comparison features: placeholder until scoring time. A past paper's
    # vector is made here, so it never has a value for these; scoring leaves
    # them out of the comparison (features/baseline_scope.py).
    for code in NOT_COMPUTED_FOR_BASELINES:
        result[code] = 0.5

    return result


def extract_profiles(text: str) -> dict[str, object]:
    """
    Extract comparison profiles from raw text.

    Returns a dict of profiles keyed by underscore-prefixed names:
      _char_trigram_profile:       top-200 char trigram frequencies
      _function_word_profile:      top-30 function word frequencies
      _argument_sequence_profile:  List[str] of rhetorical move labels
      _semantic_embeddings:        np.ndarray (N, 384) sentence embeddings
      _error_profile:              Dict[str, float] error rates per 100 words
    """
    prose, _ = preprocess(text)
    doc = TextDoc(prose)
    profiles: dict[str, object] = {}
    profiles.update(extract_tier4_profiles(doc))
    profiles.update(extract_tier7_profiles(doc))
    profiles.update(extract_tier9_profile(doc))  # Tier 9 — argument sequence
    profiles.update(extract_tier10_profile(doc))  # Tier 10 — sentence embeddings
    profiles.update(extract_tier11_profile(doc))  # Tier 11 — error profile
    return profiles


def compute_comparison_features(
    submission_profiles: dict[str, object],
    baseline_profiles: dict[str, object],
) -> dict[str, float]:
    """
    Compute all comparison features between submission and baseline.

    Returns raw values for the two existing char/funcword divergence features.
    Musical comparison features (Tiers 9–11) are computed separately in
    compute_full_features() and are already normalised to [0,1].
    """
    result: dict[str, float] = {}

    # Character trigram profile divergence (KL-divergence, bits)
    sub_trigrams = submission_profiles.get("_char_trigram_profile", {})
    base_trigrams = baseline_profiles.get("_char_trigram_profile", {})
    result["char_trigram_profile_divergence"] = _kl_divergence(sub_trigrams, base_trigrams)

    # Function word profile divergence (KL-divergence, bits)
    sub_fw = submission_profiles.get("_function_word_profile", {})
    base_fw = baseline_profiles.get("_function_word_profile", {})
    result["function_word_profile_divergence"] = _kl_divergence(sub_fw, base_fw)

    return result


def normalise_comparison_features(raw: dict[str, float]) -> dict[str, float]:
    """Normalise raw comparison features to [0, 1]."""
    return {code: _normalise(val, code) for code, val in raw.items()}


def _kl_divergence(p_counts: dict, q_counts: dict) -> float:
    """
    Compute KL-divergence D_KL(P || Q) from frequency count dicts.

    Uses add-1 (Laplace) smoothing to avoid division by zero.
    Returns divergence in bits (log2).
    """
    if not p_counts or not q_counts:
        return 0.0

    # Build unified vocabulary
    all_keys = set(p_counts.keys()) | set(q_counts.keys())
    if not all_keys:  # pragma: no cover — unreachable: p_counts and
        # q_counts are both non-empty here (the guard above already
        # returned otherwise), so their key union can never be empty.
        return 0.0

    # Smoothed probabilities
    p_total = sum(p_counts.values()) + len(all_keys)
    q_total = sum(q_counts.values()) + len(all_keys)

    kl = 0.0
    for key in all_keys:
        p_prob = (p_counts.get(key, 0) + 1) / p_total
        q_prob = (q_counts.get(key, 0) + 1) / q_total
        # The +1 Laplace smoothing guarantees a strictly positive numerator
        # and p_total > 0, so p_prob can never be <= 0 — unreachable False arm.
        if p_prob > 0:  # pragma: no branch
            kl += p_prob * math.log2(p_prob / q_prob)

    return max(kl, 0.0)  # KL should be non-negative


def build_aggregate_baseline_profiles(
    baseline_texts: list[str],
) -> dict[str, object]:
    """
    Build aggregate comparison profiles from multiple baseline texts.

    Dict-type profiles (char trigram, function word) are merged by summing
    frequency counts.  List/array-type profiles (argument sequences, embeddings,
    error profiles) are collected into lists so that Tier 9/10/11 comparison
    functions can access per-sample structure.
    """
    merged: dict[str, object] = {
        # Existing dict-merge profiles
        "_char_trigram_profile": {},
        "_function_word_profile": {},
        # New list-collect profiles (one entry per baseline sample)
        "_argument_sequence_profiles": [],
        "_semantic_embeddings_list": [],
        "_error_profiles": [],
    }

    for text in baseline_texts:
        if not text:
            continue
        profiles = extract_profiles(text)

        # Dict-type: merge by summing counts
        for key in ("_char_trigram_profile", "_function_word_profile"):
            for tok, count in profiles.get(key, {}).items():
                d = merged[key]
                d[tok] = d.get(tok, 0) + count  # type: ignore[index]

        # List-type: append per-sample values
        merged["_argument_sequence_profiles"].append(  # type: ignore[union-attr]
            profiles.get("_argument_sequence_profile", [])
        )
        merged["_semantic_embeddings_list"].append(  # type: ignore[union-attr]
            profiles.get("_semantic_embeddings")
        )
        merged["_error_profiles"].append(  # type: ignore[union-attr]
            profiles.get("_error_profile", {})
        )

    return merged


def compute_full_features(
    text: str,
    baseline_texts: list[str],
    keystroke_data: dict | None = None,
    baseline_indices: list[int] | None = None,
) -> dict[str, float]:
    """
    Extract all features including comparison features.

    This is the end-to-end feature extraction that should be used at
    scoring time when baseline texts are available.

    Args:
        text:             The submission text to extract features from.
        baseline_texts:   List of raw baseline texts for the student.
        keystroke_data:   Optional Bbook stylemetry JSON for Tier 17.
        baseline_indices: Optional list of indices into ``baseline_texts``
                          selecting a contextual cluster (Phase 4 baseline
                          matching). When ``None`` (default), all baseline
                          texts are used — preserves Phase 1 behaviour.
                          When ``[]`` (anchor-only fallback), comparison
                          features are computed against an empty cluster
                          (i.e. comparison features stay at the 0.5 neutral
                          placeholder set by ``extract_features``).

    Returns:
        Complete feature dict with all FEATURE_DIM features normalised to [0,1].
    """
    # Extract base features (comparison features set to 0.5 placeholder)
    features = extract_features(text, keystroke_data=keystroke_data)

    # Phase 4 cluster filter: when an index list is supplied, slice
    # baseline_texts down to the matched cluster. None preserves the legacy
    # path; [] yields anchor-only fallback (no comparison features computed).
    if baseline_indices is not None:
        baseline_texts = [
            baseline_texts[i] for i in baseline_indices if 0 <= i < len(baseline_texts)
        ]

    # FEATURE_SET=3: the seven comparison habits count what their names say
    # (features/comparison_v3.py). Off: the v1 path below, unchanged.
    if baseline_texts and _ff.text_v3():
        from .comparison_v3 import compare

        features.update(compare(text, baseline_texts))
        return features

    # If we have baseline texts, compute real comparison features
    if baseline_texts:
        sub_profiles = extract_profiles(text)
        base_profiles = build_aggregate_baseline_profiles(baseline_texts)

        # Existing char-trigram and function-word divergence features
        raw_comparison = compute_comparison_features(sub_profiles, base_profiles)
        features.update(normalise_comparison_features(raw_comparison))

        # New musical comparison features (Tiers 9–11) — already normalised to [0,1]
        features.update(compute_tier9_comparison(sub_profiles, base_profiles))
        features.update(compute_tier10_comparison(sub_profiles, base_profiles))
        features.update(compute_tier11_comparison(sub_profiles, base_profiles))

    return features


def feature_vector(
    text: str,
    keystroke_data: dict | None = None,
) -> np.ndarray:
    """
    Extract features and return as a numpy array of shape (FEATURE_DIM,).
    Order is determined by ALL_FEATURE_CODES.
    """
    feats = extract_features(text, keystroke_data=keystroke_data)
    return np.array([feats[c] for c in ALL_FEATURE_CODES], dtype=np.float64)
