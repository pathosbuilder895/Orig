"""How a paper was made, and which habits that leaves the student's own.

A teacher can say how a new paper was produced: typed by the student (the
default, nothing changes), voice-typed, run through a spelling or grammar
checker, revised after teacher or peer feedback, rewritten by an AI or
paraphrasing tool, or translated from another language. This module turns
that answer into two report-only, staff-only things:

* ``cant_tell_trigger``: for the modes where the published evidence says a
  writing-style comparison against typed past papers is close to guessing
  (voice typing, AI rewriting, translation), a "Can't tell" reason for the
  reading, unless the teacher says the past papers were made the same way.
* ``evidence_block``: the habits the tool (or the translator) sets instead of
  the student, and the habits that change with the mode itself, so the staff
  pages can say so beside them.

Neither touches ``deviation_score``, the action, any vector or any stored
record: the score is exactly what it is without the answer.

Why (``docs/research/2026-12-19-composition-modes.md``, literature only; the
project's own stress test, C09, was synthetic and its effect sizes were the
generator's assumptions, so it is not evidence either way):

* Voice typing: speech-recognition tools place the punctuation, capital
  letters, spelling and paragraph breaks (Google Docs voice typing cannot
  produce a semicolon, colon, dash or quotation mark at all), and speech
  differs from writing in contractions, pronouns and word length (Biber
  1988). The only shared task matching people's writing with their own speech
  (PAN 2023, ~100 young adults) reached AUROC 0.616, near chance.
* AI rewriting or paraphrasing: attribution fell 29-67 points after a full
  rewrite (2026 preprints, adult blogs and email); stylometric scores fell
  about 55% after one ChatGPT paraphrase (Tripto et al.). AI editing raises
  comma and dash rates, lowers contractions and lengthens words.
* Translation: machine translation lowers vocabulary richness on every system
  measured (Vanmassenhove et al. 2019, 2021) and rewrites function words;
  sentence-length rhythm and the order of ideas carry over best.
* Spelling and grammar checkers: the error, spelling and much of the
  punctuation habits reflect the tool, but light correction costs little
  attribution (3.7-5.0 points), so these get a note, not "Can't tell".
* Teacher or peer revision: no study measures it; mistakes are likely
  corrected, so only those habits get a note.

None of these studies used school-age writers. The lists below are the
families the literature names, mapped onto Original's habits by hand.
"""

from __future__ import annotations

from typing import Any

# The habits a dictation tool, a checker, a rewriter or a translator writes:
# grouped as the report's families so each list stays readable.
_PUNCTUATION = (
    "punctuation_diversity",
    "comma_rate",
    "semicolon_colon_rate",
    "parenthetical_rate",
    "dash_rate",
    "quote_rate",
    "punctuation_dispersion_ratio",
)
_ERRORS = (
    "punctuation_error_ratio",
    "comma_splice_rate",
    "article_omission_rate",
    "error_kl_divergence",
    "stumble_rate_consistency",
    "error_topology_consistency",
    "catastrophe_index",
)
_LAYOUT = (
    "avg_paragraph_length",
    "paragraph_topic_position",
    "list_marker_preference",
    "block_quote_rate",
    "abbreviation_tendency",
)
_LETTERS = ("char_trigram_entropy", "char_trigram_profile_divergence")
_VOCABULARY = (
    "type_token_ratio",
    "hapax_legomena_rate",
    "avg_word_length",
    "latinate_ratio",
    "nominalization_density",
    "vocabulary_introduction_rate",
    "vocab_introduction_flatness",
)
_SMALL_WORDS = (
    "function_word_ratio",
    "stop_word_ratio",
    "function_word_profile_divergence",
    "function_word_burstiness_ratio",
)
_LINKS = (
    "discourse_marker_density",
    "transition_density",
    "additive_ratio",
    "adversative_ratio",
    "causal_ratio",
    "temporal_ratio",
    "cohesion_device_ratio",
)
_GRAMMAR = (
    "pos_bigram_entropy",
    "pos_trigram_entropy",
    "noun_verb_ratio",
    "adjective_rate",
    "adverb_rate",
)


def _codes(*groups: tuple[str, ...]) -> tuple[str, ...]:
    seen: list[str] = []
    for g in groups:
        seen.extend(c for c in g if c not in seen)
    return tuple(seen)


