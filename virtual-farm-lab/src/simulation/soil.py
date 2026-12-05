from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Dict
import math


@dataclass
class SoilHydraulicProps:
    soil_type: str = "loam"
    saturation_pct: float = 48.0
    field_capacity_pct: float = 32.0
    wilting_point_pct: float = 12.0
    infiltration_rate_mm_hr: float = 25.0
    drainage_coeff: float = 0.035
    leaching_factor: float = 0.015
    thermal_inertia: float = 0.85

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> SoilHydraulicProps:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


SOIL_HYDRAULIC_TABLE: Dict[str, SoilHydraulicProps] = {
    "loam": SoilHydraulicProps("loam", 48.0, 32.0, 12.0, 25.0, 0.035, 0.015, 0.85),
    "sandy_loam": SoilHydraulicProps("sandy_loam", 42.0, 22.0, 8.0, 50.0, 0.065, 0.032, 0.72),
    "clay_loam": SoilHydraulicProps("clay_loam", 54.0, 38.0, 18.0, 10.0, 0.018, 0.008, 0.92),
    "silt_loam": SoilHydraulicProps("silt_loam", 50.0, 34.0, 14.0, 18.0, 0.028, 0.012, 0.88),
    "peat": SoilHydraulicProps("peat", 68.0, 52.0, 22.0, 35.0, 0.025, 0.010, 0.94),
}


IRRIGATION_EFFICIENCY: Dict[str, dict] = {
    "drip": {"soil_efficiency": 0.92, "canopy_wetness_add": 0.0, "air_cooling_c": 0.1, "rh_boost": 1.0},
    "sprinkler": {"soil_efficiency": 0.78, "canopy_wetness_add": 45.0, "air_cooling_c": 1.2, "rh_boost": 8.0},
    "mist": {"soil_efficiency": 0.62, "canopy_wetness_add": 65.0, "air_cooling_c": 3.2, "rh_boost": 18.0},
    "flood": {"soil_efficiency": 0.86, "canopy_wetness_add": 5.0, "air_cooling_c": 0.5, "rh_boost": 4.0},
    "flushing": {"soil_efficiency": 0.88, "canopy_wetness_add": 10.0, "air_cooling_c": 0.6, "rh_boost": 5.0},
}


@dataclass
class Soil:
    moisture_pct: float = 32.0
    soil_temp_c: float = 24.0
    soil_type: str = "loam"
    root_depth_mm: float = 300.0
    last_infiltration_mm: float = 0.0
    last_evapotranspiration_mm: float = 0.0
    last_drainage_mm: float = 0.0
    last_runoff_out_mm: float = 0.0
    last_runoff_in_mm: float = 0.0
    water_stress_ks: float = 1.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Soil:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


def get_soil_props(soil_type: str) -> SoilHydraulicProps:
    key = soil_type.lower().strip()
    return SOIL_HYDRAULIC_TABLE.get(key, SOIL_HYDRAULIC_TABLE["loam"])


def compute_water_stress_ks(moisture_pct: float, props: SoilHydraulicProps) -> float:
    if moisture_pct <= props.wilting_point_pct:
        return 0.0
    raw_threshold = props.wilting_point_pct + 0.45 * (props.field_capacity_pct - props.wilting_point_pct)
    if moisture_pct >= raw_threshold:
        if moisture_pct > props.saturation_pct - 2.0:
            return 0.82
        return 1.0
    return round(
        max(0.0, min(1.0, (moisture_pct - props.wilting_point_pct) / max(raw_threshold - props.wilting_point_pct, 1e-3))),
        4,
    )


