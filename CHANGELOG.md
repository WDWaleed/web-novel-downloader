# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **M0 — Baseline and decisions (`0df6124`, `7f48d0f`, `114fd97`):** Recorded the pre-desktop baseline: 228 tests (1 live audit skipped), Python 3.13.7, Node 24.11.1, Rust/Cargo 1.99.1, Pandoc 3.8.3, WebView2 158.0.4370.45, and Windows 11 Pro 10.0.26200 x64. Confirmed A0-A9: Windows 10 22H2/11 x64; bundled Pandoc with installed Chrome/Edge for Playwright; `%LOCALAPPDATA%\WNDownloader` library with `WNDOWNLOADER_DATA_DIR`; GitHub Releases at `WDWaleed/web-novel-downloader` with an owner-held updater key; publisher `WNDownloader` and `v2.0.0`; user-run manual acceptance; visible-browser/manual challenge; in-app-only daily checks; and the `v1.2.0` -> `v1.3.0` -> `v2.0.0` train with FF-03/04/06/07 and relocation/import/tray/backup deferred to `v2.1+`. No `v1.1.2` tag.

### Changed

- **Project renamed to WNDownloader:** The project is now **WNDownloader** (distribution/package slug `wndownloader`) instead of being named after its first supported source. Updated the README, CLI banner/description, logger name, package metadata, and desktop plan identifiers. **Novelight remains the name of the supported source site**: URLs, parsers, `--source novelight`, the `novelight` source adapter, and source-specific behavior are unchanged.

### Fixed

- **Royal Road injected anti-piracy notices are removed (`ISS-13`):** Chapter parsing now strips Royal Road's paraphrased notice blocks, which are injected as `<br>`-wrapped standalone elements with a random per-chapter class. Detection uses the element shape plus permission/author/read semantics instead of the class or exact text. Added table-driven coverage for all 20 observed variants, a synthetic fixture, and mocked cleanup-script tests; the 21 existing Argent Wings chapters validate with 21/21 notices removed and unchanged prose, and the freshly downloaded chapter 22 parses clean. Existing downloads can be cleaned and rebuilt with `python scripts/clean_royalroad_watermarks.py <novel-dir>`; the rebuild is limited to chapters already on disk unless `--update` is passed. Full suite **228 tests** (the live Novelight audit is skipped by default).
- **Saved chapter titles and next-chapter URLs are HTML-escaped (`ISS-12`):** `save_chapter_file()` now escapes `<title>`/heading text and the `next-chapter-url` meta content, so `&`, `<`, `>`, and quotes in chapter titles can no longer corrupt the saved HTML or EPUB markup. `extract_next_url_from_file()` unescapes the stored URL so resume round-trips stay exact. Added flat and volume-nested regression tests; full suite **215 tests** at the time of that fix.

## [v1.1.1] - 2026-12-02

### Fixed

- **Royal Road TOC completeness (`6cc8b64`):** The chapter index parser now reads Royal Road's inline `window.chapters` JSON and merges it with the rendered TOC table. When the visible table is paginated, the omitted chapters are recovered instead of stopping at the first page. Table titles and release text remain preferred for chapters present in both sources; malformed, duplicate, and foreign-fiction entries are ignored. Verified against a 20-row table with a 109-chapter embedded index; full suite **213 tests**.

## [v1.1.0] - 2026-12-02

Royal Road is now a first-class source alongside Novelight and Fenrir Realm, with metadata/TOC/chapter parsing, flat-chapter EPUB generation, source-local pacing, seedable resume, and a persistent Playwright fallback for Cloudflare challenges.

### Added

