# Changelog

All notable changes to this project will be documented in this file.

The format is based on Keep a Changelog and this project follows Semantic Versioning.

## [Unreleased]

### Added

- Royal Road: M0 planning bootstrap completed with reconnaissance baselines, URL patterns, and primary/fallback selector strategy for the Argent Wings sample recorded in `docs/decisions.md`.
- Changelog scaffold using Keep a Changelog sections with a per-milestone entry template.
- Royal Road: M1 source scaffolding completed with an isolated `royalroad/` package, conservative selectors/pacing config, and fiction/chapter URL helpers.

### Changed

- Royal Road: confirmed personal-use scraping posture and the default smoke-test URL; implementation remains scoped to publicly visible chapters with no bypass automation.
- Baseline hygiene: Fenrir Realm package exports and parser test formatting normalized; no behavior change.
- Royal Road URL slug extraction now recognizes `/fiction/{fiction_id}/{fiction_slug}`; Playwright challenge fallback is deferred to post-M8 milestone M9.

### Tests

- Added `tests/__init__.py` so `python -m unittest` discovers the full suite; all 111 baseline tests pass on Python 3.13.
- Added Royal Road package and URL parsing tests, including good/bad URL forms; full suite now 128 tests green.

## [v1.0.0] - 2026-12-01

### Added

- Stable CLI baseline release with Novelight and Fenrir Realm support.

### Changed

- None.

### Tests

- Baseline project tests and smoke validations used for release readiness.
