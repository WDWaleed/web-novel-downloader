"""Settings and filesystem-path routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body

from service.wndownloader_service.api.deps import ContextDep
from service.wndownloader_service.api.schemas import PathsOut

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/settings")
def read_settings(context: ContextDep) -> dict[str, Any]:
    """Return every persisted setting as one JSON object."""
    return context.settings.get_all()


@router.patch("/settings")
def patch_settings(
    context: ContextDep,
    payload: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    """Merge one or more JSON settings and return the new set."""
    context.settings.set_many(payload)
    return context.settings.get_all()


@router.get("/system/paths", response_model=PathsOut)
def read_paths(context: ContextDep) -> PathsOut:
    """Return display paths without creating anything."""
    config = context.config
    return PathsOut(
        data_dir=str(config.data_dir),
        library_root=str(config.library_root),
        database_path=str(config.database_path),
        log_dir=str(config.log_dir),
        styles_path=str(config.styles_path),
        resources_dir=str(config.resources_dir),
        novels_root=str(context.files.novels_root),
    )
