# WNDownloader desktop — development and support

Status: **M9.4 browser challenge and profile management**, on top of the
`v2.0.0-beta.1` feature-complete desktop. M6 adds the Tauri shell, supervised
Python sidecar, React app shell, generated API client, and Windows integration.
M7 adds the library screen, add-novel preview flow, novel detail and virtualized
chapter list, and metadata/cover/update settings. M8.1 adds the Activity screen
with live job progress, per-chapter logs, polling fallback, and confirmed
cancellation. M8.2 adds manual update checks from the library and detail
screens, update counts and chapter diff previews, last-check errors with Retry,
update badges with an updates-available filter, and manual-only presentation for
Fenrir Realm. M8.3 adds one-click delta updates with a confirmation sheet,
atomic EPUB replacement, and partial-failure recovery through Retry failed or
Rebuild anyway. M8.4 adds full and selected EPUB rebuilds, a native Save a copy
dialog, Open EPUB and Reveal files actions, and EPUB size, chapter-count, and
last-built facts. M8.5 adds targeted retry for failed chapters, resume for
cancelled or interrupted jobs, restart recovery and manifest reconciliation,
safe failure diagnostics, and a browser-verification handoff for
`challenge_required` failures. M8.6 sets every manifest to `2.0.0-beta.1`, adds
the update/EPUB reference and A6 acceptance checklist below, and tags the
feature-complete desktop beta `v2.0.0-beta.1`. M9.4 adds the guided
visible-browser challenge flow and the Settings browser-profile panel for
Fenrir Realm and Royal Road; packaging, the bundled service, installer, and
auto-update remain M10 work.

The desktop app is a Windows-only Tauri 2 application. React never opens SQLite,
chapter files, covers, or EPUBs. It reads and mutates library state through the
local FastAPI service, and uses a small set of Tauri commands only for service
lifecycle, paths, diagnostics, and OS integration.

## Architecture

