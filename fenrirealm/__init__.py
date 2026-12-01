"""Fenrir Realm scraper package.

Exposes submodules lazily so callers can reference attributes like
``fenrirealm.fetcher`` without forcing eager imports.
"""

from importlib import import_module

__all__ = ["config", "fetcher", "parser", "scraper"]


def __getattr__(name: str):
    if name in __all__:
        return import_module(f".{name}", __name__)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
