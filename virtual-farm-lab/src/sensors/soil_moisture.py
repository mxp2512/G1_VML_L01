"""Soil moisture sensor placeholder module."""

from simulation.soil import Soil

from .base import Sensor


class SoilMoistureSensor(Sensor):
    """Reads moisture from the soil placeholder model."""

    def __init__(self, soil: Soil) -> None:
        self._soil = soil

    def read(self) -> float:
        return self._soil.moisture_pct
