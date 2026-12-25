"""Pins the launch shape of render.yaml (docs/BLUEBOOK_LAUNCH_CHECKLIST.md).

A blueprint is deployed by clicking, not by CI, so nothing else would notice
an edit that reattaches the SQLite disk, skips migrations, or commits a
secret's value."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

BLUEPRINT = yaml.safe_load((Path(__file__).resolve().parents[1] / "render.yaml").read_text())
SERVICES = {s["name"]: s for s in BLUEPRINT["services"]}
SECRETS = {
    "SECRET_KEY",
    "MAINTENANCE_TOKEN",
    "SENDGRID_API_KEY",
    "SENTRY_DSN",
    "LTI_PRIVATE_KEY",
    "BBOOK_EXTERNAL_SECRET",
    "BACKUP_OFFBOX_ACCESS_KEY_ID",
    "BACKUP_OFFBOX_SECRET_ACCESS_KEY",
    "BACKUP_ENCRYPTION_KEY",
}


def _env(service: str) -> dict[str, dict]:
    return {e["key"]: e for e in SERVICES[service].get("envVars", [])}


def test_pilot_runs_on_managed_postgres_and_migrates_before_each_deploy():
    pilot = SERVICES["original-pilot"]
    env = _env("original-pilot")
    assert env["REPO_BACKEND"]["value"] == "postgres"
    assert env["DATABASE_URL"]["fromDatabase"]["name"] == "original-db"
    assert pilot["preDeployCommand"] == "alembic upgrade head"
    assert "disk" not in pilot
    assert "requirements-pilot.lock.txt" in pilot["buildCommand"]
    # The build installs only that lockset, so it must carry the migrator.
    lockset = (Path(__file__).resolve().parents[1] / "requirements-pilot.lock.txt").read_text()
    assert re.search(r"^alembic==", lockset, flags=re.MULTILINE)
    assert env["ORIGINAL_ENV"]["value"] == "pilot"
    assert [d["name"] for d in BLUEPRINT["databases"]] == ["original-db"]
    assert BLUEPRINT["databases"][0]["plan"] != "free"  # free Postgres expires


def test_pilot_runs_one_worker_on_one_instance():
    """T-18: the login throttle (original/routers/_shared.py), the tenant
    environment cache (principal._ENV_CACHE) and the genre-stats caches
    (store._GENRE_STATS_CACHE, PostgresRepository._genre_stats_cache) all
    live in process memory and assume one uvicorn worker. If this fails, a
    second worker or instance would give each its own copy of all three, so
    fix those first (docs/testing/07-performance-reliability.md §4)."""
    command = SERVICES["original-pilot"]["startCommand"].split()
    assert not [a for a in command if a in ("-w", "--workers") or a.startswith("--workers=")]
    for name, service in SERVICES.items():
        assert "numInstances" not in service, name
        assert "scaling" not in service, name
        assert "WEB_CONCURRENCY" not in _env(name), name


def test_launch_settings_are_declared_for_the_dashboard():
    env = _env("original-pilot")
    for key in ("SENDGRID_API_KEY", "MAIL_FROM", "PUBLIC_BASE_URL", "SENTRY_DSN"):
        assert env[key].get("sync") is False, key


def test_classroom_release_does_not_enable_research_scoring():
    env = _env("original-pilot")
    for key in (
        "CONTEXT_MANIFEST_ENABLED", "ADAPTIVE_WEIGHTS_ENABLED",
        "STYLE_AUTHORSHIP_ENABLED", "FUSED_SCORE_ENABLED",
        "FUSED_SCORE_SHADOW", "LONGITUDINAL_DRIFT_ENABLED",
    ):
        assert env[key]["value"] == "0", key


def test_pilot_pins_the_null_model_off():
    # run.py --demo setdefaults NULL_MODEL=impostor; only an explicit value
    # here keeps the impostor pool (and LLR_ACTION_MODE=gate's action change)
    # off the pilot.
    assert _env("original-pilot")["NULL_MODEL"]["value"] == "none"


def test_pilot_turns_on_the_staff_only_explainability():
    # ADR-013: report-only and staff-only, so on for the pilot (and on by
    # default in code since 2026-11; only "0"/"off"/"false"/"no" turn it off).
    env = _env("original-pilot")
    assert env["EVIDENCE_PASSAGES_ENABLED"]["value"] == "1"
    assert env["PRELIMINARY_SCORE_ENABLED"]["value"] == "1"


def test_pilot_keeps_its_memory_down_on_starter():
    assert SERVICES["original-pilot"]["plan"] == "starter"
    assert _env("original-pilot")["MALLOC_ARENA_MAX"]["value"] == "2"


def test_pilot_runs_the_class_reading_and_the_repaired_counting():
    # Owner decisions 2026-12-24 and 2026-12-25. New papers must be counted the way
    # scores ask for, or one upload sends that student back to the first counting.
    from original import class_reading
    from original.features import feature_flags

    env = {k: _env("original-pilot")[k]["value"] for k in (
        "CLASS_READING", "FEATURE_SET", "UPLOAD_ALSO_MEASURE",
    )}
    assert env["CLASS_READING"] == "on"
    with pytest.MonkeyPatch.context() as m:
        for key, value in env.items():
            m.setenv(key, value)
        assert class_reading.mode() == "on"
        assert feature_flags.requested_measurement() == "fs3"
        assert feature_flags.upload_also_measure() == "fs3"


def test_pilot_drift_gate_is_advisory_for_the_alpha():
    # A held baseline paper had no override; the alpha needs every approved
    # paper in (original/routers/_shared.py drift_gate_advisory).
    assert _env("original-pilot")["DRIFT_GATE"]["value"] == "advisory"


@pytest.mark.parametrize("service", sorted(SERVICES))
def test_no_secret_value_is_committed(service):
    for key, entry in _env(service).items():
        if key in SECRETS:
            assert "value" not in entry, f"{service}:{key}"
            if service == "original-pilot" and key in {"SECRET_KEY", "MAINTENANCE_TOKEN"}:
                assert entry.get("generateValue") is True and "sync" not in entry
            else:
                assert entry.get("sync") is False, f"{service}:{key}"


def test_backup_job_fails_loudly_when_unconfigured():
    job = SERVICES["original-pg-backup"]
    assert job["type"] == "cron"
    assert job["startCommand"] == "python scripts/pg_backup_offbox.py --require-upload"
    assert _env("original-pg-backup")["DATABASE_URL"]["fromDatabase"]["name"] == "original-db"


def test_backup_job_requires_an_encryption_key():
    assert _env("original-pg-backup")["BACKUP_ENCRYPTION_KEY"].get("sync") is False


def test_deferred_lti_is_not_configured_on_the_pilot():
    """Canvas/LTI is deferred: the blueprint must not invite an operator to
    fill in keys that would make /lti/* launches live."""
    env = _env("original-pilot")
    assert not [key for key in env if key.startswith("LTI_")]


def test_pilot_is_invitation_only():
    assert _env("original-pilot")["SELF_SERVE_SIGNUP"]["value"] == "0"


def test_teacher_demo_is_a_separate_static_site():
    demo = SERVICES["bluebook-teacher-demo"]
    assert demo["runtime"] == "static"
    assert demo["buildCommand"] == "bash scripts/build_teacher_demo_site.sh dist-teacher-demo"
    assert demo["staticPublishPath"] == "./dist-teacher-demo"
    assert _env("bluebook-teacher-demo") == {
        "SKIP_INSTALL_DEPS": {"key": "SKIP_INSTALL_DEPS", "value": "true"}
    }


def test_blueprint_holds_only_the_pilot_and_its_teacher_demo():
    """The Original public demo (demo/seed.db, research flags on) is retired
    from this blueprint: nothing it deploys may boot on the synthetic seed."""
    assert sorted(SERVICES) == ["bluebook-teacher-demo", "original-pg-backup", "original-pilot"]
    for name in SERVICES:
        assert _env(name).get("ORIGINAL_DB", {}).get("value") != "demo/seed.db", name


def test_launch_checklist_lists_exactly_the_blueprint_resources():
    root = Path(__file__).resolve().parents[1]
    checklist = (root / "docs/BLUEBOOK_LAUNCH_CHECKLIST.md").read_text()
    table = checklist.split("| Render resource |", 1)[1].split("\n\n", 1)[0]
    listed = re.findall(r"^\| `([a-z0-9-]+)` \|", table, flags=re.MULTILINE)
    declared = [s["name"] for s in BLUEPRINT["services"]]
    declared += [d["name"] for d in BLUEPRINT["databases"]]
    assert sorted(listed) == sorted(declared)
