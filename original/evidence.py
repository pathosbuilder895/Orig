"""Located evidence passages and the optional preliminary score (ADR-013).

Why this exists
---------------
Original turns each paper into whole-paper measurements, so a score response
carries no text positions and ADR-012 removed the design's highlighted
quotes. Some measurements, though, are plain counts of things that sit at a
place in the text: commas, semicolons, transition words, hedges, questions,
contractions. For those, this module finds every place the measurement
counted, in the paper's stored text, and quotes the sentence around it.

Honesty rules this module keeps
-------------------------------
* **Same counting as the engine.** The engine measures the text *after*
  ``features.preprocess`` (back matter, citations and block quotes removed)
  and, for word-level habits, after ``TextDoc`` collapses whitespace. This
  module rebuilds exactly those strings while remembering where every
  character came from in the stored text, then runs each measurement's own
  counting rule over them. The rebuilt strings are checked against the real
  ``preprocess``/``TextDoc`` output, and the number of located places is
  checked against the measurement's own value. Any mismatch fails closed:
  the habit is shown as numbers only for that paper, never with guessed
  quotes.
* **Verbatim quotes only.** Every quoted passage is ``text[start:end]`` of the
  stored text at the recorded offsets. Nothing is paraphrased or generated.
  A sentence longer than ``MAX_QUOTE_CHARS`` is cut to a window that is
  still a verbatim slice, and ``clipped_start``/``clipped_end`` say so.
  What an upload added that is not the writer's text stays out of what is
  shown (``_shown``): a page marker shows as a space, and a .docx's fact
  lines and tag (``features.docx_facts``) are left out, so a passage reads
  as the same file's text read before facts were kept. The length limit
  counts only the characters shown, so a quote is cut where it was before.
* **The engine's own ranking.** The habits explained are the engine's
  ``destructive_features`` in the engine's order (``quantum/scoring.py``
  ``_decompose``). No new ranking is invented here.
* **Deterministic.** No sets are iterated for output order, no randomness;
  the same texts and the same score give the same evidence.
* Habits whose value is a statistic over the whole paper (entropy, variance
  of embeddings, rhythm, divergence and so on) have no place in the text.
  They are listed with their numbers and ``locatable: false``.

Nothing here changes a score or the recommended action.
"""

from __future__ import annotations

import json
import math
import os
import re
from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import habit_examples as _examples
from . import missing_marks as _missing_marks
from .constants import (
    ACTION_THRESHOLDS,
    ALL_FEATURE_CODES,
    ASSERTION_WORDS,
    AUTHORITY_MARKERS,
    BASE_FEATURE_CODES,
    CLAIM_MARKERS,
    DISCOURSE_MARKERS,
    FEATURE_DIM,
    FEATURE_NAMES,
    FEATURE_TIER,
    FIRST_PERSON,
    FUNCTION_WORDS,
    HEDGE_WORDS,
    MODAL_VERBS,
    PASSIVE_PATTERNS,
    RECENCY_DECAY,
    TIER_WEIGHTS,
    TRANSITION_PHRASES,
)
from .evidence_features import (
    _MEASURED_V3,
    WHOLE_PAPER,  # noqa: F401  (re-exported; tests read ev.WHOLE_PAPER)
    display_info,
    feature_info,
    whole_paper_note,
)
from .explainer import FEATURE_DESCRIPTIONS_V3 as _FEATURE_DESCRIPTIONS_V3
from .explainer import FEATURE_PLAIN_NAMES_V3 as _FEATURE_PLAIN_NAMES_V3
from .explainer import REWORDED_HABITS as _REWORDED_HABITS
from .explainer import plain_names
from .features import block_quotes as _block_quotes
from .features import docx_facts as _docx_facts
from .features import feature_flags as _ff
from .features import lexicon_v2 as _lex2
from .features import matter as _matter
from .features import nothing_to_measure as _nothing
from .features import paragraphs as _para
from .features import pdf_reflow as _reflow
from .features import preprocess as _pp
from .features import prosodic, tier1, tier2, tier3, tier4, tier6, tier7
from .features import text_rules as _text_rules
from .features import typed_words as _typed_words
from .features.baseline_scope import NOT_COMPARED_WORDS
from .features.tier1 import TextDoc, _tokenize

#: The one label every preliminary score carries (ADR-013). Wording rules:
#: no detection, misconduct or authorship-verification words, no accuracy claim.
PRELIMINARY_LABEL = "Preliminary · unvalidated · not a judgment"
PRELIMINARY_NOTE = (
    "From Original's own comparison math only: how far this paper sits from the "
    "writer's past papers (0 means no difference; higher is further). It is not "
    "validated on real student writing and is a reason to read closely, not a finding."
)
INCONCLUSIVE_WORDS = "Not enough writing on file to compare yet."
#: Plain words for the engine's existing action bands (constants.ACTION_THRESHOLDS):
#: the "reads-like" set chosen 2026-10-30. One copy here and one in the suite
#: (``demo/original/live.js`` ``Live.BAND_WORDS``); a test keeps them equal.
#: An observation about the paper's habits, never a finding about the student.
BAND_WORDS = {
    "no_action": "Reads like their own writing",
    "monitor": "Mostly like their own writing; a few habits differ",
    "schedule_conversation": "Reads differently in several habits; worth a conversation",
    "escalate": "Reads very differently from their past work",
}
#: Appended on the two upper bands (NORTH_STAR rule 4 in words).
BAND_INNOCENT_CLAUSE = "A new topic, heavy revision or a changed genre can do this too."
#: The number row's sentence when gate G9 has not passed for this band.
BAND_RATE_NOT_MEASURED = (
    "How often this reading is right has not been measured on student writing yet."
)
#: Shown for a measured habit that is a statistic over the whole paper.
NUMBERS_ONLY_NOTE = "Whole-text measurement, no single sentence to point to."
#: Shown for a habit Original counts but does not yet point to in the text.
NOT_POINTED_NOTE = (
    "Original counts this across the paper but does not yet point to the places it "
    "counted, so only the numbers are shown."
)
#: The note on the engine's own number (``engine_scale``).
ENGINE_SCALE_NOTE = (
    "Original's internal position for this habit, as used in the score: where the value "
    "sits in the range Original expects (low end 0, high end 1). Not a share or a count."
)


#: The end of a whole-paper sentence, dropped beside an example.
_NO_SENTENCE = " No single sentence shows it."
#: Shown for the same habit when an example stands beside it.
SHOWN_BY_EXAMPLE_NOTE = "The example shows places this habit reads."


def whole_text_note(code: str, shown: bool = False) -> str:
    """The plain note for a measured habit with no located places: the
    whole-paper sentence when no single sentence can show it, else the
    numbers-only note. ``shown``: an example stands beside it, so neither may
    say that nothing can be shown."""
    whole = whole_paper_note(code)
    if shown:
        return whole.removesuffix(_NO_SENTENCE) if whole else SHOWN_BY_EXAMPLE_NOTE
    return whole or NOT_POINTED_NOTE


#: Why a quotable habit has no places in some paper, by design (not a mismatch).
UNPLACED_NOTES = {
    "list_category": (
        "Numbers only: this measurement records which list style a paper uses most, "
        "not where its lists are. The newer measurement shows each list's items."
    ),
    "no_citations": (
        "Numbers only: with no citing sentence in a paper, Original scores summary "
        "phrases (in other words, this means) for this habit instead, and those are "
        "not tied to sentences here."
    ),
}
NOT_LOCATED_NOTE = (
    "The places counted could not be matched exactly to the stored text of this "
    "paper, so no passages are shown for it (numbers only)."
)


#: Values that switch a default-on staff setting off. Anything else (unset,
#: "1", "on", a typo) leaves it on, so the text-by-text view never silently
#: disappears because a deploy forgot to set a variable.
_OFF_VALUES = frozenset({"0", "off", "false", "no"})


def _default_on(name: str) -> bool:
    return os.environ.get(name, "1").strip().lower() not in _OFF_VALUES


def evidence_enabled() -> bool:
    """Located evidence on staff score responses: on unless EVIDENCE_PASSAGES_ENABLED=0.

    On by default since the 2026-11 alpha: the text-by-text view is how a
    teacher sees why a paper reads differently, so it must not depend on a
    deploy setting. Staff-only either way (``_attach_staff_explainability``).
    """
    return _default_on("EVIDENCE_PASSAGES_ENABLED")


def preliminary_enabled() -> bool:
    """The preliminary score on staff score responses: on unless PRELIMINARY_SCORE_ENABLED=0."""
    return _default_on("PRELIMINARY_SCORE_ENABLED")


def staff_explainability_status() -> str:
    """The one startup log line naming both staff-only flags and whether each is on.

    Same reading as the two functions above, so the line says what the
    score route will do. Logged once from ``api.lifespan``.
    """
    evidence = "on" if evidence_enabled() else "off"
    preliminary = "on" if preliminary_enabled() else "off"
    return f"staff_explainability evidence_passages={evidence} preliminary_score={preliminary}"


# ── Band rates: gate G9's measured false-alarm rates, if any ──────────────────
#
# ``validation/band_rates.json`` is written only by
# ``python -m validation.calibration_gate --strict --write-band-rates`` from
# gate G9 (band false-alarm rate on real student writing). The file carries
# the last run's status for every band whatever its verdict, so the staff
# Calibration section can show progress; a band's rate reaches the teacher's
# number row only when that run's verdict was "pass" (NORTH_STAR rule 2, as
# amended 2026-10-30). Anything malformed fails closed to "not run".

BAND_RATES_PATH = Path(__file__).resolve().parents[1] / "validation" / "band_rates.json"
BAND_RATES_SCHEMA = 1
BAND_RATES_GATE = "G9"
_VERDICTS = ("pass", "fail", "uninformative")
_RATE_KEYS = ("in_band", "at_or_beyond")


