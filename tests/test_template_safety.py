"""Regression tests for bundled template path and overwrite safety."""

from pathlib import Path

import pytest

from koteguard.templates import get_template, install_templates_to, write_template


def test_template_cannot_escape_bundle(tmp_path: Path):
    outside = tmp_path / "outside.txt"
    outside.write_text("synthetic private data", encoding="utf-8")
    with pytest.raises(ValueError):
        get_template(str(outside))
    with pytest.raises(ValueError):
        get_template("../outside.txt")


def test_write_template_preserves_existing_file(tmp_path: Path):
    dest = tmp_path / "PLAN.md"
    dest.write_text("my original", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_template("PLAN.md", dest)
    assert dest.read_text(encoding="utf-8") == "my original"


def test_install_templates_preserves_existing_file(tmp_path: Path):
    dest = tmp_path / "PLAN.md"
    dest.write_text("my original", encoding="utf-8")
    created = install_templates_to(tmp_path)
    assert dest not in created
    assert dest.read_text(encoding="utf-8") == "my original"
    assert (tmp_path / "AGENTS.md").is_file()
