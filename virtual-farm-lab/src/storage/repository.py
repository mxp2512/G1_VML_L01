from __future__ import annotations
from collections.abc import Iterable
import csv
import io
import json
import sqlite3
from pathlib import Path
from typing import List, Dict, Optional, Any
from contextlib import closing


class Repository:
    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        self._items: list[dict] = []
        self._farm_states: dict[str, dict[str, Any]] = {}
        self.db_path = Path(db_path) if db_path else None
        if self.db_path is not None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_sqlite()

    def _init_sqlite(self) -> None:
        if self.db_path is None:
            return
        sql = (
            "CREATE TABLE IF NOT EXISTS farm_telemetry ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "timestamp TEXT, sim_minute INTEGER, scenario_id TEXT, "
            "air_temp_c REAL, humidity_pct REAL, vpd_kpa REAL, "
            "solar_par_umol REAL, wind_speed_ms REAL, rainfall_mm REAL, et0_mm_hr REAL, "
            "avg_soil_moisture_pct REAL, avg_soil_temp_c REAL, "
            "avg_nitrogen_mg_kg REAL, avg_phosphorus_mg_kg REAL, avg_potassium_mg_kg REAL, "
            "avg_soil_ph REAL, avg_soil_ec_ds_m REAL, avg_crop_health_pct REAL, "
            "avg_disease_risk_pct REAL, reservoir_liters REAL, sampling_interval_min INTEGER, "
            "raw_json TEXT)"
        )
        faas_sql = (
            "CREATE TABLE IF NOT EXISTS faas_events ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "timestamp TEXT, sim_minute INTEGER, zone_id TEXT, "
            "trigger_reason TEXT, soil_moisture_pct REAL, "
            "recommended_action TEXT, predicted_next_moisture_pct REAL, "
            "faas_exec_ms REAL, http_rtt_ms REAL, success INTEGER)"
        )
        cmd_sql = (
            "CREATE TABLE IF NOT EXISTS command_logs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "timestamp TEXT, action TEXT, target_zone TEXT, params_json TEXT)"
        )
        state_sql = (
            "CREATE TABLE IF NOT EXISTS farm_state ("
            "farm_id TEXT PRIMARY KEY, "
            "state_json TEXT NOT NULL)"
        )
        with closing(sqlite3.connect(self.db_path, timeout=10.0)) as conn:
            conn.execute(sql)
            conn.execute(faas_sql)
            conn.execute(cmd_sql)
            conn.execute(state_sql)
            conn.commit()

    def add(self, item: dict) -> None:
        self._items.append(item)
        if len(self._items) > 5000:
            self._items.pop(0)

        if self.db_path is not None:
            ins_sql = (
                "INSERT INTO farm_telemetry ("
                "timestamp, sim_minute, scenario_id, air_temp_c, humidity_pct, "
                "vpd_kpa, solar_par_umol, wind_speed_ms, rainfall_mm, et0_mm_hr, "
                "avg_soil_moisture_pct, avg_soil_temp_c, avg_nitrogen_mg_kg, "
                "avg_phosphorus_mg_kg, avg_potassium_mg_kg, avg_soil_ph, "
                "avg_soil_ec_ds_m, avg_crop_health_pct, avg_disease_risk_pct, "
                "reservoir_liters, sampling_interval_min, raw_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            )
            try:
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute(
                        ins_sql,
                        (
                            str(item.get("timestamp", "")),
                            int(item.get("sim_minute", 0)),
                            str(item.get("scenario_id", "normal")),
                            float(item.get("air_temp_c", 0.0)),
                            float(item.get("humidity_pct", 0.0)),
                            float(item.get("vpd_kpa", 0.0)),
                            float(item.get("solar_par_umol", 0.0)),
                            float(item.get("wind_speed_ms", 0.0)),
                            float(item.get("rainfall_mm", 0.0)),
                            float(item.get("et0_mm_hr", 0.0)),
                            float(item.get("avg_soil_moisture_pct", 0.0)),
                            float(item.get("avg_soil_temp_c", 0.0)),
                            float(item.get("avg_nitrogen_mg_kg", 0.0)),
                            float(item.get("avg_phosphorus_mg_kg", 0.0)),
                            float(item.get("avg_potassium_mg_kg", 0.0)),
                            float(item.get("avg_soil_ph", 0.0)),
                            float(item.get("avg_soil_ec_ds_m", 0.0)),
                            float(item.get("avg_crop_health_pct", 0.0)),
                            float(item.get("avg_disease_risk_pct", 0.0)),
                            float(item.get("reservoir_liters", 0.0)),
                            int(item.get("sampling_interval_min", 10)),
                            json.dumps(item),
                        ),
                    )
                    conn.commit()
            except Exception:
                pass

    def all(self) -> Iterable[dict]:
        return tuple(self._items)
        # ── Bảng faas_events & command_logs (Thành viên 2) ────────────────

    def _query(self, sql: str, params: tuple = ()) -> list[dict]:
        """Chạy SELECT và trả về list dict. Không có DB thì trả list rỗng."""
        if self.db_path is None:
            return []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def add_faas_event(self, event: dict) -> None:
        """Lưu 1 lần gọi Serverless FaaS."""
        if self.db_path is None:
            return
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO faas_events ("
                "timestamp, sim_minute, zone_id, trigger_reason, "
                "soil_moisture_pct, recommended_action, "
                "predicted_next_moisture_pct, faas_exec_ms, http_rtt_ms, success"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(event.get("timestamp", "")),
                    int(event.get("sim_minute", 0)),
                    str(event.get("zone_id", "")),
                    str(event.get("trigger_reason", "")),
                    event.get("soil_moisture_pct"),
                    str(event.get("recommended_action", "")),
                    event.get("predicted_next_moisture_pct"),
                    float(event.get("faas_exec_ms", 0.0)),
                    float(event.get("http_rtt_ms", 0.0)),
                    1 if event.get("success", True) else 0,
                ),
            )
            conn.commit()

    def add_command_log(self, action: str, target_zone: str = "ALL",
                        params: Optional[dict] = None, timestamp: str = "") -> None:
        """Lưu lịch sử lệnh điều khiển (tưới, bón phân...)."""
        if self.db_path is None:
            return
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO command_logs (timestamp, action, target_zone, params_json) "
                "VALUES (?, ?, ?, ?)",
                (timestamp, action, target_zone, json.dumps(params or {})),
            )
            conn.commit()

    def get_recent_faas_events(self, limit: int = 50) -> list[dict]:
        """N lần gọi FaaS gần nhất, mới nhất ở đầu."""
        return self._query(
            "SELECT * FROM faas_events ORDER BY id DESC LIMIT ?", (limit,)
        )

    def get_recent_commands(self, limit: int = 50) -> list[dict]:
        """N lệnh điều khiển gần nhất, mới nhất ở đầu."""
        return self._query(
            "SELECT * FROM command_logs ORDER BY id DESC LIMIT ?", (limit,)
        )
    def load_farm_state(self, farm_id: str) -> Optional[Dict[str, Any]]:
        """Load the latest persisted simulation state for the given farm_id."""
        if self.db_path is None:
            cached = self._farm_states.get(farm_id)
            return json.loads(json.dumps(cached)) if cached is not None else None
        with closing(sqlite3.connect(self.db_path, timeout=10.0)) as conn:
            row = conn.execute(
                "SELECT state_json FROM farm_state WHERE farm_id = ?",
                (farm_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            loaded = json.loads(row[0])
        except (TypeError, json.JSONDecodeError):
            return None
        return loaded if isinstance(loaded, dict) else None

    def save_farm_state(self, farm_id: str, state: Dict[str, Any]) -> None:
        """Persist or overwrite the latest simulation state for farm_id in a single transaction."""
        state_json = json.dumps(state)
        if self.db_path is None:
            self._farm_states[farm_id] = json.loads(state_json)
            return
        with closing(sqlite3.connect(self.db_path, timeout=10.0)) as conn:
            conn.execute(
                "INSERT INTO farm_state (farm_id, state_json) VALUES (?, ?) "
                "ON CONFLICT(farm_id) DO UPDATE SET state_json = excluded.state_json",
                (farm_id, state_json),
            )
            conn.commit()

    def delete_farm_state(self, farm_id: str) -> None:
        """Delete the persisted simulation state for farm_id."""
        self._farm_states.pop(farm_id, None)
        if self.db_path is None:
            return
        with closing(sqlite3.connect(self.db_path, timeout=10.0)) as conn:
            conn.execute("DELETE FROM farm_state WHERE farm_id = ?", (farm_id,))
            conn.commit()

    def clear(self) -> None:
        self._items.clear()
        self._farm_states.clear()
        if self.db_path is not None and self.db_path.exists():
            try:
                with closing(sqlite3.connect(self.db_path, timeout=10.0)) as conn:
                    conn.execute("DELETE FROM farm_telemetry")
                    conn.execute("DELETE FROM faas_events")
                    conn.execute("DELETE FROM command_logs")
                    conn.execute("DELETE FROM farm_state")
                    conn.commit()
            except Exception:
                pass
    def to_csv_text(self) -> str:
        if not self._items:
            return ""
        keys = list(self._items[0].keys())
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        for row in self._items:
            writer.writerow(row)
        return buf.getvalue()
