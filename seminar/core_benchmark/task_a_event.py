"""
task_a_event.py — Short‑Lived Event Worker (FastAPI)

Nghiệp vụ VFL:  Xử lý sự kiện tưới nước / cảnh báo hạn hán.
  • Nhận payload JSON chứa trạng thái đất.
  • Tính M(t+1) = M(t) + I(t) + R(t) − ET(t) − D(t)
  • Trả kết quả trong ~150‑300 ms rồi kết thúc.

Đây là *kiểu task hợp FaaS*: ngắn, stateless, burst‑traffic.
"""

from __future__ import annotations

import math
import time
from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# ── Import physics models (shared with project backend) ──────────
from core_benchmark.physics_models import (
    SoilState,
    EnvironmentInput,
    NutrientParams,
    compute_moisture,
    evapotranspiration,
    drainage,
    update_nutrients,
    temperature_at_tick,
    light_intensity,
    step,
)

# ══════════════════════════════════════════════════════════════════
# FastAPI app
# ══════════════════════════════════════════════════════════════════

BOOT_TIME = time.time()  # Used to measure cold‑start externally

app = FastAPI(
    title="Task A — Short‑Lived Event Worker",
    description="Processes irrigation / drought alert events for VFL benchmark.",
    version="1.0.0",
)


# ── Request / Response schemas ────────────────────────────────────

class IrrigationEventRequest(BaseModel):
    """Payload mô phỏng sự kiện tưới nước hoặc cảnh báo hạn hán."""
    soil_moisture: float = Field(30.0, ge=0.0, le=100.0,
                                 description="Current volumetric moisture (%)")
    soil_temperature: float = Field(25.0, description="Soil temperature (°C)")
    water_liters: float = Field(5.0, ge=0.0,
                                description="Water added via irrigation (L)")
    rainfall_mm: float = Field(0.0, ge=0.0,
                               description="Rainfall in this period (mm)")
    humidity: float = Field(60.0, ge=0.0, le=100.0,
                            description="Ambient relative humidity (%)")
    wind_speed: float = Field(1.0, ge=0.0,
                              description="Wind speed (m/s)")
    nitrogen: float = Field(80.0, ge=0.0)
    phosphorus: float = Field(40.0, ge=0.0)
    potassium: float = Field(60.0, ge=0.0)
    tick: int = Field(0, ge=0,
                      description="Current simulation tick")
    # Optional fertilizer input
    fertilizer_n: float = 0.0
    fertilizer_p: float = 0.0
    fertilizer_k: float = 0.0
    # Workload knob — higher = more CPU burn to simulate real compute
    compute_intensity: int = Field(
        250_000, ge=0,
        description="Number of sqrt iterations to simulate CPU work",
    )


class IrrigationEventResponse(BaseModel):
    status: str
    new_soil_moisture: float
    new_temperature: float
    new_nitrogen: float
    new_phosphorus: float
    new_potassium: float
    light_par: float
    evapotranspiration_rate: float
    drainage_rate: float
    execution_time_ms: float
    compute_iterations: int


class DroughtAlertRequest(BaseModel):
    """Kiểm tra ngưỡng hạn hán — rất nhẹ, < 50 ms."""
    soil_moisture: float = Field(..., ge=0.0, le=100.0)
    threshold: float = Field(15.0, ge=0.0, le=100.0,
                             description="Moisture below this triggers alert")
    tick: int = Field(0, ge=0)


class DroughtAlertResponse(BaseModel):
    alert: bool
    severity: str  # "none" | "warning" | "critical"
    soil_moisture: float
    threshold: float
    recommended_irrigation: float
    execution_time_ms: float


class HealthResponse(BaseModel):
    status: str
    uptime_seconds: float
    task_type: str


# ── Endpoints ────────────────────────────────────────────────────

@app.get("/health", response_model=HealthResponse)
def health_check():
    """Lightweight health probe — also used to trigger cold‑start measurement."""
    return HealthResponse(
        status="ok",
        uptime_seconds=round(time.time() - BOOT_TIME, 4),
        task_type="short-lived-event",
    )


@app.post("/irrigate-event", response_model=IrrigationEventResponse)
def handle_irrigation(req: IrrigationEventRequest):
    """
    Main benchmark endpoint.
    Receives soil state → runs physics → returns result.
    Execution target: 150‑300 ms.
    """
    t0 = time.perf_counter()

    # Build SoilState from request
    state = SoilState(
        moisture=req.soil_moisture,
        temperature=req.soil_temperature,
        nitrogen=req.nitrogen,
        phosphorus=req.phosphorus,
        potassium=req.potassium,
        tick=req.tick,
    )

    # Convert water_liters → moisture % contribution
    # Rough approximation: 1 L per m² ≈ 1.8% moisture increase
    irrigation_pct = req.water_liters * 1.8
    rainfall_pct = req.rainfall_mm * 0.5  # 1 mm rain ≈ 0.5% moisture

    env = EnvironmentInput(
        irrigation=irrigation_pct,
        rainfall=rainfall_pct,
        humidity=req.humidity,
        wind_speed=req.wind_speed,
        fertilizer_n=req.fertilizer_n,
        fertilizer_p=req.fertilizer_p,
        fertilizer_k=req.fertilizer_k,
    )

    # ── Simulate CPU‑intensive physics ──────────────────────────
    # This loop is intentional: it burns CPU cycles so benchmark
    # measurements reflect realistic compute cost on FaaS.
    _cpu_burn = sum(math.sqrt(i) for i in range(req.compute_intensity))

    # ── Run the actual physics step ─────────────────────────────
    new_state = step(state, env)

    et_rate = evapotranspiration(new_state.temperature, req.humidity, req.wind_speed)
    drain_rate = drainage(new_state.moisture)
    par = light_intensity(new_state.tick)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    return IrrigationEventResponse(
        status="success",
        new_soil_moisture=new_state.moisture,
        new_temperature=new_state.temperature,
        new_nitrogen=new_state.nitrogen,
        new_phosphorus=new_state.phosphorus,
        new_potassium=new_state.potassium,
        light_par=par,
        evapotranspiration_rate=round(et_rate, 4),
        drainage_rate=round(drain_rate, 4),
        execution_time_ms=round(elapsed_ms, 3),
        compute_iterations=req.compute_intensity,
    )


@app.post("/drought-alert", response_model=DroughtAlertResponse)
def drought_alert(req: DroughtAlertRequest):
    """
    Ultra‑light event: check moisture against threshold.
    Typical execution < 5 ms — shows best‑case FaaS advantage.
    """
    t0 = time.perf_counter()

    is_alert = req.soil_moisture < req.threshold

    if not is_alert:
        severity = "none"
        recommended = 0.0
    elif req.soil_moisture < req.threshold * 0.5:
        severity = "critical"
        recommended = round((req.threshold - req.soil_moisture) * 2.0, 2)
    else:
        severity = "warning"
        recommended = round(req.threshold - req.soil_moisture, 2)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    return DroughtAlertResponse(
        alert=is_alert,
        severity=severity,
        soil_moisture=req.soil_moisture,
        threshold=req.threshold,
        recommended_irrigation=recommended,
        execution_time_ms=round(elapsed_ms, 4),
    )
