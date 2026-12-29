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

import json
import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

REPO_OWNER = "android"
REPO_NAME = "skills"
API_BASE = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/contents"

# KoteGuard maps official leaf-directory names → our bundled *.skill.md filenames.
# If the leaf name already matches what we want, no entry is needed.
# Add entries here when Google renames directories or we want a friendlier alias.
NAME_MAP: dict[str, str] = {
    "agp-9-upgrade": "agp9",
    "navigation-3": "navigation3",
    "migrate-xml-views-to-jetpack-compose": "compose-migration",
    "edge-to-edge": "edge-to-edge",
    "r8-analyzer": "r8-analyzer",
    "play-billing-library-version-upgrade": "play-billing",
}

# Destination: bundled skills directory inside KoteGuard repo
REPO_ROOT = Path(__file__).parent.parent.parent
DEST_DIR = REPO_ROOT / "templates" / "android-skills"
PACKAGE_DIR = REPO_ROOT / "src" / "koteguard" / "templates" / "android-skills"


def _api_get(path: str) -> list[dict]:
    url = f"{API_BASE}/{quote(path, safe='/')}".rstrip("/")
    token = os.environ.get("GITHUB_TOKEN")
    headers: dict[str, str] = {"User-Agent": "KoteGuard/sync-android-skills"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def _find_skill_files(path: str = "", depth: int = 0) -> list[tuple[str, str]]:
    """Recursively return [(leaf_dir_name, download_url), …] for every SKILL.md."""
    if depth > 5:
        raise ValueError(f"Unexpected upstream directory depth: {path}")
    items = _api_get(path)
    if not isinstance(items, list):
        raise ValueError(f"Unexpected GitHub listing at {path or '/'}")
    found = []
    for item in items:
        if item["name"].startswith("."):
            continue
        if item["type"] == "file" and item["name"] == "SKILL.md":
            leaf = path.split("/")[-1] if path else "unknown"
            found.append((leaf, item["download_url"]))
        elif item["type"] == "dir":
            found.extend(_find_skill_files(item["path"], depth + 1))
    return found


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
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", friendly_name):
                raise ValueError(f"Unexpected skill name: {friendly_name!r}")
            if friendly_name in downloads:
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
