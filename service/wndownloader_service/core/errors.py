"""Typed service errors and the stable API error envelope.

The API serializes :meth:`ServiceError.to_dict` directly, so routes and the
engine share one error vocabulary. ``ChapterGap`` and ``EndOfSeries`` are the
two source-control signals reserved for sequential Fenrir Realm runs.
"""

from __future__ import annotations

from typing import Any, Literal

ErrorCode = Literal[
    "validation_error",
    "not_found",
    "conflict",
    "unsupported_capability",
    "source_error",
    "challenge_required",
    "parse_error",
    "filesystem_error",
    "job_cancelled",
    "job_interrupted",
    "browser_error",
    "epub_unavailable",
    "internal_error",
]


class ServiceError(Exception):
    """Base error that maps to the ``{code, message, details, retryable}`` API shape."""

    code: ErrorCode = "internal_error"
    retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = dict(details or {})
        if retryable is not None:
            self.retryable = retryable

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready API error envelope."""
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.details:
            payload["details"] = self.details
        return payload


class ValidationError(ServiceError):
    code = "validation_error"


class NotFoundError(ServiceError):
    code = "not_found"


class ConflictError(ServiceError):
    code = "conflict"


class UnsupportedCapability(ServiceError):
    code = "unsupported_capability"


class SourceError(ServiceError):
    code: ErrorCode = "source_error"
    retryable = True


class ChallengeRequired(SourceError):
    code = "challenge_required"
    retryable = True


class ParseError(ServiceError):
    code = "parse_error"


class FilesystemError(ServiceError):
    code = "filesystem_error"


class JobCancelled(ServiceError):
    code = "job_cancelled"


class BrowserError(ServiceError):
    """A visible profile browser could not be launched or controlled."""

    code = "browser_error"
    retryable = True


class EpubUnavailable(ServiceError):
    """Pandoc is missing or not a supported 3.x build, so EPUBs cannot be built."""

    code = "epub_unavailable"


class InternalError(ServiceError):
    code = "internal_error"


class ChapterGap(SourceError):
    """A sequential source returned a transient gap instead of a chapter."""

    def __init__(
        self,
        chapter_number: str = "",
        *,
        url: str = "",
        message: str | None = None,
    ) -> None:
        self.chapter_number = chapter_number
        self.url = url
        super().__init__(
            message
            or f"Chapter gap at {chapter_number or url or 'unknown chapter'}",
            details={"chapter_number": chapter_number, "url": url},
        )


class EndOfSeries(Exception):
    """A sequential source reached its explicit end marker."""
