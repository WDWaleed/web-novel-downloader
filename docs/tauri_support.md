# WNDownloader Service — development handshake

Status: **M5 SQLite library and local API**, the second `v2.0.0` desktop
prerelease.

The service is a local FastAPI process that sits between the Tauri desktop shell
and the existing Python scraping/EPUB code. M5 adds the SQLite library, the
authenticated loopback API, the durable job queue and event stream, and the
daily update checker/scheduler. The CLI, its flags, and all three source
adapters are unchanged. The desktop UI talks to this service only; it never
opens `library.db`, chapter files, or EPUBs directly.

## Run the service

The Rust supervisor generates a random per-launch token, sets
`WNDOWNLOADER_API_TOKEN` in the child environment, and reads the port from
stdout. To run it by hand:

```powershell
$env:WNDOWNLOADER_API_TOKEN = "development-token"
.venv\Scripts\python.exe -m service.wndownloader_service
```

The process prints exactly one JSON line on stdout and sends logs and
diagnostics to stderr:

```json
{"event":"ready","host":"127.0.0.1","port":54321,"version":"2.0.0-alpha.2"}
```

The server binds only to a loopback address, prefers an ephemeral port, and
rejects non-loopback hosts. `POST /api/system/shutdown` requests a graceful
stop; `Ctrl+C` works as well.

## Authentication and CORS

Every route except `/api/health` requires:

```http
Authorization: Bearer <WNDOWNLOADER_API_TOKEN>
```

Missing, blank, or wrong tokens return `401` with the shared error envelope, a
`WWW-Authenticate: Bearer` header, and an `X-Request-ID`. If no token is
configured, every non-health route returns `401` rather than becoming
unauthenticated. Tokens are compared in constant time and redacted from request
logs.

Allowed browser origins are `tauri://localhost` and `http://tauri.localhost`.
`http://localhost:1420` is added only when `WNDOWNLOADER_DEV=true`.

## API surface

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Unauthenticated liveness and version |
| GET | `/api/library` | List novels with chapter counts and filters |
| POST | `/api/novels/preview` | Fetch metadata/index and return a preview token |
| POST | `/api/novels` | Add from a `preview_token` or a source `url` |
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
at 100 outstanding tokens. A token is consumed only after a successful insert,
so a failed add can be retried. Adding the same `(source, source_novel_id)`
twice returns a `conflict`.

Job-enqueue routes return `202` with a job row. One novel may have only one
queued or running job; a second enqueue returns `conflict` with the active job's
ID. `download` accepts `start`, `max_chapters`, `volumes`, `include_locked`,
`force`, and `build`; `update` and `rebuild` accept `build`.

## Configuration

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

Paths are absolute after `ServiceConfig.from_env()`. Frozen builds resolve
`styles.css`, migrations, and `service/resources/` from `sys._MEIPASS`; source
checkouts resolve them from the repository. Neither path depends on the current
working directory.

## Library layout

```text
%LOCALAPPDATA%\WNDownloader\
  library.db                 # SQLite, WAL mode
  library.db-wal
  library.db-shm
  logs\                      # service logs
  novels\<novel-id>\
    manifest.json            # CLI-compatible chapter identity/cache
    chapters\...             # saved chapter HTML
    cover.jpg                # optional local cover
    <title>.epub             # latest compiled EPUB
```

Database `file_path`, `cover_path`, and `epub_path` values are relative to the
library root. Manifest paths are relative to the novel directory. The service
rejects absolute paths, `..`, and any canonical path that escapes the library
root. Novel IDs are UUID strings; chapter rows keep SQLite integer IDs and a
unique `(novel_id, source_chapter_id)` identity. Stable source chapter IDs, not
positional filenames, are the library identity.

Schema version 2 contains `novels`, `chapters`, `jobs`, `job_events`,
`settings`, `service_events`, and `schema_migrations`. Each migration applies
once; restarting the service does not reapply it, and a database from a newer
schema is never downgraded.

## Jobs and events

One serialized worker drains the durable queue. Jobs are `check`, `download`,
`update`, `rebuild`, or `metadata`, and `queued` rows survive a restart. A job
that was `running` when the service stopped is marked `failed` with a retryable
"interrupted by service restart" error. Claiming a job is atomic, so two
workers cannot run the same row.

