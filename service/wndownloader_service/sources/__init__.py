"""Service source adapters and their registry."""

from __future__ import annotations

from collections.abc import Callable

from service.wndownloader_service.core.errors import UnsupportedCapability
from service.wndownloader_service.core.protocol import SourceAdapter
from service.wndownloader_service.sources.fenrirealm import FenrirAdapter
from service.wndownloader_service.sources.novelight import NovelightAdapter
from service.wndownloader_service.sources.royalroad import RoyalRoadAdapter

AdapterFactory = Callable[[], SourceAdapter]

ADAPTER_FACTORIES: dict[str, AdapterFactory] = {
    "novelight": NovelightAdapter,
    "fenrirealm": FenrirAdapter,
    "royalroad": RoyalRoadAdapter,
}


def create_adapter(source: str) -> SourceAdapter:
    """Create the adapter for ``source`` or raise a capability error."""
    factory = ADAPTER_FACTORIES.get(source)
    if factory is None:
        raise UnsupportedCapability(
            f"unsupported_capability: unknown source {source!r}.",
            details={"source": source},
        )
    return factory()


__all__ = [
    "ADAPTER_FACTORIES",
    "AdapterFactory",
    "FenrirAdapter",
    "NovelightAdapter",
    "RoyalRoadAdapter",
    "create_adapter",
]
