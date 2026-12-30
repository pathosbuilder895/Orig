"""
schemas.py — Pydantic request/response models for the FastAPI layer.

The API surface mirrors the Layer 7 output exactly so the frontend
can deserialise with a single fetch() call and no transformation.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

# ── Request models ────────────────────────────────────────────────────────────


# The coarse session fields a composition_summary may keep while the
# ``behavioral`` feature group is disabled — exactly what Bluebook's exam
# client sends (demo/bluebook/Exam.jsx buildCompositionSummary). Anything else
# a client adds (a deletion-key ``revision_count``, ``keystrokes``,
# ``deletionRate``, ...) is dropped on arrival.
COMPOSITION_SUMMARY_KEYS = frozenset(
    {
        "session_seconds",
        "word_count",
        "paste_attempts",
        "focus_losses",
        "started_at",
        "ended_at",
        "exam_config",
    }
)
# Inside ``exam_config`` (dropped entirely when it is not a dict).
COMPOSITION_EXAM_CONFIG_KEYS = frozenset({"block_copy", "min_words", "duration_min"})


def _coarse_composition_summary(summary: dict) -> dict:
    kept = {k: v for k, v in summary.items() if k in COMPOSITION_SUMMARY_KEYS}
    if "exam_config" in kept:
        cfg = kept.pop("exam_config")
        if isinstance(cfg, dict):
            kept["exam_config"] = {
                k: v for k, v in cfg.items() if k in COMPOSITION_EXAM_CONFIG_KEYS
            }
    return kept


def _discard_keystroke_derived(model):
    """No typing rhythm or keystroke biometrics while the ``behavioral``
    feature group is disabled (the classroom default): drop ``keystroke_data``
    and keep only the coarse session fields of ``composition_summary``
    (COMPOSITION_SUMMARY_KEYS, COMPOSITION_EXAM_CONFIG_KEYS) before any
    handler can extract or store them. Read from the module at call time so
    enabling the group (and tests that do) takes effect without re-importing
    this module; enabled, both pass unchanged."""
    from . import constants

    if "behavioral" in constants.DISABLED_FEATURE_GROUPS:
        model.keystroke_data = None
        summary = getattr(model, "composition_summary", None)
        if isinstance(summary, dict):
            model.composition_summary = _coarse_composition_summary(summary)
    return model


class AddSampleRequest(BaseModel):
    """Add an authenticated baseline sample for a student."""

    text: str = Field(..., max_length=200000, description="Raw essay text")
    provenance: str = Field(
        "verified", description="'proctored' | 'verified' | 'canvas' | 'unverified'"
    )
    assignment: str = Field("", description="Assignment name/label")
    submitted_at: str = Field("", description="ISO date string e.g. 2025-09-01")
    keystroke_data: dict | None = Field(
        None,
        description="Bbook stylemetry JSON (keystrokes, pauses, revisions, deletionRate, wordCount). "
        "Discarded on arrival while the 'behavioral' feature group is disabled (the default). "
        "Only when that group is enabled are Tier 17 behavioral biometric features extracted. "
        "Absent for uploaded papers — Tier 17 defaults to 0.5 (neutral).",
    )
    composition_summary: dict | None = Field(
        None,
        description="Macro-only composition timing (session_seconds, word_count, "
        "paste_attempts, focus_losses, started_at, ended_at, "
        "exam_config) — the ADR-010 replacement for keystroke_data's per-key "
        "telemetry. No per-key timing is collected; per the T-69/T-74 "
        "macro-only keystroke posture, only session-level metrics are captured. "
        "While the 'behavioral' feature group is disabled (the default), only "
        "those fields (and block_copy, min_words, duration_min inside "
        "exam_config) are kept; anything else is discarded on arrival.",
    )
    submission_uuid: str | None = Field(
        None,
        description="Bluebook seal id: when present, an identical text already in the "
        "profile is skipped instead of re-ingested (retried-seal replay guard).",
    )
    near_copy: Literal["add", "replace"] | None = Field(
        None,
        description="A teacher's answer after a 409 that named a similar paper on file: "
        "'add' keeps both (only when they share under half), 'replace' takes out the "
        "papers in replace_text_sha256 and adds this one. Ignored from a student.",
    )
    replace_text_sha256: list[str] = Field(
        default_factory=list,
        max_length=64,
        description="With near_copy 'replace': the hash of every paper the 409 named.",
    )

    @model_validator(mode="after")
    def _no_keystroke_data(self):
        return _discard_keystroke_derived(self)


class ScoreSubmissionRequest(BaseModel):
    """Score a new submission against a student's current baseline."""

    text: str = Field(..., max_length=200000, description="Raw essay text of the submission")
    submission_id: str = Field("", description="Optional external ID")
    assignment: str = Field("", description="Assignment name/label")
    how_made: Literal[
        "",
        "typed",
        "dictated",
        "grammar_checked",
        "revised_with_feedback",
        "ai_rewritten",
        "translated",
    ] = Field(
        "",
        description="How the paper was made, as the teacher knows it (original/composition.py). "
        "Report-only and staff-only: never changes the score or the action. 'dictated', "
        "'ai_rewritten' and 'translated' make the staff reading Can't tell unless "
        "how_made_matches_past; every mode but typed adds evidence.composition.",
    )
    how_made_matches_past: bool = Field(
        False,
        description="The past papers were made the same way (e.g. also voice-typed).",
    )
    submitted_at: str = Field(
        "",
        description="Optional ISO submission date used only by report-only longitudinal analysis.",
    )
    keystroke_data: dict | None = Field(
        None,
        description="Bbook stylemetry JSON for Tier 17 behavioral biometric scoring. "
        "Discarded on arrival while the 'behavioral' feature group is disabled (the default).",
    )
    composition_summary: dict | None = Field(
        None,
        description="Macro-only composition timing (session_seconds, word_count, "
        "paste_attempts, focus_losses, started_at, ended_at, "
        "exam_config) — the ADR-010 replacement for keystroke_data's per-key "
        "telemetry. No per-key timing is collected; per the T-69/T-74 "
        "macro-only keystroke posture, only session-level metrics are captured. "
        "While the 'behavioral' feature group is disabled (the default), only "
        "those fields (and block_copy, min_words, duration_min inside "
        "exam_config) are kept; anything else is discarded on arrival.",
    )

    exclude_ranges: list[tuple[int, int]] | None = Field(
        None,
        max_length=64,
        description="Staff only (a student session gets 403); 409 unless "
        "MATTER_SPLITTER_ENABLED and PAPER_PROFILE_ENABLED are both on. Character ranges of "
        "`text`, as [start, end] pairs, sorted and non-overlapping, set aside by the "
        "splitter's measurement whatever its rules say: a teacher's 'Set this part aside'. "
        "Snapped to whole lines; each must hold a word; together at most 60% of the words "
        "the rules measure (422 otherwise). Never changes the default measurement. Absent, "
        "empty or null: the rules alone, as before.",
    )
    include_ranges: list[tuple[int, int]] | None = Field(
        None,
        max_length=64,
        description="Staff only, same switches as `exclude_ranges`. Parts the rules set "
        "aside (or listed as possible) that the splitter's measurement measures anyway: a "
        "teacher's 'Measure this part'. Each range must be exactly such a part (or touching "
        "parts merged), never overlapping `exclude_ranges` (422 otherwise).",
    )

    @model_validator(mode="after")
    def _no_keystroke_data(self):
        return _discard_keystroke_derived(self)


class PartChoiceRequest(BaseModel):
    """A teacher's choice of which parts of one past paper are measured
    (``PUT /students/{id}/samples/{index}/parts``). Checked against the
    paper's text the same way as the score request's fields."""

    exclude_ranges: list[tuple[int, int]] = Field(
        default_factory=list,
        max_length=64,
        description="Character ranges of the paper set aside whatever the rules say.",
    )
    include_ranges: list[tuple[int, int]] = Field(
        default_factory=list,
        max_length=64,
        description="Character ranges of the paper measured whatever the rules say.",
    )


