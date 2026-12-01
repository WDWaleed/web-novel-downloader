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

- Approved format:
  - Keep an [Unreleased] section.
  - Keep dated/versioned entries for milestone releases.
- Status: resolved by user confirmation.

## 2026-12-01 - M0 baseline gate and tracker deviations

### Unittest discovery gate

- Decision: Add tests/__init__.py so `python -m unittest` (no arguments) discovers the full test suite.
- Reason: tests/ was not a package, so default discovery reported 0 tests ("NO TESTS RAN" on the project venv), making the primary acceptance gate vacuous. pyproject.toml requires Python >=3.13, so acceptance runs should use .venv/Scripts/python.exe.
- Scope: test infrastructure only; no product behavior change.

### Tracker file remains local-only

- Decision: Update section 10 of docs/royal_royal_implementation.md in place without committing it.
- Reason: .gitignore intentionally ignores docs/ as local-only planning material. Force-adding the plan would change repository policy; docs/decisions.md is force-added because the plan explicitly requires committed decisions.
