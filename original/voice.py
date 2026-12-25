"""
voice.py — the student-facing *redacting* projection layer (ADR-005).

This module is the single, server-side choke point that turns the rich internal
state (the FEATURE_DIM-feature baseline vector, raw divergence scores, action enums,
sample counts, formation reasons) into the *display-ready, formation-register*
view the student dashboard consumes via ``GET /me/voice`` and ``POST /me/work``.

Why this lives on the server
────────────────────────────
"Formation over surveillance" is only true if it is true *on the wire*. The old
``student.html`` reframed raw data in client-side JavaScript — any student with
devtools open saw the feature taxonomy, exact deviation numbers, the action
enum, and sample counts. This module *projects those fields away before
serialization*, so they are never sent. The "DO NOT EXPOSE" list becomes a
code-level guarantee, not a copy convention.

The forbidden values (feature codes, ``divergence``/``deviation`` numbers,
``purity``, sample counts, action enums, thresholds) must never appear in any
value this module returns. ``tests/test_voice_leak.py`` is the permanent gate.

The voice-dimension taxonomy below (``VOICE_DIMENSIONS``) is deliberately a
*blend* of several underlying features per dimension, and the mapping is kept
here on the server — it is never shipped to the client, so the visualization is
personal and real without being a lookup table back to the FEATURE_DIM features.
"""

from __future__ import annotations

from typing import Any

# ── The voice-dimension taxonomy (server-side only) ──────────────────────────
# Each named dimension is a blend of several feature codes. A student (or a
# motivated cheater) seeing "Cadence = 0.62" cannot reverse it to any single
# tracked feature, and this mapping never crosses the wire.
VOICE_DIMENSIONS: list[tuple] = [
    (
        "Cadence",
        [
            "mean_sentence_length",
            "sentence_length_variance",
            "burstiness",
            "breath_group_variance",
            "breath_group_regularity",
            "arc_resolution_score",
        ],
    ),
    (
        "Diction",
        [
            "type_token_ratio",
            "hapax_legomena_rate",
            "avg_word_length",
            "latinate_ratio",
            "nominalization_density",
            "vocabulary_introduction_rate",
        ],
    ),
    (
        "Texture",
        [
            "punctuation_diversity",
            "comma_rate",
            "semicolon_colon_rate",
            "dash_rate",
            "parenthetical_rate",
            "subordination_ratio",
            "clause_depth_mean",
        ],
    ),
    (
        "Register",
        [
            "theological_register_score",
            "function_word_ratio",
            "contraction_rate",
            "stop_word_ratio",
            "epistemic_certainty_ratio",
        ],
    ),
    (
        "Restraint",
        [
            "hedging_density",
            "assertion_density",
            "modal_verb_ratio",
            "claim_density",
            "counter_argument_ratio",
            "question_ratio",
        ],
    ),
    (
        "Architecture",
        [
            "transition_density",
            "discourse_marker_density",
            "cohesion_device_ratio",
            "thematic_progression_score",
            "lexical_chain_density",
            "conclusion_strategy_score",
        ],
    ),
    (
        "Resonance",
        [
            "stress_entropy_unigram",
            "clausulae_consistency",
            "clausula_type_consistency",
            "vowel_sonority_ratio",
            "metric_flatness_score",
            "polysyndeton_ratio",
        ],
    ),
]


def _clamp01(x: float) -> float:
    if x < 0.0:
        return 0.0
    if x > 1.0:
        return 1.0
    return x


def project_fingerprint(baseline_vector: dict[str, float] | None) -> list[dict[str, Any]]:
    """Blend the raw FEATURE_DIM-feature baseline vector into named voice dimensions.

    Returns ``[{name, value}]`` where value ∈ [0, 1] is the mean of the
    dimension's constituent features. The feature codes themselves never appear
    in the output. An empty/None baseline yields neutral 0.5 dimensions so the
    radar still renders a (centred) shape for a brand-new student.
    """
    vec = baseline_vector or {}
    out: list[dict[str, Any]] = []
    for name, codes in VOICE_DIMENSIONS:
        vals = [float(vec[c]) for c in codes if c in vec and vec[c] is not None]
        value = sum(vals) / len(vals) if vals else 0.5
        out.append({"name": name, "value": round(_clamp01(value), 3)})
    return out


