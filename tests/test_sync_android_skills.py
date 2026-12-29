"""Nightly sync must fail closed on upstream discovery or download errors."""

import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture
def sync_module():
    path = Path(__file__).resolve().parents[1] / ".github/scripts/sync_android_skills.py"
    spec = importlib.util.spec_from_file_location("nightly_skill_sync", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_partial_upstream_listing_cannot_succeed(sync_module):
    listings = [
        [{"name": "skill", "type": "dir", "path": "skill"}],
        OSError("listing unavailable"),
    ]
    with patch.object(sync_module, "_api_get", side_effect=listings), pytest.raises(OSError):
        sync_module._find_skill_files()


def test_download_failure_preserves_both_copies(sync_module, tmp_path):
    source = tmp_path / "source"
    bundled = tmp_path / "bundled"
    for path in (source, bundled):
        path.mkdir()
        (path / "first.skill.md").write_text("---\nold\n", encoding="utf-8")
    with (
        patch.object(sync_module, "DEST_DIR", source),
        patch.object(sync_module, "PACKAGE_DIR", bundled),
        patch.object(
            sync_module, "_find_skill_files", return_value=[("first", "a"), ("second", "b")]
        ),
        patch.object(sync_module, "_download", side_effect=["---\nnew\n", OSError("unavailable")]),
        pytest.raises(SystemExit) as exc,
    ):
        sync_module.main()
    assert exc.value.code == 1
    for path in (source, bundled):
        assert (path / "first.skill.md").read_text(encoding="utf-8") == "---\nold\n"
        assert not (path / "second.skill.md").exists()


def test_duplicate_names_fail_before_changes(sync_module, tmp_path):
    dest = tmp_path / "source"
    with (
        patch.object(sync_module, "DEST_DIR", dest),
        patch.object(
            sync_module, "_find_skill_files", return_value=[("agp-9-upgrade", "a"), ("agp9", "b")]
        ),
        patch.object(sync_module, "_download", return_value="---\ncontent\n"),
        pytest.raises(SystemExit) as exc,
    ):
        sync_module.main()
    assert exc.value.code == 1
    assert not dest.exists()


def test_success_preserves_license_and_mirrors_guide(sync_module, tmp_path):
    source = tmp_path / "source"
    bundled = tmp_path / "bundled"
    source.mkdir()
    (source / "LICENSE.txt").write_text("license", encoding="utf-8")
    with (
        patch.object(sync_module, "DEST_DIR", source),
        patch.object(sync_module, "PACKAGE_DIR", bundled),
        patch.object(sync_module, "_find_skill_files", return_value=[("agp-9-upgrade", "a")]),
        patch.object(sync_module, "_download", return_value="---\ncontent\n"),
    ):
        sync_module.main()
    assert (source / "agp9.skill.md").read_bytes() == (bundled / "agp9.skill.md").read_bytes()
    assert (bundled / "LICENSE.txt").read_text(encoding="utf-8") == "license"