Cancelling a queued job finishes it immediately as `cancelled`. Cancelling a
running job sets `cancel_requested`; the engine observes it at chapter
boundaries and the job finishes as `cancelled`. A cancellation is expected to
complete within two seconds for a fake or chapter-boundary job.

`job_events` stores the per-job detail returned by `GET /api/jobs/{id}`.
`service_events` is the bounded, monotonic stream used by the UI: the newest
1,000 rows are retained, and `GET /api/events` resumes from `after_id`. The SSE
stream sends `id:`, `event:`, and JSON `data:` frames and a ping comment when
idle; `poll=true` is the fallback for clients that cannot hold a stream.

## Scheduler and update checks

Each novel has `check_interval_minutes` (default 1,440 = 24 hours) and a
`next_check_at` timestamp. Adding a novel sets the first due time; the
scheduler ticks every 60 seconds, selects `auto_update` novels whose
`next_check_at` is due and that have no active job, and enqueues one durable
`check` job. It then pushes `next_check_at` forward by the interval with
±60 minutes of jitter, so restarts and cancelled checks cannot hot-loop.

A check fetches metadata and the source index only. It compares stable chapter
IDs with the database and reports `new`, `removed`, `reordered`, `reactivated`,
and `unchanged` IDs. It never fetches a chapter page and never reads the file
manifest, so a missing or corrupt `manifest.json` cannot fail a check. Removed
rows are retained with state `removed`; if a chapter reappears it is reactivated
rather than reported as new.

Results are stored on the novel as `up_to_date` or `updates_available` together
with the full diff JSON. A failed check records `check_failed` and retries after
the interval (with jitter). `auto_apply_updates` defaults to `false`; when it is
true and new IDs exist, the check enqueues a follow-up `update` job. Fenrir
Realm has no remote index, so a manual check returns `unsupported_capability`
and the scheduler skips it while still advancing its next due time.

## Package layout

```text
service/wndownloader_service/
  __init__.py        # version
  __main__.py        # python -m service.wndownloader_service
  config.py          # ServiceConfig, feature flags, bundle-safe resources
  context.py         # AppContext, lazy initialization, repositories
  db.py              # SQLite connection/migration runner
  models.py          # NovelRow, ChapterRow, JobRow, sync models
  repositories.py    # Novel/Chapter/Job/Event/Settings repositories
  file_store.py      # path-safe atomic file access
  run_service.py     # socket bind, handshake, uvicorn lifecycle
  main.py            # FastAPI factory, middleware, health, shutdown
  checks.py          # database-aware update checks
  scheduler.py       # due-novel tick
  worker.py          # durable worker and ServiceJobExecutor
  api/               # schemas, routes, errors, auth, streaming
  core/
    protocol.py      # SourceAdapter protocol
    types.py         # SourceCapabilities, NovelMetadata, ChapterRef, ChapterContent
    errors.py        # stable error envelopes and ChapterGap/EndOfSeries
    events.py        # JobEvent and EventSink
    engine.py        # download_selection, check_updates, update_new, rebuild
  sources/
    novelight.py     # Novelight adapter
    fenrirealm.py    # Fenrir Realm sequential adapter
    royalroad.py     # Royal Road adapter
service/resources/migrations/
  001_init.sql       # library schema v1
  002_service_events.sql
```

## Source adapter protocol

Every adapter exposes `name`, `capabilities`, `fetch_metadata(url)`,
`fetch_index(url, metadata)`, `plan_chapters(metadata, ...)`,
`fetch_chapter(ref)`, `parse_raw(raw, ref)`, and `close()`.

`plan_chapters()` owns source-specific selection:

- **Novelight / Royal Road:** an ordered slice of the remote index filtered by
  `volumes` and `include_locked`, then `start`/`max_chapters`.
- **Fenrir Realm:** a bounded sequential probe range because it has no remote
  index.

Adapters never print Rich output, never call `sys.exit`, and convert network or
parse failures into `ServiceError` subclasses.

## Capability matrix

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

## Engine

One `Engine` runs one job. Construct it with `library_root`, an optional
`job_id`, `progress=EventSink`, and `cancel=Callable[[], bool]`.

