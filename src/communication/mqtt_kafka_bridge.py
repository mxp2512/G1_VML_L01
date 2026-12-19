"""Bridge forwarding MQTT telemetry streams into Kafka/Redpanda partitioned topics."""

from __future__ import annotations

import argparse
import os
import threading
import time
from typing import Any

from communication.mqtt_client import MQTTClient
from communication.stream_bus import (
    DEFAULT_TELEMETRY_TOPIC,
    KafkaStreamProducer,
    extract_partition_key,
)
from utils.logger import get_logger

log = get_logger("vfl.mqtt_kafka_bridge")


class MQTTKafkaBridge:
    def __init__(
        self,
        mqtt_client: Any,
        producer: KafkaStreamProducer,
        mqtt_topic: str = "farm/+/telemetry",
    ) -> None:
        self.mqtt_client = mqtt_client
        self.producer = producer
        self.mqtt_topic = mqtt_topic
        self._lock = threading.Lock()
        self.forwarded = 0
        self.errors = 0

    def _on_message(self, topic: str, payload: dict[str, Any]) -> None:
        try:
            parts = topic.split("/")
            farm_id = payload.get("farm_id")
            if not farm_id and len(parts) >= 3 and parts[0] == "farm":
                farm_id = parts[1]
            key = str(farm_id) if farm_id else extract_partition_key(payload)
            self.producer.send(key, payload)
            with self._lock:
                self.forwarded += 1
        except Exception as exc:
            with self._lock:
                self.errors += 1
            log.warning("Failed to forward MQTT message on %s: %s", topic, exc)

    def start(self) -> None:
        if hasattr(self.mqtt_client, "subscribe_raw"):
            self.mqtt_client.subscribe_raw(self.mqtt_topic, self._on_message)
        else:
            self.mqtt_client.subscribe(self.mqtt_topic, self._on_message)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"forwarded": self.forwarded, "errors": self.errors}


def main() -> None:
    parser = argparse.ArgumentParser(description="MQTT -> Kafka/Redpanda Telemetry Bridge")
    parser.add_argument(
        "--kafka-bootstrap",
        default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "redpanda:9092"),
    )
    parser.add_argument(
        "--kafka-topic",
        default=os.getenv("KAFKA_TELEMETRY_TOPIC", DEFAULT_TELEMETRY_TOPIC),
    )
    parser.add_argument(
        "--mqtt-topic",
        default=os.getenv("MQTT_BRIDGE_TOPIC", "farm/+/telemetry"),
    )
    args = parser.parse_args()

    producer = KafkaStreamProducer(
        bootstrap_servers=args.kafka_bootstrap,
        topic=args.kafka_topic,
    )
    mqtt_client = MQTTClient(client_id=os.getenv("MQTT_CLIENT_ID", "vfl-bridge"))
    mqtt_client.connect()

    # Subscribe directly on underlying paho client when available for wildcard farm/+/telemetry
    bridge = MQTTKafkaBridge(mqtt_client, producer, mqtt_topic=args.mqtt_topic)
    if getattr(mqtt_client, "_client", None) is not None:
        import json

        def _raw_cb(_client: Any, _userdata: Any, msg: Any) -> None:
            try:
                data = json.loads(msg.payload.decode("utf-8"))
                if isinstance(data, dict):
                    bridge._on_message(msg.topic, data)
            except Exception as exc:
                log.warning("Invalid JSON on %s: %s", msg.topic, exc)

        mqtt_client._client.subscribe(args.mqtt_topic)
        mqtt_client._client.message_callback_add(args.mqtt_topic, _raw_cb)
        # Also subscribe legacy topic 'telemetry'
        mqtt_client.subscribe("telemetry", bridge._on_message)
    else:
        bridge.start()

    log.info(
        "MQTT->Kafka bridge started (mqtt=%s -> kafka=%s topic=%s)",
        args.mqtt_topic,
        args.kafka_bootstrap,
        args.kafka_topic,
    )
    try:
        while True:
            time.sleep(5.0)
            st = bridge.stats()
            producer.flush(timeout=2.0)
            log.info("Bridge stats: forwarded=%d errors=%d", st["forwarded"], st["errors"])
    except KeyboardInterrupt:
        log.info("Stopping bridge. Final stats: %s", bridge.stats())
        producer.close()
        mqtt_client.disconnect()


if __name__ == "__main__":
    main()
