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
RELEASE_WORKFLOW = Path(".github/workflows/desktop-release.yml")
RELEASE_REPO = "WDWaleed/web-novel-downloader"
REQUIRED_PLATFORM = "windows-x86_64"
_VERSION_PATTERN = re.compile(r'^\s*__version__\s*=\s*"([^"]+)"', re.MULTILINE)


def normalize_version(version: str) -> str:
    """Strip a leading ``v`` from a release tag or version."""
    return version[1:] if version.startswith("v") else version


def release_tag(version: str) -> str:
    """Return the GitHub Release tag for a project version."""
    return f"v{normalize_version(version)}"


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


def check_latest_json(
    path: Path, expected_version: str, repo: str = RELEASE_REPO
) -> list[str]:
    """Validate a generated updater ``latest.json`` against the project version."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [f"{path} could not be read: {error}"]
    if not isinstance(data, dict):
        return [f"{path} must contain a JSON object"]

    errors: list[str] = []
    expected = normalize_version(expected_version)
    version = data.get("version")
    if version != expected:
        errors.append(f"{path} declares version {version!r}, expected {expected!r}")
    if not isinstance(data.get("notes"), str):
        errors.append(f"{path} is missing the release notes")
    pub_date = data.get("pub_date")
    if not isinstance(pub_date, str) or not pub_date.strip():
        errors.append(f"{path} is missing pub_date")
    platforms = data.get("platforms")
    if not isinstance(platforms, dict):
        errors.append(f"{path} is missing the platforms object")
        return errors
    entry = platforms.get(REQUIRED_PLATFORM)
    if not isinstance(entry, dict):
        errors.append(f"{path} is missing the {REQUIRED_PLATFORM} platform entry")
        return errors
    signature = entry.get("signature")
    if not isinstance(signature, str) or not signature.strip():
        errors.append(f"{path} has no signature for {REQUIRED_PLATFORM}")
    url = entry.get("url")
    tag = release_tag(expected)
    if not isinstance(url, str) or not url.startswith("https://"):
        errors.append(f"{path} has an invalid download URL for {REQUIRED_PLATFORM}")
    elif f"/{tag}/" not in url:
        errors.append(f"{path} download URL does not reference release tag {tag}")
    return errors


def check_release_workflow(root: Path, expected_version: str) -> list[str]:
    """Validate the desktop release workflow once it exists (M10.4)."""
    path = root / RELEASE_WORKFLOW
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    errors: list[str] = []
    if "scripts/sync_version.py" not in text or "--check" not in text:
        errors.append(f"{RELEASE_WORKFLOW} must run scripts/sync_version.py --check")
    if "--latest-json" not in text:
        errors.append(
            f"{RELEASE_WORKFLOW} must validate the generated latest.json with --latest-json"
        )
    if "generate_latest_json.py" not in text:
        errors.append(
            f"{RELEASE_WORKFLOW} must generate latest.json with scripts/generate_latest_json.py"
        )
    if (
        release_tag(expected_version) not in text
        and "github.ref_name" not in text
        and "GITHUB_REF_NAME" not in text
    ):
        errors.append(
            f"{RELEASE_WORKFLOW} must derive the release tag from the pushed tag "
            f"({release_tag(expected_version)})"
        )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail when any manifest disagrees with pyproject.toml",
    )
    parser.add_argument(
        "--latest-json",
        type=Path,
        default=None,
        help="Also validate a generated updater latest.json manifest",
    )
    args = parser.parse_args(argv)

    try:
        versions = collect_versions()
    except (OSError, ValueError, KeyError, json.JSONDecodeError, tomllib.TOMLDecodeError) as error:
        print(f"could not read version metadata: {error}", file=sys.stderr)
        return 1
    for path, version in versions.items():
        print(f"{version:>16}  {path}")

    expected = versions["pyproject.toml"]
    errors: list[str] = []
    if args.check:
        errors += find_mismatches()
        errors += check_release_workflow(ROOT, expected)
    if args.latest_json is not None:
        errors += check_latest_json(args.latest_json, expected)
    if errors:
        print("\nVersion check failed:", file=sys.stderr)
        for mismatch in errors:
            print(f"  - {mismatch}", file=sys.stderr)
        return 1
    if not args.check:
        return 0
    print(f"version check passed: {expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