# ── WS-7 step 2: request models for the former `body: dict` endpoints ─────────
# Each model documents the shape FastAPI already expected implicitly (the
# handlers read the same keys via body.get(...)). Fields that were only
# loosely checked at runtime (e.g. "role must be professor/admin/operator")
# stay as explicit HTTPException(422, ...) checks in the handler — this pass
# is about making the shape itself part of the OpenAPI schema and auto-422
# on missing/mistyped fields, not rewriting business rules.


class AuthLoginRequest(BaseModel):
    """POST /auth/login."""

    email: str = Field(..., description="Staff account email")
    password: str = Field(..., description="Staff account password")


class AuthRegisterRequest(BaseModel):
    """POST /auth/register. Privileged — see _require_guard."""

    email: str = Field(..., description="New staff account email")
    password: str = Field(..., description="New staff account password (min 8 chars)")
    tenant_id: str = Field(..., description="Institution slug this account belongs to")
    role: str = Field("professor", description="'professor' | 'admin' | 'operator'")
    name: str = Field("", description="Display name")


class BluebookCreateExamRequest(BaseModel):
    """POST /bluebook/exams."""

    title: str = Field(..., description="Exam title")
    course: str = Field("", description="Course label")
    # Numeric fields are Optional: the pre-typed dict contract accepted
    # explicit nulls (e2e fixtures and older clients send maxWords: null for
    # "no limit"), and the handler already coerces via _int_or(..., default).
    duration: int | None = Field(90, description="Exam duration in minutes")
    # camelCase mirrors the JSON keys the Bluebook frontend already sends
    # (same rationale as the file-wide N815 ignore for bbook_client.py).
    minWords: int | None = Field(0, description="Minimum required word count")  # noqa: N815
    maxWords: int | None = Field(0, description="Maximum allowed word count (0/null = unlimited)")  # noqa: N815
    prompt: str = Field("", description="Exam prompt text")
    conditions: dict = Field(default_factory=dict, description="Arbitrary exam-condition metadata")
    status: str = Field("DRAFT", description="Exam status label")
    course_id: str | None = Field(None, description="Course this exam belongs to (same tenant)")
    opens_at: str | None = Field(None, description="ISO-8601; NULL = open once published")
    closes_at: str | None = Field(None, description="ISO-8601; NULL = never auto-closes")
    questions: list[str] | None = Field(
        None,
        description="One entry per question (max 20). Overrides `prompt`, which is then derived.",
    )


class BluebookUpdateExamRequest(BaseModel):
    """PATCH /bluebook/exams/{exam_id}. Only fields present in the body change;
    send null for course_id/opens_at/closes_at to clear them."""

    title: str | None = None
    course: str | None = None
    duration: int | None = None
    minWords: int | None = None  # noqa: N815
    maxWords: int | None = None  # noqa: N815
    prompt: str | None = None
    conditions: dict | None = None
    status: str | None = None
    course_id: str | None = None
    opens_at: str | None = None
    closes_at: str | None = None
    questions: list[str] | None = None


class BluebookRecordSubmissionRequest(BaseModel):
    """POST /bluebook/submissions."""

    exam_id: str | None = Field(None, description="Associated exam id, if any")
    student_id: str = Field("", description="Bluebook student identifier")
    candidate: str = Field("", description="Candidate display name")
    exam_title: str = Field("", description="Denormalised exam title for the Results view")
    course: str = Field("", description="Course label")
    # Optional for the same null-tolerance reason as the exam model above;
    # the handler coerces via _int_or(..., 0).
    word_count: int | None = Field(0, description="Submission word count")
    time_min: int | None = Field(0, description="Time taken, in minutes")
    stylometric: int | None = Field(None, description="Stylometric integrity score, 0-100")
    ai_score: int | None = Field(None, description="AI-likelihood score, 0-100")
    status: str = Field("SUBMITTED", description="Submission status label")
    submission_uuid: str | None = Field(
        None, description="Client seal id; replays return the prior result instead of re-writing"
    )
    text: str | None = Field(None, description="The sealed prose (max 200,000 characters)")
    warnings: list | None = Field(
        None, description="Lockdown warnings raised during the sitting: [{type, at}], max 500"
    )
    answers: list | None = Field(
        None, description="One answer per question (max 20); `text` is derived when omitted"
    )


class SubmissionFeedbackRequest(BaseModel):
    """PATCH /bluebook/submissions/{id}/feedback. Empty strings clear."""

    mark: str | None = Field(None, description="Free-text mark, e.g. '18/20' or 'B+' (max 20)")
    feedback: str | None = Field(None, description="Comment for the student (max 5,000)")


class SendEmailRequest(BaseModel):
    """Body for invite reissue routes."""

    send_email: bool = False


class PasswordResetRequest(BaseModel):
    """POST /auth/password-reset/request."""

    email: str


class BluebookStartSessionRequest(BaseModel):
    """POST /bluebook/exams/{exam_id}/session — begin (or resume) a sitting."""

    student_id: str = Field("", description="Resolved Original student id, when known")
    candidate: str = Field("", description="Candidate email/label fallback for demo sittings")


class BluebookSessionResponse(BaseModel):
    exam_id: str
    started_at: str
    # None for an untimed collection that never closes: no deadline.
    deadline_at: str | None
    server_now: str
    duration_seconds: int | None


class BluebookCreateCourseRequest(BaseModel):
    """POST /bluebook/courses."""

    name: str = Field(..., description="Course name")
    code: str = Field("", description="Course code")
    term: str = Field("", description="Academic term label")
    status: str = Field("ACTIVE", description="Course status label")


class BluebookUpdateCourseRequest(BaseModel):
    """PATCH /bluebook/courses/{course_id}. Only fields present change."""

    name: str | None = None
    code: str | None = None
    term: str | None = None
    status: str | None = None


class RosterStudent(BaseModel):
    email: str = Field(..., description="Student email; their login")
    name: str = Field("", description="Display name")


class WriterCreateRequest(BaseModel):
    """POST /students: a writer added by name, with no course or account."""

    # No control characters: Postgres refuses a NUL in text, and a tab or
    # newline is never part of a name a page should print.
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=120,
            pattern=r"^[^\x00-\x1f\x7f]*$",
        ),
    ] = Field(
        ..., description="The writer's name, 1-120 characters once trimmed, no control characters"
    )


class RosterAddRequest(BaseModel):
    """POST /bluebook/courses/{course_id}/students."""

    students: list[RosterStudent] = Field(..., description="1-500 students to add")
    send_email: bool = Field(False, description="Email each new invite (when mail is configured)")


class JoinSettingsRequest(BaseModel):
    """PUT /bluebook/courses/{course_id}/join. Fields left out keep their
    current value."""

    enabled: bool | None = Field(None, description="Whether the join link and code work")
    allowed_domain: str | None = Field(
        None, description="Only emails at this domain may join (e.g. school.edu); empty for any"
    )
    require_approval: bool | None = Field(
        None, description="New joiners wait as Pending until the teacher approves them"
    )


class JoinCourseRequest(BaseModel):
    """POST /auth/join/{code}: a student joins a course by its link or code."""

    name: str = ""
    email: str
    password: str
    accept_terms: bool = Field(
        False, description="Must be true: the student notice, terms and privacy policy"
    )


class AuthSignupRequest(BaseModel):
    """POST /auth/signup — public teacher self-signup."""

    email: str
    password: str
    name: str = ""
    accept_terms: bool = Field(False, description="Must be true: the terms and privacy policy")


class InviteRedeemRequest(BaseModel):
    """POST /auth/invite/redeem."""

    token: str
    password: str
    accept_terms: bool = Field(
        False,
        description="Required when an invited professor sets their first password",
    )


class JoinLinkInfoRequest(BaseModel):
    """POST /auth/join/info and POST /bluebook/me/join — a course sign-up link."""

    token: str


