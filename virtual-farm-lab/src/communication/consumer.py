"""TelemetryConsumer: nhận telemetry, phát hiện sự kiện, gọi FaaS, lưu DB, ra lệnh tưới."""

from __future__ import annotations

import logging
from typing import Any, Callable

from .event_detector import LOW_MOISTURE_THRESHOLD, Cooldown, detect_events
from .faas_client import build_request_body, call_faas

log = logging.getLogger("vfl.consumer")

IRRIGATE_RECOMMENDATION = "TRIGGER_DRIP_IRRIGATION"
LOW_MOISTURE_REASON = "LOW_SOIL_MOISTURE"


class TelemetryConsumer:
    def __init__(
        self,
        mqtt: Any,
        repo: Any,
        faas_url: str | None = None,
        cooldown_min: int = 60,
        moisture_threshold: float = LOW_MOISTURE_THRESHOLD,
        irrigation_liters: float = 250.0,
        auto_irrigate: bool = True,
        apply_action: Callable[[str, dict, str], Any] | None = None,
        faas_post: Callable[[str, dict, float], dict] | None = None,
    ) -> None:
        self.mqtt = mqtt
        self.repo = repo
        self.faas_url = faas_url
        self.moisture_threshold = moisture_threshold
        self.irrigation_liters = irrigation_liters
        self.auto_irrigate = auto_irrigate
        self.apply_action = apply_action
        self.faas_post = faas_post
        self.cooldown = Cooldown(cooldown_min)
        self.stats = {
            "received": 0, "events": 0, "suppressed": 0,
            "faas_calls": 0, "faas_errors": 0, "commands": 0, "errors": 0,
        }

    def start(self) -> None:
        """Đăng ký nghe topic telemetry (chỉ topic này, không nghe actuators/command)."""
        self.mqtt.subscribe("telemetry", self.on_telemetry)

    def on_telemetry(self, topic: str, payload: dict) -> None:
        self.stats["received"] += 1
        try:
            self._process(payload)
        except Exception:  # consumer không được làm sập vòng mô phỏng
            self.stats["errors"] += 1
            log.exception("Consumer failed on telemetry payload")

    def _process(self, payload: dict) -> None:
        for ev in detect_events(payload, self.moisture_threshold):
            self.stats["events"] += 1
            zone, reason, minute = ev["zone_id"], ev["reason"], ev["sim_minute"]

            if reason != LOW_MOISTURE_REASON:
                log.warning("Zone %s: %s (%s)", zone, reason, ev["sensor_status"])
                continue

            if not self.cooldown.allow(zone, reason, minute):
                self.stats["suppressed"] += 1
                continue

            self._call_faas_and_record(payload, ev)

    def _call_faas_and_record(self, payload: dict, ev: dict) -> None:
        zone = ev["zone_id"]
        body = build_request_body(payload, zone)
        out = call_faas(body, base_url=self.faas_url, post=self.faas_post)
        self.stats["faas_calls"] += 1

        result = out.get("result") or {}
        action = result.get("recommended_actuator_action", "")
        self.repo.add_faas_event({
            "timestamp": ev["timestamp"],
            "sim_minute": ev["sim_minute"],
            "zone_id": zone,
            "trigger_reason": ev["reason"],
            "soil_moisture_pct": ev["soil_moisture_pct"],
            "recommended_action": action,
            "predicted_next_moisture_pct": result.get("predicted_next_moisture_pct"),
            "faas_exec_ms": result.get("execution_time_ms", 0.0),
            "http_rtt_ms": out["http_rtt_ms"],
            "success": out["ok"],
        })

        if not out["ok"]:
            self.stats["faas_errors"] += 1
            log.warning("FaaS call failed for %s: %s", zone, out.get("error"))
            return

        if self.auto_irrigate and action == IRRIGATE_RECOMMENDATION:
            self._irrigate(zone, ev["timestamp"])

    def _irrigate(self, zone: str, timestamp: str) -> None:
        params = {"liters": self.irrigation_liters}
        if self.apply_action is not None:
            self.apply_action("irrigate", params, zone)
        self.mqtt.publish(
            "actuators/command",
            {"action": "irrigate", "target": zone, "params": params, "source": "faas-consumer"},
        )
        self.repo.add_command_log("irrigate", zone, params, timestamp=timestamp)
        self.stats["commands"] += 1


def main() -> None:
    """Chạy Consumer độc lập (dành cho Docker/K8s container riêng lắng nghe Mosquitto)."""
    import argparse
    import os
    import time
    from pathlib import Path

    from communication.mqtt_client import MQTTClient
    from storage.repository import Repository
    from utils.logger import get_logger

    parser = argparse.ArgumentParser(description="Standalone VFL Telemetry Consumer & FaaS Trigger")
    parser.add_argument("--faas-url", default=os.getenv("FAAS_URL", "http://localhost:8000"))
    parser.add_argument("--db", default="data/virtual_farm_lab.db")
    parser.add_argument("--cooldown-min", type=int, default=60)
    args = parser.parse_args()

    logger = get_logger("vfl.consumer")
    repo = Repository(db_path=Path(args.db))
    mqtt_client = MQTTClient(client_id="vfl-consumer-worker-01")
    mqtt_client.connect()

    consumer = TelemetryConsumer(
        mqtt_client,
        repo,
        faas_url=args.faas_url,
        cooldown_min=args.cooldown_min,
    )
    consumer.start()
    logger.info("Standalone TelemetryConsumer listening (broker=%s, faas=%s)", mqtt_client.mode, args.faas_url)

    try:
        while True:
            time.sleep(2.0)
    except KeyboardInterrupt:
        logger.info("Shutting down consumer. Final stats: %s", consumer.stats)
        mqtt_client.disconnect()


if __name__ == "__main__":
    main()