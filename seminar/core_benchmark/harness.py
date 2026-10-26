"""
harness.py — Benchmark Runner

Measures:
  1. Cold‑start latency     (time from process boot to first response)
  2. Warm request latency   (steady‑state P50/P95/P99)
  3. Burst traffic pattern   (rapid‑fire requests → FaaS scaling)
  4. Sustained load pattern  (continuous → IaaS advantage)
  5. Resource sampling       (CPU%, RSS via /proc or psutil)

Works against both Task A and Task B FastAPI services running locally
via uvicorn.  Output: JSON lines file consumed by visualize.py.
"""

from __future__ import annotations

import json
import math
import os
import signal
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

import requests

# ══════════════════════════════════════════════════════════════════
# Configuration
# ══════════════════════════════════════════════════════════════════

TASK_A_PORT = 8501
TASK_B_PORT = 8502
TASK_A_URL = f"http://127.0.0.1:{TASK_A_PORT}"
TASK_B_URL = f"http://127.0.0.1:{TASK_B_PORT}"

OUTPUT_DIR = Path(__file__).parent / "results"


@dataclass
class BenchmarkConfig:
    # Cold start
    cold_start_trials: int = 5

    # Warm latency
    warm_up_requests: int = 10
    warm_measure_requests: int = 100

    # Burst traffic (Task A)
    burst_requests: int = 50
    burst_concurrency: int = 1  # sequential for simplicity; extend with threads

    # Sustained load (Task B)
    sustained_duration_seconds: float = 30.0
    sustained_poll_interval: float = 1.0

    # Task A payload
    task_a_payload: dict = field(default_factory=lambda: {
        "soil_moisture": 30.0,
        "soil_temperature": 25.0,
        "water_liters": 5.0,
        "rainfall_mm": 0.0,
        "humidity": 60.0,
        "wind_speed": 1.0,
        "nitrogen": 80.0,
        "phosphorus": 40.0,
        "potassium": 60.0,
        "tick": 0,
        "compute_intensity": 250_000,
    })

    # General
    request_timeout: float = 30.0


# ══════════════════════════════════════════════════════════════════
# Result data structures
# ══════════════════════════════════════════════════════════════════

@dataclass
class LatencyStats:
    count: int
    min_ms: float
    max_ms: float
    mean_ms: float
    median_ms: float
    p95_ms: float
    p99_ms: float
    stddev_ms: float


def _compute_latency_stats(latencies_ms: list[float]) -> LatencyStats:
    n = len(latencies_ms)
    if n == 0:
        return LatencyStats(0, 0, 0, 0, 0, 0, 0, 0)
    s = sorted(latencies_ms)
    return LatencyStats(
        count=n,
        min_ms=round(s[0], 3),
        max_ms=round(s[-1], 3),
        mean_ms=round(statistics.mean(s), 3),
        median_ms=round(statistics.median(s), 3),
        p95_ms=round(s[int(n * 0.95)], 3) if n > 1 else round(s[0], 3),
        p99_ms=round(s[int(n * 0.99)], 3) if n > 1 else round(s[0], 3),
        stddev_ms=round(statistics.stdev(s), 3) if n > 1 else 0.0,
    )


# ══════════════════════════════════════════════════════════════════
# Server lifecycle helpers
# ══════════════════════════════════════════════════════════════════

def _start_server(module: str, port: int) -> subprocess.Popen:
    """Launch a uvicorn process and return the Popen handle."""
    cmd = [
        sys.executable, "-m", "uvicorn",
        f"core_benchmark.{module}:app",
        "--host", "127.0.0.1",
        "--port", str(port),
        "--log-level", "warning",
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(Path(__file__).resolve().parent.parent),
    )
    return proc


def _wait_for_server(base_url: str, timeout: float = 30.0) -> float:
    """
    Poll /health until it responds.  Returns cold‑start latency in ms.
    """
    t0 = time.perf_counter()
    deadline = t0 + timeout
    while time.perf_counter() < deadline:
        try:
            r = requests.get(f"{base_url}/health", timeout=2.0)
            if r.status_code == 200:
                return (time.perf_counter() - t0) * 1000.0
        except requests.ConnectionError:
            pass
        time.sleep(0.05)
    raise TimeoutError(f"Server at {base_url} did not start within {timeout}s")


