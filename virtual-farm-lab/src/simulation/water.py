from __future__ import annotations
from dataclasses import dataclass, asdict


@dataclass
class Water:
    reservoir_capacity_liters: float = 50000.0
    level_liters: float = 42000.0
    rainwater_harvest_area_m2: float = 400.0
    pump_power_kw: float = 1.5
    pump_max_flow_lpm: float = 120.0
    total_irrigation_liters: float = 0.0
    total_rain_harvested_liters: float = 0.0
    total_energy_kwh: float = 0.0
    total_cost_usd: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Water:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)

    def harvest_rainwater(self, rainfall_mm: float, roof_coverage_ratio: float = 0.65) -> float:
        if rainfall_mm <= 0.0:
            return 0.0
        harvested = rainfall_mm * self.rainwater_harvest_area_m2 * max(0.2, roof_coverage_ratio) * 0.85
        space = max(0.0, self.reservoir_capacity_liters - self.level_liters)
        actual_added = min(space, harvested)
        self.level_liters = round(self.level_liters + actual_added, 2)
        self.total_rain_harvested_liters = round(self.total_rain_harvested_liters + actual_added, 2)
        return round(actual_added, 2)

    def withdraw_for_irrigation(
        self,
        requested_liters: float,
        electricity_price_usd_kwh: float = 0.085,
        water_price_usd_m3: float = 0.35,
    ) -> tuple[float, float]:
        if requested_liters <= 0.0 or self.level_liters <= 0.0:
            return 0.0, 0.0
        actual_liters = min(self.level_liters, requested_liters)
        self.level_liters = round(self.level_liters - actual_liters, 2)
        self.total_irrigation_liters = round(self.total_irrigation_liters + actual_liters, 2)

        pump_hours = (actual_liters / max(self.pump_max_flow_lpm, 10.0)) / 60.0
        pump_kwh = round(pump_hours * self.pump_power_kw, 4)
        self.total_energy_kwh = round(self.total_energy_kwh + pump_kwh, 4)

        cost = pump_kwh * electricity_price_usd_kwh + (actual_liters / 1000.0) * water_price_usd_m3
        self.total_cost_usd = round(self.total_cost_usd + cost, 4)
        return round(actual_liters, 2), pump_kwh

    def record_auxiliary_power(
        self,
        power_kw: float,
        dt_minutes: int,
        electricity_price_usd_kwh: float = 0.085,
    ) -> float:
        if power_kw <= 0.0 or dt_minutes <= 0:
            return 0.0
        kwh = round(power_kw * (dt_minutes / 60.0), 4)
        self.total_energy_kwh = round(self.total_energy_kwh + kwh, 4)
        self.total_cost_usd = round(self.total_cost_usd + kwh * electricity_price_usd_kwh, 4)
        return kwh

    def refill_reservoir(self, liters: float, water_price_usd_m3: float = 0.35) -> float:
        space = max(0.0, self.reservoir_capacity_liters - self.level_liters)
        added = min(space, max(0.0, liters))
        self.level_liters = round(self.level_liters + added, 2)
        self.total_cost_usd = round(self.total_cost_usd + (added / 1000.0) * water_price_usd_m3, 4)
        return round(added, 2)
