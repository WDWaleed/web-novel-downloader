# WNDownloader desktop — development and support

Status: **M6 shell foundation**, on top of the `v2.0.0-alpha.2` library/API
service. M6 adds the Tauri shell, supervised Python sidecar, React app shell,
generated API client, and Windows integration. M6 does not tag
`v2.0.0-beta.1`; that tag remains scheduled for M8.6, after the library, job,
and settings screens are complete.

The desktop app is a Windows-only Tauri 2 application. React never opens SQLite,
chapter files, covers, or EPUBs. It reads and mutates library state through the
local FastAPI service, and uses a small set of Tauri commands only for service
lifecycle, paths, diagnostics, and OS integration.

## Architecture

```text
React 19 renderer
  ├─ Tauri IPC: service endpoint/token, status, restart, diagnostics,
  │             open/reveal, app version
  └─ HTTP + SSE: http://127.0.0.1:<ephemeral-port>/api/*
                    │
                    ▼
             Python service (FastAPI)
                    │
                    ├─ SQLite library.db
                    ├─ novels/<id>/chapters, manifests, covers, EPUBs
                    └─ source adapters + engine + job worker
```

- The service binds loopback only and receives a fresh bearer token from the
  Rust supervisor on every launch. The token is never written to the database,
  the frontend bundle, a URL, or a status event.
- The renderer is loaded from the bundled frontend (`tauri://localhost`) in
  production and from `http://localhost:1420` only in development. The webview
  never loads remote content.
- The Tauri command allowlist is explicit in
  `desktop/src-tauri/src/lib.rs`. Plugin permissions are not exposed to the
  renderer beyond `core:default`.

## Prerequisites

- Windows 10 22H2 or Windows 11 x64.
- WebView2 Runtime (included with current Windows; the installer bootstraps it
  when missing).
- Node 24 and npm 11.
- Python 3.13 and the repository `.venv`.
- Pandoc 3.8.x on `PATH` for EPUB builds. Packaging bundles Pandoc in M10.
- The Rust toolchain pinned by the root `rust-toolchain.toml`:
  `1.99.1-x86_64-pc-windows-gnu`.

`rustup` installs the pinned toolchain automatically. The GNU target and
`crate-type = ["rlib"]` in `desktop/src-tauri/Cargo.toml` are a temporary
development workaround: GNU `ld` rejects the export-ordinal count of the Tauri
`cdylib`. The desktop is Windows-only in v2.0.0, so the rlib is sufficient.
Revisit this before M10 packaging and record the final decision there; do not
silently switch toolchains mid-M6.

## First-run setup

Install Python and JavaScript dependencies once:

```powershell
uv sync --extra dev
# or: .venv\Scripts\python.exe -m pip install -e ".[dev]"
npm --prefix desktop install
```

Run the desktop app:

```powershell
npm --prefix desktop run tauri dev
```

Tauri starts Vite through `beforeDevCommand`, waits for
`http://localhost:1420`, then launches the Rust shell. The shell resolves the
data/log paths, starts `desktop.log`, spawns the Python service, performs the
handshake, and shows the UI. Do not start a second service by hand while the
desktop app is running.

For service-only debugging, stop the desktop app first and run:

```powershell
$env:WNDOWNLOADER_API_TOKEN = "development-token"
.venv\Scripts\python.exe -m service.wndownloader_service
```

Manual starts do not get the desktop supervisor's restart, shutdown, or window
integration.

## Sidecar lifecycle and handshake

The supervisor generates a 32-byte hex token, sets
`WNDOWNLOADER_API_TOKEN` in the child environment, and reads exactly one JSON
line from stdout:

```json
{"event":"ready","host":"127.0.0.1","port":54321,"version":"2.0.0-alpha.2"}
```

The service reports the actual ephemeral port after binding its socket. Logs
and diagnostics go to stderr. The supervisor:

- waits up to 20 seconds for the handshake;
- treats malformed, public, or non-ready handshakes as failures;
- restarts once after a one-second backoff, then fails with a retryable
  `service_crashed` error on the next crash;
- sends `POST /api/system/shutdown` with the bearer token on exit, waits five
  seconds, then kills the Windows process tree with
  `taskkill /PID <pid> /T /F`. The venv launcher owns the real interpreter, so
  killing only the launcher would leave `python.exe` behind;
- emits typed `service-status` and `service-error` events. Neither event
  includes the token.

