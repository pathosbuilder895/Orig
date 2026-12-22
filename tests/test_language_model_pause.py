"""When the language model does not load, Original pauses and Collections runs.

The model is patched to fail on purpose. Before this, ``/health`` said "ok"
with nothing else, and the extractors carried on with stand-in values.
"""

from __future__ import annotations

import importlib
import logging
import sys
import threading

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import original.api as api_mod
from original.features import spacy_model as sm
from original.routers import health as health_mod
from original.routers import language_guard as guard


class Loader:
    """Stands in for shared_nlp: counts tries, fails until told otherwise."""

    def __init__(self, exc: BaseException | None):
        self.exc, self.tries = exc, 0

    def __call__(self):
        self.tries += 1
        if self.exc is not None:
            raise self.exc
        return object()


@pytest.fixture
def broken(monkeypatch):
    monkeypatch.setattr(sm, "_failure", None)
    loader = Loader(OSError("model not found"))
    monkeypatch.setattr(sm, "shared_nlp", loader)
    return loader


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(sm.time, "monotonic", lambda: now[0])
    return now


# ── The words ────────────────────────────────────────────────────────────────


def test_the_teacher_and_the_student_read_the_agreed_words(broken):
    with pytest.raises(HTTPException) as teacher:
        guard.require_language_model()
    assert teacher.value.status_code == 503
    assert teacher.value.detail == (
        "Original is paused. Part of it did not load, so it cannot read papers right now. "
        "Nothing was saved or changed. Collections still works. "
        "Please try again later or contact support."
    )
    with pytest.raises(HTTPException) as student:
        guard.require_language_model(student=True)
    assert student.value.status_code == 503
    assert student.value.detail == "This check is not available right now. Your work is safe."


def test_the_guard_lets_a_loaded_model_through(monkeypatch):
    monkeypatch.setattr(guard, "language_model_ready", lambda: True)
    assert guard.require_language_model() is None


# ── Cheap, quiet and able to recover ─────────────────────────────────────────


@pytest.mark.parametrize(
    "exc", [OSError("x"), ImportError("x"), ValueError("bad config"), MemoryError()]
)
def test_any_failure_to_load_pauses(broken, exc):
    broken.exc = exc
    assert sm.language_model_ready() is False
    assert sm.language_model_failed() is True


def test_a_failed_load_is_not_tried_again_on_every_request(broken, clock, caplog):
    with caplog.at_level(logging.ERROR, logger=sm.__name__):
        assert [sm.language_model_ready() for _ in range(50)] == [False] * 50
    assert broken.tries == 1
    assert len(caplog.records) == 1  # loud once, not fifty times
    assert "DID NOT LOAD" in caplog.text and "Original is paused" in caplog.text


def test_it_recovers_when_a_later_load_works(broken, clock):
    assert sm.language_model_ready() is False
    broken.exc = None
    clock[0] += sm.RETRY_SECONDS - 1
    assert sm.language_model_ready() is False  # too soon to try
    assert sm.language_model_failed() is True
    clock[0] += 2
    assert sm.language_model_ready() is True
    assert sm.language_model_failed() is False
    assert broken.tries == 2


def test_only_one_request_waits_on_a_slow_retry(broken, clock, monkeypatch):
    assert sm.language_model_ready() is False
    clock[0] += sm.RETRY_SECONDS + 1
    started, finish, answers = threading.Event(), threading.Event(), []

    def slow():
        started.set()
        assert finish.wait(10)
        raise OSError("still missing")

    failure = sm._failure
    monkeypatch.setattr(sm, "shared_nlp", slow)
    monkeypatch.setattr(sm, "_failure", (sm._loader(), failure[1]))
    t = threading.Thread(target=lambda: answers.append(sm.language_model_ready()))
    t.start()
    assert started.wait(10)
    assert sm.language_model_ready() is False  # answered while the other still loads
    finish.set()
    t.join(10)
    assert answers == [False]


def test_requests_that_waited_for_a_failed_first_load_do_not_each_try_again(monkeypatch):
    monkeypatch.setattr(sm, "_failure", None)
    started, finish, tries, answers = threading.Event(), threading.Event(), [], []

    def slow():
        tries.append(1)
        started.set()
        assert finish.wait(10)
        raise OSError("missing")

    monkeypatch.setattr(sm, "shared_nlp", slow)
    ask = lambda: answers.append(sm.language_model_ready())  # noqa: E731
    first = threading.Thread(target=ask)
    first.start()
    assert started.wait(10)
    waiting = threading.Event()

    class Lock:
        """The real lock, telling the test when the second caller reaches it."""

        def acquire(self, blocking=True):
            waiting.set()
            return real.acquire(blocking=blocking)

        def release(self):
            real.release()

    real = sm._try_lock
    monkeypatch.setattr(sm, "_try_lock", Lock())
    second = threading.Thread(target=ask)
    second.start()
    assert waiting.wait(10)
    finish.set()
    first.join(10)
    second.join(10)
    assert answers == [False, False]
    assert len(tries) == 1


