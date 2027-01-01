"""
tests/test_repository_contract.py — Repository contract suite (ADR-002 / WS-6 P1).

These assertions exercise the ``Repository`` protocol (original/repository.py)
purely through its public interface — no reaching into ``store._get_conn()``,
``store._escape_like()``, or other SQLite-only internals. That's what makes
this suite backend-agnostic: the same assertions run unchanged against
``SqliteRepository`` and ``PostgresRepository`` (WS-6 P3) — see the
``BACKENDS`` list below. The postgres parametrization is marked
``@pytest.mark.postgres`` and skips cleanly when no Postgres instance is
reachable (``_postgres_available()``), so this file is safe to run in any
sandbox: `pytest -m "not postgres"` to skip it explicitly, or just run
normally and let it self-skip when ``DATABASE_URL`` isn't set.

Formerly two hand-maintained files (test_store_tenants.py's tenant/roster
classes, test_store_fidelity.py's fidelity/genre-stats/delete classes) that
called ``store.*`` directly. Folded into one parametrizable suite per WS-6 P1
deliverable #3, so a dialect bug shows up once instead of drifting between
two copies of the same assertion. Tests that inherently poke SQLite
internals (LIKE-escaping, raw SQL row manipulation) stayed behind in
test_store_tenants.py / test_store_fidelity.py — they test an implementation
detail, not something a Repository contract can promise.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from original.constants import FEATURE_DIM, GENRE_UNKNOWN
from original.context.manifest import ContextManifest
from original.quantum.state import BaselineSample, StudentState
from original.repository import PostgresRepository, get_repository, reset_repository

# WS-6 P3: PostgresRepository implements every method except db_path()
# (SQLite-file-specific backup tooling with no Postgres equivalent — see
# test_baseline_requests.py's test_postgres_repo_db_path_has_no_equivalent).
# This parametrization only runs when a Postgres instance is actually
# reachable (see `_postgres_available()` below); it self-skips when
# DATABASE_URL isn't set to a postgresql:// instance, so this file stays
# safe to run in any sandbox. `pytest -m "not postgres"` deselects it
# entirely.
BACKENDS = ["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)]


def _postgres_available() -> bool:
    """True iff DATABASE_URL points at Postgres and it's actually reachable.

    Deliberately checked at fixture-setup time (not import time) so
    monkeypatching DATABASE_URL mid-session (or CI wiring up the service
    container after collection) both work.
    """
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url.startswith("postgresql"):
        return False
    from original.db import postgres_session

    try:
        postgres_session.reset_engine()
        with postgres_session.get_engine().connect():
            return True
    except Exception:
        return False


@pytest.fixture(params=BACKENDS)
def repo(request, store_reset):
    """A Repository instance, isolated per test. Parametrized over backends."""
    reset_repository()
    if request.param == "sqlite":
        yield get_repository()
    elif request.param == "postgres":
        if not _postgres_available():
            # "uninformative" is load-bearing, not decoration: if a future
            # @pytest.mark.blocker test is parametrized over BACKENDS,
            # scripts/known_red.py exits 1 on a blocker test skipped without
            # that word — a bare skip is indistinguishable from dodging the
            # known-red policy. An unreachable Postgres is exactly the plan's
            # third value: the arm was not measured, which is neither a pass
            # nor a fail. (T-08, which used to carry that marker here, was
            # closed and unmarked — kept as documentation of the pattern.)
            pytest.skip(
                "uninformative — no reachable Postgres; set DATABASE_URL to a "
                "postgresql:// instance to run the WS-6 P3 contract tests "
                "against it"
            )
        from original.db import postgres_session
        from original.db.models.live import LiveBase

        engine = postgres_session.get_engine()
        LiveBase.metadata.create_all(bind=engine)
        # Isolate this test: wipe every table (children before parents, per
        # LiveBase.metadata.sorted_tables' dependency order reversed) rather
        # than dropping/recreating the schema on every test for speed.
        with engine.begin() as conn:
            for table in reversed(LiveBase.metadata.sorted_tables):
                conn.execute(table.delete())
        yield PostgresRepository()
    else:
        pytest.skip(f"backend {request.param!r} not implemented yet")
    reset_repository()


def _make_state(student_id: str, n: int = 1, genre: str | None = None) -> StudentState:
    state = StudentState(student_id=student_id)
    rng = np.random.default_rng(abs(hash(student_id)) % (2**31))
    for i in range(n):
        state.add_sample(
            BaselineSample(
                text="Sample text for repository contract testing.",
                vector=rng.random(FEATURE_DIM).astype(np.float64),
                provenance="instructor_verified",
                auth_weight=1.0,
                assignment=f"A{i}",
                genre=genre,
            )
        )
    return state


def _seed_manifest(repo, submission_id: str, student_id: str, action: str = "no_action", created_at: str = "2026-01-01T00:00:00Z"):
    repo.put_manifest(
        submission_id=submission_id,
        student_id=student_id,
        manifest={"created_at": created_at},
        divergence_score=0.2,
        action=action,
    )


# ── Tenant registry CRUD ──────────────────────────────────────────────────────


class TestTenantRegistry:
    def test_put_and_get(self, repo):
        repo.put_tenant(
            "sem-dallas", "Dallas Seminary", environment="pilot", meta={"contact": "reg@dts.edu"}
        )
        t = repo.get_tenant("sem-dallas")
        assert t["name"] == "Dallas Seminary"
        assert t["environment"] == "pilot"
        assert t["meta"]["contact"] == "reg@dts.edu"

    def test_get_unknown_returns_none(self, repo):
        assert repo.get_tenant("nobody") is None

    def test_upsert_preserves_id_updates_fields(self, repo):
        repo.put_tenant("sem-x", "Old Name", environment="demo")
        repo.put_tenant("sem-x", "New Name", environment="production")
        t = repo.get_tenant("sem-x")
        assert t["name"] == "New Name"
        assert t["environment"] == "production"

    def test_list_filtered_by_environment(self, repo):
        repo.put_tenant("a", "A", environment="demo")
        repo.put_tenant("b", "B", environment="pilot")
        repo.put_tenant("c", "C", environment="pilot")
        assert len(repo.list_tenants()) == 3
        assert {t["tenant_id"] for t in repo.list_tenants(environment="pilot")} == {"b", "c"}


# ── list_ids_for_tenant ───────────────────────────────────────────────────────


class TestListIdsForTenant:
    def test_prefix_match_only(self, repo):
        repo.put(_make_state("sem:alice"))
        repo.put(_make_state("sem:bob"))
        repo.put(_make_state("other:carol"))
        assert set(repo.list_ids_for_tenant("sem")) == {"sem:alice", "sem:bob"}

    def test_unscoped_ids_excluded(self, repo):
        repo.put(_make_state("sem:alice"))
        repo.put(_make_state("plainid"))  # no tenant prefix
        assert repo.list_ids_for_tenant("sem") == ["sem:alice"]


# ── tenant_stats scoping ──────────────────────────────────────────────────────


class TestTenantStatsScoping:
    def test_basic_counts(self, repo):
        repo.put(_make_state("sem:alice", n=2))
        repo.put(_make_state("sem:bob", n=1))
        _seed_manifest(repo, "sub1", "sem:alice")
        _seed_manifest(repo, "sub2", "sem:alice", action="schedule_conversation")
        _seed_manifest(repo, "sub3", "sem:bob")
        stats = repo.tenant_stats("sem")
        assert stats["student_count"] == 2
        assert stats["sample_count"] == 3  # 2 + 1
        assert stats["submission_count"] == 3
        assert stats["action_counts"]["no_action"] == 2
        assert stats["action_counts"]["schedule_conversation"] == 1

    def test_underscore_tenant_does_not_overcount_sibling(self, repo):
        """
        The core regression this contract must hold on every backend: tenant
        'sem_a' must not count rows belonging to 'semXa' — an unescaped LIKE
        (or equivalent prefix scan) would treat '_' as 'any single char'.
        """
        repo.put(_make_state("sem_a:alice"))
        repo.put(_make_state("semXa:victor"))
        _seed_manifest(repo, "real", "sem_a:alice")
        _seed_manifest(repo, "bleed", "semXa:victor")  # sibling — must NOT be counted

        stats = repo.tenant_stats("sem_a")
        assert stats["student_count"] == 1, "startswith path already exact"
        assert stats["submission_count"] == 1, "prefix scan must be wildcard-safe"

    def test_percent_tenant_does_not_match_everything(self, repo):
        """A tenant_id of '%' must not match every manifest row."""
        repo.put(_make_state("%:alice"))
        _seed_manifest(repo, "a", "%:alice")
        _seed_manifest(repo, "b", "completely:unrelated")
        stats = repo.tenant_stats("%")
        assert stats["submission_count"] == 1

    def test_empty_tenant_zero_counts(self, repo):
        stats = repo.tenant_stats("ghost")
        assert stats["student_count"] == 0
        assert stats["submission_count"] == 0
        assert stats["action_counts"] == {}


# ── delete_tenant_students consistency ────────────────────────────────────────


class TestDeleteTenantStudents:
    def test_bulk_delete_exact_prefix(self, repo):
        repo.put(_make_state("sem:alice"))
        repo.put(_make_state("sem:bob"))
        repo.put(_make_state("other:carol"))
        result = repo.delete_tenant_students("sem")
        assert result["deleted_count"] == 2
        assert result["failed_ids"] == []
        assert repo.list_ids_for_tenant("sem") == []
        assert repo.get("other:carol") is not None  # untouched

    def test_underscore_tenant_does_not_delete_sibling(self, repo):
        repo.put(_make_state("sem_a:alice"))
        repo.put(_make_state("semXa:victor"))
        result = repo.delete_tenant_students("sem_a")
        assert result["deleted_count"] == 1
        assert repo.get("semXa:victor") is not None  # sibling survives


# ── put_fidelity_score / get_authentic_fidelities ────────────────────────────


class TestFidelityScoreRoundtrip:
    def test_empty_returns_empty_list(self, repo):
        assert repo.get_authentic_fidelities("nobody") == []

    def test_stored_authentic_score_returned(self, repo):
        repo.put_fidelity_score("sub-001", "student-A", 0.85, is_authentic=True)
        result = repo.get_authentic_fidelities("student-A")
        assert len(result) == 1
        assert abs(result[0] - 0.85) < 1e-6

    def test_non_authentic_score_not_returned(self, repo):
        repo.put_fidelity_score("sub-002", "student-A", 0.30, is_authentic=False)
        assert repo.get_authentic_fidelities("student-A") == []

    def test_mixed_authenticity_only_authentic_returned(self, repo):
        repo.put_fidelity_score("sub-A1", "student-B", 0.90, is_authentic=True)
        repo.put_fidelity_score("sub-A2", "student-B", 0.25, is_authentic=False)
        repo.put_fidelity_score("sub-A3", "student-B", 0.80, is_authentic=True)
        result = repo.get_authentic_fidelities("student-B")
        assert len(result) == 2
        assert all(f > 0.5 for f in result)

    def test_scores_isolated_by_student(self, repo):
        repo.put_fidelity_score("sub-X1", "student-X", 0.70, is_authentic=True)
        repo.put_fidelity_score("sub-Y1", "student-Y", 0.60, is_authentic=True)
        assert len(repo.get_authentic_fidelities("student-X")) == 1
        assert len(repo.get_authentic_fidelities("student-Y")) == 1

    def test_insert_or_replace_deduplicates_by_submission_id(self, repo):
        repo.put_fidelity_score("sub-DUP", "student-C", 0.50, is_authentic=True)
        repo.put_fidelity_score("sub-DUP", "student-C", 0.75, is_authentic=True)
        result = repo.get_authentic_fidelities("student-C")
        assert len(result) == 1
        assert abs(result[0] - 0.75) < 1e-6

    def test_limit_respected(self, repo):
        for i in range(10):
            repo.put_fidelity_score(f"sub-L{i}", "student-D", 0.5 + i * 0.02, is_authentic=True)
        result = repo.get_authentic_fidelities("student-D", limit=5)
        assert len(result) == 5


# ── update_fidelity_authenticity ─────────────────────────────────────────────


class TestUpdateFidelityAuthenticity:
    def test_flip_authentic_to_non_authentic(self, repo):
        repo.put_fidelity_score("sub-F1", "student-E", 0.80, is_authentic=True)
        assert len(repo.get_authentic_fidelities("student-E")) == 1
        repo.update_fidelity_authenticity("sub-F1", False)
        assert repo.get_authentic_fidelities("student-E") == []

    def test_flip_non_authentic_to_authentic(self, repo):
        repo.put_fidelity_score("sub-F2", "student-F", 0.40, is_authentic=False)
        assert repo.get_authentic_fidelities("student-F") == []
        repo.update_fidelity_authenticity("sub-F2", True)
        result = repo.get_authentic_fidelities("student-F")
        assert len(result) == 1
        assert abs(result[0] - 0.40) < 1e-6

    def test_no_op_when_submission_not_found(self, repo):
        repo.update_fidelity_authenticity("sub-GHOST", False)  # no row — must not raise

    def test_confirm_authentic_stays_authentic(self, repo):
        repo.put_fidelity_score("sub-F3", "student-G", 0.88, is_authentic=True)
        repo.update_fidelity_authenticity("sub-F3", True)
        assert len(repo.get_authentic_fidelities("student-G")) == 1


# ── get_genre_stats ───────────────────────────────────────────────────────────


# Every _make_state id in this class is an unscoped/legacy-flat id (no ":"),
# so tenant_of(...) is None for all of them — hence the `None` tenant
# argument throughout. See TestGetGenreStatsTenantIsolation below for the
# scoped-id case.
class TestGetGenreStats:
    def test_returns_none_with_no_students(self, repo):
        assert repo.get_genre_stats("argumentative_essay", None, None) is None

    def test_returns_none_with_fewer_than_5_samples(self, repo):
        for i in range(4):
            repo.put(_make_state(f"student-G{i}", n=1, genre="argumentative_essay"))
        assert repo.get_genre_stats("argumentative_essay", None, None) is None

    def test_returns_stats_with_enough_samples(self, repo):
        for i in range(6):
            repo.put(_make_state(f"student-H{i}", n=1, genre="lab_report"))
        result = repo.get_genre_stats("lab_report", None, None)
        assert result is not None
        assert "mean" in result and "std" in result and "n_samples" in result
        assert result["n_samples"] == 6
        assert result["mean"].shape == (FEATURE_DIM,)
        assert result["std"].shape == (FEATURE_DIM,)

    def test_std_floored_at_005(self, repo):
        for i in range(6):
            repo.put(_make_state(f"student-I{i}", n=1, genre="theology_paper"))
        result = repo.get_genre_stats("theology_paper", None, None)
        assert result is not None
        assert float(np.min(result["std"])) >= 0.005

    def test_repeated_calls_are_stable(self, repo):
        # Identity (`r1 is r2`) is deliberately NOT asserted: the cache holds
        # the pool grouped by student, not the finished stats, so that one
        # scan serves every student's leave-one-out view. Each call therefore
        # builds a fresh dict. That the scan itself is cached is a store-level
        # detail, asserted in test_store_fidelity.py against
        # store._GENRE_STATS_CACHE; what the Repository contract promises is
        # that repeated calls agree.
        for i in range(6):
            repo.put(_make_state(f"student-J{i}", n=1, genre="sermon"))
        r1 = repo.get_genre_stats("sermon", None, None)
        r2 = repo.get_genre_stats("sermon", None, None)
        assert r1 is not None and r2 is not None
        assert r1["n_samples"] == r2["n_samples"]
        assert np.array_equal(r1["mean"], r2["mean"])
        assert np.array_equal(r1["std"], r2["std"])

    def test_cache_busted_after_put(self, repo):
        for i in range(6):
            repo.put(_make_state(f"student-K{i}", n=1, genre="exegesis"))
        r1 = repo.get_genre_stats("exegesis", None, None)
        assert r1 is not None
        repo.put(_make_state("student-K6", n=1, genre="exegesis"))
        r2 = repo.get_genre_stats("exegesis", None, None)
        assert r2 is not None
        assert r2["n_samples"] == 7

    def test_none_genre_samples_not_counted_for_named_genre(self, repo):
        for i in range(6):
            repo.put(_make_state(f"student-L{i}", n=1, genre=None))
        assert repo.get_genre_stats("argumentative_essay", None, None) is None

    def test_wrong_genre_not_counted(self, repo):
        for i in range(6):
            repo.put(_make_state(f"student-M{i}", n=1, genre="rhetoric"))
        assert repo.get_genre_stats("different_genre", None, None) is None

    def test_genre_unknown_abstains_even_with_enough_samples(self, repo):
        # GENRE_UNKNOWN ("unknown") is the v2 resolver's abstention, not a
        # genre — pooling every unclassified sample together would rebuild
        # the "correspondence" dumping ground under a new name. Six
        # students clears both floors (MIN_GENRE_VECTORS=5,
        # MIN_GENRE_STUDENTS=3) trivially, same as
        # test_returns_stats_with_enough_samples above, so a None result
        # here can only come from the explicit GENRE_UNKNOWN guard, not
        # from an underpopulated pool. PostgresRepository was missing this
        # guard entirely until Part 1/Task 5 of the persistence
        # branch-coverage sweep — this test is what caught it.
        for i in range(6):
            repo.put(_make_state(f"student-N{i}", n=1, genre=GENRE_UNKNOWN))
        assert repo.get_genre_stats(GENRE_UNKNOWN, None, None) is None


# ── get_genre_stats distinct-student floor ───────────────────────────────────
#
# MIN_GENRE_VECTORS alone bounds how MANY vectors a prior rests on, not how
# many PEOPLE. Tenant-scoping shrank each pool enough that genre matching no
# longer bounds concentration on its own, so one prolific student's samples
# could stand in for a whole tenant's "population" prior — and then that same
# student's cold-start submissions would be scored against a distribution
# built from their own writing. MIN_GENRE_STUDENTS mirrors null_pool.py's
# MIN_IMPOSTOR_STUDENTS (3) for exactly the same reason.


class TestGetGenreStatsStudentFloor:
    def test_single_prolific_student_cannot_form_a_prior(self, repo):
        # 6 vectors — clears MIN_GENRE_VECTORS — but from one person.
        repo.put(_make_state("student-SF0", n=6, genre="sermon"))
        assert repo.get_genre_stats("sermon", None, None) is None

    def test_two_students_still_below_the_student_floor(self, repo):
        # 6 vectors, 2 contributing students: vector floor met, student floor not.
        repo.put(_make_state("student-SF1", n=3, genre="exegesis"))
        repo.put(_make_state("student-SF2", n=3, genre="exegesis"))
        assert repo.get_genre_stats("exegesis", None, None) is None

    def test_three_students_clear_both_floors(self, repo):
        repo.put(_make_state("student-SF3", n=2, genre="homiletics"))
        repo.put(_make_state("student-SF4", n=2, genre="homiletics"))
        repo.put(_make_state("student-SF5", n=2, genre="homiletics"))
        result = repo.get_genre_stats("homiletics", None, None)
        assert result is not None
        assert result["n_samples"] == 6

    def test_students_are_counted_per_genre_not_overall(self, repo):
        # 3 students exist, but only one wrote in this genre. The other two
        # must not lift it over the student floor.
        repo.put(_make_state("student-SF6", n=6, genre="canon_law"))
        repo.put(_make_state("student-SF7", n=2, genre="something_else"))
        repo.put(_make_state("student-SF8", n=2, genre="another_thing"))
        assert repo.get_genre_stats("canon_law", None, None) is None

    def test_unverified_samples_count_toward_neither_floor(self, repo):
        # An auth_weight=0 sample must not make its owner a contributing
        # student, nor its vector count toward n_samples.
        for i in range(3):
            repo.put(_make_state(f"student-SF9{i}", n=2, genre="rhetoric"))
        unverified = StudentState(student_id="student-SF-unverified")
        unverified.add_sample(
            BaselineSample(
                text="unverified",
                vector=np.random.default_rng(1).random(FEATURE_DIM).astype(np.float64),
                provenance="unverified",
                auth_weight=0.0,
                genre="rhetoric",
            )
        )
        repo.put(unverified)
        result = repo.get_genre_stats("rhetoric", None, None)
        assert result is not None
        assert result["n_samples"] == 6  # not 7


# ── get_genre_stats self-exclusion ───────────────────────────────────────────
#
# The prior is meant to be the POPULATION distribution a student is compared
# against. Including the student's own baselines in it double-counts them:
# scoring.score() blends the student's own mean toward the prior, so a prior
# containing that student is partly a blend toward themselves, which damps the
# very correction the prior exists to make. null_pool.build_impostor_stats
# already excludes claimed_student_id for the same reason. Tenant-scoping made
# this sharper — in a small same-tenant pool the student can be a large
# fraction of "their own" prior.
#
# Both floors are re-checked against what REMAINS after the exclusion.


class TestGetGenreStatsSelfExclusion:
    def test_scored_students_own_samples_are_excluded(self, repo):
        # 4 students x 2 = 8 vectors. Excluding one leaves 6 across 3 students.
        for i in range(4):
            repo.put(_make_state(f"student-SX{i}", n=2, genre="sermon"))
        result = repo.get_genre_stats("sermon", None, "student-SX0")
        assert result is not None
        assert result["n_samples"] == 6

    def test_exclude_none_pools_everyone(self, repo):
        for i in range(4):
            repo.put(_make_state(f"student-SY{i}", n=2, genre="sermon"))
        result = repo.get_genre_stats("sermon", None, None)
        assert result is not None
        assert result["n_samples"] == 8

    def test_exclusion_can_drop_the_pool_below_the_vector_floor(self, repo):
        # 3 students x 2 = 6 vectors; removing one leaves 4 < MIN_GENRE_VECTORS.
        for i in range(3):
            repo.put(_make_state(f"student-SZ{i}", n=2, genre="exegesis"))
        assert repo.get_genre_stats("exegesis", None, None) is not None
        assert repo.get_genre_stats("exegesis", None, "student-SZ0") is None

    def test_exclusion_can_drop_the_pool_below_the_student_floor(self, repo):
        # 2 peers x 3 = 6 vectors, plus the scored student's 1 = 7 across 3
        # students. Excluding the scored student leaves 6 vectors (clears the
        # vector floor) but only 2 students — so the STUDENT floor is what
        # rejects it. Isolates that floor from the vector floor.
        repo.put(_make_state("student-TA0", n=3, genre="homiletics"))
        repo.put(_make_state("student-TA1", n=3, genre="homiletics"))
        repo.put(_make_state("student-TA2", n=1, genre="homiletics"))
        assert repo.get_genre_stats("homiletics", None, None) is not None
        assert repo.get_genre_stats("homiletics", None, "student-TA2") is None

    def test_a_prolific_student_cannot_drag_their_own_prior(self, repo):
        # The statistical point of the change: student-TB0's 20 samples must
        # not shape the distribution TB0 is then scored against.
        repo.put(_make_state("student-TB0", n=20, genre="canon_law"))
        for i in range(1, 4):
            repo.put(_make_state(f"student-TB{i}", n=2, genre="canon_law"))
        with_self = repo.get_genre_stats("canon_law", None, None)
        without_self = repo.get_genre_stats("canon_law", None, "student-TB0")
        assert with_self is not None and without_self is not None
        assert with_self["n_samples"] == 26
        assert without_self["n_samples"] == 6
        # The excluded pool is a genuinely different distribution, not the
        # same numbers with a smaller count.
        assert not np.allclose(with_self["mean"], without_self["mean"])

    def test_cache_is_keyed_per_excluded_student(self, repo):
        # A cache keyed only on (tenant, genre) would serve the first
        # caller's pool to the next student asking — handing a student a
        # prior that still contains their own writing.
        for i in range(4):
            repo.put(_make_state(f"student-TC{i}", n=2, genre="rhetoric"))
        a = repo.get_genre_stats("rhetoric", None, "student-TC0")
        b = repo.get_genre_stats("rhetoric", None, "student-TC1")
        full = repo.get_genre_stats("rhetoric", None, None)
        assert a is not None and b is not None and full is not None
        assert full["n_samples"] == 8
        assert a["n_samples"] == b["n_samples"] == 6
        assert not np.allclose(a["mean"], b["mean"])
        # ... and again now that all three keys are warm.
        assert repo.get_genre_stats("rhetoric", None, "student-TC0")["n_samples"] == 6
        assert repo.get_genre_stats("rhetoric", None, None)["n_samples"] == 8

    def test_excluding_an_unknown_student_is_a_no_op(self, repo):
        for i in range(3):
            repo.put(_make_state(f"student-TD{i}", n=2, genre="sermon"))
        assert repo.get_genre_stats("sermon", None, "nobody")["n_samples"] == 6

    def test_exclusion_is_scoped_to_the_tenant_too(self, repo):
        # A same-local-name student in another tenant must be unaffected —
        # exclusion matches the full scoped id, not a bare local name.
        for i in range(4):
            repo.put(_make_state(f"seminary-a:student-{i}", n=2, genre="sermon"))
        for i in range(4):
            repo.put(_make_state(f"seminary-b:student-{i}", n=2, genre="sermon"))
        a = repo.get_genre_stats("sermon", "seminary-a", "seminary-a:student-0")
        b = repo.get_genre_stats("sermon", "seminary-b", "seminary-a:student-0")
        assert a is not None and b is not None
        assert a["n_samples"] == 6  # one of its own removed
        assert b["n_samples"] == 8  # untouched: different tenant


# ── get_genre_stats tenant isolation ─────────────────────────────────────────
#
# get_genre_stats takes a required `tenant` argument and scopes the
# aggregation to it — mirroring null_pool.py's build_impostor_stats, which
# resolves tenant_of(claimed_student_id) and pools only same-tenant peers,
# never cross-tenant (FERPA isolation, the same rule as every other
# tenant-scoped read in this codebase). tenant=None is the legacy-flat pool
# (ids with no ":"), which is its own distinct cohort — never merged into a
# real tenant's, and never fed by one.


class TestGetGenreStatsTenantIsolation:
    def test_other_tenants_samples_never_pooled(self, repo):
        # 6 authenticated "sermon" samples at seminary-a, zero at seminary-b.
        # seminary-b must see no prior at all — not a prior built from
        # seminary-a's students.
        for i in range(6):
            repo.put(_make_state(f"seminary-a:student-{i}", n=1, genre="sermon"))
        assert repo.get_genre_stats("sermon", "seminary-a", None) is not None
        assert repo.get_genre_stats("sermon", "seminary-b", None) is None

    def test_pools_are_disjoint_across_tenants(self, repo):
        # Each tenant clears the vector floor on its own. Neither tenant's
        # n_samples may include the other's.
        for i in range(6):
            repo.put(_make_state(f"seminary-a:student-{i}", n=1, genre="exegesis"))
        for i in range(7):
            repo.put(_make_state(f"seminary-b:student-{i}", n=1, genre="exegesis"))
        a = repo.get_genre_stats("exegesis", "seminary-a", None)
        b = repo.get_genre_stats("exegesis", "seminary-b", None)
        assert a is not None and b is not None
        assert a["n_samples"] == 6
        assert b["n_samples"] == 7
        assert not np.allclose(a["mean"], b["mean"])

    def test_cross_tenant_samples_do_not_lift_a_tenant_over_the_floor(self, repo):
        # THE regression this whole change exists to prevent: 4 samples at
        # seminary-a (below the floor of 5) plus 4 at seminary-b must NOT
        # combine into an 8-sample prior for either tenant.
        for i in range(4):
            repo.put(_make_state(f"seminary-a:student-{i}", n=1, genre="lab_report"))
        for i in range(4):
            repo.put(_make_state(f"seminary-b:student-{i}", n=1, genre="lab_report"))
        assert repo.get_genre_stats("lab_report", "seminary-a", None) is None
        assert repo.get_genre_stats("lab_report", "seminary-b", None) is None

    def test_legacy_flat_pool_is_separate_from_scoped_tenants(self, repo):
        # Colon-less (legacy-flat) ids are tenant_of(...) -> None. They form
        # their own cohort and must not feed a real tenant's prior.
        for i in range(6):
            repo.put(_make_state(f"legacy-student-{i}", n=1, genre="theology_paper"))
        assert repo.get_genre_stats("theology_paper", None, None) is not None
        assert repo.get_genre_stats("theology_paper", "seminary-a", None) is None

    def test_scoped_tenant_does_not_feed_the_legacy_flat_pool(self, repo):
        # The converse of the above — the sentinel must not act as a wildcard.
        for i in range(6):
            repo.put(_make_state(f"seminary-a:student-{i}", n=1, genre="rhetoric"))
        assert repo.get_genre_stats("rhetoric", None, None) is None

    def test_cache_is_keyed_per_tenant(self, repo):
        # A cache keyed on genre alone would serve seminary-a's stats to
        # seminary-b on the second call — the leak surviving the filter.
        for i in range(6):
            repo.put(_make_state(f"seminary-a:student-{i}", n=1, genre="homiletics"))
        assert repo.get_genre_stats("homiletics", "seminary-a", None) is not None
        assert repo.get_genre_stats("homiletics", "seminary-b", None) is None
        # ... and again, now that both keys are warm.
        assert repo.get_genre_stats("homiletics", "seminary-a", None) is not None
        assert repo.get_genre_stats("homiletics", "seminary-b", None) is None


# ── get_cohort_stats ─────────────────────────────────────────────────────────
#
# get_genre_stats's genre-agnostic sibling (COHORT_PRIOR_FALLBACK): the SAME
# pool scan and the SAME genre_stats_from_groups arithmetic with the genre
# filter dropped. It therefore takes the same (tenant, exclude_student_id)
# pair and inherits — rather than re-states — tenant isolation, the
# leave-one-out exclusion, both cold-start floors, and n_students. The
# classes below assert that inheritance holds on every backend: a
# hand-rolled second aggregation that quietly skipped any of them is exactly
# the regression this file exists to catch.
#
# Every _make_state id here is unscoped/legacy-flat (no ":"), so tenant_of()
# is None for all of them — hence `get_cohort_stats(None, ...)`; see
# TestGetCohortStatsTenantIsolation for the scoped-id case.


class TestGetCohortStats:
    def test_returns_none_with_no_students(self, repo):
        assert repo.get_cohort_stats(None, None) is None

    def test_returns_none_below_student_floor(self, repo):
        # 2 contributing students, 6 vectors total — still None: student
        # floor (3) not met even though the vector floor (5) is.
        repo.put(_make_state("student-N0", n=3, genre="argumentative_essay"))
        repo.put(_make_state("student-N1", n=3, genre="lab_report"))
        assert repo.get_cohort_stats(None, None) is None

    def test_returns_none_below_vector_floor(self, repo):
        # 3 contributing students but only 3 vectors total — below the
        # vector floor (5) even though the student floor (3) is met.
        repo.put(_make_state("student-O0", n=1, genre="argumentative_essay"))
        repo.put(_make_state("student-O1", n=1, genre="lab_report"))
        repo.put(_make_state("student-O2", n=1, genre=None))
        assert repo.get_cohort_stats(None, None) is None

    def test_returns_stats_with_enough_students_and_vectors(self, repo):
        repo.put(_make_state("student-P0", n=2, genre="argumentative_essay"))
        repo.put(_make_state("student-P1", n=2, genre="lab_report"))
        repo.put(_make_state("student-P2", n=2, genre=None))
        result = repo.get_cohort_stats(None, None)
        assert result is not None
        assert result["n_samples"] == 6
        assert result["mean"].shape == (FEATURE_DIM,)
        assert result["std"].shape == (FEATURE_DIM,)

    def test_reports_n_students_for_the_blend_damping(self, repo):
        # scoring.score() damps the prior's blend weight by n_students. A
        # cohort dict without it would silently take the UNDAMPED path — i.e.
        # a genre-MISmatched fallback prior would be trusted more than the
        # genre-matched prior it stands in for. Exactly backwards.
        for i in range(4):
            repo.put(_make_state(f"student-PN{i}", n=2, genre="a"))
        result = repo.get_cohort_stats(None, None)
        assert result is not None
        assert result["n_students"] == 4

    def test_genre_is_not_filtered(self, repo):
        # Mixed genres (including None) all count toward the cohort — this
        # is exactly what distinguishes get_cohort_stats from get_genre_stats.
        repo.put(_make_state("student-Q0", n=2, genre="sermon"))
        repo.put(_make_state("student-Q1", n=2, genre="exegesis"))
        repo.put(_make_state("student-Q2", n=2, genre=None))
        result = repo.get_cohort_stats(None, None)
        assert result is not None
        assert result["n_samples"] == 6

    def test_cohort_pool_is_not_the_genre_pool(self, repo):
        # Same students, all in DIFFERENT genres: no single genre clears the
        # floors, but the cohort — which ignores genre — does. This is the
        # whole point of the fallback, and it also proves the two share a
        # cache without colliding (genre=None is its own key).
        for i, genre in enumerate(["sermon", "exegesis", "homiletics"]):
            repo.put(_make_state(f"student-QC{i}", n=2, genre=genre))
        assert repo.get_genre_stats("sermon", None, None) is None
        assert repo.get_genre_stats("exegesis", None, None) is None
        cohort = repo.get_cohort_stats(None, None)
        assert cohort is not None
        assert cohort["n_samples"] == 6

    def test_std_floored_at_005(self, repo):
        repo.put(_make_state("student-R0", n=2, genre="a"))
        repo.put(_make_state("student-R1", n=2, genre="b"))
        repo.put(_make_state("student-R2", n=2, genre="c"))
        result = repo.get_cohort_stats(None, None)
        assert result is not None
        assert float(np.min(result["std"])) >= 0.005

    def test_cache_busted_after_put(self, repo):
        repo.put(_make_state("student-T0", n=2, genre="a"))
        repo.put(_make_state("student-T1", n=2, genre="b"))
        repo.put(_make_state("student-T2", n=2, genre="c"))
        r1 = repo.get_cohort_stats(None, None)
        assert r1 is not None
        repo.put(_make_state("student-T3", n=1, genre="d"))
        r2 = repo.get_cohort_stats(None, None)
        assert r2 is not None
        assert r2["n_samples"] == 7

    def test_unverified_samples_never_pooled(self, repo):
        # student-U0 has only an unverified (auth_weight=0) sample — it must
        # not count as a contributing student, nor its vector toward n_samples.
        state = StudentState(student_id="student-U0")
        state.add_sample(
            BaselineSample(
                text="unverified",
                vector=np.random.default_rng(1).random(FEATURE_DIM).astype(np.float64),
                provenance="unverified",
                auth_weight=0.0,
                genre="a",
            )
        )
        repo.put(state)
        repo.put(_make_state("student-U1", n=2, genre="b"))
        repo.put(_make_state("student-U2", n=2, genre="c"))
        repo.put(_make_state("student-U3", n=2, genre="d"))
        result = repo.get_cohort_stats(None, None)
        assert result is not None
        assert result["n_samples"] == 6  # 2+2+2 authenticated only; U0's sample excluded


class TestGetCohortStatsSelfExclusion:
    """Leave-one-out matters MORE for the cohort prior than for the genre
    prior, not less: a tenant-wide pool in a small tenant is precisely where
    one student is a large fraction of "their own" population statistic."""

    def test_scored_students_own_samples_are_excluded(self, repo):
        for i in range(4):
            repo.put(_make_state(f"student-CX{i}", n=2, genre="a"))
        result = repo.get_cohort_stats(None, "student-CX0")
        assert result is not None
        assert result["n_samples"] == 6
        assert result["n_students"] == 3

    def test_a_prolific_student_cannot_drag_their_own_cohort_prior(self, repo):
        repo.put(_make_state("student-CY0", n=20, genre="a"))
        for i in range(1, 4):
            repo.put(_make_state(f"student-CY{i}", n=2, genre="b"))
        with_self = repo.get_cohort_stats(None, None)
        without_self = repo.get_cohort_stats(None, "student-CY0")
        assert with_self is not None and without_self is not None
        assert with_self["n_samples"] == 26
        assert without_self["n_samples"] == 6
        assert not np.allclose(with_self["mean"], without_self["mean"])

    def test_exclusion_can_drop_the_pool_below_a_floor(self, repo):
        # 3 students x 2 = 6 vectors; removing one leaves 4 < the vector floor.
        for i in range(3):
            repo.put(_make_state(f"student-CZ{i}", n=2, genre="a"))
        assert repo.get_cohort_stats(None, None) is not None
        assert repo.get_cohort_stats(None, "student-CZ0") is None

    def test_cache_is_keyed_per_excluded_student(self, repo):
        # A pool cached without regard to the exclusion would hand the next
        # student a prior that still contains their own writing.
        for i in range(4):
            repo.put(_make_state(f"student-CC{i}", n=2, genre="a"))
        a = repo.get_cohort_stats(None, "student-CC0")
        b = repo.get_cohort_stats(None, "student-CC1")
        full = repo.get_cohort_stats(None, None)
        assert a is not None and b is not None and full is not None
        assert full["n_samples"] == 8
        assert a["n_samples"] == b["n_samples"] == 6
        assert not np.allclose(a["mean"], b["mean"])
        # ... and again now that all three keys are warm.
        assert repo.get_cohort_stats(None, "student-CC0")["n_samples"] == 6
        assert repo.get_cohort_stats(None, None)["n_samples"] == 8


class TestGetCohortStatsTenantIsolation:
    """The core regression this contract must hold on every backend: a
    student in tenant B must never contribute to tenant A's cohort prior.
    Mirrors null_pool.py's test_pool_excludes_claimed_student_and_other_tenants
    (tests/test_null_model.py) for the sibling tenant-scoping guarantee."""

    def test_other_tenant_students_excluded(self, repo):
        for i in range(3):
            repo.put(_make_state(f"tenantA:student{i}", n=2, genre="a"))
        for i in range(3):
            repo.put(_make_state(f"tenantB:student{i}", n=2, genre="b"))

        result_a = repo.get_cohort_stats("tenantA", None)
        assert result_a is not None
        assert result_a["n_samples"] == 6  # only tenant A's 3×2 vectors

        result_b = repo.get_cohort_stats("tenantB", None)
        assert result_b is not None
        assert result_b["n_samples"] == 6  # only tenant B's 3×2 vectors

    def test_below_floor_in_isolation_even_if_global_pool_is_not(self, repo):
        # Enough students/vectors GLOBALLY to clear both floors, but only 1
        # in tenant A — must still be None for tenant A specifically.
        repo.put(_make_state("tenantA:solo", n=2, genre="a"))
        for i in range(3):
            repo.put(_make_state(f"tenantB:student{i}", n=2, genre="b"))

        assert repo.get_cohort_stats("tenantA", None) is None
        assert repo.get_cohort_stats("tenantB", None) is not None

    def test_legacy_flat_and_real_tenant_are_distinct_pools(self, repo):
        # An unscoped (legacy-flat) id's tenant_of() is None — a real
        # tenant's cohort must not absorb it, and vice versa.
        for i in range(3):
            repo.put(_make_state(f"flat-student-{i}", n=2, genre="a"))
        for i in range(3):
            repo.put(_make_state(f"tenantC:student{i}", n=2, genre="b"))

        flat_result = repo.get_cohort_stats(None, None)
        assert flat_result is not None
        assert flat_result["n_samples"] == 6

        tenant_result = repo.get_cohort_stats("tenantC", None)
        assert tenant_result is not None
        assert tenant_result["n_samples"] == 6

    def test_exclusion_is_scoped_to_the_tenant_too(self, repo):
        # Exclusion matches the full scoped id, not a bare local name.
        for i in range(4):
            repo.put(_make_state(f"tenantD:student{i}", n=2, genre="a"))
        for i in range(4):
            repo.put(_make_state(f"tenantE:student{i}", n=2, genre="a"))
        d = repo.get_cohort_stats("tenantD", "tenantD:student0")
        e = repo.get_cohort_stats("tenantE", "tenantD:student0")
        assert d is not None and e is not None
        assert d["n_samples"] == 6  # one of its own removed
        assert e["n_samples"] == 8  # untouched: different tenant


# ── delete_student ────────────────────────────────────────────────────────────


class TestDeleteStudent:
    def test_returns_false_for_unknown_student(self, repo):
        assert repo.delete_student("nobody") is False

    def test_returns_true_for_known_student(self, repo):
        repo.put(_make_state("student-del-1"))
        assert repo.delete_student("student-del-1") is True

    def test_deleted_student_not_in_store(self, repo):
        repo.put(_make_state("student-del-2"))
        repo.delete_student("student-del-2")
        assert repo.get("student-del-2") is None

    def test_deleted_student_not_in_list(self, repo):
        repo.put(_make_state("student-del-3"))
        assert "student-del-3" in repo.list_ids()
        repo.delete_student("student-del-3")
        assert "student-del-3" not in repo.list_ids()

    def test_fidelity_scores_purged(self, repo):
        repo.put(_make_state("student-del-4"))
        repo.put_fidelity_score("sub-del-4", "student-del-4", 0.75, is_authentic=True)
        assert len(repo.get_authentic_fidelities("student-del-4")) == 1
        repo.delete_student("student-del-4")
        assert repo.get_authentic_fidelities("student-del-4") == []

    def test_double_delete_is_safe(self, repo):
        repo.put(_make_state("student-del-5"))
        assert repo.delete_student("student-del-5") is True
        assert repo.delete_student("student-del-5") is False  # already gone, not an error

    def test_other_students_unaffected(self, repo):
        repo.put(_make_state("student-del-A"))
        repo.put(_make_state("student-del-B"))
        repo.delete_student("student-del-A")
        assert repo.get("student-del-A") is None
        assert repo.get("student-del-B") is not None

    def test_genre_stats_cache_busted_after_delete(self, repo):
        # Regression for a Postgres-only divergence: delete_student() must
        # clear the genre-stats cache like store.py's does, or an erased
        # student's vectors keep contributing to their tenant's warm
        # Bayesian-prior pool until an unrelated put() or process restart.
        # Public-interface only (no _genre_stats_cache / _GENRE_STATS_CACHE
        # reach-in) so this runs against both backends — see
        # tests/test_store_fidelity.py for the SQLite-internals version this
        # supplements.
        for i in range(5):  # exactly the floor, so one deletion drops it out
            repo.put(_make_state(f"tenant-del:student-{i}", n=1, genre="lab_report"))
        warm = repo.get_genre_stats("lab_report", "tenant-del", None)
        assert warm is not None
        assert warm["n_samples"] == 5

        assert repo.delete_student("tenant-del:student-0") is True

        after = repo.get_genre_stats("lab_report", "tenant-del", None)
        assert after is None  # below the floor once the deleted student's vector is gone


# ── Student state basics (get/get_or_create/put/list_ids/all_states/count) ───
# WS-6 P3: these were previously only exercised indirectly by the classes
# above; added explicitly so the get_or_create "doesn't persist until put()"
# contract (shared by both backends — see PostgresRepository.get_or_create's
# docstring) has a direct assertion.


class TestGetOrCreateAndBasics:
    def test_get_unknown_returns_none(self, repo):
        assert repo.get("nobody-at-all") is None

    def test_get_or_create_then_get_sees_the_same_empty_state(self, repo):
        # Both backends persist the empty state at get_or_create() time
        # (WS-6 P6: no in-memory cache on either side), so a follow-up
        # get() — from this process or any other worker — sees the
        # just-created empty state immediately.
        state = repo.get_or_create("sem:fresh-goc")
        assert state.student_id == "sem:fresh-goc"
        assert state.sample_count == 0
        again = repo.get("sem:fresh-goc")
        assert again is not None
        assert again.sample_count == 0

    def test_get_or_create_returns_existing_after_put(self, repo):
        repo.put(_make_state("sem:goc-existing", n=1))
        state = repo.get_or_create("sem:goc-existing")
        assert state.sample_count == 1

    def test_put_then_get_roundtrip(self, repo):
        repo.put(_make_state("sem:roundtrip", n=3, genre="sermon"))
        state = repo.get("sem:roundtrip")
        assert state is not None
        assert state.student_id == "sem:roundtrip"
        assert state.sample_count == 3
        assert state.density_matrix.shape == (FEATURE_DIM, FEATURE_DIM)
        assert all(s.genre == "sermon" for s in state.samples)

    def test_list_ids_and_count(self, repo):
        repo.put(_make_state("sem:count-a"))
        repo.put(_make_state("sem:count-b"))
        ids = repo.list_ids()
        assert "sem:count-a" in ids
        assert "sem:count-b" in ids
        assert repo.count() >= 2

    def test_clear_is_a_documented_no_op(self, repo):
        # Both backends document clear() as a permanent no-op (WS-6 P6):
        # persisted data always survives it. SqliteRepository forwards to
        # store.clear() (itself an intentional no-op — see its docstring);
        # PostgresRepository has no in-memory cache to clear at all. Neither
        # side had ever actually been called within the persistence-cluster
        # test scope before this.
        repo.put(_make_state("sem:survives-clear", n=1))
        repo.clear()
        state = repo.get("sem:survives-clear")
        assert state is not None
        assert state.sample_count == 1

    def test_all_states(self, repo):
        repo.put(_make_state("sem:all-a", n=2))
        states = repo.all_states()
        matching = [s for s in states if s.student_id == "sem:all-a"]
        assert len(matching) == 1
        assert matching[0].sample_count == 2

    def test_all_states_tenant_filter_excludes_other_tenants(self, repo):
        repo.put(_make_state("tenantx:student1", n=1))
        repo.put(_make_state("tenanty:student1", n=1))
        scoped = repo.all_states(tenant_id="tenantx")
        ids = {s.student_id for s in scoped}
        assert "tenantx:student1" in ids
        assert "tenanty:student1" not in ids

    def test_put_replaces_whole_sample_set(self, repo):
        """put() is a full-state overwrite, not an incremental append —
        matches store.py's whole-JSON-blob replace semantics."""
        repo.put(_make_state("sem:replace", n=3))
        assert repo.get("sem:replace").sample_count == 3
        repo.put(_make_state("sem:replace", n=1))
        assert repo.get("sem:replace").sample_count == 1


