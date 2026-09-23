"""Statistics utilities placeholder for basic analytical operations."""

from collections.abc import Iterable


def average(values: Iterable[float]) -> float:
    """Return arithmetic mean or 0.0 for empty iterables."""
    values_list = list(values)
    return sum(values_list) / len(values_list) if values_list else 0.0
