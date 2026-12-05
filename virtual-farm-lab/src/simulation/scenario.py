from __future__ import annotations
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional
import yaml


@dataclass
class Scenario:
    id: str = "normal"
    name: str = "Normal Tropical Diurnal Cycle"
    description: str = "Balanced subtropical day/night cycle with moderate solar radiation, gentle wind, and brief afternoon clouds."
    base_temp_c: float = 26.0
    temp_amplitude_c: float = 6.5
    base_humidity_pct: float = 68.0
    humidity_amplitude_pct: float = 18.0
    max_solar_par_umol: float = 1350.0
    cloud_cover_mean: float = 0.22
    cloud_cover_volatility: float = 0.08
    wind_speed_mean_ms: float = 1.8
    wind_speed_std_ms: float = 0.4
    rain_probability_per_hour: float = 0.06
    rain_intensity_min_mm_hr: float = 1.5
    rain_intensity_max_mm_hr: float = 8.0
    rain_ph: float = 6.2
    ambient_co2_ppm: float = 415.0
    fault_noise_multiplier: float = 1.0
    fault_missing_prob: float = 0.0
    fault_stuck_prob: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Scenario:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


PRESET_SCENARIOS: Dict[str, Scenario] = {
    "normal": Scenario(
        id="normal",
        name="Normal Tropical Diurnal Cycle",
        description="Balanced subtropical day/night cycle with moderate solar radiation, gentle wind, and brief afternoon clouds.",
        base_temp_c=26.0,
        temp_amplitude_c=6.5,
        base_humidity_pct=68.0,
        humidity_amplitude_pct=18.0,
        max_solar_par_umol=1350.0,
        cloud_cover_mean=0.22,
        cloud_cover_volatility=0.08,
        wind_speed_mean_ms=1.8,
        wind_speed_std_ms=0.4,
        rain_probability_per_hour=0.06,
        rain_intensity_min_mm_hr=1.5,
        rain_intensity_max_mm_hr=8.0,
        rain_ph=6.2,
        ambient_co2_ppm=415.0,
        fault_noise_multiplier=1.0,
        fault_missing_prob=0.0,
        fault_stuck_prob=0.0,
    ),
    "drought": Scenario(
        id="drought",
        name="Severe El Nino Drought",
        description="Prolonged dry spell with zero precipitation, intense solar radiation, low relative humidity, and desiccating winds.",
        base_temp_c=31.5,
        temp_amplitude_c=8.5,
        base_humidity_pct=38.0,
        humidity_amplitude_pct=12.0,
        max_solar_par_umol=1750.0,
        cloud_cover_mean=0.05,
        cloud_cover_volatility=0.03,
        wind_speed_mean_ms=3.6,
        wind_speed_std_ms=0.8,
        rain_probability_per_hour=0.0,
        rain_intensity_min_mm_hr=0.0,
        rain_intensity_max_mm_hr=0.0,
        rain_ph=6.5,
        ambient_co2_ppm=420.0,
        fault_noise_multiplier=1.1,
        fault_missing_prob=0.0,
        fault_stuck_prob=0.0,
    ),
    "heavy_rain": Scenario(
        id="heavy_rain",
        name="Monsoon Heavy Rainstorm",
        description="Intense tropical depression with continuous heavy rainfall, soil saturation, surface runoff, and NPK nutrient leaching.",
        base_temp_c=23.5,
        temp_amplitude_c=3.0,
        base_humidity_pct=93.0,
        humidity_amplitude_pct=5.0,
        max_solar_par_umol=480.0,
        cloud_cover_mean=0.88,
        cloud_cover_volatility=0.06,
        wind_speed_mean_ms=5.2,
        wind_speed_std_ms=1.5,
        rain_probability_per_hour=0.78,
        rain_intensity_min_mm_hr=12.0,
        rain_intensity_max_mm_hr=42.0,
        rain_ph=5.4,
        ambient_co2_ppm=410.0,
        fault_noise_multiplier=1.25,
        fault_missing_prob=0.01,
        fault_stuck_prob=0.0,
    ),
    "heat_wave": Scenario(
        id="heat_wave",
        name="Extreme Heat Wave & VPD Shock",
        description="Extreme afternoon temperatures exceeding 40C, critical Vapor Pressure Deficit (>2.8 kPa), and stomatal closure risk.",
        base_temp_c=34.0,
        temp_amplitude_c=7.5,
        base_humidity_pct=32.0,
        humidity_amplitude_pct=10.0,
        max_solar_par_umol=1850.0,
        cloud_cover_mean=0.04,
        cloud_cover_volatility=0.02,
        wind_speed_mean_ms=2.9,
        wind_speed_std_ms=0.6,
        rain_probability_per_hour=0.01,
        rain_intensity_min_mm_hr=0.5,
        rain_intensity_max_mm_hr=2.0,
        rain_ph=6.3,
        ambient_co2_ppm=422.0,
        fault_noise_multiplier=1.2,
        fault_missing_prob=0.0,
        fault_stuck_prob=0.0,
    ),
    "cold_snap": Scenario(
        id="cold_snap",
        name="Highland Radiative Cold Snap",
        description="Sharp nocturnal temperature drop with low evaporation, reduced microbial/nutrient activity, and morning dew condensation.",
        base_temp_c=13.5,
        temp_amplitude_c=6.0,
        base_humidity_pct=82.0,
        humidity_amplitude_pct=14.0,
        max_solar_par_umol=950.0,
        cloud_cover_mean=0.35,
        cloud_cover_volatility=0.10,
        wind_speed_mean_ms=2.4,
        wind_speed_std_ms=0.5,
        rain_probability_per_hour=0.08,
        rain_intensity_min_mm_hr=1.0,
        rain_intensity_max_mm_hr=4.5,
        rain_ph=6.1,
        ambient_co2_ppm=412.0,
        fault_noise_multiplier=1.0,
        fault_missing_prob=0.0,
        fault_stuck_prob=0.0,
    ),
    "sensor_fault_storm": Scenario(
        id="sensor_fault_storm",
        name="IoT Sensor Degradation & Network Jitter",
        description="Simulates harsh electromagnetic interference, Gaussian sensor noise surge, intermittent packet loss, and stuck-at faults.",
        base_temp_c=27.5,
        temp_amplitude_c=6.5,
        base_humidity_pct=64.0,
        humidity_amplitude_pct=16.0,
        max_solar_par_umol=1400.0,
        cloud_cover_mean=0.25,
        cloud_cover_volatility=0.12,
        wind_speed_mean_ms=2.2,
        wind_speed_std_ms=0.7,
        rain_probability_per_hour=0.12,
        rain_intensity_min_mm_hr=2.0,
        rain_intensity_max_mm_hr=12.0,
        rain_ph=5.8,
        ambient_co2_ppm=416.0,
        fault_noise_multiplier=3.8,
        fault_missing_prob=0.12,
        fault_stuck_prob=0.08,
    ),
}


def load_scenario(scenario_id: str, config_dir: Optional[Path] = None) -> Scenario:
    key = scenario_id.lower().strip()
    if config_dir is not None:
        yaml_path = Path(config_dir) / "scenarios" / f"{key}.yaml"
        if yaml_path.exists():
            with open(yaml_path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
            sc_data = raw.get("scenario", raw)
            valid_fields = {k: v for k, v in sc_data.items() if k in Scenario.__dataclass_fields__}
            return Scenario(**valid_fields)
    if key in PRESET_SCENARIOS:
        return Scenario(**PRESET_SCENARIOS[key].to_dict())
    return Scenario(id=key, name=scenario_id)


def list_scenarios() -> List[Scenario]:
    return [Scenario(**sc.to_dict()) for sc in PRESET_SCENARIOS.values()]
