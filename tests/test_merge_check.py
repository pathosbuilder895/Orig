"""The accuracy check for pull requests (validation/merge_check)."""

from __future__ import annotations

import copy
import json
import subprocess
import sys

import pytest

from validation.merge_check import measure, run


def _result(own=(0.2, 0.3), other=(0.7, 0.8), ai=(0.9,), flagged=0) -> dict:
    rows = [
        {"kind": kind, "distance": d, "flagged": kind != "own" or i < flagged}
        for kind, distances in (("own", own), ("other", other), ("ai", ai))
        for i, d in enumerate(distances)
    ]
    return {
        "names": {"hedging_density": "Softening words"},
        "mistakes": {
            "answer key": {"hedging_density": ["missed p1: might"]},
            "hand-checked places": {},
        },
        "agreement": {"avg_word_length": 0.97},
        "writers": rows,
    }


def test_the_same_results_pass():
    worse, lines = run.compare(_result(), _result())
    assert worse == [] and "Every place that changed" not in "\n".join(lines)


def test_one_more_mistake_on_an_answer_key_fails_and_is_named():
    new = _result()
    new["mistakes"]["answer key"]["hedging_density"].append("missed p2: perhaps")
    worse, lines = run.compare(_result(), new)
    assert worse == ["All habits together: 1 mistakes before, 2 now (answer key)"]
    assert "**Softening words** (answer key): 1 mistakes before, 2 now" in lines
    assert "  - new: missed p2: perhaps" in lines


def test_trading_one_mistake_for_another_passes_but_is_shown():
    new = _result()
    new["mistakes"]["answer key"]["hedging_density"] = ["wrong p1: about"]
    worse, lines = run.compare(_result(), new)
    assert worse == []
    assert "  - new: wrong p1: about" in lines and "  - fixed: missed p1: might" in lines


def test_gains_elsewhere_do_not_pay_for_one_habit_getting_much_worse():
    old, new = _result(), _result()
    old["mistakes"]["answer key"] = {"modal_verb_ratio": [f"missed p{i}: can" for i in range(9)]}
    new["mistakes"]["answer key"] = {"hedging_density": [f"missed p{i}: may" for i in range(3)]}
    worse, _ = run.compare(old, new)
    assert worse == ["Softening words: 0 mistakes before, 3 now (answer key)"]


@pytest.mark.parametrize("now, fails", [(0.96, False), (0.90, True), (None, True)])
def test_agreement_with_the_separate_count(now, fails):
    new = _result()
    new["agreement"] = {} if now is None else {"avg_word_length": now}
    assert bool(run.compare(_result(), new)[0]) is fails


def test_worse_readings_fail():
    worse, _ = run.compare(_result(), _result(own=(0.2, 0.75), flagged=1))
    assert [w.split(":")[0] for w in worse] == [
        "Tells a student's own paper from another writer's",
        "Own papers wrongly flagged",
    ]


def test_small_slips_cannot_add_up_past_the_limit(monkeypatch):
    says, up, slip, limit = run.READINGS["own_vs_other"]
    values = iter([{**_ok(), "own_vs_other": v} for v in (limit + 0.002, limit - 0.001)])
    monkeypatch.setattr(run, "readings", lambda rows: next(values))
    assert 0.003 < slip  # the slip alone would be allowed
    assert run.compare(_result(), _result())[0]


def test_a_repair_is_not_held_to_a_limit_main_already_misses(monkeypatch):
    says, up, slip, limit = run.READINGS["own_vs_other"]
    values = iter([{**_ok(), "own_vs_other": v} for v in (limit - 0.05, limit - 0.04)])
    monkeypatch.setattr(run, "readings", lambda rows: next(values))
    assert run.compare(_result(), _result())[0] == []


def _ok() -> dict[str, float]:
    return {"own_vs_other": 1.0, "own_vs_ai": 1.0, "own_flagged": 0.0, "other_caught": 1.0}