```text
React 19 renderer
  ├─ Tauri IPC: service endpoint/token, status, restart, diagnostics,
  │             open/reveal/save copy, app version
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

## Library, add, and edit guide

The Library screen is the app home. All reads and edits go through the local
service; the UI never opens library files directly.

### Library screen

- **Search** matches title, author, or slug after a 200 ms debounce. Press `/`
  outside an input to focus the search field. To move between novels with the
  keyboard, press Tab until a novel card has focus, then use ArrowRight or
  ArrowDown for the next loaded card, ArrowLeft or ArrowUp for the previous
  card, Home for the first loaded card, and End for the last loaded card.
  Press Enter to open the focused novel.
- **Filters and sort** cover all sources (Novelight, Fenrir Realm, Royal Road),
  status (Up to date, Updates available, Check failed, Not checked), and sort
  order (Recently updated, Recently added, Title A-Z, Last checked). The
  **Updates available** quick toggle applies the same status filter without
  opening the status menu. A no-match state offers **Clear filters**.
- **Views** switch between grid and list; the choice is stored under
  `wndownloader.library.view`. Lists load 60 novels at a time with **Load more**.
- Cards show the cover (streamed from the local service when `cover_path` is
  stored, otherwise initials), title, author, source/status badges, completed
  and total chapters, failed-chapter counts, and last-checked time. The summary
  counts updates available and failed checks. Loading, empty-library, no-match,
  and error-with-Retry states are included.
- Cards with changes show new, reordered, and removed counts from the stored
  check result, and failed checks show the last error message. **Check now** on
  a card queues a background check and shows a **Check queued** notice with a
  **View activity** link. Fenrir Realm cards show **Manual download only** with
  the capability note, and their **Check now** action is disabled.

### Add a novel

1. Choose **Add novel**, paste a full `http(s)` Novelight, Fenrir Realm, or Royal
   Road URL, and keep **Auto-detect** or pick the source explicitly.
2. Choose **Preview**. The service fetches metadata and the chapter index
   without saving a library record; the dialog shows cover, title, author,
   chapter count (Fenrir Realm's rendered-grid count when available, otherwise
   Unknown), language, description, and source capability notes. Preview tokens
   are single-use and expire after 10 minutes.
3. Review or adjust **Title** and **Slug** (lowercase letters, numbers, and
   single hyphens; the slug is stored in the database and does not change the
   desktop output folder or default EPUB filename). Toggle **Check for new
   chapters automatically** if desired; it is on by default and schedules
   roughly daily checks while the app is open.
4. Choose **Add to library**. Adding stores the row and indexed chapters; it does
   not download chapter files. Open the novel and use **Download missing** to
   fetch chapters.

If the novel is already in the library, the preview shows an **Already in your
library** warning instead of add fields, with **Open existing novel** linking to
its detail screen. Duplicate adds are also rejected by the service with
`existing_novel_id` and `existing_title`; duplicate merging is deferred to
`v2.1+`.

### Novel detail and chapters

The detail screen shows the cover, title, author, source link, status badge,
description, last/next check times, EPUB filename, size, chapter count, and
last-built time, chapter progress, and the action bar:

- **Check now** checks the source index (disabled for Fenrir Realm, whose
  rendered chapter grid provides no stable IDs or diff support). The detail
  screen shows the latest check result below the header: new, reordered,
  removed, reactivated, and unchanged counts; a chapter diff preview with
  volume/chapter references, titles, and old-to-new positions for reordered
  chapters; an up-to-date message when nothing changed; or the stored failure
  with its code and a **Retry** action. Fenrir Realm shows a manual-download-only
  panel with its capability note instead of check actions.
- **Download missing** downloads chapters that are not complete (disabled when
  nothing is missing).
- **Update** opens a confirmation sheet showing the known new-chapter count,
  estimated work (downloads plus one EPUB rebuild), the **All existing + new**
  rebuild rule (including retained removed chapters), and a previous-EPUB safety
  note. Starting the update checks for new chapters, downloads only new or
  incomplete chapters, skips complete IDs with valid cached files, and rebuilds
  the EPUB from all complete and retained removed rows ordered by ordinal.
  Requires an index with diff support and at least one indexed chapter. The
  rebuild writes a temporary EPUB and replaces the target only after Pandoc
  succeeds. If any new chapter fails, the job is marked **partial**, the
  previous EPUB is kept, and a failure sheet lists the failed chapters with
  **Retry failed** (requeues a delta update for the remaining chapters) and
  **Rebuild anyway** (explicitly rebuilds from all complete local chapters,
  including newly saved ones).
- **Rebuild EPUB** rebuilds the EPUB offline from every complete and retained
  removed chapter with a file, ordered by ordinal (enabled when at least one
  chapter is complete). When the job finishes, the detail screen reports the
  included chapter count; an empty result reports `no_chapters` and does not
  build.
- **Rebuild selected** opens a dialog for an inclusive start/end chapter
  ordinal range, a chapter-state filter (complete plus retained removed,
  complete only, or retained removed only), and an optional **Current remote
  chapters only** setting that excludes retained removed chapters. Retained
  removed chapters stay included by default; the current-remote-only option
  excludes them. The dialog validates whole-number bounds and start <= end
  before queueing, and shows API conflicts inline without closing the dialog.
  The action is enabled when any complete or retained removed chapter exists;
  rebuild actions stay disabled when none do.
- **Save a copy** opens the native Windows save dialog with the EPUB filename
  as the suggested name, copies the current EPUB to the chosen `.epub`
  destination, and reports where it was saved. Cancelling the dialog does
  nothing; a failed copy shows the error and leaves the library EPUB untouched.
  Saving over the current EPUB is rejected.
- **Open EPUB** opens the existing EPUB with the default handler; **Reveal
  files** opens the novel's folder in Explorer. Open EPUB resolves the
  library-relative EPUB path against the service-provided library root, and
  Reveal files builds the novel folder from the service-provided novels root
  and novel ID before calling the allowlisted Tauri commands.
- **Edit metadata** opens the metadata, cover, stylesheet, and settings dialog.

Queued actions show a confirmation with a **View activity** link. The chapter
list loads the full index in 500-row pages and virtualizes 44 px rows; it shows
ordinal, volume/chapter, title, state, size, downloaded time, and error, with
title search and state filtering.

### Edit metadata, cover, and update settings

Open **Edit metadata** from a novel detail screen.

- **Metadata:** Title (required), Author, Description, Language (BCP 47 tag such
  as `en` or `pt-BR`; blank becomes `en`), and EPUB filename (optional; defaults
  to the title-derived name). Saved metadata updates the library and detail
  screen immediately and is passed into the next EPUB download or rebuild.
- **Updates:** Auto-update, Auto-apply updates, and Check interval (Hourly, Every
  6 hours, Every 12 hours, Daily, Weekly; a stored non-preset value is shown as
  Every N minutes).
- **Cover:** Preview and badge show **Local override**, **Source cover**, or
  **No cover yet**. **Refresh from source** downloads the current source cover
  (enabled only when the novel has a cover URL), **Upload image** accepts JPEG,
  PNG, or WebP up to 5 MB, and **Remove override** deletes the local image and
  falls back to the cached source cover or initials. Precedence is local
  override > source cover > initials fallback.
- **EPUB appearance:** **Choose CSS file** accepts a `.css` file up to 1 MB and
  stores it as `novels/<novel-id>/styles/override.css`; **Reset to default**
  removes it and restores the bundled stylesheet. The badge shows **Custom
  stylesheet** or **Bundled stylesheet**.

Metadata, cover, and stylesheet edits are stored in the library and apply to
future EPUB builds; an existing EPUB is not regenerated automatically, so use
**Rebuild** on the detail screen after editing to refresh the EPUB file.

### Library acceptance checklist (A6)

Run `npm --prefix desktop run tauri dev` and confirm the service reaches
**Ready** before starting. Check each item and report any issue before the M7
close-out commit:

- [ ] **Add:** Add a novel from each available source (Novelight, Fenrir Realm,
  Royal Road) using **Add novel** > URL > **Preview** > **Add to library**.
  Confirm title, author, cover (or initials), source badge, chapter count
  (Fenrir Realm's rendered count when available, otherwise Unknown), and
  capability notes are correct. Re-preview one added URL and confirm the
  duplicate warning and **Open existing novel** link.
- [ ] **Search:** Search by title, author, or slug; confirm results narrow after
  the debounce. Press `/` to focus search. To move between novels, press Tab
  until a novel card has focus, then use ArrowRight/ArrowDown for the next
  card, ArrowLeft/ArrowUp for the previous card, Home for the first card, and
  End for the last card.
- [ ] **Filter and sort:** Combine source and status filters, switch sort order,
  toggle grid/list view, and confirm counts/badges/last-checked values. Confirm
  **Load more** appears when the library exceeds 60 novels.
- [ ] **Open detail:** Open a novel; confirm header metadata, cover, chapter
  counts, check/EPUB details, and chapter table render. Search and state-filter
  chapters, and confirm action buttons enable/disable as described above.
- [ ] **Edit metadata:** Change title, author, description, language, EPUB
  filename, auto-update/auto-apply, and interval; save and confirm the library
  and detail update.
- [ ] **Cover:** Upload a valid JPEG/PNG/WebP (confirm **Local override** badge
  and preview), try an invalid/oversized file (clear error), refresh from
  source if a source cover URL exists, then remove the override and confirm
  fallback.
- [ ] **Stylesheet:** Choose a `.css` file, confirm **Custom stylesheet**, then
  reset and confirm **Bundled stylesheet**.
- [ ] **Persistence:** Close the app (confirm no `python.exe` remains), relaunch,
  and confirm novels, edited metadata, cover override, stylesheet override, and
  grid/list preference persist.

Known M7 limits to expect: Fenrir Realm shows a rendered-grid chapter count when
the visible chapter grid loads, and stays Unknown for loading/unavailable or
legacy pages; Check now and Update remain disabled because rendered chapter
numbers have no stable IDs or diff support, and downloads use the parsed grid
or sequential probing fallback. Pagination and lazy loading were not observed in
the captured Fenrir grids, so the parser reads only the currently visible grid;
a paginated or lazy-loading series may be incomplete and is tracked as FF-08
for future support. Adding does not download chapters; duplicate merging and
configurable library location are deferred to `v2.1+`; metadata/cover/CSS
changes require Rebuild to update an existing EPUB.

## Activity and live job progress

The **Activity** screen shows job progress without opening a novel. It loads
the newest 200 jobs and groups them into:

- **Active** — running jobs, newest start first.
- **Queued** — waiting jobs ordered by priority, then creation time, with a
  `Queue #N` badge. The list resolves novel titles from the newest 200 updated
  novels and falls back to `Novel <id>` for older records.