class TestKeystrokeDataRoundtrip:
    """Tier 17 readiness: the raw Bbook keystroke telemetry blob persisted on
    a BaselineSample must survive a full put()/get() round trip on both
    backends, identically. This is what turns scripts/tier17_report.py from
    structurally-pinned-at-zero into something that can actually measure —
    see tests/test_keystroke_data_persistence.py for the serializer-level and
    endpoint-level coverage this complements."""

    _BLOB = {
        "keystrokes": [{"key": "a", "elapsed": 100.0 * i} for i in range(20)],
        "pauses": [{"duration": 3000}],
        "revisions": [],
        "deletionRate": 0.02,
        "wordCount": 300,
    }

    def test_keystroke_data_survives_put_get(self, repo):
        state = StudentState(student_id="sem:keystroke-roundtrip", samples=[])
        state.add_sample(
            BaselineSample(
                text="proctored sitting with telemetry",
                vector=np.full(FEATURE_DIM, 0.5, dtype=np.float64),
                provenance="proctored",
                auth_weight=1.0,
                keystroke_data=self._BLOB,
            )
        )
        state.add_sample(
            BaselineSample(
                text="uploaded paper, no telemetry",
                vector=np.full(FEATURE_DIM, 0.5, dtype=np.float64),
                provenance="verified",
                auth_weight=1.0,
            )
        )
        repo.put(state)

        reloaded = repo.get("sem:keystroke-roundtrip")
        assert reloaded is not None
        assert reloaded.samples[0].keystroke_data == self._BLOB
        assert reloaded.samples[1].keystroke_data is None

    def test_sample_without_keystroke_data_field_loads_as_none(self, repo):
        """Backward compatibility on a real backend round trip: a sample put()
        before this field existed (simulated by never setting it) must come
        back with keystroke_data=None, not raise and not require a migration."""
        state = _make_state("sem:keystroke-legacy", n=2)
        repo.put(state)
        reloaded = repo.get("sem:keystroke-legacy")
        assert reloaded is not None
        assert all(s.keystroke_data is None for s in reloaded.samples)


