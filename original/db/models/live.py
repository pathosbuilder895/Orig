"""
db/models/live.py — SQLAlchemy 2.x models for the LIVE pilot schema (WS-6 P2).

Faithful port of the 16-table SQLite schema created inline by
``original/store.py:_get_conn()`` — see ADR-006 and docs/AUDIT_2026-07-06.md
§10 Phase P2. These models are **not yet wired into a live path**: the live
backend still reads/writes through ``original/store.py``. They exist so the
fresh alembic baseline (alembic/versions) and the P3 ``PostgresRepository``
have one canonical schema definition.

Why a separate declarative base
-------------------------------
The dormant v1 models (``original/db/models/{user,student,...}.py``) already
claim table names such as ``users`` on ``original.db.base.Base`` with a
materially different shape (UUID PKs, JWT auth columns, ``institutions``
instead of ``tenants``). None of them genuinely matches the live schema, so
the live models get their own ``LiveBase``/``MetaData`` — v1 imports keep
working untouched until WS-6 P6 deletes the v1 surface.

Model ↔ table map (all NEW models; no v1 model was a genuine match)
-------------------------------------------------------------------
======================  =========================
Model                   Table
======================  =========================
Tenant                  tenants
StaffUser               users
StudentProfile          student_profiles
StudentName             student_names
SubmissionManifest      submission_manifests
FidelityScore           fidelity_scores
AiLikelihoodScore       ai_likelihood_scores
FusedScore              fused_scores
Correction              corrections
CalibrationRun          calibration_runs
TunedThresholds         tuned_thresholds_v2
BluebookCourse          bluebook_courses
BluebookExam            bluebook_exams
BluebookSubmission      bluebook_submissions
BluebookSession         bluebook_sessions
FormationPathway        formation_pathways
BaselineRequest         baseline_requests
AuditLogEntry           audit_log
ParkSession             park_sessions
ParkBeat                park_beats
======================  =========================

``ParkSession``/``ParkBeat``/``BluebookSession`` are the only models here that
were NOT ported from the SQLite store's original 16-table DDL — the first two
arrived with the QR phone-park proctoring surface (T8), the third with the
Bluebook exam-day robustness work. All three were authored against both
backends at once, so there is no legacy shape to stay faithful to.

Design decisions (audit §10 P2, applied uniformly)
--------------------------------------------------
**Tenancy as a constraint, not a convention.** The SQLite store scopes
students with a ``"{tenant_id}:{local_id}"`` string-prefix key convention
(``store.py`` ~1976: ``list_ids_for_tenant`` prefix-scans the flat id space).
Every student-scoped table here instead carries a real ``tenant_id`` column
(FK → ``tenants.tenant_id``) next to the **local** ``student_id``, with a
composite key replacing the prefixed string::

    legacy scoped id "seminary-dallas:marcus"  ⇄  (tenant_id="seminary-dallas",
                                                   student_id="marcus")

Unscoped legacy ids (no ``:`` prefix) are assigned the deployment's default/
sentinel tenant by the P4 migration script. The repository-boundary
compatibility shim that keeps the API's existing scoped-id scheme working is
**Phase P3** work, not part of this module.

**Timestamps.** The store writes ISO-8601 strings into TEXT columns; here
they become ``DateTime(timezone=True)`` (``timestamptz`` on Postgres).
Repositories keep returning the exact ISO string shapes the API expects —
the string⇄datetime conversion happens at the repository boundary (P3), so
no API response changes. One deliberate exception: ``BaselineRequest.
requested_at`` was ``REAL`` (Unix epoch seconds) in SQLite and stays a Float.

**JSON documents.** JSON-string TEXT columns (``*_json``, ``student_profiles.
data``) become ``JSON().with_variant(postgresql.JSONB, "postgresql")`` —
portable JSON on SQLite, JSONB on Postgres.

**numpy blobs.** The live store has **no** byte-level numpy columns today:
feature vectors and topic centroids ride inside the ``student_profiles.data``
JSON document as float lists (``store.py:_serialize`` / ``quantum/state.py``
recomputes ρ from samples). Per the audit's BYTEA decision,
``StudentProfile.rho_bytes`` (LargeBinary → BYTEA) is reserved for the raw
C-order float64 ``ndarray.tobytes()`` serialization of the density matrix;
it is NULL until a later phase elects to persist ρ.

**Booleans.** SQLite stored 0/1 INTEGERs (``fidelity_scores.is_authentic``,
``corrections.is_correct``); modeled as ``Boolean`` — the P3 repository keeps
the store's existing truthy int contract at the boundary.

**Indexes.** Every ``CREATE INDEX`` in the store DDL is ported explicitly.
Indexes whose column set gained ``tenant_id`` get new names; unchanged ones
keep their legacy ``idx_*`` names so the P4 migration is diffable against
the SQLite schema.

**No invented FKs.** SQLite ran with FK enforcement off; relationships the
store kept "logical" (e.g. ``bluebook_submissions.exam_id``, corrections →
manifests) stay FK-free to preserve delete semantics. The only FK introduced
is the tenancy one — the point of the upgrade. ``audit_log.tenant_id``
deliberately has **no** FK: audit appends are best-effort and must never be
rejected (``store.py:log_audit`` never raises).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Text,
    text,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Deterministic constraint names so alembic autogenerate stays stable across
# dialects (SQLite ↔ Postgres). Explicitly named Index()es are unaffected.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Portable JSON document column: plain JSON on SQLite, JSONB on Postgres.
JSONDoc = JSON().with_variant(postgresql.JSONB(), "postgresql")


class LiveBase(DeclarativeBase):
    """Declarative base for the live pilot schema (separate from v1 ``Base``)."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# ── Tenancy & staff ───────────────────────────────────────────────────────────


