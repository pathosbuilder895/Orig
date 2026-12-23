"""Eighteen short papers that keep watch over the live counters.

``tests/fixtures/golden/`` holds short papers written for this test (no
student, no published text). Together they push the habits Original compares
off the ends of their scales, where the older fixed example could not see a
fault in 34 of them.

Three checks:

* every compared habit of every paper still reads the number stored in
  ``values_v1.json``;
* every compared habit reads somewhere between the ends of its scale in at
  least two papers (``BLIND`` names any that do not);
* changes to a text that should not matter (curly marks, spacing, a name)
  move exactly the habits listed in ``KNOWN_TO_MOVE``. Those lists are faults
  that exist today, written down. A repair makes a list shorter, and the test
  then fails until the list is shortened too.

A fixed example records what the code does, not whether it is right. After a
counting change that was meant, rewrite the numbers and read the diff:

    python tests/test_golden_papers.py --write
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # run as a script
    sys.path.insert(0, str(ROOT))

from original import tension_arc  # noqa: E402
from original.constants import (  # noqa: E402
    ALL_FEATURE_CODES,
    DISABLED_FEATURE_GROUPS,
    FEATURE_GROUPS,
)
from original.features import tier10  # noqa: E402
from original.features.baseline_scope import NOT_COMPUTED_FOR_BASELINES  # noqa: E402
from original.features.pipeline import _normalise, extract_raw_features  # noqa: E402

GOLDEN = Path(__file__).parent / "fixtures" / "golden"
VALUES = GOLDEN / "values_v1.json"
PAPERS = {p.stem: p.read_text(encoding="utf-8") for p in sorted(GOLDEN.glob("*.txt"))}

COMPARED = [
    c
    for c in ALL_FEATURE_CODES
    if c not in NOT_COMPUTED_FOR_BASELINES
    and not any(c in FEATURE_GROUPS[g] for g in DISABLED_FEATURE_GROUPS)
]

#: Raw values must agree to about six digits: room for a different processor's
#: rounding, none for a different count.
REL_TOL, ABS_TOL = 1e-6, 1e-6

#: Compared habits the papers cannot watch, each with the reason.
BLIND: dict[str, str] = {}

FLAGS = (
    "FEATURE_SET",
    "MATTER_SPLITTER_ENABLED",
    "PARAGRAPH_BREAKS_ENABLED",
    "QUOTE_STRIP_ENABLED",
    "PAPER_PROFILE_ENABLED",
)


@pytest.fixture(scope="module", autouse=True)
def live_counters():
    """The live measurement as the pilot runs it: every counting switch off and
    no sentence-transformers, whatever this machine has installed."""
    pytest.importorskip("en_core_web_sm")
    with pytest.MonkeyPatch.context() as m:
        for flag in FLAGS:
            m.delenv(flag, raising=False)
        m.setattr(tier10, "_st_model", None)
        m.setattr(tier10, "_st_failed", True)
        m.setattr(tension_arc, "_embedder", None)
        m.setattr(tension_arc, "_embedder_available", False)
        m.setattr(tension_arc, "_get_embedder", lambda: None)
        yield


def _raw(text: str) -> dict[str, float]:
    raw = extract_raw_features(text)
    return {c: float(raw[c]) for c in COMPARED}


@pytest.fixture(scope="module")
def measured(live_counters) -> dict[str, dict[str, float]]:
    return {name: _raw(text) for name, text in PAPERS.items()}


def _scale(raw: dict[str, float]) -> dict[str, float]:
    return {c: _normalise(v, c) for c, v in raw.items()}


# ── The numbers ──────────────────────────────────────────────────────────────


def test_there_are_ninety_compared_habits_and_eighteen_papers():
    assert (len(COMPARED), len(PAPERS)) == (90, 18)


def test_every_habit_of_every_paper_reads_its_stored_number(measured):
    stored = json.loads(VALUES.read_text(encoding="utf-8"))
    assert stored.keys() == measured.keys()
    wrong = []
    for name, now in measured.items():
        assert stored[name].keys() == now.keys(), name
        wrong += [
            f"{name}: {code} was {stored[name][code]}, is {value}"
            for code, value in now.items()
            if not math.isclose(value, stored[name][code], rel_tol=REL_TOL, abs_tol=ABS_TOL)
        ]
    assert not wrong, "\n".join(wrong)


def test_every_compared_habit_moves_in_at_least_two_papers(measured):
    """Moves: reads between the ends of its scale and off the 0.5 stand-in,
    with two different values."""
    scaled = [_scale(raw) for raw in measured.values()]
    blind = {
        code
        for code in COMPARED
        if len({round(s[code], 6) for s in scaled if 0.001 < s[code] < 0.999 and s[code] != 0.5})
        < 2
    }
    assert blind == set(BLIND)


# ── Changes that should not matter ───────────────────────────────────────────

#: The papers the changes are tried on: contractions, quotations, citations,
#: notes, dashes, a list, names.
TRIED_ON = (
    "01_school_lunch",
    "03_sources_in_brackets",
    "04_footnotes_and_ibid",
    "07_run_together_story",
    "10_letter_with_dashes",
    "12_book_response",
    "14_faith_essay",
    "18_garden_club_minutes",
)

#: A habit "moves" when it changes by more than this on its 0-1 scale.
MOVED = 0.01


def _every(n: int, pattern: str, new: str, text: str) -> str:
    """Replace every n-th match of ``pattern``."""
    seen = iter(range(1, len(text) + 1))
    return re.sub(pattern, lambda m: new if next(seen) % n == 0 else m.group(0), text)


def curly_marks(text: str) -> str:
    text = re.sub(r'(^|[\s(\-])"', "\\1\u201c", text)
    return text.replace('"', "\u201d").replace("'", "\u2019")


def two_spaces_after_a_sentence(text: str) -> str:
    return re.sub(r"([.!?]) (?=\S)", r"\1  ", text)


def no_break_spaces(text: str) -> str:
    return _every(10, r"(?<=\S) (?=\S)", "\u00a0", text)


def hidden_characters(text: str) -> str:
    """What a paste from a web page or PDF carries: a byte-order mark, soft
    hyphens inside long words, zero-width spaces between words."""
    text = re.sub(r"\b([a-z]{4})([a-z]{4,})\b", "\\1\u00ad\\2", text)
    return "\ufeff" + _every(10, r"(?<=[a-z]) (?=[a-z])", " \u200b", text)


#: Each name for another of the same length and number of syllables.
NAMES = {
    "Carter": "Parker",
    "Lopez": "Gomez",
    "Hughes": "Barnes",
    "Brandt": "Schwab",
    "Reed": "Webb",
    "Bell": "Ward",
    "Tom": "Ben",
    "Sam": "Joe",
    "Hall": "Ford",
    "Ellen": "Helen",
    "Ortiz": "Munoz",
    "Lind": "Berg",
    "Carl": "Mark",
}


def another_name(text: str) -> str:
    return re.sub(r"\b(" + "|".join(NAMES) + r")\b", lambda m: NAMES[m.group(1)], text)


def no_capitals(text: str) -> str:
    return text.lower()


CHANGES = {
    f.__name__: f
    for f in (
        curly_marks,
        two_spaces_after_a_sentence,
        no_break_spaces,
        hidden_characters,
        another_name,
        no_capitals,
    )
}

#: Faults of the live counters, 2026-12-22: the habits each change moves today
#: though the writer wrote the same words. Never add to a list to go green.
KNOWN_TO_MOVE: dict[str, set[str]] = {
    "curly_marks": {
        "adverb_rate",
        "arc_resolution_score",
        "avg_word_length",
        "breath_group_variance",
        "clause_depth_mean",
        "cohesion_device_ratio",
        "comma_rate",
        "contraction_rate",
        "dash_rate",
        "discourse_marker_density",
        "filler_hedge_cluster_rate",
        "first_person_ratio",
        "function_word_ratio",
        "hapax_legomena_rate",
        "hedging_density",
        "mean_sentence_length",
        "modal_verb_ratio",
        "paragraph_topic_position",
        "perplexity_proxy",
        "pos_trigram_entropy",
        "pronoun_reference_density",
        "punctuation_diversity",
        "quote_rate",
        "repetition_gap_entropy",
        "sentence_length_variance",
        "stop_word_ratio",
        "stress_entropy_bigram",
        "stress_entropy_unigram",
        "transition_density",
        "type_token_ratio",
        "vocabulary_introduction_rate",
    },
    "two_spaces_after_a_sentence": set(),
    "no_break_spaces": set(),
    "hidden_characters": {
        "adjective_rate",
        "adverb_rate",
        "appeal_to_authority_density",
        "arc_resolution_score",
        "article_omission_rate",
        "assertion_density",
        "avg_word_length",
        "burstiness",
        "catastrophe_index",
        "char_trigram_entropy",
        "chiasmus_rate",
        "claim_density",
        "clause_depth_mean",
        "clausula_shape_preference",
        "clausula_type_consistency",
        "clausulae_consistency",
        "cohesion_device_ratio",
        "comma_rate",
        "conclusion_strategy_score",
        "contraction_rate",
        "dash_rate",
        "discourse_marker_density",
        "epistemic_certainty_ratio",
        "filler_hedge_cluster_rate",
        "function_word_ratio",
        "hapax_legomena_rate",
        "hedging_density",
        "latinate_ratio",
        "lexical_chain_density",
        "mean_sentence_length",
        "metric_flatness_score",
        "modal_verb_ratio",
        "nominalization_density",
        "noun_verb_ratio",
        "paragraph_topic_position",
        "paraphrase_density",
        "parenthetical_rate",
        "passive_voice_ratio",
        "perplexity_proxy",
        "pos_bigram_entropy",
        "pos_trigram_entropy",
        "pronoun_ambiguity_rate",
        "quote_rate",
        "repetition_gap_entropy",
        "semicolon_colon_rate",
        "sentence_length_variance",
        "sentence_opener_variety",
        "signal_verb_assertiveness",
        "signal_verb_entropy",
        "source_integration_style",
        "stop_word_ratio",
        "stress_entropy_bigram",
        "stress_entropy_unigram",
        "structural_centrist_penalty",
        "subordination_ratio",
        "that_which_ratio",
        "thematic_progression_score",
        "theological_register_score",
        "transition_density",
        "transition_predictability",
        "type_token_ratio",
        "vocabulary_introduction_rate",
        "vowel_sonority_ratio",
    },
    # vowel_sonority_ratio is fair: the new names hold other letters.
    "another_name": {
        "adjective_rate",
        "clause_depth_mean",
        "vowel_sonority_ratio",
    },
    "no_capitals": {
        "abbreviation_tendency",
        "adjective_rate",
        "adverb_rate",
        "appeal_to_authority_density",
        "arc_resolution_score",
        "article_omission_rate",
        "avg_paragraph_length",
        "avg_word_length",
        "breath_group_regularity",
        "breath_group_variance",
        "burstiness",
        "char_trigram_entropy",
        "chiasmus_rate",
        "citation_position_pref",
        "citation_style_consistency",
        "claim_density",
        "clause_depth_mean",
        "clausula_shape_preference",
        "clausula_type_consistency",
        "clausulae_consistency",
        "cohesion_device_ratio",
        "comma_rate",
        "comma_splice_rate",
        "counter_argument_ratio",
        "error_topology_consistency",
        "function_word_ratio",
        "hapax_legomena_rate",
        "hedging_density",
        "ibid_usage_rate",
        "imperative_density",
        "lexical_chain_density",
        "mean_sentence_length",
        "metric_flatness_score",
        "modal_verb_ratio",
        "noun_verb_ratio",
        "paragraph_topic_position",
        "paraphrase_density",
        "parenthetical_rate",
        "passive_voice_ratio",
        "perplexity_proxy",
        "pos_bigram_entropy",
        "pos_trigram_entropy",
        "pronoun_ambiguity_rate",
        "pronoun_reference_density",
        "punctuation_diversity",
        "question_ratio",
        "quote_rate",
        "repetition_gap_entropy",
        "semantic_field_dispersion",
        "semicolon_colon_rate",
        "sentence_initial_conjunction_rate",
        "sentence_length_variance",
        "sentence_opener_variety",
        "signal_verb_assertiveness",
        "signal_verb_entropy",
        "source_integration_style",
        "source_loyalty_index",
        "stop_word_ratio",
        "structural_centrist_penalty",
        "subordination_ratio",
        "thematic_progression_score",
        "transition_predictability",
        "type_token_ratio",
        "vocabulary_introduction_rate",
    },
}


@pytest.mark.parametrize("change", CHANGES)
def test_the_change_really_changes_the_text(change):
    assert any(CHANGES[change](PAPERS[name]) != PAPERS[name] for name in TRIED_ON)


@pytest.mark.parametrize("change", CHANGES)
def test_the_same_words_move_only_the_habits_known_to_move(change, measured):
    moved = _moved(CHANGES[change], measured)
    known = KNOWN_TO_MOVE[change]
    assert not moved - known, f"new fault: {change} now also moves {sorted(moved - known)}"
    assert not known - moved, (
        f"repaired: {change} no longer moves {sorted(known - moved)}. "
        "Take them off KNOWN_TO_MOVE so they stay repaired."
    )


def _moved(change, measured) -> set[str]:
    moved = set()
    for name in TRIED_ON:
        text = change(PAPERS[name])
        if text == PAPERS[name]:
            continue
        before, after = _scale(measured[name]), _scale(_raw(text))
        moved |= {c for c in COMPARED if abs(after[c] - before[c]) > MOVED}
    return moved


if __name__ == "__main__":  # pragma: no cover - rewrites the stored numbers
    if sys.argv[1:] != ["--write"]:
        sys.exit("usage: python tests/test_golden_papers.py --write")
    tier10._st_failed = True
    tension_arc._embedder_available = False
    now = {name: _raw(text) for name, text in PAPERS.items()}
    VALUES.write_text(json.dumps(now, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {VALUES}")
    for name, change in CHANGES.items():
        print(name, json.dumps(sorted(_moved(change, now)), indent=4))
