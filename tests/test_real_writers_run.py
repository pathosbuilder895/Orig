"""The real-writer scorer end to end on made-up writers: pilot path, no text out."""

from __future__ import annotations

import json
import random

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
    assert sum(r["error"] is None for r in records) >= 6  # the path really scores
    assert {"own", "other", "meets_goal"} <= set(report["metrics"])
    assert report["metrics"]["own"]["n"] == 4

    raw = out.read_text()
    assert not any(d.text[:40] in raw for d in docs)
    assert not any(d.writer in raw for d in docs)
    # No run of six consecutive words of any paper appears in the output.
    for d in docs:
        words = d.text.split()
        assert not any(" ".join(words[i : i + 6]) in raw for i in range(0, len(words) - 6, 7))
