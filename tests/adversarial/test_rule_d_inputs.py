"""Admission, scored texts and the profile cache for the rule D study."""
from __future__ import annotations

import numpy as np
import pytest

from validation.adversarial import report, rule_d_inputs, runner
from validation.adversarial.profiles import VictimProfile
from validation.adversarial.rule_d_inputs import Admission, ProfileCache, scored_texts

_S = "The quiet discipline of daily labor measures a life; one must keep faith. "


def _profile() -> VictimProfile:
    return VictimProfile(
        victim_id="v1",
        baselines=[_S * 3, _S * 4, _S * 5],
        genuine_holdout=[_S * 6],
        impostor_docs=["Totally different words here, mate. " * 4, "Another one entirely. " * 5],
    )


@pytest.mark.parametrize("attack", ["none", "sigma_inflation", "mechanical_obfuscation"])
def test_scored_texts_matches_run_attack(monkeypatch, attack):
    captured = {}

    def fake(victim_id, atk, baselines, holdouts, impostors, client):
        captured["texts"] = (list(baselines), list(holdouts), list(impostors))
        return runner._PathOutcome(
            holdout=[], impostor=[], held_indices=[], mean_baseline_std=None,
            baseline_integrity=None,
        )

    monkeypatch.setattr(runner, "_run_api_path", fake)
    profile = _profile()
    runner.run_attack(profile, attack, path="api")
    cell = report.Cell(corpus="c", kind="k", n=3, attack=attack, profile=profile)
    assert scored_texts(cell) == captured["texts"]


class _Resp:
    def __init__(self, code):
        self.status_code = code
        self.text = ""


class _Client:
    def __init__(self, codes):
        self.codes = list(codes)
        self.calls = []

    def post(self, url, json=None):
        self.calls.append((url, json))
        return _Resp(self.codes.pop(0))


def test_admission_returns_held_indices_and_caches():
    client = _Client([200, 202, 200, 409])
    adm = Admission(client)
    assert adm.held(["a", "b", "c", "d"]) == [1, 3]
    n = len(client.calls)
    assert [c[1]["assignment"] for c in client.calls] == [f"baseline-{i}" for i in range(4)]
    assert len({c[0] for c in client.calls}) == 1
    assert adm.held(["a", "b", "c", "d"]) == [1, 3]
    assert len(client.calls) == n


def test_admission_raises_on_unexpected_status():
    with pytest.raises(RuntimeError):
        Admission(_Client([500])).held(["a"])


def test_profile_cache_extracts_each_text_once(monkeypatch):
    calls = []

    def fv(text):
        calls.append(text)
        return np.zeros(3)

    monkeypatch.setattr(rule_d_inputs, "feature_vector", fv)
    cache = ProfileCache()
    text = " ".join(f"word{i}" for i in range(700))
    p1 = cache.profile(text, "one")
    n = len(calls)
    assert n >= 1 + len(p1["pieces"])
    p2 = cache.profile(text, "two")
    assert len(calls) == n
    assert p1["label"] == "one" and p2["label"] == "two"
    assert p1["sha"] == p2["sha"]
    cache.vector(text)
    assert len(calls) == n
