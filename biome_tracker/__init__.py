from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .core import BiomeTracker

__all__ = ["BiomeTracker"]


def __getattr__(name: str):
    if name == "BiomeTracker":
        from .core import BiomeTracker

        globals()[name] = BiomeTracker
        return BiomeTracker
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
