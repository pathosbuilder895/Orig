import subprocess
from pathlib import Path

import pytest

from tests.adversarial._git_isolation import isolate
from validation.adversarial import rule_d_opening as op


@pytest.fixture(autouse=True)
def _isolated_git(monkeypatch):
    isolate(monkeypatch)


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


_C = {}
EXISTING_JSON = '{"meta": {}, "rows": [], "slice_rows": [], "cut_rows": []}\n'
# Existing files of the wrong shape, committed in C so only the shape check can refuse them.
BAD_SHAPES = [
    "[]\n",
    '{"rows": [], "slice_rows": [], "cut_rows": []}\n',
    '{"meta": [], "rows": [], "slice_rows": [], "cut_rows": []}\n',
    '{"meta": {}, "rows": {}, "slice_rows": [], "cut_rows": []}\n',
    '{"meta": {}, "rows": [1], "slice_rows": [], "cut_rows": []}\n',
    '{"meta": {}, "rows": [], "slice_rows": []}\n',
]


def code_c(work):
    return _C[str(work)]


@pytest.fixture
def repo(tmp_path):
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    remote.mkdir()
    work.mkdir()
    git(remote, "init", "--bare", "-b", "main")
    git(work, "init", "-b", "main")
    git(work, "config", "user.name", "t")
    git(work, "config", "user.email", "t@example.org")
    git(work, "remote", "add", "origin", str(remote))
    (work / "code.py").write_text("".join(f"x{i} = {i}\n" for i in range(30)))
    (work / "existing.json").write_text(EXISTING_JSON)
    (work / "bad.txt").write_text("not json")
    (work / "bad_shapes").mkdir()
    for i, text in enumerate(BAD_SHAPES):
        (work / "bad_shapes" / f"{i}.json").write_text(text)
    git(work, "add", ".")
    git(work, "commit", "-m", "code")
    c = git(work, "rev-parse", "HEAD")
    prereg = work / op.PREREG
    prereg.parent.mkdir(parents=True)
    prereg.write_text(f"# Prereg\n\n**Code commit:** `{c}`\n")
    git(work, "add", ".")
    git(work, "commit", "-m", "prereg")
    git(work, "push", "-u", "origin", "main")
    _C[str(work)] = c
    return work


def commit_file(work, rel, text="y\n", push=True):
    p = work / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    git(work, "add", rel)
    git(work, "commit", "-m", f"touch {rel}")
    if push:
        git(work, "push")


def refused(work, match, **kw):
    with pytest.raises(op.OpeningRefused, match=match):
        op.check_can_open(work, reopen_after_crash=kw.get("reopen", False))


def test_clean_repo_returns_c(repo):
    assert op.check_can_open(repo, reopen_after_crash=False) == code_c(repo)


def test_code_commit_parse():
    assert op.code_commit_from_prereg("a\n**Code commit:** `" + "a" * 40 + "`\n") == "a" * 40
    with pytest.raises(op.OpeningRefused):
        op.code_commit_from_prereg("no such line")


def test_refuses_a_dirty_tree(repo):
    (repo / "stray.txt").write_text("x")
    refused(repo, "not clean")
    (repo / "stray.txt").unlink()
    (repo / "code.py").write_text("x = 2\n")
    refused(repo, "code.py")


def test_dirty_openings_log_alone_does_not_refuse(repo):
    op.log_started(repo, code_c(repo))
    assert op.check_can_open(repo, reopen_after_crash=True) == code_c(repo)
    (repo / "other.txt").write_text("x")
    refused(repo, "other.txt", reopen=True)


def test_refuses_when_head_is_not_on_the_remote(repo):
    commit_file(repo, op.OPENINGS_LOG.as_posix(), "", push=False)
    refused(repo, "remote")


def test_refuses_without_the_prereg_at_head(repo):
    git(repo, "rm", op.PREREG.as_posix())
    git(repo, "commit", "-m", "rm")
    git(repo, "push")
    refused(repo, "not committed")


def test_prereg_without_code_commit_line_refused(repo):
    commit_file(repo, op.PREREG.as_posix(), "nothing\n")
    refused(repo, "Code commit")


def test_refuses_when_c_is_not_an_ancestor(repo):
    p = repo / op.PREREG
    p.write_text("**Code commit:** `" + "0" * 40 + "`\n")
    git(repo, "commit", "-am", "bad c")
    git(repo, "push")
    refused(repo, "not an ancestor")


def test_refuses_when_code_changed_after_c(repo):
    commit_file(repo, "code.py", "x = 3\n")
    refused(repo, "code.py")


