"""The single opening of the rule D adversarial study (design section 7.4).

The study's outcomes may be computed and written exactly once, after its
pre-registration is committed and pushed. `check_can_open` enforces that
before anything is logged or scored; `log_started` / `log_completed` keep the
append-only openings log that makes a second opening visible.
"""

from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

STUDY_ID = "rule-d-adversarial-2026-11"
OPENINGS_LOG = Path("validation/adversarial/RULE_D_OPENINGS.tsv")
PREREG = Path("docs/research/2026-11-27-rule-d-adversarial-preregistration.md")

_CODE_COMMIT = re.compile(r"^\*\*Code commit:\*\* `([0-9a-f]{40})`\s*$", re.MULTILINE)


class OpeningRefused(Exception):
    """The study may not be opened; the message names the failed check."""


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=False
    )


def code_commit_from_prereg(text: str) -> str:
    match = _CODE_COMMIT.search(text)
    if match is None:
        raise OpeningRefused(
            "the pre-registration has no line '**Code commit:** `<40-hex>`'"
        )
    return match.group(1)


def _log_lines(root: Path) -> list[list[str]]:
    path = root / OPENINGS_LOG
    if not path.exists():
        return []
    rows = [line.split("\t") for line in path.read_text().splitlines() if line.strip()]
    return [r for r in rows if len(r) >= 4 and r[1] == STUDY_ID]


def _dirty_paths(root: Path) -> list[str]:
    out = _git(
        root, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"
    )
    if out.returncode != 0:
        raise OpeningRefused(f"git status failed: {out.stderr.strip()}")
    paths = []
    for entry in out.stdout.split("\0"):
        if not entry:
            continue
        path = entry[3:]
        if path != OPENINGS_LOG.as_posix():
            paths.append(path)
    return paths


def check_can_open(root: Path, *, reopen_after_crash: bool) -> str:
    """Return the code commit C, or raise `OpeningRefused` naming the first failed check."""
    dirty = _dirty_paths(root)
    if dirty:
        raise OpeningRefused(
            "the working tree is not clean (the openings log is the only file "
            f"allowed to differ): {', '.join(dirty)}"
        )
    head = _git(root, "rev-parse", "HEAD")
    if head.returncode != 0:
        raise OpeningRefused("cannot read HEAD")
    remote = _git(root, "branch", "-r", "--contains", "HEAD")
    if remote.returncode != 0 or not remote.stdout.strip():
        raise OpeningRefused("HEAD is not on any remote branch: push it first")
    prereg = _git(root, "show", f"HEAD:{PREREG.as_posix()}")
    if prereg.returncode != 0:
        raise OpeningRefused(f"the pre-registration {PREREG} is not committed at HEAD")
    commit = code_commit_from_prereg(prereg.stdout)
    anc = _git(root, "merge-base", "--is-ancestor", commit, "HEAD")
    if anc.returncode != 0:
        raise OpeningRefused(f"the code commit {commit} is not an ancestor of HEAD")
    diff = _git(root, "diff", "--name-only", "-z", "--no-renames", commit, "HEAD")
    if diff.returncode != 0:
        raise OpeningRefused(f"cannot diff {commit} against HEAD")
    allowed = {PREREG.as_posix(), OPENINGS_LOG.as_posix()}
    for path in diff.stdout.split("\0"):
        if path and path not in allowed:
            raise OpeningRefused(
                f"{path} changed between the code commit {commit} and HEAD; only "
                f"{PREREG} and {OPENINGS_LOG} may"
            )
    lines = _log_lines(root)
    if any(r[3] == "completed" for r in lines):
        raise OpeningRefused("the study was already opened and completed")
    if reopen_after_crash:
        if not lines:
            raise OpeningRefused("--reopen-after-crash given but the study was never started")
    elif lines and lines[-1][3] == "started":
        raise OpeningRefused(
            "the study was started and never completed; a crashed run needs "
            "--reopen-after-crash"
        )
    return commit


def check_existing_tracked(root: Path, existing: Path) -> None:
    """R22: the `existing` JSON must be a tracked file at HEAD."""
    path = existing.resolve()
    try:
        rel = path.relative_to(root.resolve()).as_posix()
    except ValueError:
        raise OpeningRefused(f"the existing file {existing} is outside the repository")
    if not path.is_file():
        raise OpeningRefused(f"the existing path {existing} is not a regular file")
    kind = _git(root, "cat-file", "-t", f"HEAD:{rel}")
    if kind.returncode != 0 or kind.stdout.strip() != "blob":
        raise OpeningRefused(f"the existing file {existing} is not tracked at HEAD")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log_started(root: Path, commit: str) -> None:
    path = root / OPENINGS_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(f"{_now()}\t{STUDY_ID}\t{commit}\tstarted\n")


def log_completed(root: Path) -> None:
    path = root / OPENINGS_LOG
    lines = path.read_text().splitlines(keepends=True)
    for i in range(len(lines) - 1, -1, -1):
        fields = lines[i].rstrip("\n").split("\t")
        if len(fields) >= 4 and fields[1] == STUDY_ID:
            fields[3] = "completed"
            lines[i] = "\t".join(fields) + "\n"
            path.write_text("".join(lines))
            return
    raise OpeningRefused("no started line to complete")
