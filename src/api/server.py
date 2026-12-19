from __future__ import annotations

import os
import socket
import threading
import time
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from analytics import compute_adaptive_sampling_economics, evaluate_agronomic_alerts
from communication import MQTTClient
from sensors import AdaptiveSensorSuite
from simulation import (
    Farm,
    compute_fao56_et0_mm_hr,
    compute_vpd_and_dew_point,
    parse_map_csv_text,
)

BOOT_TS = time.time()
REPLICA_ID = (
    os.getenv("CONTAINER_APP_REPLICA_NAME")
    or os.getenv("HOSTNAME")
    or socket.gethostname()
)
DB_BACKEND = "postgresql" if os.getenv("DATABASE_URL", "").strip().startswith(("postgres://", "postgresql://")) else "sqlite"
REDIS_ENABLED = bool(os.getenv("REDIS_URL", "").strip())
ENABLE_MQTT = os.getenv("VFL_ENABLE_MQTT", "1").strip() != "0"

_metrics_lock = threading.Lock()
_metrics: Dict[str, int] = {
    "requests_total": 0,
    "faas_ingest_total": 0,
    "faas_triggers_total": 0,
    "batch_events_total": 0,
}


def _inc_metric(key: str, amount: int = 1) -> None:
    with _metrics_lock:
        _metrics[key] = _metrics.get(key, 0) + amount


def _snapshot_metrics() -> Dict[str, int]:
    with _metrics_lock:
        return dict(_metrics)


app = FastAPI(title="Virtual Farm Lab Cloud & FaaS API", version="3.0.0")

_farm = Farm()
_sensors = AdaptiveSensorSuite(list(_farm.zones.keys()))
_mqtt: MQTTClient | None = None
if ENABLE_MQTT:
    _mqtt = MQTTClient()
    _mqtt.connect()


@app.middleware("http")
async def add_replica_header_and_count(request: Request, call_next: Any) -> Response:
    _inc_metric("requests_total", 1)
    response = await call_next(request)
    response.headers["X-VFL-Replica"] = REPLICA_ID
    return response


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


class BatchTelemetryRequest(BaseModel):
    events: List[FaaSTelemetryEvent] = Field(default_factory=list)


def _evaluate_telemetry_event(ev: FaaSTelemetryEvent) -> dict:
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
        "replica_id": REPLICA_ID,
    }


@app.get("/health")
def health() -> dict:
    snap = _snapshot_metrics()
    mqtt_status = (
        _mqtt.status_summary()
        if _mqtt is not None
        else {"mode": "DISABLED_STATELESS", "connected_broker": False}
    )
    return {
        "status": "ok",
        "uptime_sec": round(time.time() - BOOT_TS, 2),
        "zones": len(_farm.zones),
        "mqtt": mqtt_status,
        "replica_id": REPLICA_ID,
        "pid": os.getpid(),
        "requests_served": snap["requests_total"],
        "db_backend": DB_BACKEND,
        "redis_enabled": REDIS_ENABLED,
    }


@app.get("/ready")
def ready() -> dict:
    return {"status": "ready", "replica_id": REPLICA_ID}


@app.get("/metrics")
def metrics_json() -> dict:
    snap = _snapshot_metrics()
    return {
        "replica_id": REPLICA_ID,
        "uptime_sec": round(time.time() - BOOT_TS, 2),
        **snap,
    }


@app.get("/metrics/prometheus", response_class=PlainTextResponse)
def metrics_prometheus() -> str:
    snap = _snapshot_metrics()
    lines = [
        "# HELP vfl_requests_total Total HTTP requests served by this replica.",
        "# TYPE vfl_requests_total counter",
        f'vfl_requests_total{{replica="{REPLICA_ID}"}} {snap["requests_total"]}',
        "# HELP vfl_faas_ingest_total Total single telemetry ingest calls.",
        "# TYPE vfl_faas_ingest_total counter",
        f'vfl_faas_ingest_total{{replica="{REPLICA_ID}"}} {snap["faas_ingest_total"]}',
        "# HELP vfl_faas_triggers_total Total non-OPTIMAL_HOLD recommendations triggered.",
        "# TYPE vfl_faas_triggers_total counter",
        f'vfl_faas_triggers_total{{replica="{REPLICA_ID}"}} {snap["faas_triggers_total"]}',
        "# HELP vfl_batch_events_total Total events processed via batch endpoint.",
        "# TYPE vfl_batch_events_total counter",
        f'vfl_batch_events_total{{replica="{REPLICA_ID}"}} {snap["batch_events_total"]}',
        "# HELP vfl_uptime_seconds Replica uptime in seconds.",
        "# TYPE vfl_uptime_seconds gauge",
        f'vfl_uptime_seconds{{replica="{REPLICA_ID}"}} {round(time.time() - BOOT_TS, 2)}',
    ]
    return "\n".join(lines) + "\n"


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
        if reading is not None and _mqtt is not None:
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
    if _mqtt is not None:
        _mqtt.publish(
            "actuators/command",
            {"action": req.action, "target": req.target_zone, "params": req.params},
        )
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


@app.post("/map/validate-csv")
def validate_csv_map(req: CsvMapRequest) -> dict:
    """Stateless dataset import validation endpoint safe for multi-replica auto-scaling."""
    specs, errors = parse_map_csv_text(req.csv_text)
    zones = [
        {
            "zone_id": s.zone_id,
            "zone_name": s.zone_name,
            "crop_type": s.crop_type,
            "soil_type": s.soil_type,
            "area_m2": s.area_m2,
        }
        for s in specs
    ]
    return {
        "status": "ok" if specs else "error",
        "zones_loaded": len(specs),
        "zones": zones,
        "warnings": errors,
        "replica_id": REPLICA_ID,
    }


@app.post("/faas/telemetry-ingest")
def faas_stateless_ingest(ev: FaaSTelemetryEvent) -> dict:
    res = _evaluate_telemetry_event(ev)
    _inc_metric("faas_ingest_total", 1)
    if res["recommended_actuator_action"] != "OPTIMAL_HOLD":
        _inc_metric("faas_triggers_total", 1)
    return res


@app.post("/faas/telemetry-batch")
def faas_stateless_batch(req: BatchTelemetryRequest) -> dict:
    if len(req.events) > 500:
        raise HTTPException(status_code=400, detail="Batch size exceeds maximum of 500 events.")
    t0 = time.perf_counter()
    results = [_evaluate_telemetry_event(ev) for ev in req.events]
    triggered = sum(1 for r in results if r["recommended_actuator_action"] != "OPTIMAL_HOLD")
    _inc_metric("batch_events_total", len(results))
    if triggered:
        _inc_metric("faas_triggers_total", triggered)
    return {
        "replica_id": REPLICA_ID,
        "processed": len(results),
        "triggered": triggered,
        "execution_time_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "results": results,
    }
