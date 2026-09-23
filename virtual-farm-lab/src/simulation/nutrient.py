"""Nutrient subsystem placeholder for future plant nutrition simulation."""

from dataclasses import dataclass


@dataclass
class Nutrient:
    """Represents nutrient concentration in the farm context."""

    concentration_pct: float = 1.0
