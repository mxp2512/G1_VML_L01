"""
task_b_sim.py — Long‑Running Continuous Simulation (FastAPI)

Nghiệp vụ VFL:  Vòng lặp mô phỏng vật lý liên tục 24/7
  • Cập nhật nhiệt độ, quang phổ, độ ẩm đất theo chu kỳ thời gian.
  • Chiếm CPU/RAM cố định — đại diện cho workload *không hợp FaaS*.

Đây là *kiểu task hợp IaaS / Always‑on Pod*: persistent, stateful, steady load.
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from fastapi import FastAPI
from pydantic import BaseModel, Field

from core_benchmark.physics_models import (
    SoilState,
    EnvironmentInput,
    NutrientParams,
    step,
    temperature_at_tick,
    light_intensity,
    run_simulation,
)

# ══════════════════════════════════════════════════════════════════
# Shared mutable state  (simulates a real persistent process)
# ══════════════════════════════════════════════════════════════════

_lock = threading.Lock()

_sim_state = {
    "soil": SoilState(),
    "active": False,
    "tick": 0,
    "started_at": 0.0,
    "loop_interval": 1.0,   # seconds between ticks
    "history_size": 0,       # total ticks computed
    "cpu_seconds": 0.0,      # accumulated CPU time
}


def _continuous_physics_loop():
    """
    Background thread that keeps running the physics model.
    This is the essence of Task B: it never stops, keeping the Pod busy.
    """
    env = EnvironmentInput()
    params = NutrientParams()

    while True:
        with _lock:
            if not _sim_state["active"]:
                break
            interval = _sim_state["loop_interval"]

        t0 = time.perf_counter()
        with _lock:
            _sim_state["soil"] = step(_sim_state["soil"], env, params)
            _sim_state["tick"] = _sim_state["soil"].tick
        cpu_elapsed = time.perf_counter() - t0

        with _lock:
            _sim_state["history_size"] += 1
            _sim_state["cpu_seconds"] += cpu_elapsed

        time.sleep(interval)


# ══════════════════════════════════════════════════════════════════
# FastAPI app
# ══════════════════════════════════════════════════════════════════

BOOT_TIME = time.time()

app = FastAPI(
    title="Task B — Long‑Running Continuous Simulation",
    description="Persistent VFL environment simulation for IaaS benchmark.",
    version="1.0.0",
)

_bg_thread: Optional[threading.Thread] = None


# ── Schemas ──────────────────────────────────────────────────────

class SimStatusResponse(BaseModel):
    mode: str
    active: bool
    elapsed_ticks: int
    uptime_seconds: float
    soil_moisture: float
    temperature: float
    nitrogen: float
    phosphorus: float
    potassium: float
    light_par: float
    total_cpu_seconds: float
    loop_interval: float


class SimControlRequest(BaseModel):
    action: str = Field(
        ..., description="'start' | 'stop' | 'reset'",
    )
    loop_interval: float = Field(
        1.0, ge=0.01, le=60.0,
        description="Seconds between simulation ticks (lower = more CPU)",
    )


class SimControlResponse(BaseModel):
    status: str
    message: str


class BatchSimRequest(BaseModel):
    """Run a batch simulation without the background loop — useful for cost comparison."""
    ticks: int = Field(1440, ge=1, le=100_000)
    loop_interval: float = Field(0.0, ge=0.0, description="Sleep between ticks (0=fast)")
    initial_moisture: float = Field(30.0, ge=0, le=100)
    initial_temperature: float = Field(25.0)


class BatchSimResponse(BaseModel):
    status: str
    ticks_computed: int
    wall_time_seconds: float
    cpu_time_seconds: float
    final_state: dict
    sample_points: list[dict]   # every 100th tick for charting


class HealthResponse(BaseModel):
    status: str
    uptime_seconds: float
    task_type: str
    sim_active: bool


# ── Endpoints ────────────────────────────────────────────────────

@app.get("/health", response_model=HealthResponse)
def health_check():
    with _lock:
        active = _sim_state["active"]
    return HealthResponse(
        status="ok",
        uptime_seconds=round(time.time() - BOOT_TIME, 4),
        task_type="long-running-simulation",
        sim_active=active,
    )


@app.get("/status", response_model=SimStatusResponse)
def get_status():
    """Return current simulation state — polled by benchmark harness."""
    with _lock:
        soil = _sim_state["soil"]
        return SimStatusResponse(
            mode="Continuous Long-Running",
            active=_sim_state["active"],
            elapsed_ticks=_sim_state["tick"],
            uptime_seconds=round(time.time() - BOOT_TIME, 4),
            soil_moisture=soil.moisture,
            temperature=soil.temperature,
            nitrogen=soil.nitrogen,
            phosphorus=soil.phosphorus,
            potassium=soil.potassium,
            light_par=light_intensity(soil.tick),
            total_cpu_seconds=round(_sim_state["cpu_seconds"], 6),
            loop_interval=_sim_state["loop_interval"],
        )


@app.post("/control", response_model=SimControlResponse)
def control_simulation(req: SimControlRequest):
    """Start, stop, or reset the background simulation loop."""
    global _bg_thread

    if req.action == "start":
        with _lock:
            if _sim_state["active"]:
                return SimControlResponse(status="noop", message="Already running")
            _sim_state["active"] = True
            _sim_state["started_at"] = time.time()
            _sim_state["loop_interval"] = req.loop_interval

        _bg_thread = threading.Thread(target=_continuous_physics_loop, daemon=True)
        _bg_thread.start()
        return SimControlResponse(status="ok", message="Simulation started")

    elif req.action == "stop":
        with _lock:
            if not _sim_state["active"]:
                return SimControlResponse(status="noop", message="Not running")
            _sim_state["active"] = False
        if _bg_thread:
            _bg_thread.join(timeout=5.0)
            _bg_thread = None
        return SimControlResponse(status="ok", message="Simulation stopped")

    elif req.action == "reset":
        with _lock:
            was_active = _sim_state["active"]
            _sim_state["active"] = False
        if _bg_thread:
            _bg_thread.join(timeout=5.0)
            _bg_thread = None
        with _lock:
            _sim_state["soil"] = SoilState()
            _sim_state["tick"] = 0
            _sim_state["history_size"] = 0
            _sim_state["cpu_seconds"] = 0.0
        return SimControlResponse(status="ok", message="Simulation reset")

    else:
        return SimControlResponse(
            status="error",
            message=f"Unknown action '{req.action}'. Use 'start', 'stop', or 'reset'.",
        )


@app.post("/batch-simulate", response_model=BatchSimResponse)
def batch_simulate(req: BatchSimRequest):
    """
    Run N ticks synchronously (no background thread).
    Measures wall time + CPU time — used by cost model to compare
    FaaS invocation cost vs always‑on cost.
    """
    state = SoilState(moisture=req.initial_moisture,
                      temperature=req.initial_temperature)
    env = EnvironmentInput()
    params = NutrientParams()

    sample_every = max(1, req.ticks // 50)  # ~50 sample points
    samples: list[dict] = []

    t_wall_start = time.time()
    t_cpu_start = time.perf_counter()

    for i in range(req.ticks):
        state = step(state, env, params)
        if i % sample_every == 0:
            d = state.to_dict()
            d["light_par"] = light_intensity(state.tick)
            samples.append(d)
        if req.loop_interval > 0:
            time.sleep(req.loop_interval)

    cpu_seconds = time.perf_counter() - t_cpu_start
    wall_seconds = time.time() - t_wall_start

    return BatchSimResponse(
        status="success",
        ticks_computed=req.ticks,
        wall_time_seconds=round(wall_seconds, 4),
        cpu_time_seconds=round(cpu_seconds, 6),
        final_state=state.to_dict(),
        sample_points=samples,
    )
