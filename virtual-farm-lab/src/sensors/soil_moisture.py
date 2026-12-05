from __future__ import annotations
from typing import Dict, List, Optional
from .base import Sensor, SensorReading, SensorFaultConfig
from .temperature import TemperatureSensor, SoilTemperatureSensor
from .humidity import HumiditySensor, VPDSensor


class SoilMoistureSensor(Sensor):
    sensor_name = "soil_moisture"

    def __init__(self, sensor_id: str = "SEN-MOIST-01", zone_id: str = "Z-01", moisture_pct: float = 32.0, seed: int = 46) -> None:
        super().__init__(
            sensor_id=sensor_id,
            zone_id=zone_id,
            unit="%",
            noise_std=0.35,
            min_val=0.0,
            max_val=100.0,
            seed=seed,
        )
        self.moisture_pct = moisture_pct
        self._last_measured = moisture_pct

    def read(self) -> float:
        return self._last_measured if self._last_measured is not None else self.moisture_pct


class LightSensor(Sensor):
    sensor_name = "solar_par"

    def __init__(self, sensor_id: str = "SEN-PAR-01", zone_id: str = "ALL", seed: int = 47) -> None:
        super().__init__(sensor_id=sensor_id, zone_id=zone_id, unit="µmol/m²/s", noise_std=8.5, min_val=0.0, max_val=2500.0, seed=seed)


class WindSensor(Sensor):
    sensor_name = "wind_speed"

    def __init__(self, sensor_id: str = "SEN-WIND-01", zone_id: str = "ALL", seed: int = 48) -> None:
        super().__init__(sensor_id=sensor_id, zone_id=zone_id, unit="m/s", noise_std=0.12, min_val=0.0, max_val=35.0, seed=seed)


class RainSensor(Sensor):
    sensor_name = "rainfall"

    def __init__(self, sensor_id: str = "SEN-RAIN-01", zone_id: str = "ALL", seed: int = 49) -> None:
        super().__init__(sensor_id=sensor_id, zone_id=zone_id, unit="mm", noise_std=0.05, min_val=0.0, max_val=200.0, seed=seed)


class NutrientSensor(Sensor):
    sensor_name = "nutrient_npk"

    def __init__(self, sensor_id: str = "SEN-NPK-01", zone_id: str = "Z-01", channel: str = "nitrogen", seed: int = 50) -> None:
        self.sensor_name = channel
        super().__init__(sensor_id=sensor_id, zone_id=zone_id, unit="mg/kg", noise_std=0.75, min_val=0.0, max_val=500.0, seed=seed)


class PhSensor(Sensor):
    sensor_name = "soil_ph"

    def __init__(self, sensor_id: str = "SEN-PH-01", zone_id: str = "Z-01", seed: int = 51) -> None:
        super().__init__(sensor_id=sensor_id, zone_id=zone_id, unit="pH", noise_std=0.04, min_val=3.0, max_val=10.0, seed=seed)


class EcSensor(Sensor):
    sensor_name = "soil_ec"

    def __init__(self, sensor_id: str = "SEN-EC-01", zone_id: str = "Z-01", seed: int = 52) -> None:
        super().__init__(sensor_id=sensor_id, zone_id=zone_id, unit="dS/m", noise_std=0.03, min_val=0.0, max_val=12.0, seed=seed)


