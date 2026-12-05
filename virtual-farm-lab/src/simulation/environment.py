from __future__ import annotations
from dataclasses import dataclass, asdict
import math
import random
from .scenario import Scenario


@dataclass
class Environment:
    sim_minute: int = 360
    hour_of_day: float = 6.0
    is_daytime: bool = True
    temperature_c: float = 24.5
    humidity_pct: float = 72.0
    vpd_kpa: float = 0.85
    dew_point_c: float = 19.1
    solar_par_umol: float = 180.0
    solar_irradiance_wm2: float = 82.0
    cloud_cover: float = 0.20
    wind_speed_ms: float = 1.6
    rainfall_mm: float = 0.0
    rain_ph: float = 6.2
    co2_ppm: float = 415.0
    et0_mm_hr: float = 0.12
    barometric_pressure_hpa: float = 960.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Environment:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


def compute_saturation_vapor_pressure_kpa(temp_c: float) -> float:
    return 0.61078 * math.exp((17.27 * temp_c) / (temp_c + 237.3))


def compute_vpd_and_dew_point(temp_c: float, humidity_pct: float) -> tuple[float, float]:
    rh = max(5.0, min(100.0, humidity_pct))
    es = compute_saturation_vapor_pressure_kpa(temp_c)
    ea = es * (rh / 100.0)
    vpd = max(0.0, es - ea)
    gamma_dp = math.log(max(ea / 0.61078, 1e-4))
    dew_point = (237.3 * gamma_dp) / max(17.27 - gamma_dp, 1e-3)
    return round(vpd, 4), round(dew_point, 2)


def compute_fao56_et0_mm_hr(
    temp_c: float,
    humidity_pct: float,
    wind_speed_ms: float,
    solar_irradiance_wm2: float,
    pressure_hpa: float = 960.0,
) -> float:
    es = compute_saturation_vapor_pressure_kpa(temp_c)
    ea = es * (max(5.0, min(100.0, humidity_pct)) / 100.0)
    vpd = max(0.0, es - ea)
    delta = (4098.0 * es) / ((temp_c + 237.3) ** 2)
    pressure_kpa = pressure_hpa / 10.0
    gamma = 0.000665 * pressure_kpa
    rn_mj_m2_hr = max(0.0, solar_irradiance_wm2 * 0.0036 * 0.77 - 0.08)
    g_mj_m2_hr = 0.1 * rn_mj_m2_hr if solar_irradiance_wm2 > 20.0 else -0.02
    u2 = max(0.1, wind_speed_ms)
    numerator = 0.408 * delta * (rn_mj_m2_hr - g_mj_m2_hr) + gamma * (37.0 / (temp_c + 273.15)) * u2 * vpd
    denominator = delta + gamma * (1.0 + 0.34 * u2)
    et0 = numerator / max(denominator, 1e-4)
    return round(max(0.0, et0), 4)