class Tenant(LiveBase):
    """Institution registry row (``tenants``).

    Phase 0 tenant registry: per-institution metadata attaching environment
    context (demo / pilot / production) to a student cohort. ``meta_json`` is
    a free-form document so new metadata fields need no schema change.
    """

    __tablename__ = "tenants"
    __table_args__ = (Index("idx_tenants_environment", "environment"),)

    tenant_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    environment: Mapped[str] = mapped_column(Text, nullable=False, server_default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    meta_json: Mapped[dict[str, Any]] = mapped_column(
        JSONDoc, nullable=False, server_default=text("'{}'")
    )
    # Products this tenant bought: "original" and/or "bluebook". New rows
    # default to Bluebook only (alembic a7d3c9e1b5f2): a placeholder row for a
    # write naming an unregistered tenant must not hold Original unless an
    # operator switches it on. Rows that predate that revision keep their
    # products. Read through principal.tenant_products(); enforced by the
    # product gate in api.py's tenant_isolation middleware.
    products_json: Mapped[list[str]] = mapped_column(
        JSONDoc, nullable=False, server_default=text("""'["bluebook"]'""")
    )


class StaffUser(LiveBase):
    """Login row (``users``) — professor / admin / operator (ADR-003), and
    since the 2026-09 Bluebook self-serve work also ``role='student'``
    accounts, whose ``user_id`` IS the derived scoped student id
    (``student_auth.derive_student_id``). Launch-link students still have no
    row here. ``password_hash`` is the stdlib PBKDF2-HMAC-SHA256 string.
    ``email`` stays globally unique (it is the login key across tenants).
    ``tenant_id`` was already a real column in SQLite; it gains the FK here.
    Operators use a sentinel tenant + ``'operator'`` role — the P4 migration
    must seed that sentinel tenant row before user rows reference it.
    """

    __tablename__ = "users"
    __table_args__ = (Index("idx_users_tenant", "tenant_id"),)

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default="professor")
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# ── Student aggregate ─────────────────────────────────────────────────────────


