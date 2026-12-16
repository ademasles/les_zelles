"""Check that a release tag matches the project and print its changelog section.

Usage: ``python release_notes.py v0.2.0``. Fails when the tag is not ``v`` plus
the version in pyproject.toml, or when CHANGELOG.md has no dated section for it
(a section still marked "unreleased" cannot be released).
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def project_version(root: Path = ROOT) -> str:
    with (root / "pyproject.toml").open("rb") as f:
        return str(tomllib.load(f)["project"]["version"])


def section(changelog: str, version: str) -> str:
    """The changelog text for ``version``; raises ValueError when it is missing or undated."""
    heading = re.compile(rf"^## \[{re.escape(version)}\] - (.+)$", re.MULTILINE)
    found = heading.search(changelog)
    if not found:
        raise ValueError(f"CHANGELOG.md has no section for {version}")
    if not DATE.fullmatch(found.group(1).strip()):
        raise ValueError(f"CHANGELOG.md section {version} has no release date: {found.group(1)}")
    rest = changelog[found.end() :]
    following = re.search(r"^## \[", rest, re.MULTILINE)
    return rest[: following.start() if following else len(rest)].strip()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    tag, version = argv[1], project_version()
    if tag != f"v{version}":
        print(f"tag {tag} does not match the project version {version}", file=sys.stderr)
        return 1
    try:
        print(section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version))
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
