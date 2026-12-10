from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .system_db import utc_now_iso

DEFAULT_RETENTION_DAYS = 30


class FarmDB:
    """Per-farm SQLite database storing synced state, telemetry, logs, and 30-day retention."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self, autocommit: bool = False):
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=5.0,
            isolation_level=None if autocommit else "",
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return closing(conn)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS farm_state (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        version INTEGER NOT NULL DEFAULT 1,
                        state_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        updated_by TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS farm_telemetry (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        timestamp TEXT,
                        sim_minute INTEGER,
                        scenario_id TEXT,
                        air_temp_c REAL,
                        humidity_pct REAL,
                        vpd_kpa REAL,
                        rainfall_mm REAL,
                        solar_par_umol REAL,
                        avg_soil_moisture_pct REAL,
                        avg_soil_temp_c REAL,
                        avg_nitrogen_mg_kg REAL,
                        avg_phosphorus_mg_kg REAL,
                        avg_potassium_mg_kg REAL,
                        avg_soil_ph REAL,
                        avg_soil_ec_ds_m REAL,
                        avg_crop_health_pct REAL,
                        avg_disease_risk_pct REAL,
                        reservoir_liters REAL,
                        sampling_interval_min INTEGER
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS zone_telemetry (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        timestamp TEXT,
                        sim_minute INTEGER,
                        zone_id TEXT NOT NULL,
                        soil_moisture_pct REAL,
                        soil_temp_c REAL,
                        local_air_temp_c REAL,
                        local_humidity_pct REAL,
                        local_vpd_kpa REAL,
                        nitrogen_mg_kg REAL,
                        phosphorus_mg_kg REAL,
                        potassium_mg_kg REAL,
                        soil_ph REAL,
                        soil_ec_ds_m REAL,
                        health_score_pct REAL,
                        disease_risk_pct REAL,
                        rainfall_mm REAL,
                        solar_par_umol REAL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS faas_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        timestamp TEXT,
                        sim_minute INTEGER,
                        zone_id TEXT,
                        trigger_reason TEXT,
                        soil_moisture_pct REAL,
                        recommended_action TEXT,
                        predicted_next_moisture_pct REAL,
                        faas_exec_ms REAL,
                        http_rtt_ms REAL,
                        success INTEGER
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS command_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        timestamp TEXT,
                        actor_username TEXT NOT NULL,
                        action TEXT NOT NULL,
                        target_zone TEXT NOT NULL,
                        params_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_farm_telemetry_created ON farm_telemetry(created_at)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_zone_telemetry_zone_created ON zone_telemetry(zone_id, created_at)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_zone_telemetry_sim_minute ON zone_telemetry(sim_minute, zone_id)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_faas_events_created ON faas_events(created_at)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_command_logs_created ON command_logs(created_at)"
                )

    def save_state(
        self,
        state_dict: Dict[str, Any],
        updated_by: str,
        updated_at: Optional[str] = None,
    ) -> int:
        """Persist serialized Farm state and atomically bump its monotonic version."""
        ts = updated_at or utc_now_iso()
        payload = json.dumps(state_dict, separators=(",", ":"))
        with self._connect(autocommit=True) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    INSERT INTO farm_state (id, version, state_json, updated_at, updated_by)
                    VALUES (1, 1, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        version = farm_state.version + 1,
                        state_json = excluded.state_json,
                        updated_at = excluded.updated_at,
                        updated_by = excluded.updated_by
                    """,
                    (payload, ts, str(updated_by)),
                )
                row = conn.execute(
                    "SELECT version FROM farm_state WHERE id = 1"
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return int(row["version"]) if row is not None else 1

    def load_state(self) -> Tuple[int, Optional[dict], dict]:
        """Load the latest farm snapshot, returning (version, state_dict, meta)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT version, state_json, updated_at, updated_by FROM farm_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return 0, None, {"version": 0, "updated_at": "", "updated_by": ""}
        meta = {
            "version": int(row["version"]),
            "updated_at": row["updated_at"],
            "updated_by": row["updated_by"],
        }
        return int(row["version"]), json.loads(row["state_json"]), meta

    def get_state_meta(self) -> dict:
        """Lightweight metadata check used by 2s multi-user UI sync polling."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT version, updated_at, updated_by FROM farm_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return {"version": 0, "updated_at": "", "updated_by": ""}
        return {
            "version": int(row["version"]),
            "updated_at": row["updated_at"],
            "updated_by": row["updated_by"],
        }

    def append_tick(
        self,
        agg: dict,
        zones_flat: List[dict],
        created_at: Optional[str] = None,
    ) -> None:
        """Append one simulation tick into farm_telemetry and zone_telemetry."""
        self.append_ticks([(agg, zones_flat)], created_at=created_at)

    def append_ticks(
        self,
        ticks: List[Tuple[dict, List[dict]]],
        created_at: Optional[str] = None,
    ) -> None:
        """Batch-append multiple simulation ticks atomically into telemetry tables."""
        if not ticks:
            return
        now = created_at or utc_now_iso()
        farm_rows = []
        zone_rows = []
        for agg, zones_flat in ticks:
            ts = str(agg.get("timestamp", ""))
            sim_min = int(agg.get("sim_minute", 0))
            rain = float(agg.get("rainfall_mm", 0.0))
            par = float(agg.get("solar_par_umol", 0.0))
            farm_rows.append(
                (
                    now,
                    ts,
                    sim_min,
                    str(agg.get("scenario_id", "normal")),
                    float(agg.get("air_temp_c", 0.0)),
                    float(agg.get("humidity_pct", 0.0)),
                    float(agg.get("vpd_kpa", 0.0)),
                    rain,
                    par,
                    float(agg.get("avg_soil_moisture_pct", 0.0)),
                    float(agg.get("avg_soil_temp_c", 0.0)),
                    float(agg.get("avg_nitrogen_mg_kg", 0.0)),
                    float(agg.get("avg_phosphorus_mg_kg", 0.0)),
                    float(agg.get("avg_potassium_mg_kg", 0.0)),
                    float(agg.get("avg_soil_ph", 0.0)),
                    float(agg.get("avg_soil_ec_ds_m", 0.0)),
                    float(agg.get("avg_crop_health_pct", 0.0)),
                    float(agg.get("avg_disease_risk_pct", 0.0)),
                    float(agg.get("reservoir_liters", 0.0)),
                    int(agg.get("sampling_interval_min", 10)),
                )
            )
            for zf in zones_flat:
                zone_rows.append(
                    (
                        now,
                        ts,
                        sim_min,
                        str(zf["zone_id"]),
                        float(zf.get("soil_moisture_pct", 0.0)),
                        float(zf.get("soil_temp_c", 0.0)),
                        float(zf.get("local_air_temp_c", 0.0)),
                        float(zf.get("local_humidity_pct", 0.0)),
                        float(zf.get("local_vpd_kpa", 0.0)),
                        float(zf.get("nitrogen_mg_kg", 0.0)),
                        float(zf.get("phosphorus_mg_kg", 0.0)),
                        float(zf.get("potassium_mg_kg", 0.0)),
                        float(zf.get("soil_ph", 0.0)),
                        float(zf.get("soil_ec_ds_m", 0.0)),
                        float(zf.get("health_score_pct", 0.0)),
                        float(zf.get("disease_risk_pct", 0.0)),
                        rain,
                        par,
                    )
                )

        with self._connect() as conn:
            with conn:
                conn.executemany(
                    """
                    INSERT INTO farm_telemetry (
                        created_at, timestamp, sim_minute, scenario_id, air_temp_c, humidity_pct,
                        vpd_kpa, rainfall_mm, solar_par_umol, avg_soil_moisture_pct, avg_soil_temp_c,
                        avg_nitrogen_mg_kg, avg_phosphorus_mg_kg, avg_potassium_mg_kg,
                        avg_soil_ph, avg_soil_ec_ds_m, avg_crop_health_pct, avg_disease_risk_pct,
                        reservoir_liters, sampling_interval_min
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    farm_rows,
                )
                conn.executemany(
                    """
                    INSERT INTO zone_telemetry (
                        created_at, timestamp, sim_minute, zone_id, soil_moisture_pct, soil_temp_c,
                        local_air_temp_c, local_humidity_pct, local_vpd_kpa,
                        nitrogen_mg_kg, phosphorus_mg_kg, potassium_mg_kg,
                        soil_ph, soil_ec_ds_m, health_score_pct, disease_risk_pct,
                        rainfall_mm, solar_par_umol
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    zone_rows,
                )

    def get_farm_history(self, limit: int = 288) -> List[dict]:
        """Return chronological farm-wide telemetry history for Admin views."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT timestamp, sim_minute, scenario_id, air_temp_c, humidity_pct,
                       vpd_kpa, rainfall_mm, solar_par_umol, avg_soil_moisture_pct,
                       avg_soil_temp_c, avg_nitrogen_mg_kg, avg_phosphorus_mg_kg,
                       avg_potassium_mg_kg, avg_soil_ph, avg_soil_ec_ds_m,
                       avg_crop_health_pct, avg_disease_risk_pct, reservoir_liters,
                       sampling_interval_min
                FROM farm_telemetry
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def get_zones_history(self, allowed_zones: List[str], limit: int = 288) -> List[dict]:
        """Aggregate historical telemetry strictly across permitted zones only."""
        zones = [str(z) for z in allowed_zones if z]
        if not zones:
            return []
        placeholders = ",".join("?" for _ in zones)
        sql = f"""
            SELECT timestamp,
                   sim_minute,
                   MAX(id) AS tick_order,
                   AVG(local_air_temp_c) AS air_temp_c,
                   AVG(local_humidity_pct) AS humidity_pct,
                   AVG(local_vpd_kpa) AS vpd_kpa,
                   AVG(rainfall_mm) AS rainfall_mm,
                   AVG(solar_par_umol) AS solar_par_umol,
                   AVG(soil_moisture_pct) AS avg_soil_moisture_pct,
                   AVG(soil_temp_c) AS avg_soil_temp_c,
                   AVG(nitrogen_mg_kg) AS avg_nitrogen_mg_kg,
                   AVG(phosphorus_mg_kg) AS avg_phosphorus_mg_kg,
                   AVG(potassium_mg_kg) AS avg_potassium_mg_kg,
                   AVG(soil_ph) AS avg_soil_ph,
                   AVG(soil_ec_ds_m) AS avg_soil_ec_ds_m,
                   AVG(health_score_pct) AS avg_crop_health_pct,
                   AVG(disease_risk_pct) AS avg_disease_risk_pct
            FROM zone_telemetry
            WHERE zone_id IN ({placeholders})
            GROUP BY sim_minute, timestamp, created_at
            ORDER BY tick_order DESC
            LIMIT ?
        """
        with self._connect() as conn:
            rows = conn.execute(sql, (*zones, int(limit))).fetchall()
        out = []
        for r in reversed(rows):
            d = dict(r)
            d.pop("tick_order", None)
            out.append(d)
        return out

    def add_faas_event(
        self, event: dict, created_at: Optional[str] = None
    ) -> None:
        now = created_at or utc_now_iso()
        with self._connect() as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO faas_events (
                        created_at, timestamp, sim_minute, zone_id, trigger_reason,
                        soil_moisture_pct, recommended_action, predicted_next_moisture_pct,
                        faas_exec_ms, http_rtt_ms, success
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now,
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

    def get_recent_faas_events(
        self, limit: int = 50, allowed_zones: Optional[List[str]] = None
    ) -> List[dict]:
        with self._connect() as conn:
            if allowed_zones is None:
                rows = conn.execute(
                    "SELECT * FROM faas_events ORDER BY id DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            else:
                zones = [str(z) for z in allowed_zones if z]
                if not zones:
                    return []
                ph = ",".join("?" for _ in zones)
                rows = conn.execute(
                    f"SELECT * FROM faas_events WHERE zone_id IN ({ph}) ORDER BY id DESC LIMIT ?",
                    (*zones, int(limit)),
                ).fetchall()
        return [dict(r) for r in rows]

    def add_command_log(
        self,
        action: str,
        target_zone: str,
        params: Optional[dict],
        actor_username: str,
        timestamp: str = "",
        created_at: Optional[str] = None,
    ) -> None:
        now = created_at or utc_now_iso()
        with self._connect() as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO command_logs (
                        created_at, timestamp, actor_username, action, target_zone, params_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now,
                        str(timestamp),
                        str(actor_username),
                        str(action),
                        str(target_zone),
                        json.dumps(params or {}),
                    ),
                )

    def get_recent_commands(
        self, limit: int = 50, allowed_zones: Optional[List[str]] = None
    ) -> List[dict]:
        """Return recent commands, strictly filtered by allowed_zones when provided."""
        with self._connect() as conn:
            if allowed_zones is None:
                rows = conn.execute(
                    "SELECT * FROM command_logs ORDER BY id DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            else:
                zones = [str(z) for z in allowed_zones if z]
                if not zones:
                    return []
                ph = ",".join("?" for _ in zones)
                rows = conn.execute(
                    f"SELECT * FROM command_logs WHERE target_zone IN ({ph}) ORDER BY id DESC LIMIT ?",
                    (*zones, int(limit)),
                ).fetchall()
        return [dict(r) for r in rows]

    def _total_disk_bytes(self) -> int:
        total = 0
        for p in (
            self.db_path,
            Path(f"{self.db_path}-wal"),
            Path(f"{self.db_path}-shm"),
        ):
            if p.exists():
                total += p.stat().st_size
        return total

    def prune_expired_logs(
        self,
        retention_days: int = DEFAULT_RETENTION_DAYS,
        now_utc: Optional[datetime] = None,
        compact: bool = True,
    ) -> dict:
        """Delete logs older than retention_days UTC and compact SQLite storage."""
        now = now_utc if now_utc is not None else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        else:
            now = now.astimezone(timezone.utc)
        cutoff_iso = utc_now_iso(now - timedelta(days=int(retention_days)))

        size_before = self._total_disk_bytes()
        deleted: Dict[str, int] = {}
        log_tables = ("farm_telemetry", "zone_telemetry", "faas_events", "command_logs")

        with self._connect() as conn:
            with conn:
                for tbl in log_tables:
                    cur = conn.execute(
                        f"DELETE FROM {tbl} WHERE created_at < ?", (cutoff_iso,)
                    )
                    deleted[tbl] = int(cur.rowcount)

        if compact:
            with self._connect(autocommit=True) as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                conn.execute("VACUUM;")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

        size_after = self._total_disk_bytes()
        total_deleted = sum(deleted.values())
        return {
            "cutoff_utc": cutoff_iso,
            "retention_days": int(retention_days),
            "deleted_farm_telemetry": deleted["farm_telemetry"],
            "deleted_zone_telemetry": deleted["zone_telemetry"],
            "deleted_faas_events": deleted["faas_events"],
            "deleted_command_logs": deleted["command_logs"],
            "total_deleted": total_deleted,
            "size_before_bytes": size_before,
            "size_after_bytes": size_after,
            "reclaimed_bytes": max(0, size_before - size_after),
        }

    def insert_demo_expired_logs(
        self,
        zone_ids: List[str],
        days_old: int = 35,
        count: int = 50,
        now_utc: Optional[datetime] = None,
    ) -> dict:
        """Insert expired sample rows (>30 days old) for demonstrating retention cleanup."""
        now = now_utc if now_utc is not None else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        else:
            now = now.astimezone(timezone.utc)
        expired_iso = utc_now_iso(now - timedelta(days=int(days_old)))
        z_list = list(zone_ids) if zone_ids else ["Z-01"]

        with self._connect() as conn:
            with conn:
                for i in range(int(count)):
                    zid = z_list[i % len(z_list)]
                    conn.execute(
                        """
                        INSERT INTO farm_telemetry (
                            created_at, timestamp, sim_minute, scenario_id, air_temp_c, humidity_pct,
                            vpd_kpa, rainfall_mm, solar_par_umol, avg_soil_moisture_pct, avg_soil_temp_c,
                            avg_nitrogen_mg_kg, avg_phosphorus_mg_kg, avg_potassium_mg_kg,
                            avg_soil_ph, avg_soil_ec_ds_m, avg_crop_health_pct, avg_disease_risk_pct,
                            reservoir_liters, sampling_interval_min
                        ) VALUES (?, '2026-01-01 06:00:00', ?, 'normal', 25.0, 65.0, 1.0, 0.0, 400.0, 29.0, 23.0, 105.0, 42.0, 60.0, 6.4, 1.2, 90.0, 10.0, 41000.0, 10)
                        """,
                        (expired_iso, i * 10),
                    )
                    conn.execute(
                        """
                        INSERT INTO zone_telemetry (
                            created_at, timestamp, sim_minute, zone_id, soil_moisture_pct, soil_temp_c,
                            local_air_temp_c, local_humidity_pct, local_vpd_kpa,
                            nitrogen_mg_kg, phosphorus_mg_kg, potassium_mg_kg,
                            soil_ph, soil_ec_ds_m, health_score_pct, disease_risk_pct,
                            rainfall_mm, solar_par_umol
                        ) VALUES (?, '2026-01-01 06:00:00', ?, ?, 29.0, 23.0, 25.0, 65.0, 1.0, 105.0, 42.0, 60.0, 6.4, 1.2, 90.0, 10.0, 0.0, 400.0)
                        """,
                        (expired_iso, i * 10, zid),
                    )
                    conn.execute(
                        """
                        INSERT INTO faas_events (
                            created_at, timestamp, sim_minute, zone_id, trigger_reason,
                            soil_moisture_pct, recommended_action, predicted_next_moisture_pct,
                            faas_exec_ms, http_rtt_ms, success
                        ) VALUES (?, '2026-01-01 06:00:00', ?, ?, 'DEMO_EXPIRED_LOG', 20.0, 'TRIGGER_DRIP_IRRIGATION', 22.5, 2.5, 18.0, 1)
                        """,
                        (expired_iso, i * 10, zid),
                    )
                    conn.execute(
                        """
                        INSERT INTO command_logs (
                            created_at, timestamp, actor_username, action, target_zone, params_json
                        ) VALUES (?, '2026-01-01 06:00:00', 'system_demo', 'irrigate', ?, '{"liters": 300}')
                        """,
                        (expired_iso, zid),
                    )
        return {
            "inserted_per_table": int(count),
            "total_inserted": int(count) * 4,
            "created_at": expired_iso,
        }

    def get_db_stats(self) -> dict:
        """Return DB file size, table counts, and oldest/newest log timestamps."""
        counts: Dict[str, int] = {}
        oldest_candidates: List[str] = []
        newest_candidates: List[str] = []
        tables = ("farm_telemetry", "zone_telemetry", "faas_events", "command_logs")

        with self._connect() as conn:
            for tbl in tables:
                row = conn.execute(
                    f"SELECT COUNT(*) AS cnt, MIN(created_at) AS min_ts, MAX(created_at) AS max_ts FROM {tbl}"
                ).fetchone()
                counts[tbl] = int(row["cnt"])
                if row["min_ts"]:
                    oldest_candidates.append(str(row["min_ts"]))
                if row["max_ts"]:
                    newest_candidates.append(str(row["max_ts"]))
            meta_row = conn.execute(
                "SELECT version, updated_at, updated_by FROM farm_state WHERE id = 1"
            ).fetchone()

        db_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
        return {
            "db_path": str(self.db_path),
            "db_file_bytes": db_bytes,
            "total_size_bytes": self._total_disk_bytes(),
            "counts": counts,
            "oldest_created_at": min(oldest_candidates) if oldest_candidates else None,
            "newest_created_at": max(newest_candidates) if newest_candidates else None,
            "version": int(meta_row["version"]) if meta_row is not None else 0,
            "updated_at": meta_row["updated_at"] if meta_row is not None else "",
            "updated_by": meta_row["updated_by"] if meta_row is not None else "",
        }

    def clear_logs(self) -> None:
        with self._connect() as conn:
            with conn:
                conn.execute("DELETE FROM farm_telemetry")
                conn.execute("DELETE FROM zone_telemetry")
                conn.execute("DELETE FROM faas_events")
                conn.execute("DELETE FROM command_logs")

    def rebase_telemetry_timestamps(
        self,
        old_end_dt: datetime,
        new_end_dt: datetime,
        sim_minute_delta: int = 0,
    ) -> None:
        """Shift historical simulation timestamps when migrating a legacy clock baseline."""
        delta = new_end_dt.replace(tzinfo=None) - old_end_dt.replace(tzinfo=None)
        min_shift = int(sim_minute_delta)

        def _shift_ts(ts_raw: Any) -> Optional[str]:
            if not ts_raw:
                return None
            try:
                parsed = datetime.strptime(str(ts_raw), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return None
            return (parsed + delta).strftime("%Y-%m-%d %H:%M:%S")

        with self._connect() as conn:
            with conn:
                for tbl in ("farm_telemetry", "zone_telemetry"):
                    rows = conn.execute(
                        f"SELECT id, timestamp, sim_minute FROM {tbl}"
                    ).fetchall()
                    updates = []
                    for r in rows:
                        shifted = _shift_ts(r["timestamp"])
                        if shifted is None:
                            continue
                        sim_val = int(r["sim_minute"] or 0) + min_shift
                        updates.append((shifted, sim_val, int(r["id"])))
                    if updates:
                        conn.executemany(
                            f"UPDATE {tbl} SET timestamp = ?, sim_minute = ? WHERE id = ?",
                            updates,
                        )

                cmd_rows = conn.execute(
                    "SELECT id, timestamp FROM command_logs"
                ).fetchall()
                cmd_updates = []
                for r in cmd_rows:
                    shifted = _shift_ts(r["timestamp"])
                    if shifted is not None:
                        cmd_updates.append((shifted, int(r["id"])))
                if cmd_updates:
                    conn.executemany(
                        "UPDATE command_logs SET timestamp = ? WHERE id = ?",
                        cmd_updates,
                    )

    def delete_files(self) -> None:
        """Remove this farm's SQLite file and WAL/SHM sidecars from disk."""
        for p in (
            self.db_path,
            Path(f"{self.db_path}-wal"),
            Path(f"{self.db_path}-shm"),
        ):
            p.unlink(missing_ok=True)
