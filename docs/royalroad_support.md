# Royal Road Support

Royal Road (`royalroad.com`) is a first-class source alongside Novelight and Fenrir Realm. The adapter lives in `royalroad/` and does not change the existing source pipelines.

## Quick start

```powershell
# Metadata only
python scraper.py --info "https://www.royalroad.com/fiction/204902/argent-wings"

# Reading-order chapter preview
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --list-only

# Download the first five chapters and compile an EPUB
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --max-chapters 5

# Resume: cached non-empty chapter files are skipped
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings"

# Force a fresh download
python scraper.py "https://www.royalroad.com/fiction/204902/argent-wings" --force
```

`--source auto` detects Royal Road from the URL. To force the adapter, use `--source royalroad`. A fiction or chapter URL is accepted; chapter URLs are normalized to the fiction entry point.

## Output layout

Royal Road chapters are flat:

```text
output/<fiction-slug>/
├── chapters/
│   ├── chapter_0001.html
│   ├── chapter_0002.html
│   └── ...
├── cover.<ext>
├── pandoc_defaults.yaml
└── <fiction-slug>.epub
```

`chapter_XXXX` is the 1-based **reading-order position**, not the number in the title. Royal Road titles can skip or repeat numbers, so position-based names keep the EPUB deterministic. `--start` and `--max-chapters` slice that reading order.

EPUB creation is automatic. Use `--no-epub` to stop at chapter files. A run interrupted by an unresolved challenge does not build a partial EPUB.

## Pacing

Royal Road uses its own polite defaults:

- Normal: `1.5s` delay with `0.5s` jitter.
- `--fast`: `0.1s` delay with `0.05s` jitter.
- Explicit `--delay` / `--jitter` values always win.
- Pacing is applied only between actual chapter requests, not after cached chapters or the final chapter.

## Cloudflare fallback

Plain `requests` can receive a Cloudflare challenge or HTTP 403. The fetch path classifies this as a typed `RoyalRoadChallengeError`. With the fallback enabled (the default for the CLI), the adapter retries that request in Playwright using a persistent Royal Road profile.

Flags:

| Flag | Default | Behavior |
| --- | --- | --- |
| `--rr-fallback` / `--no-rr-fallback` | enabled | Allow Playwright after a detected challenge. `--no-rr-fallback` keeps the requests-only behavior. |
| `--rr-headless` / `--no-rr-headless` | headed | Keep the browser visible so a Cloudflare check can be solved once. Use headless when no interaction is expected. |

The profile is stored in `.rr_browser_profile/` and is git-ignored. It is separate from Fenrir Realm's `.browser_profile/` so cookies and challenge state never mix. If a challenge remains unresolved, the browser path raises the same typed challenge error instead of returning challenge HTML.

## Existing downloads and anti-piracy notices

New chapter parses remove Royal Road's injected anti-piracy notice automatically. Existing chapter files and EPUBs keep the notice until they are cleaned and rebuilt. Use the one-off cleanup script:

```powershell
python scripts/clean_royalroad_watermarks.py output/argent-wings
```

The script rewrites `chapters/chapter_*.html` atomically and then rebuilds the EPUB through the normal Royal Road CLI. Cached chapters are reused; only the fiction metadata is fetched. `--no-rebuild` cleans files only, `--dry-run` previews the changes, and `--url` overrides the fiction URL derived from chapter metadata.

## Troubleshooting

| Symptom | What to try |
| --- | --- |
| `RoyalRoadChallengeError` with `--no-rr-fallback` | Re-run without `--no-rr-fallback`, or solve the check in the headed browser window. |
| Browser never appears | Install the engine with `playwright install chromium`. On Windows, closing all Chrome windows before a persistent-profile launch can help. |
| Browser stays on a challenge until timeout | Complete the Cloudflare check in the visible window; later chapters reuse the profile and cookies. |
| `Timed out waiting for Royal Road content` | Retry, check the URL still resolves on royalroad.com, or run with `--verbose` for navigation details. |
| Wrong chapter numbers in filenames | Expected: file names use reading-order position, not the number in the chapter title. |
| Cover missing from the EPUB | Check the downloaded `cover.<ext>` in the output directory. Cover failures warn and continue; `--cover` can supply one explicitly. |
| EPUB not created | Confirm Pandoc is installed and the run was not interrupted by a challenge. Use `--no-epub` only when chapter files are the desired output. |
| A chapter fails to parse | The run reports the error and continues with later chapters. Re-run to retry missing files. |

## Known limitations

- The fallback launches a real browser and is slower than the requests path.
- Cloudflare behavior can change; a challenge may require a one-time manual check.
- Royal Road chapter ordering follows the TOC order. The numeric value in a chapter title is not used for filenames or EPUB ordering.
- This project is intended for personal use. Respect Royal Road's terms and rate limits.