class TestCompositionSummaryRoundtrip:
    """ADR-010 / T-69/T-74: the macro-timing ``composition_summary`` blob
    persisted on a BaselineSample must survive a full put()/get() round trip
    on both backends, identically — mirroring TestKeystrokeDataRoundtrip
    above for the sibling field. See tests/context/test_composition_summary.py
    for the serializer-level and endpoint-level coverage this complements."""

    _SUMMARY = {
        "session_seconds": 2700,
        "word_count": 812,
        "paste_attempts": 1,
        "focus_losses": 2,
        "revision_count": 46,
        "started_at": "2026-09-20T14:00:00Z",
        "ended_at": "2026-09-20T14:45:00Z",
        "exam_config": {"block_copy": True, "min_words": 500, "duration_min": 45},
    }

    def test_composition_summary_survives_put_get(self, repo):
        state = StudentState(student_id="sem:composition-summary-roundtrip", samples=[])
        state.add_sample(
            BaselineSample(
                text="proctored sitting with macro-timing telemetry",
                vector=np.full(FEATURE_DIM, 0.5, dtype=np.float64),
                provenance="proctored",
                auth_weight=1.0,
                composition_summary=self._SUMMARY,
            )
        )
        state.add_sample(
            BaselineSample(
                text="uploaded paper, no telemetry",
                vector=np.full(FEATURE_DIM, 0.5, dtype=np.float64),
                provenance="verified",
                auth_weight=1.0,
            )
        )
        repo.put(state)

        reloaded = repo.get("sem:composition-summary-roundtrip")
        assert reloaded is not None
        assert reloaded.samples[0].composition_summary == self._SUMMARY
        assert reloaded.samples[1].composition_summary is None

    def test_sample_without_composition_summary_field_loads_as_none(self, repo):
        """Backward compatibility on a real backend round trip: a sample put()
        before this field existed (simulated by never setting it) must come
        back with composition_summary=None, not raise and not require a
        migration."""
        state = _make_state("sem:composition-summary-legacy", n=2)
        repo.put(state)
        reloaded = repo.get("sem:composition-summary-legacy")
        assert reloaded is not None
        assert all(s.composition_summary is None for s in reloaded.samples)


class TestWordCountRoundtrip:
    """BaselineSample.word_count (original/quantum/state.py:52) must survive a
    full put()/get() round trip on both backends identically. store.py's
    _serialize/_deserialize carry it; PostgresRepository's _state_to_doc/
    _doc_to_state used to silently drop it, so a real, populated value
    (original/routers/imports.py:200 sets it from len(text.split())) was
    lost on every Postgres round-trip."""

    def test_word_count_survives_put_get(self, repo):
        state = StudentState(student_id="sem:word-count-roundtrip", samples=[])
        state.add_sample(
            BaselineSample(
                text="sample with a known word count",
                vector=np.full(FEATURE_DIM, 0.5, dtype=np.float64),
                provenance="verified",
                auth_weight=1.0,
                word_count=742,
            )
        )
        repo.put(state)

        reloaded = repo.get("sem:word-count-roundtrip")
        assert reloaded is not None
        assert reloaded.samples[0].word_count == 742

    def test_sample_without_word_count_loads_as_none(self, repo):
        """Backward compatibility: a sample with no word_count set must come
        back as None, not raise and not require a migration."""
        state = _make_state("sem:word-count-legacy", n=2)
        repo.put(state)
        reloaded = repo.get("sem:word-count-legacy")
        assert reloaded is not None
        assert all(s.word_count is None for s in reloaded.samples)


class TestDensityMatrixRoundtrip:
    """WS-6 P3's own named acceptance bar: "Property-test the round-trip:
    fidelity(rho_in, rho_out) ~= 1.0 for random density matrices through the
    Postgres path" -- the model docstring in db/models/live.py calls this
    "the highest-stakes round-trip" (BYTEA/JSONB must reproduce numpy bytes
    exactly). Genuine Hypothesis property test, parametrized over both
    backends (see tests/test_quantum.py for the project's other `@given`
    property and its conventions, matched here)."""

    @staticmethod
    def _sqrt_psd(rho: np.ndarray) -> np.ndarray:
        """Matrix square root of a real symmetric PSD matrix via
        eigendecomposition. scipy.linalg.sqrtm's general Schur-based
        algorithm is not built for this case -- CI hit both a hard
        `LinAlgError: Internal error in scipy.linalg.sqrtm: -102` and a
        silent NaN result on rank-1 rho (a single-sample state's density
        matrix is legitimately rank-1 -- a pure state, not a bug). ``rho``
        here is always real and symmetric by construction, so eigh (which
        exploits that structure) is both the numerically correct tool and
        immune to the failure mode: negative eigenvalues (floating-point
        noise on a true PSD matrix, never a real negative eigenvalue) are
        clipped to zero before the square root, so degenerate/near-singular
        rho can never produce NaN or raise.
        """
        eigenvalues, eigenvectors = np.linalg.eigh(rho)
        sqrt_eigenvalues = np.sqrt(np.clip(eigenvalues, 0.0, None))
        return eigenvectors @ np.diag(sqrt_eigenvalues) @ eigenvectors.T

    @classmethod
    def _fidelity(cls, rho_a: np.ndarray, rho_b: np.ndarray) -> float:
        """Uhlmann fidelity F(rho, sigma) = [tr(sqrt(sqrt(rho) sigma sqrt(rho)))]^2
        for two density matrices. 1.0 iff rho_a == rho_b (up to floating
        point); this is the literal metric the P3 acceptance bar names."""
        sqrt_a = cls._sqrt_psd(rho_a)
        inner = sqrt_a @ rho_b @ sqrt_a
        sqrt_inner = cls._sqrt_psd(inner)
        return float(np.clip(np.trace(sqrt_inner) ** 2, 0.0, 1.0))

    # deadline=None: a Postgres round-trip per example is a real network
    # round-trip, not just numpy math -- a wall-clock deadline here would
    # flake on slower CI runners for reasons unrelated to the invariant.
    # Each example writes a distinct student_id (case_id-suffixed), so
    # sharing the function-scoped `repo` fixture across examples is safe
    # (no cross-example state leakage) -- suppressing Hypothesis's default
    # health check for that pattern deliberately.
    @settings(
        deadline=None, max_examples=15, suppress_health_check=[HealthCheck.function_scoped_fixture]
    )
    @given(
        vectors=st.lists(
            st.lists(
                st.floats(min_value=1e-3, max_value=1.0, allow_nan=False, allow_infinity=False),
                min_size=FEATURE_DIM,
                max_size=FEATURE_DIM,
            ),
            min_size=1,
            max_size=5,
        ),
        case_id=st.integers(min_value=0, max_value=1_000_000),
    )
    def test_density_matrix_survives_roundtrip(self, repo, vectors, case_id):
        student_id = f"sem:dm-roundtrip-{case_id}"
        state = StudentState(student_id=student_id)
        for i, v in enumerate(vectors):
            state.add_sample(
                BaselineSample(
                    text="",
                    vector=np.array(v, dtype=np.float64),
                    provenance="proctored",
                    auth_weight=1.0,
                    assignment=f"A{i}",
                )
            )
        rho_in = state.density_matrix.copy()

        repo.put(state)
        retrieved = repo.get(student_id)
        assert retrieved is not None
        rho_out = retrieved.density_matrix

        assert np.allclose(
            rho_in, rho_out, atol=1e-9
        ), "rho drifted across the repository round-trip"
        fidelity = self._fidelity(rho_in, rho_out)
        assert abs(fidelity - 1.0) < 1e-6, f"round-trip fidelity {fidelity} != 1.0"


# ── Manifests ──────────────────────────────────────────────────────────────


class TestManifests:
    def test_put_and_get_manifest(self, repo):
        repo.put_manifest(
            "sub-m1",
            "sem:alice",
            {"created_at": "2026-01-01T00:00:00Z", "flags": ["length_short"]},
            divergence_score=0.4,
            action="monitor",
        )
        m = repo.get_manifest("sub-m1")
        assert m["student_id"] == "sem:alice"
        assert m["action"] == "monitor"
        assert m["divergence_score"] == 0.4
        assert m["manifest"]["flags"] == ["length_short"]

    def test_get_manifest_unknown_returns_none(self, repo):
        assert repo.get_manifest("no-such-submission") is None

    def test_submission_student_id_from_manifest(self, repo):
        repo.put_manifest("sub-m2", "sem:bob", {"created_at": "2026-01-01T00:00:00Z"})
        assert repo.submission_student_id("sub-m2") == "sem:bob"

    def test_submission_student_id_falls_back_to_audit(self, repo):
        repo.log_audit(
            action="score", student_id="sem:carol", details={"submission_id": "sub-noManifest"}
        )
        assert repo.submission_student_id("sub-noManifest") == "sem:carol"

    def test_submission_student_id_unknown_returns_none(self, repo):
        assert repo.submission_student_id("totally-unknown-sub") is None

    def test_submission_student_id_treats_wildcards_as_literal(self, repo):
        # '_' in an unescaped LIKE pattern matches any single character, so
        # looking up "sub_1" would mis-attribute this "subX1" audit row.
        repo.log_audit(action="score", student_id="sem:eve", details={"submission_id": "subX1"})
        assert repo.submission_student_id("sub_1") is None
        repo.log_audit(action="score", student_id="sem:dan", details={"submission_id": "sub_1"})
        assert repo.submission_student_id("sub_1") == "sem:dan"

    def test_list_manifests_filters_by_student(self, repo):
        repo.put_manifest(
            "sub-l1", "sem:dave", {"created_at": "2026-01-01T00:00:00Z"}, action="no_action"
        )
        repo.put_manifest(
            "sub-l2", "sem:erin", {"created_at": "2026-01-02T00:00:00Z"}, action="monitor"
        )
        result = repo.list_manifests(student_id="sem:dave")
        assert result["total"] == 1
        assert result["items"][0]["submission_id"] == "sub-l1"

    def test_list_manifests_filters_by_action(self, repo):
        repo.put_manifest(
            "sub-l3", "sem:frank", {"created_at": "2026-01-01T00:00:00Z"}, action="escalate"
        )
        result = repo.list_manifests(action="escalate")
        assert result["total"] >= 1
        assert all(i["action"] == "escalate" for i in result["items"])

    def test_missing_created_at_agrees_on_sort_position_across_backends(self, repo):
        """A manifest put() with no created_at (falsy/missing) must sort
        consistently with an explicit far-past created_at, identically on
        both backends. PostgresRepository._parse_iso_or_now substitutes
        datetime.now(UTC) for a falsy created_at (so the missing-timestamp
        entry sorts FIRST/newest under `ORDER BY created_at DESC`), while
        store.py used to store the literal empty string "" (which sorts
        LAST/oldest, since "" is lexicographically smallest) -- opposite
        placement for the same input on the two backends."""
        repo.put_manifest(
            "sub-explicit-past",
            "sem:explicit-past",
            {"created_at": "2020-01-01T00:00:00Z"},
            action="no_action",
        )
        repo.put_manifest(
            "sub-missing-created-at",
            "sem:missing-created-at",
            {},  # no "created_at" key at all -> falsy -> "now" substituted
            action="no_action",
        )
        result = repo.list_manifests(action="no_action")
        ids = [i["submission_id"] for i in result["items"]]
        assert set(ids) == {"sub-explicit-past", "sub-missing-created-at"}
        # DESC by created_at: "now" (substituted for the missing value) is
        # newer than the explicit 2020 timestamp, so it must sort first --
        # on BOTH backends.
        assert ids.index("sub-missing-created-at") < ids.index("sub-explicit-past")

    def test_list_manifests_filters_by_flag(self, repo):
        repo.put_manifest(
            "sub-l4",
            "sem:gwen",
            {"created_at": "2026-01-01T00:00:00Z", "flags": ["outlier"]},
            action="monitor",
        )
        repo.put_manifest(
            "sub-l5",
            "sem:hank",
            {"created_at": "2026-01-01T00:00:00Z", "flags": []},
            action="monitor",
        )
        result = repo.list_manifests(flag="outlier")
        assert result["total"] == 1
        assert result["items"][0]["submission_id"] == "sub-l4"

    def test_manifest_stats_aggregates(self, repo):
        repo.put_manifest(
            "sub-s1",
            "sem:ian",
            {"created_at": "2026-01-01T00:00:00Z", "flags": ["a"], "length_regime": "short"},
            divergence_score=0.3,
            action="no_action",
        )
        repo.put_manifest(
            "sub-s2",
            "sem:jill",
            {"created_at": "2026-01-01T00:00:00Z", "flags": ["a", "b"], "length_regime": "short"},
            divergence_score=0.5,
            action="monitor",
        )
        stats = repo.manifest_stats()
        assert stats["total"] >= 2
        assert stats["by_action"]["no_action"] >= 1
        assert stats["by_flag"]["a"] >= 2


# ── Corrections ───────────────────────────────────────────────────────────


class TestCorrections:
    def test_put_and_list_correction(self, repo):
        cid = repo.put_correction(
            "sub-c1",
            True,
            student_id="sem:alice",
            original_verdict="authentic",
            original_action="no_action",
            original_divergence_score=0.1,
            reviewer="prof@x.edu",
            notes="fine",
        )
        assert cid is not None
        result = repo.list_corrections(student_id="sem:alice")
        assert result["total"] == 1
        assert result["items"][0]["is_correct"] is True
        assert result["items"][0]["reviewer"] == "prof@x.edu"

    def test_put_correction_autofills_from_manifest(self, repo):
        repo.put_manifest(
            "sub-c2",
            "sem:bob",
            {"created_at": "2026-01-01T00:00:00Z"},
            divergence_score=0.6,
            action="escalate",
        )
        cid = repo.put_correction("sub-c2", False)
        assert cid is not None
        result = repo.list_corrections(submission_id="sub-c2")
        item = result["items"][0]
        assert item["student_id"] == "sem:bob"
        assert item["original_action"] == "escalate"
        assert item["original_divergence_score"] == 0.6

    def test_list_corrections_filters_by_is_correct(self, repo):
        repo.put_correction("sub-c3", True, student_id="sem:carol")
        repo.put_correction("sub-c4", False, student_id="sem:carol")
        result = repo.list_corrections(student_id="sem:carol", is_correct=False)
        assert result["total"] == 1
        assert result["items"][0]["submission_id"] == "sub-c4"


# ── Calibration runs ──────────────────────────────────────────────────────


class TestTeacherVerdicts:
    """A teacher's own call on one analysis (2026-12), same on both backends."""

    def test_roundtrip_overwrite_and_tenant_listing(self, repo):
        repo.put_tenant("tv", "TV School", environment="demo")
        repo.put_tenant("tw", "TW School", environment="demo")
        assert repo.get_teacher_verdict("tv:s1", "sub-1") is None
        first = repo.put_teacher_verdict(
            "tv:s1",
            "sub-1",
            {
                "choice": "looks_fine",
                "shown_action": "no_action",
                "tool_action": "no_action",
                "tool_deviation": 0.41,
                "baseline_papers": 3,
                "teacher_id": "prof-1",
            },
        )
        assert first["choice"] == "looks_fine" and first["tenant_id"] == "tv"
        second = repo.put_teacher_verdict(
            "tv:s1",
            "sub-1",
            {"choice": "conversation", "outcome": "not_own_work", "teacher_id": "prof-2"},
        )
        assert second["outcome"] == "not_own_work" and second["teacher_id"] == "prof-2"
        assert second["created_at"] == first["created_at"]
        assert second["tool_action"] is None  # a put replaces the whole call
        repo.put_teacher_verdict("tw:s9", "sub-9", {"choice": "looks_fine", "teacher_id": "p"})
        assert [r["submission_id"] for r in repo.list_teacher_verdicts("tv")] == ["sub-1"]
        assert len(repo.list_teacher_verdicts()) == 2
        got = repo.get_teacher_verdict("tv:s1", "sub-1")
        assert got["student_id"] == "tv:s1" and got["choice"] == "conversation"


