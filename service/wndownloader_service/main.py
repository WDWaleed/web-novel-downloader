"""Minimal FastAPI application factory for the desktop service.

M4.1 exposes health only. Auth, CORS, jobs, and library routes arrive in M5.
"""

from __future__ import annotations

from fastapi import FastAPI

from service.wndownloader_service.config import ServiceConfig


def create_app(config: ServiceConfig | None = None) -> FastAPI:
    """Create the FastAPI app without touching the network or browser."""
    settings = config or ServiceConfig.from_env()
    app = FastAPI(
        title="WNDownloader Service",
        version=settings.version,
        description="Local loopback service for the WNDownloader desktop app.",
    )
    app.state.config = settings

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "wndownloader",
            "version": settings.version,
        }

    return app