class JoinLinkRequest(BaseModel):
    """POST /auth/join — create a student account from a course sign-up link."""

    token: str
    name: str
    email: str
    password: str
    accept_terms: bool = Field(
        False,
        description="Must be true: the student notice, terms and privacy policy",
    )


class PasswordChangeRequest(BaseModel):
    """POST /auth/password."""

    current_password: str
    new_password: str


class TenantProductsRequest(BaseModel):
    """PATCH /tenants/{tenant_id}."""

    products: list[str] = Field(..., description="Non-empty subset of original, bluebook")


class CreateTenantRequest(BaseModel):
    """POST /tenants. See create_tenant() for the downgrade-protection business rule."""

    tenant_id: str = Field(..., description="Stable slug, e.g. 'seminary-of-dallas'")
    name: str = Field(..., description="Human-readable institution name")
    environment: str = Field("demo", description="'demo' | 'pilot' | 'production'")
    meta: dict | None = Field(
        None,
        description="Arbitrary metadata (contact email, LMS URL, etc.) — capped at 10 keys, "
        "values coerced to strings ≤ 500 chars.",
    )
    products: list[str] | None = Field(
        None, description="Subset of original, bluebook. Omitted = both (new) or unchanged"
    )


class StudentLoginRequest(BaseModel):
    """POST /student-auth/login."""

    email: str = Field(..., description="Student email")
    institution: str = Field(..., description="Institution name")
    name: str = Field("", description="Display name")


class DemoLoginRequest(BaseModel):
    """POST /api/v1/auth/login. Demo-only — 404s on real deploys."""

    email: str = Field("", description="Demo email (role inferred from substring)")
    username: str = Field("", description="Alternate to email")
    password: str = Field("", description="Compared against MAINTENANCE_TOKEN for admin escalation")


# ── T8: QR phone-park (proctoring deterrence) ────────────────────────────────
#
# PRIVACY: the request bodies below are the *complete* set of fields the
# phone-park surface accepts. There is no field for an IP, a user-agent, a
# location, a device fingerprint, or any roster identifier, and the handlers in
# routers/proctor.py never read one off the request either.


class ParkOpenRequest(BaseModel):
    """POST /proctor/park/open — a professor opens a phone-park for one sitting."""

    exam_session_id: str = Field(
        ...,
        description="The professor's own label for this exam sitting, e.g. 'ST501-final-2026'. "
        "Not a roster id and not derived from one.",
    )


class ParkBeatRequest(BaseModel):
    """POST /proctor/park/beat — one heartbeat from a parked phone.

    Posted by an unauthenticated phone: the ``park_token`` (scanned from the
    QR code) is the capability, which is why it is a 128-bit
    ``secrets.token_urlsafe`` value rather than a guessable id.
    """

    park_token: str = Field(..., description="Opaque token scanned from the QR code")
    student_hint: str = Field(
        ...,
        description="Free text the STUDENT types on their own phone (initials, a nickname) so a "
        "proctor can tell one tile from another. Never one of our student ids, never an "
        "email. Trimmed; max 64 chars; empty is rejected.",
    )
    state: str = Field(
        ...,
        description="'parked' | 'foreground_lost' | 'resumed' — page-visibility, nothing more",
    )


# ── PR 7: admin / dashboard / playground / corrections ───────────────────────


class ManifestListItem(BaseModel):
    """One row in the admin manifest audit log."""

    submission_id: str
    student_id: str
    created_at: str
    divergence_score: float | None = None
    action: str | None = None
    flags: list[str]
    anchor_tiers: list[int]
    length_regime: str


class ManifestListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ManifestListItem]


class ManifestStatsResponse(BaseModel):
    """Aggregate roll-ups for the admin context dashboard summary cards."""

    total: int
    by_action: dict[str, int]  # e.g. {"no_action": 312, "monitor": 47, ...}
    by_flag: dict[str, int]  # {"software_mediated": 12, "code_switched": 3, ...}
    by_length_regime: dict[str, int]  # {"micro": 4, "short": 18, ...}
    mean_divergence: float | None = None
    since: str | None = None
    until: str | None = None


class CorrectionRequest(BaseModel):
    """Instructor feedback on a scoring verdict (PR 7 → drives PR 8 retraining)."""

    is_correct: bool = Field(
        ...,
        description="True if the original verdict was correct; False if it should be changed.",
    )
    corrected_verdict: str | None = Field(
        None,
        description='Optional: "authentic" | "uncertain" | "anomalous"',
    )
    corrected_action: str | None = Field(
        None,
        description='Optional: "no_action" | "monitor" | "schedule_conversation" | "escalate"',
    )
    reviewer: str | None = Field(None, description="Reviewer identity (e.g. instructor user id)")
    notes: str | None = Field(None, description="Free-text rationale for the correction")


class CorrectionResponse(BaseModel):
    id: int
    submission_id: str
    student_id: str | None = None
    original_verdict: str | None = None
    original_action: str | None = None
    original_divergence_score: float | None = None
    corrected_verdict: str | None = None
    corrected_action: str | None = None
    is_correct: bool
    reviewer: str | None = None
    notes: str | None = None
    created_at: str


class CorrectionListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[CorrectionResponse]


# ── Teacher verdicts (2026-12): a teacher's own call on one analysis ─────────


class TeacherVerdictRequest(BaseModel):
    """What the teacher chose on Writing State for one analysis.

    ``choice`` is the button pressed. ``outcome`` is what the teacher found after
    talking with the student, and only goes with ``conversation``. There is no
    free-text field on purpose: a note about a student is not kept here.
    """

    choice: Literal["looks_fine", "conversation"]
    outcome: Literal["own_work", "not_own_work", "unsure"] | None = None
    shown_action: (
        Literal["no_action", "monitor", "schedule_conversation", "escalate", "inconclusive"] | None
    ) = Field(None, description="What the page showed the teacher, in action terms.")
    collections_submission: (
        Annotated[str, StringConstraints(max_length=200, pattern=r"^[A-Za-z0-9_.:\-]+$")] | None
    ) = Field(None, description="The sealed Collections exam the paper came from, if any.")

    @model_validator(mode="after")
    def _outcome_needs_conversation(self):
        if self.outcome is not None and self.choice != "conversation":
            raise ValueError("outcome goes only with choice 'conversation'")
        return self


class TeacherVerdictResponse(BaseModel):
    submission_id: str
    choice: str
    outcome: str | None = None
    shown_action: str | None = None
    tool_action: str | None = None
    tool_deviation: float | None = None
    baseline_papers: int | None = None
    collections_submission: str | None = None
    created_at: str
    updated_at: str


# ── PR 8: calibration lab ────────────────────────────────────────────────────


class DatasetInfo(BaseModel):
    """One row in the dataset registry exposed to the lab UI."""

    label: str
    name: str
    description: str
    author_filter: list[str]
    requires_build: bool = False
    build_cmd: str = ""


class CalibrationRunRequest(BaseModel):
    """Body of POST /admin/calibration/run."""

    dataset_label: str = Field(
        ...,
        description="One of the labels returned by /admin/lab/datasets",
    )
    run_label: str | None = Field(
        None,
        description="Optional human-readable name for this run (shown in the runs table).",
    )
    max_scoring: int | None = Field(
        None,
        ge=1,
        le=500,
        description="Cap scoring entries per author (smaller = faster). None = no cap.",
    )
    thresholds: dict[str, float] | None = Field(
        None,
        description="Override action thresholds. Defaults to no_action=0.4, monitor=0.60, escalate=0.75.",
    )


class CalibrationRunSummary(BaseModel):
    """Lightweight row for the runs-list table."""

    id: int
    run_label: str | None = None
    dataset_label: str
    started_at: str
    completed_at: str | None = None
    status: str
    auc: float | None = None
    n_essays_scored: int | None = None
    n_authors: int | None = None
    error: str | None = None


