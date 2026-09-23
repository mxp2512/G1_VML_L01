"""Soil model placeholder for moisture and composition state."""

from dataclasses import dataclass


@dataclass
class Soil:
    """Represents soil-related properties for the farm."""

    moisture_pct: float = 35.0