- **M9 — Royal Road Playwright challenge fallback (`a06abe8`, `2af9e08`, `29f239f`):**
  - Added a source-local browser fallback in `royalroad/fetcher.py`: a lazily launched persistent context, challenge polling with the Royal Road content selectors, typed challenge/timeout errors, navigation-failure tolerance, and `atexit` cleanup. The profile lives in `.rr_browser_profile/`, separate from Fenrir Realm.
  - `fetch_fiction_page()` and `fetch_chapter_page()` now accept `fallback` and `headless` keywords. Direct API calls remain requests-only by default; a detected challenge is retried through Playwright only when `fallback=True`.
  - Added `BROWSER_HEADLESS`, `BROWSER_TIMEOUT_MS`, `BROWSER_CHALLENGE_POLL_SECONDS`, `BROWSER_PROFILE_DIR`, and `BROWSER_READY_SELECTORS` to `royalroad/config.py`.
  - Added `--rr-fallback` / `--no-rr-fallback` (default enabled for the CLI) and `--rr-headless` / `--no-rr-headless` (default headed). The flags flow through `scrape_royalroad()`, `fetch_royalroad_details()`, and the `--info` adapter path.
  - If the browser path still sees a challenge or cannot reach content before timeout, the adapter raises the M4 typed errors rather than returning challenge HTML. Browser exceptions are wrapped as `RoyalRoadFetchError`.
- **M6 — Royal Road EPUB integration and live smoke validation (`dae35b5`, `3b879ea`):**
  - Wired Royal Road chapter output into the shared Pandoc EPUB pipeline. After the chapter loop, `scrape_royalroad()` collects saved `chapter_XXXX.html` files in deterministic order and calls `build_epub()` with flat-volume layout, parsed title/author/description, the resolved cover, language, and the caller's CSS setting.
  - `--no-epub` skips EPUB assembly. A run interrupted by a challenge also skips assembly with an explicit warning so a partial book is not presented as complete; an empty chapter directory is handled the same way.
  - The success panel reports the generated EPUB path and saved chapter count.
  - Live M6.2 smoke (fallback enabled): the fiction page plus chapters 1-3 were fetched, the 21-chapter TOC was parsed, three flat chapter files were saved, and `argent-wings.epub` was generated with title `Argent Wings` and creator `GhostReaper`. The user confirmed chapter order (Ruin -> Beliam -> On the Road), clean readable prose, and correct cover/title/author rendering.
- **M5 — Royal Road end-to-end orchestration and CLI routing (`89f8f75`, `e067823`, `d6f5ee1`):**
  - Added `royalroad/scraper.py` with `fetch_royalroad_details()`, `filter_royalroad_chapters()`, and `scrape_royalroad()`: fetch the fiction page, parse metadata and the reading-order TOC, apply `--start`/`--max-chapters` filtering, skip non-empty existing chapter files unless `--force`, parse each chapter and its navigation, and save through the shared `save_chapter_file()` pipeline with pacing only between chapter requests. Metadata defaults (title, author, slugged EPUB filename, cover download) come from the fiction page; explicit CLI values win.
  - Chapter files use flat `chapter_XXXX.html` names with volume `0`, the chapter page title as the heading, and `next-chapter-url` metadata for resume. Typed challenge errors stop the loop immediately with already-saved chapters retained; per-chapter fetch/parse errors are reported and skipped so one bad chapter does not discard the run.
  - Added Royal Road routing: `utils.detect_source()` recognizes `royalroad.com`, `--source` accepts `royalroad`, and `--source auto` dispatches Royal Road URLs from `scrape_novel()` before the Novelight/Fenrir paths. Royal Road leaves `--delay`/`--jitter` unresolved in `parse_arguments()` so the orchestrator resolves its source-local 1.5s/0.5s defaults (or 0.1s/0.05s in fast mode) unless the user passes explicit values.
  - Added `--info` and `--list-only` parity: `display_royalroad_info_flow()` fetches metadata without downloading; `display_royalroad_info()` renders title, author, URL, fiction ID, chapter count, cover, and download/list/first-five command hints. `--list-only` renders the filtered chapter table and returns before creating the output directory, downloading a cover, or fetching any chapter. `--source royalroad --info` without a URL defaults to the A1 Argent Wings sample.
- **M4 — Royal Road fetcher, challenge classification, and pacing (`8085fb3`, `538959a`, `e18c7ec`):**
  - Added `fetch_fiction_page()` and `fetch_chapter_page()` in `royalroad/fetcher.py`, validating and canonicalizing Royal Road URLs before delegating to the shared `fetch_page()`/`get_default_session()` implementation with Royal Road timeout, retry, and backoff defaults.
  - Added `RoyalRoadFetchError` and `RoyalRoadChallengeError`, plus `is_royalroad_challenge_page()` and configurable status/signature lists. HTTP 403 and Cloudflare/interstitial HTML now raise a typed challenge error with the request URL and status; non-challenge HTTP errors propagate unchanged. A2/D14 remain in force: no Playwright fallback was added in M4.
  - Added `resolve_pacing()` and `wait_between_chapter_requests()`, preserving source-local normal/fast delay values while delegating the actual pause to the shared `sleep_with_jitter()` helper. M4.3 records that M5.1's chapter loop is the call site; this avoids duplicating the M5 orchestrator early.
  - Live plain-`requests` validation classified the Royal Road 403 Cloudflare page as `RoyalRoadChallengeError` with `status_code=403` and the canonical fiction URL.
