"""Keep project-level agent templates identical in source and installed packages."""

from pathlib import Path


def test_common_templates_match_packaged_copies():
    root = Path(__file__).resolve().parents[1]
    source = root / "templates"
    packaged = root / "src/koteguard/templates"
    assert {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()} == {
        p.name: p.read_bytes() for p in packaged.iterdir() if p.is_file()
    }
