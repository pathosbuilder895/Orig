"""Keep the git fixtures of the rule D tests off any repository but their own.

In a linked worktree git exports an absolute GIT_DIR to pre-push hooks, and that
reaches pytest. Every git command, in a fixture or in the production helpers these
tests exercise, would then run on the real repository. `isolate(monkeypatch)` removes
every repository-local variable and the user's global and system config.
"""
import subprocess

_FALLBACK = [
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT", "GIT_OBJECT_DIRECTORY", "GIT_DIR", "GIT_WORK_TREE",
    "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE", "GIT_INDEX_FILE",
    "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_PREFIX",
    "GIT_SHALLOW_FILE", "GIT_COMMON_DIR",
]


def _local_env_vars():
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--local-env-vars"],
            capture_output=True, text=True, check=True,
        ).stdout.split()
    except (OSError, subprocess.SubprocessError):
        out = []
    return sorted(set(out) | set(_FALLBACK))


LOCAL_ENV_VARS = _local_env_vars()


def isolate(monkeypatch):
    for name in LOCAL_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    # GIT_CONFIG_COUNT is removed above; the numbered KEY/VALUE pairs go with it.
    for i in range(16):
        monkeypatch.delenv(f"GIT_CONFIG_KEY_{i}", raising=False)
        monkeypatch.delenv(f"GIT_CONFIG_VALUE_{i}", raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
