from __future__ import annotations

import os
import random
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from communication.stream_bus import KafkaStreamProducer, extract_partition_key
from communication.stream_worker import ScalableStreamWorker
from simulation.fleet_publisher import build_fleet_payload
from storage import (
    DEFAULT_RETENTION_DAYS,
    FarmManager,
    RedisCoordinator,
    RedisCooldown,
    redact_database_url,
)


def test_stateless_api_cloud_native_endpoints(monkeypatch) -> None:
    monkeypatch.setenv("VFL_ENABLE_MQTT", "0")
    import api.server as api_server

    client = TestClient(api_server.app)

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert "X-VFL-Replica" in r_health.headers
    body_h = r_health.json()
    assert body_h["status"] == "ok"
    assert body_h["replica_id"]
    assert body_h["requests_served"] >= 1
    assert body_h["db_backend"] in ("sqlite", "postgresql")

    r_ready = client.get("/ready")
    assert r_ready.status_code == 200
    assert r_ready.json()["status"] == "ready"

    single = {
        "zone_id": "Z-01",
        "air_temp_c": 34.5,
        "humidity_pct": 38.0,
        "wind_speed_ms": 2.4,
        "solar_par_umol": 1100.0,
        "soil_moisture_pct": 18.2,
        "soil_ph": 6.3,
        "soil_ec_ds_m": 1.3,
        "irrigation_mm": 0.0,
        "rainfall_mm": 0.0,
        "sampling_interval_min": 10,
    }
    r_ing = client.post("/faas/telemetry-ingest", json=single)
    assert r_ing.status_code == 200
    assert r_ing.headers["X-VFL-Replica"] == r_ing.json()["replica_id"]
    assert r_ing.json()["recommended_actuator_action"] == "TRIGGER_DRIP_IRRIGATION"

    batch_events = [dict(single, zone_id=f"Z-{(i % 9) + 1:02d}") for i in range(50)]
    r_batch = client.post("/faas/telemetry-batch", json={"events": batch_events})
    assert r_batch.status_code == 200
    b_json = r_batch.json()
    assert b_json["processed"] == 50
    assert b_json["triggered"] == 50
    assert len(b_json["results"]) == 50

    csv_text = (
        "zone_id,zone_name,row,col,area_m2,elevation_m,soil_type,crop_type,"
        "initial_moisture_pct,initial_nitrogen_mg_kg,initial_phosphorus_mg_kg,"
        "initial_potassium_mg_kg,initial_ph,initial_ec_ds_m,irrigation_method\n"
        "Z-01,Test Plot,0,0,250,12.0,loam,Tomato,28,105,40,60,6.4,1.2,drip\n"
    )
    r_csv = client.post("/map/validate-csv", json={"csv_text": csv_text})
    assert r_csv.status_code == 200
    assert r_csv.json()["status"] == "ok"
    assert r_csv.json()["zones_loaded"] == 1

    r_met = client.get("/metrics")
    assert r_met.status_code == 200
    assert r_met.json()["batch_events_total"] >= 50

    r_prom = client.get("/metrics/prometheus")
    assert r_prom.status_code == 200
    assert "vfl_requests_total" in r_prom.text
    assert "vfl_batch_events_total" in r_prom.text


def test_redact_database_url_masks_password() -> None:
    masked = redact_database_url("postgresql://vfl:super_secret_pw@pg.internal:5432/vfl")
    assert "super_secret_pw" not in masked
    assert "vfl:***@pg.internal:5432/vfl" in masked


def test_fleet_payload_and_kafka_partition_key() -> None:
    rng = random.Random(7)
    dry = build_fleet_payload("VFL-SIM-0001", sim_minute=360, drought=True, rng=rng)
    assert dry["farm_id"] == "VFL-SIM-0001"
    assert len(dry["zones"]) == 3
    assert all(z["soil_moisture"]["measured_value"] < 23.0 for z in dry["zones"].values())
    assert extract_partition_key(dry) == "VFL-SIM-0001"

    sent: list[tuple[str, str, dict]] = []

    class _FakeProducer:
        def send(self, topic: str, key: str, value: dict) -> None:
            sent.append((topic, key, value))

        def flush(self, timeout: float = 10.0) -> None:  # noqa: ARG002
            return None

        def close(self) -> None:
            return None

    producer = KafkaStreamProducer(
        bootstrap_servers="fake:9092",
        topic="vfl.telemetry.raw",
        producer_factory=lambda **_kw: _FakeProducer(),
    )
    producer.send("VFL-SIM-0001", dry)
    producer.close()
    assert len(sent) == 1
    assert sent[0][0] == "vfl.telemetry.raw"
    assert sent[0][1] == "VFL-SIM-0001"


def test_scalable_stream_worker_batching_and_cooldown() -> None:
    batch_calls: list[dict] = []
    commands_sent: list[tuple[str, dict]] = []

    class _FakeMQTT:
        def publish(self, topic: str, payload: dict) -> None:
            commands_sent.append((topic, payload))

    def _fake_batch_post(_url: str, body: dict, _timeout: float) -> dict:
        batch_calls.append(body)
        return {
            "results": [
                {
                    "recommended_actuator_action": "TRIGGER_DRIP_IRRIGATION",
                    "predicted_next_moisture_pct": 19.0,
                    "execution_time_ms": 0.1,
                }
                for _ in body["events"]
            ]
        }

    worker = ScalableStreamWorker(
        faas_url="http://fake-api:8080",
        cooldown=RedisCooldown(redis_coord=None, minutes=60),
        mqtt=_FakeMQTT(),
        batch_post=_fake_batch_post,
    )

    p1 = build_fleet_payload("VFL-A", sim_minute=100, drought=True, rng=random.Random(1), zones=1)
    p2 = build_fleet_payload("VFL-B", sim_minute=100, drought=True, rng=random.Random(2), zones=1)
    # Duplicate event for VFL-A within cooldown window must be suppressed
    p1_dup = build_fleet_payload("VFL-A", sim_minute=110, drought=True, rng=random.Random(3), zones=1)

    stats = worker.process_batch([p1, p2, p1_dup])
    assert stats["received"] == 3
    assert stats["events"] == 3
    assert stats["suppressed"] == 1
    assert stats["faas_batches"] == 1
    assert stats["faas_calls"] == 2
    assert stats["commands"] == 2
    assert len(batch_calls) == 1
    assert len(commands_sent) == 2
    worker.close()