def step_soil_water_balance(
    soil: Soil,
    air_temp_c: float,
    et0_mm_hr: float,
    kc: float,
    rainfall_mm: float,
    irrigation_mm: float,
    irrigation_method: str,
    shade_pct: float,
    rain_cover_pct: float,
    mulch_active: bool,
    windbreak_active: bool,
    slope_deg: float,
    runoff_in_mm: float = 0.0,
    dt_minutes: int = 10,
) -> Soil:
    props = get_soil_props(soil.soil_type)
    dt_hours = max(dt_minutes, 1) / 60.0

    shade_factor = 1.0 - 0.45 * (max(0.0, min(95.0, shade_pct)) / 100.0)
    mulch_temp_damping = 0.55 if mulch_active else 1.0
    alpha = (1.0 - props.thermal_inertia) * mulch_temp_damping * min(1.0, dt_hours * 2.5)
    target_soil_temp = air_temp_c - (2.2 * (shade_pct / 100.0)) - (1.1 if mulch_active else 0.0)
    new_soil_temp = round(soil.soil_temp_c + alpha * (target_soil_temp - soil.soil_temp_c), 2)

    rain_blocked = max(0.0, min(100.0, rain_cover_pct)) / 100.0
    effective_rain_mm = rainfall_mm * (1.0 - rain_blocked)

    irr_meta = IRRIGATION_EFFICIENCY.get(irrigation_method.lower(), IRRIGATION_EFFICIENCY["drip"])
    effective_irrig_mm = irrigation_mm * irr_meta["soil_efficiency"]

    total_surface_water_mm = effective_rain_mm + effective_irrig_mm + runoff_in_mm
    max_infil_mm = props.infiltration_rate_mm_hr * dt_hours * (3.5 if irrigation_mm > 0 else 1.0) * (1.0 - 0.008 * min(45.0, max(0.0, slope_deg)))

    slope_rad = math.radians(max(0.0, min(45.0, slope_deg)))
    slope_runoff_frac = min(0.55, 0.12 * math.sin(slope_rad) + (0.18 if soil.moisture_pct > props.field_capacity_pct else 0.03))

    if total_surface_water_mm > max_infil_mm:
        infil_excess = total_surface_water_mm - max_infil_mm
        direct_runoff = (total_surface_water_mm - infil_excess) * slope_runoff_frac + infil_excess
    else:
        direct_runoff = total_surface_water_mm * slope_runoff_frac if effective_rain_mm > 1.0 else 0.0

    infiltrated_mm = max(0.0, total_surface_water_mm - direct_runoff)

    ks = compute_water_stress_ks(soil.moisture_pct, props)
    wind_factor = 0.78 if windbreak_active else 1.0
    mulch_evap_factor = 0.45 if mulch_active else 1.0

    etc_hourly = et0_mm_hr * kc * shade_factor * wind_factor
    soil_evap_mm = (etc_hourly * 0.32 * mulch_evap_factor) * dt_hours
    crop_transp_mm = (etc_hourly * 0.68 * ks) * dt_hours
    total_et_mm = max(0.0, soil_evap_mm + crop_transp_mm)

    irrig_share = (effective_irrig_mm / total_surface_water_mm) if total_surface_water_mm > 0 else 0.0
    infiltrated_irrig_mm = infiltrated_mm * irrig_share
    infiltrated_other_mm = infiltrated_mm - infiltrated_irrig_mm
    irrig_recharge_mm = infiltrated_other_mm + (infiltrated_irrig_mm * 6.8 if irrigation_mm > 0 else 0.0)

    moisture_conversion_pct_per_mm = 100.0 / max(soil.root_depth_mm, 100.0)
    provisional_moisture = (
        soil.moisture_pct
        + (irrig_recharge_mm - total_et_mm) * moisture_conversion_pct_per_mm
    )

    if provisional_moisture > props.field_capacity_pct:
        excess_pct = provisional_moisture - props.field_capacity_pct
        drainage_pct = props.drainage_coeff * (excess_pct ** 1.45) * (dt_hours * 6.0)
        drainage_pct = min(excess_pct, drainage_pct)
        drainage_mm = drainage_pct / moisture_conversion_pct_per_mm
    else:
        drainage_pct = 0.0
        drainage_mm = 0.0

    updated_moisture = provisional_moisture - drainage_pct
    saturation_overflow_mm = 0.0
    if updated_moisture > props.saturation_pct:
        overflow_pct = updated_moisture - props.saturation_pct
        saturation_overflow_mm = overflow_pct / moisture_conversion_pct_per_mm
        updated_moisture = props.saturation_pct

    final_moisture = round(max(2.0, min(props.saturation_pct, updated_moisture)), 3)
    new_ks = compute_water_stress_ks(final_moisture, props)

    return Soil(
        moisture_pct=final_moisture,
        soil_temp_c=new_soil_temp,
        soil_type=soil.soil_type,
        root_depth_mm=soil.root_depth_mm,
        last_infiltration_mm=round(infiltrated_mm, 3),
        last_evapotranspiration_mm=round(total_et_mm, 3),
        last_drainage_mm=round(drainage_mm, 3),
        last_runoff_out_mm=round(direct_runoff + saturation_overflow_mm, 3),
        last_runoff_in_mm=round(runoff_in_mm, 3),
        water_stress_ks=new_ks,
    )
