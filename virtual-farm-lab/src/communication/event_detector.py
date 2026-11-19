"""Phát hiện sự kiện bất thường trong telemetry để quyết định có gọi FaaS hay không."""

from __future__ import annotations

from typing import Any

LOW_MOISTURE_THRESHOLD = 22.0
FAULT_STATUSES = {"MISSING_PACKET", "STUCK_AT_FAULT"}


def detect_events(
    payload: dict[str, Any],
    moisture_threshold: float = LOW_MOISTURE_THRESHOLD,
) -> list[dict[str, Any]]:
    """Trả về danh sách sự kiện bất thường trong 1 gói telemetry (rỗng nếu bình thường)."""
    events: list[dict[str, Any]] = []
    sim_minute = payload.get("sim_minute", 0)
    timestamp = payload.get("timestamp", "")

    for zone_id, sensors in (payload.get("zones") or {}).items():
        moisture = sensors.get("soil_moisture")
        if not moisture:
            continue

        status = moisture.get("status")
        value = moisture.get("measured_value")

        if status in FAULT_STATUSES:
            events.append({
                "zone_id": zone_id,
                "reason": "SENSOR_FAULT",
                "sensor_status": status,
                "soil_moisture_pct": value,
                "sim_minute": sim_minute,
                "timestamp": timestamp,
            })
            continue

        if value is not None and value < moisture_threshold:
            events.append({
                "zone_id": zone_id,
                "reason": "LOW_SOIL_MOISTURE",
                "sensor_status": status,
                "soil_moisture_pct": value,
                "sim_minute": sim_minute,
                "timestamp": timestamp,
            })

    return events


class Cooldown:
    """Chặn bắn lặp: cùng (zone, lý do) chỉ được kích hoạt lại sau N phút mô phỏng."""

    def __init__(self, minutes: int = 60) -> None:
        self.minutes = minutes
        self._last: dict[tuple[str, str], int] = {}

    def allow(self, zone_id: str, reason: str, sim_minute: int) -> bool:
        key = (zone_id, reason)
        last = self._last.get(key)
        # sim_minute < last nghĩa là simulation vừa được reset -> cho phép lại
        if last is not None and last <= sim_minute < last + self.minutes:
            return False
        self._last[key] = sim_minute
        return True