class CalibrationRunDetail(BaseModel):
    """Full run with the heavy report JSON."""

    id: int
    run_label: str | None = None
    dataset_label: str
    started_at: str
    completed_at: str | None = None
    status: str
    auc: float | None = None
    n_essays_scored: int | None = None
    n_authors: int | None = None
    config: dict[str, Any]
    error: str | None = None
    report: dict[str, Any] | None = None


class CalibrationRunListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[CalibrationRunSummary]


class CalibrationRunCreatedResponse(BaseModel):
    run_id: int
    status: str
    dataset_label: str


class SuggestionItem(BaseModel):
    """One actionable recommendation from the suggestion engine."""

    type: str
    title: str
    rationale: str
    confidence: float
    target: str | None = None
    current_value: float | None = None
    suggested_value: float | None = None
    expected_improvement: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SuggestionsResponse(BaseModel):
    suggestions: list[SuggestionItem]
    summary: dict[str, Any]


class ApplyThresholdsRequest(BaseModel):
    """Body of POST /admin/calibration/runs/{id}/apply."""

    no_action: float = Field(..., ge=0.0, le=1.0)
    monitor: float = Field(..., ge=0.0, le=1.0)
    escalate: float = Field(..., ge=0.0, le=1.0)
    verdict_authentic_below: float | None = Field(None, ge=0.0, le=1.0)
    verdict_anomalous_at_or_above: float | None = Field(None, ge=0.0, le=1.0)
    notes: str | None = None


class TunedThresholdsRecord(BaseModel):
    id: int
    created_at: str
    source: str
    source_run_id: int | None = None
    no_action: float
    monitor: float
    escalate: float
    verdict_authentic_below: float | None = None
    verdict_anomalous_at_or_above: float | None = None
    notes: str | None = None
    provenance: dict[str, Any] | None = None


class TunedThresholdsListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[TunedThresholdsRecord]


class TestScoreRequest(BaseModel):
    """
    Playground request — runs the full adaptive pipeline against an inline
    submission + inline baselines, with no DB persistence. The flags
    default to `True` so callers see the full output regardless of the
    server's env-var configuration.
    """

    text: str = Field(..., description="Submission text")
    baseline_texts: list[str] = Field(
        default_factory=list,
        description="Inline baseline texts (1–10). Synthetic StudentState built from these.",
    )
    keystroke_data: dict | None = Field(
        None,
        description="Optional Bbook stylemetry JSON for Tier 17. "
        "Discarded on arrival while the 'behavioral' feature group is disabled (the default).",
    )
    enable_manifest: bool = Field(True, description="Run resolvers + build manifest.")
    enable_adaptive_weights: bool = Field(
        True,
        description="Build adaptive weight vector and use it in scoring.",
    )
    enable_blend: bool = Field(
        False,
        description="Also run sliding-window blend detection on the submission.",
    )
    submission_id: str = Field("playground", description="Audit identity (not persisted).")

    @model_validator(mode="after")
    def _no_keystroke_data(self):
        return _discard_keystroke_derived(self)


class TestScoreResponse(BaseModel):
    """
    Playground response — bundles everything the adaptive pipeline produces
    on a single request. Optional fields stay None when their respective
    enable flag was False.
    """

    layer7: Layer7OutputResponse
    blend: BlendResultOut | None = None  # forward-ref OK; defined later in this file


class DriftResultOut(BaseModel):
    """
    Phase 8: per-sample drift assessment returned by baseline-ingestion
    endpoints when a candidate sample's anchor-tier deviation exceeds the
    threshold. The endpoint returns 202 (flag_for_review) or 409
    (rebaseline) carrying this body so the caller can decide what to do.
    """

    drift_detected: bool
    drift_magnitude: float
    anchor_tier_deviations: dict[str, float]  # str-keyed for JSON safety
    recommendation: str  # "accept" | "flag_for_review" | "rebaseline"
    consecutive_drift_count: int


class DriftPendingResponse(BaseModel):
    """202 response — sample held for instructor review (NOT added to state)."""

    status: str  # "pending_review"
    student_id: str
    drift: DriftResultOut


class DriftRebaselineResponse(BaseModel):
    """409 response — consecutive drift suggests the baseline is stale."""

    status: str  # "rebaseline_required"
    student_id: str
    drift: DriftResultOut


class BlendDetectionRequest(BaseModel):
    """Sliding-window blend detection on a single submission."""

    text: str = Field(..., max_length=200000, description="Raw essay text of the submission")
    submission_id: str = Field("", description="Optional external ID")
    window_tokens: int = Field(
        300,
        ge=50,
        le=2000,
        description="Token budget per window. Default 300 (small enough to "
        "localise mid-document shifts; T7 features are 'low' "
        "confidence below 500-token windows).",
    )
    overlap: float = Field(
        0.5,
        ge=0.0,
        lt=1.0,
        description="Fraction of overlap between consecutive windows in [0, 1).",
    )


class WindowScoreOut(BaseModel):
    """One sliding-window deviation score (Phase 7)."""

    start: int  # token offset (inclusive)
    end: int  # token offset (exclusive)
    score: float  # authorship deviation_score in [0, 1]
    confidence: str  # "low" | "medium"
    ai_probability: float | None = Field(
        None,
        description=(
            "Report-only shadow signal: the AI-likelihood detector's raw "
            "output for THIS window. UNCALIBRATED at window scale — the "
            "detector was trained and thresholded on whole documents, so a "
            "~300-token window is outside its evaluated regime. Read it as an "
            "ordering/localization hint only; do NOT apply the document-level "
            "low/elevated/strong thresholds to it (see MODEL_CARD.md). "
            "Populated only when AI_LIKELIHOOD_SHADOW=1 and the detector "
            "produced a value for this window; null otherwise. Never "
            "influences blend_detected, shift_positions, or any "
            "recommendation."
        ),
    )


class MeasurementOut(BaseModel):
    """Which way a score's papers were measured (original/measurement.py)."""

    requested: str = Field(description="The measurement the switches asked for.")
    used: str = Field(description='The measurement actually used ("v1" = the default).')
    past_papers: int
    past_papers_measured: int = Field(
        description="Past papers that already carry the requested measurement."
    )
    fallback: str | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Why the default was used instead, when it was.",
    )


class OnFilePaperOut(BaseModel):
    """A past paper that is the scored paper itself or a near copy of it, so it
    was left out of the comparison (original/on_file.py)."""

    title: str | None
    submitted_at: str | None
    share: float


class BlendResultOut(BaseModel):
    """Aggregated blend-detection result for a single submission (Phase 7)."""

    blend_detected: bool
    blend_index: float  # 0.0 uniform → 1.0 maximally blended
    shift_positions: list[int]  # token offsets of detected transitions
    per_section: list[WindowScoreOut]
    n_tokens: int = 0
    fallback_reason: str | None = None  # e.g. "text_too_short"
    ai_window_max: float | None = Field(
        None,
        description=(
            "Report-only: highest per-window AI-likelihood across the windows "
            "that received a value. Inherits the per-window UNCALIBRATED "
            "caveat (see ai_probability and MODEL_CARD.md) — not comparable "
            "to the document-level thresholds. Null when AI_LIKELIHOOD_SHADOW "
            "is off or no window produced one."
        ),
    )
    ai_window_mean: float | None = Field(
        None,
        description=(
            "Report-only: mean per-window AI-likelihood over the windows that "
            "received a value (failed windows are excluded). Inherits the "
            "per-window UNCALIBRATED caveat (see ai_probability and "
            "MODEL_CARD.md) — not comparable to the document-level thresholds."
        ),
    )
    # Versioned measurements: left out of the JSON when only the default was asked for.
    measurement: MeasurementOut | None = Field(default=None, exclude_if=lambda v: v is None)
    # The student's past papers that are this very paper, left out of the
    # comparison (original/on_file.py). Staff only, like the route itself.
    already_on_file: list[OnFilePaperOut] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


