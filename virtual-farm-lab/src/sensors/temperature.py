"""Temperature sensor placeholder module."""

from simulation.environment import Environment

from .base import Sensor


class TemperatureSensor(Sensor):
    """Reads temperature from the simulation environment placeholder."""

    def __init__(self, environment: Environment) -> None:
        self._environment = environment

    def read(self) -> float:
        return self._environment.temperature_c