class StudentProfile(LiveBase):
    """Serialized ``StudentState`` document (``student_profiles``).

    SQLite kept ``student_id TEXT PRIMARY KEY`` holding the scoped
    ``"{tenant}:{local}"`` id and a ``data`` TEXT column with the JSON
    document produced by ``store.py:_serialize`` (samples with feature
    vectors / topic centroids as float lists, kappa log, drift counter).
    Here the scoped id splits into the composite primary key
    ``(tenant_id, student_id)`` — the composite-unique constraint that
    replaces the prefix convention.

    ``rho_bytes`` is the reserved BYTEA home for the density matrix ρ as raw
    C-order float64 ``ndarray.tobytes()`` (shape ``(FEATURE_DIM,
    FEATURE_DIM)``); today ρ is always recomputed from the samples inside
    ``data`` (``quantum/state.py:density_matrix``) and the column stays NULL.
    """

    __tablename__ = "student_profiles"

    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), primary_key=True)
    student_id: Mapped[str] = mapped_column(Text, primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONDoc, nullable=False)
    rho_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class StudentName(LiveBase):
    """Human-readable display name (``student_names``).

    Kept out of the profile document so a name can be recorded (login / LTI
    launch / import) before any baseline exists. SQLite declared
    ``updated_at TEXT NOT NULL DEFAULT ''`` — the empty-string "never set"
    sentinel becomes NULL under ``DateTime``.
    """

    __tablename__ = "student_names"

    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), primary_key=True)
    student_id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ── Scoring artifacts ─────────────────────────────────────────────────────────


class SubmissionManifest(LiveBase):
    """Phase 5 adaptive-scoring audit row (``submission_manifests``).

    One row per adaptive scoring run with a context manifest; used to tune
    ``_derive_directives`` thresholds against production data.
    """

    __tablename__ = "submission_manifests"
    __table_args__ = (
        Index(
            "idx_manifest_tenant_student_created",
            "tenant_id",
            "student_id",
            "created_at",
        ),
    )

    submission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSONDoc, nullable=False)
    divergence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    action: Mapped[str | None] = mapped_column(Text, nullable=True)


class FidelityScore(LiveBase):
    """Quantum fidelity score for conformal calibration (``fidelity_scores``).

    Written by ``put_fidelity_score`` after each scoring call; read by
    ``get_authentic_fidelities`` to build the conformal calibration set.
    ``is_authentic`` was INTEGER 0/1 in SQLite.
    """

    __tablename__ = "fidelity_scores"
    __table_args__ = (
        Index("idx_fidelity_tenant_student", "tenant_id", "student_id", "is_authentic"),
    )

    submission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    fidelity: Mapped[float] = mapped_column(Float, nullable=False)
    is_authentic: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AiLikelihoodScore(LiveBase):
    """AI-likelihood detector output (``ai_likelihood_scores``).

    One row per scored submission when AI_LIKELIHOOD_SHADOW=1 or
    AI_LIKELIHOOD_ENABLED=1. Deliberately separate from ``fidelity_scores``
    (different write lifecycle — see the store DDL comment).
    """

    __tablename__ = "ai_likelihood_scores"
    __table_args__ = (
        Index(
            "idx_ai_likelihood_tenant_student",
            "tenant_id",
            "student_id",
            "created_at",
        ),
    )

    submission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    probability: Mapped[float] = mapped_column(Float, nullable=False)
    band: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FusedScore(LiveBase):
    """Report-only fused stylometric score (``fused_scores``).

    One row per scored submission when FUSED_SCORE_SHADOW=1 or
    FUSED_SCORE_ENABLED=1. ``channels_json`` carries the peer-centered
    per-channel values so weights can be refit without re-extraction.
    """

    __tablename__ = "fused_scores"
    __table_args__ = (
        Index(
            "idx_fused_scores_tenant_student",
            "tenant_id",
            "student_id",
            "created_at",
        ),
    )

    submission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    fused_log_odds: Mapped[float] = mapped_column(Float, nullable=False)
    probability: Mapped[float] = mapped_column(Float, nullable=False)
    band: Mapped[str] = mapped_column(Text, nullable=False)
    channels_json: Mapped[str] = mapped_column(Text, nullable=False, server_default="{}")
    model_version: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Recoverability for the baseline-volume confound (C1, 2026-08 fix pass):
    # the compression channel's distance drifts as Profile.text (the
    # concatenation of every authenticated baseline) grows, and that growth
    # is not yet capped or normalized. Persisting the exact baseline sample
    # count and reference-pool size alongside every row is what lets a later
    # analysis regress the confound out of the shadow data instead of
    # discovering years later that it can't be reconstructed.
    baseline_samples: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reference_profiles: Mapped[int | None] = mapped_column(Integer, nullable=True)


# ── Feedback & calibration ────────────────────────────────────────────────────


