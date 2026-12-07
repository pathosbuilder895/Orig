"""The habit accuracy tools (validation/habit_accuracy/)."""

from __future__ import annotations

import json

from validation.habit_accuracy import sample, score


def test_split_keeps_authors_apart():
    dev = {sample.author_of(p.name) for p in sample.papers("dev")}
    hold = {sample.author_of(p.name) for p in sample.papers("holdout")}
    assert dev and hold and not dev & hold
    assert sample.author_of("ai_001.txt") is None


def test_item_id_does_not_depend_on_the_measurement():
    assert sample.item_id("a.txt", "dash_rate", 3, 4) == sample.item_id("a.txt", "dash_rate", 3, 4)
    assert sample.item_id("a.txt", "dash_rate", 3, 4) != sample.item_id("a.txt", "dash_rate", 3, 5)


def test_key_resolution_and_verdicts(tmp_path):
    key = tmp_path / "key.jsonl"
    rows = [
        {"id": "a", "label": "yes", "by": "A"},
        {"id": "a", "label": "yes", "by": "B"},
        {"id": "b", "label": "yes", "by": "A"},
        {"id": "b", "label": "no", "by": "B"},
        {"id": "c", "label": "yes", "by": "A"},
        {"id": "c", "label": "no", "by": "B"},
        {"id": "c", "label": "no", "by": "resolved"},
    ]
    key.write_text("\n".join(json.dumps(r) for r in rows))
    labels = score.load_key(str(key))
    assert labels == {"a": "yes", "b": "split", "c": "no"}
    items = [{"id": i, "code": "x", "passage": i} for i in "abcd"]
    (row,) = score.score(items, labels)
    assert (row["right"], row["wrong"], row["split"], row["unlabelled"]) == (1, 1, 1, 1)
    assert row["verdict"] == "too few"
    many = [{"id": str(n), "code": "x", "passage": ""} for n in range(30)]
    labels = {str(n): "yes" for n in range(27)} | {"27": "no", "28": "no", "29": "no"}
    assert score.score(many, labels)[0]["verdict"] == "pass"


def test_wilson_interval():
    low, high = score.wilson(27, 30)
    assert 0.73 < low < 0.75 and 0.96 < high < 0.97
    assert score.wilson(0, 0) == (0.0, 1.0)