def _fidelity(divergence: float | None) -> int:
    """Resolve a raw divergence score into a display-ready fidelity (0–100).

    This is the *only* place the divergence→fidelity transform happens. The
    client never sees the divergence; it receives the resolved fidelity, which
    is the metric the Arc is drawn from.
    """
    d = float(divergence or 0.0)
    f = round((1.0 - d) * 100.0)
    return max(0, min(100, int(f)))


def _short_period(created_at: str | None) -> str:
    """A bare 'YYYY-MM-DD' (or '') — the client formats it for display."""
    if not created_at:
        return ""
    return str(created_at)[:10]


def project_arc(manifests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Manifests (newest-first) → an ascending fidelity series for the Arc.

    Each point carries only the *resolved* fidelity, a period label, and an
    ``attention`` boolean the server decided (whether this piece is a review
    opportunity). The raw ``divergence_score`` and ``action`` enum are dropped.
    """
    # list_manifests returns newest-first; the Arc reads left→right oldest→newest.
    ordered = list(reversed(manifests or []))
    series: list[dict[str, Any]] = []
    for m in ordered:
        action = m.get("action") or "no_action"
        series.append(
            {
                "period": _short_period(m.get("created_at")),
                "fidelity": _fidelity(m.get("divergence_score")),
                "attention": action != "no_action",
            }
        )
    return series


def project_voice_notes(corrections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Instructor corrections → finished prose voice notes.

    Only the human-written ``notes`` prose, the reviewer, and the date cross the
    wire. The scores/verdicts/actions that generated each correction are stripped.
    """
    out: list[dict[str, Any]] = []
    for c in corrections or []:
        note = (c.get("notes") or "").strip()
        if not note:
            continue
        out.append(
            {
                "note": note,
                "reviewer": (c.get("reviewer") or "Your teacher").strip() or "Your teacher",
                "date": _short_period(c.get("created_at")),
            }
        )
    return out


def project_review_opportunities(manifests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The most recent flagged submission → a single gentle invitation.

    Server-side decides *what qualifies* (action ≠ no_action). The student
    receives an invitation in prose plus a locator — never the score, the
    threshold, or the action enum.
    """
    for m in manifests or []:  # newest-first
        action = m.get("action") or "no_action"
        if action == "no_action":
            continue
        locator = _short_period(m.get("created_at"))
        return [
            {
                "invitation_prose": (
                    "A passage in your recent work reads a little differently from your "
                    "established voice. This happens to every writer, and it is worth a brief "
                    "conversation with your teacher, not a cause for worry."
                ),
                "locator": locator,
            }
        ]
    return []


def project_milestones(
    sample_count: int,
    approved_count: int,
) -> list[dict[str, Any]]:
    """Sample counts → a positive credential as named milestones.

    Never sends the raw counts or "3 of 5 samples" — only whether each named
    milestone has been *reached* or is *upcoming*, with affirming copy.

    ``approved_count`` is the number of approved past papers
    (``original/approved_papers.py``, rule B): provenance ``proctored``,
    ``verified`` or ``canvas``, or a shared paper or take-home sitting a
    teacher approved. It is not the baseline's ``authenticated_count``, which
    also counts a student's own unverified upload at half weight: a student
    cannot affirm their own voice.
    """
    reached_established = sample_count >= 3
    reached_sampled = sample_count >= 1
    # Reached by one route only: a piece a teacher approved is on file. Finishing
    # a pathway does not affirm a voice, so it is not a second route.
    reached_affirmed = approved_count >= 1

    def state(reached: bool) -> str:
        return "reached" if reached else "upcoming"

    return [
        {
            "label": "Voice Sampled",
            "state": state(reached_sampled),
            "blurb": "Some of your writing is on file as reference.",
        },
        {
            "label": "Voice Established",
            "state": state(reached_established),
            "blurb": "Enough of your writing is on file to recognise your voice.",
        },
        {
            "label": "Voice Affirmed",
            "state": state(reached_affirmed),
            "blurb": "A piece your teacher approved is on file.",
        },
    ]


_FORMATION_STEP_LABELS = {
    0: "Ready to begin",
    1: "Baseline Session",
    2: "Development Session",
    3: "Verification Session",
}


def project_formation(pathway: dict[str, Any] | None) -> dict[str, Any] | None:
    """Formation pathway → a restorative state, with the *reason* stripped.

    The pathway's ``reason`` (which can read "voice divergence") and the
    triggering ``submission_id`` never cross the wire. The student sees only the
    developmental step they are on and supportive copy.
    """
    if not pathway:
        return None
    current = int(pathway.get("current_step") or 0)
    total = int(pathway.get("total_steps") or 3)
    status = str(pathway.get("status") or "open")
    completed = status == "completed" or current >= total
    return {
        "active": status == "open" and current < total,
        "status": "completed" if completed else "open",
        "current_step": current,
        "total_steps": total,
        "step_label": _FORMATION_STEP_LABELS.get(min(current + 1, total), "Verification Session")
        if not completed
        else "Complete",
        "supportive_copy": (
            "Pathway complete. Your record reflects the work you put in."
            if completed
            else "A structured, developmental path: three short sessions, each one to "
            "strengthen your writing, not to assess it."
        ),
    }


def project_headline(name: str, arc: list[dict[str, Any]]) -> dict[str, str]:
    """A name-addressed, formation-register headline + subhead.

    Derived from the resolved fidelity trend only. No raw numbers other than the
    resolved fidelity already present in the Arc.
    """
    # A student with no name on file (a launch-link sitting is name-free by
    # default) is not addressed by one: "Your voice is...", never "Your, your voice".
    first = (name or "").strip().split(" ")[0]
    lead = f"{first}, your voice" if first else "Your voice"
    if not arc:
        return {
            "headline": f"{lead} is finding its shape.",
            "subhead": "Your voice profile builds as your teacher approves more of your writing.",
        }
    latest = arc[-1]["fidelity"]
    grew_by = (arc[-1]["fidelity"] - arc[0]["fidelity"]) if len(arc) >= 2 else 0
    if grew_by >= 8:
        headline = f"{lead} strengthened across this term."
    elif grew_by <= -8:
        headline = f"{lead} is finding its footing."
    else:
        headline = f"{lead} is settling into itself."
    sub = f"Voice fidelity {latest} on your latest piece"
    if grew_by > 0:
        sub += f", up {grew_by} since the start of term"
    return {"headline": headline, "subhead": sub + "."}


# ── Staff-only fields: never in a student's read model ───────────────────────

#: Keys that only staff responses may carry. The student projections below never
#: build them, and ``drop_staff_only`` removes them from anything handed to a
#: student route (or, later, to a student guide), at any depth, so a new staff
#: field cannot reach a student by being copied into a student payload.
#: ``paper_profile`` (original/paper_profile.py) describes a paper's headings,
#: citations and list of sources for the teacher only. ``quote_guard_applied``
#: says the block-quote habit was left out of a comparison
#: (features/block_quotes.py); it is dropped from the /me/* student payloads
#: here, but a student session's own ``POST /students/{id}/score`` (the
#: Collections seal call) is not a student projection and receives the whole
#: score response, which also carries ``unmeasured_features``.
#: ``same_assignment_classmates`` (original/classmates.py) counts classmates on the
#: same assignment for the teacher only. ``class_reading``
#: (original/class_reading.py) reads the paper against the class, for the
#: teacher only. ``pattern_distance`` and its two
#: previews (PATTERN_DISTANCE, original/quantum/pattern_distance.py) are
#: staff diagnostics, and so are the two writing-mix distances and their
#: previews (WRITING_MIXES, original/quantum/writing_mixes.py).
STAFF_ONLY_KEYS = frozenset(
    {
        "paper_profile",
        "quote_guard_applied",
        "habit_reference",
        "same_assignment_classmates",
        "class_reading",
        "pattern_distance",
        "pattern_deviation_preview",
        "pattern_action_preview",
        "small_words_distance",
        "grammar_pairs_distance",
        "writing_mixes_deviation_preview",
        "writing_mixes_action_preview",
        "already_on_file",
    }
)


def drop_staff_only(blob: Any) -> Any:
    """``blob`` without any ``STAFF_ONLY_KEYS`` key, at any depth (a copy;
    ``blob`` itself is not changed). Everything else is returned as it was."""
    if isinstance(blob, dict):
        return {k: drop_staff_only(v) for k, v in blob.items() if k not in STAFF_ONLY_KEYS}
    if isinstance(blob, list):
        return [drop_staff_only(v) for v in blob]
    return blob


def project_voice_view(
    *,
    name: str,
    baseline_vector: dict[str, float] | None,
    sample_count: int,
    approved_count: int,
    manifests: list[dict[str, Any]],
    corrections: list[dict[str, Any]],
    pathway: dict[str, Any] | None,
) -> dict[str, Any]:
    """Assemble the complete, display-ready VoiceView document.

    This is the only function the ``/me/voice`` endpoint calls. Everything it
    returns is already redacted and formation-register; nothing forbidden by the
    ADR-005 contract is present.
    """
    arc = project_arc(manifests)
    formation = project_formation(pathway)
    head = project_headline(name, arc)
    return {
        "name": name,
        "headline": head["headline"],
        "subhead": head["subhead"],
        "fingerprint": project_fingerprint(baseline_vector),
        "arc": arc,
        "voice_notes": project_voice_notes(corrections),
        "review_opportunities": project_review_opportunities(manifests),
        "milestones": project_milestones(sample_count, approved_count),
        "formation": formation,
    }


# ── POST /me/work : redacted scoring result ──────────────────────────────────

# /me/work compares a piece with the student's baseline and keeps nothing of the
# piece itself: it is never stored, so a teacher cannot add it either. The one
# sentence about that, for the result that has to say so (the page that shows
# results carries the second half for every piece).
JOINS_PROFILE_LINE = (
    "Only writing your teacher approves, such as sealed Collections work, "
    "joins your writing profile."
)
NOT_ADDED_LINE = "Not added to your writing profile. " + JOINS_PROFILE_LINE


def project_no_baseline_result() -> dict[str, Any]:
    """The result when there is no approved writing to compare a piece with.

    Honest, not an error: Original cannot say anything about a piece until a
    teacher has approved some of the student's earlier writing. Carries no
    reading of the piece at all.
    """
    return {
        "headline": "Nothing to compare this with yet.",
        "summary": (
            "Original has no approved writing from you to compare this piece with yet, "
            "so it cannot say anything about it. " + NOT_ADDED_LINE
        ),
        "steady": [],
        "review_opportunity": False,
    }


# Below this many approved papers (the result's baseline_integrity.n_baselines: rule B
# in original/approved_papers.py, the definition the score route's floor uses, so a
# student's own upload does not count) or this much effective weight, Original's
# reading of a piece is not one to hand a student. Stricter than the score route's
# floor (3 by default) on purpose. A comparison against a thinner baseline is
# inconclusive, not "this reads like you" and not a warning either (NORTH_STAR
# rule 3). The numbers are used here and never sent.
MIN_COUNTED_SAMPLES = 5
MIN_EFFECTIVE_SAMPLES = 3.0


def project_inconclusive_result() -> dict[str, Any]:
    """The result when the writing on file is too thin to say anything about a piece.

    Honest, not an error and not a verdict: carries no reading of the piece, so no
    "reads like you" and no warning, and no count of what is on file.
    """
    return {
        "headline": "Not enough writing on file to compare yet.",
        "summary": (
            "Original can't tell much from this comparison yet, because there is not "
            "much of your earlier writing on file to compare this piece with. " + NOT_ADDED_LINE
        ),
        "steady": [],
        "review_opportunity": False,
    }


def project_no_sentences_result() -> dict[str, Any]:
    """The result when the piece itself has no full sentences to compare (a poem,
    a list). Says so, instead of blaming the writing on file."""
    return {
        "headline": "Not enough full sentences to compare.",
        "summary": (
            "Original compares pieces written in full sentences, and this one, such as a "
            "poem or a list, has too few of them. " + NOT_ADDED_LINE
        ),
        "steady": [],
        "review_opportunity": False,
    }


def project_submission_result(layer7: Any, name: str) -> dict[str, Any]:
    """Project a raw Layer-7 scoring result into the student's supportive view.

    Accepts either the Pydantic ``Layer7OutputResponse`` or a plain dict with
    the same shape. Returns only: a headline, supportive summary prose, a few
    "held steady" voice-dimension affirmations (mapped *up* from constructive
    features so no feature name leaks), and whether a review opportunity opened.
    The raw deviation score, action enum, feature vectors, and the technical
    ``human_explanation`` never cross the wire.

    When the baseline behind the result is thin (fewer than ``MIN_COUNTED_SAMPLES``
    approved papers, ``baseline_integrity.n_baselines``, or less than
    ``MIN_EFFECTIVE_SAMPLES`` effective weight), or the result does not say, the
    answer is ``project_inconclusive_result()`` and nothing of the reading is used.
    """

    def _get(obj: Any, key: str, default: Any = None) -> Any:
        if obj is None:
            return default
        if isinstance(obj, dict):
            return obj.get(key, default)
        return getattr(obj, key, default)

    confidence = _get(layer7, "baseline_confidence")
    counted = _get(_get(layer7, "baseline_integrity"), "n_baselines")
    effective = _get(confidence, "effective_sample_count")
    if not (
        isinstance(counted, int | float)
        and isinstance(effective, int | float)
        and counted >= MIN_COUNTED_SAMPLES
        and effective >= MIN_EFFECTIVE_SAMPLES
    ):
        return project_inconclusive_result()

    recommendation = _get(layer7, "recommendation")
    action = _get(recommendation, "action", "no_action") or "no_action"
    diverges = action != "no_action"

    if not diverges:
        headline = "This reads like you."
        summary = (
            "Your established voice comes through clearly here: in your sentence "
            "rhythm, your vocabulary, the way you build an argument. This piece sits "
            "comfortably alongside the writing on file in your profile."
        )
    elif action == "monitor":
        headline = "Mostly your voice, with a few new notes."
        summary = (
            "Most of this reads like your established writing. A few passages stretch "
            "in new directions, often a sign of growth and sometimes just a different "
            "day at the desk."
        )
    else:
        headline = "Some passages here read differently from your voice."
        # No "revisit" nudge back toward the baseline (NORTH_STAR rule 5), and no
        # pathway this page does not offer.
        summary = (
            "Parts of this piece read differently from the writing in your profile. "
            "That often happens when a writer tries something new, and it is not a "
            "judgement about you. If you would like to talk it through, your teacher "
            "is the person to ask."
        )

    # Map the constructive (steady) features up into voice-dimension language so
    # the affirmation is personal without naming any tracked feature. We invert
    # VOICE_DIMENSIONS into code→dimension and report the distinct dimensions
    # that held steady.
    code_to_dim: dict[str, str] = {}
    for dim, codes in VOICE_DIMENSIONS:
        for c in codes:
            code_to_dim.setdefault(c, dim)

    interference = _get(layer7, "interference")
    constructive = _get(interference, "constructive_features", []) or []
    steady_dims: list[str] = []
    for fc in constructive:
        code = _get(fc, "code")
        dim = code_to_dim.get(code)
        if dim and dim not in steady_dims:
            steady_dims.append(dim)
        if len(steady_dims) >= 3:
            break
    steady = [f"Your {d.lower()} is consistent with your established voice." for d in steady_dims]

    return {
        "headline": headline,
        "summary": summary,
        "steady": steady,
        "review_opportunity": diverges,
    }
