"""
postgres_repository.py — PostgresRepository (WS-6 P3, ADR-002 action item 4).

Split out of repository.py deliberately, not for size. requirements-demo.txt
and requirements-pilot.txt explicitly exclude sqlalchemy/psycopg2/alembic
("demo uses SQLite via store.py, no ORM") to keep the demo/pilot dependency
set light. PostgresRepository imports sqlalchemy at module level; if it
lived in repository.py, that import would run whenever anything imports
``original.repository`` -- which api.py does unconditionally, in every
environment, including plain SQLite demo/pilot runs. Keeping it in its own
module lets repository.py's ``PostgresRepository`` re-export
(``__getattr__``, PEP 562) defer the sqlalchemy import until something
actually asks for the class -- which today is only tests and
tools that explicitly opt into a Postgres backend, never api.py's own
import graph. get_repository() never constructs a PostgresRepository (see
its own docstring) — this module's sqlalchemy import is therefore reachable
today only via an explicit ``from original.repository import
PostgresRepository`` or ``original.postgres_repository`` import, not via the
demo/pilot server's normal startup path.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .constants import FEATURE_DIM, GENRE_UNKNOWN
from .core.logging import get_logger
from .db.models.live import (
    AiLikelihoodScore,
    AuditLogEntry,
    BaselineRequest,
    BluebookCourse,
    BluebookCourseJoin,
    BluebookEnrollment,
    BluebookExam,
    BluebookExamDraft,
    BluebookInvite,
    BluebookJoinLink,
    BluebookJoinRequest,
    BluebookMarkedPaper,
    BluebookPhonePark,
    BluebookSession,
    BluebookSubmission,
    CalibrationRun,
    ConsumedAttestation,
    Correction,
    FidelityScore,
    FormationPathway,
    FusedScore,
    ParkBeat,
    ParkSession,
    RuleDProfile,
    StaffUser,
    StudentName,
    StudentPastPaper,
    StudentProfile,
    SubmissionManifest,
    TeacherVerdict,
    Tenant,
    TunedThresholds,
    UserDisplayPrefs,
    UserLastLocation,
)
from .db.postgres_session import session_scope
from .db.tenancy_shim import _LEGACY_FLAT_TENANT, join_scoped_id, split_scoped_id
from .quantum.state import BaselineSample, StudentState

# The phone-park timestamp format, transition cap, and genre-prior cold-start
# floors are defined once, in the SQLite store, and imported here so the two
# backends cannot drift apart on any of them. genre_stats_from_groups carries
# both genre-prior floors and the leave-one-out exclusion, so neither backend
# can apply them differently. store.py carries no sqlalchemy
# import, so this costs nothing.
from .store import (
    PARK_MAX_TRANSITIONS,
    StudentRemovedError,
    _extra_unmeasured_from_doc,
    _extra_vector_rules_from_doc,
    _extra_vectors_doc,
    _extra_vectors_from_doc,
    _part_overrides_doc,
    _refuse_measurement_view,
    _vector_rules_doc,
    genre_stats_from_groups,
    park_iso_utc,
    park_utc,
)

log = get_logger(__name__)


_DEFAULT_PRODUCTS = ["original", "bluebook"]


def _products_list(value) -> list[str]:
    """Mirror of store._parse_products: empty or malformed means both."""
    if not isinstance(value, list) or not value:
        return list(_DEFAULT_PRODUCTS)
    return [str(p) for p in value]


def _iso_or_none(value) -> str | None:
    return value.isoformat() if value is not None else None


def _dt_or_none(value) -> datetime | None:
    """ISO string (as the routers pass it) or datetime -> aware datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


