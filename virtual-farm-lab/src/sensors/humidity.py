"""Humidity sensor placeholder module."""

from simulation.environment import Environment

from .base import Sensor


class HumiditySensor(Sensor):
    """Reads humidity from the simulation environment placeholder."""

    def __init__(self, environment: Environment) -> None:
        self._environment = environment

    def read(self) -> float:
        return self._environment.humidity_pct
