"""Unified HTTP, MQTT Fleet, and Locust benchmark runner for Virtual Farm Lab."""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

SAMPLE_CSV = "\n".join(
    [
        "zone_id,zone_name,row,col,area_m2,elevation_m,soil_type,crop_type,initial_moisture_pct,initial_nitrogen_mg_kg,initial_phosphorus_mg_kg,initial_potassium_mg_kg,initial_ph,initial_ec_ds_m,irrigation_method",
        "Z-01,North Plot A,0,0,250,12.0,loam,Tomato,28,105,40,60,6.4,1.2,drip",
        "Z-02,North Plot B,0,1,250,11.5,sandy_loam,Lettuce,24,95,38,55,6.2,1.1,sprinkler",
        "Z-03,North Plot C,0,2,250,11.0,clay_loam,BellPepper,31,110,45,65,6.5,1.3,drip",
    ]
)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(round((pct / 100.0) * (len(sorted_vals) - 1))))
    return round(sorted_vals[idx], 2)


def run_http_benchmark(
    base_url: str,
    users: int,
    duration_sec: float,
    timeout_sec: float = 5.0,
) -> dict[str, Any]:
    url = base_url.rstrip("/")
    stop_at = time.monotonic() + max(1.0, float(duration_sec))
    lock = threading.Lock()
    ok_count = 0
    err_count = 0
    latencies: list[float] = []
    replicas: dict[str, int] = {}

    def _vu(idx: int) -> None:
        nonlocal ok_count, err_count
        rng = random.Random(2000 + idx)
        session = requests.Session()
        try:
            while time.monotonic() < stop_at:
                roll = rng.random()
                t0 = time.perf_counter()
                try:
                    if roll < 0.65:
                        body = {
                            "zone_id": f"Z-{rng.randint(1, 9):02d}",
                            "air_temp_c": round(rng.uniform(26.0, 36.0), 1),
                            "humidity_pct": round(rng.uniform(35.0, 75.0), 1),
                            "wind_speed_ms": 2.0,
                            "solar_par_umol": 950.0,
                            "soil_moisture_pct": round(rng.uniform(15.0, 34.0), 1),
                            "soil_ph": 6.3,
                            "soil_ec_ds_m": 1.3,
                            "irrigation_mm": 0.0,
                            "rainfall_mm": 0.0,
                            "sampling_interval_min": 10,
                        }
                        resp = session.post(f"{url}/faas/telemetry-ingest", json=body, timeout=timeout_sec)
                    elif roll < 0.85:
                        events = [
                            {
                                "zone_id": f"Z-{z:02d}",
                                "air_temp_c": 32.0,
                                "humidity_pct": 45.0,
                                "wind_speed_ms": 2.2,
                                "solar_par_umol": 1050.0,
                                "soil_moisture_pct": 18.5 if z % 2 == 0 else 29.0,
                                "soil_ph": 6.3,
                                "soil_ec_ds_m": 1.3,
                                "irrigation_mm": 0.0,
                                "rainfall_mm": 0.0,
                                "sampling_interval_min": 10,
                            }
                            for z in range(1, 11)
                        ]
                        resp = session.post(
                            f"{url}/faas/telemetry-batch",
                            json={"events": events},
                            timeout=timeout_sec,
                        )
                    else:
                        resp = session.post(
                            f"{url}/map/validate-csv",
                            json={"csv_text": SAMPLE_CSV},
                            timeout=timeout_sec,
                        )
                    resp.raise_for_status()
                    lat_ms = (time.perf_counter() - t0) * 1000.0
                    rep = resp.headers.get("X-VFL-Replica", "unknown")
                    with lock:
                        ok_count += 1
                        replicas[rep] = replicas.get(rep, 0) + 1
                        if len(latencies) < 50000:
                            latencies.append(lat_ms)
                except Exception:
                    with lock:
                        err_count += 1
        finally:
            session.close()

    t_start = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, users)) as pool:
        futs = [pool.submit(_vu, i) for i in range(max(1, users))]
        for f in as_completed(futs):
            f.result()
    elapsed = max(0.001, time.monotonic() - t_start)

    latencies.sort()
    total = ok_count + err_count
    return {
        "mode": "http",
        "target_url": url,
        "users": users,
        "duration_sec": round(elapsed, 2),
        "requests_ok": ok_count,
        "errors": err_count,
        "error_rate_pct": round((err_count / max(1, total)) * 100.0, 2),
        "rps": round(ok_count / elapsed, 2),
        "p50_ms": _percentile(latencies, 50),
        "p95_ms": _percentile(latencies, 95),
        "p99_ms": _percentile(latencies, 99),
        "replica_distribution": dict(sorted(replicas.items())),
    }


def _to_markdown_table(results: list[dict[str, Any]]) -> str:
    lines = [
        "| Users | Duration (s) | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error % | Replicas |",
        "| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for r in results:
        reps = ", ".join(f"{k}:{v}" for k, v in (r.get("replica_distribution") or {}).items())
        lines.append(
            f"| {r['users']} | {r['duration_sec']} | {r['rps']} | {r['p50_ms']} | {r['p95_ms']} | {r['p99_ms']} | {r['error_rate_pct']}% | `{reps}` |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Virtual Farm Lab Load & Streaming Benchmark Runner")
    parser.add_argument("--mode", choices=("http", "mqtt", "locust"), default="http")
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--users", default="100,300,500", help="Comma-separated VU counts for http mode")
    parser.add_argument("--duration", type=float, default=10.0)
    parser.add_argument("--spawn-rate", type=int, default=25)
    parser.add_argument("--farms", type=int, default=200)
    parser.add_argument("--rate", type=float, default=1.0)
    parser.add_argument("--mqtt-host", default="127.0.0.1")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--output-json", default="")
    parser.add_argument("--output-md", default="")
    args = parser.parse_args()

    if args.mode == "http":
        levels = [int(x.strip()) for x in args.users.split(",") if x.strip()]
        results = [run_http_benchmark(args.url, u, args.duration) for u in levels]
        md = _to_markdown_table(results)
        print(md)
        print(json.dumps(results, indent=2))
        if args.output_json:
            Path(args.output_json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output_json).write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        if args.output_md:
            Path(args.output_md).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output_md).write_text(md, encoding="utf-8")
    elif args.mode == "mqtt":
        from simulation.fleet_publisher import FleetPublisher

        pub = FleetPublisher(
            farms=args.farms,
            duration_sec=args.duration,
            rate_per_farm_hz=args.rate,
            target="mqtt",
            mqtt_host=args.mqtt_host,
            mqtt_port=args.mqtt_port,
        )
        res = pub.run()
        text = json.dumps(res, indent=2)
        print(text)
        if args.output_json:
            Path(args.output_json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output_json).write_text(text + "\n", encoding="utf-8")
    else:
        user_count = int(args.users.split(",")[0].strip())
        csv_prefix = str(Path(args.output_json).with_suffix("")) if args.output_json else "loadtest_report"
        cmd = [
            "locust",
            "-f",
            str(ROOT_DIR / "loadtest" / "locustfile.py"),
            "--host",
            args.url,
            "--headless",
            "-u",
            str(user_count),
            "-r",
            str(args.spawn_rate),
            "-t",
            f"{int(args.duration)}s",
            "--csv",
            csv_prefix,
        ]
        subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
