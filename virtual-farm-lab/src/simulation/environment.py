"""Environment model placeholder (weather and ambient conditions)."""

from dataclasses import dataclass


@dataclass
class Environment:
    """Represents ambient farm conditions for simulation extensions."""

    temperature_c: float = 22.0
    humidity_pct: float = 55.0
