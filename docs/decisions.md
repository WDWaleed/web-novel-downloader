# Decisions Log

## 2026-12-01 - M0.1 Royal Road reconnaissance baselines

### Context

- Milestone: M0.1 Record Royal Road reconnaissance.
- Sample fiction URL used for analysis:
  - https://www.royalroad.com/fiction/204902/argent-wings
- Sample chapter URL used for analysis:
  - https://www.royalroad.com/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin

### Verified URL patterns

- Fiction page:
  - /fiction/{fiction_id}/{fiction_slug}
- Chapter page:
  - /fiction/{fiction_id}/{fiction_slug}/chapter/{chapter_id}/{chapter_slug}
- Chapter links may be relative and should be normalized with base https://www.royalroad.com.

### Verified fiction-page extraction strategy

- Title selector (primary): h1
- Author selector (primary): h4 a[href^="/profile/"]
- Cover selector (primary): hero image nearest fiction title block
- Chapter list selector (primary): table tbody tr
- Chapter link selector (primary): a[href*="/chapter/"]
- Chapter URL fallback selector: tr[data-url]

### Verified chapter-page extraction strategy

- Chapter title selector (primary): h1
- Chapter content selector (primary): .chapter-content
- Next chapter selector strategy:
  - a[href*="/chapter/"] where visible text includes Next Chapter
- Previous chapter selector strategy:
  - a[href*="/chapter/"] where visible text includes Previous Chapter

### Notes from live sample

- Fiction TOC table for Argent Wings contained 21 rows/chapters in row order.
- Chapter body for chapter 1 was present in .chapter-content with stable paragraph structure.
- Next Chapter links appeared in both top and bottom chapter navigation sections.

### M0.1 acceptance evidence

- Selector and URL findings are now documented in this file and align with section 7 of the implementation plan.

## 2026-12-01 - M0.2/M0.3 user confirmations

### A0 legal and operational scope - resolved

- Tool usage is personal-use by a single operator.
- Scraping should remain capable and versatile, including aggressive operation when needed for reliability.
- No bypass-goal requirement was requested. (note from me: the tool should be capable of bypassing challenges intended to fend off bots. Which means bypassing is a requirement, just not currently. It must be planned and added later once this is complete.)
- Status: resolved by user confirmation.

### A1 default smoke validation URL - resolved

- Confirmed default smoke URL:
  - https://www.royalroad.com/fiction/204902/argent-wings
- Status: resolved by user confirmation.

### A4 changelog style and cadence - resolved

- Original format:
  - Keep an [Unreleased] section.
  - Keep dated/versioned entries for milestone releases.
- Status: resolved by user confirmation.
- Revision approved 2026-12-01 after M1: the minimal bullet format was rejected as vague and inadequate.
  - Required header: Keep a Changelog 1.1.0 + Semantic Versioning 2.0.0 links.
  - Each milestone gets a bold entry with milestone ID, title, and relevant commit hashes.
  - Nested bullets must name concrete files, functions, selectors, decisions (A/D IDs), commands, and test outcomes.
  - Deferred/scope-added work must be explicit (for example A2 → M9, D14).
  - Keep version comparison links at the bottom of CHANGELOG.md.
  - Appendix C of the implementation plan now carries this template.

## 2026-12-01 - M0 baseline gate and tracker deviations

### Unittest discovery gate

- Decision: Add tests/__init__.py so `python -m unittest` (no arguments) discovers the full test suite.
- Reason: tests/ was not a package, so default discovery reported 0 tests ("NO TESTS RAN" on the project venv), making the primary acceptance gate vacuous. pyproject.toml requires Python >=3.13, so acceptance runs should use .venv/Scripts/python.exe.
- Scope: test infrastructure only; no product behavior change.

### Tracker file remains local-only

- Decision: Update section 10 of docs/royal_royal_implementation.md in place without committing it.
- Reason: .gitignore intentionally ignores docs/ as local-only planning material. Force-adding the plan would change repository policy; docs/decisions.md is force-added because the plan explicitly requires committed decisions.

## 2026-12-01 - M1.3 A2 anti-bot fallback decision

### Decision

- Playwright fallback is deferred for the M1-M8 baseline; requests + BeautifulSoup remains the only fetch path.
- Challenge bypass is a confirmed post-M8 requirement and is tracked as milestone M9 (scope addition).
- M9 may reuse Playwright (already a project dependency) and the persistent-browser patterns in fenrirealm/fetcher.py.

### Reason

- User confirmed bypass capability is required later, not during the current Royal Road delivery.
- M4.2 challenge detection and classification is the natural integration point for a fallback.
- Deferring keeps M1-M8 deterministic and testable without a headed browser or manual challenge interaction.

### Consequences

- If requests receives an anti-bot/interstitial page during M1-M8, Royal Road fetch fails with a typed error (M4.2); there is no silent browser fallback.
- M9 branch and release mechanics are decided after the v1.1.0 merge at M8 completion.

### A2 acceptance evidence

- Status: resolved by user confirmation (defer; add M9 post-M8).

## 2026-12-01 - M4.3 Royal Road pacing integration point

### Decision

- M4.3 adds `resolve_pacing()` and `wait_between_chapter_requests()` in `royalroad/fetcher.py`, reusing the shared `sleep_with_jitter()` helper and `FAST_DELAY`/`FAST_JITTER` semantics.
- M5.1's chapter loop will call `wait_between_chapter_requests()` after each fetched chapter except the last.

### Reason

- The Royal Road chapter loop itself is introduced in M5.1; wiring pacing directly into a loop before it exists would duplicate or prematurely implement M5 orchestration.
- Keeping the pacing resolver in the Royal Road fetcher preserves source-local defaults while matching existing CLI fast-mode behavior.

### Consequences

- M4.3 tests verify source defaults, fast-mode defaults, explicit CLI overrides (including `0.0`), and delegation to the shared jitter sleep helper.
- No Novelight or Fenrir Realm pacing behavior changes.

## 2026-12-01 - M5 Royal Road orchestration decisions

### Decisions