- **M3 — Royal Road chapter parsing and content normalization (`162238e`, `cad02d1`, `84d36f4`):**
  - Added `RoyalRoadChapter`, `RoyalRoadParseError`, and `RoyalRoadChapterParseError` in `royalroad/parser.py`; `parse_royalroad_chapter()` extracts the `h1` title with metadata fallbacks and prose from `.chapter-content` or guarded alternate containers, raising a typed error when the container is missing or contains no usable prose.
  - Added `RoyalRoadChapterNavigation` and `parse_royalroad_chapter_navigation()`, which resolve visible `Next Chapter`/`Previous Chapter` anchors within the same fiction, canonicalize their URLs, ignore disabled controls and unrelated links, and expose `has_next`/`has_previous` diagnostics.
  - Added chapter content/removal/navigation selectors to `royalroad/config.py`. Content cleaning removes scripts, styles, iframes, ads, author-note/portlet blocks, navigation blocks, and empty paragraphs while preserving paragraph order, italics, bold, separators, and prose inside the chapter container. Author notes and navigation outside the container are excluded naturally.
  - Live chapter 1 validation parsed the full 128-paragraph body (~14,234 characters) and resolved the chapter 2 `Next Chapter` link with the first-chapter previous control correctly treated as disabled. A2/D14 remain deferred to M9: no Playwright fallback was added to the chapter parser.
- **M2 — Royal Road fiction metadata and TOC parsing (`b159a3b`, `e77873b`, `f3ebb7f`):**
  - Added `RoyalRoadNovelInfo` and `parse_royalroad_fiction_info()` in `royalroad/parser.py`, extracting title, author, description, cover URL, and stable fiction identity from fiction or chapter URLs; relative/protocol-relative covers are normalized, optional fields degrade to empty strings, and title/cover fall back to document metadata.
  - Aligned `royalroad/config.py` with the live fiction page structure, including the `div.cover-art-container img[data-type="cover"]` cover selector.
  - Added `RoyalRoadChapterMeta` and `parse_royalroad_chapter_index()`, parsing TOC rows in reading order with canonical chapter URLs, titles, ordinals, and release text. Rows missing a title link fall back to `data-url`; foreign-fiction, malformed, non-chapter, and duplicate rows are skipped.
  - Added trimmed Royal Road fixtures for the Argent Wings fiction page, a minimal metadata page, and TOC edge cases.
- **M1 — Royal Road package scaffolding and URL normalization (`8533797`, `252055c`):**
  - Added the isolated `royalroad/` source package (`__init__.py`, `config.py`, `fetcher.py`, `parser.py`, `scraper.py`) with lazy submodule exports mirroring `fenrirealm/`; existing Novelight and Fenrir Realm behavior remains unchanged.
  - Added conservative Royal Road defaults in `royalroad/config.py`: `https://www.royalroad.com` base URL, fiction/chapter URL templates, the A1 Argent Wings smoke URL, 30s request timeout, 3 retries, 1.5s delay with ±0.5s jitter, and M0-derived fiction/TOC/chapter selectors.
  - Implemented `parse_royalroad_url()` in `royalroad/parser.py`, returning a normalized `RoyalRoadUrlRef` with `fiction_id`, `fiction_slug`, optional `chapter_id`/`chapter_slug`, and canonical fiction/chapter URLs. Supports absolute, protocol-relative, and root-relative URLs; ignores query strings and fragments; rejects foreign domains and malformed paths.
  - Extended `utils.extract_novel_slug()` to resolve Royal Road fiction and chapter URLs of the form `/fiction/{fiction_id}/{fiction_slug}` to `{fiction_slug}`.