class TestCalibrationRuns:
    def test_full_lifecycle(self, repo):
        run_id = repo.start_calibration_run("dataset-A", run_label="nightly")
        assert run_id is not None
        run = repo.get_calibration_run(run_id)
        assert run["status"] == "running"
        ok = repo.complete_calibration_run(
            run_id, auc=0.93, n_essays_scored=42, n_authors=7, report={"roc": [0.1, 0.2]}
        )
        assert ok is True
        run = repo.get_calibration_run(run_id)
        assert run["status"] == "completed"
        assert run["auc"] == 0.93
        assert run["report"]["roc"] == [0.1, 0.2]

    def test_fail_calibration_run(self, repo):
        run_id = repo.start_calibration_run("dataset-B")
        ok = repo.fail_calibration_run(run_id, "boom")
        assert ok is True
        run = repo.get_calibration_run(run_id)
        assert run["status"] == "failed"
        assert run["error"] == "boom"

    def test_complete_unknown_run_returns_true_store_quirk(self, repo):
        # store.complete_calibration_run() never checks rowcount — an
        # UPDATE matching zero rows isn't an error, so it returns True
        # unconditionally unless the query itself raises. This is arguably
        # a quirk, but faithfully porting existing behavior (not silently
        # "fixing" it) is this phase's job — see PostgresRepository's
        # matching comment.
        assert (
            repo.complete_calibration_run(
                999999, auc=0.5, n_essays_scored=1, n_authors=1, report={}
            )
            is True
        )

    def test_list_calibration_runs_filters_by_status(self, repo):
        repo.start_calibration_run("dataset-C")
        r2 = repo.start_calibration_run("dataset-C")
        result = repo.list_calibration_runs(status="running")
        assert any(item["id"] == r2 for item in result["items"])
        assert all(item["status"] == "running" for item in result["items"])

    def test_get_calibration_run_include_report_false_omits_report(self, repo):
        run_id = repo.start_calibration_run("dataset-D")
        repo.complete_calibration_run(
            run_id, auc=0.5, n_essays_scored=1, n_authors=1, report={"x": 1}
        )
        run = repo.get_calibration_run(run_id, include_report=False)
        assert "report" not in run

    def test_get_calibration_run_unknown_id_returns_none(self, repo):
        assert repo.get_calibration_run(999999) is None


# ── Tuned thresholds ──────────────────────────────────────────────────────


class TestTunedThresholds:
    def test_put_and_get_active(self, repo):
        repo.put_tuned_thresholds(no_action=0.1, monitor=0.4, escalate=0.7, source="manual")
        tid = repo.put_tuned_thresholds(
            no_action=0.15, monitor=0.45, escalate=0.75, source="calibration_run"
        )
        active = repo.get_active_tuned_thresholds()
        assert active["id"] == tid
        assert active["source"] == "calibration_run"

    def test_get_active_none_when_empty(self, repo):
        assert repo.get_active_tuned_thresholds() is None

    def test_list_tuned_thresholds_newest_first(self, repo):
        repo.put_tuned_thresholds(no_action=0.1, monitor=0.4, escalate=0.7, source="manual")
        repo.put_tuned_thresholds(no_action=0.2, monitor=0.5, escalate=0.8, source="manual")
        result = repo.list_tuned_thresholds()
        assert result["total"] == 2
        assert result["items"][0]["no_action"] == 0.2


# ── Bluebook (exams, submissions, courses) ───────────────────────────────


class TestBluebook:
    def test_exam_put_get_list(self, repo):
        repo.put_bluebook_exam(
            {
                "id": "exam-A",
                "tenant_id": "sem",
                "title": "Final",
                "course": "THEO101",
                "minWords": 300,
                "maxWords": 900,
            }
        )
        exam = repo.get_bluebook_exam("exam-A")
        assert exam["title"] == "Final"
        assert exam["tenant_id"] == "sem"
        assert exam["minWords"] == 300
        listed = repo.list_bluebook_exams("sem")
        assert any(e["id"] == "exam-A" for e in listed)

    def test_exam_upsert(self, repo):
        repo.put_bluebook_exam({"id": "exam-B", "tenant_id": "sem", "title": "Draft"})
        repo.put_bluebook_exam(
            {"id": "exam-B", "tenant_id": "sem", "title": "Final", "status": "PUBLISHED"}
        )
        exam = repo.get_bluebook_exam("exam-B")
        assert exam["title"] == "Final"
        assert exam["status"] == "PUBLISHED"

    def test_get_exam_unknown_returns_none(self, repo):
        assert repo.get_bluebook_exam("no-such-exam") is None

    def test_submission_put_and_list(self, repo):
        repo.put_bluebook_exam({"id": "exam-C", "tenant_id": "sem", "title": "Midterm"})
        repo.put_bluebook_submission(
            {
                "id": "bbsub-A",
                "tenant_id": "sem",
                "exam_id": "exam-C",
                "student_id": "sem:alice",
                "candidate": "Alice",
                "word_count": 500,
            }
        )
        subs = repo.list_bluebook_submissions("sem")
        assert len(subs) == 1
        assert subs[0]["candidate"] == "Alice"
        assert subs[0]["words"] == 500

    def test_session_deadline_is_pinned(self, repo):
        first = repo.get_or_create_bluebook_session("ex-c1", "sem:al", "sem", 1800)
        again = repo.get_or_create_bluebook_session("ex-c1", "sem:al", "sem", 1800)
        assert first["created"] and not again["created"]
        assert again["deadline_at"] == first["deadline_at"]
        assert repo.get_bluebook_session("ex-c1", "sem:al")["deadline_at"] == first["deadline_at"]
        assert repo.get_bluebook_session("ex-c1", "sem:nobody") is None

    def test_submission_student_id_verbatim_for_colonless_id(self, repo):
        """A normal anonymous Bluebook sitting supplies a colon-less
        student_id (routers/bluebook.py:207-209), e.g. "alice123" -- not
        already tenant-prefixed. The stored student_id column must come
        back byte-for-byte identical to what was put in, on both backends.
        PostgresRepository used to reconstruct it via
        join_scoped_id(row.tenant_id, row.student_id), which prepended the
        submission's tenant_id ("sem:alice123") even though the caller never
        supplied a scoped id -- a divergence from SqliteRepository, which
        always returns the raw stored column verbatim.

        candidateId (rendered as "No. {candidateId}" in demo/bluebook/Results.jsx)
        must derive the same way on both backends too: strip a tenant prefix
        if present, then take the first 6 characters of the local part --
        store.py's idiom is
        ``sid.split(":")[-1][:6] if ":" in sid else (sid[:6] or "-")``.
        Covers both a colon-less id (no prefix to strip) and a colon-scoped
        id (prefix must be stripped before truncating) so a backend that
        truncates the raw, unstripped student_id instead -- as
        PostgresRepository once did after the verbatim fix above, deriving
        candidateId from the full scoped string -- is caught."""
        repo.put_bluebook_submission(
            {
                "id": "bbsub-verbatim",
                "tenant_id": "sem",
                "exam_id": "exam-verbatim",
                "student_id": "alice123",
                "candidate": "Alice",
            }
        )
        repo.put_bluebook_submission(
            {
                "id": "bbsub-scoped",
                "tenant_id": "sem",
                "exam_id": "exam-verbatim",
                "student_id": "sem:alice123",
                "candidate": "Alice",
            }
        )
        subs = repo.list_bluebook_submissions("sem")
        colonless = next(s for s in subs if s["id"] == "bbsub-verbatim")
        scoped = next(s for s in subs if s["id"] == "bbsub-scoped")
        assert colonless["student_id"] == "alice123"
        assert colonless["candidateId"] == "alice1"
        assert scoped["student_id"] == "sem:alice123"
        assert scoped["candidateId"] == "alice1"

    def test_submission_uuid_lookup(self, repo):
        repo.put_bluebook_submission(
            {
                "id": "bbsub-uu",
                "tenant_id": "sem",
                "exam_id": "ex-c1",
                "student_id": "sem:al",
                "submission_uuid": "uu-contract-1",
                "late": 1,
            }
        )
        got = repo.get_bluebook_submission_by_uuid("uu-contract-1")
        assert got["id"] == "bbsub-uu" and got["late"] == 1
        assert repo.get_bluebook_submission_by_uuid("uu-none") is None

    def test_submission_uuid_is_unique_but_nulls_are_not(self, repo):
        """The seal-replay guard in original/routers/bluebook.py relies on a
        second row with the same non-null submission_uuid being refused with
        an IntegrityError, on both backends. NULL uuids (seals from before the
        column existed, or clients that send none) must never collide."""
        import sqlite3

        from sqlalchemy.exc import IntegrityError as SAIntegrityError

        base = {"tenant_id": "sem", "exam_id": "ex-u", "student_id": "sem:al"}
        repo.put_bluebook_submission({**base, "id": "bbsub-n1", "submission_uuid": None})
        repo.put_bluebook_submission({**base, "id": "bbsub-n2", "submission_uuid": None})
        repo.put_bluebook_submission({**base, "id": "bbsub-u1", "submission_uuid": "uu-dup"})
        with pytest.raises((sqlite3.IntegrityError, SAIntegrityError)):
            repo.put_bluebook_submission({**base, "id": "bbsub-u2", "submission_uuid": "uu-dup"})
        ids = {s["id"] for s in repo.list_bluebook_submissions("sem")}
        assert {"bbsub-n1", "bbsub-n2", "bbsub-u1"} <= ids
        assert "bbsub-u2" not in ids

    def test_course_put_get_list(self, repo):
        repo.put_bluebook_course(
            {"id": "course-A", "tenant_id": "sem", "name": "Theology 101", "code": "THEO101"}
        )
        courses = repo.list_bluebook_courses("sem")
        assert len(courses) == 1
        assert courses[0]["name"] == "Theology 101"

    def test_exams_scoped_by_tenant(self, repo):
        repo.put_bluebook_exam({"id": "exam-D", "tenant_id": "sem-x", "title": "X"})
        repo.put_bluebook_exam({"id": "exam-E", "tenant_id": "sem-y", "title": "Y"})
        assert {e["id"] for e in repo.list_bluebook_exams("sem-x")} == {"exam-D"}
        assert {e["id"] for e in repo.list_bluebook_exams(None)} >= {"exam-D", "exam-E"}

    def test_submissions_tenant_id_none_lists_across_tenants(self, repo):
        # Mirrors test_exams_scoped_by_tenant's None-tenant (operator view)
        # case for submissions -- both backends branch on
        # "tenant_id is None" to skip the WHERE filter, and it was never
        # exercised for this method within the persistence-cluster scope.
        repo.put_bluebook_submission(
            {"id": "bbsub-D", "tenant_id": "sem-x", "exam_id": "ex", "candidate": "X"}
        )
        repo.put_bluebook_submission(
            {"id": "bbsub-E", "tenant_id": "sem-y", "exam_id": "ex", "candidate": "Y"}
        )
        assert {s["id"] for s in repo.list_bluebook_submissions("sem-x")} == {"bbsub-D"}
        assert {s["id"] for s in repo.list_bluebook_submissions(None)} >= {"bbsub-D", "bbsub-E"}

    def test_courses_tenant_id_none_lists_across_tenants(self, repo):
        repo.put_bluebook_course({"id": "course-D", "tenant_id": "sem-x", "name": "X"})
        repo.put_bluebook_course({"id": "course-E", "tenant_id": "sem-y", "name": "Y"})
        assert {c["id"] for c in repo.list_bluebook_courses("sem-x")} == {"course-D"}
        assert {c["id"] for c in repo.list_bluebook_courses(None)} >= {"course-D", "course-E"}


# ── Users ─────────────────────────────────────────────────────────────────


class TestUsers:
    def test_put_and_get_user(self, repo):
        repo.put_user(
            "user-A", "Prof.X@Example.com", "hashed-pw", "professor", "sem", name="Prof X"
        )
        u = repo.get_user_by_email("prof.x@example.com")
        assert u is not None
        assert u["role"] == "professor"
        assert u["tenant_id"] == "sem"
        assert u["name"] == "Prof X"

    def test_get_user_unknown_returns_none(self, repo):
        assert repo.get_user_by_email("nobody@example.com") is None

    def test_put_user_upsert_updates_fields(self, repo):
        repo.put_user("user-B", "b@example.com", "old-hash", "professor", "sem")
        repo.put_user("user-B", "b@example.com", "new-hash", "admin", "sem")
        u = repo.get_user_by_email("b@example.com")
        assert u["password_hash"] == "new-hash"
        assert u["role"] == "admin"


# ── Audit log ─────────────────────────────────────────────────────────────


class TestAuditLog:
    def test_log_and_list(self, repo):
        repo.log_audit(action="baseline_add", student_id="sem:alice", result="ok", details={"n": 1})
        result = repo.list_audit(student_id="sem:alice")
        assert result["total"] == 1
        assert result["items"][0]["action"] == "baseline_add"
        assert result["items"][0]["tenant_id"] == "sem"
        assert result["items"][0]["details"]["n"] == 1

    def test_list_audit_filters_by_action(self, repo):
        repo.log_audit(action="score", student_id="sem:bob")
        repo.log_audit(action="correction", student_id="sem:bob")
        result = repo.list_audit(action="score")
        assert result["total"] >= 1
        assert all(i["action"] == "score" for i in result["items"])

    def test_log_audit_derives_tenant_from_student_prefix(self, repo):
        repo.log_audit(action="score", student_id="sem-z:carol", details={})
        result = repo.list_audit(student_id="sem-z:carol")
        assert result["items"][0]["tenant_id"] == "sem-z"

    def test_list_audit_by_legacy_flat_student_id(self, repo):
        # A colon-less (legacy-flat) student_id has no tenant to derive --
        # PostgresRepository's audit_log.tenant_id column stays genuinely
        # NULL for it (unlike every other student-scoped table, which
        # assigns the tenancy shim's legacy-flat sentinel -- see
        # PostgresRepository._split_for_audit's docstring). list_audit must
        # still find the row by student_id alone in that case.
        repo.log_audit(action="baseline_add", student_id="legacyflat_dave")
        result = repo.list_audit(student_id="legacyflat_dave")
        assert result["total"] == 1
        assert result["items"][0]["student_id"] == "legacyflat_dave"


# ── Formation pathways ────────────────────────────────────────────────────


class TestFormationPathway:
    def test_open_and_get(self, repo):
        p = repo.open_formation_pathway("sem:alice", submission_id="sub-f1", reason="divergence")
        assert p["status"] == "open"
        assert p["current_step"] == 0
        got = repo.get_formation_pathway("sem:alice")
        assert got["id"] == p["id"]

    def test_open_idempotent_when_already_open(self, repo):
        p1 = repo.open_formation_pathway("sem:bob")
        p2 = repo.open_formation_pathway("sem:bob")
        assert p1["id"] == p2["id"]

    def test_advance_to_completion_clears_manifest_action(self, repo):
        repo.put_manifest(
            "sub-f2", "sem:carol", {"created_at": "2026-01-01T00:00:00Z"}, action="escalate"
        )
        repo.open_formation_pathway("sem:carol", submission_id="sub-f2")
        repo.advance_formation_pathway("sem:carol")
        repo.advance_formation_pathway("sem:carol")
        p = repo.advance_formation_pathway("sem:carol")
        assert p["status"] == "completed"
        assert p["current_step"] == 3
        m = repo.get_manifest("sub-f2")
        assert m["action"] == "no_action"

    def test_advance_with_no_open_pathway_returns_none(self, repo):
        assert repo.advance_formation_pathway("sem:nobody-formation") is None

    def test_get_unknown_student_returns_none(self, repo):
        assert repo.get_formation_pathway("sem:ghost-formation") is None


# ── Baseline requests ─────────────────────────────────────────────────────


class TestBaselineRequests:
    def test_put_and_load(self, repo):
        repo.put_baseline_request(
            "req-A", "sem:alice", "pending", 1000.0, json.dumps({"foo": "bar"})
        )
        loaded = repo.load_baseline_requests()
        assert any(d.get("foo") == "bar" for d in loaded)

    def test_upsert_keeps_one_row_per_request_id(self, repo):
        repo.put_baseline_request(
            "req-B", "sem:bob", "pending", 1000.0, json.dumps({"tag": "req-B", "status": "pending"})
        )
        repo.put_baseline_request(
            "req-B",
            "sem:bob",
            "completed",
            1000.0,
            json.dumps({"tag": "req-B", "status": "completed"}),
        )
        loaded = repo.load_baseline_requests()
        matches = [d for d in loaded if d.get("tag") == "req-B"]
        assert len(matches) == 1
        assert matches[0]["status"] == "completed"

    def test_ordered_by_requested_at(self, repo):
        repo.put_baseline_request("req-C", "sem:x", "pending", 200.0, json.dumps({"tag": "second"}))
        repo.put_baseline_request("req-D", "sem:x", "pending", 100.0, json.dumps({"tag": "first"}))
        loaded = repo.load_baseline_requests()
        tags = [d.get("tag") for d in loaded if d.get("tag") in ("first", "second")]
        assert tags.index("first") < tags.index("second")


# ── Student data inventory (FERPA) ────────────────────────────────────────


class TestStudentDataInventory:
    def test_returns_none_for_unknown(self, repo):
        assert repo.student_data_inventory("nobody-inventory") is None

    def test_returns_summary_for_known_student(self, repo):
        repo.put(_make_state("sem:inv", n=2))
        repo.put_fidelity_score("sub-inv1", "sem:inv", 0.9, is_authentic=True)
        inv = repo.student_data_inventory("sem:inv")
        assert inv["student_id"] == "sem:inv"
        assert inv["data_categories"]["baseline_samples"]["count"] == 2
        assert inv["data_categories"]["fidelity_scores"]["count"] == 1



# ── QR phone-park (proctoring deterrence) ─────────────────────────────────


class TestPhonePark:
    """The T8 phone-park surface, against both backends.

    Every timestamp is passed in explicitly rather than read from the wall
    clock, so the TTL/staleness behaviour is exercised deterministically —
    no test here sleeps.
    """

    T0 = datetime(2026, 7, 20, 9, 0, 0, tzinfo=UTC)

    def test_open_then_get_by_token_and_by_exam(self, repo):
        repo.park_open("exam-1", "sem-dallas", "tok-1", self.T0)

        by_token = repo.park_get_session("tok-1")
        by_exam = repo.park_get_session_by_exam("exam-1")
        assert by_token == by_exam
        assert by_token["exam_session_id"] == "exam-1"
        assert by_token["tenant_id"] == "sem-dallas"
        assert by_token["park_token"] == "tok-1"
        # Both backends must agree on the timestamp shape, not just the value.
        assert by_token["created_at"] == "2026-07-20T09:00:00.000000+00:00"

    def test_unknown_lookups_return_none(self, repo):
        assert repo.park_get_session("no-such-token") is None
        assert repo.park_get_session_by_exam("no-such-exam") is None

    def test_reopen_same_exam_keeps_one_row(self, repo):
        repo.park_open("exam-2", "sem-dallas", "tok-2", self.T0)
        repo.park_open("exam-2", "sem-dallas", "tok-2", self.T0)
        assert repo.park_get_session_by_exam("exam-2")["park_token"] == "tok-2"

    def test_rotating_the_token_drops_the_old_tokens_beats(self, repo):
        """An expired session's phones must not haunt the new one's tiles."""
        repo.park_open("exam-3", "sem-dallas", "old-tok", self.T0)
        repo.park_beat("old-tok", "AB", "parked", self.T0)
        assert len(repo.park_tiles("exam-3")) == 1

        repo.park_open("exam-3", "sem-dallas", "new-tok", self.T0)
        assert repo.park_tiles("exam-3") == []
        assert repo.park_get_session("old-tok") is None

    def test_first_beat_creates_a_tile_with_one_transition(self, repo):
        repo.park_open("exam-4", "sem-dallas", "tok-4", self.T0)
        repo.park_beat("tok-4", "MR", "parked", self.T0)

        tiles = repo.park_tiles("exam-4")
        assert len(tiles) == 1
        assert tiles[0]["student_hint"] == "MR"
        assert tiles[0]["state"] == "parked"
        assert tiles[0]["transitions"] == [
            {"state": "parked", "at": "2026-07-20T09:00:00.000000+00:00"}
        ]

    def test_repeated_identical_beats_do_not_grow_the_transition_log(self, repo):
        """The whole point of the dedupe: a 10s heartbeat is not a log source."""
        repo.park_open("exam-5", "sem-dallas", "tok-5", self.T0)
        for i in range(10):
            repo.park_beat("tok-5", "JT", "parked", self.T0 + timedelta(seconds=10 * i))

        (tile,) = repo.park_tiles("exam-5")
        assert len(tile["transitions"]) == 1
        # …but liveness still advanced.
        assert tile["last_seen_at"] == "2026-07-20T09:01:30.000000+00:00"

    def test_state_change_appends_a_transition(self, repo):
        repo.park_open("exam-6", "sem-dallas", "tok-6", self.T0)
        repo.park_beat("tok-6", "KL", "parked", self.T0)
        repo.park_beat("tok-6", "KL", "foreground_lost", self.T0 + timedelta(seconds=10))
        repo.park_beat("tok-6", "KL", "foreground_lost", self.T0 + timedelta(seconds=20))
        repo.park_beat("tok-6", "KL", "resumed", self.T0 + timedelta(seconds=30))

        (tile,) = repo.park_tiles("exam-6")
        assert [t["state"] for t in tile["transitions"]] == [
            "parked",
            "foreground_lost",
            "resumed",
        ]
        assert tile["state"] == "resumed"

    def test_beats_are_keyed_by_token_and_hint(self, repo):
        repo.park_open("exam-7", "sem-dallas", "tok-7", self.T0)
        repo.park_beat("tok-7", "AA", "parked", self.T0)
        repo.park_beat("tok-7", "BB", "parked", self.T0 + timedelta(seconds=1))

        tiles = repo.park_tiles("exam-7")
        assert [t["student_hint"] for t in tiles] == ["AA", "BB"]

    def test_transition_log_is_bounded(self, repo):
        """Anonymous input must not be able to grow one row without limit."""
        from original.store import PARK_MAX_TRANSITIONS

        repo.park_open("exam-8", "sem-dallas", "tok-8", self.T0)
        flips = PARK_MAX_TRANSITIONS + 25
        for i in range(flips):
            state = "parked" if i % 2 == 0 else "foreground_lost"
            repo.park_beat("tok-8", "ZZ", state, self.T0 + timedelta(seconds=i))

        (tile,) = repo.park_tiles("exam-8")
        assert len(tile["transitions"]) == PARK_MAX_TRANSITIONS

    def test_tiles_for_unknown_session_is_empty(self, repo):
        assert repo.park_tiles("never-opened") == []

    def test_delete_removes_session_and_beats(self, repo):
        repo.park_open("exam-9", "sem-dallas", "tok-9", self.T0)
        repo.park_beat("tok-9", "AA", "parked", self.T0)
        repo.park_beat("tok-9", "BB", "parked", self.T0)

        # 2 beats + 1 session row.
        assert repo.park_delete("exam-9") == 3
        assert repo.park_get_session_by_exam("exam-9") is None
        assert repo.park_tiles("exam-9") == []

    def test_delete_unknown_session_is_zero(self, repo):
        assert repo.park_delete("never-opened") == 0

    def test_purge_removes_only_rows_older_than_the_cutoff(self, repo):
        repo.park_open("exam-old", "sem-dallas", "tok-old", self.T0)
        repo.park_beat("tok-old", "AA", "parked", self.T0)
        repo.park_open("exam-new", "sem-dallas", "tok-new", self.T0 + timedelta(hours=25))

        # 24h retention, evaluated one hour after the newer session opened.
        cutoff = self.T0 + timedelta(hours=26) - timedelta(hours=24)
        assert repo.park_purge(cutoff) == 2  # 1 beat + 1 session

        assert repo.park_get_session_by_exam("exam-old") is None
        assert repo.park_get_session_by_exam("exam-new") is not None

    def test_purge_with_nothing_to_do_is_zero(self, repo):
        repo.park_open("exam-fresh", "sem-dallas", "tok-fresh", self.T0)
        assert repo.park_purge(self.T0 - timedelta(days=1)) == 0
        assert repo.park_get_session_by_exam("exam-fresh") is not None

    def test_naive_datetimes_are_treated_as_utc(self, repo):
        """A naive timestamp must not be silently shifted by the server's offset."""
        repo.park_open("exam-naive", "sem-dallas", "tok-naive", datetime(2026, 7, 20, 9, 0, 0))
        assert (
            repo.park_get_session("tok-naive")["created_at"] == "2026-07-20T09:00:00.000000+00:00"
        )

    def test_stores_no_identifying_columns(self, repo):
        """The privacy contract, asserted rather than merely documented.

        Whatever a park row round-trips, it is not an IP, a user-agent, a
        location, a device fingerprint, or a roster id — the columns simply do
        not exist. This guards against a future 'just add a column' change.
        """
        repo.park_open("exam-priv", "sem-dallas", "tok-priv", self.T0)
        repo.park_beat("tok-priv", "AB", "parked", self.T0)

        session_keys = set(repo.park_get_session("tok-priv"))
        tile_keys = set(repo.park_tiles("exam-priv")[0])
        assert session_keys == {"exam_session_id", "tenant_id", "park_token", "created_at"}
        assert tile_keys == {
            "student_hint",
            "state",
            "first_seen_at",
            "last_seen_at",
            "transitions",
        }
        forbidden = {"ip", "ip_address", "user_agent", "location", "device", "student_id", "email"}
        assert not (session_keys | tile_keys) & forbidden


