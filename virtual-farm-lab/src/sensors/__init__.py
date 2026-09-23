"""Sensor package with base abstraction and concrete sensor placeholders."""

from .base import Sensor
from .humidity import HumiditySensor
from .soil_moisture import SoilMoistureSensor
from .temperature import TemperatureSensor

__all__ = ["Sensor", "TemperatureSensor", "HumiditySensor", "SoilMoistureSensor"]