- **M0 — Royal Road planning bootstrap and changelog foundation (`cd39a3b`, `d9357f1`, `3e7b76c`):**
  - Recorded the Argent Wings reconnaissance in `docs/decisions.md`: fiction/chapter URL patterns, title/author/cover/description selectors, TOC `table tbody tr` rows with `a[href*="/chapter/"]` links and `tr[data-url]` fallback, and the observed 21-chapter sample TOC.
  - Recorded A0/A1/A4 confirmations: personal-use posture, Argent Wings as the deterministic smoke URL, and the unreleased/versioned changelog cadence.
  - Added the initial `CHANGELOG.md` scaffold with Keep a Changelog sections and a per-milestone entry template.

### Changed

- **M9 — Playwright fallback moved into the v1.1.0 release gate (`fb5ad71`, `a06abe8`, `29f239f`):** Superseded the post-M8 D14 timing: M9.1/M9.2 run after M6.1 and before the live M6.2 smoke, and v1.1.0 is tagged only after M9. The requests-only baseline remains intact for direct API callers and `--no-rr-fallback`. Challenges now have an approved escape hatch instead of blocking live Royal Road use.
- **M8 — Royal Road documentation and release readiness (`53d129f`, `8dbaf93`):** README now presents Royal Road as a first-class source with `--source auto` behavior, info/list-only/download examples, fallback flags, source-local pacing notes, output layout, and updated project/test structure. Added `docs/royalroad_support.md` with quick usage, EPUB/resume behavior, pacing, Playwright fallback and profile details, troubleshooting, and known limitations. Release verification ran the full 210-test suite plus live Novelight info, Fenrir Realm info, and Royal Road 21-chapter list-only smokes; the M6.2 three-chapter EPUB remained the manual Royal Road validation. README Novelight examples were corrected to a currently valid URL. Recorded constraints: Playwright is required for Fenrir and the Royal Road fallback; challenge timeouts abort without building a partial EPUB; Royal Road filenames use TOC position; Novelight-only controls such as `--volumes`, `--free-only`, and `--build-only` do not apply to Royal Road.
- **M6 — Royal Road downloads now produce an EPUB by default (`dae35b5`):** Royal Road uses the same Pandoc/EPUB path as the existing sources instead of stopping at chapter files. Novelight and Fenrir Realm behavior is unchanged. EPUB creation is skipped for challenge-interrupted runs and when `--no-epub` is passed.
- **M5 — Royal Road routing and source-local pacing (`e067823`, `d6f5ee1`):** Extended `--source` and `detect_source()` with `royalroad`, dispatched Royal Road URLs from the shared CLI, and routed `--info` through the Royal Road adapter. Novelight and Fenrir Realm behavior is unchanged. Royal Road no longer inherits Novelight's resolved CLI delay/jitter defaults; its orchestrator owns normal/fast pacing resolution. `--list-only` is side-effect-free for Royal Road, and EPUB assembly remains deferred to M6.1.
- **M1 — Anti-bot fallback deferred to post-M8 (`0ed4e5f`):** Recorded A2 as deferred for the M1–M8 baseline; `requests` + `BeautifulSoup` remains the only Royal Road fetch path. Added post-M8 milestone **M9** for the approved Playwright challenge bypass, including D14, traceability, and tracker entries. M4.2 will classify challenge pages with typed errors and no silent fallback.
- **M0 — Baseline test gate and formatting (`04fb620`, `db32783`):** Added `tests/__init__.py` so `python -m unittest` discovers the full suite, normalized Fenrir Realm package/test formatting, and recorded the user clarification that bot-challenge bypass is a later requirement.

### Fixed

- **M0 — Fenrir Realm baseline repair (`cd39a3b`):** Added lazy `fenrirealm` submodule exports via `__getattr__`, renamed the Fenrir Realm test classes to `TestFenrirRealm*`, and restored the pre-Royal-Road baseline before implementation work began.

### Tests

