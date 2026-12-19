"""High-scale IoT Fleet Simulator publishing concurrent streams to MQTT, Kafka/Redpanda, or HTTP."""

from __future__ import annotations

import argparse
import json
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import requests

from communication.stream_bus import DEFAULT_TELEMETRY_TOPIC, KafkaStreamProducer


def build_fleet_payload(
    farm_id: str,
    sim_minute: int,
    drought: bool = False,
    rng: Optional[random.Random] = None,
    zones: int = 3,
) -> dict[str, Any]:
    """Generate a realistic multi-zone telemetry payload matching EventDetector & FaaS schema."""
    r = rng or random.Random()
    if drought:
        moisture_base = r.uniform(14.0, 21.2)
        air_temp = round(r.uniform(32.5, 38.5), 2)
        rh = round(r.uniform(30.0, 48.0), 2)
        rain = 0.0
    else:
        moisture_base = r.uniform(25.0, 40.0)
        air_temp = round(r.uniform(22.0, 30.0), 2)
        rh = round(r.uniform(58.0, 82.0), 2)
        rain = round(r.choice([0.0, 0.0, 0.0, 1.5]), 2)

    zone_map: dict[str, Any] = {}
    for z_idx in range(1, max(1, zones) + 1):
        zid = f"Z-{z_idx:02d}"
        moist = round(max(6.0, min(55.0, moisture_base + r.uniform(-1.5, 1.5))), 2)
        zone_map[zid] = {
            "soil_moisture": {"measured_value": moist, "status": "OK"},
            "soil_ph": {"measured_value": round(r.uniform(5.8, 6.9), 2), "status": "OK"},
            "soil_ec": {"measured_value": round(r.uniform(0.9, 2.2), 2), "status": "OK"},
        }

    return {
        "farm_id": farm_id,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "sim_minute": int(sim_minute),
        "sampling_interval_minutes": 10,
        "weather_station": {
            "air_temperature": {"measured_value": air_temp, "status": "OK"},
            "relative_humidity": {"measured_value": rh, "status": "OK"},
            "wind_speed": {"measured_value": round(r.uniform(0.8, 3.6), 2), "status": "OK"},
            "solar_par": {"measured_value": round(r.uniform(250.0, 1300.0), 1), "status": "OK"},
            "rainfall": {"measured_value": rain, "status": "OK"},
        },
        "zones": zone_map,
    }


def _to_faas_event(payload: dict[str, Any], zone_id: str = "Z-01") -> dict[str, Any]:
    w = payload["weather_station"]
    z = payload["zones"][zone_id]
    return {
        "zone_id": zone_id,
        "air_temp_c": w["air_temperature"]["measured_value"],
        "humidity_pct": w["relative_humidity"]["measured_value"],
        "wind_speed_ms": w["wind_speed"]["measured_value"],
        "solar_par_umol": w["solar_par"]["measured_value"],
        "rainfall_mm": w["rainfall"]["measured_value"],
        "soil_moisture_pct": z["soil_moisture"]["measured_value"],
        "soil_ph": z["soil_ph"]["measured_value"],
        "soil_ec_ds_m": z["soil_ec"]["measured_value"],
        "irrigation_mm": 0.0,
        "sampling_interval_min": payload["sampling_interval_minutes"],
    }


