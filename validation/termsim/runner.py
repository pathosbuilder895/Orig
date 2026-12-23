"""Replay TermSim events through the live FastAPI routes."""
from __future__ import annotations

import fcntl
import hashlib
import os
import uuid
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from original.principal import mint_principal_token


def install_vector_cache(cache_dir: Path) -> None:
    """Patch only the harness route bindings; production extraction is untouched."""
    from original.constants import BASE_FEATURE_DIM
    from original.features.pipeline import feature_vector as extract
    from original.routers import students_baseline, students_scoring

    cache_dir.mkdir(parents=True, exist_ok=True)

    def cached(text: str, keystroke_data=None):
        # Behavioral features are request-specific and deliberately bypassed.
        if keystroke_data:
            return extract(text, keystroke_data=keystroke_data)
        key = hashlib.sha256(f"{BASE_FEATURE_DIM}\0{text}".encode()).hexdigest()
        path = cache_dir / f"{key}.npy"
        lock_path = cache_dir / f"{key}.lock"
        with lock_path.open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if path.exists():
                return np.load(path)
            vector = extract(text)
            temporary = path.with_suffix(".tmp.npy")
            np.save(temporary, vector)
            temporary.replace(path)
            return vector

    students_baseline.feature_vector = cached
    students_scoring.feature_vector = cached


def isolated_postgres_url(base_url: str, cell: str) -> str:
    """Create a database of this run's own for one cell on the server behind
    ``base_url`` and return its URL. Cells run in parallel worker processes,
    and separate runs (parallel worktrees) share one local server; a shared
    database would interleave their tenants, and a fixed per-cell name let
    one run DROP another's mid-run. So each call gets
    ``termsim_<cell>_<pid>_<hex8>``. Pair it with drop_isolated_postgres_db;
    only SIGKILL leaves one behind, safe to drop once its <pid> has exited."""
    import sqlalchemy

    dbname = f"termsim_{cell.replace('-', '_')}_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    if len(dbname.encode()) > 63:  # Postgres would silently truncate it
        raise ValueError(f"cell name too long for a database name: {cell!r}")
    engine = sqlalchemy.create_engine(base_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(sqlalchemy.text(f'CREATE DATABASE "{dbname}"'))
    finally:
        engine.dispose()
    return base_url.rsplit("/", 1)[0] + "/" + dbname


def drop_isolated_postgres_db(base_url: str, cell_url: str) -> None:
    """Drop a database isolated_postgres_url created, connecting through
    ``base_url``. Refuses any other name, so a mixed-up URL cannot drop the
    shared database."""
    import sqlalchemy

    dbname = cell_url.rsplit("/", 1)[1]
    if not dbname.startswith("termsim_"):
        raise ValueError(f"not a TermSim cell database: {dbname!r}")
    engine = sqlalchemy.create_engine(base_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            # FORCE (Postgres 13+) ends connections a pool may still hold open.
            conn.execute(sqlalchemy.text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
    finally:
        engine.dispose()


def create_postgres_schema() -> None:
    """Create the live schema on whatever DATABASE_URL now points at."""
    from original.db import postgres_session
    from original.db.models.live import LiveBase

    postgres_session.reset_engine()
    LiveBase.metadata.create_all(bind=postgres_session.get_engine())


def _is_near_copy(response) -> bool:
    """A 409 that refuses a near copy of a paper on file, not a drift hold."""
    return response.status_code == 409 and "near_copy" in response.json()


def run_events(
    client, events: list[dict], text_for: Callable[[dict], str], accrete=False
) -> list[dict]:
    """Execute an already-generated script; no scoring internals are called."""
    output = []
    baseline_counts: dict[str, int] = {}
    headers: dict[str, dict[str, str]] = {}
    start = date(2026, 1, 12)
    for event in events:
        text = text_for(event)
        submitted_at = (start + timedelta(weeks=event["week"])).isoformat()
        student = event["student"]
        tenant = event["tenant"]
        if tenant not in headers:
            client.post(
                "/tenants",
                json={
                    "tenant_id": tenant,
                    "name": f"TermSim {tenant}",
                    "environment": "demo",
                    # New Postgres tenants default to Bluebook only (alembic
                    # a7d3c9e1b5f2); the harness drives Original routes.
                    "products": ["original", "bluebook"],
                },
            )
            token = mint_principal_token(f"prof-{tenant}", "professor", tenant)
            headers[tenant] = {"Authorization": f"Bearer {token}"}
        if event["kind"] == "baseline":
            response = client.post(
                f"/students/{student}/baseline",
                json={"text": text, "provenance": "verified", "submitted_at": submitted_at},
                headers=headers[tenant],
            )
            # 202/409 are the drift gate holding the upload — a legitimate
            # deployment outcome this harness exists to measure, not an error.
            if response.status_code not in (200, 202, 409):
                raise RuntimeError(f"baseline HTTP {response.status_code}: {response.text}")
            near_copy = _is_near_copy(response)
            # None: the drift gate never read it.
            held = None if near_copy else response.status_code != 200
            if held is False:
                baseline_counts[student] = baseline_counts.get(student, 0) + 1
            row = dict(event)
            row["drift_gate_held"] = held
            if near_copy:
                row["near_copy_refused"] = True
            output.append(row)
            continue

        response = client.post(
            f"/students/{student}/score",
            json={"text": text, "submission_id": f"termsim-{student}-{event['week']}",
                  "submitted_at": submitted_at},
            headers=headers[tenant],
        )
        if response.status_code != 200:
            raise RuntimeError(f"score HTTP {response.status_code}: {response.text}")
        payload = response.json()
        llr = payload["authorship"].get("llr_deviation_score")
        row = dict(event)
        row.update(
            {
                "action": payload["recommendation"]["action"],
                "deviation_score": payload["authorship"]["deviation_score"],
                "llr_deviation_score": llr,
                "typicality_n": payload.get("typicality_n"),
                "typicality_abstained": not bool(payload.get("typicality_n")),
                "topic_distance": payload.get("topic_distance"),
                "inflation_fired": payload.get("topic_inflation_applied"),
                "null_abstained": llr is None,
                "fused_abstained": payload.get("fused_score") is None,
                "baseline_count": baseline_counts.get(student, 0),
            }
        )
        output.append(row)
        # Accrete-mode adds only ACCEPTED submissions (nothing at
        # schedule_conversation or above) — a deployment would not fold a
        # flagged submission into the very baseline it was flagged against.
        # The baseline route's own drift gate still gets the final word.
        if accrete and row["action"] in ("no_action", "monitor"):
            upload = client.post(
                f"/students/{student}/baseline",
                json={"text": text, "provenance": "verified", "submitted_at": submitted_at},
                headers=headers[tenant],
            )
            if upload.status_code not in (200, 202, 409):
                raise RuntimeError(
                    f"accrete HTTP {upload.status_code}: {upload.text}"
                )
            near_copy = _is_near_copy(upload)
            # None: the drift gate never read it.
            held = None if near_copy else upload.status_code != 200
            if held is False:
                baseline_counts[student] = baseline_counts.get(student, 0) + 1
            accrete_row = dict(event)
            accrete_row.update({"kind": "accrete", "drift_gate_held": held})
            if near_copy:
                accrete_row["near_copy_refused"] = True
            output.append(accrete_row)
    return output
