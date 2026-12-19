"""Locust load test for Virtual Farm Lab Cloud-Native scalable endpoints.

Usage:
    locust -f loadtest/locustfile.py --host http://localhost:8080 --headless -u 300 -r 30 -t 30s
"""

from __future__ import annotations

import json
import os
import random
import threading

from locust import HttpUser, between, events, task

_replica_lock = threading.Lock()
_replica_counts: dict[str, int] = {}

SAMPLE_CSV_3X3 = "\n".join(
    [
        "zone_id,zone_name,row,col,area_m2,elevation_m,soil_type,crop_type,initial_moisture_pct,initial_nitrogen_mg_kg,initial_phosphorus_mg_kg,initial_potassium_mg_kg,initial_ph,initial_ec_ds_m,irrigation_method",
        "Z-01,North Plot A,0,0,250,12.0,loam,Tomato,28,105,40,60,6.4,1.2,drip",
        "Z-02,North Plot B,0,1,250,11.5,sandy_loam,Lettuce,24,95,38,55,6.2,1.1,sprinkler",
        "Z-03,North Plot C,0,2,250,11.0,clay_loam,BellPepper,31,110,45,65,6.5,1.3,drip",
    ]
)


def _record_replica(headers: dict) -> None:
    rep = headers.get("X-VFL-Replica") or headers.get("x-vfl-replica") or "unknown"
    with _replica_lock:
        _replica_counts[rep] = _replica_counts.get(rep, 0) + 1


def _make_event(drought: bool) -> dict:
    if drought:
        return {
            "zone_id": f"Z-{random.randint(1, 9):02d}",
            "air_temp_c": round(random.uniform(33.0, 38.0), 1),
            "humidity_pct": round(random.uniform(30.0, 45.0), 1),
            "wind_speed_ms": round(random.uniform(2.0, 4.0), 1),
            "solar_par_umol": round(random.uniform(900.0, 1300.0), 1),
            "soil_moisture_pct": round(random.uniform(14.0, 20.5), 1),
            "soil_ph": 6.3,
            "soil_ec_ds_m": 1.4,
            "irrigation_mm": 0.0,
            "rainfall_mm": 0.0,
            "sampling_interval_min": 10,
        }
    return {
        "zone_id": f"Z-{random.randint(1, 9):02d}",
        "air_temp_c": round(random.uniform(23.0, 29.0), 1),
        "humidity_pct": round(random.uniform(60.0, 78.0), 1),
        "wind_speed_ms": round(random.uniform(0.8, 2.0), 1),
        "solar_par_umol": round(random.uniform(400.0, 850.0), 1),
        "soil_moisture_pct": round(random.uniform(27.0, 38.0), 1),
        "soil_ph": 6.4,
        "soil_ec_ds_m": 1.2,
        "irrigation_mm": 0.0,
        "rainfall_mm": 0.0,
        "sampling_interval_min": 10,
    }


class TelemetryStreamUser(HttpUser):
    weight = 6
    wait_time = between(0.05, 0.25)

    @task(6)
    def ingest_single_event(self) -> None:
        drought = random.random() < 0.3
        with self.client.post(
            "/faas/telemetry-ingest",
            json=_make_event(drought),
            name="POST /faas/telemetry-ingest",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                _record_replica(resp.headers)
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")

    @task(3)
    def ingest_batch_events(self) -> None:
        batch = {"events": [_make_event(random.random() < 0.3) for _ in range(10)]}
        with self.client.post(
            "/faas/telemetry-batch",
            json=batch,
            name="POST /faas/telemetry-batch (10)",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                _record_replica(resp.headers)
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")

    @task(1)
    def health_check(self) -> None:
        with self.client.get("/health", name="GET /health", catch_response=True) as resp:
            if resp.status_code == 200:
                _record_replica(resp.headers)
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")


class DatasetImportUser(HttpUser):
    weight = 2
    wait_time = between(0.2, 0.6)

    @task
    def validate_csv_dataset(self) -> None:
        with self.client.post(
            "/map/validate-csv",
            json={"csv_text": SAMPLE_CSV_3X3},
            name="POST /map/validate-csv",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200 and resp.json().get("status") == "ok":
                _record_replica(resp.headers)
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")


if os.getenv("VFL_TEST_DASHBOARD", "0").strip() == "1":
    DASHBOARD_HOST = os.getenv("VFL_DASHBOARD_URL", "http://localhost:8501").rstrip("/")

    class DashboardUser(HttpUser):
        weight = 2
        wait_time = between(0.5, 1.5)

        @task
        def dashboard_health(self) -> None:
            with self.client.get(
                f"{DASHBOARD_HOST}/_stcore/health",
                name="GET dashboard/_stcore/health",
                catch_response=True,
            ) as resp:
                if resp.status_code == 200:
                    resp.success()
                else:
                    resp.failure(f"HTTP {resp.status_code}")


@events.quitting.add_listener
def _on_quitting(environment, **kwargs) -> None:  # noqa: ANN001, ARG001
    with _replica_lock:
        print("REPLICA_DISTRIBUTION=" + json.dumps(dict(sorted(_replica_counts.items()))))
