"""
features/opportunity.py, how many chances a text gave a measurement to occur.

Some measurements are shares: "that" uses over ("that" + "which") uses,
first-person pronouns over all personal pronouns. When a text has no eligible
place at all, the extractor has nothing to divide and returns a placeholder
(0.5 for most, 0.0 for some). That placeholder is not a measurement, and 0.5
is also a real value ("balanced"), so the number alone cannot say which it is.

This module reports the denominator. ``score()`` uses it, under
``OPPORTUNITY_MASK`` (off by default), to leave a measurement out of the
comparison for a paper that gave it no chance to occur, instead of comparing
the placeholder with the student's real past values.

Each count comes from the same helper the extractor itself divides by, so the
two cannot drift apart. Under v1 and FEATURE_SET=2 only the paper being scored
is covered: past-paper vectors are stored without their counts, so a
placeholder inside a student's history still enters that student's mean and
spread (a known limit, recorded in docs/research/2026-11-10-opportunity-mask.md).
Under a FEATURE_SET=3 measurement both sides are covered, always: the score
route applies the mask whatever OPPORTUNITY_MASK says, and each stored fs3
measurement carries its ``below_floor`` habits (``BaselineSample.extra_unmeasured``),
which ``original/measurement.py`` leaves out of the past-paper mean and spread.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

import numpy as np

from ..constants import (
    ALL_FEATURE_CODES,
    BASE_FEATURE_CODES,
    FEATURE_DIM,
    TIER17_CODES,
    TIER18_CODES,
)
from . import feature_flags as _ff
from . import prosodic, tier3, tier5, tier6, tier7, tier9, tier10, tier16
from . import tier2 as tier2_mod
from .once import once_with, prepared
from .preprocess import CitationData
from .prosodic import _polysyndeton_counts, _pronoun_ambiguity_counts
from .tier1 import TextDoc
from .tier2 import _find_discourse_markers, paragraph_topic_flags
from .tier3 import _epistemic_counts, _personal_pronoun_count
from .tier6 import _abbreviation_counts, _that_which_counts


@dataclass(frozen=True)
class OpportunityFeature:
    """One share-type measurement and the count it is a share of.

    count       : (prose doc, citation data) -> number of opportunities.
    placeholder : the raw value the extractor returns with no opportunities.
    floor       : the fewest opportunities the extractor itself treats as a
                  measurement (1 unless the entry says otherwise).
    """

    count: Callable[[TextDoc, CitationData], int]
    placeholder: float
    floor: int = 1


def _marker_count(doc: TextDoc, _cd: CitationData) -> int:
    """Linking uses the four family shares divide by: the first use of each
    different marker, or under FEATURE_SET=3 every linking use, by the same
    ``lexicon_v2.marker_uses_v3`` the shares count with (handed the paper's own
    parse first, as ``tier2._share_parse`` does, so both read one parse)."""
    if _ff.text_v3():
        from .lexicon_v2 import marker_uses_v3, remember_parse

        remember_parse(doc.clean, doc.spacy_doc)
        return len(marker_uses_v3(doc.clean))
    return len(_find_discourse_markers(doc.clean))


_BASE_FEATURES: dict[str, OpportunityFeature] = {
    # Choices between two forms.
    "that_which_ratio": OpportunityFeature(lambda d, _c: sum(_that_which_counts(d)), 0.5),
    "epistemic_certainty_ratio": OpportunityFeature(lambda d, _c: sum(_epistemic_counts(d)), 0.5),
    "abbreviation_tendency": OpportunityFeature(lambda d, _c: sum(_abbreviation_counts(d)), 0.5),
    "polysyndeton_ratio": OpportunityFeature(lambda d, _c: sum(_polysyndeton_counts(d)), 0.5),
    # Shares of a category.
    "additive_ratio": OpportunityFeature(_marker_count, 0.0),
    "adversative_ratio": OpportunityFeature(_marker_count, 0.0),
    "causal_ratio": OpportunityFeature(_marker_count, 0.0),
    "temporal_ratio": OpportunityFeature(_marker_count, 0.0),
    "first_person_ratio": OpportunityFeature(lambda d, _c: _personal_pronoun_count(d), 0.0),
    "pronoun_ambiguity_rate": OpportunityFeature(
        lambda d, _c: _pronoun_ambiguity_counts(d)[1], 0.5
    ),
    # Habits of citing, which need citations to exist.
    "signal_verb_assertiveness": OpportunityFeature(
        lambda _d, c: len(c.signal_verb_assertiveness_scores), 0.5
    ),
    "source_loyalty_index": OpportunityFeature(lambda _d, c: len(c.cited_authors), 0.5, floor=3),
    "ibid_usage_rate": OpportunityFeature(
        lambda _d, c: c.paren_citation_count + c.footnote_marker_count, 0.0
    ),
    "citation_position_pref": OpportunityFeature(lambda _d, c: len(c.citation_positions), 0.5),
}


def _paragraphs_counted(doc: TextDoc, _cd: CitationData) -> int:
    """Paragraphs ``tier2.paragraph_topic_share`` divides by under FEATURE_SET=3."""
    return sum(1 for f in paragraph_topic_flags(doc) if f is not None)


def _v3_citations(code: str) -> Callable[[TextDoc, CitationData], int]:
    return lambda _d, c: tier16.citation_opportunities(c).get(code, 0)


def _paragraphs_of_two(doc: TextDoc, _cd: CitationData) -> int:
    """Paragraphs ``pipeline._catastrophe_index_v3`` reads (2+ sentences)."""
    return sum(1 for p in doc.paragraphs if len(p) >= 2)


def _words(doc: TextDoc, _cd: CitationData) -> int:
    return doc.word_count


def _whole_sentences(doc: TextDoc, _cd: CitationData) -> int:
    """Sentences the length habits read: none that a removed quotation cut."""
    return sum(doc.whole)


def _parsed_words(doc: TextDoc, _cd: CitationData) -> int:
    sp = doc.spacy_doc
    if sp is None or not any(tier5._is_word(t) for t in sp):
        return 0
    return doc.word_count


def _parsed_sentences(doc: TextDoc, _cd: CitationData) -> int:
    sp = doc.spacy_doc
    return len(tier5._sentences_v3(sp)) if sp is not None else 0


def _tag_grams(doc: TextDoc, n: int) -> int:
    if doc.spacy_doc is None:
        return 0
    return sum(max(0, sum(tier5._is_word(t) for t in s) - n + 1) for s in doc.spacy_doc.sents)


def _rhythm_counts(doc: TextDoc) -> list[int]:
    if not hasattr(doc, "_stress_lengths"):
        doc._stress_lengths = [
            len(prosodic.sentence_stress_v3(s)) for s in prosodic.rhythm_sentences(doc) if s
        ]
    return doc._stress_lengths


#: Shares that only have a "nothing to measure" case under FEATURE_SET=3.
#: ``paragraph_topic_position`` there leaves out blocks that are not prose
#: paragraphs (``tier2._not_a_prose_paragraph``) and returns 0.5 when none is
#: left; under v1 and FEATURE_SET=2 it divides by every block, of which there
#: is always at least one, so it is never a placeholder and is not registered.
_V3_FEATURES: dict[str, OpportunityFeature] = {
    "paragraph_topic_position": OpportunityFeature(_paragraphs_counted, 0.5),
    # A paper with one paragraph (or only list items) has no average.
    "avg_paragraph_length": OpportunityFeature(
        lambda d, _c: len(tier2_mod.paragraph_sentence_counts(d)), 0.0, tier2_mod.MIN_PARAGRAPHS
    ),
    # That vs. which (habit audit 2026-12-10): a share read off one to four
    # relative clauses is noise, so it needs five "that" + "which" clauses.
    "that_which_ratio": OpportunityFeature(
        lambda d, _c: sum(_that_which_counts(d)), 0.5, floor=tier6.THAT_WHICH_MIN_CLAUSES_V3
    ),
    # Whole-paper habits rewritten under FEATURE_SET=3 (2026-12-07): each
    # returns ``placeholder`` when its count is below ``floor``.
    # Citing (tier16.citation_opportunities).
    "signal_verb_entropy": OpportunityFeature(
        _v3_citations("signal_verb_entropy"), 0.0, floor=tier16.V3_MIN_SIGNAL_VERBS
    ),
    "signal_verb_assertiveness": OpportunityFeature(
        _v3_citations("signal_verb_assertiveness"), 0.5, floor=tier16.V3_MIN_SIGNAL_VERBS
    ),
    "source_loyalty_index": OpportunityFeature(
        _v3_citations("source_loyalty_index"), 0.5, floor=tier16.V3_MIN_CITATIONS
    ),
    "citation_position_pref": OpportunityFeature(
        _v3_citations("citation_position_pref"), 0.5, floor=tier16.V3_MIN_CITATIONS
    ),
    "citation_density_cv": OpportunityFeature(
        _v3_citations("citation_density_cv"), 0.0, floor=tier16.V3_MIN_CITATIONS
    ),
    "paraphrase_density": OpportunityFeature(
        _v3_citations("paraphrase_density"), 0.0, floor=tier16.V3_MIN_CITATIONS
    ),
    "ibid_usage_rate": OpportunityFeature(
        _v3_citations("ibid_usage_rate"), 0.0, floor=tier16.V3_MIN_NOTES
    ),
    "citation_style_consistency": OpportunityFeature(
        lambda d, c: sum(tier6.citation_format_counts(d, c).values()),
        0.0,
        floor=tier6.MIN_CITATIONS,
    ),
    # Distribution habits (tier7).
    "burstiness": OpportunityFeature(
        lambda d, _c: tier7.burstiness_opportunities(d), 1.0, tier7.V3_MIN_SENTENCES
    ),
    "repetition_gap_entropy": OpportunityFeature(
        lambda d, _c: tier7.repetition_opportunities(d), 0.0, tier7.V3_MIN_REPEATED_WORDS
    ),
    "transition_predictability": OpportunityFeature(
        lambda d, _c: tier7.transition_opportunities(d), 0.5
    ),
    "filler_hedge_cluster_rate": OpportunityFeature(
        lambda d, _c: tier7.hedge_opportunities(d), 0.0, tier7.V3_MIN_HEDGED_SENTENCES
    ),
    # Structure.
    "list_marker_preference": OpportunityFeature(
        lambda d, _c: sum(tier6.list_item_counts(d)), 0.0, floor=tier6.MIN_LIST_ITEMS
    ),
    "sentence_opener_variety": OpportunityFeature(
        lambda d, _c: tier2_mod.opener_opportunities(d), 0.0, tier2_mod.MIN_OPENER_SENTENCES
    ),
    "thematic_progression_score": OpportunityFeature(
        lambda d, _c: len(tier2_mod.thematic_pairs(d)), 0.5, tier2_mod.MIN_THEMATIC_PAIRS
    ),
    "semantic_field_dispersion": OpportunityFeature(
        lambda d, _c: len(tier10.sentence_content_bags(d)), 0.5, tier10.MIN_SPREAD_SENTENCES
    ),
    # Rhythm and errors.
    "catastrophe_index": OpportunityFeature(_paragraphs_of_two, 0.5, 3),
    "error_topology_consistency": OpportunityFeature(
        lambda d, _c: len(prosodic.splice_positions_v3(d)), 0.5, 4
    ),
    "article_omission_rate": OpportunityFeature(
        lambda d, _c: prosodic.article_noun_sites(d)[1], 0.0, 10
    ),
    # Renamed under FEATURE_SET=3 to what each one measures (2026-12-08).
    # Pronouns: the third-person pronouns read (the base entry's count is
    # the same helper, which switches to them under FEATURE_SET=3).
    "pronoun_ambiguity_rate": OpportunityFeature(
        lambda d, _c: prosodic._pronoun_ambiguity_counts(d)[1], 0.5
    ),
    "semantic_field_concentration": OpportunityFeature(
        lambda d, _c: sum(prosodic.noun_lemma_counts(d).values()),
        0.5,
        prosodic.MIN_SIMPSON_NOUNS,
    ),
    "structural_centrist_penalty": OpportunityFeature(
        lambda d, _c: tier9.move_opportunities(d), 0.5, tier9.MIN_MOVE_SENTENCES
    ),
    # Sources (2026-12-09): a paper that reads as a story gives appeals to
    # authority no chance (tier3.authority_opportunities); any other paper
    # counts its words, so only a story is reported unmeasured.
    "appeal_to_authority_density": OpportunityFeature(
        lambda d, _c: tier3.authority_opportunities(d), 0.0
    ),
}


# Missing input and missing tools must be distinguishable from a measured
# zero in the report, the current vector and a stored baseline. Register the
# actual units where a helper has its own minimum, and use eligible words
# as the last-resort exposure for the remaining word-based measurements.
_V3_FEATURES.update(
    {
        "passive_voice_ratio": OpportunityFeature(_parsed_sentences, 0.0),
        "function_word_ratio": OpportunityFeature(_parsed_words, 0.0),
        "noun_verb_ratio": OpportunityFeature(lambda d, _c: tier5.noun_verb_counts_v3(d)[1], 3.0),
        "pos_bigram_entropy": OpportunityFeature(lambda d, _c: _tag_grams(d, 2), 0.0),
        "pos_trigram_entropy": OpportunityFeature(lambda d, _c: _tag_grams(d, 3), 0.0),
        "clause_depth_mean": OpportunityFeature(_parsed_sentences, 3.0),
        "subordination_ratio": OpportunityFeature(_parsed_sentences, 0.0),
        "chiasmus_rate": OpportunityFeature(_parsed_sentences, 0.0, 4),
        "vocabulary_introduction_rate": OpportunityFeature(
            _words, 0.5, tier7.V3_MIN_WHOLE_WORDS + 1
        ),
        "breath_group_regularity": OpportunityFeature(
            lambda d, _c: len(prosodic.breath_groups_v3(d)), 0.5, prosodic._BREATH_MIN_GROUPS
        ),
        "mean_sentence_length": OpportunityFeature(_whole_sentences, 0.0),
        "arc_resolution_score": OpportunityFeature(
            _whole_sentences, 0.5, prosodic._ARC_MIN_SENTENCES
        ),
        "metric_flatness_score": OpportunityFeature(
            lambda d, _c: len(prosodic.paragraph_stress_densities(d)),
            0.5,
            prosodic._FLATNESS_MIN_PARAGRAPHS,
        ),
        "clausula_type_consistency": OpportunityFeature(
            lambda d, _c: len(prosodic.closing_words_v3(d)), 0.5, prosodic.MIN_ENDINGS
        ),
        "clausula_shape_preference": OpportunityFeature(
            lambda d, _c: sum(
                len(prosodic.sentence_stress_v3(s)) >= 4 for s in prosodic.closing_words_v3(d)
            ),
            0.5,
            prosodic.MIN_ENDINGS,
        ),
        "clausulae_consistency": OpportunityFeature(
            lambda d, _c: len(prosodic.closing_words_v3(d)), 0.5, prosodic.MIN_ENDINGS
        ),
        "breath_group_variance": OpportunityFeature(
            lambda d, _c: sum(
                bool(s) for s, ok in zip(prosodic.rhythm_sentences(d), d.whole, strict=True) if ok
            ),
            0.5,
            2,
        ),
        "stress_entropy_unigram": OpportunityFeature(lambda d, _c: sum(_rhythm_counts(d)), 0.5),
        "stress_entropy_bigram": OpportunityFeature(
            lambda d, _c: sum(max(0, n - 1) for n in _rhythm_counts(d)), 0.5
        ),
        "vowel_sonority_ratio": OpportunityFeature(
            lambda d, _c: _words(d, _c) if prosodic.sounds_available() else 0, 0.5
        ),
        "latinate_ratio": OpportunityFeature(_words, 0.5),
        "perplexity_proxy": OpportunityFeature(
            lambda d, _c: tier7.frequency_exposure(d), 0.0, tier7.V3_MIN_WORD_CHOICES
        ),
    }
)
for _code in (
    "pronoun_reference_density",
    "lexical_chain_density",
    "cohesion_device_ratio",
    "adjective_rate",
    "adverb_rate",
    "comma_splice_rate",
    "nominalization_density",
):
    _V3_FEATURES[_code] = OpportunityFeature(_parsed_words, 0.0)
for _code in BASE_FEATURE_CODES:
    if (
        _code not in _BASE_FEATURES
        and _code not in TIER17_CODES + TIER18_CODES
        and _code != "sentence_length_variance"
    ):
        _V3_FEATURES.setdefault(_code, OpportunityFeature(_words, 0.0))


#: Habits never compared under FEATURE_SET=3, whatever the paper. Not in the
#: registry above (there is no count and no extractor placeholder), but
#: ``below_floor`` and ``mask_from_counts`` report them unmeasured, so the
#: pipeline puts the bounds midpoint in their place, every stored fs3
#: measurement lists them in ``extra_unmeasured`` and the score leaves them out.
#: ``sentence_length_variance`` (habit audit 2026-12-10): the raw variance of
#: sentence length grows with the mean length, and the part that does not is
#: "Mix of short and long" (``burstiness``, under fs3 a coefficient of
#: variation of the same lengths), so comparing both counts one habit twice.
#: The other six (2026-12-23) failed a check on counting rules 5, and the owner
#: had approved dropping each one
#: (docs/research/2026-12-23-habits-no-longer-compared.md). The counters were
#: repaired on 2026-12-24, and these reasons still hold for them:
#: ``breath_group_variance`` repeats the mix of sentence lengths;
#: ``metric_flatness_score`` is mostly chance in a paper of ordinary length;
#: ``semantic_field_dispersion`` disagrees with the reference count of what it is
#: named for; mirrored words (``chiasmus_rate``) are so rare that almost every
#: paper reads 0; the assignment decides whether there is a list
#: (``list_marker_preference``), and with the few citations most papers have,
#: whether they bunch (``citation_density_cv``) is mostly chance.
#: Since 2026-12-24 (docs/research/2026-12-24-every-habit-checked.md) four more:
#: bunched comma splices (``error_topology_consistency``: no paper of 444 held
#: the four splices it needs), piled-up softening words
#: (``filler_hedge_cluster_rate``: about 1 paper in 5 has enough), the kind of
#: ending (``conclusion_strategy_score``: one chance per paper and four possible
#: values), and missing articles (``article_omission_rate``: finds under half of
#: them, and mostly marks students who are learning English).
#: They all stay in ALL_FEATURE_CODES (the order of the vector never changes),
#: and v1 and FEATURE_SET=2 compare them as before.
SET_ASIDE_V3: frozenset[str] = frozenset(
    {
        "sentence_length_variance",
        "breath_group_variance",
        "chiasmus_rate",
        "citation_density_cv",
        "list_marker_preference",
        "metric_flatness_score",
        "semantic_field_dispersion",
        "article_omission_rate",
        "conclusion_strategy_score",
        "error_topology_consistency",
        "filler_hedge_cluster_rate",
    }
)


def _set_aside() -> frozenset[str]:
    return SET_ASIDE_V3 if _ff.text_v3() else frozenset()


class _Registry(Mapping):
    """The registered features for the measurement in force: the base set,
    plus ``_V3_FEATURES`` while ``feature_flags.text_v3()`` is on. Read at
    every lookup, so ``feature_flags.measuring`` switches it, and under v1 and
    FEATURE_SET=2 it is exactly the base set (byte-identical counts and mask)."""

    def _current(self) -> dict[str, OpportunityFeature]:
        return {**_BASE_FEATURES, **_V3_FEATURES} if _ff.text_v3() else _BASE_FEATURES

    def __getitem__(self, code: str) -> OpportunityFeature:
        return self._current()[code]

    def __iter__(self) -> Iterator[str]:
        return iter(self._current())

    def __len__(self) -> int:
        return len(self._current())


OPPORTUNITY_FEATURES: Mapping[str, OpportunityFeature] = _Registry()

_INDEX = {code: i for i, code in enumerate(ALL_FEATURE_CODES)}


def counts_for(doc: TextDoc, citation_data: CitationData) -> dict[str, int]:
    """{feature code: opportunities} for every registered feature, read from an
    already prepared paper (``preprocess``'s prose as a ``TextDoc`` and its
    citation data), so a caller that has them does not parse the text again.
    Counted once for a paper prepared by ``once.prepared``."""
    return once_with(
        doc,
        citation_data,
        lambda: {
            code: int(spec.count(doc, citation_data)) for code, spec in OPPORTUNITY_FEATURES.items()
        },
    )


def opportunity_counts(text: str) -> dict[str, int]:
    """{feature code: opportunities in this text} for every registered feature."""
    _, citation_data, doc = prepared(text)
    return counts_for(doc, citation_data)


def below_floor(counts: Mapping[str, int]) -> frozenset[str]:
    """The registered features ``counts`` gives fewer opportunities than their
    floor (at least 1): the ones whose extractor returned its placeholder,
    plus under FEATURE_SET=3 the habits in ``SET_ASIDE_V3``.
    The same rule as ``mask_from_counts`` at its default ``min_count=1``."""
    return _set_aside() | frozenset(
        code for code, spec in OPPORTUNITY_FEATURES.items() if counts[code] < max(1, spec.floor)
    )


def mask_from_counts(counts: dict[str, int], min_count: int = 1) -> np.ndarray:
    """Boolean vector, True where a registered feature was not measured.

    A feature is not measured when its count is below ``min_count`` or below
    the extractor's own floor, whichever is higher. ``min_count=1`` (the
    default) marks only the zero-opportunity case, which is the fault repair.
    Higher values are a research setting, not a default: see the research
    note for why a threshold must not be tuned on the data it is reported on.
    """
    if min_count < 1:
        raise ValueError("min_count must be at least 1")
    mask = np.zeros(FEATURE_DIM, dtype=bool)
    for code, spec in OPPORTUNITY_FEATURES.items():
        if counts[code] < max(min_count, spec.floor):
            mask[_INDEX[code]] = True
    for code in _set_aside():
        mask[_INDEX[code]] = True
    return mask


def unmeasured_mask(text: str, min_count: int = 1) -> np.ndarray:
    """Convenience: ``mask_from_counts(opportunity_counts(text), min_count)``."""
    return mask_from_counts(opportunity_counts(text), min_count)