def test_allows_only_prereg_and_log_after_c(repo):
    commit_file(repo, op.OPENINGS_LOG.as_posix(), "")
    p = repo / op.PREREG
    p.write_text(p.read_text() + "\nmore\n")
    git(repo, "commit", "-am", "edit prereg")
    git(repo, "push")
    assert op.check_can_open(repo, reopen_after_crash=False) == code_c(repo)
    commit_file(repo, "docs/other.md")
    refused(repo, "other.md")


def test_staged_rename_onto_the_log_names_the_source(repo):
    (repo / op.OPENINGS_LOG).parent.mkdir(parents=True, exist_ok=True)
    git(repo, "mv", "code.py", op.OPENINGS_LOG.as_posix())
    refused(repo, "code.py")


def test_committed_rename_onto_prereg_names_the_source(repo):
    text = (repo / "code.py").read_text() + f"**Code commit:** `{code_c(repo)}`\n"
    git(repo, "mv", "-f", "code.py", op.PREREG.as_posix())
    (repo / op.PREREG).write_text(text)
    git(repo, "commit", "-am", "rename onto prereg")
    git(repo, "push")
    refused(repo, "code.py")


def test_refuses_a_second_open_after_completed(repo):
    op.log_started(repo, code_c(repo))
    op.log_completed(repo)
    refused(repo, "already")
    refused(repo, "already", reopen=True)


def test_started_line_blocks_plain_open_but_allows_reopen_flag(repo):
    op.log_started(repo, code_c(repo))
    refused(repo, "never completed")
    assert op.check_can_open(repo, reopen_after_crash=True) == code_c(repo)
    op.log_started(repo, code_c(repo))
    for log in (repo / op.OPENINGS_LOG, op.shared_log_path(repo)):
        lines = log.read_text().splitlines()
        assert [l.split("\t")[3] for l in lines] == ["started", "started"]


def test_reopen_flag_refused_when_never_started(repo):
    refused(repo, "never started", reopen=True)


def test_other_study_lines_are_ignored(repo):
    log = repo / op.OPENINGS_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("t\tother-study\tabc\tcompleted\n")
    assert op.check_can_open(repo, reopen_after_crash=False) == code_c(repo)
    refused(repo, "never started", reopen=True)


def test_log_completed_rewrites_only_the_last_line(repo):
    log = repo / op.OPENINGS_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("t0\tother\tabc\tstarted\n")
    op.log_started(repo, code_c(repo))
    op.log_started(repo, code_c(repo))
    before = log.read_text().splitlines(keepends=True)
    op.log_completed(repo)
    after = log.read_text().splitlines(keepends=True)
    assert after[:-1] == before[:-1]
    assert after[-1].split("\t")[3] == "completed\n"
    assert after[-1].rsplit("\t", 1)[0] == before[-1].rsplit("\t", 1)[0]


# --- The shared copy of the log (every worktree of one clone) ----------------


@pytest.fixture
def second(repo, tmp_path):
    """A second worktree of the temp repo, checked out at the same pushed commit."""
    wt = tmp_path / "second"
    git(repo, "worktree", "add", "--detach", str(wt), "HEAD")
    return wt


def test_both_worktrees_share_one_copy_inside_the_common_git_dir(repo, second):
    shared = op.shared_log_path(repo)
    assert shared == op.shared_log_path(second)
    assert shared.parent == (repo / ".git").resolve()
    assert op.check_can_open(second, reopen_after_crash=False) == code_c(repo)


def test_logging_writes_the_tree_log_and_the_shared_copy(repo):
    op.log_started(repo, code_c(repo))
    tree, shared = repo / op.OPENINGS_LOG, op.shared_log_path(repo)
    assert tree.read_text() == shared.read_text()
    assert tree.read_text().rstrip("\n").split("\t")[1:] == [op.STUDY_ID, code_c(repo), "started"]
    op.log_completed(repo)
    assert tree.read_text() == shared.read_text()
    assert shared.read_text().rstrip("\n").split("\t")[3] == "completed"


def test_an_open_started_in_one_worktree_blocks_a_plain_open_in_another(repo, second):
    op.log_started(repo, code_c(repo))
    assert not (second / op.OPENINGS_LOG).exists()
    refused(second, "never completed")


def test_reopen_in_another_worktree_needs_a_shared_started_line(repo, second):
    refused(second, "never started", reopen=True)
    op.log_started(repo, code_c(repo))
    assert op.check_can_open(second, reopen_after_crash=True) == code_c(repo)
    op.log_completed(repo)
    refused(second, "already", reopen=True)
    refused(second, "already")


