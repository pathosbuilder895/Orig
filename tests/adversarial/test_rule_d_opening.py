import subprocess
from pathlib import Path

import pytest

from validation.adversarial import rule_d_opening as op


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


_C = {}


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
    (work / "existing.json").write_text("{}\n")
    (work / "bad.txt").write_text("not json")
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
    lines = (repo / op.OPENINGS_LOG).read_text().splitlines()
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

    def fake(existing, *, dry_run):
        calls.append(("run", dry_run))
        return {"meta": {}, "rows": [], "slice_rows": [], "cut_rows": [], "verdicts": {}}

    monkeypatch.setattr(rule_d_study, "run_rule_d", fake)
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


def test_open_refuses_when_out_exists(cli, capsys):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")
    out.write_text("old")
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert "already exists" in capsys.readouterr().err
    assert out.read_text() == "old" and log_text(repo) == "" and calls == []


def test_successful_open_logs_completed_and_writes_out(cli):
    repo, out, argv, calls = cli
    # keep out.json outside the tree check by ignoring it via the exclude file
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")
    assert rule_d_study.main([*argv, "--open"]) == 0
    assert calls == ["env", ("run", False)]
    assert out.exists()
    assert [l.split("\t")[3] for l in log_text(repo).splitlines()] == ["completed"]
    # and a second open is refused
    out.unlink()
    assert rule_d_study.main([*argv, "--open"]) != 0
    assert calls == ["env", ("run", False)]


def test_scoring_crash_leaves_started_and_no_out(cli, monkeypatch):
    repo, out, argv, calls = cli
    (repo / ".git" / "info" / "exclude").write_text("out.json\n")

    def boom(existing, *, dry_run):
        raise RuntimeError("crash")

    monkeypatch.setattr(rule_d_study, "run_rule_d", boom)
    with pytest.raises(RuntimeError):
        rule_d_study.main([*argv, "--open"])
    assert not out.exists()
    assert [l.split("\t")[3] for l in log_text(repo).splitlines()] == ["started"]
    # plain re-open blocked; reopen flag allowed and appends a second line
    assert rule_d_study.main([*argv, "--open"]) != 0
    monkeypatch.setattr(rule_d_study, "run_rule_d", lambda e, *, dry_run: {"meta": {}})
    assert rule_d_study.main([*argv, "--open", "--reopen-after-crash"]) == 0
    assert [l.split("\t")[3] for l in log_text(repo).splitlines()] == ["started", "completed"]
