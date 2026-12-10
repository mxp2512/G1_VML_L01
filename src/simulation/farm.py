from __future__ import annotations
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Any

from .environment import Environment, EnvironmentSimulator, compute_vpd_and_dew_point, compute_fao56_et0_mm_hr
from .soil import Soil, get_soil_props, step_soil_water_balance, compute_water_stress_ks, IRRIGATION_EFFICIENCY
from .nutrient import Nutrient, step_nutrient_chemistry, FERTILIZER_PRESETS
from .water import Water
from .crop import CropState, get_crop_profile, step_crop_physiology
from .scenario import Scenario, load_scenario
from .map_loader import ZoneSpec, load_map_from_csv, generate_default_zones, export_zones_to_csv_text


@dataclass
class ZoneActuators:
    shade_pct: float = 20.0
    rain_cover_pct: float = 0.0
    mulch_active: bool = True
    windbreak_active: bool = False
    irrigation_method: str = "drip"
    irrigation_active: bool = False
    scheduled_irrigation_liters: float = 0.0
    misting_Active: bool = False
    ventilation_fan_pct: float = 0.0
    grow_light_umol: float = 0.0
    heater_active: bool = False
    heater_boost_c: float = 0.0
    co2_enrichment_active: bool = False
    auto_control_enabled: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ZoneState:
    zone_id: str
    zone_name: str
    row: int
    col: int
    area_m2: float
    elevation_m: float
    slope_deg: float
    soil: Soil
    nutrient: Nutrient
    crop: CropState
    actuators: ZoneActuators
    local_air_temp_c: float = 25.0
    local_humidity_pct: float = 68.0
    local_vpd_kpa: float = 0.90
    local_par_umol: float = 200.0
    local_wind_ms: float = 1.5
    local_co2_ppm: float = 415.0
    last_irrigation_liters: float = 0.0
    last_irrigation_mm: float = 0.0

    def to_dict(self) -> dict:
        return {
            "zone_id": self.zone_id,
            "zone_name": self.zone_name,
            "row": self.row,
            "col": self.col,
            "area_m2": self.area_m2,
            "elevation_m": self.elevation_m,
            "slope_deg": self.slope_deg,
            "local_air_temp_c": self.local_air_temp_c,
            "local_humidity_pct": self.local_humidity_pct,
            "local_vpd_kpa": self.local_vpd_kpa,
            "local_par_umol": self.local_par_umol,
            "local_wind_ms": self.local_wind_ms,
            "local_co2_ppm": self.local_co2_ppm,
            "last_irrigation_liters": self.last_irrigation_liters,
            "last_irrigation_mm": self.last_irrigation_mm,
            "soil": self.soil.to_dict(),
            "nutrient": self.nutrient.to_dict(),
            "crop": self.crop.to_dict(),
            "actuators": self.actuators.to_dict(),
        }

    def flat_summary(self) -> dict:
        return {
            "zone_id": self.zone_id,
            "zone_name": self.zone_name,
            "row": self.row,
            "col": self.col,
            "crop_type": self.crop.crop_type,
            "growth_stage": self.crop.growth_stage,
            "soil_type": self.soil.soil_type,
            "area_m2": self.area_m2,
            "elevation_m": self.elevation_m,
            "slope_deg": self.slope_deg,
            "soil_moisture_pct": self.soil.moisture_pct,
            "soil_temp_c": self.soil.soil_temp_c,
            "local_air_temp_c": self.local_air_temp_c,
            "local_humidity_pct": self.local_humidity_pct,
            "local_vpd_kpa": self.local_vpd_kpa,
            "local_par_umol": self.local_par_umol,
            "local_wind_ms": self.local_wind_ms,
            "local_co2_ppm": self.local_co2_ppm,
            "nitrogen_mg_kg": self.nutrient.nitrogen_mg_kg,
            "phosphorus_mg_kg": self.nutrient.phosphorus_mg_kg,
            "potassium_mg_kg": self.nutrient.potassium_mg_kg,
            "soil_ph": self.nutrient.ph,
            "soil_ec_ds_m": self.nutrient.ec_ds_m,
            "health_score_pct": self.crop.health_score_pct,
            "biomass_g_m2": self.crop.biomass_g_m2,
            "gdd": self.crop.gdd_accumulated,
            "leaf_wetness_pct": self.crop.leaf_wetness_pct,
            "disease_risk_pct": self.crop.disease_risk_pct,
            "water_stress_pct": self.crop.stress_water_pct,
            "shade_pct": self.actuators.shade_pct,
            "rain_cover_pct": self.actuators.rain_cover_pct,
            "mulch_active": self.actuators.mulch_active,
            "windbreak_active": self.actuators.windbreak_active,
            "irrigation_method": self.actuators.irrigation_method,
            "ventilation_fan_pct": self.actuators.ventilation_fan_pct,
            "grow_light_umol": self.actuators.grow_light_umol,
            "misting_active": self.actuators.misting_Active,
            "heater_active": self.actuators.heater_active,
            "auto_control_enabled": self.actuators.auto_control_enabled,
            "last_irrigation_liters": self.last_irrigation_liters,
            "last_runoff_out_mm": self.soil.last_runoff_out_mm,
        }


@dataclass
class SamplingPolicy:
    mode: str = "adaptive_diurnal"
    morning_start_hour: int = 6
    evening_start_hour: int = 18
    night_start_hour: int = 22
    morning_day_interval_minutes: int = 10
    evening_interval_minutes: int = 30
    night_interval_minutes: int = 60
    event_driven_override: bool = True

    def get_interval_minutes(self, hour_of_day: float) -> tuple[int, str]:
        if self.mode == "fixed_10min":
            return 10, "Fixed 10-min Interval"
        if self.morning_start_hour <= hour_of_day < self.evening_start_hour:
            return self.morning_day_interval_minutes, "Morning/Daytime Active Window (10-min High-Freq)"
        if self.evening_start_hour <= hour_of_day < self.night_start_hour:
            return self.evening_interval_minutes, "Evening Transition Window (30-min Medium-Freq)"
        return self.night_interval_minutes, "Nighttime Dormant Window (60-min Low-Power)"

    def to_dict(self) -> dict:
        return asdict(self)


