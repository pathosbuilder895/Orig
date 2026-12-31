"""Did a change make the counting or the readings worse?

    python -m validation.merge_check.run                        # this checkout against origin/main
    python -m validation.merge_check.run --essays FOLDER        # and the private student essays

Measures main and the change on the same papers (measure.py), compares the
two, prints the result and exits 1 when anything got worse. The answer keys,
the saved papers and these rules are always main's own, so a change cannot
pass by editing what it is checked against. README.md says what the limits
mean and what to do when it fails.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CHECK = Path("validation") / "merge_check"

# ── What counts as worse ─────────────────────────────────────────────────────

#: More mistakes in all than main makes, in one group of papers.
EXTRA_MISTAKES = {
    "answer key": 0,
    "answer key, standard counting": 0,
    "student essays": 5,  # of about 1,100
    "hand-checked places": 2,  # of 1,504 places
}
#: More mistakes on one habit in one group, however much the others gained.
EXTRA_ON_ONE_HABIT = 2
#: How far a whole-paper habit may fall in agreement with the separate count.
AGREEMENT_DROP = 0.03
#: The readings: how far each may slip in one change, and the worst it may
#: ever reach however many small slips are added up. Shares of 1.
READINGS = {
    # name: (what it says, bigger is better, slip allowed, never worse than)
    "own_vs_other": ("Tells a student's own paper from another writer's", True, 0.01, 0.757),
    "own_vs_ai": ("Tells a student's own paper from an AI paper", True, 0.01, 0.982),
    "own_flagged": ("Own papers wrongly flagged", False, 0.02, 0.168),
    "other_caught": ("Other writers' papers flagged", True, 0.03, 0.467),
}


def auc(own: list[float], other: list[float]) -> float:
    """The chance that another writer's paper reads further off than an own one."""
    a, b = np.asarray(own), np.asarray(other)
    return float(np.mean((b[:, None] > a) + 0.5 * (b[:, None] == a)))


def readings(rows: list[dict]) -> dict[str, float]:
    distance = {k: [r["distance"] for r in rows if r["kind"] == k] for k in ("own", "other", "ai")}
    flagged = {k: [r["flagged"] for r in rows if r["kind"] == k] for k in distance}
    return {
        "own_vs_other": auc(distance["own"], distance["other"]),
        "own_vs_ai": auc(distance["own"], distance["ai"]),
        "own_flagged": float(np.mean(flagged["own"])),
        "other_caught": float(np.mean(flagged["other"])),
    }


def compare(old: dict, new: dict) -> tuple[list[str], list[str]]:
    """(what got worse, the report's lines). Nothing worse means a pass."""
    names = {**old["names"], **new["names"]}
    worse: list[str] = []
    lines = ["| Papers with a marked answer | Mistakes before | Mistakes now |", "|---|---|---|"]
    details: list[str] = []
    for group, before in old["mistakes"].items():
        now = new["mistakes"][group]
        total_b, total_n = (sum(map(len, m.values())) for m in (before, now))
        lines.append(f"| {group} | {total_b:,} | {total_n:,} |")
        if total_n > total_b + EXTRA_MISTAKES[group]:
            worse.append(
                f"All habits together: {total_b:,} mistakes before, {total_n:,} now ({group})"
            )
        for habit in sorted({*before, *now}):
            b, n = before.get(habit, []), now.get(habit, [])
            added, fixed = _without(n, b), _without(b, n)
            if not added and not fixed:
                continue
            name = names.get(habit, habit)
            if len(n) > len(b) + EXTRA_ON_ONE_HABIT:
                worse.append(f"{name}: {len(b)} mistakes before, {len(n)} now ({group})")
            details.append(f"**{name}** ({group}): {len(b)} mistakes before, {len(n)} now")
            details += [f"  - new: {m}" for m in added[:10]]
            details += [f"  - fixed: {m}" for m in fixed[:10]]

    for habit, before in sorted(old["agreement"].items()):
        name, now = names.get(habit, habit), new["agreement"].get(habit)
        if now is None:
            worse.append(f"{name}: can no longer be compared with the separate count")
        elif now < before - AGREEMENT_DROP:
            worse.append(
                f"{name}: agreement with the separate count fell from {before:.2f} to {now:.2f}"
            )

    lines += ["", "| Readings on saved papers | Before | Now | Allowed |", "|---|---|---|---|"]
    before, now = readings(old["writers"]), readings(new["writers"])
    for key, (says, up, slip, limit) in READINGS.items():
        b, n = before[key], now[key]
        # A change that repairs main is not held to a limit main already misses.
        bar = min(b, max(b - slip, limit)) if up else max(b, min(b + slip, limit))
        lines.append(
            f"| {says} | {b:.1%} | {n:.1%} | {'at least' if up else 'at most'} {bar:.1%} |"
        )
        if (n < bar) if up else (n > bar):
            worse.append(f"{says}: {b:.1%} before, {n:.1%} now")
    if details:
        lines += ["", "<details><summary>Every place that changed</summary>", "", *details]
        lines += ["", "</details>"]
    return worse, lines


