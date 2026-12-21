"""FlareSolverr fetch backend — https://github.com/FlareSolverr/FlareSolverr.

Talks to ``{base_url}/v1`` with ``cmd`` "request.get" / "sessions.destroy".
"""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 4
RETRY_BACKOFF_SECONDS = (2.0, 4.0, 8.0)
DEFAULT_SESSION_NAME = "wndownloader"
MIN_RESPONSE_BYTES = 1000
DEFAULT_EXPECT_MARKER = "reader-area"
DEFAULT_REJECT_MARKERS = ("Verifying access",)
HTTP_GRACE_SECONDS = 30.0


class FlareSolverrError(Exception):
    """A FlareSolverr fetch failed; ``retryable`` marks session-recovery candidates."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


def _validate_content(
    html: str,
    url: str,
    expect_marker: str | None,
    reject_markers: tuple[str, ...],
    min_bytes: int,
) -> None:
    for marker in reject_markers:
        if marker in html:
            raise FlareSolverrError(
                f"response for {url} contains challenge marker {marker!r}",
                retryable=True,
            )
    size = len(html.encode("utf-8", errors="replace"))
    if size < min_bytes:
        raise FlareSolverrError(
            f"response for {url} is {size} bytes, below the {min_bytes}-byte floor"
        )
    if expect_marker is not None and expect_marker not in html:
        raise FlareSolverrError(
            f"response for {url} is missing expected marker {expect_marker!r}"
        )


class FlareSolverrClient:
    """Fetches rendered pages through FlareSolverr using a named session."""

    def __init__(self, base_url: str, session_name: str = DEFAULT_SESSION_NAME) -> None:
        self._endpoint = f"{base_url.rstrip('/')}/v1"
        self._session_name = session_name

    def fetch(
        self,
        url: str,
        timeout_ms: int = 60_000,
        *,
        expect_marker: str | None = DEFAULT_EXPECT_MARKER,
        reject_markers: tuple[str, ...] = DEFAULT_REJECT_MARKERS,
        min_bytes: int = MIN_RESPONSE_BYTES,
    ) -> str:
        """Return rendered HTML for ``url``; raise FlareSolverrError on failure.

        Retryable failures (transport errors, status != "ok", challenge-marker
        rejections) destroy the named session and retry with backoff, capped at
        MAX_ATTEMPTS attempts. Deterministic failures (byte floor, missing
        expect_marker, solution status != 200, malformed solver envelopes)
        raise immediately after a single attempt.
        """
        last_error = "unknown failure"
        for attempt in range(MAX_ATTEMPTS):
            try:
                html = self._request_get(url, timeout_ms)
                _validate_content(html, url, expect_marker, reject_markers, min_bytes)
                return html
            except FlareSolverrError as exc:
                if not exc.retryable:
                    raise
                last_error = str(exc)
                if attempt + 1 < MAX_ATTEMPTS:
                    logger.warning(
                        "FlareSolverr attempt %d/%d for %s failed: %s; "
                        "destroying session and retrying",
                        attempt + 1,
                        MAX_ATTEMPTS,
                        url,
                        exc,
                    )
                    self._destroy_session()
                    time.sleep(RETRY_BACKOFF_SECONDS[attempt])
        raise FlareSolverrError(
            f"FlareSolverr failed to fetch {url} after "
            f"{MAX_ATTEMPTS} attempts: {last_error}",
            retryable=True,
        )

    def _request_get(self, url: str, timeout_ms: int) -> str:
        data = self._post(
            {
                "cmd": "request.get",
                "url": url,
                "maxTimeout": timeout_ms,
                "session": self._session_name,
            },
            timeout_ms,
        )
        if data.get("status") != "ok":
            raise FlareSolverrError(
                f"status {data.get('status')!r}: {data.get('message') or 'no message'}",
                retryable=True,
            )
        solution = data.get("solution")
        if not isinstance(solution, dict):
            raise FlareSolverrError("response is missing the 'solution' object")
        status = solution.get("status")
        if status != 200:
            raise FlareSolverrError(f"solution status {status} for {url}")
        response = solution.get("response")
        if not isinstance(response, str) or not response:
            raise FlareSolverrError(f"solution for {url} carries no HTML response")
        return response

    def _post(self, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        try:
            response = requests.post(
                self._endpoint,
                json=payload,
                timeout=timeout_ms / 1000 + HTTP_GRACE_SECONDS,
            )
        except requests.exceptions.RequestException as exc:
            raise FlareSolverrError(
                f"transport error at {self._endpoint}: {exc}", retryable=True
            ) from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise FlareSolverrError(
                f"non-JSON reply (HTTP {response.status_code}) from {self._endpoint}"
            ) from exc
        if not isinstance(data, dict):
            raise FlareSolverrError(f"non-object JSON reply from {self._endpoint}")
        if response.status_code != 200:
            raise FlareSolverrError(
                f"HTTP {response.status_code} from {self._endpoint}: "
                f"{data.get('message') or data}"
            )
        return data

    def _destroy_session(self) -> None:
        try:
            requests.post(
                self._endpoint,
                json={"cmd": "sessions.destroy", "session": self._session_name},
                timeout=HTTP_GRACE_SECONDS,
            )
        except requests.exceptions.RequestException as exc:
            logger.warning("FlareSolverr session destroy failed: %s", exc)
