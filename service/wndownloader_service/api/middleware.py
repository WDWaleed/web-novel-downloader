"""ASGI middleware for bearer auth, request IDs, and request logging."""

from __future__ import annotations

import hmac
import logging
import time
import uuid

from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from service.wndownloader_service.api.errors import error_body

logger = logging.getLogger(__name__)

HEALTH_PATH = "/api/health"
_TOKEN_PREFIX = "Bearer "


class RequestContextMiddleware:
    """Protect every route outside health and annotate responses."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").casefold(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        request_id = headers.get("x-request-id") or uuid.uuid4().hex
        state = scope.setdefault("state", {})
        state["request_id"] = request_id

        path = str(scope.get("path", ""))
        app = scope.get("app")
        expected = getattr(app.state, "api_token", None) if app is not None else None
        if path != HEALTH_PATH and not _authorized(headers, expected):
            response = JSONResponse(
                error_body(
                    "validation_error",
                    "missing or invalid bearer token.",
                ),
                status_code=401,
                headers={
                    "WWW-Authenticate": "Bearer",
                    "X-Request-ID": request_id,
                },
            )
            await response(scope, receive, send)
            return

        started = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
                response_headers = MutableHeaders(scope=message)
                response_headers["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000
            logger.info(
                "%s %s -> %s %.1fms request_id=%s",
                scope.get("method", ""),
                path,
                status,
                elapsed_ms,
                request_id,
            )


def _authorized(headers: dict[str, str], expected: str | None) -> bool:
    if not expected:
        return False
    supplied = headers.get("authorization", "")
    candidate = supplied[len(_TOKEN_PREFIX) :] if supplied.startswith(_TOKEN_PREFIX) else ""
    return hmac.compare_digest(candidate, expected)
