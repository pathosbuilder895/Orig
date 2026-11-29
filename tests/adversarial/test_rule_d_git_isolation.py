"""The git fixtures of the rule D tests never touch a repository named by a leaked GIT_DIR."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST = "tests/adversarial/test_rule_d_opening.py"
SELECT = "test_both_worktrees_share_one_copy_inside_the_common_git_dir"


def test_a_leaked_git_dir_does_not_reach_the_decoy_repository(tmp_path):
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=decoy, check=True, env=clean)
    config = decoy / ".git" / "config"
    before = config.read_bytes()
    env = dict(clean, GIT_DIR=str(decoy / ".git"), GIT_WORK_TREE=str(decoy))
    child = subprocess.run(
        [sys.executable, "-m", "pytest", TEST, "-q", "-p", "no:cacheprovider",
         "--no-cov", "-k", SELECT],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )
    assert child.returncode == 0, child.stdout + child.stderr
    assert "1 passed" in child.stdout
    assert config.read_bytes() == before
