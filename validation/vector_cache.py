"""Opt-in on-disk memo for the calibration battery's feature extraction.

Why: ``python -m validation.calibration_gate`` re-extracts the same corpus
texts thousands of times. Every leave-one-out fold re-uploads an entity's
N-1 baselines through ``/students/{sid}/baseline``, so a 12-text Plato
dialogue alone costs 132 extractions for 12 documents, and G5's
shuffled-label reruns repeat the whole G1/G3/G4 machinery on the same
texts. Extraction (spaCy parse + 109 features) is the dominant cost; the
2026-09-07 TermSim merge measured the full battery at 20+ CPU-hours,
beyond any CI timeout and beyond what a reviewer will re-run. Memoising
``feature_vector`` on text collapses that to one extraction per distinct
document.

What it does NOT do: change a single vector. The memo is a pure function of
the inputs extraction itself depends on — the text, the code that measures
it (``source_digest``: feature code, constants, word list, spaCy and model
version), the feature layout
(``FEATURE_DIM`` + ``ALL_FEATURE_CODES``), the process-global
``DISABLED_FEATURE_GROUPS`` (G2b/G6 toggle the ``uniformity`` group for
their own legs, which changes tier-18 outputs — see
``calibration_gate._uniformity_features_enabled``), and the tier-10
semantic backend actually in use (sentence-transformers vs the TF-IDF
fallback produce different values for the same text). Any of those
differing yields a different key, never a stale hit. Keystroke-carrying
requests bypass the memo entirely, exactly as
``validation/termsim/runner.py``'s ``install_vector_cache`` does — this
module is that helper's key scheme hardened for a process that toggles
feature groups mid-run.

Scope: only the two API route modules' local ``feature_vector`` bindings
are patched (the battery scores through the live routes), and only for
the duration of ``run_all()``; the ``original.features.pipeline`` function
itself and every other importer are untouched. Production has no cache
path. Opt in with ``CALIBRATION_GATE_VECTOR_CACHE=<dir>``; the report JSON
records the directory and key scheme so a reader can tell a memoised run
from a cold one.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from collections.abc import Callable, Collection
from functools import lru_cache
from pathlib import Path

import numpy as np

ENV_VAR = "CALIBRATION_GATE_VECTOR_CACHE"
KEY_SCHEME = (
    "sha256(source digest, FEATURE_DIM, ALL_FEATURE_CODES, sorted DISABLED_FEATURE_GROUPS, "
    "tier10 backend, text)"
)
# Under FEATURE_SET=3 the key also holds the switch state, the text rules'
# RULES_VERSION and norm_v3.bounds_digest().

ROOT = Path(__file__).resolve().parents[1]
#: What a measured value depends on besides the feature code itself. A repo
#: module that extraction starts importing belongs here
#: (tests/test_vector_cache.py checks the list against the loaded modules).
SOURCE_FILES = (
    "original/constants.py",
    "original/tension_arc.py",
    "original/data/word_frequencies.json",
)


def source_digest(exclude: Collection[str] = (), root: Path = ROOT) -> str:
    """Digest of everything a measured value depends on besides the text and
    the switches: every ``original/features/`` module except the file names in
    ``exclude``, SOURCE_FILES, and the spaCy and language-model versions.

    Shared with ``scripts/calibrate_fs3_bounds.py``, which excludes
    ``norm_v3.py`` because it measures raw values, before the bounds."""
    h = hashlib.sha256()
    files = sorted(
        p for p in (root / "original" / "features").rglob("*.py") if p.name not in exclude
    )
    files += [root / name for name in SOURCE_FILES]
    for path in files:
        if path.exists():
            h.update(str(path.relative_to(root)).encode())
            h.update(path.read_bytes())
    try:
        import spacy

        h.update(spacy.__version__.encode())
        import en_core_web_sm

        h.update(en_core_web_sm.__version__.encode())
    except ImportError:
        h.update(b"no-spacy-model")
    return h.hexdigest()


@lru_cache(maxsize=1)
def running_digest() -> str:
    """``source_digest()`` of the code this process runs, read once: a file
    edited during a run does not change the code already loaded."""
    return source_digest()


def semantic_backend() -> str:
    """Which tier-10 encoder this process will use: ``"st"`` when the
    sentence-transformers model loads, ``"tfidf"`` otherwise. Loading it here
    is not extra work — the first extraction would load it anyway."""
    from original.features import tier10

    return "st" if tier10._get_st_model() is not None else "tfidf"


def vector_cache_key(text: str, backend: str | None = None) -> str:
    from original.constants import ALL_FEATURE_CODES, DISABLED_FEATURE_GROUPS, FEATURE_DIM
    from original.features.feature_flags import cache_key
    from original.features.norm_v3 import bounds_digest
    from original.features.text_rules import RULES_VERSION

    flags = cache_key()
    parts = [
        # v1 has no version stamp of its own, so the code digest is the only
        # thing that tells an old counting from a new one.
        f"source={running_digest()}",
        *([f"flags={flags}"] if flags != (1, False) else []),
        # fs3 rules change between versions: a cached fs3 vector is stale then.
        *([f"rules={RULES_VERSION}"] if flags[0] >= 3 else []),
        # fs3 values are normalised through the fs3 bounds table
        # (original/data/norm_bounds_fs3.json): a moved bound makes them stale.
        *([f"bounds={bounds_digest()}"] if flags[0] >= 3 else []),
        str(FEATURE_DIM),
        ",".join(ALL_FEATURE_CODES),
        ",".join(sorted(DISABLED_FEATURE_GROUPS)),
        backend if backend is not None else semantic_backend(),
        text,
    ]
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def make_cached_feature_vector(cache_dir: Path, extract: Callable, backend: str) -> Callable:
    cache_dir.mkdir(parents=True, exist_ok=True)

    def cached(text: str, keystroke_data=None):
        if keystroke_data:
            # Behavioural features are request-specific; never memoised.
            return extract(text, keystroke_data=keystroke_data)
        key = vector_cache_key(text, backend)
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

    cached.__wrapped__ = extract  # type: ignore[attr-defined]
    return cached


def make_cached_extract_features(cache_dir: Path, extract: Callable, backend: str) -> Callable:
    """Same memo for ``extract_features`` (the ``{code: value}`` dict the
    scoring route needs alongside the vector) -- stored as JSON under the
    same key with a ``.features.json`` suffix. Without this the scoring
    route still re-parsed every held-out text once per fold."""
    cache_dir.mkdir(parents=True, exist_ok=True)

    def cached(text: str, keystroke_data=None):
        if keystroke_data:
            return extract(text, keystroke_data=keystroke_data)
        key = vector_cache_key(text, backend)
        path = cache_dir / f"{key}.features.json"
        lock_path = cache_dir / f"{key}.lock"
        with lock_path.open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if path.exists():
                return json.loads(path.read_text())
            feats = extract(text)
            temporary = path.with_suffix(".tmp.json")
            temporary.write_text(json.dumps(feats))
            temporary.replace(path)
            return feats

    cached.__wrapped__ = extract  # type: ignore[attr-defined]
    return cached


def install_vector_cache(cache_dir: Path) -> Callable[[], None]:
    """Patch the route modules' ``feature_vector`` bindings (baseline +
    scoring) and the scoring route's ``extract_features`` binding; return a
    restore callable that puts the originals back."""
    from original.features.pipeline import extract_features as extract_dict
    from original.features.pipeline import feature_vector as extract
    from original.routers import students_baseline, students_scoring

    running_digest()  # read now: the files still match the code just loaded
    backend = semantic_backend()
    cached = make_cached_feature_vector(Path(cache_dir), extract, backend)
    cached_dict = make_cached_extract_features(Path(cache_dir), extract_dict, backend)
    originals = (
        students_baseline.feature_vector,
        students_scoring.feature_vector,
        students_scoring.extract_features,
    )
    students_baseline.feature_vector = cached
    students_scoring.feature_vector = cached
    students_scoring.extract_features = cached_dict

    def restore() -> None:
        (
            students_baseline.feature_vector,
            students_scoring.feature_vector,
            students_scoring.extract_features,
        ) = originals

    return restore


def maybe_install_from_env() -> tuple[Callable[[], None], dict | None]:
    """``(restore, description)``: a no-op restore and ``None`` when the env
    var is unset, else the installed cache and a dict for the report."""
    cache_dir = os.environ.get(ENV_VAR)
    if not cache_dir:
        return (lambda: None), None
    restore = install_vector_cache(Path(cache_dir))
    return restore, {
        "dir": str(Path(cache_dir).resolve()),
        "key_scheme": KEY_SCHEME,
        "source_digest": running_digest(),
        "semantic_backend": semantic_backend(),
        "scope": "students_baseline.feature_vector, students_scoring.feature_vector and "
        "students_scoring.extract_features, for the duration of run_all() only",
    }
