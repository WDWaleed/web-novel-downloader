# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the WNDownloader desktop sidecar (``--onedir``).

Build it through ``scripts/build_service.ps1``, which cleans the output,
builds ``wndownloader-service`` from ``service/wndownloader_service/__main__.py``,
verifies the handshake and ``/api/health`` with ``scripts/smoke_service.py``,
and stages the result under ``desktop/src-tauri/resources/service/``.

The spec collects the root CLI modules and source packages the service reuses
(``config``, ``fetcher``, ``parser``, ``epub_builder``, ``profiles``,
``novelight/``, ``fenrirealm/``, ``royalroad/``, ...), the Playwright Node
driver, ``styles.css``, the SQL migrations, and a Windows version resource
generated from ``service.wndownloader_service.__version__``.
"""

from __future__ import annotations

import os
import re
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules

SPEC_DIR = os.path.abspath(SPECPATH)
ROOT = os.path.abspath(os.path.join(SPEC_DIR, ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from service.wndownloader_service import __version__ as SERVICE_VERSION  # noqa: E402

APP_NAME = "wndownloader-service"
ENTRY_SCRIPT = os.path.join(ROOT, "service", "wndownloader_service", "__main__.py")

# Root CLI modules the service imports directly or through the source
# packages. Listing them explicitly keeps PyInstaller from dropping a module
# that is only reached through a lazy import.
ROOT_MODULES = [
    "browser",
    "browser_runtime",
    "cli",
    "config",
    "epub_builder",
    "fetcher",
    "manifest",
    "pandoc_runtime",
    "parser",
    "profiles",
    "report",
    "results",
    "scraper",
    "source_config",
    "ui",
    "updates",
    "utils",
    "workflow",
]
SOURCE_PACKAGES = ["novelight", "fenrirealm", "royalroad"]

hiddenimports = list(ROOT_MODULES)
for package in SOURCE_PACKAGES:
    hiddenimports += collect_submodules(package)
hiddenimports += collect_submodules("service.wndownloader_service")
hiddenimports += collect_submodules("uvicorn")

# Playwright ships a Node driver (node.exe + package/) next to the Python
# package; collect_all keeps that driver and its data alongside the modules.
playwright_datas, playwright_binaries, playwright_hidden = collect_all("playwright")
hiddenimports += playwright_hidden

datas = [
    (os.path.join(ROOT, "styles.css"), "."),
    (
        os.path.join(ROOT, "service", "resources", "migrations"),
        os.path.join("service", "resources", "migrations"),
    ),
]
datas += playwright_datas
binaries = playwright_binaries

excludes = ["tkinter", "matplotlib", "IPython", "pytest", "scalene"]


def _version_numbers(version: str) -> tuple[int, int, int, int]:
    """Turn ``2.0.0-beta.1`` into a Windows ``(major, minor, patch, build)``."""
    match = re.match(
        r"^(\d+)\.(\d+)\.(\d+)(?:[-.](?:alpha|beta|rc)\.?(\d+))?", version
    )
    if not match:
        return (0, 0, 0, 0)
    major, minor, patch = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    build = int(match.group(4)) if match.group(4) else 0
    return (major, minor, patch, build)


def _write_version_resource(path: str, version: str) -> str:
    """Write a PyInstaller VSVersionInfo file for the Windows executable."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    numbers = _version_numbers(version)
    info = VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=numbers,
            prodvers=numbers,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "040904B0",
                        [
                            StringStruct("CompanyName", "WDWaleed"),
                            StringStruct(
                                "FileDescription", "WNDownloader local service"
                            ),
                            StringStruct("FileVersion", version),
                            StringStruct("InternalName", APP_NAME),
                            StringStruct("LegalCopyright", "Copyright (c) WDWaleed"),
                            StringStruct(
                                "OriginalFilename", f"{APP_NAME}.exe"
                            ),
                            StringStruct("ProductName", "WNDownloader"),
                            StringStruct("ProductVersion", version),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(str(info))
    return path


VERSION_FILE = None
if sys.platform == "win32":
    VERSION_FILE = _write_version_resource(
        os.path.join(ROOT, "build", "service", "version_info.txt"),
        SERVICE_VERSION,
    )

a = Analysis(
    [ENTRY_SCRIPT],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[os.path.join(SPEC_DIR, "pyinstaller_hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=VERSION_FILE,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)
