# WNDownloader desktop

The Tauri 2 shell, Rust supervisor, and React UI for WNDownloader. The desktop
app never opens the SQLite database or chapter files directly; it talks to the
Python service over loopback HTTP.

## Prerequisites

- Node 24 and npm 11.
- Python 3.13 with the repository `.venv` populated.
- The Rust toolchain pinned by the root `rust-toolchain.toml`
  (`1.99.1-x86_64-pc-windows-gnu`).
- WebView2 Runtime (included with current Windows 10/11).
- Pandoc 3.8.x on `PATH` for EPUB builds.

The GNU target and the `rlib` crate type are a temporary development
workaround for the Tauri `cdylib` link limit; they are revisited before M10
packaging.

## Develop

Install JavaScript dependencies once:

```powershell
npm --prefix desktop install
```

Run the shell:

```powershell
npm --prefix desktop run tauri dev
```

Tauri starts Vite at `http://localhost:1420`, launches the Rust supervisor, and
the supervisor starts the Python service automatically with a fresh bearer
token. Do not start a second service by hand while the app is running.

For service-only debugging, stop the desktop app first:

```powershell
$env:WNDOWNLOADER_API_TOKEN = "development-token"
.venv\Scripts\python.exe -m service.wndownloader_service
```

The shell opens at 1280 × 820. Closing the window stops the Python service and
exits the app. Window position and size persist across launches, and a second
launch focuses the existing window instead of starting another instance.

## Logs and diagnostics

- `%LOCALAPPDATA%\WNDownloader\logs\desktop.log` — shell, plugins, and captured
  service stderr.
- `%LOCALAPPDATA%\WNDownloader\logs\service.log` — service API and job log.
- `%APPDATA%\com.wdwaleed.wndownloader\.window-state.json` — saved window state.

The service-unavailable screen and Settings expose **Restart service**,
**Open logs**, and **Copy diagnostics**. The diagnostics report contains
versions, service status, OS/architecture, data/log paths, and the last service
error; it never contains the bearer token.

## Desktop commit gate

Run all of these before committing a desktop change:

```powershell
npm --prefix desktop run version:check
npm --prefix desktop run test
npm --prefix desktop run build
npm --prefix desktop run api:types
cargo test --manifest-path desktop/src-tauri/Cargo.toml
```

`version:check` requires `pyproject.toml`, `desktop/package.json`,
`desktop/src-tauri/Cargo.toml`, `desktop/src-tauri/tauri.conf.json`, and the
service `__version__` to match. `api:types` must leave `desktop/src/api/schema.d.ts`
unchanged after regeneration.

## Security boundaries

- The window loads only the bundled frontend (`tauri://localhost`) or the Vite
  dev server. Remote content is never loaded in the webview.
- The production CSP allows network access only to Tauri IPC and
  `http://127.0.0.1:*` for the local service. There is no wildcard remote host.
- Capabilities are listed in `src-tauri/capabilities/default.json` and grant
  only `core:default` to the `main` window. Add a plugin permission only when a
  screen uses it.
- Tauri commands are limited to service lifecycle, paths, diagnostics, updater,
  and OS integration. The renderer never opens the database or chapter files.
- The updater plugin is registered only in release builds. `tauri.conf.json`
  points at the GitHub Releases `latest.json` and carries the public key; the
  private signing key is never committed (keep it in `src-tauri/.tauri/`, which
  is gitignored, or in CI secrets).

## Signed desktop builds

`bundle.createUpdaterArtifacts` is enabled, so a release build signs the NSIS
installer and writes a `.sig` next to it:

```powershell
$env:TAURI_SIGNING_PRIVATE_KEY = "<path to the updater private key>"
$env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD = ""
npm --prefix desktop run tauri build
python scripts/generate_latest_json.py --notes-file notes.md `
  --signature desktop/src-tauri/target/release/bundle/nsis/WNDownloader_<version>_x64-setup.exe.sig `
  --artifact desktop/src-tauri/target/release/bundle/nsis/WNDownloader_<version>_x64-setup.exe `
  --output latest.json
```

`tauri build` embeds the app version in the signature trusted comment, which
`requireSignedVersion` checks before installing. Launch checks are throttled to
once per 24 hours in the shell (`update-check.json` in the data directory);
manual checks from Settings always run.

## Manual smoke check

1. Run `npm --prefix desktop run tauri dev`.
2. Confirm one WNDownloader window opens and the service reaches Ready.
3. Move/resize the window, close the app, relaunch, and confirm the window is
   restored.
4. Launch the executable a second time and confirm only the existing window is
   focused.
5. Confirm no `python.exe` remains after closing the window.
6. Confirm the terminal shows no CSP or capability errors.
