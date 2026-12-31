"""
tests/test_db_models.py — WS-6 P2 live-schema SQLAlchemy model validation.

Covers the acceptance points from docs/implementation/WS-6-postgres-convergence.md
Phase P2 that are checkable without a live Postgres:

- ``LiveBase.metadata.create_all`` builds every live table on SQLite.
- Per-model round-trip of a representative row (including JSON documents,
  raw bytes, datetimes, floats, booleans).
- Tenancy-as-constraint: composite (tenant_id, student_id) uniqueness and
  the tenant FK actually enforce at the database level.
- The v1 model imports are untouched (``original.cli.delete_student`` — the
  documented manual FERPA-deletion CLI — still depends on this ORM layer).

These models are not wired into any live path yet (P3 does that); the tests
exercise the schema itself.
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pytest
from sqlalchemy import create_engine, event, insert, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from original.constants import FEATURE_DIM
from original.db.models.live import (
    LIVE_MODELS,
    AiLikelihoodScore,
    AuditLogEntry,
    BaselineRequest,
    BluebookCourse,
    BluebookEnrollment,
    BluebookExam,
    BluebookInvite,
    BluebookJoinLink,
    BluebookSession,
    BluebookSubmission,
    CalibrationRun,
    ConsumedAttestation,
    Correction,
    FidelityScore,
    FormationPathway,
    FusedScore,
    LiveBase,
    ParkBeat,
    ParkSession,
    StaffUser,
    StudentName,
    StudentPastPaper,
    BluebookExamDraft,
    UserDisplayPrefs,
    RuleDProfile,
    TeacherVerdict,
    BluebookMarkedPaper,
    UserLastLocation,
    BluebookPhonePark,
    BluebookCourseJoin,
    BluebookJoinRequest,
    StudentProfile,
    SubmissionManifest,
    Tenant,
    TunedThresholds,
)

EXPECTED_TABLES = {
    "student_profiles",
    "student_names",
    "submission_manifests",
    "corrections",
    "calibration_runs",
    "tuned_thresholds_v2",
    "fidelity_scores",
    "ai_likelihood_scores",
    "fused_scores",
    "tenants",
    "users",
    "bluebook_exams",
    "bluebook_submissions",
    "bluebook_sessions",
    "bluebook_courses",
    "bluebook_enrollments",  # self-serve course roster (2026-09)
    "bluebook_invites",  # self-serve set-password links (2026-09)
    "audit_log",
    "consumed_attestations",  # T-69 proctor-attestation single-use ledger
    "formation_pathways",
    "baseline_requests",
    # T8 phone-park — authored against this schema, not ported from SQLite.
    "park_sessions",
    "park_beats",
    "student_past_papers",  # student-shared past papers awaiting approval (2026-10)
    "bluebook_exam_drafts",  # a student's unsealed exam draft, for resume (2026-10)
    "user_last_location",  # where each account last was, for cross-device resume (2026-10)
    "user_display_prefs",  # each account's chosen text font and size (2026-11)
    "rule_d_profiles",  # rule D statistics per approved past paper (2026-11)
    "teacher_verdicts",  # a teacher's own call on one analysis (2026-12)
    "bluebook_marked_papers",  # a teacher's hand-marked pages for one paper (2026-12)
    "bluebook_phone_parks",  # a student's own parked phone per collection (2026-10)
    "bluebook_join_links",  # forwardable course sign-up links (2026-10)
    "bluebook_course_joins",  # a course's class code and its settings (2026-10)
    "bluebook_join_requests",  # a student waiting for approval to join a course (2026-10)
}

TENANT_ID = "seminary-dallas"
NOW = datetime(2026, 7, 8, 12, 0, 0, tzinfo=UTC)


def _wall(dt: datetime) -> datetime:
    """Naive wall-clock time — SQLite's DATETIME drops the UTC offset on
    storage (Postgres timestamptz keeps it; the P3 repository returns ISO
    strings either way)."""
    return dt.replace(tzinfo=None)


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://")

    # SQLite enforces FKs only with the pragma on (mirrors what Postgres
    # gives us for free — the point of the tenancy upgrade).
    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _rec):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    LiveBase.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session(engine):
    with Session(engine) as s:
        s.add(Tenant(tenant_id=TENANT_ID, name="Seminary of Dallas", created_at=NOW))
        s.commit()
        yield s


# ── Schema shape ──────────────────────────────────────────────────────────────


def test_create_all_builds_every_live_table(engine):
    assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES
    assert len(LIVE_MODELS) == len(EXPECTED_TABLES)


def test_v1_imports_still_work():
    # v1 and live models share the process but must stay on separate metadata.
    # v1 stays because original.cli.delete_student (the documented manual
    # FERPA-deletion CLI) still depends on it — see db/models/__init__.py.
    from original.db.base import Base as V1Base
    from original.db.models import Institution, User
    from original.db.models import LiveBase as ReExported

    assert User.__tablename__ == "users"  # v1 users on v1 Base…
    assert "users" in V1Base.metadata.tables
    assert "users" in ReExported.metadata.tables  # …live users on LiveBase
    assert V1Base.metadata is not ReExported.metadata
    assert Institution.__tablename__ == "institutions"


# ── Representative-row round-trips ────────────────────────────────────────────

# The serialized StudentState document shape written by store.py:_serialize.
PROFILE_DOC = {
    "student_id": "marcus",
    "samples": [
        {
            "text": "In the beginning was the Word...",
            "vector": [0.5] * FEATURE_DIM,
            "provenance": "proctored",
            "auth_weight": 1.0,
            "assignment": "Essay 1",
            "submitted_at": "2026-07-01T09:00:00+00:00",
            "genre": "theological_reflection",
            "topic_centroid": None,
            "context_manifest": None,
        }
    ],
    "baseline_kappa": 0.42,
    "kappa_log": [0.42],
    "consecutive_drift_count": 0,
}

RHO = np.eye(FEATURE_DIM, dtype=np.float64) / FEATURE_DIM

REPRESENTATIVE_ROWS = {
    Tenant: dict(
        tenant_id="grace-college",
        name="Grace College",
        environment="pilot",
        created_at=NOW,
        meta_json={"contact": "provost@grace.edu", "seats": 120},
    ),
    StaffUser: dict(
        user_id="u-001",
        email="prof@seminary.edu",
        password_hash="pbkdf2:sha256$260000$abc$def",
        role="professor",
        tenant_id=TENANT_ID,
        name="Dr. Whitfield",
        created_at=NOW,
    ),
    StudentProfile: dict(
        tenant_id=TENANT_ID,
        student_id="marcus",
        data=PROFILE_DOC,
        rho_bytes=RHO.tobytes(),
    ),
    StudentName: dict(
        tenant_id=TENANT_ID,
        student_id="marcus",
        display_name="Marcus Whitfield",
        updated_at=NOW,
    ),
    SubmissionManifest: dict(
        submission_id="sub-001",
        tenant_id=TENANT_ID,
        student_id="marcus",
        created_at=NOW,
        manifest_json={"genre": "exegesis", "directives": ["relax_lexical"]},
        divergence_score=0.31,
        action="no_action",
    ),
    FidelityScore: dict(
        submission_id="sub-001",
        tenant_id=TENANT_ID,
        student_id="marcus",
        fidelity=0.937,
        is_authentic=True,
        created_at=NOW,
    ),
    AiLikelihoodScore: dict(
        submission_id="sub-001",
        tenant_id=TENANT_ID,
        student_id="marcus",
        probability=0.12,
        band="low",
        model_version="v0.3.1",
        created_at=NOW,
    ),
    FusedScore: dict(
        submission_id="sub-001",
        tenant_id=TENANT_ID,
        student_id="marcus",
        fused_log_odds=0.42,
        probability=0.6,
        band="consistent",
        channels_json='{"compression": -0.1}',
        model_version="v1",
        created_at=NOW,
        baseline_samples=3,
        reference_profiles=8,
    ),
    Correction: dict(
        submission_id="sub-001",
        tenant_id=TENANT_ID,
        student_id="marcus",
        original_verdict="anomalous",
        original_action="monitor",
        original_divergence_score=0.61,
        corrected_verdict="authentic",
        corrected_action="no_action",
        is_correct=False,
        reviewer="prof@seminary.edu",
        notes="Student wrote under exam stress.",
        created_at=NOW,
    ),
    CalibrationRun: dict(
        run_label="july-tuning",
        dataset_label="pilot-corpus-v2",
        started_at=NOW,
        completed_at=NOW,
        status="completed",
        auc=0.91,
        n_essays_scored=250,
        n_authors=48,
        config_json={"folds": 5},
        report_json={"roc": [[0.0, 0.0], [1.0, 1.0]]},
        error=None,
    ),
    TunedThresholds: dict(
        created_at=NOW,
        source="calibration",
        source_run_id=1,
        no_action=0.35,
        monitor=0.55,
        escalate=0.75,
        verdict_authentic_below=0.4,
        verdict_anomalous_at_or_above=0.7,
        notes="Applied from run july-tuning",
        provenance_json={"run_id": 1, "operator": "prof@seminary.edu"},
    ),
    BluebookCourse: dict(
        course_id="c-001",
        tenant_id=TENANT_ID,
        code="TH501",
        name="Systematic Theology I",
        term="Fall 2026",
        status="ACTIVE",
        created_at=NOW,
    ),
    BluebookExam: dict(
        exam_id="e-001",
        tenant_id=TENANT_ID,
        title="Midterm: Christology",
        course="TH501",
        duration=90,
        min_words=400,
        max_words=1200,
        prompt="Discuss the hypostatic union.",
        conditions_json={"lockdown": True, "spellcheck": False},
        status="PUBLISHED",
        created_at=NOW,
    ),
    BluebookSubmission: dict(
        submission_id="bb-001",
        exam_id="e-001",
        tenant_id=TENANT_ID,
        student_id="marcus",
        candidate="Marcus Whitfield",
        exam_title="Midterm: Christology",
        course="TH501",
        word_count=845,
        time_min=74,
        stylometric=92,
        ai_score=8,
        status="SUBMITTED",
        created_at=NOW,
    ),
    BluebookSession: dict(
        exam_id="e-001",
        student_key="marcus",
        tenant_id=TENANT_ID,
        started_at=NOW,
        deadline_at=NOW,
    ),
    # Self-serve (2026-09): student_id is the full scoped id, the same string
    # as that student's users.user_id.
    BluebookEnrollment: dict(
        course_id="c-001",
        student_id=f"{TENANT_ID}:marcus",
        tenant_id=TENANT_ID,
        created_at=NOW,
    ),
    BluebookInvite: dict(
        invite_id="inv-001",
        tenant_id=TENANT_ID,
        user_id=f"{TENANT_ID}:marcus",
        course_id="c-001",
        token_hash="b" * 64,
        created_by="prof-001",
        created_at=NOW,
        expires_at=NOW,
        redeemed_at=None,
        voided_at=None,
    ),
    BluebookJoinLink: dict(
        link_id="jl-001",
        tenant_id=TENANT_ID,
        course_id="c-001",
        token_hash="c" * 64,
        created_by="prof-001",
        created_at=NOW,
        voided_at=None,
    ),
    FormationPathway: dict(
        tenant_id=TENANT_ID,
        student_id="marcus",
        submission_id="sub-001",
        status="open",
        current_step=1,
        reason="divergent submission",
        created_at=NOW,
        updated_at=NOW,
    ),
    BaselineRequest: dict(
        external_request_id="req-001",
        tenant_id=TENANT_ID,
        student_id="marcus",
        status="pending",
        requested_at=1783891200.5,  # Unix epoch seconds (REAL in SQLite) — not ISO
        data_json={"external_request_id": "req-001", "prompt": "Introduce yourself."},
    ),
    AuditLogEntry: dict(
        created_at=NOW,
        action="baseline_add",
        student_id="marcus",
        tenant_id=TENANT_ID,
        actor="prof@seminary.edu",
        result="ok",
        details_json={"submission_id": "sub-001", "provenance": "proctored"},
    ),
    # T-69: student_id stores the full "tenant:local" scoped string verbatim
    # (like BluebookSubmission below), not split into tenant_id/local_id.
    ConsumedAttestation: dict(
        jti="a" * 64,
        tenant_id=TENANT_ID,
        exam="Midterm A",
        student_id=f"{TENANT_ID}:marcus",
        used_at=NOW,
    ),
    # T8 phone-park. Note what is NOT here: no student_id, no email, no IP,
    # no user-agent — `student_hint` is free text the student typed on their
    # own phone, and it is the only student-supplied value either table holds.
    ParkSession: dict(
        exam_session_id="ST501-final-2026",
        tenant_id=TENANT_ID,
        park_token="not-a-secret-test-park-token",
        created_at=NOW,
    ),
    ParkBeat: dict(
        park_token="not-a-secret-test-park-token",
        student_hint="M.R.",
        state="parked",
        first_seen_at=NOW,
        last_seen_at=NOW,
        transitions_json=[{"state": "parked", "at": "2026-07-08T12:00:00.000000+00:00"}],
    ),
    StudentPastPaper: dict(
        paper_id="p" * 16,
        tenant_id=TENANT_ID,
        student_id=f"{TENANT_ID}:marcus",
        title="An old essay",
        text="Writing the student shared for review.",
        word_count=6,
        filename="essay.docx",
        baseline_source="split",
        parent_title="A longer paper",
        status="pending",
        created_at=NOW,
    ),
    BluebookExamDraft: dict(
        exam_id="e" * 16,
        student_key=f"{TENANT_ID}:marcus",
        tenant_id=TENANT_ID,
        content="Unsealed words.",
        answers='["Unsealed words."]',
        client_saved_at=1792589233313,
        updated_at=NOW,
    ),
    UserLastLocation: dict(
        account_key=f"{TENANT_ID}:marcus",
        tenant_id=TENANT_ID,
        role="student",
        screen="student-submission",
        entity_kind="submission",
        entity_id="s" * 16,
        tab="",
        scroll_fraction=0.42,
        scroll_anchor="",
        updated_at=NOW,
    ),
    UserDisplayPrefs: dict(
        account_key=f"{TENANT_ID}:marcus",
        font="readable",
        size="large",
        updated_at=NOW,
    ),
    RuleDProfile: dict(
        profile_key=f"{TENANT_ID}:marcus|" + "a" * 64,
        student_id=f"{TENANT_ID}:marcus",
        tenant_id=TENANT_ID,
        text_sha256="a" * 64,
        data="{}",
        created_at=NOW,
    ),
    TeacherVerdict: dict(
        verdict_key=f"{TENANT_ID}:marcus|sub-1",
        student_id=f"{TENANT_ID}:marcus",
        tenant_id=TENANT_ID,
        submission_id="sub-1",
        choice="conversation",
        outcome="own_work",
        shown_action="schedule_conversation",
        tool_action="schedule_conversation",
        tool_deviation=0.71,
        baseline_papers=3,
        collections_submission=None,
        teacher_id="prof-1",
        created_at=NOW,
        updated_at=NOW,
    ),
    BluebookMarkedPaper: dict(
        submission_id="sub-1",
        exam_id="exam-1",
        tenant_id=TENANT_ID,
        student_id=f"{TENANT_ID}:marcus",
        page_count=2,
        size_bytes=4,
        pdf=b"%PDF",
        uploaded_by="prof-1",
        created_at=NOW,
    ),
    BluebookPhonePark: dict(
        exam_id="exam-1",
        student_key=f"{TENANT_ID}:marcus",
        tenant_id=TENANT_ID,
        state="parked",
        parked_at=NOW,
        last_seen_at=NOW,
        override_by="",
        override_at=None,
        override_note="",
    ),
    BluebookCourseJoin: dict(
        course_id="c" * 16,
        tenant_id=TENANT_ID,
        code="K7QW3X",
        enabled=True,
        allowed_domain="school.edu",
        require_approval=False,
        updated_at=NOW,
    ),
    BluebookJoinRequest: dict(
        course_id="c" * 16,
        student_id=f"{TENANT_ID}:marcus",
        tenant_id=TENANT_ID,
        created_at=NOW,
    ),
}


@pytest.mark.parametrize("model", LIVE_MODELS, ids=lambda m: m.__tablename__)
def test_round_trip_representative_row(session, model):
    kwargs = REPRESENTATIVE_ROWS[model]
    session.add(model(**kwargs))
    session.commit()
    session.expunge_all()  # force a real re-read from the database

    # Select the inserted row by its PK columns where the test supplied them
    # (the session fixture pre-seeds one Tenant row).
    stmt = select(model)
    for col in inspect(model).primary_key:
        if col.name in kwargs:
            stmt = stmt.where(col == kwargs[col.name])
    row = session.execute(stmt).scalar_one()
    for field, expected in kwargs.items():
        got = getattr(row, field)
        if isinstance(expected, datetime):
            assert _wall(got if got.tzinfo is None else got) == _wall(expected), field
        else:
            assert got == expected, field


def test_profile_bytes_and_json_round_trip_exactly(session):
    """The highest-stakes round-trip: numpy bytes and the profile document."""
    session.add(StudentProfile(**REPRESENTATIVE_ROWS[StudentProfile]))
    session.commit()
    session.expunge_all()

    row = session.execute(select(StudentProfile)).scalar_one()
    # Byte-exact ρ round-trip (LargeBinary → BYTEA on Postgres).
    assert row.rho_bytes == RHO.tobytes()
    rho_back = np.frombuffer(row.rho_bytes, dtype=np.float64).reshape(FEATURE_DIM, FEATURE_DIM)
    np.testing.assert_array_equal(rho_back, RHO)
    # JSON document round-trips structurally intact, vector length preserved.
    assert row.data == PROFILE_DOC
    assert len(row.data["samples"][0]["vector"]) == FEATURE_DIM


# ── Tenancy as a constraint ───────────────────────────────────────────────────


def test_composite_uniqueness_rejects_duplicate_student_in_tenant(session):
    session.add(StudentProfile(tenant_id=TENANT_ID, student_id="marcus", data={"v": 1}))
    session.commit()
    with pytest.raises(IntegrityError):
        # Core insert so the duplicate hits the DB constraint, not the
        # session identity map.
        session.execute(
            insert(StudentProfile).values(tenant_id=TENANT_ID, student_id="marcus", data={"v": 2})
        )
    session.rollback()


def test_same_local_id_allowed_across_tenants(session):
    """The whole point of (tenant_id, student_id): 'marcus' at two schools
    are different students, without any string-prefix convention."""
    session.add(Tenant(tenant_id="other-college", name="Other College", created_at=NOW))
    # No relationship()s are mapped (faithful port), so flush the tenant
    # before the profiles that FK it.
    session.flush()
    session.add(StudentProfile(tenant_id=TENANT_ID, student_id="marcus", data={"v": 1}))
    session.add(StudentProfile(tenant_id="other-college", student_id="marcus", data={"v": 2}))
    session.commit()

    rows = session.execute(select(StudentProfile)).scalars().all()
    assert {(r.tenant_id, r.student_id) for r in rows} == {
        (TENANT_ID, "marcus"),
        ("other-college", "marcus"),
    }


def test_tenant_fk_rejects_unknown_tenant(session):
    with pytest.raises(IntegrityError):
        session.execute(
            insert(StudentProfile).values(tenant_id="no-such-tenant", student_id="ghost", data={})
        )
    session.rollback()


def test_audit_log_has_no_tenant_fk(session):
    """Audit appends are best-effort (store.log_audit never raises) — an
    unknown tenant must NOT be rejected here."""
    session.add(
        AuditLogEntry(
            created_at=NOW,
            action="tenant_register",
            tenant_id="not-registered-yet",
            details_json={},
        )
    )
    session.commit()
    assert session.execute(select(AuditLogEntry)).scalar_one().result == "ok"


def test_server_defaults_match_store_ddl(session):
    """Defaults ported from store.py DDL apply at the database level."""
    session.execute(insert(Tenant).values(tenant_id="t-min", name="Minimal", created_at=NOW))
    session.execute(
        insert(BluebookExam).values(
            exam_id="e-min", tenant_id="t-min", title="Minimal", created_at=NOW
        )
    )
    session.commit()
    session.expunge_all()

    tenant = session.get(Tenant, "t-min")
    assert tenant.environment == "demo"
    assert tenant.meta_json == {}
    exam = session.get(BluebookExam, "e-min")
    assert exam.status == "DRAFT"
    assert exam.conditions_json == {}
