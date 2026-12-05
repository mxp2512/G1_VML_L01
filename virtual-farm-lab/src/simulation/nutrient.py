from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Dict
import math


@dataclass
class Nutrient:
    nitrogen_mg_kg: float = 88.0
    phosphorus_mg_kg: float = 45.0
    potassium_mg_kg: float = 72.0
    ph: float = 6.3
    ec_ds_m: float = 1.2
    ph_availability_factor: float = 0.96
    last_leached_n_mg_kg: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Nutrient:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


FERTILIZER_PRESETS: Dict[str, dict] = {
    "balanced_npk_20_20_20": {"name": "Balanced NPK 20-20-20", "n": 32.0, "p": 18.0, "k": 22.0, "ph_shift": -0.04, "ec_add": 0.28},
    "vegetative_boost_30_10_10": {"name": "High-N Vegetative 30-10-10", "n": 45.0, "p": 12.0, "k": 15.0, "ph_shift": -0.08, "ec_add": 0.34},
    "bloom_fruit_10_30_20": {"name": "Bloom & Fruit 10-30-20", "n": 18.0, "p": 32.0, "k": 28.0, "ph_shift": -0.03, "ec_add": 0.30},
    "potassium_finish_5_10_35": {"name": "Sweetness & K-Finish 5-10-35", "n": 12.0, "p": 15.0, "k": 38.0, "ph_shift": 0.01, "ec_add": 0.26},
    "organic_vermicompost": {"name": "Organic Vermicompost Tea", "n": 24.0, "p": 14.0, "k": 18.0, "ph_shift": 0.05, "ec_add": 0.12},
}


def compute_ph_availability(ph: float) -> float:
    if 6.0 <= ph <= 6.8:
        return 1.0
    if ph < 6.0:
        return round(max(0.20, math.exp(-0.42 * ((6.0 - ph) ** 1.6))), 4)
    return round(max(0.25, math.exp(-0.38 * ((ph - 6.8) ** 1.6))), 4)


def step_nutrient_chemistry(
    nutrient: Nutrient,
    soil_moisture_pct: float,
    soil_temp_c: float,
    solar_par_umol: float,
    water_stress_ks: float,
    drainage_mm: float,
    runoff_mm: float,
    rain_mm: float,
    rain_ph: float,
    uptake_n_hr: float,
    uptake_p_hr: float,
    uptake_k_hr: float,
    leaching_factor: float,
    added_n: float = 0.0,
    added_p: float = 0.0,
    added_k: float = 0.0,
    lime_kg_100m2: float = 0.0,
    sulfur_kg_100m2: float = 0.0,
    flushing_mm: float = 0.0,
    dt_minutes: int = 10,
) -> Nutrient:
    dt_hours = max(dt_minutes, 1) / 60.0
    ph_avail = compute_ph_availability(nutrient.ph)

    temp_q10 = max(0.15, min(1.5, 1.85 ** ((soil_temp_c - 22.0) / 10.0))) if soil_temp_c < 37.0 else 0.45
    light_activity = 0.35 + 0.65 * min(1.0, solar_par_umol / 800.0)
    demand_scale = water_stress_ks * ph_avail * temp_q10 * light_activity * dt_hours

    uptake_n = min(nutrient.nitrogen_mg_kg * 0.2, uptake_n_hr * demand_scale)
    uptake_p = min(nutrient.phosphorus_mg_kg * 0.2, uptake_p_hr * demand_scale)
    uptake_k = min(nutrient.potassium_mg_kg * 0.2, uptake_k_hr * demand_scale)

    total_water_loss_mm = drainage_mm + 0.5 * runoff_mm + flushing_mm
    leach_rate = leaching_factor * (total_water_loss_mm / 10.0)

    leached_n = nutrient.nitrogen_mg_kg * min(0.25, leach_rate * 1.4 + 0.0004 * dt_hours)
    leached_p = nutrient.phosphorus_mg_kg * min(0.10, leach_rate * 0.35 + 0.0001 * dt_hours)
    leached_k = nutrient.potassium_mg_kg * min(0.18, leach_rate * 0.90 + 0.0002 * dt_hours)

    new_n = max(5.0, min(450.0, nutrient.nitrogen_mg_kg - uptake_n - leached_n + added_n))
    new_p = max(3.0, min(280.0, nutrient.phosphorus_mg_kg - uptake_p - leached_p + added_p))
    new_k = max(5.0, min(450.0, nutrient.potassium_mg_kg - uptake_k - leached_k + added_k))

    rain_ph_pull = (rain_ph - nutrient.ph) * min(0.06, rain_mm * 0.004)
    fertilizer_acidification = -0.0018 * added_n
    lime_shift = 0.22 * lime_kg_100m2
    sulfur_shift = -0.25 * sulfur_kg_100m2
    natural_buffer = (6.35 - nutrient.ph) * 0.0015 * dt_hours

    new_ph = round(
        max(3.8, min(9.0, nutrient.ph + rain_ph_pull + fertilizer_acidification + lime_shift + sulfur_shift + natural_buffer)),
        3,
    )

    fertilizer_ec_boost = (added_n * 0.011 + added_p * 0.006 + added_k * 0.009)
    evap_concentration = 0.004 * dt_hours if soil_moisture_pct < 20.0 else 0.0
    flushing_reduction = nutrient.ec_ds_m * min(0.45, (drainage_mm + flushing_mm) * 0.032)
    uptake_ec_drop = (uptake_n + uptake_p + uptake_k) * 0.005

    new_ec = round(
        max(0.2, min(10.0, nutrient.ec_ds_m + fertilizer_ec_boost + evap_concentration - flushing_reduction - uptake_ec_drop)),
        3,
    )

    return Nutrient(
        nitrogen_mg_kg=round(new_n, 2),
        phosphorus_mg_kg=round(new_p, 2),
        potassium_mg_kg=round(new_k, 2),
        ph=new_ph,
        ec_ds_m=new_ec,
        ph_availability_factor=compute_ph_availability(new_ph),
        last_leached_n_mg_kg=round(leached_n, 4),
    )