def _stop_server(proc: subprocess.Popen):
    """Gracefully terminate the uvicorn process."""
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


# ══════════════════════════════════════════════════════════════════
# Benchmark routines
# ══════════════════════════════════════════════════════════════════

def measure_cold_start(module: str, port: int, trials: int = 5) -> list[float]:
    """
    Kill → restart → measure time‑to‑first‑response.
    Repeat *trials* times.  Returns list of cold‑start latencies (ms).
    """
    base_url = f"http://127.0.0.1:{port}"
    latencies: list[float] = []

    for trial in range(trials):
        proc = _start_server(module, port)
        try:
            cs_ms = _wait_for_server(base_url, timeout=30.0)
            latencies.append(round(cs_ms, 3))
            print(f"  Cold start trial {trial + 1}/{trials}: {cs_ms:.1f} ms")
        finally:
            _stop_server(proc)
            time.sleep(0.5)  # let the port release

    return latencies


def measure_warm_latency(
    base_url: str,
    endpoint: str,
    payload: dict,
    method: str = "POST",
    warm_up: int = 10,
    measure: int = 100,
    timeout: float = 30.0,
) -> list[float]:
    """
    Send *warm_up* requests (discarded), then *measure* requests.
    Returns list of response latencies in ms.
    """
    def _send():
        t0 = time.perf_counter()
        if method == "POST":
            r = requests.post(f"{base_url}{endpoint}", json=payload, timeout=timeout)
        else:
            r = requests.get(f"{base_url}{endpoint}", timeout=timeout)
        elapsed = (time.perf_counter() - t0) * 1000.0
        r.raise_for_status()
        return elapsed

    # Warm up
    for _ in range(warm_up):
        _send()

    # Measure
    latencies: list[float] = []
    for i in range(measure):
        lat = _send()
        latencies.append(round(lat, 3))
        if (i + 1) % 25 == 0:
            print(f"    Request {i + 1}/{measure}: {lat:.1f} ms")

    return latencies


def measure_burst(
    base_url: str,
    endpoint: str,
    payload: dict,
    burst_count: int = 50,
    timeout: float = 30.0,
) -> list[float]:
    """
    Fire *burst_count* requests as fast as possible (sequential).
    Simulates bursty FaaS traffic.
    """
    latencies: list[float] = []
    for i in range(burst_count):
        t0 = time.perf_counter()
        r = requests.post(f"{base_url}{endpoint}", json=payload, timeout=timeout)
        elapsed = (time.perf_counter() - t0) * 1000.0
        r.raise_for_status()
        latencies.append(round(elapsed, 3))
    return latencies


def measure_sustained(
    base_url: str,
    duration_seconds: float = 30.0,
    poll_interval: float = 1.0,
) -> list[dict]:
    """
    Poll /status every *poll_interval* seconds for *duration_seconds*.
    Records tick count and resource metrics over time.
    """
    records: list[dict] = []
    t0 = time.time()
    while time.time() - t0 < duration_seconds:
        try:
            r = requests.get(f"{base_url}/status", timeout=5.0)
            data = r.json()
            data["wall_clock"] = round(time.time() - t0, 3)
            records.append(data)
        except Exception as e:
            records.append({"error": str(e), "wall_clock": round(time.time() - t0, 3)})
        time.sleep(poll_interval)
    return records


# ══════════════════════════════════════════════════════════════════
# Full benchmark orchestrator
# ══════════════════════════════════════════════════════════════════

