"""Inputs for the rule D adversarial study: scored texts, admission, profile cache."""
from __future__ import annotations

import numpy as np

from original.features.pipeline import feature_vector
from original.rule_d import core
from validation.adversarial import runner
from validation.adversarial.generators import MechanicalObfuscation
from validation.adversarial.poisoning import poison_profile
from validation.adversarial.rule_d_classes import sha


def scored_texts(cell) -> tuple[list[str], list[str], list[str]]:
    """(baselines, holdouts, impostors) exactly as `runner.run_attack` derives them.
    A test pins this mirror against `run_attack`."""
    profile, attack = cell.profile, cell.attack
    obfuscator = None
    if attack in runner._POISONING_ATTACKS:
        baselines = poison_profile(profile, attack).baselines
    else:
        baselines = profile.baselines
        if attack == "mechanical_obfuscation":
            obfuscator = MechanicalObfuscation(seed=runner._submission_seed(profile.victim_id))
    return (
        list(baselines),
        runner._maybe_transform(profile.genuine_holdout, obfuscator),
        runner._maybe_transform(profile.impostor_docs, obfuscator),
    )


class Admission:
    """Which past papers the live drift gate holds, cached by the texts posted."""

    def __init__(self, client=None):
        self._client = client
        self._cache: dict[tuple[str, ...], list[int]] = {}

    def held(self, texts: list[str]) -> list[int]:
        key = tuple(sha(t) for t in texts)
        if key not in self._cache:
            if self._client is None:
                self._client = runner._default_api_client()
            student_id = runner._new_student_id("rule-d-admission", "none")
            self._cache[key] = [
                i
                for i, text in enumerate(texts)
                if runner._post_baseline(
                    self._client, student_id, text, assignment=f"baseline-{i}"
                )
            ]
        return list(self._cache[key])


class ProfileCache:
    """Rule D paper profiles and feature vectors, extracted once per text."""

    def __init__(self):
        self._vectors: dict[str, np.ndarray] = {}
        self._profiles: dict[str, dict] = {}

    def vector(self, text: str) -> np.ndarray:
        key = sha(text)
        if key not in self._vectors:
            self._vectors[key] = feature_vector(text)
        return self._vectors[key]

    def profile(self, text: str, label: str) -> dict:
        key = sha(text)
        if key not in self._profiles:
            self._profiles[key] = core.build_paper_profile(
                text, self.vector(text), label, feature_vector, with_pieces=True
            )
        return {**self._profiles[key], "label": label}
