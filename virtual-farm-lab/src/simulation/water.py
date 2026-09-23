"""Water subsystem placeholder for irrigation and availability state."""

from dataclasses import dataclass


@dataclass
class Water:
    """Represents water availability in the simulation."""

    level_liters: float = 100.0