# mode -> plain label, whether it forces Can't tell against typed past
# papers, the habits the tool sets, the habits the mode itself changes, and
# the sentence a teacher reads.
MODES: dict[str, dict[str, Any]] = {
    "dictated": {
        "label": "voice-typed (dictated)",
        "cant_tell": True,
        "set_by_tool": _codes(_PUNCTUATION, _ERRORS, _LAYOUT, _LETTERS),
        "changed": (
            "contraction_rate",
            "first_person_ratio",
            "avg_word_length",
            "type_token_ratio",
            "mean_sentence_length",
        ),
        "reason": (
            "This paper was voice-typed. The voice-typing tool, not the student, sets its "
            "punctuation, capital letters, spelling and paragraph breaks, and speaking "
            "changes word choice and sentence length. Studies that compare a person's "
            "writing with their own speech do little better than a guess, so Original "
            "does not call it either way."
        ),
        "help": (
            "Compare it with past papers they also voice-typed, or talk with the student "
            "about the ideas in the paper."
        ),
    },
    "ai_rewritten": {
        "label": "rewritten by an AI or paraphrasing tool",
        "cant_tell": True,
        "set_by_tool": _codes(
            _PUNCTUATION, _ERRORS, _LETTERS, _VOCABULARY, _LINKS, ("contraction_rate",)
        ),
        "changed": ("first_person_ratio", "hedging_density", "epistemic_certainty_ratio"),
        "reason": (
            "This paper was rewritten by an AI or paraphrasing tool. A rewrite replaces "
            "much of the writer's punctuation, word choice and linking words with the "
            "tool's own, so the comparison mostly measures the tool and Original does not "
            "call it either way."
        ),
        "help": (
            "Compare the student's own draft from before the rewrite, or talk with the "
            "student about the ideas in the paper."
        ),
    },
    "translated": {
        "label": "translated from another language",
        "cant_tell": True,
        "set_by_tool": _codes(
            _VOCABULARY, _SMALL_WORDS, _LINKS, _GRAMMAR, _LETTERS, _ERRORS, ("contraction_rate",)
        ),
        "changed": ("punctuation_diversity", "comma_rate"),
        "reason": (
            "This paper was translated from another language. A translation replaces the "
            "words, small words and grammar with the translator's (or the translation "
            "tool's) own; mostly the length and rhythm of sentences and the order of the "
            "ideas carry over. Original does not call it either way."
        ),
        "help": (
            "Compare it with past papers they also translated, or ask the student to "
            "explain the paper's ideas in their own words."
        ),
    },
    "grammar_checked": {
        "label": "run through a spelling or grammar checker",
        "cant_tell": False,
        "set_by_tool": _codes(
            _ERRORS, ("comma_rate", "passive_voice_ratio", "sentence_initial_conjunction_rate")
        ),
        "changed": (),
        "reason": "",
        "help": "",
    },
    "revised_with_feedback": {
        "label": "revised after teacher or peer feedback",
        "cant_tell": False,
        "set_by_tool": _ERRORS,
        "changed": (),
        "reason": "",
        "help": "",
    },
}

# The answers a request may carry. "typed" (or no answer) changes nothing.
CHOICES: tuple[str, ...] = ("typed", *MODES)


def normalise(mode: str | None) -> str | None:
    """The mode as a ``MODES`` key, or None for typed, empty or unknown."""
    m = (mode or "").strip().lower()
    return m if m in MODES else None


def cant_tell_trigger(mode: str | None, *, matches_past: bool = False) -> dict[str, str] | None:
    """The reading's "Can't tell" reason for ``mode``, or None. Never when the
    past papers were made the same way (``matches_past``): then the tool sits
    on both sides of the comparison, which the research's "compare like with
    like" rule allows."""
    m = normalise(mode)
    if m is None or matches_past or not MODES[m]["cant_tell"]:
        return None
    spec = MODES[m]
    return {"code": "composition", "reason": spec["reason"], "help": spec["help"]}


def evidence_block(mode: str | None, *, matches_past: bool = False) -> dict[str, Any] | None:
    """``evidence.composition`` for the staff pages, or None when typed."""
    m = normalise(mode)
    if m is None:
        return None
    spec = MODES[m]
    tool = "translator" if m == "translated" else "tool"
    note = (
        f"This paper was {spec['label']}. The habits listed as set by the {tool} show "
        f"the {tool}'s choices more than the student's"
        + (
            ", on both sides, since the past papers were made the same way."
            if matches_past
            else "."
        )
    )
    return {
        "mode": m,
        "label": spec["label"],
        "matches_past": bool(matches_past),
        "set_by_tool": list(spec["set_by_tool"]),
        "changed": list(spec["changed"]),
        "note": note,
    }