- **Recent** — completed, partial, failed, and cancelled jobs, newest finish
  first.

Each job card shows its type (Download, Update check, Update, Retry chapters,
Rebuild EPUB, or Metadata refresh), status badge, linked novel, current step, percentage
progress bar, chapter count, elapsed time, ETA, and outcome counts (`saved`,
`cached`, `failed`) when available. Elapsed time ticks every second. While
running, ETA estimates remaining time from the average completed-chapter rate
once at least one chapter is done; a queued job shows `Waiting`, and a
cancelling job shows `Stopping after current chapter`.

### Live updates and fallback

The Activity screen subscribes to the single app-level service event stream.
While the sidecar is ready, the stream badge reports:

- **Live updates** over SSE, resuming with `after_id` after connect/reconnect
  and replaying the persisted service event log.
- **Polling fallback** after three stream failures; polling requests
  `/api/events?poll=true&after_id=...` with the last seen event ID.
- **Connecting to event stream** while opening/replaying, and **Event stream
  offline** if polling also fails.

Incoming `job_started`, `job_progress`, chapter events, and `job_finished`
frames patch the visible job card in place. The Activity screen does not rely
on jobs-list invalidation for progress, and existing invalidation rules remain
(`job_event` refreshes only that job detail, while queued/started/finished
events refresh the jobs list). A running job's card moves to Recent after its
terminal event, and terminal outcome counts come from the job's stored result
when present.

### Per-chapter log

Choose **Show log** on a card to open its collapsible chapter log; only one log
is expanded at a time. The screen loads the complete persisted event history
from `GET /api/jobs/{id}` using `after_id` and 500-row pages until a short page,
then merges and deduplicates those rows with live SSE frames by event sequence
and timestamp. Rows show local `HH:MM:SS` time, a readable chapter or outcome
message, and error styling for failed chapters or jobs. The log has loading,
empty, and error-with-Retry states and keeps up to 2,000 live SSE entries.

### Cancellation

Running and queued cards show **Cancel** until cancellation is requested. The
confirmation dialog calls `POST /api/jobs/{id}/cancel` only after the user
confirms and explains:

- a queued job is cancelled before it starts;
- a running job stops cooperatively at the next chapter boundary, so the
  current chapter may finish first; and
- completed chapters already saved stay in the library (and an existing EPUB is
  kept if a running update is cancelled).

While the request is in flight the dialog blocks closing and shows
`Cancelling…`; API errors stay in the dialog and can be retried by confirming
again. After success, a running job is patched locally and marked
**Cancelling** until its terminal `job_cancelled`/`job_finished` event arrives;
queued cancellation moves directly to Recent as **Cancelled**. A status notice
confirms what happened and reminds the user that saved chapters were kept.

### Retry, resume, and failure recovery

Failed job cards offer a recovery action based on their state:

- **Partial** jobs with failed chapter IDs show **Retry failed**, which calls
  `POST /api/jobs/{id}/retry` with only those `chapter_ids` and `build: true`.
- **Cancelled** jobs and jobs interrupted by a service restart show **Resume**,
  which queues the same job type and payload. Cached chapters and the manifest
  let the resumed job skip completed work, and an existing EPUB is retained.
- Other failed jobs show **Retry**, which resumes the same job type and payload
  or targets the failed chapters recorded for the novel.