# ── Layer 7 response models ───────────────────────────────────────────────────


class AuthorshipSignalOut(BaseModel):
    authorship_probability: float
    deviation_score: float
    # Phase 6 amplitude-based signals — present on
    # quantum.scoring.AuthorshipSignal but NOT currently copied by api.py's
    # _to_response() (WS-7 S9 completeness gap: these are silently dropped
    # today). Added here so this model fully covers the source dataclass;
    # defaults match AuthorshipSignal's own so existing _to_response call
    # sites (which don't pass them) stay valid.
    quantum_fidelity: float = 0.0  # |⟨ψ_b|ψ_s⟩|² ∈ [0,1]; 1.0 = perfectly authentic
    fidelity_conformal_pvalue: float | None = None  # conformal p-value from corrections feedback
    # Relative (claimed-student vs same-tenant impostor pool) deviation.
    # 0.5 = fits either equally; → 0 = distinctly this student's voice;
    # → 1 = fits the peer pool better (suspicious). None unless
    # NULL_MODEL=impostor is set AND the tenant has enough peers with
    # authenticated baselines to fit a pool (see quantum/null_pool.py).
    llr_deviation_score: float | None = None


class TrajectoryConformanceOut(BaseModel):
    direction: str
    alignment: float
    confidence: float
    adjustment_factor: float


class DriftAnalysisOut(BaseModel):
    """Report-only longitudinal analysis; never changes the recommendation."""

    model_config = {"protected_namespaces": ()}

    eligible: bool
    reason: str | None
    selected_model: str
    historical_deviation: float | None
    predicted_current_deviation: float | None
    drift_relief: float | None
    trend_confidence: float
    predictive_improvement: float | None
    sample_count: int
    dated_sample_count: int
    span_days: int
    extrapolation_days: int | None
    change_point_index: int | None
    change_point_evidence: float | None
    interpretation: str
    feature_count: int
    model_version: str


class TrendAwareTypicalityOut(BaseModel):
    """Report-only candidate null model for the typicality axis; never
    changes the recommendation. See original.quantum.longitudinal
    .trend_aware_typicality's docstring."""

    model_config = {"protected_namespaces": ()}

    eligible: bool
    reason: str | None
    p_far: float | None
    p_central: float | None
    band: str | None
    loo_n: int
    submission_deviation: float | None
    selected_model: str
    model_version: str


class FeatureContributionOut(BaseModel):
    code: str
    name: str
    tier: int
    contribution: float
    direction: str
    baseline_value: float
    submission_value: float
    delta: float


class EntanglementAnomalyOut(BaseModel):
    feature_a: str
    feature_b: str
    tier_a: int
    tier_b: int
    # Present on quantum.scoring.EntanglementAnomaly but NOT currently copied
    # by api.py's _to_response() (WS-7 S9 completeness gap: silently dropped
    # today). Defaults of 0.0 keep existing _to_response call sites (which
    # construct this model without these two kwargs) valid.
    expected_correlation: float = 0.0
    observed_product: float = 0.0
    anomaly_score: float
    label: str


class InterferenceDecompositionOut(BaseModel):
    total_probability: float
    constructive_features: list[FeatureContributionOut]
    destructive_features: list[FeatureContributionOut]
    broken_entanglements: list[EntanglementAnomalyOut]
    tier_breakdown: dict[str, float]


class BaselineConfidenceOut(BaseModel):
    purity: float
    sample_count: int
    authenticated_count: int
    effective_sample_count: float
    trajectory_confidence: float
    # Present on quantum.scoring.BaselineConfidence but NOT currently copied
    # by _to_response() (WS-7 S9 completeness gap: silently dropped today).
    # Von Neumann entropy S = −Tr(ρ log ρ)/log(D) ∈ [0,1]; 0 = pure/consistent
    # baseline, 1 = maximally mixed/low confidence.
    von_neumann_entropy: float = 0.0


class DomainSignalOut(BaseModel):
    theological_register_score: float
    register_anomaly: bool
    confessional_balance: str


class RecommendedActionOut(BaseModel):
    action: str
    confidence: float
    rationale: str


class SentenceTensionOut(BaseModel):
    """One sentence's tension components (mirrors tension_arc.SentenceTension)."""

    index: int
    text: str
    syntactic: float  # S(i)
    logical: float  # L(i)
    cohesion: float  # C(i)
    total: float  # T(i) = α·S + β·L + γ·C
    move_type: str  # Q / C / E / K / R / N


class ParagraphArcOut(BaseModel):
    """One paragraph's tension arc (mirrors tension_arc.ParagraphArc)."""

    index: int
    sentences: list[SentenceTensionOut]
    peak_count: int
    resolved_peaks: int
    resolution_ratio: float  # ρ for this paragraph
    mean_tension: float
    max_tension: float


class TensionArcOut(BaseModel):
    """Catastrophe/eucatastrophe stylometric fingerprint."""

    catastrophe_index: float  # κ = σ(ρ)·(1−μ(ρ))
    resolution_ratio_mean: float  # μ(ρ)
    resolution_ratio_std: float  # σ(ρ)
    mean_tension: float  # μ(T) — AI writing is characteristically flat
    max_tension: float  # max T(i) — AI rarely exceeds 0.22
    authenticity_signal: float | None  # None if no baseline yet
    arc_flag: str  # "authentic" | "ai_typical" | "review" | "insufficient_length"
    arc_flag_reason: str
    tension_series: list[float]  # per-sentence T(i) for chart rendering
    # Present on tension_arc.TensionArcResult but NOT currently copied by
    # api.py's _to_response() (only the summary scalars above are surfaced
    # today — WS-7 S9 completeness gap). Default [] keeps existing
    # _to_response call sites (which don't pass this) valid.
    paragraph_arcs: list[ParagraphArcOut] = []


class ContextManifestOut(BaseModel):
    """
    Phase 3+: auditable record of a submission's resolved context plus the
    derived directives the adaptive layer applies to scoring. Returned only
    when the CONTEXT_MANIFEST_ENABLED env flag is set; absent otherwise so
    the response is byte-identical to Phase 1 by default.
    """

    submission_id: str
    language: dict[str, Any]
    genre: dict[str, Any]
    topic: dict[str, Any]
    length_regime: str
    citations: dict[str, Any]
    composition_mode: dict[str, Any]
    weight_modifications: dict[str, list[str]]
    anchor_tiers: list[int]
    baseline_match: dict[str, Any]
    flags: list[str]
    created_at: str


class ScoringReportOut(BaseModel):
    """
    Phase 6: auditable human-facing scoring summary.

    Built when a context manifest exists (i.e. CONTEXT_MANIFEST_ENABLED=1).
    Provides verdict + confidence labels + per-anchor-tier consistency +
    template-based narrative + the baseline-cluster sample labels used for
    comparison. None when no manifest was built — preserves Phase 1 contract.
    """

    submission_id: str
    divergence_score: float
    verdict: str  # "authentic" | "uncertain" | "anomalous"
    confidence: str  # "high" | "medium" | "low" | "insufficient_data"
    context_manifest: dict[str, Any]
    anchor_tier_scores: dict[str, float]  # tier index (str-keyed) → consistency
    narrative: str
    flags: list[str]
    baseline_cluster: list[str]


class AiIndicatorOut(BaseModel):
    """One professor-explainable feature driving the AI-likelihood signal."""

    code: str
    label: str
    z: float
    direction: str  # "higher" | "lower"


class AiLikelihoodOut(BaseModel):
    """
    Corpus-level AI-likelihood (second scoring mode). Report-only: never
    feeds the deviation score or the recommended action.

    Populated only when AI_LIKELIHOOD_ENABLED=1 AND the committed detector
    artifact loaded and validated cleanly; null otherwise — preserves the
    flag-off byte-identical contract. The calibrated probability lives here
    (the auditable structured surface); professor-facing prose stays
    band-only by design.
    """

    probability: float  # calibrated p(AI-generated)
    band: str  # "low" | "elevated" | "strong"
    model_version: str
    trained_on: str
    top_indicators: list[AiIndicatorOut] = []