class FleetPublisher:
    """Concurrent multi-farm telemetry generator for MQTT, Kafka/Redpanda, or HTTP load runs."""

    def __init__(
        self,
        farms: int = 100,
        duration_sec: float = 15.0,
        rate_per_farm_hz: float = 1.0,
        target: str = "http",
        drought_ratio: float = 0.25,
        workers: int = 20,
        mqtt_host: str = "127.0.0.1",
        mqtt_port: int = 1883,
        kafka_bootstrap: str = "127.0.0.1:9092",
        kafka_topic: str = DEFAULT_TELEMETRY_TOPIC,
        faas_url: str = "http://127.0.0.1:8080",
    ) -> None:
        self.farms = max(1, int(farms))
        self.duration_sec = max(1.0, float(duration_sec))
        self.rate_per_farm_hz = max(0.05, float(rate_per_farm_hz))
        self.target = target.lower()
        self.drought_ratio = max(0.0, min(1.0, float(drought_ratio)))
        self.workers = max(1, min(int(workers), self.farms))
        self.mqtt_host = mqtt_host
        self.mqtt_port = int(mqtt_port)
        self.kafka_bootstrap = kafka_bootstrap
        self.kafka_topic = kafka_topic
        self.faas_url = faas_url.rstrip("/")

    def run(self) -> dict[str, Any]:
        stop_at = time.monotonic() + self.duration_sec
        interval = 1.0 / self.rate_per_farm_hz
        lock = threading.Lock()
        sent = 0
        errors = 0
        latencies: list[float] = []
        replicas: dict[str, int] = {}

        shared_kafka: Optional[KafkaStreamProducer] = None
        if self.target == "kafka":
            shared_kafka = KafkaStreamProducer(
                bootstrap_servers=self.kafka_bootstrap,
                topic=self.kafka_topic,
            )

        farm_ids = [f"VFL-SIM-{i:04d}" for i in range(1, self.farms + 1)]
        chunks = [farm_ids[i :: self.workers] for i in range(self.workers)]

        def _worker(assigned_farms: list[str], worker_idx: int) -> None:
            nonlocal sent, errors
            rng = random.Random(1000 + worker_idx)
            sim_min = 360
            session = requests.Session() if self.target == "http" else None
            mqtt_cli = None
            if self.target == "mqtt":
                import paho.mqtt.client as mqtt

                mqtt_cli = mqtt.Client(
                    client_id=f"vfl-fleet-{worker_idx}-{rng.randint(1000, 9999)}",
                    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                )
                mqtt_cli.connect(self.mqtt_host, self.mqtt_port, keepalive=60)
                mqtt_cli.loop_start()

            try:
                while time.monotonic() < stop_at:
                    cycle_start = time.monotonic()
                    for fid in assigned_farms:
                        if time.monotonic() >= stop_at:
                            break
                        drought = rng.random() < self.drought_ratio
                        payload = build_fleet_payload(fid, sim_min, drought=drought, rng=rng)
                        t0 = time.perf_counter()
                        try:
                            if self.target == "http" and session is not None:
                                resp = session.post(
                                    f"{self.faas_url}/faas/telemetry-ingest",
                                    json=_to_faas_event(payload),
                                    timeout=5.0,
                                )
                                resp.raise_for_status()
                                rep = resp.headers.get("X-VFL-Replica", "unknown")
                                with lock:
                                    replicas[rep] = replicas.get(rep, 0) + 1
                            elif self.target == "mqtt" and mqtt_cli is not None:
                                info = mqtt_cli.publish(
                                    f"farm/{fid}/telemetry",
                                    json.dumps(payload),
                                    qos=0,
                                )
                                if info.rc != 0:
                                    raise RuntimeError(f"MQTT publish rc={info.rc}")
                            elif self.target == "kafka" and shared_kafka is not None:
                                shared_kafka.send(fid, payload)
                            else:
                                raise ValueError(f"Unsupported target: {self.target}")
                            lat_ms = (time.perf_counter() - t0) * 1000.0
                            with lock:
                                sent += 1
                                if len(latencies) < 20000:
                                    latencies.append(lat_ms)
                        except Exception:
                            with lock:
                                errors += 1
                    sim_min += 10
                    elapsed = time.monotonic() - cycle_start
                    if elapsed < interval:
                        time.sleep(min(interval - elapsed, max(0.0, stop_at - time.monotonic())))
            finally:
                if session is not None:
                    session.close()
                if mqtt_cli is not None:
                    mqtt_cli.loop_stop()
                    mqtt_cli.disconnect()

        t_start = time.monotonic()
        with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
            futs = [pool.submit(_worker, ch, idx) for idx, ch in enumerate(chunks)]
            for f in as_completed(futs):
                f.result()

        if shared_kafka is not None:
            shared_kafka.close()

        actual_dur = max(0.001, time.monotonic() - t_start)
        latencies.sort()
        avg_lat = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
        p95_lat = (
            round(latencies[int(0.95 * (len(latencies) - 1))], 2) if latencies else 0.0
        )

        return {
            "farms": self.farms,
            "target": self.target,
            "duration_sec": round(actual_dur, 2),
            "messages_sent": sent,
            "errors": errors,
            "error_rate_pct": round((errors / max(1, sent + errors)) * 100.0, 2),
            "throughput_msg_per_sec": round(sent / actual_dur, 2),
            "avg_latency_ms": avg_lat,
            "p95_latency_ms": p95_lat,
            "replica_distribution": replicas,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Virtual Farm Lab Concurrent IoT Fleet Simulator")
    parser.add_argument("--farms", type=int, default=200)
    parser.add_argument("--duration", type=float, default=15.0)
    parser.add_argument("--rate", type=float, default=1.0, help="Messages/sec per farm")
    parser.add_argument("--target", choices=("mqtt", "kafka", "http"), default="mqtt")
    parser.add_argument("--drought-ratio", type=float, default=0.25)
    parser.add_argument("--workers", type=int, default=20)
    parser.add_argument("--mqtt-host", default=os.getenv("MQTT_BROKER_HOST", "127.0.0.1"))
    parser.add_argument("--mqtt-port", type=int, default=int(os.getenv("MQTT_BROKER_PORT", "1883")))
    parser.add_argument(
        "--kafka-bootstrap",
        default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:9092"),
    )
    parser.add_argument(
        "--kafka-topic",
        default=os.getenv("KAFKA_TELEMETRY_TOPIC", DEFAULT_TELEMETRY_TOPIC),
    )
    parser.add_argument("--faas-url", default=os.getenv("FAAS_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--output-json", default="")
    args = parser.parse_args()

    pub = FleetPublisher(
        farms=args.farms,
        duration_sec=args.duration,
        rate_per_farm_hz=args.rate,
        target=args.target,
        drought_ratio=args.drought_ratio,
        workers=args.workers,
        mqtt_host=args.mqtt_host,
        mqtt_port=args.mqtt_port,
        kafka_bootstrap=args.kafka_bootstrap,
        kafka_topic=args.kafka_topic,
        faas_url=args.faas_url,
    )
    report = pub.run()
    text = json.dumps(report, indent=2)
    print(text)
    if args.output_json:
        Path(args.output_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output_json).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
