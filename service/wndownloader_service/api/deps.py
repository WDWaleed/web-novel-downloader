"""FastAPI dependencies that resolve the service context and adapters."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from service.wndownloader_service.api.previews import PreviewStore
from service.wndownloader_service.browser_profiles import BrowserProfileManager
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.protocol import SourceAdapter
from service.wndownloader_service.presentation import CoverFetcher
from service.wndownloader_service.provisioning import RuntimeProvisioner

AdapterFactory = Callable[[str], SourceAdapter]


def get_context(request: Request) -> AppContext:
    """Return the initialized service context for one request."""
    context: AppContext = request.app.state.context
    context.initialize()
    return context


def get_previews(request: Request) -> PreviewStore:
    previews: PreviewStore = request.app.state.previews
    return previews


def get_adapter_factory(request: Request) -> AdapterFactory:
    factory: AdapterFactory = request.app.state.adapter_factory
    return factory


def get_cover_fetcher(request: Request) -> CoverFetcher:
    fetcher: CoverFetcher = request.app.state.cover_fetcher
    return fetcher


def get_profiles(request: Request) -> BrowserProfileManager:
    profiles: BrowserProfileManager = request.app.state.profile_manager
    return profiles


def get_provisioner(request: Request) -> RuntimeProvisioner:
    provisioner: RuntimeProvisioner = request.app.state.provisioner
    return provisioner


ContextDep = Annotated[AppContext, Depends(get_context)]
PreviewsDep = Annotated[PreviewStore, Depends(get_previews)]
AdapterFactoryDep = Annotated[AdapterFactory, Depends(get_adapter_factory)]
CoverFetcherDep = Annotated[CoverFetcher, Depends(get_cover_fetcher)]
ProfilesDep = Annotated[BrowserProfileManager, Depends(get_profiles)]
ProvisionerDep = Annotated[RuntimeProvisioner, Depends(get_provisioner)]