def run_full_benchmark(config: BenchmarkConfig | None = None) -> dict:
    """
    Execute the complete benchmark suite:
      1. Task A cold‑start
      2. Task A warm latency
      3. Task A burst traffic
      4. Task B cold‑start
      5. Task B sustained load
      6. Task B batch simulation timing
    Returns a dict with all results.
    """
    cfg = config or BenchmarkConfig()
    results: dict = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S")}

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # ── TASK A ─────────────────────────────────────────────────
    print("\n" + "═" * 60)
    print("  TASK A — Short‑Lived Event Worker")
    print("═" * 60)

    print("\n[1/6] Cold‑start measurement …")
    cs_a = measure_cold_start("task_a_event", TASK_A_PORT, cfg.cold_start_trials)
    results["task_a_cold_start_ms"] = cs_a
    results["task_a_cold_start_stats"] = asdict(_compute_latency_stats(cs_a))

    # Start server for warm / burst tests
    proc_a = _start_server("task_a_event", TASK_A_PORT)
    try:
        _wait_for_server(TASK_A_URL)

        print("\n[2/6] Warm latency (/irrigate-event) …")
        warm_a = measure_warm_latency(
            TASK_A_URL, "/irrigate-event", cfg.task_a_payload,
            warm_up=cfg.warm_up_requests, measure=cfg.warm_measure_requests,
        )
        results["task_a_warm_latency_ms"] = warm_a
        results["task_a_warm_stats"] = asdict(_compute_latency_stats(warm_a))

        print("\n[3/6] Burst traffic …")
        burst_a = measure_burst(
            TASK_A_URL, "/irrigate-event", cfg.task_a_payload,
            burst_count=cfg.burst_requests,
        )
        results["task_a_burst_latency_ms"] = burst_a
        results["task_a_burst_stats"] = asdict(_compute_latency_stats(burst_a))

        # Quick drought‑alert latency
        print("\n  → Bonus: drought-alert latency …")
        drought_latencies = measure_warm_latency(
            TASK_A_URL, "/drought-alert",
            {"soil_moisture": 10.0, "threshold": 15.0, "tick": 100},
            warm_up=5, measure=50,
        )
        results["task_a_drought_alert_stats"] = asdict(_compute_latency_stats(drought_latencies))

    finally:
        _stop_server(proc_a)

    # ── TASK B ─────────────────────────────────────────────────
    print("\n" + "═" * 60)
    print("  TASK B — Long‑Running Simulation")
    print("═" * 60)

    print("\n[4/6] Cold‑start measurement …")
    cs_b = measure_cold_start("task_b_sim", TASK_B_PORT, cfg.cold_start_trials)
    results["task_b_cold_start_ms"] = cs_b
    results["task_b_cold_start_stats"] = asdict(_compute_latency_stats(cs_b))

    # Start server for sustained test
    proc_b = _start_server("task_b_sim", TASK_B_PORT)
    try:
        _wait_for_server(TASK_B_URL)

        # Start simulation
        print("\n[5/6] Sustained load (background simulation) …")
        requests.post(f"{TASK_B_URL}/control",
                      json={"action": "start", "loop_interval": 0.5},
                      timeout=5.0)

        sustained = measure_sustained(
            TASK_B_URL,
            duration_seconds=cfg.sustained_duration_seconds,
            poll_interval=cfg.sustained_poll_interval,
        )
        results["task_b_sustained_records"] = sustained

        # Stop simulation
        requests.post(f"{TASK_B_URL}/control",
                      json={"action": "stop"},
                      timeout=5.0)

        # Batch simulation timing
        print("\n[6/6] Batch simulation (1440 ticks = 1 simulated day) …")
        t0 = time.perf_counter()
        r = requests.post(f"{TASK_B_URL}/batch-simulate",
                          json={"ticks": 1440, "loop_interval": 0.0},
                          timeout=120.0)
        batch_wall_ms = (time.perf_counter() - t0) * 1000.0
        batch_data = r.json()
        results["task_b_batch"] = {
            "wall_time_ms": round(batch_wall_ms, 3),
            "server_wall_time_s": batch_data.get("wall_time_seconds"),
            "server_cpu_time_s": batch_data.get("cpu_time_seconds"),
            "ticks": batch_data.get("ticks_computed"),
            "final_state": batch_data.get("final_state"),
        }

    finally:
        _stop_server(proc_b)

    # ── Save results ───────────────────────────────────────────
    out_file = OUTPUT_DIR / f"benchmark_{time.strftime('%Y%m%d_%H%M%S')}.json"
    with open(out_file, "w") as f:
        json.dump(results, f, indent=2, default=str)
    print(f"\n✅ Results saved to {out_file}")

    # Also save a "latest" symlink/copy
    latest = OUTPUT_DIR / "latest.json"
    with open(latest, "w") as f:
        json.dump(results, f, indent=2, default=str)

    return results


# ══════════════════════════════════════════════════════════════════
# CLI entry point
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    run_full_benchmark()