class StyleAuthorshipOut(BaseModel):
    """Peer-aligned same-author evidence; report-only and abstention-capable."""

    model_config = {"protected_namespaces": ()}

    probability_same_author: float
    band: str  # "consistent" | "inconclusive"
    consistent_at_strict_threshold: bool
    strict_threshold: float
    peer_profiles: int
    baseline_samples: int
    model_version: str
    trained_on: str


class BaselineIntegrityOut(BaseModel):
    """Report-only baseline health diagnostic (T-70); mirrors
    original.baseline_integrity.BaselineIntegrity 1:1. No env flag gates
    this — it never feeds deviation_score, quantum_fidelity, or the
    recommended action, only what gets reported alongside them.
    """

    n_baselines: int
    min_required: int
    readiness: str  # "ready" | "thin" | "absent"
    provenance_mix: dict[str, int]
    span_days: int | None
    loo_outlier_samples: list[dict]
    sigma_inflation: float | None
    notes: list[str]


class FusedScoreOut(BaseModel):
    """Report-only fused stylometric score (original/fusion/); never feeds
    deviation_score, quantum_fidelity, or the recommended action.

    Populated only when FUSED_SCORE_ENABLED=1 AND the expert produced a
    result (not an abstention); null otherwise — preserves the flag-off
    byte-identical contract.
    """

    model_config = {"protected_namespaces": ()}

    fused_log_odds: float
    probability_different_author: float
    band: str  # "consistent" | "inconclusive" | "divergent"
    channels: dict[str, float]
    reference_profiles: int
    baseline_samples: int
    model_version: str
    trained_on: str


class BandRateCellOut(BaseModel):
    """One band's measured rates from gate G9 (validation/band_rates.json):
    the share of genuine student papers that landed in the band, and the
    share that landed in it or further out, each with a 95% Wilson interval."""

    in_band: float
    at_or_beyond: float
    ci_in_band: list[float]
    ci_at_or_beyond: list[float]


class BandRateStatusOut(BaseModel):
    """Gate G9's last recorded run, whatever its verdict, so a staff page can
    show how the band rates are being measured. ``verdict`` is "not run"
    until the first run is recorded."""

    verdict: str
    n_papers: int | None = None
    n_students: int | None = None
    corpus: str | None = None
    date: str | None = None
    bands: dict[str, BandRateCellOut] = {}


class BandRateOut(BaseModel):
    """The one measured rate a teacher page may quote for this band, present
    only when gate G9 passed in strict mode (NORTH_STAR rule 2). ``kind`` is
    "in_band" below the first band and "at_or_beyond" (the false-alarm rate
    at that bar) otherwise. Never a probability that the paper is the
    student's own."""

    rate: float
    kind: str
    ci: list[float]
    n: int
    students: int
    corpus: str
    date: str


class ThinBaselineOut(BaseModel):
    """How firm a comparison against this many past papers is
    (BASELINE_INTERVALS=on; ``evidence.thin_baseline_block``). Staff only."""

    papers: int
    thin: bool
    expected_outside_by_chance: int
    note: str


class CantTellReasonOut(BaseModel):
    """One reason a reading is "Can't tell": a stable code (thin_baseline,
    near_copy, short_paper, much_shorter, few_capitals, few_end_marks,
    past_marks, genre_change, middle_zone), one plain sentence, and what
    would help."""

    code: str
    reason: str
    help: str


class ReadingNoticeOut(BaseModel):
    """Something the teacher should know beside the reading that does not
    change it: a stable code (already_on_file, near_copy, cut_off) and plain
    sentences."""

    code: str
    text: str


class PreliminaryScoreOut(BaseModel):
    """Optional preliminary score (ADR-013). Staff and teachers only, never a
    student session; null unless PRELIMINARY_SCORE_ENABLED=1. Built only from
    the deviation score and action band this response already carries, plus
    the count of measured habits outside the past-paper range and gate G9's
    band rate when one has been measured."""

    label: str
    score: float | None
    band: str | None
    band_words: str
    note: str
    habits_outside: int | None = None
    habits_compared: int | None = None
    # How many of the compared habits went into the distance (2026-12-22): one
    # whose past papers all gave the same number is left out of it.
    habits_used: int | None = None
    band_rate: BandRateOut | None = None
    band_rate_status: BandRateStatusOut | None = None
    # BASELINE_INTERVALS=on only: the counts above were read against 90%
    # prediction intervals ("interval"), and how firm a baseline of this many
    # papers is. Left out of the JSON entirely when absent, so with the switch
    # off the response is byte-identical.
    range_rule: str | None = Field(default=None, exclude_if=lambda v: v is None)
    thin_baseline: ThinBaselineOut | None = Field(default=None, exclude_if=lambda v: v is None)
    # The three-way reading (original/evidence.py reading_verdict): consistent,
    # inconclusive or different, its words, one plain sentence why, and the
    # habits far outside the past range (furthest first). Display only: never
    # changes the score or the recommended action.
    verdict: str = "inconclusive"
    verdict_words: str = ""
    verdict_reason: str = ""
    far_habits: list[str] = []
    # Every reason the reading is "Can't tell" (the teacher's words for
    # "inconclusive"), in the order the page lists them, each with what
    # would help (original/evidence.py cant_tell_triggers). Empty otherwise.
    cant_tell: list[CantTellReasonOut] = []
    # Left out of the JSON when there is none.
    notices: list[ReadingNoticeOut] = Field(default=[], exclude_if=lambda v: not v)


class RuleDObservationOut(BaseModel):
    """Rule D (RULE_D_OBSERVATION=on), staff and teachers only, never a student session.

    A report-only, testing-phase consistency observation: does the new paper read like the
    student's earlier approved writing, compared with the same workspace's other students?
    Plain-English reasons both ways and a confidence note tied to measured results on
    published scholarly prose. Never a probability, never a verdict, and it never changes
    ``deviation_score`` or the recommended action. "inconclusive" below the class-size floor
    or for a very short paper."""

    status: str
    testing_phase_label: str
    study_id: str
    reason: str | None = None
    reads_less_like_student: bool | None = None
    summary: str
    configuration: str | None = None
    configuration_note: str = ""
    index: float | None = None
    threshold: float | None = None
    components: dict[str, float] = {}
    reads_like: list[str] = []
    reads_less_like: list[str] = []
    confidence_note: str
    classmates: int = 0
    classmate_papers: int = 0


class PastPaperExamplesResponse(BaseModel):
    """Real sentences from a student's past papers for one habit and its family
    (ADR-013). Staff only; this response never changes any score.
    ``baseline_papers`` matches the score response's ``evidence.baseline_papers``."""

    baseline_papers: list[dict[str, Any]]
    family: str
    habit: str
    families: list[dict[str, Any]]
    features: list[dict[str, Any]]