class Correction(LiveBase):
    """Instructor verdict feedback (``corrections``, PR 7).

    Foreign-keys *logically* to ``submission_manifests`` — SQLite kept the
    relationship index-only and rows may reference submissions scored before
    manifest logging existed, so no FK is added. ``student_id`` (and hence
    ``tenant_id``) is nullable: corrections are submission-centric.
    ``is_correct`` was INTEGER 0/1 in SQLite.
    """

    __tablename__ = "corrections"
    __table_args__ = (
        Index("idx_corrections_submission", "submission_id"),
        Index("idx_corrections_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[str] = mapped_column(Text, nullable=False)
    tenant_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("tenants.tenant_id"), nullable=True
    )
    student_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_verdict: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_divergence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    corrected_verdict: Mapped[str | None] = mapped_column(Text, nullable=True)
    corrected_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reviewer: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CalibrationRun(LiveBase):
    """Calibration-lab run record (``calibration_runs``, PR 8a).

    ``report_json`` carries the full CalibrationReport (ROC points,
    threshold metrics, per-author stats). Lab-global: not tenant-scoped.
    """

    __tablename__ = "calibration_runs"
    __table_args__ = (Index("idx_calibration_started", "started_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_label: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    auc: Mapped[float | None] = mapped_column(Float, nullable=True)
    n_essays_scored: Mapped[int | None] = mapped_column(Integer, nullable=True)
    n_authors: Mapped[int | None] = mapped_column(Integer, nullable=True)
    config_json: Mapped[dict[str, Any] | None] = mapped_column(JSONDoc, nullable=True)
    report_json: Mapped[dict[str, Any] | None] = mapped_column(JSONDoc, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class TunedThresholds(LiveBase):
    """Versioned threshold set (``tuned_thresholds_v2``, PR 8b).

    Append-only: every "Apply Suggestions" click writes a new row and the
    latest row by ``created_at`` is the active set (subtle versioning
    semantics — port with its tests first, per the WS-6 risk table). Note
    the real table name is ``tuned_thresholds_v2``; audit §10 cites
    ``tuned_thresholds_v`` — the ``_v2`` name is canonical.
    """

    __tablename__ = "tuned_thresholds_v2"
    __table_args__ = (Index("idx_tuned_thresholds_created", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    no_action: Mapped[float] = mapped_column(Float, nullable=False)
    monitor: Mapped[float] = mapped_column(Float, nullable=False)
    escalate: Mapped[float] = mapped_column(Float, nullable=False)
    verdict_authentic_below: Mapped[float | None] = mapped_column(Float, nullable=True)
    verdict_anomalous_at_or_above: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    provenance_json: Mapped[dict[str, Any] | None] = mapped_column(JSONDoc, nullable=True)


# ── Bluebook (secure-exam layer) ──────────────────────────────────────────────


class BluebookCourse(LiveBase):
    """Instructor-created course record (``bluebook_courses``)."""

    __tablename__ = "bluebook_courses"
    __table_args__ = (Index("idx_bluebook_courses_tenant", "tenant_id", "created_at"),)

    course_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    code: Mapped[str | None] = mapped_column(Text, nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    term: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BluebookExam(LiveBase):
    """Bluebook examination definition (``bluebook_exams``).

    Tenant-scoped instructor artifact: title, course, timing, prompt, and
    lockdown conditions. Submissions flow to ``student_profiles`` as
    proctored baselines.
    """

    __tablename__ = "bluebook_exams"
    __table_args__ = (Index("idx_bluebook_exams_tenant", "tenant_id", "created_at"),)

    exam_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    course: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_words: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_words: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    conditions_json: Mapped[dict[str, Any]] = mapped_column(
        JSONDoc, nullable=False, server_default=text("'{}'")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Self-serve (2026-09): the course this exam belongs to (``course`` above
    # stays as a display label), and an optional availability window. NULL
    # bounds mean "open once published" / "never auto-closes".
    course_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    opens_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Round 2 (2026-10): one answer box per question. ``prompt`` stays the
    # joined text so older clients and older exams keep working.
    questions_json: Mapped[list[Any]] = mapped_column(
        JSONDoc, nullable=False, server_default=text("'[]'")
    )
    # When the teacher released marks and feedback to students; NULL = hidden.
    results_released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class BluebookSubmission(LiveBase):
    """One sat examination (``bluebook_submissions``).

    Carries the Original-derived integrity reading for the Results view; the
    prose lives in ``student_profiles`` as the proctored baseline sample.
    ``exam_id`` stays FK-free (kept logical in SQLite; external Bbook flows
    may reference exams not stored locally). ``student_id`` is the local id
    with ``tenant_id`` alongside, like every student-scoped table.
    """

    __tablename__ = "bluebook_submissions"
    __table_args__ = (
        Index("idx_bluebook_subs_tenant", "tenant_id", "created_at"),
        # Partial unique index, exactly as migration 7c4d1e88a3b5 builds it
        # (and original/store.py on SQLite): many NULLs, one row per non-null
        # seal id. tests/test_alembic.py holds the model to the migrations.
        Index(
            "idx_bluebook_subs_uuid",
            "submission_uuid",
            unique=True,
            postgresql_where=text("submission_uuid IS NOT NULL"),
            sqlite_where=text("submission_uuid IS NOT NULL"),
        ),
    )

    submission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    exam_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    student_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    candidate: Mapped[str | None] = mapped_column(Text, nullable=True)
    exam_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    course: Mapped[str | None] = mapped_column(Text, nullable=True)
    word_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    time_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stylometric: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ai_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="SUBMITTED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Idempotent sealing (Bluebook exam-day robustness): client seal id --
    # replays with the same uuid return the prior row instead of writing a
    # second one.
    submission_uuid: Mapped[str | None] = mapped_column(Text, nullable=True)
    late: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    # Self-serve (2026-09): the sealed prose itself, so a Bluebook-only
    # tenant's history never depends on Original's profile store, and the
    # lockdown warnings the client raised during the sitting.
    # (warnings_json is declared before ``text`` on purpose: once the class
    # body binds a column named ``text``, it shadows sqlalchemy's text().)
    warnings_json: Mapped[list[Any]] = mapped_column(
        JSONDoc, nullable=False, server_default=text("'[]'")
    )
    # Round 2 (2026-10): one answer per question (``text`` stays the joined
    # answers), and the teacher's mark and feedback. Students see mark and
    # feedback only after the exam's results_released_at is set.
    answers_json: Mapped[list[Any]] = mapped_column(
        JSONDoc, nullable=False, server_default=text("'[]'")
    )
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    mark: Mapped[str | None] = mapped_column(Text, nullable=True)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    graded_by: Mapped[str | None] = mapped_column(Text, nullable=True)


class BluebookSession(LiveBase):
    """One (exam, student) sitting (``bluebook_sessions``): pins the immutable
    server deadline (exam-day robustness). The first insert wins; reopening
    the exam returns the same row, so the clock can never be restarted or
    paused by closing the tab.
    """

    __tablename__ = "bluebook_sessions"

    exam_id: Mapped[str] = mapped_column(Text, primary_key=True)
    student_key: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BluebookEnrollment(LiveBase):
    """A student on a course roster (``bluebook_enrollments``). ``student_id``
    is the full scoped id, the same string as the student's ``users.user_id``."""

    __tablename__ = "bluebook_enrollments"
    __table_args__ = (Index("idx_bluebook_enrollments_student", "tenant_id", "student_id"),)

    course_id: Mapped[str] = mapped_column(Text, primary_key=True)
    student_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BluebookInvite(LiveBase):
    """One-time set-password link (``bluebook_invites``).

    Issued by a teacher for a student (``course_id`` set: redeeming enrols
    them) or by an operator for a teacher reset (``course_id`` NULL). Only
    the sha256 of the token is stored, so a leaked database cannot mint
    logins. A newer invite for the same user voids every older unredeemed one.
    """

    __tablename__ = "bluebook_invites"
    __table_args__ = (Index("idx_bluebook_invites_user", "user_id"),)

    invite_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    user_id: Mapped[str] = mapped_column(Text, nullable=False)
    course_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BluebookCourseJoin(LiveBase):
    """A course's class code (``bluebook_course_joins``, 2026-10).

    One row per course whose teacher has turned joining on at least once.
    ``code`` is the short join code, unique across every course because the
    link (``/bluebook/?class=<code>``) names no tenant; resetting it replaces
    the code, which kills the old link too. ``allowed_domain`` is empty when
    any email may join.
    """

    __tablename__ = "bluebook_course_joins"

    course_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    allowed_domain: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    require_approval: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BluebookJoinRequest(LiveBase):
    """A student waiting for approval to join a course
    (``bluebook_join_requests``, 2026-10). ``student_id`` is the full scoped
    id, as in ``bluebook_enrollments``. Approving moves the row to the roster;
    until then the student is on no roster, so they see no collections."""

    __tablename__ = "bluebook_join_requests"
    __table_args__ = (Index("idx_bluebook_join_requests_student", "student_id"),)

    course_id: Mapped[str] = mapped_column(Text, primary_key=True)
    student_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# ── Formation, requests, audit ────────────────────────────────────────────────


class FormationPathway(LiveBase):
    """Formation pathway (``formation_pathways``, ADR-002 convergence slice).

    Opened when a submission diverges; advances through three sessions
    (baseline → formation → verification). "One open pathway per student"
    is enforced by store logic, not a DB constraint — kept that way.
    """

    __tablename__ = "formation_pathways"
    __table_args__ = (Index("idx_formation_tenant_student", "tenant_id", "student_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    submission_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BaselineRequest(LiveBase):
    """Durable proctored baseline request (``baseline_requests``).

    The full BaselineRequest object is stored in ``data_json``; status /
    student / requested_at are promoted to columns for querying without
    deserializing every row. ``requested_at`` was ``REAL`` in SQLite — Unix
    epoch seconds, **not** an ISO string — and stays a Float.
    """

    __tablename__ = "baseline_requests"
    __table_args__ = (Index("idx_baseline_requests_status", "status", "requested_at"),)

    external_request_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    requested_at: Mapped[float] = mapped_column(Float, nullable=False)
    data_json: Mapped[dict[str, Any]] = mapped_column(JSONDoc, nullable=False)


class AuditLogEntry(LiveBase):
    """Append-only audit row (``audit_log``, Phase 3 — FERPA reporting).

    Best-effort: ``store.py:log_audit`` never raises, so this table gets
    **no** tenant FK — an audit append must not be rejected because a tenant
    row is missing. ``student_id`` stores the local id going forward (the
    legacy scoped id is split by the P4 migration); ``tenant_id`` was
    already a real (derived) column in SQLite.
    """

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("idx_audit_student", "student_id", "created_at"),
        Index("idx_audit_action", "action", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    student_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    tenant_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str] = mapped_column(Text, nullable=False, server_default="ok")
    details_json: Mapped[dict[str, Any]] = mapped_column(
        JSONDoc, nullable=False, server_default=text("'{}'")
    )


class ConsumedAttestation(LiveBase):
    """Single-use ledger for proctor attestations (``consumed_attestations``,
    T-69). A proctor attestation is otherwise a bearer credential valid for
    its whole TTL window (6h) and redeemable any number of times in that
    window; consuming its jti on first successful write closes that replay
    window. No tenant FK, mirroring ``AuditLogEntry`` — consumption must not
    be rejected because a tenant row is missing for this student.
    """

    __tablename__ = "consumed_attestations"

    jti: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    exam: Mapped[str | None] = mapped_column(Text, nullable=True)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# ── QR phone-park (proctoring deterrence) ─────────────────────────────────────
#
# PRIVACY CONTRACT (docs/STUDENT_DISCLOSURE.md) — these two tables are the
# whole persistent footprint of the phone-park feature, and they are
# deliberately anaemic. They store NO IP address, NO user-agent, NO location,
# NO device fingerprint, and NO roster identifier: not a student_id, not an
# email, not a tenant-scoped id. The only student-supplied datum is
# ``ParkBeat.student_hint``, free text the student types on their own phone
# (initials, a nickname) purely so a proctor can tell one tile from another.
# That is why neither table carries the (tenant_id, student_id) composite the
# rest of this schema uses — there is no student row to key against, and the
# tenancy shim is bypassed entirely. Rows are purged after 24h.
#
# The feature is deterrence and signal, never proof: a beacon that stops
# beating is a prompt for a human to look, not evidence of anything.


class ParkSession(LiveBase):
    """One QR phone-park session per exam sitting (``park_sessions``).

    A professor opens a session at exam start; the returned ``park_token`` is
    baked into a QR code that students scan. The token is the capability —
    holding it is what lets an (anonymous, unauthenticated) phone beat against
    the session, so it is a ``secrets.token_urlsafe`` value, not a guessable id.

    ``tenant_id`` records the opening staff principal's institution and is the
    only thing that scopes reads: a professor may only see sessions their own
    tenant opened. It is emphatically NOT a per-student identifier.

    TTL (6h from ``created_at``) is applied at the repository boundary rather
    than stored, so the retention policy lives in exactly one place.
    """

    __tablename__ = "park_sessions"
    __table_args__ = (Index("idx_park_sessions_created", "created_at"),)

    exam_session_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    park_token: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ParkBeat(LiveBase):
    """One parked phone's heartbeat row (``park_beats``).

    Keyed ``(park_token, student_hint)`` — a natural composite key, since a
    phone identifies itself by nothing more than the token it scanned and the
    hint its owner typed. There is no id column and no FK to
    ``park_sessions``: a rotated or purged token's orphans are removed
    explicitly by ``park_open``/``park_delete``/``park_purge`` (the same
    "no invented FKs" posture the rest of this module takes), and adding one
    would make SQLite and Postgres disagree, since the store runs with FK
    enforcement off.

    ``transitions_json`` is an append-only list of ``{"state", "at"}`` objects
    recording only *changes* of state — a 10s heartbeat that keeps reporting
    the same state appends nothing, so the list stays bounded by how often the
    phone actually left and returned to the parked page.
    """

    __tablename__ = "park_beats"

    park_token: Mapped[str] = mapped_column(Text, primary_key=True)
    student_hint: Mapped[str] = mapped_column(Text, primary_key=True)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    transitions_json: Mapped[list[Any]] = mapped_column(
        JSONDoc, nullable=False, server_default=text("'[]'")
    )


class StudentPastPaper(LiveBase):
    """A past paper a student shared from their Collections account
    (``student_past_papers``, 2026-10 alpha).

    It waits here for the teacher: nothing reaches the student's baseline
    until a teacher approves it, and it is never scored on upload.
    ``student_id`` is the full scoped id verbatim (like ``users.user_id``);
    ``baseline_source`` is ``independent`` or ``split`` (a section of a longer
    paper, with ``parent_title`` naming that paper) so calibration can keep
    split-derived baselines apart. ``status``: pending | approved | declined |
    held (the drift gate kept an approved paper out). No tenant FK, mirroring
    ``ConsumedAttestation``.
    """

    __tablename__ = "student_past_papers"
    __table_args__ = (Index("idx_student_past_papers_student", "tenant_id", "student_id"),)

    paper_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    baseline_source: Mapped[str] = mapped_column(Text, nullable=False, server_default="independent")
    parent_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(Text, nullable=True)


class BluebookJoinLink(LiveBase):
    """A forwardable course sign-up link (``bluebook_join_links``, 2026-10).

    Anyone with the link can create their own student account and join the
    course. Only the sha256 of the token is stored (``original/join_links.py``
    derives the token from ``link_id`` with an HMAC keyed by SECRET_KEY, so
    the teacher can copy the same link again). One unvoided row per course;
    turning the link off or replacing it sets ``voided_at``.
    """

    __tablename__ = "bluebook_join_links"
    __table_args__ = (Index("idx_bluebook_join_links_course", "course_id"),)

    link_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("tenants.tenant_id"), nullable=False)
    course_id: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BluebookExamDraft(LiveBase):
    """A student's unsealed exam draft kept on the server
    (``bluebook_exam_drafts``, 2026-10) so a sitting can resume from any
    browser. One row per (exam, student); visible only to that student,
    never to staff; deleted when the exam is sealed and with the student's
    data on withdrawal. Never scored, never part of a baseline.
    ``answers`` is a JSON list of strings. No tenant FK, mirroring
    ``StudentPastPaper``.
    """

    __tablename__ = "bluebook_exam_drafts"

    exam_id: Mapped[str] = mapped_column(Text, primary_key=True)
    student_key: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    answers: Mapped[str] = mapped_column(Text, nullable=False, server_default="[]")
    client_saved_at: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserLastLocation(LiveBase):
    """Where a signed-in account last was in Collections
    (``user_last_location``, 2026-10), so signing in on another device
    resumes there. One row per account (teacher or student); readable only
    by that account; checked against current access when read back; deleted
    with the student's data on withdrawal. Holds no text and no link token.
    """

    __tablename__ = "user_last_location"

    account_key: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    screen: Mapped[str] = mapped_column(Text, nullable=False)
    entity_kind: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    entity_id: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    tab: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    scroll_fraction: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    scroll_anchor: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserDisplayPrefs(LiveBase):
    """The text font and size an account chose in Settings
    (``user_display_prefs``, 2026-11). One row per account; display only,
    never applied to submitted text or anything measured; deleted with the
    student's data on withdrawal.
    """

    __tablename__ = "user_display_prefs"

    account_key: Mapped[str] = mapped_column(Text, primary_key=True)
    font: Mapped[str] = mapped_column(Text, nullable=False, server_default="serif")
    size: Mapped[str] = mapped_column(Text, nullable=False, server_default="default")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RuleDProfile(LiveBase):
    """Rule D's derived statistics for one approved past paper (``rule_d_profiles``,
    2026-11): character n-gram and topic-masked profiles, the paper's feature vector and
    300-word piece vectors, and punctuation rates. No text. Keyed by the full scoped
    student id plus the SHA-256 of the paper's text; deleted with the student and when the
    approval is withdrawn.
    """

    __tablename__ = "rule_d_profiles"

    profile_key: Mapped[str] = mapped_column(Text, primary_key=True)
    student_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    tenant_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TeacherVerdict(LiveBase):
    """A teacher's own call on one analysis (``teacher_verdicts``, 2026-12): "Looks
    fine" or "Have a conversation" from Writing State, and, after a conversation, what
    the teacher found. One row per analysis (scoped student id + submission id); a
    change of mind overwrites it. Holds the tool's reading as the server logged it, so
    the row can be used as labelled data, but no paper text and no free-text note.
    Never shown to students and never read by scoring. Deleted with the student.
    """

    __tablename__ = "teacher_verdicts"

    verdict_key: Mapped[str] = mapped_column(Text, primary_key=True)
    student_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    tenant_id: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    submission_id: Mapped[str] = mapped_column(Text, nullable=False)
    choice: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    shown_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_deviation: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_papers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    collections_submission: Mapped[str | None] = mapped_column(Text, nullable=True)
    teacher_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BluebookMarkedPaper(LiveBase):
    """A teacher's hand-marked pages for one paper (``bluebook_marked_papers``,
    2026-12): a PDF holding that student's own pages and nobody else's
    (``original/marking_pdf.py``). One row per submission; uploading again
    replaces it. Students read it only after results are released. Never read
    by scoring. Deleted with the student.
    """

    __tablename__ = "bluebook_marked_papers"

    submission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    exam_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    tenant_id: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    student_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    pdf: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    uploaded_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BluebookPhonePark(LiveBase):
    """A student's own parked phone for one collection
    (``bluebook_phone_parks``, 2026-10). Only for collections where the
    teacher switched phone parking on. One row per (exam, student): when the
    phone was parked (scanned from the student's own briefing QR code), the
    phone page's last reported state and time, and any proctor override for
    a missing phone (who, when, an optional note). No device details. Deleted
    with the student's data on withdrawal.
    """

    __tablename__ = "bluebook_phone_parks"

    exam_id: Mapped[str] = mapped_column(Text, primary_key=True)
    student_key: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    parked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    override_by: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    override_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    override_note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")


#: Every live model in store-DDL order, for tests and the P3 repository.
LIVE_MODELS = [
    StudentProfile,
    StudentName,
    SubmissionManifest,
    Correction,
    CalibrationRun,
    TunedThresholds,
    FidelityScore,
    AiLikelihoodScore,
    FusedScore,
    Tenant,
    StaffUser,
    BluebookExam,
    BluebookSubmission,
    BluebookSession,
    BluebookCourse,
    BluebookEnrollment,
    BluebookInvite,
    AuditLogEntry,
    ConsumedAttestation,
    FormationPathway,
    BaselineRequest,
    ParkSession,
    ParkBeat,
    StudentPastPaper,
    BluebookExamDraft,
    UserLastLocation,
    UserDisplayPrefs,
    RuleDProfile,
    TeacherVerdict,
    BluebookMarkedPaper,
    BluebookPhonePark,
    BluebookJoinLink,
    BluebookCourseJoin,
    BluebookJoinRequest,
]
