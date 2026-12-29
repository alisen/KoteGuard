"""Names shared by bundled and downloaded Android skill guides."""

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
