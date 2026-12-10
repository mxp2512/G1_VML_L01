import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from communication.faas_client import build_request_body, call_faas

PAYLOAD = {
    "sim_minute": 600,
    "sampling_interval_minutes": 10,
    "weather_station": {
        "air_temperature": {"measured_value": 31.5, "status": "OK"},
        "relative_humidity": {"measured_value": 40.0, "status": "OK"},
        "wind_speed": {"measured_value": 2.0, "status": "OK"},
        "solar_par": {"measured_value": 1000.0, "status": "OK"},
        "rainfall": {"measured_value": 0.0, "status": "OK"},
    },
    "zones": {
        "Z-01": {
            "soil_moisture": {"measured_value": 15.0, "status": "OK"},
            "soil_ph": {"measured_value": 6.5, "status": "OK"},
            "soil_ec": {"measured_value": 1.1, "status": "OK"},
        }
    },
}


def test_build_body_maps_names():
    body = build_request_body(PAYLOAD, "Z-01")
    assert body["zone_id"] == "Z-01"
    assert body["air_temp_c"] == 31.5
    assert body["humidity_pct"] == 40.0
    assert body["soil_moisture_pct"] == 15.0
    assert body["soil_ec_ds_m"] == 1.1
    assert body["sampling_interval_min"] == 10


def test_build_body_handles_none_value():
    payload = {"zones": {"Z-01": {"soil_moisture": {"measured_value": None}}}}
    body = build_request_body(payload, "Z-01")
    assert isinstance(body["air_temp_c"], float)
    assert isinstance(body["soil_moisture_pct"], float)


def test_build_body_handles_empty_payload():
    body = build_request_body({}, "Z-09")
    assert body["zone_id"] == "Z-09"


def test_call_faas_success_with_fake_post():
    captured = {}

    def fake_post(url, body, timeout):
        captured["url"] = url
        captured["body"] = body
        return {"recommended_actuator_action": "TRIGGER_DRIP_IRRIGATION",
                "execution_time_ms": 3.0}

    out = call_faas({"zone_id": "Z-01"}, base_url="http://x:8000/", post=fake_post)
    assert out["ok"] is True
    assert out["result"]["recommended_actuator_action"] == "TRIGGER_DRIP_IRRIGATION"
    assert captured["url"] == "http://x:8000/faas/telemetry-ingest"
    assert out["http_rtt_ms"] >= 0


def test_call_faas_network_error_does_not_raise():
    def broken_post(url, body, timeout):
        raise urllib.error.URLError("connection refused")

    out = call_faas({}, base_url="http://x:8000", post=broken_post)
    assert out["ok"] is False
    assert "connection refused" in out["error"]


def test_call_faas_bad_json_does_not_raise():
    def bad_post(url, body, timeout):
        raise ValueError("Expecting value")

    out = call_faas({}, base_url="http://x:8000", post=bad_post)
    assert out["ok"] is False


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASSED", name)
            