- **M9 — Challenge fallback and CLI coverage (`2af9e08`, `29f239f`):** Added tests for fallback-enabled fiction/chapter challenge retries, HTTP 403 fallback, disabled-fallback typed errors, headless forwarding, browser-ready content, browser-still-blocked challenge errors, browser timeout errors, and propagation of browser challenge failures. Added CLI flag/default tests and info-path fallback forwarding. Acceptance `tests.test_royalroad_parser` + `tests.test_royalroad_scraper`: **94 tests**; full suite: **210 tests**. Live validation: requests hit the Cloudflare challenge, the fallback completed the M6.2 three-chapter download/EPUB and the M8.2 21-chapter list-only smoke.
- **M7 — Multi-source routing and Royal Road failure-mode hardening (`caa4dc9`, `1300117`):**
  - Added a routing precedence matrix covering auto-detected Royal Road chapter URLs, explicit `--source` overrides that conflict with the URL family, and Fenrir/Royal Road dispatch isolation. Added a TOC regression test proving rows without any chapter URL are skipped and remaining ordinals stay compact.
  - Added a challenge-signature regression test that exercises every configured signature case-insensitively, plus a fallback failure test proving an enabled browser fallback still propagates a typed `RoyalRoadChallengeError` instead of returning challenge HTML.
  - Acceptance: `tests.test_royalroad_parser` + `tests.test_royalroad_scraper` **94 tests**; full suite **210 tests**.
- **M6 — Royal Road EPUB pipeline and smoke coverage (`dae35b5`, `3b879ea`):** Added orchestrator tests asserting the EPUB build receives deterministic saved chapter file order, parsed metadata, cover image, language, CSS override, and flat-volume layout; added no-EPUB and challenge-interrupted skip tests. The live M6.2 smoke produced a three-chapter EPUB and the user confirmed ordering, readability, and metadata. After the pre-release M9.2 fallback tests were added, the full suite reported **206 tests**.
- **M5 — Royal Road orchestration and CLI coverage (`89f8f75`, `e067823`, `d6f5ee1`):** Added orchestrator tests for metadata/TOC fetching, start/max filtering, the full save flow, deterministic chapter file names, content-cleaning pass-through, resume skipping, forced re-download, pacing count (n−1), fast/explicit pacing forwarding, metadata and cover defaults, explicit metadata precedence, cover-download failure resilience, challenge abort with partial output retained, parse-error continuation, and URL validation. Added list-only and info tests covering the filtered index, absence of download side effects, chapter count, and command hints. Added root routing tests for source detection, `--source` choices, delay/jitter deferral, auto dispatch, and info dispatch. `tests.test_scraper` + `tests.test_royalroad_scraper`: **72 tests**; full suite: **193 tests**.
- **M4 — Royal Road fetch, challenge, and pacing coverage (`8085fb3`, `538959a`, `e18c7ec`):** Added `tests/test_royalroad_scraper.py` covering fiction/chapter fetch wrappers, URL canonicalization, shared-session forwarding, invalid URL rejection, challenge-signature detection, typed 403/503 challenge failures, non-challenge HTTP error propagation, normal-page false-positive checks, and normal/fast/explicit pacing resolution. Added `tests/fixtures/royalroad/challenge_cloudflare.html`; live 403 classification verified manually. `tests.test_scraper` + `tests.test_royalroad_scraper`: **54 tests**; full suite: **175 tests**.
- **M3 — Royal Road chapter parser coverage (`162238e`, `cad02d1`, `84d36f4`):** Expanded `tests/test_royalroad_parser.py` with title/body extraction, selector fallbacks, typed empty-content failures, first-chapter and mid-fic navigation cases, navigation URL normalization/noise filtering, and content-cleaning invariants. Added `tests/fixtures/royalroad/chapter_argent_wings.html` with seven reading-order paragraphs, inline `em`/`strong`, one scene separator, and representative ad/author-note/portlet junk. Parser suite: **47 tests**; full suite: **158 tests**.
- **M2 — Royal Road metadata and TOC coverage (`b159a3b`, `e77873b`, `f3ebb7f`):** Extended `tests/test_royalroad_parser.py` with metadata parsing, relative cover normalization, missing-field fallbacks, reading-order TOC extraction, `data-url` fallback, duplicate-link/row deduplication, foreign-fiction and malformed-row rejection, and chapter URL normalization. Added reusable fixtures under `tests/fixtures/royalroad/`; full suite now **142 tests**.
- **M1 — Royal Road URL matrix (`252055c`):** Added `tests/test_royalroad_parser.py` covering package loading, config defaults, fiction/chapter URL parsing, relative and protocol-relative URLs, query/fragment handling, host validation, and malformed-path rejection; extended `tests/test_scraper.py` with Royal Road slug extraction cases. Full suite: **128 tests**.
- **M0 — Baseline suite and discovery (`04fb620`):** `python -m unittest` now discovers the full suite instead of running zero tests; baseline at M0 completion was **111 tests** on Python 3.13.

