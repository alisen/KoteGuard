"""Discovery and names shared by bundled and downloaded Android skill guides."""

import json
import re
import urllib.request
from urllib.parse import quote

API_BASE = "https://api.github.com/repos/android/skills"
RAW_BASE = "https://raw.githubusercontent.com/android/skills"

NAME_MAP: dict[str, str] = {
    "agp-9-upgrade": "agp9",
    "navigation-3": "navigation3",
    "migrate-xml-views-to-jetpack-compose": "compose-migration",
    "edge-to-edge": "edge-to-edge",
    "r8-analyzer": "r8-analyzer",
    "play-billing-library-version-upgrade": "play-billing",
}


def skill_name(leaf_name: str) -> str:
    """Return the bundled/cache name for an upstream skill directory."""
    return NAME_MAP.get(leaf_name, leaf_name)


def discover_skill_files(token: str | None = None) -> list[tuple[str, str]]:
    """List visible SKILL.md files from a single immutable upstream commit.

    GitHub's recursive Git tree avoids walking every supporting directory and
    using one API request per folder. Reject incomplete trees rather than
    returning a partial catalog. Only regular skill documents are downloaded.
    """
    headers = {"User-Agent": "KoteGuard/android-skills"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def get_json(endpoint: str) -> object:
        request = urllib.request.Request(f"{API_BASE}/{endpoint}", headers=headers)
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read())

    # Pin both discovery and raw downloads to the same commit, even if HEAD
    # advances while this sync is running.
    head = get_json("commits/HEAD")
    if (
        not isinstance(head, dict)
        or not isinstance(head.get("sha"), str)
        or not re.fullmatch(r"[0-9a-f]{40}", head["sha"])
    ):
        raise ValueError("Invalid upstream commit response")
    commit = head["sha"]
    listing = get_json(f"git/trees/{commit}?recursive=1")
    if (
        not isinstance(listing, dict)
        or listing.get("truncated") is not False
        or not isinstance(listing.get("tree"), list)
    ):
        raise ValueError("Incomplete or invalid upstream Git tree")

    found: list[tuple[str, str]] = []
    for item in listing["tree"]:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise ValueError("Invalid upstream Git tree entry")
        path = item["path"]
        parts = path.split("/")
        if not all(parts) or any(part in (".", "..") for part in parts):
            raise ValueError(f"Invalid upstream path: {path!r}")
        if any(part.startswith(".") for part in parts) or parts[-1] != "SKILL.md":
            continue
        if item.get("type") != "blob" or item.get("mode") not in ("100644", "100755"):
            raise ValueError(f"Not a regular upstream skill file: {path!r}")
        leaf = parts[-2] if len(parts) > 1 else "unknown"
        found.append((leaf, f"{RAW_BASE}/{commit}/{quote(path, safe='/')}"))
    return found