# ── Roster + status ladder (WS-6 P1 gap closure, branch-coverage part 1) ──────


class TestRosterStatus:
    def test_status_ladder_reflects_latest_action(self, repo):
        # Ladder: 0 samples → no_baseline; escalate/schedule_conversation →
        # needs_review; monitor → monitor; anything else → clear.
        repo.put(_make_state("sem:zero", n=0))
        repo.put(_make_state("sem:esc", n=2))
        _seed_manifest(repo, "sub-r1", "sem:esc", action="monitor")
        _seed_manifest(repo, "sub-r2", "sem:esc", action="escalate", created_at="2026-01-02T00:00:00Z")  # strictly later — pins chronological ordering, not insertion-order tie-break
        repo.put(_make_state("sem:conv", n=1))
        _seed_manifest(repo, "sub-r3", "sem:conv", action="schedule_conversation")
        repo.put(_make_state("sem:mon", n=1))
        _seed_manifest(repo, "sub-r4", "sem:mon", action="monitor")
        repo.put(_make_state("sem:clean", n=1))
        _seed_manifest(repo, "sub-r5", "sem:clean", action="no_action")
        repo.put(_make_state("sem:unscored", n=1))  # no manifest at all

        roster = {r["id"]: r for r in repo.roster_for_tenant("sem")}
        assert roster["sem:zero"]["status"] == "no_baseline"
        assert roster["sem:esc"]["status"] == "needs_review"
        assert roster["sem:conv"]["status"] == "needs_review"
        assert roster["sem:mon"]["status"] == "monitor"
        assert roster["sem:clean"]["status"] == "clear"
        assert roster["sem:unscored"]["status"] == "clear"

    def test_roster_status_with_manifest_but_no_action_recorded(self, repo):
        # Different from "sem:unscored" above (no manifest row at all, so
        # the student never appears in the action query's result set): here
        # a manifest row DOES exist but with action=None -- both backends
        # build a {student: latest_action} map with `if action:` guarding
        # the assignment, so a falsy action must still leave the student
        # unmapped rather than mapped to None.
        repo.put(_make_state("sem:no-action-recorded", n=1))
        _seed_manifest(repo, "sub-no-action", "sem:no-action-recorded", action=None)
        roster = {r["id"]: r for r in repo.roster_for_tenant("sem")}
        assert roster["sem:no-action-recorded"]["status"] == "clear"

    def test_roster_names_counts_and_scoping(self, repo):
        state = _make_state("sem:named", n=3)
        repo.put(state)
        repo.set_display_name("sem:named", "Alice Example")
        repo.put(_make_state("sem:anon", n=1))
        repo.put(_make_state("other:outsider", n=1))  # different tenant

        roster = {r["id"]: r for r in repo.roster_for_tenant("sem")}
        assert set(roster) == {"sem:named", "sem:anon"}
        assert roster["sem:named"]["name"] == "Alice Example"
        assert roster["sem:named"]["has_name"] is True
        assert roster["sem:anon"]["has_name"] is False
        assert roster["sem:anon"]["name"].startswith("Student ")
        assert roster["sem:named"]["sample_count"] == 3
        assert roster["sem:named"]["authenticated_count"] == 3  # instructor_verified

    def test_a_named_writer_with_no_papers_is_listed_and_deleted(self, repo):
        # POST /students (routers/students.py:create_writer) makes a writer
        # from get_or_create + set_display_name only: no put(), no samples.
        repo.get_or_create("sem:writer")
        repo.set_display_name("sem:writer", "Ada Writer")
        assert "sem:writer" in repo.list_ids_for_tenant("sem")
        roster = {r["id"]: r for r in repo.roster_for_tenant("sem")}
        assert roster["sem:writer"]["name"] == "Ada Writer"
        assert roster["sem:writer"]["has_name"] is True
        assert roster["sem:writer"]["sample_count"] == 0
        assert roster["sem:writer"]["status"] == "no_baseline"

        assert repo.delete_student("sem:writer") is True
        assert repo.get("sem:writer") is None
        assert repo.get_display_name("sem:writer") == ""
        assert "sem:writer" not in {r["id"] for r in repo.roster_for_tenant("sem")}


# ── Manifest read-model gaps (WS-6 P1 gap closure, branch-coverage part 1,
#    task 2: put_manifest / list_manifests / manifest_stats /
#    list_calibration_runs) ─────────────────────────────────────────────────


class TestManifestUpsertAndTypes:
    def test_put_manifest_upsert_same_submission_id_wins(self, repo):
        # Both backends key the underlying row on submission_id (SQLite's
        # INSERT OR REPLACE, Postgres's ON CONFLICT DO UPDATE) — a second
        # write for the same id must replace the row in place, not append.
        repo.put_manifest(
            "sub-up1",
            "sem:upsert",
            {"created_at": "2026-01-01T00:00:00Z", "flags": ["first"]},
            divergence_score=0.1,
            action="no_action",
        )
        repo.put_manifest(
            "sub-up1",
            "sem:upsert",
            {"created_at": "2026-01-05T00:00:00Z", "flags": ["second"]},
            divergence_score=0.9,
            action="escalate",
        )
        m = repo.get_manifest("sub-up1")
        assert m["action"] == "escalate"
        assert m["divergence_score"] == 0.9
        assert m["manifest"]["flags"] == ["second"]

        result = repo.list_manifests(student_id="sem:upsert")
        assert result["total"] == 1
        assert len(result["items"]) == 1
        assert result["items"][0]["submission_id"] == "sub-up1"
        assert result["items"][0]["action"] == "escalate"

    def test_put_manifest_accepts_context_manifest_object(self, repo):
        # put_manifest's `manifest` param is typed "ContextManifest or its
        # to_dict()" — the hasattr(manifest, "to_json") branch is the real
        # production call shape (context/pipeline.py passes the dataclass
        # itself), not just the dict shortcut every other test in this file
        # uses.
        manifest = ContextManifest(
            submission_id="sub-obj1",
            language={},
            genre={},
            topic={},
            length_regime="short",
            citations={},
            composition_mode={},
            flags=["from_object"],
            created_at="2026-01-03T00:00:00Z",
        )
        repo.put_manifest(
            "sub-obj1", "sem:objtype", manifest, divergence_score=0.25, action="monitor"
        )
        m = repo.get_manifest("sub-obj1")
        assert m["student_id"] == "sem:objtype"
        assert m["action"] == "monitor"
        assert m["divergence_score"] == 0.25
        assert m["manifest"]["flags"] == ["from_object"]

    def test_put_manifest_unsupported_type_is_swallowed(self, repo):
        # Neither hasattr(..., "to_json") nor isinstance(..., dict) — the
        # else arm logs a warning and returns without writing a row
        # (best-effort audit log, never allowed to break the scoring path).
        repo.put_manifest("sub-bad1", "sem:badtype", "not-a-manifest", action="monitor")
        assert repo.get_manifest("sub-bad1") is None
        result = repo.list_manifests(student_id="sem:badtype")
        assert result["total"] == 0


class TestListManifestsFilterBoundaries:
    def test_since_until_boundaries_are_inclusive(self, repo):
        _seed_manifest(repo, "sub-b1", "sem:bounds", created_at="2026-02-01T00:00:00Z")
        _seed_manifest(repo, "sub-b2", "sem:bounds", created_at="2026-02-02T00:00:00Z")
        _seed_manifest(repo, "sub-b3", "sem:bounds", created_at="2026-02-03T00:00:00Z")

        since_result = repo.list_manifests(student_id="sem:bounds", since="2026-02-02T00:00:00Z")
        assert {i["submission_id"] for i in since_result["items"]} == {"sub-b2", "sub-b3"}

        until_result = repo.list_manifests(student_id="sem:bounds", until="2026-02-02T00:00:00Z")
        assert {i["submission_id"] for i in until_result["items"]} == {"sub-b1", "sub-b2"}

    def test_empty_result_set(self, repo):
        _seed_manifest(repo, "sub-e1", "sem:somebody")
        result = repo.list_manifests(student_id="nobody-here")
        assert result == {"total": 0, "limit": 100, "offset": 0, "items": []}


class TestManifestStatsEdgeCases:
    def test_empty_store_denominator_is_safe(self, repo):
        stats = repo.manifest_stats()
        assert stats["total"] == 0
        assert stats["mean_divergence"] is None
        assert stats["by_action"] == {}
        assert stats["by_flag"] == {}
        assert stats["by_length_regime"] == {}

    def test_since_cutoff_excludes_everything(self, repo):
        _seed_manifest(repo, "sub-st1", "sem:stats1", created_at="2026-01-01T00:00:00Z")
        stats = repo.manifest_stats(since="2026-06-01T00:00:00Z")
        assert stats["total"] == 0
        assert stats["mean_divergence"] is None
        assert stats["since"] == "2026-06-01T00:00:00Z"

    def test_until_filters_a_subset(self, repo):
        _seed_manifest(repo, "sub-st2", "sem:stats2", created_at="2026-01-01T00:00:00Z")
        _seed_manifest(repo, "sub-st3", "sem:stats2", created_at="2026-03-01T00:00:00Z")
        stats = repo.manifest_stats(until="2026-01-15T00:00:00Z")
        assert stats["total"] == 1

    def test_divergence_none_excluded_from_mean(self, repo):
        # A manifest written without a divergence_score (None) must not
        # pull the running mean toward zero — the loop only accumulates
        # rows where the score is not None.
        repo.put_manifest(
            "sub-st4", "sem:stats3", {"created_at": "2026-01-01T00:00:00Z"}, action="no_action"
        )
        repo.put_manifest(
            "sub-st5",
            "sem:stats3",
            {"created_at": "2026-01-01T00:00:00Z"},
            divergence_score=0.6,
            action="monitor",
        )
        stats = repo.manifest_stats()
        assert stats["total"] == 2
        assert stats["mean_divergence"] == 0.6


class TestCalibrationRunsListFilters:
    def test_list_calibration_runs_on_empty_store(self, repo):
        result = repo.list_calibration_runs()
        assert result == {"total": 0, "limit": 50, "offset": 0, "items": []}

    def test_list_calibration_runs_filters_by_dataset_label(self, repo):
        repo.start_calibration_run("dataset-E")
        run_f = repo.start_calibration_run("dataset-F")
        result = repo.list_calibration_runs(dataset_label="dataset-F")
        assert result["total"] == 1
        assert result["items"][0]["id"] == run_f
        assert result["items"][0]["dataset_label"] == "dataset-F"

    def test_list_calibration_runs_orders_newest_first_with_distinct_timestamps(self, repo):
        run_first = repo.start_calibration_run("dataset-G")
        run_second = repo.start_calibration_run("dataset-H")

        first_started_at = repo.get_calibration_run(run_first)["started_at"]
        second_started_at = repo.get_calibration_run(run_second)["started_at"]
        assert first_started_at != second_started_at

        result = repo.list_calibration_runs()
        ids_newest_first = [item["id"] for item in result["items"]]
        assert ids_newest_first.index(run_second) < ids_newest_first.index(run_first)


# ── Deletion, inventory, and correction branch gaps (WS-6 P1 gap closure,
#    branch-coverage part 1, task 3: delete_student / delete_tenant_students /
#    student_data_inventory / put_correction / set_display_name /
#    get_fused_scores / get_ai_likelihood_scores) ────────────────────────────


class TestDeleteStudentFullFootprint:
    def test_delete_removes_every_associated_record(self, repo):
        # TestDeleteStudent (above) already covers the unknown-id False arm
        # and the bare-profile True arm. This closes the branches that only
        # fire when the student *also* has manifests (sub_ids truthy — the
        # orphaned-corrections-by-submission_id purge), a display name row
        # (Postgres's explicit `name_row is not None` arm — SQLite's DELETE
        # is unconditional SQL and has no equivalent branch), and a live
        # original.fusion.peers module (the sys.modules guard's True arm).
        import original.fusion.peers  # noqa: F401 — populates sys.modules so
        # the `if _fusion_peers is not None:` guard in both delete_student
        # implementations takes its True arm; clear_student() is documented
        # as a safe no-op for a student with nothing cached
        # (original/fusion/peers.py:clear_student).

        repo.put(_make_state("sem:ferpa", n=2))
        repo.set_display_name("sem:ferpa", "FERPA Student")
        _seed_manifest(repo, "sub-ferpa1", "sem:ferpa", action="monitor")
        repo.put_correction("sub-ferpa1", True, student_id="sem:ferpa")
        repo.put_fidelity_score("sub-ferpa1", "sem:ferpa", 0.8, is_authentic=True)
        repo.put_ai_likelihood_score("sub-ferpa1", "sem:ferpa", 0.3, "low")
        repo.put_fused_score("sub-ferpa1", "sem:ferpa", 0.5, 0.6, "low", {"peer_centered_z": 0.1})
        repo.put_rule_d_profile("sem:ferpa", "b" * 64, {"words": 300})
        # C1, 2026-09 fix pass: four more student-scoped tables the original
        # erasure pass missed — each carries FERPA-relevant PII (a display
        # name, an email + unredeemed magic link, or just identifying rows).
        repo.put_bluebook_submission(
            {
                "id": "bbsub-ferpa1",
                "exam_id": None,
                "tenant_id": "sem",
                "student_id": "sem:ferpa",
                "candidate": "FERPA Student",
                "exam_title": "Midterm",
                "course": "",
                "word_count": 400,
                "time_min": 30,
                "stylometric": None,
                "ai_score": None,
                "status": "SUBMITTED",
                "submission_uuid": None,
            }
        )
        repo.get_or_create_bluebook_session("exam-ferpa1", "sem:ferpa", "sem", 3600)
        repo.open_formation_pathway("sem:ferpa", submission_id="sub-ferpa1", reason="test")
        repo.put_baseline_request(
            "extreq-ferpa1",
            "sem:ferpa",
            "pending",
            1234567890.0,
            '{"student_id": "sem:ferpa", "student_email": "ferpa@sem.edu", '
            '"magic_link": "https://bbook.example/m/abc123"}',
        )
        # The audit log is a read surface too, and its details_json can carry
        # PII (e.g. a submission excerpt) — FERPA erasure must purge it, not
        # just the scoring tables. Seeded via the protocol, like every other
        # row here.
        repo.log_audit(
            action="score",
            student_id="sem:ferpa",
            details={"submission_id": "sub-ferpa1"},
        )

        # Sanity: everything is actually there before deleting.
        assert repo.student_data_inventory("sem:ferpa") is not None
        assert "sem:ferpa" in {r["id"] for r in repo.roster_for_tenant("sem")}
        # >= 1, not == 1: open_formation_pathway logs its own audit row
        # alongside the explicit one below.
        assert repo.list_audit(student_id="sem:ferpa")["total"] >= 1

        assert repo.delete_student("sem:ferpa") is True

        # FERPA right-to-erasure: nothing of the student survives, on any
        # read surface the Repository protocol exposes.
        assert repo.get("sem:ferpa") is None
        assert repo.student_data_inventory("sem:ferpa") is None
        assert repo.get_display_name("sem:ferpa") == ""
        assert "sem:ferpa" not in {r["id"] for r in repo.roster_for_tenant("sem")}
        assert repo.get_fused_scores(student_id="sem:ferpa") == []
        assert repo.get_rule_d_profiles("sem:ferpa") == {}
        assert repo.get_teacher_verdict("sem:ferpa", "sub-ferpa1") is None
        assert repo.get_ai_likelihood_scores(student_id="sem:ferpa") == []
        assert repo.get_authentic_fidelities("sem:ferpa") == []
        assert repo.list_corrections(student_id="sem:ferpa")["items"] == []
        assert repo.list_corrections(submission_id="sub-ferpa1")["items"] == []
        assert repo.list_manifests(student_id="sem:ferpa")["total"] == 0
        assert repo.list_audit(student_id="sem:ferpa")["items"] == []
        assert not any(
            s["student_id"] == "sem:ferpa" for s in repo.list_bluebook_submissions("sem")
        )
        assert repo.get_bluebook_session("exam-ferpa1", "sem:ferpa") is None
        assert repo.get_formation_pathway("sem:ferpa") is None
        assert not any(
            r["student_id"] == "sem:ferpa" for r in repo.load_baseline_requests()
        )

    def test_delete_legacy_flat_student_does_not_purge_other_tenants_audit_log(self, repo):
        # Final whole-branch review, C1: audit_log stores the LOCAL id for a
        # colon-scoped student (log_audit's _split_for_audit splits
        # "sem:alice" into tenant_id="sem", student_id="alice"), so a
        # legacy-flat student who happens to share that same local id
        # ("alice", no colon) is a real collision risk on Postgres, where
        # audit_log has separate tenant_id/student_id columns. delete_student's
        # else-branch (colon-less student_id) used to purge audit_log by
        # student_id alone with no tenant_id predicate at all, so deleting
        # legacy-flat "alice" would also wipe tenant "sem"'s "sem:alice"
        # audit history. SQLite has no equivalent bug: it stores the full
        # scoped string in audit_log.student_id, so "alice" != "sem:alice"
        # there and no collision is possible — this is a Postgres-only
        # regression, but the test runs on both backends via the shared
        # `repo` fixture since the assertion holds (vacuously, on sqlite).
        #
        # Deliberately not asserted here: repo.list_audit(student_id="alice")
        # totals. list_audit()'s own colon-less else-branch (line ~1930) had
        # the identical missing-tenant-predicate shape and would have matched
        # BOTH rows once they collide — a separate cross-tenant READ leak,
        # fixed and covered by TestListAuditLegacyFlatTenantScoping below.
        # Querying by "sem:alice" always takes list_audit's `if tenant_id is
        # not None` arm, which already filters correctly on both columns, so
        # it stays a clean probe of delete_student's fix.
        repo.put(_make_state("sem:alice", n=1))
        repo.put(_make_state("alice", n=1))

        repo.log_audit(action="score", student_id="sem:alice", details={})
        repo.log_audit(action="score", student_id="alice", details={})

        assert repo.list_audit(student_id="sem:alice")["total"] == 1

        assert repo.delete_student("alice") is True

        # The tenant-scoped student sharing the same local id must survive
        # untouched — this is the actual regression being guarded against.
        result = repo.list_audit(student_id="sem:alice")
        assert result["total"] == 1
        assert result["items"][0]["student_id"] == "sem:alice"

    def test_delete_legacy_flat_student_still_purges_own_audit_log(self, repo):
        # Regression guard for the fix itself: the else-branch's added
        # `tenant_id IS NULL` predicate must not become so narrow that a
        # genuinely legacy-flat student (no colliding tenant-scoped student)
        # stops having their own audit rows purged on FERPA erasure. No
        # local-id collision here, so this also incidentally sidesteps
        # list_audit's own else-branch quirk noted above.
        repo.put(_make_state("solo-legacy-flat", n=1))
        repo.log_audit(action="score", student_id="solo-legacy-flat", details={})
        assert repo.list_audit(student_id="solo-legacy-flat")["total"] == 1

        assert repo.delete_student("solo-legacy-flat") is True

        assert repo.list_audit(student_id="solo-legacy-flat")["items"] == []


