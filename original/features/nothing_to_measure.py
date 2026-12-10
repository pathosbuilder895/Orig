"""
features/nothing_to_measure.py, which habits a paper gave nothing to measure.

Several extractors return a fixed stand-in value when a paper has too few
cases to measure: a share with nothing to divide (``features/opportunity.py``
lists those), a spread or a bunching measure with fewer cases than it needs
(comma splices, hedges, citations), or a whole-paper measure on a paper too
short for it. That stand-in is not a reading of the writer, so the teacher's
pages say "Not enough to compare" instead of comparing it.

Report only: this module is read by ``original/evidence.py`` for the staff
evidence payload and never by scoring. Each count comes from the same helper
the extractor itself uses, so the page and the extractor cannot disagree on
whether there was anything to measure.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import feature_flags as _ff
from . import opportunity
from .preprocess import CitationData, preprocess
from .prosodic import _chiasmus_pairs, _splice_positions
from .tier1 import TextDoc
from .tier3 import _source_integration_parts
from .tier6 import _citation_format_counts
from .tier7 import _hedge_positions

#: prosodic._arc_resolution_score returns 0.5 below this many sentences.
ARC_MIN_SENTENCES = 8
#: tier7.vocabulary_introduction_rate returns 0.5 below this many words.
VOCAB_MIN_WORDS = 20


@dataclass(frozen=True)
class Need:
    """How many cases a habit had, and the fewest its extractor measures."""

    count: Callable[[TextDoc, CitationData], int]
    floor: int = 1


def _per_paragraph_citations(_doc: TextDoc, cd: CitationData) -> int:
    # tier16.citation_density_cv: 0.0 under 2 paragraphs or with no citation.
    counts = cd.citations_per_paragraph
    return int(sum(counts)) if len(counts) >= 2 else 0


NEEDS: dict[str, Need] = {
    code: Need(spec.count, spec.floor) for code, spec in opportunity._BASE_FEATURES.items()
}
NEEDS.update(
    {
        "error_topology_consistency": Need(lambda d, _c: sum(_splice_positions(d).values()), 2),
        "filler_hedge_cluster_rate": Need(lambda d, _c: len(_hedge_positions(d)), 3),
        "signal_verb_entropy": Need(lambda _d, c: sum(c.signal_verb_counts.values())),
        "citation_density_cv": Need(_per_paragraph_citations),
        "citation_style_consistency": Need(lambda d, _c: sum(_citation_format_counts(d).values())),
        "chiasmus_rate": Need(lambda d, _c: _chiasmus_pairs(d)),
        "source_integration_style": Need(lambda d, _c: len(_source_integration_parts(d)[0])),
        "arc_resolution_score": Need(lambda d, _c: len(d.sentences), ARC_MIN_SENTENCES),
        "vocabulary_introduction_rate": Need(lambda d, _c: len(d.lower_words), VOCAB_MIN_WORDS),
    }
)


@_ff.text_cache(maxsize=64)
def unmeasured_codes(text: str) -> frozenset[str]:
    """The habits this text had too few cases to measure.

    Under FEATURE_SET=3 the fs3 opportunity registry already lists every
    habit fs3 leaves out of the comparison (with the fs3 rules and floors),
    so its answer is used as is."""
    if _ff.text_v3():
        return frozenset(opportunity.below_floor(opportunity.opportunity_counts(text)))
    prose, citation_data = preprocess(text)
    doc = TextDoc(prose)
    return frozenset(
        code for code, need in NEEDS.items() if need.count(doc, citation_data) < need.floor
    )