class Layer7OutputResponse(BaseModel):
    student_id: str
    submission_id: str
    authorship: AuthorshipSignalOut
    trajectory: TrajectoryConformanceOut
    interference: InterferenceDecompositionOut
    baseline_confidence: BaselineConfidenceOut
    domain: DomainSignalOut
    recommendation: RecommendedActionOut
    tension_arc: TensionArcOut | None
    feature_vector: dict[str, float]
    baseline_vector: dict[str, float]
    catastrophic_drift: bool = False
    catastrophic_drift_rms_z: float = 0.0
    # Phase 3 — populated only when CONTEXT_MANIFEST_ENABLED=1; null otherwise.
    context_manifest: ContextManifestOut | None = None
    # Phase 6 — same gate as context_manifest; report is the human-readable
    # surface, manifest is the structured directive trail.
    report: ScoringReportOut | None = None
    # AI-likelihood — populated only when AI_LIKELIHOOD_ENABLED=1; null otherwise.
    ai_likelihood: AiLikelihoodOut | None = None
    # Modern peer-aligned authorship expert — default-off and action-blind.
    style_authorship: StyleAuthorshipOut | None = None
    # Report-only baseline health diagnostic (T-70) — no env flag; populated
    # whenever a persisted state exists. Action-blind, same as the signals
    # above.
    baseline_integrity: BaselineIntegrityOut | None = None
    # Longitudinal drift — default-off, report-only, and action-blind.
    drift_analysis: DriftAnalysisOut | None = None
    # Trend-aware typicality — same gating and same report-only contract as
    # drift_analysis; a candidate null model for the separate TYPICALITY_
    # SCORING axis, not yet promoted to influence it.
    trend_aware_typicality: TrendAwareTypicalityOut | None = None
    # Report-only fused stylometric score (original/fusion/) — default-off
    # and action-blind; populated only when FUSED_SCORE_ENABLED=1.
    fused_score: FusedScoreOut | None = None
    # Plain-English explanation for professors/instructors
    human_explanation: dict[str, Any] | None = None
    # Two-axis verification: typicality axis. Present on quantum.scoring.
    # Layer7Output but NOT currently copied by api.py's _to_response()
    # (WS-7 S9-style completeness gap — surfacing these through the live
    # API response is a later, separate pass). Added here so this model
    # fully covers the source dataclass; defaults match Layer7Output's own
    # so existing _to_response call sites (which don't pass them) stay valid.
    typicality_p_far: float | None = None
    typicality_p_central: float | None = None
    typicality_band: str | None = None
    typicality_n: int = 0
    # Phase 2: disambiguates an ambiguous typicality_band == "schedule_conversation"
    # ("far" | "central" | None) — see Layer7Output.typicality_source.
    typicality_source: str | None = None
    # Which reference produced the p-values above: "self" (per-student LOO)
    # or "pooled" (tenant-wide reference) — see Layer7Output.typicality_calibration.
    typicality_calibration: str | None = None
    # Topic-adaptive variance inflation audit trail. Present on quantum.scoring.
    # Layer7Output and copied through by routers/_shared.py's _to_response() —
    # see its getattr(..., default) calls for these fields. Defaults here
    # match Layer7Output's own so any call site that doesn't pass them stays
    # valid.
    topic_inflation_applied: bool = False
    topic_distance: float | None = None
    topic_mean_inflation: float | None = None
    # Shadow-mode preview: what deviation_score WOULD be under inflation.
    # See Layer7Output.deviation_score_inflated.
    deviation_score_inflated: float | None = None
    # Characteristic per-student feature weighting (CHARACTERISTIC_WEIGHTS)
    # audit trail + shadow previews. Present on quantum.scoring.Layer7Output
    # and copied through by routers/_shared.py's _to_response(). Defaults here
    # match Layer7Output's own so any call site that doesn't pass them stays
    # valid. characteristic_rms_z_preview / characteristic_deviation_preview
    # are report-only and never influence `recommendation`.
    characteristic_weighting_applied: bool = False
    characteristic_mode: str | None = None
    characteristic_factor_dispersion: float | None = None
    characteristic_rms_z_preview: float | None = None
    characteristic_deviation_preview: float | None = None
    writer_line_z: float | None = None
    writer_line_action: str | None = None
    # Features left out of the comparison: the opportunity mask
    # (OPPORTUNITY_MASK) audit trail + shadow preview, and the block-quote
    # transition guard. Same arrangement as the characteristic block above:
    # defaults match Layer7Output's own, and opportunity_deviation_preview is
    # report-only and never influences `recommendation`. opportunity_mode,
    # opportunity_mask_applied and opportunity_deviation_preview are the
    # opportunity mask's alone; unmeasured_features lists every feature left
    # out (the opportunity mask's and the guard's), see Layer7Output.
    opportunity_mask_applied: bool = False
    opportunity_mode: str | None = None
    unmeasured_features: list[str] | None = None
    opportunity_deviation_preview: float | None = None
    # The block-quote transition guard (features/block_quotes.py) left
    # block_quote_rate out of this comparison: some paper in it had a .docx
    # block quote only the new reader can see, beside a paper that could not
    # show one. Left out of the JSON entirely unless true, so every other
    # response is byte-identical. voice.STAFF_ONLY_KEYS drops it from the
    # /me/* student payloads; a student session's own POST
    # /students/{id}/score (the Collections seal call) receives this whole
    # response, which already carries unmeasured_features.
    quote_guard_applied: bool = Field(default=False, exclude_if=lambda v: not v)
    # Length-matched baseline (LENGTH_MATCHED_BASELINE) audit trail + shadow
    # preview. Defaults match Layer7Output's own; the preview is report-only
    # and never influences `recommendation`.
    length_match_applied: bool = False
    length_match_mode: str | None = None
    length_match_pieces: int | None = None
    length_match_deviation_preview: float | None = None
    length_match_action_preview: str | None = None
    # Habit weights (HABIT_WEIGHTS) audit trail + shadow preview. Left out of
    # the JSON unless set, so a flag-off response is byte-identical.
    # habit_reference is staff-only: the score route clears it for a student
    # session. Report-only; never influences `recommendation`.
    habit_weights_applied: bool = Field(default=False, exclude_if=lambda v: not v)
    habit_weights_mode: str | None = Field(default=None, exclude_if=lambda v: v is None)
    habit_weights_deviation_preview: float | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    habit_weights_action_preview: str | None = Field(default=None, exclude_if=lambda v: v is None)
    habit_reference: dict[str, Any] | None = Field(default=None, exclude_if=lambda v: v is None)
    # Pattern distance (PATTERN_DISTANCE) audit trail + shadow preview. Left
    # out of the JSON unless set, so a flag-off response is byte-identical.
    # The distance and the previews are staff-only: the score route clears
    # them for a student session. Report-only in shadow.
    pattern_distance_applied: bool = Field(default=False, exclude_if=lambda v: not v)
    pattern_distance_mode: str | None = Field(default=None, exclude_if=lambda v: v is None)
    pattern_distance: float | None = Field(default=None, exclude_if=lambda v: v is None)
    pattern_deviation_preview: float | None = Field(default=None, exclude_if=lambda v: v is None)
    pattern_action_preview: str | None = Field(default=None, exclude_if=lambda v: v is None)
    # Writing mixes (WRITING_MIXES) audit trail + shadow preview: the balance
    # of small everyday words and of grammar pairs. Same rules as the pattern
    # distance above: absent unless set, distances and previews staff-only.
    writing_mixes_applied: bool = Field(default=False, exclude_if=lambda v: not v)
    writing_mixes_mode: str | None = Field(default=None, exclude_if=lambda v: v is None)
    small_words_distance: float | None = Field(default=None, exclude_if=lambda v: v is None)
    grammar_pairs_distance: float | None = Field(default=None, exclude_if=lambda v: v is None)
    writing_mixes_deviation_preview: float | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    writing_mixes_action_preview: str | None = Field(default=None, exclude_if=lambda v: v is None)
    # Length-matched submission (LENGTH_MATCHED_SUBMISSION): the mirror case,
    # a paper much longer than the past papers compared through the mean of
    # its own pieces. Left out of the JSON entirely unless set, so every
    # response with the flag off is byte-identical.
    length_match_submission_applied: bool = Field(default=False, exclude_if=lambda v: not v)
    length_match_submission_mode: str | None = Field(default=None, exclude_if=lambda v: v is None)
    length_match_submission_pieces: int | None = Field(default=None, exclude_if=lambda v: v is None)
    length_match_submission_deviation_preview: float | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    length_match_submission_action_preview: str | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    # ADR-013 explainability, staff/teacher only and never on a student
    # session. `evidence` (EVIDENCE_PASSAGES_ENABLED=1): the engine's top
    # differing habits with verbatim located passages from this paper and the
    # baseline papers for countable habits (original/evidence.py). Null when
    # the flag is off, so the default response is unchanged.
    evidence: dict[str, Any] | None = None
    preliminary: PreliminaryScoreOut | None = None
    # Rule D (RULE_D_OBSERVATION=on): report-only consistency observation for staff.
    # Null when the flag is off or shadow, so the default response is unchanged.
    rule_d: RuleDObservationOut | None = None
    # Versioned measurements (original/measurement.py): which measurement this
    # score used. Present only when FEATURE_SET / MATTER_SPLITTER_ENABLED ask
    # for something other than the default; left out of the JSON entirely
    # otherwise (absent means "v1"), so the default response is byte-identical.
    measurement: MeasurementOut | None = Field(default=None, exclude_if=lambda v: v is None)
    # Staff only (voice.STAFF_ONLY_KEYS): the student's past papers that are
    # this very paper. The comparison above was made without them.
    already_on_file: list[OnFilePaperOut] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