class PostgresRepository:
    """
    Repository backed by the v1 Postgres/SQLAlchemy models — the pilot /
    production implementation (ADR-002 action item 4).

    Skeleton: the v1 models do not yet cover any of these aggregates. Each
    method raises until its model + query land, so the convergence work is
    explicit and discoverable rather than silently absent.

    When implemented, ``get_repository()`` selects this for
    ``environment in {"pilot", "production"}`` — the single switch point.
    """

    _NOT_READY = (
        "PostgresRepository.{op} is not implemented yet. Extend the v1 "
        "SQLAlchemy models to cover this, then wire it here (see ADR-002)."
    )

    def __init__(self):
        # Mirrors store.py's module-level _GENRE_STATS_CACHE, but scoped to
        # this instance rather than the process: get_repository() caches a
        # single PostgresRepository singleton in production (so this behaves
        # identically to a process-global cache there), while each test in
        # test_repository_contract.py gets its own fresh instance/cache —
        # avoiding cross-test leakage a module-level dict would risk.
        # A genre of None is the genre-agnostic cohort pool (get_cohort_stats)
        # — its own key in the same cache, mirroring store._GENRE_STATS_CACHE.
        self._genre_stats_cache: dict[tuple[str | None, str | None], list[tuple[str, list]]] = {}

    def _todo(self, op: str):
        raise NotImplementedError(self._NOT_READY.format(op=op))

    @staticmethod
    def _ensure_tenant_exists(session, tenant_id: str, environment: str = "demo") -> None:
        """Idempotently insert a placeholder tenants row if absent.

        Several tables carry an FK to tenants (student_profiles,
        student_names, users, submission_manifests, ...). SQLite ran with FK
        enforcement off, so a write could reference a tenant_id that was
        never explicitly registered (the demo sandbox, the tenancy shim's
        legacy-flat sentinel, or simply out-of-order calls). Rather than
        rejecting those writes, seed a minimal row so the FK's referential
        promise holds without changing existing callers' behavior. A real
        ``put_tenant()`` call still overwrites name/environment/meta later.
        """
        stmt = (
            pg_insert(Tenant)
            .values(
                tenant_id=tenant_id,
                name=tenant_id,
                environment=environment,
                created_at=datetime.now(UTC),
                meta_json={},
            )
            .on_conflict_do_nothing(index_elements=["tenant_id"])
        )
        session.execute(stmt)

    # ── Student state ────────────────────────────────────────────────────
    @staticmethod
    def _state_to_doc(state: StudentState) -> dict:
        """Mirrors store.py's _serialize — a dict, not a JSON string,
        since StudentProfile.data is already a JSON/JSONB column."""
        _refuse_measurement_view(state)
        return {
            "student_id": state.student_id,
            "samples": [
                {
                    "text": s.text,
                    "vector": s.vector.tolist(),
                    "provenance": s.provenance,
                    "auth_weight": s.auth_weight,
                    "assignment": s.assignment,
                    "submitted_at": s.submitted_at,
                    "word_count": s.word_count,
                    "genre": s.genre,
                    "topic_centroid": (
                        s.topic_centroid.tolist() if s.topic_centroid is not None else None
                    ),
                    "context_manifest": s.context_manifest,
                    # Tier 17 readiness (additive) — mirrors store.py's
                    # _serialize; None for legacy/non-keystroke samples.
                    "keystroke_data": s.keystroke_data,
                    # ADR-010 macro-only composition timing (additive) —
                    # mirrors store.py's _serialize; None for legacy/
                    # summary-less samples.
                    "composition_summary": s.composition_summary,
                    # Versioned measurements — mirrors store.py's _serialize.
                    **_extra_vectors_doc(s),
                    **_vector_rules_doc(s),
                    # A teacher's choice of parts: mirrors store.py's _serialize.
                    **_part_overrides_doc(s),
                }
                for s in state.samples
            ],
            "baseline_kappa": state.baseline_kappa,
            "kappa_log": state.kappa_log,
            "consecutive_drift_count": state._consecutive_drift_count,
        }

    @staticmethod
    def _doc_to_state(doc: dict) -> StudentState:
        """Mirrors store.py's _deserialize, including the legacy-dimension
        padding fallback."""
        state = StudentState(
            student_id=doc["student_id"],
            baseline_kappa=doc.get("baseline_kappa"),
            kappa_log=doc.get("kappa_log", []),
        )
        state._consecutive_drift_count = int(doc.get("consecutive_drift_count", 0))
        for s in doc.get("samples", []):
            v = np.array(s["vector"], dtype=np.float64)
            if v.shape[0] != FEATURE_DIM:
                log.warning(
                    "Baseline vector for student %s has dimension %d; expected %d. "
                    "Padding missing dimensions with 0.5.",
                    doc["student_id"],
                    v.shape[0],
                    FEATURE_DIM,
                )
                padded = np.full(FEATURE_DIM, 0.5, dtype=np.float64)
                n = min(v.shape[0], FEATURE_DIM)
                padded[:n] = v[:n]
                v = padded
            topic_centroid_raw = s.get("topic_centroid")
            topic_centroid = (
                np.array(topic_centroid_raw, dtype=np.float64)
                if topic_centroid_raw is not None
                else None
            )
            state.samples.append(
                BaselineSample(
                    text=s["text"],
                    vector=v,
                    provenance=s["provenance"],
                    auth_weight=s["auth_weight"],
                    assignment=s.get("assignment", ""),
                    submitted_at=s.get("submitted_at", ""),
                    word_count=s.get("word_count"),
                    genre=s.get("genre"),
                    topic_centroid=topic_centroid,
                    context_manifest=s.get("context_manifest"),
                    # Tier 17 readiness (additive) — mirrors store.py's
                    # _deserialize; None for legacy/non-keystroke samples.
                    keystroke_data=s.get("keystroke_data"),
                    # ADR-010 macro-only composition timing (additive) —
                    # mirrors store.py's _deserialize; None for legacy/
                    # summary-less samples.
                    composition_summary=s.get("composition_summary"),
                    extra_vectors=_extra_vectors_from_doc(s, doc["student_id"]),
                    extra_vector_rules=_extra_vector_rules_from_doc(s),
                    extra_unmeasured=_extra_unmeasured_from_doc(s),
                    part_overrides=s.get("part_overrides") or None,
                    vector_rules=s.get("vector_rules") or None,
                )
            )
        return state

    def get(self, student_id):
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                row = session.get(StudentProfile, (tenant_id, local_id))
                return self._doc_to_state(row.data) if row else None
        except Exception:
            log.exception("get failed for %s", student_id)
            raise  # mirror store.py's get(): a lookup failure must surface, not be
            # mistaken for "student doesn't exist" -- session.get() already
            # returns None for a genuinely missing row above, with no exception
            # involved, so nothing legitimate is being swallowed here.

    def get_or_create(self, student_id):
        """SqliteRepository's get_or_create() inserts a fresh StudentState
        straight into the same in-memory dict get() reads from — a
        follow-up get() in the same process sees it immediately, with
        nothing persisted to SQLite until an explicit put(). Postgres has
        no shared cache across calls, so to honor that same "a follow-up
        get() sees the empty state" contract, an unknown id is persisted
        here immediately (an empty-samples row), not just returned."""
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                row = session.get(StudentProfile, (tenant_id, local_id))
                if row is not None:
                    return self._doc_to_state(row.data)
                self._ensure_tenant_exists(session, tenant_id)
                state = StudentState(student_id=student_id)
                stmt = (
                    pg_insert(StudentProfile)
                    .values(
                        tenant_id=tenant_id, student_id=local_id, data=self._state_to_doc(state)
                    )
                    .on_conflict_do_nothing(index_elements=["tenant_id", "student_id"])
                )
                session.execute(stmt)
                return state
        except Exception:
            log.exception("get_or_create failed for %s", student_id)
            raise  # mirror store.py's _persist: a lookup/write failure must surface,
            # not be mistaken for "this is a brand-new student" -- the "no row
            # found yet, create one" path above already returns without ever
            # raising, so nothing legitimate is being swallowed here.

    def put(self, state):
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(state.student_id)
                self._ensure_tenant_exists(session, tenant_id)
                doc = self._state_to_doc(state)
                stmt = (
                    pg_insert(StudentProfile)
                    .values(tenant_id=tenant_id, student_id=local_id, data=doc)
                    .on_conflict_do_update(
                        index_elements=["tenant_id", "student_id"], set_={"data": doc}
                    )
                )
                session.execute(stmt)
            # Bust the genre-stats cache — a new sample may shift the
            # cross-student genre distribution get_genre_stats() aggregates.
            self._genre_stats_cache.clear()
        except Exception:
            log.exception("put failed for %s", state.student_id)
            raise  # mirror store.py's _persist: a write failure must surface, not vanish

    def update_state(self, student_id, change):
        """One locked read-change-write; the contract is ``store.update_state``'s.
        ``SELECT ... FOR UPDATE`` holds this student's row until the commit, so a
        second change waits and then sees the first, and an erasure waits too."""
        tenant_id, local_id = split_scoped_id(student_id)
        try:
            with session_scope() as session:
                here = (
                    StudentProfile.tenant_id == tenant_id,
                    StudentProfile.student_id == local_id,
                )
                doc = session.execute(
                    select(StudentProfile.data).where(*here).with_for_update()
                ).scalar_one_or_none()
                if doc is None:
                    raise StudentRemovedError("this student has no record")
                state = self._doc_to_state(doc)
                if change(state) is False:
                    session.rollback()
                    return state
                session.execute(
                    update(StudentProfile).where(*here).values(data=self._state_to_doc(state))
                )
        except SQLAlchemyError as e:
            log.error("changing a student record failed: %s", type(e).__name__)
            raise
        self._genre_stats_cache.clear()
        return state

    def list_ids(self):
        try:
            with session_scope() as session:
                rows = session.execute(
                    select(StudentProfile.tenant_id, StudentProfile.student_id)
                ).all()
                return [join_scoped_id(t, s) for t, s in rows]
        except Exception:
            log.exception("list_ids failed")
            return []

    def all_states(self, tenant_id: str | None = None):
        try:
            with session_scope() as session:
                stmt = select(StudentProfile)
                if tenant_id is not None:
                    stmt = stmt.where(StudentProfile.tenant_id == tenant_id)
                rows = session.execute(stmt).scalars().all()
                return [self._doc_to_state(row.data) for row in rows]
        except Exception:
            log.exception("all_states failed")
            return []

    def count(self):
        try:
            with session_scope() as session:
                return session.execute(
                    select(func.count()).select_from(StudentProfile)
                ).scalar_one()
        except Exception:
            log.exception("count failed")
            return 0

    def clear(self):
        # store.clear() only empties SqliteRepository's in-memory cache and
        # never touches SQLite itself. Postgres has no such cache — every
        # call already reads the persisted rows directly — so there is
        # nothing to clear; a no-op preserves the identical observable
        # contract (persisted data survives clear() on both backends).
        pass

    @staticmethod
    def _has_bluebook_footprint(session, student_id):
        # Every Bluebook table keys on the full scoped id verbatim (see the
        # purge below). Staff login rows never count: role-filtered.
        probes = (
            select(BluebookSubmission.submission_id).where(
                BluebookSubmission.student_id == student_id
            ),
            select(BluebookSession.student_key).where(BluebookSession.student_key == student_id),
            select(BluebookExamDraft.student_key).where(
                BluebookExamDraft.student_key == student_id
            ),
            select(UserLastLocation.account_key).where(UserLastLocation.account_key == student_id),
            select(UserDisplayPrefs.account_key).where(UserDisplayPrefs.account_key == student_id),
            select(BluebookPhonePark.student_key).where(
                BluebookPhonePark.student_key == student_id
            ),
            select(BluebookEnrollment.student_id).where(
                BluebookEnrollment.student_id == student_id
            ),
            select(BluebookInvite.user_id).where(BluebookInvite.user_id == student_id),
            select(BluebookJoinRequest.student_id).where(
                BluebookJoinRequest.student_id == student_id
            ),
            select(StaffUser.user_id).where(
                StaffUser.user_id == student_id, StaffUser.role == "student"
            ),
        )
        return any(session.execute(q.limit(1)).first() is not None for q in probes)

    def delete_student(self, student_id):
        # Every student-scoped table (per db/models/live.py's module
        # docstring) stores the LOCAL id in its own student_id column, with
        # tenant_id alongside as a separate FK column — NOT the full
        # "tenant:local" scoped string. Two different tenants can share the
        # same local id, so every match here filters on BOTH columns; a
        # local-id-only match would silently touch the wrong tenant's rows.
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                profile = session.get(StudentProfile, (tenant_id, local_id))
                # A Bluebook-only workspace never creates a profile, so its
                # students are found by their Bluebook rows instead — see
                # store.delete_student's docstring for why audit rows alone
                # do not count.
                if profile is None and not self._has_bluebook_footprint(session, student_id):
                    return False
                sub_ids = [
                    row[0]
                    for row in session.execute(
                        select(SubmissionManifest.submission_id).where(
                            SubmissionManifest.tenant_id == tenant_id,
                            SubmissionManifest.student_id == local_id,
                        )
                    ).all()
                ]
                if profile is not None:
                    session.delete(profile)
                session.execute(
                    FidelityScore.__table__.delete().where(
                        FidelityScore.tenant_id == tenant_id,
                        FidelityScore.student_id == local_id,
                    )
                )
                session.execute(
                    AiLikelihoodScore.__table__.delete().where(
                        AiLikelihoodScore.tenant_id == tenant_id,
                        AiLikelihoodScore.student_id == local_id,
                    )
                )
                session.execute(
                    FusedScore.__table__.delete().where(
                        FusedScore.tenant_id == tenant_id,
                        FusedScore.student_id == local_id,
                    )
                )
                session.execute(
                    SubmissionManifest.__table__.delete().where(
                        SubmissionManifest.tenant_id == tenant_id,
                        SubmissionManifest.student_id == local_id,
                    )
                )
                session.execute(
                    Correction.__table__.delete().where(
                        Correction.tenant_id == tenant_id,
                        Correction.student_id == local_id,
                    )
                )
                if sub_ids:
                    session.execute(
                        Correction.__table__.delete().where(Correction.submission_id.in_(sub_ids))
                    )
                name_row = session.get(StudentName, (tenant_id, local_id))
                if name_row is not None:
                    session.delete(name_row)
                # C1, 2026-09 fix pass: four more student-scoped tables that
                # the original erasure pass missed. bluebook_submissions
                # carries the student's display name (candidate) even when
                # student_id itself is set; baseline_requests carries the
                # student's email and an unredeemed magic-link bearer
                # credential in data_json.
                #
                # bluebook_submissions.student_id is the one exception to
                # every other table's split (tenant_id, local_id) storage —
                # put_bluebook_submission stores it verbatim, exactly what
                # the caller passed (see that method's own comment), so this
                # matches on the full scoped student_id alone. Deliberately
                # NOT AND-ed with tenant_id here (unlike every table above):
                # this row's tenant_id comes from _bluebook_tenant(request)
                # at write time, a different derivation than
                # split_scoped_id(student_id) above, so ANDing them could
                # silently skip a genuine match on any future divergence
                # between the two — erasure must never be the one that
                # fails quietly. The full scoped string is already
                # unambiguous on its own.
                session.execute(
                    BluebookSubmission.__table__.delete().where(
                        BluebookSubmission.student_id == student_id,
                    )
                )
                # student_key shares bluebook_submissions' storage
                # convention (see the comment above it): the full scoped
                # student_id verbatim when a real student is bound, or a
                # "cand:"-prefixed label for demo sittings with none — not
                # split_scoped_id's local_id. Matched alone for the same
                # reason as bluebook_submissions above.
                session.execute(
                    BluebookSession.__table__.delete().where(
                        BluebookSession.student_key == student_id,
                    )
                )
                session.execute(
                    FormationPathway.__table__.delete().where(
                        FormationPathway.tenant_id == tenant_id,
                        FormationPathway.student_id == local_id,
                    )
                )
                session.execute(
                    BaselineRequest.__table__.delete().where(
                        BaselineRequest.tenant_id == tenant_id,
                        BaselineRequest.student_id == local_id,
                    )
                )
                # FERPA erasure (mirrors store.delete_student's audit_log
                # purge): audit_log is keyed differently from every other
                # student-scoped table above — it does NOT use the tenancy
                # shim's legacy-flat sentinel, so a colon-less student_id
                # rows there have tenant_id=NULL, not
                # split_scoped_id()'s _LEGACY_FLAT_TENANT. Scope via
                # _audit_scope_criteria (shared with list_audit and
                # student_data_inventory) rather than reusing
                # tenant_id/local_id above, or a legacy-flat student's audit
                # rows would silently survive deletion.
                session.execute(
                    AuditLogEntry.__table__.delete().where(*self._audit_scope_criteria(student_id))
                )
                # T-69: the single-use ledger stores student_id verbatim
                # (the full scoped string) exactly as bluebook_submissions
                # above does, not split_scoped_id's local_id — matched
                # alone for the same reason.
                session.execute(
                    ConsumedAttestation.__table__.delete().where(
                        ConsumedAttestation.student_id == student_id,
                    )
                )
                # Bluebook self-serve (2026-09): roster rows, set-password
                # links, and the student's own login row. All three key on
                # the full scoped id verbatim (a student account's user_id IS
                # the scoped student id), so they match alone like the
                # ledger above. Staff rows are never touched: role-filtered.
                session.execute(
                    BluebookEnrollment.__table__.delete().where(
                        BluebookEnrollment.student_id == student_id,
                    )
                )
                # Past papers the student shared (2026-10): full scoped id
                # verbatim, like the roster rows above.
                session.execute(
                    StudentPastPaper.__table__.delete().where(
                        StudentPastPaper.student_id == student_id,
                    )
                )
                # Unsealed exam drafts kept on the server (2026-10).
                session.execute(
                    BluebookExamDraft.__table__.delete().where(
                        BluebookExamDraft.student_key == student_id,
                    )
                )
                # The student's own parked-phone records (2026-10).
                session.execute(
                    BluebookPhonePark.__table__.delete().where(
                        BluebookPhonePark.student_key == student_id,
                    )
                )
                # Where the student last was in the app (2026-10).
                session.execute(
                    UserLastLocation.__table__.delete().where(
                        UserLastLocation.account_key == student_id,
                    )
                )
                # The student's chosen text font and size (2026-11).
                session.execute(
                    UserDisplayPrefs.__table__.delete().where(
                        UserDisplayPrefs.account_key == student_id,
                    )
                )
                # Requests to join a course still waiting for approval (2026-10).
                session.execute(
                    BluebookJoinRequest.__table__.delete().where(
                        BluebookJoinRequest.student_id == student_id,
                    )
                )
                # Rule D profiles of the student's approved papers (2026-11).
                session.execute(
                    RuleDProfile.__table__.delete().where(
                        RuleDProfile.student_id == student_id,
                    )
                )
                # Teachers' calls on the student's analyses (2026-12).
                session.execute(
                    TeacherVerdict.__table__.delete().where(
                        TeacherVerdict.student_id == student_id,
                    )
                )
                # Hand-marked pages of the student's papers (2026-12).
                session.execute(
                    BluebookMarkedPaper.__table__.delete().where(
                        BluebookMarkedPaper.student_id == student_id,
                    )
                )
                session.execute(
                    BluebookInvite.__table__.delete().where(
                        BluebookInvite.user_id == student_id,
                    )
                )
                session.execute(
                    StaffUser.__table__.delete().where(
                        StaffUser.user_id == student_id,
                        StaffUser.role == "student",
                    )
                )
            # this student's tenant's (tenant, genre) entries may include them
            self._genre_stats_cache.clear()
            # C2, 2026-08 fix pass: see store.delete_student's matching
            # comment — original.fusion.peers._cache holds each student's
            # full raw baseline text in-process, keyed by the scoped
            # student_id exactly as passed in here. Guarded via sys.modules
            # since the fusion package is optional.
            _fusion_peers = sys.modules.get("original.fusion.peers")
            if _fusion_peers is not None:
                _fusion_peers.clear_student(student_id)
            # baseline_requests keeps a process-local in-memory registry
            # hydrated from its own SQLite/Postgres-backed table (which the
            # DELETE above already purged) -- deleting the row alone leaves
            # a stale in-process copy (student email, magic link) resident
            # until restart. Guarded like fusion.peers: the module is always
            # importable here (no optional-dependency reason not to), but
            # the guard keeps this symmetric with the pattern above and
            # avoids a hard import-order dependency.
            _baseline_requests = sys.modules.get("original.baseline_requests")
            if _baseline_requests is not None:
                _baseline_requests.purge_student(student_id)
            return True
        except Exception:
            log.exception("delete_student failed for %s", student_id)
            return False

    def list_ids_for_tenant(self, tenant_id):
        # A real, indexed equality match on the FK column — not a
        # string-prefix scan. This is the point of the migration: tenant
        # isolation becomes a database constraint instead of a naming
        # convention (see db/models/live.py's StudentProfile docstring).
        try:
            with session_scope() as session:
                rows = session.execute(
                    select(StudentProfile.student_id).where(StudentProfile.tenant_id == tenant_id)
                ).all()
                return [join_scoped_id(tenant_id, s) for (s,) in rows]
        except Exception:
            log.exception("list_ids_for_tenant failed for %s", tenant_id)
            return []

    def set_display_name(self, student_id, name):
        name = (name or "").strip()
        if not name:
            return
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                self._ensure_tenant_exists(session, tenant_id)
                stmt = (
                    pg_insert(StudentName)
                    .values(
                        tenant_id=tenant_id,
                        student_id=local_id,
                        display_name=name,
                        updated_at=datetime.now(UTC),
                    )
                    .on_conflict_do_update(
                        index_elements=["tenant_id", "student_id"],
                        set_={"display_name": name, "updated_at": datetime.now(UTC)},
                    )
                )
                session.execute(stmt)
        except Exception:
            log.exception("set_display_name failed for %s", student_id)

    def get_display_name(self, student_id):
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                row = session.get(StudentName, (tenant_id, local_id))
                return row.display_name if row and row.display_name else ""
        except Exception:
            return ""

    @staticmethod
    def _status_for(sample_count: int, action: str | None) -> str:
        if sample_count <= 0:
            return "no_baseline"
        if action in ("escalate", "schedule_conversation"):
            return "needs_review"
        if action == "monitor":
            return "monitor"
        return "clear"

    def roster_for_tenant(self, tenant_id):
        try:
            with session_scope() as session:
                profile_rows = session.execute(
                    select(StudentProfile.student_id, StudentProfile.data).where(
                        StudentProfile.tenant_id == tenant_id
                    )
                ).all()
                name_rows = session.execute(
                    select(StudentName.student_id, StudentName.display_name).where(
                        StudentName.tenant_id == tenant_id
                    )
                ).all()
                names = {local: dn for local, dn in name_rows if dn}
                # ASC so the last write per student wins → most recent action.
                action_rows = session.execute(
                    select(SubmissionManifest.student_id, SubmissionManifest.action)
                    .where(SubmissionManifest.tenant_id == tenant_id)
                    .order_by(SubmissionManifest.created_at.asc())
                ).all()
                # Keyed by LOCAL id — SubmissionManifest.student_id is local
                # per db/models/live.py's module docstring, not the full
                # "tenant:local" string.
                latest_action: dict[str, str] = {}
                for local_sid, action in action_rows:
                    if action:
                        latest_action[local_sid] = action

                roster = []
                for local_id, data in sorted(profile_rows, key=lambda r: r[0]):
                    samples = data.get("samples", [])
                    sample_count = len(samples)
                    authenticated_count = sum(1 for s in samples if (s.get("auth_weight") or 0) > 0)
                    roster.append(
                        {
                            "id": join_scoped_id(tenant_id, local_id),
                            "name": names.get(local_id) or f"Student {local_id[:6]}",
                            "has_name": bool(names.get(local_id)),
                            "sample_count": sample_count,
                            "authenticated_count": authenticated_count,
                            "status": self._status_for(sample_count, latest_action.get(local_id)),
                        }
                    )
                return roster
        except Exception:
            log.exception("roster_for_tenant failed for %s", tenant_id)
            return []

    @staticmethod
    def _bluebook_student_ids_for_tenant(tenant_id):
        # Mirrors store._bluebook_student_ids_for_tenant: student logins plus
        # every scoped id with a Bluebook row here, never a staff id or an
        # id outside this tenant's prefix (a demo walk-in's "cand:" label).
        prefix = f"{tenant_id}:"
        with session_scope() as session:
            users = session.execute(
                select(StaffUser.user_id, StaffUser.role).where(StaffUser.tenant_id == tenant_id)
            ).all()
            staff = {uid for uid, role in users if role != "student"}
            ids = {uid for uid, role in users if role == "student"}
            for col, tenant_col in (
                (BluebookEnrollment.student_id, BluebookEnrollment.tenant_id),
                (BluebookSubmission.student_id, BluebookSubmission.tenant_id),
                (BluebookSession.student_key, BluebookSession.tenant_id),
            ):
                rows = session.execute(select(col).where(tenant_col == tenant_id).distinct())
                ids.update(sid for (sid,) in rows if sid and sid.startswith(prefix))
        return sorted(ids - staff)

    def delete_tenant_students(self, tenant_id):
        ids_to_delete = self.list_ids_for_tenant(tenant_id)
        profiled = set(ids_to_delete)
        ids_to_delete += [
            sid for sid in self._bluebook_student_ids_for_tenant(tenant_id) if sid not in profiled
        ]
        deleted, failed = 0, []
        for sid in ids_to_delete:
            if self.delete_student(sid):
                deleted += 1
            else:
                failed.append(sid)
        self.log_audit(
            action="bulk_delete",
            tenant_id=tenant_id,
            result="ok" if not failed else "partial",
            details={"deleted_count": deleted, "failed_count": len(failed)},
        )
        return {"deleted_count": deleted, "failed_ids": failed}

    def student_data_inventory(self, student_id):
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                profile = session.get(StudentProfile, (tenant_id, local_id))
                if profile is None:
                    return None

                # Every student-scoped table stores the LOCAL id + a
                # separate tenant_id column (db/models/live.py's module
                # docstring) — filter on both, not the full scoped string.
                fidelity_count = session.execute(
                    select(func.count()).where(
                        FidelityScore.tenant_id == tenant_id, FidelityScore.student_id == local_id
                    )
                ).scalar_one()
                manifest_rows = session.execute(
                    select(
                        func.count(),
                        func.min(SubmissionManifest.created_at),
                        func.max(SubmissionManifest.created_at),
                        SubmissionManifest.action,
                    )
                    .where(
                        SubmissionManifest.tenant_id == tenant_id,
                        SubmissionManifest.student_id == local_id,
                    )
                    .group_by(SubmissionManifest.action)
                ).all()
                correction_count = session.execute(
                    select(func.count()).where(
                        Correction.tenant_id == tenant_id, Correction.student_id == local_id
                    )
                ).scalar_one()
                # audit_log's tenant_id is genuinely NULL for a colon-less
                # student_id (unlike every other table here, which uses the
                # general shim's "__legacy_flat__" sentinel) -- scope via
                # _audit_scope_criteria, shared with delete_student and
                # list_audit.
                audit_count_stmt = select(func.count(AuditLogEntry.id)).where(
                    *self._audit_scope_criteria(student_id)
                )
                audit_count = session.execute(audit_count_stmt).scalar_one()
                ai_likelihood_count = session.execute(
                    select(func.count()).where(
                        AiLikelihoodScore.tenant_id == tenant_id,
                        AiLikelihoodScore.student_id == local_id,
                    )
                ).scalar_one()
                fused_count = session.execute(
                    select(func.count()).where(
                        FusedScore.tenant_id == tenant_id,
                        FusedScore.student_id == local_id,
                    )
                ).scalar_one()
                rule_d_count = session.execute(
                    select(func.count()).where(RuleDProfile.student_id == student_id)
                ).scalar_one()
                verdict_count = session.execute(
                    select(func.count()).where(TeacherVerdict.student_id == student_id)
                ).scalar_one()
                marked_count = session.execute(
                    select(func.count()).where(BluebookMarkedPaper.student_id == student_id)
                ).scalar_one()
                name_row = session.get(StudentName, (tenant_id, local_id))
                # Captured as plain values before the session closes below —
                # ORM attribute access on a detached instance raises.
                profile_data = profile.data
                has_display_name = bool(name_row and name_row.display_name)

            manifests_by_action: dict = {}
            for count, earliest, latest, action in manifest_rows:
                key = action or "unknown"
                manifests_by_action[key] = {
                    "count": count,
                    "earliest": earliest.isoformat() if earliest else None,
                    "latest": latest.isoformat() if latest else None,
                }

            samples = profile_data.get("samples", [])
            submitted_ats = [s.get("submitted_at") for s in samples if s.get("submitted_at")]
            state = self._doc_to_state(profile_data)
            return {
                "student_id": student_id,
                "data_categories": {
                    "baseline_samples": {
                        "count": len(samples),
                        "provenances": list({s.get("provenance") for s in samples}),
                        "earliest": min(submitted_ats, default=None),
                        "latest": max(submitted_ats, default=None),
                    },
                    "fidelity_scores": {"count": int(fidelity_count)},
                    "submission_manifests": {
                        "total": sum(v["count"] for v in manifests_by_action.values()),
                        "by_action": manifests_by_action,
                    },
                    "instructor_corrections": {"count": int(correction_count)},
                    "audit_log_entries": {"count": int(audit_count)},
                    "ai_likelihood_scores": {"count": int(ai_likelihood_count)},
                    "fused_scores": {"count": int(fused_count)},
                    "rule_d_profiles": {"count": int(rule_d_count)},
                    "teacher_verdicts": {"count": int(verdict_count)},
                    "marked_papers": {"count": int(marked_count)},
                    "display_name": {"on_file": has_display_name},
                },
                "effective_sample_weight": state.effective_sample_count,
                "generated_at": datetime.now(UTC).isoformat(),
            }
        except Exception:
            log.exception("student_data_inventory failed for %s", student_id)
            return None

    # ── Manifests ─────────────────────────────────────────────────────────
    @staticmethod
    def _parse_iso_or_now(s: str | None):
        if s:
            try:
                return datetime.fromisoformat(s.replace("Z", "+00:00"))
            except ValueError:
                pass
        return datetime.now(UTC)

    def put_manifest(self, submission_id, student_id, manifest, divergence_score=None, action=None):
        try:
            if hasattr(manifest, "to_json"):
                manifest_doc = json.loads(manifest.to_json())
                created_at = getattr(manifest, "created_at", "") or ""
            elif isinstance(manifest, dict):
                manifest_doc = manifest
                created_at = manifest.get("created_at", "") or ""
            else:
                log.warning("put_manifest: unsupported manifest type %r", type(manifest))
                return
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                self._ensure_tenant_exists(session, tenant_id)
                stmt = (
                    pg_insert(SubmissionManifest)
                    .values(
                        submission_id=submission_id,
                        tenant_id=tenant_id,
                        student_id=local_id,
                        created_at=self._parse_iso_or_now(created_at),
                        manifest_json=manifest_doc,
                        divergence_score=divergence_score,
                        action=action,
                    )
                    .on_conflict_do_update(
                        index_elements=["submission_id"],
                        set_={
                            "tenant_id": tenant_id,
                            "student_id": local_id,
                            "created_at": self._parse_iso_or_now(created_at),
                            "manifest_json": manifest_doc,
                            "divergence_score": divergence_score,
                            "action": action,
                        },
                    )
                )
                session.execute(stmt)
        except Exception as e:
            log.warning("put_manifest failed for %s: %s", submission_id, e)

    def get_manifest(self, submission_id):
        try:
            with session_scope() as session:
                row = session.get(SubmissionManifest, submission_id)
                if row is None:
                    return None
                return {
                    "submission_id": submission_id,
                    "student_id": join_scoped_id(row.tenant_id, row.student_id),
                    "created_at": row.created_at.isoformat(),
                    "manifest": row.manifest_json,
                    "divergence_score": row.divergence_score,
                    "action": row.action,
                }
        except Exception:
            return None

    def list_manifests(
        self,
        student_id=None,
        action=None,
        flag=None,
        since=None,
        until=None,
        limit=100,
        offset=0,
        tenant_id=None,
    ):
        try:
            with session_scope() as session:
                stmt = select(SubmissionManifest)
                if student_id is not None:
                    scoped_tenant_id, local_id = split_scoped_id(student_id)
                    stmt = stmt.where(
                        SubmissionManifest.tenant_id == scoped_tenant_id,
                        SubmissionManifest.student_id == local_id,
                    )
                if action is not None:
                    stmt = stmt.where(SubmissionManifest.action == action)
                if tenant_id is not None:
                    stmt = stmt.where(SubmissionManifest.tenant_id == tenant_id)
                if since is not None:
                    stmt = stmt.where(
                        SubmissionManifest.created_at >= self._parse_iso_or_now(since)
                    )
                if until is not None:
                    stmt = stmt.where(
                        SubmissionManifest.created_at <= self._parse_iso_or_now(until)
                    )
                if flag is not None:
                    # JSONB containment check on the flags array — no LIKE
                    # substring match needed (and so no wildcard-escaping
                    # concern at all, unlike the SQLite implementation).
                    stmt = stmt.where(
                        SubmissionManifest.manifest_json["flags"].as_string().contains(flag)
                    )
                total = session.execute(
                    select(func.count()).select_from(stmt.subquery())
                ).scalar_one()
                rows = (
                    session.execute(
                        stmt.order_by(SubmissionManifest.created_at.desc())
                        .limit(limit)
                        .offset(offset)
                    )
                    .scalars()
                    .all()
                )

                # Built inside the session: ORM attribute access after the
                # `with` block closes raises DetachedInstanceError.
                items = []
                for row in rows:
                    m = row.manifest_json or {}
                    items.append(
                        {
                            "submission_id": row.submission_id,
                            "student_id": join_scoped_id(row.tenant_id, row.student_id),
                            "created_at": row.created_at.isoformat(),
                            "divergence_score": row.divergence_score,
                            "action": row.action,
                            "flags": list(m.get("flags") or []),
                            "anchor_tiers": list(m.get("anchor_tiers") or []),
                            "length_regime": m.get("length_regime") or "unknown",
                        }
                    )
                return {"total": int(total), "limit": limit, "offset": offset, "items": items}
        except Exception as e:
            log.warning("list_manifests failed: %s", e)
            return {"total": 0, "limit": limit, "offset": offset, "items": []}

    def manifest_stats(self, since=None, until=None):
        by_action: dict[str, int] = {}
        by_flag: dict[str, int] = {}
        by_length_regime: dict[str, int] = {}
        divergence_sum, divergence_n, total = 0.0, 0, 0
        try:
            with session_scope() as session:
                stmt = select(
                    SubmissionManifest.action,
                    SubmissionManifest.manifest_json,
                    SubmissionManifest.divergence_score,
                )
                if since is not None:
                    stmt = stmt.where(
                        SubmissionManifest.created_at >= self._parse_iso_or_now(since)
                    )
                if until is not None:
                    stmt = stmt.where(
                        SubmissionManifest.created_at <= self._parse_iso_or_now(until)
                    )
                for action, manifest_json, divergence_score in session.execute(stmt):
                    total += 1
                    by_action[action or "unknown"] = by_action.get(action or "unknown", 0) + 1
                    m = manifest_json or {}
                    for f in m.get("flags") or []:
                        by_flag[f] = by_flag.get(f, 0) + 1
                    regime = m.get("length_regime") or "unknown"
                    by_length_regime[regime] = by_length_regime.get(regime, 0) + 1
                    if divergence_score is not None:
                        divergence_sum += float(divergence_score)
                        divergence_n += 1
        except Exception as e:
            log.warning("manifest_stats failed: %s", e)

        return {
            "total": total,
            "by_action": by_action,
            "by_flag": by_flag,
            "by_length_regime": by_length_regime,
            "mean_divergence": round(divergence_sum / divergence_n, 4) if divergence_n else None,
            "since": since,
            "until": until,
        }

    def submission_student_id(self, submission_id):
        m = self.get_manifest(submission_id)
        if m is not None and m.get("student_id"):
            return str(m["student_id"])
        try:
            with session_scope() as session:
                # JSONB key lookup, not a LIKE substring match — immune to
                # the SQLite implementation's need to escape '_'/'%'
                # wildcards, since there's no pattern matching involved.
                row = session.execute(
                    select(AuditLogEntry.tenant_id, AuditLogEntry.student_id)
                    .where(
                        AuditLogEntry.action == "score",
                        AuditLogEntry.details_json["submission_id"].as_string() == submission_id,
                    )
                    .order_by(AuditLogEntry.created_at.desc())
                    .limit(1)
                ).first()
                if row is not None and row[1]:
                    return join_scoped_id(row[0], row[1]) if row[0] else row[1]
        except Exception:
            pass
        return None

    # ── Scores ────────────────────────────────────────────────────────────
    def put_fidelity_score(self, submission_id, student_id, fidelity, is_authentic):
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                self._ensure_tenant_exists(session, tenant_id)
                stmt = (
                    pg_insert(FidelityScore)
                    .values(
                        submission_id=submission_id,
                        tenant_id=tenant_id,
                        student_id=local_id,
                        fidelity=float(fidelity),
                        is_authentic=bool(is_authentic),
                        created_at=datetime.now(UTC),
                    )
                    .on_conflict_do_update(
                        index_elements=["submission_id"],
                        set_={
                            "tenant_id": tenant_id,
                            "student_id": local_id,
                            "fidelity": float(fidelity),
                            "is_authentic": bool(is_authentic),
                            "created_at": datetime.now(UTC),
                        },
                    )
                )
                session.execute(stmt)
        except Exception:
            log.exception("put_fidelity_score failed for %s", submission_id)

    def get_authentic_fidelities(self, student_id, limit=200):
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                rows = session.execute(
                    select(FidelityScore.fidelity)
                    .where(
                        FidelityScore.tenant_id == tenant_id,
                        FidelityScore.student_id == local_id,
                        FidelityScore.is_authentic.is_(True),
                    )
                    .order_by(FidelityScore.created_at.desc())
                    .limit(limit)
                ).all()
                return [float(f) for (f,) in rows]
        except Exception:
            log.exception("get_authentic_fidelities failed for %s", student_id)
            return []

    def update_fidelity_authenticity(self, submission_id, is_authentic):
        try:
            with session_scope() as session:
                session.execute(
                    FidelityScore.__table__.update()
                    .where(FidelityScore.submission_id == submission_id)
                    .values(is_authentic=bool(is_authentic))
                )
        except Exception:
            log.exception("update_fidelity_authenticity failed for submission %s", submission_id)

    def put_ai_likelihood_score(
        self, submission_id, student_id, probability, band, model_version=""
    ):
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                self._ensure_tenant_exists(session, tenant_id)
                stmt = (
                    pg_insert(AiLikelihoodScore)
                    .values(
                        submission_id=submission_id,
                        tenant_id=tenant_id,
                        student_id=local_id,
                        probability=float(probability),
                        band=str(band),
                        model_version=str(model_version),
                        created_at=datetime.now(UTC),
                    )
                    .on_conflict_do_update(
                        index_elements=["submission_id"],
                        set_={
                            "tenant_id": tenant_id,
                            "student_id": local_id,
                            "probability": float(probability),
                            "band": str(band),
                            "model_version": str(model_version),
                            "created_at": datetime.now(UTC),
                        },
                    )
                )
                session.execute(stmt)
        except Exception:
            log.exception("put_ai_likelihood_score failed for %s", submission_id)

    def get_ai_likelihood_scores(self, student_id=None, limit=500):
        try:
            with session_scope() as session:
                stmt = select(AiLikelihoodScore)
                if student_id is not None:
                    tenant_id, local_id = split_scoped_id(student_id)
                    stmt = stmt.where(
                        AiLikelihoodScore.tenant_id == tenant_id,
                        AiLikelihoodScore.student_id == local_id,
                    )
                rows = (
                    session.execute(stmt.order_by(AiLikelihoodScore.created_at.desc()).limit(limit))
                    .scalars()
                    .all()
                )
                return [
                    {
                        "submission_id": row.submission_id,
                        "student_id": join_scoped_id(row.tenant_id, row.student_id),
                        "probability": float(row.probability),
                        "band": row.band,
                        "model_version": row.model_version,
                        "created_at": row.created_at.isoformat(),
                    }
                    for row in rows
                ]
        except Exception:
            log.exception("get_ai_likelihood_scores failed")
            return []

    def put_fused_score(
        self,
        submission_id,
        student_id,
        fused_log_odds,
        probability,
        band,
        channels,
        model_version="",
        baseline_samples=None,
        reference_profiles=None,
    ):
        try:
            channels_json = json.dumps({k: float(v) for k, v in (channels or {}).items()})
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                self._ensure_tenant_exists(session, tenant_id)
                values = {
                    "tenant_id": tenant_id,
                    "student_id": local_id,
                    "fused_log_odds": float(fused_log_odds),
                    "probability": float(probability),
                    "band": str(band),
                    "channels_json": channels_json,
                    "model_version": str(model_version),
                    "created_at": datetime.now(UTC),
                    "baseline_samples": (
                        int(baseline_samples) if baseline_samples is not None else None
                    ),
                    "reference_profiles": (
                        int(reference_profiles) if reference_profiles is not None else None
                    ),
                }
                stmt = (
                    pg_insert(FusedScore)
                    .values(submission_id=submission_id, **values)
                    .on_conflict_do_update(index_elements=["submission_id"], set_=values)
                )
                session.execute(stmt)
        except Exception:
            log.exception("put_fused_score failed for %s", submission_id)

    def get_fused_scores(self, student_id=None, limit=500):
        try:
            with session_scope() as session:
                stmt = select(FusedScore)
                if student_id is not None:
                    tenant_id, local_id = split_scoped_id(student_id)
                    stmt = stmt.where(
                        FusedScore.tenant_id == tenant_id,
                        FusedScore.student_id == local_id,
                    )
                stmt = stmt.order_by(FusedScore.created_at.desc()).limit(int(limit))
                rows = session.execute(stmt).scalars().all()
                out = []
                for row in rows:
                    try:
                        channels = json.loads(row.channels_json)
                        channels = {k: float(v) for k, v in channels.items()}
                    except Exception:
                        channels = {}
                    out.append(
                        {
                            "submission_id": row.submission_id,
                            "student_id": join_scoped_id(row.tenant_id, row.student_id),
                            "fused_log_odds": row.fused_log_odds,
                            "probability": row.probability,
                            "band": row.band,
                            "channels": channels,
                            "model_version": row.model_version,
                            "created_at": row.created_at.isoformat() if row.created_at else "",
                            "baseline_samples": row.baseline_samples,
                            "reference_profiles": row.reference_profiles,
                        }
                    )
                return out
        except Exception:
            log.exception("get_fused_scores failed")
            return []

    def get_genre_stats(self, genre, tenant, exclude_student_id):
        """Tenant-scoped, self-excluding genre prior — see
        store.get_genre_stats's docstring for the full contract.

        Mirrors store.get_genre_stats's GENRE_UNKNOWN guard exactly (added
        Part 1/Task 5 of the persistence branch-coverage sweep — this
        backend was missing it, a real cross-backend divergence caught
        while writing the dual-backend contract test): GENRE_UNKNOWN is the
        v2 resolver's abstention, not a genre. Without this guard,
        _pool_groups(tenant, "unknown") would pool every authenticated
        sample literally tagged genre="unknown" together and hand back a
        prior for that arbitrary mixture under the name of a same-genre
        prior — exactly the "correspondence" dumping-ground failure mode
        the resolver was fixed to avoid. Returning None here means the
        caller falls back to the student-only baseline, same as SQLite.
        """
        if genre == GENRE_UNKNOWN:
            return None
        return genre_stats_from_groups(self._pool_groups(tenant, genre), exclude_student_id)

    def get_cohort_stats(self, tenant, exclude_student_id):
        """Tenant-scoped, self-excluding genre-AGNOSTIC cohort prior — see
        store.get_cohort_stats's docstring for the full contract.

        Same pool scan as get_genre_stats with the genre filter dropped, and
        the same shared genre_stats_from_groups for the floors, the
        leave-one-out exclusion and n_students, so neither the two priors nor
        the two backends can drift apart on any of them.
        """
        return genre_stats_from_groups(self._pool_groups(tenant, None), exclude_student_id)

    def _pool_groups(self, tenant, genre):
        """The authenticated-sample pool for one ``(tenant, genre)``, grouped
        by student and memoised in ``self._genre_stats_cache``.  ``genre=None``
        drops the genre filter (the cohort pool).

        Filters with an indexed equality match on StudentProfile.tenant_id —
        the same "database constraint instead of a naming convention" the FK
        column exists for — rather than pulling every tenant's profile JSON
        and discarding non-matching rows in Python. A None `tenant` (the
        legacy-flat pool) maps to db.tenancy_shim._LEGACY_FLAT_TENANT exactly
        like split_scoped_id does, since that's the sentinel legacy-flat ids
        actually carry on this column (comparing the column to Python `None`
        would translate to SQL `IS NULL`, which no row would ever satisfy).
        """
        key = (tenant, genre)
        groups = self._genre_stats_cache.get(key)
        if groups is not None:
            return groups

        tenant_id_column_value = tenant if tenant is not None else _LEGACY_FLAT_TENANT
        try:
            with session_scope() as session:
                rows = (
                    session.execute(
                        select(StudentProfile.data).where(
                            StudentProfile.tenant_id == tenant_id_column_value
                        )
                    )
                    .scalars()
                    .all()
                )
        except Exception:
            log.exception("genre/cohort pool query failed for genre %s tenant %s", genre, tenant)
            # Deliberately NOT cached: a transient DB error must not pin an
            # empty pool until the next write. Returning [] here makes the
            # caller's floors fail closed (no prior), same as a cold pool.
            return []

        groups = []
        for data in rows:
            # The doc's own student_id is the full scoped id (_state_to_doc
            # writes state.student_id verbatim, and _doc_to_state feeds it
            # straight back into StudentState.student_id), so it matches
            # the value the caller passes as exclude_student_id.
            student_vectors = [
                np.array(sample["vector"], dtype=np.float64)
                for sample in data.get("samples", [])
                if (sample.get("auth_weight") or 0) > 0
                and (genre is None or sample.get("genre") == genre)
            ]
            if student_vectors:
                groups.append((data.get("student_id"), student_vectors))
        self._genre_stats_cache[key] = groups
        return groups

    # ── Corrections ──────────────────────────────────────────────────────
    def put_correction(
        self,
        submission_id,
        is_correct,
        *,
        student_id=None,
        original_verdict=None,
        original_action=None,
        original_divergence_score=None,
        corrected_verdict=None,
        corrected_action=None,
        reviewer=None,
        notes=None,
        created_at=None,
    ):
        try:
            created_at_dt = self._parse_iso_or_now(created_at) if created_at else datetime.now(UTC)
            if (
                original_verdict is None
                or original_action is None
                or original_divergence_score is None
                or student_id is None
            ):
                existing = self.get_manifest(submission_id)
                if existing is not None:
                    student_id = student_id or existing.get("student_id")
                    original_action = original_action or existing.get("action")
                    if original_divergence_score is None:
                        original_divergence_score = existing.get("divergence_score")
            if student_id is None:
                # submission_student_id already covers the same manifest ->
                # audit_log fallback chain store.py's put_correction inlines.
                student_id = self.submission_student_id(submission_id)

            tenant_id, local_id = (None, None)
            if student_id is not None:
                tenant_id, local_id = split_scoped_id(student_id)

            with session_scope() as session:
                if tenant_id is not None:
                    self._ensure_tenant_exists(session, tenant_id)
                row = Correction(
                    submission_id=submission_id,
                    tenant_id=tenant_id,
                    student_id=local_id,
                    original_verdict=original_verdict,
                    original_action=original_action,
                    original_divergence_score=original_divergence_score,
                    corrected_verdict=corrected_verdict,
                    corrected_action=corrected_action,
                    is_correct=bool(is_correct),
                    reviewer=reviewer,
                    notes=notes,
                    created_at=created_at_dt,
                )
                session.add(row)
                session.flush()
                return row.id
        except Exception as e:
            log.warning("put_correction failed for %s: %s", submission_id, e)
            return None

    def list_corrections(
        self,
        submission_id=None,
        student_id=None,
        is_correct=None,
        limit=100,
        offset=0,
        tenant_id=None,
    ):
        try:
            with session_scope() as session:
                stmt = select(Correction)
                if submission_id is not None:
                    stmt = stmt.where(Correction.submission_id == submission_id)
                if student_id is not None:
                    scoped_tenant_id, local_id = split_scoped_id(student_id)
                    stmt = stmt.where(
                        Correction.tenant_id == scoped_tenant_id,
                        Correction.student_id == local_id,
                    )
                if is_correct is not None:
                    stmt = stmt.where(Correction.is_correct == bool(is_correct))
                if tenant_id is not None:
                    stmt = stmt.where(Correction.tenant_id == tenant_id)
                total = session.execute(
                    select(func.count()).select_from(stmt.subquery())
                ).scalar_one()
                rows = (
                    session.execute(
                        stmt.order_by(Correction.created_at.desc()).limit(limit).offset(offset)
                    )
                    .scalars()
                    .all()
                )

                items = []
                for row in rows:
                    items.append(
                        {
                            "id": row.id,
                            "submission_id": row.submission_id,
                            "student_id": (
                                join_scoped_id(row.tenant_id, row.student_id)
                                if row.tenant_id
                                else row.student_id
                            ),
                            "original_verdict": row.original_verdict,
                            "original_action": row.original_action,
                            "original_divergence_score": row.original_divergence_score,
                            "corrected_verdict": row.corrected_verdict,
                            "corrected_action": row.corrected_action,
                            "is_correct": bool(row.is_correct),
                            "reviewer": row.reviewer,
                            "notes": row.notes,
                            "created_at": row.created_at.isoformat(),
                        }
                    )
                return {"total": int(total), "limit": limit, "offset": offset, "items": items}
        except Exception as e:
            log.warning("list_corrections failed: %s", e)
            return {"total": 0, "limit": limit, "offset": offset, "items": []}

    # ── Calibration runs ─────────────────────────────────────────────────
    def start_calibration_run(self, dataset_label, run_label=None, config=None):
        try:
            with session_scope() as session:
                row = CalibrationRun(
                    run_label=run_label,
                    dataset_label=dataset_label,
                    started_at=datetime.now(UTC),
                    status="running",
                    config_json=config or {},
                )
                session.add(row)
                session.flush()
                return row.id
        except Exception as e:
            log.warning("start_calibration_run failed: %s", e)
            return None

    def complete_calibration_run(self, run_id, *, auc, n_essays_scored, n_authors, report):
        try:
            with session_scope() as session:
                # An UPDATE with no matching row still succeeds in SQL terms
                # (0 rows affected, no exception) -- matches
                # SqliteRepository's documented "returns True for an unknown
                # run_id" quirk (test_complete_unknown_run_returns_true_store_quirk).
                session.execute(
                    CalibrationRun.__table__.update()
                    .where(CalibrationRun.id == run_id)
                    .values(
                        status="completed",
                        completed_at=datetime.now(UTC),
                        auc=float(auc),
                        n_essays_scored=int(n_essays_scored),
                        n_authors=int(n_authors),
                        report_json=report,
                    )
                )
                return True
        except Exception as e:
            log.warning("complete_calibration_run %d failed: %s", run_id, e)
            return False

    def fail_calibration_run(self, run_id, error):
        try:
            with session_scope() as session:
                session.execute(
                    CalibrationRun.__table__.update()
                    .where(CalibrationRun.id == run_id)
                    .values(
                        status="failed", completed_at=datetime.now(UTC), error=str(error)[:2000]
                    )
                )
                return True
        except Exception as e:
            log.warning("fail_calibration_run %d failed: %s", run_id, e)
            return False

    def list_calibration_runs(self, status=None, dataset_label=None, limit=50, offset=0):
        try:
            with session_scope() as session:
                stmt = select(CalibrationRun)
                if status is not None:
                    stmt = stmt.where(CalibrationRun.status == status)
                if dataset_label is not None:
                    stmt = stmt.where(CalibrationRun.dataset_label == dataset_label)
                total = session.execute(
                    select(func.count()).select_from(stmt.subquery())
                ).scalar_one()
                rows = (
                    session.execute(
                        stmt.order_by(CalibrationRun.started_at.desc()).limit(limit).offset(offset)
                    )
                    .scalars()
                    .all()
                )
                items = [
                    {
                        "id": row.id,
                        "run_label": row.run_label,
                        "dataset_label": row.dataset_label,
                        "started_at": row.started_at.isoformat(),
                        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
                        "status": row.status,
                        "auc": row.auc,
                        "n_essays_scored": row.n_essays_scored,
                        "n_authors": row.n_authors,
                        "error": row.error,
                    }
                    for row in rows
                ]
                return {"total": int(total), "limit": limit, "offset": offset, "items": items}
        except Exception as e:
            log.warning("list_calibration_runs failed: %s", e)
            return {"total": 0, "limit": limit, "offset": offset, "items": []}

    def get_calibration_run(self, run_id, include_report=True):
        try:
            with session_scope() as session:
                row = session.get(CalibrationRun, run_id)
                if row is None:
                    return None
                out = {
                    "id": row.id,
                    "run_label": row.run_label,
                    "dataset_label": row.dataset_label,
                    "started_at": row.started_at.isoformat(),
                    "completed_at": row.completed_at.isoformat() if row.completed_at else None,
                    "status": row.status,
                    "auc": row.auc,
                    "n_essays_scored": row.n_essays_scored,
                    "n_authors": row.n_authors,
                    "config": row.config_json or {},
                    "error": row.error,
                }
                if include_report:
                    out["report"] = row.report_json or {}
                return out
        except Exception:
            return None

    # ── Tuned thresholds ──────────────────────────────────────────────────
    def put_tuned_thresholds(
        self,
        *,
        no_action,
        monitor,
        escalate,
        source,
        source_run_id=None,
        verdict_authentic_below=None,
        verdict_anomalous_at_or_above=None,
        notes=None,
        provenance=None,
    ):
        try:
            with session_scope() as session:
                row = TunedThresholds(
                    created_at=datetime.now(UTC),
                    source=source,
                    source_run_id=source_run_id,
                    no_action=float(no_action),
                    monitor=float(monitor),
                    escalate=float(escalate),
                    verdict_authentic_below=verdict_authentic_below,
                    verdict_anomalous_at_or_above=verdict_anomalous_at_or_above,
                    notes=notes,
                    provenance_json=provenance or {},
                )
                session.add(row)
                session.flush()
                return row.id
        except Exception as e:
            log.warning("put_tuned_thresholds failed: %s", e)
            return None

    def get_active_tuned_thresholds(self):
        try:
            with session_scope() as session:
                row = (
                    session.execute(
                        select(TunedThresholds).order_by(TunedThresholds.created_at.desc()).limit(1)
                    )
                    .scalars()
                    .first()
                )
                if row is None:
                    return None
                return {
                    "id": row.id,
                    "created_at": row.created_at.isoformat(),
                    "source": row.source,
                    "source_run_id": row.source_run_id,
                    "no_action": row.no_action,
                    "monitor": row.monitor,
                    "escalate": row.escalate,
                    "verdict_authentic_below": row.verdict_authentic_below,
                    "verdict_anomalous_at_or_above": row.verdict_anomalous_at_or_above,
                    "notes": row.notes,
                    "provenance": row.provenance_json or {},
                }
        except Exception:
            return None

    def list_tuned_thresholds(self, limit=50, offset=0):
        try:
            with session_scope() as session:
                total = session.execute(
                    select(func.count()).select_from(TunedThresholds)
                ).scalar_one()
                rows = (
                    session.execute(
                        select(TunedThresholds)
                        .order_by(TunedThresholds.created_at.desc())
                        .limit(limit)
                        .offset(offset)
                    )
                    .scalars()
                    .all()
                )
                items = [
                    {
                        "id": row.id,
                        "created_at": row.created_at.isoformat(),
                        "source": row.source,
                        "source_run_id": row.source_run_id,
                        "no_action": row.no_action,
                        "monitor": row.monitor,
                        "escalate": row.escalate,
                        "verdict_authentic_below": row.verdict_authentic_below,
                        "verdict_anomalous_at_or_above": row.verdict_anomalous_at_or_above,
                        "notes": row.notes,
                    }
                    for row in rows
                ]
                return {"total": int(total), "limit": limit, "offset": offset, "items": items}
        except Exception:
            return {"total": 0, "limit": limit, "offset": offset, "items": []}

    # ── Tenants ───────────────────────────────────────────────────────────
    @staticmethod
    def _tenant_to_dict(row: Tenant) -> dict:
        return {
            "tenant_id": row.tenant_id,
            "name": row.name,
            "environment": row.environment,
            "created_at": row.created_at.isoformat(),
            "meta": row.meta_json or {},
            "products": _products_list(row.products_json),
        }

    def get_tenant(self, tenant_id):
        try:
            with session_scope() as session:
                row = session.get(Tenant, tenant_id)
                return self._tenant_to_dict(row) if row else None
        except Exception:
            log.exception("get_tenant failed for %s", tenant_id)
            return None

    def list_tenants(self, environment=None):
        try:
            with session_scope() as session:
                stmt = select(Tenant)
                if environment:
                    stmt = stmt.where(Tenant.environment == environment)
                rows = session.execute(stmt).scalars().all()
                return [self._tenant_to_dict(r) for r in rows]
        except Exception:
            log.exception("list_tenants failed (environment=%s)", environment)
            return []

    def put_tenant(self, tenant_id, name, environment="demo", meta=None):
        try:
            with session_scope() as session:
                stmt = (
                    pg_insert(Tenant)
                    .values(
                        tenant_id=tenant_id,
                        name=name,
                        environment=environment,
                        created_at=datetime.now(UTC),
                        meta_json=meta or {},
                    )
                    .on_conflict_do_update(
                        index_elements=["tenant_id"],
                        # created_at is intentionally omitted — preserved
                        # from the first insert, matching SqliteRepository's
                        # ON CONFLICT clause.
                        set_={
                            "name": name,
                            "environment": environment,
                            "meta_json": meta or {},
                        },
                    )
                )
                session.execute(stmt)
        except Exception:
            log.exception("put_tenant failed for %s", tenant_id)

    def tenant_stats(self, tenant_id):
        try:
            with session_scope() as session:
                student_count, sample_count = 0, 0
                profile_rows = session.execute(
                    select(StudentProfile.data).where(StudentProfile.tenant_id == tenant_id)
                ).all()
                for (data,) in profile_rows:
                    student_count += 1
                    sample_count += len(data.get("samples", []))

                # A real equality match on the FK column — no LIKE-wildcard
                # escaping needed (unlike SqliteRepository's tenant_stats,
                # which prefix-scans a flat string column). This is the
                # point of the migration: tenant isolation is a database
                # constraint here, not a string convention.
                submission_count, last_active_at = session.execute(
                    select(func.count(), func.max(SubmissionManifest.created_at)).where(
                        SubmissionManifest.tenant_id == tenant_id
                    )
                ).one()
                action_rows = session.execute(
                    select(SubmissionManifest.action, func.count())
                    .where(
                        SubmissionManifest.tenant_id == tenant_id,
                        SubmissionManifest.action.is_not(None),
                    )
                    .group_by(SubmissionManifest.action)
                ).all()
                action_counts = {action: n for action, n in action_rows}
        except Exception:
            log.exception("tenant_stats DB query failed for %s", tenant_id)
            return {
                "tenant_id": tenant_id,
                "student_count": 0,
                "sample_count": 0,
                "submission_count": 0,
                "last_active_at": None,
                "action_counts": {},
            }

        return {
            "tenant_id": tenant_id,
            "student_count": student_count,
            "sample_count": sample_count,
            "submission_count": int(submission_count or 0),
            "last_active_at": last_active_at.isoformat() if last_active_at else None,
            "action_counts": action_counts,
        }

    # ── Users ─────────────────────────────────────────────────────────────
    @staticmethod
    def _user_to_dict(row: StaffUser) -> dict:
        return {
            "user_id": row.user_id,
            "email": row.email,
            "password_hash": row.password_hash,
            "role": row.role,
            "tenant_id": row.tenant_id,
            "name": row.name,
            "created_at": row.created_at.isoformat(),
        }

    def put_user(self, user_id, email, password_hash, role, tenant_id, name=""):
        try:
            with session_scope() as session:
                self._ensure_tenant_exists(session, tenant_id)
                normalized_email = email.strip().lower()
                stmt = (
                    pg_insert(StaffUser)
                    .values(
                        user_id=user_id,
                        email=normalized_email,
                        password_hash=password_hash,
                        role=role,
                        tenant_id=tenant_id,
                        name=name,
                        created_at=datetime.now(UTC),
                    )
                    .on_conflict_do_update(
                        index_elements=["user_id"],
                        set_={
                            "email": normalized_email,
                            "password_hash": password_hash,
                            "role": role,
                            "tenant_id": tenant_id,
                            "name": name,
                        },
                    )
                )
                session.execute(stmt)
        except Exception:
            log.exception("put_user failed for %s", email)

    def get_user_by_email(self, email):
        try:
            with session_scope() as session:
                normalized_email = email.strip().lower()
                stmt = select(StaffUser).where(StaffUser.email == normalized_email)
                row = session.execute(stmt).scalar_one_or_none()
                return self._user_to_dict(row) if row else None
        except Exception:
            log.exception("get_user_by_email failed for %s", email)
            return None

    # ── Bluebook ──────────────────────────────────────────────────────────
    @staticmethod
    def _bluebook_exam_to_dict(row: BluebookExam) -> dict:
        return {
            "id": row.exam_id,
            "tenant_id": row.tenant_id,
            "title": row.title,
            "course": row.course,
            "duration": row.duration,
            "minWords": row.min_words,
            "maxWords": row.max_words,
            "prompt": row.prompt,
            "conditions": row.conditions_json or {},
            "status": row.status,
            "submissions": 0,
            "created_at": row.created_at.isoformat(),
            "course_id": row.course_id,
            "opens_at": _iso_or_none(row.opens_at),
            "closes_at": _iso_or_none(row.closes_at),
            "questions": row.questions_json or [],
            "results_released_at": _iso_or_none(row.results_released_at),
        }

    def put_bluebook_exam(self, rec):
        try:
            with session_scope() as session:
                self._ensure_tenant_exists(session, rec["tenant_id"])
                values = {
                    "title": rec["title"],
                    "course": rec.get("course", ""),
                    "duration": rec.get("duration"),
                    "min_words": rec.get("minWords"),
                    "max_words": rec.get("maxWords"),
                    "prompt": rec.get("prompt", ""),
                    "conditions_json": rec.get("conditions") or {},
                    "status": rec.get("status", "DRAFT"),
                    "course_id": rec.get("course_id"),
                    "opens_at": _dt_or_none(rec.get("opens_at")),
                    "closes_at": _dt_or_none(rec.get("closes_at")),
                    "questions_json": rec.get("questions") or [],
                    "results_released_at": _dt_or_none(rec.get("results_released_at")),
                }
                stmt = (
                    pg_insert(BluebookExam)
                    .values(
                        exam_id=rec["id"],
                        tenant_id=rec["tenant_id"],
                        created_at=datetime.now(UTC),
                        **values,
                    )
                    .on_conflict_do_update(index_elements=["exam_id"], set_=values)
                )
                session.execute(stmt)
        except Exception as e:
            log.error("put_bluebook_exam failed for %s: %s", rec.get("id"), e)
            raise

    def get_bluebook_exam(self, exam_id):
        try:
            with session_scope() as session:
                row = session.get(BluebookExam, exam_id)
                return self._bluebook_exam_to_dict(row) if row else None
        except Exception:
            log.exception("get_bluebook_exam failed for %s", exam_id)
            return None

    def list_bluebook_exams(self, tenant_id):
        try:
            with session_scope() as session:
                stmt = select(BluebookExam)
                if tenant_id is not None:
                    stmt = stmt.where(BluebookExam.tenant_id == tenant_id)
                rows = (
                    session.execute(stmt.order_by(BluebookExam.created_at.desc())).scalars().all()
                )
                return [self._bluebook_exam_to_dict(r) for r in rows]
        except Exception:
            log.exception("list_bluebook_exams failed for %s", tenant_id)
            return []

    @staticmethod
    def _bluebook_sub_to_dict(row: BluebookSubmission) -> dict:
        # student_id is stored verbatim (see put_bluebook_submission) -- return
        # the raw column value directly, mirroring store.py's _bluebook_sub_to_dict
        # (`sid = row[3] or ""`). Do NOT reconstruct via join_scoped_id: the
        # caller's student_id is not necessarily "tenant:local" (an anonymous
        # Bluebook sitting supplies a colon-less id -- routers/bluebook.py:
        # 207-209), and joining it against the submission's own tenant_id would
        # silently prepend a scope the caller never asked for.
        scoped_sid = row.student_id or ""
        # Mirror store.py's idiom exactly: strip a tenant prefix if present,
        # then take the first 6 characters of the local part. scoped_sid is
        # verbatim (see the comment above), so a colon-scoped student_id
        # (e.g. "sem:alice123") must have its prefix stripped before
        # truncating, or candidateId leaks tenant-prefix characters instead
        # of the student-identifying ones ("sem:al" instead of "alice1").
        candidate_id = (
            scoped_sid.split(":")[-1][:6] if ":" in scoped_sid else (scoped_sid[:6] or "—")
        )
        return {
            "id": row.submission_id,
            "exam_id": row.exam_id,
            "tenant_id": row.tenant_id,
            "student_id": scoped_sid,
            "student": row.candidate or "Candidate",
            "candidateId": candidate_id,
            "candidate": row.candidate,
            "exam": row.exam_title or "",
            "course": row.course or "",
            "words": row.word_count or 0,
            "timeMin": row.time_min or 0,
            "stylometric": row.stylometric,
            "aiScore": row.ai_score,
            "status": row.status,
            "created_at": row.created_at.isoformat(),
            "submission_uuid": row.submission_uuid,
            "late": row.late,
            "warnings": row.warnings_json or [],
            "mark": row.mark,
            "feedback": row.feedback,
            "graded_at": _iso_or_none(row.graded_at),
            "graded_by": row.graded_by,
        }

    def put_bluebook_submission(self, rec):
        try:
            with session_scope() as session:
                self._ensure_tenant_exists(session, rec["tenant_id"])
                # student_id is stored verbatim -- exactly what the caller
                # passed, not split/reconstructed -- mirroring store.py's
                # put_bluebook_submission, which stores rec.get("student_id")
                # as-is. tenant_id (rec["tenant_id"]) is stored separately in
                # its own column for tenant-scoped filtering (see
                # list_bluebook_submissions), independent of whatever shape
                # student_id happens to be.
                session.add(
                    BluebookSubmission(
                        submission_id=rec["id"],
                        exam_id=rec.get("exam_id"),
                        tenant_id=rec["tenant_id"],
                        student_id=rec.get("student_id"),
                        candidate=rec.get("candidate"),
                        exam_title=rec.get("exam_title"),
                        course=rec.get("course"),
                        word_count=rec.get("word_count"),
                        time_min=rec.get("time_min"),
                        stylometric=rec.get("stylometric"),
                        ai_score=rec.get("ai_score"),
                        status=rec.get("status", "SUBMITTED"),
                        created_at=datetime.now(UTC),
                        submission_uuid=rec.get("submission_uuid"),
                        late=rec.get("late", 0),
                        text=rec.get("text"),
                        warnings_json=rec.get("warnings") or [],
                        answers_json=rec.get("answers") or [],
                    )
                )
        except Exception as e:
            log.error("put_bluebook_submission failed for %s: %s", rec.get("id"), e)
            raise

    def list_bluebook_submissions(self, tenant_id):
        try:
            with session_scope() as session:
                stmt = select(BluebookSubmission)
                if tenant_id is not None:
                    stmt = stmt.where(BluebookSubmission.tenant_id == tenant_id)
                rows = (
                    session.execute(stmt.order_by(BluebookSubmission.created_at.desc()))
                    .scalars()
                    .all()
                )
                return [self._bluebook_sub_to_dict(r) for r in rows]
        except Exception:
            log.exception("list_bluebook_submissions failed for %s", tenant_id)
            return []

    def get_bluebook_submission_by_uuid(self, submission_uuid):
        try:
            with session_scope() as session:
                stmt = select(BluebookSubmission).where(
                    BluebookSubmission.submission_uuid == submission_uuid
                )
                row = session.execute(stmt).scalar_one_or_none()
                return self._bluebook_sub_to_dict(row) if row else None
        except Exception:
            log.exception("get_bluebook_submission_by_uuid failed for %s", submission_uuid)
            return None

    @staticmethod
    def _bluebook_session_to_dict(row: BluebookSession, created: bool) -> dict:
        return {
            "exam_id": row.exam_id,
            "student_key": row.student_key,
            "tenant_id": row.tenant_id,
            "started_at": row.started_at.isoformat(),
            "deadline_at": row.deadline_at.isoformat(),
            "created": created,
        }

    def get_or_create_bluebook_session(self, exam_id, student_key, tenant_id, duration_seconds):
        from datetime import timedelta

        try:
            with session_scope() as session:
                self._ensure_tenant_exists(session, tenant_id)
                now = datetime.now(UTC)
                deadline = now + timedelta(seconds=int(duration_seconds))
                stmt = (
                    pg_insert(BluebookSession)
                    .values(
                        exam_id=exam_id,
                        student_key=student_key,
                        tenant_id=tenant_id,
                        started_at=now,
                        deadline_at=deadline,
                    )
                    .on_conflict_do_nothing(index_elements=["exam_id", "student_key"])
                )
                result = session.execute(stmt)
                created = result.rowcount == 1
                row = session.get(BluebookSession, (exam_id, student_key))
                return self._bluebook_session_to_dict(row, created)
        except Exception as e:
            log.error(
                "get_or_create_bluebook_session failed for %s/%s: %s", exam_id, student_key, e
            )
            raise

    def get_bluebook_session(self, exam_id, student_key):
        try:
            with session_scope() as session:
                row = session.get(BluebookSession, (exam_id, student_key))
                if row is None:
                    return None
                return {
                    "exam_id": row.exam_id,
                    "student_key": row.student_key,
                    "tenant_id": row.tenant_id,
                    "started_at": row.started_at.isoformat(),
                    "deadline_at": row.deadline_at.isoformat(),
                }
        except Exception:
            log.exception("get_bluebook_session failed for %s/%s", exam_id, student_key)
            return None

    @staticmethod
    def _bluebook_course_to_dict(row: BluebookCourse) -> dict:
        return {
            "id": row.course_id,
            "tenant_id": row.tenant_id,
            "code": row.code,
            "name": row.name,
            "term": row.term,
            "status": row.status,
            "active": (row.status or "").upper() == "ACTIVE",
            "students": 0,
            "exams": 0,
            "created_at": row.created_at.isoformat(),
        }

    def put_bluebook_course(self, rec):
        try:
            with session_scope() as session:
                self._ensure_tenant_exists(session, rec["tenant_id"])
                values = {
                    "code": rec.get("code", ""),
                    "name": rec["name"],
                    "term": rec.get("term", ""),
                    "status": rec.get("status", "ACTIVE"),
                }
                stmt = (
                    pg_insert(BluebookCourse)
                    .values(
                        course_id=rec["id"],
                        tenant_id=rec["tenant_id"],
                        created_at=datetime.now(UTC),
                        **values,
                    )
                    .on_conflict_do_update(index_elements=["course_id"], set_=values)
                )
                session.execute(stmt)
        except Exception as e:
            log.error("put_bluebook_course failed for %s: %s", rec.get("id"), e)
            raise

    def list_bluebook_courses(self, tenant_id):
        try:
            with session_scope() as session:
                stmt = select(BluebookCourse)
                if tenant_id is not None:
                    stmt = stmt.where(BluebookCourse.tenant_id == tenant_id)
                rows = (
                    session.execute(stmt.order_by(BluebookCourse.created_at.desc())).scalars().all()
                )
                return [self._bluebook_course_to_dict(r) for r in rows]
        except Exception:
            log.exception("list_bluebook_courses failed for %s", tenant_id)
            return []

    # ── Bluebook self-serve (2026-09) ─────────────────────────────────────
    # Same contracts as the store.py functions of the same names; exercised
    # on both backends by tests/test_repository_contract.py.

    def set_tenant_products(self, tenant_id, products):
        with session_scope() as session:
            result = session.execute(
                update(Tenant)
                .where(Tenant.tenant_id == tenant_id)
                .values(products_json=list(products))
            )
            return result.rowcount == 1

    def get_user(self, user_id):
        with session_scope() as session:
            row = session.get(StaffUser, user_id)
            return self._user_to_dict(row) if row else None

    def list_users_by_ids(self, user_ids):
        ids = list(dict.fromkeys(user_ids))
        if not ids:
            return []
        with session_scope() as session:
            rows = session.execute(select(StaffUser).where(StaffUser.user_id.in_(ids))).scalars()
            return [self._user_to_dict(r) for r in rows]

    def set_user_password_hash(self, user_id, password_hash):
        with session_scope() as session:
            result = session.execute(
                update(StaffUser)
                .where(StaffUser.user_id == user_id)
                .values(password_hash=password_hash)
            )
            return result.rowcount == 1

    def delete_bluebook_exam(self, exam_id):
        # Same as store.delete_bluebook_exam: unsealed drafts, sittings and
        # phone parks go with the exam (there is no FK cascade).
        with session_scope() as session:
            for model in (BluebookExamDraft, BluebookSession, BluebookPhonePark):
                session.execute(model.__table__.delete().where(model.exam_id == exam_id))
            result = session.execute(
                BluebookExam.__table__.delete().where(BluebookExam.exam_id == exam_id)
            )
            return result.rowcount == 1

    def bluebook_submission_counts_by_exam(self, tenant_id):
        with session_scope() as session:
            stmt = select(BluebookSubmission.exam_id, func.count()).where(
                BluebookSubmission.exam_id.is_not(None)
            )
            if tenant_id is not None:
                stmt = stmt.where(BluebookSubmission.tenant_id == tenant_id)
            rows = session.execute(stmt.group_by(BluebookSubmission.exam_id)).all()
            return {exam_id: int(n) for exam_id, n in rows}

    def count_bluebook_submissions_since(self, tenant_id, since_iso):
        with session_scope() as session:
            n = session.execute(
                select(func.count()).where(
                    BluebookSubmission.tenant_id == tenant_id,
                    BluebookSubmission.created_at >= _dt_or_none(since_iso),
                )
            ).scalar_one()
            return int(n)

    def get_bluebook_submission(self, submission_id):
        with session_scope() as session:
            row = session.get(BluebookSubmission, submission_id)
            if row is None:
                return None
            out = self._bluebook_sub_to_dict(row)
            out["text"] = row.text
            out["answers"] = row.answers_json or []
            return out

    def list_bluebook_submissions_for_student(self, student_id):
        with session_scope() as session:
            rows = session.execute(
                select(BluebookSubmission)
                .where(BluebookSubmission.student_id == student_id)
                .order_by(BluebookSubmission.created_at.desc())
            ).scalars()
            return [self._bluebook_sub_to_dict(r) for r in rows]

    def list_bluebook_submission_texts_for_student(self, student_id):
        with session_scope() as session:
            rows = session.execute(
                select(BluebookSubmission)
                .where(BluebookSubmission.student_id == student_id)
                .order_by(BluebookSubmission.created_at)
            ).scalars()
            out = []
            for r in rows:
                d = self._bluebook_sub_to_dict(r)
                d["text"] = r.text
                d["answers"] = r.answers_json or []
                out.append(d)
            return out

    def list_bluebook_submissions_for_exam(self, exam_id):
        with session_scope() as session:
            rows = session.execute(
                select(BluebookSubmission)
                .where(BluebookSubmission.exam_id == exam_id)
                .order_by(BluebookSubmission.created_at)
            ).scalars()
            out = []
            for r in rows:
                d = self._bluebook_sub_to_dict(r)
                d["text"] = r.text
                d["answers"] = r.answers_json or []
                out.append(d)
            return out

    def set_bluebook_submission_feedback(self, submission_id, mark, feedback, graded_by):
        with session_scope() as session:
            result = session.execute(
                update(BluebookSubmission)
                .where(BluebookSubmission.submission_id == submission_id)
                .values(
                    mark=mark,
                    feedback=feedback,
                    graded_at=datetime.now(UTC),
                    graded_by=graded_by,
                )
            )
            return result.rowcount == 1

    # ── Hand-marked pages, one PDF per paper (2026-12) ────────────────────

    def put_marked_papers(self, rows):
        now = datetime.now(UTC)
        with session_scope() as session:
            for r in rows:
                values = {
                    "exam_id": r.get("exam_id"),
                    "tenant_id": r.get("tenant_id"),
                    "student_id": r.get("student_id") or "",
                    "page_count": r["page_count"],
                    "size_bytes": len(r["pdf"]),
                    "pdf": r["pdf"],
                    "uploaded_by": r["uploaded_by"],
                    "created_at": now,
                }
                session.execute(
                    pg_insert(BluebookMarkedPaper)
                    .values(submission_id=r["submission_id"], **values)
                    .on_conflict_do_update(index_elements=["submission_id"], set_=values)
                )

    def get_marked_paper(self, submission_id):
        with session_scope() as session:
            pdf = session.execute(
                select(BluebookMarkedPaper.pdf).where(
                    BluebookMarkedPaper.submission_id == submission_id
                )
            ).scalar_one_or_none()
            return bytes(pdf) if pdf is not None else None

    def marked_page_counts(self, submission_ids):
        if not submission_ids:
            return {}
        with session_scope() as session:
            rows = session.execute(
                select(BluebookMarkedPaper.submission_id, BluebookMarkedPaper.page_count).where(
                    BluebookMarkedPaper.submission_id.in_(submission_ids)
                )
            ).all()
            return {sid: int(n) for sid, n in rows}

    def marked_papers_bytes(self, tenant_id):
        with session_scope() as session:
            n = session.execute(
                select(func.coalesce(func.sum(BluebookMarkedPaper.size_bytes), 0)).where(
                    BluebookMarkedPaper.tenant_id.is_not_distinct_from(tenant_id)
                )
            ).scalar_one()
            return int(n)

    def delete_marked_paper(self, submission_id):
        with session_scope() as session:
            result = session.execute(
                BluebookMarkedPaper.__table__.delete().where(
                    BluebookMarkedPaper.submission_id == submission_id
                )
            )
            return result.rowcount == 1

    def get_bluebook_course(self, course_id):
        with session_scope() as session:
            row = session.get(BluebookCourse, course_id)
            return self._bluebook_course_to_dict(row) if row else None

    def delete_bluebook_course(self, course_id):
        with session_scope() as session:
            session.execute(
                BluebookEnrollment.__table__.delete().where(
                    BluebookEnrollment.course_id == course_id
                )
            )
            session.execute(
                BluebookJoinLink.__table__.delete().where(BluebookJoinLink.course_id == course_id)
            )
            session.execute(
                BluebookCourseJoin.__table__.delete().where(
                    BluebookCourseJoin.course_id == course_id
                )
            )
            session.execute(
                BluebookJoinRequest.__table__.delete().where(
                    BluebookJoinRequest.course_id == course_id
                )
            )
            result = session.execute(
                BluebookCourse.__table__.delete().where(BluebookCourse.course_id == course_id)
            )
            return result.rowcount == 1

    @staticmethod
    def _enrollment_to_dict(row: BluebookEnrollment) -> dict:
        return {
            "course_id": row.course_id,
            "student_id": row.student_id,
            "tenant_id": row.tenant_id,
            "created_at": row.created_at.isoformat(),
        }

    def put_enrollment(self, course_id, student_id, tenant_id):
        with session_scope() as session:
            self._ensure_tenant_exists(session, tenant_id)
            session.execute(
                pg_insert(BluebookEnrollment)
                .values(
                    course_id=course_id,
                    student_id=student_id,
                    tenant_id=tenant_id,
                    created_at=datetime.now(UTC),
                )
                .on_conflict_do_nothing(index_elements=["course_id", "student_id"])
            )

    def delete_enrollment(self, course_id, student_id):
        with session_scope() as session:
            result = session.execute(
                BluebookEnrollment.__table__.delete().where(
                    BluebookEnrollment.course_id == course_id,
                    BluebookEnrollment.student_id == student_id,
                )
            )
            return result.rowcount == 1

    def list_enrollments_for_course(self, course_id):
        with session_scope() as session:
            rows = session.execute(
                select(BluebookEnrollment)
                .where(BluebookEnrollment.course_id == course_id)
                .order_by(BluebookEnrollment.created_at)
            ).scalars()
            return [self._enrollment_to_dict(r) for r in rows]

    def list_enrollments_for_student(self, student_id):
        with session_scope() as session:
            rows = session.execute(
                select(BluebookEnrollment)
                .where(BluebookEnrollment.student_id == student_id)
                .order_by(BluebookEnrollment.created_at)
            ).scalars()
            return [self._enrollment_to_dict(r) for r in rows]

    def enrollment_counts_by_course(self, tenant_id):
        with session_scope() as session:
            stmt = select(BluebookEnrollment.course_id, func.count())
            if tenant_id is not None:
                stmt = stmt.where(BluebookEnrollment.tenant_id == tenant_id)
            rows = session.execute(stmt.group_by(BluebookEnrollment.course_id)).all()
            return {course_id: int(n) for course_id, n in rows}

    def count_enrolled_students(self, tenant_id):
        with session_scope() as session:
            n = session.execute(
                select(func.count(func.distinct(BluebookEnrollment.student_id))).where(
                    BluebookEnrollment.tenant_id == tenant_id
                )
            ).scalar_one()
            return int(n)

    @staticmethod
    def _invite_to_dict(row: BluebookInvite) -> dict:
        return {
            "invite_id": row.invite_id,
            "tenant_id": row.tenant_id,
            "user_id": row.user_id,
            "course_id": row.course_id,
            "token_hash": row.token_hash,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat(),
            "expires_at": row.expires_at.isoformat(),
            "redeemed_at": _iso_or_none(row.redeemed_at),
            "voided_at": _iso_or_none(row.voided_at),
        }

    def put_invite(self, rec):
        with session_scope() as session:
            self._ensure_tenant_exists(session, rec["tenant_id"])
            session.add(
                BluebookInvite(
                    invite_id=rec["invite_id"],
                    tenant_id=rec["tenant_id"],
                    user_id=rec["user_id"],
                    course_id=rec.get("course_id"),
                    token_hash=rec["token_hash"],
                    created_by=rec["created_by"],
                    created_at=_dt_or_none(rec["created_at"]),
                    expires_at=_dt_or_none(rec["expires_at"]),
                )
            )

    def get_invite_by_hash(self, token_hash):
        with session_scope() as session:
            row = session.execute(
                select(BluebookInvite).where(BluebookInvite.token_hash == token_hash)
            ).scalar_one_or_none()
            return self._invite_to_dict(row) if row else None

    def latest_invite_for_user(self, user_id):
        with session_scope() as session:
            row = (
                session.execute(
                    select(BluebookInvite)
                    .where(BluebookInvite.user_id == user_id)
                    .order_by(BluebookInvite.created_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
            return self._invite_to_dict(row) if row else None

    def void_invites_for_user(self, user_id, course_id=None):
        stmt = update(BluebookInvite).where(
            BluebookInvite.user_id == user_id,
            BluebookInvite.redeemed_at.is_(None),
            BluebookInvite.voided_at.is_(None),
        )
        if course_id is not None:
            stmt = stmt.where(BluebookInvite.course_id == course_id)
        with session_scope() as session:
            result = session.execute(stmt.values(voided_at=datetime.now(UTC)))
            return int(result.rowcount)

    def redeem_invite(self, invite_id):
        with session_scope() as session:
            result = session.execute(
                update(BluebookInvite)
                .where(
                    BluebookInvite.invite_id == invite_id,
                    BluebookInvite.redeemed_at.is_(None),
                    BluebookInvite.voided_at.is_(None),
                )
                .values(redeemed_at=datetime.now(UTC))
            )
            return result.rowcount == 1

    @staticmethod
    def _join_link_to_dict(row: BluebookJoinLink) -> dict:
        return {
            "link_id": row.link_id,
            "tenant_id": row.tenant_id,
            "course_id": row.course_id,
            "token_hash": row.token_hash,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat(),
            "voided_at": _iso_or_none(row.voided_at),
        }

    def put_join_link(self, rec):
        with session_scope() as session:
            self._ensure_tenant_exists(session, rec["tenant_id"])
            session.add(
                BluebookJoinLink(
                    link_id=rec["link_id"],
                    tenant_id=rec["tenant_id"],
                    course_id=rec["course_id"],
                    token_hash=rec["token_hash"],
                    created_by=rec["created_by"],
                    created_at=_dt_or_none(rec["created_at"]),
                )
            )

    def get_join_link_by_hash(self, token_hash):
        with session_scope() as session:
            row = session.execute(
                select(BluebookJoinLink).where(BluebookJoinLink.token_hash == token_hash)
            ).scalar_one_or_none()
            return self._join_link_to_dict(row) if row else None

    def active_join_link_for_course(self, course_id):
        with session_scope() as session:
            row = (
                session.execute(
                    select(BluebookJoinLink)
                    .where(
                        BluebookJoinLink.course_id == course_id,
                        BluebookJoinLink.voided_at.is_(None),
                    )
                    .order_by(BluebookJoinLink.created_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
            return self._join_link_to_dict(row) if row else None

    def void_join_links_for_course(self, course_id):
        with session_scope() as session:
            result = session.execute(
                update(BluebookJoinLink)
                .where(
                    BluebookJoinLink.course_id == course_id,
                    BluebookJoinLink.voided_at.is_(None),
                )
                .values(voided_at=datetime.now(UTC))
            )
            return int(result.rowcount)

    # ── Audit ─────────────────────────────────────────────────────────────
    @staticmethod
    def _split_for_audit(
        student_id: str | None, tenant_id: str | None
    ) -> tuple[str | None, str | None]:
        """audit_log's student_id is nullable and its tenant_id is genuinely
        NULL for a colon-less student_id (unlike every other student-scoped
        table, which assigns the tenancy shim's legacy-flat sentinel) — this
        mirrors store.py's own "only derive when tenant_id is None AND
        student_id has a colon" rule exactly, not the general shim."""
        if student_id and ":" in student_id and tenant_id is None:
            tenant_id, student_id = student_id.split(":", 1)
        return tenant_id, student_id

    @staticmethod
    def _audit_scope_criteria(student_id: str) -> list:
        """SQLAlchemy filter criteria scoping AuditLogEntry rows to
        student_id, correctly handling the legacy-flat (tenant_id IS NULL)
        vs tenant-scoped split. Shared by delete_student,
        student_data_inventory, and list_audit — see _split_for_audit's
        docstring for why audit_log's tenant scoping can't reuse the
        general tenancy shim."""
        audit_tenant_id, audit_local_id = PostgresRepository._split_for_audit(student_id, None)
        if audit_tenant_id is not None:
            return [
                AuditLogEntry.tenant_id == audit_tenant_id,
                AuditLogEntry.student_id == audit_local_id,
            ]
        return [
            AuditLogEntry.student_id == audit_local_id,
            AuditLogEntry.tenant_id.is_(None),
        ]

    def log_audit(
        self, action, student_id=None, tenant_id=None, actor=None, result="ok", details=None
    ):
        try:
            # Always normalize a colon-scoped student_id down to its bare
            # local id for storage, regardless of whether the caller also
            # passed an explicit tenant_id -- unlike _split_for_audit's
            # `tenant_id is None` gate (which exists for callers that
            # *don't* pass an explicit tenant_id and need one derived from
            # the colon prefix). Real callers (original/routers/bluebook.py)
            # pass both an explicit tenant_id AND a colon-scoped student_id
            # together, and every reader (list_audit, delete_student,
            # student_data_inventory) re-derives via
            # _split_for_audit(student_id, None), expecting student_id to be
            # the bare local id whenever tenant_id is set. The caller's own
            # tenant_id, when given, is authoritative -- it is never
            # overwritten by the colon prefix.
            local_student_id = student_id
            if local_student_id and ":" in local_student_id:
                colon_tenant_id, local_student_id = local_student_id.split(":", 1)
                if tenant_id is None:
                    tenant_id = colon_tenant_id
            with session_scope() as session:
                session.add(
                    AuditLogEntry(
                        created_at=datetime.now(UTC),
                        action=action,
                        student_id=local_student_id,
                        tenant_id=tenant_id,
                        actor=actor,
                        result=result,
                        details_json=details or {},
                    )
                )
        except Exception:
            log.exception("log_audit silently failed for action=%s student=%s", action, student_id)

    def list_audit_actions_for_student(self, student_id, actions):
        if not student_id or not actions:
            return []
        with session_scope() as session:
            rows = (
                session.execute(
                    select(AuditLogEntry)
                    .where(*self._audit_scope_criteria(student_id))
                    .where(AuditLogEntry.action.in_(list(actions)))
                    .order_by(AuditLogEntry.created_at, AuditLogEntry.id)
                )
                .scalars()
                .all()
            )
            return [
                {
                    "id": row.id,
                    "created_at": row.created_at.isoformat(),
                    "action": row.action,
                    "student_id": (
                        join_scoped_id(row.tenant_id, row.student_id)
                        if row.tenant_id
                        else row.student_id
                    ),
                    "tenant_id": row.tenant_id,
                    "actor": row.actor,
                    "result": row.result,
                    "details": row.details_json or {},
                }
                for row in rows
            ]

    def list_audit(self, student_id=None, action=None, limit=100, offset=0, tenant_id=None):
        limit = min(limit, 1000)
        try:
            with session_scope() as session:
                stmt = select(AuditLogEntry)
                if student_id:
                    stmt = stmt.where(*self._audit_scope_criteria(student_id))
                if action:
                    stmt = stmt.where(AuditLogEntry.action == action)
                if tenant_id is not None:
                    stmt = stmt.where(AuditLogEntry.tenant_id == tenant_id)
                total = session.execute(
                    select(func.count()).select_from(stmt.subquery())
                ).scalar_one()
                rows = (
                    session.execute(
                        stmt.order_by(AuditLogEntry.created_at.desc()).limit(limit).offset(offset)
                    )
                    .scalars()
                    .all()
                )
                return {
                    "total": int(total),
                    "limit": limit,
                    "offset": offset,
                    "items": [
                        {
                            "id": row.id,
                            "created_at": row.created_at.isoformat(),
                            "action": row.action,
                            "student_id": (
                                join_scoped_id(row.tenant_id, row.student_id)
                                if row.tenant_id
                                else row.student_id
                            ),
                            "tenant_id": row.tenant_id,
                            "actor": row.actor,
                            "result": row.result,
                            "details": row.details_json or {},
                        }
                        for row in rows
                    ],
                }
        except Exception:
            log.exception("list_audit failed")
            return {"total": 0, "limit": limit, "offset": offset, "items": []}

    # ── Proctor attestations (single-use, T-69) ─────────────────────────────
    def consume_proctor_attestation(self, jti, tenant_id, exam, student_id) -> bool:
        """Same ``INSERT ... ON CONFLICT DO NOTHING`` + rowcount idiom as
        ``get_or_create_bluebook_session`` — race-safe under concurrent
        requests on the same jti, not just sequential ones."""
        try:
            with session_scope() as session:
                stmt = (
                    pg_insert(ConsumedAttestation)
                    .values(
                        jti=jti,
                        tenant_id=tenant_id,
                        exam=exam,
                        student_id=student_id,
                        used_at=datetime.now(UTC),
                    )
                    .on_conflict_do_nothing(index_elements=["jti"])
                )
                result = session.execute(stmt)
                return result.rowcount == 1
        except Exception as e:
            log.error("consume_proctor_attestation failed for student=%s: %s", student_id, e)
            raise

    def release_proctor_attestation(self, jti) -> None:
        try:
            with session_scope() as session:
                session.execute(
                    ConsumedAttestation.__table__.delete().where(ConsumedAttestation.jti == jti)
                )
        except Exception as e:
            log.error("release_proctor_attestation failed: %s", e)
            raise

    # ── Formation ─────────────────────────────────────────────────────────
    _FORMATION_STEPS = 3

    @staticmethod
    def _formation_row_to_dict(row: FormationPathway, scoped_student_id: str) -> dict:
        return {
            "id": row.id,
            "student_id": scoped_student_id,
            "submission_id": row.submission_id,
            "status": row.status,
            "current_step": row.current_step,
            "reason": row.reason,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
            "total_steps": PostgresRepository._FORMATION_STEPS,
        }

    def get_formation_pathway(self, student_id):
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                row = (
                    session.execute(
                        select(FormationPathway)
                        .where(
                            FormationPathway.tenant_id == tenant_id,
                            FormationPathway.student_id == local_id,
                        )
                        .order_by(
                            (FormationPathway.status == "open").desc(),
                            FormationPathway.updated_at.desc(),
                        )
                        .limit(1)
                    )
                    .scalars()
                    .first()
                )
                return self._formation_row_to_dict(row, student_id) if row else None
        except Exception:
            log.exception("get_formation_pathway failed for %s", student_id)
            return None

    def open_formation_pathway(self, student_id, submission_id=None, reason=None):
        existing = self.get_formation_pathway(student_id)
        if existing and existing["status"] == "open":
            return existing
        try:
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                self._ensure_tenant_exists(session, tenant_id)
                now = datetime.now(UTC)
                row = FormationPathway(
                    tenant_id=tenant_id,
                    student_id=local_id,
                    submission_id=submission_id,
                    status="open",
                    current_step=0,
                    reason=reason,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                session.flush()
                new_id = row.id
        except Exception:
            log.exception("open_formation_pathway failed for %s", student_id)
            return None
        self.log_audit(
            action="formation_open",
            student_id=student_id,
            details={"submission_id": submission_id, "pathway_id": new_id},
        )
        return self.get_formation_pathway(student_id)

    def advance_formation_pathway(self, student_id):
        p = self.get_formation_pathway(student_id)
        if not p or p["status"] != "open":
            return None
        new_step = min(p["current_step"] + 1, self._FORMATION_STEPS)
        completed = new_step >= self._FORMATION_STEPS
        try:
            with session_scope() as session:
                session.execute(
                    FormationPathway.__table__.update()
                    .where(FormationPathway.id == p["id"])
                    .values(
                        current_step=new_step,
                        status="completed" if completed else "open",
                        updated_at=datetime.now(UTC),
                    )
                )
                if completed and p["submission_id"]:
                    session.execute(
                        SubmissionManifest.__table__.update()
                        .where(SubmissionManifest.submission_id == p["submission_id"])
                        .values(action="no_action")
                    )
        except Exception:
            log.exception("advance_formation_pathway failed for %s", student_id)
            return None

        if completed and p["submission_id"]:
            self.update_fidelity_authenticity(p["submission_id"], True)

        self.log_audit(
            action="formation_complete" if completed else "formation_advance",
            student_id=student_id,
            details={
                "pathway_id": p["id"],
                "step": new_step,
                "submission_id": p["submission_id"],
            },
        )
        return self.get_formation_pathway(student_id)

    # ── Baseline requests ─────────────────────────────────────────────────
    def put_baseline_request(
        self, external_request_id, student_id, status, requested_at, data_json
    ):
        try:
            doc = json.loads(data_json) if isinstance(data_json, str) else data_json
            with session_scope() as session:
                tenant_id, local_id = split_scoped_id(student_id)
                self._ensure_tenant_exists(session, tenant_id)
                values = {
                    "tenant_id": tenant_id,
                    "student_id": local_id,
                    "status": status,
                    "requested_at": float(requested_at),
                    "data_json": doc,
                }
                stmt = (
                    pg_insert(BaselineRequest)
                    .values(external_request_id=external_request_id, **values)
                    .on_conflict_do_update(index_elements=["external_request_id"], set_=values)
                )
                session.execute(stmt)
        except Exception:
            log.exception("put_baseline_request failed for %s", external_request_id)

    def load_baseline_requests(self):
        try:
            with session_scope() as session:
                rows = session.execute(
                    select(BaselineRequest.data_json).order_by(BaselineRequest.requested_at)
                ).all()
                return [doc for (doc,) in rows if doc is not None]
        except Exception:
            log.exception("load_baseline_requests failed")
            return []

    # ── QR phone-park (proctoring deterrence) ─────────────────────────────
    #
    # PRIVACY CONTRACT (docs/STUDENT_DISCLOSURE.md, mirrored on the Repository
    # Protocol and in store.py): these methods persist an opaque park_token, an
    # exam_session_id, a student-typed student_hint, UTC timestamps, and state
    # transitions. NO IP address, NO user-agent, NO location, NO device
    # fingerprint, NO roster identifier. Note that — uniquely on this class —
    # nothing here calls split_scoped_id/join_scoped_id: park rows key on a
    # token, not on a student, so the tenancy shim has nothing to translate.
    # `tenant_id` scopes a professor's *reads*; it identifies an institution,
    # never a person. Rows purge after 24h.
    #
    # Timestamps: `datetime` in; ISO-8601 UTC strings out via
    # `store.park_iso_utc` — the same helper SqliteRepository uses, so both
    # backends return byte-identical dicts (that equality is what makes the
    # dual-backend contract suite meaningful).

    @staticmethod
    def _park_session_to_dict(row: ParkSession) -> dict:
        return {
            "exam_session_id": row.exam_session_id,
            "tenant_id": row.tenant_id,
            "park_token": row.park_token,
            "created_at": park_iso_utc(row.created_at),
        }

    def park_open(self, exam_session_id, tenant_id, park_token, created_at):
        with session_scope() as session:
            self._ensure_tenant_exists(session, tenant_id)
            prev = session.execute(
                select(ParkSession.park_token).where(ParkSession.exam_session_id == exam_session_id)
            ).scalar_one_or_none()
            if prev is not None and prev != park_token:
                # Token rotated (only possible once the old one expired) — the
                # superseded token's beats are unreachable, so they go now
                # rather than waiting for the 24h purge.
                session.execute(ParkBeat.__table__.delete().where(ParkBeat.park_token == prev))
            values = {
                "tenant_id": tenant_id,
                "park_token": park_token,
                "created_at": park_utc(created_at),
            }
            session.execute(
                pg_insert(ParkSession)
                .values(exam_session_id=exam_session_id, **values)
                .on_conflict_do_update(index_elements=["exam_session_id"], set_=values)
            )

    def park_get_session(self, park_token):
        with session_scope() as session:
            row = session.execute(
                select(ParkSession).where(ParkSession.park_token == park_token)
            ).scalar_one_or_none()
            return self._park_session_to_dict(row) if row else None

    def park_get_session_by_exam(self, exam_session_id):
        with session_scope() as session:
            row = session.execute(
                select(ParkSession).where(ParkSession.exam_session_id == exam_session_id)
            ).scalar_one_or_none()
            return self._park_session_to_dict(row) if row else None

    def park_beat(self, park_token, student_hint, state, at):
        at = park_utc(at)
        ts = park_iso_utc(at)
        with session_scope() as session:
            row = session.execute(
                select(ParkBeat).where(
                    ParkBeat.park_token == park_token,
                    ParkBeat.student_hint == student_hint,
                )
            ).scalar_one_or_none()
            if row is None:
                session.execute(
                    pg_insert(ParkBeat).values(
                        park_token=park_token,
                        student_hint=student_hint,
                        state=state,
                        first_seen_at=at,
                        last_seen_at=at,
                        transitions_json=[{"state": state, "at": ts}],
                    )
                )
            elif row.state == state:
                # Steady heartbeat: bump liveness only. Appending here is what
                # would turn a 10s beat into an unbounded log.
                row.last_seen_at = at
            else:
                transitions = list(row.transitions_json or [])
                transitions.append({"state": state, "at": ts})
                row.state = state
                row.last_seen_at = at
                row.transitions_json = transitions[-PARK_MAX_TRANSITIONS:]

    def park_tiles(self, exam_session_id):
        with session_scope() as session:
            rows = session.execute(
                select(ParkBeat)
                .join(ParkSession, ParkSession.park_token == ParkBeat.park_token)
                .where(ParkSession.exam_session_id == exam_session_id)
                .order_by(ParkBeat.first_seen_at, ParkBeat.student_hint)
            ).scalars()
            return [
                {
                    "student_hint": r.student_hint,
                    "state": r.state,
                    "first_seen_at": park_iso_utc(r.first_seen_at),
                    "last_seen_at": park_iso_utc(r.last_seen_at),
                    "transitions": list(r.transitions_json or []),
                }
                for r in rows
            ]

    def park_delete(self, exam_session_id):
        with session_scope() as session:
            token = session.execute(
                select(ParkSession.park_token).where(ParkSession.exam_session_id == exam_session_id)
            ).scalar_one_or_none()
            if token is None:
                return 0
            beats = session.execute(
                ParkBeat.__table__.delete().where(ParkBeat.park_token == token)
            ).rowcount
            sessions = session.execute(
                ParkSession.__table__.delete().where(ParkSession.exam_session_id == exam_session_id)
            ).rowcount
            return int(beats) + int(sessions)

    def park_purge(self, before):
        before = park_utc(before)
        with session_scope() as session:
            tokens = list(
                session.execute(
                    select(ParkSession.park_token).where(ParkSession.created_at < before)
                ).scalars()
            )
            if not tokens:
                return 0
            beats = session.execute(
                ParkBeat.__table__.delete().where(ParkBeat.park_token.in_(tokens))
            ).rowcount
            sessions = session.execute(
                ParkSession.__table__.delete().where(ParkSession.created_at < before)
            ).rowcount
            return int(beats) + int(sessions)

    # ── DB path ───────────────────────────────────────────────────────────
    def db_path(self):
        self._todo("db_path")

    # ── Student-shared past papers (2026-10 alpha) ────────────────────────

    def put_past_paper(self, rec):
        with session_scope() as session:
            session.add(
                StudentPastPaper(
                    paper_id=rec["paper_id"],
                    tenant_id=rec["tenant_id"],
                    student_id=rec["student_id"],
                    title=rec["title"],
                    text=rec["text"],
                    word_count=int(rec["word_count"]),
                    filename=rec.get("filename"),
                    baseline_source=rec.get("baseline_source") or "independent",
                    parent_title=rec.get("parent_title"),
                    status=rec.get("status") or "pending",
                    created_at=datetime.now(UTC),
                )
            )

    def get_past_paper(self, paper_id):
        with session_scope() as session:
            row = session.get(StudentPastPaper, paper_id)
            return _past_paper_to_dict(row) if row else None

    def list_past_papers(self, tenant_id, student_id=None):
        with session_scope() as session:
            stmt = select(StudentPastPaper).where(StudentPastPaper.tenant_id == tenant_id)
            if student_id is not None:
                stmt = stmt.where(StudentPastPaper.student_id == student_id)
            rows = session.execute(stmt.order_by(StudentPastPaper.created_at.desc())).scalars()
            return [_past_paper_to_dict(r) for r in rows]

    def count_past_papers_since(self, student_id, since_iso):
        since = datetime.fromisoformat(since_iso)
        if since.tzinfo is None:
            since = since.replace(tzinfo=UTC)
        with session_scope() as session:
            return int(
                session.execute(
                    select(func.count())
                    .select_from(StudentPastPaper)
                    .where(
                        StudentPastPaper.student_id == student_id,
                        StudentPastPaper.created_at >= since,
                    )
                ).scalar_one()
            )

    def set_past_paper_status(self, paper_id, status, reviewed_by):
        with session_scope() as session:
            session.execute(
                update(StudentPastPaper)
                .where(StudentPastPaper.paper_id == paper_id)
                .values(status=status, reviewed_at=datetime.now(UTC), reviewed_by=reviewed_by)
            )

    # ── Unsealed exam drafts (2026-10) ────────────────────────────────────

    def put_exam_draft(self, exam_id, student_key, tenant_id, content, answers, client_saved_at):
        now = datetime.now(UTC)
        values = dict(
            tenant_id=tenant_id,
            content=content,
            answers=answers,
            client_saved_at=int(client_saved_at),
            updated_at=now,
        )
        with session_scope() as session:
            session.execute(
                pg_insert(BluebookExamDraft)
                .values(exam_id=exam_id, student_key=student_key, **values)
                .on_conflict_do_update(index_elements=["exam_id", "student_key"], set_=values)
            )
        return self.get_exam_draft(exam_id, student_key) or {}

    def get_exam_draft(self, exam_id, student_key):
        with session_scope() as session:
            row = session.get(BluebookExamDraft, (exam_id, student_key))
            if row is None:
                return None
            return {
                "exam_id": row.exam_id,
                "student_key": row.student_key,
                "tenant_id": row.tenant_id,
                "content": row.content,
                "answers": row.answers,
                "client_saved_at": int(row.client_saved_at or 0),
                "updated_at": _iso_or_none(row.updated_at),
            }

    def delete_exam_draft(self, exam_id, student_key):
        with session_scope() as session:
            session.execute(
                BluebookExamDraft.__table__.delete().where(
                    BluebookExamDraft.exam_id == exam_id,
                    BluebookExamDraft.student_key == student_key,
                )
            )

    # ── Last location, for cross-device resume (2026-10) ──────────────────

    def put_last_location(self, account_key, tenant_id, role, loc):
        values = dict(
            tenant_id=tenant_id,
            role=role,
            screen=loc["screen"],
            entity_kind=loc.get("entity_kind", ""),
            entity_id=loc.get("entity_id", ""),
            tab=loc.get("tab", ""),
            scroll_fraction=float(loc.get("scroll_fraction", 0.0)),
            scroll_anchor=loc.get("scroll_anchor", ""),
            updated_at=datetime.now(UTC),
        )
        with session_scope() as session:
            session.execute(
                pg_insert(UserLastLocation)
                .values(account_key=account_key, **values)
                .on_conflict_do_update(index_elements=["account_key"], set_=values)
            )
        return self.get_last_location(account_key) or {}

    def get_last_location(self, account_key):
        with session_scope() as session:
            row = session.get(UserLastLocation, account_key)
            if row is None:
                return None
            return {
                "account_key": row.account_key,
                "tenant_id": row.tenant_id,
                "role": row.role,
                "screen": row.screen,
                "entity_kind": row.entity_kind,
                "entity_id": row.entity_id,
                "tab": row.tab,
                "scroll_fraction": float(row.scroll_fraction or 0.0),
                "scroll_anchor": row.scroll_anchor,
                "updated_at": _iso_or_none(row.updated_at),
            }

    def delete_last_location(self, account_key):
        with session_scope() as session:
            session.execute(
                UserLastLocation.__table__.delete().where(
                    UserLastLocation.account_key == account_key
                )
            )

    # ── Display preferences: text font and size (2026-11) ─────────────────

    def put_display_prefs(self, account_key, prefs):
        values = dict(font=prefs["font"], size=prefs["size"], updated_at=datetime.now(UTC))
        with session_scope() as session:
            session.execute(
                pg_insert(UserDisplayPrefs)
                .values(account_key=account_key, **values)
                .on_conflict_do_update(index_elements=["account_key"], set_=values)
            )
        return self.get_display_prefs(account_key) or {}

    def get_display_prefs(self, account_key):
        with session_scope() as session:
            row = session.get(UserDisplayPrefs, account_key)
            if row is None:
                return None
            return {"font": row.font, "size": row.size, "updated_at": _iso_or_none(row.updated_at)}

    def delete_display_prefs(self, account_key):
        with session_scope() as session:
            session.execute(
                UserDisplayPrefs.__table__.delete().where(
                    UserDisplayPrefs.account_key == account_key
                )
            )

    # ── Rule D profiles: one per approved past paper (2026-11) ────────────

    def get_rule_d_profiles(self, student_id):
        with session_scope() as session:
            rows = session.query(RuleDProfile).filter(RuleDProfile.student_id == student_id).all()
            return {r.text_sha256: json.loads(r.data) for r in rows}

    def put_rule_d_profile(self, student_id, text_sha256, data):
        from .principal import tenant_of

        values = dict(
            student_id=student_id,
            tenant_id=tenant_of(student_id),
            text_sha256=text_sha256,
            data=json.dumps(data, separators=(",", ":")),
            created_at=datetime.now(UTC),
        )
        with session_scope() as session:
            session.execute(
                pg_insert(RuleDProfile)
                .values(profile_key=f"{student_id}|{text_sha256}", **values)
                .on_conflict_do_update(index_elements=["profile_key"], set_=values)
            )

    def delete_rule_d_profiles(self, student_id, keep=None):
        keep = set(keep or ())
        with session_scope() as session:
            rows = session.query(RuleDProfile).filter(RuleDProfile.student_id == student_id).all()
            gone = [r for r in rows if r.text_sha256 not in keep]
            for r in gone:
                session.delete(r)
            return len(gone)

    # ── Teacher verdicts: a teacher's own call on one analysis (2026-12) ──

    @staticmethod
    def _verdict_dict(r):
        return {
            "verdict_key": r.verdict_key,
            "student_id": r.student_id,
            "tenant_id": r.tenant_id,
            "submission_id": r.submission_id,
            "choice": r.choice,
            "outcome": r.outcome,
            "shown_action": r.shown_action,
            "tool_action": r.tool_action,
            "tool_deviation": r.tool_deviation,
            "baseline_papers": r.baseline_papers,
            "collections_submission": r.collections_submission,
            "teacher_id": r.teacher_id,
            "created_at": r.created_at.isoformat(),
            "updated_at": r.updated_at.isoformat(),
        }

    def get_teacher_verdict(self, student_id, submission_id):
        with session_scope() as session:
            r = session.get(TeacherVerdict, f"{student_id}|{submission_id}")
            return self._verdict_dict(r) if r is not None else None

    def put_teacher_verdict(self, student_id, submission_id, fields):
        from .principal import tenant_of

        now = datetime.now(UTC)
        key = f"{student_id}|{submission_id}"
        keep = (
            "choice",
            "outcome",
            "shown_action",
            "tool_action",
            "tool_deviation",
            "baseline_papers",
            "collections_submission",
            "teacher_id",
        )
        values = {k: fields.get(k) for k in keep}
        values.update(
            student_id=student_id,
            tenant_id=tenant_of(student_id),
            submission_id=submission_id,
            updated_at=now,
        )
        with session_scope() as session:
            session.execute(
                pg_insert(TeacherVerdict)
                .values(verdict_key=key, created_at=now, **values)
                .on_conflict_do_update(index_elements=["verdict_key"], set_=values)
            )
        return self.get_teacher_verdict(student_id, submission_id)

    def list_teacher_verdicts(self, tenant_id=None):
        with session_scope() as session:
            q = session.query(TeacherVerdict)
            if tenant_id is not None:
                q = q.filter(TeacherVerdict.tenant_id == tenant_id)
            rows = q.order_by(TeacherVerdict.created_at, TeacherVerdict.verdict_key).all()
            return [self._verdict_dict(r) for r in rows]

    # ── A student's own parked phone, per collection (2026-10) ────────────

    @staticmethod
    def _phone_park_dict(row):
        return {
            "exam_id": row.exam_id,
            "student_key": row.student_key,
            "tenant_id": row.tenant_id,
            "state": row.state,
            "parked_at": _iso_or_none(row.parked_at),
            "last_seen_at": _iso_or_none(row.last_seen_at),
            "override_by": row.override_by,
            "override_at": _iso_or_none(row.override_at),
            "override_note": row.override_note,
        }

    def put_phone_park(self, exam_id, student_key, tenant_id, fields):
        allowed = (
            "state",
            "parked_at",
            "last_seen_at",
            "override_by",
            "override_at",
            "override_note",
        )
        values = {}
        for k in allowed:
            if k in fields:
                v = fields[k]
                if k.endswith("_at") and isinstance(v, str):
                    v = datetime.fromisoformat(v)
                values[k] = v
        with session_scope() as session:
            stmt = pg_insert(BluebookPhonePark).values(
                exam_id=exam_id, student_key=student_key, tenant_id=tenant_id, **values
            )
            stmt = (
                stmt.on_conflict_do_update(index_elements=["exam_id", "student_key"], set_=values)
                if values
                else stmt.on_conflict_do_nothing(index_elements=["exam_id", "student_key"])
            )
            session.execute(stmt)
        return self.get_phone_park(exam_id, student_key) or {}

    def get_phone_park(self, exam_id, student_key):
        with session_scope() as session:
            row = session.get(BluebookPhonePark, (exam_id, student_key))
            return None if row is None else self._phone_park_dict(row)

    def list_phone_parks(self, exam_id):
        with session_scope() as session:
            rows = session.scalars(
                select(BluebookPhonePark)
                .where(BluebookPhonePark.exam_id == exam_id)
                .order_by(BluebookPhonePark.student_key)
            ).all()
            return [self._phone_park_dict(r) for r in rows]

    # ── Course class codes (2026-10) ──────────────────────────────────────
    # Same contracts as the store.py functions of the same names.

    @staticmethod
    def _course_join_to_dict(row: BluebookCourseJoin) -> dict:
        return {
            "course_id": row.course_id,
            "tenant_id": row.tenant_id,
            "code": row.code,
            "enabled": bool(row.enabled),
            "allowed_domain": row.allowed_domain or "",
            "require_approval": bool(row.require_approval),
            "updated_at": row.updated_at.isoformat(),
        }

    def get_course_join(self, course_id):
        with session_scope() as session:
            row = session.get(BluebookCourseJoin, course_id)
            return self._course_join_to_dict(row) if row else None

    def get_course_join_by_code(self, code):
        with session_scope() as session:
            row = session.execute(
                select(BluebookCourseJoin).where(BluebookCourseJoin.code == code)
            ).scalar_one_or_none()
            return self._course_join_to_dict(row) if row else None

    def put_course_join(self, rec):
        values = {
            "code": rec["code"],
            "enabled": bool(rec["enabled"]),
            "allowed_domain": rec.get("allowed_domain") or "",
            "require_approval": bool(rec["require_approval"]),
            "updated_at": datetime.now(UTC),
        }
        try:
            with session_scope() as session:
                self._ensure_tenant_exists(session, rec["tenant_id"])
                session.execute(
                    pg_insert(BluebookCourseJoin)
                    .values(course_id=rec["course_id"], tenant_id=rec["tenant_id"], **values)
                    .on_conflict_do_update(index_elements=["course_id"], set_=values)
                )
        except IntegrityError:
            # The code already belongs to another course.
            return False
        return True

    @staticmethod
    def _join_request_to_dict(row: BluebookJoinRequest) -> dict:
        return {
            "course_id": row.course_id,
            "student_id": row.student_id,
            "tenant_id": row.tenant_id,
            "created_at": row.created_at.isoformat(),
        }

    def put_join_request(self, course_id, student_id, tenant_id):
        with session_scope() as session:
            self._ensure_tenant_exists(session, tenant_id)
            session.execute(
                pg_insert(BluebookJoinRequest)
                .values(
                    course_id=course_id,
                    student_id=student_id,
                    tenant_id=tenant_id,
                    created_at=datetime.now(UTC),
                )
                .on_conflict_do_nothing(index_elements=["course_id", "student_id"])
            )

    def delete_join_request(self, course_id, student_id):
        with session_scope() as session:
            result = session.execute(
                BluebookJoinRequest.__table__.delete().where(
                    BluebookJoinRequest.course_id == course_id,
                    BluebookJoinRequest.student_id == student_id,
                )
            )
            return result.rowcount == 1

    def list_join_requests_for_course(self, course_id):
        with session_scope() as session:
            rows = session.execute(
                select(BluebookJoinRequest)
                .where(BluebookJoinRequest.course_id == course_id)
                .order_by(BluebookJoinRequest.created_at)
            ).scalars()
            return [self._join_request_to_dict(r) for r in rows]

    def list_join_requests_for_student(self, student_id):
        with session_scope() as session:
            rows = session.execute(
                select(BluebookJoinRequest)
                .where(BluebookJoinRequest.student_id == student_id)
                .order_by(BluebookJoinRequest.created_at)
            ).scalars()
            return [self._join_request_to_dict(r) for r in rows]


def _past_paper_to_dict(row) -> dict:
    return {
        "paper_id": row.paper_id,
        "tenant_id": row.tenant_id,
        "student_id": row.student_id,
        "title": row.title,
        "text": row.text,
        "word_count": row.word_count,
        "filename": row.filename,
        "baseline_source": row.baseline_source,
        "parent_title": row.parent_title,
        "status": row.status,
        "created_at": _iso_or_none(row.created_at),
        "reviewed_at": _iso_or_none(row.reviewed_at),
        "reviewed_by": row.reviewed_by,
    }
