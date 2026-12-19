from __future__ import annotations

import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

try:
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
except Exception:  # pragma: no cover - optional runtime dependency fallback
    dict_row = None  # type: ignore[assignment]
    ConnectionPool = None  # type: ignore[assignment,misc]

from .farm_db import DEFAULT_RETENTION_DAYS
from .system_db import (
    _FARM_ID_ALPHABET,
    _USERNAME_RE,
    _hash_password,
    utc_now_iso,
    validate_farm_id,
)

_REGISTER_ADVISORY_LOCK_ID = 8421001
_LOG_TABLES = ("farm_telemetry", "zone_telemetry", "faas_events", "command_logs")


def redact_database_url(url: str) -> str:
    """Return a display-safe PostgreSQL DSN with any password masked."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        if parts.password is None:
            return raw
        user = parts.username or ""
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port is not None else ""
        netloc = f"{user}:***@{host}{port}" if user else f"***@{host}{port}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except Exception:
        return "postgresql://***"


def create_postgres_pool(
    database_url: str,
    min_size: int = 1,
    max_size: int = 20,
) -> Any:
    """Open a thread-safe psycopg3 connection pool configured with dict rows."""
    if ConnectionPool is None or dict_row is None:
        raise RuntimeError(
            "PostgreSQL dependencies are not installed. Install psycopg[binary] and psycopg-pool."
        )
    return ConnectionPool(
        conninfo=database_url,
        min_size=min_size,
        max_size=max_size,
        open=True,
        kwargs={"row_factory": dict_row},
    )


def init_postgres_schema(pool: Any) -> None:
    """Create all 8 multi-tenant Virtual Farm Lab tables and indexes idempotently."""
    statements = (
        """
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            username TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            is_system_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_lower ON users (LOWER(username))",
        """
        CREATE TABLE IF NOT EXISTS farms (
            farm_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            admin_user_id INTEGER NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_farms_admin ON farms(admin_user_id)",
        """
        CREATE TABLE IF NOT EXISTS farm_permissions (
            farm_id TEXT NOT NULL REFERENCES farms(farm_id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK(role IN ('admin', 'operator', 'viewer')),
            allowed_zones_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (farm_id, user_id)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_farm_permissions_user ON farm_permissions(user_id)",
        """
        CREATE TABLE IF NOT EXISTS farm_state (
            farm_id TEXT PRIMARY KEY REFERENCES farms(farm_id) ON DELETE CASCADE,
            version INTEGER NOT NULL DEFAULT 1,
            state_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            updated_by TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS farm_telemetry (
            id BIGSERIAL PRIMARY KEY,
            farm_id TEXT NOT NULL REFERENCES farms(farm_id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            timestamp TEXT,
            sim_minute INTEGER,
            scenario_id TEXT,
            air_temp_c DOUBLE PRECISION,
            humidity_pct DOUBLE PRECISION,
            vpd_kpa DOUBLE PRECISION,
            rainfall_mm DOUBLE PRECISION,
            solar_par_umol DOUBLE PRECISION,
            avg_soil_moisture_pct DOUBLE PRECISION,
            avg_soil_temp_c DOUBLE PRECISION,
            avg_nitrogen_mg_kg DOUBLE PRECISION,
            avg_phosphorus_mg_kg DOUBLE PRECISION,
            avg_potassium_mg_kg DOUBLE PRECISION,
            avg_soil_ph DOUBLE PRECISION,
            avg_soil_ec_ds_m DOUBLE PRECISION,
            avg_crop_health_pct DOUBLE PRECISION,
            avg_disease_risk_pct DOUBLE PRECISION,
            reservoir_liters DOUBLE PRECISION,
            sampling_interval_min INTEGER
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_farm_telemetry_farm_created ON farm_telemetry(farm_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_farm_telemetry_farm_id ON farm_telemetry(farm_id, id DESC)",
        """
        CREATE TABLE IF NOT EXISTS zone_telemetry (
            id BIGSERIAL PRIMARY KEY,
            farm_id TEXT NOT NULL REFERENCES farms(farm_id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            timestamp TEXT,
            sim_minute INTEGER,
            zone_id TEXT NOT NULL,
            soil_moisture_pct DOUBLE PRECISION,
            soil_temp_c DOUBLE PRECISION,
            local_air_temp_c DOUBLE PRECISION,
            local_humidity_pct DOUBLE PRECISION,
            local_vpd_kpa DOUBLE PRECISION,
            nitrogen_mg_kg DOUBLE PRECISION,
            phosphorus_mg_kg DOUBLE PRECISION,
            potassium_mg_kg DOUBLE PRECISION,
            soil_ph DOUBLE PRECISION,
            soil_ec_ds_m DOUBLE PRECISION,
            health_score_pct DOUBLE PRECISION,
            disease_risk_pct DOUBLE PRECISION,
            rainfall_mm DOUBLE PRECISION,
            solar_par_umol DOUBLE PRECISION
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_zone_telemetry_farm_zone_created ON zone_telemetry(farm_id, zone_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_zone_telemetry_farm_sim_zone ON zone_telemetry(farm_id, sim_minute, zone_id)",
        """
        CREATE TABLE IF NOT EXISTS faas_events (
            id BIGSERIAL PRIMARY KEY,
            farm_id TEXT NOT NULL REFERENCES farms(farm_id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            timestamp TEXT,
            sim_minute INTEGER,
            zone_id TEXT,
            trigger_reason TEXT,
            soil_moisture_pct DOUBLE PRECISION,
            recommended_action TEXT,
            predicted_next_moisture_pct DOUBLE PRECISION,
            faas_exec_ms DOUBLE PRECISION,
            http_rtt_ms DOUBLE PRECISION,
            success INTEGER
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_faas_events_farm_created ON faas_events(farm_id, created_at)",
        """
        CREATE TABLE IF NOT EXISTS command_logs (
            id BIGSERIAL PRIMARY KEY,
            farm_id TEXT NOT NULL REFERENCES farms(farm_id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            timestamp TEXT,
            actor_username TEXT NOT NULL,
            action TEXT NOT NULL,
            target_zone TEXT NOT NULL,
            params_json TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_command_logs_farm_created ON command_logs(farm_id, created_at)",
    )
    with pool.connection() as conn:
        with conn.transaction():
            for sql in statements:
                conn.execute(sql)


class PostgresSystemDB:
    """PostgreSQL drop-in replacement for SystemDB (users, farms, zone RBAC)."""

    def __init__(self, pool: Any) -> None:
        self.pool = pool
        init_postgres_schema(pool)

    def has_any_user(self) -> bool:
        with self.pool.connection() as conn:
            row = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
        return row is not None

    def register_user(self, username: str, password: str) -> dict:
        uname = str(username or "").strip()
        if not _USERNAME_RE.match(uname):
            raise ValueError(
                "Username must be 3-32 characters (letters, numbers, '.', '-', '_')."
            )
        if not password or len(password) < 4:
            raise ValueError("Password must be at least 4 characters.")

        salt = secrets.token_hex(16)
        pw_hash = _hash_password(password, salt)
        now = utc_now_iso()

        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (_REGISTER_ADVISORY_LOCK_ID,))
                existing = conn.execute(
                    "SELECT id FROM users WHERE LOWER(username) = LOWER(%s)",
                    (uname,),
                ).fetchone()
                if existing is not None:
                    raise ValueError(f"Username '{uname}' is already registered.")
                count_row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
                is_first = int(count_row["cnt"]) == 0
                is_sys_admin = 1 if is_first else 0
                row = conn.execute(
                    """
                    INSERT INTO users (username, password_hash, salt, is_system_admin, created_at)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (uname, pw_hash, salt, is_sys_admin, now),
                ).fetchone()
                user_id = int(row["id"])
        return {
            "id": user_id,
            "username": uname,
            "is_system_admin": bool(is_sys_admin),
            "created_at": now,
        }

    def authenticate_user(self, username: str, password: str) -> Optional[dict]:
        uname = str(username or "").strip()
        if not uname or not password:
            return None
        with self.pool.connection() as conn:
            row = conn.execute(
                """
                SELECT id, username, password_hash, salt, is_system_admin, created_at
                FROM users
                WHERE LOWER(username) = LOWER(%s)
                """,
                (uname,),
            ).fetchone()
        if row is None:
            return None
        computed = _hash_password(password, row["salt"])
        if not hmac.compare_digest(computed, row["password_hash"]):
            return None
        return {
            "id": int(row["id"]),
            "username": row["username"],
            "is_system_admin": bool(row["is_system_admin"]),
            "created_at": row["created_at"],
        }

    def get_user_by_id(self, user_id: int) -> Optional[dict]:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT id, username, is_system_admin, created_at FROM users WHERE id = %s",
                (int(user_id),),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["is_system_admin"] = bool(d["is_system_admin"])
        return d

    def get_user_by_username(self, username: str) -> Optional[dict]:
        uname = str(username or "").strip()
        if not uname:
            return None
        with self.pool.connection() as conn:
            row = conn.execute(
                """
                SELECT id, username, is_system_admin, created_at
                FROM users
                WHERE LOWER(username) = LOWER(%s)
                """,
                (uname,),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["is_system_admin"] = bool(d["is_system_admin"])
        return d

    def _generate_unique_farm_id(self, conn: Any) -> str:
        for _ in range(32):
            suffix = "".join(secrets.choice(_FARM_ID_ALPHABET) for _ in range(6))
            candidate = f"VFL-{suffix}"
            row = conn.execute(
                "SELECT 1 FROM farms WHERE farm_id = %s",
                (candidate,),
            ).fetchone()
            if row is None:
                return candidate
        raise RuntimeError("Failed to generate a unique farm ID.")

    def create_farm(
        self, admin_user_id: int, name: str, farm_id: Optional[str] = None
    ) -> dict:
        clean_name = str(name or "").strip()
        if not clean_name or len(clean_name) > 80:
            raise ValueError("Farm name must be between 1 and 80 characters.")

        now = utc_now_iso()
        with self.pool.connection() as conn:
            with conn.transaction():
                owner = conn.execute(
                    "SELECT id, username FROM users WHERE id = %s",
                    (int(admin_user_id),),
                ).fetchone()
                if owner is None:
                    raise LookupError("Admin user account not found.")

                if farm_id is not None:
                    fid = validate_farm_id(farm_id)
                    exists = conn.execute(
                        "SELECT 1 FROM farms WHERE farm_id = %s",
                        (fid,),
                    ).fetchone()
                    if exists is not None:
                        raise ValueError(f"Farm ID '{fid}' already exists.")
                else:
                    fid = self._generate_unique_farm_id(conn)

                conn.execute(
                    "INSERT INTO farms (farm_id, name, admin_user_id, created_at) VALUES (%s, %s, %s, %s)",
                    (fid, clean_name, int(admin_user_id), now),
                )
                conn.execute(
                    """
                    INSERT INTO farm_permissions (farm_id, user_id, role, allowed_zones_json, updated_at)
                    VALUES (%s, %s, 'admin', '["*"]', %s)
                    """,
                    (fid, int(admin_user_id), now),
                )
        return {
            "farm_id": fid,
            "name": clean_name,
            "admin_user_id": int(admin_user_id),
            "admin_username": owner["username"],
            "created_at": now,
        }

    def get_farm(self, farm_id: str) -> Optional[dict]:
        fid = validate_farm_id(farm_id)
        with self.pool.connection() as conn:
            row = conn.execute(
                """
                SELECT f.farm_id, f.name, f.admin_user_id, u.username AS admin_username, f.created_at
                FROM farms f
                JOIN users u ON u.id = f.admin_user_id
                WHERE f.farm_id = %s
                """,
                (fid,),
            ).fetchone()
        return dict(row) if row is not None else None

    def list_user_farms(self, user_id: int) -> List[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT f.farm_id, f.name, f.admin_user_id, u.username AS admin_username,
                       f.created_at, p.role, p.allowed_zones_json, p.updated_at
                FROM farm_permissions p
                JOIN farms f ON f.farm_id = p.farm_id
                JOIN users u ON u.id = f.admin_user_id
                WHERE p.user_id = %s
                ORDER BY (p.role = 'admin') DESC, f.created_at DESC
                """,
                (int(user_id),),
            ).fetchall()
        results: List[dict] = []
        for row in rows:
            d = dict(row)
            d["allowed_zones"] = json.loads(d.pop("allowed_zones_json"))
            results.append(d)
        return results

    def check_access(self, user_id: int, farm_id: str) -> dict:
        fid = validate_farm_id(farm_id)
        with self.pool.connection() as conn:
            farm_row = conn.execute(
                "SELECT farm_id, name, admin_user_id FROM farms WHERE farm_id = %s",
                (fid,),
            ).fetchone()
            if farm_row is None:
                raise LookupError(f"Farm ID '{fid}' not found.")
            perm_row = conn.execute(
                """
                SELECT role, allowed_zones_json
                FROM farm_permissions
                WHERE farm_id = %s AND user_id = %s
                """,
                (fid, int(user_id)),
            ).fetchone()
            if perm_row is None:
                raise PermissionError(
                    f"Access denied: Farm Admin of '{fid}' has not granted you access."
                )

        role = perm_row["role"]
        allowed_zones = json.loads(perm_row["allowed_zones_json"])
        is_admin = role == "admin" and int(farm_row["admin_user_id"]) == int(user_id)
        return {
            "farm_id": fid,
            "farm_name": farm_row["name"],
            "admin_user_id": int(farm_row["admin_user_id"]),
            "user_id": int(user_id),
            "role": role,
            "allowed_zones": list(allowed_zones),
            "is_admin": is_admin,
        }

    def _require_admin(self, conn: Any, fid: str, acting_user_id: int) -> dict:
        farm_row = conn.execute(
            "SELECT farm_id, name, admin_user_id, created_at FROM farms WHERE farm_id = %s",
            (fid,),
        ).fetchone()
        if farm_row is None:
            raise LookupError(f"Farm ID '{fid}' not found.")
        if int(farm_row["admin_user_id"]) != int(acting_user_id):
            raise PermissionError("Only the Farm Admin can perform this administrative action.")
        return farm_row

    def grant_permission(
        self,
        farm_id: str,
        acting_user_id: int,
        target_username: str,
        role: str,
        allowed_zones: List[str],
    ) -> dict:
        fid = validate_farm_id(farm_id)
        clean_role = str(role or "").strip().lower()
        if clean_role not in ("operator", "viewer"):
            raise ValueError("Member role must be 'operator' or 'viewer'.")

        zones_clean = sorted({str(z).strip() for z in allowed_zones if str(z).strip()})
        if not zones_clean:
            raise ValueError("At least one allowed zone must be assigned.")

        uname = str(target_username or "").strip()
        now = utc_now_iso()

        with self.pool.connection() as conn:
            with conn.transaction():
                self._require_admin(conn, fid, acting_user_id)
                target = conn.execute(
                    "SELECT id, username FROM users WHERE LOWER(username) = LOWER(%s)",
                    (uname,),
                ).fetchone()
                if target is None:
                    raise LookupError(
                        f"User '{uname}' not found. Ask them to register an account first."
                    )
                target_uid = int(target["id"])
                if target_uid == int(acting_user_id):
                    raise ValueError("Cannot modify the Farm Admin's own role.")

                conn.execute(
                    """
                    INSERT INTO farm_permissions (farm_id, user_id, role, allowed_zones_json, updated_at)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT(farm_id, user_id) DO UPDATE SET
                        role = excluded.role,
                        allowed_zones_json = excluded.allowed_zones_json,
                        updated_at = excluded.updated_at
                    """,
                    (fid, target_uid, clean_role, json.dumps(zones_clean), now),
                )
        return {
            "farm_id": fid,
            "user_id": target_uid,
            "username": target["username"],
            "role": clean_role,
            "allowed_zones": zones_clean,
            "updated_at": now,
        }

    def revoke_permission(
        self, farm_id: str, acting_user_id: int, target_username: str
    ) -> bool:
        fid = validate_farm_id(farm_id)
        uname = str(target_username or "").strip()
        with self.pool.connection() as conn:
            with conn.transaction():
                self._require_admin(conn, fid, acting_user_id)
                target = conn.execute(
                    "SELECT id FROM users WHERE LOWER(username) = LOWER(%s)",
                    (uname,),
                ).fetchone()
                if target is None:
                    return False
                target_uid = int(target["id"])
                if target_uid == int(acting_user_id):
                    raise ValueError("Cannot revoke the Farm Admin's own access.")
                cur = conn.execute(
                    "DELETE FROM farm_permissions WHERE farm_id = %s AND user_id = %s",
                    (fid, target_uid),
                )
                return bool(cur.rowcount > 0)

    def list_farm_permissions(self, farm_id: str, acting_user_id: int) -> List[dict]:
        fid = validate_farm_id(farm_id)
        with self.pool.connection() as conn:
            self._require_admin(conn, fid, acting_user_id)
            rows = conn.execute(
                """
                SELECT p.user_id, u.username, p.role, p.allowed_zones_json, p.updated_at
                FROM farm_permissions p
                JOIN users u ON u.id = p.user_id
                WHERE p.farm_id = %s
                ORDER BY (p.role = 'admin') DESC, LOWER(u.username) ASC
                """,
                (fid,),
            ).fetchall()
        out: List[dict] = []
        for row in rows:
            d = dict(row)
            d["allowed_zones"] = json.loads(d.pop("allowed_zones_json"))
            out.append(d)
        return out

    def prune_obsolete_zone_grants(self, farm_id: str, valid_zone_ids: List[str]) -> None:
        fid = validate_farm_id(farm_id)
        valid_set = set(valid_zone_ids)
        now = utc_now_iso()
        with self.pool.connection() as conn:
            with conn.transaction():
                rows = conn.execute(
                    "SELECT user_id, allowed_zones_json FROM farm_permissions WHERE farm_id = %s AND role != 'admin'",
                    (fid,),
                ).fetchall()
                for row in rows:
                    zones = json.loads(row["allowed_zones_json"])
                    filtered = [z for z in zones if z in valid_set]
                    if filtered != zones:
                        conn.execute(
                            """
                            UPDATE farm_permissions
                            SET allowed_zones_json = %s, updated_at = %s
                            WHERE farm_id = %s AND user_id = %s
                            """,
                            (json.dumps(filtered), now, fid, int(row["user_id"])),
                        )

    def delete_farm_record(self, farm_id: str, acting_user_id: int) -> dict:
        fid = validate_farm_id(farm_id)
        with self.pool.connection() as conn:
            with conn.transaction():
                farm_row = self._require_admin(conn, fid, acting_user_id)
                deleted = dict(farm_row)
                conn.execute("DELETE FROM farms WHERE farm_id = %s", (fid,))
        return deleted


class PostgresFarmDB:
    """PostgreSQL drop-in replacement for FarmDB, strictly scoped to one farm_id."""

    def __init__(self, pool: Any, farm_id: str, redacted_dsn: str = "postgresql://***") -> None:
        self.pool = pool
        self.farm_id = validate_farm_id(farm_id)
        self.redacted_dsn = redacted_dsn

    def save_state(
        self,
        state_dict: Dict[str, Any],
        updated_by: str,
        updated_at: Optional[str] = None,
    ) -> int:
        ts = updated_at or utc_now_iso()
        payload = json.dumps(state_dict, separators=(",", ":"))
        with self.pool.connection() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    INSERT INTO farm_state (farm_id, version, state_json, updated_at, updated_by)
                    VALUES (%s, 1, %s, %s, %s)
                    ON CONFLICT(farm_id) DO UPDATE SET
                        version = farm_state.version + 1,
                        state_json = excluded.state_json,
                        updated_at = excluded.updated_at,
                        updated_by = excluded.updated_by
                    RETURNING version
                    """,
                    (self.farm_id, payload, ts, str(updated_by)),
                ).fetchone()
        return int(row["version"]) if row is not None else 1

    def load_state(self) -> Tuple[int, Optional[dict], dict]:
        with self.pool.connection() as conn:
            row = conn.execute(
                """
                SELECT version, state_json, updated_at, updated_by
                FROM farm_state
                WHERE farm_id = %s
                """,
                (self.farm_id,),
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
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT version, updated_at, updated_by FROM farm_state WHERE farm_id = %s",
                (self.farm_id,),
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
        self.append_ticks([(agg, zones_flat)], created_at=created_at)

    def append_ticks(
        self,
        ticks: List[Tuple[dict, List[dict]]],
        created_at: Optional[str] = None,
    ) -> None:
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
                    self.farm_id,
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
                        self.farm_id,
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

        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.executemany(
                        """
                        INSERT INTO farm_telemetry (
                            farm_id, created_at, timestamp, sim_minute, scenario_id, air_temp_c,
                            humidity_pct, vpd_kpa, rainfall_mm, solar_par_umol,
                            avg_soil_moisture_pct, avg_soil_temp_c, avg_nitrogen_mg_kg,
                            avg_phosphorus_mg_kg, avg_potassium_mg_kg, avg_soil_ph,
                            avg_soil_ec_ds_m, avg_crop_health_pct, avg_disease_risk_pct,
                            reservoir_liters, sampling_interval_min
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        """,
                        farm_rows,
                    )
                    cur.executemany(
                        """
                        INSERT INTO zone_telemetry (
                            farm_id, created_at, timestamp, sim_minute, zone_id,
                            soil_moisture_pct, soil_temp_c, local_air_temp_c,
                            local_humidity_pct, local_vpd_kpa, nitrogen_mg_kg,
                            phosphorus_mg_kg, potassium_mg_kg, soil_ph, soil_ec_ds_m,
                            health_score_pct, disease_risk_pct, rainfall_mm, solar_par_umol
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        """,
                        zone_rows,
                    )

    def get_farm_history(self, limit: int = 288) -> List[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT timestamp, sim_minute, scenario_id, air_temp_c, humidity_pct,
                       vpd_kpa, rainfall_mm, solar_par_umol, avg_soil_moisture_pct,
                       avg_soil_temp_c, avg_nitrogen_mg_kg, avg_phosphorus_mg_kg,
                       avg_potassium_mg_kg, avg_soil_ph, avg_soil_ec_ds_m,
                       avg_crop_health_pct, avg_disease_risk_pct, reservoir_liters,
                       sampling_interval_min
                FROM farm_telemetry
                WHERE farm_id = %s
                ORDER BY id DESC
                LIMIT %s
                """,
                (self.farm_id, int(limit)),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def get_zones_history(self, allowed_zones: List[str], limit: int = 288) -> List[dict]:
        zones = [str(z) for z in allowed_zones if z]
        if not zones:
            return []
        with self.pool.connection() as conn:
            rows = conn.execute(
                """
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
                WHERE farm_id = %s AND zone_id = ANY(%s)
                GROUP BY sim_minute, timestamp, created_at
                ORDER BY tick_order DESC
                LIMIT %s
                """,
                (self.farm_id, zones, int(limit)),
            ).fetchall()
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
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO faas_events (
                        farm_id, created_at, timestamp, sim_minute, zone_id, trigger_reason,
                        soil_moisture_pct, recommended_action, predicted_next_moisture_pct,
                        faas_exec_ms, http_rtt_ms, success
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        self.farm_id,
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
        with self.pool.connection() as conn:
            if allowed_zones is None:
                rows = conn.execute(
                    """
                    SELECT * FROM faas_events
                    WHERE farm_id = %s
                    ORDER BY id DESC
                    LIMIT %s
                    """,
                    (self.farm_id, int(limit)),
                ).fetchall()
            else:
                zones = [str(z) for z in allowed_zones if z]
                if not zones:
                    return []
                rows = conn.execute(
                    """
                    SELECT * FROM faas_events
                    WHERE farm_id = %s AND zone_id = ANY(%s)
                    ORDER BY id DESC
                    LIMIT %s
                    """,
                    (self.farm_id, zones, int(limit)),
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
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO command_logs (
                        farm_id, created_at, timestamp, actor_username, action, target_zone, params_json
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        self.farm_id,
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
        with self.pool.connection() as conn:
            if allowed_zones is None:
                rows = conn.execute(
                    """
                    SELECT * FROM command_logs
                    WHERE farm_id = %s
                    ORDER BY id DESC
                    LIMIT %s
                    """,
                    (self.farm_id, int(limit)),
                ).fetchall()
            else:
                zones = [str(z) for z in allowed_zones if z]
                if not zones:
                    return []
                rows = conn.execute(
                    """
                    SELECT * FROM command_logs
                    WHERE farm_id = %s AND target_zone = ANY(%s)
                    ORDER BY id DESC
                    LIMIT %s
                    """,
                    (self.farm_id, zones, int(limit)),
                ).fetchall()
        return [dict(r) for r in rows]

    def _estimate_size_bytes(self, conn: Any) -> int:
        row = conn.execute(
            """
            SELECT (
                SELECT COALESCE(SUM(pg_column_size(t)), 0) FROM farm_state t WHERE t.farm_id = %s
            ) + (
                SELECT COALESCE(SUM(pg_column_size(t)), 0) FROM farm_telemetry t WHERE t.farm_id = %s
            ) + (
                SELECT COALESCE(SUM(pg_column_size(t)), 0) FROM zone_telemetry t WHERE t.farm_id = %s
            ) + (
                SELECT COALESCE(SUM(pg_column_size(t)), 0) FROM faas_events t WHERE t.farm_id = %s
            ) + (
                SELECT COALESCE(SUM(pg_column_size(t)), 0) FROM command_logs t WHERE t.farm_id = %s
            ) AS total_bytes
            """,
            (self.farm_id,) * 5,
        ).fetchone()
        return int(row["total_bytes"]) if row is not None else 0

    def prune_expired_logs(
        self,
        retention_days: int = DEFAULT_RETENTION_DAYS,
        now_utc: Optional[datetime] = None,
        compact: bool = True,
    ) -> dict:
        now = now_utc if now_utc is not None else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        else:
            now = now.astimezone(timezone.utc)
        cutoff_iso = utc_now_iso(now - timedelta(days=int(retention_days)))

        deleted: Dict[str, int] = {}
        with self.pool.connection() as conn:
            size_before = self._estimate_size_bytes(conn)
            with conn.transaction():
                for tbl in _LOG_TABLES:
                    cur = conn.execute(
                        f"DELETE FROM {tbl} WHERE farm_id = %s AND created_at < %s",
                        (self.farm_id, cutoff_iso),
                    )
                    deleted[tbl] = int(cur.rowcount)
            size_after = self._estimate_size_bytes(conn)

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
        now = now_utc if now_utc is not None else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        else:
            now = now.astimezone(timezone.utc)
        expired_iso = utc_now_iso(now - timedelta(days=int(days_old)))
        z_list = list(zone_ids) if zone_ids else ["Z-01"]

        with self.pool.connection() as conn:
            with conn.transaction():
                for i in range(int(count)):
                    zid = z_list[i % len(z_list)]
                    conn.execute(
                        """
                        INSERT INTO farm_telemetry (
                            farm_id, created_at, timestamp, sim_minute, scenario_id, air_temp_c,
                            humidity_pct, vpd_kpa, rainfall_mm, solar_par_umol,
                            avg_soil_moisture_pct, avg_soil_temp_c, avg_nitrogen_mg_kg,
                            avg_phosphorus_mg_kg, avg_potassium_mg_kg, avg_soil_ph,
                            avg_soil_ec_ds_m, avg_crop_health_pct, avg_disease_risk_pct,
                            reservoir_liters, sampling_interval_min
                        ) VALUES (
                            %s, %s, '2026-01-01 06:00:00', %s, 'normal', 25.0,
                            65.0, 1.0, 0.0, 400.0, 29.0, 23.0, 105.0, 42.0,
                            60.0, 6.4, 1.2, 90.0, 10.0, 41000.0, 10
                        )
                        """,
                        (self.farm_id, expired_iso, i * 10),
                    )
                    conn.execute(
                        """
                        INSERT INTO zone_telemetry (
                            farm_id, created_at, timestamp, sim_minute, zone_id,
                            soil_moisture_pct, soil_temp_c, local_air_temp_c,
                            local_humidity_pct, local_vpd_kpa, nitrogen_mg_kg,
                            phosphorus_mg_kg, potassium_mg_kg, soil_ph, soil_ec_ds_m,
                            health_score_pct, disease_risk_pct, rainfall_mm, solar_par_umol
                        ) VALUES (
                            %s, %s, '2026-01-01 06:00:00', %s, %s, 29.0, 23.0, 25.0,
                            65.0, 1.0, 105.0, 42.0, 60.0, 6.4, 1.2, 90.0, 10.0, 0.0, 400.0
                        )
                        """,
                        (self.farm_id, expired_iso, i * 10, zid),
                    )
                    conn.execute(
                        """
                        INSERT INTO faas_events (
                            farm_id, created_at, timestamp, sim_minute, zone_id,
                            trigger_reason, soil_moisture_pct, recommended_action,
                            predicted_next_moisture_pct, faas_exec_ms, http_rtt_ms, success
                        ) VALUES (
                            %s, %s, '2026-01-01 06:00:00', %s, %s, 'DEMO_EXPIRED_LOG',
                            20.0, 'TRIGGER_DRIP_IRRIGATION', 22.5, 2.5, 18.0, 1
                        )
                        """,
                        (self.farm_id, expired_iso, i * 10, zid),
                    )
                    conn.execute(
                        """
                        INSERT INTO command_logs (
                            farm_id, created_at, timestamp, actor_username, action, target_zone, params_json
                        ) VALUES (
                            %s, %s, '2026-01-01 06:00:00', 'system_demo', 'irrigate', %s, '{"liters": 300}'
                        )
                        """,
                        (self.farm_id, expired_iso, zid),
                    )
        return {
            "inserted_per_table": int(count),
            "total_inserted": int(count) * 4,
            "created_at": expired_iso,
        }

    def get_db_stats(self) -> dict:
        counts: Dict[str, int] = {}
        oldest_candidates: List[str] = []
        newest_candidates: List[str] = []
        with self.pool.connection() as conn:
            for tbl in _LOG_TABLES:
                row = conn.execute(
                    f"SELECT COUNT(*) AS cnt, MIN(created_at) AS min_ts, MAX(created_at) AS max_ts FROM {tbl} WHERE farm_id = %s",
                    (self.farm_id,),
                ).fetchone()
                counts[tbl] = int(row["cnt"])
                if row["min_ts"]:
                    oldest_candidates.append(str(row["min_ts"]))
                if row["max_ts"]:
                    newest_candidates.append(str(row["max_ts"]))
            meta_row = conn.execute(
                "SELECT version, updated_at, updated_by FROM farm_state WHERE farm_id = %s",
                (self.farm_id,),
            ).fetchone()
            total_bytes = self._estimate_size_bytes(conn)

        return {
            "db_path": f"{self.redacted_dsn} (farm={self.farm_id})",
            "db_file_bytes": total_bytes,
            "total_size_bytes": total_bytes,
            "counts": counts,
            "oldest_created_at": min(oldest_candidates) if oldest_candidates else None,
            "newest_created_at": max(newest_candidates) if newest_candidates else None,
            "version": int(meta_row["version"]) if meta_row else 0,
            "updated_at": str(meta_row["updated_at"]) if meta_row else "",
            "updated_by": str(meta_row["updated_by"]) if meta_row else "",
            "backend": "postgresql",
        }

    def clear_logs(self) -> None:
        with self.pool.connection() as conn:
            with conn.transaction():
                for tbl in _LOG_TABLES:
                    conn.execute(f"DELETE FROM {tbl} WHERE farm_id = %s", (self.farm_id,))

    def rebase_telemetry_timestamps(
        self,
        old_end_dt: datetime,
        new_end_dt: datetime,
        sim_minute_delta: int = 0,
    ) -> None:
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

        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    for tbl in ("farm_telemetry", "zone_telemetry"):
                        rows = cur.execute(
                            f"SELECT id, timestamp, sim_minute FROM {tbl} WHERE farm_id = %s",
                            (self.farm_id,),
                        ).fetchall()
                        updates = []
                        for r in rows:
                            shifted = _shift_ts(r["timestamp"])
                            if shifted is None:
                                continue
                            sim_val = int(r["sim_minute"] or 0) + min_shift
                            updates.append((shifted, sim_val, int(r["id"])))
                        if updates:
                            cur.executemany(
                                f"UPDATE {tbl} SET timestamp = %s, sim_minute = %s WHERE id = %s",
                                updates,
                            )

                    cmd_rows = cur.execute(
                        "SELECT id, timestamp FROM command_logs WHERE farm_id = %s",
                        (self.farm_id,),
                    ).fetchall()
                    cmd_updates = []
                    for r in cmd_rows:
                        shifted = _shift_ts(r["timestamp"])
                        if shifted is not None:
                            cmd_updates.append((shifted, int(r["id"])))
                    if cmd_updates:
                        cur.executemany(
                            "UPDATE command_logs SET timestamp = %s WHERE id = %s",
                            cmd_updates,
                        )

    def delete_files(self) -> None:
        """No-op for PostgreSQL; ON DELETE CASCADE handles row removal."""
        return None
