"""Validate release metadata before tagging.

Checks that `pyproject.toml`, `uv.lock`, and the requested tag agree. Use
``--require-at-head`` after creating the tag to confirm it points at HEAD.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_PATTERN = re.compile(
    r"^\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?$"
)
_PRERELEASE_PATTERN = re.compile(
    r"^(?P<base>\d+\.\d+\.\d+)-(?P<stage>alpha|beta|rc)\.(?P<number>\d+)$"
)
_STAGE_MARKERS = {"alpha": "a", "beta": "b", "rc": "rc"}


def normalize_version(version: str) -> str:
    """Normalize ``2.0.0-alpha.1`` to the PEP 440 form ``2.0.0a1``."""
    match = _PRERELEASE_PATTERN.fullmatch(version)
    if match is None:
        return version
    return (
        f"{match.group('base')}"
        f"{_STAGE_MARKERS[match.group('stage')]}"
        f"{match.group('number')}"
    )


def read_project_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        data = tomllib.load(handle)
    return str(data["project"]["version"])


def read_lock_version() -> str | None:
    with (ROOT / "uv.lock").open("rb") as handle:
        data = tomllib.load(handle)
    for package in data.get("package", []):
        if package.get("name") == "wndownloader":
            return str(package.get("version"))
    return None


def tags_at_head() -> set[str]:
    result = subprocess.run(
        ["git", "tag", "--points-at", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    )
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tag",
        help="Release tag to validate (default: v<version>)",
    )
    parser.add_argument(
        "--require-at-head",
        action="store_true",
        help="Fail unless the tag points at the current commit",
    )
    args = parser.parse_args(argv)

    version = read_project_version()
    tag = args.tag or f"v{version}"
    errors: list[str] = []

    if not VERSION_PATTERN.fullmatch(version):
        errors.append(
            f"pyproject version {version!r} is not MAJOR.MINOR.PATCH "
            "or MAJOR.MINOR.PATCH-(alpha|beta|rc).N"
        )
    if tag != f"v{version}":
        errors.append(
            f"tag {tag!r} does not match pyproject version {version!r}"
        )

    lock_version = read_lock_version()
    if lock_version is None or (
        normalize_version(lock_version) != normalize_version(version)
    ):
        errors.append(
            f"uv.lock version {lock_version!r} does not match "
            f"pyproject version {version!r}; run `uv lock`"
        )

    if args.require_at_head:
        tags = tags_at_head()
        if tag not in tags:
            errors.append(
                f"tag {tag!r} does not point at HEAD "
                f"(tags at HEAD: {sorted(tags) or 'none'})"
            )

    if errors:
        for error in errors:
            print(f"release check: {error}", file=sys.stderr)
        return 1

    print(f"release check passed: version {version}, tag {tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