```python
from service.wndownloader_service.core.engine import Engine

engine = Engine(
    library_root=config.data_dir,
    job_id="job-123",
    progress=queue.put_nowait,
    cancel=lambda: job_state.cancel_requested,
)
result = engine.download_selection(
    "https://www.royalroad.com/fiction/204902/argent-wings",
    start=1,
    max_chapters=20,
)
```

Modes:

| Mode | Network | Output |
| --- | --- | --- |
| `download_selection` | Metadata, index, chapters | Chapters plus a selected-scope EPUB |
| `check_updates` | Metadata and index only | `ChapterDiff`, no writes and no chapter fetches |
| `update_new` | Metadata, index, new/incomplete chapters | New chapters plus a library-scope EPUB when every requested chapter succeeds |
| `rebuild` | None | EPUB from complete local manifest rows |

The service's scheduled and manual `check` jobs use `checks.py` instead of the
engine's manifest-based `check_updates`; both obey the same "no chapter page"
rule. `download`, `update`, `rebuild`, and `metadata` jobs use the engine or
adapter directly.

Cancellation is cooperative and checked at chapter boundaries. A cancelled
download returns `status="cancelled"`; a cancelled update retains the previous
EPUB. Fenrir Realm tolerates three consecutive missing chapters (`MAX_GAP`)
and stops immediately on an explicit end-of-series marker. Indexed sources
continue past individual failed chapters and report a `partial` result.
One adapter instance is created per job and closed in `finally`.

## Events

`JobEvent.to_dict()` is JSON-ready:

```json
{
  "event": "chapter_saved",
  "job_id": "job-123",
  "sequence": 12,
  "timestamp": "2027-01-23T12:00:00+00:00",
  "data": {"chapter_id": "4350007", "ordinal": 1, "title": "Chapter 1 - Ruin", "path": "chapters/chapter_0001.html"}
}
```

Sequence numbers are contiguous per job. Event names: `job_started`,
`metadata_resolved`, `index_resolved`, `chapter_started`, `chapter_saved`,
`chapter_skipped`, `chapter_failed`, `job_progress`, `job_completed`,
`job_cancelled`, `job_failed`. Every chapter ends with either `chapter_saved`,
`chapter_skipped`, or `chapter_failed`, followed by `job_progress`; the final
event is `job_completed`, `job_cancelled`, or `job_failed`.

Service event types currently include `job_queued`, `job_started`,
`job_finished`, `job_event`, and `library_changed` (with `added`, `updated`,
`deleted`, and `checked` actions). Persistence keeps the newest 1,000 service
events.

## Errors

The API and engine share one envelope:

```json
{
  "code": "challenge_required",
  "message": "Royal Road requires a browser challenge",
  "retryable": true,
  "details": {"url": "https://www.royalroad.com/..."}
}
```

Codes: `validation_error`, `not_found`, `conflict`, `unsupported_capability`,
`source_error`, `challenge_required`, `parse_error`, `filesystem_error`,
`job_cancelled`, `internal_error`. `ChapterGap` is a retryable `source_error`;
`EndOfSeries` is an engine control signal, not an API error. Authentication
failures also use `validation_error` with status `401`.

## Development checks

```powershell
.venv\Scripts\python.exe -m unittest tests.service -v
.venv\Scripts\python.exe -m ruff check service tests\service
.venv\Scripts\python.exe -m mypy service tests\service
.venv\Scripts\python.exe scripts\quality_gate.py
```

All service tests are offline. The live Novelight audit and live browser smoke
remain behind `WNDOWNLOADER_LIVE_TESTS=1`. A symlink-permission test skips when
the host disallows symlink creation.

## Handshake notes for M6+

- Reserve `127.0.0.1` with an ephemeral port; the Tauri shell reads the chosen
  port from the single stdout handshake line. Do not expose the service on a
  public interface.
- Pass the per-launch token in the child environment, never on the command line
  or in a URL. `/api/health` is the only unauthenticated route.
- The UI renders from `service_events`/SSE and per-job events; polling with
  `last_id` is the fallback. Do not parse Rich output or log lines.
- The desktop must not open `library.db` or chapter files directly. Use the API
  for library state, EPUB/cover streaming, and all mutations.
- EPUB builds use the bundled Pandoc and the bundle-safe `styles.css` path.
