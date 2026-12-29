"""Regression tests for commit-pinned discovery shared by CLI and nightly sync."""

import json
from io import BytesIO
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from koteguard.android_skills import API_BASE, RAW_BASE, discover_skill_files
from koteguard.cli import app

COMMIT = "c" * 40
HEAD = f"{API_BASE}/commits/HEAD"
TREE = f"{API_BASE}/git/trees/{COMMIT}?recursive=1"


def blob(path, mode="100644"):
    return {"path": path, "type": "blob", "mode": mode}


def response(data):
    return BytesIO(json.dumps(data).encode("utf-8"))


def test_deep_reference_tree_and_hidden_paths():
    # Actual failure path: references/android/build is deeper than the old limit.
    paths = [
        blob("build-system/agp/agp-9-upgrade/SKILL.md"),
        blob("build-system/agp/agp-9-upgrade/references/android/build/releases/notes.md"),
        blob("a/b/c/d/e/f/g/new-skill/SKILL.md"),
        blob(".github/hidden/SKILL.md"),
        blob("a/.private/hidden/SKILL.md"),
        blob("x/README.md"),
    ]
    with patch(
        "urllib.request.urlopen",
        side_effect=[response({"sha": COMMIT}), response({"truncated": False, "tree": paths})],
    ) as fetch:
        refs = discover_skill_files(token="test-token")
    assert refs == [
        ("agp-9-upgrade", f"{RAW_BASE}/{COMMIT}/build-system/agp/agp-9-upgrade/SKILL.md"),
        ("new-skill", f"{RAW_BASE}/{COMMIT}/a/b/c/d/e/f/g/new-skill/SKILL.md"),
    ]
    assert [call.args[0].full_url for call in fetch.call_args_list] == [HEAD, TREE]
    assert all(
        call.args[0].get_header("Authorization") == "Bearer test-token"
        for call in fetch.call_args_list
    )


@pytest.mark.parametrize(
    "listing",
    [
        {"truncated": True, "tree": [blob("valid/SKILL.md")]},
        {"tree": [blob("valid/SKILL.md")]},
        {"truncated": False, "tree": None},
        {"truncated": False, "tree": [blob("bad/../SKILL.md")]},
        {"truncated": False, "tree": [blob("bad/SKILL.md", "120000")]},
    ],
)
def test_invalid_or_partial_listing_fails_closed(listing):
    with (
        patch("urllib.request.urlopen", side_effect=[response({"sha": COMMIT}), response(listing)]),
        pytest.raises(ValueError),
    ):
        discover_skill_files()


def test_invalid_commit_fails_before_traversal():
    with (
        patch("urllib.request.urlopen", return_value=response({"sha": "main"})) as fetch,
        pytest.raises(ValueError),
    ):
        discover_skill_files()
    assert fetch.call_count == 1


def test_cli_truncated_tree_preserves_existing_cache(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "existing.skill.md").write_text("old", encoding="utf-8")
    with (
        patch("koteguard.config.ANDROID_SKILLS_CACHE_DIR", cache),
        patch(
            "urllib.request.urlopen",
            side_effect=[
                response({"sha": COMMIT}),
                response({"truncated": True, "tree": [blob("new/SKILL.md")]}),
            ],
        ) as fetch,
    ):
        result = CliRunner().invoke(app, ["android", "update"])
    assert result.exit_code == 1
    assert "cache unchanged" in result.output
    assert fetch.call_count == 2
    assert {file.name: file.read_text(encoding="utf-8") for file in cache.iterdir()} == {
        "existing.skill.md": "old"
    }
