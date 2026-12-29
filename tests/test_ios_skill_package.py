"""Keep the source and installed iOS guides in sync."""

from pathlib import Path

from koteguard.templates import get_template


def test_ios_skill_source_and_package_match():
    root = Path(__file__).resolve().parents[1]
    source = root / "templates/ios-skills"
    packaged = root / "src/koteguard/templates/ios-skills"
    names = {"swift-concurrency.skill.md", "swiftui-patterns.skill.md", "xctest.skill.md"}
    assert names == {path.name for path in source.glob("*.skill.md")}
    assert names == {path.name for path in packaged.glob("*.skill.md")}
    for name in names:
        assert (source / name).read_bytes() == (packaged / name).read_bytes()
        assert get_template(f"ios-skills/{name}") == (source / name).read_text(encoding="utf-8")