- `challenge_required` failures show a browser-verification warning instead of
  a direct retry. **Verify in browser** opens the browser-verification dialog,
  which explains that the source requires manual verification, shows the
  stopped chapter and safe diagnostics, and never solves CAPTCHAs
  automatically. For Fenrir Realm and Royal Road the dialog offers **Open
  browser** (a visible browser opens on the source's own page using that
  source's persistent profile), waits with a five-minute countdown while the
  browser is open, and closes the browser and retries when the user chooses
  **I'm done, retry**; **Cancel** closes the browser and the dialog, and an
  expired countdown closes the browser and shows a timeout notice. **Retry when
  verified** stays available for users who verified elsewhere, and is the only
  action for sources without a browser profile (Novelight). Other source errors
  stay per-chapter and do not stop the rest of a job.

The novel detail screen shows **Retry failed** when failed or missing chapters
are recorded, retries only failed update chapters from the partial-failure
dialog, and shows the same challenge handoff and diagnostics for tracked jobs.
Retry queueing refreshes novel, chapter, and job queries, and a targeted retry
returns the novel to `up_to_date` only once no failed, missing, pending, queued,
or downloading rows remain.

Failure diagnostics are an allowlisted five-field block shown on failed cards,
detail notices, stored update-check errors, and the challenge dialog: job ID,
source, failing URL, error code, and service log path. **Open log** opens the
service log through the native `open_path` command. Diagnostics never include
cookies, headers, chapter prose, or response bodies. `job_finished` events carry
the same error envelope as failed jobs, so live Activity cards show recovery
actions without refetching.

Activity lists the newest 200 jobs; older jobs remain available through the
service API but are not shown in this screen.

### Update semantics and EPUB scope

**Check, confirm, update.** **Check now** (on a library card or the novel
detail screen) enqueues a background `check` job that diffs the remote index
against stored stable chapter IDs and reports new, reordered, removed,
reactivated, and unchanged counts plus a chapter diff preview; a no-change check
leaves the Up to date badge and library update counts unchanged, and a failed
check stores its error code and message with **Retry**. Novels with changes get
an update badge and the **Updates available** filter. **Update** opens a
confirmation sheet with the new-chapter count, estimated downloads plus EPUB
rebuild work, the **All existing + new** rebuild rule, and a note that the
previous EPUB is kept if anything fails. Confirming queues a delta `update`
job.

**Delta downloads.** The update job refreshes the remote index, compares
stable chapter IDs, skips complete chapters whose cached files still match the
manifest, and downloads only new or incomplete chapters in source order.
Removed chapters are never deleted from disk; they stay in the database as
`removed` rows and remain in the rebuild input. Reordered chapters keep their
source identity and are re-ordered by ordinal in the rebuilt EPUB.

**EPUB scope.** The desktop produces one omnibus EPUB3 per novel through
Pandoc (per-volume splits and alternate formats are `v2.1+`, FF-04). A rebuild
reads database rows whose state is `complete` or `removed` and that have a
stored file, ordered by ordinal — existing chapters, retained removed chapters,
and newly downloaded chapters together. **Rebuild EPUB** rebuilds that full
set; **Rebuild selected** narrows it with an inclusive start/end ordinal range,
a state filter (`all`, `complete`, or `removed`), and an optional
**Current remote chapters only** switch that excludes retained removed rows.
A selection that matches nothing returns `no_chapters` without building, and a
rebuild while another job is active for the novel returns a 409 conflict. The
compiled EPUB is written to a sibling temporary file and replaces the target
with an atomic `os.replace` only after Pandoc succeeds; failures remove the
temporary file and keep the previous EPUB. A successful build records the EPUB
size, chapter count, and last-built time (migration `004_epub_metadata.sql`),
shown on the detail screen. **Open EPUB** and **Reveal files** use the native
`open_path`/`reveal_path` commands, and **Save a copy** uses the native Windows
save dialog through the allowlisted `save_epub_copy` command. Metadata, cover,
or CSS edits are stored immediately but do not rebuild an existing EPUB until
the user runs a rebuild.

**Partial updates and recovery.** If any requested new chapter fails, the job
ends `partial`, the previous EPUB is kept, and the failed chapter IDs, titles,
and error codes are recorded. The detail screen offers **Retry failed**
(requeues only the failed chapter IDs with `build: true`) or **Rebuild anyway**
(explicitly rebuilds from all complete local chapters, including the newly
saved ones). Cancelling or interrupting an update also keeps the previous
EPUB; cancelled and interrupted jobs resume the same job type and payload so
cached chapters are skipped. A service restart marks a running job failed with
retryable `job_interrupted` diagnostics and reconciles chapters from the
manifest. Fenrir Realm has no stable remote chapter index, so **Check now** and
**Update** stay disabled and it is labelled **Manual download only**;
downloads and rebuilds still work.

### Update and EPUB acceptance checklist (A6)

Run `npm --prefix desktop run tauri dev` and confirm the service reaches
**Ready**. Use a real library or a fixture library; report any issue before the
M8.6 close-out commit:

- [ ] **Check:** On a Novelight or Royal Road novel, run **Check now**; confirm
  the queued notice, the result summary, and that a no-change check leaves the
  badge unchanged. On a novel with new chapters, confirm the new/reordered/
  removed counts, the chapter diff preview, the update badge on the library
  card, and the **Updates available** filter. On a Fenrir Realm novel, confirm
  **Check now** and **Update** are disabled with the **Manual download only**
  note.
- [ ] **Update:** Open **Update** on a novel with new chapters; confirm the
  confirmation sheet shows the new-chapter count, estimated downloads plus
  rebuild work, the **All existing + new** rule, and the previous-EPUB safety
  note. Confirm the job downloads only the new chapters (Activity log shows
  cached chapters skipped) and that the rebuilt EPUB contains all existing and
  new chapters in order when opened in an EPUB reader.
- [ ] **Partial failure:** With a fixture/source that fails one new chapter,
  confirm the job ends **Partial**, the previous EPUB is still openable, and
  the partial-failure sheet offers **Retry failed** and **Rebuild anyway**.
  Retry failed should download only the failed chapter; Rebuild anyway should
  rebuild from all complete local chapters including newly saved ones.
- [ ] **Cancel and retry:** Cancel a running download or update mid-way;
  confirm it stops at the next chapter boundary, completed chapters stay
  saved, the previous EPUB is retained, and **Resume** continues without
  re-downloading completed chapters.
- [ ] **Restart recovery:** Kill the service process while a chapter fetch is
  blocked; restart the app and confirm the job appears as retryable
  **Interrupted** with safe diagnostics (job ID, source, failing URL, error
  code, log path), that **Open log** works, and that **Retry** finishes only
  the unfinished chapters and rebuilds the EPUB.
- [ ] **Rebuild and retrieve:** Run **Rebuild EPUB** (confirm the completion
  notice with chapter count), **Rebuild selected** with an ordinal range and
  state filter, then **Open EPUB**, **Reveal files**, and **Save a copy**
  (including cancelling the save dialog and saving over the current EPUB being
  rejected). Confirm the detail screen shows EPUB size, chapter count, and
  last-built time.

## Browser challenges and profiles

Fenrir Realm and Royal Road each keep **one persistent Playwright profile** so
a human verification challenge only has to be solved once. Novelight has no
browser profile. Profiles are never copied or shared between sources, and the
service never opens a browser on its own, never solves CAPTCHAs, and never
automates a challenge.

### Guided challenge flow

When a job fails with `challenge_required`, the job error carries the stopped
chapter and the five-field diagnostics (including the source). The Activity
card and the novel detail notice open the **Browser verification required**
dialog, which:

- explains that the source stopped the job and that WNDownloader never solves
  CAPTCHAs automatically;
- shows the stopped chapter, error code, and safe diagnostics;
- offers **Open browser**, which asks the service to launch a visible browser
  on the source's own login page using that source's profile (the profile
  browser never navigates to arbitrary user URLs);
- waits while the browser is open, showing the browser state and a five-minute
  countdown; **I'm done, retry** closes the browser first and then retries the
  job, **Cancel** closes the browser and the dialog, and an expired countdown
  closes the browser and shows a timeout notice with **Open browser** available
  again;
- keeps **Retry when verified** for users who verified elsewhere; for a source
  without a browser profile (Novelight) it is the only retry action and the
  dialog says so.

Closing the profile browser before retrying matters: the profile folder is
locked while a browser uses it, and the retry job's own Playwright fallback
needs the same folder to reuse the saved verification state.

### Profile management in Settings

The Settings screen has a **Source verification profiles** panel with one row
per profile source (Fenrir Realm and Royal Road):

- **Path** — the profile folder, with a badge showing **Profile saved**,
  **Browser open**, or **Not created yet**.
- **Open browser** / **Close browser** — launches or closes the visible
  persistent browser for that source at its login page. The panel polls the
  service every two seconds while a browser is open, so closing the browser
  window manually updates the row.
- **Test profile** — probes the source page headlessly with this profile and
  reports **Profile OK**, **Verification needed** (still challenged), or
  **Test failed** with the reason. Disabled while the visible browser is open.
- **Reset profile** — opens a confirmation dialog that names the folder, warns
  that cookies and verification state for this source are deleted and that the
  action cannot be undone, and states that the other source's profile is not
  touched. Reset is only enabled when the folder exists and is rejected while
  the browser is open.

The service exposes the same operations over the loopback API (bearer token
required):

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/profiles` | All three sources with `supports_profile`, `path`, `exists`, `browser_open`, `login_url`, `timeout_seconds` |
| GET | `/api/profiles/{source}` | One source's profile state |
| POST | `/api/profiles/{source}/open` | Open the visible profile browser at the source login page |
| POST | `/api/profiles/{source}/close` | Close the visible profile browser (idempotent) |
| POST | `/api/profiles/{source}/reset` | Delete the profile folder; body `{"confirm": true}` is required |
| POST | `/api/profiles/{source}/test` | Headless probe returning `ok`, `status`, `message`, `checked_at` |

Errors use the standard envelope: `unsupported_capability` (409) for
Novelight or a source without a profile, `not_found` (404) for an unknown
source, `validation_error` (422) when reset lacks `confirm: true`, `conflict`
(409) when reset or test is requested while the browser is open, and
`browser_error` (503) when the visible browser cannot be launched.

### Challenge and profile acceptance checklist (A6)

Run `npm --prefix desktop run tauri dev` and confirm the service reaches
**Ready**. Use a real challenge if one appears, or the mocked flow covered by
the desktop suite; report any issue before the M9.5 close-out commit:

- [ ] **Challenge dialog:** Trigger a `challenge_required` failure (or the
  mocked flow). Confirm the **Browser verification required** dialog explains
  that a visible browser opens, states that CAPTCHAs are never solved
  automatically, and shows the stopped chapter, error code, and diagnostics.
- [ ] **Open browser:** Choose **Open browser**; confirm a visible browser
  window opens on the source's own page and the dialog shows the browser-open
  note with a countdown and **I'm done, retry**.
- [ ] **I'm done, retry:** Complete the verification in the browser, choose
  **I'm done, retry**, and confirm the browser closes, the job is retried, and
  the dialog closes. Cancel path: open the browser again and choose **Cancel**;
  confirm the browser closes and the dialog closes without retrying.
- [ ] **Profiles in Settings:** Confirm Fenrir Realm and Royal Road rows show
  distinct paths and states, **Open browser** and **Close browser** work for
  each source, and **Test profile** reports **Profile OK** or **Verification
  needed** with a message.
- [ ] **Reset confirmation:** Choose **Reset profile** on one source; confirm
  the dialog names that folder and says the other source's profile is not
  touched. **Cancel** must leave the folder intact; confirming removes only
  that source's folder and leaves the other source's folder in place.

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
| `save_epub_copy` | Copy an absolute existing `.epub` file to a user-chosen location through the native save dialog |

`open_path` and `reveal_path` reject empty, relative, or missing paths and pass
the path as a single process argument. They never invoke a shell or accept
URLs. `save_epub_copy` validates an absolute existing `.epub` source, sanitizes
the suggested filename, and opens the native Windows `GetSaveFileNameW` dialog.
Cancelling returns without copying. A chosen destination must be an absolute
`.epub` path in an existing folder and must differ from the current EPUB; the
copy is written to a sibling temporary file and replaced atomically with
`MoveFileExW`, removing the temporary file on failure. `open_path`,
`reveal_path`, and `save_epub_copy` use only `windows-sys` bindings in the Rust
shell; no dialog plugin permission is added to capabilities. The UI resolves the
library-relative EPUB path against the service-provided library root and builds
the novel folder from the service-provided novels root and novel ID before
calling these commands.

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
| GET | `/api/library` | List novels with chapter counts, source/status filters, and counts |
| POST | `/api/novels/preview` | Fetch metadata/index, return a preview token and duplicate details |
| POST | `/api/novels` | Add from a `preview_token` or source `url`, with optional title/slug |
| GET | `/api/novels/{id}` | Novel detail |
| PATCH | `/api/novels/{id}` | Edit metadata, EPUB filename, cover URL, update settings |
| DELETE | `/api/novels/{id}` | Delete the DB row and novel directory |
| GET | `/api/novels/{id}/chapters` | Paginated chapter rows and counts |
| POST | `/api/novels/{id}/check` | Enqueue an update check |
| POST | `/api/novels/{id}/download` | Enqueue a selected download |
| POST | `/api/novels/{id}/update` | Enqueue a delta update |
| POST | `/api/novels/{id}/rebuild` | Enqueue an offline EPUB rebuild, optionally by ordinal range, state, or current-remote-only |
| POST | `/api/novels/{id}/retry` | Retry failed/missing chapters or explicit `chapter_ids` |
| POST | `/api/novels/{id}/metadata` | Enqueue a metadata/cover refresh |
| GET | `/api/novels/{id}/epub` | Stream the stored EPUB |
| GET | `/api/novels/{id}/cover` | Stream the active stored cover |
| PUT | `/api/novels/{id}/cover/local` | Upload local cover override (raw JPEG/PNG/WebP, max 5 MB) |
| DELETE | `/api/novels/{id}/cover/local` | Remove local cover override and fall back to source |
| POST | `/api/novels/{id}/cover/refresh` | Fetch the current cover from the source URL |
| PUT | `/api/novels/{id}/css` | Store a per-novel EPUB stylesheet override |
| DELETE | `/api/novels/{id}/css` | Reset the stylesheet to the bundled default |
| GET | `/api/jobs` | List jobs, newest first, with status/novel filters |
| GET | `/api/jobs/{id}` | Job detail plus paginated persisted events (`after_id`, `limit`) |
| POST | `/api/jobs/{id}/cancel` | Cancel a queued job immediately or request cooperative cancel |
| POST | `/api/jobs/{id}/retry` | Retry failed chapter IDs from a job, or resume the same job type/payload |
| GET | `/api/events` | SSE service events (`after_id` resumes) |
| GET | `/api/events?poll=true` | JSON event batch and `last_id` |
| GET | `/api/events?once=true` | One SSE pass for tests/debugging |
| GET | `/api/settings` | Read every persisted setting |
| PATCH | `/api/settings` | Merge setting values |
| GET | `/api/system/paths` | Display paths without creating files |
| POST | `/api/system/shutdown` | Ask the service to exit |

Preview tokens are process-local, single-use, valid for 10 minutes, and capped
at 100 outstanding tokens. Job-enqueue routes return `202`; one novel may have
only one queued or running job. Adding a novel that already exists for the same
source returns a conflict envelope with `existing_novel_id` and
`existing_title` rather than merging. Cover uploads reject non-JPEG/PNG/WebP
bytes and payloads over 5 MB; stylesheet overrides reject blank content and
content over 1,048,576 characters. Novel responses include optional
`epub_size_bytes` and `epub_chapter_count` alongside `epub_updated_at`, recorded
whenever an EPUB is stored; clients show explicit unknown fallbacks for EPUBs
built before these fields existed. Rebuild requests accept optional `start`
and `end` ordinals (`>= 1`, inclusive), `state` (`all`, `complete`, or
`removed`), and `current_remote_only`; invalid ranges and `removed` combined
with current-remote-only are rejected with validation errors. Retry requests
accept an optional `chapter_ids` list (at most 1,000 values, trimmed and
deduplicated, with an empty list rejected) and `build` boolean; job retries
without explicit or recorded failed IDs resume the original job type and
payload. Active or unlinked jobs return conflicts, and a missing novel returns
not found.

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
    cover-local.<ext>        # optional user cover override (jpg/png/webp)
    cover-source.<ext>       # optional cached source cover
    styles\override.css      # optional per-novel EPUB stylesheet
    <filename>.epub          # latest compiled EPUB (title or epub_filename)
```

Database paths are relative to the library root. The service rejects absolute
paths, `..`, and any canonical path that escapes the root. Novel and job IDs
are UUID strings; chapters keep integer row IDs plus a stable
`(novel_id, source_chapter_id)` identity.

### Jobs, events, and updates

One serialized worker drains a durable queue of `check`, `download`, `update`,
`retry`, `rebuild`, and `metadata` jobs. Queued jobs survive restart; a job that
was running when the service stopped is marked failed with a retryable
`job_interrupted` error and five-field diagnostics, and the novel's chapters are
reconciled from its manifest so completed files are not downloaded again.
Cancelling a queued job completes it immediately; cancelling a running job is
cooperative at chapter boundaries. Failed chapters are persisted as each
`chapter_failed` event arrives, `job_finished` carries the error envelope for
failed jobs, and a targeted retry downloads only the requested chapter IDs,
retaining the previous EPUB until a successful build.

`GET /api/events` is SSE with `after_id` resume and a 1,000-event retention
window. `poll=true` is the fallback for clients that cannot hold a stream, and
the M6 client switches to polling after three SSE failures. Service event types
are `job_queued`, `job_started`, `job_finished`, `job_event`, and
`library_changed`. The client invalidates library, novel, chapter, and job
queries from these events. Job detail embeds persisted events; `after_id` and
`limit` (maximum 500) page through long logs, and Activity merges those pages
with live SSE frames. Cancelling a queued job finishes it immediately as
`cancelled`; cancelling a running job sets `cancel_requested` and is observed
only at chapter boundaries, emitting `job_cancelled` and `job_finished`.
Completed chapters stay saved, and cancelled updates retain any previous EPUB.
An update job diffs the source index against the manifest, downloads only new
or incomplete chapters in source order, and skips complete IDs with matching
cached files. When every new chapter succeeds it rebuilds the EPUB from
database rows whose state is `complete` or `removed` and that have a file,
ordered by ordinal; removed rows remain in the database and stay in the rebuild
input. Pandoc compiles to a sibling temporary EPUB and the target is replaced
with `os.replace` only after success, so a failed build leaves the previous
EPUB untouched and removes temporary files. Any failed chapter marks the job
`partial`, retains the previous EPUB, and records failed-chapter details in the
job result for retry or explicit **Rebuild anyway**; a retry update downloads
only chapters still missing from the manifest, while an explicit rebuild uses
all complete local chapters including newly saved ones. An empty rebuild
returns `no_chapters` instead of building. Rebuild selection narrows the same
database query with an inclusive ordinal range, an explicit state filter, or
current-remote-only (complete rows only); the default remains complete plus
retained removed rows with files in ordinal order. Stored EPUBs record file
size, chapter count, and build time through migration `004_epub_metadata.sql`,
and a successful rebuild result includes `epub_chapter_count` for the UI
notice. A concurrent rebuild for a novel with an active job returns the
standard conflict envelope.

Scheduled checks fetch metadata and the remote index only; they never fetch a
chapter page and never depend on a local manifest. The latest check outcome is
stored as `last_update_result` with `status` (`up_to_date`, `updates_available`,
or `check_failed`), timestamps, new/removed/reordered/reactivated/unchanged
entries and counts, and an optional `error` envelope with `code`, `message`,
`details`, and `retryable`. Manual checks use the same path as scheduled checks
and emit the usual job and `library_changed` events. Fenrir Realm's rendered-grid
index has no stable IDs or diff support, so it rejects manual checks with
`unsupported_capability` and is skipped by the scheduler while its next due
time advances. A `metadata` job refreshes stored metadata from the source and
caches the source cover without displacing a local override; cover and CSS
changes are passed into the next EPUB build or rebuild.

### Capability matrix

| Capability | Novelight | Fenrir Realm | Royal Road |
| --- | --- | --- | --- |
| Remote chapter index | Yes | Yes (visible rendered grid only) | Yes |
| Stable chapter IDs | Yes | No (sequential numbers) | Yes |
| Update check / delta download | Yes | No | Yes |
| Build-only rebuild | Yes | Yes | Yes |
| List-only preview | Yes | No | Yes |
| Volume filters | Yes | No | No |
| Locked-chapter filters | Yes | No | No |
| Fetch path | HTTP JSON API | Playwright + challenge wait | HTTP + optional Playwright fallback |

Fenrir Realm's index/count comes from the currently visible `div.grid-chapter`
entries only. All four captured series rendered their full free chapter list in
one visible grid with no pagination or "load more" control; anchors outside the
grid are ignored. Pagination and lazy loading remain unsupported and are
tracked as FF-08 in `docs/findings/future-features.md`; keep Check now and
Update disabled until page completeness and stable chapter identity are
verified.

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

Post-A6 gate evidence (2026-12-18): 595 Python tests (3 skipped, OK), 67
desktop tests across 12 files, 17 Rust tests with 1 ignored, the production
frontend build, the version check, the quality gate, and API type regeneration
with no diff. A6 follow-up commit `5c56e5f` resolves ISS-14–ISS-16 and IMP-10
with test stabilization in `3aa4f83`; the four rendered Fenrir captures are all
Ongoing, the loaded-empty fixture is synthesized, and unobserved
pagination/lazy-loading is tracked as FF-08.

M8.1 gate evidence (2026-12-18): 81 desktop tests across 14 files,
`tsc --noEmit`, and the Vite production build pass. Coverage includes a fake
100-chapter SSE job that updates progress, metrics, and cached chapters, then
cancels at a chapter boundary and moves to Recent, plus history pagination,
log deduplication, polling fallback, queued cancellation, and cancel-error
coverage.

M8.2 gate evidence (2026-12-19): 595 Python tests (3 skipped, OK) with ruff and
mypy clean, 98 desktop tests across 15 files, `tsc --noEmit`, and the Vite
production build pass. Coverage includes update-result parsing and diff
formatting, library-card and detail check queueing, additions/reorders/removals,
challenge and source failures with Retry, card error summaries, the Updates
available quick filter, Fenrir manual-only states, and no-change checks that
leave the Up to date badge unchanged.

M8.3 gate evidence (2026-12-19): 605 Python tests (3 skipped, OK) with ruff and
mypy clean, 101 desktop tests across 15 files, `tsc --noEmit`, and the Vite
production build pass. Coverage includes fake-source update integration (3
existing + 3 new chapters -> exactly 3 downloads and an ordered 6-chapter EPUB),
partial failure retaining the previous EPUB with failed-chapter details, retry
downloading only the failed chapter, explicit Rebuild anyway including newly
saved chapters, removed rows in ordinal order, atomic Pandoc replacement and
failure cleanup, the update confirmation and partial-failure desktop dialogs,
and `no_chapters` results.

M8.4 gate evidence (2026-12-20): 609 Python tests (3 skipped, OK) with ruff and
mypy clean, 112 desktop tests across 17 files, `tsc --noEmit`, the Vite
production build, 21 Rust tests with 1 ignored, and `version:check` pass.
Coverage includes full rebuilds with retained removed chapters, explicit
ordinal-range/state/current-remote-only selection filters, persisted EPUB
size/chapter-count/build-time metadata, a 1,000-chapter fixture seed and real
EPUB rebuild, empty-selection `no_chapters` and concurrent 409 conflicts,
empty-library and no-complete-chapter disabled actions, the Rebuild selected
dialog validation and payload, tracked completion notices with chapter counts,
EPUB facts display, native Open EPUB/Reveal files/Save a copy invocation with
library-relative path resolution and save cancel/error handling, and Rust
native save dialog validation and atomic copy helpers. Manual open in an
installed EPUB reader remains pending user acceptance.

M8.5 gate evidence (2026-12-22): 620 Python tests (3 skipped, OK) with ruff,
mypy, and compileall clean, 123 desktop tests across 19 files, `tsc --noEmit`,
the Vite production build, 22 Rust tests with 1 ignored, `version:check`, and
API type regeneration with no diff all pass. Coverage includes schema version 5
migration and job-table rebuild, cancel mid-download with cached resume,
restart recovery as retryable `job_interrupted` with manifest reconciliation,
targeted retry of only failed chapter IDs that clears partial update state,
challenge propagation with five-field diagnostics, retry endpoint
validation/conflicts, desktop retry/resume/challenge/diagnostics flows, and
allowlisted log opening. A runtime kill-service check terminated the service
process while a chapter fetch was blocked; restart recovered diagnostics and
chapter state from the manifest, and resume fetched only unfinished chapters
and rebuilt the EPUB. M8.5 does not tag `v2.0.0-beta.1`.

M8.6 gate evidence (2026-12-23): the offline Python suite passes **620 tests
(3 skipped, OK)** with ruff, mypy, and compileall clean (1,183 s; the
1,000-chapter fixture test dominates because the engine paces downloads at the
default source delay), the desktop suite passes **123 tests across 19 files**,
`tsc --noEmit` and the Vite production build pass, `cargo test` passes **21
tests with 1 ignored**, `version:check` passes at `2.0.0-beta.1`, and
`api:types` regenerates without a diff. The A6 update/EPUB checklist is above;
M8.6 tags `v2.0.0-beta.1` ("Feature-complete desktop beta").

M9.4 gate evidence (2026-12-23): the offline Python suite passes **632 tests
(3 skipped, OK)** with ruff, mypy, and compileall clean, the desktop suite
passes **134 tests across 21 files**, `tsc --noEmit` and the Vite production
build pass, `cargo test` passes **21 tests with 1 ignored**, `version:check`
passes at `2.0.0-beta.1`, and `api:types` regenerates without a diff. Service
coverage includes the profile list/open/close/reset/test routes, per-source
isolation, reset confirmation and conflict handling, launch failures, shutdown,
and a fake-browser challenge → wait → retry → success flow; desktop coverage
includes the guided challenge dialog (open browser, waiting, done-retry,
cancel, timeout, launch failure, unsupported-source fallback) and the Settings
profiles panel (list, open/close, test results, reset confirmation and API
errors, load retry). M9.4 does not tag a release; the A6 challenge/profile
checklist is above.

## Release status

- `v2.0.0-beta.1` is the latest tag and describes the feature-complete
  desktop: M6, M7, M8.1–M8.5, and the M8.6 close-out.
- M9.4 browser challenge and profile management is committed after
  `v2.0.0-beta.1` without a tag; M9.5 is the M9 close-out.
- `v2.0.0-alpha.2` describes the earlier service/API layer.
- Packaging, the bundled service executable, installer validation, and updater
  signing remain M10 work. Until then, `tauri dev` is the supported path.
