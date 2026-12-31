"""
repository.py — the persistence seam (ADR-002).

A single interface that every new feature routes through, so the demo
(SQLite) and v1 (Postgres) backends stop being parallel universes. The API
layer depends on ``Repository``, never on ``original.store`` directly.

``SqliteRepository`` (delegating to ``original.store``) lives here.
``PostgresRepository`` (WS-6 P3) lives in ``postgres_repository.py`` instead
— not for size, but because it imports sqlalchemy at module level, and
requirements-demo.txt / requirements-pilot.txt deliberately exclude
sqlalchemy/psycopg2/alembic to keep the demo/pilot dependency set light
("demo uses SQLite via store.py, no ORM"). Importing it here unconditionally
would break that for every environment, since api.py imports this module
regardless of which backend is active. ``__getattr__`` below re-exports it
lazily (PEP 562) so ``from original.repository import PostgresRepository``
still works without importing sqlalchemy until that name is actually used.

WS-6 P1 (docs/implementation/WS-6-postgres-convergence.md): this Protocol now
covers every public ``store.*`` function (formerly just the 9-method Formation
demonstrator slice) so ``api.py`` never reaches ``store`` directly.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime
from typing import Protocol, runtime_checkable

from . import store
from .core.logging import get_logger
from .quantum.state import StudentState

log = get_logger(__name__)


def __getattr__(name: str):
    if name == "PostgresRepository":
        from .postgres_repository import PostgresRepository

        return PostgresRepository
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@runtime_checkable
class Repository(Protocol):
    """Storage operations the API depends on. Backend-agnostic."""

    # ── Student state ────────────────────────────────────────────────────
    def get(self, student_id: str) -> StudentState | None: ...
    def get_or_create(self, student_id: str) -> StudentState: ...
    def put(self, state: StudentState) -> None: ...
    # One locked read-change-write (store.update_state): the only way to change
    # a stored record. ``change`` returning False writes nothing; a student with
    # no record raises StudentRemovedError and is never created.
    def update_state(
        self, student_id: str, change: Callable[[StudentState], object]
    ) -> StudentState: ...
    def list_ids(self) -> list[str]: ...
    def all_states(self, tenant_id: str | None = None) -> list[StudentState]: ...
    def count(self) -> int: ...
    def clear(self) -> None: ...
    def delete_student(self, student_id: str) -> bool: ...
    def list_ids_for_tenant(self, tenant_id: str) -> list[str]: ...
    def set_display_name(self, student_id: str, name: str) -> None: ...
    def get_display_name(self, student_id: str) -> str: ...
    def roster_for_tenant(self, tenant_id: str) -> list[dict]: ...
    def delete_tenant_students(self, tenant_id: str) -> dict: ...
    def student_data_inventory(self, student_id: str) -> dict | None: ...

    # ── Manifests (Phase 3+ context audit trail) ────────────────────────────
    def put_manifest(
        self,
        submission_id: str,
        student_id: str,
        manifest: object,
        divergence_score: float | None = None,
        action: str | None = None,
    ) -> None: ...
    def get_manifest(self, submission_id: str) -> dict | None: ...
    def list_manifests(
        self,
        student_id: str | None = None,
        action: str | None = None,
        flag: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 100,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> dict: ...
    def manifest_stats(
        self,
        since: str | None = None,
        until: str | None = None,
    ) -> dict: ...
    def submission_student_id(self, submission_id: str) -> str | None: ...

    # ── Scores (fidelity + AI-likelihood + genre stats) ─────────────────────
    def put_fidelity_score(
        self,
        submission_id: str,
        student_id: str,
        fidelity: float,
        is_authentic: bool,
    ) -> None: ...
    def get_authentic_fidelities(self, student_id: str, limit: int = 200) -> list[float]: ...
    def update_fidelity_authenticity(self, submission_id: str, is_authentic: bool) -> None: ...
    def put_ai_likelihood_score(
        self,
        submission_id: str,
        student_id: str,
        probability: float,
        band: str,
        model_version: str = "",
    ) -> None: ...
    def get_ai_likelihood_scores(
        self,
        student_id: str | None = None,
        limit: int = 500,
    ) -> list[dict]: ...
    def put_fused_score(
        self,
        submission_id: str,
        student_id: str,
        fused_log_odds: float,
        probability: float,
        band: str,
        channels: dict[str, float],
        model_version: str = "",
        baseline_samples: int | None = None,
        reference_profiles: int | None = None,
    ) -> None: ...
    def get_fused_scores(
        self,
        student_id: str | None = None,
        limit: int = 500,
    ) -> list[dict]: ...
    def get_genre_stats(
        self, genre: str, tenant: str | None, exclude_student_id: str | None
    ) -> dict | None: ...
    def get_cohort_stats(
        self, tenant: str | None, exclude_student_id: str | None
    ) -> dict | None: ...

    # ── Corrections ──────────────────────────────────────────────────────
    def put_correction(
        self,
        submission_id: str,
        is_correct: bool,
        *,
        student_id: str | None = None,
        original_verdict: str | None = None,
        original_action: str | None = None,
        original_divergence_score: float | None = None,
        corrected_verdict: str | None = None,
        corrected_action: str | None = None,
        reviewer: str | None = None,
        notes: str | None = None,
        created_at: str | None = None,
    ) -> int | None: ...
    def list_corrections(
        self,
        submission_id: str | None = None,
        student_id: str | None = None,
        is_correct: bool | None = None,
        limit: int = 100,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> dict: ...

    # ── Calibration runs ─────────────────────────────────────────────────
    def start_calibration_run(
        self,
        dataset_label: str,
        run_label: str | None = None,
        config: dict | None = None,
    ) -> int | None: ...
    def complete_calibration_run(
        self,
        run_id: int,
        *,
        auc: float,
        n_essays_scored: int,
        n_authors: int,
        report: dict,
    ) -> bool: ...
    def fail_calibration_run(self, run_id: int, error: str) -> bool: ...
    def list_calibration_runs(
        self,
        status: str | None = None,
        dataset_label: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict: ...
    def get_calibration_run(self, run_id: int, include_report: bool = True) -> dict | None: ...

    # ── Tuned thresholds (tuned_thresholds_v2) ──────────────────────────────
    def put_tuned_thresholds(
        self,
        *,
        no_action: float,
        monitor: float,
        escalate: float,
        source: str,
        source_run_id: int | None = None,
        verdict_authentic_below: float | None = None,
        verdict_anomalous_at_or_above: float | None = None,
        notes: str | None = None,
        provenance: dict | None = None,
    ) -> int | None: ...
    def get_active_tuned_thresholds(self) -> dict | None: ...
    def list_tuned_thresholds(self, limit: int = 50, offset: int = 0) -> dict: ...

    # ── Tenants ───────────────────────────────────────────────────────────
    def get_tenant(self, tenant_id: str) -> dict | None: ...
    def list_tenants(self, environment: str | None = None) -> list[dict]: ...
    def put_tenant(
        self,
        tenant_id: str,
        name: str,
        environment: str = "demo",
        meta: dict | None = None,
    ) -> None: ...
    def tenant_stats(self, tenant_id: str) -> dict: ...

    # ── Users ─────────────────────────────────────────────────────────────
    def put_user(
        self,
        user_id: str,
        email: str,
        password_hash: str,
        role: str,
        tenant_id: str,
        name: str = "",
    ) -> None: ...
    def get_user_by_email(self, email: str) -> dict | None: ...

    # ── Bluebook (exams, submissions, courses) ──────────────────────────────
    def put_bluebook_exam(self, rec: dict) -> None: ...
    def get_bluebook_exam(self, exam_id: str) -> dict | None: ...
    def list_bluebook_exams(self, tenant_id: str | None) -> list[dict]: ...
    def put_bluebook_submission(self, rec: dict) -> None: ...
    def list_bluebook_submissions(self, tenant_id: str | None) -> list[dict]: ...
    def get_bluebook_submission_by_uuid(self, submission_uuid: str) -> dict | None: ...
    def get_or_create_bluebook_session(
        self, exam_id: str, student_key: str, tenant_id: str, duration_seconds: int
    ) -> dict: ...
    def get_bluebook_session(self, exam_id: str, student_key: str) -> dict | None: ...
    def put_bluebook_course(self, rec: dict) -> None: ...
    def list_bluebook_courses(self, tenant_id: str | None) -> list[dict]: ...

    # ── Bluebook self-serve (2026-09) ─────────────────────────────────────
    def set_tenant_products(self, tenant_id: str, products: list[str]) -> bool: ...
    def get_user(self, user_id: str) -> dict | None: ...
    def list_users_by_ids(self, user_ids: list[str]) -> list[dict]: ...
    def set_user_password_hash(self, user_id: str, password_hash: str) -> bool: ...
    def delete_bluebook_exam(self, exam_id: str) -> bool: ...
    def bluebook_submission_counts_by_exam(self, tenant_id: str | None) -> dict[str, int]: ...
    def count_bluebook_submissions_since(self, tenant_id: str, since_iso: str) -> int: ...
    def get_bluebook_submission(self, submission_id: str) -> dict | None: ...
    def list_bluebook_submissions_for_student(self, student_id: str) -> list[dict]: ...
    def list_bluebook_submission_texts_for_student(self, student_id: str) -> list[dict]: ...
    def list_bluebook_submissions_for_exam(self, exam_id: str) -> list[dict]: ...
    def get_bluebook_course(self, course_id: str) -> dict | None: ...
    def delete_bluebook_course(self, course_id: str) -> bool: ...
    def put_enrollment(self, course_id: str, student_id: str, tenant_id: str) -> None: ...
    def delete_enrollment(self, course_id: str, student_id: str) -> bool: ...
    def list_enrollments_for_course(self, course_id: str) -> list[dict]: ...
    def list_enrollments_for_student(self, student_id: str) -> list[dict]: ...
    def enrollment_counts_by_course(self, tenant_id: str | None) -> dict[str, int]: ...
    def count_enrolled_students(self, tenant_id: str) -> int: ...
    def put_invite(self, rec: dict) -> None: ...
    def get_invite_by_hash(self, token_hash: str) -> dict | None: ...
    def latest_invite_for_user(self, user_id: str) -> dict | None: ...
    def void_invites_for_user(self, user_id: str, course_id: str | None = None) -> int: ...
    def redeem_invite(self, invite_id: str) -> bool: ...
    def put_join_link(self, rec: dict) -> None: ...
    def get_join_link_by_hash(self, token_hash: str) -> dict | None: ...
    def active_join_link_for_course(self, course_id: str) -> dict | None: ...
    def void_join_links_for_course(self, course_id: str) -> int: ...
    def set_bluebook_submission_feedback(
        self, submission_id: str, mark: str | None, feedback: str | None, graded_by: str
    ) -> bool: ...

    # ── Student-shared past papers (2026-10 alpha) ────────────────────────
    def put_past_paper(self, rec: dict) -> None: ...
    def get_past_paper(self, paper_id: str) -> dict | None: ...
    def list_past_papers(self, tenant_id: str, student_id: str | None = None) -> list[dict]: ...
    def count_past_papers_since(self, student_id: str, since_iso: str) -> int: ...
    def set_past_paper_status(self, paper_id: str, status: str, reviewed_by: str) -> None: ...

    # ── Unsealed exam drafts (2026-10) ────────────────────────────────────
    def put_exam_draft(
        self,
        exam_id: str,
        student_key: str,
        tenant_id: str,
        content: str,
        answers: str,
        client_saved_at: int,
    ) -> dict: ...
    def get_exam_draft(self, exam_id: str, student_key: str) -> dict | None: ...
    def delete_exam_draft(self, exam_id: str, student_key: str) -> None: ...

    # ── Last location, for cross-device resume (2026-10) ──────────────────
    def put_last_location(self, account_key: str, tenant_id: str, role: str, loc: dict) -> dict: ...
    def get_last_location(self, account_key: str) -> dict | None: ...
    def delete_last_location(self, account_key: str) -> None: ...

    # ── Display preferences: text font and size (2026-11) ─────────────────
    def put_display_prefs(self, account_key: str, prefs: dict) -> dict: ...
    def get_display_prefs(self, account_key: str) -> dict | None: ...
    def delete_display_prefs(self, account_key: str) -> None: ...

    # ── Rule D profiles: one per approved past paper (2026-11) ────────────
    def get_rule_d_profiles(self, student_id: str) -> dict: ...
    def put_rule_d_profile(self, student_id: str, text_sha256: str, data: dict) -> None: ...
    def delete_rule_d_profiles(self, student_id: str, keep: set | None = None) -> int: ...

    # ── Teacher verdicts: a teacher's own call on one analysis (2026-12) ──
    def get_teacher_verdict(self, student_id: str, submission_id: str) -> dict | None: ...
    def put_teacher_verdict(self, student_id: str, submission_id: str, fields: dict) -> dict: ...
    def list_teacher_verdicts(self, tenant_id: str | None = None) -> list[dict]: ...

    # ── Hand-marked pages, one PDF per paper (2026-12) ────────────────────
    def put_marked_papers(self, rows: list[dict]) -> None: ...
    def get_marked_paper(self, submission_id: str) -> bytes | None: ...
    def marked_page_counts(self, submission_ids: list[str]) -> dict[str, int]: ...
    def marked_papers_bytes(self, tenant_id: str | None) -> int: ...
    def delete_marked_paper(self, submission_id: str) -> bool: ...

    # ── A student's own parked phone, per collection (2026-10) ────────────
    def put_phone_park(
        self, exam_id: str, student_key: str, tenant_id: str, fields: dict
    ) -> dict: ...
    def get_phone_park(self, exam_id: str, student_key: str) -> dict | None: ...
    def list_phone_parks(self, exam_id: str) -> list[dict]: ...

    # ── Course class codes (2026-10) ──────────────────────────────────────
    def get_course_join(self, course_id: str) -> dict | None: ...
    def get_course_join_by_code(self, code: str) -> dict | None: ...
    def put_course_join(self, rec: dict) -> bool: ...
    def put_join_request(self, course_id: str, student_id: str, tenant_id: str) -> None: ...
    def delete_join_request(self, course_id: str, student_id: str) -> bool: ...
    def list_join_requests_for_course(self, course_id: str) -> list[dict]: ...
    def list_join_requests_for_student(self, student_id: str) -> list[dict]: ...

    # ── Audit log ─────────────────────────────────────────────────────────
    def log_audit(
        self,
        action: str,
        student_id: str | None = None,
        tenant_id: str | None = None,
        actor: str | None = None,
        result: str = "ok",
        details: dict | None = None,
    ) -> None: ...
    def list_audit_actions_for_student(self, student_id: str, actions: list[str]) -> list[dict]: ...
    def list_audit(
        self,
        student_id: str | None = None,
        action: str | None = None,
        limit: int = 100,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> dict: ...

    # ── Formation pathways ────────────────────────────────────────────────
    def get_formation_pathway(self, student_id: str) -> dict | None: ...
    def open_formation_pathway(
        self,
        student_id: str,
        submission_id: str | None = None,
        reason: str | None = None,
    ) -> dict | None: ...
    def advance_formation_pathway(self, student_id: str) -> dict | None: ...

    # ── Proctor attestations (single-use, T-69) ─────────────────────────────
    def consume_proctor_attestation(
        self, jti: str, tenant_id: str | None, exam: str, student_id: str
    ) -> bool: ...

    def release_proctor_attestation(self, jti: str) -> None: ...

    # ── Baseline requests ─────────────────────────────────────────────────
    def put_baseline_request(
        self,
        external_request_id: str,
        student_id: str,
        status: str,
        requested_at: float,
        data_json: str,
    ) -> None: ...
    def load_baseline_requests(self) -> list[dict]: ...

    # ── QR phone-park (proctoring deterrence) ─────────────────────────────
    # PRIVACY CONTRACT (docs/STUDENT_DISCLOSURE.md): this surface persists an
    # opaque token, an exam id, a student-typed hint, timestamps, and state
    # transitions — and nothing else. No IP, no user-agent, no location, no
    # device fingerprint, no roster identifier. `student_hint` is free text a
    # student types on their own phone (initials, a nickname), never one of our
    # student ids and never an email; that is why these methods take no
    # student_id and bypass the tenancy shim entirely. Rows purge after 24h.
    #
    # Timestamps in and out: `datetime` in, ISO-8601 UTC strings out (see
    # `store.park_iso_utc`) — identical shapes from both backends.
    def park_open(
        self,
        exam_session_id: str,
        tenant_id: str,
        park_token: str,
        created_at: datetime,
    ) -> None: ...
    def park_get_session(self, park_token: str) -> dict | None: ...
    def park_get_session_by_exam(self, exam_session_id: str) -> dict | None: ...
    def park_beat(self, park_token: str, student_hint: str, state: str, at: datetime) -> None: ...
    def park_tiles(self, exam_session_id: str) -> list[dict]: ...
    def park_delete(self, exam_session_id: str) -> int: ...
    def park_purge(self, before: datetime) -> int: ...

    # ── DB path (replaces private store._DB_PATH reaches) ───────────────────
    def db_path(self) -> str: ...


class SqliteRepository:
    """Repository backed by the demo SQLite store (``original.store``)."""

    # ── Student state ────────────────────────────────────────────────────
    def get(self, student_id: str) -> StudentState | None:
        return store.get(student_id)

    def get_or_create(self, student_id: str) -> StudentState:
        return store.get_or_create(student_id)

    def put(self, state: StudentState) -> None:
        store.put(state)

    def update_state(
        self, student_id: str, change: Callable[[StudentState], object]
    ) -> StudentState:
        return store.update_state(student_id, change)

    def list_ids(self) -> list[str]:
        return store.list_ids()

    def all_states(self, tenant_id: str | None = None) -> list[StudentState]:
        return store.all_states(tenant_id=tenant_id)

    def count(self) -> int:
        return store.count()

    def clear(self) -> None:
        store.clear()

    def delete_student(self, student_id: str) -> bool:
        return store.delete_student(student_id)

    def list_ids_for_tenant(self, tenant_id: str) -> list[str]:
        return store.list_ids_for_tenant(tenant_id)

    def set_display_name(self, student_id: str, name: str) -> None:
        store.set_display_name(student_id, name)

    def get_display_name(self, student_id: str) -> str:
        return store.get_display_name(student_id)

    def roster_for_tenant(self, tenant_id: str) -> list[dict]:
        return store.roster_for_tenant(tenant_id)

    def delete_tenant_students(self, tenant_id: str) -> dict:
        return store.delete_tenant_students(tenant_id)

    def student_data_inventory(self, student_id: str) -> dict | None:
        return store.student_data_inventory(student_id)

    # ── Manifests ─────────────────────────────────────────────────────────
    def put_manifest(
        self,
        submission_id: str,
        student_id: str,
        manifest: object,
        divergence_score: float | None = None,
        action: str | None = None,
    ) -> None:
        store.put_manifest(
            submission_id,
            student_id,
            manifest,
            divergence_score=divergence_score,
            action=action,
        )

    def get_manifest(self, submission_id: str) -> dict | None:
        return store.get_manifest(submission_id)

    def list_manifests(
        self,
        student_id: str | None = None,
        action: str | None = None,
        flag: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 100,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> dict:
        return store.list_manifests(
            student_id=student_id,
            action=action,
            flag=flag,
            since=since,
            until=until,
            limit=limit,
            offset=offset,
            tenant_id=tenant_id,
        )

    def manifest_stats(self, since: str | None = None, until: str | None = None) -> dict:
        return store.manifest_stats(since=since, until=until)

    def submission_student_id(self, submission_id: str) -> str | None:
        return store.submission_student_id(submission_id)

    # ── Scores ────────────────────────────────────────────────────────────
    def put_fidelity_score(
        self,
        submission_id: str,
        student_id: str,
        fidelity: float,
        is_authentic: bool,
    ) -> None:
        store.put_fidelity_score(submission_id, student_id, fidelity, is_authentic)

    def get_authentic_fidelities(self, student_id: str, limit: int = 200) -> list[float]:
        return store.get_authentic_fidelities(student_id, limit=limit)

    def update_fidelity_authenticity(self, submission_id: str, is_authentic: bool) -> None:
        store.update_fidelity_authenticity(submission_id, is_authentic)

    def put_ai_likelihood_score(
        self,
        submission_id: str,
        student_id: str,
        probability: float,
        band: str,
        model_version: str = "",
    ) -> None:
        store.put_ai_likelihood_score(
            submission_id,
            student_id,
            probability,
            band,
            model_version=model_version,
        )

    def get_ai_likelihood_scores(
        self,
        student_id: str | None = None,
        limit: int = 500,
    ) -> list[dict]:
        return store.get_ai_likelihood_scores(student_id=student_id, limit=limit)

    def put_fused_score(
        self,
        submission_id: str,
        student_id: str,
        fused_log_odds: float,
        probability: float,
        band: str,
        channels: dict[str, float],
        model_version: str = "",
        baseline_samples: int | None = None,
        reference_profiles: int | None = None,
    ) -> None:
        store.put_fused_score(
            submission_id,
            student_id,
            fused_log_odds,
            probability,
            band,
            channels,
            model_version=model_version,
            baseline_samples=baseline_samples,
            reference_profiles=reference_profiles,
        )

    def get_fused_scores(
        self,
        student_id: str | None = None,
        limit: int = 500,
    ) -> list[dict]:
        return store.get_fused_scores(student_id, limit=limit)

    def get_genre_stats(
        self, genre: str, tenant: str | None, exclude_student_id: str | None
    ) -> dict | None:
        return store.get_genre_stats(genre, tenant, exclude_student_id)

    def get_cohort_stats(self, tenant: str | None, exclude_student_id: str | None) -> dict | None:
        return store.get_cohort_stats(tenant, exclude_student_id)

    # ── Corrections ──────────────────────────────────────────────────────
    def put_correction(
        self,
        submission_id: str,
        is_correct: bool,
        *,
        student_id: str | None = None,
        original_verdict: str | None = None,
        original_action: str | None = None,
        original_divergence_score: float | None = None,
        corrected_verdict: str | None = None,
        corrected_action: str | None = None,
        reviewer: str | None = None,
        notes: str | None = None,
        created_at: str | None = None,
    ) -> int | None:
        return store.put_correction(
            submission_id,
            is_correct,
            student_id=student_id,
            original_verdict=original_verdict,
            original_action=original_action,
            original_divergence_score=original_divergence_score,
            corrected_verdict=corrected_verdict,
            corrected_action=corrected_action,
            reviewer=reviewer,
            notes=notes,
            created_at=created_at,
        )

    def list_corrections(
        self,
        submission_id: str | None = None,
        student_id: str | None = None,
        is_correct: bool | None = None,
        limit: int = 100,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> dict:
        return store.list_corrections(
            submission_id=submission_id,
            student_id=student_id,
            is_correct=is_correct,
            limit=limit,
            offset=offset,
            tenant_id=tenant_id,
        )

    # ── Calibration runs ─────────────────────────────────────────────────
    def start_calibration_run(
        self,
        dataset_label: str,
        run_label: str | None = None,
        config: dict | None = None,
    ) -> int | None:
        return store.start_calibration_run(dataset_label, run_label=run_label, config=config)

    def complete_calibration_run(
        self,
        run_id: int,
        *,
        auc: float,
        n_essays_scored: int,
        n_authors: int,
        report: dict,
    ) -> bool:
        return store.complete_calibration_run(
            run_id,
            auc=auc,
            n_essays_scored=n_essays_scored,
            n_authors=n_authors,
            report=report,
        )

    def fail_calibration_run(self, run_id: int, error: str) -> bool:
        return store.fail_calibration_run(run_id, error)

    def list_calibration_runs(
        self,
        status: str | None = None,
        dataset_label: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        return store.list_calibration_runs(
            status=status,
            dataset_label=dataset_label,
            limit=limit,
            offset=offset,
        )

    def get_calibration_run(self, run_id: int, include_report: bool = True) -> dict | None:
        return store.get_calibration_run(run_id, include_report=include_report)

    # ── Tuned thresholds ──────────────────────────────────────────────────
    def put_tuned_thresholds(
        self,
        *,
        no_action: float,
        monitor: float,
        escalate: float,
        source: str,
        source_run_id: int | None = None,
        verdict_authentic_below: float | None = None,
        verdict_anomalous_at_or_above: float | None = None,
        notes: str | None = None,
        provenance: dict | None = None,
    ) -> int | None:
        return store.put_tuned_thresholds(
            no_action=no_action,
            monitor=monitor,
            escalate=escalate,
            source=source,
            source_run_id=source_run_id,
            verdict_authentic_below=verdict_authentic_below,
            verdict_anomalous_at_or_above=verdict_anomalous_at_or_above,
            notes=notes,
            provenance=provenance,
        )

    def get_active_tuned_thresholds(self) -> dict | None:
        return store.get_active_tuned_thresholds()

    def list_tuned_thresholds(self, limit: int = 50, offset: int = 0) -> dict:
        return store.list_tuned_thresholds(limit=limit, offset=offset)

    # ── Tenants ───────────────────────────────────────────────────────────
    def get_tenant(self, tenant_id: str) -> dict | None:
        return store.get_tenant(tenant_id)

    def list_tenants(self, environment: str | None = None) -> list[dict]:
        return store.list_tenants(environment=environment)

    def put_tenant(
        self,
        tenant_id: str,
        name: str,
        environment: str = "demo",
        meta: dict | None = None,
    ) -> None:
        store.put_tenant(tenant_id, name, environment=environment, meta=meta)

    def tenant_stats(self, tenant_id: str) -> dict:
        return store.tenant_stats(tenant_id)

    # ── Users ─────────────────────────────────────────────────────────────
    def put_user(
        self,
        user_id: str,
        email: str,
        password_hash: str,
        role: str,
        tenant_id: str,
        name: str = "",
    ) -> None:
        store.put_user(user_id, email, password_hash, role, tenant_id, name=name)

    def get_user_by_email(self, email: str) -> dict | None:
        return store.get_user_by_email(email)

    # ── Bluebook ──────────────────────────────────────────────────────────
    def put_bluebook_exam(self, rec: dict) -> None:
        store.put_bluebook_exam(rec)

    def get_bluebook_exam(self, exam_id: str) -> dict | None:
        return store.get_bluebook_exam(exam_id)

    def list_bluebook_exams(self, tenant_id: str | None) -> list[dict]:
        return store.list_bluebook_exams(tenant_id)

    def put_bluebook_submission(self, rec: dict) -> None:
        store.put_bluebook_submission(rec)

    def list_bluebook_submissions(self, tenant_id: str | None) -> list[dict]:
        return store.list_bluebook_submissions(tenant_id)

    def get_bluebook_submission_by_uuid(self, submission_uuid: str) -> dict | None:
        return store.get_bluebook_submission_by_uuid(submission_uuid)

    def get_or_create_bluebook_session(
        self, exam_id: str, student_key: str, tenant_id: str, duration_seconds: int
    ) -> dict:
        return store.get_or_create_bluebook_session(
            exam_id, student_key, tenant_id, duration_seconds
        )

    def get_bluebook_session(self, exam_id: str, student_key: str) -> dict | None:
        return store.get_bluebook_session(exam_id, student_key)

    def put_bluebook_course(self, rec: dict) -> None:
        store.put_bluebook_course(rec)

    def list_bluebook_courses(self, tenant_id: str | None) -> list[dict]:
        return store.list_bluebook_courses(tenant_id)

    # ── Bluebook self-serve (2026-09) ─────────────────────────────────────
    def set_tenant_products(self, tenant_id: str, products: list[str]) -> bool:
        return store.set_tenant_products(tenant_id, products)

    def get_user(self, user_id: str) -> dict | None:
        return store.get_user(user_id)

    def list_users_by_ids(self, user_ids: list[str]) -> list[dict]:
        return store.list_users_by_ids(user_ids)

    def set_user_password_hash(self, user_id: str, password_hash: str) -> bool:
        return store.set_user_password_hash(user_id, password_hash)

    def delete_bluebook_exam(self, exam_id: str) -> bool:
        return store.delete_bluebook_exam(exam_id)

    def bluebook_submission_counts_by_exam(self, tenant_id: str | None) -> dict[str, int]:
        return store.bluebook_submission_counts_by_exam(tenant_id)

    def count_bluebook_submissions_since(self, tenant_id: str, since_iso: str) -> int:
        return store.count_bluebook_submissions_since(tenant_id, since_iso)

    def get_bluebook_submission(self, submission_id: str) -> dict | None:
        return store.get_bluebook_submission(submission_id)

    def list_bluebook_submissions_for_student(self, student_id: str) -> list[dict]:
        return store.list_bluebook_submissions_for_student(student_id)

    def list_bluebook_submission_texts_for_student(self, student_id: str) -> list[dict]:
        return store.list_bluebook_submission_texts_for_student(student_id)

    def list_bluebook_submissions_for_exam(self, exam_id: str) -> list[dict]:
        return store.list_bluebook_submissions_for_exam(exam_id)

    def get_bluebook_course(self, course_id: str) -> dict | None:
        return store.get_bluebook_course(course_id)

    def delete_bluebook_course(self, course_id: str) -> bool:
        return store.delete_bluebook_course(course_id)

    def put_enrollment(self, course_id: str, student_id: str, tenant_id: str) -> None:
        store.put_enrollment(course_id, student_id, tenant_id)

    def delete_enrollment(self, course_id: str, student_id: str) -> bool:
        return store.delete_enrollment(course_id, student_id)

    def list_enrollments_for_course(self, course_id: str) -> list[dict]:
        return store.list_enrollments_for_course(course_id)

    def list_enrollments_for_student(self, student_id: str) -> list[dict]:
        return store.list_enrollments_for_student(student_id)

    def enrollment_counts_by_course(self, tenant_id: str | None) -> dict[str, int]:
        return store.enrollment_counts_by_course(tenant_id)

    def count_enrolled_students(self, tenant_id: str) -> int:
        return store.count_enrolled_students(tenant_id)

    def put_invite(self, rec: dict) -> None:
        store.put_invite(rec)

    def get_invite_by_hash(self, token_hash: str) -> dict | None:
        return store.get_invite_by_hash(token_hash)

    def latest_invite_for_user(self, user_id: str) -> dict | None:
        return store.latest_invite_for_user(user_id)

    def void_invites_for_user(self, user_id: str, course_id: str | None = None) -> int:
        return store.void_invites_for_user(user_id, course_id)

    def redeem_invite(self, invite_id: str) -> bool:
        return store.redeem_invite(invite_id)

    def put_join_link(self, rec: dict) -> None:
        store.put_join_link(rec)

    def get_join_link_by_hash(self, token_hash: str) -> dict | None:
        return store.get_join_link_by_hash(token_hash)

    def active_join_link_for_course(self, course_id: str) -> dict | None:
        return store.active_join_link_for_course(course_id)

    def void_join_links_for_course(self, course_id: str) -> int:
        return store.void_join_links_for_course(course_id)

    def set_bluebook_submission_feedback(
        self, submission_id: str, mark: str | None, feedback: str | None, graded_by: str
    ) -> bool:
        return store.set_bluebook_submission_feedback(submission_id, mark, feedback, graded_by)

    # ── Student-shared past papers (2026-10 alpha) ────────────────────────
    def put_past_paper(self, rec: dict) -> None:
        store.put_past_paper(rec)

    def get_past_paper(self, paper_id: str) -> dict | None:
        return store.get_past_paper(paper_id)

    def list_past_papers(self, tenant_id: str, student_id: str | None = None) -> list[dict]:
        return store.list_past_papers(tenant_id, student_id)

    def count_past_papers_since(self, student_id: str, since_iso: str) -> int:
        return store.count_past_papers_since(student_id, since_iso)

    def set_past_paper_status(self, paper_id: str, status: str, reviewed_by: str) -> None:
        store.set_past_paper_status(paper_id, status, reviewed_by)

    # ── Unsealed exam drafts (2026-10) ────────────────────────────────────
    def put_exam_draft(
        self,
        exam_id: str,
        student_key: str,
        tenant_id: str,
        content: str,
        answers: str,
        client_saved_at: int,
    ) -> dict:
        return store.put_exam_draft(
            exam_id, student_key, tenant_id, content, answers, client_saved_at
        )

    def get_exam_draft(self, exam_id: str, student_key: str) -> dict | None:
        return store.get_exam_draft(exam_id, student_key)

    def delete_exam_draft(self, exam_id: str, student_key: str) -> None:
        store.delete_exam_draft(exam_id, student_key)

    # ── Last location, for cross-device resume (2026-10) ──────────────────
    def put_last_location(self, account_key: str, tenant_id: str, role: str, loc: dict) -> dict:
        return store.put_last_location(account_key, tenant_id, role, loc)

    def get_last_location(self, account_key: str) -> dict | None:
        return store.get_last_location(account_key)

    def delete_last_location(self, account_key: str) -> None:
        store.delete_last_location(account_key)

    def put_display_prefs(self, account_key: str, prefs: dict) -> dict:
        return store.put_display_prefs(account_key, prefs)

    def get_display_prefs(self, account_key: str) -> dict | None:
        return store.get_display_prefs(account_key)

    def delete_display_prefs(self, account_key: str) -> None:
        store.delete_display_prefs(account_key)

    def get_rule_d_profiles(self, student_id: str) -> dict:
        return store.get_rule_d_profiles(student_id)

    def put_rule_d_profile(self, student_id: str, text_sha256: str, data: dict) -> None:
        store.put_rule_d_profile(student_id, text_sha256, data)

    def delete_rule_d_profiles(self, student_id: str, keep: set | None = None) -> int:
        return store.delete_rule_d_profiles(student_id, keep)

    def get_teacher_verdict(self, student_id: str, submission_id: str) -> dict | None:
        return store.get_teacher_verdict(student_id, submission_id)

    def put_teacher_verdict(self, student_id: str, submission_id: str, fields: dict) -> dict:
        return store.put_teacher_verdict(student_id, submission_id, fields)

    def list_teacher_verdicts(self, tenant_id: str | None = None) -> list[dict]:
        return store.list_teacher_verdicts(tenant_id)

    # ── Hand-marked pages, one PDF per paper (2026-12) ────────────────────
    def put_marked_papers(self, rows: list[dict]) -> None:
        store.put_marked_papers(rows)

    def get_marked_paper(self, submission_id: str) -> bytes | None:
        return store.get_marked_paper(submission_id)

    def marked_page_counts(self, submission_ids: list[str]) -> dict[str, int]:
        return store.marked_page_counts(submission_ids)

    def marked_papers_bytes(self, tenant_id: str | None) -> int:
        return store.marked_papers_bytes(tenant_id)

    def delete_marked_paper(self, submission_id: str) -> bool:
        return store.delete_marked_paper(submission_id)

    # ── A student's own parked phone, per collection (2026-10) ────────────
    def put_phone_park(self, exam_id: str, student_key: str, tenant_id: str, fields: dict) -> dict:
        return store.put_phone_park(exam_id, student_key, tenant_id, fields)

    def get_phone_park(self, exam_id: str, student_key: str) -> dict | None:
        return store.get_phone_park(exam_id, student_key)

    def list_phone_parks(self, exam_id: str) -> list[dict]:
        return store.list_phone_parks(exam_id)

    # ── Course class codes (2026-10) ──────────────────────────────────────
    def get_course_join(self, course_id: str) -> dict | None:
        return store.get_course_join(course_id)

    def get_course_join_by_code(self, code: str) -> dict | None:
        return store.get_course_join_by_code(code)

    def put_course_join(self, rec: dict) -> bool:
        return store.put_course_join(rec)

    def put_join_request(self, course_id: str, student_id: str, tenant_id: str) -> None:
        store.put_join_request(course_id, student_id, tenant_id)

    def delete_join_request(self, course_id: str, student_id: str) -> bool:
        return store.delete_join_request(course_id, student_id)

    def list_join_requests_for_course(self, course_id: str) -> list[dict]:
        return store.list_join_requests_for_course(course_id)

    def list_join_requests_for_student(self, student_id: str) -> list[dict]:
        return store.list_join_requests_for_student(student_id)

    # ── Audit log ─────────────────────────────────────────────────────────
    def log_audit(
        self,
        action: str,
        student_id: str | None = None,
        tenant_id: str | None = None,
        actor: str | None = None,
        result: str = "ok",
        details: dict | None = None,
    ) -> None:
        store.log_audit(
            action,
            student_id=student_id,
            tenant_id=tenant_id,
            actor=actor,
            result=result,
            details=details,
        )

    def list_audit_actions_for_student(self, student_id: str, actions: list[str]) -> list[dict]:
        return store.list_audit_actions_for_student(student_id, actions)

    def list_audit(
        self,
        student_id: str | None = None,
        action: str | None = None,
        limit: int = 100,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> dict:
        return store.list_audit(
            student_id=student_id, action=action, limit=limit, offset=offset, tenant_id=tenant_id
        )

    # ── Formation pathways ────────────────────────────────────────────────
    def get_formation_pathway(self, student_id: str) -> dict | None:
        return store.get_formation_pathway(student_id)

    def open_formation_pathway(
        self,
        student_id: str,
        submission_id: str | None = None,
        reason: str | None = None,
    ) -> dict | None:
        return store.open_formation_pathway(student_id, submission_id, reason)

    def advance_formation_pathway(self, student_id: str) -> dict | None:
        return store.advance_formation_pathway(student_id)

    # ── Proctor attestations (single-use, T-69) ─────────────────────────────
    def consume_proctor_attestation(
        self, jti: str, tenant_id: str | None, exam: str, student_id: str
    ) -> bool:
        return store.consume_proctor_attestation(jti, tenant_id, exam, student_id)

    def release_proctor_attestation(self, jti: str) -> None:
        store.release_proctor_attestation(jti)

    # ── Baseline requests ─────────────────────────────────────────────────
    def put_baseline_request(
        self,
        external_request_id: str,
        student_id: str,
        status: str,
        requested_at: float,
        data_json: str,
    ) -> None:
        store.put_baseline_request(
            external_request_id,
            student_id,
            status,
            requested_at,
            data_json,
        )

    def load_baseline_requests(self) -> list[dict]:
        return store.load_baseline_requests()

    # ── QR phone-park (proctoring deterrence) ─────────────────────────────
    # No IP / user-agent / location / device fingerprint / roster identifier is
    # stored by any of these — see the Protocol's privacy contract above and
    # the park_* block in store.py.
    def park_open(
        self,
        exam_session_id: str,
        tenant_id: str,
        park_token: str,
        created_at: datetime,
    ) -> None:
        store.park_open(exam_session_id, tenant_id, park_token, created_at)

    def park_get_session(self, park_token: str) -> dict | None:
        return store.park_get_session(park_token)

    def park_get_session_by_exam(self, exam_session_id: str) -> dict | None:
        return store.park_get_session_by_exam(exam_session_id)

    def park_beat(self, park_token: str, student_hint: str, state: str, at: datetime) -> None:
        store.park_beat(park_token, student_hint, state, at)

    def park_tiles(self, exam_session_id: str) -> list[dict]:
        return store.park_tiles(exam_session_id)

    def park_delete(self, exam_session_id: str) -> int:
        return store.park_delete(exam_session_id)

    def park_purge(self, before: datetime) -> int:
        return store.park_purge(before)

    # ── DB path ───────────────────────────────────────────────────────────
    def db_path(self) -> str:
        return store._DB_PATH


# Every mutating Repository method. A ShadowRepository mirrors exactly these
# to the shadow backend; everything else (reads) goes to the primary only.
# get_or_create is included: it inserts an empty state when absent.
_WRITE_METHODS = frozenset(
    {
        "get_or_create",
        "put",
        "clear",
        "delete_student",
        "put_past_paper",
        "put_exam_draft",
        "delete_exam_draft",
        "put_last_location",
        "delete_last_location",
        "put_display_prefs",
        "delete_display_prefs",
        "put_phone_park",
        "set_past_paper_status",
        "delete_tenant_students",
        "set_display_name",
        "put_manifest",
        "put_fidelity_score",
        "update_fidelity_authenticity",
        "put_ai_likelihood_score",
        "put_fused_score",
        "put_correction",
        "put_teacher_verdict",
        "put_marked_papers",
        "delete_marked_paper",
        "start_calibration_run",
        "complete_calibration_run",
        "fail_calibration_run",
        "put_tuned_thresholds",
        "put_tenant",
        "put_user",
        "put_bluebook_exam",
        "put_bluebook_submission",
        "get_or_create_bluebook_session",
        "put_bluebook_course",
        "log_audit",
        "consume_proctor_attestation",
        "release_proctor_attestation",
        "open_formation_pathway",
        "advance_formation_pathway",
        "put_baseline_request",
        "park_open",
        "park_beat",
        "park_delete",
        "park_purge",
    }
)


class ShadowRepository:
    """WS-6 P4 shadow-mode mirror (``REPO_SHADOW=postgres``).

    Every write goes to the ``primary`` backend (SQLite, authoritative — its
    return value is what the caller sees) and is then mirrored to the
    ``shadow`` backend (Postgres). Reads come from the primary only. A shadow
    write that raises is logged as a divergence and swallowed — the shadow
    must never affect the running pilot. This is the pre-cutover soak tool:
    run it against real traffic to surface Postgres-path bugs before the P5
    cutover, then discard the shadow copy.

    Divergence signal is deliberately scoped to "the shadow write raised":
    autoincrement ids (corrections, calibration_runs, ...) legitimately drift
    between backends, so comparing return values would be pure noise. A shadow
    write that *raises* is the actionable signal — a constraint the Postgres
    path enforces that SQLite didn't, a serialization difference, a missing
    tenant. Those are exactly the bugs the soak exists to catch.
    """

    def __init__(self, primary: Repository, shadow: Repository):
        self._primary = primary
        self._shadow = shadow

    def update_state(
        self, student_id: str, change: Callable[[StudentState], object]
    ) -> StudentState:
        """Run ``change`` once, on the primary, then copy what the primary holds
        now to the shadow. ``change`` may append a paper, so running it again on
        the shadow would add the paper twice. A student erased meanwhile is not
        copied: the shadow must not bring them back either."""
        state = self._primary.update_state(student_id, change)
        try:
            stored = self._primary.get(student_id)
            if stored is not None:
                self._shadow.put(stored)
        except Exception as e:
            log.warning(
                "REPO_SHADOW divergence: update_state() was not copied to the shadow "
                "(Postgres) backend: %s",
                e,
            )
        return state

    def __getattr__(self, name: str):
        # Only reached for names not set on the instance/class, i.e. every
        # Repository method. Reads and non-callables pass straight through to
        # the primary; writes get wrapped to also mirror to the shadow.
        primary_attr = getattr(self._primary, name)
        if name not in _WRITE_METHODS or not callable(primary_attr):
            return primary_attr

        def _mirrored(*args, **kwargs):
            result = primary_attr(*args, **kwargs)  # authoritative
            try:
                getattr(self._shadow, name)(*args, **kwargs)
            except Exception as e:
                log.warning(
                    "REPO_SHADOW divergence: %s() raised on the shadow (Postgres) "
                    "backend but succeeded on the primary (SQLite): %s",
                    name,
                    e,
                )
            return result

        return _mirrored


_REPO: Repository | None = None


def backend_name() -> str:
    """The active persistence backend, from the env, without constructing a
    repository. Used by /health so operators can confirm the P5 cutover took.

    - ``postgres``        → REPO_BACKEND=postgres (post-cutover, PG authoritative)
    - ``sqlite+shadow``   → REPO_SHADOW=postgres (P4 soak: SQLite primary,
                            writes mirrored to a shadow Postgres)
    - ``sqlite``          → default
    """
    if os.environ.get("REPO_BACKEND") == "postgres":
        return "postgres"
    if os.environ.get("REPO_SHADOW") == "postgres":
        return "sqlite+shadow"
    return "sqlite"


def get_repository() -> Repository:
    """
    Return the persistence Repository — the single backend switch point (ADR-002).

    Takes no arguments. It used to accept an ``environment`` string that callers
    threaded through from an ``ENVIRONMENT`` env var, but the body never read it —
    backend selection has always been by ``REPO_BACKEND``/``REPO_SHADOW`` alone,
    so the parameter was silently discarded (WS-7.4). Deploy mode is
    ``ORIGINAL_ENV``; tenant scoping lives on the tenant record's ``environment``
    column, not here.

    Backend selection, from the environment (see ``backend_name``):

    - ``REPO_BACKEND=postgres`` → ``PostgresRepository`` (WS-6 P5 cutover:
      Postgres is authoritative). This is the deliberate, reversible flip the
      cutover performs; rolling back is unsetting the var (→ SQLite).
    - ``REPO_SHADOW=postgres`` (and REPO_BACKEND not postgres) → the repository
      is wrapped in a ``ShadowRepository`` that mirrors writes to a shadow
      Postgres for the P4 pre-cutover soak (reads still come from SQLite).
    - default → ``SqliteRepository``.

    sqlalchemy is imported here only when Postgres is actually selected (either
    mode), so a plain SQLite demo/pilot process never pays for the import.

    Cached as a module singleton.
    """
    global _REPO
    if _REPO is None:
        if os.environ.get("REPO_BACKEND") == "postgres":
            # P5 cutover: Postgres is the authoritative store. No shadow — the
            # shadow's whole purpose was validating this path before the flip.
            from .postgres_repository import PostgresRepository

            _REPO = PostgresRepository()
        elif os.environ.get("REPO_SHADOW") == "postgres":
            from .postgres_repository import PostgresRepository

            _REPO = ShadowRepository(SqliteRepository(), PostgresRepository())
        else:
            _REPO = SqliteRepository()
    return _REPO


def reset_repository() -> None:
    """Test hook — drop the cached singleton so a fresh one is built."""
    global _REPO
    _REPO = None
