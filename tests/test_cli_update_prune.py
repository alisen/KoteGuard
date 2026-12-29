"""Regression tests for failure-safe skill updates and session pruning."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from koteguard.android_skills import NAME_MAP
from koteguard.cli import app
from koteguard.models import SessionMeta

runner = CliRunner()
API = "https://api.github.com/repos/android/skills/contents"
RAW = "https://raw.githubusercontent.com/android/skills/main/"


def _response(content: object) -> BytesIO:
    if isinstance(content, str):
        return BytesIO(content.encode("utf-8"))
    return BytesIO(json.dumps(content).encode("utf-8"))


def _upstream(*leaves: str, fail_path: str | None = None):
    """Simulate a skill repo with each requested leaf directly under root."""

    def urlopen(req, timeout=None):
        url = req.full_url
        if fail_path is not None and url.endswith(fail_path):
            raise OSError("simulated fetch failure")
        if url == API:
            return _response([{"name": name, "type": "dir", "path": name} for name in leaves])
        if url.startswith(f"{API}/"):
            leaf = url.removeprefix(f"{API}/")
            return _response(
                [
                    {
                        "name": "SKILL.md",
                        "type": "file",
                        "download_url": f"{RAW}{leaf}/SKILL.md",
                    }
                ]
            )
        if url.startswith(RAW):
            return _response(f"# Downloaded {url.removeprefix(RAW)}\\n")
        raise AssertionError(f"Unexpected URL: {url}")

    return urlopen


def _update(cache: Path, urlopen, *extra: str):
    with (
        patch("koteguard.config.ANDROID_SKILLS_CACHE_DIR", cache),
        patch("urllib.request.urlopen", side_effect=urlopen),
    ):
        return runner.invoke(app, ["android", "update", *extra])


def test_skill_aliases_match_nightly():
    script = Path(__file__).resolve().parents[1] / ".github/scripts/sync_android_skills.py"
    nightly = runpy.run_path(str(script))
    assert NAME_MAP == nightly["NAME_MAP"]


def test_update_uses_bundled_names(tmp_path):
    cache = tmp_path / "cache"
    result = _update(cache, _upstream(*NAME_MAP))
    assert result.exit_code == 0, result.output
    assert {path.name for path in cache.iterdir()} == {
        f"{name}.skill.md" for name in NAME_MAP.values()
    }


@pytest.mark.parametrize("fail_path", ["/z-last", "/z-last/SKILL.md"])
def test_failed_update_does_not_change_cache(tmp_path, fail_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    old = cache / "a-first.skill.md"
    old.write_text("original", encoding="utf-8")
    unknown = cache / "unrelated.txt"
    unknown.write_text("preserve", encoding="utf-8")
    original = {p.name: p.read_bytes() for p in cache.iterdir()}
    result = _update(cache, _upstream("a-first", "z-last", fail_path=fail_path), "--force")
    assert result.exit_code == 1, result.output
    assert "cache unchanged" in result.output
    assert {p.name: p.read_bytes() for p in cache.iterdir()} == original


def test_fetch_failure_does_not_create_cache(tmp_path):
    cache = tmp_path / "cache"
    result = _update(cache, _upstream("first", "last", fail_path="/last/SKILL.md"))
    assert result.exit_code == 1
    assert not cache.exists()


def test_alias_collision_aborts_before_writing(tmp_path):
    cache = tmp_path / "cache"
    result = _update(cache, _upstream("navigation3", "navigation-3"))
    assert result.exit_code == 1
    assert "Duplicate skill name" in result.output
    assert not cache.exists()


def _session(root: Path, folder: str, session_id: str | None = None, **overrides) -> Path:
    directory = root / folder
    directory.mkdir(parents=True, exist_ok=True)
    metadata = SessionMeta(
        session_id=session_id if session_id is not None else folder,
        project_slug="test",
        project_root=root,
        worktree_path=root / "worktree",
        branch_name="kote/test",
        status=overrides.pop("status", "completed"),
        created_at=datetime.now(tz=UTC) - timedelta(days=40),
        **overrides,
    )
    (directory / "meta.json").write_text(metadata.model_dump_json(), encoding="utf-8")
    return directory


def _prune(root: Path, *extra: str):
    with patch("koteguard.worktree.SESSIONS_DIR", root):
        return runner.invoke(app, ["sessions", "prune", *extra])


def test_prune_rejects_mismatched_metadata_id(tmp_path):
    root = tmp_path / "sessions"
    victim = _session(root, "victim", "victim", status="active")
    malicious = _session(root, "malicious", "victim")
    result = _prune(root)
    assert result.exit_code == 1
    assert "does not match directory name" in result.output
    assert victim.exists() and malicious.exists()


def test_prune_rejects_traversal_and_preserves_outside_directory(tmp_path):
    root = tmp_path / "sessions"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "important.txt").write_text("preserve")
    bad = _session(root, "bad", "../outside")
    result = _prune(root)
    assert result.exit_code == 1
    assert "0 session(s); 1 failed" in result.output
    assert bad.exists()
    assert (outside / "important.txt").exists()


def test_prune_rejects_linked_directory(tmp_path):
    root = tmp_path / "sessions"
    root.mkdir()
    outside = _session(tmp_path, "external")
    link = root / "external"
    if os.name == "nt":
        # Junctions do not require the symlink privilege on Windows. Do not
        # recursively delete the link; remove the link itself after the check.
        created = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert created.returncode == 0, created.stderr
        assert link.is_junction()
    else:
        link.symlink_to(outside, target_is_directory=True)
    try:
        result = _prune(root)
        assert result.exit_code == 1
        assert "linked session directory" in result.output
        assert outside.exists()
        assert link.is_symlink() or link.is_junction()
    finally:
        if link.is_junction():
            link.rmdir()
        elif link.is_symlink():
            link.unlink()
    assert outside.exists()


def test_prune_reports_only_actual_removals(tmp_path):
    import shutil

    root = tmp_path / "sessions"
    removed = _session(root, "a-removed")
    denied = _session(root, "z-denied")
    original = shutil.rmtree

    def delete(path):
        if path.name == denied.name:
            raise PermissionError("simulated denied removal")
        original(path)

    with patch("shutil.rmtree", side_effect=delete):
        result = _prune(root)
    assert result.exit_code == 1, result.output
    assert "Removed 1 session(s); 1 failed" in result.output
    assert not removed.exists() and denied.exists()


def test_prune_does_not_remove_recently_completed_session(tmp_path):
    root = tmp_path / "sessions"
    recent = _session(root, "recent", completed_at=datetime.now(tz=UTC))
    result = _prune(root)
    assert result.exit_code == 0
    assert recent.exists()


def test_prune_rejects_negative_days(tmp_path):
    root = tmp_path / "sessions"
    recent = _session(root, "keep")
    result = _prune(root, "--days", "-1")
    assert result.exit_code == 1
    assert recent.exists()
