#!/usr/bin/env python3
"""Update or verify the version table in SECURITY.md."""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def get_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as file:
        return tomllib.load(file)["project"]["version"]


def with_version(text: str, version: str) -> str:
    """Replace the two required rows; fail if the table is missing or ambiguous."""
    rows = (
        (r"(?m)^(\|[ \t]*)[^\s|]+ \(latest\)([ \t]*\|[^\n]*\|[ \t]*)$", f"{version} (latest)"),
        (r"(?m)^(\|[ \t]*< )[^\s|]+([ \t]*\|[^\n]*\|[ \t]*)$", version),
    )
    for pattern, replacement in rows:
        text, count = re.subn(
            pattern, lambda m, replacement=replacement: m[1] + replacement + m[2], text
        )
        if count != 1:
            raise ValueError(
                "SECURITY.md must contain exactly one latest and one older-version row"
            )
    return text


def update_security_md(path: Path, version: str) -> bool:
    text = path.read_text(encoding="utf-8")
    updated = with_version(text, version)
    if updated == text:
        return False
    path.write_text(updated, encoding="utf-8", newline="\n")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify without modifying files")
    args = parser.parse_args()
    version = get_version()
    target = ROOT / "SECURITY.md"
    try:
        if args.check:
            original = target.read_text(encoding="utf-8")
            if with_version(original, version) != original:
                raise ValueError(f"SECURITY.md is not ready for version {version}")
        else:
            update_security_md(target, version)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"SECURITY.md matches {version}")


if __name__ == "__main__":
    main()
