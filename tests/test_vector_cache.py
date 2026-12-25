"""validation/vector_cache.py — the battery's opt-in extraction memo must be
invisible in the vectors it returns and impossible to serve stale."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import types

import numpy as np
import pytest

from validation import vector_cache


class TestKey:
    def test_key_changes_with_text(self):
        assert vector_cache.vector_cache_key("a", "tfidf") != vector_cache.vector_cache_key(
            "b", "tfidf"
        )

    def test_key_changes_with_semantic_backend(self):
        assert vector_cache.vector_cache_key("a", "st") != vector_cache.vector_cache_key(
            "a", "tfidf"
        )

    def test_key_changes_when_a_feature_group_is_toggled(self):
        """G2b/G6 discard 'uniformity' for one leg; a vector extracted under
        that state must never be served to a leg running with it disabled."""
        from original.constants import DISABLED_FEATURE_GROUPS

        saved = set(DISABLED_FEATURE_GROUPS)
        try:
            DISABLED_FEATURE_GROUPS.add("uniformity")
            k_disabled = vector_cache.vector_cache_key("a", "tfidf")
            DISABLED_FEATURE_GROUPS.discard("uniformity")
            k_enabled = vector_cache.vector_cache_key("a", "tfidf")
        finally:
            DISABLED_FEATURE_GROUPS.clear()
            DISABLED_FEATURE_GROUPS.update(saved)
        assert k_disabled != k_enabled

    @pytest.mark.parametrize("measurement", ["v1", "fs3"])
    def test_key_changes_with_the_code_digest(self, monkeypatch, measurement):
        """v1 has no version stamp, so without this a vector measured before a
        counting change was served after it (weekly run of 2026-12-21)."""
        from original.features import feature_flags as ff

        with ff.measuring(measurement):
            monkeypatch.setattr(vector_cache, "running_digest", lambda: "one")
            before = vector_cache.vector_cache_key("a", "tfidf")
            assert vector_cache.vector_cache_key("a", "tfidf") == before
            monkeypatch.setattr(vector_cache, "running_digest", lambda: "two")
            assert vector_cache.vector_cache_key("a", "tfidf") != before


class TestSourceDigest:
    @pytest.fixture
    def tree(self, tmp_path):
        for name in (
            "original/features/tier1.py",
            "original/features/norm_v3.py",
            "original/constants.py",
            "original/tension_arc.py",
            "original/data/word_frequencies.json",
        ):
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
        return tmp_path

    @pytest.mark.parametrize(
        "name",
        [
            "original/features/tier1.py",
            "original/features/norm_v3.py",
            "original/constants.py",
            "original/tension_arc.py",
            "original/data/word_frequencies.json",
        ],
    )
    def test_any_changed_input_changes_it(self, tree, name):
        before = vector_cache.source_digest(root=tree)
        assert vector_cache.source_digest(root=tree) == before
        (tree / name).write_text("changed")
        assert vector_cache.source_digest(root=tree) != before

    def test_a_new_feature_file_changes_it(self, tree):
        before = vector_cache.source_digest(root=tree)
        (tree / "original/features/tier99.py").write_text("")
        assert vector_cache.source_digest(root=tree) != before

    def test_an_excluded_file_does_not_count(self, tree):
        before = vector_cache.source_digest(exclude=("norm_v3.py",), root=tree)
        (tree / "original/features/norm_v3.py").write_text("changed")
        assert vector_cache.source_digest(exclude=("norm_v3.py",), root=tree) == before

    def test_it_holds_the_spacy_and_model_versions(self, tree, monkeypatch):
        seen = {vector_cache.source_digest(root=tree)}
        monkeypatch.setattr("spacy.__version__", "0.0.0")
        seen.add(vector_cache.source_digest(root=tree))
        monkeypatch.setitem(
            sys.modules, "en_core_web_sm", types.SimpleNamespace(__version__="9.9.9")
        )
        seen.add(vector_cache.source_digest(root=tree))
        monkeypatch.setitem(sys.modules, "en_core_web_sm", None)  # import fails
        seen.add(vector_cache.source_digest(root=tree))
        assert len(seen) == 4

    def test_the_bounds_script_shares_it_and_leaves_the_bounds_reader_out(self):
        path = vector_cache.ROOT / "scripts" / "calibrate_fs3_bounds.py"
        spec = importlib.util.spec_from_file_location("calibrate_fs3_bounds_digest", path)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        assert script.source_digest() == vector_cache.source_digest(exclude=("norm_v3.py",))
        assert script.source_digest() != vector_cache.running_digest()

    def test_it_lists_every_repo_module_that_extraction_loads(self):
        """A new helper outside original/features/ must join SOURCE_FILES, or a
        change to it would serve stale vectors."""
        code = (
            "import sys\n"
            "from original.features.pipeline import extract_features\n"
            "extract_features('However, the cat (Smith 2001) sat on the mat. ' * 30)\n"
            "print(*[m for m in sys.modules if m.startswith('original.')"
            " and not m.startswith('original.features')])\n"
        )
        out = subprocess.run(
            [sys.executable, "-c", code],
            cwd=vector_cache.ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        paths = {m.replace(".", "/") + ".py" for m in out}
        assert paths <= set(vector_cache.SOURCE_FILES)


class TestCachedFunction:
    def _extract_counter(self):
        calls = []

        def extract(text, keystroke_data=None):
            calls.append((text, keystroke_data))
            return np.full(3, float(len(text)))

        return extract, calls

    def test_second_call_is_served_from_disk_and_identical(self, tmp_path):
        extract, calls = self._extract_counter()
        cached = vector_cache.make_cached_feature_vector(tmp_path, extract, "tfidf")
        first = cached("hello")
        second = cached("hello")
        assert len(calls) == 1
        np.testing.assert_array_equal(first, second)
        assert list((tmp_path).glob("*.npy"))

    def test_distinct_texts_are_extracted_separately(self, tmp_path):
        extract, calls = self._extract_counter()
        cached = vector_cache.make_cached_feature_vector(tmp_path, extract, "tfidf")
        cached("one")
        cached("two")
        assert len(calls) == 2

    def test_keystroke_requests_bypass_the_cache(self, tmp_path):
        extract, calls = self._extract_counter()
        cached = vector_cache.make_cached_feature_vector(tmp_path, extract, "tfidf")
        cached("x", keystroke_data={"k": 1})
        cached("x", keystroke_data={"k": 1})
        assert len(calls) == 2
        assert calls[0][1] == {"k": 1}
        assert not list(tmp_path.glob("*.npy"))


class TestCachedExtractFeatures:
    def test_dict_is_served_from_disk_and_equal(self, tmp_path):
        calls = []

        def extract(text, keystroke_data=None):
            calls.append(text)
            return {"a": float(len(text)), "b": 0.5}

        cached = vector_cache.make_cached_extract_features(tmp_path, extract, "tfidf")
        first = cached("hello")
        second = cached("hello")
        assert len(calls) == 1
        assert first == second == {"a": 5.0, "b": 0.5}
        assert list(tmp_path.glob("*.features.json"))

    def test_keystroke_requests_bypass(self, tmp_path):
        calls = []

        def extract(text, keystroke_data=None):
            calls.append(keystroke_data)
            return {}

        cached = vector_cache.make_cached_extract_features(tmp_path, extract, "tfidf")
        cached("x", keystroke_data={"k": 1})
        cached("x", keystroke_data={"k": 1})
        assert calls == [{"k": 1}, {"k": 1}]
        assert not list(tmp_path.glob("*.json"))


class TestInstall:
    def test_install_patches_route_bindings_and_restore_reverts(self, tmp_path, monkeypatch):
        from original.routers import students_baseline, students_scoring

        monkeypatch.setattr(vector_cache, "semantic_backend", lambda: "tfidf")
        before = (students_baseline.feature_vector, students_scoring.feature_vector)
        before_dict = students_scoring.extract_features
        restore = vector_cache.install_vector_cache(tmp_path)
        try:
            assert students_baseline.feature_vector is not before[0]
            assert students_scoring.feature_vector is not before[1]
            assert students_baseline.feature_vector is students_scoring.feature_vector
            assert students_baseline.feature_vector.__wrapped__ is before[0]
            assert students_scoring.extract_features is not before_dict
            assert students_scoring.extract_features.__wrapped__ is before_dict
        finally:
            restore()
        assert (students_baseline.feature_vector, students_scoring.feature_vector) == before
        assert students_scoring.extract_features is before_dict

    def test_env_unset_is_a_no_op(self, monkeypatch):
        monkeypatch.delenv(vector_cache.ENV_VAR, raising=False)
        restore, description = vector_cache.maybe_install_from_env()
        assert description is None
        restore()  # must not raise

    def test_env_set_installs_and_describes(self, tmp_path, monkeypatch):
        from original.routers import students_baseline

        monkeypatch.setattr(vector_cache, "semantic_backend", lambda: "tfidf")
        monkeypatch.setenv(vector_cache.ENV_VAR, str(tmp_path))
        before = students_baseline.feature_vector
        restore, description = vector_cache.maybe_install_from_env()
        try:
            assert description["dir"] == str(tmp_path.resolve())
            assert description["semantic_backend"] == "tfidf"
            assert description["source_digest"] == vector_cache.running_digest()
            assert students_baseline.feature_vector is not before
        finally:
            restore()
        assert students_baseline.feature_vector is before


class TestThroughLiveRoutes:
    def test_baseline_uploads_reuse_one_extraction_per_text(
        self, live_client, store_reset, tmp_path, monkeypatch
    ):
        """The battery's real path: two students upload the same text via
        /students/{sid}/baseline; extraction runs once, the second upload is
        served from disk, and the stored vectors are identical."""
        from original import store
        from original.features import pipeline

        calls = []
        real = pipeline.feature_vector

        def counting(text, keystroke_data=None):
            calls.append(text)
            return real(text, keystroke_data=keystroke_data)

        monkeypatch.setattr(pipeline, "feature_vector", counting)
        # Rule D (on by default while testing) also measures each 300-word piece of an
        # approved paper; this test pins the vector cache's one-extraction-per-text, so
        # rule D is off here.
        monkeypatch.setenv("RULE_D_OBSERVATION", "off")
        monkeypatch.setenv("CLASS_READING", "off")
        monkeypatch.setattr(vector_cache, "semantic_backend", lambda: "tfidf")
        monkeypatch.setenv(vector_cache.ENV_VAR, str(tmp_path))
        restore, description = vector_cache.maybe_install_from_env()
        text = "The quick brown fox jumps over the lazy dog. " * 40
        try:
            for sid in ("demo:vc_a", "demo:vc_b"):
                r = live_client.post(
                    f"/students/{sid}/baseline",
                    json={"text": text, "provenance": "verified", "submitted_at": "2026-01-01"},
                )
                assert r.status_code == 200, r.text
        finally:
            restore()
        assert len(calls) == 1
        assert len(list(tmp_path.glob("*.npy"))) == 1
        a = store.get("demo:vc_a").samples[0].vector
        b = store.get("demo:vc_b").samples[0].vector
        np.testing.assert_array_equal(a, b)