class Farm:
    def __init__(
        self,
        environment: Environment | None = None,
        soil: Soil | None = None,
        water: Water | None = None,
        nutrient: Nutrient | None = None,
        scenario: Scenario | None = None,
        zone_specs: List[ZoneSpec] | None = None,
        seed: int = 42,
        start_time: datetime | None = None,
    ) -> None:
        self.seed = seed
        self.scenario = scenario or Scenario()
        self.env_sim = EnvironmentSimulator(scenario=self.scenario, seed=seed)
        if start_time is not None:
            st_dt = start_time.replace(tzinfo=None)
            self.sim_start_time: datetime = st_dt.replace(hour=0, minute=0, microsecond=0)
            self.sim_minute: int = st_dt.hour * 60 + st_dt.minute
            if environment is None:
                self.environment = self.env_sim.step(sim_minute=self.sim_minute, dt_minutes=0)
                self.env_sim.state = self.environment
            else:
                self.environment = environment
        else:
            self.sim_minute = 360
            self.sim_start_time = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            self.environment = environment or self.env_sim.state
        self.water = water or Water()
        self.sampling_policy = SamplingPolicy()
        self.step_count: int = 0
        self.total_sensor_samples_taken: int = 0
        self.total_samples_saved_by_adaptive: int = 0
        self.last_sample_minute: int = -999
        self.force_immediate_sample: bool = True

        self._pending_nutrient_adds: Dict[str, dict] = {}
        self._pending_fungicide: Dict[str, bool] = {}
        self.event_log: List[Dict[str, Any]] = []

        specs = zone_specs if zone_specs is not None else generate_default_zones()
        self.zones: Dict[str, ZoneState] = {}
        self.load_zones_from_specs(specs)

        first_zone = next(iter(self.zones.values()))
        self.soil = soil or first_zone.soil
        self.nutrient = nutrient or first_zone.nutrient

    def load_zones_from_specs(self, specs: List[ZoneSpec]) -> None:
        self.zones.clear()
        for sp in specs:
            z_soil = Soil(
                moisture_pct=sp.initial_moisture_pct,
                soil_temp_c=max(10.0, self.environment.temperature_c - 1.5),
                soil_type=sp.soil_type,
            )
            z_nut = Nutrient(
                nitrogen_mg_kg=sp.initial_n_mg_kg,
                phosphorus_mg_kg=sp.initial_p_mg_kg,
                potassium_mg_kg=sp.initial_k_mg_kg,
                ph=sp.initial_ph,
                ec_ds_m=sp.initial_ec_ds_m,
            )
            z_crop = CropState(crop_type=sp.crop_type)
            z_act = ZoneActuators(
                shade_pct=sp.shade_pct,
                rain_cover_pct=sp.rain_cover_pct,
                mulch_active=sp.mulch_active,
                windbreak_active=sp.windbreak_active,
                irrigation_method=sp.irrigation_method,
                auto_control_enabled=False,
            )
            self.zones[sp.zone_id] = ZoneState(
                zone_id=sp.zone_id,
                zone_name=sp.zone_name,
                row=sp.row,
                col=sp.col,
                area_m2=sp.area_m2,
                elevation_m=sp.elevation_m,
                slope_deg=sp.slope_deg,
                soil=z_soil,
                nutrient=z_nut,
                crop=z_crop,
                actuators=z_act,
                local_air_temp_c=self.environment.temperature_c,
                local_humidity_pct=self.environment.humidity_pct,
                local_vpd_kpa=self.environment.vpd_kpa,
                local_par_umol=self.environment.solar_par_umol,
                local_wind_ms=self.environment.wind_speed_ms,
                local_co2_ppm=self.environment.co2_ppm,
            )
        self._log_event("MAP_LOADED", f"Initialized farm map with {len(self.zones)} spatial zones.")

    def export_current_map_Specs(self) -> List[ZoneSpec]:
        specs: List[ZoneSpec] = []
        for z in self.zones.values():
            specs.append(
                ZoneSpec(
                    zone_id=z.zone_id,
                    zone_name=z.zone_name,
                    row=z.row,
                    col=z.col,
                    crop_type=z.crop.crop_type,
                    soil_type=z.soil.soil_type,
                    area_m2=z.area_m2,
                    elevation_m=z.elevation_m,
                    slope_deg=z.slope_deg,
                    initial_moisture_pct=z.soil.moisture_pct,
                    initial_ph=z.nutrient.ph,
                    initial_ec_ds_m=z.nutrient.ec_ds_m,
                    initial_n_mg_kg=z.nutrient.nitrogen_mg_kg,
                    initial_p_mg_kg=z.nutrient.phosphorus_mg_kg,
                    initial_k_mg_kg=z.nutrient.potassium_mg_kg,
                    shade_pct=z.actuators.shade_pct,
                    rain_cover_pct=z.actuators.rain_cover_pct,
                    mulch_active=z.actuators.mulch_active,
                    windbreak_active=z.actuators.windbreak_active,
                    irrigation_method=z.actuators.irrigation_method,
                )
            )
        return specs

    def export_map_csv(self) -> str:
        return export_zones_to_csv_text(self.export_current_map_Specs())

    def current_datetime(self) -> datetime:
        return self.sim_start_time + timedelta(minutes=self.sim_minute)

    def current_timestamp_iso(self) -> str:
        return self.current_datetime().strftime("%Y-%m-%d %H:%M:%S")

    def rebase_clock_to(self, target_now: datetime) -> int:
        st_dt = target_now.replace(tzinfo=None)
        old_min = int(self.sim_minute)
        target_mod = st_dt.hour * 60 + st_dt.minute
        days_offset = max(0, (old_min - target_mod + 1439) // 1440)
        new_min = days_offset * 1440 + target_mod
        delta_min = new_min - old_min
        self.sim_start_time = st_dt.replace(hour=0, minute=0, microsecond=0) - timedelta(days=days_offset)
        self.sim_minute = new_min
        if self.last_sample_minute >= 0:
            self.last_sample_minute += delta_min
        self.environment = self.env_sim.step(sim_minute=self.sim_minute, dt_minutes=0)
        self.env_sim.state = self.environment
        return delta_min

    def _log_event(self, category: str, message: str, zone_id: str = "ALL") -> None:
        self.event_log.append(
            {
                "timestamp": self.current_timestamp_iso(),
                "sim_minute": self.sim_minute,
                "category": category,
                "zone_id": zone_id,
                "message": message,
            }
        )
        if len(self.event_log) > 250:
            self.event_log.pop(0)

    def _resolve_target_zones(self, target: str = "ALL") -> List[ZoneState]:
        if not target or target.upper() == "ALL":
            return list(self.zones.values())
        if target in self.zones:
            return [self.zones[target]]
        matched = [z for z in self.zones.values() if z.crop.crop_type.lower() == target.lower()]
        return matched if matched else list(self.zones.values())

    def apply_action(self, action: str, params: dict | None = None, target_zone: str = "ALL") -> dict:
        params = params or {}
        targets = self._resolve_target_zones(target_zone)
        self.force_immediate_sample = True
        act = action.lower().strip()

        if act == "irrigate":
            liters = float(params.get("liters", 250.0))
            method = str(params.get("method", "")).strip().lower()
            for z in targets:
                z.actuators.scheduled_irrigation_liters += liters
                z.actuators.irrigation_active = True
                if method in IRRIGATION_EFFICIENCY:
                    z.actuators.irrigation_method = method
            self._log_event("IRRIGATION", f"Scheduled {liters:.0f}L irrigation ({method or 'current method'})", target_zone)
            return {"status": "ok", "action": act, "zones": len(targets), "liters_per_zone": liters}

        if act == "stop_irrigation":
            for z in targets:
                z.actuators.scheduled_irrigation_liters = 0.0
                z.actuators.irrigation_active = False
            self._log_event("IRRIGATION", "Halted active irrigation valves", target_zone)
            return {"status": "ok", "action": act}

        if act == "set_shade":
            shade_pct = max(0.0, min(95.0, float(params.get("shade_pct", 50.0))))
            for z in targets:
                z.actuators.shade_pct = shade_pct
            self._log_event("CANOPY_SHADE", f"Adjusted overhead shade cloth to {shade_pct:.0f}%", target_zone)
            return {"status": "ok", "action": act, "shade_pct": shade_pct}

        if act == "set_rain_cover":
            cover_pct = max(0.0, min(100.0, float(params.get("rain_cover_pct", 100.0))))
            for z in targets:
                z.actuators.rain_cover_pct = cover_pct
            self._log_event("RAIN_SHELTER", f"Set retractable rain roof cover to {cover_pct:.0f}%", target_zone)
            return {"status": "ok", "action": act, "rain_cover_pct": cover_pct}

        if act == "set_mulch":
            active = bool(params.get("active", params.get("enabled", True)))
            for z in targets:
                z.actuators.mulch_active = active
            self._log_event("SOIL_MULCH", f"{'Applied' if active else 'Removed'} surface mulch film/straw", target_zone)
            return {"status": "ok", "action": act, "mulch_active": active}

        if act == "set_windbreak":
            active = bool(params.get("active", params.get("enabled", True)))
            for z in targets:
                z.actuators.windbreak_active = active
            self._log_event("WINDBREAK", f"{'Deployed' if active else 'Retracted'} perimeter windbreak net", target_zone)
            return {"status": "ok", "action": act, "windbreak_active": active}

        if act == "set_misting":
            active = bool(params.get("active", params.get("enabled", True)))
            for z in targets:
                z.actuators.misting_Active = active
            self._log_event("CLIMATE_MIST", f"{'Activated' if active else 'Deactivated'} high-pressure cooling mist", target_zone)
            return {"status": "ok", "action": act, "misting_active": active}

        if act == "set_ventilation":
            fan_pct = max(0.0, min(100.0, float(params.get("fan_pct", 60.0))))
            for z in targets:
                z.actuators.ventilation_fan_pct = fan_pct
            self._log_event("VENTILATION", f"Set circulation exhaust fans to {fan_pct:.0f}% RPM", target_zone)
            return {"status": "ok", "action": act, "fan_pct": fan_pct}

        if act == "set_grow_light":
            par_umol = max(0.0, min(800.0, float(params.get("grow_light_umol", params.get("umol", 0.0)))))
            for z in targets:
                z.actuators.grow_light_umol = par_umol
            self._log_event("GROW_LIGHT", f"Set supplemental LED PAR array to {par_umol:.0f} umol/m2/s", target_zone)
            return {"status": "ok", "action": act, "grow_light_umol": par_umol}

        if act == "set_heater":
            active = bool(params.get("active", params.get("enabled", True)))
            boost_c = max(0.0, min(18.0, float(params.get("boost_c", 8.0)))) if active else 0.0
            for z in targets:
                z.actuators.heater_active = active
                z.actuators.heater_boost_c = boost_c
            self._log_event("HEATER", f"{'Enabled' if active else 'Disabled'} thermal heater (+{boost_c:.1f}C)", target_zone)
            return {"status": "ok", "action": act, "heater_active": active}

        if act == "set_co2":
            active = bool(params.get("active", params.get("enabled", True)))
            for z in targets:
                z.actuators.co2_enrichment_active = active
            self._log_event("CO2_INJECTION", f"{'Activated' if active else 'Stopped'} CO2 enrichment (800 ppm target)", target_zone)
            return {"status": "ok", "action": act, "co2_active": active}

        if act in ("fertilize", "fertilize_preset"):
            preset_aliases = {
                "npk_balanced": "balanced_npk_20_20_20",
                "nitrogen_boost": "vegetative_boost_30_10_10",
                "bloom_pk": "bloom_fruit_10_30_20",
                "organic_compost": "organic_vermicompost",
            }
            raw_preset = str(params.get("preset") or params.get("preset_id") or "").strip()
            preset_key = preset_aliases.get(raw_preset, raw_preset)
            if preset_key in FERTILIZER_PRESETS:
                p_info = FERTILIZER_PRESETS[preset_key]
                n_add, p_add, k_add = p_info["n"], p_info["p"], p_info["k"]
                label = p_info["name"]
            else:
                n_add = max(0.0, float(params.get("n", 15.0)))
                p_add = max(0.0, float(params.get("p", 10.0)))
                k_add = max(0.0, float(params.get("k", 12.0)))
                label = f"Custom NPK (+{n_add:.0f}/{p_add:.0f}/{k_add:.0f} mg/kg)"
            for z in targets:
                cur = self._pending_nutrient_adds.setdefault(
                    z.zone_id, {"n": 0.0, "p": 0.0, "k": 0.0, "lime": 0.0, "sulfur": 0.0, "flush_mm": 0.0}
                )
                cur["n"] += n_add
                cur["p"] += p_add
                cur["k"] += k_add
            self._log_event("FERTILIZATION", f"Applied {label}", target_zone)
            return {"status": "ok", "action": act, "n": n_add, "p": p_add, "k": k_add}

        if act in ("adjust_ph", "amend_ph"):
            lime_kg = max(0.0, float(params.get("lime_kg", params.get("lime_kg_100m2", 0.0))))
            sulfur_kg = max(0.0, float(params.get("sulfur_kg", params.get("sulfur_kg_100m2", 0.0))))
            for z in targets:
                cur = self._pending_nutrient_adds.setdefault(
                    z.zone_id, {"n": 0.0, "p": 0.0, "k": 0.0, "lime": 0.0, "sulfur": 0.0, "flush_mm": 0.0}
                )
                cur["lime"] += lime_kg
                cur["sulfur"] += sulfur_kg
            self._log_event("PH_AMENDMENT", f"Soil pH amendment: Lime={lime_kg:.1f}kg, Sulfur={sulfur_kg:.1f}kg", target_zone)
            return {"status": "ok", "action": act, "lime_kg": lime_kg, "sulfur_kg": sulfur_kg}

        if act == "flush_salinity":
            flush_mm = max(8.0, float(params.get("flush_mm", float(params.get("liters", 750.0)) / 25.0)))
            for z in targets:
                cur = self._pending_nutrient_adds.setdefault(
                    z.zone_id, {"n": 0.0, "p": 0.0, "k": 0.0, "lime": 0.0, "sulfur": 0.0, "flush_mm": 0.0}
                )
                cur["flush_mm"] += flush_mm
                z.actuators.scheduled_irrigation_liters += flush_mm * z.area_m2 * 0.5
            self._log_event("LEACH_FLUSH", f"Triggered salinity leaching flush ({flush_mm:.1f} mm)", target_zone)
            return {"status": "ok", "action": act, "flush_mm": flush_mm}

        if act == "drain_excess_water":
            for z in targets:
                z.actuators.rain_cover_pct = 100.0
                z.actuators.ventilation_fan_pct = max(z.actuators.ventilation_fan_pct, 80.0)
                z.actuators.scheduled_irrigation_liters = 0.0
                z.actuators.irrigation_active = False
                s_props = get_soil_props(z.soil.soil_type)
                c_prof = get_crop_profile(z.crop.crop_type)
                target_m = max(c_prof.optimal_moisture_min_pct + 2.0, min(s_props.field_capacity_pct, c_prof.optimal_moisture_max_pct) - 1.0)
                z.soil.moisture_pct = round(min(z.soil.moisture_pct, target_m), 3)
                z.soil.water_stress_ks = compute_water_stress_ks(z.soil.moisture_pct, s_props)
            self._log_event("DRAINAGE", "Closed rain roof 100%, boosted fans, and drained excess root-zone water", target_zone)
            return {"status": "ok", "action": act}

        if act == "set_sampling_policy":
            mode = str(params.get("mode", self.sampling_policy.mode)).strip()
            if mode in ("adaptive_diurnal", "fixed_10min"):
                self.sampling_policy.mode = mode
            self.sampling_policy.morning_day_interval_minutes = max(5, min(60, int(params.get("morning_day_interval_minutes", self.sampling_policy.morning_day_interval_minutes))))
            self.sampling_policy.evening_interval_minutes = max(5, min(120, int(params.get("evening_interval_minutes", self.sampling_policy.evening_interval_minutes))))
            self.sampling_policy.night_interval_minutes = max(10, min(180, int(params.get("night_interval_minutes", self.sampling_policy.night_interval_minutes))))
            self._log_event("SAMPLING_POLICY", f"Updated sampling schedule ({self.sampling_policy.mode})", "ALL")
            return {"status": "ok", "action": act, "policy": self.sampling_policy.to_dict()}

        if act == "apply_fungicide":
            for z in targets:
                self._pending_fungicide[z.zone_id] = True
            self._log_event("BIO_FUNGICIDE", "Sprayed organic Trichoderma/Copper bio-fungicide", target_zone)
            return {"status": "ok", "action": act}

        if act == "set_auto_control":
            enabled = bool(params.get("enabled", True))
            for z in targets:
                z.actuators.auto_control_enabled = enabled
            self._log_event("AUTO_PILOT", f"{'Enabled' if enabled else 'Disabled'} closed-loop agronomic autopilot", target_zone)
            return {"status": "ok", "action": act, "enabled": enabled}

        if act == "set_scenario":
            sc_id = str(params.get("scenario_id", "normal"))
            sc = load_scenario(sc_id)
            self.scenario = sc
            self.env_sim.set_scenario(sc)
            self._log_event("SCENARIO", f"Switched weather scenario to '{sc.name}'", "ALL")
            return {"status": "ok", "action": act, "scenario": sc.id}

        if act == "refill_reservoir":
            liters = float(params.get("liters", 10000.0))
            added = self.water.refill_reservoir(liters)
            self._log_event("WATER_TANK", f"Refilled main reservoir with {added:.0f}L fresh water", "ALL")
            return {"status": "ok", "action": act, "added_liters": added}

        return {"status": "unknown_action", "action": act}

    def _run_zone_autopilot(self, z: ZoneState, env: Environment) -> None:
        if not z.actuators.auto_control_enabled:
            return
        prof = get_crop_profile(z.crop.crop_type)

        if z.soil.moisture_pct < prof.optimal_moisture_min_pct and z.actuators.scheduled_irrigation_liters <= 0.0:
            deficit_pct = prof.optimal_moisture_max_pct - z.soil.moisture_pct
            needed_mm = deficit_pct * (z.soil.root_depth_mm / 100.0) * 0.65
            needed_liters = round(max(40.0, needed_mm * z.area_m2), 1)
            z.actuators.scheduled_irrigation_liters = needed_liters
            z.actuators.irrigation_active = True
            self._log_event("AUTO_IRRIGATE", f"Auto-triggered {needed_liters:.0f}L ({z.soil.moisture_pct:.1f}% < {prof.optimal_moisture_min_pct}%)", z.zone_id)

        if env.temperature_c > prof.optimal_temp_max_c + 2.0 and env.solar_par_umol > 700.0:
            if z.actuators.shade_pct < 55.0:
                z.actuators.shade_pct = 60.0
                self._log_event("AUTO_SHADE", f"Auto-deployed 60% shade net (Temp={env.temperature_c:.1f}C)", z.zone_id)
        elif env.solar_par_umol < 350.0 and env.is_daytime and z.actuators.shade_pct > 25.0:
            z.actuators.shade_pct = 15.0

        if env.rainfall_mm > 6.0 and z.soil.moisture_pct > prof.optimal_moisture_max_pct:
            if z.actuators.rain_cover_pct < 85.0:
                z.actuators.rain_cover_pct = 90.0
                self._log_event("AUTO_ROOF", "Auto-closed rain shelter roof to prevent waterlogging", z.zone_id)

        if z.local_vpd_kpa > 1.75 and env.temperature_c > 31.0:
            z.actuators.misting_Active = True
        elif z.local_vpd_kpa < 0.65 or env.humidity_pct > 84.0:
            z.actuators.misting_Active = False

        if z.crop.leaf_wetness_pct > 55.0 or env.humidity_pct > 86.0:
            z.actuators.ventilation_fan_pct = 75.0
        elif env.humidity_pct < 70.0 and z.actuators.ventilation_fan_pct > 30.0:
            z.actuators.ventilation_fan_pct = 15.0

    def step(self, dt_minutes: int | None = None) -> dict:
        hour_of_day = (self.sim_minute % 1440) / 60.0
        policy_interval, window_label = self.sampling_policy.get_interval_minutes(hour_of_day)
        step_dt = dt_minutes if dt_minutes is not None else 10

        self.sim_minute += step_dt
        self.step_count += 1
        self.environment = self.env_sim.step(self.sim_minute, dt_minutes=step_dt)

        avg_rain_cover = sum(z.actuators.rain_cover_pct for z in self.zones.values()) / max(len(self.zones), 1)
        self.water.harvest_rainwater(self.environment.rainfall_mm, roof_coverage_ratio=max(0.35, avg_rain_cover / 100.0))

        sorted_zones = sorted(self.zones.values(), key=lambda z: z.elevation_m, reverse=True)
        runoff_transfer_mm: Dict[str, float] = {zid: 0.0 for zid in self.zones}

        aux_power_kw = 0.0

        for z in sorted_zones:
            self._run_zone_autopilot(z, self.environment)

            irr_liters_req = z.actuators.scheduled_irrigation_liters
            if irr_liters_req > 0.0:
                max_step_liters = min(irr_liters_req, z.area_m2 * 12.0 * (step_dt / 10.0))
                actual_liters, _ = self.water.withdraw_for_irrigation(max_step_liters)
                z.actuators.scheduled_irrigation_liters = max(0.0, irr_liters_req - actual_liters)
                z.actuators.irrigation_active = z.actuators.scheduled_irrigation_liters > 0.1
                irrig_mm = actual_liters / max(z.area_m2, 1.0)
                z.last_irrigation_liters = actual_liters
                z.last_irrigation_mm = round(irrig_mm, 3)
            else:
                irrig_mm = 0.0
                z.actuators.irrigation_active = False
                z.last_irrigation_liters = 0.0
                z.last_irrigation_mm = 0.0

            irr_meta = IRRIGATION_EFFICIENCY.get(z.actuators.irrigation_method, IRRIGATION_EFFICIENCY["drip"])
            mist_temp_drop = (4.2 + max(0.0, (self.environment.temperature_c - 29.0) * 0.35)) if z.actuators.misting_Active else (irr_meta["air_cooling_c"] if irrig_mm > 0 else 0.0)
            mist_rh_boost = 15.0 if z.actuators.misting_Active else (irr_meta["rh_boost"] if irrig_mm > 0 else 0.0)
            shade_cooling = (3.8 + max(0.0, (self.environment.temperature_c - 28.0) * 0.38)) * (z.actuators.shade_pct / 100.0) if self.environment.is_daytime else 0.0
            fan_cooling = (2.2 * (z.actuators.ventilation_fan_pct / 100.0)) if self.environment.temperature_c > 30.0 else 0.0
            elev_cooling = (z.elevation_m - 10.0) * 0.06
            heater_boost = z.actuators.heater_boost_c if z.actuators.heater_active else 0.0
            fan_rh_drop = 6.5 * (z.actuators.ventilation_fan_pct / 100.0)

            z.local_air_temp_c = round(
                self.environment.temperature_c - mist_temp_drop - shade_cooling - fan_cooling - elev_cooling + heater_boost, 2
            )
            z.local_humidity_pct = round(
                max(15.0, min(100.0, self.environment.humidity_pct + mist_rh_boost - fan_rh_drop)), 2
            )
            z.local_vpd_kpa, _ = compute_vpd_and_dew_point(z.local_air_temp_c, z.local_humidity_pct)

            shade_trans = 1.0 - (z.actuators.shade_pct / 100.0)
            z.local_par_umol = round(self.environment.solar_par_umol * shade_trans + z.actuators.grow_light_umol, 1)
            z.local_wind_ms = round(
                self.environment.wind_speed_ms * (0.45 if z.actuators.windbreak_active else 1.0)
                + 0.8 * (z.actuators.ventilation_fan_pct / 100.0),
                2,
            )
            z.local_co2_ppm = round(
                max(350.0, (820.0 if z.actuators.co2_enrichment_active else self.environment.co2_ppm)), 1
            )

            local_et0 = compute_fao56_et0_mm_hr(
                z.local_air_temp_c,
                z.local_humidity_pct,
                z.local_wind_ms,
                z.local_par_umol * 0.455,
                self.environment.barometric_pressure_hpa,
            )

            inflow_runoff_mm = runoff_transfer_mm.get(z.zone_id, 0.0)
            z.soil = step_soil_water_balance(
                soil=z.soil,
                air_temp_c=z.local_air_temp_c,
                et0_mm_hr=local_et0,
                kc=z.crop.kc_current,
                rainfall_mm=self.environment.rainfall_mm,
                irrigation_mm=irrig_mm,
                irrigation_method=z.actuators.irrigation_method,
                shade_pct=z.actuators.shade_pct,
                rain_cover_pct=z.actuators.rain_cover_pct,
                mulch_active=z.actuators.mulch_active,
                windbreak_active=z.actuators.windbreak_active,
                slope_deg=z.slope_deg,
                runoff_in_mm=inflow_runoff_mm,
                dt_minutes=step_dt,
            )

            if z.soil.last_runoff_out_mm > 0.01:
                lower_neighbors = [
                    nb for nb in self.zones.values()
                    if nb.zone_id != z.zone_id
                    and nb.elevation_m < z.elevation_m
                    and abs(nb.row - z.row) <= 1
                    and abs(nb.col - z.col) <= 1
                ]
                if lower_neighbors:
                    share = (z.soil.last_runoff_out_mm * 0.65) / len(lower_neighbors)
                    for nb in lower_neighbors:
                        runoff_transfer_mm[nb.zone_id] = runoff_transfer_mm.get(nb.zone_id, 0.0) + share

            prof = get_crop_profile(z.crop.crop_type)
            s_props = get_soil_props(z.soil.soil_type)
            pend = self._pending_nutrient_adds.pop(
                z.zone_id, {"n": 0.0, "p": 0.0, "k": 0.0, "lime": 0.0, "sulfur": 0.0, "flush_mm": 0.0}
            )
            z.nutrient = step_nutrient_chemistry(
                nutrient=z.nutrient,
                soil_moisture_pct=z.soil.moisture_pct,
                soil_temp_c=z.soil.soil_temp_c,
                solar_par_umol=z.local_par_umol,
                water_stress_ks=z.soil.water_stress_ks,
                drainage_mm=z.soil.last_drainage_mm,
                runoff_mm=z.soil.last_runoff_out_mm,
                rain_mm=self.environment.rainfall_mm * (1.0 - z.actuators.rain_cover_pct / 100.0),
                rain_ph=self.environment.rain_ph,
                uptake_n_hr=prof.uptake_n_mg_hr,
                uptake_p_hr=prof.uptake_p_mg_hr,
                uptake_k_hr=prof.uptake_k_mg_hr,
                leaching_factor=s_props.leaching_factor,
                added_n=pend["n"],
                added_p=pend["p"],
                added_k=pend["k"],
                lime_kg_100m2=pend["lime"],
                sulfur_kg_100m2=pend["sulfur"],
                flushing_mm=pend["flush_mm"],
                dt_minutes=step_dt,
            )

            canopy_wet_add = (irr_meta["canopy_wetness_add"] if irrig_mm > 0 else 0.0) + (22.0 if z.actuators.misting_Active else 0.0)
            fungicide_used = self._pending_fungicide.pop(z.zone_id, False)
            z.crop = step_crop_physiology(
                crop=z.crop,
                air_temp_c=z.local_air_temp_c,
                humidity_pct=z.local_humidity_pct,
                vpd_kpa=z.local_vpd_kpa,
                solar_par_umol=z.local_par_umol,
                wind_speed_ms=z.local_wind_ms,
                rainfall_mm=self.environment.rainfall_mm * (1.0 - z.actuators.rain_cover_pct / 100.0),
                water_stress_ks=z.soil.water_stress_ks,
                nitrogen_mg_kg=z.nutrient.nitrogen_mg_kg,
                phosphorus_mg_kg=z.nutrient.phosphorus_mg_kg,
                potassium_mg_kg=z.nutrient.potassium_mg_kg,
                ph_avail=z.nutrient.ph_availability_factor,
                ec_ds_m=z.nutrient.ec_ds_m,
                canopy_wetness_input=canopy_wet_add,
                ventilation_fan_pct=z.actuators.ventilation_fan_pct,
                fungicide_applied=fungicide_used,
                dt_minutes=step_dt,
            )

            if z.actuators.ventilation_fan_pct > 0:
                aux_power_kw += 0.25 * (z.actuators.ventilation_fan_pct / 100.0)
            if z.actuators.grow_light_umol > 0:
                aux_power_kw += 0.40 * (z.actuators.grow_light_umol / 400.0)
            if z.actuators.heater_active:
                aux_power_kw += 1.20
            if z.actuators.misting_Active:
                aux_power_kw += 0.18

        self.water.record_auxiliary_power(aux_power_kw, step_dt)

        first_z = next(iter(self.zones.values()))
        self.soil = first_z.soil
        self.nutrient = first_z.nutrient

        elapsed_since_sample = self.sim_minute - self.last_sample_minute
        should_sample = self.force_immediate_sample or (elapsed_since_sample >= policy_interval)
        if should_sample:
            self.last_sample_minute = self.sim_minute
            self.force_immediate_sample = False
            self.total_sensor_samples_taken += 1
        else:
            self.total_samples_saved_by_adaptive += 1

        return {
            "timestamp": self.current_timestamp_iso(),
            "sim_minute": self.sim_minute,
            "step_count": self.step_count,
            "dt_minutes": step_dt,
            "sampling_interval_minutes": policy_interval,
            "sampling_window_label": window_label,
            "sensor_sampled_this_tick": should_sample,
            "total_sensor_samples_taken": self.total_sensor_samples_taken,
            "total_samples_saved_by_adaptive": self.total_samples_saved_by_adaptive,
            "scenario": self.scenario.to_dict(),
            "environment": self.environment.to_dict(),
            "water": self.water.to_dict(),
            "zones": {zid: z.flat_summary() for zid, z in self.zones.items()},
        }

    def aggregate_metrics(self) -> dict:
        z_list = list(self.zones.values())
        n = max(len(z_list), 1)
        return {
            "timestamp": self.current_timestamp_iso(),
            "sim_minute": self.sim_minute,
            "hour_of_day": self.environment.hour_of_day,
            "is_daytime": self.environment.is_daytime,
            "scenario_id": self.scenario.id,
            "scenario_name": self.scenario.name,
            "air_temp_c": self.environment.temperature_c,
            "humidity_pct": self.environment.humidity_pct,
            "vpd_kpa": self.environment.vpd_kpa,
            "solar_par_umol": self.environment.solar_par_umol,
            "wind_speed_ms": self.environment.wind_speed_ms,
            "rainfall_mm": self.environment.rainfall_mm,
            "et0_mm_hr": self.environment.et0_mm_hr,
            "co2_ppm": self.environment.co2_ppm,
            "avg_soil_moisture_pct": round(sum(z.soil.moisture_pct for z in z_list) / n, 2),
            "avg_soil_temp_c": round(sum(z.soil.soil_temp_c for z in z_list) / n, 2),
            "avg_nitrogen_mg_kg": round(sum(z.nutrient.nitrogen_mg_kg for z in z_list) / n, 2),
            "avg_phosphorus_mg_kg": round(sum(z.nutrient.phosphorus_mg_kg for z in z_list) / n, 2),
            "avg_potassium_mg_kg": round(sum(z.nutrient.potassium_mg_kg for z in z_list) / n, 2),
            "avg_soil_ph": round(sum(z.nutrient.ph for z in z_list) / n, 2),
            "avg_soil_ec_ds_m": round(sum(z.nutrient.ec_ds_m for z in z_list) / n, 2),
            "avg_crop_health_pct": round(sum(z.crop.health_score_pct for z in z_list) / n, 2),
            "avg_disease_risk_pct": round(sum(z.crop.disease_risk_pct for z in z_list) / n, 2),
            "avg_biomass_g_m2": round(sum(z.crop.biomass_g_m2 for z in z_list) / n, 2),
            "reservoir_liters": self.water.level_liters,
            "total_irrigation_liters": self.water.total_irrigation_liters,
            "total_energy_kwh": self.water.total_energy_kwh,
            "total_cost_usd": self.water.total_cost_usd,
            "sampling_interval_min": self.sampling_policy.get_interval_minutes(self.environment.hour_of_day)[0],
            "samples_taken": self.total_sensor_samples_taken,
            "samples_saved": self.total_samples_saved_by_adaptive,
        }

    def summary(self) -> str:
        agg = self.aggregate_metrics()
        return (
            f"scenario={self.scenario.id}, temp={agg['air_temp_c']}C, "
            f"humidity={agg['humidity_pct']}%, soil_moisture={agg['avg_soil_moisture_pct']}%, "
            f"vpd={agg['vpd_kpa']}kPa, health={agg['avg_crop_health_pct']}%"
        )

    def to_state_dict(self) -> dict:
        """Serialize complete Farm simulation state for persistent SQLite sync."""
        return {
            "seed": int(self.seed),
            "sim_minute": int(self.sim_minute),
            "sim_start_time": self.sim_start_time.isoformat(),
            "step_count": int(self.step_count),
            "total_sensor_samples_taken": int(self.total_sensor_samples_taken),
            "total_samples_saved_by_adaptive": int(self.total_samples_saved_by_adaptive),
            "last_sample_minute": int(self.last_sample_minute),
            "force_immediate_sample": bool(self.force_immediate_sample),
            "scenario": self.scenario.to_dict(),
            "environment": self.environment.to_dict(),
            "env_sim": {
                "altitude_m": float(self.env_sim.altitude_m),
                "pressure_hpa": float(self.env_sim.pressure_hpa),
                "_cloud_state": float(self.env_sim._cloud_state),
                "_wind_state": float(self.env_sim._wind_state),
                "_rain_active": bool(self.env_sim._rain_active),
                "_rain_remaining_min": int(self.env_sim._rain_remaining_min),
                "temp_offset_c": float(self.env_sim.temp_offset_c),
                "humidity_offset_pct": float(self.env_sim.humidity_offset_pct),
                "wind_override_ms": self.env_sim.wind_override_ms,
                "rain_override_mm_hr": self.env_sim.rain_override_mm_hr,
                "par_override_umol": self.env_sim.par_override_umol,
                "rng_state": [
                    self.env_sim.rng.getstate()[0],
                    list(self.env_sim.rng.getstate()[1]),
                    self.env_sim.rng.getstate()[2],
                ],
            },
            "water": self.water.to_dict(),
            "sampling_policy": self.sampling_policy.to_dict(),
            "zones": [z.to_dict() for z in self.zones.values()],
            "_pending_nutrient_adds": {k: dict(v) for k, v in self._pending_nutrient_adds.items()},
            "_pending_fungicide": {k: bool(v) for k, v in self._pending_fungicide.items()},
            "event_log": list(self.event_log[-250:]),
        }

    @classmethod
    def from_state_dict(cls, data: dict) -> "Farm":
        """Reconstruct a Farm instance from a serialized state snapshot."""
        farm = cls.__new__(cls)
        farm.seed = int(data.get("seed", 42))
        farm.scenario = Scenario(**data["scenario"])
        farm.environment = Environment(**data["environment"])
        farm.water = Water(**data["water"])
        farm.sampling_policy = SamplingPolicy(**data["sampling_policy"])
        farm.sim_minute = int(data.get("sim_minute", 360))
        farm.sim_start_time = datetime.fromisoformat(str(data["sim_start_time"]))
        farm.step_count = int(data.get("step_count", 0))
        farm.total_sensor_samples_taken = int(data.get("total_sensor_samples_taken", 0))
        farm.total_samples_saved_by_adaptive = int(data.get("total_samples_saved_by_adaptive", 0))
        farm.last_sample_minute = int(data.get("last_sample_minute", -999))
        farm.force_immediate_sample = bool(data.get("force_immediate_sample", True))

        farm.env_sim = EnvironmentSimulator(
            scenario=farm.scenario,
            seed=farm.seed + max(1, farm.step_count),
        )
        es = data.get("env_sim", {})
        farm.env_sim.altitude_m = float(es.get("altitude_m", farm.env_sim.altitude_m))
        farm.env_sim.pressure_hpa = float(es.get("pressure_hpa", farm.env_sim.pressure_hpa))
        farm.env_sim._cloud_state = float(es.get("_cloud_state", farm.env_sim._cloud_state))
        farm.env_sim._wind_state = float(es.get("_wind_state", farm.env_sim._wind_state))
        farm.env_sim._rain_active = bool(es.get("_rain_active", farm.env_sim._rain_active))
        farm.env_sim._rain_remaining_min = int(es.get("_rain_remaining_min", farm.env_sim._rain_remaining_min))
        farm.env_sim.temp_offset_c = float(es.get("temp_offset_c", 0.0))
        farm.env_sim.humidity_offset_pct = float(es.get("humidity_offset_pct", 0.0))
        farm.env_sim.wind_override_ms = es.get("wind_override_ms")
        farm.env_sim.rain_override_mm_hr = es.get("rain_override_mm_hr")
        farm.env_sim.par_override_umol = es.get("par_override_umol")
        rng_state = es.get("rng_state")
        if isinstance(rng_state, (list, tuple)) and len(rng_state) == 3:
            farm.env_sim.rng.setstate((rng_state[0], tuple(rng_state[1]), rng_state[2]))
        farm.env_sim.state = farm.environment
        farm.env_sim.scenario = farm.scenario

        farm._pending_nutrient_adds = {k: dict(v) for k, v in data.get("_pending_nutrient_adds", {}).items()}
        farm._pending_fungicide = {k: bool(v) for k, v in data.get("_pending_fungicide", {}).items()}
        farm.event_log = list(data.get("event_log", [])[-250:])

        farm.zones = {}
        for zd in data.get("zones", []):
            zone = ZoneState(
                zone_id=zd["zone_id"],
                zone_name=zd["zone_name"],
                row=int(zd["row"]),
                col=int(zd["col"]),
                area_m2=float(zd["area_m2"]),
                elevation_m=float(zd["elevation_m"]),
                slope_deg=float(zd["slope_deg"]),
                soil=Soil(**zd["soil"]),
                nutrient=Nutrient(**zd["nutrient"]),
                crop=CropState(**zd["crop"]),
                actuators=ZoneActuators(**zd["actuators"]),
                local_air_temp_c=float(zd.get("local_air_temp_c", 25.0)),
                local_humidity_pct=float(zd.get("local_humidity_pct", 68.0)),
                local_vpd_kpa=float(zd.get("local_vpd_kpa", 0.90)),
                local_par_umol=float(zd.get("local_par_umol", 200.0)),
                local_wind_ms=float(zd.get("local_wind_ms", 1.5)),
                local_co2_ppm=float(zd.get("local_co2_ppm", 415.0)),
                last_irrigation_liters=float(zd.get("last_irrigation_liters", 0.0)),
                last_irrigation_mm=float(zd.get("last_irrigation_mm", 0.0)),
            )
            farm.zones[zone.zone_id] = zone

        if farm.zones:
            first_zone = next(iter(farm.zones.values()))
            farm.soil = first_zone.soil
            farm.nutrient = first_zone.nutrient
        else:
            farm.soil = Soil()
            farm.nutrient = Nutrient()
        return farm
