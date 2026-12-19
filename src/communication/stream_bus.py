from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional

try:
    from kafka import KafkaConsumer, KafkaProducer
except Exception:  # pragma: no cover - optional runtime dependency fallback
    KafkaConsumer = None  # type: ignore[assignment,misc]
    KafkaProducer = None  # type: ignore[assignment,misc]

log = logging.getLogger("vfl.stream_bus")

DEFAULT_TELEMETRY_TOPIC = "vfl.telemetry.raw"
DEFAULT_CONSUMER_GROUP = "vfl-telemetry-workers"


def extract_partition_key(payload: dict[str, Any]) -> str:
    """Choose a stable Kafka partition key so one farm's events stay ordered."""
    key = payload.get("farm_id") or payload.get("zone_id") or "default"
    return str(key)


class KafkaStreamProducer:
    """Producer wrapper for Kafka/Redpanda telemetry buffering keyed by farm_id."""

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str = DEFAULT_TELEMETRY_TOPIC,
        producer_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        if producer_factory is not None:
            self._producer = producer_factory(bootstrap_servers=bootstrap_servers)
        else:
            if KafkaProducer is None:
                raise RuntimeError(
                    "kafka-python-ng is required for KafkaStreamProducer."
                )
            servers = [s.strip() for s in bootstrap_servers.split(",") if s.strip()]
            self._producer = KafkaProducer(
                bootstrap_servers=servers,
                key_serializer=lambda k: str(k).encode("utf-8"),
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                acks="all",
                linger_ms=5,
            )

    def send(
        self,
        farm_id: Optional[str],
        payload: dict[str, Any],
        topic: Optional[str] = None,
    ) -> Any:
        key = str(farm_id) if farm_id else extract_partition_key(payload)
        target_topic = topic or self.topic
        return self._producer.send(target_topic, key=key, value=payload)

    def flush(self, timeout: float = 10.0) -> None:
        self._producer.flush(timeout=timeout)

    def close(self) -> None:
        try:
            self._producer.flush(timeout=5.0)
        except Exception:
            pass
        self._producer.close()


class KafkaStreamConsumer:
    """Consumer group wrapper allowing N worker replicas to share Kafka/Redpanda partitions."""

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str = DEFAULT_TELEMETRY_TOPIC,
        group_id: str = DEFAULT_CONSUMER_GROUP,
        auto_offset_reset: str = "latest",
        consumer_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self.group_id = group_id
        if consumer_factory is not None:
            self._consumer = consumer_factory(
                topic,
                bootstrap_servers=bootstrap_servers,
                group_id=group_id,
            )
        else:
            if KafkaConsumer is None:
                raise RuntimeError(
                    "kafka-python-ng is required for KafkaStreamConsumer."
                )
            servers = [s.strip() for s in bootstrap_servers.split(",") if s.strip()]
            self._consumer = KafkaConsumer(
                topic,
                bootstrap_servers=servers,
                group_id=group_id,
                auto_offset_reset=auto_offset_reset,
                enable_auto_commit=True,
                value_deserializer=lambda b: json.loads(b.decode("utf-8")),
                consumer_timeout_ms=1000,
            )

    def poll_batch(self, max_records: int = 16, timeout_ms: int = 500) -> list[dict[str, Any]]:
        records = self._consumer.poll(timeout_ms=timeout_ms, max_records=max_records)
        batch: list[dict[str, Any]] = []
        for msgs in records.values():
            for msg in msgs:
                if isinstance(msg.value, dict):
                    batch.append(msg.value)
        return batch

    def close(self) -> None:
        self._consumer.close()
