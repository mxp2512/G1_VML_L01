from __future__ import annotations
import json
import os
import time
import uuid
from typing import Callable, Optional, List, Dict, Any

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None


class MQTTClient:
    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        base_topic: str = "farm/vfl-agro-01",
        client_id: Optional[str] = None,
    ) -> None:
        self.host = host or os.getenv("MQTT_BROKER_HOST", "localhost")
        self.port = int(port or os.getenv("MQTT_BROKER_PORT", "1883"))
        self.base_topic = base_topic
        if client_id is not None:
            self.client_id = client_id
        else:
            prefix = (os.getenv("MQTT_CLIENT_ID") or "vfl-gateway").strip()
            self.client_id = f"{prefix}-{uuid.uuid4().hex[:6]}"
        self.connected = False
        self.mode = "LOCAL_BUS_FALLBACK"
        self.messages_published = 0
        self.messages_received = 0
        self.bytes_sent = 0
        self.last_publish_ts: str = "Never"
        self.recent_frames: List[Dict[str, Any]] = []
        self._subscribers: Dict[str, List[Callable[[str, dict], None]]] = {}
        self._client = None

    def connect(self, timeout: float = 1.0) -> bool:
        if mqtt is None:
            self.connected = False
            self.mode = "LOCAL_BUS_FALLBACK"
            return False
        try:
            try:
                client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.client_id)
            except Exception:
                client = mqtt.Client(client_id=self.client_id)
            client.on_message = self._on_paho_message
            client.connect(self.host, self.port, keepalive=15)
            client.loop_start()
            self.connected = True
            self.mode = f"MOSQUITTO_BROKER ({self.host}:{self.port})"
            self._client = client
            return True
        except Exception:
            self.connected = False
            self.mode = "LOCAL_EMULATED_BROKER"
            self._client = None
            return False

    def _on_paho_message(self, _client: Any, _userdata: Any, msg: Any) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception:
            payload = {"raw": str(msg.payload)}
        self.messages_received += 1
        for sub_topic, callbacks in self._subscribers.items():
            if msg.topic == sub_topic or sub_topic.endswith(chr(35)):
                for cb in callbacks:
                    cb(msg.topic, payload)

    def publish(self, topic: str, payload: dict | str, qos: int = 1) -> dict:
        full_topic = topic if topic.startswith("farm/") else f"{self.base_topic}/{topic.lstrip('/')}"
        raw_json = payload if isinstance(payload, str) else json.dumps(payload)
        byte_len = len(raw_json.encode("utf-8"))

        if self.connected and self._client is not None:
            try:
                self._client.publish(full_topic, raw_json, qos=qos)
            except Exception:
                self.connected = False
                self.mode = "LOCAL_EMULATED_BROKER"

        self.messages_published += 1
        self.bytes_sent += byte_len
        self.last_publish_ts = time.strftime("%H:%M:%S")

        frame = {
            "seq": self.messages_published,
            "timestamp": self.last_publish_ts,
            "topic": full_topic,
            "qos": qos,
            "bytes": byte_len,
            "mode": self.mode,
            "payload_preview": raw_json[:180] + ("..." if len(raw_json) > 180 else ""),
        }
        self.recent_frames.append(frame)
        if len(self.recent_frames) > 120:
            self.recent_frames.pop(0)

        decoded = json.loads(raw_json) if isinstance(payload, str) else payload
        for sub_topic, callbacks in self._subscribers.items():
            if full_topic == sub_topic or sub_topic.endswith(chr(35)):
                self.messages_received += 1
                for cb in callbacks:
                    cb(full_topic, decoded)

        return frame

    def subscribe(self, topic: str, callback: Optional[Callable[[str, dict], None]] = None) -> None:
        full_topic = topic if topic.startswith("farm/") else f"{self.base_topic}/{topic.lstrip('/')}"
        if callback is not None:
            self._subscribers.setdefault(full_topic, []).append(callback)
        if self.connected and self._client is not None:
            try:
                self._client.subscribe(full_topic)
            except Exception:
                pass

    def disconnect(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
        self.connected = False

    def status_summary(self) -> dict:
        return {
            "connected_broker": self.connected,
            "mode": self.mode,
            "client_id": self.client_id,
            "host": self.host,
            "port": self.port,
            "messages_published": self.messages_published,
            "messages_received": self.messages_received,
            "bytes_sent": self.bytes_sent,
            "last_publish_ts": self.last_publish_ts,
        }