class EnvironmentSimulator:
    def __init__(self, scenario: Scenario | None = None, seed: int = 42, altitude_m: float = 450.0) -> None:
        self.scenario = scenario or Scenario()
        self.rng = random.Random(seed)
        self.altitude_m = altitude_m
        self.pressure_hpa = round(1013.25 * ((1.0 - 2.25577e-5 * altitude_m) ** 5.25588), 2)
        self._cloud_state = self.scenario.cloud_cover_mean
        self._wind_state = self.scenario.wind_speed_mean_ms
        self._rain_active = False
        self._rain_remaining_min = 0
        self.temp_offset_c = 0.0
        self.humidity_offset_pct = 0.0
        self.wind_override_ms: float | None = None
        self.rain_override_mm_hr: float | None = None
        self.par_override_umol: float | None = None
        self.state = self.step(sim_minute=360, dt_minutes=0)

    def set_scenario(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self._cloud_state = scenario.cloud_cover_mean
        self._wind_state = scenario.wind_speed_mean_ms

    def to_state(self) -> dict:
        rng_version, rng_internal, rng_gauss = self.rng.getstate()
        return {
            "altitude_m": self.altitude_m,
            "pressure_hpa": self.pressure_hpa,
            "cloud_state": self._cloud_state,
            "wind_state": self._wind_state,
            "rain_active": self._rain_active,
            "rain_remaining_min": self._rain_remaining_min,
            "temp_offset_c": self.temp_offset_c,
            "humidity_offset_pct": self.humidity_offset_pct,
            "wind_override_ms": self.wind_override_ms,
            "rain_override_mm_hr": self.rain_override_mm_hr,
            "par_override_umol": self.par_override_umol,
            "rng_state": [rng_version, list(rng_internal), rng_gauss],
            "state": self.state.to_dict(),
        }

    @classmethod
    def from_state(cls, data: dict, scenario: Scenario | None = None, seed: int = 42) -> EnvironmentSimulator:
        sim = cls.__new__(cls)
        sim.scenario = scenario or Scenario()
        sim.rng = random.Random(seed)
        rng_state = data.get("rng_state")
        if isinstance(rng_state, list) and len(rng_state) == 3:
            sim.rng.setstate((int(rng_state[0]), tuple(rng_state[1]), rng_state[2]))
        sim.altitude_m = float(data.get("altitude_m", 450.0))
        sim.pressure_hpa = float(
            data.get(
                "pressure_hpa",
                round(1013.25 * ((1.0 - 2.25577e-5 * sim.altitude_m) ** 5.25588), 2),
            )
        )
        sim._cloud_state = float(data.get("cloud_state", sim.scenario.cloud_cover_mean))
        sim._wind_state = float(data.get("wind_state", sim.scenario.wind_speed_mean_ms))
        sim._rain_active = bool(data.get("rain_active", False))
        sim._rain_remaining_min = int(data.get("rain_remaining_min", 0))
        sim.temp_offset_c = float(data.get("temp_offset_c", 0.0))
        sim.humidity_offset_pct = float(data.get("humidity_offset_pct", 0.0))
        sim.wind_override_ms = data.get("wind_override_ms")
        sim.rain_override_mm_hr = data.get("rain_override_mm_hr")
        sim.par_override_umol = data.get("par_override_umol")
        sim.state = Environment.from_dict(data.get("state", {}))
        return sim

    def step(self, sim_minute: int, dt_minutes: int = 10) -> Environment:
        minute_of_day = sim_minute % 1440
        hour_of_day = minute_of_day / 60.0
        is_daytime = 6.0 <= hour_of_day < 18.0

        dt_scale = max(1.0, dt_minutes / 10.0)
        self._cloud_state += 0.25 * (self.scenario.cloud_cover_mean - self._cloud_state) + self.rng.gauss(
            0.0, self.scenario.cloud_cover_volatility * math.sqrt(dt_scale)
        )
        self._cloud_state = max(0.0, min(1.0, self._cloud_state))

        self._wind_state += 0.30 * (self.scenario.wind_speed_mean_ms - self._wind_state) + self.rng.gauss(
            0.0, self.scenario.wind_speed_std_ms * 0.45 * math.sqrt(dt_scale)
        )
        self._wind_state = max(0.1, min(28.0, self._wind_state))
        wind_speed = self.wind_override_ms if self.wind_override_ms is not None else self._wind_state

        diurnal_angle = 2.0 * math.pi * (minute_of_day - 540.0) / 1440.0
        diurnal_wave = math.sin(diurnal_angle) + 0.18 * math.sin(2.0 * diurnal_angle - 0.4)

        cloud_damping = 1.0 - 0.35 * self._cloud_state
        raw_temp = (
            self.scenario.base_temp_c
            + self.scenario.temp_amplitude_c * cloud_damping * diurnal_wave
            + self.temp_offset_c
            + self.rng.gauss(0.0, 0.15)
        )

        if self.par_override_umol is not None:
            solar_par = max(0.0, self.par_override_umol)
        elif 5.5 <= hour_of_day <= 18.5:
            solar_phase = (hour_of_day - 5.5) / 13.0
            clear_sky_par = self.scenario.max_solar_par_umol * (math.sin(math.pi * solar_phase) ** 1.35)
            solar_par = max(0.0, clear_sky_par * (1.0 - 0.72 * self._cloud_state))
        else:
            solar_par = 0.0
        solar_irradiance_wm2 = round(solar_par * 0.455, 2)

        dt_hours = max(dt_minutes, 1) / 60.0 if dt_minutes > 0 else (10.0 / 60.0)
        if self.rain_override_mm_hr is not None:
            rainfall_mm = max(0.0, self.rain_override_mm_hr * dt_hours)
        else:
            if self._rain_remaining_min > 0:
                self._rain_remaining_min = max(0, self._rain_remaining_min - max(dt_minutes, 1))
                self._rain_active = True
            else:
                prob_step = 1.0 - ((1.0 - self.scenario.rain_probability_per_hour) ** dt_hours)
                if self.rng.random() < prob_step:
                    self._rain_active = True
                    self._rain_remaining_min = self.rng.randint(20, 90)
                else:
                    self._rain_active = False

            if self._rain_active and self.scenario.rain_intensity_max_mm_hr > 0:
                rate_mm_hr = self.rng.uniform(
                    self.scenario.rain_intensity_min_mm_hr,
                    self.scenario.rain_intensity_max_mm_hr,
                )
                rainfall_mm = round(rate_mm_hr * dt_hours, 3)
            else:
                rainfall_mm = 0.0

        if rainfall_mm > 0.0:
            raw_temp -= min(2.8, rainfall_mm * 0.25)

        rain_humidity_boost = min(22.0, rainfall_mm * 3.5)
        raw_humidity = (
            self.scenario.base_humidity_pct
            - self.scenario.humidity_amplitude_pct * diurnal_wave
            + rain_humidity_boost
            + 8.0 * self._cloud_state
            + self.humidity_offset_pct
            + self.rng.gauss(0.0, 0.6)
        )
        humidity_pct = round(max(12.0, min(100.0, raw_humidity)), 2)
        temperature_c = round(raw_temp, 2)

        vpd_kpa, dew_point_c = compute_vpd_and_dew_point(temperature_c, humidity_pct)
        et0_mm_hr = compute_fao56_et0_mm_hr(
            temperature_c,
            humidity_pct,
            wind_speed,
            solar_irradiance_wm2,
            self.pressure_hpa,
        )

        co2_diurnal = -28.0 * max(0.0, math.sin(math.pi * (hour_of_day - 6.0) / 12.0)) if is_daytime else 18.0
        co2_ppm = round(self.scenario.ambient_co2_ppm + co2_diurnal + self.rng.gauss(0.0, 1.5), 1)

        self.state = Environment(
            sim_minute=sim_minute,
            hour_of_day=round(hour_of_day, 2),
            is_daytime=is_daytime,
            temperature_c=temperature_c,
            humidity_pct=humidity_pct,
            vpd_kpa=vpd_kpa,
            dew_point_c=dew_point_c,
            solar_par_umol=round(solar_par, 1),
            solar_irradiance_wm2=solar_irradiance_wm2,
            cloud_cover=round(self._cloud_state, 3),
            wind_speed_ms=round(wind_speed, 2),
            rainfall_mm=round(rainfall_mm, 3),
            rain_ph=self.scenario.rain_ph,
            co2_ppm=co2_ppm,
            et0_mm_hr=et0_mm_hr,
            barometric_pressure_hpa=self.pressure_hpa,
        )
        return self.state