# ── What is measured ─────────────────────────────────────────────────────────


def test_the_locked_writers_are_never_read():
    book = json.loads((measure.VALIDATION / "proxy_bands" / "manifest.json").read_text())
    past, trials = measure.writer_trials()
    assert {book["writers"][w]["split"] for w in past} == {"derivation"}
    locked = {p for d in book["writers"].values() if d["split"] == "holdout" for p in d["past"]}
    locked |= {t["paper"] for t in book["trials"] if t["writer"] not in past}
    read = {p for ps in past.values() for p in ps} | {p for _, kind, p in trials if kind != "ai"}
    assert not read & locked
    assert {kind for _, kind, _ in trials} == {"own", "other", "ai"}


def test_every_hand_checked_habit_is_read_again():
    jobs = measure.place_jobs(None)
    assert set(jobs) == set(run.EXTRA_MISTAKES) - {"student essays"}
    found = [i[0] for _, _, items in jobs["hand-checked places"] for i in items]
    assert min(found.count(c) for c in set(found)) >= measure.PLACES_PER_HABIT


def test_a_marked_place_and_a_wrong_catch_are_counted(tmp_path):
    (tmp_path / "p.txt").write_text("It might rain today. Perhaps we should stay at home.")
    key = {
        "p": {"hedging_density": {"expected": [["stay", 1, ""]], "arguable": [["might", 1, ""]]}}
    }
    (tmp_path / "key.json").write_text(json.dumps(key))
    got = measure._key_file(str(tmp_path / "key.json"), str(tmp_path), "fs3")
    assert got == [("hedging_density", "missed p: stay"), ("hedging_density", "wrong p: Perhaps")]


def test_a_paper_the_program_cannot_read_is_a_mistake(tmp_path, monkeypatch):
    from original import evidence

    def broken(text, code):
        raise IndexError("list index out of range")

    monkeypatch.setattr(evidence, "read_paper", broken)
    (tmp_path / "p.txt").write_text("It might rain.")
    key = {"p": {"hedging_density": {"expected": [["might", 1, ""]], "arguable": []}}}
    (tmp_path / "key.json").write_text(json.dumps(key))
    got = measure._key_file(str(tmp_path / "key.json"), str(tmp_path), "fs3")
    assert got == [("hedging_density", f"{measure.STOPPED} p")]


# ── main's papers and rules, the change's counting ───────────────────────────


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for path, text in {"original/count.py": "old", "validation/key.txt": "main's key"}.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "main", "--no-verify"]):
        subprocess.run([*git, *command], check=True)
    (root / "original/count.py").write_text("new")
    (root / "validation/key.txt").write_text("an easier key")
    return root


def test_the_change_is_read_with_mains_papers(repo, tmp_path):
    before, after = run.build(repo, "HEAD", None, tmp_path / "work")
    assert (before / "original/count.py").read_text() == "old"
    assert (after / "original/count.py").read_text() == "new"
    assert (after / "validation/key.txt").read_text() == "main's key"
    assert (after / run.CHECK / "measure.py").exists()


def test_the_command_fails_when_worse_and_when_it_cannot_measure(repo, tmp_path, monkeypatch):
    report = tmp_path / "report.md"
    args = ["--repo", str(repo), "--base", "HEAD", "--new", "HEAD", "--report", str(report)]
    monkeypatch.setattr(run, "measure", lambda *a: copy.deepcopy(_result()))
    assert run.main(args) == 0 and "Accuracy check: passed" in report.read_text()

    def stops(*a):
        raise subprocess.CalledProcessError(1, "measure")

    monkeypatch.setattr(run, "measure", stops)
    assert run.main(args) == 1 and "could not finish measuring" in report.read_text()


def test_importing_the_check_does_not_block_a_library_for_other_tests():
    code = (
        "import sys; from validation.merge_check import measure; "
        "print('sentence_transformers' in sys.modules)"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "False"