def test_postgres_redis_multi_replica_integration(tmp_path: Path) -> None:
    db_url = os.getenv("DATABASE_URL", "").strip()
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not db_url or not redis_url:
        pytest.skip("Set DATABASE_URL and REDIS_URL to run live PostgreSQL + Redis integration test.")

    mgr1 = FarmManager(tmp_path / "r1", enable_mqtt=False, database_url=db_url, redis_url=redis_url)
    mgr2 = FarmManager(tmp_path / "r2", enable_mqtt=False, database_url=db_url, redis_url=redis_url)
    assert mgr1.backend_mode == "postgresql"
    assert mgr2.backend_mode == "postgresql"
    assert mgr1.redis_enabled is True
    assert mgr2.redis_enabled is True

    suffix = uuid.uuid4().hex[:6]
    admin_name = f"pg_adm_{suffix}"
    op_name = f"pg_op_{suffix}"
    view_name = f"pg_view_{suffix}"
    fid = ""

    try:
        admin = mgr1.register_user(admin_name, "pass1234")
        op = mgr2.register_user(op_name, "pass1234")
        viewer = mgr1.register_user(view_name, "pass1234")

        with pytest.raises(ValueError):
            mgr2.register_user(admin_name.upper(), "otherpass")
        assert mgr2.authenticate_user(admin_name.upper(), "pass1234") is not None

        created = mgr1.create_farm_for_user(admin["id"], f"PG Scale Farm {suffix}")
        fid = created["farm_id"]
        v0 = created["version"]

        # Permission granted on replica 1 is immediately honored on replica 2
        mgr1.grant_permission(fid, admin["id"], op_name, "operator", ["Z-01"])
        mgr1.grant_permission(fid, admin["id"], view_name, "viewer", ["Z-01"])

        with pytest.raises(PermissionError):
            mgr2.execute_action(viewer["id"], fid, "irrigate", {"liters": 200.0}, "Z-01")
        with pytest.raises(PermissionError):
            mgr2.execute_action(op["id"], fid, "irrigate", {"liters": 200.0}, "Z-02")

        # Prime sync cache on replica 2
        s0 = mgr2.check_sync_status(op["id"], fid, v0, "operator", ["Z-01"])
        assert s0["needs_reload"] is False

        # Cross-replica concurrent mutations serialized via Redis distributed lock
        errors: list[Exception] = []

        def _mutate(mgr: FarmManager, uid: int, zid: str, n: int) -> None:
            try:
                for _ in range(n):
                    mgr.execute_action(uid, fid, "set_shade", {"shade_pct": 60.0}, zid)
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=_mutate, args=(mgr1, admin["id"], "Z-02", 4))
        t2 = threading.Thread(target=_mutate, args=(mgr2, op["id"], "Z-01", 4))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert not errors

        s_after = mgr2.check_sync_status(admin["id"], fid, v0, "admin", ["*"])
        assert s_after["needs_reload"] is True
        assert s_after["version"] == v0 + 8

        # Distributed Redis cooldown deduplicates across two separate workers
        coord1 = RedisCoordinator(redis_url)
        coord2 = RedisCoordinator(redis_url)
        cd1 = RedisCooldown(redis_coord=coord1, cooldown_sec=30)
        cd2 = RedisCooldown(redis_coord=coord2, cooldown_sec=30)
        assert cd1.allow("Z-01", "LOW_SOIL_MOISTURE", 100, farm_id=fid) is True
        assert cd2.allow("Z-01", "LOW_SOIL_MOISTURE", 100, farm_id=fid) is False
        coord1.close()
        coord2.close()

        # 30-day rolling retention cleanup scoped cleanly to fid
        farm_db = mgr1.get_farm_db(fid)
        now_utc = datetime.now(timezone.utc)
        farm_db.insert_demo_expired_logs(["Z-01"], days_old=35, count=10, now_utc=now_utc)
        pruned = farm_db.prune_expired_logs(retention_days=DEFAULT_RETENTION_DAYS, now_utc=now_utc)
        assert pruned["total_deleted"] == 40
        stats = mgr2.get_farm_db_stats(fid, admin["id"])
        assert stats["backend"] == "postgresql"
        assert "***" in stats["db_path"]

        # Revoke permission invalidates Redis cache across replicas
        assert mgr1.revoke_permission(fid, admin["id"], op_name) is True
        with pytest.raises(PermissionError):
            mgr2.check_sync_status(op["id"], fid, s_after["version"], "operator", ["Z-01"])

        # Delete farm cascades across all PostgreSQL tables and invalidates Redis cache
        mgr1.delete_farm(fid, admin["id"])
        with pytest.raises(LookupError):
            mgr2.check_sync_status(admin["id"], fid, s_after["version"], "admin", ["*"])
        fid = ""
    finally:
        if fid:
            try:
                mgr1.delete_farm(fid, admin["id"])
            except Exception:
                pass
        mgr1.close()
        mgr2.close()
