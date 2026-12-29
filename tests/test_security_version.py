"""Security release metadata must fail closed on missing or stale rows."""

import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def version_script():
    path = Path(__file__).resolve().parents[1] / ".github/scripts/update_security_version.py"
    spec = importlib.util.spec_from_file_location("security_version", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_update_version_rows(version_script, tmp_path):
    p = tmp_path / "SECURITY.md"
    p.write_text("| 1.0.0a6 (latest) | yes |\n| < 1.0.0a6 | no |\n", encoding="utf-8")
    assert version_script.update_security_md(p, "1.0.0a7")
    assert "1.0.0a7 (latest)" in p.read_text(encoding="utf-8")
    assert not version_script.update_security_md(p, "1.0.0a7")


def test_missing_or_duplicate_rows_are_rejected(version_script):
    with pytest.raises(ValueError):
        version_script.with_version("# No support table", "1.0.0a7")
    with pytest.raises(ValueError):
        version_script.with_version(
            "| 1.0.0a6 (latest) | yes |\n| 1.0.0a5 (latest) | yes |\n| < 1.0.0a6 | no |\n",
            "1.0.0a7",
        )