class TestListAuditLegacyFlatTenantScoping:
    def test_legacy_flat_lookup_does_not_leak_other_tenants_audit_log(self, repo):
        # Sibling bug to delete_student's fix in 77ec3741 (same file):
        # list_audit's own colon-less else-branch (line ~1930) had the
        # identical missing-tenant-predicate shape. audit_log stores the
        # LOCAL id for a colon-scoped student (log_audit's _split_for_audit
        # splits "sem:alice" into tenant_id="sem", student_id="alice"), so on
        # Postgres — where audit_log has separate tenant_id/student_id
        # columns — querying list_audit(student_id="alice") for a genuinely
        # colon-less "alice" would ALSO match tenant "sem"'s "sem:alice" row:
        # a cross-tenant audit-log READ LEAK (not just a deletion bug), and
        # details_json can carry PII (IPs, submission ids, actor emails).
        # SQLite stores the full scoped string in audit_log.student_id, so
        # "alice" != "sem:alice" there and no collision is possible — this is
        # a Postgres-only regression, but the test runs on both backends via
        # the shared `repo` fixture since the assertion holds (vacuously) on
        # sqlite too.
        repo.put(_make_state("sem:alice", n=1))
        repo.put(_make_state("alice", n=1))

        repo.log_audit(action="score", student_id="sem:alice", details={"note": "tenant-scoped"})
        repo.log_audit(action="score", student_id="alice", details={"note": "legacy-flat"})

        result = repo.list_audit(student_id="alice")

        assert result["total"] == 1
        assert len(result["items"]) == 1
        assert result["items"][0]["student_id"] == "alice"
        assert all(item["tenant_id"] != "sem" for item in result["items"])

    def test_tenant_scoped_lookup_still_works_after_fix(self, repo):
        # Regression guard: the fix must only touch the else (colon-less)
        # branch — the `if tenant_id is not None` arm for a colon-scoped
        # lookup ("sem:alice") must keep matching only that tenant's own row.
        repo.put(_make_state("sem:alice", n=1))
        repo.put(_make_state("alice", n=1))

        repo.log_audit(action="score", student_id="sem:alice", details={})
        repo.log_audit(action="score", student_id="alice", details={})

        result = repo.list_audit(student_id="sem:alice")

        assert result["total"] == 1
        assert result["items"][0]["student_id"] == "sem:alice"


class TestDeleteTenantStudentsEmptyTenant:
    def test_empty_tenant_returns_zero_with_no_failures(self, repo):
        # Zero-ids arm: list_ids_for_tenant comes back empty, so the for
        # loop over ids_to_delete never enters its body at all.
        result = repo.delete_tenant_students("no-such-tenant-at-all")
        assert result == {"deleted_count": 0, "failed_ids": []}


class TestStudentDataInventoryManifestBreakdown:
    def test_manifests_grouped_by_action(self, repo):
        # TestStudentDataInventory (above) covers the unknown-student None
        # arm and a known student with zero manifests. This closes the
        # manifest_rows-truthy arm: the per-action breakdown loop only runs
        # when there is at least one manifest row to group.
        repo.put(_make_state("sem:inv2", n=1))
        _seed_manifest(repo, "sub-inv2a", "sem:inv2", action="monitor")
        _seed_manifest(
            repo, "sub-inv2b", "sem:inv2", action="monitor", created_at="2026-01-02T00:00:00Z"
        )
        _seed_manifest(
            repo, "sub-inv2c", "sem:inv2", action="escalate", created_at="2026-01-03T00:00:00Z"
        )

        inv = repo.student_data_inventory("sem:inv2")
        manifests = inv["data_categories"]["submission_manifests"]
        assert manifests["total"] == 3
        assert manifests["by_action"]["monitor"]["count"] == 2
        assert manifests["by_action"]["escalate"]["count"] == 1


class TestStudentDataInventoryLegacyFlatAuditCount:
    def test_legacy_flat_student_audit_count_is_not_under_reported(self, repo):
        # Third instance of the same bug family as 77ec3741 (delete_student)
        # and 994e8efb (list_audit): student_data_inventory's audit_count
        # query reuses split_scoped_id's tenant_id/local_id -- the general
        # shim, which assigns the "__legacy_flat__" sentinel for a colon-less
        # id -- to filter AuditLogEntry. But audit_log rows for a colon-less
        # student are written with tenant_id=NULL (log_audit's
        # _split_for_audit, a different rule: derive only when the id has a
        # colon). "__legacy_flat__" never matches NULL, so this query always
        # returns 0 for a genuinely legacy-flat student even when real audit
        # history exists. Unlike the two siblings this isn't a cross-tenant
        # leak -- the sentinel matches nothing, so it's a silent
        # under-count -- but student_data_inventory backs
        # GET /students/{id}/data-inventory, whose stated purpose is FERPA
        # proof of what's on file, so telling a legacy-flat student their
        # audit history is empty when it isn't is the wrong kind of wrong.
        repo.put(_make_state("solo-legacy-flat-audit", n=1))
        repo.log_audit(action="score", student_id="solo-legacy-flat-audit", details={})
        repo.log_audit(action="view", student_id="solo-legacy-flat-audit", details={})

        inv = repo.student_data_inventory("solo-legacy-flat-audit")

        assert inv["data_categories"]["audit_log_entries"]["count"] == 2


class TestLogAuditExplicitTenantWithScopedStudentId:
    def test_explicit_tenant_and_colon_scoped_id_both_passed(self, repo):
        # Final-review bug: bluebook.py's log_audit call sites (magic_launch,
        # record_submission) pass BOTH an explicit tenant_id AND a
        # colon-scoped student_id (e.g. tenant_id="sem", student_id=
        # "sem:alice") -- the calling convention every other production
        # caller in this codebase avoids. PostgresRepository._split_for_audit
        # only strips the colon when tenant_id is None, so with both passed
        # the colon-stripping never fired and the row was stored with
        # student_id="sem:alice" (colon still embedded) and tenant_id="sem".
        # Every reader (list_audit, delete_student, student_data_inventory)
        # re-derives via _split_for_audit(student_id, None), expecting
        # student_id to be the BARE local id whenever tenant_id is set --
        # so a row written this way could never be found, purged, or
        # counted correctly. log_audit must always normalize a colon-scoped
        # student_id to its bare local id, independent of whether the
        # caller also passed tenant_id explicitly.
        repo.log_audit(action="test", student_id="sem:alice", tenant_id="sem")

        result = repo.list_audit(student_id="sem:alice")

        assert result["total"] == 1
        assert result["items"][0]["action"] == "test"
        assert result["items"][0]["student_id"] == "sem:alice"
        assert result["items"][0]["tenant_id"] == "sem"

    def test_caller_tenant_id_wins_over_colon_prefix_when_they_disagree(self, repo):
        # The caller's explicit tenant_id is authoritative -- it must not be
        # silently overwritten by whatever tenant the colon prefix implies.
        # This guards against a naive fix that always re-derives tenant_id
        # from the colon prefix instead of only filling it in when the
        # caller left it as None. Looked up by action rather than
        # student_id: the two backends compose the stored student_id
        # differently in a tenant_id/colon-prefix mismatch (Postgres
        # normalizes to the bare local id under the caller's tenant, SQLite
        # keeps the original string verbatim -- not the invariant under
        # test here), but both must agree that tenant_id stays the
        # caller's "sem", not the colon prefix's "other".
        repo.log_audit(action="test-tenant-wins", student_id="other:bob", tenant_id="sem")

        result = repo.list_audit(action="test-tenant-wins")

        assert result["total"] == 1
        assert result["items"][0]["tenant_id"] == "sem"

    def test_no_explicit_tenant_still_derives_from_colon_prefix(self, repo):
        # Regression guard: the existing correct calling convention (no
        # tenant_id, colon-scoped student_id) must be unaffected by the fix.
        repo.log_audit(action="test", student_id="sem:carol")

        result = repo.list_audit(student_id="sem:carol")

        assert result["total"] == 1
        assert result["items"][0]["student_id"] == "sem:carol"
        assert result["items"][0]["tenant_id"] == "sem"

    def test_bare_tenant_with_colon_less_student_id_unaffected(self, repo):
        # Regression guard: the other existing correct calling convention
        # (bare tenant_id, colon-less student_id) must be unaffected too --
        # there's no colon to strip, so this call shape must be untouched
        # by the fix. Looked up by action rather than
        # list_audit(student_id="dave") -- that lookup path re-derives via
        # _split_for_audit(student_id, None), which treats a colon-less id
        # as implying tenant_id IS NULL and so would not match this row's
        # explicit tenant_id="sem" either before or after this fix; that's
        # an orthogonal, pre-existing list_audit quirk, not something this
        # fix touches. Not asserting the exact returned student_id string:
        # Postgres's list_audit formats it scoped ("sem:dave", via
        # join_scoped_id whenever tenant_id is set) while SQLite returns
        # the stored column verbatim ("dave") -- a pre-existing read-side
        # formatting difference between backends, unrelated to this fix.
        repo.log_audit(action="test-bare-tenant-colonless", student_id="dave", tenant_id="sem")

        result = repo.list_audit(action="test-bare-tenant-colonless")

        assert result["total"] == 1
        assert result["items"][0]["tenant_id"] == "sem"


class TestPutCorrectionFallbackChain:
    def test_explicit_divergence_score_not_overwritten_by_manifest(self, repo):
        # original_divergence_score is supplied directly, but student_id is
        # not — the compound auto-fill condition is still True (it enters
        # the `existing is not None` block to fill in student_id and
        # original_action from the manifest), but the nested
        # `if original_divergence_score is None:` must take its False arm
        # and leave the caller-supplied value alone.
        _seed_manifest(repo, "sub-corr-div", "sem:corrdiv", action="escalate")
        cid = repo.put_correction(
            "sub-corr-div",
            False,
            original_divergence_score=0.42,
            created_at="2026-04-01T00:00:00Z",
        )
        assert cid is not None
        item = repo.list_corrections(submission_id="sub-corr-div")["items"][0]
        assert item["student_id"] == "sem:corrdiv"  # still auto-filled from the manifest
        assert item["original_divergence_score"] == 0.42  # NOT overwritten by the manifest's 0.2
        assert item["created_at"].startswith("2026-04-01")

    def test_falls_back_to_score_audit_row_when_no_manifest(self, repo):
        # No manifest exists for this submission_id at all, so student_id
        # is still None after the manifest auto-fill attempt — both
        # backends then fall back to the most recent action='score'
        # audit_log row for this submission (store.py inlines the query;
        # Postgres delegates to submission_student_id(), which checks the
        # same two sources in the same order).
        repo.log_audit(
            action="score",
            student_id="sem:auditfallback",
            details={"submission_id": "sub-corr-audit"},
        )
        cid = repo.put_correction("sub-corr-audit", True)
        assert cid is not None
        item = repo.list_corrections(submission_id="sub-corr-audit")["items"][0]
        assert item["student_id"] == "sem:auditfallback"

    def test_student_id_stays_none_when_totally_unresolvable(self, repo):
        # No manifest, no matching audit_log row, no explicit student_id —
        # every fallback in the chain comes up empty and student_id is
        # persisted as None rather than raising.
        cid = repo.put_correction("sub-corr-orphan", False)
        assert cid is not None
        item = repo.list_corrections(submission_id="sub-corr-orphan")["items"][0]
        assert item["student_id"] is None

    def test_same_submission_twice_both_retained(self, repo):
        # Corrections are an append-only feedback log, not an upsert keyed
        # on submission_id — an instructor revising their own earlier call
        # must not silently erase the first entry.
        repo.put_correction("sub-corr-twice", False, student_id="sem:twice", reviewer="profA")
        repo.put_correction("sub-corr-twice", True, student_id="sem:twice", reviewer="profB")
        result = repo.list_corrections(submission_id="sub-corr-twice")
        assert result["total"] == 2
        reviewers = {item["reviewer"] for item in result["items"]}
        assert reviewers == {"profA", "profB"}


class TestSetDisplayNameBlankAndUpdate:
    def test_blank_name_does_not_overwrite_existing(self, repo):
        repo.set_display_name("sem:blankguard", "Real Name")
        repo.set_display_name("sem:blankguard", "   ")  # blank after strip -- a no-op
        assert repo.get_display_name("sem:blankguard") == "Real Name"

    def test_set_twice_latest_name_wins(self, repo):
        repo.set_display_name("sem:renamed", "First Name")
        repo.set_display_name("sem:renamed", "Second Name")
        assert repo.get_display_name("sem:renamed") == "Second Name"


class TestFusedAndAiLikelihoodScoresEmptyVsPopulated:
    def test_get_fused_scores_empty_no_filter(self, repo):
        assert repo.get_fused_scores() == []

    def test_get_fused_scores_populated_filtered_by_student(self, repo):
        repo.put_fused_score(
            "sub-fs1", "sem:fused1", 0.4, 0.6, "low", {"peer_centered_z": 0.2, "compression": 0.1}
        )
        repo.put_fused_score("sub-fs2", "sem:fused2", 1.2, 0.9, "high", {"peer_centered_z": 0.8})

        result = repo.get_fused_scores(student_id="sem:fused1")
        assert len(result) == 1
        assert result[0]["submission_id"] == "sub-fs1"
        assert result[0]["student_id"] == "sem:fused1"
        assert result[0]["channels"]["peer_centered_z"] == 0.2

    def test_get_ai_likelihood_scores_empty_no_filter(self, repo):
        assert repo.get_ai_likelihood_scores() == []

    def test_get_ai_likelihood_scores_populated_filtered_by_student(self, repo):
        repo.put_ai_likelihood_score("sub-ai1", "sem:ai1", 0.7, "high")
        repo.put_ai_likelihood_score("sub-ai2", "sem:ai2", 0.2, "low")

        result = repo.get_ai_likelihood_scores(student_id="sem:ai1")
        assert len(result) == 1
        assert result[0]["submission_id"] == "sub-ai1"
        assert result[0]["band"] == "high"


# ── T-08: FERPA delete completeness (docs/testing/03-api-persistence.md §2) ───
#
# The eight tables the 2026-09-02 architecture review named when it found
# delete_student incomplete while `store.delete_student`'s own docstring
# claims completeness. Asserted as a *lower bound* on the metadata-derived
# set below so the derivation can never silently shrink (a renamed table, a
# dropped column, or a stray `if` in the derivation would otherwise quietly
# make the completeness test weaker instead of failing).
T08_REQUIRED_STUDENT_TABLES = frozenset(
    {
        "student_profiles",
        "fidelity_scores",
        "submission_manifests",
        "corrections",
        "bluebook_submissions",
        "baseline_requests",
        "formation_pathways",
        "audit_log",
    }
)


def _student_keyed_tables() -> list[str]:
    """Every live-schema table carrying a ``student_id`` column, derived from
    ``LiveBase.metadata`` rather than hardcoded.

    Derivation, not a literal list, is the point: a new student-keyed table
    added to ``original/db/models/live.py`` without a matching DELETE in
    ``delete_student`` must turn this suite red on its own, with no test
    edit. (``bluebook_sessions`` is deliberately absent — it keys sittings on
    ``student_key``, not ``student_id``, so no ``student_id``-based erasure
    predicate can reach it. That is a separate gap, noted here so its absence
    reads as a known fact rather than an oversight.)
    """
    from original.db.models.live import LiveBase

    return sorted(
        name for name, table in LiveBase.metadata.tables.items() if "student_id" in table.c
    )


def _seed_every_student_table(repo, scoped_id: str, tenant_id: str) -> None:
    """Write one row keyed to ``scoped_id`` into every table in
    ``_student_keyed_tables()``, using only public Repository methods.

    Every one of the eleven derived tables has a public writer on the
    protocol, so nothing here reaches into a backend connection. Keep this
    mapping exhaustive: a table added to the schema without a writer here
    makes the pre-delete floor assertion fail loudly rather than letting the
    completeness claim quietly stop covering it.
    """
    # Postgres FKs every student-scoped table to tenants.tenant_id, so the
    # tenant row has to exist before anything else is written.
    repo.put_tenant(tenant_id, "T-08 Seminary", environment="demo")

    repo.put(_make_state(scoped_id, n=2))                       # student_profiles
    repo.set_display_name(scoped_id, "Tess Eight")              # student_names
    _seed_manifest(repo, "sub-t08", scoped_id)                  # submission_manifests
    repo.put_fidelity_score("sub-t08", scoped_id, 0.91, True)   # fidelity_scores
    repo.put_ai_likelihood_score("sub-t08", scoped_id, 0.3, "low")  # ai_likelihood_scores
    repo.put_fused_score(                                       # fused_scores
        "sub-t08", scoped_id, 0.4, 0.6, "low", {"peer_centered_z": 0.2, "compression": 0.1}
    )
    repo.put_rule_d_profile(scoped_id, "a" * 64, {"words": 300})  # rule_d_profiles
    repo.put_teacher_verdict(                                   # teacher_verdicts
        scoped_id, "sub-t08", {"choice": "looks_fine", "teacher_id": "profT08"}
    )
    # A correction on a submission that has NO manifest, so this row can only
    # be reached through its student_id — the submission_id sweep both
    # backends also run would otherwise mask a student_id gap.
    repo.put_correction("sub-t08-unmanifested", False, student_id=scoped_id, reviewer="profT08")
    repo.put_bluebook_exam({"id": "exam-t08", "tenant_id": tenant_id, "title": "T08 Midterm"})
    repo.put_bluebook_submission(                               # bluebook_submissions
        {
            "id": "bbsub-t08",
            "tenant_id": tenant_id,
            "exam_id": "exam-t08",
            "student_id": scoped_id,
            "candidate": "Tess Eight",
            "word_count": 500,
        }
    )
    repo.open_formation_pathway(                                # formation_pathways
        scoped_id, submission_id="sub-t08", reason="t-08 completeness seed"
    )
    repo.put_baseline_request(                                  # baseline_requests
        "req-t08", scoped_id, "pending", 1000.0, json.dumps({"tag": "t-08"})
    )
    repo.log_audit(                                             # audit_log
        action="score", student_id=scoped_id, details={"submission_id": "sub-t08"}
    )
    repo.consume_proctor_attestation(                           # consumed_attestations
        "jti-t08", tenant_id, "exam-t08", scoped_id
    )
    repo.put_enrollment("course-t08", scoped_id, tenant_id)     # bluebook_enrollments
    repo.put_join_request("course-t08b", scoped_id, tenant_id)  # bluebook_join_requests
    repo.put_past_paper(                                        # student_past_papers
        {
            "paper_id": "paper-t08",
            "tenant_id": tenant_id,
            "student_id": scoped_id,
            "title": "t-08 shared paper",
            "text": "t-08 completeness seed paper text",
            "word_count": 5,
            "baseline_source": "independent",
        }
    )


def _count_student_rows(repo, table_names: list[str], scoped_id: str) -> dict[str, int]:
    """READ-ONLY per-table row counts for ``scoped_id``.

    THE ONE DELIBERATE EXCEPTION to this module's public-interface-only rule
    (see the file docstring). T-08 is precisely the claim that
    ``delete_student`` leaves rows behind in tables the public API has no
    reader for — ``baseline_requests`` and ``bluebook_submissions`` have no
    per-student public read at all — so proving erasure means counting the
    rows themselves. This function only ever SELECTs; nothing here writes.

    Ids are matched in both forms (the scoped ``"tenant:local"`` string
    SQLite stores, and the bare local id Postgres splits it into) rather than
    per-backend, because the ``repo`` fixture hands each test a database
    containing exactly one student: an id-form-agnostic match is therefore
    both sufficient and strictly more conservative — it cannot miss a leaked
    row because of a storage-convention difference between the two backends.
    """
    ids = {scoped_id}
    if ":" in scoped_id:
        ids.add(scoped_id.split(":", 1)[1])

    if isinstance(repo, PostgresRepository):
        from sqlalchemy import func, select

        from original.db import postgres_session
        from original.db.models.live import LiveBase

        counts: dict[str, int] = {}
        with postgres_session.get_engine().connect() as conn:
            for name in table_names:
                table = LiveBase.metadata.tables[name]
                counts[name] = conn.execute(
                    select(func.count()).select_from(table).where(table.c.student_id.in_(ids))
                ).scalar_one()
        return counts

    from original import store

    counts = {}
    with store._get_conn() as conn:
        present = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for name in table_names:
            if name not in present:
                # Not silently skipped: 0 here makes the pre-delete floor
                # assertion fail and name the table, which is the honest
                # outcome for "the schema this backend has cannot hold that
                # row at all".
                counts[name] = 0
                continue
            placeholders = ",".join("?" * len(ids))
            counts[name] = conn.execute(
                f"SELECT COUNT(*) FROM {name} WHERE student_id IN ({placeholders})",  # noqa: S608
                tuple(sorted(ids)),
            ).fetchone()[0]
    return counts


