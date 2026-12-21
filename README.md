# 📖 WNDownloader — Web Novel → EPUB (Novelight, Fenrir Realm & Royal Road)

**WNDownloader** is a robust, configurable Python CLI tool that downloads web novel chapters from **Novelight** (`novelight.net`), **Fenrir Realm** (`fenrirealm.com`), and **Royal Road** (`royalroad.com`), cleans junk markup, watermarks, and advertisements, dynamically adapts volume and chapter hierarchies, auto-downloads cover images, and compiles novels into clean, beautifully styled EPUB3 ebooks using Pandoc.

---

## ✨ Features

- **Multi-Platform Support**:
  - **Novelight (`novelight.net`)**: High-speed direct extraction via Novelight's pagination and chapter JSON APIs (`/book/ajax/read-chapter/{id}`).
  - **Fenrir Realm (`fenrirealm.com`)**: Browser automation powered by Playwright with a persistent profile to navigate Cloudflare Turnstile anti-bot challenges and extract clean chapter prose, plus an optional [FlareSolverr](#flaresolverr-optional-recommended-for-fenrir-realm) backend that solves Cloudflare challenges in its own containerized browser (no visible browser windows).
  - **Royal Road (`royalroad.com`)**: Direct HTML extraction for fiction metadata, reading-order TOC, chapter prose, and navigation. If plain requests are blocked by Cloudflare, an opt-out Playwright fallback reuses a persistent Royal Road browser profile.
  - **Smart Dispatch (`--source auto`)**: Automatically detects the target platform directly from the URL.

- **Dynamic Metadata & Naming (No Manual Flags Needed)**:
  - Automatically fetches official title, author, synopsis/description, genres, tags, and status.
  - Automatically derives a clean, filesystem-safe novel slug and EPUB filename (e.g. `solo-leveling.epub`).
  - Embeds novel description and metadata directly into the EPUB3 metadata block.
  - User-provided CLI flags (`--title`, `--author`, `--epub-filename`) cleanly override auto-detected values when supplied.

- **Automatic Cover Image Fetching & Embedding**:
  - Automatically resolves and downloads the official cover image for Novelight, Fenrir Realm, and Royal Road novels.
  - Caches the cover image inside the novel's directory (`output/<novel-slug>/cover.<ext>`).
  - Automatically embeds the cover as the standard EPUB3 cover page via Pandoc without requiring manual `--cover` arguments.

- **Adaptive Volume Handling (No Artificial Volumes)**:
  - **Real Multi-Volume Novels**: Generates a 2-level nested Table of Contents (**Volume X** → **Chapters**), inserts volume title divider pages (`<h1>Volume X</h1>`), formats chapter headings as `Vol. X Ch. Y - Title` (`<h2>`), and compiles with `toc-depth: 2` and `split-level: 2`.
  - **Flat-Chapter Novels**: Flat novels (such as all Fenrir Realm and Royal Road novels, plus flat Novelight series) automatically compile into a clean 1-level TOC with `Ch. X - Title` headings (`<h1>`), `toc-depth: 1`, `split-level: 1`, and completely omit artificial "Volume 1" pages.

- **Isolated Per-Novel Directory Structure**:
  - Every novel is isolated under its own directory (`output/<novel-slug>/`).
  - Dedicated `output/<novel-slug>/pandoc_defaults.yaml`, `output/<novel-slug>/chapters/`, `output/<novel-slug>/cover.<ext>`, and `output/<novel-slug>/<novel-slug>.epub` ensure zero collisions or stale metadata when scraping multiple series.

- **Advanced Content & Watermark Cleaning**:
  - Strips obfuscated Novelight watermarks across homoglyphs, invisible symbols, zero-width spaces, and attached promotional notices while preserving authentic prose typography (curly quotes, em-dashes, ellipses).
  - Automatically strips redundant headers, banner ads, and navigation scripts.

- **Large-Novel Pandoc Compilation (1,000+ Chapters)**:
  - Generates a dedicated Pandoc defaults file (`pandoc_defaults.yaml`) per novel, bypassing Windows command-line argument limits (the 32,767 character limit) when compiling massive web novel series.

- **Resilience & Politeness**:
  - Automatic retries on rate limits (`429`) and server errors (`5xx`) with exponential backoff.
  - Rate limiting with randomized jitter (`--delay`, `--jitter`, or high-throughput `--fast`).
  - Royal Road challenge handling: typed detection, optional Playwright fallback (`--rr-fallback`), and a persistent browser profile for later chapters.
  - Automatic caching and resume: a saved chapter is skipped only when its source identity, complete state, byte size, and SHA-256 match `manifest.json`; truncated, stale, or reordered files are re-downloaded.
  - Graceful exit: `Ctrl+C` safely halts downloads and compiles whatever chapters have been downloaded so far.

- **Rich Terminal UI & Series Inspection (`--info`)**:
  - `--info` fetches and presents an overview table with synopsis, availability (free vs. locked chapters), and suggested download commands without downloading.
  - Real-time progress bar with chapter counts, volume/chapter indicators, elapsed time, and ETA.
  - Chapter list preview mode (`--list-only`) to inspect chapters without downloading (Novelight and Royal Road).

---

## Project phases

- **CLI v1.3.0:** Novelight, Fenrir Realm, and Royal Road downloads with manifest-validated resume, workflow enforcement, source-local pacing, shared browser/workflow layers, Pandoc EPUB output, machine-readable reports, update checks/delta downloads, and source-aware browser profile commands. The CLI remains the reference implementation and compatibility entry point; `scraper.py` and the flags documented below are the stable contract.
- **v2.0.0-alpha.2 (current):** SQLite library, authenticated loopback API, durable job queue, live event stream, and daily update checks with a background scheduler. The service stores `library.db` and novel files under `%LOCALAPPDATA%\WNDownloader`; the CLI and all three source adapters are unchanged. The Tauri desktop shell arrives in `v2.0.0-beta.1`.
- **v2.0.0:** Ship the local-first Tauri 2 desktop app, FastAPI service, and SQLite library with auto-update.
- The detailed desktop plan and audit findings are local-only planning documents (`docs/tauri_implementation.md`, `docs/findings/`) and are not published with the repository.

---

## 🚀 Requirements & Installation

### 1. System Dependency: Pandoc

Pandoc is required to generate EPUB files:

- **Windows** (winget):
  ```powershell
  winget install --id JohnMacFarlane.Pandoc
  ```
  Or download the installer from [pandoc.org](https://pandoc.org/installing.html).
- **macOS**: `brew install pandoc`
- **Linux**: `sudo apt install pandoc`

### 2. Python Environment & Dependencies

Requires **Python 3.13+**.

```powershell
# Clone or navigate to the project directory
mkdir "d:\WNDownloader"
cd "d:\WNDownloader"
git clone https://github.com/WDWaleed/web-novel-downloader.git .

# Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\activate

# Install Python dependencies (editable install from pyproject.toml)
pip install -e .

# Install Playwright browser engine (required for the Royal Road fallback, and for Fenrir Realm when not using FlareSolverr)
playwright install chromium
```

With `uv`, the equivalent is `uv sync` (add `--extra dev` for the quality gate).

Fenrir Realm downloads also work without a local Playwright browser when fetches are routed through [FlareSolverr](#flaresolverr-optional-recommended-for-fenrir-realm); otherwise the Playwright engine above is required for Fenrir Realm and the Royal Road fallback.

### 3. Quality Gate (Contributors)

Install the dev tools and run the full offline gate with one command:

```powershell
pip install -e ".[dev]"
python scripts/quality_gate.py
```

The gate runs `compileall`, `ruff check .`, `mypy .`, and `unittest`. CI runs the same checks on Windows and Ubuntu with Python 3.13. Playwright browsers are not installed in CI, and the default test suite makes no live site or browser requests.

### 4. Release Checklist (Maintainers)

1. Set `[project].version` in `pyproject.toml` and refresh `uv.lock` with `uv lock`.
2. Move the completed entries into a dated `CHANGELOG.md` section for that version.
3. Run the full gate: `python scripts/quality_gate.py`.
4. Validate version/tag alignment: `python scripts/release_check.py --tag vX.Y.Z`.
5. Create the tag and confirm it points at HEAD:
   ```powershell
   git tag vX.Y.Z
   python scripts/release_check.py --tag vX.Y.Z --require-at-head
   ```
6. Push the release commit and tag: `git push origin main --tags`.

---

## 🛠️ Usage

### Quick Start: Inspect Novel Info

Inspect novel metadata, availability, and description without downloading anything:

```powershell
# Novelight series
python scraper.py --info https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you

# Fenrir Realm series
python scraper.py --info https://fenrirealm.com/series/absolute-regression

# Royal Road fiction
python scraper.py --info https://www.royalroad.com/fiction/204902/argent-wings
```

`--source auto` (the default) detects the source from the URL. You can also force a source with `--source novelight`, `--source fenrirealm`, or `--source royalroad`.

### Quick Start: Download & Compile to EPUB

Simply pass the novel URL (positionally or via `--url`):

```powershell
# Scrape Novelight web novel
python scraper.py https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you

# Scrape Fenrir Realm web novel
python scraper.py https://fenrirealm.com/series/absolute-regression

# Scrape Royal Road fiction
python scraper.py https://www.royalroad.com/fiction/204902/argent-wings

# Preview Royal Road chapters without downloading
python scraper.py https://www.royalroad.com/fiction/204902/argent-wings --list-only
```

For Royal Road setup, fallback behavior, and troubleshooting, see [`docs/royalroad_support.md`](docs/royalroad_support.md).

WNDownloader will:

1. Detect the platform and fetch novel metadata (title, author, cover, description).
2. Download all free chapters into `output/<novel-slug>/chapters/`.
3. Auto-download the cover image to `output/<novel-slug>/cover.<ext>`.
4. Compile an EPUB into `output/<novel-slug>/<novel-slug>.epub`.

---

### Common CLI Options

| Argument           | Shorthand                      | Default       | Description                                                                    |
| ------------------ | ------------------------------ | ------------- | ------------------------------------------------------------------------------ |
| `URL`              | `--url`, `--book-url`          | `None`        | Novel URL on Novelight, Fenrir Realm, or Royal Road (positional or `--url`)    |
| `--info`           | `--fetch-info`, `--novel-info` | `False`       | Display novel overview, metadata, and chapter availability without downloading |
| `--source`         |                                | `auto`        | Target source: `auto`, `novelight`, `fenrirealm`, or `royalroad`               |
| `--start-chapter`  | `--start`, `-s`                | `1`           | 1-based start offset in the chapter list (chapter number for Fenrir Realm)     |
| `--max-chapters`   | `--chapters`, `-n`             | `0`           | Maximum number of chapters to download (`0` = all available)                   |
| `--fast`           |                                | `False`       | Fast download mode (`0.1s` delay, `0.05s` jitter)                              |
| `--delay`          | `-d`                           | `0.5`         | Base delay in seconds between chapter requests (Fenrir Realm/Royal Road: `1.5`) |
| `--jitter`         |                                | `0.2`         | Random variation (+/- seconds) added to delay (Fenrir Realm/Royal Road: `0.5`)  |
| `--rr-fallback`    | `--no-rr-fallback`             | `True`        | Use Playwright when Royal Road returns a challenge page                        |
| `--rr-headless`    | `--no-rr-headless`             | `False`       | Run the Royal Road fallback browser headless                                   |
| `--flaresolverr`   |                                | `None`        | Route Fenrir Realm fetches through the FlareSolverr instance at this URL (env: `FLARESOLVERR_URL`; the flag wins over the env var) |
| `--flaresolverr-session` |                            | `wndownloader` | FlareSolverr session name used to persist cookies between fetches (env: `FLARESOLVERR_SESSION`) |
| `--free-only`      |                                | `True`        | Only download free (unlocked) chapters (Novelight)                             |
| `--include-locked` |                                | `False`       | Attempt to download locked/premium chapters (Novelight)                        |
| `--volumes`        |                                | `None`        | Comma-separated volume numbers to download, e.g. `1,2,3` (Novelight)           |
| `--output-dir`     | `-o`                           | `output`      | Root output directory; automatically subfolders per novel slug                 |
| `--epub-filename`  |                                | `<slug>.epub` | Custom EPUB filename (defaults to sanitized novel title)                       |
| `--title`          |                                | Auto          | Custom EPUB book title metadata (defaults to fetched novel title)              |
| `--author`         |                                | Auto          | Custom EPUB author metadata (defaults to fetched novel author)                 |
| `--cover`          |                                | Auto          | Custom path to book cover image (defaults to auto-downloading official cover)  |
| `--css`            |                                | `styles.css`  | Path to custom CSS stylesheet for EPUB e-reader styling                        |
| `--force`          |                                | `False`       | Force re-download of chapters and cover even if cached on disk                 |
| `--build-only`     |                                | `False`       | Skip downloading and compile the saved library EPUB (uses `manifest.json` metadata) |
| `--epub-scope`     |                                | `selected`    | EPUB contents: `selected` chapters from this run or the whole saved `library` (build-only defaults to `library`) |
| `--check-updates`  |                                | `False`       | Compare the manifest with the remote index and report new/removed/reordered chapters without fetching any |
| `--new-only`       |                                | `False`       | Download only new or incomplete chapters, then rebuild the EPUB from every retained and new chapter |
| `--report`         |                                | `None`        | Write a machine-readable JSON run report to this path (written even on failure or Ctrl+C) |
| `--profile-dir`    |                                | Source default | Override the selected source's persistent browser profile directory for this run |
| `--reset-profile`  |                                | `False`       | Delete the selected source's browser profile after confirmation, then exit |
| `--open-login`     |                                | `False`       | Open the selected source's browser profile, wait for a manual challenge/login, then close it |
| `--yes`            |                                | `False`       | Skip the `--reset-profile` confirmation prompt for non-interactive use |
| `--no-epub`        |                                | `False`       | Download and save HTML chapters without compiling into an EPUB                 |
| `--list-only`      |                                | `False`       | Display the chapter index table and exit (Novelight and Royal Road)            |
| `--verbose`        | `-v`                           | `False`       | Enable verbose debug logging output                                            |

Fenrir Realm and Royal Road resolve their own pacing defaults: `1.5s` delay / `0.5s` jitter normally, or `0.1s` / `0.05s` with `--fast`. Novelight keeps the shared `0.5s` / `0.2s` defaults. Explicit `--delay`/`--jitter` values always win.

#### Workflow capability matrix

| Capability        | Novelight | Fenrir Realm | Royal Road |
| ----------------- | --------- | ------------ | ---------- |
| `--build-only`    | Yes       | Yes          | Yes        |
| `--list-only`     | Yes       | No (use `--info`) | Yes   |
| `--volumes`       | Yes       | No           | No         |
| `--include-locked`| Yes       | No           | No         |
| `--check-updates` | Yes       | No           | Yes        |
| `--new-only`      | Yes       | No           | Yes        |
| browser profiles  | No        | Yes          | Yes        |
| `--start-chapter` | Yes       | Yes          | Yes        |
| `--max-chapters`  | Yes       | Yes          | Yes        |

Unsupported combinations fail before any network or browser work. `--build-only` performs no metadata, cover, or chapter fetches: it reads `manifest.json` or requires explicit `--title`/`--author` (and `--cover`, if the EPUB should embed one). Normal runs compile only the chapters selected by that run; pass `--epub-scope library` to compile every saved chapter. Background updates use `library`.

Fenrir Realm has no stable remote chapter index, so it rejects `--check-updates` and `--new-only` with an `unsupported_capability` error; its manifest identity is the sequential chapter number. Novelight has no browser profile, so it rejects the profile commands. FF-03 (batch queue), FF-04 (per-volume/alternate exports), FF-06 (cover URL override), and FF-07 (raw cache/reparse) remain scheduled for `v2.1+`.

v1.2.0 validates resume through `manifest.json`: filter changes, TOC reorders, partial writes, and stale files cannot silently produce a wrong EPUB. v1.3.0 adds atomic JSON run reports, manifest-based update checks and delta downloads, and source-aware browser profile commands. `scraper.py` remains the compatibility entry point; `cli.py` is the canonical implementation and `ui.py` owns terminal presentation.

---

### Examples

#### Download with High Throughput (`--fast`)

```powershell
python scraper.py "https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you" --fast
```

#### Download a Specific Chapter Range

```powershell
# Download 50 chapters starting from chapter 10
python scraper.py "https://fenrirealm.com/series/absolute-regression" --start 10 --max-chapters 50
```

#### Royal Road: Inspect, Preview, and Download

```powershell
# Metadata only (no download)
python scraper.py --info "https://www.royalroad.com/fiction/204902/argent-wings"

# Preview the reading-order chapter table
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --list-only

# Download the first five chapters and compile an EPUB
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --max-chapters 5

# Force requests-only behavior (no Playwright fallback)
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --no-rr-fallback
```

If Royal Road serves a Cloudflare challenge, a headed browser opens by default. Complete the check once; the persistent profile is reused for the remaining chapter requests. See [`docs/royalroad_support.md`](docs/royalroad_support.md).

#### Filter by Volume (Novelight Multi-Volume Novels)

```powershell
# Download only Volume 1
python scraper.py "https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you" --volumes 1

# Download Volumes 1 and 2
python scraper.py "https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you" --volumes 1,2
```

#### Resume an Interrupted Download

Cached chapters are detected through `manifest.json` and skipped only when the recorded source chapter ID, byte size, and SHA-256 all match; truncated, stale, or reordered files are re-downloaded instead of compiled:

```powershell
python scraper.py "https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you"
```

#### Rebuild EPUB from Existing Saved Files

Recompile an EPUB at any time without fetching from the web. Build-only reads `manifest.json` for title/author and compiles the whole saved library:

```powershell
python scraper.py "https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you" --build-only
```

If there is no manifest yet, pass `--title` and `--author` explicitly. Normal (non-build-only) runs compile only the chapters selected by that run; add `--epub-scope library` to include every saved chapter:

```powershell
python scraper.py "https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you" --max-chapters 10 --epub-scope library
```

#### Check for Updates and Download Only New Chapters

```powershell
# Report new, removed, and reordered chapters without fetching any chapter
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --check-updates

# Download only new or incomplete chapters and rebuild from the whole saved library
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --new-only
```

Checks compare stable chapter IDs in `manifest.json` with the remote index and never infer identity from file position. A check makes zero chapter requests. `--new-only` keeps the previous EPUB if a new chapter fails or the run is interrupted. Novelight and Royal Road support both modes; Fenrir Realm rejects them with an `unsupported_capability` error. `--check-updates`/`--new-only` cannot be combined with `--build-only`, `--info`, or `--epub-scope selected`; delta runs rebuild the `library` scope by default.

#### Machine-Readable Run Reports

```powershell
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --report "runs/argent-wings.json"
```

Reports use schema version 1 and are written atomically through a temporary file. They include the source, URL, mode, start/finish timestamps, counts, every chapter result, the EPUB path, and the update diff when applicable. Failed runs and Ctrl+C still write a valid report for completed work. Reports never contain Rich markup, secrets, cookies, or response bodies.

#### Manage Browser Profiles

```powershell
# Print the resolved profile path, open a headed browser, and wait for you
python scraper.py --source royalroad --profile-dir ".profiles/royalroad" --open-login

# Reset the selected source's profile after confirmation
python scraper.py --source royalroad --reset-profile

# Non-interactive reset (for scripts)
python scraper.py --source fenrirealm --reset-profile --yes
```

Each source has its own profile directory and profiles are never copied between sources. `--open-login` waits for a manual challenge or login, closes cleanly, and leaves the profile reusable for later downloads. `--reset-profile` refuses without confirmation unless `--yes` is passed. Novelight has no persistent browser profile and rejects these flags.

#### Provide Custom Metadata & Overrides

```powershell
python scraper.py "https://fenrirealm.com/series/absolute-regression" `
  --title "Absolute Regression: Definitive Edition" `
  --author "Custom Author" `
  --cover "my_custom_cover.jpg" `
  --epub-filename "absolute_regression_v1.epub"
```

### FlareSolverr (optional, recommended for Fenrir Realm)

[FlareSolverr](https://github.com/FlareSolverr/FlareSolverr) is a service that solves Cloudflare challenges (including Turnstile) in its own containerized browser and returns the rendered page HTML over a local HTTP API. WNDownloader can route Fenrir Realm chapter and series fetches through it instead of the local Playwright browser.

**Why use it:** the Playwright-only path can stall on Cloudflare Turnstile re-challenges in headless mode, and headed mode pops visible browser windows. FlareSolverr solves the challenge inside its own container, so downloads run unattended with no visible windows.

**Run it with Docker** (default port `8191`):

```powershell
docker run -d --name flaresolverr -p 8191:8191 ghcr.io/flaresolverr/flaresolverr:latest
```

**Usage:**

```powershell
# Route Fenrir Realm fetches through a local FlareSolverr instance
python scraper.py https://fenrirealm.com/series/absolute-regression --flaresolverr http://localhost:8191

# Use a named session (cookies persist between chapters)
python scraper.py https://fenrirealm.com/series/absolute-regression --flaresolverr http://localhost:8191 --flaresolverr-session my-session
```

The same settings can come from the environment: `FLARESOLVERR_URL` (equivalent to `--flaresolverr`; the flag wins over the env var) and `FLARESOLVERR_SESSION` (session name; default `wndownloader`). Both flags affect the Fenrir Realm (`--source fenrirealm`) download path only.

**Behavior notes:**

- **Session recovery:** transient failures (network errors, FlareSolverr error statuses, Cloudflare challenge pages) destroy the named session and retry with 2s/4s/8s backoff, hard-capped at 4 attempts per fetch. Deterministic failures (chapter not found / 404, wrong page shape, below-size responses) fail fast after a single attempt without retrying or resetting the session, so numbering gaps cost no retries and keep the cookie session intact.
- **Content validation:** fetched HTML must contain the reader-area marker, must not contain the Cloudflare "Verifying access" interstitial text, and must exceed a minimum size (chapter pages: 1,000 bytes; series pages: `/series/` marker and 10,000 bytes). Challenge pages served with HTTP 200 are rejected and retried with a fresh session, so junk is never saved as a chapter.
- **Fallback:** on any FlareSolverr failure the fetcher logs a warning and falls back to the Playwright browser path for that URL. When FlareSolverr is not configured, behavior is exactly as before (Playwright).
- **Abort on fetch failure:** if a chapter fetch fails on both backends, the run aborts with a non-zero exit code (2) and a clear message — no partial EPUB is compiled and labeled as success. Parser-determined end-of-series and `Ctrl+C` partial compile are unchanged.
- **Coverage check:** after the download loop, WNDownloader compares the downloaded chapters against the chapter list published on the series page — this also runs when the scraper stops on an explicit end-of-series marker, so a legitimate complete series still passes while only genuinely incomplete downloads abort. A complete download exits 0 as before; an incomplete download (for example, one stopped early by Cloudflare challenge contamination) exits non-zero with a clear error naming the expected vs actual chapter counts, and no partial EPUB is compiled — re-run to resume. The check is skipped for intentionally bounded runs (`--max-chapters` reached or an explicit `--start-chapter` range) and `Ctrl+C`-interrupted runs, which keep their current behavior (partial compile allowed); it is also skipped with a loud warning when the series page chapter list cannot be fetched or parsed.
- **Resume re-validation:** cached chapter files are re-validated on resume (minimum size plus a content marker); junk cached files — for example old Cloudflare challenge pages saved by earlier unvalidated fetchers — are re-fetched automatically instead of being trusted, so re-running to resume is safe even for previously poisoned download folders.
- **Known limitation:** `--info` remains Playwright-only; it does not use the FlareSolverr backend.

---

## 📂 Project Structure

```
WNDownloader/
├── pyproject.toml            # Project metadata, dependencies, dev extras, and tooling
├── uv.lock                   # Reproducible dependency lock file
├── config.py                 # Default settings, timeouts, and fallback configurations
├── utils.py                  # Shared helpers: source detection, slug extraction, output dir resolution
├── manifest.py               # Versioned chapter manifest, atomic writes, and cache validation
├── source_config.py          # Typed per-source identity, pacing, profile, and capability registry
├── results.py                # Typed chapter/run results and status rendering
├── fetcher.py                # HTTP requests, session management, retry logic, cover downloader
├── parser.py                 # Novelight HTML/JSON parser, metadata dataclasses, watermark removal
├── epub_builder.py           # Pandoc EPUB3 compiler, defaults generator, adaptive volume handler
├── report.py                 # Atomic schema-v1 JSON run reports
├── updates.py                # Stable-ID manifest diffing for update checks
├── profiles.py               # Source-aware browser profile inspection/reset/login
├── workflow.py               # Workflow validation plus shared run/cover/EPUB helpers
├── browser.py                # Shared persistent Playwright session
├── flaresolverr.py           # FlareSolverr client: session recovery and content validation
├── cli.py                    # Argument parsing, source dispatch, and exit codes
├── ui.py                     # Rich progress, tables, info panels, and logging
├── scraper.py                # Thin compatibility CLI entry point
├── styles.css                # Clean e-reader CSS typography and volume divider styling
├── scripts/                  # Quality gate, release validation, and maintenance tools
│   ├── quality_gate.py       # compileall + ruff + mypy + unittest
│   └── release_check.py      # Version/tag alignment check
├── novelight/                # Novelight scraping package
│   ├── __init__.py
│   ├── fetcher.py            # Book/index fetchers and URL normalization
│   ├── parser.py             # Compatibility re-export of the Novelight parser
│   └── scraper.py            # Novelight download/EPUB orchestrator
├── fenrirealm/               # Fenrir Realm scraping package
│   ├── __init__.py
│   ├── fetcher.py            # Playwright session & challenge handling + optional FlareSolverr routing
│   ├── parser.py             # Series overview info parser & chapter content extractor
│   └── scraper.py            # Fenrir Realm download orchestrator & sequential crawler
├── royalroad/                # Royal Road scraping package
│   ├── __init__.py
│   ├── config.py             # Selectors, timeouts, pacing, browser fallback settings
│   ├── fetcher.py            # requests fetcher, challenge detection, Playwright fallback
│   ├── parser.py             # Fiction metadata, TOC, chapter, navigation parsers
│   └── scraper.py            # Royal Road download/EPUB orchestrator, info, list-only
├── tests/                    # Comprehensive automated unit test suite
│   ├── test_adapter_contracts.py
│   ├── test_browser.py
│   ├── test_chapter_identity.py
│   ├── test_cli_split.py
│   ├── test_epub_builder.py
│   ├── test_fenrirealm_parser.py
│   ├── test_fenrirealm_scraper.py
│   ├── test_fetcher.py
│   ├── test_manifest.py
│   ├── test_novel_info.py
│   ├── test_parser.py
│   ├── test_profiles.py
│   ├── test_report.py
│   ├── test_results.py
│   ├── test_royalroad_parser.py
│   ├── test_royalroad_scraper.py
│   ├── test_scraper.py
│   ├── test_source_config.py
│   ├── test_updates.py
│   ├── test_watermark_batch.py
│   └── test_workflow.py
└── output/                   # Default storage root (per-novel isolated subdirectories)
    └── <novel-slug>/
        ├── chapters/         # Saved chapter HTML files (vol_XX/ or flat chapter_XXXX.html)
        ├── cover.<ext>       # Auto-downloaded novel cover image
        ├── pandoc_defaults.yaml # Novel-specific Pandoc compilation configuration
        └── <novel-slug>.epub # Compiled EPUB3 ebook
```

Royal Road output uses flat `chapter_0001.html`, `chapter_0002.html`, ... files in reading-order position, even when chapter titles skip numbers.

---

## 🧪 Running Tests

Run the full automated test suite with Python's built-in `unittest`:

```powershell
.venv\Scripts\python.exe -m unittest
```

The suite covers Novelight, Fenrir Realm, and Royal Road parsing, fetching, routing, EPUB assembly, challenge classification, fallback behavior, run reports, update checking, and profile commands. The default suite is offline and deterministic; set `WNDOWNLOADER_LIVE_TESTS=1` to include the live Novelight watermark audit.

---

## 📄 License

MIT License.