- Chapter file names use the 1-based table-of-contents position (`RoyalRoadChapterMeta.ordinal`), not the numeric value in the chapter title. Royal Road titles can skip or renumber (the fixture's third row is "Chapter 20 - Stargazing"); position-based names keep saved files contiguous and let `get_saved_chapter_files()` order the EPUB deterministically.
- A detected challenge during the chapter loop stops the run immediately, retaining already-saved chapters for resume. Other per-chapter fetch/parse errors are recorded in the summary and skipped so one bad chapter does not discard the run.
- `--list-only` returns before output-directory creation, cover download, or chapter fetches.
- EPUB assembly remains M6.1 work; M5 only produces shared-pipeline chapter files.

### Reason

- These choices match the shared save/EPUB conventions and keep challenge failures fast in the approved no-fallback baseline.
- M5.3's info/list-only parity should be side-effect-free, matching the Novelight behavior of listing before download.

## 2026-12-01 - Release sequencing: Playwright fallback before v1.1.0

### Decision

- Supersede the post-M8 timing of A2/D14. Execute M6.1 (EPUB integration), then M9.1/M9.2 (fallback architecture and implementation), then the live M6.2 smoke, then M7/M8, then M9.3 validation evidence and the v1.1.0 tag.
- M9 is part of v1.1.0, not a v1.2.0 follow-up. Do not tag v1.1.0 while live Royal Road requests still return a challenge page.
- The M6.2 live sample run supplies the manual challenge-validation evidence for M9.3; a second live ask is unnecessary unless code changes after M6.2 invalidate it.

### Reason

- The M1-M5 pipeline is real and tested against captured HTML, but plain requests still receive Cloudflare HTTP 403. M6.2's "run a sample download" gate is unsatisfiable without the fallback, and releasing v1.1.0 as Royal Road support before M9 would ship a non-functional source.
- The architecture split (requests baseline plus later Playwright fallback) remains valid; only the release order changes.

### Consequences

- M9.1 now depends on M6.1; M9.3's manual evidence comes from M6.2.
- The tracker and milestone changelog labels move the v1.1.0 tag to M9 completion.
- No change to the M1-M5 requests-only baseline or Novelight/Fenrir behavior.

## 2026-12-01 - M9.1 Royal Road Playwright fallback architecture

### Decision

- Keep the Playwright fallback inside `royalroad/fetcher.py`; do not extract a shared browser helper in v1.1.0. Reuse the proven persistent-context pattern from `fenrirealm/fetcher.py` (Chrome channel first, bundled Chromium fallback, persistent profile, challenge polling) with Royal Road selectors and configuration.
- Use a separate `.rr_browser_profile/` directory so Royal Road cookies and challenge state never mix with Fenrir Realm's `.browser_profile/`.
- Keep `fetch_fiction_page()` and `fetch_chapter_page()` requests-only by default. The Royal Road CLI enables the fallback by default for v1.1.0; `--no-rr-fallback` restores the requests-only behavior. This keeps direct API/test calls conservative while making the released CLI work live.
- Launch the browser lazily only after a typed challenge error from the requests path. Default to headed mode (`--rr-headless` opt-out) so a managed challenge can be solved once and persisted; automated tests mock the browser and never launch it.
- If the browser path also fails to produce a non-challenge page, raise the M4 typed error rather than returning challenge HTML.

### Reason

- Extracting a shared browser helper would touch the stable Fenrir Realm path for little benefit; source-local isolation is lower risk and matches the package boundary.
- The API-off/CLI-on split preserves the M4 tests and the requests baseline while avoiding a v1.1.0 release that cannot fetch live Royal Road pages.

### Consequences

- M9.2 adds the browser fetch functions and wires `--rr-fallback`/`--rr-headless` through the orchestrator, with mocked enabled/disabled tests.
- The M6.2 live smoke runs with the fallback enabled by default; `--no-rr-fallback` is the documented fallback to raw requests behavior.
- `.rr_browser_profile/` is git-ignored and must never be committed.

## 2026-12-02 - M6.2 Royal Road live smoke validation

### Evidence

- Command: `.venv\Scripts\python.exe scraper.py --source royalroad --start 1 --max-chapters 3 https://www.royalroad.com/fiction/204902/argent-wings`.
- Plain requests raised the typed challenge error for the fiction page and all three chapter requests; the default-enabled Playwright fallback completed each request. No manual challenge interaction was required in this run.
- Parsed 21 chapters and selected 3. Saved `chapter_0001.html`, `chapter_0002.html`, and `chapter_0003.html`, then built `output/argent-wings/argent-wings.epub` with 3 chapters, title `Argent Wings`, and creator `GhostReaper`.
- EPUB structure: `nav.xhtml`, title page, cover page, and `ch001.xhtml`-`ch003.xhtml` in order.
- User opened the EPUB and confirmed chapter order (Ruin -> Beliam -> On the Road), readable prose without ads/navigation junk, and correct cover/title/author rendering.

### Decision

- M6.2 acceptance passes.
- Per the amended sequencing, this live run also supplies the manual challenge-validation evidence for M9.3. Record the final M9.3 outcome after M8.

## 2026-12-02 - M8.2 Release readiness verification

### Verification

- Full suite: all tests passing.
- Novelight smoke: `python scraper.py --info https://novelight.net/book/shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you` exited 0 and rendered metadata plus download guidance.
- Fenrir Realm smoke: `python scraper.py --info https://fenrirealm.com/series/absolute-regression` exited 0 and rendered metadata plus download guidance.
- Royal Road smoke: `python scraper.py --list-only https://www.royalroad.com/fiction/204902/argent-wings` exited 0 and listed all 21 chapters in reading order.
- Royal Road end-to-end smoke from M6.2 produced a three-chapter EPUB and passed the user's manual checklist.
- README examples were corrected to use a currently valid Novelight URL, and `docs/royalroad_support.md` documents setup, fallback flags, pacing, output layout, and troubleshooting.

### Known limitations

- Playwright and its Chromium engine are required for Fenrir Realm and for the Royal Road challenge fallback. The Royal Road fallback defaults to a headed browser so a one-time Cloudflare check can be completed.
- Cloudflare behavior can change. If the browser path cannot reach non-challenge content, the run raises a typed challenge error and does not build an EPUB from the partial run.
- Royal Road chapter file names and EPUB ordering use the TOC position, not the number embedded in the chapter title.
- Novelight-only controls such as `--volumes`, `--free-only`, and `--build-only` are not implemented for Royal Road. Use `--start`, `--max-chapters`, `--list-only`, and `--no-epub` instead.
- Live smoke coverage depends on the external sites; the deterministic release gate is the full offline test suite plus the recorded manual EPUB validation.

## 2026-12-02 - M9.3 Challenge fallback validation

### Outcome

- The Royal Road CLI enables the Playwright fallback by default. The live M6.2 download and the M8.2 `--list-only` smoke both completed successfully: the requests path raised the typed challenge error, the fallback obtained the fiction/chapter pages, and the persistent `.rr_browser_profile/` was reused for subsequent requests.
- No manual challenge interaction was needed in these runs, but headed mode remains the default so a one-time Cloudflare check can be completed if it appears.
- The fallback preserves M4 behavior: enabled browser failures still raise typed `RoyalRoadChallengeError`, disabled fallback never launches the browser, and automated tests mock all browser calls. The full offline suite passes.
- The user confirmed the M6.2 EPUB checklist (ordering, readability, cover, title, author), satisfying the M9.3 manual acceptance.

### Known limitations

- Playwright plus an installed Chrome/Chromium engine is required for the fallback; `playwright install chromium` is the documented setup.
- Cloudflare behavior can change and may require an interactive check. If the browser cannot reach non-challenge content before the 60-second timeout, the run aborts with a typed error and does not build a partial EPUB.
- The browser fallback is slower than the requests path and is launched only after a detected challenge, not pre-emptively.
- Royal Road requests remain polite/serial; the fallback does not add parallel fetching.

## 2026-12-04 - Project rename and configurable library location

### Project identity

- Decision: Rename the project to **WNDownloader** (display) / `wndownloader` (package, slug, and identifiers). The project is not named after Novelight; Novelight is only the first supported source site.
- Novelight source references stay unchanged: `novelight.net` URLs, `--source novelight`, the `novelight` source adapter/package, parser/watermark logic, fixtures, and tests.
- Project identifiers: `pyproject.toml` distribution `wndownloader`; planned service package `wndownloader_service`; desktop identifier `com.wdwaleed.wndownloader`; default data root `%LOCALAPPDATA%\WNDownloader`; environment overrides `WNDOWNLOADER_DATA_DIR`, `WNDOWNLOADER_LOG_DIR`, and `WNDOWNLOADER_LIVE_TESTS`.
- Reason: the tool supports Novelight, Fenrir Realm, and Royal Road, so source-specific naming misrepresents the project and complicates desktop branding.

### Configurable library location (D30) — deferred to v2.1+

- Decision (deferred to v2.1+): the desktop library root will be user-configurable from Settings > Library location. v2.0.0 uses the default root and `WNDOWNLOADER_DATA_DIR` only. The default remains `%LOCALAPPDATA%\WNDownloader\`, containing `library.db`, `novels/`, and `cache/`; logs stay in `%LOCALAPPDATA%\WNDownloader\logs`.
- A small bootstrap `location.json` in the default app-data directory records a custom root. Resolution order is `WNDOWNLOADER_DATA_DIR` (tests/dev), then `location.json`, then the default root. If a custom root is unavailable, the app reports a recoverable error instead of silently creating an empty library at the default path.
- Changing location is a durable `relocate` job. It blocks while jobs are active, validates the target (absolute local path, writable, enough free space, not the install directory, not the same root), copies to a staging directory, verifies the SQLite integrity and chapter file hashes, atomically updates `location.json`, and restarts the service. The previous root is retained as a manual-cleanup backup; nothing is deleted automatically.
- The v2.1+ UI will also support switching to an existing valid WNDownloader library without merging. Merging two libraries, per-novel destination folders, network/removable targets, and automatic backup deletion remain out of scope for v2.0.0.
- The CLI is unchanged: `--output-dir` and `output/<slug>/` remain CLI-only concepts.
- Status: deferred to v2.1+ (Appendix E); `M7.4a` is not part of the v2.0.0 plan. The design is retained here and in D30 of `docs/tauri_implementation.md`; `M5.2` keeps `FileStore` root injection so relocation can be added without a rewrite.

## 2026-12-04 - M0.1 baseline and A0-A9 decisions

### Baseline

- Baseline commit before M0.1: `3e74482` (ISS-13 fix `7f48d0f`; project rename `114fd97`).
- Offline suite: passing, with the live Novelight watermark audit skipped in the default run.
- `tests/test_watermark_batch.py` now runs only when `WNDOWNLOADER_LIVE_TESTS=1`; the default suite makes no live `novelight.net` requests (D21).
- `scraper.py --help` reports `WNDownloader -> EPUB`.
- Identity confirmed: display name `WNDownloader`; package/slug `wndownloader`; desktop identifier `com.wdwaleed.wndownloader`; Novelight remains a source name, not the project name. Rename commit: `114fd97`.

### Toolchain verified on the development machine

- Windows 11 Pro 10.0.26200 x64; Windows 10 22H2 is the supported floor.
- Python 3.13.7 in `.venv`.
- Node 24.11.1; npm 11.6.2.
- Rust 1.99.1 stable, host `x86_64-pc-windows-msvc`; Cargo 1.99.1.
- Pandoc 3.8.3.
- WebView2 Runtime 158.0.4370.45.
- `gh` GitHub CLI is not installed; optional until M10.4.

### A0-A9 resolutions

- **A0:** Windows-only desktop v1; minimum Windows 10 22H2 / Windows 11 x64. Confirmed.
- **A1:** Bundle Pandoc; use installed Chrome/Edge for Playwright; offer an optional Chromium download instead of bundling Chromium. Confirmed.
- **A2:** Tray behavior and start-with-Windows are deferred to v2.1+. Confirmed as part of the v2.1+ deferrals.
- **A3:** Default library root `%LOCALAPPDATA%\WNDownloader\`, with `WNDOWNLOADER_DATA_DIR` override for dev/tests; runtime relocation and legacy `output/` import deferred to v2.1+ (D30). Confirmed.
- **A4:** Desktop updates publish on GitHub Releases at `WDWaleed/web-novel-downloader`; the updater private key is owned by WDWaleed and stored in GitHub Actions secrets plus an offline backup. Confirmed.
- **A5:** Publisher name `WNDownloader`; first desktop release `v2.0.0`; a simple placeholder icon is generated at M6.1 and can be replaced later. Confirmed.
- **A6:** The user runs the manual acceptance checklists at M2.7, M3.8, M7.6, M8.6, M9.5, M10.5, and M11.5. Confirmed.
- **A7:** Visible browser, human solves the challenge, the app waits and reuses the profile; no automated CAPTCHA solving. Confirmed.
- **A8:** The daily check notifies in-app only; it does not auto-apply downloads or rebuilds. Confirmed.
- **A9:** Three-release train confirmed: `v1.2.0` (all issues + improvements), `v1.3.0` (FF-01/FF-02/FF-05), then `v2.0.0-alpha.1` through `v2.0.0` desktop with auto-update. FF-03, FF-04, FF-06, FF-07, relocation, legacy import, tray/notifications, and backup/restore are deferred to v2.1+. Confirmed.

### Release train and tags

- `v1.2.0`: ISS-01 through ISS-13 plus IMP-01 through IMP-09.
- `v1.3.0`: FF-01 reports, FF-02 update checks, FF-05 profiles.
- `v2.0.0-alpha.1` -> `v2.0.0`: desktop service foundation through feature-complete release.
- Deferred to v2.1+: FF-03, FF-04, FF-06, FF-07, runtime library relocation, legacy `output/` import, tray/notifications, and backup/restore.
- `v1.1.2` is not tagged. The ISS-13 watermark fix rides in `v1.2.0`.

### Challenge boundary

- The app never solves CAPTCHAs. It opens a visible browser when a challenge appears, waits for the human to finish, and reuses the browser profile for later requests.

## 2026-12-11 - M0.2 close-out

### Toolchain correction

- M0.1 recorded `gh` as not installed. `gh` 2.106.1 is installed at `C:\Program Files\GitHub CLI\gh.exe`, but that directory is not on `PATH`. Use the full path or add it to `PATH`; it remains optional until M10.4.

### Release train re-confirmed

- `v1.2.0`: ISS-01 through ISS-13 plus IMP-01 through IMP-09.
- `v1.3.0`: FF-01 reports, FF-02 update checks, FF-05 profiles.
- `v2.0.0-alpha.1` -> `v2.0.0`: desktop service foundation through feature-complete release with auto-update.
- FF-03, FF-04, FF-06, FF-07, runtime library relocation, legacy `output/` import, tray/notifications, and backup/restore remain deferred to v2.1+.
- `v1.1.2` is not tagged; the ISS-13 fix rides in `v1.2.0`.
- No plan deviations beyond the `gh` path correction were found at M0 close-out.

## 2027-01-20 - M1 close-out

### Manifest identity and cache validity (ISS-01)

- `manifest.json` is versioned per novel and keyed by the source chapter ID: Novelight chapter ID, Royal Road chapter ID, or Fenrir sequential chapter number. Positional `chapter_XXXX.html` names remain the EPUB ordering mechanism; they are not the identity.
- A cached chapter is valid only when its record matches the current source/novel identity and has `state == "complete"`, the recorded byte size, and the recorded SHA-256. Truncated, mismatched, or stale files are re-downloaded instead of compiled.
- Chapter HTML is written to a temporary sibling and committed with `os.replace()`; a record becomes `complete` only after the replace succeeds. The manifest itself is written atomically.
- Novelight resolves ordinals against the full chapter index so `--include-locked` and `--volumes` cannot shift a cached file onto another chapter. Royal Road reconciles TOC reorders with a two-phase staged move that preserves cached files.
- Library-scope EPUBs still compile every saved chapter file in positional order; the manifest governs cache validity and identity, not the file enumeration.

### Workflow capabilities and EPUB scope (ISS-02, ISS-03, ISS-07, ISS-08, ISS-09)

| Capability | Novelight | Fenrir Realm | Royal Road |
| --- | --- | --- | --- |
| `--build-only` | Yes | Yes | Yes |
| `--list-only` | Yes | No (use `--info`) | Yes |
| `--volumes` | Yes | No | No |
| `--include-locked` | Yes | No | No |
| `--start-chapter` | Yes | Yes | Yes |
| `--max-chapters` | Yes | Yes | Yes |

- Unsupported combinations fail in `validate_workflow()` before any network or browser work.
- Build-only is a true offline rebuild: no metadata, cover, index, or chapter fetches. Metadata priority is explicit CLI values, then `manifest.json`, then source defaults; if no title resolves, the run requires `--title`/`--author` instead of borrowing another novel's metadata. An existing cover file is reused unless `--cover` is passed.
- `--epub-scope selected|library`: normal filtered runs compile only the chapters selected and saved by that run; build-only defaults to `library`; background/service updates use `library`; an explicit `selected` with build-only is rejected.
- `--start-chapter` must be at least 1, `--max-chapters` must be 0 (all) or positive, and every `--volumes` token must be a positive integer. A custom Novelight `--book-id` without `--url` requires explicit metadata and a non-default `--first-chapter-id`; `--info --book-id` uses the requested book.
- Tests: `tests/test_workflow.py`, `tests/test_adapter_contracts.py`.

### Fenrir correctness (ISS-04, ISS-05, ISS-10, ISS-11)

- Fenrir resolves source-local pacing inside the adapter: `1.5s`/`0.5s` normally, `0.1s`/`0.05s` with `--fast`; explicit `--delay`/`--jitter` always win.
- Parse and save failures are inside the per-chapter handler: the adapter records an Error row with the chapter URL and continues to the next chapter.
- The no-`<p>` fallback HTML-escapes decoded text, matching the Royal Road parser.
- Generic `404`/not-found pages are transient gaps, not end-of-series signals. `MAX_GAP` advances and later chapters are still fetched; only an explicit end marker stops the run.

### Source-aware cover fallback (ISS-06)

- `download_cover_image()` accepts an optional source `browser_context`, and shared code no longer imports `fenrirealm.fetcher._context`. Royal Road passes its active persistent context; Fenrir passes its active context explicitly.
- The Playwright path runs only after an HTTP 403 or an HTTP 200 HTML challenge. Cache hits, other HTTP failures, and network errors stay requests-only, and cover failures remain non-fatal warnings.

### Adapter contract suite (IMP-05)

- `tests/test_adapter_contracts.py` adds 8 offline tests with a table-driven matrix over Novelight, Fenrir Realm, and Royal Road: build-only, list-only, per-chapter error continuation, source-local pacing defaults, empty selection, and manifest cache identity.
- The suite uses patched adapter modules and fixtures only. The CLI subprocess cases cover `--help` exit 0 and unsupported flag combinations exiting 2 without a traceback.
- Fenrir has no index selection, so its empty-selection case fetches the start URL once to discover the explicit end marker; it saves and builds nothing.

### Regression coverage confirmation

| Issue | Offline regression coverage |
| --- | --- |
| ISS-01 | `test_manifest.py` (`TestManifestValidation`, `TestSyncIndex`, `TestChapterWritePath`); `test_chapter_identity.py` (`TestNovelightStableIdentity`, `TestRoyalRoadReorder`); `test_adapter_contracts.py::TestCacheIdentityContract` |
| ISS-02 | `test_workflow.py` (`TestBuildOnly`, `TestListOnly`, `TestFenrirListOnly`, `TestCapabilityValidation`); `test_adapter_contracts.py` (`TestBuildOnlyContract`, `TestListOnlyContract`, CLI subprocess) |
| ISS-03 | `test_workflow.py::TestEpubScope`; `test_adapter_contracts.py::TestBuildOnlyContract` |
| ISS-04 | `test_fenrirealm_scraper.py` (`TestFenrirPacing`, `TestFenrirPacingInLoop`); `test_adapter_contracts.py::TestPacingContract` |
| ISS-05 | `test_fenrirealm_scraper.py::TestFenrirErrorContainment`; `test_adapter_contracts.py::TestErrorContinuationContract` |
| ISS-06 | `test_fetcher.py` (403/HTML-challenge browser-context cases); `test_royalroad_scraper.py::TestRoyalRoadOrchestrator.test_cover_download_uses_active_royalroad_browser_context` |
| ISS-07 | `test_workflow.py::TestCapabilityValidation.test_start_and_volume_tokens_are_validated` and `.test_non_novelight_volumes_are_rejected`; CLI subprocess invalid-volume case |
| ISS-08 | `test_workflow.py::TestCapabilityValidation.test_custom_book_id_requires_explicit_metadata` and `.test_custom_book_id_info_uses_the_requested_book` |
| ISS-09 | `test_workflow.py::TestCapabilityValidation.test_start_and_volume_tokens_are_validated`; CLI subprocess `--start-chapter 0` case |
| ISS-10 | `test_fenrirealm_parser.py::TestFenrirRealmParser.test_no_paragraph_fallback_escapes_html` |
| ISS-11 | `test_fenrirealm_parser.py::TestFenrirRealmParser.test_is_end_of_series_false_on_generic_404` and related end-marker cases; `test_fenrirealm_scraper.py::TestFenrirGapHandling` |
| ISS-12 | `test_epub_builder.py::TestEpubBuilder.test_save_chapter_file_escapes_title_and_next_url` and `.test_save_chapter_file_escapes_volume_nested_title` |
| ISS-13 | `test_royalroad_parser.py::TestRoyalRoadWatermarkCleaning`; `test_clean_royalroad_watermarks.py::TestCleanRoyalRoadWatermarksScript`; `test_watermark_batch.py` remains the opt-in live audit |

- Final M1 evidence: `.venv\Scripts\python.exe -m unittest` -> all tests passing, with the live Novelight watermark audit skipped. The default suite makes no live site or browser requests.

### Deviations

- No deviations from the M1 plan beyond the documented Fenrir empty-selection nuance (one start-URL fetch to detect the end marker) and the existing source-local pacing split (Novelight `0.5s`/`0.2s`; Fenrir and Royal Road `1.5s`/`0.5s`).
- `v1.1.2` remains untagged; the ISS-13 watermark fix ships in `v1.2.0` after M2.7.

## 2027-01-21 - M2.5 module layout and M2.6 dependency source

### Module layout (IMP-04)

- `cli.py` owns argument parsing, source detection, adapter dispatch, and exit codes.
- `ui.py` owns Rich presentation, progress, summary tables, info panels, and logging setup.
- `novelight/` owns Novelight fetching (`fetcher.py`), the parser compatibility re-export (`parser.py`), and download orchestration (`scraper.py`). No module under `novelight/` imports Rich.
- `scraper.py` is a thin compatibility entry point. It re-exports `parse_arguments`, `scrape_novel`, `scrape_novelight`, the Novelight fetchers, and the UI helpers so existing imports and `python scraper.py` keep working.
- `tests/test_cli_split.py` verifies the thin entry point, canonical module identities, no-Rich boundary, both entry-point help flows, and every documented CLI example.

### Dependency source of truth (IMP-07, IMP-09)

- `pyproject.toml` is the dependency source; `uv.lock` is the reproducible lock. Runtime dependencies are `beautifulsoup4`, `playwright`, `pypandoc`, `requests`, and `rich`. The `dev` extra contains `mypy`, `ruff`, and `scalene`; tests use the standard-library `unittest` runner.
- `playwright-stealth` was removed after confirming that no code imports it. Fenrir persistence, Cloudflare challenge handling, and Royal Road fallback behavior are unchanged.
- `requirements.txt` and `requirements-dev.txt` were removed. Install with `pip install -e ".[dev]"` or, with uv, `uv sync --extra dev`.
- The project version is `1.2.0`. `scripts/release_check.py` validates the `pyproject.toml` version, `uv.lock` version, and tag alignment; README documents the maintainer release checklist.
- Exact test counts were removed from current-state documentation. Historical `CHANGELOG.md` entries keep their recorded counts.

### M2 close-out and v1.2.0 release

| Improvement | Delivery | Evidence |
| --- | --- | --- |
| IMP-01 | M2.4 `ceace72` | `workflow.resolve_run_context()`, `resolve_cover()`, and `finalize_epub()`; every adapter calls the shared finalizer; `tests/test_source_config.py` metadata/cover/EPUB matrices. |
| IMP-02 | M2.3 `23a78bb` | `browser.PersistentBrowserSession`; profile isolation, channel fallback, timeout, and idempotent close in `tests/test_browser.py`. |
| IMP-03 | M2.2 `93f9ca9` | `results.DownloadStatus`/`ChapterResult`/`RunReport`; plain status serialization and unchanged summary columns in `tests/test_results.py`. |
| IMP-04 | M2.5 `968851b` | `cli.py`, `ui.py`, and `novelight/`; 66-line `scraper.py` compatibility entry point; `tests/test_cli_split.py`. |
| IMP-05 | M1.5 `f9cdc10` | `tests/test_adapter_contracts.py` cross-adapter offline matrix. |
| IMP-06 | M2.1 `7fe2b7f` | ruff/mypy configuration, `.github/workflows/quality.yml`, and `scripts/quality_gate.py`. |
| IMP-07 | M2.6 `88c7bd7` | `pyproject.toml` runtime/dev dependencies, regenerated `uv.lock`, unused `playwright-stealth` removed, and `scripts/release_check.py`. |
| IMP-08 | M2.4 `ceace72` | `source_config.SourceConfig`/`SourceCapabilities`/`SOURCE_CONFIGS` and `resolve_pacing()`; registry and pacing parity in `tests/test_source_config.py`. |
| IMP-09 | M2.6 `88c7bd7` | Version `1.2.0`; README release checklist; stale current-state test counts removed while historical CHANGELOG counts remain. |

- ISS disposition: ISS-01 through ISS-13 are fixed and retain the offline regression coverage recorded in the 2027-01-20 table. ISS-01 and ISS-02 were the only High-severity findings; both have direct M1.1/M1.2 regression tests. No open high-severity audit issue remains. ISS-13 ships in `v1.2.0` because `v1.1.2` was not tagged.
- Final release evidence: `scripts/quality_gate.py` passes compileall, ruff, mypy, and the full offline suite (337 tests, 2 skipped). The skips are the opt-in live Novelight watermark audit and the live browser smoke. `scripts/release_check.py --tag v1.2.0 --require-at-head` passes after tagging, and the working tree is clean.
- Deviations: `requirements.txt` and `requirements-dev.txt` were removed rather than kept as generated constraints files; README documents the editable-install and `uv sync` paths. `scalene` moved from the runtime list to the `dev` extra, `scraper.py` was kept as a compatibility shim rather than deleted, and M2.2-M2.6 made no user-facing CLI flag or source behavior changes. The release date uses the planned 2027-01-21 commit date.

## 2027-01-21 - M3 close-out and v1.3.0 release

### FF dispositions

| Feature | Delivery | Evidence |
| --- | --- | --- |
| FF-01 update checks | M3.2 `ff16198` | `updates.ChapterDiff` diff over manifest stable IDs; `--check-updates` reports new/removed/reordered/incomplete with zero chapter fetches; `--new-only` downloads only new or incomplete chapters and rebuilds the library EPUB; `tests/test_updates.py`. |
| FF-02 machine-readable reports | M3.1 `7cd5b7d` | `report.py` schema v1 and `--report PATH`; atomic temp + `os.replace()`; source, URL, mode, timestamps, counts, chapter rows, EPUB path, optional update diff, and structured error; reports written in `finally`; `tests/test_report.py`. |
| FF-05 browser profiles | M3.5 `225caa5` | `profiles.py`; `--profile-dir`, `--reset-profile`, `--open-login`, and `--yes`; source-aware paths, reset confirmation, fake-browser open-login/close, and cross-source isolation; `tests/test_profiles.py`. |
| FF-03 batch queue | Deferred to v2.1+ | Not implemented in v1.3.0. |
| FF-04 per-volume/alternate exports | Deferred to v2.1+ | Not implemented in v1.3.0. |
| FF-06 cover URL override | Deferred to v2.1+ | Not implemented in v1.3.0. |
| FF-07 raw cache/reparse | Deferred to v2.1+ | Not implemented in v1.3.0. |

### Report and update-mode decisions

- The CLI owns report timing: `cli.scrape_novel()` records the start time and writes the report in a `finally` block, so completed work survives failures and `KeyboardInterrupt`; `main()` exits 130 on interruption. `resolve_mode()` reports profile commands before `check_updates`, `new_only`, build-only, list-only, and download modes.
- Reports stay JSON-only: no Rich markup, secrets, cookies, or response bodies. `finalize_epub()` records the built EPUB path, and delta runs that retain a previous EPUB record that existing path.
- Diffing compares stable IDs before `manifest.sync_index()`. Comparing after the sync would make reorder detection see the already-updated ordinals and report nothing. Reorder detection uses only the relative order of IDs present on both sides, so additions and removals alone are not reorders.
- `--new-only` defaults `--epub-scope` to `library`; an explicit `selected` scope is rejected because the rebuilt book must include chapters downloaded by earlier runs. `--check-updates` and `--new-only` reject `--build-only` and `--info`.
- Fenrir Realm rejects both update modes with `unsupported_capability` at parse time. Its manifest identity is the sequential chapter number, which provides no stable remote ID to diff and could silently treat renumbered chapters as new or removed.
- On a failed or interrupted `--new-only` run, the adapter skips the EPUB rebuild and retains the previous file; the report records the retained path and the error rows. On a zero-new-chapter delta run, no rebuild occurs and the summary reports the change set.

### Profile-command decisions

- Every profile command resolves exactly one source's directory from `SourceConfig.browser_profile` or `--profile-dir`. The selected source's fetcher session is retargeted with `set_profile_dir()` before launch; the other source's session is untouched, and no cookie or profile file is copied between sources.
- `--reset-profile` requires interactive confirmation and `--yes` for non-interactive use, and refuses protected paths (filesystem root, home directory, and current working directory). `--open-login` launches a headed persistent browser, waits for Enter, closes in a `finally`, and leaves the profile on disk for reuse.
- Novelight rejects `--profile-dir`, `--reset-profile`, and `--open-login` with `unsupported_capability` because it has no persistent browser profile. Profile commands are mutually exclusive and cannot be combined with build, list, update, or info modes.

### v1.3.0 release evidence

- Version `1.3.0` in `pyproject.toml` and `uv.lock`; tag `v1.3.0` message: "CLI update check, report, and profile features".
- Final release evidence: `scripts/quality_gate.py` passes compileall, ruff, mypy, and the full offline suite (**382 tests, 2 skipped, OK**). The skips are the opt-in live Novelight watermark audit and the live browser smoke; the default suite makes no live site or browser requests. `scripts/release_check.py --tag v1.3.0 --require-at-head` passes after tagging, and the working tree is clean.
- Deviations: update modes are not available on Fenrir Realm (documented above), `--new-only` always rebuilds the library scope rather than the selected scope, and profile commands are CLI-only until the M9 UI consumes the same `profiles.py` helpers. FF-03/04/06/07 remain deferred to v2.1+ as planned. The release date uses the planned 2027-01-21 commit date.

## 2027-01-22 - M4 close-out and v2.0.0-alpha.1 prerelease

### Service foundation decisions

- Service code lives under `service/wndownloader_service/` and is imported as `service.wndownloader_service.*`; its `core/` package is nested under the service package so the CLI root modules and the service boundary stay separate.
- `ServiceConfig` is frozen and resolves `%LOCALAPPDATA%\WNDownloader` through `platformdirs` by default, with `WNDOWNLOADER_DATA_DIR`, `WNDOWNLOADER_LOG_DIR`, `WNDOWNLOADER_SERVICE_HOST`, `WNDOWNLOADER_SERVICE_PORT`, and `WNDOWNLOADER_FEATURE_*` overrides. Resource lookups use the PyInstaller `sys._MEIPASS` root when frozen and never depend on the current working directory.
- M4 exposes only `/api/health` without authentication. Authentication, the SQLite library, the durable job queue, and the event stream remain M5 work; the engine is intentionally callable without HTTP so those layers can wrap it.
- Each engine job creates exactly one source adapter, closes it in a `finally`, and holds a process-wide source lock. A second source job fails with `conflict` instead of racing the sites or browser profiles; `rebuild` takes the same lock because it writes the EPUB and chapter files but creates no adapter.
- `download_selection` compiles the selected chapter scope. `update_new` and `rebuild` compile the manifest-scope library so the EPUB always contains every complete local chapter. A failed or cancelled update retains the previous EPUB; a cancelled download does not start a new build. This is the service counterpart of D9's partial-update rule.
- `check_updates` and `update_new` diff stable IDs before `manifest.sync_index()`, then sync ordinals. Fenrir Realm rejects both modes. The engine applies the CLI's `MAX_GAP = 3` tolerance only to sources without a remote index; indexed sources continue past individual chapter failures, and an explicit Fenrir end marker stops the run with `end_of_series`.
- The engine accepts a `NovelMetadata` value for `rebuild` and does not fetch covers. Cover acquisition and persisted per-novel settings belong to the M5 library and M7 metadata work; the engine passes an optional cover path to the existing EPUB builder.
- `pydantic` remains a declared service dependency for FastAPI request/response models in M5. M4 does not define API schemas beyond the health payload.

### Version and release evidence

- Version `2.0.0-alpha.1` in `pyproject.toml`, with the tag `v2.0.0-alpha.1`. `importlib.metadata` and `uv.lock` normalize the version to PEP 440 form `2.0.0a1`; `scripts/release_check.py` normalizes `-(alpha|beta|rc).N` spellings before comparing the lock and accepts prerelease tags.
- Final release evidence: `scripts/quality_gate.py` passes compileall, ruff, mypy, and the full offline suite (**441 tests, 2 skipped, OK**). The skips are the opt-in live Novelight watermark audit and the live browser smoke; the default suite makes no live site or browser requests. `scripts/release_check.py --tag v2.0.0-alpha.1 --require-at-head` passes after tagging, and the working tree is clean.
- Deviations: the service has no console entry point yet and is run through the FastAPI factory; `docs/tauri_support.md` is created as a local-only handshake document and will be force-added when the service becomes user-facing; the engine's cancelled-download policy skips the partial EPUB build instead of compiling on interrupt. The release date uses the planned 2027-01-22 commit date.

## 2027-01-23 - M5 close-out and v2.0.0-alpha.2 prerelease

### Library and schema decisions

- The SQLite database is `<data_dir>/library.db`; novel files live under `<data_dir>/novels/<novel-id>/`. Connection scope is one short-lived connection per repository operation, with WAL, `foreign_keys=ON`, a 5000 ms `busy_timeout`, `row_factory=sqlite3.Row`, and explicit `BEGIN IMMEDIATE` for writes. This keeps UI reads from blocking behind a long download transaction.
- `001_init.sql` follows section 7.4's field lists and indexes, with tighter `CHECK` constraints for source, job type/status, chapter state, and boolean fields. `002_service_events.sql` adds the bounded `service_events` stream used by the UI. The resulting schema version is 2; each migration applies once, and the service refuses a non-contiguous or newer schema.
- Novel and job IDs are UUID strings. Chapters keep integer row IDs plus a unique `(novel_id, source_chapter_id)` identity. Database `file_path`, `cover_path`, and `epub_path` values are library-root-relative; manifest paths stay novel-dir-relative, matching the CLI.
- `ChapterRepository.sync_index` reconciles by stable source ID before ordinal rewrites and reports added/removed/reordered/reactivated/unchanged. Removed rows are retained with state `removed` so a later rebuild can still include local files; a returning ID is reactivated rather than treated as new. `sync_from_manifest` imports completed local chapters.
- `FileStore` resolves every path against the canonical library root and rejects absolute paths, `..`, and escapes. Chapter, EPUB, and cover names are sanitized; writes go through a temporary sibling and `os.replace`.

### API and authentication decisions

- The per-launch bearer token comes from `WNDOWNLOADER_API_TOKEN`. `/api/health` is the only unauthenticated route. If no token is configured, every other route returns 401 instead of silently becoming open; comparison uses `hmac.compare_digest`, and request logs never include the token.
- The CORS allowlist is `tauri://localhost` and `http://tauri.localhost`; `http://localhost:1420` is added only when `WNDOWNLOADER_DEV=true`. Request IDs are echoed from `X-Request-ID` or generated, and every response carries the ID.
- The service binds loopback only and prefers an ephemeral port. `run_service` binds the socket before starting uvicorn so the single stdout handshake line can report the real port; logs go to stderr.
- Preview tokens are process-local, single-use, valid for 10 minutes, capped at 100 outstanding values, and consumed only after a successful insert. Add requests accept exactly one of `preview_token` or `url` plus `auto_update`, `auto_apply_updates`, and `check_interval_minutes`.
- Job-enqueue routes return 202. `JobRepository.enqueue` checks for an existing queued/running job for the same novel and inserts in one immediate transaction, so the scheduler and an API request cannot both queue work for one novel. Deleting a novel cascades chapters, detaches jobs, and removes the novel directory after containment checks.
- `GET /api/events` is SSE with `after_id` resume and a 1,000-event retention window; `poll=true` returns one JSON batch with `last_id`, and `once=true` makes one SSE pass for tests. Per-job detail remains in `GET /api/jobs/{id}`.

### Jobs, checks, and scheduler decisions

- One serialized worker drains the durable queue. Claiming is a single `UPDATE ... WHERE status='queued'`, so two workers cannot run the same row. Queued jobs survive restart; `running` jobs at startup are marked `failed` with a retryable "interrupted by service restart" error.
- Cancelling a queued job finishes it immediately as `cancelled`. Cancelling a running job sets `cancel_requested`; the engine observes it at chapter boundaries and the worker records the terminal cancellation.
- Scheduled and manual check jobs bypass `Engine.check_updates` and use `checks.py`. The engine's check reads the file manifest, but the service's source of truth is the database; bypassing the manifest means a missing or corrupt `manifest.json` cannot fail a check. Both paths still fetch metadata and the remote index only and never fetch a chapter page.
- Checks write `up_to_date` or `updates_available` plus the full diff JSON to the novel row and schedule `next_check_at` at `check_interval_minutes` �60 minutes of jitter. Failed checks record `check_failed` with the error envelope and schedule the same jittered retry. `auto_apply_updates` enqueues an update only when new stable IDs exist.
- The scheduler ticks every 60 seconds and only enqueues `auto_update` novels that are due and have no active job. It pushes `next_check_at` forward in the same tick. Sources without diff support (Fenrir Realm) are skipped and advanced rather than enqueued; a manual check returns `unsupported_capability`.
- `FeatureFlags.scheduler` now defaults to true, matching D8's daily-check cadence. `WNDOWNLOADER_FEATURE_SCHEDULER=false` disables the tick without disabling manual checks.

### Version and release evidence

- Version `2.0.0-alpha.2` in `pyproject.toml` and `uv.lock` (PEP 440 form `2.0.0a2`); tag message "SQLite library and local API".
- Final release evidence: `scripts/quality_gate.py` passes compileall, ruff, mypy, and the full offline suite (**527 tests, 3 skipped, OK**). The skips are the opt-in live Novelight watermark audit, the live browser smoke, and the symlink-permission test; the default suite makes no live site or browser requests. `scripts/release_check.py --tag v2.0.0-alpha.2 --require-at-head` passes after tagging, and the working tree is clean.
- Deviations: `002_service_events.sql` extends the v1 schema with the bounded UI stream; the polling fallback is a query flag on `/api/events` rather than a separate route; scheduled checks use `checks.py` instead of the engine's manifest-based check; Fenrir Realm is skipped by the scheduler because it has no remote index. The legacy `output/` importer (M5.7) remains deferred to `v2.1+` per Appendix E. The release date uses the planned 2027-01-23 commit date.

## 2027-01-24 - M6 close-out (desktop shell foundation)

### Desktop stack and toolchain decisions

- The desktop is Tauri 2 with React 19, TypeScript 5, Vite 7, npm, Tailwind 4, Radix, Lucide, React Router 7, and TanStack Query 5, matching the plan's stack pins. Resolved versions at close-out: `tauri 2.13.1`, Tauri CLI `2.13.1`, `@tauri-apps/api 2.13.0`, `tauri-plugin-updater 2.14.1`, `tauri-plugin-single-instance 2.5.5`, `tauri-plugin-window-state 2.5.1`, React Router `7.18.7`, TanStack Query `5.108.7`, `openapi-typescript 7.13.0`, Vitest `5.1.2`, and MSW `3.0.11`.
- `react-router` was corrected from an accidental 8.x install to `7.18.7`; the plan pins React Router 7, and the 8.x install was not an approved upgrade.
- The root `rust-toolchain.toml` pins `1.99.1-x86_64-pc-windows-gnu`, and the desktop library uses `crate-type = ["rlib"]`. GNU `ld` rejects the Tauri `cdylib` export-ordinal count on this toolchain. This is a temporary development deviation, not the final packaging decision: the app is Windows-only in v2.0.0, and the toolchain/crate type must be revisited before M10 packaging. MSVC is not required for development in M6.
- The Tauri identity is product `WNDownloader`, identifier `com.wdwaleed.wndownloader`, version `2.0.0-alpha.2`, NSIS `currentUser`, WebView2 `downloadBootstrapper`, and updater artifacts disabled. The updater configuration stays a placeholder (`endpoints: []`, empty `pubkey`) until M10.3; the updater plugin is compiled but initialized only in non-debug builds.
- No macOS/Linux or mobile targets are built. Tauri's mobile staticlib/cdylib crate types are intentionally omitted, which also keeps the GNU link within its export limit.

### Sidecar supervision decisions

- Development launches `.venv\Scripts\python.exe -m service.wndownloader_service` from the repository; packaged launches prefer the bundled service executable. The supervisor resolves paths without depending on the current working directory and logs the data and log roots at startup.
- The supervisor generates a 32-byte hex token, passes it only in `WNDOWNLOADER_API_TOKEN`, and exposes it to the renderer through `service_endpoint`. `service_status` and the `service-status`/`service-error` events never include the token.
- The handshake is exactly one JSON line on stdout with a 20-second timeout. A malformed, public, or non-ready handshake fails. A crash gets one restart after a one-second backoff; the next crash fails with a retryable `service_crashed` error.
- Graceful shutdown uses `POST /api/system/shutdown` with the bearer token, waits five seconds, then runs `taskkill /PID <pid> /T /F`. The venv `python.exe` launches the real interpreter as a child, so killing only the launcher would leave a service process behind.
- `desktop.log` (5 MiB × 3) captures shell, plugin, and service stderr output; `service.log` (5 MiB × 5) is the service's redacted file log. The Rust `log` crate is bridged into `desktop.log` during setup, and the shell logs its version and data/log paths.
- The single-instance plugin is registered before every other plugin so a second launch focuses the existing window instead of starting another sidecar. Window state is stored at `%APPDATA%\com.wdwaleed.wndownloader\.window-state.json`.
- Native `open_path`/`reveal_path` validate an absolute existing path and pass it as one process argument. They do not invoke a shell or accept URLs. Diagnostics are exposed through `app_diagnostics` and include app/service versions, service status/restarts, service error, OS/architecture, data/log paths, desktop log path, and generation time.
- `open_path`/`reveal_path` keep the original path spelling rather than `canonicalize()`: Windows canonical paths carry a `\\?\` verbatim prefix that Explorer does not accept as a CLI argument.

### CSP, capabilities, and frontend boundary

- The production CSP allows only the bundled frontend, Tauri IPC, and `http://127.0.0.1:*`; there is no wildcard remote host. The development CSP adds the fixed Vite origin `http://localhost:1420`, its WebSocket, and `unsafe-eval` without widening the production policy.
- `desktop/src-tauri/capabilities/default.json` is scoped to the `main` window and grants only `core:default`. No plugin permission is exposed to the renderer; application commands are allowlisted in `generate_handler!`.
- Tauri commands stay inside the service-lifecycle, paths, updater, diagnostics, and OS-integration boundary. The renderer never opens SQLite, chapter files, covers, or EPUBs directly and never loads remote content.
- `service_endpoint` is the only command that returns the bearer token. The token is held in renderer memory for the session and is never persisted in the UI or logs.

### Frontend data and design decisions

- `scripts/export_openapi.py` builds a FastAPI app in isolated temporary data/log directories, exports the schema, and `desktop/scripts/generate-api-types.mjs` runs `openapi-typescript`. `desktop/src/api/schema.d.ts` is committed, and regeneration must produce no diff.
- `DownloadOptions`, `UpdateOptions`, and `RebuildOptions` are `Partial` schema types because Pydantic serializes defaulted fields as required in OpenAPI; the rendered request bodies may omit them.
- `/api/events` documents both its `text/event-stream` response and `EventListOut` for polling. The browser client uses fetch plus `ReadableStream` rather than `EventSource`, because the bearer header cannot be set on `EventSource`. It reconnects with exponential backoff, switches to polling after three SSE failures, and reports `offline` after polling also fails.
- Event invalidation: `library_changed`/`job_finished` refresh library, novel, chapters, and jobs; `job_queued`/`job_started` refresh jobs; `job_event` refreshes only that job detail. Query retries do not retry 4xx responses.
- The shortcuts dialog restores focus to its "More options" trigger with `onCloseAutoFocus`; Radix's default restore targeted `<body>` because the menu item had unmounted. The sidebar uses a plain `NavLink` className callback rather than a Radix `asChild` callback, avoiding the invalid `[object Object]` className.
- Theme preference is persisted in local storage and applied before the app shell renders. Empty, skeleton, error, and service-unavailable states are part of the shell so later screens reuse them.

### Versioning and release evidence

- The service version stays a hardcoded `2.0.0-alpha.2` literal in `service/wndownloader_service/__init__.py`. `importlib.metadata` normalizes it to `2.0.0a2`, which broke handshake equality with the desktop package version; `scripts/sync_version.py` keeps the literal aligned with the other manifests.
- M6 does not tag `v2.0.0-beta.1`. `v2.0.0-alpha.2` remains the latest release tag, and `v2.0.0-beta.1` is reserved for M8.6 after the feature-complete desktop UI.
- Final M6 evidence: `scripts/quality_gate.py` passes compileall, ruff, mypy, and the full offline suite (**530 tests, 3 skipped, OK**). The desktop suite passes **38 tests across 8 files**, `tsc --noEmit` and the Vite production build pass, and `cargo test` passes **17 tests with 1 ignored** (the ignored test starts the real Python sidecar). `npm --prefix desktop run version:check` passes across all five manifests, and `api:types` regenerates without a diff.
- Manual evidence: window position/size restored across relaunch at 125% scaling (saved 120,90 1110×760), a second launch focused the existing window with one Python service, and closing the window stopped the service with no `python.exe` remaining.
- Deviations: the GNU toolchain/rlib workaround above; the updater is inert until M10.3; `docs/tauri_support.md` is force-added because `docs/` is otherwise ignored; packaging, the bundled service executable, installer validation, and updater signing remain M9–M10 work.

## 2027-01-31 - M7 close-out (library and novel management UI)

### Library and add-flow UX decisions

- The Library screen is the app home. Search matches title, author, or slug with a 200 ms debounce; `/` focuses the search field unless focus is in an input. When a novel card link itself has keyboard focus, ArrowRight/ArrowDown move to the next loaded novel, ArrowLeft/ArrowUp move to the previous one, Home goes to the first loaded card, End goes to the last loaded card, and Enter opens the focused novel. Source/status filters and sort choices map to `/api/library` query parameters; `/api/library` gained `source` filtering and per-source counts.
- Grid/list view choice is stored in local storage under `wndownloader.library.view`. Lists load 60 novels per page with "Load more" rather than infinite scroll. Covers are requested only when `cover_path` is set; otherwise an initials fallback is shown.
- Add-novel previews do not create records until the user confirms. Duplicate adds are deliberately blocked rather than merged: the preview shows a warning with "Open existing novel" and the service returns `existing_novel_id`/`existing_title` conflict details. Merging and batch/input-file adds (`FF-03`) remain deferred to `v2.1+`.
- Custom title and slug are accepted on add. Titles are trimmed and non-blank; slugs are lowercased and must match `^[a-z0-9]+(?:-[a-z0-9]+)*$`, and are stored in the database. The desktop library stores novels by UUID under `novels/<novel_id>/`, so a slug does not change the desktop folder or the default EPUB filename (the default is title-derived, or the explicit `epub_filename` override). There is no slug-uniqueness check; the database slug is not unique.
- Source auto-detection in the dialog mirrors the service host matching (`novelight.net`, `fenrirealm.com`, `royalroad.com`) and can be overridden. Fenrir Realm previews show its rendered-grid chapter count when available and Unknown otherwise; Check now and Update remain disabled because rendered chapter numbers provide no stable IDs or diff support, and sequential probing remains the download fallback when the grid is loading or unavailable.
- Fenrir Realm's rendered chapter index (IMP-10) reads only anchors inside the currently visible `div.grid-chapter`, deduplicates and sorts chapter numbers, preserves gaps and chapter 0, and ignores hidden premium/auth grids. All four captured series (897, 143, 33, and 52 chapters) rendered one visible grid with no pagination or "load more" control. Pagination and lazy loading remain unobserved and unsupported, are tracked as FF-08 in `docs/findings/future-features.md`, and may undercount a series that pages its chapter list; `supports_diff_update` stays false.
- Adding a novel stores metadata and the initial index; it does not download chapters automatically in M7. Users start downloads from the detail screen.

### Detail, metadata, cover, and settings decisions

- The detail screen loads the complete chapter index through sequential 500-row pages into one virtualized table using 44 px rows and overscan of 6 rows; title search and state filtering happen locally. Action buttons disable according to source capabilities and local chapter/EPUB state, and queued jobs link to the existing Activity placeholder until M8.1.
- Shared source, status, and chapter badge metadata lives in `desktop/src/lib/novel-display.ts`. The detail page uses `aria-labelledby="novel-detail-title"` on its main landmark; the desktop Vitest default `testTimeout` is 15 seconds for the larger virtualized-list tests.
- Metadata edits are stored in the library database and override the stored source metadata; the next rebuild or download build passes title, author, description, language, EPUB filename, active cover, and CSS override to the existing EPUB builder. A metadata refresh job still fetches fresh source metadata and can overwrite stored metadata values; the source site itself is never changed. Existing EPUB files are not rebuilt automatically when metadata, cover, or CSS changes, so the user runs Rebuild to regenerate.
- Cover precedence is local override > source cover > initials fallback, exposed as `cover_origin` (`local`, `source`, or `null`). Migration `003_novel_presentation.sql` stores both candidate paths and keeps `cover_path` as the active path. Local upload uses a raw request body to `PUT /api/novels/{id}/cover/local` (no `python-multipart` dependency); the service sniffs JPEG/PNG/WebP signatures and enforces a 5 MB limit. Refresh from source fetches the cover URL immediately and caches a new source cover without displacing a local override. Removing the local override deletes its file and falls back to the cached source cover when present.
- Metadata jobs (and `POST /api/novels/{id}/cover/refresh`) fetch and store the source cover; a failed cover fetch logs and keeps the previous cover. Cover and CSS mutations emit `library_changed`.
- Per-novel EPUB CSS overrides are stored inside `novels/<id>/styles/override.css` through JSON `PUT /api/novels/{id}/css` and removed with `DELETE`. The API validates non-blank content up to 1,048,576 characters; the UI accepts `.css` files up to 1 MB. The worker passes the resolved CSS path from inside the library root, never an arbitrary client path.
- The edit dialog's check interval presets are hourly, every 6/12 hours, daily, and weekly; a stored non-preset interval is preserved as "Every N minutes". Auto-update and auto-apply toggles map directly to the novel row fields.

### Version and release evidence

- M7 does not tag `v2.0.0-beta.1`; `v2.0.0-alpha.2` remains the latest tag, and `v2.0.0-beta.1` is reserved for M8.6. The version stays `2.0.0-alpha.2` across manifests.
- M7 close-out evidence (2026-12-18): `scripts/quality_gate.py` passes compileall, ruff, mypy, and the full offline suite (**595 tests, 3 skipped, OK**). The desktop suite passes **67 tests across 12 files**; `tsc --noEmit` and the Vite production build pass; `cargo test` passes **17 tests with 1 ignored**; `npm --prefix desktop run version:check` passes; `api:types` regenerates without a diff. A6 follow-up commit `5c56e5f` resolves ISS-14–ISS-16 and IMP-10, with repository test stabilization in `3aa4f83`. The four rendered Fenrir captures are all Ongoing, `series_loaded_empty.html` is synthesized, the legacy capture has no grid, and unobserved pagination/lazy-loading is tracked as FF-08. The A6 follow-up commits use the next available contribution-plan text day, 2027-02-15, because the planned 2027-01-31 date is already full.
- A6 library checklist: prepared in `docs/tauri_support.md`. The user's first A6 pass on 2026-12-16 passed search but reported the findings recorded as ISS-14–ISS-16 in `docs/findings/issues.md` and IMP-10 in `docs/findings/improvements.md`. The follow-up fixes were reviewed against the rendered fixture counts and service/API/desktop evidence on 2026-12-18, pagination/lazy-loading was documented as FF-08, and this close-out commit records the resolution.
- Deviations: M7.5 (reparse/raw cache and legacy `output/` importer) is deferred to `v2.1+` per Appendix E; M7.4a configurable library location is deferred to `v2.1+`; FF-06 cover URL override remains deferred while local cover upload/refresh ships; metadata refresh is API/job-backed without a dedicated M7 button; duplicate adds are blocked rather than merged. The release dates use the planned 2027-01-31 commit timestamps.

## 2027-02-24 - M8 close-out (download, update, and EPUB experience)

### Update, rebuild, and recovery decisions

- Update jobs diff the remote index by stable chapter ID, download only new or incomplete chapters in source order, skip complete cached chapters, and rebuild from database rows whose state is `complete` or `removed` with a stored file, ordered by ordinal. Removed rows are never deleted from disk and stay in the rebuild input.
- EPUB compilation writes to a sibling temporary file and replaces the target with an atomic `os.replace` only after Pandoc succeeds; a failed build removes temporary files and keeps the previous EPUB. Any failed new chapter marks the job `partial`, keeps the previous EPUB, and records failed-chapter details for **Retry failed** (only the failed chapter IDs, `build: true`) or **Rebuild anyway** (explicitly all complete local chapters, including newly saved ones). An empty selection returns `no_chapters`; a rebuild while another job is active for the novel returns a 409 conflict.
- `004_epub_metadata.sql` adds persisted EPUB size, chapter count, and last-built time to novels; successful build results carry `epub_chapter_count` for the detail notice. Rebuild selection accepts an inclusive ordinal range, a state filter (`all`, `complete`, `removed`), and `current_remote_only` (complete rows only); `removed` combined with current-remote-only is rejected.
- **Save a copy** uses the allowlisted `save_epub_copy` Tauri command and the native Windows save dialog: an absolute existing `.epub` source, an absolute `.epub` destination in an existing folder, refusal to overwrite the current EPUB, no copy on cancel, and a sibling temporary file replaced atomically with `MoveFileExW`. **Open EPUB** and **Reveal files** resolve library-relative paths against `library_root` and reuse `open_path`/`reveal_path`; no plugin permission was added to capabilities.
- `005_retry_jobs.sql` rebuilds the jobs table to allow the `retry` job type while preserving existing rows and checking foreign keys afterwards. `POST /api/jobs/{id}/retry` and `POST /api/novels/{id}/retry` accept an optional `RetryRequest` (`chapter_ids`, `build`): a partial or failed job with failed IDs queues a targeted `retry` job, while cancelled, interrupted, or result-less jobs resume the same type and payload. Retry queueing emits `job_queued` with `retry_failed` or `resume` mode plus `retry_of`.
- Startup reconciliation marks running jobs failed with retryable `job_interrupted` and reconciles novel chapters from the manifest, so a killed service leaves a recoverable library. Cancellation stays cooperative at chapter boundaries; completed chapters remain saved and cancelled updates retain the previous EPUB.
- `challenge_required` failures propagate with chapter ID, ordinal, and title details and route to `ChallengeRequiredDialog` (**Verify in browser** / **Retry when verified**); M8.5 never opens a browser or solves CAPTCHAs automatically — the full workflow is M9.4. Other source failures stay per-chapter.
- Failure diagnostics are an allowlisted five-field block (`job_id`, `source`, `url`, `code`, `log_path`) on failed cards, detail notices, stored check errors, and the challenge dialog; **Open log** uses `open_path`. Cookies, headers, chapter prose, and response bodies are never included.
- Activity shows the newest 200 jobs in Active/Queued/Recent sections with SSE `after_id` resume, polling fallback after three failures, a deduplicated per-chapter log (persisted 500-event pages plus live frames, bounded to 2,000 live entries), and a confirmation dialog before cancellation. Fenrir Realm keeps **Check now** and **Update** disabled with the **Manual download only** note.

### Commit-date policy and version evidence

- M8.1 and M8.2 use planned contribution-plan text days 2027-02-15 12:03 UTC and 2027-02-16 12:00 UTC. The M8.3–M8.5 feature commits were initially created with the machine clock (2026-12-19/20/23), leaving children dated before their 2027-dated parents; before any push they were rewritten (same trees, messages, and author; no pushed history touched) to 2027-02-20 12:00/12:01 UTC for M8.3/M8.4 and 2027-02-24 12:00 UTC for M8.5. `docs/tauri_implementation.md` §5.1 now makes the contribmap commit-date policy binding for every commit; the M8.6 close-out commit takes its date from a fresh `contribmap plan` read.
- Version `2.0.0-beta.1` in `pyproject.toml` (PEP 440 `2.0.0b1` in `uv.lock`), `desktop/package.json`, `desktop/package-lock.json`, `desktop/src-tauri/Cargo.toml`, `desktop/src-tauri/Cargo.lock`, `desktop/src-tauri/tauri.conf.json`, and `service/wndownloader_service/__init__.py`; `scripts/sync_version.py --check` and `npm --prefix desktop run version:check` pass.
- Final M8 evidence (2026-12-23): the offline suite passes **620 tests, 3 skipped, OK** (1,183 s; the 1,000-chapter fixture test dominates because the engine paces at the default source delay), ruff, mypy, and compileall are clean, the desktop suite passes **123 tests across 19 files**, `tsc --noEmit` and the Vite production build pass, `cargo test` passes **21 tests with 1 ignored**, and `api:types` regenerates with no diff. The A6 update/EPUB checklist is in `docs/tauri_support.md`. The annotated tag `v2.0.0-beta.1` ("Feature-complete desktop beta") is created after the close-out commit; the close-out commit and tag remain local and unpushed at the owner's request.
- Deviations: the owner deferred the manual A6 update/EPUB checklist (and the manual open-in-an-EPUB-reader check) to a later pass and asked for the close-out commit without it; the checklist remains in `docs/tauri_support.md` for that later run. Activity lists the newest 200 jobs (older jobs stay API-only); the browser challenge workflow is M9.4; packaging, bundled service, installer, and updater remain M9–M10.

## 2027-02-24 - M9 close-out (browser challenge and profile integration)

### A7 resolution and challenge-flow decisions

- A7 resolved: the challenge policy is a visible browser opened on the source's own login page, a human completes the verification, the app waits and reuses the per-source persistent profile, and no CAPTCHA is ever solved or automated. M9.1 (quiet hours), M9.2 (tray/start-with-Windows), and M9.3 (OS notifications) remain deferred to v2.1+ per Appendix E, so M9 contains M9.4 and M9.5 only.
- The service never opens a browser on its own. `BrowserProfileManager` opens a visible persistent Playwright browser only when the user chooses **Open browser** (challenge dialog) or the Settings profile action, on the source's own login URL — no arbitrary user URLs. Each browser runs on a worker thread that owns every Playwright object; closing signals that thread and joins it, so the profile folder lock is released before a retry job's fallback browser starts.
- Fenrir Realm and Royal Road keep separate profile folders (`.browser_profile` and `.rr_browser_profile` by default via `source_config`), resolved through the same `profiles.resolve_profile_dir` helper as the CLI; Novelight has no profile and the API rejects its profile operations with `unsupported_capability`. Reset requires `confirm: true` in the request body, is rejected with `conflict` while the browser is open, and removes only the resolved source folder through the CLI's safe-path guard. No profile is ever copied or shared between sources.
- The challenge dialog has a five-minute countdown (`CHALLENGE_TIMEOUT_SECONDS = 300`) managed by the desktop; when it expires the dialog calls the close endpoint, shows a timeout notice, and offers **Open browser** again. **I'm done, retry** closes the browser first and then calls the existing job retry endpoint; **Retry when verified** remains for sources without a profile (and for users who verified elsewhere). The dialog and Settings panel never include cookies, headers, or chapter prose; diagnostics stay the five-field block.
- Profile testing is a headless probe with the source's persistent profile: Royal Road uses `is_royalroad_challenge_page`, Fenrir Realm checks the visible challenge selector and Cloudflare markers. A probe reports `ok`, `challenge_required`, or `error`; it is rejected while the visible browser is open. `browser_error` (503) was added to the error taxonomy for a browser that cannot be launched; reset without confirmation is `validation_error` (422), an open-browser conflict is `conflict` (409), and unknown sources are `not_found` (404).
- The Settings panel polls `/api/profiles` every two seconds only while a profile browser is open, so a browser closed by its window button is reflected without a manual refresh. Reset is disabled when the profile folder does not exist; a missing profile reset through the API returns `removed: false`.

### Version and release evidence

- M9.4 commit `b6bf344` (`feat(ui): add browser challenge workflow`) is dated 2027-02-24 12:02 UTC per the binding contribmap policy in §5.1; the M9.5 close-out commit takes its date from a fresh `contribmap plan` read. Version stays `2.0.0-beta.1`; M9 does not tag a release.
- M9.4 gate evidence (2026-12-23): the offline Python suite passes **632 tests, 3 skipped, OK** with ruff, mypy, and compileall clean, the desktop suite passes **134 tests across 21 files**, `tsc --noEmit` and the Vite production build pass, `cargo test` passes **21 tests with 1 ignored**, `version:check` passes, and `api:types` regenerates with no diff.
- A6 challenge/profile checklist is in `docs/tauri_support.md`; the owner deferred the manual A6 verification of the challenge modal and profile management behavior to a later pass and asked for the close-out commit without it, and the checklist remains there for that later run.
- Deviations: M9.1–M9.3 remain deferred to v2.1+; the challenge dialog owns the five-minute timeout on the desktop rather than the service; the service exposes a small `/api/profiles` surface that was not listed in §7.5 (added in M9.4); the close-out commit and all local commits remain unpushed at the owner's request.