class TestDeleteStudentCompleteness:
    def test_student_keyed_table_set_is_derived_not_hardcoded(self):
        derived = set(_student_keyed_tables())
        missing = sorted(T08_REQUIRED_STUDENT_TABLES - derived)
        assert not missing, (
            "the metadata derivation no longer reaches tables the FERPA "
            f"erasure path must cover: {missing}. Either a table was renamed "
            "or its student_id column was dropped/renamed — the completeness "
            "test below silently stops checking it, so fix the derivation "
            "(or this floor) before trusting a green delete_student."
        )
        # And the derivation must be strictly richer than the floor, or it is
        # just the hardcoded list wearing a metadata costume.
        assert derived - T08_REQUIRED_STUDENT_TABLES

    def test_delete_student_removes_rows_from_every_student_keyed_table(self, repo):
        """T-08, FIXED: delete_student used to leave rows in student-keyed
        tables. Closed by covering the four missing tables in FERPA erasure
        (bluebook_submissions, bluebook_sessions, formation_pathways,
        baseline_requests — and, on this branch, lti_subjects /
        canvas_asset_reports for the yet-unmerged Canvas asset-processor
        feature) on both backends. The assertion below reports the full
        surviving set, so a regression's failure text is the erasure gap
        inventory again.
        """
        tenant_id = "sem-t08"
        scoped_id = f"{tenant_id}:tess"
        tables = _student_keyed_tables()

        _seed_every_student_table(repo, scoped_id, tenant_id)

        # Floor FIRST: every table must actually hold a row before deletion,
        # so a seed that silently failed can never masquerade as successful
        # erasure. A broken seed fails here, not on the count below.
        before = _count_student_rows(repo, tables, scoped_id)
        unseeded = sorted(name for name, n in before.items() if n < 1)
        assert not unseeded, (
            f"seeding failed — no row landed in {unseeded}; this test proves "
            "nothing about erasure until every student-keyed table is "
            f"populated first (counts: {before})"
        )

        assert repo.delete_student(scoped_id) is True

        after = _count_student_rows(repo, tables, scoped_id)
        leaked = {name: n for name, n in sorted(after.items()) if n}
        assert not leaked, (
            "delete_student claims FERPA-complete erasure but left rows "
            f"behind for {scoped_id} in: {leaked} (pre-delete counts: "
            f"{before}). Every table carrying a student_id must be purged."
        )

    @staticmethod
    def _seed_bluebook_only(repo, sid: str, tenant: str, exam_id: str) -> None:
        """Every row a Bluebook-only student can own. No profile: a tenant
        without Original never creates one (routers/bluebook_accounts.py)."""
        repo.put_user(sid, f"{sid.split(':')[1]}@x.edu", "!invited", "student", tenant, "Stu")
        repo.put_invite(
            {
                "invite_id": f"inv-{sid}",
                "tenant_id": tenant,
                "user_id": sid,
                "course_id": "bb-course",
                "token_hash": f"hash-{sid}",
                "created_by": f"{tenant}:teacher",
                "created_at": "2026-09-28T00:00:00+00:00",
                "expires_at": "2026-10-05T00:00:00+00:00",
            }
        )
        repo.put_enrollment("bb-course", sid, tenant)
        repo.get_or_create_bluebook_session(exam_id, sid, tenant, 600)
        repo.put_bluebook_submission(
            {
                "id": f"bbsub-{sid}",
                "tenant_id": tenant,
                "exam_id": exam_id,
                "student_id": sid,
                "candidate": "Stu",
                "word_count": 3,
                "text": "my own words",
                "warnings": [{"type": "tab_switch"}],
            }
        )
        repo.log_audit(action="bluebook_dashboard_start", tenant_id=tenant, student_id=sid)
        repo.consume_proctor_attestation(f"jti-{sid}", tenant, exam_id, sid)

    def test_delete_student_without_a_profile_purges_bluebook_rows(self, repo):
        """A Bluebook-only student has no Original profile, and erasure used
        to return False on that alone — purging nothing."""
        tenant = "bb-erase"
        sid, peer = f"{tenant}:gone", f"{tenant}:stays"
        repo.put_tenant(tenant, "BB Erase", environment="production")
        repo.set_tenant_products(tenant, ["bluebook"])
        repo.put_user(f"{tenant}:teacher", "t@x.edu", "hash-t", "professor", tenant, "T")
        repo.put_bluebook_exam({"id": "bb-exam", "tenant_id": tenant, "title": "Midterm"})
        for s in (sid, peer):
            self._seed_bluebook_only(repo, s, tenant, "bb-exam")
        assert repo.get(sid) is None
        assert repo.get_user(sid) and repo.latest_invite_for_user(sid)

        assert repo.delete_student(sid) is True

        assert repo.get_user(sid) is None
        assert repo.latest_invite_for_user(sid) is None
        assert repo.list_enrollments_for_student(sid) == []
        assert repo.get_bluebook_session("bb-exam", sid) is None
        assert repo.list_bluebook_submissions_for_student(sid) == []
        assert repo.list_audit(student_id=sid)["total"] == 0
        leaked = {
            n: c for n, c in _count_student_rows(repo, _student_keyed_tables(), sid).items() if c
        }
        assert not leaked, leaked
        # A second erasure finds nothing — and the classmate, the teacher, and
        # the exam itself are untouched.
        assert repo.delete_student(sid) is False
        assert repo.get_user(peer) and repo.latest_invite_for_user(peer)
        assert repo.list_enrollments_for_student(peer)
        assert repo.get_bluebook_session("bb-exam", peer) is not None
        assert len(repo.list_bluebook_submissions_for_student(peer)) == 1
        assert repo.list_audit(student_id=peer)["total"] == 1
        assert repo.get_user(f"{tenant}:teacher")["role"] == "professor"
        assert repo.get_bluebook_exam("bb-exam") is not None

    def test_audit_rows_alone_do_not_make_a_student_erasable(self, repo):
        """The erasure routes re-log a receipt keyed to the erased id (and a
        not_found row for an unknown one). Counting audit rows as "the
        student exists" would let a repeat erasure delete its own receipt."""
        repo.put_tenant("bb-rcpt", "BB", environment="production")
        repo.log_audit(action="student_delete", student_id="bb-rcpt:ghost", result="ok")
        assert repo.delete_student("bb-rcpt:ghost") is False
        assert repo.list_audit(student_id="bb-rcpt:ghost")["total"] == 1

    def test_staff_login_row_is_never_a_bluebook_footprint(self, repo):
        repo.put_tenant("bb-staff", "BB", environment="production")
        repo.put_user("bb-staff:prof", "p@x.edu", "hash-p", "professor", "bb-staff", "P")
        assert repo.delete_student("bb-staff:prof") is False
        assert repo.get_user("bb-staff:prof")["role"] == "professor"


class TestDeleteTenantStudentsBluebookOnly:
    """Bulk erasure used to enumerate student_profiles only, so a Bluebook-only
    workspace (which never creates a profile) kept every student's work."""

    TENANT = "bb-bulk"

    def _setup_tenant(self, repo, tenant=TENANT):
        repo.put_tenant(tenant, "BB Bulk", environment="production")
        repo.set_tenant_products(tenant, ["bluebook"])
        repo.put_user(f"{tenant}:teacher", f"t@{tenant}.edu", "hash-t", "professor", tenant, "T")
        repo.put_bluebook_exam({"id": f"{tenant}-exam", "tenant_id": tenant, "title": "Midterm"})

    def test_bulk_delete_erases_bluebook_only_students(self, repo):
        t = self.TENANT
        exam = f"{t}-exam"
        self._setup_tenant(repo)
        self._setup_tenant(repo, "bb-other")
        seed = TestDeleteStudentCompleteness._seed_bluebook_only
        seed(repo, f"{t}:full", t, exam)
        # Each of these is reachable through one table only — no login row.
        repo.put_bluebook_submission(
            {"id": "bbsub-subonly", "tenant_id": t, "exam_id": exam, "student_id": f"{t}:subonly"}
        )
        repo.put_enrollment("bb-course", f"{t}:enrolonly", t)
        repo.get_or_create_bluebook_session(exam, f"{t}:sessonly", t, 600)
        # A profiled student who also sits Bluebook exams is erased once.
        repo.put(_make_state(f"{t}:profiled"))
        seed(repo, f"{t}:profiled", t, exam)
        seed(repo, "bb-other:kid", "bb-other", "bb-other-exam")

        result = repo.delete_tenant_students(t)

        assert result == {"deleted_count": 5, "failed_ids": []}
        tables = _student_keyed_tables()
        for sid in ("full", "subonly", "enrolonly", "sessonly", "profiled"):
            scoped = f"{t}:{sid}"
            assert repo.get(scoped) is None
            assert repo.get_user(scoped) is None
            leaked = {n: c for n, c in _count_student_rows(repo, tables, scoped).items() if c}
            assert not leaked, (scoped, leaked)
        # The neighbouring tenant, the teacher, and the exam are untouched.
        assert repo.get_user("bb-other:kid") and repo.list_enrollments_for_student("bb-other:kid")
        assert len(repo.list_bluebook_submissions_for_student("bb-other:kid")) == 1
        assert repo.get_user(f"{t}:teacher")["role"] == "professor"
        assert repo.get_bluebook_exam(exam) is not None
        # Nothing left to find on a second pass.
        assert repo.delete_tenant_students(t) == {"deleted_count": 0, "failed_ids": []}

    def test_bulk_delete_skips_staff_and_unscoped_bluebook_keys(self, repo):
        """A teacher previewing their own exam pins a session under their own
        id, and a demo walk-in sits under a ``cand:`` label that belongs to no
        tenant. Neither is one of this tenant's students."""
        t = self.TENANT
        exam = f"{t}-exam"
        self._setup_tenant(repo)
        repo.get_or_create_bluebook_session(exam, f"{t}:teacher", t, 600)
        repo.get_or_create_bluebook_session(exam, "cand:Walk-in", t, 600)

        assert repo.delete_tenant_students(t) == {"deleted_count": 0, "failed_ids": []}
        assert repo.get_user(f"{t}:teacher")["role"] == "professor"
        assert repo.get_bluebook_session(exam, f"{t}:teacher") is not None
        assert repo.get_bluebook_session(exam, "cand:Walk-in") is not None


# ── Bluebook self-serve (2026-09) ─────────────────────────────────────────────
# Every repository method the self-serve backend added, on both backends
# (docs/superpowers/specs/2026-09-17-bluebook-standalone-backend-design.md,
# Section 3). Timestamps are compared by instant, not string, because SQLite
# keeps the caller's ISO text and Postgres round-trips a timestamptz.


def _iso_eq(a, b):
    from datetime import datetime as _dt

    return _dt.fromisoformat(a) == _dt.fromisoformat(b)


class TestBluebookSelfServeContract:
    def test_tenant_products_default_and_set(self, repo):
        repo.put_tenant("ss-t", "SS", environment="pilot")
        # Postgres rows created without products default to Bluebook only
        # (alembic a7d3c9e1b5f2); SQLite keeps both products by design.
        expected = (
            ["bluebook"] if isinstance(repo, PostgresRepository) else ["bluebook", "original"]
        )
        assert sorted(repo.get_tenant("ss-t")["products"]) == expected
        assert repo.set_tenant_products("ss-t", ["bluebook"]) is True
        assert repo.get_tenant("ss-t")["products"] == ["bluebook"]
        assert [t["products"] for t in repo.list_tenants() if t["tenant_id"] == "ss-t"] == [
            ["bluebook"]
        ]
        # put_tenant never resets products on update
        repo.put_tenant("ss-t", "SS renamed", environment="pilot")
        assert repo.get_tenant("ss-t")["products"] == ["bluebook"]
        assert repo.set_tenant_products("no-such-tenant", ["bluebook"]) is False

    def test_users_by_id_and_password(self, repo):
        repo.put_tenant("ss-u", "SS", environment="pilot")
        repo.put_user("ss-u:aaa", "A@x.edu", "!invited", "student", "ss-u", "Ann")
        repo.put_user("ss-u:bbb", "b@x.edu", "hash-b", "student", "ss-u", "Bob")
        got = repo.get_user("ss-u:aaa")
        assert (got["email"], got["role"], got["name"]) == ("a@x.edu", "student", "Ann")
        assert repo.get_user("nobody") is None
        listed = repo.list_users_by_ids(["ss-u:bbb", "ss-u:aaa", "ss-u:aaa", "ghost"])
        assert sorted(u["user_id"] for u in listed) == ["ss-u:aaa", "ss-u:bbb"]
        assert repo.list_users_by_ids([]) == []
        assert repo.set_user_password_hash("ss-u:aaa", "new-hash") is True
        assert repo.get_user("ss-u:aaa")["password_hash"] == "new-hash"
        assert repo.set_user_password_hash("ghost", "x") is False

    def test_exam_window_columns_and_delete(self, repo):
        repo.put_tenant("ss-e", "SS", environment="pilot")
        opens, closes = "2026-10-01T09:00:00+00:00", "2026-10-01T11:00:00+00:00"
        repo.put_bluebook_exam(
            {
                "id": "ss-exam",
                "tenant_id": "ss-e",
                "title": "Windowed",
                "course_id": "ss-course",
                "opens_at": opens,
                "closes_at": closes,
            }
        )
        e = repo.get_bluebook_exam("ss-exam")
        assert e["course_id"] == "ss-course"
        assert _iso_eq(e["opens_at"], opens) and _iso_eq(e["closes_at"], closes)
        # upsert can clear the window
        repo.put_bluebook_exam({**e, "opens_at": None, "closes_at": None, "course_id": None})
        e = repo.get_bluebook_exam("ss-exam")
        assert (e["opens_at"], e["closes_at"], e["course_id"]) == (None, None, None)
        assert repo.delete_bluebook_exam("ss-exam") is True
        assert repo.get_bluebook_exam("ss-exam") is None
        assert repo.delete_bluebook_exam("ss-exam") is False

    def test_deleting_an_exam_removes_its_drafts_sittings_and_phone_parks(self, repo):
        repo.put_tenant("ss-d", "SS", environment="pilot")
        for exam_id in ("ss-gone", "ss-kept"):
            repo.put_bluebook_exam({"id": exam_id, "tenant_id": "ss-d", "title": exam_id})
            repo.put_exam_draft(exam_id, "ss-d:ann", "ss-d", "unsealed words", '["unsealed words"]', 1)
            repo.get_or_create_bluebook_session(exam_id, "ss-d:ann", "ss-d", 600)
            repo.put_phone_park(exam_id, "ss-d:ann", "ss-d", {})
        assert repo.delete_bluebook_exam("ss-gone") is True
        assert repo.get_exam_draft("ss-gone", "ss-d:ann") is None
        assert repo.get_bluebook_session("ss-gone", "ss-d:ann") is None
        assert repo.get_phone_park("ss-gone", "ss-d:ann") is None
        # Another exam's rows for the same student are untouched.
        assert repo.get_exam_draft("ss-kept", "ss-d:ann")["content"] == "unsealed words"
        assert repo.get_bluebook_session("ss-kept", "ss-d:ann") is not None
        assert repo.get_phone_park("ss-kept", "ss-d:ann") is not None

    def test_submission_text_warnings_and_queries(self, repo):
        repo.put_tenant("ss-s", "SS", environment="pilot")
        repo.put_tenant("ss-s2", "SS2", environment="pilot")
        warnings = [{"type": "tab_hidden", "at": "2026-10-01T09:05:00Z"}]
        base = {"tenant_id": "ss-s", "student_id": "ss-s:ann", "word_count": 3}
        repo.put_bluebook_submission({**base, "id": "sub-1", "exam_id": "ex-1", "text": "one", "warnings": warnings})
        repo.put_bluebook_submission({**base, "id": "sub-2", "exam_id": "ex-1", "text": "two"})
        repo.put_bluebook_submission({**base, "id": "sub-3", "exam_id": "ex-2", "student_id": "ss-s:bob"})
        repo.put_bluebook_submission({"id": "sub-4", "exam_id": "ex-9", "tenant_id": "ss-s2", "student_id": "ss-s2:x"})

        got = repo.get_bluebook_submission("sub-1")
        assert (got["text"], got["warnings"]) == ("one", warnings)
        assert repo.get_bluebook_submission("sub-2")["warnings"] == []
        assert repo.get_bluebook_submission("nope") is None
        # list views: warnings present, text absent
        listed = {s["id"]: s for s in repo.list_bluebook_submissions("ss-s")}
        assert listed["sub-1"]["warnings"] == warnings and "text" not in listed["sub-1"]

        mine = repo.list_bluebook_submissions_for_student("ss-s:ann")
        assert sorted(s["id"] for s in mine) == ["sub-1", "sub-2"]
        assert all("text" not in s for s in mine)
        exported = repo.list_bluebook_submissions_for_exam("ex-1")
        assert sorted(s["text"] for s in exported) == ["one", "two"]

        assert repo.bluebook_submission_counts_by_exam("ss-s") == {"ex-1": 2, "ex-2": 1}
        assert repo.bluebook_submission_counts_by_exam(None)["ex-9"] == 1
        assert repo.count_bluebook_submissions_since("ss-s", "2000-01-01T00:00:00+00:00") == 3
        assert repo.count_bluebook_submissions_since("ss-s", "2999-01-01T00:00:00+00:00") == 0

    def test_course_get_and_delete_takes_roster_with_it(self, repo):
        repo.put_tenant("ss-c", "SS", environment="pilot")
        repo.put_bluebook_course({"id": "crs", "tenant_id": "ss-c", "name": "Ethics"})
        assert repo.get_bluebook_course("crs")["name"] == "Ethics"
        assert repo.get_bluebook_course("nope") is None
        repo.put_enrollment("crs", "ss-c:ann", "ss-c")
        assert repo.delete_bluebook_course("crs") is True
        assert repo.get_bluebook_course("crs") is None
        assert repo.list_enrollments_for_student("ss-c:ann") == []
        assert repo.delete_bluebook_course("crs") is False

    def test_enrollments(self, repo):
        repo.put_tenant("ss-n", "SS", environment="pilot")
        repo.put_tenant("ss-n2", "SS2", environment="pilot")
        repo.put_enrollment("c1", "ss-n:ann", "ss-n")
        repo.put_enrollment("c1", "ss-n:ann", "ss-n")  # idempotent
        repo.put_enrollment("c1", "ss-n:bob", "ss-n")
        repo.put_enrollment("c2", "ss-n:ann", "ss-n")
        repo.put_enrollment("c9", "ss-n2:zed", "ss-n2")
        assert [e["student_id"] for e in repo.list_enrollments_for_course("c1")] == [
            "ss-n:ann",
            "ss-n:bob",
        ]
        assert sorted(e["course_id"] for e in repo.list_enrollments_for_student("ss-n:ann")) == [
            "c1",
            "c2",
        ]
        assert repo.enrollment_counts_by_course("ss-n") == {"c1": 2, "c2": 1}
        assert repo.enrollment_counts_by_course(None)["c9"] == 1
        assert repo.count_enrolled_students("ss-n") == 2  # distinct, not rows
        assert repo.delete_enrollment("c1", "ss-n:bob") is True
        assert repo.delete_enrollment("c1", "ss-n:bob") is False

    def test_invites_single_use_and_voiding(self, repo):
        repo.put_tenant("ss-i", "SS", environment="pilot")

        def inv(invite_id, token_hash, created_at, course_id="c1"):
            return {
                "invite_id": invite_id,
                "tenant_id": "ss-i",
                "user_id": "ss-i:ann",
                "course_id": course_id,
                "token_hash": token_hash,
                "created_by": "prof",
                "created_at": created_at,
                "expires_at": "2099-01-01T00:00:00+00:00",
            }

        repo.put_invite(inv("i1", "h1", "2026-10-01T00:00:00+00:00"))
        got = repo.get_invite_by_hash("h1")
        assert (got["invite_id"], got["course_id"], got["redeemed_at"], got["voided_at"]) == (
            "i1",
            "c1",
            None,
            None,
        )
        assert repo.get_invite_by_hash("nope") is None
        assert repo.redeem_invite("i1") is True
        assert repo.redeem_invite("i1") is False  # single use
        assert repo.get_invite_by_hash("h1")["redeemed_at"] is not None

        repo.put_invite(inv("i2", "h2", "2026-10-02T00:00:00+00:00", course_id=None))
        repo.put_invite(inv("i3", "h3", "2026-10-03T00:00:00+00:00"))
        assert repo.latest_invite_for_user("ss-i:ann")["invite_id"] == "i3"
        assert repo.latest_invite_for_user("ghost") is None
        # voids the two unredeemed ones, never the redeemed one
        assert repo.void_invites_for_user("ss-i:ann") == 2
        assert repo.redeem_invite("i3") is False
        assert repo.get_invite_by_hash("h1")["voided_at"] is None
        assert repo.void_invites_for_user("ss-i:ann") == 0

        # Scoped to one course (T-78): the other course's link survives.
        repo.put_invite(inv("i4", "h4", "2026-10-04T00:00:00+00:00", course_id="c1"))
        repo.put_invite(inv("i5", "h5", "2026-10-05T00:00:00+00:00", course_id="c2"))
        assert repo.void_invites_for_user("ss-i:ann", "c1") == 1
        assert repo.get_invite_by_hash("h4")["voided_at"] is not None
        assert repo.get_invite_by_hash("h5")["voided_at"] is None
        assert repo.void_invites_for_user("ss-i:ann", "c9") == 0
        assert repo.redeem_invite("i5") is True

    def test_join_links_one_active_per_course_and_voiding(self, repo):
        repo.put_tenant("ss-j", "SS", environment="pilot")
        repo.put_bluebook_course(
            {"id": "jc1", "tenant_id": "ss-j", "name": "C", "code": None, "term": None}
        )

        def link(link_id, token_hash, created_at, course_id="jc1"):
            return {
                "link_id": link_id,
                "tenant_id": "ss-j",
                "course_id": course_id,
                "token_hash": token_hash,
                "created_by": "prof",
                "created_at": created_at,
            }

        assert repo.active_join_link_for_course("jc1") is None
        repo.put_join_link(link("j1", "jh1", "2026-10-01T00:00:00+00:00"))
        got = repo.get_join_link_by_hash("jh1")
        assert (got["link_id"], got["course_id"], got["voided_at"]) == ("j1", "jc1", None)
        assert repo.get_join_link_by_hash("nope") is None
        assert repo.active_join_link_for_course("jc1")["link_id"] == "j1"
        assert repo.void_join_links_for_course("jc1") == 1
        assert repo.void_join_links_for_course("jc1") == 0
        assert repo.active_join_link_for_course("jc1") is None
        assert repo.get_join_link_by_hash("jh1")["voided_at"] is not None

        repo.put_join_link(link("j2", "jh2", "2026-10-02T00:00:00+00:00"))
        repo.put_join_link(link("j3", "jh3", "2026-10-03T00:00:00+00:00", course_id="jc2"))
        assert repo.active_join_link_for_course("jc1")["link_id"] == "j2"
        # Deleting the course removes its links, never another course's.
        assert repo.delete_bluebook_course("jc1") is True
        assert repo.get_join_link_by_hash("jh2") is None
        assert repo.get_join_link_by_hash("jh1") is None
        assert repo.get_join_link_by_hash("jh3")["link_id"] == "j3"


