import gc
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from communication import MQTTClient
from communication.consumer import TelemetryConsumer
from storage import Repository

TELEMETRY_TOPIC = "telemetry"
COMMAND_TOPIC = "farm/vfl-agro-01/actuators/command"


def payload(moisture, status="OK", minute=600):
    return {
        "timestamp": "2026-01-01T10:00:00",
        "sim_minute": minute,
        "sampling_interval_minutes": 10,
        "weather_station": {
            "air_temperature": {"measured_value": 31.0, "status": "OK"},
        },
        "zones": {
            "Z-01": {"soil_moisture": {"measured_value": moisture, "status": status}},
        },
    }


class FakePost:
    def __init__(self, action="TRIGGER_DRIP_IRRIGATION", fail=False):
        self.action = action
        self.fail = fail
        self.calls = []

    def __call__(self, url, body, timeout):
        self.calls.append(body)
        if self.fail:
            raise OSError("boom")
        return {
            "recommended_actuator_action": self.action,
            "predicted_next_moisture_pct": 16.0,
            "execution_time_ms": 2.5,
        }


def setup(tmp, post):
    repo = Repository(db_path=tmp / "t.db")
    mqtt = MQTTClient()  # không connect -> chạy chế độ bus cục bộ
    applied = []
    consumer = TelemetryConsumer(
        mqtt, repo, faas_url="http://fake", faas_post=post,
        apply_action=lambda a, p, z: applied.append((a, p, z)),
    )
    consumer.start()
    return mqtt, repo, consumer, applied


def test_low_moisture_calls_faas_and_irrigates(tmp):
    post = FakePost()
    mqtt, repo, consumer, applied = setup(tmp, post)
    mqtt.publish(TELEMETRY_TOPIC, payload(15.0))

    assert len(post.calls) == 1
    assert post.calls[0]["soil_moisture_pct"] == 15.0
    rows = repo.get_recent_faas_events()
    assert len(rows) == 1 and rows[0]["success"] == 1
    assert rows[0]["recommended_action"] == "TRIGGER_DRIP_IRRIGATION"
    assert applied == [("irrigate", {"liters": 250.0}, "Z-01")]
    assert repo.get_recent_commands()[0]["action"] == "irrigate"
    assert COMMAND_TOPIC in [f["topic"] for f in mqtt.recent_frames]


def test_normal_moisture_does_not_call_faas(tmp):
    post = FakePost()
    mqtt, repo, consumer, applied = setup(tmp, post)
    mqtt.publish(TELEMETRY_TOPIC, payload(35.0))
    assert post.calls == []
    assert repo.get_recent_faas_events() == []
    assert applied == []


def test_cooldown_prevents_repeat_calls(tmp):
    post = FakePost()
    mqtt, repo, consumer, applied = setup(tmp, post)
    mqtt.publish(TELEMETRY_TOPIC, payload(15.0, minute=600))
    mqtt.publish(TELEMETRY_TOPIC, payload(14.0, minute=610))
    assert len(post.calls) == 1
    assert consumer.stats["suppressed"] == 1


def test_faas_failure_is_recorded_and_does_not_irrigate(tmp):
    post = FakePost(fail=True)
    mqtt, repo, consumer, applied = setup(tmp, post)
    mqtt.publish(TELEMETRY_TOPIC, payload(15.0))
    rows = repo.get_recent_faas_events()
    assert len(rows) == 1 and rows[0]["success"] == 0
    assert applied == []
    assert consumer.stats["faas_errors"] == 1


def test_optimal_hold_does_not_irrigate(tmp):
    post = FakePost(action="OPTIMAL_HOLD")
    mqtt, repo, consumer, applied = setup(tmp, post)
    mqtt.publish(TELEMETRY_TOPIC, payload(15.0))
    assert len(repo.get_recent_faas_events()) == 1
    assert applied == []


def test_sensor_fault_does_not_call_faas(tmp):
    post = FakePost()
    mqtt, repo, consumer, applied = setup(tmp, post)
    mqtt.publish(TELEMETRY_TOPIC, payload(None, status="MISSING_PACKET"))
    assert post.calls == []
    assert consumer.stats["events"] == 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
                fn(Path(d))
                gc.collect()
            print("PASSED", name)