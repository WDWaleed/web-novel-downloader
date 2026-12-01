"""Royal Road scraper package.

Mirrors the ``fenrirealm`` package layout so Royal Road-specific configuration,
fetching, parsing, and orchestration stay isolated from the shared Novelight
pipeline. Submodules are imported lazily on first attribute access.
"""

from importlib import import_module

__all__ = ["config", "fetcher", "parser", "scraper"]


def __getattr__(name: str):
    if name in __all__:
        return import_module(f".{name}", __name__)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
