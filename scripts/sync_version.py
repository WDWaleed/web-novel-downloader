"""Keep the release version identical across the Python and desktop manifests.

The Python package, Tauri config, Cargo manifest, npm package, and the service
fallback string must all agree before a tag or a desktop build. Run with
``--check`` in the commit gate. The desktop ``version:check`` npm script wraps
this command with the project virtual environment.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICE_INIT = Path("service/wndownloader_service/__init__.py")
_VERSION_PATTERN = re.compile(r'^\s*__version__\s*=\s*"([^"]+)"', re.MULTILINE)


def read_pyproject_version(root: Path) -> str:
    with (root / "pyproject.toml").open("rb") as handle:
        data = tomllib.load(handle)
    return str(data["project"]["version"])


def read_package_version(root: Path) -> str:
    with (root / "desktop" / "package.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    return str(data["version"])


def read_cargo_version(root: Path) -> str:
    with (root / "desktop" / "src-tauri" / "Cargo.toml").open("rb") as handle:
        data = tomllib.load(handle)
    return str(data["package"]["version"])


def read_tauri_version(root: Path) -> str:
    with (root / "desktop" / "src-tauri" / "tauri.conf.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    return str(data["version"])


def read_service_version(root: Path) -> str:
    text = (root / SERVICE_INIT).read_text(encoding="utf-8")
    match = _VERSION_PATTERN.search(text)
    if match is None:
        raise ValueError(f"{SERVICE_INIT} does not define __version__")
    return match.group(1)


def collect_versions(root: Path = ROOT) -> dict[str, str]:
    """Return the version declared by every manifest, keyed by a short label."""

    return {
        "pyproject.toml": read_pyproject_version(root),
        "desktop/package.json": read_package_version(root),
        "desktop/src-tauri/Cargo.toml": read_cargo_version(root),
        "desktop/src-tauri/tauri.conf.json": read_tauri_version(root),
        str(SERVICE_INIT): read_service_version(root),
    }


def find_mismatches(root: Path = ROOT) -> list[str]:
    """Return human-readable errors for missing or divergent versions."""

    try:
        versions = collect_versions(root)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, tomllib.TOMLDecodeError) as error:
        return [f"could not read version metadata: {error}"]

    expected = versions["pyproject.toml"]
    return [
        f"{path} declares {version!r}, expected {expected!r}"
        for path, version in versions.items()
        if version != expected
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail when any manifest disagrees with pyproject.toml",
    )
    args = parser.parse_args(argv)

    try:
        versions = collect_versions()
    except (OSError, ValueError, KeyError, json.JSONDecodeError, tomllib.TOMLDecodeError) as error:
        print(f"could not read version metadata: {error}", file=sys.stderr)
        return 1
    for path, version in versions.items():
        print(f"{version:>16}  {path}")
    if not args.check:
        return 0

    errors = find_mismatches()
    if errors:
        print("\nVersion mismatch:", file=sys.stderr)
        for mismatch in errors:
            print(f"  - {mismatch}", file=sys.stderr)
        return 1
    print(f"version check passed: {versions['pyproject.toml']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