The frontend obtains the base URL and token through `service_endpoint`. The
token is held in memory for the current session only.

## Paths and logs

| Path | Purpose |
| --- | --- |
| `%LOCALAPPDATA%\WNDownloader\library.db` | SQLite library (WAL) |
| `%LOCALAPPDATA%\WNDownloader\novels\<novel-id>\` | Chapters, manifest, cover, EPUB |
| `%LOCALAPPDATA%\WNDownloader\logs\desktop.log` | Shell, plugins, and captured service stderr; 5 MiB × 3 |
| `%LOCALAPPDATA%\WNDownloader\logs\service.log` | Service file log; 5 MiB × 5, bearer tokens redacted |
| `%APPDATA%\com.wdwaleed.wndownloader\.window-state.json` | Saved window position, size, and state |
| `desktop/dist/` | Production frontend build (generated) |

`WNDOWNLOADER_DATA_DIR` and `WNDOWNLOADER_LOG_DIR` override the data and log
roots for service tests and isolated runs. The shell resolves the same roots,
prints them at startup, and reports them in diagnostics.

The desktop log records the shell version, data/log paths, service
start/ready/stop transitions, restart counts, and Tauri/plugin messages. The
service log records API requests and job activity. Neither contains secrets;
the service redacts bearer tokens before logging.

## Window state and single instance

The window-state plugin persists the main window's position, inner size,
maximized/fullscreen state, and visibility on `RunEvent::Exit`, and restores
them on the next launch. The configured minimum is 960 × 620; the default first
launch is 1280 × 820 and centered.

The single-instance plugin is registered before every other plugin. A second
launch focuses, unminimizes, and shows the existing `main` window instead of
starting a second shell or sidecar. Closing the window stops the Python service
before the process exits; verify with `Get-Process python` that no service
process remains.

## Tauri commands and boundaries

| Command | Purpose |
| --- | --- |
| `app_version` | Shell package version |
| `service_endpoint` | Loopback base URL, per-launch token, service version |
| `service_status` | Service status, endpoint summary (no token), error, restart count, log path |
| `restart_service` | Stop and restart the sidecar, resetting the crash budget |
| `app_diagnostics` | Versions, service status/error, OS/arch, data/log paths, desktop log, restarts |
| `open_path` | Open an absolute existing file or folder with its default handler |
| `reveal_path` | Show an absolute existing file in Explorer, or open a folder |

`open_path` and `reveal_path` reject empty, relative, or missing paths and pass
the path as a single process argument. They never invoke a shell or accept
URLs. The UI is responsible for presenting paths returned by the service; it
does not construct filesystem paths on its own.

The updater plugin is compiled but initialized only in non-debug builds. The
configuration has no endpoint, public key, or updater artifacts until M10.3,
when the release key and GitHub endpoint are added. Adding an updater
permission to a capability before then would expose a nonfunctional command.

## Security rules

### CSP

Production:

```text
default-src 'self';
connect-src 'self' ipc: http://ipc.localhost http://127.0.0.1:*;
img-src 'self' data: blob: http://127.0.0.1:*;
style-src 'self' 'unsafe-inline';
font-src 'self' data:;
script-src 'self';
object-src 'none'; frame-ancestors 'none'; base-uri 'self'
```

Development adds only the Vite origin:

```text
connect-src ... http://localhost:1420 ws://localhost:1420;
img-src ... http://localhost:1420;
style-src ... http://localhost:1420;
font-src ... http://localhost:1420;
script-src ... 'unsafe-eval' http://localhost:1420
```

Do not add a wildcard remote host, `unsafe-inline` scripts, or remote frames.
All service traffic is loopback; cover and EPUB images are streamed from the
service, not loaded from the public internet.

### Capabilities and command surface

`desktop/src-tauri/capabilities/default.json` is scoped to the `main` window and
grants only `core:default`. Add a plugin permission only when a screen uses
that plugin; prefer a custom command when the shell can keep the operation
narrower. Application commands are allowlisted in `generate_handler!` and must
stay inside the service-lifecycle, paths, updater, diagnostics, and OS
integration boundary.

### Release and secret rules

- Never commit the API token, updater signing key, cookies, libraries, chapter
  files, EPUBs, or generated release artifacts.
- The service token is generated per launch and passed only through the child
  environment.
- The updater is inert until M10.3. Do not add an endpoint or fake public key
  to make the debug build look complete.
- `docs/` remains ignored except the tracked decisions/support documents;
  chapter and book output never belongs in the repository.

## Diagnostics and recovery

The service-unavailable gate and the Settings screen expose:

- **Retry** / **Restart service** — calls `restart_service`.
- **Open logs** — reveals `desktop.log` in Explorer.
- **Copy diagnostics** — copies a plain-text report containing app and service
  versions, service status and restart count, service error, OS/architecture,
  data and log directories, desktop log path, and generation time.

`app_diagnostics` is also callable for support tooling. The diagnostics report
does not contain the bearer token or library contents.

Common failures:

| Symptom | Check |
| --- | --- |
| Service unavailable | Open logs; confirm `.venv\Scripts\python.exe` exists and starts the module; retry once |
| Handshake timeout | Look for a Python traceback in `desktop.log`; a missing dependency or occupied port will keep the service from printing the JSON line |
| `python.exe` survives app close | Rebuild the shell; shutdown must fall back to `taskkill /T /F` |
| Port 1420 in use | Stop the other Vite process; the desktop dev origin is fixed |
| WebView2 missing | Install the Evergreen WebView2 Runtime; the packaged installer bootstraps it |
| GNU link error | Use the pinned GNU toolchain and the rlib crate type; do not switch to MSVC for an ad-hoc build |
| Window opens off-screen | Delete `.window-state.json`; the plugin also clamps to a connected monitor |
| Stale UI schema | Run `npm --prefix desktop run api:types` and commit the generated diff |

## Service reference

The service is the same local API used by the CLI-independent library. Its
process prints one handshake line, binds loopback only, and serves the
generated OpenAPI document used to produce `desktop/src/api/schema.d.ts`.

### Authentication and CORS

Every route except `/api/health` requires:

```http
Authorization: Bearer <WNDOWNLOADER_API_TOKEN>
```

Missing, blank, or wrong tokens return `401` with the shared error envelope, a
`WWW-Authenticate: Bearer` header, and an `X-Request-ID`. Tokens are compared in
constant time and redacted from logs. Allowed browser origins are
`tauri://localhost` and `http://tauri.localhost`;
`http://localhost:1420` is added only when `WNDOWNLOADER_DEV=true`.

