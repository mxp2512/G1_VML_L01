"""ScalableStreamWorker: multi-replica consumer group worker with Redis cooldown & batch FaaS calls."""

from __future__ import annotations

import argparse
import os
import time
from typing import Any, Callable, Optional

import requests

from communication.event_detector import LOW_MOISTURE_THRESHOLD, Cooldown, detect_events
from communication.faas_client import build_request_body
from communication.stream_bus import (
    DEFAULT_CONSUMER_GROUP,
    DEFAULT_TELEMETRY_TOPIC,
    KafkaStreamConsumer,
)
from utils.logger import get_logger

log = get_logger("vfl.stream_worker")

IRRIGATE_RECOMMENDATION = "TRIGGER_DRIP_IRRIGATION"
LOW_MOISTURE_REASON = "LOW_SOIL_MOISTURE"


class _ScopedLocalCooldown:
    """Adapter around Cooldown accepting optional farm_id keyword."""

    def __init__(self, minutes: int = 60) -> None:
        self._cd = Cooldown(minutes=minutes)

    def allow(self, zone_id: str, reason: str, sim_minute: int, farm_id: str = "default") -> bool:
        return self._cd.allow(f"{farm_id}:{zone_id}", reason, sim_minute)


class ScalableStreamWorker:
    """Processes telemetry streams individually or in micro-batches across N worker replicas."""

    def __init__(
        self,
        faas_url: str,
        cooldown: Optional[Any] = None,
        mqtt: Any = None,
        repo: Any = None,
        moisture_threshold: float = LOW_MOISTURE_THRESHOLD,
        irrigation_liters: float = 250.0,
        batch_post: Optional[Callable[[str, dict, float], dict]] = None,
        single_post: Optional[Callable[[str, dict, float], dict]] = None,
        timeout_sec: float = 10.0,
    ) -> None:
        self.faas_url = faas_url.rstrip("/")
        self.cooldown = cooldown or _ScopedLocalCooldown(minutes=60)
        self.mqtt = mqtt
        self.repo = repo
        self.moisture_threshold = moisture_threshold
        self.irrigation_liters = irrigation_liters
        self.timeout_sec = timeout_sec
        self._batch_post = batch_post
        self._single_post = single_post
        self._session = requests.Session()
        self.stats = {
            "received": 0,
            "events": 0,
            "suppressed": 0,
            "faas_batches": 0,
            "faas_calls": 0,
            "faas_errors": 0,
            "commands": 0,
            "errors": 0,
        }

    def _post_json(self, url: str, body: dict[str, Any], is_batch: bool) -> dict[str, Any]:
        if is_batch and self._batch_post is not None:
            return self._batch_post(url, body, self.timeout_sec)
        if not is_batch and self._single_post is not None:
            return self._single_post(url, body, self.timeout_sec)
        resp = self._session.post(url, json=body, timeout=self.timeout_sec)
        resp.raise_for_status()
        return resp.json()

    def process_batch(self, payloads: list[dict[str, Any]]) -> dict[str, int]:
        """Detect events across a micro-batch, deduplicate via cooldown, and invoke FaaS."""
        pending: list[tuple[dict[str, Any], dict[str, Any], str]] = []
        for payload in payloads:
            self.stats["received"] += 1
            try:
                farm_id = str(payload.get("farm_id") or "default")
                for ev in detect_events(payload, self.moisture_threshold):
                    self.stats["events"] += 1
                    if ev["reason"] != LOW_MOISTURE_REASON:
                        continue
                    if not self.cooldown.allow(
                        ev["zone_id"], ev["reason"], ev["sim_minute"], farm_id=farm_id
                    ):
                        self.stats["suppressed"] += 1
                        continue
                    body = build_request_body(payload, ev["zone_id"])
                    pending.append((ev, body, farm_id))
            except Exception:
                self.stats["errors"] += 1
                log.exception("Failed detecting events for payload")

        if not pending:
            return dict(self.stats)

        t0 = time.perf_counter()
        if len(pending) > 1:
            url = f"{self.faas_url}/faas/telemetry-batch"
            try:
                out = self._post_json(url, {"events": [p[1] for p in pending]}, is_batch=True)
                rtt = round((time.perf_counter() - t0) * 1000.0, 2)
                self.stats["faas_batches"] += 1
                self.stats["faas_calls"] += len(pending)
                results = out.get("results") or []
                for idx, (ev, _body, farm_id) in enumerate(pending):
                    res = results[idx] if idx < len(results) else {}
                    self._record_and_command(ev, farm_id, res, rtt, ok=True)
            except Exception as exc:
                rtt = round((time.perf_counter() - t0) * 1000.0, 2)
                self.stats["faas_errors"] += len(pending)
                log.warning("Batch FaaS call failed: %s", exc)
                for ev, _body, farm_id in pending:
                    self._record_and_command(ev, farm_id, {}, rtt, ok=False)
        else:
            ev, body, farm_id = pending[0]
            url = f"{self.faas_url}/faas/telemetry-ingest"
            try:
                res = self._post_json(url, body, is_batch=False)
                rtt = round((time.perf_counter() - t0) * 1000.0, 2)
                self.stats["faas_calls"] += 1
                self._record_and_command(ev, farm_id, res, rtt, ok=True)
            except Exception as exc:
                rtt = round((time.perf_counter() - t0) * 1000.0, 2)
                self.stats["faas_errors"] += 1
                log.warning("Single FaaS call failed for %s: %s", ev["zone_id"], exc)
                self._record_and_command(ev, farm_id, {}, rtt, ok=False)

        return dict(self.stats)

    def _record_and_command(
        self,
        ev: dict[str, Any],
        farm_id: str,
        res: dict[str, Any],
        rtt_ms: float,
        ok: bool,
    ) -> None:
        action = str(res.get("recommended_actuator_action", ""))
        if self.repo is not None:
            try:
                self.repo.add_faas_event(
                    {
                        "timestamp": ev["timestamp"],
                        "sim_minute": ev["sim_minute"],
                        "zone_id": ev["zone_id"],
                        "trigger_reason": ev["reason"],
                        "soil_moisture_pct": ev["soil_moisture_pct"],
                        "recommended_action": action,
                        "predicted_next_moisture_pct": res.get("predicted_next_moisture_pct"),
                        "faas_exec_ms": res.get("execution_time_ms", 0.0),
                        "http_rtt_ms": rtt_ms,
                        "success": ok,
                    }
                )
            except Exception:
                log.exception("Failed persisting FaaS event")

        if ok and action == IRRIGATE_RECOMMENDATION:
            params = {"liters": self.irrigation_liters}
            if self.mqtt is not None:
                try:
                    self.mqtt.publish(
                        "actuators/command",
                        {
                            "farm_id": farm_id,
                            "action": "irrigate",
                            "target": ev["zone_id"],
                            "params": params,
                            "source": "scalable-stream-worker",
                        },
                    )
                except Exception:
                    pass
            if self.repo is not None:
                try:
                    self.repo.add_command_log(
                        "irrigate", ev["zone_id"], params, timestamp=ev["timestamp"]
                    )
                except Exception:
                    pass
            self.stats["commands"] += 1

    def close(self) -> None:
        self._session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Scalable VFL Stream Worker (Kafka/MQTT)")
    parser.add_argument("--mode", choices=("kafka", "mqtt"), default="kafka")
    parser.add_argument(
        "--kafka-bootstrap",
        default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "redpanda:9092"),
    )
    parser.add_argument(
        "--kafka-topic",
        default=os.getenv("KAFKA_TELEMETRY_TOPIC", DEFAULT_TELEMETRY_TOPIC),
    )
    parser.add_argument(
        "--group-id",
        default=os.getenv("KAFKA_GROUP_ID", DEFAULT_CONSUMER_GROUP),
    )
    parser.add_argument("--faas-url", default=os.getenv("FAAS_URL", "http://vfl-faas-api:8080"))
    parser.add_argument("--redis-url", default=os.getenv("REDIS_URL", ""))
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--cooldown-sec", type=int, default=60)
    args = parser.parse_args()

    from communication.mqtt_client import MQTTClient
    from storage.redis_coord import RedisCooldown, RedisCoordinator

    redis_coord = RedisCoordinator(args.redis_url) if args.redis_url else None
    cooldown = RedisCooldown(redis_coord=redis_coord, cooldown_sec=args.cooldown_sec)
    mqtt_client = MQTTClient(client_id=os.getenv("MQTT_CLIENT_ID", "vfl-worker"))
    mqtt_client.connect()

    worker = ScalableStreamWorker(
        faas_url=args.faas_url,
        cooldown=cooldown,
        mqtt=mqtt_client,
    )

    log.info(
        "Stream worker starting (mode=%s, group=%s, faas=%s, redis=%s, batch=%d)",
        args.mode,
        args.group_id,
        args.faas_url,
        bool(redis_coord and redis_coord.enabled),
        args.batch_size,
    )

    if args.mode == "kafka":
        consumer = KafkaStreamConsumer(
            bootstrap_servers=args.kafka_bootstrap,
            topic=args.kafka_topic,
            group_id=args.group_id,
        )
        last_log = time.monotonic()
        try:
            while True:
                batch = consumer.poll_batch(max_records=args.batch_size, timeout_ms=500)
                if batch:
                    worker.process_batch(batch)
                if time.monotonic() - last_log >= 5.0:
                    last_log = time.monotonic()
                    log.info("Worker stats: %s", worker.stats)
        except KeyboardInterrupt:
            log.info("Shutting down Kafka worker. Final stats: %s", worker.stats)
        finally:
            consumer.close()
            worker.close()
            mqtt_client.disconnect()
            if redis_coord is not None:
                redis_coord.close()
    else:
        mqtt_client.subscribe("telemetry", lambda _t, p: worker.process_batch([p]))
        try:
            while True:
                time.sleep(5.0)
                log.info("MQTT Worker stats: %s", worker.stats)
        except KeyboardInterrupt:
            log.info("Shutting down MQTT worker. Final stats: %s", worker.stats)
        finally:
            worker.close()
            mqtt_client.disconnect()
            if redis_coord is not None:
                redis_coord.close()


if __name__ == "__main__":
    main()