def _is_rate(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0.0 <= float(v) <= 1.0


def _is_ci(v: Any) -> bool:
    return (
        isinstance(v, list)
        and len(v) == 2
        and all(_is_rate(x) for x in v)
        and float(v[0]) <= float(v[1])
    )


def load_band_rates(path: Path | str | None = None) -> dict[str, Any] | None:
    """The committed band-rates file as a dict, or ``None`` when it is
    missing, unreadable or not the shape G9 writes (fails closed)."""
    p = Path(path) if path is not None else BAND_RATES_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("schema") != BAND_RATES_SCHEMA or data.get("gate") != BAND_RATES_GATE:
        return None
    if data.get("verdict") not in _VERDICTS:
        return None
    for key in ("corpus", "date"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            return None
    for key in ("n_papers", "n_students"):
        v = data.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            return None
    bands = data.get("bands")
    if not isinstance(bands, dict):
        return None
    for band, cell in bands.items():
        if band not in BAND_WORDS or not isinstance(cell, dict):
            return None
        for key in _RATE_KEYS:
            if not _is_rate(cell.get(key)) or not _is_ci(cell.get("ci_" + key)):
                return None
    return data


def band_rate_status(rates: dict[str, Any] | None) -> dict[str, Any]:
    """What the staff Calibration section shows, whatever the verdict."""
    if rates is None:
        return {
            "verdict": "not run",
            "n_papers": None,
            "n_students": None,
            "corpus": None,
            "date": None,
            "bands": {},
        }
    return {
        "verdict": rates["verdict"],
        "n_papers": rates["n_papers"],
        "n_students": rates["n_students"],
        "corpus": rates["corpus"],
        "date": rates["date"],
        "bands": {
            band: {
                "in_band": float(cell["in_band"]),
                "at_or_beyond": float(cell["at_or_beyond"]),
                "ci_in_band": [float(x) for x in cell["ci_in_band"]],
                "ci_at_or_beyond": [float(x) for x in cell["ci_at_or_beyond"]],
            }
            for band, cell in rates["bands"].items()
        },
    }


def band_rate_for(action: str | None, rates: dict[str, Any] | None) -> dict[str, Any] | None:
    """The teacher's number: this band's measured rate, only after a pass.

    Below the first band the rate quoted is the share of genuine papers that
    read like this (``in_band``); at every other band it is the share that
    read at least this far from their own past work (``at_or_beyond``), the
    false-alarm rate at that bar. Neither is a probability that this paper
    is the student's own, and the words say so.
    """
    if rates is None or rates["verdict"] != "pass" or action not in rates["bands"]:
        return None
    cell = rates["bands"][action]
    kind = "in_band" if action == "no_action" else "at_or_beyond"
    return {
        "rate": float(cell[kind]),
        "kind": kind,
        "ci": [float(x) for x in cell["ci_" + kind]],
        "n": int(rates["n_papers"]),
        "students": int(rates["n_students"]),
        "corpus": rates["corpus"],
        "date": rates["date"],
    }


# ── Usual range as a prediction interval (BASELINE_INTERVALS) ───────────────
#
# Report-only and staff-only. With n past papers, a new paper by the SAME
# writer falls outside the lowest-to-highest of those papers on a given habit
# with probability 2/(n+1): one in two at n = 3. So "outside the range on 46
# of 90 habits" is about what an honest paper shows against three past papers.
# With the switch on, each habit's usual range is instead a 90% prediction
# interval for one new paper by the same writer, and the "outside" counts and
# flags are read against it. Never changes a score, an action or a vector.

#: Values that switch BASELINE_INTERVALS on. Anything else (unset, "off", a
#: typo) leaves it off, and every page and payload is exactly as before.
_INTERVAL_ON_VALUES = frozenset({"1", "on", "true", "yes"})

#: Share of a writer's own papers the interval is meant to hold.
INTERVAL_COVERAGE = 0.90

#: One-sided 95% points of Student's t (two-sided 90%), degrees of freedom
#: 1 to 30; beyond 30 the normal value 1.645 is used.
T_95: dict[int, float] = {
    1: 6.314,
    2: 2.920,
    3: 2.353,
    4: 2.132,
    5: 2.015,
    6: 1.943,
    7: 1.895,
    8: 1.860,
    9: 1.833,
    10: 1.812,
    11: 1.796,
    12: 1.782,
    13: 1.771,
    14: 1.761,
    15: 1.753,
    16: 1.746,
    17: 1.740,
    18: 1.734,
    19: 1.729,
    20: 1.725,
    21: 1.721,
    22: 1.717,
    23: 1.714,
    24: 1.711,
    25: 1.708,
    26: 1.706,
    27: 1.703,
    28: 1.701,
    29: 1.699,
    30: 1.697,
}
T_95_LARGE = 1.645

#: A baseline below this many past papers is called thin. At 5 papers the
#: interval's multiplier t(0.95, 4) * sqrt(1 + 1/5) = 2.34 is about 1.4 times
#: the 1.645 it would be if the writer's spread were known exactly; at 3
#: papers it is 3.37, about twice. Five is also the product's earlier
#: readiness floor, before rule B lowered it to three for the alpha.
THIN_BASELINE_PAPERS = 5

#: Spread floor of the usual-range interval (see ``prediction_interval``).
INTERVAL_SPREAD_FLOOR = 0.005


def baseline_intervals_enabled() -> bool:
    """Usual ranges as 90% prediction intervals: off unless BASELINE_INTERVALS=on."""
    return os.environ.get("BASELINE_INTERVALS", "off").strip().lower() in _INTERVAL_ON_VALUES


def t_95(df: int) -> float:
    """t(0.95, df) from ``T_95``, 1.645 beyond 30 degrees of freedom."""
    if df < 1:
        raise ValueError("a prediction interval needs at least two past papers")
    return T_95.get(df, T_95_LARGE)


def prediction_interval(
    values: Sequence[float], *, floor: float | None = None
) -> tuple[float, float] | None:
    """The 90% prediction interval for one new paper by the same writer, on
    the engine's 0 to 1 scale: mean +/- t(0.95, n-1) * s * sqrt(1 + 1/n),
    with s the past papers' sample spread (ddof=1).

    s is floored at ``INTERVAL_SPREAD_FLOOR`` (0.005), so identical past
    papers do not collapse the interval to a point; ``floor`` overrides it
    (the measurement study only). The score's own floor, max(0.005,
    0.15/sqrt(n)), is deliberately NOT used: at three papers it makes every
    interval at least 0.58 of the whole scale wide, so an honest paper fell
    outside on about 3% of habits rather than 10%, and the count barely told
    writers apart (AUC 0.67-0.76 against 0.79-0.81 with 0.005;
    ``validation/baseline_intervals/``). The ends are clipped to [0, 1].
    None below two past papers.
    """
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    s = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
    s = max(s, INTERVAL_SPREAD_FLOOR if floor is None else floor)
    half = t_95(n - 1) * s * math.sqrt(1.0 + 1.0 / n)
    return max(0.0, mean - half), min(1.0, mean + half)


def _usual_bounds(past: Sequence[float], intervals: bool) -> tuple[float, float]:
    """The range a habit's "outside" flag is read against: the 90% interval
    when ``intervals`` and there are two or more past papers, else the
    lowest to highest past paper. ``past`` must not be empty."""
    if intervals:
        found = prediction_interval(past)
        if found is not None:
            return found
    return min(past), max(past)


def thin_baseline_block(papers: int, compared: int | None) -> dict[str, Any]:
    """How firm the comparison is, in plain words, for the staff pages.

    ``expected_outside_by_chance`` is the interval's own 10% of the habits
    compared: about how many a paper the student wrote shows outside the
    usual range by chance alone. On ``validation/corpus/`` an honest paper
    showed 10.6-11.1% of habits outside, other writers' papers 17.5-18.3%
    (``validation/baseline_intervals/``).
    """
    expected = round((compared or 0) * (1.0 - INTERVAL_COVERAGE))
    thin = papers < THIN_BASELINE_PAPERS
    papers_words = f"{papers} past paper" + ("" if papers == 1 else "s")
    habits_words = f"{expected} habit" + ("" if expected == 1 else "s")
    if thin:
        more = THIN_BASELINE_PAPERS - papers
        note = (
            f"Only {papers_words}. With this few, a writer's usual range is uncertain, "
            f"so about {habits_words} usually fall outside it even when the student "
            f"wrote the paper. Add {more} more approved paper{'' if more == 1 else 's'} "
            "for a firmer comparison."
        )
    else:
        note = (
            f"Based on {papers_words}. Even when the student wrote the paper, about "
            f"{habits_words} usually fall outside the usual range by chance."
        )
    return {
        "papers": papers,
        "thin": thin,
        "expected_outside_by_chance": expected,
        "note": note,
    }


def too_few_cases(text: str, past_unmeasured: Any = None) -> frozenset[str]:
    """FEATURE_SET=3: the habits with too few cases to compare, on this paper or
    on all but one of its past papers (``past_unmeasured``: a papers x habits
    array, True = not measured). The score leaves them out, so the reading and
    its counts do too. Empty under any other measurement, whose score counts
    their stand-ins."""
    if not _ff.text_v3():
        return frozenset()
    out = _nothing.unmeasured_codes(text)
    if past_unmeasured is not None and len(past_unmeasured) > 1:
        out |= {
            code
            for code, flags in zip(
                ALL_FEATURE_CODES, zip(*past_unmeasured, strict=True), strict=True
            )
            if sum(1 for unmeasured in flags if not unmeasured) < 2
        }
    return frozenset(out)


def range_detail(
    submission_vector: Any,
    baseline_vectors: Sequence[Any],
    habit_weights: Mapping[str, float] | None = None,
    left_out: frozenset[str] = frozenset(),
) -> dict[str, Any] | None:
    """How this paper's measured habits sit against the range of its past
    papers, for the reading (``reading_verdict``). ``None`` without a past paper.

    Same habits, rule and tolerance as ``range_counts``. Adds, for each habit
    outside the range, how far outside it is in units of the range's own width
    (floored at ``FAR_WIDTH_FLOOR`` so a near-zero range does not make every
    small step look huge); a habit at least ``FAR_OUTSIDE`` widths outside is
    "far outside". ``habit_weights`` (habit code -> weight, missing habits 1.0)
    is where a per-habit weight plugs in; until one is measured every habit
    counts 1.0. ``left_out`` habits are not compared (``too_few_cases``).
    Returns ``outside``, ``compared``, ``n_past``, ``far`` (codes,
    furthest first), ``far_weight`` (their weights summed) and ``far_tiers``
    (how many different tiers they come from)."""
    past_rows = [_as_row(v) for v in baseline_vectors]
    if not past_rows:
        return None
    this_row = _as_row(submission_vector)
    info = feature_info()
    weights = habit_weights or {}
    outside = compared = 0
    far: list[tuple[float, str]] = []
    for d, code in enumerate(ALL_FEATURE_CODES):
        if info[code]["kind"] != "measured" or code in left_out:
            continue
        compared += 1
        past = [row[d] for row in past_rows]
        lo, hi = min(past), max(past)
        v = this_row[d]
        if lo - 1e-9 <= v <= hi + 1e-9:
            continue
        outside += 1
        excess = (lo - v if v < lo else v - hi) / max(hi - lo, FAR_WIDTH_FLOOR)
        if excess >= FAR_OUTSIDE:
            far.append((excess, code))
    far.sort(key=lambda pair: (-pair[0], pair[1]))
    codes = [c for _, c in far]
    return {
        "outside": outside,
        "compared": compared,
        "n_past": len(past_rows),
        "far": codes,
        "far_weight": float(sum(float(weights.get(c, 1.0)) for c in codes)),
        "far_tiers": len({FEATURE_TIER.get(c) for c in codes}),
    }


# ── The reading: consistent, can't tell, or different ──────────────────────
#
# The headline a teacher reads used to be the engine's action band alone, so a
# paper with 46 of 90 habits outside a 3-paper range could still say "Reads
# like their own writing" (pilot, 2026-12-10). The reading now has three
# outcomes and each one has to be earned:
#
# * consistent: the engine's lowest band AND no more habits outside the past
#   range than a paper the writer wrote themselves usually shows. A new paper
#   by the same writer lands outside the lowest-to-highest range of n past
#   papers on about 2/(n+1) of habits by chance alone (half, with 3 papers),
#   so the bar is 90% of that: 45% of habits with 3 past papers.
# * different: the engine's "worth a conversation" band or higher AND several
#   habits far outside the range (weight at least DIFFERENT_MIN_FAR, from at
#   least DIFFERENT_MIN_TIERS different tiers), so one family of habits
#   cannot make the call alone.
# * inconclusive, shown to the teacher as "Can't tell" (owner decision
#   2026-12-12): everything else. The internal key stays "inconclusive"
#   because the gates, the stored G9P records and the API schema use it.
#
# Can't tell, first (``cant_tell_triggers``): before the bands are read at
# all, a few settings that are known to mislead force "Can't tell", whatever
# the band says, and each one is listed with a plain reason and what would
# help, in this order:
#
#   1. thin_baseline  fewer approved past papers than the score route's floor
#      near_copy      fewer different past papers than that floor, once near
#                     copies count as one (original/on_file.py)
#   2. short_paper    the new paper's body is under CANT_TELL_MIN_WORDS words
#   3. much_shorter   the new paper's body is at most CANT_TELL_LENGTH_RATIO of
#                     the median past paper's body (skipped when the
#                     LENGTH_MATCHED_BASELINE match was applied: the engine
#                     then compares pieces of the same length)
#   4. few_capitals, few_end_marks   the new paper is missing many capitals or
#                     end marks, so sentences could not be found
#                     (original/missing_marks.py); past_marks says the same
#                     of a counted past paper
#   5. genre_change   a CONFIDENT genre mismatch only, which the caller
#                     decides (GENRE_RESOLVER_V2=on and
#                     context.baseline_match.genre_covered_by_baseline False);
#                     under the default resolver no genre signal is reliable
#                     enough, so this never fires there
#
# A trigger never earns "consistent" and never "different": with a short or
# much shorter paper the papers a writer wrote themselves read "different"
# far more often than at equal length (docs/research/2026-12-12-cant-tell.md).
# Only when no trigger fires are the bands read; a paper in the middle band
# ("monitor", which holds most own AND most other writers' papers) is
# always "Can't tell" there too.
#
# Measured 2026-12-10 on the development authors of validation/corpus/
# (published prose and synthetic seminary papers, 3 past papers; not student
# writing; hold-out not opened): of papers the writer wrote, 5-15% were in the
# engine's lowest band and every one of those sat at or under 45% outside; of
# other writers' papers 0.3-1.7% were in the lowest band. About 70% of both
# kinds land in the middle band, which is why "Can't tell" is the common
# reading with a 3-paper baseline. See docs/research/2026-12-10-three-way-reading.md
# and docs/research/2026-12-12-cant-tell.md.
# This is the display reading only: it never changes deviation_score or the
# recommended action.

FAR_OUTSIDE = 1.0
FAR_WIDTH_FLOOR = 0.02
CONSISTENT_SHARE_OF_CHANCE = 0.9
DIFFERENT_MIN_FAR = 5.0
DIFFERENT_MIN_TIERS = 3
_HIGH_BANDS = ("schedule_conversation", "escalate")

#: The teacher's words for the inconclusive reading (owner decision 2026-12-12).
CANT_TELL_WORDS = "Can't tell from this paper"
#: The same, when the baseline itself is below the floor.
CANT_TELL_THIN_WORDS = "Can't tell yet: not enough past writing on file"

VERDICT_WORDS = {
    "consistent": "Consistent with their past writing",
    "inconclusive": CANT_TELL_WORDS,
    "different": "Different from their past writing in several habits",
}

#: A new paper whose body is shorter than this is "Can't tell". Chosen on the
#: development authors only (docs/research/2026-12-12-cant-tell.md): with 3
#: past papers of the same length, a writer's own paper read "different" in
#: 19-29% of trials at 150-250 words and 12-20% from 300 words up, about the
#: same as at 1,200. 300 is also the reference minimum's word count.
CANT_TELL_MIN_WORDS = 300

#: Added to the short, much-shorter and genre-change help: which habits still
#: carry weight there (docs/research/2026-12-12-steady-habits.md; published
#: and crowd-sourced writing, not student writing; ``steady_habits()``).
STEADY_HINT = (
    " Meanwhile, punctuation, sentence length and the small everyday words "
    "(the, of, and) hold up best on such a paper; differences in contractions, "
    "I and we, or vocabulary range say little here."
)
#: A new paper whose body is at most this share of the median past paper's
#: body is "Can't tell" (the length-match studies: 1200/600 and 600/300 past
#: to new words flag far more of the writer's own papers than equal lengths).
CANT_TELL_LENGTH_RATIO = 0.5

#: The two reasons a new paper's sentences could not be found
#: (original/missing_marks.py), and what a teacher can do about it.
MISSING_MARKS_WORDS = {
    _missing_marks.FEW_CAPITALS: (
        "Many sentences in this paper do not start with a capital letter. Original uses "
        "capitals to find where sentences begin, so it misread this paper. It does not "
        "call it either way."
    ),
    _missing_marks.FEW_END_MARKS: (
        "Many sentences in this paper have no period, question mark or exclamation point "
        "at the end. Original needs these to count sentences, so it does not call this "
        "paper either way."
    ),
}
MISSING_MARKS_HELP = (
    "Read the paper yourself beside the past papers. Do not fix the student's text and "
    "run it again: that would no longer be the student's writing."
)

#: A lone "Notes" or "References" line ends the part Original reads. Said to the
#: teacher when at least this many words, and this share of the paper, follow it.
#: Chosen so a usual list of sources stays quiet; not measured.
CUT_NOTE_MIN_WORDS = 100
CUT_NOTE_MIN_SHARE = 0.25

#: Plain names for the genre resolver's labels (GENRE_RESOLVER_V2), for the
#: genre_change reason. A label without one is never named to a teacher.
GENRE_PLAIN = {
    "academic_exegesis": "a close study of a text",
    "scholarly_essay": "an essay or report",
    "narrative_prose": "a story or personal narrative",
    "structured_template": "a form, outline or template",
}

MIDDLE_HELP = (
    "Read the habits below side by side with their past papers. More approved past "
    "papers (5 or more) give a firmer picture of their usual writing."
)
#: The same, once 5 or more past papers are on file.
MIDDLE_HELP_MANY = (
    "Read the habits below side by side with their past papers. Each approved past "
    "paper added gives a firmer picture of their usual writing."
)


def chance_outside_share(n_past: int) -> float:
    """The share of habits a paper the writer wrote themselves lands outside
    the lowest-to-highest range of ``n_past`` past papers by chance: 2/(n+1)."""
    return 2.0 / (n_past + 1) if n_past > 0 else 1.0


def _papers(n: int) -> str:
    return f"{n} approved past paper" + ("" if n == 1 else "s")


def _median(values: Sequence[int]) -> float:
    v = sorted(values)
    m = len(v) // 2
    return float(v[m]) if len(v) % 2 else (v[m - 1] + v[m]) / 2.0


def cut_off_note(text: str) -> str | None:
    """What to tell the teacher when a lone heading line ("Notes", "References")
    took a large part of the paper out of the reading, else None. The splitter
    (MATTER_SPLITTER_ENABLED) checks what follows such a line, and lists the
    parts it sets aside itself."""
    if _ff.matter_splitter_enabled():
        return None
    m = _pp._BACKMATTER_HEADING.search(text)
    if m is None:
        return None
    unread = len(text[m.end() :].split())
    if unread < CUT_NOTE_MIN_WORDS or unread < CUT_NOTE_MIN_SHARE * len(text.split()):
        return None
    return (
        f"Original stopped reading at the line “{m.group().strip()}”, so it did not read "
        f"the {unread} words after it. If they are a list of sources or notes, nothing is "
        "wrong. If they are the student's own writing, take that line out and compare again."
    )


def cant_tell_triggers(
    *,
    thin_baseline: bool,
    approved: int | None = None,
    floor: int | None = None,
    paper_words: int | None = None,
    past_words: Sequence[int] | None = None,
    length_matched: bool = False,
    genre: Mapping[str, Any] | None = None,
    composition: Mapping[str, Any] | None = None,
    near_copies: Mapping[str, Any] | None = None,
    missing_marks: Sequence[str] = (),
    past_marks: bool = False,
) -> list[dict[str, str]]:
    """The settings that force "Can't tell", in the order a teacher reads
    them, each as ``{"code", "reason", "help"}``. Empty when none applies.

    ``paper_words`` is the new paper's body word count and ``past_words`` the
    counted past papers' body word counts (``quantum.length_match
    .body_word_count``); either missing skips the triggers that need it.
    ``genre`` is ``{"paper": label, "past": [labels]}`` and only ever passed
    for a confident mismatch (the caller decides; see the block comment).
    ``composition`` is ``{"mode", "matches_past"}``, the teacher's answer to
    how the paper was made (``original/composition_mode.py``); absent or typed adds
    nothing.
    ``near_copies`` is ``{"sentence", "different"}``: which past papers are
    copies of each other and how many different approved ones that leaves.
    ``missing_marks`` is ``missing_marks.missing_marks`` of the new paper, and
    ``past_marks`` whether that found anything in a counted past paper."""
    if floor is None:
        from .routers._shared import min_baseline_samples

        floor = min_baseline_samples()
    out: list[dict[str, str]] = []
    if thin_baseline:
        if approved is not None and 0 <= approved < floor:
            more = floor - approved
            reason = (
                f"Only {_papers(approved)} on file. Original needs at least {floor} "
                "before it compares a new paper."
            )
            help_ = f"Approve {more} more of their earlier papers."
        else:
            reason = INCONCLUSIVE_WORDS
            help_ = f"Approve at least {floor} of their earlier papers."
        out.append({"code": "thin_baseline", "reason": reason, "help": help_})
    if near_copies and near_copies["different"] < floor:
        n = near_copies["different"]
        out.append(
            {
                "code": "near_copy",
                "reason": (
                    f"{near_copies['sentence']} That leaves {n} different "
                    f"paper{'' if n == 1 else 's'}, and Original needs at least {floor}."
                ),
                "help": "Add another paper by this student on a different topic.",
            }
        )
    if paper_words is not None and 0 <= paper_words < CANT_TELL_MIN_WORDS:
        out.append(
            {
                "code": "short_paper",
                "reason": (
                    f"This paper is short ({paper_words} words). Below "
                    f"{CANT_TELL_MIN_WORDS} words a writer's own paper can easily read "
                    "unlike their past papers, so Original does not call it either way."
                ),
                "help": (
                    f"Analyse a longer piece of their writing ({CANT_TELL_MIN_WORDS} "
                    "words or more)." + STEADY_HINT
                ),
            }
        )
    past = [int(w) for w in (past_words or []) if w and w > 0]
    if paper_words is not None and past and not length_matched:
        typical = _median(past)
        if paper_words <= CANT_TELL_LENGTH_RATIO * typical:
            out.append(
                {
                    "code": "much_shorter",
                    "reason": (
                        f"This paper ({paper_words} words) is much shorter than their "
                        f"past papers (about {int(round(typical))} words each). Measured "
                        "against much longer papers, a writer's own short paper often "
                        "reads different, so Original does not call it either way."
                    ),
                    "help": (
                        "Compare it with past papers closer to its length, or analyse "
                        "a longer paper." + STEADY_HINT
                    ),
                }
            )
    out += [
        {"code": code, "reason": MISSING_MARKS_WORDS[code], "help": MISSING_MARKS_HELP}
        for code in missing_marks
    ]
    if past_marks:
        out.append(
            {
                "code": "past_marks",
                "reason": (
                    "One or more past papers are missing many capitals or end marks, so "
                    "the comparison is not reliable."
                ),
                "help": "Add past papers that have them.",
            }
        )
    if genre:
        paper = GENRE_PLAIN.get(str(genre.get("paper")))
        past_names = sorted({GENRE_PLAIN[g] for g in genre.get("past") or [] if g in GENRE_PLAIN})
        if paper and past_names:
            out.append(
                {
                    "code": "genre_change",
                    "reason": (
                        f"This paper reads as {paper}, while their past papers read as "
                        f"{' or '.join(past_names)}. A change in the kind of writing alone "
                        "can make a writer's own paper look different."
                    ),
                    "help": "Add an approved past paper of the same kind of writing." + STEADY_HINT,
                }
            )
    if composition:
        from .composition_mode import cant_tell_trigger

        trig = cant_tell_trigger(
            composition.get("mode"), matches_past=bool(composition.get("matches_past"))
        )
        if trig:
            out.append(trig)
    return out


def _band_reading(
    action: str | None, detail: dict[str, Any] | None, deviation: float | None
) -> tuple[str, str]:
    """The bands' reading once no Can't-tell trigger applies."""
    if not detail or not detail.get("compared"):
        return "inconclusive", (
            "Original could not compare this paper habit by habit with the past "
            "papers, so it does not call it either way."
        )
    out, cmp, n = detail["outside"], detail["compared"], detail["n_past"]
    chance = chance_outside_share(n)
    bar = CONSISTENT_SHARE_OF_CHANCE * chance
    share = out / cmp
    papers = f"{n} past paper" + ("" if n == 1 else "s")
    # Counts, never percentages: only gate G9's measured rate may carry one
    # (NORTH_STAR rule 2).
    count = f"{out} of {cmp} habits sit outside the range of their {papers}"
    usual = f"a paper they wrote themselves usually has about {int(bar * cmp + 1e-9)} or fewer"
    n_far, tiers = len(detail["far"]), detail["far_tiers"]
    close = deviation is not None and float(deviation) < ACTION_THRESHOLDS["monitor"][0]
    if action == "no_action":
        if not close:
            return "inconclusive", (
                f"The overall distance is not small enough to call it consistent. {count}; {usual}."
            )
        if share <= bar + 1e-9:
            return "consistent", (f"Close to their usual writing overall. {count}; {usual}.")
        return "inconclusive", (
            f"The overall distance is small, but {count}, and {usual}. "
            f"So Original does not call it consistent."
        )
    if action in _HIGH_BANDS:
        if detail["far_weight"] >= DIFFERENT_MIN_FAR - 1e-9 and tiers >= DIFFERENT_MIN_TIERS:
            return "different", (
                f"Far from their usual writing overall, with {n_far} habits well "
                f"outside the range of their {papers}, across {tiers} different "
                f"groups of habits."
            )
        return "inconclusive", (
            f"The overall distance is large, but only {n_far} "
            f"{'habit sits' if n_far == 1 else 'habits sit'} well outside the range of their "
            f"{papers}, in {tiers} {'group' if tiers == 1 else 'groups'} of habits: "
            f"too few moving together to call it different."
        )
    return "inconclusive", (
        f"Neither clearly close to nor clearly far from their usual writing. {count}; {usual}."
    )


def reading(
    action: str | None,
    detail: dict[str, Any] | None,
    *,
    thin_baseline: bool,
    deviation: float | None = None,
    approved: int | None = None,
    paper_words: int | None = None,
    past_words: Sequence[int] | None = None,
    length_matched: bool = False,
    genre: Mapping[str, Any] | None = None,
    composition: Mapping[str, Any] | None = None,
    near_copies: Mapping[str, Any] | None = None,
    missing_marks: Sequence[str] = (),
    past_marks: bool = False,
) -> dict[str, Any]:
    """The reading a teacher sees: ``{"verdict", "words", "reason",
    "cant_tell"}``. ``cant_tell`` lists every reason the paper reads "Can't
    tell" (``{"code", "reason", "help"}``), empty otherwise. See
    ``reading_verdict`` for the bands and ``cant_tell_triggers`` for the
    settings that force "Can't tell" first."""
    thin = thin_baseline or action not in BAND_WORDS
    triggers = cant_tell_triggers(
        thin_baseline=thin,
        approved=approved,
        paper_words=paper_words,
        past_words=past_words,
        length_matched=length_matched,
        genre=genre,
        composition=composition,
        near_copies=near_copies,
        missing_marks=missing_marks,
        past_marks=past_marks,
    )
    if triggers:
        return {
            "verdict": "inconclusive",
            "words": (
                CANT_TELL_THIN_WORDS
                if triggers[0]["code"] in ("thin_baseline", "near_copy")
                else CANT_TELL_WORDS
            ),
            "reason": " ".join(t["reason"] for t in triggers),
            "cant_tell": triggers,
        }
    verdict, reason = _band_reading(action, detail, deviation)
    cant = (
        [
            {
                "code": "middle_zone",
                "reason": reason,
                "help": MIDDLE_HELP_MANY
                if detail and int(detail.get("n_past") or 0) >= 5
                else MIDDLE_HELP,
            }
        ]
        if verdict == "inconclusive"
        else []
    )
    return {
        "verdict": verdict,
        "words": VERDICT_WORDS[verdict],
        "reason": reason,
        "cant_tell": cant,
    }


_reading = reading


def reading_verdict(
    action: str | None,
    detail: dict[str, Any] | None,
    *,
    thin_baseline: bool,
    deviation: float | None = None,
    **context: Any,
) -> tuple[str, str]:
    """``(verdict, reason)``: the three-way reading and one plain sentence
    saying why. ``detail`` is ``range_detail``'s result.

    ``deviation`` is the engine's distance. Consistent also needs it below the
    product's first cut point (``ACTION_THRESHOLDS``, 0.40): another check
    (the LLR gate under ``NULL_MODEL=impostor``) can move the action down a
    step, and a step down must never earn "consistent" on its own. Without a
    distance, consistent cannot be earned. ``context`` takes ``reading``'s
    Can't-tell inputs (``approved``, ``paper_words``, ``past_words``,
    ``length_matched``, ``genre``, ``composition``)."""
    r = reading(action, detail, thin_baseline=thin_baseline, deviation=deviation, **context)
    return r["verdict"], r["reason"]


def range_counts(
    submission_vector: Any,
    baseline_vectors: Sequence[Any],
    left_out: frozenset[str] = frozenset(),
) -> tuple[int | None, int | None]:
    """``(outside, compared)``: how many measured habits of this paper sit
    outside the lowest-to-highest range of its past papers, and how many
    were compared at all. The same rule and tolerance as the side-by-side
    page's summary (``build_all_features``: measured kinds only, so neither
    the switched-off tiers nor the comparison codes count). ``(None, None)``
    without a past paper. With BASELINE_INTERVALS on, the range is the 90%
    prediction interval instead (``_usual_bounds``)."""
    past_rows = [_as_row(v) for v in baseline_vectors]
    if not past_rows:
        return None, None
    this_row = _as_row(submission_vector)
    info = feature_info()
    intervals = baseline_intervals_enabled()
    outside = compared = 0
    for d, code in enumerate(ALL_FEATURE_CODES):
        if info[code]["kind"] != "measured" or code in left_out:
            continue
        compared += 1
        past = [row[d] for row in past_rows]
        lo, hi = _usual_bounds(past, intervals)
        if not (lo - 1e-9 <= this_row[d] <= hi + 1e-9):
            outside += 1
    return outside, compared


MAX_EXAMPLES = 3
MAX_QUOTE_CHARS = 360
DEFAULT_TOP_N = 5

_FEATURE_DATA = Path(__file__).resolve().parents[1] / "demo" / "original" / "js" / "feature-data.js"
_FEATURE_ROW = re.compile(r"\['([a-z0-9_]+)','((?:[^'\\]|\\.)*)','((?:[^'\\]|\\.)*)'\]")


@lru_cache(maxsize=1)
def _descriptions() -> dict[str, tuple[str, str]]:
    """Plain-English names and descriptions from the live suite's one source
    (``demo/original/js/feature-data.js``), so the report and the pages agree."""
    try:
        source = _FEATURE_DATA.read_text(encoding="utf-8")
    except OSError:
        return {}
    return {
        code: (name.replace("\\'", "'"), desc.replace("\\'", "'"))
        for code, name, desc in _FEATURE_ROW.findall(source)
    }


def plain_name(code: str) -> str:
    """The habit's teacher-facing name: its plain name (``FEATURE_PLAIN_NAMES``,
    or ``FEATURE_PLAIN_NAMES_V3`` under FEATURE_SET=3) with the first letter
    capitalised, which is exactly what feature-data.js carries for v1. The
    engine's own label (``FEATURE_NAMES``), then the code, only for a code
    with no plain name."""
    plain = plain_names().get(code)
    if plain:
        # The first letter, which may sit behind an opening quotation mark.
        return re.sub(r"[a-z]", lambda m: m.group().upper(), plain, count=1)
    return FEATURE_NAMES.get(code, code)


def describe(code: str) -> tuple[str, str]:
    if _ff.text_v3() and code in _FEATURE_PLAIN_NAMES_V3:
        # Renamed under FEATURE_SET=3: feature-data.js carries the v1 name and text.
        return plain_name(code), (
            _FEATURE_DESCRIPTIONS_V3.get(code) or feature_info()[code]["description"] or ""
        )
    name, desc = _descriptions().get(code, (plain_name(code), ""))
    if _ff.text_v3() and code in _MEASURED_V3:
        # Same name, but FEATURE_SET=3 counts it differently (habit audit
        # 2026-12-10): feature-data.js carries the v1 text.
        return name, feature_info()[code]["description"] or ""
    return name, desc


# ── Engine strings with a map back to the stored text ────────────────────────


@dataclass(frozen=True)
class Mapped:
    """A string plus, for every character, its offset in the stored text."""

    text: str
    origin: tuple[int, ...]

    def span(self, a: int, b: int) -> tuple[int, int]:
        """Stored-text span covering engine characters ``[a, b)``.

        A space the engine put in place of a removed block has origin -1 and
        is skipped; every located span has at least one real character."""
        real = [o for o in self.origin[a:b] if o >= 0]
        return real[0], real[-1] + 1


def _msub(
    m: Mapped, pattern: re.Pattern, repl: Callable[[re.Match], tuple[str, Sequence[int]]]
) -> Mapped:
    out: list[str] = []
    origin: list[int] = []
    last = 0
    for match in pattern.finditer(m.text):
        out.append(m.text[last : match.start()])
        origin.extend(m.origin[last : match.start()])
        new_text, new_origin = repl(match)
        out.append(new_text)
        origin.extend(new_origin)
        last = match.end()
    out.append(m.text[last:])
    origin.extend(m.origin[last:])
    return Mapped("".join(out), tuple(origin))


def _strip(m: Mapped) -> Mapped:
    lead = len(m.text) - len(m.text.lstrip())
    end = len(m.text.rstrip())
    return Mapped(m.text[lead:end], m.origin[lead:end])


def _collapse(m: Mapped, pattern: re.Pattern) -> Mapped:
    return _msub(m, pattern, lambda mt: (" ", (m.origin[mt.start()],)))


def _drop(m: Mapped, pattern: re.Pattern) -> Mapped:
    return _msub(m, pattern, lambda mt: ("", ()))


def _apply_ops(m: Mapped, ops: list[tuple[int, int, str]], *, synthetic: bool = False) -> Mapped:
    """``pdf_reflow.apply_ops`` on a mapped string: each replacement character
    maps to the first character it replaces (the line break it stands for)."""
    out: list[str] = []
    origin: list[int] = []
    last = 0
    for start, end, repl in ops:
        out.append(m.text[last:start])
        origin.extend(m.origin[last:start])
        out.append(repl)
        origin.extend([m.origin[start] if start < end and not synthetic else -1] * len(repl))
        last = end
    out.append(m.text[last:])
    origin.extend(m.origin[last:])
    return Mapped("".join(out), tuple(origin))


def _apply_quote_ops(m: Mapped, ops: list[tuple[int, int, str]]) -> Mapped:
    """``block_quotes.body_ops`` on a mapped string. A replacement holds the
    paragraph's own characters in order with only whitespace changed, so each
    character that is not whitespace maps to the one it repeats; the indent
    and the wrapped line breaks (and the fact line it replaces, which is all
    whitespace) map to nothing."""
    out: list[str] = []
    origin: list[int] = []
    last = 0
    for start, end, repl in ops:
        out.append(m.text[last:start])
        origin.extend(m.origin[last:start])
        pairs = zip(m.text[start:end], m.origin[start:end], strict=True)
        source = iter(o for c, o in pairs if not c.isspace())
        out.append(repl)
        origin.extend(-1 if c.isspace() else next(source, -1) for c in repl)
        last = end
    out.append(m.text[last:])
    origin.extend(m.origin[last:])
    return Mapped("".join(out), tuple(origin))


@dataclass(frozen=True)
class EngineView:
    """The two strings the engine measures, mapped back to the stored text."""

    original: str
    prose: Mapped  # what features.preprocess returns (TextDoc.raw)
    clean: Mapped  # TextDoc.clean
    doc: TextDoc
    body: Mapped | None = None  # the prose before any quotation is removed


@_ff.text_cache(maxsize=16)
def engine_view(text: str) -> EngineView | None:
    """Rebuild the engine's measured strings with offsets, or None if the
    rebuild does not match the engine byte for byte (fail closed)."""
    segments = _pp.body_segments(text)  # the same ranges preprocess measures
    m = Mapped(
        "".join(text[a:b] for a, b in segments),
        tuple(i for a, b in segments for i in range(a, b)),
    )
    if _ff.matter_splitter_enabled():  # a .docx's counted block quotes, as an indented paste
        m = _apply_quote_ops(m, _block_quotes.body_ops(text, segments))
    if _pp.reflows(text):  # a PDF measured with the splitter on: its paragraphs
        m = _apply_ops(m, _reflow.reflow_ops(m.text))
    m = _drop(m, _matter.LONE_PAGE_MARK)  # a stored page marker is not measured
    if _ff.paragraph_breaks_enabled():  # a Word-style paste: line breaks as paragraphs
        m = _apply_ops(m, _para.paragraph_ops(m.text))
    if _ff.text_v3():
        m = Mapped(_typed_words.straighten(m.text), m.origin)
    body = m
    if _ff.text_v3():
        for edits in _pp.prose_edits_v3(m.text, _pp.cited_names(m.text, text)):
            m = _apply_ops(m, edits, synthetic=True)
    else:
        if not _pp._indent_is_paragraph_style(m.text):  # every paragraph indented: nothing stripped
            m = _msub(m, _pp._INDENT_BLOCK, lambda mt: (" ", (-1,)))  # removed: no origin

        def _quote(match: re.Match):
            if len(match.group(0).split()) > 40:
                return " ", (-1,)
            return match.group(0), m_q.origin[match.start() : match.end()]

        m_q = m
        m = _msub(m_q, _pp._DOUBLE_QUOTE_BLOCK, _quote)
        m = _drop(m, _pp._PAREN_CITATION)
        m = _drop(m, _pp._SCRIPTURE_PAREN)
        m = _drop(m, _pp._footnote_re())
    m = _collapse(m, re.compile(r" {2,}"))
    m_p = m
    m = _msub(
        m_p, re.compile(r"\s+([.,;:!?])"), lambda mt: (mt.group(1), (m_p.origin[mt.start(1)],))
    )
    prose = _strip(m)
    expected_prose, citation_data = _pp.preprocess(text)
    if prose.text != expected_prose:
        return None
    doc = TextDoc.for_paper(expected_prose, citation_data)
    c = _collapse(prose, re.compile(r"\s+"))
    c = _collapse(c, re.compile(r"\n{3,}"))
    clean = _strip(c)
    if clean.text != doc.clean:  # pragma: no cover - TextDoc._clean is exactly the two subs above
        return None
    return EngineView(text, prose, clean, doc, body)


# ── Counting rules, mirrored from the feature extractors ─────────────────────
# Each returns (string level, list of [a, b) spans in that level's string).


def _str_count(text: str, needle: str) -> list[tuple[int, int]]:
    """Spans of ``str.count`` (non-overlapping, left to right)."""
    spans, i = [], text.find(needle)
    while i != -1:
        spans.append((i, i + len(needle)))
        i = text.find(needle, i + len(needle))
    return spans


def _phrase_spans(lower: str, phrases: Iterable[str]) -> list[tuple[int, int]]:
    """Spans of tier3._count_phrases / tier2.transition_density."""
    spans: list[tuple[int, int]] = []
    for phrase in sorted(phrases):
        if " " in phrase:
            spans += _str_count(lower, phrase)
        else:
            spans += [mt.span() for mt in re.finditer(r"\b" + re.escape(phrase) + r"\b", lower)]
    return sorted(spans)


def _token_spans(clean: str, vocabulary: set[str]) -> list[tuple[int, int]]:
    if _ff.text_v3():  # TextDoc.words under FEATURE_SET=3 (features/text_rules.py)
        return [
            mt.span()
            for mt in _text_rules._TOKEN.finditer(clean)
            if _text_rules.is_word(mt.group(0))
            and _text_rules.straight(mt.group(0)).lower() in vocabulary
        ]
    return [
        mt.span()
        for mt in re.finditer(r"\b\w+(?:'\w+)?\b", clean)
        if mt.group(0).isalpha() and mt.group(0).lower() in vocabulary
    ]


def _first_marker_spans(lower: str, category: str | None) -> list[tuple[int, int]]:
    """tier2._find_discourse_markers counts each different marker once."""
    spans = []
    for marker, cat in DISCOURSE_MARKERS.items():
        if category is not None and cat != category:
            continue
        if " " in marker:
            i = lower.find(marker)
            if i != -1:
                spans.append((i, i + len(marker)))
        else:
            mt = re.search(r"\b" + re.escape(marker) + r"\b", lower)
            if mt:
                spans.append(mt.span())
    return sorted(spans)


_INITIAL_CONJ = {"and", "but", "so", "or", "yet", "for", "nor"}


def _sentence_spans(view: EngineView) -> list[tuple[int, int]] | None:
    """Clean-string spans of the engine's own sentences (tier1._split_sentences)."""
    spans, cursor = [], 0
    for sentence in view.doc.sentences:
        i = view.clean.text.find(sentence, cursor)
        if i == -1:
            return None
        spans.append((i, i + len(sentence)))
        cursor = i + len(sentence)
    return spans


def _sentences_where(pred: Callable[[str], bool]):
    def locate(view: EngineView):
        spans = _sentence_spans(view) or []
        return "clean", [(a, b) for a, b in spans if pred(view.clean.text[a:b])]

    return locate


def _lower(view: EngineView) -> str | None:
    lower = view.clean.text.lower()
    return lower if len(lower) == len(view.clean.text) else None


def _v3_or(old, v3: Callable[[TextDoc], list[tuple[int, int]] | None]):
    """``old`` locator, or under FEATURE_SET=3 the span rule the extractor itself
    counts from (features/tier3.py, tier6.py, prosodic.py)."""

    def locate(view: EngineView):
        if _ff.text_v3():
            return "clean", v3(view.doc)
        return old(view)

    return locate


def _phrases(vocabulary, v2: Callable[[TextDoc], list[tuple[int, int]]] | None = None):
    """Spans of the old phrase count, or, under FEATURE_SET=2, of the
    ``features.lexicon_v2`` rule ``v2`` (which counts on ``TextDoc.clean``)."""

    def locate(view: EngineView):
        if v2 is not None and _ff.lexicon_v2():
            return "clean", v2(view.doc)
        lower = _lower(view)
        return ("clean", _phrase_spans(lower, vocabulary)) if lower is not None else ("clean", None)

    return locate


def _markers(category):
    def locate(view: EngineView):
        if _ff.lexicon_v2():
            return "clean", _lex2.first_marker_spans(view.clean.text, category)
        lower = _lower(view)
        return (
            ("clean", _first_marker_spans(lower, category))
            if lower is not None
            else ("clean", None)
        )

    return locate


def _tokens(vocabulary, v2: Callable[[TextDoc], list[tuple[int, int]]] | None = None):
    def locate(view: EngineView):
        if v2 is not None and _ff.lexicon_v2():
            return "clean", v2(view.doc)
        return "clean", _token_spans(view.clean.text, vocabulary)

    return locate


def _chars(*needles):
    def locate(view):
        if _ff.text_v3() and set(needles) <= {",", ";", ":"}:
            return "prose", tier4.prose_mark_spans(view.prose.text, "".join(needles))
        return "prose", sorted(s for n in needles for s in _str_count(view.prose.text, n))

    return locate


def _whole_marks(text: str, a: int, b: int) -> tuple[int, int]:
    """A quotation in marks typed as two single ones (''so'') with both."""
    if text[a - 1 : a + 1] == "''" and text[b - 1 : b + 1] == "''":
        return a - 1, b + 1
    return a, b


def _quote_marks(view: EngineView):
    if _ff.text_v3():
        # A source's words are not measured, so these are places in the stored
        # text: each quotation whole, with its marks.
        spans = [view.body.span(a, b) for a, b in _pp.quotation_spans(view.body.text)]
        return "original", [_whole_marks(view.original, a, b) for a, b in spans]
    spans = [mt.span() for mt in re.finditer(r'(?<!\w)"(?=\w)', view.prose.text)]
    return "prose", sorted(spans + _str_count(view.prose.text, "\u201c"))


def _contractions(view: EngineView):
    if _ff.text_v3():
        return "clean", tier6.contraction_spans(view.doc)
    pattern = re.compile(r"\b\w+'(?:t|s|re|ve|ll|d|m|nt)\b", re.IGNORECASE)
    return "prose", [mt.span() for mt in pattern.finditer(view.prose.text)]


def _passive(view: EngineView):
    if _ff.text_v3():
        return "clean", tier1.passive_spans(view.doc)
    spans = [
        mt.span()
        for pattern in PASSIVE_PATTERNS
        for mt in re.finditer(pattern, view.clean.text, re.IGNORECASE)
    ]
    return "clean", sorted(spans)


def _passive_share(n, doc):
    if _ff.text_v3():  # every passive verb, so a sentence can hold two
        return n / doc.sentence_count if doc.sentence_count else 0.0
    return min(n, doc.sentence_count) / doc.sentence_count if doc.sentence_count else 0.0


def _first_word(sentence: str) -> str:
    mt = re.match(r"\b(\w+)", sentence.lstrip())
    return mt.group(1).lower() if mt else ""


def _per100(n, doc):
    return n / doc.word_count * 100 if doc.word_count else 0.0


def _per_word(n, doc):
    return n / doc.word_count if doc.word_count else 0.0


def _per_sentence(n, doc):
    return n / doc.sentence_count if doc.sentence_count else 0.0


def _marker_share(n, doc):
    total = len(tier2._find_discourse_markers(doc.clean))
    return n / total if total else 0.0


def _first_person_share(n, doc):
    total = tier3._personal_pronoun_count(doc)
    return n / total if total else 0.0


@dataclass(frozen=True)
class Locatable:
    code: str
    what_text: str  # what one located place is, in plain words
    unit_text: str  # unit of the plain value
    locate: Callable[[EngineView], tuple[str, list[tuple[int, int]] | None]] | None
    formula: Callable[[int, TextDoc], float] | None  # rebuilds the value from the count
    value: Callable[[TextDoc], float]  # the extractor's own function
    sentence_length: str | None = None  # "mean" | "spread" for the two length habits
    #: ``what_text`` / ``unit_text`` under FEATURE_SET=3, for a habit whose fs3
    #: rule counts something else (None: the same words under every measurement).
    what_v3: str | None = None
    unit_v3: str | None = None

    @property
    def what(self) -> str:
        return self.what_v3 if self.what_v3 is not None and _ff.text_v3() else self.what_text

    @property
    def unit(self) -> str:
        return self.unit_v3 if self.unit_v3 is not None and _ff.text_v3() else self.unit_text


def _ratio(category):
    return lambda doc: tier2._marker_category_ratios(doc)[category]


# ── Habits added 2026-11-26: each re-runs its extractor's own rule ──────────
# The rule is the extractor's own function where one exists (tier3._is_imperative,
# tier3._opens_with_contrast, tier3._source_integration_parts, tier2._paragraph_fronted,
# prosodic._is_comma_splice, prosodic._pronoun_ambiguity_flags) or its own compiled
# pattern (tier6.THAT_REL_RE, prosodic._NOMINALIZATION_RE, prosodic._POLY_RE,
# prosodic._LATINATE_SUFFIXES), run over the same TextDoc strings. read_paper then
# checks the located count rebuilds the extractor's value exactly, or shows numbers only.


def _share_or_half(n: int, total: int) -> float:
    """The extractors' "0.5 when there is nothing to count" share."""
    return n / total if total else 0.5


def _sentence_indices(indices: Callable[[TextDoc], list[int]]):
    def locate(view: EngineView):
        spans = _sentence_spans(view)
        if spans is None:
            return "clean", None
        return "clean", [spans[i] for i in indices(view.doc)]

    return locate


def _pattern(pattern: re.Pattern, *, lower: bool = False):
    """Spans of ``pattern.findall`` on TextDoc.clean (lower-cased when the extractor is)."""

    def locate(view: EngineView):
        text = _lower(view) if lower else view.clean.text
        if text is None:
            return "clean", None
        return "clean", [mt.span() for mt in pattern.finditer(text)]

    return locate


def _commented_citations(view: EngineView):
    citing, commented = tier3._source_integration_parts(view.doc)
    if not citing and _ff.text_v3():
        return "clean", []  # fs3: no sentence quotes or names a source, value 0
    if not citing:  # no citations: the extractor scores summary phrases instead
        return "unplaced:no_citations", None
    spans = _sentence_spans(view)
    if spans is None:
        return "clean", None
    if _ff.text_v3():
        # fs3 (owner decision 2026-12-10, "quotes and cites sources"): each
        # sentence that quotes or names a source is a place.
        return "clean", [spans[i] for i in citing]
    return "clean", [spans[i] for i in commented]


def _that_share(n: int, doc: TextDoc) -> float:
    """that_which_ratio rebuilt from the located "that" count: under
    FEATURE_SET=3 the 0.5 placeholder below tier6.THAT_WHICH_MIN_CLAUSES_V3."""
    total = n + tier6._that_which_counts(doc)[1]
    if _ff.text_v3() and total < tier6.THAT_WHICH_MIN_CLAUSES_V3:
        return 0.5
    return _share_or_half(n, total)


def _commented_share(n, doc):
    if _ff.text_v3():
        return n / len(doc.sentences) if doc.sentences else 0.0
    citing, _ = tier3._source_integration_parts(doc)
    return n / len(citing) if citing else float("nan")


def _abbreviations(view: EngineView):
    if _ff.text_v3():
        return "clean", tier6.abbreviation_spans(view.doc)
    lower = _lower(view)
    if lower is None:
        return "clean", None
    spans = [
        mt.span()
        for abbrev in tier6.THEOLOGICAL_ABBREVIATIONS
        for mt in re.finditer(r"\b" + re.escape(abbrev) + r"\b", lower)
    ]
    return "clean", sorted(spans)


def _engine_word_count(text: str) -> int:
    """Words in ``text`` by the engine's own word rule (``TextDoc.words``)."""
    if _ff.text_v3():
        return sum(1 for t in _text_rules.tokenize(text) if _text_rules.is_word(t))
    return sum(1 for t in _tokenize(text) if t.isalpha())


def _latinate_words(view: EngineView):
    spans = []
    v3 = _ff.text_v3()
    token = _text_rules._TOKEN if v3 else re.compile(r"\b\w+(?:'\w+)?\b")  # TextDoc's own tokenizer
    for mt in token.finditer(view.clean.text):
        word = _text_rules.straight(mt.group(0)) if v3 else mt.group(0)
        low = word.lower()
        if (
            (_text_rules.is_word(word) if v3 else word.isalpha())
            and low not in FUNCTION_WORDS
            and len(low) >= 3
            and prosodic._LATINATE_SUFFIXES.search(low)
        ):
            spans.append(mt.span())
    return "clean", spans


def _latinate_share(n, doc):
    content = [w for w in doc.lower_words if w not in FUNCTION_WORDS and len(w) >= 3]
    return _share_or_half(n, len(content))


def _paragraph_openers(view: EngineView):
    """First sentence of each paragraph tier2.paragraph_topic_position counts,
    found in the prose string the paragraphs were split from (doc.raw)."""
    prose = view.prose.text
    if _ff.text_v3():  # headings are not paragraphs (features/text_rules.py)
        segments = _text_rules.paragraph_spans(prose)
        segments = [(a, b) for a, b in segments if not _text_rules.is_heading_block(prose[a:b])]
    else:
        segments, pos = [], 0
        for mt in re.finditer(r"\n\s*\n", prose):  # tier1._split_paragraphs's own split
            segments.append((pos, mt.start()))
            pos = mt.end()
        segments.append((pos, len(prose)))
        segments = [(a, b) for a, b in segments if prose[a:b].strip()]
    paragraphs = view.doc.paragraphs
    if len(segments) != len(paragraphs):
        return "prose", None
    flags = tier2.paragraph_topic_flags(view.doc) if _ff.text_v3() else None
    spans = []
    for k, ((a, b), para) in enumerate(zip(segments, paragraphs, strict=True)):
        if not (flags[k] if flags is not None else tier2._paragraph_fronted(para)):
            continue
        i = prose.find(para[0], a, b)
        if i == -1:
            return "prose", None
        spans.append((i, i + len(para[0])))
    return "prose", spans


def _list_items(view: EngineView):
    """Each list item tier6.list_item_counts counts, from its marker ("1."
    "b)" a bullet) or its ordinal ("First," "Finally,") to the end of the
    item's first sentence, in stored-text offsets ("original"): a formatted
    item is found in the prose with its line breaks (doc.raw), a running-text
    one in the cleaned string, so the two are mapped back separately. Shown
    in document order, the first places of a paper are the items of its first
    list, one sentence each, often in different paragraphs.

    Only under FEATURE_SET=3: under v1 the habit is a category code for the
    most used style, and its inline count takes any "first" or "finally" in
    the paper ("the first time", "I finally finished"), so its places would
    not be list items."""
    if not _ff.text_v3():
        return "unplaced:list_category", None
    sentences = _sentence_spans(view)
    if sentences is None:
        return "clean", None
    items = [view.prose.span(a, b) for a, b in tier6.formatted_item_spans(view.doc)]
    for a, b in tier6.inline_list_spans(view.doc):
        end = next((s1 for s0, s1 in sentences if s0 <= a < s1), b)
        items.append(view.clean.span(a, end))
    return "original", sorted(items)


def _inline_item_share(n: int, doc: TextDoc) -> float:
    """tier6.list_marker_preference rebuilt from the located items: the share
    written in running text (0.0 with no list)."""
    inline = tier6.list_item_counts(doc)[1]
    return inline / n if n else 0.0


def _ambiguous_sentences(doc: TextDoc) -> list[int]:
    return [i for i, flagged in prosodic._pronoun_ambiguity_flags(doc) if flagged]


#: Habits whose every counted occurrence maps to a place in the text, in the
#: engine's feature order (constants.ALL_FEATURE_CODES). See ADR-013. Habits
#: parsed with spaCy (adjectives, adverbs, clause depth, article omission,
#: mirrored patterns) are left out on purpose: re-parsing every past paper
#: whole with spaCy is what took the pilot instance past its memory (2026-11-17,
#: _paper_values_from_vector).
LOCATABLE: dict[str, Locatable] = {
    spec.code: spec
    for spec in (
        Locatable(
            "mean_sentence_length",
            "sentence",
            "words per sentence",
            None,
            None,
            tier1.mean_sentence_length,
            sentence_length="mean",
        ),
        Locatable(
            "sentence_length_variance",
            "sentence",
            "variance of sentence length (words²)",
            None,
            None,
            tier1.sentence_length_variance,
            sentence_length="spread",
        ),
        Locatable(
            "passive_voice_ratio",
            "match of Original's passive pattern (is/was/been … + -ed/-en word)",
            "share of sentences (capped at one per sentence)",
            _passive,
            _passive_share,
            tier1.passive_voice_ratio,
            what_v3="passive verb (a form of be + the verb done to the subject)",
            unit_v3="passive verbs per sentence",
        ),
        Locatable(
            "modal_verb_ratio",
            "modal verb (can, may, might, must, should, would)",
            "share of words",
            _tokens(MODAL_VERBS, _lex2.modal_spans),
            _per_word,
            tier1.modal_verb_ratio,
        ),
        Locatable(
            "discourse_marker_density",
            "linking word or phrase (first use of each)",
            "per 100 words",
            _markers(None),
            _per100,
            tier2.discourse_marker_density,
            what_v3="linking word or phrase (every use)",
        ),
        Locatable(
            "additive_ratio",
            "adding-on link (also, furthermore, …; first use of each)",
            "share of linking words",
            _markers("additive"),
            _marker_share,
            _ratio("additive"),
            what_v3="adding-on link (also, furthermore, …; every use)",
        ),
        Locatable(
            "adversative_ratio",
            "contrasting link (but, however, …; first use of each)",
            "share of linking words",
            _markers("adversative"),
            _marker_share,
            _ratio("adversative"),
            what_v3="contrasting link (but, however, …; every use)",
        ),
        Locatable(
            "causal_ratio",
            "cause-and-effect link (because, therefore, …; first use of each)",
            "share of linking words",
            _markers("causal"),
            _marker_share,
            _ratio("causal"),
            what_v3="cause-and-effect link (because, therefore, …; every use)",
        ),
        Locatable(
            "temporal_ratio",
            "sequencing link (first, then, finally, …; first use of each)",
            "share of linking words",
            _markers("temporal"),
            _marker_share,
            _ratio("temporal"),
            what_v3="sequencing link (first, then, finally, …; every use)",
        ),
        Locatable(
            "transition_density",
            "transition word or phrase",
            "per 100 words",
            _phrases(TRANSITION_PHRASES, _lex2.transition_spans),
            _per100,
            tier2.transition_density,
        ),
        Locatable(
            "hedging_density",
            "softening word (perhaps, might, seems, …)",
            "per 100 words",
            _v3_or(_phrases(HEDGE_WORDS, _lex2.hedge_spans), tier3.hedge_spans),
            _per100,
            tier3.hedging_density,
        ),
        Locatable(
            "assertion_density",
            "confident-statement word (clearly, certainly, must, …)",
            "per 100 words",
            _v3_or(_phrases(ASSERTION_WORDS, _lex2.assertion_spans), tier3.assertion_spans),
            _per100,
            tier3.assertion_density,
        ),
        Locatable(
            "claim_density",
            "claim or conclusion marker (therefore, this shows, …)",
            "per 100 words",
            _v3_or(_phrases(CLAIM_MARKERS), tier3.claim_spans),
            _per100,
            tier3.claim_density,
        ),
        Locatable(
            "question_ratio",
            "question",
            "share of sentences",
            _sentences_where(tier3.is_question),
            _per_sentence,
            tier3.question_ratio,
        ),
        Locatable(
            "first_person_ratio",
            "first-person word (I, me, we, our, …)",
            "share of personal pronouns",
            _v3_or(_tokens(FIRST_PERSON), lambda doc: tier3.pronoun_spans(doc, True)),
            _first_person_share,
            tier3.first_person_ratio,
        ),
        Locatable(
            "appeal_to_authority_density",
            "source or authority phrase (according to, argues, …)",
            "per 100 words",
            _v3_or(_phrases(set(AUTHORITY_MARKERS)), tier3.authority_spans),
            _per100,
            tier3.appeal_to_authority_density,
        ),
        Locatable("comma_rate", "comma", "per 100 words", _chars(","), _per100, tier4.comma_rate),
        Locatable(
            "semicolon_colon_rate",
            "semicolon or colon",
            "per 100 words",
            _chars(";", ":"),
            _per100,
            tier4.semicolon_colon_rate,
        ),
        Locatable(
            "parenthetical_rate",
            "opening parenthesis",
            "per 100 words",
            _v3_or(_chars("("), tier4.parenthetical_spans),
            _per100,
            tier4.parenthetical_rate,
        ),
        Locatable(
            "dash_rate",
            "dash (—, – or --)",
            "per 100 words",
            _v3_or(_chars("\u2014", "\u2013", "--"), tier4.dash_spans),
            _per100,
            tier4.dash_rate,
            what_v3=(
                "dash (a long or short dash, -- or a hyphen with a space on each side; "
                "not a number range)"
            ),
        ),
        Locatable(
            "quote_rate",
            "opening quotation mark",
            "per 100 words",
            _quote_marks,
            _per100,
            tier4.quote_rate,
            what_v3="quotation in double marks",
        ),
        Locatable(
            "contraction_rate",
            "contraction (don't, it's, …)",
            "per 100 words",
            _contractions,
            _per100,
            tier6.contraction_rate,
        ),
        Locatable(
            "sentence_initial_conjunction_rate",
            "sentence starting with And, But, So, Or, Yet, For or Nor",
            "share of sentences",
            _v3_or(
                _sentences_where(lambda s: _first_word(s) in _INITIAL_CONJ),
                tier6.sentence_initial_conjunction_spans,
            ),
            _per_sentence,
            tier6.sentence_initial_conjunction_rate,
        ),
        Locatable(
            "paragraph_topic_position",
            "paragraph opening with its fullest sentence (first sentence shown)",
            "share of paragraphs",
            _paragraph_openers,
            tier2.paragraph_topic_share,
            tier2.paragraph_topic_position,
        ),
        Locatable(
            "epistemic_certainty_ratio",
            "confident-statement word, counted against softening words",
            "share of stance words",
            _v3_or(_phrases(ASSERTION_WORDS, _lex2.assertion_spans), tier3.assertion_spans),
            lambda n, doc: _share_or_half(n, sum(tier3._epistemic_counts(doc))),
            tier3.epistemic_certainty_ratio,
        ),
        Locatable(
            "source_integration_style",
            "citing sentence followed by the writer's own comment",
            "share of citing sentences",
            _commented_citations,
            _commented_share,
            tier3.source_integration_style,
            what_v3="sentence that quotes or names a source",
            unit_v3="share of sentences",
        ),
        Locatable(
            "list_marker_preference",
            "list item, numbered, lettered or bulleted, or First, Second, Finally "
            "(first sentence shown)",
            "share of list items written inside sentences",
            _list_items,
            _inline_item_share,
            tier6.list_marker_preference,
        ),
        Locatable(
            "counter_argument_ratio",
            "sentence opening with a contrast or concession (however, although, …)",
            "share of sentences",
            _sentences_where(tier3._opens_with_contrast),
            _per_sentence,
            tier3.counter_argument_ratio,
        ),
        Locatable(
            "imperative_density",
            "sentence starting with a command verb (consider, note, remember, …)",
            "per 100 words",
            _sentences_where(tier3._is_imperative),
            _per100,
            tier3.imperative_density,
            what_v3="sentence that gives a command (opens with a plain verb and no subject)",
        ),
        Locatable(
            "that_which_ratio",
            "“that” in a relative-clause pattern, counted against “which”",
            "share of that/which",
            _v3_or(_pattern(tier6.THAT_REL_RE, lower=True), tier6.that_which_spans),
            _that_share,
            tier6.that_which_ratio,
        ),
        Locatable(
            "abbreviation_tendency",
            "short form of a theological term (NT, cf., Rom, …)",
            "share of short forms",
            _abbreviations,
            lambda n, doc: _share_or_half(n, n + tier6._abbreviation_counts(doc)[1]),
            tier6.abbreviation_tendency,
        ),
        Locatable(
            "pronoun_ambiguity_rate",
            "sentence whose he, she, it or they follows two busy sentences",
            "share of sentences with a third-person pronoun",
            _v3_or(_sentence_indices(_ambiguous_sentences), prosodic.pronoun_ambiguity_spans),
            # Under v1 the second count is len(_pronoun_ambiguity_flags(doc)), as
            # before; under FEATURE_SET=3 it is the third-person pronouns read.
            lambda n, doc: _share_or_half(n, prosodic._pronoun_ambiguity_counts(doc)[1]),
            prosodic._pronoun_ambiguity_rate,
            what_v3="he, she, it or they with two or more possible earlier nouns",
            unit_v3="share of third-person pronouns",
        ),
        Locatable(
            "comma_splice_rate",
            "comma followed by it, he, this or the (most are correct sentences)",
            "extractor score (per 100 sentences ÷ 30, capped at 1)",
            _v3_or(_sentences_where(prosodic._is_comma_splice), prosodic.comma_splice_spans),
            lambda n, doc: (
                min(n / doc.sentence_count * 100 / 30.0, 1.0) if doc.sentence_count else 0.0
            ),
            prosodic._comma_splice_rate,
            what_v3="likely comma splice",
        ),
        Locatable(
            "polysyndeton_ratio",
            "list joined with repeated and/or/but, counted against bare comma lists",
            "share of lists",
            _v3_or(_pattern(prosodic._POLY_RE), prosodic.polysyndeton_spans),
            lambda n, doc: _share_or_half(n, n + prosodic._polysyndeton_counts(doc)[1]),
            prosodic._polysyndeton_ratio,
        ),
        Locatable(
            "latinate_ratio",
            "word with a Latin- or French-style ending (-tion, -ment, -ity, …)",
            "share of content words",
            _v3_or(_latinate_words, prosodic.latinate_spans),
            _latinate_share,
            prosodic._latinate_ratio,
        ),
        Locatable(
            "nominalization_density",
            "noun ending in -tion, -ment, -ness, -ity, -ance or -ence",
            "extractor score (per 100 words ÷ 15, capped at 1)",
            _v3_or(_pattern(prosodic._NOMINALIZATION_RE), prosodic.nominalization_spans),
            lambda n, doc: min(n / doc.word_count * 100 / 15.0, 1.0) if doc.word_count else 0.0,
            prosodic._nominalization_density,
        ),
    )
}
# Kept in the engine's feature order (constants.ALL_FEATURE_CODES), as before.
LOCATABLE = {code: LOCATABLE[code] for code in ALL_FEATURE_CODES if code in LOCATABLE}


# ── Located places ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Place:
    start: int  # stored-text offsets of the counted thing
    end: int
    sentence_start: int  # stored-text offsets of the quoted passage
    sentence_end: int
    clipped_start: bool
    clipped_end: bool
    words: int | None = None  # engine word count, for the sentence-length habits
    crosses_set_aside: bool = False  # the counted span runs over text the engine set aside


@dataclass(frozen=True)
class PaperReading:
    """One paper's located places and plain value for one habit."""

    value: float
    places: tuple[Place, ...] | None  # None = could not be located exactly
    #: Why there are no places by design (not a mismatch): a key of UNPLACED_NOTES.
    unplaced: str | None = None


@dataclass(frozen=True)
class _WritersText:
    """A stored text without a .docx's fact lines and tag (page markers
    kept), with offsets both ways. ``cuts`` are the stored ranges left out,
    in order; ``before[k]`` is how many characters the cuts before cut ``k``
    left out, and ``at[k]`` where cut ``k`` falls in ``text``."""

    text: str
    cuts: tuple[tuple[int, int], ...]
    starts: tuple[int, ...]
    before: tuple[int, ...]
    at: tuple[int, ...]

    def to_plain(self, i: int) -> int:
        """The offset in ``text`` of stored offset ``i``."""
        k = bisect_right(self.starts, i) - 1
        if k < 0:
            return i
        a, b = self.cuts[k]
        return i - self.before[k] - (min(i, b) - a)

    def to_stored(self, j: int) -> int:
        """The stored offset of ``text``'s character ``j`` (the stored length
        for ``j == len(text)``)."""
        k = bisect_right(self.at, j) - 1
        return j if k < 0 else j + self.before[k] + self.cuts[k][1] - self.cuts[k][0]

    def end_of(self, j: int) -> int:
        """The stored end offset (exclusive) of ``text[:j]``."""
        return self.to_stored(j - 1) + 1 if j > 0 else 0


@lru_cache(maxsize=16)
def _writers_text(text: str) -> _WritersText | None:
    """``text`` without its fact lines and tag, or None when it has none."""
    cuts = tuple(_docx_facts.fact_spans(text))
    if not cuts:
        return None
    before, at, gone, parts, last = [], [], 0, [], 0
    for a, b in cuts:
        before.append(gone)
        at.append(a - gone)
        parts.append(text[last:a])
        gone, last = gone + b - a, b
    parts.append(text[last:])
    starts = tuple(a for a, _ in cuts)
    return _WritersText("".join(parts), cuts, starts, tuple(before), tuple(at))


def _passage(
    text: str, sentences: list[tuple[int, int]], start: int, end: int
) -> tuple[int, int, bool, bool]:
    """The quoted window: the sentence holding ``start``, or a verbatim window
    of at most about ``MAX_QUOTE_CHARS`` shown characters inside it, cut at
    spaces. Stored-text offsets; a .docx's fact lines inside the window are
    not counted (the window is the one the text without them would get)."""
    sentence = next(((a, b) for a, b in sentences if a <= start < b), None)
    w = _writers_text(text)
    if w is None:
        return _window(text, sentence, start, end)
    p = w.to_plain
    mapped = None if sentence is None else (p(sentence[0]), p(sentence[1]))
    w0, w1, c0, c1 = _window(w.text, mapped, p(start), p(end))
    return w.to_stored(w0), w.end_of(w1), c0, c1


def _window(
    text: str, sentence: tuple[int, int] | None, start: int, end: int
) -> tuple[int, int, bool, bool]:
    s0, s1 = start, end
    if sentence is not None:
        s0, s1 = sentence[0], max(sentence[1], end)
    if s1 - s0 <= MAX_QUOTE_CHARS:
        return s0, s1, False, False
    if end - start >= MAX_QUOTE_CHARS:  # the counted span is itself long (a whole sentence)
        w0, w1 = start, start + MAX_QUOTE_CHARS
    else:
        w0 = max(s0, start - (MAX_QUOTE_CHARS - (end - start)) // 2)
        w1 = max(end, min(s1, w0 + MAX_QUOTE_CHARS))
    # Move inward to a space so no word is cut (still a verbatim slice).
    if w0 > s0:
        k = text.find(" ", w0, min(start, w1))
        w0 = k + 1 if k != -1 else w0
    if w1 < s1:
        k = text.rfind(" ", min(end, w1 - 1) if end < w1 else w0 + 1, w1)
        w1 = k if k > w0 else w1
    return w0, w1, w0 > s0, w1 < s1


def _original_sentences(view: EngineView) -> list[tuple[int, int]] | None:
    spans = _sentence_spans(view)
    if spans is None:
        return None
    return [view.clean.span(a, b) for a, b in spans]


def read_paper(text: str, code: str) -> PaperReading | None:
    """Locate one habit in one paper. None when the habit is not locatable."""
    spec = LOCATABLE.get(code)
    if spec is None:
        return None
    view = engine_view(text)
    if view is None:
        return PaperReading(spec.value(_unmapped_doc(text)), None)
    value = spec.value(view.doc)
    sentences = _original_sentences(view)
    if sentences is None:
        return PaperReading(value, None)
    if spec.sentence_length is not None:
        lengths = [len(_tokenize(s)) for s in view.doc.sentences]
        places = tuple(
            Place(
                a,
                b,
                *_passage(view.original, sentences, a, b),
                words=n,
                crosses_set_aside=_crosses_set_aside(view, a, b),
            )
            for (a, b), n, whole in zip(sentences, lengths, view.doc.whole, strict=True)
            if whole  # a line the counter leaves out is not a sentence to show
        )
        return PaperReading(value, places)
    level, spans = spec.locate(view)
    if spans is None:
        why = level.split(":", 1)[1] if level.startswith("unplaced:") else None
        return PaperReading(value, None, unplaced=why)
    if abs(spec.formula(len(spans), view.doc) - value) > 1e-9:
        return PaperReading(value, None)  # fail closed: counts disagree
    mapped = {"prose": view.prose, "clean": view.clean}.get(level)
    places = []
    for a, b in spans:
        start, end = (a, b) if mapped is None else mapped.span(a, b)
        places.append(
            Place(
                start,
                end,
                *_passage(view.original, sentences, start, end),
                crosses_set_aside=_crosses_set_aside(view, start, end),
            )
        )
    return PaperReading(value, tuple(places))


@_ff.text_cache(maxsize=64)
def _kept_cached(text: str) -> bytes:
    view = engine_view(text)
    kept = bytearray(len(text))
    for o in view.prose.origin:
        if o >= 0:
            kept[o] = 1
    return bytes(kept)


def _kept(view: EngineView) -> bytes:
    """1 for every stored-text character the engine measured."""
    return _kept_cached(view.original)


def _crosses_set_aside(view: EngineView, start: int, end: int) -> bool:
    kept = _kept(view)
    return any(not kept[i] and not view.original[i].isspace() for i in range(start, end))


def measured_coverage(text: str, *, max_ranges: int = 5, preview_chars: int = 80) -> dict[str, Any]:
    """How much of the stored text the engine actually measured.

    Back matter, citations and long quotations are set aside before any
    habit is measured (``features.preprocess``). This lists the set-aside
    stretches (stored-text offsets, a verbatim preview of each) so a reader
    can see what the numbers were taken from.
    """
    view = engine_view(text)
    stored_words = _engine_word_count(text)
    if view is None:
        prose, _ = _pp.preprocess(text)
        return {
            "stored_words": stored_words,
            "measured_words": TextDoc(prose).word_count,
            "set_aside": None,
            "set_aside_count": None,
        }
    kept = _kept(view)
    w = _writers_text(text)
    ranges: list[tuple[int, int]] = []
    i = 0
    while i < len(text):
        if kept[i] or text[i].isspace():
            i += 1
            continue
        j = i
        while j < len(text) and (not kept[j] or text[j].isspace()):
            j += 1
        while j > i and text[j - 1].isspace():
            j -= 1
        ranges.append((i, j))
        i = j
    return {
        "stored_words": stored_words,
        "measured_words": view.doc.word_count,
        "set_aside_count": len(ranges),
        "set_aside": [
            {
                "start": a,
                "end": b,
                "words": len(text[a:b].split()),
                "preview_end": _after(w, a, b, preview_chars),
                "preview": _shown(text, a, _after(w, a, b, preview_chars)),
            }
            for a, b in ranges[:max_ranges]
        ],
    }


def _after(w: _WritersText | None, a: int, b: int, n: int) -> int:
    """The stored offset ``n`` shown characters after ``a``, at most ``b``."""
    if w is None:
        return min(b, a + n)
    return w.end_of(min(w.to_plain(b), w.to_plain(a) + n))


# ── Evidence objects ─────────────────────────────────────────────────────────


def _shown(text: str, a: int, b: int) -> str:
    """``text[a:b]`` as a teacher sees it: a .docx's fact lines and tag left
    out (formatting the upload recorded, not the writer's words), and an
    upload's page marker shown as a space."""
    w = _writers_text(text)
    s = text[a:b] if w is None else w.text[w.to_plain(a) : w.to_plain(b)]
    return s.replace(_matter.PAGE_MARK, " ") if _matter.PAGE_MARK in s else s


def _quote(text: str, place: Place, paper: str) -> dict[str, Any]:
    """``passage`` is ``text[passage_start:passage_end]`` and ``match`` is
    ``text[match_start:match_end]`` (the counted part inside the passage), as
    ``_shown`` shows them; ``start``/``end`` is the whole counted span."""
    m0 = max(place.start, place.sentence_start)
    m1 = min(place.end, place.sentence_end)
    out = {
        "paper": paper,
        "start": place.start,
        "end": place.end,
        "match_start": m0,
        "match_end": m1,
        "match": _shown(text, m0, m1),
        "passage_start": place.sentence_start,
        "passage_end": place.sentence_end,
        "passage": _shown(text, place.sentence_start, place.sentence_end),
        "clipped_start": place.clipped_start,
        "clipped_end": place.clipped_end,
        "crosses_set_aside": place.crosses_set_aside,
    }
    if place.words is not None:
        out["words"] = place.words
    return out


def _pick(places: Sequence[Place], limit: int) -> list[Place]:
    """First places in document order, one per passage (deterministic)."""
    seen, picked = set(), []
    for place in places:
        key = (place.sentence_start, place.sentence_end)
        if key in seen:
            continue
        seen.add(key)
        picked.append(place)
        if len(picked) == limit:
            break
    return picked


def _typical_pick(places: Sequence[Place], mean: float, limit: int) -> list[Place]:
    """Sentences closest to the paper's own mean length, ties in document order."""
    return sorted(places, key=lambda p: (abs((p.words or 0) - mean), p.start))[:limit]


def _spread_pick(places: Sequence[Place], limit: int) -> list[Place]:
    """Interleave the longest and shortest sentences, never repeating one."""
    longest = sorted(places, key=lambda p: (-(p.words or 0), p.start))
    shortest = sorted(places, key=lambda p: ((p.words or 0), p.start))
    picked: list[Place] = []
    for place in [x for pair in zip(longest, shortest, strict=False) for x in pair]:
        if place not in picked:
            picked.append(place)
        if len(picked) == limit:
            break
    return picked


def _unmarked(text: str, paper: str, limit: int) -> list[dict[str, Any]]:
    """The longest sentences of a paper that has none of a habit's places.

    When one side counts a habit and the other side never uses it, the side
    without it would show nothing at all. Its longest sentences, quoted
    verbatim with nothing marked, are where the habit would most likely have
    appeared, so a teacher can read the two sides together. Longest first,
    ties in document order; at most ``limit``; [] when the paper's sentences
    cannot be mapped back to the stored text exactly (fail closed).
    """
    view = engine_view(text)
    sentences = _original_sentences(view) if view is not None else None
    if not sentences:
        return []
    sized = [(len(_tokenize(text[a:b])), a, b) for a, b in sentences]
    out = []
    for words, a, _b in sorted(sized, key=lambda x: (-x[0], x[1]))[:limit]:
        p0, p1, c0, c1 = _passage(text, sentences, a, a)
        out.append(
            {
                "paper": paper,
                "passage_start": p0,
                "passage_end": p1,
                "passage": _shown(text, p0, p1),
                "clipped_start": c0,
                "clipped_end": c1,
                "words": words,
            }
        )
    return out


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 4)


def build_feature_evidence(
    feature: dict[str, Any],
    submission_text: str,
    baselines: Sequence[tuple[str, str]],
    *,
    rank: int,
    max_examples: int = MAX_EXAMPLES,
) -> dict[str, Any]:
    """Evidence for one of the engine's differing habits.

    ``feature`` is one ``destructive_features`` item (code, submission_value,
    baseline_value, delta). ``baselines`` is ``[(label, text), ...]`` in a
    fixed order.
    """
    code = feature["code"]
    name, description = _name_and_description(code)
    delta = float(feature.get("delta", 0.0) or 0.0)
    direction = "higher" if delta > 0 else "lower" if delta < 0 else "same"
    out: dict[str, Any] = {
        "rank": rank,
        "code": code,
        "name": name,
        "description": description,
        "direction": direction,
        "engine_scale": {
            "this_paper": _round(feature.get("submission_value")),
            "past_papers_average": _round(feature.get("baseline_value")),
            "note": ENGINE_SCALE_NOTE,
        },
        "locatable": code in LOCATABLE,
        "display": display_info(code),
    }
    spec = LOCATABLE.get(code)
    if spec is None:
        out["note"] = whole_text_note(code)
        return out
    this = read_paper(submission_text, code)
    past = [(label, text, read_paper(text, code)) for label, text in baselines]
    past_values = [r.value for _, _, r in past]
    out["plain"] = {
        "unit": spec.unit,
        "this_paper": _round(this.value),
        "past_papers": [{"paper": label, "value": _round(r.value)} for label, _, r in past],
        "past_range": [_round(min(past_values)), _round(max(past_values))] if past_values else None,
    }
    out["what_is_marked"] = spec.what
    if this.places is None or any(r.places is None for _, _, r in past):
        out["locatable"] = False
        readings = [this, *(r for _, _, r in past)]
        unplaced = {r.unplaced for r in readings if r.places is None}
        # Only when every paper without places has none by design, never for a mismatch.
        out["note"] = (
            UNPLACED_NOTES[next(iter(unplaced))]
            if len(unplaced) == 1 and None not in unplaced
            else NOT_LOCATED_NOTE
        )
        return out

    def chosen(places, reading):
        if spec.sentence_length == "mean":
            return _typical_pick(places, reading.value, max_examples)
        if spec.sentence_length:
            return _spread_pick(places, max_examples)
        return _pick(places, max_examples)

    out["this_paper"] = {
        "count": len(this.places),
        "examples": [_quote(submission_text, p, "this paper") for p in chosen(this.places, this)],
    }
    # Past papers: take examples round-robin across papers in their fixed order.
    per_paper = [(label, text, chosen(r.places, r)) for label, text, r in past]
    examples: list[dict[str, Any]] = []
    depth = 0
    while len(examples) < max_examples and any(depth < len(c) for _, _, c in per_paper):
        for label, text, picks in per_paper:
            if depth < len(picks) and len(examples) < max_examples:
                examples.append(_quote(text, picks[depth], label))
        depth += 1
    out["past_papers"] = {
        "count": sum(len(r.places) for _, _, r in past),
        "per_paper": [{"paper": label, "count": len(r.places)} for label, _, r in past],
        "examples": examples,
    }
    if not spec.sentence_length:
        if not this.places:
            out["note"] = f"No {spec.what} appears in this paper."
            if out["past_papers"]["count"]:
                out["this_paper"]["unmarked"] = _unmarked(
                    submission_text, "this paper", max_examples
                )
        elif not out["past_papers"]["count"]:
            out["note"] = f"No {spec.what} appears in the past papers."
            # Round-robin over the past papers, as for the counted examples.
            per = [_unmarked(text, label, max_examples) for label, text in baselines]
            unmarked: list[dict[str, Any]] = []
            depth = 0
            while len(unmarked) < max_examples and any(depth < len(u) for u in per):
                for u in per:
                    if depth < len(u) and len(unmarked) < max_examples:
                        unmarked.append(u[depth])
                depth += 1
            out["past_papers"]["unmarked"] = unmarked
    return out


#: Related habits shown together on the past-paper page. Every quotable habit
#: sits in exactly one family; the order here is the order the page draws.
FAMILIES: dict[str, tuple[str, ...]] = {
    "Sentence shape": (
        "mean_sentence_length",
        "sentence_length_variance",
        "comma_rate",
        "semicolon_colon_rate",
        "dash_rate",
        "parenthetical_rate",
        "sentence_initial_conjunction_rate",
        "comma_splice_rate",
        "polysyndeton_ratio",
    ),
    "Linking ideas": (
        "discourse_marker_density",
        "additive_ratio",
        "adversative_ratio",
        "causal_ratio",
        "temporal_ratio",
        "transition_density",
        "counter_argument_ratio",
        "paragraph_topic_position",
        "list_marker_preference",
        "that_which_ratio",
    ),
    "Voice": (
        "first_person_ratio",
        "contraction_rate",
        "question_ratio",
        "modal_verb_ratio",
        "passive_voice_ratio",
        "imperative_density",
        "pronoun_ambiguity_rate",
        "latinate_ratio",
        "nominalization_density",
        "abbreviation_tendency",
    ),
    "Claims and confidence": (
        "hedging_density",
        "assertion_density",
        "claim_density",
        "appeal_to_authority_density",
        "quote_rate",
        "epistemic_certainty_ratio",
        "source_integration_style",
    ),
}


def family_of(code: str) -> str | None:
    for name, codes in FAMILIES.items():
        if code in codes:
            return name
    return None


def _extremes_pick(places: Sequence[Place]) -> list[tuple[str | None, Place]]:
    """The longest and the shortest sentence, always two different sentences.

    A lone sentence is neither, so it carries no role; nor do two sentences
    of the same length (every sentence is then one length).
    """
    if not places:
        return []
    if len(places) == 1:
        return [(None, places[0])]
    longest = min(places, key=lambda p: (-(p.words or 0), p.start))
    shortest = min((p for p in places if p is not longest), key=lambda p: ((p.words or 0), p.start))
    if (longest.words or 0) == (shortest.words or 0):
        return [(None, longest), (None, shortest)]
    return [("longest", longest), ("shortest", shortest)]


def _name_and_description(code: str) -> tuple[str, str]:
    name, description = describe(code)
    info = feature_info().get(code)
    if info is not None and code not in _REWORDED_HABITS:
        # Written from the extractor code, so it says how the number is made.
        description = info["description"]
    return name, description


def can_show(habit: str) -> bool:
    """Whether ``build_past_paper_examples`` has an example of ``habit``: it is
    quoted sentence by sentence, or shown by a passage (habit_examples.py)."""
    return habit in LOCATABLE or (_ff.text_v3() and habit in _examples.EXAMPLES)


def _shown_by_a_passage(habit: str, baselines: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """The same answer for one habit that no counted sentence shows: a passage
    from each past paper, with no family around it."""
    name, description = _name_and_description(habit)
    spec = _examples.EXAMPLES[habit]
    feature: dict[str, Any] = {
        "code": habit,
        "name": name,
        "description": description,
        "unit": feature_info()[habit]["unit"],
        "display": display_info(habit),
        "what_is_marked": spec.what,
        "kind": "whole_text",
        "per_paper": [
            {
                "paper": label,
                "value": None,
                "count": None,
                "examples": [],
                "example": _examples.example_side(habit, text, label),
            }
            for label, text in baselines
        ],
    }
    if spec.legend:
        feature["legend"] = list(spec.legend)
    return {
        "family": "",
        "habit": habit,
        "families": [{"name": n, "habits": list(codes)} for n, codes in FAMILIES.items()],
        "features": [feature],
    }


def build_past_paper_examples(habit: str, baselines: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """Every habit in ``habit``'s family, with real sentences from each past
    paper; one habit alone when no counted sentence shows it."""
    if habit not in LOCATABLE and can_show(habit):
        return _shown_by_a_passage(habit, baselines)
    family = family_of(habit)
    if habit not in LOCATABLE or family is None:
        raise ValueError(f"{habit!r} is not a quotable habit")
    codes = FAMILIES[family]
    # Each paper is read for every habit in the family together, so its
    # engine_view stays cached while it is used, however many papers there are.
    readings = [[read_paper(text, code) for code in codes] for _, text in baselines]
    features: list[dict[str, Any]] = []
    for i, code in enumerate(codes):
        spec = LOCATABLE[code]
        name, description = _name_and_description(code)
        per_paper: list[dict[str, Any]] = []
        for (label, text), paper_readings in zip(baselines, readings, strict=True):
            r = paper_readings[i]
            if r.places is None:
                picks: list[tuple[str | None, Place]] = []
            elif spec.sentence_length == "mean":
                picks = [("typical", p) for p in _typical_pick(r.places, r.value, MAX_EXAMPLES)]
            elif spec.sentence_length:
                picks = _extremes_pick(r.places)
            else:
                picks = [(None, p) for p in _pick(r.places, MAX_EXAMPLES)]
            per_paper.append(
                {
                    "paper": label,
                    "value": _round(r.value),
                    "count": None if r.places is None else len(r.places),
                    "examples": [
                        {"role": role, "quote": _quote(text, p, label)} for role, p in picks
                    ],
                }
            )
        entry: dict[str, Any] = {
            "code": code,
            "name": name,
            "description": description,
            "unit": spec.unit,
            "display": display_info(code),
            "what_is_marked": spec.what,
            "kind": "located",
            "per_paper": per_paper,
        }
        if any(p["count"] is None for p in per_paper):
            unplaced = {pr[i].unplaced for pr in readings if pr[i].places is None}
            entry["note"] = (
                UNPLACED_NOTES[next(iter(unplaced))]
                if len(unplaced) == 1 and None not in unplaced
                else NOT_LOCATED_NOTE
            )
        features.append(entry)
    return {
        "family": family,
        "habit": habit,
        "families": [{"name": n, "habits": list(codes)} for n, codes in FAMILIES.items()],
        "features": features,
    }


def build_evidence(
    destructive_features: Sequence[dict[str, Any]],
    submission_text: str,
    baselines: Sequence[tuple[str, str]],
    *,
    top_n: int = DEFAULT_TOP_N,
    max_examples: int = MAX_EXAMPLES,
    all_features: bool = False,
    submission_vector: Any = None,
    baseline_vectors: Sequence[Any] | None = None,
    past_average: Any = None,
    score_sizes: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Evidence for the engine's top differing habits, in the engine's order.

    With ``all_features`` the result also lists every measurement in the
    vector (``build_all_features``); the vector arguments and ``score_sizes``
    pass through.
    """
    features = [
        build_feature_evidence(f, submission_text, baselines, rank=i + 1, max_examples=max_examples)
        for i, f in enumerate(list(destructive_features)[:top_n])
    ]
    if _ff.text_v3():
        past_unmeasured = [_nothing.unmeasured_codes(text) for _, text in baselines]
        for f in features:
            _drop_unmeasured_past(f, [f["code"] in u for u in past_unmeasured])
    out: dict[str, Any] = {
        "measured": {
            "this_paper": measured_coverage(submission_text),
            "past_papers": [
                {"paper": label, **measured_coverage(text)} for label, text in baselines
            ],
        },
        "ordering": "Original's own order of the habits furthest from the writer's "
        "usual range (destructive_features).",
        "quotes_are_verbatim": True,
        "features": features,
        "locatable_codes": list(LOCATABLE),
    }
    if all_features:
        full = build_all_features(
            submission_text,
            baselines,
            submission_vector=submission_vector,
            baseline_vectors=baseline_vectors,
            past_average=past_average,
            top_codes=[f["code"] for f in features],
            max_examples=max_examples,
            score_sizes=score_sizes,
        )
        by_code = {f["code"]: f["engine_scale"] for f in full}
        out["feature_count"] = FEATURE_DIM
        out["all_features_ordering"] = (
            ALL_FEATURES_ORDERING if score_sizes is None else SCORE_ORDERING
        )
        out["past_average_matches_top_list"] = all(
            f["engine_scale"]["past_papers_average"] is None
            or abs(
                by_code[f["code"]]["past_papers_average"] - f["engine_scale"]["past_papers_average"]
            )
            < 1e-3
            for f in features
            if f["code"] in by_code
        )
        out["all_features"] = full
        if baseline_intervals_enabled() and len(baselines) >= 2:
            # Which rule the "outside" flags follow, and how firm the
            # comparison is (BASELINE_INTERVALS; absent when off).
            compared = sum(1 for f in full if f["kind"] in ("located", "whole_text"))
            out["range_rule"] = "interval"
            out["thin_baseline"] = thin_baseline_block(len(baselines), compared)
    return out


def countable_overview(
    submission_text: str, baselines: Sequence[tuple[str, str]]
) -> list[dict[str, Any]]:
    """Every locatable habit's plain value, this paper vs each past paper.

    Fixed feature order, not a ranking. Numbers only; no quotes.
    """
    rows = []
    views = [engine_view(submission_text)] + [engine_view(t) for _, t in baselines]
    docs = [
        v.doc if v is not None else _unmapped_doc(t)
        for v, t in zip(views, [submission_text] + [t for _, t in baselines], strict=True)
    ]
    for code, spec in LOCATABLE.items():
        this_value = spec.value(docs[0])
        past = [spec.value(d) for d in docs[1:]]
        lo, hi = (min(past), max(past)) if past else (None, None)
        rows.append(
            {
                "code": code,
                "name": describe(code)[0],
                "unit": spec.unit,
                "this_paper": _round(this_value),
                "past_range": [_round(lo), _round(hi)] if past else None,
                "outside_past_range": bool(past) and not (lo - 1e-12 <= this_value <= hi + 1e-12),
            }
        )
    return rows


# ── Every measurement in the vector (ADR-013, all-features extension) ────────

WHOLE_TEXT_NOTE = NUMBERS_ONLY_NOTE
PLAIN_UNREADABLE_NOTE = (
    "Compared in words only: a paper sits at an end of the range Original expects for "
    "this habit, where its value in plain units is not kept."
)
#: Under FEATURE_SET=3, for a habit a paper gave too little to measure (fewer
#: opportunities than its floor, features/opportunity.py): the engine leaves
#: that paper out of this habit, so there is no value in plain units for it.
NOTHING_TO_MEASURE_NOTE = (
    "At least one paper had too few cases of this habit to measure, so Original leaves "
    "that paper out of the comparison for it."
)
#: For a habit whose extractor returns a score of its own, with no everyday unit.
OWN_SCORE_NOTE = "Original measures this as a score of its own, with no everyday unit."
#: The documented order of the full list.
ALL_FEATURES_ORDERING = (
    "Sorted by how far this paper sits from the past-paper average on Original's internal "
    "scale, times the weight Original gives that measurement's group (constants."
    "TIER_WEIGHTS). Ties, "
    "including every measurement that does not differ, keep the engine's feature order "
    "(constants.ALL_FEATURE_CODES). Original's own top list only takes measurements more "
    "than one standard deviation from the writer's usual range, so a measurement can sit "
    "high here and still be missing from that list, for example when the past papers "
    "themselves vary widely on it. Comparison measurements that the past papers have no "
    "value for come last, not compared and not sized."
)
#: The order when the caller passes the score's own sizes (the API does).
SCORE_ORDERING = (
    "Sorted by how much each habit moved the distance in this score. Habits the score did "
    "not use come after them, and comparison habits last. A habit is left out of the score "
    "when all of the student's past papers gave the same number for it."
)
#: Shown when the score's top list used a different past-paper average.
AVERAGE_DIFFERS_NOTE = (
    "The past-paper averages in Original's own top list differ from the ones in the full "
    "list (for example when the score blended in a wider reference average for a short "
    "baseline, or some past papers have no stored text), so compare the two lists with care."
)
KIND_WORDS = {
    "located": "counted at places in the text",
    "whole_text": "whole-text measurement",
    "off": "switched off",
    "not_compared": NOT_COMPARED_WORDS,
}


@_ff.text_cache(maxsize=32)
def _paper_values(
    text: str,
) -> tuple[tuple[float, ...], tuple[float, ...], frozenset[str]]:
    """(raw, 0-1, unmeasured) for every code in ``ALL_FEATURE_CODES``, one paper.

    The 0–1 values are ``extract_features`` itself; raw values come from the
    same extraction before ``NORM_BOUNDS`` (NaN for comparison codes, which
    have no raw value in default scoring). ``unmeasured`` names the habits the
    paper gave nothing to measure (FEATURE_SET=3 only): their 0-1 value is the
    middle of the scale and their raw value is NaN, since the bounds midpoint
    the extraction holds for them is not a value in plain units.
    """
    from .features.pipeline import _normalise, extract_raw_and_unmeasured

    raw, unmeasured = extract_raw_and_unmeasured(text)
    raw_row = tuple(
        float("nan") if c in unmeasured else float(raw.get(c, float("nan")))
        for c in ALL_FEATURE_CODES
    )
    norm_row = tuple(
        _normalise(raw[c], c) if c in BASE_FEATURE_CODES else 0.5 for c in ALL_FEATURE_CODES
    )
    return raw_row, norm_row, unmeasured


@_ff.text_cache(maxsize=64)
def _light_raw(text: str) -> tuple[dict[str, float], frozenset[str]]:
    """Raw values for the habits the pages show in plain units, and no others,
    with the habits the paper gave nothing to measure (FEATURE_SET=3 only,
    ``opportunity.below_floor`` on the same ``TextDoc``; empty otherwise).

    A whole-text habit is shown in plain units only when it has a unit
    (``evidence_features``), and every such habit comes from Tiers 1 to 7 or
    16. This runs those extractors (the same functions, on the same
    ``preprocess``/``TextDoc`` strings, as ``extract_raw_features``) except
    Tier 5, which parses the whole paper with spaCy. Tiers 8 to 15 are never
    run: they hold the catastrophe index's per-paragraph full-pipeline parse
    and sentence embeddings, and none of their values is shown in plain units.
    Cached by text, so analysing several papers for one student reads each
    past paper once per process. (Under FEATURE_SET=2 the reworked hedging and
    modal counts read word classes from the shared spaCy pipeline, so this
    then parses the paper once with it; never under the default.)
    """
    from .features.tier7 import extract_tier7
    from .features.tier16 import extract_tier16

    prose, citation_data = _pp.preprocess(text)
    doc = TextDoc.for_paper(prose, citation_data)
    raw: dict[str, float] = {}
    for extract in (
        tier1.extract_tier1,
        tier2.extract_tier2,
        tier3.extract_tier3,
        tier4.extract_tier4,
        lambda d: tier6.extract_tier6(d, citation_data),
        extract_tier7,
    ):
        raw.update(extract(doc))
    raw.update(extract_tier16(citation_data))
    unmeasured: frozenset[str] = frozenset()
    if _ff.text_v3():
        from .features.opportunity import below_floor, counts_for

        unmeasured = below_floor(counts_for(doc, citation_data))
    return raw, unmeasured


def _unnormalise(value: float, code: str) -> float:
    """The raw value behind a 0-1 value, read back through ``NORM_BOUNDS``
    (the fs3 bounds of ``features/norm_v3.py`` under FEATURE_SET=3, the same
    ones ``_normalise`` used).

    ``_normalise`` is a straight line clipped at 0 and 1, so a value strictly
    inside (0, 1) gives the raw value back exactly. At either end the raw value
    could be anywhere beyond that bound, so it is unknown (NaN), never guessed.
    """
    from .features.norm_v3 import bounds_for

    bounds = bounds_for(code, _ff.text_v3())
    if bounds is None:
        return float("nan")
    lo, hi = bounds
    if hi <= lo or not 0.0 < value < 1.0:
        return float("nan")
    return lo + value * (hi - lo)


def _paper_values_from_vector(
    text: str, vector: Any
) -> tuple[tuple[float, ...], tuple[float, ...], frozenset[str]]:
    """(raw, 0-1, unmeasured) for one paper when the engine's own vector is at hand.

    The 0–1 row is that vector. Raw values come from ``_light_raw``; every
    other code (Tier 5's seven plain-unit habits among them) is read back from
    the vector (``_unnormalise``). No whole-paper spaCy parse runs: before
    this, a scoring request on a student with long past papers re-ran the full
    extraction on every one and took the pilot's 512 MB instance past its
    memory (a 502 for every page until it restarted, 2026-11-17).
    """
    norm = _as_row(vector)
    light, unmeasured = _light_raw(text)
    raw = tuple(
        float("nan")
        if code in unmeasured
        else float(light[code])
        if code in light
        else _unnormalise(norm[d], code)
        for d, code in enumerate(ALL_FEATURE_CODES)
    )
    return raw, tuple(norm), unmeasured


def recency_weighted_mean(vectors: Sequence[Sequence[float]]) -> list[float]:
    """Past-paper average the way ``StudentState.baseline_mean`` takes it.

    ``vectors`` are oldest first, all with the same authentication weight
    (the batch scorer uploads every past paper as ``verified``): weight of
    paper ``i`` is ``RECENCY_DECAY ** (N - 1 - i)``, newest 1.0.
    """
    n = len(vectors)
    if not n:
        return [0.5] * FEATURE_DIM
    weights = [RECENCY_DECAY ** (n - 1 - i) for i in range(n)]
    total = sum(weights)
    return [
        sum(w * float(v[d]) for w, v in zip(weights, vectors, strict=True)) / total
        for d in range(FEATURE_DIM)
    ]


def _as_row(vector: Any) -> list[float]:
    """A vector as floats in ``ALL_FEATURE_CODES`` order (dict or sequence)."""
    if isinstance(vector, dict):
        return [float(vector[c]) for c in ALL_FEATURE_CODES]
    return [float(x) for x in vector]


# ── Per-part breakdowns for whole-paper habits (display only) ────────────────
# A whole-paper score with cheap intermediate values gets those values shown
# instead of its one 0–1 number: the same arithmetic as the extractor, before
# it is folded into the score. Below the extractor's own minimum it says "too
# short to measure" rather than show the stand-in value.

ARC_MIN_SENTENCES = _nothing.ARC_MIN_SENTENCES  # _arc_resolution_score: 0.5 below this
VOCAB_MIN_WORDS = _nothing.VOCAB_MIN_WORDS  # vocabulary_introduction_rate: 0.5 below this
BREAKDOWN_CLOSING = 3


def _unmapped_doc(text: str) -> TextDoc:
    prose, citation_data = _pp.preprocess(text)
    return TextDoc.for_paper(prose, citation_data)


def _doc_of(text: str) -> TextDoc:
    view = engine_view(text)
    return view.doc if view is not None else _unmapped_doc(text)


def _arc_quarters(doc: TextDoc) -> list[float] | None:
    """Average words per sentence in each quarter of the paper, exactly as
    prosodic._arc_resolution_score splits it (the last quarter takes the
    remainder). None under ARC_MIN_SENTENCES, where the extractor returns 0.5.

    FEATURE_SET=3: the last part is the extractor's own last quarter
    (``prosodic.last_quarter_size``), the rest is shown in three parts as equal
    as can be, and the floor is the extractor's 12 sentences."""
    sents = doc.whole_sentences
    if _ff.text_v3():
        n = len(sents)
        if n < prosodic._ARC_MIN_SENTENCES:
            return None
        counts = [prosodic.sentence_words_v3(x) for x in sents]
        head = n - prosodic.last_quarter_size(n)
        first = (head + 2) // 3  # what is left over goes to the earliest parts
        second = first + (head + 1) // 3
        thirds = [counts[:first], counts[first:second], counts[second:head], counts[head:]]
        return [round(sum(part) / len(part), 1) for part in thirds]
    if len(sents) < ARC_MIN_SENTENCES:
        return None
    lengths = [len(_tokenize(x)) for x in sents]
    q = len(lengths) // 4
    parts = [lengths[:q], lengths[q : 2 * q], lengths[2 * q : 3 * q], lengths[3 * q :]]
    return [round(sum(part) / len(part), 1) for part in parts]


def _vocab_tenths(doc: TextDoc) -> list[float] | None:
    """Share of the paper's distinct words already used at the end of each
    tenth of the text, as tier7.vocabulary_introduction_rate counts them. None
    under VOCAB_MIN_WORDS, where the extractor returns 0.5. Under fs3 these are
    the extractor's own ten numbers, so they average to the habit's value."""
    words = doc.lower_words
    if _ff.text_v3():
        tenths = tier7.introduction_tenths_v3(words)
        return None if tenths is None else [round(t, 4) for t in tenths]
    if len(words) < VOCAB_MIN_WORDS:
        return None
    size = max(1, len(words) // 10)
    seen: set[str] = set()
    cumulative = []
    for i in range(10):
        start = i * size
        end = min(start + size, len(words)) if i < 9 else len(words)
        seen.update(words[start:end])
        cumulative.append(len(seen))
    return [round(c / cumulative[-1], 4) for c in cumulative]


_BREAKDOWNS: dict[str, dict[str, Any]] = {
    "arc_resolution_score": {
        "kind": "quarters",
        "label": "Average sentence length in each quarter of the paper",
        "parts": ["1st quarter", "2nd quarter", "3rd quarter", "last quarter"],
        "unit": "words per sentence",
        "style": "unit",
        "too_short": "Too short to measure (under 8 sentences).",
        "too_short_v3": "Too short to measure (under 12 sentences).",
        "compute": _arc_quarters,
    },
    "vocabulary_introduction_rate": {
        "kind": "tenths",
        "label": "Share of the paper's different words already used, tenth by tenth",
        "label_v3": (
            "Share of the different words in 250 words in a row that are already used, "
            "tenth by tenth, averaged over the paper (a shorter paper is read whole)"
        ),
        "parts": [f"{10 * (i + 1)}%" for i in range(10)],
        "unit": "of the paper's different words",
        "unit_v3": "of the different words in the stretch",
        "style": "percent",
        "too_short": "Too short to measure (under 20 words).",
        "too_short_v3": "Too short to measure (100 words or fewer).",
        "compute": _vocab_tenths,
    },
}


def _closing_quotes(text: str, paper: str, limit: int) -> list[dict[str, Any]]:
    """The paper's last sentences, verbatim, in document order ([] if the
    sentences cannot be mapped back exactly: fail closed)."""
    view = engine_view(text)
    sentences = _original_sentences(view) if view is not None else None
    if not sentences:
        return []
    out = []
    for a, b in sentences[-limit:]:
        p0, p1, c0, c1 = _passage(text, sentences, a, b)
        out.append(
            {
                "paper": paper,
                "passage_start": p0,
                "passage_end": p1,
                "passage": _shown(text, p0, p1),
                "clipped_start": c0,
                "clipped_end": c1,
                "words": len(_tokenize(text[a:b])),
            }
        )
    return out


def build_breakdown(
    code: str, submission_text: str, baselines: Sequence[tuple[str, str]]
) -> dict[str, Any] | None:
    """The per-part values behind ``code``'s whole-paper score, this paper and
    each past paper, or None when the habit has no breakdown."""
    spec = _BREAKDOWNS.get(code)
    if spec is None:
        return None
    out = {k: v for k, v in spec.items() if k != "compute" and not k.endswith("_v3")}
    if _ff.text_v3():
        out.update({k[:-3]: v for k, v in spec.items() if k.endswith("_v3")})
    out["this_paper"] = spec["compute"](_doc_of(submission_text))
    out["past_papers"] = [
        {"paper": label, "values": spec["compute"](_doc_of(text))} for label, text in baselines
    ]
    if code == "arc_resolution_score":
        out["closing"] = {
            "what": "closing sentences",
            "this_paper": _closing_quotes(submission_text, "this paper", BREAKDOWN_CLOSING),
            "past_papers": [
                q
                for label, text in baselines[-1:]
                for q in _closing_quotes(text, label, BREAKDOWN_CLOSING)
            ],
        }
    return out


def _rr(value: float) -> float | None:
    return None if value != value else _round(value)  # NaN -> None


#: Habits that count something, where 0 means the paper has none of it (not a
#: stand-in): rates per 100 words or per 1,000 words and shares of sentences.
#: Every one has NORM_BOUNDS starting at 0, so an engine value of 0 is a real 0.
COUNT_HABITS: frozenset[str] = frozenset(
    {
        code
        for code, spec in LOCATABLE.items()
        if spec.unit in ("per 100 words", "share of sentences")
    }
    | {
        "passive_voice_ratio",
        "comma_splice_rate",
        "nominalization_density",
        "block_quote_rate",
        "paraphrase_density",
        "theological_register_score",
        "chiasmus_rate",
        "article_omission_rate",
    }
)


def _cases(
    code: str, this_unmeasured: frozenset[str], past_unmeasured: Sequence[frozenset[str]]
) -> dict[str, Any]:
    """Whether each paper had anything to measure for ``code`` (report only)."""
    return {
        "this_paper": code in this_unmeasured,
        "past_papers": [code in u for u in past_unmeasured],
    }


def _drop_unmeasured_past(entry: dict[str, Any], past_flags: Sequence[bool]) -> None:
    """FEATURE_SET=3: a past paper that gave this habit too little to measure is
    left out of the score's average and range, so its stand-in is no reading of
    the writer: its value is sent as None and the range covers the others. Other
    measurements still count the stand-in, so they are left exactly as they were."""
    if not _ff.text_v3() or not any(past_flags):
        return
    for block in (entry.get("engine_scale"), entry.get("plain")):
        papers = block.get("past_papers") if isinstance(block, dict) else None
        if not papers:
            continue
        for paper, unmeasured in zip(papers, past_flags, strict=True):
            if unmeasured:
                paper["value"] = None
        kept = [p["value"] for p in papers if p["value"] is not None]
        block["past_range"] = [min(kept), max(kept)] if kept else None


def _none_anywhere(
    code: str, this: float, past: Sequence[float], unmeasured: dict[str, Any]
) -> bool:
    """A count habit at a real 0 on this paper and on every past paper."""
    if code not in COUNT_HABITS or not past:
        return False
    if unmeasured["this_paper"] or any(unmeasured["past_papers"]):
        return False
    return all(v <= 1e-12 for v in (this, *past))


def _plain_end(value: float, code: str) -> float:
    """An interval end on the engine scale read back into plain units. Inside
    (0, 1) that is ``_unnormalise``; an end clipped to 0 or 1 is shown as the
    bound itself (the interval reaches the end of the range Original expects).
    NaN when the habit has no bounds."""
    from .features.norm_v3 import bounds_for

    if 0.0 < value < 1.0:
        return _unnormalise(value, code)
    bounds = bounds_for(code, _ff.text_v3())
    if bounds is None or bounds[1] <= bounds[0]:
        return float("nan")
    return bounds[0] if value <= 0.0 else bounds[1]


def _add_plain_usual_range(
    plain: dict[str, Any],
    code: str,
    this: float,
    past: Sequence[float],
    ulo: float,
    uhi: float,
) -> None:
    """BASELINE_INTERVALS: the usual range in plain units, ``plain["usual_range"]``.

    The engine-scale interval ends are read back through the habit's bounds,
    which is only right when the plain values shown ARE the engine values read
    back. That is checked on every paper whose engine value is inside (0, 1);
    when it fails (a plain unit counted another way), or nothing can be
    checked, the plain lowest-to-highest stays and ``usual_range_rule`` says
    so (``min_max``), so a page never pairs interval words with min-max numbers.
    """
    shown = [plain.get("this_paper")] + [
        p.get("value") for p in plain.get("past_papers") or [] if isinstance(p, dict)
    ]
    engine = [this, *past]
    checked = 0
    agrees = len(shown) == len(engine)
    for v, e in zip(shown, engine, strict=False) if agrees else ():
        if v is None or not 0.0 < e < 1.0:
            continue
        back = _unnormalise(e, code)
        if back != back or abs(back - float(v)) > 1e-3 * max(1.0, abs(float(v))):
            agrees = False
            break
        checked += 1
    lo, hi = _plain_end(ulo, code), _plain_end(uhi, code)
    if agrees and checked and lo == lo and hi == hi:
        plain["usual_range"] = [_round(lo), _round(hi)]
        plain["usual_range_rule"] = "interval"
    else:
        plain["usual_range"] = plain.get("past_range")
        plain["usual_range_rule"] = "min_max"


def build_all_features(
    submission_text: str,
    baselines: Sequence[tuple[str, str]],
    *,
    submission_vector: Any = None,
    baseline_vectors: Sequence[Any] | None = None,
    past_average: Any = None,
    top_codes: Sequence[str] = (),
    max_examples: int = MAX_EXAMPLES,
    score_sizes: Mapping[str, float] | None = None,
) -> list[dict[str, Any]]:
    """One entry for every code in the engine's vector, largest difference first.

    By default the 0–1 values are recomputed with ``extract_features`` and
    the past-paper average is the recency-weighted mean. A caller holding the
    engine's own vectors (the API) passes ``submission_vector``,
    ``baseline_vectors`` and ``past_average`` so the page shows exactly the
    numbers the score used. Raw (plain-unit) values are always recomputed
    from the texts. Nothing here feeds back into a score.

    ``score_sizes`` (``InterferenceDecomposition.score_sizes``) holds the
    habits the score used and how much each moved it: the list then stands in
    that order, unused habits after, and each entry says ``used_in_score``.
    """
    info = feature_info()
    if baseline_vectors is not None and len(baseline_vectors) != len(baselines):
        raise ValueError("one baseline vector per baseline text")
    # With the engine's own vectors (the API), no paper is parsed whole again:
    # see _paper_values_from_vector. Without them (scripts), the full extraction.
    if submission_vector is not None:
        sub_values = _paper_values_from_vector(submission_text, submission_vector)
    else:
        sub_values = _paper_values(submission_text)
    if baseline_vectors is not None:
        past_raw_norm = [
            _paper_values_from_vector(text, vector)
            for (_, text), vector in zip(baselines, baseline_vectors, strict=True)
        ]
    else:
        past_raw_norm = [_paper_values(text) for _, text in baselines]
    sub_raw, sub_norm, sub_unmeasured = sub_values
    this_row = list(sub_norm)
    past_rows = [list(n) for _, n, _ in past_raw_norm]
    unmeasured_any = sub_unmeasured.union(*(u for _, _, u in past_raw_norm))
    avg_row = (
        _as_row(past_average) if past_average is not None else recency_weighted_mean(past_rows)
    )
    labels = [label for label, _ in baselines]
    this_unmeasured = _nothing.unmeasured_codes(submission_text)
    past_unmeasured = [_nothing.unmeasured_codes(text) for _, text in baselines]
    # BASELINE_INTERVALS: the usual range is a 90% prediction interval (needs
    # two past papers); off, nothing below differs from before the switch.
    intervals = baseline_intervals_enabled() and len(past_rows) >= 2
    entries: list[tuple[tuple[int, float, int], dict[str, Any]]] = []
    for d, code in enumerate(ALL_FEATURE_CODES):
        tier = FEATURE_TIER[code]
        meta = info[code]
        this, avg = this_row[d], avg_row[d]
        delta = this - avg
        size = abs(delta) * TIER_WEIGHTS[tier]
        past = [row[d] for row in past_rows]
        lo, hi = (min(past), max(past)) if past else (None, None)
        ulo, uhi = _usual_bounds(past, intervals) if past else (None, None)
        direction = "higher" if delta > 1e-9 else "lower" if delta < -1e-9 else "same"
        entry: dict[str, Any] = {
            "code": code,
            "name": describe(code)[0],
            "group": tier,
            "in_top_list": code in top_codes,
            "description": _name_and_description(code)[1],
            "display": display_info(code),
            "direction": direction,
            "engine_scale": {
                "this_paper": _round(this),
                "past_papers": [
                    {"paper": label, "value": _round(v)}
                    for label, v in zip(labels, past, strict=True)
                ],
                "past_papers_average": _round(avg),
                "past_range": [_round(lo), _round(hi)] if past else None,
                "difference": _round(delta),
                "weighted_size": _round(size),
                "group_weight": TIER_WEIGHTS[tier],
                "outside_past_range": bool(past) and not (ulo - 1e-9 <= this <= uhi + 1e-9),
            },
        }
        if intervals:
            entry["engine_scale"]["usual_range"] = [_round(ulo), _round(uhi)]
        # Report only: too few cases to measure on a paper, or none of a counted
        # habit in any paper. The pages leave such habits out of their lists.
        if score_sizes is not None:
            entry["used_in_score"] = code in score_sizes
        entry["unmeasured"] = _cases(code, this_unmeasured, past_unmeasured)
        entry["none_anywhere"] = _none_anywhere(code, this, past, entry["unmeasured"])
        kind = meta["kind"]
        breakdown = build_breakdown(code, submission_text, baselines)
        if breakdown is not None:
            entry["breakdown"] = breakdown
        if kind == "measured" and code in LOCATABLE:
            located = build_feature_evidence(
                {"code": code, "submission_value": this, "baseline_value": avg, "delta": delta},
                submission_text,
                baselines,
                rank=0,
                max_examples=max_examples,
            )
            for key in ("plain", "what_is_marked", "this_paper", "past_papers", "note"):
                if key in located:
                    entry[key] = located[key]
            if intervals and isinstance(entry.get("plain"), dict):
                _add_plain_usual_range(entry["plain"], code, this, past, ulo, uhi)
            kind = "located" if located["locatable"] else "whole_text"
        elif kind == "measured":
            kind = "whole_text"
            raw_past = [r[d] for r, _, _ in past_raw_norm]
            if meta["unit"] is not None and code in unmeasured_any:
                # A paper gave it nothing to measure (FEATURE_SET=3): the
                # engine holds the middle of its scale there, not a plain value.
                entry["plain_note"] = NOTHING_TO_MEASURE_NOTE
            elif meta["unit"] is not None and any(v != v for v in (sub_raw[d], *raw_past)):
                # A paper sits at an end of the engine's scale, where its plain
                # value was not read back (_unnormalise): numbers on that scale only.
                entry["plain_note"] = PLAIN_UNREADABLE_NOTE
            elif meta["unit"] is not None:
                entry["plain"] = {
                    "unit": meta["unit"],
                    "this_paper": _rr(sub_raw[d]),
                    "past_papers": [
                        {"paper": label, "value": _rr(v)}
                        for label, v in zip(labels, raw_past, strict=True)
                    ],
                    "past_range": [_rr(min(raw_past)), _rr(max(raw_past))] if raw_past else None,
                }
                if intervals:
                    _add_plain_usual_range(entry["plain"], code, this, past, ulo, uhi)
            else:
                entry["plain_note"] = OWN_SCORE_NOTE
            entry["note"] = whole_text_note(code)
            not_measured = entry["unmeasured"]["past_papers"]
            example = _examples.illustrate(
                code,
                submission_text,
                baselines,
                [None if gone else v for v, gone in zip(past, not_measured, strict=True)],
                too_few=entry["unmeasured"]["this_paper"],
            )
            if example is not None:
                entry["illustration"] = example
                if any((example[k] or {}).get("passages") for k in ("this_paper", "past_paper")):
                    entry["note"] = whole_text_note(code, shown=True)
        elif kind == "not_compared":
            # Past papers have no value for it (features/baseline_scope.py):
            # no past values, no difference, no size; listed last. This
            # paper's value is shown only when it is the engine's own (the
            # API passes it); recomputing from the text gives the stand-in.
            entry["direction"] = "not_compared"
            entry["engine_scale"].update(
                {
                    "this_paper": _round(this) if submission_vector is not None else None,
                    "past_papers": [{"paper": label, "value": None} for label in labels],
                    "past_papers_average": None,
                    "past_range": None,
                    "difference": None,
                    "weighted_size": None,
                    "outside_past_range": None,
                    **({"usual_range": None} if intervals else {}),
                }
            )
            entry["note"] = NOT_COMPARED_WORDS[0].upper() + NOT_COMPARED_WORDS[1:] + "."
            entry["kind"] = kind
            entry["locatable"] = False
            entries.append(((2, 0.0, d), entry))
            continue
        if kind != "off":  # a set-aside habit is listed as switched off, with its reason
            _drop_unmeasured_past(entry, entry["unmeasured"]["past_papers"])
        entry["kind"] = kind
        entry["locatable"] = kind == "located"
        if score_sizes is None:
            key = (0, -round(size, 12), d)
        elif code in score_sizes:
            key = (0, -round(score_sizes[code], 12), d)
        else:
            key = (1, -round(size, 12), d)
        entries.append((key, entry))
    entries.sort(key=lambda pair: pair[0])
    out = []
    for rank, (_, entry) in enumerate(entries, start=1):
        out.append({"rank": rank, **entry})
    return out


def preliminary_score(
    deviation: float | None,
    action: str | None,
    *,
    inconclusive: bool,
    habits_outside: int | None = None,
    habits_compared: int | None = None,
    habits_used: int | None = None,
    band_rates: dict[str, Any] | None = None,
    range_info: dict[str, Any] | None = None,
    approved: int | None = None,
    paper_words: int | None = None,
    past_words: Sequence[int] | None = None,
    length_matched: bool = False,
    genre: Mapping[str, Any] | None = None,
    composition: Mapping[str, Any] | None = None,
    near_copies: Mapping[str, Any] | None = None,
    missing_marks: Sequence[str] = (),
    past_marks: bool = False,
) -> dict[str, Any]:
    """The optional preliminary score: Original's deviation and action band.

    Derived only from numbers the engine already returned; never shown to
    students (callers gate it). A thin baseline gives no number. The counts
    (``range_counts``; ``habits_used``, how many habits went into the distance)
    and gate G9's measured rate for the band
    (``band_rate_for``) ride along when the caller has them; the band's
    calibration status is always attached so a staff page can show it.

    The reading (``reading``) rides along too: ``verdict``, its words, one
    reason, and ``cant_tell``, every reason it reads "Can't tell" with what
    would help. ``approved``, ``paper_words``, ``past_words``,
    ``length_matched``, ``genre``, ``composition``, ``near_copies``,
    ``missing_marks`` and ``past_marks`` are its Can't-tell
    inputs (``cant_tell_triggers``); none of them changes the score or the
    band.
    """
    status = band_rate_status(band_rates)
    thin = inconclusive or deviation is None or action not in BAND_WORDS
    r = _reading(
        action,
        range_info,
        thin_baseline=thin,
        deviation=deviation,
        approved=approved,
        paper_words=paper_words,
        past_words=past_words,
        length_matched=length_matched,
        genre=genre,
        composition=composition,
        near_copies=near_copies,
        missing_marks=missing_marks,
        past_marks=past_marks,
    )
    reading = {
        "verdict": r["verdict"],
        "verdict_words": r["words"],
        "verdict_reason": r["reason"],
        "far_habits": list(range_info["far"]) if range_info and not thin else [],
        "cant_tell": r["cant_tell"],
    }
    if thin:
        return {
            "label": PRELIMINARY_LABEL,
            "score": None,
            "band": None,
            "band_words": INCONCLUSIVE_WORDS,
            "note": PRELIMINARY_NOTE,
            "habits_outside": None,
            "habits_compared": None,
            "habits_used": None,
            "band_rate": None,
            "band_rate_status": status,
            **reading,
        }
    return {
        "label": PRELIMINARY_LABEL,
        "score": round(float(deviation), 2),
        "band": action,
        "band_words": BAND_WORDS[action],
        "note": PRELIMINARY_NOTE,
        "habits_outside": habits_outside,
        "habits_compared": habits_compared,
        "habits_used": habits_used,
        "band_rate": band_rate_for(action, band_rates),
        "band_rate_status": status,
        **reading,
    }


# ── Staff report rendering (markdown + HTML, two columns) ────────────────────


def _dir_words(direction: str) -> str:
    return {
        "higher": "higher than the past-paper average",
        "lower": "lower than the past-paper average",
        "not_compared": "not compared",
    }.get(direction, "same as the past-paper average")


def _fmt(value) -> str:
    return "–" if value is None else f"{value:.3g}"


def _signed(value: float | None) -> str:
    if value is None:
        return "–"
    return "0" if value == 0 else f"{value:+.3g}"


#: A .docx fact line with its line break (``features.docx_facts``).
FACT_LINE_CHARS = len(_docx_facts.FACT_PREFIX) + _docx_facts.N_BITS + 1


def _mark_at(q: dict[str, Any]) -> tuple[int, int] | None:
    """Where the counted words sit in the shown passage, or None (not marked).

    A passage that lost nothing (every text without a .docx's fact lines):
    the slice the offsets name, when it is exactly ``match``. A passage that
    lost fact lines (the offsets count them, the shown passage leaves them
    out): the counted words sit earlier than the offsets say by whole fact
    lines, from none up to all the passage lost, so each such place is a
    candidate, and the words are marked only when exactly one candidate
    holds exactly ``match`` (a copy one fact line away is never taken for
    them). Same rule as the pages' ``markParts``
    (``demo/original/js/evidence-view.js``)."""
    p, m = q["passage"], q["match"]
    a = q["match_start"] - q["passage_start"]
    b = q["match_end"] - q["passage_start"]
    lost = q["passage_end"] - q["passage_start"] - len(p)
    if lost <= 0:
        return (a, b) if 0 <= a < b <= len(p) and p[a:b] == m else None
    inside = b - a - len(m)  # fact lines inside the counted words
    if not m or a < 0 or inside < 0 or inside % FACT_LINE_CHARS:
        return None
    found = [
        at
        for at in range(a, a - (lost - inside) - 1, -FACT_LINE_CHARS)
        if at >= 0 and p[at : at + len(m)] == m
    ]
    return (found[0], found[0] + len(m)) if len(found) == 1 else None


def _md_quote(q: dict[str, Any]) -> str:
    """Passage with the counted part in bold; the text itself is untouched."""
    p = q["passage"]
    span = _mark_at(q)
    whole = span == (0, len(p))
    if "words" in q or whole or span is None:
        body = p
    else:
        a, b = span
        body = f"{p[:a]}**{p[a:b]}**{p[b:]}"
    body = " ".join(body.split()).replace("|", "\\|")
    lead = "… " if q["clipped_start"] else ""
    tail = " …" if q["clipped_end"] else ""
    extra = f" ({q['words']} words)" if "words" in q else ""
    if q.get("crosses_set_aside"):
        extra += " (as Original read it, this runs across text it set aside)"
    return f"{lead}“{body}”{tail}{extra} — *{q['paper']}*, chars {q['start']}–{q['end']}"


def _md_plain(pl: dict[str, Any]) -> str:
    per = ", ".join(f"{p['paper']} {_fmt(p['value'])}" for p in pl["past_papers"])
    rng = pl["past_range"]
    return (
        f"- In plain units ({pl['unit']}): this paper {_fmt(pl['this_paper'])} "
        f"· past papers "
        f"{_fmt(rng[0]) if rng else '–'}–{_fmt(rng[1]) if rng else '–'} ({per})"
    )


def _md_sentences(f: dict[str, Any]) -> list[str]:
    """The located part of a section: counts, note and the two-column table."""
    lines = []
    tp, pp = f["this_paper"], f["past_papers"]
    if "count" in tp and "words" not in (tp["examples"][0] if tp["examples"] else {}):
        lines.append(
            f"- Marked: {f['what_is_marked']}. Found {tp['count']} in this paper; "
            + ", ".join(f"{p['count']} in {p['paper']}" for p in pp["per_paper"])
            + "."
        )
    if f.get("note"):
        lines.append(f"- {f['note']}")
    lines += ["", "| This paper | Past papers |", "|---|---|"]
    rows = max(len(tp["examples"]), len(pp["examples"]), 1)
    for i in range(rows):
        left = (
            _md_quote(tp["examples"][i])
            if i < len(tp["examples"])
            else ("*(none in this paper)*" if i == 0 else "")
        )
        right = (
            _md_quote(pp["examples"][i])
            if i < len(pp["examples"])
            else ("*(none in the past papers)*" if i == 0 else "")
        )
        lines.append(f"| {left} | {right} |")
    return lines


def _md_full_entry(f: dict[str, Any]) -> list[str]:
    eng = f["engine_scale"]
    rng = eng["past_range"]
    per = ", ".join(f"{p['paper']} {_fmt(p['value'])}" for p in eng["past_papers"])
    lines = [
        f"### {f['rank']}. {f['name']} ({_dir_words(f['direction'])})",
        "",
        f"`{f['code']}` · group {f['group']} · {KIND_WORDS[f['kind']]}"
        + (" · ★ in Original's own top list" if f["in_top_list"] else ""),
        "",
        f["description"],
        "",
        f"- Original's 0–1 scale: this paper {_fmt(eng['this_paper'])} · past-paper average "
        f"{_fmt(eng['past_papers_average'])} · past papers "
        f"{(_fmt(rng[0]) + '–' + _fmt(rng[1])) if rng else '–'}" + (f" ({per})" if per else ""),
    ]
    if f["kind"] == "not_compared":
        lines.append(f"- {f['note']}")
    else:
        lines.append(
            f"- Difference: {_signed(eng['difference'])} on the 0–1 scale; size for sorting "
            f"{_fmt(eng['weighted_size'])} (× group weight {eng['group_weight']:g})"
            + ("; outside the range of every past paper" if eng["outside_past_range"] else "")
        )
    if "plain" in f:
        lines.append(_md_plain(f["plain"]))
    elif f.get("plain_note"):
        lines.append(f"- {f['plain_note']}")
    if f["kind"] == "located":
        lines += _md_sentences(f)
    elif f["kind"] == "whole_text":
        lines.append(f"- {f['note']}")
    lines.append("")
    return lines


def _headline(preliminary: dict[str, Any]) -> str:
    """The report's headline: the reading, never the band alone ("monitor"
    holds most papers of both kinds, so its words carry no information).
    A preliminary stored before the reading existed falls back to the
    band's words, except the middle band's, which reads "Can't tell"."""
    words = preliminary.get("verdict_words")
    if words:
        return str(words)
    if preliminary.get("band") == "monitor":
        return CANT_TELL_WORDS
    return str(preliminary.get("band_words") or CANT_TELL_WORDS)


def render_markdown(
    submission_id: str,
    evidence: dict[str, Any],
    preliminary: dict[str, Any] | None,
    overview: list[dict[str, Any]] | None = None,
) -> str:
    lines = [
        f"# Evidence for {submission_id} (staff only; never shown to students)",
        "",
        "Original in testing: not validated on real student writing. These passages show where "
        "countable habits appear; they are a reason to read closely, not a finding.",
        "",
    ]
    if preliminary is not None:
        score = "–" if preliminary["score"] is None else f"{preliminary['score']:.2f}"
        lines += [
            f"**{preliminary['label']}**: {score} · {_headline(preliminary)}",
            "",
            *(
                [f"{preliminary['verdict_reason']}", ""]
                if preliminary.get("verdict_reason")
                else []
            ),
            *[f"- What would help: {c['help']}" for c in preliminary.get("cant_tell") or []],
            *([""] if preliminary.get("cant_tell") else []),
            f"> {preliminary['note']}",
            "",
        ]
    measured = evidence.get("measured")
    if measured:

        def _cov(label, c):
            return f"{label}: {c['measured_words']} of {c['stored_words']} words measured"

        tp = measured["this_paper"]
        lines += [
            "## What Original measured",
            "",
            "Back matter, citations and long quotations are set aside before measuring.",
            "",
            "- " + _cov("This paper", tp),
        ]
        lines += ["- " + _cov(p["paper"], p) for p in measured["past_papers"]]
        for r in tp.get("set_aside") or []:
            preview = " ".join(r["preview"].split()).replace("|", "\\|")
            lines.append(
                f"  - set aside in this paper: chars {r['start']}–{r['end']}"
                f" ({r['words']} words): “{preview}”"
                + (" …" if r["preview_end"] < r["end"] else "")
            )
        if tp["stored_words"] and tp["measured_words"] < 0.8 * tp["stored_words"]:
            lines.append(
                "- **Note:** less than 80% of this paper's words were measured; "
                "read the numbers below with that in mind."
            )
        lines.append("")
    full = evidence.get("all_features")
    if full is not None:
        lines += ["## Biggest differences (Original's own top list)", ""]
    lines += [
        f"Order: {evidence['ordering']} Quotes are verbatim slices of the stored text at the "
        "character offsets shown; bold marks what was counted.",
        "",
    ]
    if not evidence["features"]:
        lines += ["The score listed no habits outside the writer's usual range.", ""]
    head = "###" if full is not None else "##"
    for f in evidence["features"]:
        lines += [f"{head} {f['rank']}. {f['name']} ({_dir_words(f['direction'])})", ""]
        if f["description"]:
            lines += [f["description"], ""]
        eng = f["engine_scale"]
        lines.append(
            f"- Original's 0–1 scale: this paper {_fmt(eng['this_paper'])}"
            f" · past-paper average {_fmt(eng['past_papers_average'])}"
        )
        if "plain" in f:
            lines.append(_md_plain(f["plain"]))
        if not f["locatable"]:
            lines += [f"- {f['note']}", ""]
            continue
        lines += _md_sentences(f)
        lines.append("")
    if full is not None:
        lines += [
            f"## All {len(full)} measurements, largest difference first",
            "",
            evidence["all_features_ordering"],
            "",
            "★ = also in Original's own top list above.",
            "",
            "| # | measurement | kind | this paper (0–1) | past average (0–1) "
            "| difference | size | outside past range |",
            "|---:|---|---|---:|---:|---:|---:|---|",
        ]
        for f in full:
            eng = f["engine_scale"]
            lines.append(
                f"| {f['rank']} | {f['name']}{' ★' if f['in_top_list'] else ''} | "
                f"{KIND_WORDS[f['kind']]} | "
                f"{_fmt(eng['this_paper'])} | {_fmt(eng['past_papers_average'])} | "
                f"{_signed(eng['difference'])} | {_fmt(eng['weighted_size'])} | "
                f"{'yes' if eng['outside_past_range'] else ''} |"
            )
        if evidence.get("past_average_matches_top_list") is False:
            lines += ["", f"**Note:** {AVERAGE_DIFFERS_NOTE}"]
        lines += ["", "## Every measurement in detail", ""]
        for f in full:
            lines += _md_full_entry(f)
    elif overview:
        lines += [
            "## Every countable habit (fixed order, not a ranking; numbers only)",
            "",
            "| habit | unit | this paper | past papers (min–max) | outside past range |",
            "|---|---|---:|---:|---|",
        ]
        for row in overview:
            rng = row["past_range"]
            lines.append(
                f"| {row['name']} | {row['unit']} | {_fmt(row['this_paper'])} | "
                f"{(_fmt(rng[0]) + '–' + _fmt(rng[1])) if rng else '–'}"
                f" | {'yes' if row['outside_past_range'] else ''} |"
            )
        lines.append("")
    return "\n".join(lines)


def _html_quote(q: dict[str, Any]) -> str:
    import html

    p = q["passage"]
    span = _mark_at(q)
    if "words" in q or span is None or span == (0, len(p)):
        inner = html.escape(p)
        extra = f" <small>({q['words']} words)</small>" if "words" in q else ""
    else:
        a, b = span
        inner = f"{html.escape(p[:a])}<mark>{html.escape(p[a:b])}</mark>{html.escape(p[b:])}"
        extra = ""
    lead = "… " if q["clipped_start"] else ""
    tail = " …" if q["clipped_end"] else ""
    return (
        f"<blockquote>{lead}{inner}{tail}{extra}<br><small>{html.escape(q['paper'])}, "
        f"chars {q['start']}–{q['end']}</small></blockquote>"
    )


def _html_cols(f: dict[str, Any]) -> str:
    left = (
        "".join(_html_quote(q) for q in f["this_paper"]["examples"])
        or "<p class='note'>None in this paper.</p>"
    )
    right = (
        "".join(_html_quote(q) for q in f["past_papers"]["examples"])
        or "<p class='note'>None in the past papers.</p>"
    )
    return (
        f"<div class='cols'><div><h3>This paper</h3>{left}</div>"
        f"<div><h3>Past papers</h3>{right}</div></div>"
    )


def _html_plain(pl: dict[str, Any]) -> str:
    import html

    rng = pl["past_range"]
    per = ", ".join(f"{html.escape(p['paper'])} {_fmt(p['value'])}" for p in pl["past_papers"])
    return (
        f"<p class='note'>In plain units ({html.escape(pl['unit'])}): this paper "
        f"{_fmt(pl['this_paper'])} · past papers "
        f"{_fmt(rng[0]) if rng else '–'}–{_fmt(rng[1]) if rng else '–'} ({per})</p>"
    )


def _html_full_entry(f: dict[str, Any]) -> str:
    import html

    eng = f["engine_scale"]
    rows = "".join(
        f"<tr><td>{html.escape(p['paper'])}</td><td>{_fmt(p['value'])}</td></tr>"
        for p in eng["past_papers"]
    )
    rng = eng["past_range"]
    parts = [
        f"<details id='f-{f['code']}' class='kind-{f['kind']}'>",
        f"<summary><b>{f['rank']}. {html.escape(f['name'])}</b>"
        f"{' ★' if f['in_top_list'] else ''} · "
        f"{_dir_words(f['direction'])} · difference {_signed(eng['difference'])}"
        f" · {KIND_WORDS[f['kind']]}</summary>",
        f"<p><code>{f['code']}</code> · group {f['group']}"
        + (" · ★ in Original's own top list" if f["in_top_list"] else "")
        + "</p>",
        f"<p>{html.escape(f['description'])}</p>",
        "<table><tr><th>0–1 scale</th><th>value</th></tr>"
        f"<tr><td><b>this paper</b></td><td><b>{_fmt(eng['this_paper'])}</b></td></tr>{rows}"
        f"<tr><td>past-paper average</td><td>{_fmt(eng['past_papers_average'])}</td></tr>"
        f"<tr><td>past-paper range</td><td>"
        f"{(_fmt(rng[0]) + '–' + _fmt(rng[1])) if rng else '–'}</td></tr></table>",
        (
            f"<p class='note'>{html.escape(f['note'])}</p>"
            if f["kind"] == "not_compared"
            else f"<p class='note'>Difference {_signed(eng['difference'])} on the 0–1 scale; "
            f"size for sorting {_fmt(eng['weighted_size'])} (× group weight "
            f"{eng['group_weight']:g})"
            + ("; outside the range of every past paper" if eng["outside_past_range"] else "")
            + ".</p>"
        ),
    ]
    if "plain" in f:
        parts.append(_html_plain(f["plain"]))
    elif f.get("plain_note"):
        parts.append(f"<p class='note'>{html.escape(f['plain_note'])}</p>")
    if f["kind"] == "located":
        if f.get("note"):
            parts.append(f"<p class='note'>{html.escape(f['note'])}</p>")
        parts.append(_html_cols(f))
    elif f["kind"] == "whole_text":
        parts.append(f"<p class='whole'>{html.escape(f['note'])}</p>")
    parts.append("</details>")
    return "".join(parts)


def render_html(
    submission_id: str, evidence: dict[str, Any], preliminary: dict[str, Any] | None
) -> str:
    import html

    full = evidence.get("all_features")
    parts = [
        "<!doctype html><meta charset='utf-8'><title>Evidence</title>",
        "<style>body{font:15px/1.5 Georgia,serif;max-width:1100px;margin:2em auto;padding:0 1em}"
        ".cols{display:grid;grid-template-columns:1fr 1fr;gap:1.5em}mark{background:#ffe9a8}"
        "blockquote{margin:.5em 0;padding:.4em .8em;border-left:3px solid #c9b37e}"
        ".note{color:#555}details{border-top:1px solid #ddd;padding:.4em 0}"
        "summary{cursor:pointer}table{border-collapse:collapse;margin:.4em 0}"
        "td,th{border:1px solid #ddd;padding:.15em .6em;text-align:left}"
        ".whole{font-style:italic;color:#555}nav ol{columns:2;font-size:13px}</style>",
        f"<h1>Evidence for {html.escape(submission_id)}</h1>",
        "<p class='note'>Staff only; never shown to students. Original in testing: "
        "not validated on real "
        "student writing. Quotes are verbatim slices of the stored text.</p>",
    ]
    if preliminary is not None:
        score = "–" if preliminary["score"] is None else f"{preliminary['score']:.2f}"
        parts.append(
            f"<p><strong>{html.escape(preliminary['label'])}</strong>: {score} · "
            f"{html.escape(_headline(preliminary))}"
            f"<br><span class='note'>{html.escape(preliminary['note'])}</span></p>"
        )
        if preliminary.get("verdict_reason"):
            parts.append(f"<p>{html.escape(preliminary['verdict_reason'])}</p>")
        helps = [c["help"] for c in preliminary.get("cant_tell") or []]
        if helps:
            parts.append(
                "<ul>"
                + "".join(f"<li>What would help: {html.escape(h)}</li>" for h in helps)
                + "</ul>"
            )
    measured = evidence.get("measured")
    if measured:
        tp = measured["this_paper"]
        parts.append(
            f"<p class='note'>Measured: this paper {tp['measured_words']}"
            f" of {tp['stored_words']} words; "
            + "; ".join(
                f"{html.escape(p['paper'])} {p['measured_words']} of {p['stored_words']}"
                for p in measured["past_papers"]
            )
            + ".</p>"
        )
    if full is not None:
        parts.append(
            "<nav><h2>Contents</h2><p><a href='#top'>Biggest differences (Original's own top "
            f"list)</a> · <a href='#all'>All {len(full)} measurements</a></p><ol>"
            + "".join(
                f"<li><a href='#f-{f['code']}'>{html.escape(f['name'])}</a>"
                f"{' ★' if f['in_top_list'] else ''} "
                f"<small>{_signed(f['engine_scale']['difference'])}</small></li>"
                for f in full
            )
            + "</ol></nav>"
        )
        parts.append("<h2 id='top'>Biggest differences (Original's own top list)</h2>")
    head = "h3" if full is not None else "h2"
    for f in evidence["features"]:
        parts.append(
            f"<{head}>{f['rank']}. {html.escape(f['name'])} ({_dir_words(f['direction'])})</{head}>"
        )
        if f["description"]:
            parts.append(f"<p>{html.escape(f['description'])}</p>")
        eng = f["engine_scale"]
        parts.append(
            f"<p class='note'>0–1 scale: this paper {_fmt(eng['this_paper'])} · past-paper average "
            f"{_fmt(eng['past_papers_average'])}</p>"
        )
        if not f["locatable"]:
            parts.append(f"<p class='whole'>{html.escape(f['note'])}</p>")
            continue
        parts.append(_html_cols(f))
    if full is not None:
        parts.append(
            f"<h2 id='all'>All {len(full)} measurements, largest difference first</h2>"
            f"<p class='note'>{html.escape(evidence['all_features_ordering'])} Click a "
            "measurement to open it. ★ = also in Original's own top list.</p>"
        )
        if evidence.get("past_average_matches_top_list") is False:
            parts.append(f"<p class='note'><b>Note:</b> {html.escape(AVERAGE_DIFFERS_NOTE)}</p>")
        parts += [_html_full_entry(f) for f in full]
    return "\n".join(parts) + "\n"
