"""FastAPI application factory for the local desktop service.

M5.3 adds bearer authentication, the CORS allowlist, request IDs, error
envelopes, and graceful shutdown. Library/job routes arrive in M5.4 and M5.5.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from service.wndownloader_service.api import jobs, library, profiles, system
from service.wndownloader_service.api.deps import AdapterFactory
from service.wndownloader_service.api.errors import register_error_handlers
from service.wndownloader_service.api.middleware import RequestContextMiddleware
from service.wndownloader_service.api.previews import PreviewStore
from service.wndownloader_service.browser_profiles import BrowserProfileManager
from service.wndownloader_service.config import ServiceConfig
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.db import Database
from service.wndownloader_service.presentation import (
    CoverFetcher,
    backfill_source_covers,
    fetch_remote_cover,
)
from service.wndownloader_service.provisioning import RuntimeProvisioner
from service.wndownloader_service.scheduler import JobScheduler
from service.wndownloader_service.sources import create_adapter
from service.wndownloader_service.worker import JobWorker, ServiceJobExecutor

CORS_METHODS = ["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"]
CORS_HEADERS = ["Authorization", "Content-Type", "X-Request-ID", "Range"]
CORS_EXPOSE = ["X-Request-ID", "Content-Range", "Accept-Ranges"]

logger = logging.getLogger(__name__)


def log_runtime_diagnostics(provisioner: RuntimeProvisioner) -> None:
    """Log Pandoc, browser, and Chromium versions once at service startup."""
    diagnostics = provisioner.diagnostics()
    pandoc = diagnostics["pandoc"]
    browser = diagnostics["browser"]
    chromium = browser["chromium"]
    logger.info(
        "Runtime: pandoc=%s (%s), browsers=%s, chromium=%s installed=%s, epub=%s",
        pandoc.get("version") or "unavailable",
        pandoc.get("source") or "none",
        ",".join(browser.get("channels") or []) or "none",
        chromium.get("expected_revision") or "unknown",
        chromium.get("installed"),
        "available" if diagnostics["epub_available"] else "unavailable",
    )
    if not diagnostics["epub_available"]:
        logger.warning(
            "EPUB generation is unavailable: %s",
            pandoc.get("error") or "Pandoc 3.x was not found.",
        )
    if browser.get("needs_chromium"):
        logger.info(
            "No Chrome or Edge installation was detected; the app can install "
            "the pinned Playwright Chromium revision %s.",
            chromium.get("expected_revision") or "unknown",
        )


def create_app(
    config: ServiceConfig | None = None,
    *,
    database: Database | None = None,
    token: str | None = None,
    start_background: bool = True,
    adapter_factory: AdapterFactory = create_adapter,
    cover_fetcher: CoverFetcher = fetch_remote_cover,
    previews: PreviewStore | None = None,
    profile_manager: BrowserProfileManager | None = None,
    provisioner: RuntimeProvisioner | None = None,
) -> FastAPI:
    """Create the app without downloading, opening a browser, or blocking."""
    settings = config or ServiceConfig.from_env()
    context = AppContext.create(settings, database)
    bearer_token = settings.api_token if token is None else token
    browser_profiles = (
        profile_manager if profile_manager is not None else BrowserProfileManager()
    )
    runtime = provisioner if provisioner is not None else RuntimeProvisioner()
    executor = ServiceJobExecutor(
        context,
        adapter_factory=adapter_factory,
        cover_fetcher=cover_fetcher,
    )
    worker = JobWorker(context, executor=executor) if start_background else None
    scheduler = (
        JobScheduler(
            context, worker, adapter_factory=adapter_factory
        )
        if worker is not None and settings.feature_flags.scheduler
        else None
    )

    def backfill_covers() -> None:
        try:
            backfill_source_covers(context, fetcher=cover_fetcher)
        except Exception:
            logger.exception("Source cover backfill failed.")

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        context.initialize()
        log_runtime_diagnostics(runtime)
        backfill = threading.Thread(
            target=backfill_covers,
            name="wndownloader-cover-backfill",
            daemon=True,
        )
        application.state.cover_backfill = backfill
        backfill.start()
        if worker is not None:
            worker.start()
        if scheduler is not None:
            scheduler.start()
        application.state.started = True
        try:
            yield
        finally:
            application.state.stopping = True
            if scheduler is not None:
                scheduler.stop()
            if worker is not None:
                worker.stop()
            browser_profiles.shutdown()
            context.close()
            application.state.started = False

    app = FastAPI(
        title="WNDownloader Service",
        version=settings.version,
        description="Local loopback service for the WNDownloader desktop app.",
        lifespan=lifespan,
    )
    app.state.config = settings
    app.state.context = context
    app.state.api_token = bearer_token
    app.state.start_background = start_background
    app.state.shutdown_event = threading.Event()
    app.state.started = False
    app.state.stopping = False
    app.state.previews = previews if previews is not None else PreviewStore()
    app.state.adapter_factory = adapter_factory
    app.state.cover_fetcher = cover_fetcher
    app.state.cover_backfill = None
    app.state.worker = worker
    app.state.scheduler = scheduler
    app.state.profile_manager = browser_profiles
    app.state.provisioner = runtime

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=CORS_METHODS,
        allow_headers=CORS_HEADERS,
        expose_headers=CORS_EXPOSE,
    )
    register_error_handlers(app)
    app.include_router(library.router)
    app.include_router(system.router)
    app.include_router(jobs.router)
    app.include_router(profiles.router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "wndownloader",
            "version": settings.version,
        }

    @app.post("/api/system/shutdown", status_code=202)
    def shutdown(request: Request) -> dict[str, str]:
        request.app.state.shutdown_event.set()
        server = getattr(request.app.state, "server", None)
        if server is not None:
            server.should_exit = True
        return {"status": "shutting_down"}

    return app
