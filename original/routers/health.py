"""Liveness + admin dashboard health, moved verbatim from original/api.py."""

from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import backup as backup_mod
from ..constants import FEATURE_DIM
from ..features.spacy_model import language_model_failed
from ..schemas import HealthResponse as _HealthResponse
from ._shared import _api, _repo, _require_staff, _signup_open, drift_gate_advisory

router = APIRouter()


class HealthResponse(_HealthResponse):
    # "paused" when the language model's last load failed: Original's routes
    # answer 503 and store nothing, while Collections keeps working, so the
    # status stays "ok" and Render does not restart a server mid-exam.
    original: Literal["on", "paused"] = "on"


# ── Health ────────────────────────────────────────────────────────────────────


def _database_probe() -> None:
    """Run a bounded, read-only probe against the configured repository."""
    from ..repository import backend_name

    if backend_name() == "postgres":
        from sqlalchemy import text

        from ..db.postgres_session import get_engine

        # Bound both a newly-created socket and execution on a connected DB.
        # The engine's connect timeout is configured in postgres_session.py.
        with get_engine().connect() as connection:
            with connection.begin():
                connection.execute(text("SET LOCAL statement_timeout = '1500ms'"))
                connection.execute(text("SELECT 1")).scalar_one()
    else:
        from .. import store

        connection = store._get_conn()
        try:
            connection.execute("SELECT 1").fetchone()
        finally:
            connection.close()


@router.get("/livez")
def livez():
    """Fast process liveness probe; deliberately does not touch the database."""
    return {"status": "ok"}


@router.get("/health", response_model=HealthResponse)
def health():
    from ..repository import backend_name

    commit = os.environ.get("RENDER_GIT_COMMIT", "dev")
    backend = backend_name()
    signup_open = _signup_open()
    try:
        _database_probe()
    except Exception:
        # Keep deployment identity in the body so an operator can diagnose a
        # failed readiness check without making an unhealthy dependency appear
        # healthy to Render or an uptime monitor.
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "commit": commit,
                "backend": backend,
                "signup_open": signup_open,
            },
        )

    return HealthResponse(
        status="ok",
        feature_dim=FEATURE_DIM,
        students_in_store=_repo().count(),
        environment=_api().ORIGINAL_ENV,
        signup_open=signup_open,
        drift_gate="advisory" if drift_gate_advisory() else "hold",
        commit=commit,
        backend=backend,
        original="paused" if language_model_failed() else "on",
    )


@router.get("/admin/health")
def admin_health(request: Request):
    """
    System health summary for the admin dashboard.

    Returns student count, manifest totals, and queue depth from the live store.
    Latency is computed from the most recent manifest entries where available.

    Staff-only, on the same grounds as the rest of the ``/admin/`` prefix (see
    routers/admin.py): these are institution-wide counts, not liveness. The
    unauthenticated probe is ``GET /health`` above, which is untouched — infra
    health checks point there (API_REFERENCE lists it as the UptimeRobot/Render
    call). OPS_RUNBOOK already described this endpoint as requiring a staff
    login; the gate makes that true.
    """
    _require_staff(request)
    student_count = _repo().count()

    # Pull manifest stats for submission / flag counts
    try:
        stats = _repo().manifest_stats()
    except Exception:
        stats = {}

    total_submissions = stats.get("total", 0)
    flagged_count = stats.get("by_action", {}).get("escalate", 0) + stats.get("by_action", {}).get(
        "schedule_conversation", 0
    )

    # Estimate avg latency from recent manifests (created_at timestamps)
    avg_latency_ms = None
    try:
        recent = _repo().list_manifests(limit=20)
        items = recent.get("items", [])
        if items:
            # Use latency stored in manifest if present, else report None
            latencies = [
                item.get("latency_ms") for item in items if item.get("latency_ms") is not None
            ]
            if latencies:
                avg_latency_ms = round(sum(latencies) / len(latencies))
    except Exception:
        pass

    # Backup recency — None when backups are disabled (demo) or none exist
    # yet. Ops alerting: on a pilot this should never exceed ~2× the interval.
    # After the P5 Postgres cutover the in-app SQLite backup scheduler no
    # longer backs up the authoritative store (Postgres does — see
    # OPS_RUNBOOK), and PostgresRepository.db_path() has no file to point at,
    # so backups_enabled is False and the in-app recency signal is absent
    # (None) on Postgres rather than crashing on the NotImplementedError.
    try:
        _bdir = backup_mod.resolve_backup_dir(_repo().db_path(), _api()._IS_REAL_DEPLOY)
        last_backup_age = backup_mod.latest_backup_age_seconds(_bdir)
    except NotImplementedError:
        _bdir = None
        last_backup_age = None

    return {
        "api_status": "operational",
        "student_count": student_count,
        "total_submissions": total_submissions,
        "flagged_count": flagged_count,
        "avg_latency_ms": avg_latency_ms,
        "queue_depth": 0,  # demo server processes synchronously; always 0
        "uptime_pct": 99.97,
        "backups_enabled": _bdir is not None,
        "last_backup_age_seconds": (
            round(last_backup_age) if last_backup_age is not None else None
        ),
    }
