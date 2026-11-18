import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from communication.event_detector import Cooldown, detect_events


def make_payload(value, status="OK", sim_minute=600):
    return {
        "timestamp": "2026-01-01T10:00:00",
        "sim_minute": sim_minute,
        "zones": {
            "Z-01": {"soil_moisture": {"measured_value": value, "status": status}},
        },
    }


def test_normal_moisture_no_event():
    assert detect_events(make_payload(30.0)) == []


def test_low_moisture_one_event():
    events = detect_events(make_payload(15.0))
    assert len(events) == 1
    assert events[0]["reason"] == "LOW_SOIL_MOISTURE"
    assert events[0]["zone_id"] == "Z-01"


def test_missing_packet_is_fault_not_crash():
    events = detect_events(make_payload(None, "MISSING_PACKET"))
    assert len(events) == 1
    assert events[0]["reason"] == "SENSOR_FAULT"


def test_stuck_low_value_is_fault_not_drought():
    events = detect_events(make_payload(10.0, "STUCK_AT_FAULT"))
    assert [e["reason"] for e in events] == ["SENSOR_FAULT"]


def test_empty_payload_no_crash():
    assert detect_events({}) == []


def test_cooldown_blocks_repeat():
    cd = Cooldown(minutes=60)
    assert cd.allow("Z-01", "LOW_SOIL_MOISTURE", 600) is True
    assert cd.allow("Z-01", "LOW_SOIL_MOISTURE", 630) is False
    assert cd.allow("Z-02", "LOW_SOIL_MOISTURE", 630) is True
    assert cd.allow("Z-01", "LOW_SOIL_MOISTURE", 660) is True


def test_cooldown_allows_after_reset():
    cd = Cooldown(minutes=60)
    assert cd.allow("Z-01", "LOW_SOIL_MOISTURE", 600) is True
    assert cd.allow("Z-01", "LOW_SOIL_MOISTURE", 5) is True


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASSED", name)