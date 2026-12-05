from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Optional, Dict, Any, List
import random


@dataclass
class SensorFaultConfig:
    noise_multiplier: float = 1.0
    missing_prob: float = 0.0
    stuck_prob: float = 0.0
    drift_per_hour: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> SensorFaultConfig:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class SensorReading:
    sensor_id: str
    sensor_type: str
    zone_id: str
    timestamp: str
    sim_minute: int
    raw_physical_value: float
    measured_value: Optional[float]
    unit: str
    sampling_interval_min: int
    sampling_mode: str
    status: str = "OK"
    noise_applied: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> SensorReading:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


class Sensor:
    sensor_name = "base"

    def __init__(
        self,
        sensor_id: str = "SEN-00",
        zone_id: str = "ALL",
        unit: str = "",
        noise_std: float = 0.2,
        min_val: float = -100.0,
        max_val: float = 10000.0,
        seed: int = 42,
    ) -> None:
        self.sensor_id = sensor_id
        self.zone_id = zone_id
        self.unit = unit
        self.noise_std = noise_std
        self.min_val = min_val
        self.max_val = max_val
        self.rng = random.Random(seed)
        self._last_measured: Optional[float] = None
        self._cumulative_drift: float = 0.0

    def read(self) -> float:
        return self._last_measured if self._last_measured is not None else 0.0

    def to_state(self) -> dict:
        rng_version, rng_internal, rng_gauss = self.rng.getstate()
        state = {
            "last_measured": self._last_measured,
            "cumulative_drift": self._cumulative_drift,
            "rng_state": [rng_version, list(rng_internal), rng_gauss],
        }
        if hasattr(self, "moisture_pct"):
            state["moisture_pct"] = getattr(self, "moisture_pct")
        return state

    def load_state(self, data: dict) -> None:
        self._last_measured = data.get("last_measured")
        self._cumulative_drift = float(data.get("cumulative_drift", 0.0))
        if hasattr(self, "moisture_pct") and "moisture_pct" in data:
            setattr(self, "moisture_pct", float(data["moisture_pct"]))
        rng_state = data.get("rng_state")
        if isinstance(rng_state, list) and len(rng_state) == 3:
            self.rng.setstate((int(rng_state[0]), tuple(rng_state[1]), rng_state[2]))

    def measure(
        self,
        true_value: float,
        timestamp: str,
        sim_minute: int,
        sampling_interval_min: int = 10,
        sampling_mode: str = "Diurnal-10min",
        fault_cfg: Optional[SensorFaultConfig] = None,
    ) -> SensorReading:
        fcfg = fault_cfg or SensorFaultConfig()
        self._cumulative_drift += fcfg.drift_per_hour * (sampling_interval_min / 60.0)

        if fcfg.missing_prob > 0.0 and self.rng.random() < fcfg.missing_prob:
            return SensorReading(
                sensor_id=self.sensor_id,
                sensor_type=self.sensor_name,
                zone_id=self.zone_id,
                timestamp=timestamp,
                sim_minute=sim_minute,
                raw_physical_value=round(true_value, 3),
                measured_value=None,
                unit=self.unit,
                sampling_interval_min=sampling_interval_min,
                sampling_mode=sampling_mode,
                status="MISSING_PACKET",
                noise_applied=0.0,
            )

        if fcfg.stuck_prob > 0.0 and self._last_measured is not None and self.rng.random() < fcfg.stuck_prob:
            return SensorReading(
                sensor_id=self.sensor_id,
                sensor_type=self.sensor_name,
                zone_id=self.zone_id,
                timestamp=timestamp,
                sim_minute=sim_minute,
                raw_physical_value=round(true_value, 3),
                measured_value=self._last_measured,
                unit=self.unit,
                sampling_interval_min=sampling_interval_min,
                sampling_mode=sampling_mode,
                status="STUCK_AT_FAULT",
                noise_applied=round(self._last_measured - true_value, 4),
            )

        sigma = self.noise_std * max(0.0, fcfg.noise_multiplier)
        noise = self.rng.gauss(0.0, sigma) if sigma > 0.0 else 0.0
        noisy_val = max(self.min_val, min(self.max_val, true_value + noise + self._cumulative_drift))
        measured = round(noisy_val, 2)
        self._last_measured = measured
        status = "HIGH_NOISE" if abs(noise) > 2.5 * max(self.noise_std, 0.01) else "OK"

        return SensorReading(
            sensor_id=self.sensor_id,
            sensor_type=self.sensor_name,
            zone_id=self.zone_id,
            timestamp=timestamp,
            sim_minute=sim_minute,
            raw_physical_value=round(true_value, 3),
            measured_value=measured,
            unit=self.unit,
            sampling_interval_min=sampling_interval_min,
            sampling_mode=sampling_mode,
            status=status,
            noise_applied=round(noise, 4),
        )