class AdaptiveSensorSuite:
    def __init__(self, zone_ids: List[str], seed: int = 42) -> None:
        self.seed = seed
        self.fault_config = SensorFaultConfig()
        self.zone_faults: Dict[str, SensorFaultConfig] = {}
        self.zone_spike_offsets: Dict[str, float] = {}
        self.weather_sensors: Dict[str, Sensor] = {
            "air_temperature": TemperatureSensor("SEN-ENV-TEMP", "WEATHER_STATION", seed=seed + 1),
            "relative_humidity": HumiditySensor("SEN-ENV-HUM", "WEATHER_STATION", seed=seed + 2),
            "vpd": VPDSensor("SEN-ENV-VPD", "WEATHER_STATION", seed=seed + 3),
            "solar_par": LightSensor("SEN-ENV-PAR", "WEATHER_STATION", seed=seed + 4),
            "wind_speed": WindSensor("SEN-ENV-WIND", "WEATHER_STATION", seed=seed + 5),
            "rainfall": RainSensor("SEN-ENV-RAIN", "WEATHER_STATION", seed=seed + 6),
        }
        self.zone_sensors: Dict[str, Dict[str, Sensor]] = {}
        self.rebuild_zone_sensors(zone_ids)

    def rebuild_zone_sensors(self, zone_ids: List[str]) -> None:
        self.zone_sensors.clear()
        for idx, zid in enumerate(zone_ids):
            base_s = self.seed + (idx + 1) * 20
            self.zone_sensors[zid] = {
                "soil_moisture": SoilMoistureSensor(f"SEN-{zid}-MOIST", zid, seed=base_s + 1),
                "soil_temperature": SoilTemperatureSensor(f"SEN-{zid}-STEMP", zid, seed=base_s + 2),
                "local_air_temp": TemperatureSensor(f"SEN-{zid}-ATEMP", zid, seed=base_s + 3),
                "local_vpd": VPDSensor(f"SEN-{zid}-VPD", zid, seed=base_s + 4),
                "nitrogen": NutrientSensor(f"SEN-{zid}-N", zid, "nitrogen", seed=base_s + 5),
                "phosphorus": NutrientSensor(f"SEN-{zid}-P", zid, "phosphorus", seed=base_s + 6),
                "potassium": NutrientSensor(f"SEN-{zid}-K", zid, "potassium", seed=base_s + 7),
                "soil_ph": PhSensor(f"SEN-{zid}-PH", zid, seed=base_s + 8),
                "soil_ec": EcSensor(f"SEN-{zid}-EC", zid, seed=base_s + 9),
            }

    def set_zone_fault(self, zone_id: str, fault_mode: str, magnitude: float = 12.0) -> None:
        mode = fault_mode.lower().strip()
        if mode == "none":
            self.zone_faults.pop(zone_id, None)
            self.zone_spike_offsets.pop(zone_id, None)
            return
        if mode == "dropout":
            self.zone_faults[zone_id] = SensorFaultConfig(missing_prob=1.0)
            self.zone_spike_offsets.pop(zone_id, None)
        elif mode == "stuck":
            self.zone_faults[zone_id] = SensorFaultConfig(stuck_prob=1.0)
            self.zone_spike_offsets.pop(zone_id, None)
        elif mode == "spike":
            self.zone_faults[zone_id] = SensorFaultConfig(noise_multiplier=max(4.0, float(magnitude)))
            self.zone_spike_offsets[zone_id] = float(magnitude)
        elif mode == "high_noise":
            self.zone_faults[zone_id] = SensorFaultConfig(noise_multiplier=max(6.0, float(magnitude)))
            self.zone_spike_offsets.pop(zone_id, None)

    def to_state(self) -> dict:
        return {
            "schema_version": 1,
            "seed": self.seed,
            "zone_ids": list(self.zone_sensors.keys()),
            "fault_config": self.fault_config.to_dict(),
            "zone_faults": {zid: cfg.to_dict() for zid, cfg in self.zone_faults.items()},
            "zone_spike_offsets": dict(self.zone_spike_offsets),
            "weather_sensors": {k: s.to_state() for k, s in self.weather_sensors.items()},
            "zone_sensors": {
                zid: {sk: s.to_state() for sk, s in sensors.items()}
                for zid, sensors in self.zone_sensors.items()
            },
        }

    @classmethod
    def from_state(cls, data: dict) -> AdaptiveSensorSuite:
        zone_ids = [str(zid) for zid in data.get("zone_ids", [])]
        seed = int(data.get("seed", 42))
        suite = cls(zone_ids=zone_ids, seed=seed)
        if isinstance(data.get("fault_config"), dict):
            suite.fault_config = SensorFaultConfig.from_dict(data["fault_config"])
        suite.zone_faults = {
            str(zid): SensorFaultConfig.from_dict(cfg)
            for zid, cfg in (data.get("zone_faults") or {}).items()
            if isinstance(cfg, dict)
        }
        suite.zone_spike_offsets = {
            str(zid): float(val)
            for zid, val in (data.get("zone_spike_offsets") or {}).items()
        }
        for key, s_state in (data.get("weather_sensors") or {}).items():
            if key in suite.weather_sensors and isinstance(s_state, dict):
                suite.weather_sensors[key].load_state(s_state)
        for zid, z_states in (data.get("zone_sensors") or {}).items():
            if zid in suite.zone_sensors and isinstance(z_states, dict):
                for sk, s_state in z_states.items():
                    if sk in suite.zone_sensors[zid] and isinstance(s_state, dict):
                        suite.zone_sensors[zid][sk].load_state(s_state)
        return suite

    def sample_farm(self, step_snapshot: dict, force: bool = False) -> Optional[dict]:
        if not force and not step_snapshot.get("sensor_sampled_this_tick", True):
            return None

        ts = step_snapshot["timestamp"]
        s_min = step_snapshot["sim_minute"]
        interval_min = step_snapshot.get("sampling_interval_minutes", 10)
        mode_label = step_snapshot.get("sampling_window_label", "Morning/Daytime 10-min")
        sc = step_snapshot.get("scenario", {})

        active_fault = SensorFaultConfig(
            noise_multiplier=self.fault_config.noise_multiplier * float(sc.get("fault_noise_multiplier", 1.0)),
            missing_prob=max(self.fault_config.missing_prob, float(sc.get("fault_missing_prob", 0.0))),
            stuck_prob=max(self.fault_config.stuck_prob, float(sc.get("fault_stuck_prob", 0.0))),
            drift_per_hour=self.fault_config.drift_per_hour,
        )

        env = step_snapshot["environment"]
        weather_readings: Dict[str, dict] = {
            "air_temperature": self.weather_sensors["air_temperature"].measure(
                env["temperature_c"], ts, s_min, interval_min, mode_label, active_fault
            ).to_dict(),
            "relative_humidity": self.weather_sensors["relative_humidity"].measure(
                env["humidity_pct"], ts, s_min, interval_min, mode_label, active_fault
            ).to_dict(),
            "vpd": self.weather_sensors["vpd"].measure(
                env["vpd_kpa"], ts, s_min, interval_min, mode_label, active_fault
            ).to_dict(),
            "solar_par": self.weather_sensors["solar_par"].measure(
                env["solar_par_umol"], ts, s_min, interval_min, mode_label, active_fault
            ).to_dict(),
            "wind_speed": self.weather_sensors["wind_speed"].measure(
                env["wind_speed_ms"], ts, s_min, interval_min, mode_label, active_fault
            ).to_dict(),
            "rainfall": self.weather_sensors["rainfall"].measure(
                env["rainfall_mm"], ts, s_min, interval_min, mode_label, active_fault
            ).to_dict(),
        }

        zones_data = step_snapshot.get("zones", {})
        if set(zones_data.keys()) != set(self.zone_sensors.keys()):
            self.rebuild_zone_sensors(list(zones_data.keys()))

        zone_readings: Dict[str, Dict[str, dict]] = {}
        total_packets = len(weather_readings)
        dropped_packets = sum(1 for r in weather_readings.values() if r["status"] == "MISSING_PACKET")

        for zid, z_flat in zones_data.items():
            z_sens = self.zone_sensors[zid]
            zf = self.zone_faults.get(zid)
            zone_fault = (
                SensorFaultConfig(
                    noise_multiplier=max(active_fault.noise_multiplier, zf.noise_multiplier),
                    missing_prob=max(active_fault.missing_prob, zf.missing_prob),
                    stuck_prob=max(active_fault.stuck_prob, zf.stuck_prob),
                    drift_per_hour=active_fault.drift_per_hour + zf.drift_per_hour,
                )
                if zf is not None
                else active_fault
            )
            spike_add = self.zone_spike_offsets.get(zid, 0.0)
            zr = {
                "soil_moisture": z_sens["soil_moisture"].measure(
                    z_flat["soil_moisture_pct"] + spike_add, ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
                "soil_temperature": z_sens["soil_temperature"].measure(
                    z_flat["soil_temp_c"], ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
                "local_air_temp": z_sens["local_air_temp"].measure(
                    z_flat["local_air_temp_c"] + spike_add, ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
                "local_vpd": z_sens["local_vpd"].measure(
                    z_flat["local_vpd_kpa"], ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
                "nitrogen": z_sens["nitrogen"].measure(
                    z_flat["nitrogen_mg_kg"], ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
                "phosphorus": z_sens["phosphorus"].measure(
                    z_flat["phosphorus_mg_kg"], ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
                "potassium": z_sens["potassium"].measure(
                    z_flat["potassium_mg_kg"], ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
                "soil_ph": z_sens["soil_ph"].measure(
                    z_flat["soil_ph"], ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
                "soil_ec": z_sens["soil_ec"].measure(
                    z_flat["soil_ec_ds_m"], ts, s_min, interval_min, mode_label, zone_fault
                ).to_dict(),
            }
            zone_readings[zid] = zr
            total_packets += len(zr)
            dropped_packets += sum(1 for r in zr.values() if r["status"] == "MISSING_PACKET")

        return {
            "timestamp": ts,
            "sim_minute": s_min,
            "sampling_interval_minutes": interval_min,
            "sampling_window_label": mode_label,
            "total_sensor_channels": total_packets,
            "dropped_packets": dropped_packets,
            "packet_delivery_ratio_pct": round(100.0 * (total_packets - dropped_packets) / max(total_packets, 1), 2),
            "weather_station": weather_readings,
            "zones": zone_readings,
        }
