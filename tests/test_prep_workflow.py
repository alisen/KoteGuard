"""Public CLI regression tests with real temporary Git repositories."""

from pathlib import Path
from unittest.mock import MagicMock

import git
import pytest
from typer.testing import CliRunner

from koteguard import config, launcher, validation, worktree
from koteguard.cli import app
from koteguard.models import GlobalConfig, IDEChoice, ProjectLocalConfig


@pytest.fixture
def project(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for name, value in {
        "KOTE_HOME": home,
        "GLOBAL_CONFIG_PATH": home / "config.toml",
        "TEMPLATES_DIR": home / "templates",
        "SESSIONS_DIR": home / "sessions",
        "WORKTREES_DIR": home / "worktrees",
        "AUDIT_LOG_PATH": home / "audit.jsonl",
        "ANDROID_SKILLS_CACHE_DIR": home / "android-skills",
    }.items():
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(worktree, "SESSIONS_DIR", home / "sessions")
    monkeypatch.setattr(validation, "SESSIONS_DIR", home / "sessions")
    root = tmp_path / "repo"
    root.mkdir()
    with git.Repo.init(root, initial_branch="main") as repo:
        with repo.config_writer() as writer:
            writer.set_value("user", "name", "Test")
            writer.set_value("user", "email", "test@example.invalid")
        (root / "build.gradle.kts").write_text("androidx.navigation")
        (root / "source.kt").write_text("initial")
        (root / "AGENTS.md").write_text("existing agent guidance")
        (root / "App.xcodeproj").mkdir()
        (root / "App.xcodeproj/project.pbxproj").write_text("project")
        (root / "App.swift").write_text("import SwiftUI\nstruct Test: View {}")
        repo.index.add(
            [
                "build.gradle.kts",
                "source.kt",
                "AGENTS.md",
                "App.xcodeproj/project.pbxproj",
                "App.swift",
            ]
        )
        repo.index.commit("Initial")
    monkeypatch.chdir(root)
    return root, home


def wizard(monkeypatch, *, confirmation="YES", choices=None):
    responses = iter(["update source", "update source", "edit source", "tests pass", "1h", ""])
    monkeypatch.setattr("questionary.text", lambda *a, **k: MagicMock(ask=lambda: next(responses)))
    monkeypatch.setattr("builtins.input", lambda *a: confirmation)
    monkeypatch.setattr(
        "questionary.checkbox",
        lambda *a, **k: MagicMock(ask=lambda: choices if choices is not None else ["navigation3"]),
    )


@pytest.mark.parametrize("confirmation,extra", [("YES", ["--dry-run"]), ("NO", [])])
def test_preapproval_prep_leaves_project_and_global_config_unchanged(
    project, monkeypatch, confirmation, extra
):
    root, home = project
    before_exclude = (root / ".git/info/exclude").read_bytes()
    # Existing workspace must also survive --reconfigure until YES.
    (root / ".kote").mkdir()
    workspace = root / ".kote/WORKSPACE.md"
    workspace.write_text("existing workspace", encoding="utf-8")
    wizard(monkeypatch, confirmation=confirmation)
    result = CliRunner().invoke(
        app, ["prep", "--agent-mode", "none", "--reconfigure", "--android-first", *extra]
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert workspace.read_text(encoding="utf-8") == "existing workspace"
    assert (root / ".git/info/exclude").read_bytes() == before_exclude
    assert not home.exists()


def test_unknown_selected_skill_fails_before_writes(project, monkeypatch):
    root, home = project
    wizard(monkeypatch, choices=["nonexistent-guide"])
    result = CliRunner().invoke(app, ["prep", "--agent-mode", "none", "--android-first"])
    assert result.exit_code == 1
    assert "Unknown Android skills" in result.output
    assert not home.exists()
    assert not (root / ".kote").exists()


def test_mixed_project_guides_saved_and_archived(project, monkeypatch):
    root, home = project
    config.save_global_config(GlobalConfig(worktrees_dir=home / "worktrees", auto_open_ide=True))
    cache = home / "android-skills"
    cache.mkdir()
    # Previous releases used the upstream leaf name instead of the bundled alias.
    (cache / "navigation-3.skill.md").write_text("# Cached navigation guide", encoding="utf-8")
    from koteguard.project_scanner import ProjectScanner

    monkeypatch.setattr(ProjectScanner, "_detect_android_cli", lambda self: True)
    wizard(monkeypatch, choices=["navigation3", "agp9"])
    launch = MagicMock(return_value=True)
    monkeypatch.setattr(launcher.IDELauncher, "launch_ide", launch)
    result = CliRunner().invoke(
        app, ["prep", "--agent-mode", "none", "--android-first", "--ide", "ios"]
    )
    assert result.exit_code == 0, (result.output, result.exception)
    launch.assert_not_called()
    meta = worktree.list_sessions()[-1]
    assert set(meta.skills_loaded) == {"navigation3", "agp9", "swiftui-patterns"}
    assert meta.android_cli_available is True
    assert meta.ide == "ios"
    prefix = f".kote/session-skills/{meta.session_id}"
    navigation = f"{prefix}/android/navigation3.skill.md"
    agp = f"{prefix}/android/agp9.skill.md"
    swift = f"{prefix}/ios/swiftui-patterns.skill.md"
    assert {navigation, agp, swift, f"{prefix}/android/LICENSE.txt"} <= set(meta.generated_files)
    assert (meta.worktree_path / navigation).read_text() == "# Cached navigation guide"
    assert (meta.worktree_path / agp).is_file()
    assert (meta.worktree_path / swift).is_file()
    assert (meta.worktree_path / "AGENTS.md").read_text() == "existing agent guidance"
    instructions = (meta.worktree_path / ".github/copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    assert navigation in instructions and swift in instructions
    assert navigation in result.output.replace("\n", "")
    plan_path = meta.worktree_path / "PLAN.md"
    plan_path.write_text(
        plan_path.read_text(encoding="utf-8").replace("done: false", "done: true"), encoding="utf-8"
    )
    with git.Repo(meta.worktree_path) as repo:
        (meta.worktree_path / "source.kt").write_text("updated")
        repo.index.add(["source.kt"])
        repo.index.commit("update source")
    result = CliRunner().invoke(app, ["cleanup", meta.session_id, "--accept"])
    assert result.exit_code == 0, (result.output, result.exception)
    assert (root / "source.kt").read_text() == "updated"
    assert not (root / navigation).exists()
    assert list((root / ".kote/history").glob(f"*/generated/{navigation}"))
    initial = next((root / ".kote/history").glob("*/initial-plan.md"))
    assert "done: false" in initial.read_text(encoding="utf-8")
    assert not meta.worktree_path.exists()


def test_guides_cannot_be_merged_even_with_force(project, monkeypatch):
    root, home = project
    config.save_global_config(GlobalConfig(worktrees_dir=home / "worktrees"))
    wizard(monkeypatch)
    result = CliRunner().invoke(app, ["prep", "--agent-mode", "none", "--android-first"])
    assert result.exit_code == 0, (result.output, result.exception)
    meta = worktree.list_sessions()[-1]
    skill = next(path for path in meta.generated_files if path.endswith("navigation3.skill.md"))
    with git.Repo(meta.worktree_path) as repo:
        repo.git.add("-f", skill)
        repo.index.commit("Accidentally committed guide")
    result = CliRunner().invoke(app, ["cleanup", meta.session_id, "--accept", "--force"])
    assert result.exit_code == 1
    assert "Committed KoteGuard" in result.output
    assert (meta.worktree_path / skill).is_file()
    assert not (root / skill).exists()


def test_prep_respects_ide_precedence_and_no_auto_open(project, monkeypatch):
    root, home = project
    config.save_global_config(
        GlobalConfig(
            worktrees_dir=home / "worktrees", default_ide=IDEChoice.XCODE, auto_open_ide=False
        )
    )
    config.save_project_config(root, ProjectLocalConfig(default_ide=IDEChoice.ANDROID_STUDIO))
    launch = MagicMock(return_value=True)
    monkeypatch.setattr(launcher.IDELauncher, "launch_ide", launch)
    wizard(monkeypatch)
    result = CliRunner().invoke(app, ["prep", "--agent-mode", "copilot-plugin"])
    assert result.exit_code == 0, (result.output, result.exception)
    assert worktree.list_sessions()[-1].ide == "android"
    launch.assert_not_called()
    assert config.resolve_ide(root, "ios") == IDEChoice.XCODE
    config.save_project_config(root, ProjectLocalConfig())
    assert config.resolve_ide(root) == IDEChoice.XCODE


def test_explicit_launch_rejects_retired_or_missing_session(project, monkeypatch):
    root, home = project
    config.save_global_config(GlobalConfig(worktrees_dir=home / "worktrees"))
    wizard(monkeypatch)
    result = CliRunner().invoke(app, ["prep", "--agent-mode", "none"])
    assert result.exit_code == 0, (result.output, result.exception)
    meta = worktree.list_sessions()[-1]
    meta.status = "completed"
    worktree.save_session(meta)
    launch = MagicMock(return_value=True)
    monkeypatch.setattr(launcher.IDELauncher, "open_terminal", launch)
    monkeypatch.setattr(launcher.IDELauncher, "launch_ide", launch)
    for command in ("cli", "ide"):
        assert CliRunner().invoke(app, [command, meta.session_id]).exit_code == 1
    launch.assert_not_called()


def test_terminal_launch_failure_nonzero(project, monkeypatch):
    root, home = project
    config.save_global_config(GlobalConfig(worktrees_dir=home / "worktrees", auto_open_ide=False))
    wizard(monkeypatch)
    result = CliRunner().invoke(app, ["prep", "--agent-mode", "copilot-cli"])
    assert result.exit_code == 0, (result.output, result.exception)
    meta = worktree.list_sessions()[-1]
    monkeypatch.setattr(launcher.IDELauncher, "open_terminal", lambda self: False)
    result = CliRunner().invoke(app, ["cli", meta.session_id])
    assert result.exit_code == 1
    assert "Terminal could not be opened" in result.output


@pytest.mark.parametrize("name", ["PLAN.md", "TASK.md", ".kote/local.toml", ".kote/WORKSPACE.md"])
def test_prep_refuses_reserved_tracked_paths_missing_from_worktree(project, monkeypatch, name):
    root, home = project
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("original tracked content", encoding="utf-8")
    with git.Repo(root) as repo:
        repo.index.add([name])
        repo.index.commit("Existing tracked reserved path")
    path.unlink()
    wizard(monkeypatch)
    result = CliRunner().invoke(app, ["prep", "--agent-mode", "none"])
    assert result.exit_code == 1, (result.output, result.exception)
    assert "must be preserved" in result.output
    assert not path.exists()
    assert not home.exists()


def test_prep_bare_repository_is_rejected(tmp_path):
    root = tmp_path / "bare"
    with git.Repo.init(root, bare=True):
        result = CliRunner().invoke(app, ["prep", "--project", str(root), "--agent-mode", "none"])
    assert result.exit_code == 1
    assert "bare Git repository" in result.output


def test_prep_without_commit_leaves_project_unchanged(project, monkeypatch):
    _, home = project
    root = home.parent / "empty-repo"
    root.mkdir()
    with git.Repo.init(root):
        wizard(monkeypatch)
        result = CliRunner().invoke(app, ["prep", "--project", str(root), "--agent-mode", "none"])
    assert result.exit_code == 1
    assert "initial commit" in result.output
    assert not (root / ".kote").exists()
    assert not home.exists()