class TestCourseJoinContract:
    """Course join links (2026-10): settings and waiting students, both backends."""

    @staticmethod
    def _rec(course_id, code, **over):
        return {
            "course_id": course_id,
            "tenant_id": "cj-t",
            "code": code,
            "enabled": True,
            "allowed_domain": "school.edu",
            "require_approval": False,
            **over,
        }

    def test_settings_round_trip_and_update(self, repo):
        repo.put_tenant("cj-t", "CJ", environment="pilot")
        assert repo.get_course_join("c1") is None
        assert repo.get_course_join_by_code("AAAAAA") is None
        assert repo.put_course_join(self._rec("c1", "AAAAAA")) is True
        got = repo.get_course_join("c1")
        assert (got["code"], got["enabled"], got["allowed_domain"], got["require_approval"]) == (
            "AAAAAA",
            True,
            "school.edu",
            False,
        )
        assert got["tenant_id"] == "cj-t" and got["updated_at"]
        assert repo.get_course_join_by_code("AAAAAA")["course_id"] == "c1"
        # Upsert: new code, switched off, approval on, no domain.
        assert repo.put_course_join(
            self._rec("c1", "BBBBBB", enabled=False, allowed_domain="", require_approval=True)
        )
        got = repo.get_course_join("c1")
        assert (got["code"], got["enabled"], got["allowed_domain"], got["require_approval"]) == (
            "BBBBBB",
            False,
            "",
            True,
        )
        assert repo.get_course_join_by_code("AAAAAA") is None

    def test_a_code_belongs_to_one_course(self, repo):
        repo.put_tenant("cj-t", "CJ", environment="pilot")
        assert repo.put_course_join(self._rec("c1", "AAAAAA"))
        assert repo.put_course_join(self._rec("c2", "AAAAAA")) is False
        assert repo.get_course_join("c2") is None
        # A refused update leaves the course's own row as it was.
        assert repo.put_course_join(self._rec("c2", "CCCCCC"))
        assert repo.put_course_join(self._rec("c2", "AAAAAA")) is False
        assert repo.get_course_join("c2")["code"] == "CCCCCC"

    def test_join_requests(self, repo):
        repo.put_tenant("cj-t", "CJ", environment="pilot")
        repo.put_join_request("c1", "cj-t:ann", "cj-t")
        repo.put_join_request("c1", "cj-t:ann", "cj-t")  # idempotent
        repo.put_join_request("c1", "cj-t:bob", "cj-t")
        repo.put_join_request("c2", "cj-t:ann", "cj-t")
        assert [r["student_id"] for r in repo.list_join_requests_for_course("c1")] == [
            "cj-t:ann",
            "cj-t:bob",
        ]
        mine = repo.list_join_requests_for_student("cj-t:ann")
        assert sorted(r["course_id"] for r in mine) == ["c1", "c2"]
        assert all(r["tenant_id"] == "cj-t" and r["created_at"] for r in mine)
        assert repo.delete_join_request("c1", "cj-t:bob") is True
        assert repo.delete_join_request("c1", "cj-t:bob") is False
        assert repo.list_join_requests_for_student("nobody") == []

    def test_deleting_a_course_takes_its_join_link_and_requests(self, repo):
        repo.put_tenant("cj-t", "CJ", environment="pilot")
        repo.put_bluebook_course({"id": "crs", "tenant_id": "cj-t", "name": "Ethics"})
        repo.put_course_join(self._rec("crs", "AAAAAA"))
        repo.put_join_request("crs", "cj-t:ann", "cj-t")
        repo.put_join_request("other", "cj-t:ann", "cj-t")
        assert repo.delete_bluebook_course("crs") is True
        assert repo.get_course_join("crs") is None
        assert [r["course_id"] for r in repo.list_join_requests_for_student("cj-t:ann")] == [
            "other"
        ]

    def test_a_waiting_request_alone_makes_a_student_erasable(self, repo):
        repo.put_tenant("cj-t", "CJ", environment="pilot")
        repo.put_join_request("c1", "cj-t:ann", "cj-t")
        assert repo.delete_student("cj-t:ann") is True
        assert repo.list_join_requests_for_student("cj-t:ann") == []


class TestBluebookRound2Contract:
    """Round 2 (2026-10): questions, release, answers and grading, both backends."""

    def test_exam_questions_and_release_round_trip(self, repo):
        repo.put_tenant("r2-e", "R2", environment="pilot")
        repo.put_bluebook_exam(
            {"id": "r2-exam", "tenant_id": "r2-e", "title": "T", "questions": ["Q1?", "Q2?"]}
        )
        e = repo.get_bluebook_exam("r2-exam")
        assert (e["questions"], e["results_released_at"]) == (["Q1?", "Q2?"], None)
        released = "2026-10-01T12:00:00+00:00"
        repo.put_bluebook_exam({**e, "results_released_at": released})
        e = repo.get_bluebook_exam("r2-exam")
        assert _iso_eq(e["results_released_at"], released)
        assert [x["results_released_at"] is not None for x in repo.list_bluebook_exams("r2-e")] == [True]
        repo.put_bluebook_exam({**e, "results_released_at": None, "questions": []})
        e = repo.get_bluebook_exam("r2-exam")
        assert (e["questions"], e["results_released_at"]) == ([], None)

    def test_answers_and_feedback(self, repo):
        repo.put_tenant("r2-s", "R2", environment="pilot")
        repo.put_bluebook_submission(
            {"id": "r2-sub", "exam_id": "r2-exam", "tenant_id": "r2-s", "student_id": "r2-s:ann",
             "text": "joined", "answers": ["a1", "a2"]}
        )
        got = repo.get_bluebook_submission("r2-sub")
        assert got["answers"] == ["a1", "a2"]
        assert (got["mark"], got["feedback"], got["graded_at"], got["graded_by"]) == (None, None, None, None)
        assert repo.list_bluebook_submissions_for_exam("r2-exam")[0]["answers"] == ["a1", "a2"]
        assert repo.set_bluebook_submission_feedback("r2-sub", "B+", "Good.", "prof-1") is True
        got = repo.get_bluebook_submission("r2-sub")
        assert (got["mark"], got["feedback"], got["graded_by"]) == ("B+", "Good.", "prof-1")
        assert got["graded_at"] is not None
        listed = repo.list_bluebook_submissions("r2-s")[0]
        assert (listed["mark"], listed["feedback"]) == ("B+", "Good.")
        assert "answers" not in listed  # list views stay light
        assert repo.set_bluebook_submission_feedback("missing", "A", None, "p") is False

    def test_next_time_is_kept_apart_from_the_sealed_text(self, repo):
        repo.put_tenant("nt-s", "NT", environment="pilot")
        repo.put_bluebook_submission(
            {"id": "nt-sub", "exam_id": "nt-exam", "tenant_id": "nt-s", "student_id": "nt-s:ann",
             "text": "sealed"}
        )
        fields = ("next_goal", "goal_tried", "goal_answer")
        got = repo.get_bluebook_submission("nt-sub")
        assert [got[f] for f in fields] == [None, None, None]
        for f in fields:
            assert repo.set_bluebook_next_time("nt-sub", f, {"text": f"“{f}”"}) is True
        assert repo.set_bluebook_next_time("nt-sub", "goal_tried", None) is True
        want = [{"text": "“next_goal”"}, None, {"text": "“goal_answer”"}]
        for got in (
            repo.get_bluebook_submission("nt-sub"),
            repo.list_bluebook_submissions("nt-s")[0],
            repo.list_bluebook_submissions_for_student("nt-s:ann")[0],
            repo.list_bluebook_submissions_for_exam("nt-exam")[0],
        ):
            assert [got[f] for f in fields] == want
        assert repo.get_bluebook_submission("nt-sub")["text"] == "sealed"
        assert repo.set_bluebook_next_time("missing", "next_goal", None) is False
        with pytest.raises(ValueError):
            repo.set_bluebook_next_time("nt-sub", "text", {"text": "no"})


class TestExamDrafts:
    """Unsealed exam drafts (2026-10): upsert per (exam, student), read back,
    delete, and erased by delete_student — on every backend."""

    def test_put_get_upsert_delete(self, repo):
        tenant = "tenant-drafts"
        sid = f"{tenant}:ann"
        assert repo.get_exam_draft("exam-d", sid) is None
        repo.put_exam_draft("exam-d", sid, tenant, "one", '["one"]', 1792589233313)
        repo.put_exam_draft("exam-d", sid, tenant, "one two", '["one two"]', 1792589233999)
        d = repo.get_exam_draft("exam-d", sid)
        assert d["content"] == "one two" and d["answers"] == '["one two"]'
        assert d["client_saved_at"] == 1792589233999 and d["updated_at"]
        assert repo.get_exam_draft("exam-d", f"{tenant}:ben") is None
        repo.delete_exam_draft("exam-d", sid)
        assert repo.get_exam_draft("exam-d", sid) is None

    def test_delete_student_erases_drafts(self, repo):
        tenant = "tenant-drafts2"
        sid = f"{tenant}:cy"
        repo.put_exam_draft("exam-e", sid, tenant, "words", '["words"]', 1)
        repo.delete_student(sid)
        assert repo.get_exam_draft("exam-e", sid) is None


class TestLastLocation:
    """Where an account last was (2026-10): one row per account, upserted,
    read back, deleted, and erased by delete_student — on every backend."""

    def test_put_get_upsert_delete(self, repo):
        tenant = "tenant-loc"
        key = f"{tenant}:ann"
        assert repo.get_last_location(key) is None
        repo.put_last_location(key, tenant, "student", {"screen": "student-home"})
        repo.put_last_location(
            key, tenant, "student",
            {"screen": "student-submission", "entity_kind": "submission", "entity_id": "sub-1",
             "tab": "", "scroll_fraction": 0.25, "scroll_anchor": "row-sub-1"},
        )
        loc = repo.get_last_location(key)
        assert loc["screen"] == "student-submission" and loc["entity_id"] == "sub-1"
        assert loc["scroll_fraction"] == 0.25 and loc["scroll_anchor"] == "row-sub-1"
        assert loc["role"] == "student" and loc["tenant_id"] == tenant and loc["updated_at"]
        assert repo.get_last_location(f"{tenant}:ben") is None
        repo.delete_last_location(key)
        assert repo.get_last_location(key) is None

    def test_delete_student_erases_location(self, repo):
        tenant = "tenant-loc2"
        sid = f"{tenant}:cy"
        repo.put_last_location(sid, tenant, "student", {"screen": "student-account"})
        repo.delete_student(sid)
        assert repo.get_last_location(sid) is None


class TestDisplayPrefs:
    """Text font and size (2026-11): one row per account, upserted, read
    back, deleted, and erased by delete_student — on every backend."""

    def test_put_get_upsert_delete(self, repo):
        key = "tenant-disp:ann"
        assert repo.get_display_prefs(key) is None
        repo.put_display_prefs(key, {"font": "sans", "size": "large"})
        repo.put_display_prefs(key, {"font": "readable", "size": "xlarge"})
        got = repo.get_display_prefs(key)
        assert got["font"] == "readable" and got["size"] == "xlarge" and got["updated_at"]
        assert repo.get_display_prefs("tenant-disp:ben") is None
        repo.delete_display_prefs(key)
        assert repo.get_display_prefs(key) is None

    def test_delete_student_erases_prefs(self, repo):
        sid = "tenant-disp2:cy"
        repo.put_display_prefs(sid, {"font": "classic", "size": "small"})
        repo.delete_student(sid)
        assert repo.get_display_prefs(sid) is None


class TestPhoneParks:
    """A student's own parked phone per collection (2026-10): upserted field
    by field, listed per exam, and erased by delete_student — on every backend."""

    def test_put_get_list_and_delete_student(self, repo):
        tenant = "tenant-pp"
        sid, other = f"{tenant}:ann", f"{tenant}:ben"
        assert repo.get_phone_park("exam-p", sid) is None
        repo.put_phone_park("exam-p", sid, tenant, {"state": "parked",
                            "parked_at": "2026-10-22T13:00:00+00:00",
                            "last_seen_at": "2026-10-22T13:00:00+00:00"})
        repo.put_phone_park("exam-p", sid, tenant, {"state": "foreground_lost",
                            "last_seen_at": "2026-10-22T13:00:10+00:00"})
        repo.put_phone_park("exam-p", other, tenant, {"override_by": "prof",
                            "override_at": "2026-10-22T13:01:00+00:00", "override_note": "no phone"})
        row = repo.get_phone_park("exam-p", sid)
        assert row["state"] == "foreground_lost" and row["parked_at"].startswith("2026-10-22T13:00:00")
        assert row["last_seen_at"].startswith("2026-10-22T13:00:10") and row["override_at"] is None
        ov = repo.get_phone_park("exam-p", other)
        assert ov["override_by"] == "prof" and ov["override_note"] == "no phone" and ov["parked_at"] is None
        assert [r["student_key"] for r in repo.list_phone_parks("exam-p")] == [sid, other]
        assert repo.list_phone_parks("exam-q") == []
        repo.delete_student(sid)
        assert repo.get_phone_park("exam-p", sid) is None
        assert repo.get_phone_park("exam-p", other) is not None


class TestSampleSourceLookups:
    """The two reads GET /students/{id} uses to say how a self-upload got in
    (2026-11): a student's sealed submissions WITH their text and answers,
    and their past papers with text and status, on every backend."""

    def test_submission_texts_for_student(self, repo):
        repo.put_tenant("sem", "Seminary", environment="demo")
        repo.put_bluebook_exam({"id": "exam-src", "tenant_id": "sem", "title": "Take-home"})
        base = {"tenant_id": "sem", "exam_id": "exam-src", "candidate": "Alice"}
        repo.put_bluebook_submission({**base, "id": "bbsub-s1", "student_id": "sem:alice",
                                      "text": "Question 1.\n\nOne.", "answers": ["One.", "Two."]})
        repo.put_bluebook_submission({**base, "id": "bbsub-s2", "student_id": "sem:alice",
                                      "text": "Plain text."})
        repo.put_bluebook_submission({**base, "id": "bbsub-s3", "student_id": "sem:bob",
                                      "text": "Bob's.", "answers": ["Bob's."]})
        rows = {r["id"]: r for r in repo.list_bluebook_submission_texts_for_student("sem:alice")}
        assert set(rows) == {"bbsub-s1", "bbsub-s2"}
        assert rows["bbsub-s1"]["text"] == "Question 1.\n\nOne."
        assert rows["bbsub-s1"]["answers"] == ["One.", "Two."]
        assert rows["bbsub-s2"]["text"] == "Plain text." and rows["bbsub-s2"]["answers"] == []
        assert repo.list_bluebook_submission_texts_for_student("sem:nobody") == []

    def test_audit_actions_for_student_oldest_first(self, repo):
        repo.put_tenant("sem", "Seminary", environment="demo")
        for action, sid, sub, result in (
            ("baseline_approve", "sem:alice", "s1", "added"),
            ("score", "sem:alice", "s1", "ok"),
            ("baseline_remove", "sem:alice", "s1", "removed"),
            ("baseline_approve", "sem:bob", "s2", "added"),
            ("baseline_approve", "sem:alice", "s3", "held"),
        ):
            repo.log_audit(action=action, student_id=sid, tenant_id="sem", actor="prof",
                           result=result, details={"submission_id": sub})
        repo.log_audit(action="baseline_approve", student_id="other:alice", tenant_id="other",
                       actor="prof", result="added", details={"submission_id": "s9"})
        rows = repo.list_audit_actions_for_student(
            "sem:alice", ["baseline_approve", "baseline_remove"]
        )
        assert [(r["action"], r["result"], r["details"]["submission_id"]) for r in rows] == [
            ("baseline_approve", "added", "s1"),
            ("baseline_remove", "removed", "s1"),
            ("baseline_approve", "held", "s3"),
        ]
        assert repo.list_audit_actions_for_student("sem:nobody", ["baseline_approve"]) == []
        assert repo.list_audit_actions_for_student("sem:alice", []) == []

    def test_past_papers_for_student_carry_text_and_status(self, repo):
        repo.put_tenant("sem", "Seminary", environment="demo")
        for pid, sid, status in (("pp-1", "sem:alice", "approved"), ("pp-2", "sem:alice", "pending"),
                                 ("pp-3", "sem:bob", "approved")):
            repo.put_past_paper({"paper_id": pid, "tenant_id": "sem", "student_id": sid,
                                 "title": pid, "text": f"text of {pid}", "word_count": 3,
                                 "status": status})
        rows = {r["paper_id"]: r for r in repo.list_past_papers("sem", "sem:alice")}
        assert set(rows) == {"pp-1", "pp-2"}
        assert rows["pp-1"]["text"] == "text of pp-1" and rows["pp-1"]["status"] == "approved"
        assert rows["pp-2"]["status"] == "pending"


class TestProctorAttestationLedger:
    """Single-use consumption and its release (T-69) behave the same on
    both backends."""

    def test_consume_is_single_use(self, repo):
        assert repo.consume_proctor_attestation("jti-a", "acme", "Exam", "acme:s") is True
        assert repo.consume_proctor_attestation("jti-a", "acme", "Exam", "acme:s") is False

    def test_release_makes_the_sitting_redeemable_again(self, repo):
        assert repo.consume_proctor_attestation("jti-b", "acme", "Exam", "acme:s") is True
        repo.release_proctor_attestation("jti-b")
        assert repo.consume_proctor_attestation("jti-b", "acme", "Exam", "acme:s") is True

    def test_release_of_an_unknown_jti_is_a_no_op(self, repo):
        repo.release_proctor_attestation("never-used")
        assert repo.consume_proctor_attestation("never-used", "acme", "", "acme:s") is True


def _paper(text: str) -> BaselineSample:
    return BaselineSample(
        text=text,
        vector=np.full(FEATURE_DIM, 0.4),
        provenance="verified",
        auth_weight=0.9,
        assignment=text,
    )


def _at_once(jobs):
    """Run every job in its own thread, all released together; raise what they raise."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    gate = Barrier(len(jobs))

    def go(job):
        gate.wait()
        return job()

    with ThreadPoolExecutor(len(jobs)) as pool:
        return [f.result() for f in [pool.submit(go, job) for job in jobs]]


class TestUpdateState:
    """One locked read-change-write (records R7): nothing is lost, nothing comes back."""

    def test_papers_added_at_the_same_moment_are_all_kept(self, repo):
        repo.put(_make_state("sem:maya", n=1))

        def add(text):
            place = []

            def change(state):
                state.add_sample(_paper(text))
                place.append(len(state.samples) - 1)

            repo.update_state("sem:maya", change)
            return place[0]

        places = _at_once([lambda t=f"paper {i}": add(t) for i in range(8)])
        assert sorted(places) == list(range(1, 9))
        texts = [s.text for s in repo.get("sem:maya").samples]
        assert len(texts) == 9 and {f"paper {i}" for i in range(8)} < set(texts)

    def test_the_same_paper_sent_three_times_at_once_is_kept_once(self, repo):
        repo.get_or_create("sem:maya")

        def add():
            def change(state):
                if any(s.text == "one" for s in state.samples):
                    return False
                state.add_sample(_paper("one"))

            repo.update_state("sem:maya", change)

        _at_once([add] * 3)
        assert [s.text for s in repo.get("sem:maya").samples] == ["one"]

    def test_an_erased_student_is_not_brought_back(self, repo):
        from original.store import StudentRemovedError

        repo.put(_make_state("sem:maya", n=2))
        assert repo.delete_student("sem:maya") is True
        calls = []
        with pytest.raises(StudentRemovedError):
            repo.update_state("sem:maya", calls.append)
        assert calls == [] and repo.get("sem:maya") is None and repo.count() == 0

    def test_false_and_an_error_both_leave_the_record_as_it_was(self, repo):
        repo.put(_make_state("sem:maya", n=1))

        def refuse(state):
            state.samples.clear()
            return False

        assert repo.update_state("sem:maya", refuse).samples == []

        def boom(state):
            state.samples.clear()
            raise ValueError("no")

        with pytest.raises(ValueError):
            repo.update_state("sem:maya", boom)
        assert len(repo.get("sem:maya").samples) == 1
        # Neither left the record locked.
        repo.update_state("sem:maya", lambda s: s.add_sample(_paper("next")))
        assert len(repo.get("sem:maya").samples) == 2

    def test_first_adds_at_the_same_moment_do_not_wipe_each_other(self, repo):
        def add(text):
            repo.get_or_create("sem:new")
            repo.update_state("sem:new", lambda s: s.add_sample(_paper(text)))

        repo.get("sem:new")  # the tables exist before the race, as after startup
        _at_once([lambda t=f"paper {i}": add(t) for i in range(6)])
        assert len(repo.get("sem:new").samples) == 6

    def test_a_change_clears_the_genre_pool(self, repo):
        for i in range(4):
            repo.put(_make_state(f"sem:p{i}", n=2, genre="sermon"))
        before = repo.get_genre_stats("sermon", "sem", None)
        repo.update_state("sem:p0", lambda s: s.samples.clear())
        assert repo.get_genre_stats("sermon", "sem", None)["n_samples"] < before["n_samples"]
