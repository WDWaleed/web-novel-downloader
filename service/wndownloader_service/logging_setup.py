"""Service logging with stderr output, rotation, and token redaction."""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_TOKEN_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_HANDLER_NAME = "wndownloader-service"


class RedactionFilter(logging.Filter):
    """Remove bearer tokens from any message that reaches a handler."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = _redact(message)
        if redacted != message:
            record.msg = str(redacted)
            record.args = None
        return True


def configure_logging(log_dir: Path | None = None, *, level: str = "INFO") -> None:
    """Configure one stderr handler and an optional rotating file handler."""
    root = logging.getLogger()
    root.setLevel(level)
    if any(handler.name == _HANDLER_NAME for handler in root.handlers):
        return

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    redaction = RedactionFilter()

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.set_name(_HANDLER_NAME)
    stderr_handler.setFormatter(formatter)
    stderr_handler.addFilter(redaction)
    root.addHandler(stderr_handler)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_dir / "service.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.set_name(f"{_HANDLER_NAME}-file")
        file_handler.setFormatter(formatter)
        file_handler.addFilter(redaction)
        root.addHandler(file_handler)


def _redact(value: object) -> object:
    if isinstance(value, str):
        return _TOKEN_PATTERN.sub(r"\1[redacted]", value)
    return value
