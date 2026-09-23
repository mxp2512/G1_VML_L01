"""In-memory repository placeholder for simulation records."""

from collections.abc import Iterable


class Repository:
    """Simple in-memory storage to keep project wiring import-safe."""

    def __init__(self) -> None:
        self._items: list[dict] = []

    def add(self, item: dict) -> None:
        """Store one record in memory."""
        self._items.append(item)

    def all(self) -> Iterable[dict]:
        """Return all stored records."""
        return tuple(self._items)
