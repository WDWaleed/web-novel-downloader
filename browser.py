"""Shared persistent Playwright browser session.

Fenrir Realm and Royal Road each keep their own profile directory and ready
selectors, but launch, channel fallback, cleanup, and byte requests live here.
Sources supply readiness callbacks so their challenge handling stays local
without duplicating browser lifecycle code.
"""

from __future__ import annotations

import atexit
import logging
import os
import time
from collections.abc import Callable, Sequence
from typing import Any

from browser_runtime import detect_browser_channels

logger = logging.getLogger(__name__)

_SESSIONS: list[PersistentBrowserSession] = []


class BrowserTimeoutError(TimeoutError):
    """Raised when a page never becomes ready before the session timeout."""

    def __init__(self, url: str, html: str) -> None:
        super().__init__(f"Timed out waiting for browser content at {url}")
        self.url = url
        self.html = html


class PersistentBrowserSession:
    """A lazily launched Playwright context backed by a persistent profile."""

    def __init__(
        self,
        *,
        profile_dir: str,
        headless: bool,
        timeout_ms: int,
        ready_selectors: Sequence[str] = (),
        poll_seconds: float = 1.0,
        playwright_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.profile_dir = profile_dir
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.ready_selectors = tuple(ready_selectors)
        self.poll_seconds = poll_seconds
        self._playwright_factory = playwright_factory
        self._playwright: Any = None
        self._context: Any = None
        self._launched_headless: bool | None = None
        self._launched_channel: str | None = None
        _SESSIONS.append(self)

    @property
    def active_context(self) -> Any | None:
        """Return the open context without launching one."""
        return self._context

    def get_context(self) -> Any:
        """Return the persistent context, launching or relaunching as needed."""
        if self._context is not None:
            if self._launched_headless == self.headless:
                return self._context
            self.close()

        if self._playwright is None:
            factory = self._playwright_factory or _start_playwright
            self._playwright = factory()

        os.makedirs(self.profile_dir, exist_ok=True)
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": self.profile_dir,
            "headless": self.headless,
            "viewport": {"width": 1280, "height": 900},
            "args": ["--disable-blink-features=AutomationControlled"],
            "ignore_default_args": ["--enable-automation"],
        }

        last_error: Exception | None = None
        # Installed Chrome first, Edge when Chrome is absent, then the managed
        # Playwright Chromium when neither system browser is available.
        launch_channels: tuple[str | None, ...] = (
            *detect_browser_channels(),
            None,
        )
        for channel in launch_channels:
            kwargs = dict(launch_kwargs)
            if channel is not None:
                kwargs["channel"] = channel
            try:
                self._context = self._playwright.chromium.launch_persistent_context(
                    **kwargs
                )
            except Exception as exc:
                last_error = exc
                logger.debug(
                    "Persistent browser channel %s unavailable: %s",
                    channel or "bundled Chromium",
                    exc,
                )
                continue

            self._launched_headless = self.headless
            self._launched_channel = channel
            logger.debug(
                "Launched persistent browser using %s.",
                channel or "bundled Chromium",
            )
            return self._context

        self.close()
        raise RuntimeError(
            f"Could not launch a persistent browser for {self.profile_dir}"
        ) from last_error

    def get_page(self) -> Any:
        """Open a new page in the persistent context."""
        return self.get_context().new_page()

    def fetch_html(
        self,
        url: str,
        *,
        timeout_ms: int | None = None,
        wait_until: str = "domcontentloaded",
        ready_selectors: Sequence[str] | None = None,
        is_ready: Callable[[Any, str], bool] | None = None,
        on_wait: Callable[[Any, str, bool], bool] | None = None,
        after_navigation: Callable[[Any], None] | None = None,
        raise_on_timeout: bool = False,
        tolerate_navigation_errors: bool = False,
    ) -> str:
        """Navigate to ``url`` and return HTML once the page is ready.

        ``is_ready`` receives ``(page, html)`` and wins over ``ready_selectors``.
        ``on_wait`` receives ``(page, html, prompted)`` and returns the new
        prompted flag, letting a source print a challenge hint only once.
        """
        timeout = self.timeout_ms if timeout_ms is None else timeout_ms
        selectors = tuple(
            self.ready_selectors if ready_selectors is None else ready_selectors
        )
        page = self.get_page()

        try:
            try:
                page.goto(url, wait_until=wait_until, timeout=timeout)
            except Exception as exc:
                if not tolerate_navigation_errors:
                    raise
                logger.debug(
                    "Browser navigation did not settle for %s: %s", url, exc
                )

            if after_navigation is not None:
                after_navigation(page)

            deadline = time.monotonic() + max(0, timeout) / 1000.0
            prompted = False

            while True:
                html = page.content()
                if is_ready is not None:
                    ready = is_ready(page, html)
                else:
                    ready = not selectors or _has_ready_selector(page, selectors)

                if ready:
                    logger.debug("Browser fetched %d bytes from %s", len(html), url)
                    return html

                if on_wait is not None:
                    prompted = on_wait(page, html, prompted)

                if time.monotonic() >= deadline:
                    if raise_on_timeout:
                        raise BrowserTimeoutError(url, html)
                    logger.warning(
                        "Timed out waiting for browser content at %s. "
                        "Proceeding with the current page.",
                        url,
                    )
                    return html

                time.sleep(self.poll_seconds)
        finally:
            try:
                page.close()
            except Exception:
                pass

    def request_bytes(
        self, url: str, *, timeout_ms: int | None = None
    ) -> tuple[bytes, str] | None:
        """Fetch bytes through the context's HTTP client.

        Returns ``(body, content_type)`` and rejects error, empty, or HTML
        responses so a challenge page can never become a saved asset.
        """
        timeout = self.timeout_ms if timeout_ms is None else timeout_ms
        response = self.get_context().request.get(url, timeout=timeout)
        if not response.ok:
            return None

        body = response.body()
        content_type = str(
            (response.headers or {}).get("content-type", "")
        ).lower()
        if not body or "text/html" in content_type:
            return None
        return body, content_type

    def close(self) -> None:
        """Close the context and stop Playwright; safe to call repeatedly."""
        context, self._context = self._context, None
        if context is not None:
            try:
                context.close()
            except Exception:
                pass

        playwright, self._playwright = self._playwright, None
        if playwright is not None:
            try:
                playwright.stop()
            except Exception:
                pass

        self._launched_headless = None
        self._launched_channel = None

    @classmethod
    def close_all(cls) -> None:
        """Close every session created in this process."""
        for session in tuple(_SESSIONS):
            session.close()


def _has_ready_selector(page: Any, selectors: Sequence[str]) -> bool:
    for selector in selectors:
        try:
            if page.locator(selector).count() > 0:
                return True
        except Exception:
            continue
    return False


def _start_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise RuntimeError(
            "Playwright is required for the persistent browser session."
        ) from exc
    return sync_playwright().start()


atexit.register(PersistentBrowserSession.close_all)