def test_the_shared_copy_alone_still_blocks(repo):
    op.log_started(repo, code_c(repo))
    (repo / op.OPENINGS_LOG).unlink()
    refused(repo, "never completed")
    # Completing still marks the shared copy, then names the copy that lost its line.
    with pytest.raises(op.OpeningRefused, match="no started line"):
        op.log_completed(repo)
    refused(repo, "already", reopen=True)


def test_either_log_reading_completed_blocks_every_open(repo):
    """The strictest reading: a completed line in either copy wins."""
    op.log_started(repo, code_c(repo))
    shared = op.shared_log_path(repo)
    shared.write_text(shared.read_text().replace("\tstarted\n", "\tcompleted\n"))
    refused(repo, "already", reopen=True)


# --- The existing run's provenance (item 8) ---------------------------------


def test_working_tree_state_reads_head_and_dirtiness(repo):
    head = git(repo, "rev-parse", "HEAD")
    assert op.working_tree_state(repo) == (head, False)
    (repo / "stray.txt").write_text("x")
    assert op.working_tree_state(repo) == (head, True)


def test_existing_provenance_accepts_c_and_its_ancestors(repo):
    c = code_c(repo)
    op.check_existing_provenance(repo, {"commit": c, "dirty": False}, c)
    first = git(repo, "rev-list", "--max-parents=0", "HEAD")
    op.check_existing_provenance(repo, {"commit": first, "dirty": False}, c)


@pytest.mark.parametrize(
    "meta, match",
    [
        ({"commit": None, "dirty": True}, "uncommitted"),
        ({"dirty": False}, "records no commit"),
        ({"commit": "0" * 40, "dirty": False}, "not the code commit"),
    ],
)
def test_existing_provenance_refusals(repo, meta, match):
    with pytest.raises(op.OpeningRefused, match=match):
        op.check_existing_provenance(repo, meta, code_c(repo))


def test_existing_provenance_refuses_a_dirty_or_unrecorded_tree(repo):
    c = code_c(repo)
    for dirty in (True, None):
        with pytest.raises(op.OpeningRefused, match="uncommitted"):
            op.check_existing_provenance(repo, {"commit": c, "dirty": dirty}, c)
    with pytest.raises(op.OpeningRefused, match="uncommitted"):
        op.check_existing_provenance(repo, {"commit": c}, c)


def test_existing_provenance_refuses_a_commit_after_c(repo):
    head = git(repo, "rev-parse", "HEAD")  # P, a descendant of C
    with pytest.raises(op.OpeningRefused, match="not the code commit"):
        op.check_existing_provenance(repo, {"commit": head, "dirty": False}, code_c(repo))


def test_existing_must_be_tracked(repo):
    op.check_existing_tracked(repo, repo / "existing.json")
    (repo / "new.json").write_text("{}")
    with pytest.raises(op.OpeningRefused, match="not tracked"):
        op.check_existing_tracked(repo, repo / "new.json")
    with pytest.raises(op.OpeningRefused, match="outside"):
        op.check_existing_tracked(repo, Path("/etc/hosts"))


# --- CLI wiring: run --open, with scoring monkeypatched ---------------------

from validation.adversarial import rule_d_study  # noqa: E402


@pytest.fixture
def cli(repo, monkeypatch):
    calls = []
    monkeypatch.setattr(rule_d_study, "_repo_root", lambda: repo)
    monkeypatch.setattr(rule_d_study, "_prepare_environment", lambda: calls.append("env"))

    def fake_prepare(existing, *, code_commit=None, root=None):
        calls.append(("prepare", code_commit))
        return "prepared"

    def fake_score(prep, *, dry_run):
        assert prep == "prepared"
        calls.append(("score", dry_run))
        return {"meta": {}, "rows": [], "slice_rows": [], "cut_rows": [], "verdicts": {}}

    monkeypatch.setattr(rule_d_study, "prepare", fake_prepare)
    monkeypatch.setattr(rule_d_study, "score", fake_score)
    # the existing file must be tracked at HEAD
    out = repo / "out.json"
    argv = ["run", "--existing", str(repo / "existing.json"), "--out", str(out)]
    return repo, out, argv, calls


def log_text(repo):
    p = repo / op.OPENINGS_LOG
    return p.read_text() if p.exists() else ""


def test_refused_open_writes_neither_log_nor_out(cli, capsys):
    repo, out, argv, calls = cli
    (repo / "stray.txt").write_text("x")
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert log_text(repo) == "" and not out.exists() and calls == []
    assert "not clean" in capsys.readouterr().err


def test_open_refuses_an_untracked_existing_file(cli, capsys):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("untracked.json\nout.json\n")
    (repo / "untracked.json").write_text("{}")
    argv[2] = str(repo / "untracked.json")
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert "not tracked" in capsys.readouterr().err
    assert log_text(repo) == "" and calls == []


