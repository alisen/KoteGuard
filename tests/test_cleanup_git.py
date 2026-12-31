"""Real Git repositories exercise the public cleanup CLI, including error paths."""

import sys

import git
import pytest
from typer.testing import CliRunner

from koteguard.cli import app
from koteguard.models import GlobalConfig
from koteguard.worktree import WorktreeEngine, load_session, save_session


@pytest.fixture
def session(tmp_path, monkeypatch):
    from koteguard import config, validation, worktree

    root = tmp_path / "project"
    root.mkdir()
    repo = git.Repo.init(root, initial_branch="main")
    with repo.config_writer() as writer:
        writer.set_value("user", "name", "Test")
        writer.set_value("user", "email", "test@example.invalid")
    (root / "file.txt").write_text("base\n")
    (root / ".gitignore").write_text("ignored.txt\n.kote/\n")
    repo.index.add(["file.txt", ".gitignore"])
    repo.index.commit("Initial")
    sessions = tmp_path / "sessions"
    monkeypatch.setattr(worktree, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(config, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(validation, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(worktree, "append_session_audit", lambda *_: None)
    monkeypatch.setattr(
        worktree, "load_global_config", lambda: GlobalConfig(worktrees_dir=tmp_path / "worktrees")
    )
    monkeypatch.chdir(root)
    meta = WorktreeEngine(root).create_worktree("feature", session_id="test")
    wt = git.Repo(meta.worktree_path)
    return repo, meta, wt


def run(*args):
    return CliRunner().invoke(app, ["cleanup", *args])


def commit_change(wt, value="agent"):
    p = wt.working_tree_dir
    from pathlib import Path

    (Path(p) / "file.txt").write_text(value + "\n")
    wt.index.add(["file.txt"])
    wt.index.commit(value)
    # The simulated agent must stop its Git processes before cleanup, just like
    # a real agent. Windows cannot remove a directory held open by cat-file.
    wt.close()


def test_merge_success_and_remove(session):
    repo, meta, wt = session
    commit_change(wt)
    result = run("test", "--accept", "--force")
    assert result.exit_code == 0, result.output
    assert (meta.project_root / "file.txt").read_text() == "agent\n"
    assert not meta.worktree_path.exists()
    assert meta.branch_name not in repo.heads
    assert load_session("test").status == "completed"


@pytest.mark.parametrize("filename", ["local.txt", "ignored.txt", "file.txt"])
def test_accept_refuses_uncommitted_even_when_forced(session, filename):
    repo, meta, wt = session
    (meta.worktree_path / filename).write_text("valuable")
    initial = repo.head.commit.hexsha
    result = run("test", "--accept", "--force")
    assert result.exit_code == 1, result.output
    assert (meta.worktree_path / filename).read_text() == "valuable"
    assert meta.branch_name in repo.heads
    assert repo.head.commit.hexsha == initial
    assert load_session("test").status == "active"


def test_merge_conflict_keeps_branch_and_restores_target(session):
    repo, meta, wt = session
    commit_change(wt)
    commit_change(repo, "user")
    initial = repo.head.commit.hexsha
    result = run("test", "--accept", "--force")
    assert result.exit_code == 1, result.output
    assert "Merge failed" in result.output
    assert repo.head.commit.hexsha == initial
    assert (meta.project_root / "file.txt").read_text() == "user\n"
    assert (meta.worktree_path / "file.txt").read_text() == "agent\n"
    assert meta.branch_name in repo.heads
    assert load_session("test").status == "active"


def test_wrong_branch(session):
    repo, meta, wt = session
    repo.git.switch("-c", "other")
    result = run("test", "--accept", "--force")
    assert result.exit_code == 1
    assert "original base branch" in result.output
    assert meta.worktree_path.exists()


def test_wrong_project(session, tmp_path, monkeypatch):
    repo, meta, wt = session
    other = tmp_path / "other"
    other.mkdir()
    git.Repo.init(other, initial_branch="main")
    monkeypatch.chdir(other)
    result = run("test", "--discard")
    assert result.exit_code == 1
    assert meta.worktree_path.exists()
    assert run("--discard").exit_code == 0
    assert meta.worktree_path.exists()


def test_explicit_discard(session):
    repo, meta, wt = session
    (meta.worktree_path / "local.txt").write_text("discard me")
    result = run("--discard")
    assert result.exit_code == 0, result.output
    assert not meta.worktree_path.exists()
    assert meta.branch_name not in repo.heads
    assert load_session("test").status == "discarded"


def test_failed_validation_nonzero(session):
    repo, meta, wt = session
    result = run("test", "--accept")
    assert result.exit_code == 1
    assert meta.worktree_path.exists()


def test_generated_files_archived(session):
    repo, meta, wt = session
    meta.generated_files = ["PLAN.md"]
    save_session(meta)
    (meta.worktree_path / "PLAN.md").write_text("temporary planning content")
    result = run("test", "--accept", "--force")
    assert result.exit_code == 0, result.output
    paths = list((meta.project_root / ".kote" / "history").glob("*/generated/PLAN.md"))
    assert len(paths) == 1
    assert paths[0].read_text() == "temporary planning content"
    assert not (meta.project_root / "PLAN.md").exists()


def test_legacy_session_refused(session):
    repo, meta, wt = session
    meta.base_branch = None
    save_session(meta)
    assert run("test", "--accept", "--force").exit_code == 1
    assert meta.worktree_path.exists()


def test_committed_stub_refused(session):
    repo, meta, wt = session
    meta.generated_files = ["signing.jks"]
    save_session(meta)
    (meta.worktree_path / "signing.jks").write_text("# KoteGuard STUB")
    wt.index.add(["signing.jks"])
    wt.index.commit("accidental stub commit")
    result = run("test", "--accept", "--force")
    assert result.exit_code == 1, result.output
    assert "placeholder" in result.output
    assert meta.worktree_path.exists()
    assert not (meta.project_root / "signing.jks").exists()


def test_dirty_project_refused(session):
    repo, meta, wt = session
    (meta.project_root / "file.txt").write_text("local edits")
    result = run("test", "--accept", "--force")
    assert result.exit_code == 1
    assert (meta.project_root / "file.txt").read_text() == "local edits"
    assert meta.worktree_path.exists()


def test_mutually_exclusive_options(session):
    repo, meta, wt = session
    assert run("test", "--accept", "--discard").exit_code == 1
    assert meta.worktree_path.exists()


def test_invalid_session_id(session):
    repo, meta, wt = session
    assert run("../test", "--discard").exit_code == 1
    assert meta.worktree_path.exists()


def test_prep_commit_and_cleanup_real_git(session, monkeypatch):
    from unittest.mock import MagicMock

    from koteguard import launcher, worktree

    repo, meta, wt = session
    (meta.project_root / "AGENTS.md").write_text("existing agent instructions")
    repo.index.add(["AGENTS.md"])
    repo.index.commit("Project instructions")
    original_ignore = (meta.project_root / ".gitignore").read_text()
    (meta.project_root / ".env").write_text("PRIVATE_VALUE=not-a-real-secret")
    responses = iter(["feature", "update file", "edit file", "tests pass", "1 hour", ""])
    monkeypatch.setattr("questionary.text", lambda *a, **k: MagicMock(ask=lambda: next(responses)))
    monkeypatch.setattr("builtins.input", lambda *a: "YES")
    monkeypatch.setattr(launcher.IDELauncher, "launch_ide", lambda *a: False)
    result = CliRunner().invoke(app, ["prep", "--agent-mode", "none"])
    assert result.exit_code == 0, (result.output, result.exception)
    prepared = worktree.list_sessions()[-1]
    assert prepared.session_id != meta.session_id
    assert "PLAN.md" in prepared.generated_files
    assert ".env" in prepared.generated_files
    assert "AGENTS.md" not in prepared.generated_files
    assert (prepared.worktree_path / "AGENTS.md").read_text() == "existing agent instructions"
    assert (meta.project_root / ".gitignore").read_text() == original_ignore
    prepared_wt = git.Repo(prepared.worktree_path)
    assert "PRIVATE_VALUE" not in (prepared.worktree_path / ".env").read_text()
    commit_change(prepared_wt)
    result = run(prepared.session_id, "--accept", "--force")
    assert result.exit_code == 0, (result.output, result.exception)
    assert (meta.project_root / ".env").read_text() == "PRIVATE_VALUE=not-a-real-secret"
    assert (meta.project_root / "file.txt").read_text() == "agent\n"
    assert not (meta.project_root / "PLAN.md").exists()


def test_merge_refuses_overwriting_ignored_destination(session):
    repo, meta, wt = session
    original = meta.project_root / "ignored.txt"
    original.write_text("local file")
    (meta.worktree_path / "ignored.txt").write_text("agent replacement")
    wt.git.add("-f", "ignored.txt")
    wt.index.commit("Force add ignored path")
    initial = repo.head.commit.hexsha
    result = run("test", "--accept", "--force")
    assert result.exit_code == 1, result.output
    assert original.read_text() == "local file"
    assert repo.head.commit.hexsha == initial
    assert meta.branch_name in repo.heads
    assert meta.worktree_path.exists()
    assert load_session("test").status == "active"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows directory lock")
def test_windows_live_agent_lock_does_not_report_success(session):
    import subprocess

    repo, meta, wt = session
    commit_change(wt)
    process = subprocess.Popen(
        [sys.executable, "-c", "print('ready', flush=True); input()"],
        cwd=meta.worktree_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        result = run("test", "--accept", "--force")
        assert result.exit_code == 1, result.output
        assert "Merge succeeded, but Git cleanup failed" in result.output
        assert load_session("test").status == "active"
        assert meta.branch_name in repo.heads
        assert (meta.project_root / "file.txt").read_text() == "agent\n"
        assert list((meta.project_root / ".kote" / "history").glob("*/changes.diff"))
    finally:
        process.communicate("\n", timeout=10)
    # Git can unregister the worktree even if directory removal fails. The
    # committed branch is still recoverable, without force or recursive delete.
    if not (meta.worktree_path / ".git").exists():
        repo.git.worktree("add", str(meta.worktree_path), meta.branch_name)
    result = run("test", "--accept", "--force")
    assert result.exit_code == 0, result.output
    assert load_session("test").status == "completed"


def test_committed_generated_plan_refused(session):
    repo, meta, wt = session
    meta.generated_files = ["PLAN.md"]
    save_session(meta)
    (meta.worktree_path / "PLAN.md").write_text("private planning context")
    wt.index.add(["PLAN.md"])
    wt.index.commit("accidental plan commit")
    result = run("test", "--accept", "--force")
    assert result.exit_code == 1, result.output
    assert "session-only guidance" in result.output
    assert meta.worktree_path.exists()
    assert not (meta.project_root / "PLAN.md").exists()
