# WNDownloader desktop

The Tauri 2 shell, Rust supervisor, and React UI for WNDownloader. The desktop
app never opens the SQLite database or chapter files directly; it talks to the
Python service over loopback HTTP.

## Prerequisites

- Node 24 and npm 11.
- Rust stable with the MSVC toolchain.
- The Python service dependencies installed in the repository `.venv`.
- WebView2 Runtime (included with current Windows 10/11).

Install JavaScript dependencies once:

```powershell
npm --prefix desktop install
```

## Develop

Start the Python service by hand first; the supervisor lands in M6.2.

```powershell
$env:WNDOWNLOADER_API_TOKEN = "development-token"
.venv\Scripts\python.exe -m service.wndownloader_service
```

In a second terminal, start Vite and the Tauri shell:

```powershell
npm --prefix desktop run tauri dev
```

The shell opens at 1280×820. Closing the window exits the app. The Vite dev
server uses the fixed `http://localhost:1420` origin and the Tauri dev CSP
allows it only in development.

## Desktop commit gate

Run all of these before committing a desktop change:

```powershell
npm --prefix desktop run version:check
npm --prefix desktop run test
npm --prefix desktop run build
cargo test --manifest-path desktop/src-tauri/Cargo.toml
```

`npm run version:check` wraps `scripts/sync_version.py --check` and requires
`pyproject.toml`, `desktop/package.json`, `desktop/src-tauri/Cargo.toml`,
`desktop/src-tauri/tauri.conf.json`, and the service `__version__` to match.

Until M6.3 adds the Vitest suite, `npm run test` reports that no test script is
defined; the remaining commands are mandatory.

## Security boundaries

- The window loads only the bundled frontend (`tauri://localhost`) or the Vite
  dev server. Remote content is never loaded in the webview.
- The production CSP allows network access only to Tauri IPC and
  `http://127.0.0.1:*` for the local service. There is no wildcard remote host.
- Capabilities are listed in `src-tauri/capabilities/default.json`. Add a
  plugin permission only when a screen uses it.
- The updater plugin is inert in development and has no endpoint or public key
  until M10.3.

## Manual smoke check

1. Run the two commands above.
2. Confirm one WNDownloader window opens and renders the shell placeholder.
3. Confirm the terminal shows no CSP or capability errors.
4. Close the window and confirm the `npm run tauri dev` process exits.