def test_open_refuses_a_directory_as_existing(cli, capsys):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")
    (repo / "docs" / "research").mkdir(parents=True, exist_ok=True)
    argv[2] = str(repo / "docs" / "research")
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert log_text(repo) == "" and calls == [] and not out.exists()


def test_open_refuses_a_non_json_existing_file(cli, capsys):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")
    argv[2] = str(repo / "bad.txt")
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert "JSON" in capsys.readouterr().err
    assert log_text(repo) == "" and calls == [] and not out.exists()


@pytest.mark.parametrize("index", range(len(BAD_SHAPES)))
def test_open_refuses_an_existing_file_of_the_wrong_shape(cli, capsys, index):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")
    argv[2] = str(repo / "bad_shapes" / f"{index}.json")
    assert rule_d_study.main([*argv, "--open"]) == 2
    err = capsys.readouterr().err
    assert "existing report" in err and "nothing was logged" in err
    assert log_text(repo) == "" and calls == [] and not out.exists()


def test_a_failing_prepare_is_a_refusal_and_logs_nothing(cli, capsys, monkeypatch):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")

    for exc in (ValueError("corpus_fingerprint differs"), AttributeError("no get"), KeyError("k")):
        def bad_prepare(existing, *, code_commit=None, root=None, exc=exc):
            calls.append("prepare")
            raise exc

        monkeypatch.setattr(rule_d_study, "prepare", bad_prepare)
        calls.clear()
        assert rule_d_study.main([*argv, "--open"]) == 2
        err = capsys.readouterr().err
        assert "refused" in err and "nothing was logged" in err
        assert calls == ["env", "prepare"]
        assert log_text(repo) == "" and not out.exists()
        assert not op.shared_log_path(repo).exists()


def test_a_failing_environment_is_a_refusal_and_logs_nothing(cli, capsys, monkeypatch):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")

    def bad_env():
        raise RuntimeError("the measurement is fs2, not v1")

    monkeypatch.setattr(rule_d_study, "_prepare_environment", bad_env)
    assert rule_d_study.main([*argv, "--open"]) == 2
    assert "fs2" in capsys.readouterr().err
    assert log_text(repo) == "" and calls == [] and not out.exists()


def test_open_hands_the_code_commit_to_prepare(cli):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")
    assert rule_d_study.main([*argv, "--open"]) == 0
    assert ("prepare", code_c(repo)) in calls


def test_open_refuses_when_out_exists(cli, capsys):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")
    out.write_text("old")
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert "already exists" in capsys.readouterr().err
    assert out.read_text() == "old" and log_text(repo) == "" and calls == []


def test_open_refuses_when_a_json_gz_out_exists(cli, capsys):
    """R23 applies to the given path as is (ruling R30)."""
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json.gz\n")
    gz = repo / "out.json.gz"
    gz.write_bytes(b"old")
    argv[-1] = str(gz)
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert "already exists" in capsys.readouterr().err
    assert gz.read_bytes() == b"old" and log_text(repo) == "" and calls == []


def test_successful_open_logs_completed_and_writes_out(cli):
    repo, out, argv, calls = cli
    # keep out.json outside the tree check by ignoring it via the exclude file
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")
    assert rule_d_study.main([*argv, "--open"]) == 0
    assert calls == ["env", ("prepare", code_c(repo)), ("score", False)]
    assert out.exists()
    assert [l.split("\t")[3] for l in log_text(repo).splitlines()] == ["completed"]
    assert op.shared_log_path(repo).read_text() == log_text(repo)
    # and a second open is refused
    out.unlink()
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert calls == ["env", ("prepare", code_c(repo)), ("score", False)]


def test_scoring_crash_leaves_started_and_no_out(cli, monkeypatch):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")

    def boom(prep, *, dry_run):
        raise RuntimeError("crash")

    monkeypatch.setattr(rule_d_study, "score", boom)
    with pytest.raises(RuntimeError):
        rule_d_study.main([*argv, "--open"])
    assert not out.exists()
    assert [l.split("\t")[3] for l in log_text(repo).splitlines()] == ["started"]
    # plain re-open blocked; reopen flag allowed and appends a second line
    assert rule_d_study.main([*argv, "--open"]) != 0
    monkeypatch.setattr(rule_d_study, "score", lambda p, *, dry_run: {"meta": {}})
    assert rule_d_study.main([*argv, "--open", "--reopen-after-crash"]) == 0
    assert [l.split("\t")[3] for l in log_text(repo).splitlines()] == ["started", "completed"]
