"""Per-source browser profile routes for the human-in-the-loop challenge flow."""

from __future__ import annotations

from fastapi import APIRouter

from service.wndownloader_service.api.deps import ProfilesDep
from service.wndownloader_service.api.schemas import (
    ProfileOut,
    ProfileResetOut,
    ProfileResetRequest,
    ProfilesOut,
    ProfileTestOut,
)

router = APIRouter(prefix="/api", tags=["profiles"])


@router.get("/profiles", response_model=ProfilesOut)
def list_profiles(profiles: ProfilesDep) -> ProfilesOut:
    """Return every source's profile path, existence, and browser state."""
    return ProfilesOut(
        profiles=[
            ProfileOut(**item) for item in profiles.list_statuses()
        ]
    )


@router.get("/profiles/{source}", response_model=ProfileOut)
def get_profile(source: str, profiles: ProfilesDep) -> ProfileOut:
    """Return one source's browser profile state."""
    return ProfileOut(**profiles.status(source))


@router.post("/profiles/{source}/open", response_model=ProfileOut)
def open_profile_browser(source: str, profiles: ProfilesDep) -> ProfileOut:
    """Open the source's visible persistent browser at its login page."""
    return ProfileOut(**profiles.open_browser(source))


@router.post("/profiles/{source}/close", response_model=ProfileOut)
def close_profile_browser(source: str, profiles: ProfilesDep) -> ProfileOut:
    """Close the source's visible browser, if one is open."""
    return ProfileOut(**profiles.close_browser(source))


@router.post("/profiles/{source}/reset", response_model=ProfileResetOut)
def reset_profile(
    source: str, payload: ProfileResetRequest, profiles: ProfilesDep
) -> ProfileResetOut:
    """Delete one source's profile after explicit confirmation."""
    return ProfileResetOut(
        **profiles.reset_profile(source, confirm=payload.confirm)
    )


@router.post("/profiles/{source}/test", response_model=ProfileTestOut)
def test_profile(source: str, profiles: ProfilesDep) -> ProfileTestOut:
    """Probe the source page with this profile and report the outcome."""
    return ProfileTestOut(**profiles.test_profile(source))
