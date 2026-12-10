"""Client gọi Serverless FaaS (Knative) bằng urllib (thư viện chuẩn, không cần requests)."""

from __future__ import annotations

import json
import os
import time
import urllib.request
from typing import Any, Callable

DEFAULT_FAAS_URL = "http://localhost:8000"
INGEST_PATH = "/faas/telemetry-ingest"
DEFAULT_TIMEOUT_SEC = 10.0  # Knative cold start có thể mất vài giây


def _val(block: Any, default: float) -> float:
    """Lấy measured_value từ 1 kênh cảm biến; None hoặc thiếu thì dùng giá trị mặc định."""
    if isinstance(block, dict):
        value = block.get("measured_value")
        if value is not None:
            return float(value)
    return default


def build_request_body(payload: dict[str, Any], zone_id: str) -> dict[str, Any]:
    """Chuyển 1 gói telemetry thành body JSON đúng schema FaaSTelemetryEvent."""
    weather = payload.get("weather_station") or {}
    zone = (payload.get("zones") or {}).get(zone_id) or {}

    return {
        "zone_id": zone_id,
        "air_temp_c": _val(weather.get("air_temperature"), 28.0),
        "humidity_pct": _val(weather.get("relative_humidity"), 65.0),
        "wind_speed_ms": _val(weather.get("wind_speed"), 1.8),
        "solar_par_umol": _val(weather.get("solar_par"), 950.0),
        "rainfall_mm": _val(weather.get("rainfall"), 0.0),
        "soil_moisture_pct": _val(zone.get("soil_moisture"), 26.0),
        "soil_ph": _val(zone.get("soil_ph"), 6.3),
        "soil_ec_ds_m": _val(zone.get("soil_ec"), 1.3),
        "irrigation_mm": 0.0,
        "sampling_interval_min": int(payload.get("sampling_interval_minutes", 10)),
    }


def _http_post(url: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_faas(
    body: dict[str, Any],
    base_url: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    post: Callable[[str, dict, float], dict] | None = None,
) -> dict[str, Any]:
    """Gọi FaaS. Không bao giờ raise: lỗi được trả về dạng {"ok": False, "error": ...}."""
    url = (base_url or os.getenv("FAAS_URL", DEFAULT_FAAS_URL)).rstrip("/") + INGEST_PATH
    do_post = post or _http_post

    t0 = time.perf_counter()
    try:
        result = do_post(url, body, timeout)
    except (OSError, ValueError) as exc:  # URLError, HTTPError, timeout, JSON hỏng
        rtt = round((time.perf_counter() - t0) * 1000.0, 2)
        return {"ok": False, "error": str(exc), "http_rtt_ms": rtt}

    rtt = round((time.perf_counter() - t0) * 1000.0, 2)
    return {"ok": True, "result": result, "http_rtt_ms": rtt}