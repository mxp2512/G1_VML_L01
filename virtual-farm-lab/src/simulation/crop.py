from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Dict


@dataclass
class CropProfile:
    crop_type: str = "Tomato"
    kc_initial: float = 0.60
    kc_mid: float = 1.15
    kc_late: float = 0.80
    optimal_temp_min_c: float = 18.0
    optimal_temp_max_c: float = 29.0
    base_gdd_temp_c: float = 10.0
    optimal_moisture_min_pct: float = 24.0
    optimal_moisture_max_pct: float = 36.0
    optimal_ph_min: float = 6.0
    optimal_ph_max: float = 6.8
    optimal_vpd_min_kpa: float = 0.65
    optimal_vpd_max_kpa: float = 1.35
    max_ec_tolerance_ds_m: float = 2.5
    uptake_n_mg_hr: float = 0.14
    uptake_p_mg_hr: float = 0.05
    uptake_k_mg_hr: float = 0.18

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> CropProfile:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


CROP_PROFILES: Dict[str, CropProfile] = {
    "Tomato": CropProfile("Tomato", 0.60, 1.15, 0.80, 18.0, 29.0, 10.0, 24.0, 36.0, 6.0, 6.8, 0.65, 1.35, 2.5, 0.14, 0.05, 0.18),
    "Lettuce": CropProfile("Lettuce", 0.70, 1.00, 0.95, 14.0, 24.0, 5.0, 28.0, 40.0, 6.0, 7.0, 0.50, 1.10, 1.8, 0.16, 0.04, 0.12),
    "Strawberry": CropProfile("Strawberry", 0.40, 0.85, 0.75, 15.0, 26.0, 7.0, 26.0, 38.0, 5.5, 6.5, 0.55, 1.20, 1.5, 0.11, 0.06, 0.15),
    "Coffee": CropProfile("Coffee", 0.90, 1.05, 0.95, 18.0, 28.0, 12.0, 22.0, 35.0, 5.2, 6.3, 0.60, 1.40, 2.2, 0.13, 0.04, 0.14),
    "BellPepper": CropProfile("BellPepper", 0.60, 1.05, 0.90, 20.0, 30.0, 10.0, 25.0, 36.0, 6.0, 6.8, 0.70, 1.35, 2.5, 0.13, 0.05, 0.16),
    "Cucumber": CropProfile("Cucumber", 0.60, 1.00, 0.75, 20.0, 31.0, 10.0, 28.0, 42.0, 5.8, 6.7, 0.60, 1.30, 2.5, 0.15, 0.06, 0.17),
    "RicePaddy": CropProfile("RicePaddy", 1.05, 1.20, 0.90, 22.0, 34.0, 10.0, 38.0, 54.0, 5.5, 7.0, 0.50, 1.50, 3.0, 0.18, 0.06, 0.15),
    "Melon": CropProfile("Melon", 0.50, 1.05, 0.75, 21.0, 32.0, 11.0, 22.0, 34.0, 6.0, 6.8, 0.75, 1.45, 2.4, 0.12, 0.05, 0.19),
    "Herbs": CropProfile("Herbs", 0.65, 0.95, 0.85, 16.0, 27.0, 8.0, 24.0, 36.0, 5.8, 6.8, 0.55, 1.25, 2.0, 0.10, 0.03, 0.10),
}


@dataclass
class CropState:
    crop_type: str = "Tomato"
    growth_stage: str = "Vegetative"
    gdd_accumulated: float = 340.0
    biomass_g_m2: float = 420.0
    health_score_pct: float = 92.0
    leaf_wetness_pct: float = 12.0
    disease_risk_pct: float = 8.0
    stress_water_pct: float = 0.0
    stress_thermal_pct: float = 0.0
    stress_vpd_pct: float = 0.0
    stress_nutrient_pct: float = 0.0
    kc_current: float = 0.95

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> CropState:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


def get_crop_profile(crop_type: str) -> CropProfile:
    for k, prof in CROP_PROFILES.items():
        if k.lower() == crop_type.lower().replace(" ", ""):
            return prof
    return CROP_PROFILES["Tomato"]