def test_a_failed_load_inside_an_extractor_counts_too(monkeypatch):
    """The first failure may happen outside the guard; the mark it leaves in
    the extractor must still be dropped when the model loads later."""
    from original.features import tier5

    pytest.importorskip("spacy")
    monkeypatch.setattr(sm, "_failure", None)
    monkeypatch.setattr(sm, "_shared", None)
    monkeypatch.setattr(tier5, "_nlp", None)
    monkeypatch.setattr(tier5, "_spacy_warning_logged", True)
    with monkeypatch.context() as m:
        import spacy

        def fail(_name):
            raise OSError("disk")

        m.setattr(spacy, "load", fail)
        assert tier5._get_nlp() == "unavailable"
        assert sm.language_model_failed() is True
    # Another loader is in place now, so the old failure does not hold it back.
    assert sm.language_model_failed() is False
    assert sm.language_model_ready() is True
    assert tier5._get_nlp() != "unavailable"


def test_a_missing_spacy_package_counts(monkeypatch):
    monkeypatch.setattr(sm, "_failure", None)
    monkeypatch.setitem(sys.modules, "spacy", None)  # "import spacy" raises
    with pytest.raises(ImportError):
        sm.shared_nlp()
    assert sm.language_model_failed() is True
    assert sm.language_model_ready() is False


def test_recovery_drops_every_mark_a_failed_load_left(monkeypatch):
    """Also fails when an extractor renames one of the marks listed."""
    for module, name, mark, _ in sm._KEPT_MARKS:
        monkeypatch.setattr(importlib.import_module(module), name, mark)
    for module, _name in sm._KEPT_ANSWERS:
        importlib.import_module(module)
    monkeypatch.setattr(sm, "_failure", (("an earlier loader",), 0.0))
    monkeypatch.setattr(sm, "shared_nlp", Loader(None))
    assert sm.language_model_ready() is True
    for module, name, _, untested in sm._KEPT_MARKS:
        assert getattr(sys.modules[module], name) is untested, (module, name)
    for module, name in sm._KEPT_ANSWERS:
        assert getattr(sys.modules[module], name).cache_info().currsize == 0


def test_recovery_leaves_modules_not_yet_imported_alone(monkeypatch):
    monkeypatch.setattr(sm, "_KEPT_MARKS", (("original.no_such", "_nlp", False, None),))
    monkeypatch.setattr(sm, "_KEPT_ANSWERS", (("original.no_such", "f"),))
    sm._forget_stand_ins()


def test_reset_for_tests_forgets_a_failure(monkeypatch):
    monkeypatch.setattr(sm, "_shared", None)
    monkeypatch.setattr(sm, "_failure", (sm._loader(), 0.0))
    sm.reset_for_tests()
    assert sm.language_model_failed() is False


# ── Start-up and /health ─────────────────────────────────────────────────────


def _boot(monkeypatch, tmp_path, real: bool):
    class Repo:
        def db_path(self):
            return tmp_path / "profiles.db"

        def count(self):
            return 0

    monkeypatch.setattr(api_mod, "_secret_key_pinned", True)
    monkeypatch.setattr(api_mod, "_IS_REAL_DEPLOY", real)
    monkeypatch.setattr(api_mod, "_repo", Repo)
    monkeypatch.setattr(health_mod, "_repo", Repo)
    monkeypatch.setattr(health_mod, "_database_probe", lambda: None)
    for name in ("AI_LIKELIHOOD_ENABLED", "AI_LIKELIHOOD_SHADOW", "BACKUP_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api_mod.backup_mod, "resolve_backup_dir", lambda *_a: None)
    return TestClient(api_mod.app)


def test_a_real_deploy_without_the_model_starts_and_says_paused(
    broken, monkeypatch, tmp_path, caplog
):
    with caplog.at_level(logging.ERROR, logger=sm.__name__):
        with _boot(monkeypatch, tmp_path, real=True) as client:
            assert broken.tries == 1
            assert "Original is paused" in caplog.text
            r = client.get("/health")
            assert (r.status_code, r.json()["status"]) == (200, "ok")  # Render keeps it running
            assert r.json()["original"] == "paused"
    assert broken.tries == 1  # asking /health never tries the load


def test_a_real_deploy_with_the_model_says_on(broken, monkeypatch, tmp_path):
    broken.exc = None
    with _boot(monkeypatch, tmp_path, real=True) as client:
        assert broken.tries == 1
        assert client.get("/health").json()["original"] == "on"


def test_the_demo_does_not_load_the_model_at_start(broken, monkeypatch, tmp_path):
    with _boot(monkeypatch, tmp_path, real=False) as client:
        assert broken.tries == 0
        assert client.get("/health").json()["original"] == "on"
