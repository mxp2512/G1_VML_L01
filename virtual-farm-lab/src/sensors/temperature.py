from __future__ import annotations
from .base import Sensor


class TemperatureSensor(Sensor):
    sensor_name = "air_temperature"

    def __init__(self, sensor_id: str = "SEN-TEMP-01", zone_id: str = "ALL", base_c: float = 26.0, seed: int = 42) -> None:
        super().__init__(
            sensor_id=sensor_id,
            zone_id=zone_id,
            unit="°C",
            noise_std=0.20,
            min_val=-15.0,
            max_val=60.0,
            seed=seed,
        )
        self.base_c = base_c
        self._last_measured = base_c

    def read(self) -> float:
        return self._last_measured if self._last_measured is not None else self.base_c


class SoilTemperatureSensor(Sensor):
    sensor_name = "soil_temperature"

    def __init__(self, sensor_id: str = "SEN-STEMP-01", zone_id: str = "Z-01", base_c: float = 24.0, seed: int = 43) -> None:
        super().__init__(
            sensor_id=sensor_id,
            zone_id=zone_id,
            unit="°C",
            noise_std=0.15,
            min_val=-5.0,
            max_val=55.0,
            seed=seed,
        )
        self.base_c = base_c
        self._last_measured = base_c
