"""Kiểm thử tạo MQTT client_id duy nhất để tránh xung đột trên Mosquitto."""

import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from communication.mqtt_client import MQTTClient


def test_default_client_ids_are_unique(monkeypatch) -> None:
    monkeypatch.delenv("MQTT_CLIENT_ID", raising=False)
    c1 = MQTTClient()
    c2 = MQTTClient()
    assert c1.client_id.startswith("vfl-gateway-")
    assert c2.client_id.startswith("vfl-gateway-")
    assert c1.client_id != c2.client_id


def test_env_prefix_used_with_unique_suffix(monkeypatch) -> None:
    monkeypatch.setenv("MQTT_CLIENT_ID", "vfl-dashboard")
    c1 = MQTTClient()
    c2 = MQTTClient()
    assert c1.client_id.startswith("vfl-dashboard-")
    assert c2.client_id.startswith("vfl-dashboard-")
    assert c1.client_id != c2.client_id
    assert c1.status_summary()["client_id"] == c1.client_id


def test_explicit_client_id_is_preserved() -> None:
    c = MQTTClient(client_id="vfl-custom-01")
    assert c.client_id == "vfl-custom-01"