## [v1.0.0] - 2026-12-01

First stable CLI release with Novelight and Fenrir Realm support. This release establishes the source-adapter layout, per-novel output isolation, and the shared Pandoc EPUB pipeline; GUI work is out of scope.

### Added

- **Novelight pipeline (`d1a27e1`, `9affc50`, `b17d087`):** Direct Novelight chapter parsing with pagination/read-chapter API support, universal obfuscated-watermark stripping (homoglyphs, zero-width characters, decorative noise), typography preservation, and normalized chapter titles.
- **Fenrir Realm source adapter (`7998637`, `935f4e5`, `79d4c87`, `58ab6af`):** Isolated `fenrirealm/` package with parser unit tests (no browser required), Playwright stealth fetching with persistent profile and Cloudflare challenge handling, and an end-to-end download orchestrator.
- **Multi-source CLI routing (`2ed7253`, `422c28b`):** Added `--source` (`auto`, `novelight`, `fenrirealm`) and URL-based platform detection with dispatch to the selected source adapter.
- **Metadata, covers, and EPUB structure (`fa24aaf`, `9d99739`, `8268eb9`):** Dynamic EPUB titles/authors/descriptions from parsed metadata, automatic cover image fetch and embedding, and adaptive volume handling that generates nested volume TOCs only when a novel has real volumes.
- **Pandoc and output hardening (`2601532`, `d83e34f`, `437c6a1`):** Per-novel `pandoc_defaults.yaml` to bypass Windows' 32k command-line limit, unique per-novel output directories to prevent chapter cache collisions, and sanitized saved chapter files before EPUB compilation.
- **CLI and terminal UX (`285ea96`, `d1df758`, `fda8733`, `e29ec92`):** `--info`/`--url` metadata lookup, `--fast` pacing mode, positional novel URLs, and Rich progress/summary output replacing tqdm.

### Changed

- **Novelight migration (`d1a27e1`):** Moved the scraper from LoLoBun to Novelight.net with volume-nested EPUB support.
- **Chapter sequencing (`f573f11`, `a3f7a49`):** Follow next-episode links instead of decrementing chapter IDs, and enforce sequential numbering across volume/arc resets.
- **Content cleanup (`6d8d244`):** Strip redundant chapter and volume title headers from chapter bodies before saving.
- **Dependency management (`592a108`):** Migrated project dependency management to `uv`.
- **Naming and documentation (`4e8c4ea`, `3987904`):** Standardized the source name to "Fenrir Realm" and refreshed README usage/feature documentation.

### Fixed

- **Watermark/typography regressions (`b17d087`):** Preserved curly quotes, em-dashes, ellipses, and surrounding prose while removing watermarks.
- **Output and build limits (`437c6a1`, `2601532`):** Prevented cross-novel chapter collisions and removed the Windows 32k Pandoc argument limit.
- **Fenrir Realm reliability (`58ab6af`):** Fixed Cloudflare handling, switched to a real Chrome channel when available, and updated selector/orchestrator behavior.

### Tests

- Added parser, fetcher, scraper, EPUB, and watermark test coverage, including a watermark batch audit tool for chapters 11–40 that verified 58 stripped markers with zero residual leaks.
- Fenrir Realm parser tests run against captured HTML fixtures without a browser; EPUB builder tests cover TOC depth, metadata, cover handling, and deterministic chapter ordering.

[Unreleased]: https://github.com/WDWaleed/web-novel-downloader/compare/v1.1.1...HEAD
[v1.1.1]: https://github.com/WDWaleed/web-novel-downloader/releases/tag/v1.1.1
[v1.1.0]: https://github.com/WDWaleed/web-novel-downloader/releases/tag/v1.1.0
[v1.0.0]: https://github.com/WDWaleed/web-novel-downloader/releases/tag/v1.0.0
