"""Configuration defaults for the Royal Road source adapter.

Selectors come from the M0 reconnaissance recorded in ``docs/decisions.md``
(Argent Wings sample). The parser and fetcher read their defaults from here so
Royal Road behaviour can be tuned without touching shared modules.
"""

import os

BASE_URL: str = "https://www.royalroad.com"

# URL templates (format with the named fields shown).
FICTION_URL_TEMPLATE: str = f"{BASE_URL}/fiction/{{fiction_id}}/{{fiction_slug}}"
CHAPTER_URL_TEMPLATE: str = (
    FICTION_URL_TEMPLATE + "/chapter/{chapter_id}/{chapter_slug}"
)

# Deterministic smoke-test reference confirmed in decision A1.
SAMPLE_FICTION_URL: str = f"{BASE_URL}/fiction/204902/argent-wings"

# Polite network defaults. The shared retry policy in fetcher.py is reused in M4.
REQUEST_TIMEOUT: int = 30
MAX_RETRIES: int = 3
RETRY_BACKOFF: float = 2.0
REQUEST_DELAY: float = 1.5
REQUEST_JITTER: float = 0.5

# Fast-mode defaults mirror the shared CLI fast semantics (config.FAST_DELAY /
# config.FAST_JITTER) while keeping Royal Road pacing source-local.
FAST_DELAY: float = 0.1
FAST_JITTER: float = 0.05

# Playwright fallback (M9). The low-level fetch wrappers stay requests-only by
# default; the Royal Road CLI enables the fallback for v1.1.0 so live use works,
# with --no-rr-fallback as an opt-out. The profile is separate from Fenrir's so
# cookies and challenge state never mix.
BROWSER_HEADLESS: bool = False
BROWSER_TIMEOUT_MS: int = 60_000
BROWSER_CHALLENGE_POLL_SECONDS: float = 1.0
BROWSER_PROFILE_DIR: str = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".rr_browser_profile",
)
BROWSER_READY_SELECTORS: tuple[str, ...] = (
    "h1",
    "div.chapter-content",
    "table tbody tr",
)

# Anti-bot/interstitial detection. The live plain-requests 403 is Cloudflare's
# "Just a moment..." page; these signatures are specific enough to avoid normal
# fiction/chapter pages. M9 adds the Playwright fallback behind a CLI flag.
CHALLENGE_HTTP_STATUSES: tuple[int, ...] = (403,)
CHALLENGE_HTML_SIGNATURES: tuple[str, ...] = (
    "cf_chl_opt",
    "cf-browser-verification",
    "challenges.cloudflare.com",
    "<title>just a moment...</title>",
    "enable javascript and cookies to continue",
    "checking your browser before accessing",
    "attention required! | cloudflare",
    "verify you are human",
    "pardon our interruption",
)

# Fiction page selectors (primary + conservative fallbacks).
SELECTOR_FICTION_TITLE: str = "h1"
SELECTOR_FICTION_AUTHOR: str = 'h4 a[href^="/profile/"]'
SELECTOR_FICTION_COVER: str = 'div.cover-art-container img[data-type="cover"]'
SELECTOR_FICTION_COVER_FALLBACK: str = "img.thumbnail"
SELECTOR_FICTION_DESCRIPTION: str = "div.description"
SELECTOR_FICTION_DESCRIPTION_FALLBACK: str = ".fiction-description"

# Table-of-contents row selectors.
SELECTOR_CHAPTER_ROWS: str = "table tbody tr"
SELECTOR_CHAPTER_LINK: str = 'a[href*="/chapter/"]'
SELECTOR_CHAPTER_ROW_URL_FALLBACK: str = "tr[data-url]"

# Chapter page selectors. The primary content container is the live Royal Road
# layout; the fallbacks cover older/alternate chapter templates.
SELECTOR_CHAPTER_TITLE: str = "h1"
SELECTOR_CHAPTER_CONTENT: str = ".chapter-content"
SELECTOR_CHAPTER_CONTENT_FALLBACKS: tuple[str, ...] = (
    "div.chapter-inner",
    "div.chapter-text",
    "article .chapter-content",
)
SELECTOR_CHAPTER_CONTENT_REMOVE: tuple[str, ...] = (
    "script",
    "style",
    "noscript",
    "iframe",
    "form",
    ".advertisment",
    ".advertisement",
    ".ad",
    ".ads",
    ".ad-banner",
    ".author-note",
    ".author-note-portlet",
    ".portlet",
    ".nav-buttons",
    ".chapter-nav",
)
SELECTOR_CHAPTER_NAV_LINKS: str = 'a[href*="/chapter/"]'
SELECTOR_CHAPTER_NEXT_TEXT: str = "Next Chapter"
SELECTOR_CHAPTER_PREV_TEXT: str = "Previous Chapter"
