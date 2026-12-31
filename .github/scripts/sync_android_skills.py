#!/usr/bin/env python3
"""Sync bundled Android skill guides from github.com/android/skills.

Used by .github/workflows/sync-android-skills.yml (nightly).
Also usable locally:

    GITHUB_TOKEN=ghp_... python .github/scripts/sync_android_skills.py

Exit codes:
  0 – success (files may or may not have changed)
  1 – network / API error
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

REPO_OWNER = "android"
REPO_NAME = "skills"
# Destination: bundled skills directory inside KoteGuard repo.
REPO_ROOT = Path(__file__).resolve().parents[2]
DEST_DIR = REPO_ROOT / "templates" / "android-skills"
PACKAGE_DIR = REPO_ROOT / "src" / "koteguard" / "templates" / "android-skills"

# The scheduled job does not install KoteGuard. Reuse its stdlib-only helper
# from the checked-out source so CI and the CLI cannot diverge.
sys.path.insert(0, str(REPO_ROOT / "src"))
from koteguard.android_skills import NAME_MAP, discover_skill_files  # noqa: E402


def _find_skill_files() -> list[tuple[str, str]]:
    return discover_skill_files(token=os.environ.get("GITHUB_TOKEN"))


def _download(url: str) -> str:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "raw.githubusercontent.com"
        or not parsed.path.startswith(f"/{REPO_OWNER}/{REPO_NAME}/")
    ):
        raise ValueError("Unexpected upstream download URL")
    # Public raw files do not need a GitHub access token.
    req = urllib.request.Request(url, headers={"User-Agent": "KoteGuard/sync-android-skills"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8")


def main() -> None:
    print(f"Fetching skill list from github.com/{REPO_OWNER}/{REPO_NAME} …")
    try:
        skill_refs = _find_skill_files()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    if not skill_refs:
        print("WARNING: no SKILL.md files found. Check connectivity.", file=sys.stderr)
        sys.exit(1)

    # Resolve and download every file before changing either copy. A partial API
    # traversal or download failure must not result in a successful sync PR.
    downloads: dict[str, str] = {}
    try:
        for leaf_name, download_url in sorted(skill_refs):
            friendly_name = NAME_MAP.get(leaf_name, leaf_name)
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", friendly_name):
                raise ValueError(f"Unexpected skill name: {friendly_name!r}")
            if friendly_name.casefold() in {key.casefold() for key in downloads}:
                raise ValueError(f"Duplicate skill name: {friendly_name!r}")
            content = _download(download_url)
            if not content.startswith("---"):
                raise ValueError(f"Missing skill front matter: {friendly_name!r}")
            downloads[friendly_name] = content
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    DEST_DIR.mkdir(parents=True, exist_ok=True)
    added = updated = unchanged = 0
    for friendly_name, content in downloads.items():
        dest = DEST_DIR / f"{friendly_name}.skill.md"
        if dest.exists():
            if dest.read_text(encoding="utf-8") == content:
                unchanged += 1
                continue
            updated += 1
        else:
            added += 1
        dest.write_text(content, encoding="utf-8", newline="\n")

    # The source tree and installed wheel must offer the same guides. Include
    # the upstream license and local resource-availability notice.
    PACKAGE_DIR.mkdir(parents=True, exist_ok=True)
    for path in DEST_DIR.iterdir():
        if path.is_file():
            shutil.copy2(path, PACKAGE_DIR / path.name)
    print(f"Done: {added} new, {updated} updated, {unchanged} unchanged.")


if __name__ == "__main__":
    main()