def _without(these: list[str], those: list[str]) -> list[str]:
    left = list(those)
    out = []
    for x in these:
        if x in left:
            left.remove(x)
        else:
            out.append(x)
    return out


# ── Measuring the two versions ───────────────────────────────────────────────


def _unpack(repo: Path, rev: str, paths: list[str], to: Path) -> None:
    with subprocess.Popen(
        ["git", "-C", str(repo), "archive", rev, *paths], stdout=subprocess.PIPE
    ) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as tar:
            tar.extractall(to, filter="data")
    if git.returncode:
        raise SystemExit(f"could not read {rev}")


def build(repo: Path, base: str, new: str | None, work: Path) -> tuple[Path, Path]:
    """Two copies: main, and main with the change's ``original/`` in it."""
    before, after = work / "before", work / "after"
    for tree in (before, after):
        tree.mkdir(parents=True)
        _unpack(repo, base, ["validation"], tree)
        if not (tree / CHECK).exists():  # main does not have this check yet
            shutil.copytree(HERE, tree / CHECK, ignore=shutil.ignore_patterns("__pycache__"))
    _unpack(repo, base, ["original"], before)
    if new is None:
        ignore = shutil.ignore_patterns("__pycache__")
        shutil.copytree(repo / "original", after / "original", ignore=ignore)
    else:
        _unpack(repo, new, ["original"], after)
    return before, after


def measure(tree: Path, out: Path, essays: Path | None) -> dict:
    """measure.py on one copy, with every switch at its default."""
    keep = ("PATH", "HOME", "LANG", "TMPDIR", "VIRTUAL_ENV", "SYSTEMROOT")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env |= {"OMP_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    command = [sys.executable, "-m", "validation.merge_check.measure", str(out)]
    if essays is not None:
        command += ["--essays", str(essays)]
    subprocess.run(command, cwd=tree, env=env, check=True)
    return json.loads(out.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", type=Path, default=HERE.parents[1])
    ap.add_argument("--base", default="origin/main", help="what to compare with")
    ap.add_argument("--new", help="a commit to check (default: the files as they are now)")
    ap.add_argument("--essays", type=Path, help="the marked student essays (private, never in git)")
    ap.add_argument("--report", type=Path, help="add the report to this file")
    args = ap.parse_args(argv)
    essays = args.essays.resolve() if args.essays else None
    with tempfile.TemporaryDirectory(prefix="merge_check_") as tmp:
        trees = build(args.repo.resolve(), args.base, args.new, Path(tmp))
        try:
            old, new = (measure(t, Path(tmp) / f"{t.name}.json", essays) for t in trees)
        except subprocess.CalledProcessError:
            worse = ["the check could not finish measuring (see the log), so nothing is shown safe"]
            lines = []
        else:
            worse, lines = compare(old, new)
    head = "# Accuracy check: " + ("results got worse" if worse else "passed")
    report = "\n".join([head, "", *(f"- {w}" for w in worse), "", *lines, ""])
    print(report)
    if args.report:
        with args.report.open("a", encoding="utf-8") as fh:
            fh.write(report)
    return int(bool(worse))


if __name__ == "__main__":
    raise SystemExit(main())
