from __future__ import annotations
import time
from typing import Dict, Any, Optional
from fastapi import FastAPI
from pydantic import BaseModel

from simulation import (
    Farm,
    load_scenario,
    parse_map_csv_text,
    compute_fao56_et0_mm_hr,
    compute_vpd_and_dew_point,
)
from sensors import AdaptiveSensorSuite
from communication import MQTTClient
from analytics import compute_adaptive_sampling_economics, evaluate_agronomic_alerts

BOOT_TS = time.time()

app = FastAPI(title="Virtual Farm Lab Cloud & FaaS API", version="2.0.0")

_farm = Farm()
_sensors = AdaptiveSensorSuite(list(_farm.zones.keys()))
_mqtt = MQTTClient()
_mqtt.connect()


class ActionRequest(BaseModel):
    action: str
    target_zone: str = "ALL"
    params: Dict[str, Any] = {}


class StepRequest(BaseModel):
    steps: int = 1
    dt_minutes: int = 10


class CsvMapRequest(BaseModel):
    csv_text: str


class FaaSTelemetryEvent(BaseModel):
    zone_id: str = "Z-01"
    air_temp_c: float = 28.0
    humidity_pct: float = 65.0
    wind_speed_ms: float = 1.8
    solar_par_umol: float = 950.0
    soil_moisture_pct: float = 26.0
    soil_ph: float = 6.3
    soil_ec_ds_m: float = 1.3
    irrigation_mm: float = 0.0
    rainfall_mm: float = 0.0
    sampling_interval_min: int = 10


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "uptime_sec": round(time.time() - BOOT_TS, 2),
        "zones": len(_farm.zones),
        "mqtt": _mqtt.status_summary(),
    }


@app.get("/state")
def get_state() -> dict:
    agg = _farm.aggregate_metrics()
    zones_flat = {zid: z.flat_summary() for zid, z in _farm.zones.items()}
    return {
        "summary": agg,
        "environment": _farm.environment.to_dict(),
        "water": _farm.water.to_dict(),
        "sampling_policy": _farm.sampling_policy.to_dict(),
        "zones": zones_flat,
        "alerts": evaluate_agronomic_alerts(agg, zones_flat),
        "economics": compute_adaptive_sampling_economics(num_zones=len(_farm.zones)),
        "recent_events": _farm.event_log[-25:],
    }


@app.post("/step")
def advance_simulation(req: StepRequest) -> dict:
    last_snap = {}
    samples_published = 0
    for _ in range(max(1, min(req.steps, 1440))):
        last_snap = _farm.step(dt_minutes=req.dt_minutes)
        reading = _sensors.sample_farm(last_snap)
        if reading is not None:
            _mqtt.publish("telemetry", reading)
            samples_published += 1
    return {
        "status": "ok",
        "steps_executed": req.steps,
        "samples_published": samples_published,
        "farm_summary": _farm.aggregate_metrics(),
    }


@app.post("/action")
def trigger_action(req: ActionRequest) -> dict:
    res = _farm.apply_action(req.action, req.params, req.target_zone)
    _mqtt.publish("actuators/command", {"action": req.action, "target": req.target_zone, "params": req.params})
    return res


@app.post("/map/upload-csv")
def upload_csv_map(req: CsvMapRequest) -> dict:
    specs, errors = parse_map_csv_text(req.csv_text)
    if specs:
        _farm.load_zones_from_specs(specs)
        _sensors.rebuild_zone_sensors(list(_farm.zones.keys()))
    return {
        "status": "ok" if specs else "error",
        "zones_loaded": len(specs),
        "warnings": errors,
    }


@app.post("/faas/telemetry-ingest")
def faas_stateless_ingest(ev: FaaSTelemetryEvent) -> dict:
    t0 = time.perf_counter()
    vpd_kpa, dew_c = compute_vpd_and_dew_point(ev.air_temp_c, ev.humidity_pct)
    et0 = compute_fao56_et0_mm_hr(
        ev.air_temp_c,
        ev.humidity_pct,
        ev.wind_speed_ms,
        ev.solar_par_umol * 0.455,
    )
    dt_hr = ev.sampling_interval_min / 60.0
    et_loss_mm = et0 * dt_hr
    net_water_mm = ev.irrigation_mm + ev.rainfall_mm - et_loss_mm
    next_moisture = max(2.0, min(60.0, ev.soil_moisture_pct + net_water_mm * 0.33))

    recommendation = "OPTIMAL_HOLD"
    if next_moisture < 22.0:
        recommendation = "TRIGGER_DRIP_IRRIGATION"
    elif vpd_kpa > 1.8:
        recommendation = "DEPLOY_SHADE_AND_MIST"
    elif ev.soil_ec_ds_m > 2.5:
        recommendation = "TRIGGER_SALINITY_FLUSH"

    exec_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return {
        "zone_id": ev.zone_id,
        "computed_vpd_kpa": vpd_kpa,
        "computed_dew_point_c": dew_c,
        "computed_et0_mm_hr": et0,
        "predicted_next_moisture_pct": round(next_moisture, 2),
        "recommended_actuator_action": recommendation,
        "execution_time_ms": exec_ms,
    }
