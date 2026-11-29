"""The single opening of the rule D adversarial study (design section 7.4).

The study's outcomes may be computed and written exactly once, after its
pre-registration is committed and pushed. `check_can_open` enforces that
before anything is logged or scored; `log_started` / `log_completed` keep the
append-only openings log that makes a second opening visible.

The log is kept twice: in the working tree (`OPENINGS_LOG`, committed with
the results) and in the clone's common git directory (`shared_log_path`),
which every worktree of the clone shares, so a second worktree or a detached
checkout sees an opening before its log line is committed. `check_can_open`
reads both and takes the strictest reading: the study counts as started, or
completed, if either copy says so. A fresh clone shares neither and sees only
the committed log.
"""

from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

STUDY_ID = "rule-d-adversarial-2026-11"
OPENINGS_LOG = Path("validation/adversarial/RULE_D_OPENINGS.tsv")
SHARED_LOG_NAME = "rule_d_openings.tsv"
PREREG = Path("docs/research/2026-11-27-rule-d-adversarial-preregistration.md")

_CODE_COMMIT = re.compile(r"^\*\*Code commit:\*\* `([0-9a-f]{40})`\s*$", re.MULTILINE)
_SHA = re.compile(r"^[0-9a-f]{40}$")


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


def shared_log_path(root: Path) -> Path:
    """The copy of the openings log inside the clone's common git directory
    (`git rev-parse --git-common-dir`), the same file from every worktree."""
    out = _git(root, "rev-parse", "--git-common-dir")
    if out.returncode != 0 or not out.stdout.strip():
        raise OpeningRefused("cannot find the repository's common git directory")
    common = Path(out.stdout.strip())
    if not common.is_absolute():
        common = root / common
    return common.resolve() / SHARED_LOG_NAME


def _log_paths(root: Path) -> tuple[Path, Path]:
    return root / OPENINGS_LOG, shared_log_path(root)


def _study_lines(path: Path) -> list[list[str]]:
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
    logs = [_study_lines(path) for path in _log_paths(root)]
    if any(r[3] == "completed" for lines in logs for r in lines):
        raise OpeningRefused("the study was already opened and completed")
    started = any(lines and lines[-1][3] == "started" for lines in logs)
    if reopen_after_crash:
        if not started:
            raise OpeningRefused("--reopen-after-crash given but the study was never started")
    elif started:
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


def working_tree_state(root: Path) -> tuple[str | None, bool | None]:
    """(HEAD, whether `git status --porcelain` lists anything), or None for what git
    could not tell. Uses --no-optional-locks so it never rewrites the index."""
    head = _git(root, "rev-parse", "HEAD")
    status = _git(root, "--no-optional-locks", "status", "--porcelain")
    commit = head.stdout.strip() if head.returncode == 0 and head.stdout.strip() else None
    dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
    return commit, dirty


def check_existing_provenance(root: Path, meta: dict, code_commit: str) -> None:
    """Item 8: the existing scorer's run must come from a clean tree at the code
    commit C or an ancestor of it."""
    if meta.get("dirty") is not False:
        raise OpeningRefused(
            "the existing run was not recorded as made from a clean tree (uncommitted "
            f"changes possible; dirty={meta.get('dirty')!r})"
        )
    commit = meta.get("commit")
    if not isinstance(commit, str) or not _SHA.match(commit):
        raise OpeningRefused(f"the existing run records no commit ({commit!r})")
    anc = _git(root, "merge-base", "--is-ancestor", commit, code_commit)
    if anc.returncode != 0:
        raise OpeningRefused(
            f"the existing run's commit {commit} is not the code commit {code_commit} "
            "or an ancestor of it"
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log_started(root: Path, commit: str) -> None:
    """Append one `started` line, identical in the tree log and the shared copy."""
    line = f"{_now()}\t{STUDY_ID}\t{commit}\tstarted\n"
    for path in _log_paths(root):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(line)


def _complete(path: Path) -> bool:
    lines = path.read_text().splitlines(keepends=True) if path.exists() else []
    for i in range(len(lines) - 1, -1, -1):
        fields = lines[i].rstrip("\n").split("\t")
        if len(fields) >= 4 and fields[1] == STUDY_ID:
            fields[3] = "completed"
            lines[i] = "\t".join(fields) + "\n"
            path.write_text("".join(lines))
            return True
    return False


def log_completed(root: Path) -> None:
    """Mark this study's last line `completed` in both copies."""
    missing = [str(path) for path in _log_paths(root) if not _complete(path)]
    if missing:
        raise OpeningRefused(f"no started line to complete in {', '.join(missing)}")
