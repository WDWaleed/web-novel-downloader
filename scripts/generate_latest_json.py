"""Generate the Tauri updater ``latest.json`` manifest for a release.

The release workflow runs this after ``tauri build`` signs the NSIS installer.
The manifest version must match the project manifests (validated through
``scripts/sync_version.py``), and the platform URL points at the matching
GitHub Release asset.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import sync_version  # noqa: E402

PLATFORM = "windows-x86_64"


def release_artifact_url(repo: str, version: str, artifact_name: str) -> str:
    """Return the GitHub Release download URL for one artifact."""
    return (
        f"https://github.com/{repo}/releases/download/"
        f"{sync_version.release_tag(version)}/{artifact_name}"
    )


def build_manifest(
    *,
    version: str,
    notes: str,
    signature: str,
    artifact_name: str,
    pub_date: str,
    repo: str = sync_version.RELEASE_REPO,
    platform: str = PLATFORM,
) -> dict[str, Any]:
    """Build the updater manifest payload."""
    normalized = sync_version.normalize_version(version).strip()
    if not normalized:
        raise ValueError("version is empty")
    if not artifact_name.strip():
        raise ValueError("artifact name is empty")
    if not signature.strip():
        raise ValueError(
            "signature is empty; sign the installer with the updater key first"
        )
    if not notes.strip():
        raise ValueError("release notes are empty")
    if not pub_date.strip():
        raise ValueError("pub_date is empty")
    return {
        "version": normalized,
        "notes": notes.rstrip(),
        "pub_date": pub_date.strip(),
        "platforms": {
            platform: {
                "signature": signature.strip(),
                "url": release_artifact_url(repo, normalized, artifact_name.strip()),
            }
        },
    }


def utc_now_rfc3339() -> str:
    """Return the current UTC time as an RFC 3339 string."""
    return (
        datetime.now(UTC)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version",
        default=None,
        help="release version or tag (default: the project version)",
    )
    parser.add_argument(
        "--notes-file",
        type=Path,
        required=True,
        help="Markdown file with the release notes",
    )
    parser.add_argument(
        "--signature",
        type=Path,
        required=True,
        help="path to the .sig file for the NSIS installer",
    )
    parser.add_argument(
        "--artifact",
        type=Path,
        required=True,
        help="installer file to publish (its file name is used in the URL)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="path to write latest.json",
    )
    parser.add_argument(
        "--pub-date",
        default=None,
        help="RFC 3339 publication date (default: now UTC)",
    )
    parser.add_argument(
        "--repo",
        default=sync_version.RELEASE_REPO,
        help="GitHub repository owner/name",
    )
    args = parser.parse_args(argv)

    try:
        project_version = sync_version.read_pyproject_version(ROOT)
    except (OSError, ValueError, KeyError) as error:
        print(f"could not read the project version: {error}", file=sys.stderr)
        return 1
    version = sync_version.normalize_version(args.version or project_version).strip()
    if version != project_version:
        print(
            f"version {version!r} does not match the project version "
            f"{project_version!r}",
            file=sys.stderr,
        )
        return 1
    if not args.artifact.is_file():
        print(f"artifact not found: {args.artifact}", file=sys.stderr)
        return 1
    try:
        notes = args.notes_file.read_text(encoding="utf-8")
        signature = args.signature.read_text(encoding="utf-8")
    except OSError as error:
        print(f"could not read release inputs: {error}", file=sys.stderr)
        return 1

    try:
        manifest = build_manifest(
            version=version,
            notes=notes,
            signature=signature,
            artifact_name=args.artifact.name,
            pub_date=args.pub_date or utc_now_rfc3339(),
            repo=args.repo,
        )
    except ValueError as error:
        print(f"could not build latest.json: {error}", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    errors = sync_version.check_latest_json(
        args.output, project_version, repo=args.repo
    )
    if errors:
        for problem in errors:
            print(f"latest.json validation failed: {problem}", file=sys.stderr)
        args.output.unlink(missing_ok=True)
        return 1
    print(
        f"wrote {args.output} for {sync_version.release_tag(version)} "
        f"({args.artifact.name})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
