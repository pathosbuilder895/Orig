"""Action cut points for scores measured under FEATURE_SET=3 ("fs3").

Under the fs3 measurement (features/feature_flags.py, used for a score only
when every past paper carries it, ADR-014) papers by the same writer read a
higher ``deviation_score`` than under v1, so the product's ACTION_THRESHOLDS
(0.40 / 0.60 / 0.75, set on v1 scores) would flag more honest papers.
``FS3_ACTION_THRESHOLDS`` carries v1's false-alarm level over to fs3: chosen
on the dev authors of validation/corpus/ so that, on the same same-length
trials, fs3 flags as many honest papers at each level as v1 does with
ACTION_THRESHOLDS (escalate, where v1 flagged fewer than 10 honest papers,
matches v1's other-writer rate instead), and tested once on the held-out
authors: validation/fs3_thresholds/README.md. Published prose and synthetic
seminary papers, not student writing.

Same shape as ``LENGTH_MATCHED_ACTION_THRESHOLDS`` and the admin-tuned set
(``scoring._tuned_action_bands``): monitor from ``no_action``,
schedule_conversation from ``monitor``, escalate from ``escalate``.
"""

from __future__ import annotations

from ..features.feature_flags import is_text_v3

#: monitor from 0.484, schedule_conversation from 0.680, escalate from 0.835
#: (re-derived 2026-12-10 on calibration only, after the fs3 bounds were
#: re-run for "quotes and cites sources" and the zero-heavy rule; the
#: hold-out was NOT run for these, its last test was of 0.484, 0.682 and
#: 0.835, set once fs3 counted the sentence-length family once,
#: quantum/families_fs3.py; 0.488, 0.681 and 0.835 after the habit-audit
#: counting fixes earlier that day; 0.479, 0.672 and 0.820 before them).
FS3_ACTION_THRESHOLDS = {"no_action": 0.484, "monitor": 0.680, "escalate": 0.835}

#: What the cut points were derived on (2026-12-10): the counting rules
#: (``text_rules.RULES_VERSION``) and the bounds (``norm_v3.bounds_digest()``).
#: Change these only together with the cut points, after a new derivation.
#: ``tests/test_reference_rules_match.py`` fails when they differ from today's.
BUILT_ON_RULES_VERSION = 2
BUILT_ON_BOUNDS_DIGEST = "3e1db4059ebbf2360a7a0d678264c9312ff0016ae556fa4a882833b61fbf67f9"


def action_thresholds_for(
    measurement: str, length_matched: dict | None, tuned: dict | None
) -> dict | None:
    """The cut points ``scoring._recommend`` reads the action against.

    ``length_matched`` is ``LENGTH_MATCHED_ACTION_THRESHOLDS`` when the
    length match was applied to this score, None otherwise (scoring.py passes
    its own module-level name, so the two stay one object).

    1. An fs3 measurement with an applied length match: the higher of the two
       sets at each level. Neither was derived for the combination; both raise
       the bar over ACTION_THRESHOLDS, and the higher one keeps false alarms
       at or below what either study measured. Not measured itself.
    2. An fs3 measurement: ``FS3_ACTION_THRESHOLDS``, ahead of an admin-tuned
       set (tuned sets are made on v1 scores).
    3. An applied length match: ``length_matched``, as before.
    4. Otherwise ``tuned`` unchanged (None means ACTION_THRESHOLDS), so v1,
       fs2 and the splitter/paragraph ids are exactly as before.
    """
    fs3 = is_text_v3(measurement)
    if fs3 and length_matched is not None:
        return {k: max(FS3_ACTION_THRESHOLDS[k], length_matched[k]) for k in FS3_ACTION_THRESHOLDS}
    if fs3:
        return FS3_ACTION_THRESHOLDS
    if length_matched is not None:
        return length_matched
    return tuned
