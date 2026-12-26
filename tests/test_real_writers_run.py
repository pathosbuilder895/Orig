"""The real-writer scorer end to end on made-up writers: pilot path, no text out."""

from __future__ import annotations

import json
import random

import pytest

from validation.real_writers import run as rw
from validation.real_writers.run import main
from validation.real_writers.trials import Doc

COMMON = (
    "the and of to a in that it was for on with as is at by this but from not "
    "they we he she you his her their our my all one when there which would"
).split()
TOPICS = [
    "garden tomato soil rain fence shovel seed harvest beetle compost basket hedge",
    "harbor sailor rope anchor tide gull cargo lantern mast dock storm compass",
    "engine piston valve wrench garage bolt gear clutch tire diesel hood axle",
    "violin concert melody rehearsal bow string audience tempo chord stage piano",
]


@pytest.fixture(autouse=True)
def _clean_product_switches(monkeypatch):
    """Start every test with no guarded switch set: another test in the same process
    (validation/benchmark/reproducibility.py) may pin some of them in os.environ."""
    for key in rw.GUARDED:
        monkeypatch.delenv(key, raising=False)


VERBS = "watched carried noticed dropped finished followed opened raised turned found".split()


def _paper(rng: random.Random, topic: list[str]) -> str:
    sentences, words = [], 0
    while words < 340:
        s = [rng.choice(COMMON), rng.choice(topic), rng.choice(VERBS)]
        s += [rng.choice(COMMON + topic) for _ in range(rng.randint(6, 14))]
        sentences.append(" ".join(s).capitalize() + ".")
        words += len(s)
    return " ".join(sentences)


def _docs() -> list[Doc]:
    out = []
    for w, topic in enumerate(TOPICS):
        rng = random.Random(w)
        for k in range(5):
            out.append(Doc(f"writer{w}", "adult", f"w{w}_{k}", _paper(rng, topic.split())))
    return out


@pytest.mark.slow  # 41 to 55 s, near the 60 s line under load
def test_scores_made_up_writers_on_the_pilot_path(tmp_path):
    docs = _docs()
    out = tmp_path / "out.json"
    main(["--corpus", "rj", "--out", str(out), "--jobs", "1"], docs=docs)
    report = json.loads(out.read_text())

    assert set(report) == {"settings", "commit", "split", "corpus", "metrics", "records"}
    assert report["settings"]["FEATURE_SET"] == "3" and report["settings"]["NULL_MODEL"] == "none"
    records = report["records"]
    assert len(records) == 8 and {r["kind"] for r in records} == {"own", "other"}
    for r in records:
        assert r["measurement_used"] == "fs3" or r["error"] is not None
        assert (r["flagged"] is None) == (r["error"] is not None)
        # A class of 4 writers is below the product's 8-classmate floor.
        assert r["class_verdict"] == "inconclusive" and isinstance(r["class_total"], float)
    assert sum(r["error"] is None for r in records) >= 6  # the path really scores
    assert {"own", "other", "meets_goal"} <= set(report["metrics"])
    assert report["metrics"]["own"]["n"] == 4
    assert report["settings"]["env"] == {} and report["commit"]

    raw = out.read_text()
    assert not any(d.text[:40] in raw for d in docs)
    assert not any(d.writer in raw for d in docs)
    # No run of six consecutive words of any paper appears in the output.
    for d in docs:
        words = d.text.split()
        assert not any(" ".join(words[i : i + 6]) in raw for i in range(0, len(words) - 6, 7))


def test_refuses_a_non_default_product_switch_unless_allowed(tmp_path, monkeypatch):
    monkeypatch.setenv("OPPORTUNITY_MASK", "on")
    monkeypatch.setenv("LLR_ACTION_MODE", "gate")  # its default: recorded, not refused
    with pytest.raises(SystemExit, match="OPPORTUNITY_MASK"):
        main(["--corpus", "rj", "--out", str(tmp_path / "x.json")], docs=[])
    assert rw.caller_env() == (
        {"OPPORTUNITY_MASK": "on", "LLR_ACTION_MODE": "gate"},
        ["OPPORTUNITY_MASK"],
    )


class _Reply:
    def __init__(self, body):
        self.status_code, self._body = 200, body

    def json(self):
        return self._body


class _Client:
    def __init__(self, score_body):
        self.score_body = score_body

    def post(self, url, json):
        return _Reply({} if url.endswith("/baseline") else self.score_body)


def test_a_200_without_an_action_is_one_counted_error(monkeypatch):
    monkeypatch.setattr(rw, "_CLIENT", _Client({"authorship": {}}))
    out = rw._score((0, ["a", "b", "c"], "d"))
    assert out["error"] == "exception:KeyError" and out["action"] is None


def test_a_v1_fallback_is_a_machinery_error(monkeypatch):
    body = {"recommendation": {"action": "escalate"}, "authorship": {"deviation_score": 0.9}}
    monkeypatch.setattr(rw, "_CLIENT", _Client(body))
    out = rw._score((0, ["a", "b", "c"], "d"))
    assert out["measurement_used"] == "v1" and out["error"] == "not_fs3:v1"


def test_a_paper_that_cannot_be_measured_gives_its_type_only(monkeypatch):
    import validation.class_reading.run as cr_run

    def boom(text):
        raise ValueError(text)

    monkeypatch.setattr(cr_run, "measure", boom)
    assert rw._measure(("d1", "secret words")) == ("d1", "exception:ValueError")
    trial = rw.Trial("a", "a", "own", ("p1",), "d1", "adult", ())
    papers = {"d1": "exception:ValueError", "p1": object()}
    assert rw.class_reading(trial, papers, {}) == (None, "exception:ValueError")


def test_writer_ids_are_salted():
    import hashlib

    assert rw.hid("b123") != hashlib.sha256(b"b123").hexdigest()[:12]


@pytest.mark.parametrize("value", ["none", "None ", "0", ""])
def test_rank_remediation_none_is_its_default(monkeypatch, value):
    monkeypatch.setenv("RANK_REMEDIATION", value)
    seen, odd = rw.caller_env()
    assert seen == {"RANK_REMEDIATION": value} and odd == []


def test_rank_remediation_shrinkage_is_refused(monkeypatch):
    monkeypatch.setenv("RANK_REMEDIATION", "shrinkage")
    assert rw.caller_env()[1] == ["RANK_REMEDIATION"]
