"""Stable API error responses shared by every route."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from service.wndownloader_service.core.errors import ServiceError

logger = logging.getLogger(__name__)

STATUS_BY_CODE = {
    "validation_error": 422,
    "not_found": 404,
    "conflict": 409,
    "unsupported_capability": 409,
    "source_error": 502,
    "challenge_required": 409,
    "parse_error": 502,
    "filesystem_error": 500,
    "job_cancelled": 409,
    "job_interrupted": 500,
    "browser_error": 503,
    "epub_unavailable": 503,
    "internal_error": 500,
}


def error_body(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "code": code,
        "message": message,
        "retryable": retryable,
    }
    if details:
        body["details"] = details
    return body


def register_error_handlers(app: FastAPI) -> None:
    """Install one envelope for service, validation, and HTTP errors."""

    @app.exception_handler(ServiceError)
    async def service_error_handler(
        request: Request, exc: ServiceError
    ) -> JSONResponse:
        return JSONResponse(
            exc.to_dict(),
            status_code=STATUS_BY_CODE.get(exc.code, 500),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            error_body(
                "validation_error",
                "request validation failed.",
                details={"errors": jsonable_encoder(exc.errors())},
            ),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict):
            body = detail
        else:
            code = {
                404: "not_found",
                409: "conflict",
                422: "validation_error",
            }.get(exc.status_code, "validation_error")
            body = error_body(code, str(detail or "request failed."))
        return JSONResponse(body, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(Exception)
    async def unexpected_error_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "")
        logger.exception(
            "Unhandled API error request_id=%s path=%s",
            request_id,
            request.url.path,
        )
        return JSONResponse(
            error_body(
                "internal_error",
                "the service failed to handle the request.",
                retryable=True,
                details={"request_id": request_id} if request_id else None,
            ),
            status_code=500,
        )