# ── Student state summary ─────────────────────────────────────────────────────


class SampleSummary(BaseModel):
    index: int
    assignment: str
    provenance: str
    submitted_at: str
    auth_weight: float
    source: str = Field(
        "unknown",
        description=(
            "How the sample got into the baseline, derived at read time: "
            "'staff_or_supervised' | 'take_home' | 'shared_paper' | "
            "'student_upload' | 'unknown'. Wording only; never read by scoring."
        ),
    )
    text_sha256: str | None = Field(
        None,
        description="The paper's own hash, sent back with its position to remove it. Staff only.",
    )


class StudentStateResponse(BaseModel):
    student_id: str
    sample_count: int
    authenticated_count: int
    purity: float
    effective_sample_count: float
    trajectory_direction: str
    trajectory_confidence: float
    baseline_vector: dict[str, float]
    samples: list[SampleSummary]
    near_copy_groups: list[list[int]] = Field(
        default_factory=list,
        description="Positions of papers that are copies of one another and so count as "
        "one toward the minimum. Staff only; empty for a student.",
    )
    measured_by: dict[str, int] | None = Field(
        None,
        description="How many papers were measured by the counters in use now (current), by "
        "another version (older) or before versions were kept (unknown). Staff only.",
    )


class BaselineWordStats(BaseModel):
    """Word-count spread across a student's baseline samples."""

    min: int
    median: int
    mean: float
    max: int
    n_below_300: int


class ReadinessResponse(BaseModel):
    """
    Pilot-facing baseline-readiness check (GET /students/{id}/readiness).

    verdict: "ready" (>= MIN_BASELINE_SAMPLES approved papers, 3 by default),
    "developing" (1 or more papers on file), else "insufficient". An approved
    paper is a proctored, verified or canvas sample, or a shared paper or
    take-home sitting a teacher approved; a student's own self-upload is
    counted in authenticated_count but not in approved_count. Pure read:
    computed from the same StudentState the score endpoint uses.
    """

    student_id: str
    sample_count: int
    authenticated_count: int
    # The papers the score route's floor counts (original/approved_papers.py).
    approved_count: int
    effective_sample_count: float
    purity: float
    provenance_mix: dict[str, int]
    word_stats: BaselineWordStats | None = None
    verdict: str
    # Gate G9's last recorded verdict ("pass" | "fail" | "uninformative" |
    # "not run") and whether it passed. "ready" counts papers only; a page
    # says "Ready" only when ``checked`` is true, else "Enough to compare".
    calibration: str = "not run"
    checked: bool = False
    recommendations: list[str]
    # The drift check's mode (DRIFT_GATE), as on /health: "advisory" admits every
    # paper a teacher adds or approves; "hold" keeps an unusual one out. Voice
    # Baseline words its rule from this. It is here as well as on /health
    # because some browsers' blockers refuse a page's request to /health.
    drift_gate: str = "hold"


# ── Student read-model (ADR-005): the redacting VoiceView ─────────────────────
# Every field here is already display-ready and formation-register. The forbidden
# internals (feature codes, raw divergence/deviation, purity, sample counts,
# action enums, thresholds) are projected away server-side in original/voice.py
# and must never appear in these models. tests/test_voice_leak.py is the gate.


class VoiceDimensionOut(BaseModel):
    """One blended, named axis of the Fingerprint radar (never a raw feature)."""

    name: str  # "Cadence", "Diction", …
    value: float = Field(..., ge=0.0, le=1.0)  # blended 0–1, not a feature value


class ArcPointOut(BaseModel):
    """One point on the Voice Arc — resolved fidelity only, no raw math."""

    period: str  # bare date label, client formats it
    fidelity: int = Field(..., ge=0, le=100)  # resolved display metric
    attention: bool  # server decided this is a review opportunity


class VoiceNoteOut(BaseModel):
    """A finished prose note from a tutor — scores/verdicts stripped."""

    note: str
    reviewer: str
    date: str


class ReviewOpportunityOut(BaseModel):
    """A gentle invitation to a conversation — no score, threshold, or enum."""

    invitation_prose: str
    locator: str | None = None


class MilestoneOut(BaseModel):
    """A positive credential as a named milestone — no raw counts."""

    label: str  # "Voice Established"
    state: str  # "reached" | "upcoming"
    blurb: str


class FormationStateOut(BaseModel):
    """Restorative formation state — the pathway 'reason' is never sent."""

    active: bool
    status: str  # "open" | "completed"
    current_step: int
    total_steps: int
    step_label: str
    supportive_copy: str


class VoiceView(BaseModel):
    """
    The complete student-facing read-model returned by ``GET /me/voice``.

    Resolved entirely server-side by ``original.voice.project_voice_view``. The
    student client renders this directly — it never touches ``/students/{id}``,
    ``/admin/*``, or the raw ``/score`` payload.
    """

    name: str
    headline: str
    subhead: str
    fingerprint: list[VoiceDimensionOut]
    arc: list[ArcPointOut]
    voice_notes: list[VoiceNoteOut]
    review_opportunities: list[ReviewOpportunityOut]
    milestones: list[MilestoneOut]
    formation: FormationStateOut | None = None


class VoiceSubmitRequest(BaseModel):
    """Body of ``POST /me/work`` — the student submits a piece of writing."""

    # The same ceiling the teacher-side scoring request has (ScoreSubmissionRequest.text);
    # without it an oversized body reached the scorer and failed there as a 500.
    text: str = Field(..., max_length=200000, description="Raw essay text")
    title: str = Field("", description="Assignment title/label")


class VoiceSubmitResult(BaseModel):
    """
    Redacted scoring result returned by ``POST /me/work``.

    Built by ``original.voice.project_submission_result`` from the internal
    Layer-7 output. Carries no deviation score, no action enum, no feature
    vectors, and not the technical ``human_explanation``.
    """

    headline: str
    summary: str
    steady: list[str]
    review_opportunity: bool


# ── Health ────────────────────────────────────────────────────────────────────


class HealthResponse(BaseModel):
    status: str
    feature_dim: int
    students_in_store: int
    # Deployment environment label (demo | pilot | staging | production).
    # Frontends use it to hide demo-only affordances on real deploys.
    environment: str = "demo"
    # False on an invitation-only deploy (SELF_SERVE_SIGNUP=0). The SPA hides
    # its "create a workspace" affordances when this is False.
    signup_open: bool = True
    # Deployed commit SHA. Render injects RENDER_GIT_COMMIT at runtime; "dev"
    # off-platform (local/CI) where no such env var exists.
    commit: str = "dev"
    # The baseline drift check's mode (DRIFT_GATE): "advisory" admits every
    # paper a teacher adds or approves and only reports an unusual one; "hold"
    # keeps an unusual paper out. Voice Baseline words its rule from this.
    drift_gate: str = "hold"
    # Active persistence backend: "sqlite" | "sqlite+shadow" | "postgres".
    # Lets an operator confirm the WS-6 P5 cutover took effect (and roll back
    # by env var if it didn't). See repository.backend_name().
    backend: str = "sqlite"
