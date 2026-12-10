from __future__ import annotations
from .base import Sensor


class HumiditySensor(Sensor):
    sensor_name = "relative_humidity"

    def __init__(self, sensor_id: str = "SEN-HUM-01", zone_id: str = "ALL", base_pct: float = 65.0, seed: int = 44) -> None:
        super().__init__(
            sensor_id=sensor_id,
            zone_id=zone_id,
            unit="%",
            noise_std=0.80,
            min_val=5.0,
            max_val=100.0,
            seed=seed,
        )
        self.base_pct = base_pct
        self._last_measured = base_pct

    def read(self) -> float:
        return self._last_measured if self._last_measured is not None else self.base_pct


class VPDSensor(Sensor):
    sensor_name = "vpd"

    def __init__(self, sensor_id: str = "SEN-VPD-01", zone_id: str = "ALL", base_kpa: float = 0.85, seed: int = 45) -> None:
        super().__init__(
            sensor_id=sensor_id,
            zone_id=zone_id,
            unit="kPa",
            noise_std=0.03,
            min_val=0.0,
            max_val=6.5,
            seed=seed,
        )
        self.base_kpa = base_kpa
        self._last_measured = base_kpa
