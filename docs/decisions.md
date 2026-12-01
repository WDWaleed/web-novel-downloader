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