def step_crop_physiology(
    crop: CropState,
    air_temp_c: float,
    humidity_pct: float,
    vpd_kpa: float,
    solar_par_umol: float,
    wind_speed_ms: float,
    rainfall_mm: float,
    water_stress_ks: float,
    nitrogen_mg_kg: float,
    phosphorus_mg_kg: float,
    potassium_mg_kg: float,
    ph_avail: float,
    ec_ds_m: float,
    canopy_wetness_input: float = 0.0,
    ventilation_fan_pct: float = 0.0,
    fungicide_applied: bool = False,
    dt_minutes: int = 10,
) -> CropState:
    prof = get_crop_profile(crop.crop_type)
    dt_hours = max(dt_minutes, 1) / 60.0

    gdd_increment = max(0.0, air_temp_c - prof.base_gdd_temp_c) * (dt_hours / 24.0)
    new_gdd = round(crop.gdd_accumulated + gdd_increment, 2)

    if new_gdd < 180.0:
        stage = "Seedling"
        kc = prof.kc_initial
    elif new_gdd < 520.0:
        stage = "Vegetative"
        kc = round((prof.kc_initial + prof.kc_mid) / 2.0, 3)
    elif new_gdd < 900.0:
        stage = "Flowering & Fruit Set"
        kc = prof.kc_mid
    else:
        stage = "Maturation & Harvest"
        kc = prof.kc_late

    rain_wetness = min(75.0, rainfall_mm * 25.0)
    dew_wetness = 18.0 if humidity_pct > 90.0 else 0.0
    fan_drying = (ventilation_fan_pct / 100.0) * (45.0 if ventilation_fan_pct >= 70.0 else 18.0)
    drying_rate = (vpd_kpa * 12.0 + wind_speed_ms * 4.5 + fan_drying) * dt_hours
    new_leaf_wetness = max(0.0, min(100.0, crop.leaf_wetness_pct + rain_wetness + canopy_wetness_input + dew_wetness - drying_rate))

    stress_water = round((1.0 - water_stress_ks) * 100.0, 1)

    if air_temp_c < prof.optimal_temp_min_c:
        stress_thermal = min(100.0, (prof.optimal_temp_min_c - air_temp_c) * 9.5)
    elif air_temp_c > prof.optimal_temp_max_c:
        stress_thermal = min(100.0, (air_temp_c - prof.optimal_temp_max_c) * 11.0)
    else:
        stress_thermal = 0.0

    if vpd_kpa < prof.optimal_vpd_min_kpa:
        stress_vpd = min(100.0, (prof.optimal_vpd_min_kpa - vpd_kpa) * 45.0)
    elif vpd_kpa > prof.optimal_vpd_max_kpa:
        stress_vpd = min(100.0, (vpd_kpa - prof.optimal_vpd_max_kpa) * 42.0)
    else:
        stress_vpd = 0.0

    n_deficit = max(0.0, (55.0 - nitrogen_mg_kg) / 55.0) if nitrogen_mg_kg < 55.0 else 0.0
    p_deficit = max(0.0, (25.0 - phosphorus_mg_kg) / 25.0) if phosphorus_mg_kg < 25.0 else 0.0
    k_deficit = max(0.0, (40.0 - potassium_mg_kg) / 40.0) if potassium_mg_kg < 40.0 else 0.0
    ec_penalty = max(0.0, (ec_ds_m - prof.max_ec_tolerance_ds_m) * 0.35) if ec_ds_m > prof.max_ec_tolerance_ds_m else 0.0
    ph_penalty = 1.0 - ph_avail
    stress_nutrient = min(100.0, ((n_deficit + p_deficit + k_deficit) / 3.0 + ec_penalty + 0.5 * ph_penalty) * 100.0)

    fungal_conducive = (new_leaf_wetness > 50.0 and humidity_pct > 80.0 and 16.0 <= air_temp_c <= 30.0)
    if fungicide_applied:
        new_disease_risk = max(4.0, crop.disease_risk_pct * 0.22)
        new_leaf_wetness = min(new_leaf_wetness, 25.0)
    elif ventilation_fan_pct >= 70.0:
        new_disease_risk = max(4.0, crop.disease_risk_pct - (6.0 + 10.0 * (ventilation_fan_pct / 100.0)) * dt_hours)
    elif fungal_conducive:
        fan_mitigation = 1.0 - 0.55 * (ventilation_fan_pct / 100.0)
        new_disease_risk = min(100.0, crop.disease_risk_pct + (4.8 * fan_mitigation) * dt_hours)
    else:
        new_disease_risk = max(2.0, crop.disease_risk_pct - (2.5 + 3.0 * (ventilation_fan_pct / 100.0)) * dt_hours)

    light_factor = min(1.0, solar_par_umol / 900.0)
    overall_stress = (0.35 * stress_water + 0.25 * stress_thermal + 0.20 * stress_vpd + 0.20 * stress_nutrient) / 100.0
    photosynthesis_rate = max(0.0, 2.4 * light_factor * (1.0 - overall_stress) * dt_hours)
    new_biomass = round(crop.biomass_g_m2 + photosynthesis_rate, 2)

    target_health = max(5.0, 100.0 - (overall_stress * 75.0 + new_disease_risk * 0.25))
    health_delta_rate = 0.15 * dt_hours if target_health < crop.health_score_pct else 0.08 * dt_hours
    new_health = round(crop.health_score_pct + health_delta_rate * (target_health - crop.health_score_pct), 2)

    return CropState(
        crop_type=crop.crop_type,
        growth_stage=stage,
        gdd_accumulated=new_gdd,
        biomass_g_m2=new_biomass,
        health_score_pct=max(0.0, min(100.0, new_health)),
        leaf_wetness_pct=round(new_leaf_wetness, 1),
        disease_risk_pct=round(new_disease_risk, 1),
        stress_water_pct=round(stress_water, 1),
        stress_thermal_pct=round(stress_thermal, 1),
        stress_vpd_pct=round(stress_vpd, 1),
        stress_nutrient_pct=round(stress_nutrient, 1),
        kc_current=kc,
    )
