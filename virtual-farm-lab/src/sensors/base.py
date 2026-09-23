"""Base sensor abstraction used by all simulated sensors."""

from abc import ABC, abstractmethod


class Sensor(ABC):
    """Abstract interface for sensor readings."""

    @abstractmethod
    def read(self) -> float:
        """Return the current sensor reading."""
