"""Protect bundled Android guide parity and basic source metadata."""

from pathlib import Path

import yaml


def test_android_skill_source_and_package_match():
    root = Path(__file__).resolve().parents[1]
    docs = root / "templates/android-skills"
    packaged = root / "src/koteguard/templates/android-skills"
    source_files = {p.name: p.read_bytes() for p in docs.iterdir() if p.is_file()}
    package_files = {p.name: p.read_bytes() for p in packaged.iterdir() if p.is_file()}
    assert source_files == package_files
    assert "LICENSE.txt" in source_files
    assert b"Apache License" in source_files["LICENSE.txt"]
    assert "README.md" in source_files
    assert len(list(docs.glob("*.skill.md"))) >= 52


def test_android_skill_frontmatter():
    docs = Path(__file__).resolve().parents[1] / "templates/android-skills"
    names = set()
    for file in docs.glob("*.skill.md"):
        content = file.read_text(encoding="utf-8")
        assert content.startswith("---\n"), file.name
        metadata = yaml.safe_load(content.split("---", 2)[1])
        assert isinstance(metadata, dict), file.name
        assert metadata.get("name"), file.name
        assert metadata["name"] not in names, file.name
        names.add(metadata["name"])
        assert metadata.get("description"), file.name