### API surface

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Unauthenticated liveness and version |
| GET | `/api/library` | List novels with chapter counts and filters |
| POST | `/api/novels/preview` | Fetch metadata/index and return a preview token |
| POST | `/api/novels` | Add from a `preview_token` or source `url` |
| GET | `/api/novels/{id}` | Novel detail |
| PATCH | `/api/novels/{id}` | Edit title, author, cover URL, update settings |
| DELETE | `/api/novels/{id}` | Delete the DB row and novel directory |
| GET | `/api/novels/{id}/chapters` | Paginated chapter rows and counts |
| POST | `/api/novels/{id}/check` | Enqueue an update check |
| POST | `/api/novels/{id}/download` | Enqueue a selected download |
| POST | `/api/novels/{id}/update` | Enqueue a delta update |
| POST | `/api/novels/{id}/rebuild` | Enqueue an offline EPUB rebuild |
| POST | `/api/novels/{id}/metadata` | Enqueue a metadata/cover refresh |
| GET | `/api/novels/{id}/epub` | Stream the stored EPUB |
| GET | `/api/novels/{id}/cover` | Stream the stored cover |
| GET | `/api/jobs` | List jobs, newest first, with status/novel filters |
| GET | `/api/jobs/{id}` | Job detail plus persisted per-job events |
| POST | `/api/jobs/{id}/cancel` | Cancel a queued job or request cooperative cancel |
| GET | `/api/events` | SSE service events (`after_id` resumes) |
| GET | `/api/events?poll=true` | JSON event batch and `last_id` |
| GET | `/api/events?once=true` | One SSE pass for tests/debugging |
| GET | `/api/settings` | Read every persisted setting |
| PATCH | `/api/settings` | Merge setting values |
| GET | `/api/system/paths` | Display paths without creating files |
| POST | `/api/system/shutdown` | Ask the service to exit |

Preview tokens are process-local, single-use, valid for 10 minutes, and capped
at 100 outstanding tokens. Job-enqueue routes return `202`; one novel may have
only one queued or running job.

### Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `WNDOWNLOADER_DATA_DIR` | `%LOCALAPPDATA%\WNDownloader` | Library database, novels, manifests, EPUBs |
| `WNDOWNLOADER_LOG_DIR` | `<data>/logs` | Service logs |
| `WNDOWNLOADER_API_TOKEN` | *(unset)* | Per-launch bearer token; without it only `/api/health` works |
| `WNDOWNLOADER_SERVICE_HOST` | `127.0.0.1` | Bind host; must be loopback |
| `WNDOWNLOADER_SERVICE_PORT` | `0` | Bind port; `0` requests a free port |
| `WNDOWNLOADER_DEV` | `false` | Allow the Vite dev origin |
| `WNDOWNLOADER_FEATURE_SCHEDULER` | `true` | Background daily-check tick |
| `WNDOWNLOADER_FEATURE_BROWSER_FALLBACK` | `true` | Allow Playwright fallback |
| `WNDOWNLOADER_FEATURE_RAW_CACHE` | `false` | Reserved raw-response cache (v2.1+) |

### Library layout

```text
%LOCALAPPDATA%\WNDownloader\
  library.db                 # SQLite, WAL mode
  library.db-wal
  library.db-shm
  logs\                      # desktop.log and service.log
  novels\<novel-id>\
    manifest.json            # CLI-compatible chapter identity/cache
    chapters\...             # saved chapter HTML
    cover.jpg                # optional local cover
    <title>.epub             # latest compiled EPUB
```

Database paths are relative to the library root. The service rejects absolute
paths, `..`, and any canonical path that escapes the root. Novel and job IDs
are UUID strings; chapters keep integer row IDs plus a stable
`(novel_id, source_chapter_id)` identity.

### Jobs, events, and updates

One serialized worker drains a durable queue of `check`, `download`, `update`,
`rebuild`, and `metadata` jobs. Queued jobs survive restart; a job that was
running when the service stopped is marked failed with a retryable
interrupted-by-restart error. Cancelling a queued job completes it immediately;
cancelling a running job is cooperative at chapter boundaries.

`GET /api/events` is SSE with `after_id` resume and a 1,000-event retention
window. `poll=true` is the fallback for clients that cannot hold a stream, and
the M6 client switches to polling after three SSE failures. Service event types
are `job_queued`, `job_started`, `job_finished`, `job_event`, and
`library_changed`. The client invalidates library, novel, chapter, and job
queries from these events.

Scheduled checks fetch metadata and the remote index only; they never fetch a
chapter page and never depend on a local manifest. Fenrir Realm has no remote
index, so it rejects manual checks with `unsupported_capability` and is skipped
by the scheduler while its next due time advances.

### Capability matrix

| Capability | Novelight | Fenrir Realm | Royal Road |
| --- | --- | --- | --- |
| Remote chapter index | Yes | No | Yes |
| Stable chapter IDs | Yes | No (sequential numbers) | Yes |
| Update check / delta download | Yes | No | Yes |
| Build-only rebuild | Yes | Yes | Yes |
| List-only preview | Yes | No | Yes |
| Volume filters | Yes | No | No |
| Locked-chapter filters | Yes | No | No |
| Fetch path | HTTP JSON API | Playwright + challenge wait | HTTP + optional Playwright fallback |

## Development checks

Python and service:

```powershell
.venv\Scripts\python.exe -m unittest
.venv\Scripts\python.exe scripts\quality_gate.py
```

Desktop:

```powershell
npm --prefix desktop run version:check
npm --prefix desktop run test
npm --prefix desktop run build
npm --prefix desktop run api:types
cargo test --manifest-path desktop/src-tauri/Cargo.toml
```

`npm run api:types` must leave no diff after regeneration. `cargo test` ignores
one integration test by default because it starts the repository `.venv` and
the real service; run it explicitly when validating the supervisor:

```powershell
cargo test --manifest-path desktop/src-tauri/Cargo.toml -- --ignored
```

The M6 close-out gate passed 530 Python tests (3 skipped, OK), 38 desktop tests
across 8 files, 17 Rust tests with 1 ignored, the production frontend build,
the version check, and the quality gate. Manual checks confirmed window state
restoration, one service across a second launch, and no surviving `python.exe`
after closing the window.

## Release status

- `v2.0.0-alpha.2` remains the latest tag and describes the service/API layer.
- M6 is committed without a tag. `v2.0.0-beta.1` is reserved for M8.6, after
  the feature-complete desktop UI.
- Packaging, the bundled service executable, installer validation, and updater
  signing remain M9–M10 work. Until then, `tauri dev` is the supported path.
